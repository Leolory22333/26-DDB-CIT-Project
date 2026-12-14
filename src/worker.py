# -*- coding: utf-8 -*-
"""崩溃注入工作进程：按指定崩溃点在真实进程里硬退出，模拟 kill -9。

用法：
    python -m src.worker --db <目录> --scenario crash_matrix --die-at <点名> [--die-after N]
    python -m src.worker --db <目录> --recover --die-at redo_step --die-after 2

退出码 9 表示"按计划崩溃"；0 表示正常跑完。

为什么要单独起进程：崩溃必须是真的进程消失，不能靠抛异常模拟。
抛异常时 Python 会执行 finally、刷缓冲、关文件——这些在真实掉电里统统不会发生，
测出来的恢复行为会"好得离谱"。用 os._exit(9) 跳过所有清理，才与 kill -9 / 断电等价。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.engine import Engine, new_engine        # noqa: E402
from src import workload                          # noqa: E402


class Killer:
    """第 N 次到达某个崩溃点时硬退出：不捕获、不清缓冲、不写结束标记。

    count 计数是必要的：撤销阶段每条 CLR 都会经过 undo_clr 钩子，
    想"崩在第 2 条 CLR 之后"就得数到第 2 次，否则只能崩在第一条上（实验三要的正是第二条）。
    """

    def __init__(self, point, after=1):
        self.point = point
        self.after = after
        self.count = 0

    def __call__(self, name):
        if name != self.point:
            return
        self.count += 1
        if self.count >= self.after:
            sys.stdout.flush()               # 先把已打印的日志留在屏幕上，再硬退
            os._exit(9)                      # 不经 atexit、不刷文件缓冲、不写 END


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)                  # 库目录
    ap.add_argument("--scenario", default="crash_matrix")   # 崩溃矩阵 / bank
    ap.add_argument("--die-at", default=None)               # 崩溃点名字，见 engine 里的钩子
    ap.add_argument("--die-after", type=int, default=1)     # 第几次到达该点时动手
    ap.add_argument("--recover", action="store_true")       # 只跑恢复（用于"撤销中再崩"）
    ap.add_argument("--fresh", action="store_true")         # 重开干净库（删 WAL 与检查点）
    ap.add_argument("--no-fsync", action="store_true")      # 关掉 fsync，做性能对照
    args = ap.parse_args()

    killer = Killer(args.die_at, args.die_after) if args.die_at else None
    if args.recover:
        # 只恢复：不造新数据，直接对着崩溃后的现场跑 recover()
        # 注意这里用 Engine 而非 new_engine——fresh 会把现场清掉，那就白崩了
        e = Engine(args.db, fsync=not args.no_fsync, on_crash=killer)
        e.recover()
        e.close()
        return

    e = new_engine(args.db, fresh=args.fresh, fsync=not args.no_fsync, on_crash=killer)
    if args.scenario == "crash_matrix":
        workload.scen_crash_matrix(e)
    elif args.scenario == "bank":
        workload.build_bank(e, rounds=20)
    e.close()


if __name__ == "__main__":
    main()
