# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Unit tests for saud.pipeline.judge: harness problems are never counted as build failures."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from saud.pipeline import judge


class JudgeTest(unittest.TestCase):
    def test_pass(self):
        self.assertEqual(judge(dict(quest=12, fps=59.9, p95=21.1, slow100=0, smc_new=0)), ([], None))

    def test_harness_is_inconclusive(self):
        b, h = judge(dict(quest=13, error="game selected 302 not 13; stage did not start"))
        self.assertEqual(b, []); self.assertTrue(h.startswith("game selected"))

    def test_crash_is_a_build_failure_even_with_harness_text(self):
        b, h = judge(dict(quest=5, error="walk to the plaza failed", crash=True))
        self.assertIn("crash", b); self.assertIsNone(h)

    def test_thresholds(self):
        b, _ = judge(dict(launcher="x.bat", c2_fps=59.3, c2_p95=18.7))
        self.assertEqual(b, ["fps 59.3"])
        b, _ = judge(dict(quest=1, fps=59.9, p95=30.0, slow100=3, smc_new=1))
        self.assertEqual(b, ["p95 30.0", "slow100 3", "interpreter 1"])


if __name__ == "__main__":
    unittest.main()
