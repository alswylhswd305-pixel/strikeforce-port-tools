# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_crowd_profile.py -- wait until the running game shows a crowded scene, then profile it (read-only).

  python sf_crowd_profile.py --pid PID --map MAP --out DIR [--draws 4000] [--secs 15] [--timeout 1200] [--shots 2]

Polls the game window title ('draws: N') every 0.5 s. When N >= --draws on two consecutive polls it runs
sf_sampler.py for --secs on that PID and writes the report; repeats up to --shots times (60 s apart).
Never launches or stops the game; exits when the PID is gone or --timeout passes.
"""
import argparse, ctypes, ctypes.wintypes as wt, os, re, subprocess, sys, time
u = ctypes.windll.user32
E = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

def title(pid):
    best = [""]
    def cb(h, l):
        p = wt.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h); b = ctypes.create_unicode_buffer(n + 1); u.GetWindowTextW(h, b, n + 1)
            if len(b.value) > len(best[0]): best[0] = b.value
        return True
    u.EnumWindows(E(cb), 0); return best[0]

def alive(pid):
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not h: return False
    code = wt.DWORD(); ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code)); ctypes.windll.kernel32.CloseHandle(h)
    return code.value == 259

ap = argparse.ArgumentParser()
ap.add_argument("--pid", type=int, required=True); ap.add_argument("--map", required=True); ap.add_argument("--out", required=True)
ap.add_argument("--draws", type=int, default=4000); ap.add_argument("--secs", type=float, default=15)
ap.add_argument("--timeout", type=float, default=1200); ap.add_argument("--shots", type=int, default=2)
ap.add_argument("--csv", help="FRAMELOG_FILE of the running session (preferred trigger: true per-frame draws)")
a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
here = os.path.dirname(os.path.abspath(__file__)); t_end = time.time() + a.timeout; hits = 0; done = 0; maxd = 0
log = open(os.path.join(a.out, "watch.log"), "a", encoding="utf-8")
def csv_draws(path):
    """Draws of the newest complete frame in the FRAMELOG CSV (the window title counts draws per batch, not per frame:
    the 2026-11-29 session reached 6,332 draws/frame while the title never showed more than 843)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2); n = f.tell(); f.seek(max(0, n - 4096))
            lines = f.read().decode("latin1").splitlines()
        cols = csv_draws.cols
        for ln in reversed(lines[:-1]):          # last line may be half-written
            p = ln.split(",")
            if len(p) > cols and p[0].isdigit(): return int(float(p[cols]))
    except (OSError, ValueError):
        pass
    return 0
csv_draws.cols = 6   # n,wall_ms,t_ms,dt_ms,batches,flush,draws,...
while time.time() < t_end and alive(a.pid) and done < a.shots:
    if a.csv: d = csv_draws(a.csv)
    else: m = re.search(r"draws: (\d+)", title(a.pid)); d = int(m.group(1)) if m else 0
    maxd = max(maxd, d)
    hits = hits + 1 if d >= a.draws else 0
    if hits >= 2:
        rep = os.path.join(a.out, f"profile_{time.strftime('%H%M%S')}_draws{d}.txt")
        log.write(f"{time.strftime('%H:%M:%S')} draws={d}: profiling {a.secs}s -> {rep}\n"); log.flush()
        subprocess.run([sys.executable, "-I", "-B", os.path.join(here, "sf_sampler.py"), "--pid", str(a.pid), "--secs", str(a.secs),
                        "--map", a.map, "--threads", "6", "--out", rep], capture_output=True, timeout=a.secs + 60)
        done += 1; hits = 0; time.sleep(60)
    time.sleep(0.5)
log.write(f"{time.strftime('%H:%M:%S')} exit: profiles={done} max_draws_seen={maxd} alive={alive(a.pid)}\n"); log.close()
print(f"profiles={done} max_draws_seen={maxd}")
