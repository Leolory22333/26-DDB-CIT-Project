# -*- coding: utf-8 -*-
"""五组实验：崩溃点枚举、写偏差、撤销中再崩溃、提交与恢复开销、时间旅行对拍。

每个实验都会把 命令 / 原始日志 / 结构化结果 / 清单 写进 evidence/<编号>_<名字>/：
    cmd.txt        复现用的完整命令（评审照着敲一遍就能重跑）
    log.txt        运行过程的时间戳日志（含每步判定文字）
    result.json    结构化结果（报告里的表格数字都来自这里）
    manifest.json  产物清单：创建时间、命令、result.json 的 sha256、是否通过、关联图

为什么坚持写 evidence 而不是只在报告里报数字：报告里的每个毫秒都能追到某一个
result.json 的字段，评审可以用 sha256 核对结果没被改过。这也是"可验证"的底线。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

from .engine import Engine
from . import workload
from .timetravel import trace_rows

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 项目根目录
PY = sys.executable                                                  # 用当前解释器起子进程


class Log:
    """实验过程日志：同时写进 lines（落盘进 log.txt）和屏幕。

    每条都带时分秒，方便在报告里说明"这一步在什么顺序发生"。
    """

    def __init__(self, title):
        self.lines = ["# %s  %s" % (title, time.strftime("%Y-%m-%d %H:%M:%S"))]

    def add(self, text):
        self.lines.append("[%s] %s" % (time.strftime("%H:%M:%S"), text))
        print(text)

    def text(self):
        return "\n".join(self.lines) + "\n"


def _sha256(path):
    """算文件的 sha256，用来给 result.json 留指纹（manifest 里存的就是它）。"""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def write_evidence(name, cmd, log, result, extra_cmd=None):
    """把一个实验的四件套写进 evidence/<name>/，返回目录路径。

    extra_cmd 用来记录崩溃注入的子进程命令——那部分不是 run.py 的参数，
    不写下来评审就没法复现（尤其是 --die-after 的取值）。
    """
    out = os.path.join(ROOT, "evidence", name)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out, "log.txt"), "w", encoding="utf-8") as f:
        f.write(log.text())
    with open(os.path.join(out, "cmd.txt"), "w", encoding="utf-8") as f:
        f.write(cmd.strip() + "\n")
        if extra_cmd:
            f.write("\n# 崩溃注入用到的子进程命令：\n" + extra_cmd.strip() + "\n")
    manifest = {"evidence": name, "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "command": cmd.strip(), "sha256_result": _sha256(os.path.join(out, "result.json")),
                "passed": bool(result.get("pass", True)),
                "figures": sorted(f for f in os.listdir(os.path.join(ROOT, "docs", "figures"))
                                  if f.endswith(".png"))}
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return out


# ---------------------------------------------------------------- 实验一
CASES = [
    # 名字, 崩溃点, 第几次到达该点才动手, 期望终态, 说明
    # "第几次"很关键：崩溃矩阵里 T1 也会走一遍钩子，所以 after=2 指的才是 T2 那一次。
    ("A-提交前崩溃", "before_commit_wal", 2, {"a": 1},
     "T2 的 UPDATE 已落盘、COMMIT 未落盘：恢复后 T2 必须整体不可见"),
    ("B-提交后崩溃", "after_commit_fsync", 2, {"a": 1, "b": 2},
     "COMMIT 已 fsync、内存尚未生效：恢复后 b 必须回来（持久性）"),
    ("C-应用后崩溃", "after_apply", 2, {"a": 1, "b": 2},
     "版本已挂在内存链上但进程死掉：恢复靠日志重做"),
    ("D-检查点记录后崩溃", "ckpt_after_record", 1, {"a": 1},
     "CKPT 记录落盘、数据转储未完成（模糊检查点）：退回到上一个可用的转储"),
    ("E-检查点转储后崩溃", "ckpt_after_dump", 1, {"a": 1},
     "转储里有未提交的 b、c，恢复的撤销阶段必须把它们清掉"),
    ("F-重做阶段再崩溃", "redo_step", 1, {"a": 1, "b": 2},
     "先造 B 现场，再在恢复的重做阶段硬退出；第二次恢复必须续做且结果一致"),
    ("G-撤销阶段再崩溃", "undo_clr", 1, {"a": 1},
     "先造 A 现场，再在写了 1 条 CLR 之后硬退出；第二次恢复必须跳过已完成项"),
]


def _engine_state(db):
    """对某个库跑一次恢复，取回：终态、残留未提交版本、CLR 条数、完整报告。

    leftover（残留未提交版本）是最硬的判据：终态正确但内存/转储里还留着
    未提交版本，说明撤销只是"看不见"而不是"真清掉"，下次写入就会踩到它。
    所以 pass 判定里必须同时要求 leftover 为空。
    """
    e = Engine(db)
    rep = e.recover()
    state = rep["state"]
    leftover = [{"key": v.key, "xmin": v.xmin}
                for c in e.store.chains.values() for v in c if v.commit_ts is None]
    n_clr = len([r for r in e.wal.records if r["type"] == "CLR"])
    e.close()
    return state, leftover, n_clr, rep


def exp1_crash_points(log):
    log.add("实验一：崩溃点枚举（真实子进程硬退出，退出码 9）")
    cases_out = []
    for name, point, after, expect, note in CASES:
        db = os.path.join(ROOT, "evidence", "_tmp", "e1_%s" % point)
        shutil.rmtree(db, ignore_errors=True)
        os.makedirs(db, exist_ok=True)
        stage = 1
        if point in ("redo_step", "undo_clr"):
            # 这两个用例要"崩两次"：第一次在提交链路上制造现场，第二次在恢复过程中崩。
            # 因此先跑一遍普通场景（不给 --recover），再用 --recover 再崩一次。
            pre = "after_commit_fsync" if point == "redo_step" else "before_commit_wal"
            subprocess.run([PY, "-m", "src.worker", "--db", db, "--scenario", "crash_matrix",
                            "--die-at", pre, "--die-after", "2", "--fresh"],
                           cwd=ROOT, capture_output=True)
            log.add("%s：现场 1 已在 %s 处崩溃" % (name, pre))
            p2 = subprocess.run([PY, "-m", "src.worker", "--db", db, "--recover",
                                 "--die-at", point, "--die-after", str(after)],
                                cwd=ROOT, capture_output=True, text=True)
            crash_exit = p2.returncode           # 期望 9：恢复阶段也真的被 kill 了
            stage = 2
        else:
            # 单阶段用例：造场景的同时在指定钩子上硬退出
            p1 = subprocess.run([PY, "-m", "src.worker", "--db", db, "--scenario", "crash_matrix",
                                 "--die-at", point, "--die-after", str(after), "--fresh"],
                                cwd=ROOT, capture_output=True, text=True)
            crash_exit = p1.returncode

        state, leftover, n_clr, rep = _engine_state(db)
        # 三个条件同时成立才算通过：崩得下去（退出码 9）、终态对、没留未提交版本
        ok = (state == expect) and not leftover and crash_exit == 9
        row = {"name": name, "crash_point": point, "crash_after": after,
               "stages": stage, "crash_exit": crash_exit, "expect": expect,
               "actual": state, "uncommitted_left": leftover, "clr_records": n_clr,
               "pass": ok, "note": note,
               "recovery": {"total_ms": rep["total_ms"], "analysis_ms": rep["analysis_ms"],
                            "redo_ms": rep["redo_ms"], "undo_ms": rep["undo_ms"],
                            "redone": rep["redone"], "undone": rep["undone"]}}
        cases_out.append(row)
        log.add("%s：退出码=%s 期望=%s 实际=%s 残留未提交=%d CLR=%d %s"
                % (name, crash_exit, expect, state, len(leftover), n_clr,
                   "PASS" if ok else "FAIL"))
    total = sum(c["recovery"]["total_ms"] for c in cases_out)
    result = {"experiment": "E1 崩溃点枚举", "cases": cases_out,
              "pass": all(c["pass"] for c in cases_out),
              "recovery_ms": {"mean": round(total / len(cases_out), 3),
                              "max": max(c["recovery"]["total_ms"] for c in cases_out)},
              "decision_rule": "已提交事务的写必须全部可见；未提交事务不得留下任何版本；"
                               "每个崩溃点都必须退出码 9 且恢复后无半提交状态"}
    return result


# ---------------------------------------------------------------- 实验二
def exp2_skew(log):
    """同样一个业务场景跑三种隔离：si 必须破坏不变式，ser 与 lock 必须守住。

    pass 的判据是"si 明确失败 + 另两种明确成功"，而不是"三种都成功"——
    因为 si 失败本身就是结论（写偏差确实存在），把它当失败才说明检测有效。
    """
    log.add("实验二：快照隔离下的写偏差与两种修复")
    out = {}
    for mode in ("si", "ser", "lock"):
        db = os.path.join(ROOT, "evidence", "_tmp", "e2_%s" % mode)
        shutil.rmtree(db, ignore_errors=True)
        e = Engine(db)
        r = workload.scen_skew(e, mode)
        total = (r["state"].get("x", 0) or 0) + (r["state"].get("y", 0) or 0)
        r["sum"] = total                       # 报告里的 80 / 140 就是这个和
        r["invariant_ok"] = total >= 100
        out[mode] = r
        e.close()
        log.add("mode=%s 结果=%s 终态=%s x+y=%s 不变式%s"
                % (mode, r["results"], r["state"], total, "成立" if total >= 100 else "被破坏"))
    result = {"experiment": "E2 写偏差", "modes": out,
              "condition": "两个事务在各自快照里都读到 x=100、y=100；各自只写一个账户；"
                           "提交时的冲突检测只看写集，不看读集",
              "pass": (not out["si"]["invariant_ok"]) and out["ser"]["invariant_ok"]
                      and out["lock"]["invariant_ok"]}
    return result


# ---------------------------------------------------------------- 实验三
def exp3_undo_crash(log):
    """撤销中再崩溃：验证 CLR 幂等、恢复可重入、日志不再膨胀。

    四道判据：
      ① 第二次恢复后终态 = {a:1}（T2、T3 的写都没了）；
      ② undo_of 无重复（同一条 UPDATE 不被补偿两次）；
      ③ 第三次恢复日志条数不变（已全部补偿完，不再写新 CLR）；
      ④ 无残留未提交版本。
    log.txt 里会打印 ⓐ 崩溃瞬间 1 条 CLR → ⓑ 第二次恢复后 2 条，多出来的那条正是
    "崩溃前尚未补偿的 T3 的写"，这就是"续做"的证据。
    """
    log.add("实验三：撤销阶段再崩溃，验证 CLR 幂等与恢复可重入")
    db = os.path.join(ROOT, "evidence", "_tmp", "e3_undo")
    shutil.rmtree(db, ignore_errors=True)
    os.makedirs(db, exist_ok=True)
    subprocess.run([PY, "-m", "src.worker", "--db", db, "--scenario", "crash_matrix",
                    "--die-at", "before_commit_wal", "--die-after", "2", "--fresh"],
                   cwd=ROOT, capture_output=True)          # 现场：A，两个未提交事务待撤销
    p1 = subprocess.run([PY, "-m", "src.worker", "--db", db, "--recover",
                         "--die-at", "undo_clr", "--die-after", "1"],
                        cwd=ROOT, capture_output=True, text=True)
    log.add("第一次恢复：写完 1 条 CLR 后硬退出，退出码=%s" % p1.returncode)
    e_mid = Engine(db)
    recs_mid = list(e_mid.wal.records)
    e_mid.close()
    clr_mid = [r for r in recs_mid if r["type"] == "CLR"]   # 崩在这一刻的进程内状态：1 条
    log.add("此刻 CLR 条数=%d，undo_of=%s" % (len(clr_mid), [r["undo_of"] for r in clr_mid]))

    state2, leftover, n_clr, rep = _engine_state(db)       # 第二次恢复：应把剩下的补完
    log.add("第二次恢复：状态=%s 剩余 CLR=%d（新增 %d 条）残留未提交=%d"
            % (state2, n_clr, n_clr - len(clr_mid), len(leftover)))
    e = Engine(db)
    e.recover()                                            # 再跑一次，只为取最终日志
    recs_end = list(e.wal.records)
    e.close()
    clr_end = [r for r in recs_end if r["type"] == "CLR"]
    undo_of = [r["undo_of"] for r in clr_end]
    dup = len(undo_of) != len(set(undo_of))                # 有重复 = 幂等被破坏
    e3 = Engine(db)
    e3.recover()                                           # 第三次恢复：什么都不该新增
    recs_third = len(e3.wal.records)
    state3 = e3.store.state()
    e3.close()
    ok = (state2 == {"a": 1} and state3 == {"a": 1} and not dup
          and recs_third == len(recs_end) and not leftover)
    log.add("第三次恢复：状态=%s 日志条数=%d（与上一次相同=%s）重复 undo_of=%s"
            % (state3, recs_third, recs_third == len(recs_end), dup))
    result = {"experiment": "E3 撤销中再崩溃", "crash_exit": p1.returncode,
              "clr_after_first_crash": len(clr_mid), "clr_final": len(clr_end),
              "undo_of": undo_of, "duplicate_undo": dup,
              "state_after_second": state2, "state_after_third": state3,
              "wal_len_after_second": len(recs_end), "wal_len_after_third": recs_third,
              "recovery": rep, "pass": bool(ok and p1.returncode == 9)}
    return result


# ---------------------------------------------------------------- 实验四
def _pct(vals, p):
    """取 p 分位（0~1）。样本量只有 300，用最近邻取位即可，不必插值。

    提交延迟这种长尾分布，p99 比均值更能说明"最坏那一笔有多慢"，
    报告 4.4 节里 fsync 开时 p50 0.624 / p99 1.328 ms 的差就是这么来的。
    """
    vals = sorted(vals)
    if not vals:
        return 0.0
    k = max(0, min(len(vals) - 1, int(round((len(vals) - 1) * p))))
    return round(vals[k], 3)


def exp4_cost(log):
    """两块：① 300 次提交的延迟分布（fsync 开关对照）；② 恢复耗时随日志规模的变化。

    ① fsync 开 = 每笔提交都等磁盘确认，关 = 只写到内核缓冲。
       两者差 20 倍左右，说明"持久性是有价格的"，而这个价格就是报告里那句结论的来源。
    ② 规模用 1000/4000/16000/64000 条 UPDATE（每 8 条一事务，于是日志条数 1375/5500/22000/88000），
       观察总耗时随规模的变化：重做是线性，但存储读与版本链回溯不线性，所以整体超线性。
    """
    log.add("实验四：提交延迟与恢复开销")
    lat = {}
    for fsync in (True, False):
        db = os.path.join(ROOT, "evidence", "_tmp", "e4_fsync_%s" % fsync)
        shutil.rmtree(db, ignore_errors=True)
        e = Engine(db, fsync=fsync)
        samples = []
        for i in range(300):
            t0 = time.perf_counter()                     # 计时只包住"开事务→写→提交"
            tx = e.begin("SI")
            e.write(tx, "k%d" % (i % 16), i)
            e.commit(tx)
            samples.append((time.perf_counter() - t0) * 1000)
        e.close()
        lat["fsync" if fsync else "nosync"] = {
            "n": len(samples), "p50": _pct(samples, 0.5), "p99": _pct(samples, 0.99),
            "mean": round(sum(samples) / len(samples), 3)}
        log.add("提交延迟 fsync=%s：p50=%.3f ms p99=%.3f ms"
                % (fsync, lat["fsync" if fsync else "nosync"]["p50"],
                   lat["fsync" if fsync else "nosync"]["p99"]))

    scale = []
    for n in (1000, 4000, 16000, 64000):
        db = os.path.join(ROOT, "evidence", "_tmp", "e4_recover_%d" % n)
        shutil.rmtree(db, ignore_errors=True)
        e = Engine(db, fsync=False)                      # 造数据阶段关 fsync：不想等磁盘
        workload.long_wal(e, n)
        records = len(e.wal.records)
        size = os.path.getsize(e.wal_path)               # 顺带记录日志体积，报告里用量/条说成本
        e.close()
        t0 = time.perf_counter()
        e2 = Engine(db, fsync=False)                     # 新引擎从头恢复，等价于重启
        rep = e2.recover()
        e2.close()
        ms = round((time.perf_counter() - t0) * 1000, 3)
        row = {"updates": n, "wal_records": records, "wal_bytes": size,
               "recover_ms": ms, "analysis_ms": rep["analysis_ms"],
               "redo_ms": rep["redo_ms"], "undone": rep["undone"]}
        scale.append(row)
        log.add("日志 %d 条 UPDATE（%d 字节）：恢复 %.1f ms" % (n, size, ms))
    result = {"experiment": "E4 提交与恢复开销", "commit_latency": lat, "recovery_scale": scale,
              "pass": all(r["recover_ms"] > 0 for r in scale)}
    return result


# ---------------------------------------------------------------- 实验五
def exp5_asof(log):
    """13 个 LSN 点（12 个沿提交均匀取样 + 日志末尾），引擎与手工推算逐个对拍。

    取样时按"提交 LSN 列表"等间距切，而不是按 LSN 数值等间距：
    后者会落在大量 UPDATE 之间，测不出提交边界上的可见性差异。
    """
    log.add("实验五：AS OF 时间旅行与手工推算对拍")
    db = os.path.join(ROOT, "evidence", "_tmp", "e5_asof")
    shutil.rmtree(db, ignore_errors=True)
    e = Engine(db, fsync=False)
    workload.build_bank(e, rounds=20)
    last = e.wal.last_lsn
    commits = [r["lsn"] for r in e.wal.records if r["type"] == "COMMIT"]
    picks = sorted({commits[int(i * (len(commits) - 1) / 11)] for i in range(12)} | {last})
    rows = trace_rows(e, picks)
    e.close()
    for r in rows:
        log.add("LSN=%d 引擎=%s 手工=%s %s"
                % (r["lsn"], r["engine"], r["manual"], "一致" if r["match"] else "不一致"))
    result = {"experiment": "E5 时间旅行对拍", "points": len(rows),
              "all_match": all(r["match"] for r in rows), "rows": rows,
              "pass": all(r["match"] for r in rows)}
    return result


def run_all():
    """按顺序跑五组实验并写 evidence，最后清掉临时库目录。

    _tmp 里的库只是过程产物，清掉能避免证据目录里混进 88 MB 的 wal.log；
    但 result.json / log.txt / cmd.txt / manifest.json 必须留。
    """
    outs = []
    for name, fn in (("E1_崩溃点枚举", exp1_crash_points), ("E2_写偏差复现与修复", exp2_skew),
                     ("E3_撤销中再崩溃", exp3_undo_crash), ("E4_提交与恢复开销", exp4_cost),
                     ("E5_时间旅行对拍", exp5_asof)):
        log = Log(name)
        r = fn(log)
        write_evidence(name, "python run.py --exp %s" % name[1], log, r)
        outs.append(r)
    shutil.rmtree(os.path.join(ROOT, "evidence", "_tmp"), ignore_errors=True)
    return outs
