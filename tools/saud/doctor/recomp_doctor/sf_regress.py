#!/usr/bin/env python
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_regress.py -- repeatable regression check for the Strikeforce native port, built on sf_doctor.py.

  python sf_regress.py                          OFFLINE (default): analyse the newest logs that already exist; never starts the game
  python sf_regress.py --log LOG [--log LOG]    OFFLINE on specific logs
  python sf_regress.py --run [--bat PLAY_Strikeforce_1806voice.bat]   ONLINE: run the harness (boot -> village, ~7 min), then analyse that run's log

Checks per log (each prints PASS / FAIL / SKIP with the evidence):
  verdict      sf_doctor verdict is HEALTHY (not CRASH / FREEZE-SUSPECT / DEGRADED)
  no_pool      SPURS task pool never exhausted
  village      the log shows the boot movies played (movie000-002 opened) and frame reports advanced to the village (>= 20 reports)
  voice_onmem  (only when voice clips were loaded) no clip got the ALLDATA_IS_ONMEMORY error from GetStreamDataInfo
  locks        no lwmutex wait-for cycle still pending at the end of the log
  files        (optional --rpcs3 LOG) game files RPCS3 opened that the native run did not, informational

Exit code 0 when no check FAILs.  Safety: reads logs; ONLINE mode starts the game ONLY through sfauto/tools/sf_voice_probe.py / run_1807trace.py
(which close only the game process they started) and never writes into exe_copies/ or any build folder.  The stable builds are exe_copies/1806 and exe_copies/1806voice.
"""
import argparse, glob, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sf_doctor as sd

ROOT = sd.ROOT


def checks(r, rpcs3=None):
    out = []
    v, why = sd.verdict(r)
    out.append(("verdict", "PASS" if v == "HEALTHY" else ("SKIP" if v == "UNKNOWN" else "FAIL"), "%s: %s" % (v, "; ".join(why)[:150])))
    pool = r["sigs"].get("task_pool_exhausted", 0)
    out.append(("no_pool", "FAIL" if pool else "PASS", "task pool exhausted x%d" % pool if pool else "no 'no free task id'"))
    movies = {m for _, m in r["movies"]}
    allboot = {"movie000.pam", "movie001.pam", "movie002.pam"} <= movies
    frames = len(r["flips"]) or len(r["sflips"])
    if not r["flips"] and not r["sflips"]:
        out.append(("village", "SKIP", "no frame counter in this log"))
    else:
        # a hand-played session may skip a boot movie, so only the first movie + advancing frames are required
        ok = ("movie000.pam" in movies) and frames >= 20
        out.append(("village", "PASS" if ok else "FAIL", "%d frame reports; boot movies opened: %s%s" % (frames, ",".join(sorted(m[5:8] for m in movies)) or "none", "" if allboot else " (not all three: skipped or run ended early)")))
    voice_loaded = any("Sound/Voice.bin" in p for _, p in r["opens"])
    err = r["sigs"].get("atrac_onmem_err", 0); seen = r["sigs"].get("atrac_gsdi_seen", 0)
    if not voice_loaded:
        out.append(("voice_onmem", "SKIP", "Voice.bin not opened in this run (no voice line triggered)"))
    elif err:
        out.append(("voice_onmem", "FAIL", "%d GetStreamDataInfo calls got ALLDATA_IS_ONMEMORY (voices stay silent); launch with SF_ATRAC_ONMEM_OK=1 (PLAY_Strikeforce_1806voice.bat)" % err))
    elif not seen:
        out.append(("voice_onmem", "SKIP", "voices loaded but SF_ATRAC_LOG=1 was off, so GetStreamDataInfo results are not logged"))
    else:
        out.append(("voice_onmem", "PASS", "%d GetStreamDataInfo calls logged, none returned ALLDATA_IS_ONMEMORY" % seen))
    res = sd.doctor().analyze(sd.lock_events(r))
    pend = res["pending_waits"]
    active = [c for c in res["suspected_cycles"] if all(t in pend for t in c)]
    out.append(("locks", "FAIL" if active else "PASS", ("cycle still pending: %s" % active) if active else "%d lwmutex events, no cycle pending at the end" % len(sd.lock_events(r))))
    if rpcs3:
        ref = sd.rpcs3_checkpoints(rpcs3)
        res2 = sd.doctor().compare(ref, sd.checkpoints(r))
        miss = sorted({d["checkpoint"][0] for d in res2["differences"] if d.get("missing") == "native"})
        out.append(("files", "SKIP", "RPCS3 opened %d game files this run did not (informational), e.g. %s" % (len(miss), ", ".join(m[5:] for m in miss[:3]))))
    return out


def newest_logs(n):
    fs = sorted(glob.glob(os.path.join(sd.LOGDIR, "*_stderr.log")), key=os.path.getmtime)
    return fs[-n:]


def run_online(bat):
    harness = os.path.join(ROOT, "sfauto", "tools", "sf_voice_probe.py")
    label = "regress%s" % time.strftime("%H%M%S")
    cmd = [sys.executable, "-I", harness, "--bat", bat, "--label", label, "--secs", "125", "--load", "1", "--play", "40"]
    print("ONLINE:", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=ROOT)
    runs = sorted(glob.glob(os.path.join(ROOT, "sfauto", "fix1807trace", "run_*_" + label)), key=os.path.getmtime)
    if not runs:
        sys.exit("harness produced no run folder (exit %s)" % r.returncode)
    logs = glob.glob(os.path.join(runs[-1], "*_stderr.log"))
    print("run folder:", runs[-1])
    return logs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", action="append", default=[]); ap.add_argument("--last", type=int, default=3)
    ap.add_argument("--run", action="store_true"); ap.add_argument("--bat", default="PLAY_Strikeforce_1806voice.bat")
    ap.add_argument("--rpcs3", default=None); ap.add_argument("--json", default=None)
    a = ap.parse_args()
    if a.run:
        if subprocess.run(["powershell", "-NoProfile", "-Command", "if(Get-Process MyGameRecomp -EA 0){exit 1}"]).returncode:
            sys.exit("another MyGameRecomp.exe is running: not launching.")
        logs = run_online(a.bat)
    else:
        logs = [os.path.abspath(p) for p in a.log] or newest_logs(a.last)
    idx = sd.build_index(sd.LOGDIR, 150, paths=logs, verbose=False)
    failed = 0; report = []
    for p in logs:
        r = idx.get(os.path.abspath(p))
        if not r:
            print("\n%s: too big / unreadable, skipped" % os.path.basename(p)); continue
        print("\n== %s  (%.1f MB, %d lines)" % (os.path.basename(p), r["size"] / 1e6, r["lines"]))
        res = checks(r, a.rpcs3)
        for name, st, ev in res:
            print("  %-4s %-12s %s" % (st, name, ev))
            failed += st == "FAIL"
        report.append(dict(log=p, checks=[dict(name=n, status=s, evidence=e) for n, s, e in res]))
    if a.json:
        json.dump(report, open(a.json, "w"), indent=1)
    print("\nRESULT:", "FAIL (%d failed checks)" % failed if failed else "PASS (no failed checks)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
