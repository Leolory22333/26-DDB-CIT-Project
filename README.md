# 基于 MVCC 与 WAL 的事务型存储引擎

分布式数据库开发课程大作业 · 方向三「事务型存储：MVCC 与 WAL 恢复」

单人实现的多版本存储引擎：版本链 + 墓碑、读已提交/快照隔离两种语义、带 LSN 与 CRC32 的
WAL、检查点、ARIES 风格的三阶段崩溃恢复（含 CLR 补偿与恢复可重入）、AS OF 时间旅行。
全部依赖仅 Python 3.10+ 标准库；实验与绘图额外使用 matplotlib。

## 一键运行

```bash
python run.py --demo      # 演示：造历史 → 打印版本链 / WAL 摘录 / 快照读 / 恢复统计
python run.py --test      # 9 个单元测试（可见性、隔离、写冲突、墓碑、日志截断、恢复幂等、AS OF 对拍）
python run.py --exp 1     # 单跑某组实验，1..5
python run.py --all       # 依次跑 E1–E5，写 evidence/ 并重绘 docs/figures/
```

## 目录

```
run.py              命令行入口（--demo/--test/--exp N/--all）
src/wal.py          WAL 编码、CRC32 校验、尾部残片检测
src/store.py        Version / MVCCStore：版本链、墓碑、快照可见性、转储与加载
src/engine.py       Tx / Engine：BEGIN、读写、提交、检查点、三阶段恢复
src/workload.py     实验场景：崩溃点矩阵、写偏差三变体、账本历史
src/worker.py       崩溃注入子进程（os._exit(9) 模拟 kill -9）
src/timetravel.py   AS OF 查询与「只读日志手工推算」的独立实现（对拍用）
src/experiments.py  E1–E5 五组实验与 evidence 落盘
src/figures.py      九张插图（220 dpi，按 15 cm 宽设计）
tests/test_engine.py 单元测试
evidence/E*/       每个实验的命令、原始输出、结构化结果、清单与时间戳
docs/figures/      报告插图
```

## 关键设计

- **版本链**：每次写入追加一个 `Version(key, ver, value, tomb, xmin, xmax, commit_ts, commit_lsn, xmax_ts)`。
  删除不物理抹除，而是写墓碑版本，旧快照因此仍能读到历史值。
- **可见性判定**：`commit_ts <= S 且（xmax 为空 或 xmax_ts > S）`。未提交版本先以 `commit_ts=None`
  挂进链上，对其它事务不可见；提交时 `promote` 打上提交序号。
- **两种隔离级别**：RC 每条语句取当时的 `seq` 作快照；SI 在 BEGIN 时固定快照序列，语句内可重复读。
  SER 在 SI 之上加读集冲突检测；`select_for_update` 提供显式加锁读。
- **WAL**：每行一条 JSON + 尾部 CRC32，类型 BEGIN/UPDATE/COMMIT/ABORT/CKPT/CLR/END。
  读取时遇到 CRC 不符即视为掉电造成的半条记录，截断到上一条完整记录并返回残片字节数。
- **提交顺序**：冲突检查 → 写 COMMIT → fsync → 版本转正 → END。任一步崩溃都由恢复收敛：
  有 COMMIT 就重做，没有就撤销。
- **恢复**：⓪先消化转储里已落盘的 CLR（被补偿过的未提交版本先清掉）→ ①分析（重放检查点后的事务表，
  得到提交集与活动集）→ ②重做（只重放已提交事务的 UPDATE，按提交序重放，用 COMMIT 记录的 LSN
  标记 commit_lsn）→ ③撤销（活动事务按 LSN 逆序逐条补偿，写 CLR 并用 `undo_of` 去重）。
  重做与撤销都保证可重复执行：重复恢复不会多写 CLR，也不会重复生成版本。

## 实验

| 编号 | 内容 | 结论 |
| --- | --- | --- |
| E1 | 七个崩溃点（提交前/提交后/应用后/检查点记录后/检查点转储后/重做中/撤销中）| 7/7 通过，无半提交，恢复 2.1–3.3 ms |
| E2 | 写偏差：SI 复现破坏，SER 与显式加锁修复 | SI 终态 x+y=80（<100），SER/加锁均为 140 |
| E3 | 撤销过程中再崩溃 | CLR 1→2、无重复 undo_of、第二次恢复终态一致 |
| E4 | 提交延迟与恢复规模 | fsync 开 p50 0.62 ms / p99 1.33 ms；88000 条日志恢复 3.9 s |
| E5 | AS OF 与手工推算对拍 | 13 个 LSN 点、51 次键值比对全部一致 |

每组实验的命令、原始输出、结构化结果与时间戳都在 `evidence/E*/`，报告中的每个数字都能追溯到对应文件。

## 环境

Python 3.10+，无第三方运行时依赖；`pip install matplotlib` 仅用于重新绘图。

## AI 使用说明

见 `AI_USAGE.md`。
