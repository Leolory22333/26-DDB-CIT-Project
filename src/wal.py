# -*- coding: utf-8 -*-
"""预写日志（Write-Ahead Log，WAL）：记录格式、LSN 分配、CRC 校验与尾部截断检测。

设计要点（报告 3.4 节）：
1. 每行一条 JSON 记录，行尾带 CRC32 校验和。选文本而不是定长二进制头，
   是为了让证据可读——result.json 与 log.txt 里能直接贴日志原文，评审可肉眼核对。
2. LSN 全局单调递增，每写一条记录加一。LSN 是恢复排序、AS OF 回溯、CLR 去重的唯一依据，
   所以绝不能复用或跳号。
3. 记录类型只有 7 种，覆盖"事务开始 → 物理写 → 提交/回滚 → 检查点 → 补偿 → 结束"全生命周期。

一条 UPDATE 记录长这样（省略部分字段）：
    {"lsn":7,"type":"UPDATE","txn":2,"prev":4,"key":"acct:x","old":100,"new":40,"crc":...}
字段含义：
    lsn    本条记录的日志序号，全局唯一且单调递增
    type   BEGIN / UPDATE / COMMIT / ABORT / CKPT / CLR / END
    txn    所属事务号；CKPT 这类不属于某个事务的记录没有该字段
    prev   同一事务上一条记录的 LSN，撤销时按它逆序串联
    key    被修改的键
    old    修改前的值（撤销时要用；首次写入为 None）
    new    修改后的值（重做时要用；墓碑的 new 为 None）
    undo_of CLR 专属：被补偿的那条 UPDATE 的 LSN，重复恢复时靠它跳过已完成项
    active CKPT 专属：检查点时刻仍活跃的事务列表
    ts     COMMIT 专属：提交序号，也就是可见性比较用的 commit_ts

写入顺序约定（WAL-before-data）：先写 UPDATE，再写 COMMIT，COMMIT 记录 fsync 落盘之后
才把内存版本链上的版本"转正"。顺序反过来的话，崩溃后会出现一个日志里查不到、
却已经对别人可见的版本——这种状态恢复程序无法解释。
"""
import json
import os
import zlib

# 合法记录类型；decode 时用它挡住脏数据，避免恢复阶段拿到未知类型崩掉
TYPES = ("BEGIN", "UPDATE", "COMMIT", "ABORT", "CKPT", "CLR", "END")


def _crc(payload):
    """计算一条记录内容（不含 crc 字段）的 CRC32 校验和。

    先把字典按键排序再序列化，保证同样内容无论字段插入顺序如何都得到同一校验和；
    否则写入与读取时 key 顺序不同就会被误判为"日志损坏"。
    """
    return zlib.crc32(json.dumps(payload, sort_keys=True, ensure_ascii=False)
                      .encode("utf-8")) & 0xFFFFFFFF


def encode(rec):
    """把字典编码成一行文本记录：内容 + 重新计算出的 crc。

    先把调用方传来的 crc 去掉（防止带错值进来），算一遍再写回，最后序列化成 JSON 文本。
    """
    body = {k: v for k, v in rec.items() if k != "crc"}
    body["crc"] = _crc(body)
    return json.dumps(body, ensure_ascii=False, sort_keys=True)


def decode(line):
    """解析一行文本记录并校验完整性。

    三道检查，任何一道不过都抛异常：
      ① JSON 能否解析（掉电写一半时这里先失败）
      ② crc 是否与内容吻合（字符被破坏、截断时失败）
      ③ 必要字段是否齐全、type 是否合法（挡住脏数据进入恢复流程）
    """
    rec = json.loads(line)
    body = {k: v for k, v in rec.items() if k != "crc"}
    if _crc(body) != rec.get("crc"):
        raise ValueError("crc mismatch at lsn=%s" % rec.get("lsn"))
    if "lsn" not in rec or "type" not in rec:
        raise ValueError("bad record: %s" % line[:60])
    if rec["type"] not in TYPES:
        raise ValueError("unknown record type: %s" % rec["type"])
    return rec


def read_all(path):
    """顺序读整个日志，返回 (完整记录列表, 尾部残片字节数)。

    掉电时最可能损坏的恰好是"最后一条正在写的记录"，所以一旦解析失败就立刻停下，
    把已读到的完整记录交出去，同时算出剩余字节数。调用方（WAL.__init__）据此把文件
    截断到最后一条完整记录之后，避免下次追加从半条记录中间开始。

    truncated_bytes > 0 就是"日志尾部修复"发生的证据（单测 C9 断言残片为 40 字节）。
    """
    if not os.path.exists(path):
        return [], 0
    recs = []
    good = 0                       # 已确认完整的字节数，用来算残片长度
    with open(path, "rb") as f:
        data = f.read()
    offset = 0
    # keepends=True 保留行尾换行，才能按字节精确累计偏移
    for raw in data.splitlines(keepends=True):
        try:
            rec = decode(raw.decode("utf-8").strip())
        except Exception:
            break                  # 半条记录：停止解析，后面全部算残片
        recs.append(rec)
        offset += len(raw)
        good = offset
    return recs, len(data) - good


