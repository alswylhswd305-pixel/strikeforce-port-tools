# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Unit tests for sf_doctor.py on small synthetic logs (no real logs, no game).  Run: python -m unittest -v test_sf_doctor"""
import os, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sf_doctor as sd


def make_log(lines):
    f = tempfile.NamedTemporaryFile("w", suffix="_stderr.log", delete=False, encoding="utf-8")
    f.write("\n".join(lines) + "\n"); f.close()
    return f.name


def flips(vals, start=1):
    return ["[sf-frame] flips=%d rendered=%d disp_off=0x0 last_draws=6" % (v, v // 2) for v in vals]


class Verdicts(unittest.TestCase):
    def v(self, lines):
        p = make_log(lines); self.addCleanup(os.unlink, p)
        return sd.verdict(sd.scan_log(p))[0]

    def test_healthy_progress(self):
        self.assertEqual(self.v(flips([300, 600, 900, 1200, 1500]) + ["[sf-pace1801] presents=300 in 5.00s = 59.94 game fps | x"] * 3), "HEALTHY")

    def test_stalled_flips_with_growing_log(self):
        spam = ["[WAIT] event_queue_receive(q=1 timeout=9000000) tid=10 cia=0x1 lr=0x2"] * 3000
        self.assertEqual(self.v(flips([300, 600, 900]) + flips([900]) + flips([900]) + spam), "FREEZE-SUSPECT")

    def test_stalled_flips_but_log_ended_is_not_a_freeze(self):
        self.assertEqual(self.v(flips([300, 600, 900, 900, 900])), "HEALTHY")

    def test_task_pool_exhausted(self):
        self.assertEqual(self.v(flips([300, 600]) + ["[cellSpurs] CreateTask: taskset 0x11057180 has no free task id (all 128 enabled)"]), "FREEZE-SUSPECT")

    def test_mfc_rejected_alone_is_baseline_noise(self):
        self.assertEqual(self.v(flips([300, 600, 900, 1200]) + ["[mfc] REJECTED malformed transfer: img=1 size=0"] * 8), "HEALTHY")

    def test_crash(self):
        self.assertEqual(self.v(flips([300]) + ["EXCEPTION_ACCESS_VIOLATION at 0x1234"]), "CRASH")

    def test_low_fps(self):
        self.assertEqual(self.v(flips([300, 600, 900, 1200]) + ["[sf-pace1801] presents=300 in 5.00s = 8.00 game fps"] * 6), "DEGRADED")

    def test_no_progress_lines_is_unknown_not_healthy(self):
        self.assertEqual(self.v(["[SYS] something"] * 10), "UNKNOWN")


class Extraction(unittest.TestCase):
    def rec(self, lines):
        p = make_log(lines); self.addCleanup(os.unlink, p)
        return sd.scan_log(p)

    def test_lwm_events_and_cycle(self):
        r = self.rec(["[LWM-GOT] tid=1 lwm=0x100", "[LWM-GOT] tid=2 lwm=0x200",
                      "[LWM-BLOCK] tid=1 lwm=0x200 owner=2 recur=1 tmo=0us", "[LWM-BLOCK] tid=2 lwm=0x100 owner=1 recur=1 tmo=0us"])
        res = sd.doctor().analyze(sd.lock_events(r))
        self.assertEqual(res["suspected_cycles"], [["1", "2"]])
        self.assertEqual(set(res["pending_waits"]), {"1", "2"})

    def test_block_then_got_has_no_pending_wait(self):
        r = self.rec(["[LWM-GOT] tid=2 lwm=0x100", "[LWM-BLOCK] tid=1 lwm=0x100 owner=2 recur=1 tmo=0us", "[LWM-GOT] tid=1 lwm=0x100"])
        self.assertEqual(sd.doctor().analyze(sd.lock_events(r))["pending_waits"], {})

    def test_checkpoints_only_game_files(self):
        r = self.rec(["[fs] open '/dev_bdvd/PS3_GAME/USRDIR/movie/movie000.pam' -> fd 3", "[fs] open '/dev_hdd1/cache/BLUS30471/0001' -> fd 4",
                      "[sf-movie] OpenStream C:\\x\\movie\\movie001.pam 1280x720 29.970 fps"])
        names = [e["name"] for e in sd.checkpoints(r)]
        self.assertEqual(names, ["open:USRDIR/movie/movie000.pam", "movie:movie001.pam"])

    def test_rpcs3_open_parser(self):
        p = make_log(["·W 0:00:23.4 {PPU[0x1000000] Thread (main_thread) [0x00ec2090]} sys_fs: sys_fs_open(): fd=6, Regular file, '/dev_bdvd/PS3_GAME/USRDIR/Data/Sound/Voice.bin', Mode: 0x0"])
        self.addCleanup(os.unlink, p)
        names = [e["name"] for e in sd.rpcs3_checkpoints(p)]
        self.assertEqual(names, ["open:USRDIR/Data/Sound/Voice.bin"])

    def test_compare_flags_missing_voice(self):
        ref = [dict(event="checkpoint", name="open:USRDIR/Data/Sound/Voice.bin", state={})]
        res = sd.doctor().compare(ref, [])
        self.assertEqual(res["differences"][0]["missing"], "native")


class Bisect(unittest.TestCase):
    def test_log_bisect_finds_the_flip(self):
        recs = [dict(path="l%d" % i, mtime=i, flip=int(i >= 5)) for i in range(12)]
        self.assertEqual(sd.bisect_mod().search(recs, lambda r: r["flip"])["path"], "l5")


if __name__ == "__main__":
    unittest.main()
