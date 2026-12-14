# -*- coding: utf-8 -*-
"""事务管理器：两种隔离语义、写冲突检测、预写日志提交协议、检查点、崩溃恢复。

对外只暴露事务级接口（begin / read / write / delete / commit / abort / checkpoint / recover），
内部把"版本怎么存"交给 store，"日志怎么写"交给 wal。本文件是报告第 3.3、3.4、3.5 节的主体。

三种隔离级别：
    RC  读已提交：每条语句取当时的已提交序号做快照，同一事务两次读可能看到不同值
    SI  快照隔离：事务开始时固定快照，读不阻塞写，但允许写偏差（实验二复现的就是它）
    SER 串行化校验：在 SI 之上加读集冲突检测，提交时若发现自己读过的键被并发改写就中止
另外提供 FOR UPDATE（select_for_update）显式加锁通道，用来演示"用锁修复写偏差"。

提交协议（顺序不能改）：
    冲突检查 → 写 COMMIT（带 ts）→ fsync → 版本转正 → 写 END
先转正再写日志，崩溃后会出现一个日志里查不到、却已对别人可见的版本，恢复程序无法解释；
先写日志再转正，最坏是"日志说有提交、存储没转正"，重做阶段照日志补一遍即可。

崩溃钩子（on_crash）：在每个关键位置调用一次 on_crash("点名")。
src/worker.py 用它数到第 N 次就 os._exit(9)，从而把"崩溃"精确插到某一步骤之间。
钩子点共 9 个：before_commit_check / before_commit_wal / after_commit_fsync / after_apply /
ckpt_after_record / ckpt_after_dump / redo_step / undo_step / undo_clr。
"""
import os                                     # 造目录、拼路径、判断检查点是否存在、删除旧库文件
import time                                   # perf_counter 给三个恢复阶段与检查点计时（毫秒）

from .store import MVCCStore                  # 版本链与转储；store 不知道日志的存在
from .wal import WAL                          # 记录追加、LSN 分配、fsync 与尾部截断


class Tx:                                     # 事务对象：纯状态容器，恢复时可随手丢弃或重建
    """事务对象：只保存状态，不含任何逻辑，便于恢复阶段重建与丢弃。"""

    def __init__(self, tid, isolation, snap_ts, begin_lsn):   # 只在 begin() 里被调用一次
        self.tid = tid                        # 事务号：日志、恢复、锁表全靠它对账
        self.isolation = isolation            # RC / SI / SER，决定快照取值与是否查读集
        self.snap_ts = snap_ts        # 快照序号：SI/SER 在 BEGIN 时固定，RC 每次读时刷新
        self.begin_lsn = begin_lsn    # BEGIN 记录的 LSN，便于对照日志
        self.writes = {}              # key -> value，None 表示墓碑
        self.versions = []            # [(key, ver)]：本事务挂过的未提交版本，提交时按它逐条转正
        self.reads = set()            # 读集：SER 的读-写冲突检测要用，写偏差的判据也靠它
        self.locks = set()            # 本事务持有的锁（select_for_update 拿到的）
        self.last_lsn = begin_lsn     # 本事务上一条日志的 LSN，写 UPDATE 时作为 prev 链接
        self.state = "active"         # active / committed / aborted

    def snapshot(self, store):                # 一次读该用哪个序号，只在这里判断一次
        """取本次读使用的快照序号。

        SI/SER 用事务开始时固定的 snap_ts（所以可重复读）；
        RC 直接取 store.seq（当前最大提交序号），所以每次读都可能看到新提交的数据。
        两种语义的差别只有这一行，实现上省掉了两套代码。
        """
        return self.snap_ts if self.isolation in ("SI", "SER") else store.seq   # 隔离语义的唯一分水岭


class Conflict(Exception):                    # 提交冲突：让上层（实验脚本/控制台）能分辨原因
    """提交冲突。带上 reason 与 key，方便实验脚本与交互控制台打印原因。"""

    def __init__(self, reason, key):          # reason 取 ww_conflict / rw_conflict / lock_held
        Exception.__init__(self, "%s on key=%s" % (reason, key))   # 异常文本便于直接打印
        self.reason = reason                  # 冲突类型，脚本据此判定“该重试还是该放弃”
        self.key = key                        # 撞在哪个键上，便于定位业务与复现


