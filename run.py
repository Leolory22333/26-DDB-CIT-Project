# -*- coding: utf-8 -*-
"""命令行入口：一键演示、单元测试、五组实验、恢复轨迹导出。

    python run.py --demo        3 个事务 + 一次崩溃 + 恢复，打印版本链与 WAL 轨迹
    python run.py --test        跑单元测试
    python run.py --exp 1..5    单跑一组实验（evidence/ 下对应目录）
    python run.py --all         五组实验全跑 + 出图
"""
import argparse
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.engine import Engine, new_engine            # noqa: E402
from src import workload, experiments                # noqa: E402
from src.wal import read_all                         # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))


def show_chain(engine):
    out = []
    for key, chain in engine.store.chains.items():
        parts = []
        for v in chain:
            parts.append("v%d(%s,commit=%s,lsn=%s)"
                         % (v.ver, "墓碑" if v.tomb else v.value, v.commit_ts, v.commit_lsn))
        out.append("  %s: %s" % (key, " -> ".join(parts)))
    return "\n".join(out) if out else "  （空）"


def demo():
    db = os.path.join(ROOT, "_demo")
    shutil.rmtree(db, ignore_errors=True)
    e = new_engine(db)
    print("== 事务 ==")
    t1 = e.begin("SI")
    e.write(t1, "acct:x", 100)
    e.write(t1, "acct:y", 100)
    print("T%d 提交：%s" % (t1.tid, e.commit(t1)))
    t2 = e.begin("SI")
    x = e.read(t2, "acct:x")
    y = e.read(t2, "acct:y")
    e.write(t2, "acct:x", x - 60)
    print("T%d 读到 x=%s y=%s，写 x=%s" % (t2.tid, x, y, x - 60))
    print("T%d 提交：%s" % (t2.tid, e.commit(t2)))
    t3 = e.begin("SI")
    e.write(t3, "acct:y", 40)
    e.delete(t3, "tmp:0")
    print("T%d 未提交就崩溃" % t3.tid)
    print("== 崩溃前版本链 ==")
    print(show_chain(e))
    e.close()

    print("== 恢复 ==")
    e2 = Engine(db)
    rep = e2.recover()
    print("分析 %.3f ms / 重做 %.3f ms / 撤销 %.3f ms，重做 %d 条、撤销 %d 条"
          % (rep["analysis_ms"], rep["redo_ms"], rep["undo_ms"], rep["redone"], rep["undone"]))
    print("恢复后状态：%s" % rep["state"])
    print(show_chain(e2))
    print("== WAL（前 40 条）==")
    for r in e2.wal.records[:40]:
        print("  lsn=%-3s %-7s txn=%-3s %s" % (r["lsn"], r["type"], r.get("txn", "-"),
                                              {k: v for k, v in r.items()
                                               if k in ("key", "new", "undo_of", "ts")}))
    recs, trunc = read_all(e2.wal_path)
    print("读到 %d 条完整记录，尾部残片 %d 字节" % (len(recs), trunc))
    e2.close()


def run_tests():
    rc = subprocess.call([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                         cwd=ROOT)
    return rc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--exp", default=None)
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    if args.demo:
        demo()
        return
    if args.test:
        sys.exit(run_tests())
    if args.all:
        outs = experiments.run_all()
        from src import figures
        figures.make_all(outs)
        print("全部实验完成；结果与图见 evidence/ 与 docs/figures/")
        return
    if args.exp:
        mapping = {"1": experiments.exp1_crash_points, "2": experiments.exp2_skew,
                   "3": experiments.exp3_undo_crash, "4": experiments.exp4_cost,
                   "5": experiments.exp5_asof}
        names = {"1": "E1_崩溃点枚举", "2": "E2_写偏差复现与修复", "3": "E3_撤销中再崩溃",
                 "4": "E4_提交与恢复开销", "5": "E5_时间旅行对拍"}
        fn = mapping[args.exp]
        log = experiments.Log(names[args.exp])
        r = fn(log)
        experiments.write_evidence(names[args.exp], "python run.py --exp %s" % args.exp, log, r)
        print("pass=%s" % r["pass"])
        return
    ap.print_help()


if __name__ == "__main__":
    main()
