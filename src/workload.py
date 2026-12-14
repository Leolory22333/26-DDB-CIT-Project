# -*- coding: utf-8 -*-
"""负载与场景：崩溃矩阵场景、写偏差场景、规模负载生成。

这里放的都是"演示与实验用的剧本"，不含引擎逻辑——好处是剧本可替换：
换一个场景不用动 engine，也便于报告里说清"我们到底跑了哪些步骤"。
"""


def scen_crash_matrix(e):
    """崩溃矩阵场景（实验一的基础剧本，7 个用例共用它）。

    步骤刻意设计成这样：
        T1 提交 a=1            → 制造"检查点之前就已提交"的历史
        T2 写 b=2              → 制造"检查点之后才提交"的未提交版本
        T3 写 c=3              → 制造"一直不提交"的未提交版本，留给撤销阶段
        检查点                 → 转储里因此同时含有已提交与未提交的版本
        T2 提交                → 制造"检查点前写、检查点后提交"的错位（E1-B 就卡在这里）
        T3 保持活动            → 崩溃后必须被撤销，且 c 不能出现在终态

    为什么需要这么多花样：只测"写完就崩"发现不了重做过滤的错，
    只测"提交后崩"也发现不了撤销残留。7 个崩溃点正好覆盖提交链路上的每一段。
    """
    t1 = e.begin("SI")
    e.write(t1, "a", 1)
    e.commit(t1)

    t2 = e.begin("SI")
    e.write(t2, "b", 2)
    t3 = e.begin("SI")
    e.write(t3, "c", 3)

    cp = e.checkpoint()

    e.commit(t2)
    return {"ckpt": cp, "t1": t1.tid, "t2": t2.tid, "t3": t3.tid}


def scen_skew(e, mode):
    """写偏差（write skew）复现与三种修复，对应实验二。

    业务模型：x、y 两个账户初始各 100，不变式"x + y >= 100"。
    每笔业务先读两个账户，确认扣完 60 之后和仍不低于 100 才扣减。
    两个并发事务各扣一个账户，写集不相交（一个写 x、一个写 y），
    所以纯快照隔离下谁都不会被检查到冲突——这就是写偏差。

    mode 三种取值：
      si    快照隔离，读不检测冲突 → 实测两边都提交，终态和 80（不变式被破坏）
      ser   串行化校验，提交时检查读集 → 后提交者撞 rw_conflict，终态和 140
      lock  显式加锁（select_for_update）→ 后到事务拿不到锁，或读不到最新值而业务拒绝
    """
    t_setup = e.begin("SI")
    e.write(t_setup, "x", 100)
    e.write(t_setup, "y", 100)
    e.commit(t_setup)

    results = {}

    def body(tx, acct):
        """一笔业务：读两个账户做判断，允许就扣减 acct 对应的那个。"""
        if mode == "lock":
            x = e.select_for_update(tx, "x")     # 加锁读：拿到最新已提交值，并占住锁
            y = e.select_for_update(tx, "y")
        else:
            x = e.read(tx, "x")                  # 快照读：看的是事务开始时的值
            y = e.read(tx, "y")
        if (x + y) - 60 < 100:                   # 业务不变式：扣完不得低于 100
            results[tx.tid] = "business_refuse"
            e.abort(tx, reason="invariant")
            return
        e.write(tx, acct, (x if acct == "x" else y) - 60)

    t1 = e.begin("SER" if mode == "ser" else "SI")
    t2 = e.begin("SER" if mode == "ser" else "SI")
    if mode == "lock":
        # 加锁模式下两笔业务串行执行：第二笔要么被锁挡回，要么读到新值后自觉放弃
        body(t1, "x")
        if t1.state == "active":
            e.commit(t1)
        try:
            body(t2, "x")
            if t2.state == "active":
                e.commit(t2)
        except Exception as exc:                 # 锁冲突：后到的事务失败重试
            results[t2.tid] = "lock_conflict:%s" % exc
            e.abort(t2, reason="lock")
    else:
        body(t1, "x")                           # 真正并发：两个事务都先读完再写
        body(t2, "y")
        for tx in (t1, t2):
            try:
                e.commit(tx)                    # SI 下两个都能过；SER 下后提交者被抓
                results[tx.tid] = "committed"
            except Exception:
                results[tx.tid] = "aborted"
    return {"mode": mode, "results": results, "state": e.store.state()}


def build_bank(e, rounds=20):
    """给时间旅行与性能实验造一段有提交、有覆盖、有删除的历史。

    acct:0..3 四个键被反复覆盖（版本链变长，读要逐版本回溯），
    tmp:i 键先删后写（墓碑与"删了又建"两种边界都覆盖到），
    最后再补一笔 tmp:0 = 7，让"删除之后又出现"的情况也进版本链。
    """
    for i in range(rounds):
        tx = e.begin("SI")
        e.write(tx, "acct:%d" % (i % 4), 100 + i)
        e.write(tx, "acct:%d" % ((i + 1) % 4), 50 + i)
        if i % 5 == 4:
            e.delete(tx, "tmp:%d" % i)           # 每 5 轮删一个键：制造墓碑
        e.commit(tx)
    tx = e.begin("SI")
    e.write(tx, "tmp:0", 7)
    e.commit(tx)
    return {"rounds": rounds}


def long_wal(e, n):
    """造一条长日志：n 条 UPDATE，每 8 条一个事务。

    两个细节决定恢复的性能曲线：
      · 键只取 k0..k63 这 64 个，版本链会长到 n/64，读操作呈线性回溯；
      · 每 8 条一个事务，于是事务数与提交数都约为 n/8，重做循环的规模随之增长。
    4.5 节用 1375 / 5500 / 22000 / 88000 四档，正是靠这个函数造出来的。
    """
    i = 0
    while i < n:
        tx = e.begin("SI")
        for _ in range(8):
            e.write(tx, "k%d" % (i % 64), i)
            i += 1
            if i >= n:
                break                            # 除不尽 8 时最后一个事务短一些
        e.commit(tx)
    return {"updates": n}
