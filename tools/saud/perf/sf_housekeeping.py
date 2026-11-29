# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_housekeeping.py -- SAUD test-output rotation + free-space guard (added 2026-11-29 after the disk filled).

  python sf_housekeeping.py [--dry-run] [--keep-latest 20] [--min-free-gb 20]
  (sf_battle_bench.py calls run(...) before every automated launch and refuses to start below --min-free-gb)

Policy (never deletes anything it cannot prove is disposable automated output):
  * play_logs: logs of AUTOMATED sessions only (named in a sfauto/battle_bench/*/run_log.txt "session X" line) are
    gzip-compressed (_stderr.log -> _stderr.log.gz, ~15x smaller; content kept) except the newest --keep-latest
    sessions and every session listed in sfauto/tools/out/keep_sessions.txt (evidence). Operator play sessions,
    frames.csv files, reports, builds, saves and backups are never touched.
  * battle_bench/<run>/shots: periodic screenshots are thinned to the first, the last and every 6th once the run is
    older than 6 hours. Mission/NPC/fight screenshots outside shots/ are kept.
  * battle_bench memory snapshots (*.snap, ~350 MB each) older than 6 hours are deleted (findings are in the reports).
  * Free-space guard: if free space is still below --min-free-gb after that, run() returns False (callers stop).
Every action is appended to sfauto/tools/out/housekeeping.log.
"""
import argparse, gzip, os, re, shutil, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LOGS = os.path.join(ROOT, "play_logs"); BB = os.path.join(ROOT, "sfauto", "battle_bench")
KEEP = os.path.join(HERE, "out", "keep_sessions.txt"); LOG = os.path.join(HERE, "out", "housekeeping.log")

def free_gb(p=ROOT): return shutil.disk_usage(p).free / 2**30

def automated_sessions():
    out = {}
    for n in os.listdir(BB):
        r = os.path.join(BB, n, "run_log.txt")
        if os.path.isfile(r):
            for m in re.finditer(r"session (\S+)", open(r, encoding="utf-8", errors="replace").read()):
                out[m.group(1)] = os.path.getmtime(r)
    return out

def run(keep_latest=20, min_free_gb=20.0, dry=False, say=print):
    os.makedirs(os.path.dirname(LOG), exist_ok=True); lf = open(LOG, "a", encoding="utf-8")
    def note(s): lf.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n"); say("[housekeeping] " + s)
    keep = set(l.strip() for l in open(KEEP, encoding="utf-8")) if os.path.exists(KEEP) else set()
    auto = automated_sessions(); newest = set(sorted(auto, key=auto.get)[-keep_latest:]); saved = 0
    for fn in os.listdir(LOGS):
        m = re.match(r"(.+)_(stderr|stdout)\.log$", fn)
        if not m or m.group(1) not in auto or m.group(1) in keep or m.group(1) in newest: continue
        p = os.path.join(LOGS, fn); sz = os.path.getsize(p)
        if not dry:
            with open(p, "rb") as src, gzip.open(p + ".gz", "wb", compresslevel=6) as dst: shutil.copyfileobj(src, dst, 1 << 20)
            if os.path.getsize(p + ".gz") > 0: os.remove(p)
        saved += sz; note(f"gzip {fn} ({sz / 2**20:.1f} MB)")
    now = time.time()
    for run_dir in os.listdir(BB):
        d = os.path.join(BB, run_dir)
        if not os.path.isdir(d) or now - os.path.getmtime(d) < 6 * 3600: continue
        sd = os.path.join(d, "shots")
        if os.path.isdir(sd):
            shots = sorted(f for f in os.listdir(sd) if f.endswith(".png"))
            for i, f in enumerate(shots):
                if i == 0 or i == len(shots) - 1 or i % 6 == 0: continue
                p = os.path.join(sd, f); saved += os.path.getsize(p)
                if not dry: os.remove(p)
            if len(shots) > 3: note(f"thinned {run_dir}/shots ({len(shots)} -> ~{len(shots) // 6 + 2})")
        for f in os.listdir(d):
            if f.endswith(".snap"):
                p = os.path.join(d, f); saved += os.path.getsize(p); note(f"delete snapshot {run_dir}/{f}")
                if not dry: os.remove(p)
    fg = free_gb(); note(f"reclaimed ~{saved / 2**30:.2f} GB; free {fg:.1f} GB (minimum {min_free_gb} GB)")
    lf.close()
    return fg >= min_free_gb

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--keep-latest", type=int, default=20)
    ap.add_argument("--min-free-gb", type=float, default=20.0); a = ap.parse_args()
    ok = run(a.keep_latest, a.min_free_gb, a.dry_run); sys.exit(0 if ok else 3)

if __name__ == "__main__":
    main()
