# -*- coding: utf-8 -*-
"""时间旅行（AS OF）：按 LSN 或提交序号查询历史状态，并提供独立的"手工推算"实现用于对拍。

两条路径并存是刻意设计的：
    as_of_lsn  → 走版本链，按每个版本的 commit_lsn 挑
    replay_manual → 只读日志，按提交顺序重放
两者实现完全不同，结论若全等，说明"存储里的版本"与"日志里的历史"没有分叉；
这正是实验五（13 个 LSN 点、51 次键值比对全等）要证明的事。
"""
from .wal import read_all


def as_of_lsn(engine, lsn):
    """引擎侧：从版本链里挑出提交位置 <= lsn 的最新版本（即"当时"的状态）。"""
    return engine.store.state_at_lsn(lsn)


def as_of_ts(engine, ts):
    """按提交序号看历史：等价于"假如现在时刻是 ts"的整库快照读。"""
    return engine.store.state(ts)


def replay_manual(wal_path, lsn):
    """只读日志、不看版本链的独立实现：按提交顺序重放到 lsn。

    规则：
      ① 只看 COMMIT 记录 LSN <= 目标的事务（没提交的写一律不算）；
      ② 已提交事务按提交 LSN 升序依次"重放"它的 UPDATE；
      ③ 同一事务内对同一键的多次写，后写的覆盖先写的（取最后一条）；
      ④ 删除记录的 new 是 None，等价墓碑，最终从结果里剔除。

    这段实现故意与 store 里的版本链逻辑无关——如果它俩算出来一样，
    才能说明 AS OF 不是"自己跟自己对账"。
    """
    recs, _ = read_all(wal_path)
    committed = {}
    updates = {}
    for r in recs:
        if r["type"] == "COMMIT" and r["lsn"] <= lsn:
            committed[r["txn"]] = r["lsn"]           # 记下提交位置，排序要用
        elif r["type"] == "UPDATE":
            updates.setdefault(r["txn"], []).append(r)
    state = {}
    # 按提交顺序重放：先提交的先生效，后提交的才能覆盖它
    for tid, _clsn in sorted(committed.items(), key=lambda kv: kv[1]):
        for r in updates.get(tid, []):               # 同一事务内的 UPDATE 保持日志原序
            state[r["key"]] = r["new"]
    return {k: v for k, v in state.items() if v is not None}   # 剔除墓碑


def trace_rows(engine, lsns):
    """每个 LSN 点上引擎状态与手工推算状态是否一致，供证据表与报告引用。"""
    rows = []
    for lsn in lsns:
        auto = as_of_lsn(engine, lsn)
        manual = replay_manual(engine.wal_path, lsn)
        rows.append({"lsn": lsn, "engine": auto, "manual": manual,
                     "match": auto == manual})
    return rows
