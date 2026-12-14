# -*- coding: utf-8 -*-
"""多版本存储（MVCC）：版本链、墓碑、快照可见性判定、状态转储与 AS OF 重建。

本模块只回答"数据长什么样"，不判断事务该不该提交——事务语义在 engine.py。
这样分层的目的很实际：崩溃恢复时可以复用同一套版本操作，不必另写一份"补数据"逻辑，
否则很容易出现"在线跑得对、崩了之后另一套逻辑错"的分叉。

一条版本链（同一个键，从旧到新）：
    v1(100) --xmax=v2--> v2(40) --xmax=v3--> v3(墓碑，已删除)
每个版本记录：谁创建的（xmin）、谁覆盖了它（xmax）、两者各自的提交序号（commit_ts / xmax_ts）。

核心可见性判据（快照序号为 S 的读）：
    commit_ts is not None 且 commit_ts <= S
    且（xmax is None 或 xmax_ts is None 或 xmax_ts > S）
意思是"已提交，并且在快照时刻还没有被后来提交的版本顶掉"。两个条件缺一不可：
  · 只看 commit_ts 不够——老版本已经被新版本覆盖，但对老快照来说它仍然"活着"；
  · 只看 xmax 也不够——覆盖者可能还没提交，此时旧版本仍应可见。

删除为什么写墓碑：若物理删掉版本，老快照相细就查不到历史值了。
写成 value=None、tomb=True 的版本后，"删除"和"更新"在存储层变成同一种动作，
恢复时也不必为删除单独写一套撤销代码，UNDO 一条删除就是让那个墓碑版本失效。
"""
import json


class Version:
    """一个版本。用 __slots__ 是为了在 6 万条日志的规模下省内存。"""

    __slots__ = ("key", "ver", "value", "tomb", "xmin", "xmax",
                 "commit_ts", "commit_lsn", "xmax_ts")

    def __init__(self, key, ver, value, tomb, xmin, commit_ts=None, commit_lsn=None,
                 xmax=None, xmax_ts=None):
        self.key = key                # 键名
        self.ver = ver                # 版本号，同一键内单调递增
        self.value = value            # 值；墓碑版本为 None
        self.tomb = tomb              # 是否墓碑（删除标记）
        self.xmin = xmin              # 创建该版本的事务号
        self.xmax = xmax              # 覆盖者版本号（指向链上的下一版，不是事务号）
        self.commit_ts = commit_ts    # 创建者的提交序号；None 表示未提交
        self.commit_lsn = commit_lsn  # 创建者 COMMIT 记录的 LSN（重做排序、AS OF 回溯用）
        self.xmax_ts = xmax_ts        # 覆盖者的提交序号；None 表示覆盖者还没提交

    def visible(self, snap_ts):
        """判断本版本对"快照序号 snap_ts"的读是否可见。

        第一行：自己没提交，或者提交得比快照还晚 → 看不见。
        第二行：已经被某版覆盖，且覆盖者在快照之前就提交了 → 也看不见。
                这里 xmax_ts 为 None 时不拦截：覆盖者尚未提交，旧版本对快照依然有效。
        剩下就是可见。
        """
        if self.commit_ts is None or self.commit_ts > snap_ts:
            return False
        if self.xmax is not None and self.xmax_ts is not None and self.xmax_ts <= snap_ts:
            return False
        return True

    def as_dict(self):
        """转成可 JSON 序列化的字典，检查点转储用。"""
        return {"key": self.key, "ver": self.ver, "value": self.value, "tomb": self.tomb,
                "xmin": self.xmin, "xmax": self.xmax, "commit_ts": self.commit_ts,
                "commit_lsn": self.commit_lsn, "xmax_ts": self.xmax_ts}

    @classmethod
    def from_dict(cls, d):
        """从转储还原一个版本对象（load 时逐个调用）。"""
        return cls(d["key"], d["ver"], d["value"], d["tomb"], d["xmin"],
                   d["commit_ts"], d["commit_lsn"], d["xmax"], d.get("xmax_ts"))


