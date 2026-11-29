# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Extra validation of the SAUD Recomp Doctor prototype (orig/doctor.py) before we rely on it.
Run:  python -m unittest -v test_doctor_extra     (from sfauto/tools/recomp_doctor)
These tests only exercise doctor.py on synthetic traces and on harmless child processes."""
import json, os, subprocess, sys, tempfile, unittest, pathlib
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "orig"))
import doctor


def ev(*rows):
    return [dict(event=e, thread=t, lock=l) for e, t, l in rows]


class LockGraph(unittest.TestCase):
    def test_three_thread_cycle(self):
        r = doctor.analyze(ev(("acquire", "a", "x"), ("acquire", "b", "y"), ("acquire", "c", "z"),
                              ("wait", "a", "y"), ("wait", "b", "z"), ("wait", "c", "x")))
        self.assertEqual(r["suspected_cycles"], [["a", "b", "c"]])

    def test_chain_without_cycle(self):
        r = doctor.analyze(ev(("acquire", "c", "z"), ("acquire", "b", "y"), ("wait", "b", "z"), ("wait", "a", "y")))
        self.assertEqual(r["suspected_cycles"], [])
        self.assertEqual(r["pending_waits"], {"b": "z", "a": "y"})

    def test_wait_then_acquire_clears_pending(self):
        r = doctor.analyze(ev(("acquire", "a", "x"), ("wait", "b", "x"), ("release", "a", "x"), ("acquire", "b", "x")))
        self.assertEqual(r["pending_waits"], {})
        self.assertEqual(r["suspected_cycles"], [])

    def test_self_wait_is_not_a_cycle(self):
        r = doctor.analyze(ev(("acquire", "a", "x"), ("wait", "a", "x")))
        self.assertEqual(r["suspected_cycles"], [])

    def test_release_by_non_owner_is_a_warning(self):
        r = doctor.analyze(ev(("acquire", "a", "x"), ("release", "b", "x")))
        self.assertTrue(r["warnings"])

    def test_cycle_is_remembered_after_it_resolves(self):
        # Documented limitation: suspected_cycles lists every cycle EVER seen; only pending_waits says what is still stuck.
        r = doctor.analyze(ev(("acquire", "a", "x"), ("acquire", "b", "y"), ("wait", "a", "y"), ("wait", "b", "x"),
                              ("cancel", "a", "y"), ("cancel", "b", "x")))
        self.assertEqual(r["suspected_cycles"], [["a", "b"]])
        self.assertEqual(r["pending_waits"], {})

    def test_lock_event_without_thread_raises(self):
        with self.assertRaises(ValueError):
            doctor.analyze([dict(event="acquire", lock="x")])


class Compare(unittest.TestCase):
    def cp(self, name, **state):
        return dict(event="checkpoint", name=name, state=state)

    def test_missing_on_one_side(self):
        r = doctor.compare([self.cp("a", v=1), self.cp("b", v=1)], [self.cp("a", v=1)])
        self.assertEqual(r["differences"], [dict(checkpoint=("b", 1), missing="native")])

    def test_repeated_names_match_by_occurrence(self):
        r = doctor.compare([self.cp("a", v=1), self.cp("a", v=2)], [self.cp("a", v=1), self.cp("a", v=3)])
        self.assertEqual(len(r["differences"]), 1)
        self.assertEqual(r["differences"][0]["checkpoint"], ("a", 2))

    def test_identical_is_clean(self):
        rows = [self.cp("a", v=1)]
        r = doctor.compare(rows, rows)
        self.assertEqual((r["differences"], r["comparable"]), ([], True))


class Reading(unittest.TestCase):
    def write(self, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
        f.write(text); f.close(); self.addCleanup(os.unlink, f.name); return f.name

    def test_bad_json_names_the_line(self):
        p = self.write('{"event":"acquire","thread":"a","lock":"x"}\nnot json\n')
        with self.assertRaises(ValueError) as c:
            doctor.read(p)
        self.assertIn(":2:", str(c.exception))

    def test_missing_event_key(self):
        with self.assertRaises(ValueError):
            doctor.read(self.write('{"thread":"a"}\n'))

    def test_blank_lines_ignored(self):
        self.assertEqual(len(doctor.read(self.write('\n{"event":"x"}\n\n'))), 1)


class RunCommand(unittest.TestCase):
    def run_doctor(self, *args):
        d = tempfile.mkdtemp()
        r = subprocess.run([sys.executable, str(HERE / "orig" / "doctor.py"), *args], cwd=d, capture_output=True, text=True)
        return r, d

    def test_run_captures_exit_and_output(self):
        r, d = self.run_doctor("run", "--timeout", "20", "--", sys.executable, "-c", "print('hello'); import sys; sys.exit(3)")
        out = json.loads(r.stdout)
        self.assertEqual((out["exit_code"], out["timed_out"]), (3, False))
        self.assertIn("hello", pathlib.Path(d, "run.stdout.log").read_text())

    def test_run_timeout(self):
        r, d = self.run_doctor("run", "--timeout", "1", "--", sys.executable, "-c", "import time; time.sleep(30)")
        out = json.loads(r.stdout)
        self.assertTrue(out["timed_out"])
        self.assertLess(out["seconds"], 10)

    def test_run_writes_logs_in_cwd_only(self):
        r, d = self.run_doctor("run", "--timeout", "10", "--", sys.executable, "-c", "pass")
        self.assertEqual(sorted(os.listdir(d)), ["run.stderr.log", "run.stdout.log"])


if __name__ == "__main__":
    unittest.main()