class WAL:
    """日志对象：持有文件句柄，对外只暴露"追加一条记录"与"刷盘"。

    构造时先读一遍已有日志把 LSN 接上（重启后不能从 0 重新编号），并顺手截掉尾部残片；
    之后以追加模式打开文件，保证不会覆盖历史记录。
    """

    def __init__(self, path, fsync=True):
        self.path = path
        self.fsync = fsync            # False 只用于性能对照实验（E4 的 nosync 组）
        recs, truncated = read_all(path)
        self.records = recs           # 内存里的完整记录，恢复与 AS OF 都读它
        self.last_lsn = recs[-1]["lsn"] if recs else 0
        if truncated:
            # 尾部残片：截断到上一条完整记录，否则后续追加会紧跟在半条记录后面
            size = os.path.getsize(path) - truncated
            with open(path, "r+b") as f:
                f.truncate(size)
        self._f = open(path, "ab")
        self._dirty = 0               # 自上次刷盘以来追加的条数，为 0 时 flush 直接返回

    def append(self, rtype, txn=None, **fields):
        """追加一条记录并返回分配的 LSN。

        只做三件事：分配 LSN、写进文件缓冲、同步内存记录表。
        注意这里只写进 Python 的文件缓冲，真正落盘靠 flush()——
        提交路径必须在转正版本之前显式 flush(hard=True)。
        """
        rec = {"lsn": self.last_lsn + 1, "type": rtype}
        if txn is not None:
            rec["txn"] = txn
        rec.update(fields)
        self._f.write((encode(rec) + "\n").encode("utf-8"))
        self._dirty += 1
        self.last_lsn = rec["lsn"]
        self.records.append(rec)
        return rec["lsn"]

    def flush(self, hard=None):
        """把缓冲刷到磁盘；hard=True 时再调用 os.fsync 等磁盘确认。

        hard 为 None 表示"按构造时的 fsync 开关走"：
        正常提交传 True，撤销阶段写 CLR 传 False（避免每一步都等磁盘）。
        """
        if self._dirty == 0:
            return
        self._f.flush()                                  # 交给操作系统
        if (self.fsync if hard is None else hard):
            os.fsync(self._f.fileno())                   # 等操作系统确认写入介质
        self._dirty = 0

    def close(self):
        """关闭前刷一次盘；异常吞掉，关闭阶段不该因为 IO 问题让进程崩。"""
        try:
            self.flush()
            self._f.close()
        except Exception:
            pass

    def truncate_after(self, lsn):
        """把日志截断到 lsn（含），用于检查点后的历史清理与测试复位。

        做法是重写文件只保留 lsn <= 目标 的记录，再以追加模式重新打开，
        同时同步内存记录表与 last_lsn，避免内存与文件不一致。
        """
        keep = [r for r in self.records if r["lsn"] <= lsn]
        with open(self.path, "wb") as f:
            for r in keep:
                f.write((encode(r) + "\n").encode("utf-8"))
        self.records = keep
        self.last_lsn = keep[-1]["lsn"] if keep else 0
        try:
            self._f.close()
        except Exception:
            pass
        self._f = open(self.path, "ab")


def summarize(records):
    """按事务聚合日志，返回 {txn: {begin, updates, commit, abort, clrs, end}}。

    恢复的分析阶段与实验判读都用它：一眼能看出某事务有没有 COMMIT、撤销过几条、
    是否已经写了 END。这里只汇总，不判断对错。
    """
    out = {}
    for r in records:
        t = r.get("txn")
        if t is None:              # CKPT 之类不属于具体事务的记录直接跳过
            continue
        e = out.setdefault(t, {"begin": None, "updates": [], "commit": None,
                               "abort": None, "clrs": [], "end": None})
        kind = r["type"]
        if kind == "BEGIN":
            e["begin"] = r["lsn"]
        elif kind == "UPDATE":
            e["updates"].append(r["lsn"])
        elif kind == "COMMIT":
            e["commit"] = r["lsn"]
        elif kind == "ABORT":
            e["abort"] = r["lsn"]
        elif kind == "CLR":
            e["clrs"].append(r["lsn"])
        elif kind == "END":
            e["end"] = r["lsn"]
    return out