class MVCCStore:
    """一张"键 → 版本链"的哈希表，外加一个提交序号计数器 seq。"""

    def __init__(self):
        self.chains = {}          # key -> [Version]，链尾最新
        self.next_ver = 1         # 全局版本号分配器（跨键递增，便于日志里唯一定位）
        self.seq = 0              # 已分配的最大 commit_ts，也就是"当前时刻"

    # ---------------------------------------------------------------- 写入
    def write_uncommitted(self, key, tid, value):
        """在线写入：先挂一个 commit_ts=None 的版本，别人看不见，提交时才转正。

        同一事务对同一个键写第二次时不新建版本，而是就地改这个未提交版本的值
        （语义上是一条 UPDATE 覆盖另一条；日志里仍是两条，撤销时按日志逆序回退）。
        新版本挂到链尾时，把前一个版本的 xmax 指向自己、xmax_ts 留空：
        覆盖者还没提交，所以老快照此刻还应该读得到前一个版本。
        """
        chain = self.chains.setdefault(key, [])
        for v in chain:
            if v.xmin == tid and v.commit_ts is None:
                v.value = value
                v.tomb = value is None
                return v
        v = Version(key, self.next_ver, value, value is None, tid)
        self.next_ver += 1
        if chain:
            prev = chain[-1]
            prev.xmax = v.ver
            prev.xmax_ts = None
        chain.append(v)
        return v

    def promote(self, tid, commit_ts, commit_lsn, versions=None):
        """提交：只碰该事务自己挂过的版本，复杂度 O(该事务写条数)。

        早期版本是对每个版本回扫整条链找覆盖关系，等于平方复杂度，
        64000 条日志时会把进程卡死（实测 5 分钟无进展）。改成由事务传入
        versions（[(key, ver)] 清单）后，88000 条日志的恢复降到 3.9 s（报告 4.5 节）。
        """
        versions = versions or [(k, v.ver) for k, c in self.chains.items() for v in c
                                if v.xmin == tid and v.commit_ts is None]
        n = 0
        for key, ver in versions:
            if self.promote_version(key, ver, commit_ts, commit_lsn):
                n += 1
        return n

    def promote_version(self, key, ver, commit_ts, commit_lsn):
        """把一个指定版本转正，并让它的前一版知道"覆盖者已提交"（写 xmax_ts）。

        版本号在链上的位置就是索引，所以只要看前一个元素的 xmax 是否指向自己即可，
        不需要再遍历整条链——这正是把平方复杂度降为线性的关键一步。
        """
        chain = self.chains.get(key, [])
        for i, v in enumerate(chain):
            if v.ver == ver:
                v.commit_ts = commit_ts
                v.commit_lsn = commit_lsn
                if i > 0 and chain[i - 1].xmax == ver:
                    chain[i - 1].xmax_ts = commit_ts
                return True
        return False

    def promote_one(self, key, tid, commit_ts, commit_lsn):
        """按（键，事务号）找未提交版本并转正，返回是否真的转正。

        重做阶段用它做幂等：已经转正过（commit_ts 不为空）就返回 False，
        不会重复生成版本。
        """
        chain = self.chains.get(key, [])
        for v in chain:
            if v.xmin == tid and v.commit_ts is None:
                v.commit_ts = commit_ts
                v.commit_lsn = commit_lsn
                for p in chain:
                    if p.xmax == v.ver:
                        p.xmax_ts = commit_ts
                return True
        return False

    def has_applied(self, key, tid, commit_ts):
        """重做幂等检查：该事务为此键落的"已提交版本"是否已经存在。

        只靠 promote_one 判 False 是不够的——那也可能表示"版本已被撤销掉"，
        此时需要补落一个新版本；而"版本已以同一提交序号存在"才真正应该跳过。
        """
        return any(v.xmin == tid and v.commit_ts == commit_ts
                   for v in self.chains.get(key, []))

    def new_version(self, key, tid, value, commit_ts, commit_lsn):
        """重做阶段用：直接落一个已提交版本。

        日志已经告诉我们"这个事务提交过了、值是这个"，所以不必走"先挂未提交再转正"两步。
        同时把前一版 xmax 指向自己并记下提交序号，老快照才能正确判断是否被覆盖。
        """
        chain = self.chains.setdefault(key, [])
        v = Version(key, self.next_ver, value, value is None, tid, commit_ts, commit_lsn)
        self.next_ver += 1
        if chain:
            prev = chain[-1]
            prev.xmax = v.ver
            prev.xmax_ts = commit_ts
        chain.append(v)
        return v

    def remove_version(self, ver):
        """撤销：删掉指定版本，并把"被它覆盖的旧版本"的 xmax 复原。

        只清 xmax 不够——旧版本必须重新成为链尾，否则下次写入会以为它已被覆盖。
        把 xmax / xmax_ts 一起清空，等于让这个未提交版本从未出现过。
        链被删空时顺手移除该键，避免 state() 里留下空链。
        """
        for key, chain in list(self.chains.items()):
            for i, v in enumerate(chain):
                if v.ver == ver:
                    for p in chain[:i]:
                        if p.xmax == ver:
                            p.xmax = None
                            p.xmax_ts = None
                    chain.pop(i)
                    if not chain:
                        self.chains.pop(key, None)
                    return True
        return False

    # ---------------------------------------------------------------- 读取
    def read(self, key, snap_ts):
        """在快照 snap_ts 下读一个键，返回 (value, ver)。

        从链尾（最新）往前扫，第一个"可见"的版本就是答案，复杂度 O(链长)。
        这也是 4.5 节恢复耗时呈超线性的根源：键少而版本多时链会很长。
        返回值两种"空"要区分：
          (None, None)      —— 该键在快照里根本不存在；
          (None, 某版本)    —— 该版本是墓碑，表示"删除过"。
        对外语义都是"不存在"，但 AS OF 与调试时需要区分。
        """
        chain = self.chains.get(key)
        if not chain:
            return None, None
        for v in reversed(chain):
            if v.visible(snap_ts):
                return (None if v.tomb else v.value), v
        return None, None

    def latest_committed(self, key):
        """取该键最近一个已提交版本，供写冲突检测与加锁读使用。"""
        chain = self.chains.get(key)
        if not chain:
            return None
        for v in reversed(chain):
            if v.commit_ts is not None:
                return v
        return None

    def state(self, snap_ts=None):
        """整库视图 {key: value}，墓碑与不可见版本自动剔除。

        不传 snap_ts 就用当前最大提交序号（即"现在"）；
        传了相当于一次整库快照读，恢复结束后的终态校验走这一路。
        """
        ts = self.seq if snap_ts is None else snap_ts
        out = {}
        for key in self.chains:
            val, v = self.read(key, ts)
            if v is not None and not v.tomb:
                out[key] = val
        return out

    def state_at_lsn(self, lsn):
        """AS OF：按提交日志位置重建"当时"的键值状态。

        与 state() 的区别是判据从 commit_ts 换成 commit_lsn：
        对每个键挑出"提交 LSN ≤ 目标"的最新一版，就是当时的答案。
        这里逐键独立挑，不依赖快照序号，所以它与快照读是两条实现路径，
        正好可以互相印证（实验五的 13 个 LSN 点对拍）。
        """
        out = {}
        for key, chain in self.chains.items():
            best = None
            for v in chain:
                if v.commit_lsn is not None and v.commit_lsn <= lsn:
                    if best is None or v.commit_lsn > best.commit_lsn:
                        best = v
            if best is not None and not best.tomb:
                out[key] = best.value
        return out

    def stats(self):
        """规模统计，写进日志与报告（键数、版本数、最大提交序号）。"""
        return {"keys": len(self.chains),
                "versions": sum(len(c) for c in self.chains.values()),
                "max_commit_ts": self.seq}

    # ---------------------------------------------------------------- 转储
    def dump(self, path, active):
        """把整库连同"当时活跃的事务列表"写成 JSON 检查点。

        active 必须一起存：恢复的分析阶段要靠它知道崩溃瞬间谁还没结束，
        否则只能从头重放整个日志。
        """
        data = {"seq": self.seq, "next_ver": self.next_ver,
                "chains": {k: [v.as_dict() for v in c] for k, c in self.chains.items()},
                "active": active}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

    @classmethod
    def load(cls, path):
        """从检查点重建存储，返回 (store, active)。

        这里不做正确性修正——被 CLR 补偿过的残留版本由 engine.recover 的第 ⓪ 步清掉，
        职责分开，避免两处都改数据反而互相打架。
        """
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        s = cls()
        s.seq = data["seq"]
        s.next_ver = data["next_ver"]
        s.chains = {k: [Version.from_dict(d) for d in c] for k, c in data["chains"].items()}
        return s, data.get("active", [])
