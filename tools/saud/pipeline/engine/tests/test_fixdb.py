# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Unit tests for saud.fixdb (run: python -m unittest discover -s tests)."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from saud.fixdb import FixDB

BASE = dict(kind="fix", status="candidate", title="t", source="unit test", licence="SAUD-original", author="SAUD")


class FixDBTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.db = FixDB(os.path.join(self.d, "t.sqlite"))

    def test_add_update_history_rollback(self):
        self.assertEqual(self.db.add("k", dict(BASE, fix="a")), 1)
        self.assertEqual(self.db.update("k", {"fix": "b"}, "second"), 2)
        self.assertEqual(self.db.get("k")["fix"], "b")
        self.assertEqual(self.db.rollback("k"), 3)
        self.assertEqual(self.db.get("k")["fix"], "a")
        self.assertEqual([r["version"] for r in self.db.history("k")], [1, 2, 3])   # append-only
        self.assertEqual(sum(r["active"] for r in self.db.history("k")), 1)

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.db.add("x", dict(BASE, kind="nope"))
        with self.assertRaises(ValueError):
            self.db.add("x", dict(BASE, licence=""))                         # provenance mandatory
        with self.assertRaises(ValueError):
            self.db.add("x", dict(BASE, status="verified"))                  # verified needs evidence/tests
        self.db.add("x", dict(BASE, status="verified", tests=[{"name": "t", "result": "pass"}]))
        with self.assertRaises(KeyError):
            self.db.add("x", BASE)

    def test_search_export_import_idempotent(self):
        self.db.add("a", dict(BASE, title="SPU missed entry", arch="SPU", tags=["spu"]))
        self.db.add("b", dict(BASE, title="RSX scissor", arch="RSX"))
        self.assertEqual([r["key"] for r in self.db.search("missed")], ["a"])
        self.assertEqual([r["key"] for r in self.db.search(arch="RSX")], ["b"])
        p = os.path.join(self.d, "e.json")
        self.assertEqual(self.db.export(p), 2)
        db2 = FixDB(os.path.join(self.d, "u.sqlite"))
        self.assertEqual(db2.import_(p), 2)
        self.assertEqual(db2.import_(p), 0)                                  # unchanged records: no new versions
        self.assertEqual(db2.get("a")["tags"], ["spu"])

    def test_import_raw_records_with_absent_fields_is_idempotent(self):
        p = os.path.join(self.d, "raw.json")
        json.dump({"records": [dict(BASE, key="r")]}, open(p, "w"))            # no requires/tags/evidence keys at all
        self.assertEqual(self.db.import_(p), 1)
        self.assertEqual(self.db.import_(p), 0)
        self.assertEqual(len(self.db.history("r")), 1)

    def test_match_is_an_offer(self):
        self.db.add("f", dict(BASE, status="verified", evidence=[{"path": "x"}],
                              requires={"arch": ["SPU"], "runtime": "ps3recomp-0.20"}))
        self.db.add("g", dict(BASE, status="candidate", requires={"arch": ["SPU"]}))     # not verified: never offered
        m = self.db.match({"arch": ["PPU", "SPU"], "runtime": "ps3recomp-0.21"})
        self.assertEqual(len(m), 1)
        rec, sat, miss = m[0]
        self.assertEqual((rec["key"], sat, miss), ("f", ["arch"], ["runtime"]))


if __name__ == "__main__":
    unittest.main()
