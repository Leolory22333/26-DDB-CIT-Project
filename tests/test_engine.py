# -*- coding: utf-8 -*-
"""单元测试：可见性、隔离语义、写冲突、墓碑、WAL 截断、恢复幂等、AS OF 对拍。"""
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.engine import Engine, new_engine        # noqa: E402
from src.wal import read_all                     # noqa: E402
from src.timetravel import replay_manual          # noqa: E402
from src import workload                          # noqa: E402

TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")


def fresh(name):
    db = os.path.join(TMP, name)
    shutil.rmtree(db, ignore_errors=True)
    os.makedirs(db, exist_ok=True)
    return db


class TestMVCC(unittest.TestCase):
    def setUp(self):
        self.db = fresh(self._testMethodName)

    def tearDown(self):
        shutil.rmtree(self.db, ignore_errors=True)

    def test_snapshot_isolation_repeatable_read(self):
        e = Engine(self.db, fsync=False)
        t0 = e.begin("SI")
        e.write(t0, "k", 1)
        e.commit(t0)
        t1 = e.begin("SI")
        first = e.read(t1, "k")
        t2 = e.begin("SI")
        e.write(t2, "k", 2)
        e.commit(t2)
        second = e.read(t1, "k")          # 快照不变：仍读到 1
        self.assertEqual((first, second), (1, 1))
        t3 = e.begin("SI")
        self.assertEqual(e.read(t3, "k"), 2)
        e.close()

    def test_read_committed_sees_new_value(self):
        e = Engine(self.db, fsync=False)
        t0 = e.begin("SI")
        e.write(t0, "k", 1)
        e.commit(t0)
        t1 = e.begin("RC")
        self.assertEqual(e.read(t1, "k"), 1)
        t2 = e.begin("SI")
        e.write(t2, "k", 2)
        e.commit(t2)
        self.assertEqual(e.read(t1, "k"), 2)   # 读已提交：语句级快照
        e.close()

    def test_uncommitted_invisible(self):
        e = Engine(self.db, fsync=False)
        t1 = e.begin("SI")
        e.write(t1, "k", 1)
        t2 = e.begin("SI")
        self.assertIsNone(e.read(t2, "k"))
        e.commit(t1)
        t3 = e.begin("SI")
        self.assertEqual(e.read(t3, "k"), 1)
        e.close()

    def test_delete_is_tombstone(self):
        e = Engine(self.db, fsync=False)
        t1 = e.begin("SI")
        e.write(t1, "k", 1)
        e.commit(t1)
        t2 = e.begin("SI")
        e.delete(t2, "k")
        e.commit(t2)
        t3 = e.begin("SI")
        self.assertIsNone(e.read(t3, "k"))
        t_old = 1
        self.assertEqual(e.store.state(t_old), {"k": 1})   # 旧快照仍能看到历史版本
        e.close()

    def test_write_write_conflict_aborts(self):
        e = Engine(self.db, fsync=False)
        t1 = e.begin("SI")
        t2 = e.begin("SI")
        e.write(t1, "k", 1)
        e.write(t2, "k", 2)
        e.commit(t1)
        with self.assertRaises(Exception):
            e.commit(t2)
        self.assertEqual(e.store.state(), {"k": 1})
        e.close()

    def test_write_skew_si_vs_ser(self):
        e = Engine(self.db, fsync=False)
        si = workload.scen_skew(e, "si")
        self.assertEqual(si["state"], {"x": 40, "y": 40})   # 80 < 100，不变式被破坏
        e.close()
        db2 = fresh(self._testMethodName + "_ser")
        e2 = Engine(db2, fsync=False)
        ser = workload.scen_skew(e2, "ser")
        self.assertGreaterEqual(sum(ser["state"].values()), 100)
        e2.close()
        shutil.rmtree(db2, ignore_errors=True)


class TestWALAndRecovery(unittest.TestCase):
    def setUp(self):
        self.db = fresh(self._testMethodName)

    def tearDown(self):
        shutil.rmtree(self.db, ignore_errors=True)

    def test_torn_tail_is_truncated(self):
        e = Engine(self.db, fsync=False)
        t = e.begin("SI")
        e.write(t, "k", 1)
        e.commit(t)
        e.close()
        # 手工在日志尾部追加半条记录，模拟掉电写一半
        with open(os.path.join(self.db, "wal.log"), "a", encoding="utf-8") as f:
            f.write('{"lsn":99,"type":"UPDATE","txn":1,"key":"k","new":2,"cr')
        recs, truncated = read_all(os.path.join(self.db, "wal.log"))
        self.assertGreater(truncated, 0)
        e2 = Engine(self.db, fsync=False)
        rep = e2.recover()
        self.assertEqual(rep["state"], {"k": 1})
        e2.close()
        recs2, trunc2 = read_all(os.path.join(self.db, "wal.log"))
        self.assertEqual(trunc2, 0)

    def test_recovery_is_idempotent(self):
        e = new_engine(self.db, fsync=False)
        workload.scen_crash_matrix(e)
        e.close()
        e1 = Engine(self.db, fsync=False)
        r1 = e1.recover()
        n1 = len(e1.wal.records)
        e1.close()
        e2 = Engine(self.db, fsync=False)
        r2 = e2.recover()
        n2 = len(e2.wal.records)
        e2.close()
        # 重做从同一份检查点镜像重新执行，条数相同属正常；
        # 幂等性的判据是：终态一致、未提交版本不重复生成、第二次不再产生 CLR
        self.assertEqual(r1["state"], r2["state"])
        self.assertEqual(n1, n2)
        self.assertEqual(r2["redone"], r1["redone"])
        self.assertEqual(r2["undone"], 0)
        self.assertEqual(r2["stats"]["versions"], r1["stats"]["versions"])

    def test_asof_matches_manual(self):
        e = Engine(self.db, fsync=False)
        workload.build_bank(e, rounds=6)
        last = e.wal.last_lsn
        commits = [r["lsn"] for r in e.wal.records if r["type"] == "COMMIT"]
        for lsn in [commits[0], commits[len(commits) // 2], last]:
            self.assertEqual(e.store.state_at_lsn(lsn),
                             replay_manual(e.wal_path, lsn))
        e.close()


if __name__ == "__main__":
    os.makedirs(TMP, exist_ok=True)
    unittest.main()