class Engine:                                 # 一个库目录 = 一个实例：wal.log + ckpt.json
    """一个库目录 = 一个引擎实例（wal.log + ckpt.json）。"""

    def __init__(self, root, fsync=True, on_crash=None):   # on_crash 由 worker.py 注入，用于崩溃点
        self.root = root                      # 库目录（重启时同一个目录即同一个库）
        os.makedirs(root, exist_ok=True)      # 目录不存在就建，避免首次运行报错
        self.wal_path = os.path.join(root, "wal.log")     # 日志文件位置
        self.ckpt_path = os.path.join(root, "ckpt.json")  # 检查点转储位置
        self.wal = WAL(self.wal_path, fsync=fsync)        # 打开日志并把 LSN 接续到历史最大值之后
        self.store = MVCCStore()     # 构造时是空的；有检查点时由 recover() 装载
        self.active = {}             # tid -> Tx，还在跑的事务
        self.next_tid = 1             # 事务号分配器；下面用日志把它抬到历史最大值之后
        self.locks = {}              # key -> tid，显式加锁表
        self.on_crash = on_crash or (lambda point: None)  # 没传就退化成空函数，不增加分支
        # 重启后事务号不能从头再来：扫一遍日志把 next_tid 接到历史最大值之后
        for rec in self.wal.records:          # 历史记录已在 WAL 构造时读进内存
            if rec.get("type") == "BEGIN":    # 只有 BEGIN 携带事务号，别的记录不用看
                self.next_tid = max(self.next_tid, rec["txn"] + 1)   # 取最大值加一，避免复号

    # ------------------------------------------------------------ 事务接口
    def begin(self, isolation="SI"):          # 默认快照隔离，与课程要求的功能点 F3 对应
        """开事务：先写 BEGIN 日志，再建内存对象。

        先写日志是为了让"事务开过"这件事在崩溃后可见；快照序号取当前 store.seq，
        SI/SER 之后就不再变，RC 每次读时另取。
        """
        tid = self.next_tid                   # 先取号，保证日志里的事务号连续可追溯
        self.next_tid += 1                    # 立刻自增，异常中断也不会复号
        lsn = self.wal.append("BEGIN", tid, iso=isolation)   # WAL 先写：崩溃后能看见“开过事务”
        tx = Tx(tid, isolation, self.store.seq, lsn)         # 快照序号取当前最大提交序号
        self.active[tid] = tx                 # 进活动表：撤销阶段要靠它找“谁还活着”
        return tx                             # 返回事务句柄，后续操作都带着它

    def read(self, tx, key):                  # 事务内读：读己之写优先，再按快照回溯版本链
        """事务内读：先看自己的写集（读己之写），再按快照读版本链。"""
        if key in tx.writes:                    # 读己之写：刚写还没提交的值也该读到
            return tx.writes[key]             # 直接返回自己的写集，不去碰版本链
        snap = tx.snapshot(self.store)        # 快照：SI/SER 固定值，RC 取当前 seq
        val, _ver = self.store.read(key, snap)    # 返回 (值, 版本)：两个“空”的语义不同
        tx.reads.add(key)                       # 记读集：SER 的冲突检测与写偏差判据都要它
        return val                            # 墓碑与“从未存在”对外都返回 None

    def write(self, tx, key, value):          # 写入：严格 WAL-before-data
        """事务内写：先读旧值、再写日志、最后挂未提交版本——严格 WAL-before-data。

        old 值要读"快照与当前时刻的较大者"，保证撤销时能把值退回真实的前一个值，
        而不是退回一个从未存在过的快照值。
        挂版本后把 (key, ver) 记进 tx.versions，提交时按这份清单逐条转正。
        """
        old, _ = self.store.read(key, max(tx.snap_ts, self.store.seq))   # 旧值取快照与当前的较大者
        tx.last_lsn = self.wal.append("UPDATE", tx.tid, prev=tx.last_lsn,   # 先写日志，拿到新 LSN
                                      key=key, old=old, new=value)          # 旧值/新值都进记录，撤销重做都要用
        v = self.store.write_uncommitted(key, tx.tid, value)   # 先写日志，再挂未提交版本
        if (key, v.ver) not in tx.versions:   # 同一事务重复写同一键时只记一次（版本被就地改值）
            tx.versions.append((key, v.ver))  # 提交时按这份清单逐条转正，避免全链扫描
        tx.writes[key] = value                # 写集用于冲突检查与读己之写

    def delete(self, tx, key):                # 删除走与更新完全相同的路径，只是值为 None
        """删除 = 写一个 value=None 的墓碑版本，走与更新完全相同的路径。"""
        self.write(tx, key, None)             # 墓碑不物理删除，否则老快照读不到历史值

    def select_for_update(self, tx, key):     # 显式加锁读：修复写偏差的第二种办法
        """显式加锁读：拿到锁之后读最新已提交值。

        这是"用锁修复写偏差"的入口：后到的事务要么拿不到锁而失败，
        要么等到锁后读到最新值，从而在业务判断里看到别人的修改。
        本实现不做等待队列，锁被占就立刻抛 Conflict。
        """
        owner = self.locks.get(key)           # 查锁表，看这个键被谁占着
        if owner is not None and owner != tx.tid:   # 自己已持有的锁可以重入
            raise Conflict("lock_held", key)  # 非阻塞：不排队，直接让调用方决定重试或放弃
        self.locks[key] = tx.tid              # 占锁：写进锁表，供别人判断
        tx.locks.add(key)                     # 同时记进事务，提交/回滚时精确释放
        latest = self.store.latest_committed(key)   # 读最新已提交版本，而不是快照值
        val = None if latest is None or latest.tomb else latest.value   # 墓碑也按“不存在”处理
        tx.reads.add(key)                     # 加锁读同样计入读集，SER 校验时要用
        return val                            # 让业务判断看到别人已经提交的结果

    def _release_locks(self, tx):             # 提交或回滚后调用，只释放自己持有的锁
        """提交/回滚后释放本事务持有的锁，只删自己持有的那些。"""
        for key in list(tx.locks):            # 先复制一份，边遍历边删不会出错
            if self.locks.get(key) == tx.tid: # 只删确实属于本事务的，防止误删别人的锁
                del self.locks[key]           # 从全局锁表移除
            tx.locks.discard(key)             # 事务自己的锁集合也清掉，避免二次释放

    # ------------------------------------------------------------ 提交 / 回滚
    def commit(self, tx):                     # 提交：五步，顺序不能改
        """提交：冲突检查 → 写 COMMIT → fsync → 转正 → END。

        两个检查：
          写-写冲突：要写的键在快照之后被别的事务提交过（且不是自己写的）→ 中止；
          读-写冲突（仅 SER）：读过的键在快照之后被别人提交过 → 中止。
        SER 那一条就是实验二里把写偏差压回 140 的机制：写集不相交，只能靠读集兜。
        """
        if tx.state != "active":              # 已提交/已中止的事务不允许再提交
            return {"ok": False, "reason": "not_active"}   # 直接返回，不写日志
        self.on_crash("before_commit_check")  # 崩溃点：冲突检查之前，此时只有 UPDATE 记录
        snap = tx.snap_ts if tx.isolation in ("SI", "SER") else self.store.seq   # 取判定基准
        # 写—写冲突：目标键在快照之后被别的事务提交过
        for key in tx.writes:                 # 只查自己写过的键，代价与写集大小成正比
            latest = self.store.latest_committed(key)   # 该键最近一个已提交版本
            if latest is not None and latest.commit_ts is not None and latest.commit_ts > snap:   # 快照之后有提交
                if latest.xmin != tx.tid:     # 自己写的版本不算冲突（同一事务内覆盖是合法的）
                    self.abort(tx, reason="ww_conflict", key=key)   # 先回滚，清理未提交版本
                    raise Conflict("ww_conflict", key)             # 再抛异常，让调用方知道失败
        # 读—写冲突（串行化校验）：读过又被并发改写的键
        if tx.isolation == "SER":             # 只有串行化模式才查读集
            for key in tx.reads:              # 读集可能包含别人写的键，这正是不变式的依据
                latest = self.store.latest_committed(key)   # 该键最近提交
                if latest is not None and latest.commit_ts is not None and latest.commit_ts > snap:   # 快照后被改写
                    self.abort(tx, reason="rw_conflict", key=key)    # 中止：写偏差被挡住
                    raise Conflict("rw_conflict", key)              # 抛出原因与键

        commit_ts = self.store.seq + 1        # 先算出新序号，暂不写回 store.seq
        self.on_crash("before_commit_wal")    # 崩溃点 A：UPDATE 已落盘，COMMIT 还没写
        lsn = self.wal.append("COMMIT", tx.tid, ts=commit_ts)   # 写提交记录，携带提交序号
        self.wal.flush()                        # 提交点：fsync 完成才算"已确认"
        self.on_crash("after_commit_fsync")     # 崩溃点 B：日志有 COMMIT，版本还没转正
        self.store.promote(tx.tid, commit_ts, lsn, tx.versions)  # 按清单逐条转正，O(写集) 而非 O(全库)
        self.store.seq = commit_ts            # 转正成功后才推进全局序号，中途崩不会撞号
        self.on_crash("after_apply")            # 崩溃点 C：版本已转正，END 还没写
        self.wal.append("END", tx.tid)        # 收尾记录：日志闭合，恢复分析据此移出活动集
        self.wal.flush(hard=False)              # END 不必等磁盘，丢了也能靠恢复补
        tx.state = "committed"                # 状态改为已提交，防止重复提交
        self.active.pop(tx.tid, None)         # 移出活动表：恢复不会再撤销它
        self._release_locks(tx)               # 释放本事务持有的锁
        return {"ok": True, "commit_ts": commit_ts, "commit_lsn": lsn}   # 返回提交序号与位置

    def abort(self, tx, reason="user", key=None):   # 回滚：在线路径，不写 CLR
        """回滚：写 ABORT 日志，删掉本事务挂的全部未提交版本，再写 END。

        在线回滚不需要 CLR——日志里没有 COMMIT，重启后恢复也不会重做这些版本；
        这里只是把内存里的垃圾提前清掉，让同一进程内的后续读看不到它们。
        """
        self.wal.append("ABORT", tx.tid, reason=reason, key=key)   # 先记原因，便于事后对账
        for ver in [v.ver for c in self.store.chains.values() for v in c if v.xmin == tx.tid]:   # 找出本事务挂过的全部版本
            self.store.remove_version(ver)    # 删版本并把前一版的 xmax 复原，旧值重新可见
        self.wal.append("END", tx.tid)        # 收尾，日志闭合
        self.wal.flush(hard=False)            # 回滚不要求落盘强度，丢了也只是多恢复一次
        tx.state = "aborted"                  # 状态标记，防止误提交
        self.active.pop(tx.tid, None)         # 移出活动表
        self._release_locks(tx)               # 释放锁
        return {"ok": False, "reason": reason, "key": key}   # 交给上层打印原因

    # ------------------------------------------------------------ 检查点
    def checkpoint(self):                     # 模糊检查点：两步，两个崩溃点
        """模糊检查点：先写 CKPT 记录并刷盘，再转储数据。

        两步之间留两个钩子，因为"记录写了、转储没写"与"转储写了、记录没写"
        是真实系统里最尴尬的两种中间态，恢复必须都能收敛。
        CKPT 记录带上活动事务列表，恢复的分析阶段就不必从头重放。
        """
        t0 = time.perf_counter()              # 计时起点：返回的 ms 就是这一步的耗时
        active = list(self.active.keys())     # 快照活动事务：转储与日志必须记同一份
        ckpt_lsn = self.wal.append("CKPT", active=active, last_lsn=self.wal.last_lsn,   # 写检查点记录
                                   dump="ckpt.json")                                     # 指明转储文件名
        self.wal.flush()                      # 记录先落盘：先有“检查点在这里”的证据
        self.on_crash("ckpt_after_record")      # 崩溃点 D：记录已落盘、数据转储尚未完成
        self.store.dump(self.ckpt_path, active)  # 再写数据：此刻内存里的版本链（含未提交）
        self.on_crash("ckpt_after_dump")        # 崩溃点 E：转储已完成
        return {"ckpt_lsn": ckpt_lsn, "active": active,   # 返回检查点位置与活动集
                "ms": round((time.perf_counter() - t0) * 1000, 3)}   # 毫秒，保留三位

    # ------------------------------------------------------------ 恢复
    def recover(self):                        # 崩溃恢复：⓪①②③ 四步，日志是唯一真相
        """崩溃恢复：⓪ 重做 CLR → ① 分析 → ② 重做 → ③ 撤销。返回各阶段耗时与终态。

        恢复的输入只有两样：检查点转储（可能没有）和 WAL。日志是唯一真相。
        """
        t0 = time.perf_counter()              # 总计时起点
        recs = self.wal.records               # 全部完整记录（构造 WAL 时已解析、尾部残片已截掉）
        base_lsn = 0                          # 重做起点：没有检查点时从 0 开始
        active = set()                        # 活动集合：来自转储 + 日志分析
        if os.path.exists(self.ckpt_path):    # 有转储就以它为起点，省掉前面的重放
            # 有检查点：以转储为准恢复版本链与活动集，重做起点设为最后一个 CKPT 的 LSN
            self.store, active = MVCCStore.load(self.ckpt_path)   # 装载版本链与当时的活动事务
            active = set(active)              # 转成集合，后面 add/discard 方便
            for r in recs:                    # 找最后一个 CKPT：可能做过多次检查点
                if r["type"] == "CKPT":       # 只认 CKPT 记录的 LSN
                    base_lsn = max(base_lsn, r["lsn"])   # 取最大值，等价于“最后一个”

        # ⓪ 应用已落盘的 CLR：转储里的未提交版本若已被补偿过，要先清掉
        #    （这相当于"重做 CLR"——崩溃发生在写 CLR 之后、改数据之前的情形）
        #    判断依据：该 (键, 事务) 的最后一条 UPDATE 的 LSN 已经出现在某条 CLR 的 undo_of 里。
        #    没有这一步，撤销崩溃后重开，转储里会残留一个"已撤销却还在"的未提交版本。
        clr_done = {r["undo_of"] for r in recs if r["type"] == "CLR" and r.get("undo_of")}   # 已补偿过的 UPDATE 集合
        if clr_done:                          # 没有 CLR 就整段跳过，正常首次恢复走这条
            drop = []                         # 先收集再删：遍历中改链会漏掉元素
            for key, chain in self.store.chains.items():   # 逐键逐版本检查
                for v in chain:               # 只关心未提交版本
                    if v.commit_ts is not None:   # 已提交的绝不动
                        continue              # 跳过
                    ups = [r for r in recs if r["type"] == "UPDATE" and r["txn"] == v.xmin   # 该事务给这个键写过的 UPDATE
                           and r["key"] == key]  # 键也要对上：同一事务可能写多个键
                    if ups and max(r["lsn"] for r in ups) in clr_done:   # 最后一条 UPDATE 已被补偿
                        drop.append(v.ver)    # 标记为待删：它是“已撤销却还在”的残留
            for ver in drop:                  # 逐个删，remove_version 会把前一版 xmax 复原
                self.store.remove_version(ver)

        # ① 分析：从检查点之后重放事务状态，得到"提交集"与"活动集"
        #    注意这里只更新事务表，不动数据；动数据是第 ②、③ 步的事。
        committed = {}                        # tid -> {ts, lsn}，重做排序与补落都用它
        for r in recs:                        # 顺序扫日志
            if r["lsn"] <= base_lsn:          # 检查点之前的记录已体现在转储里
                continue                      # 跳过，避免重复计算
            if r["type"] == "BEGIN":          # 新事务开始
                active.add(r["txn"])          # 加入活动集
                self.next_tid = max(self.next_tid, r["txn"] + 1)   # 事务号接续，重启后不复号
            elif r["type"] == "COMMIT":       # 提交：移出活动集、记入提交集
                active.discard(r["txn"])      # 不再需要撤销
                committed[r["txn"]] = {"ts": r.get("ts"), "lsn": r["lsn"]}   # ts 排序，lsn 当 commit_lsn
            elif r["type"] in ("ABORT", "END"):   # 已中止或已收尾
                active.discard(r["txn"])      # 从活动集移除，撤销阶段不会再碰它
        analysis_ms = (time.perf_counter() - t0) * 1000   # 分析阶段耗时（含装载转储与 ⓪ 步）

        # ② 重做：只重做已提交事务的 UPDATE，按（提交序号，LSN）顺序应用
        #    两个刻意的设计：
        #      · 不按 lsn > base 过滤——检查点前写、检查点后提交的 UPDATE 会被漏掉，
        #        实验一 B 用例最初就出现 b 消失，改为"按事务是否提交过滤"后修复；
        #      · commit_lsn 取 COMMIT 记录的 LSN，而不是 UPDATE 的 LSN——
        #        否则 AS OF 会在提交之前就"看见"这个值（实验五抓出的错误）。
        tr = time.perf_counter()              # 重做计时起点
        redone = 0                            # 统计真正生效的重做条数
        seen = {(v.key, v.commit_lsn) for c in self.store.chains.values() for v in c   # 转储里已存在的（键, 提交点）
                if v.commit_lsn is not None}   # 只统计已提交版本
        todo = []                             # 待重做清单，先收集后排序，避免边扫边改
        for r in recs:                        # 扫全部记录，不按 base_lsn 过滤（见上面的理由）
            if r["type"] != "UPDATE":         # 只关心数据修改
                continue                      # 其余类型在分析阶段已处理
            info = committed.get(r["txn"])    # 该事务提交了吗
            if not info:                      # 没提交（仍在活动集或已中止）
                continue                      # 不重做，交给撤销阶段
            if (r["key"], info["lsn"]) in seen:   # 该键的这个提交点已经在转储里
                continue                      # 跳过，保证重做可重复执行
            todo.append((info["ts"] or 0, r["lsn"], r["txn"], r["key"], r["new"],   # 排序键：提交序号
                         info["lsn"]))         # commit_lsn 用 COMMIT 的 LSN，AS OF 才不会提前看见
        todo.sort()                           # 按（提交序号，UPDATE 的 LSN）升序，重放顺序确定
        for commit_ts, _upd_lsn, tid, key, new, commit_lsn in todo:   # 逐条重做
            self.on_crash("redo_step")          # 崩溃点 F：每处理一条都能被精确打断
            if self.store.promote_one(key, tid, commit_ts, commit_lsn):   # 情况一：未提交版本转正
                redone += 1                     # 未提交版本转正，确实生效
            elif not self.store.has_applied(key, tid, commit_ts):   # 情况二：不一定已应用
                self.store.new_version(key, tid, new, commit_ts, commit_lsn)   # 情况三：补落已提交版本
                redone += 1                     # 首次重做：补落已提交版本
            seen.add((key, commit_lsn))          # 已存在则跳过，保证重做可重复执行
        self.store.seq = max([self.store.seq] + [c["ts"] for c in committed.values()   # 把序号抬到最大提交序号
                                                if c["ts"] is not None])   # 忽略没有 ts 的记录
        redo_ms = (time.perf_counter() - tr) * 1000   # 重做阶段耗时

        # ③ 撤销：活动事务按 LSN 逆序逐条补偿，写 CLR 并记 undo_of，重复恢复时跳过
        #    顺序是"先写 CLR 并刷出、再删版本"，这样 CLR 落盘而数据未改时崩溃，
        #    第 ⓪ 步也能把残留版本清掉；反过来（先删版本再写 CLR）就会丢撤销进度。
        tu = time.perf_counter()              # 撤销计时起点
        undone = 0                            # 统计真正补偿的条数
        done = {r["undo_of"] for r in recs if r["type"] == "CLR" and r.get("undo_of")}   # 已补偿过的 UPDATE
        last_lsn = {}                         # tid -> 该事务最后一条记录，供 CLR 的 prev 链接
        for r in recs:                        # 先建 last_lsn 索引
            if r["type"] == "UPDATE":         # 只关心数据修改记录
                last_lsn[r["txn"]] = r["lsn"] # 后写覆盖前写，最终留下最后一条
        for tid in sorted(active):            # 按事务号顺序处理，输出稳定便于比对
            updates = [r for r in recs if r["type"] == "UPDATE" and r["txn"] == tid]   # 该事务的所有修改
            for r in reversed(updates):       # 逆序：后写的先撤，值才能层层退回
                if r["lsn"] in done:          # 已经补偿过（上次恢复写过 CLR）
                    continue                     # 已补偿过：跳过，保证撤销幂等
                self.on_crash("undo_step")      # 崩溃点：每条补偿之前
                clr_lsn = self.wal.append("CLR", tid, undo_of=r["lsn"], prev=last_lsn.get(tid))   # 写补偿记录
                self.wal.flush(hard=False)      # CLR 必须先落内核缓冲，崩溃才会留下撤销进度
                last_lsn[tid] = clr_lsn       # 更新该事务最后一条记录，下一条 CLR 的 prev 指向它
                for ver in [v.ver for c in self.store.chains.values() for v in c   # 找出该事务未提交版本
                            if v.xmin == tid and v.commit_ts is None]:   # 只删未提交的
                    self.store.remove_version(ver)   # 删版本并复原前一版的 xmax
                undone += 1                   # 计一条
                self.on_crash("undo_clr")        # 崩溃点 G：CLR 已写、版本已删，事务还没收尾
            self.wal.append("ABORT", tid, reason="recovery_undo")   # 事务收尾：中止原因写明是恢复撤销
            self.wal.append("END", tid)      # 日志闭合，下次恢复不再把它算作活动事务
        self.wal.flush()                      # 撤销阶段的记录统一刷一次
        undo_ms = (time.perf_counter() - tu) * 1000   # 撤销阶段耗时

        self.active = {}                      # 恢复结束：内存里没有活跃事务了
        return {"analysis_ms": round(analysis_ms, 3), "redo_ms": round(redo_ms, 3),   # 三阶段耗时
                "undo_ms": round(undo_ms, 3),   # 撤销耗时
                "total_ms": round((time.perf_counter() - t0) * 1000, 3),   # 总耗时，报告表格直接取用
                "base_lsn": base_lsn, "active": sorted(active),   # 重做起点与识别出的活动事务
                "redone": redone, "undone": undone,   # 重做/撤销条数，用于与日志条数对账
                "state": self.store.state(), "stats": self.store.stats()}   # 终态与规模统计

    def close(self):                          # 关闭：只刷盘关文件
        """关闭日志文件（刷盘）。注意：close 不写检查点，重启就要重新恢复一次。"""
        self.wal.close()                      # 故意不写检查点：重启必须真的走一次恢复


def new_engine(root, fresh=True, **kw):       # 便利函数：造一个干净的库，参数原样透传
    """建一个干净的库：删掉旧 WAL 与检查点，其它参数透传给 Engine。"""
    os.makedirs(root, exist_ok=True)          # 目录不存在就建
    if fresh:                                 # 需要干净库时删掉两个旧文件
        for name in ("wal.log", "ckpt.json"):   # 只删自己产出的两个文件，不碰目录里别的东西
            p = os.path.join(root, name)      # 拼出完整路径
            if os.path.exists(p):             # 存在才删，避免报错
                os.remove(p)                  # 删除旧日志或旧转储
    return Engine(root, **kw)                 # 其余参数（fsync、on_crash）交给 Engine
