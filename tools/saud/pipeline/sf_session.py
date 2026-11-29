#!/usr/bin/env python
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_session.py -- an interactive TEST-COPY game session you can drive step by step (start / press / shot / stop).

  python sfauto/tools/sf_session.py start [--bat PLAY_Strikeforce_1806voice.bat] [--secs 125]   # boot -> title -> load save -> village, leaves the game RUNNING
  python sfauto/tools/sf_session.py press BUTTON[,BUTTON...] [--n 12] [--stick LX,LY]       # BUTTON: cross circle square triangle start select up down left right l1 r1 l2 r2
  python sfauto/tools/sf_session.py shot NAME                                               # screenshot -> sfauto/tools/out/session/NAME.png
  python sfauto/tools/sf_session.py status
  python sfauto/tools/sf_session.py stop                                                    # closes ONLY the pid recorded by `start`

Same machinery as run_1807trace.py (Win32_Process Create, PAD_FILE, shot_pw.ps1); the pid is recorded in
sfauto/tools/out/session/session.json.  Refuses to start when another MyGameRecomp.exe is running and refuses to
stop any pid it did not start.  Presses are made without a movie guard: look at a screenshot first.
"""
import argparse, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
T = os.path.abspath(os.path.join(HERE, "..", ".."))
SF = os.path.join(T, "sfauto")
PAD = os.path.join(SF, "ringwatch_work", "pad.txt")
OUT = os.path.join(HERE, "out", "session")
SJ = os.path.join(OUT, "session.json")
NOWIN = 0x08000000
MASK = dict(select=0x0001, start=0x0008, up=0x0010, right=0x0020, down=0x0040, left=0x0080,
            l2=0x0100, r2=0x0200, l1=0x0400, r1=0x0800, triangle=0x1000, circle=0x2000, cross=0x4000, square=0x8000)


def ps(cmd, timeout=60):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd], capture_output=True,
                          text=True, errors="replace", timeout=timeout, creationflags=NOWIN).stdout


def game_procs():
    out = ps("Get-CimInstance Win32_Process -Filter \"Name='MyGameRecomp.exe'\" | % { \"$($_.ProcessId),$($_.ParentProcessId)\" }")
    return [tuple(int(x) for x in l.split(",")) for l in out.split() if "," in l]


def load():
    return json.load(open(SJ)) if os.path.exists(SJ) else {}


def draws(pid):
    import ctypes, ctypes.wintypes as wt, re
    u = ctypes.windll.user32; res = {}
    E = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, l):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            if n > 0:
                p = wt.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(p))
                b = ctypes.create_unicode_buffer(n + 1); u.GetWindowTextW(h, b, n + 1)
                if len(b.value) > len(res.get(p.value, "")): res[p.value] = b.value
        return True
    u.EnumWindows(E(cb), 0)
    m = re.search(r"draws: (\d+)", res.get(pid, ""))
    return int(m.group(1)) if m else None


def press_raw(mask, n, lx=None, ly=None):
    line = "0x%04X %d" % (mask, n) + ("" if lx is None else " %d %d" % (lx, ly))
    open(PAD, "w").write(line)
    for _ in range(100):
        if os.path.getsize(PAD) == 0:
            return True
        time.sleep(0.1)
    return False


def shot(pid, name):
    os.makedirs(OUT, exist_ok=True)
    out = os.path.join(OUT, name + ".png")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(SF, "fix1803_scissor", "shot_pw.ps1"),
                    "-ProcId", str(pid), "-Out", out], capture_output=True, text=True, timeout=60, creationflags=NOWIN)
    cp = out[:-4] + "_client.png"
    if os.path.exists(cp):
        os.replace(cp, out)
    return out if os.path.exists(out) else None


def cmd_start(a):
    if game_procs():
        sys.exit("another MyGameRecomp.exe is running %s: not starting." % game_procs())
    os.makedirs(OUT, exist_ok=True)
    bat = os.path.join(T, a.bat)
    cl = 'cmd.exe /c set PAD_NO_XINPUT=1&& call %s' % bat
    cmd = ("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
           "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine='%s'; CurrentDirectory='%s'; ProcessStartupInformation=$si}; "
           "\"$($r.ReturnValue),$($r.ProcessId)\"") % (cl.replace("'", "''"), T)
    rv, cmdpid = (int(x) for x in ps(cmd).strip().split(",")[:2])
    if rv != 0:
        sys.exit("create failed %s" % rv)
    gpid = None
    for _ in range(60):
        for p, pp in game_procs():
            if pp == cmdpid:
                gpid = p
        if gpid:
            break
        time.sleep(1)
    if not gpid:
        sys.exit("game pid not found")
    json.dump(dict(game_pid=gpid, cmd_pid=cmdpid, started=time.strftime("%H:%M:%S"), bat=a.bat), open(SJ, "w"))
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File",
                      os.path.join(SF, "winplace.ps1"), "-ProcId", str(gpid)], creationflags=NOWIN)
    print("started game pid", gpid)
    t0 = time.time()
    while time.time() - t0 < a.secs:
        time.sleep(2)
    # wait for the title, then START / Continue / file 1 / Yes (same as run_1807trace.py --load 1)
    t_end = time.time() + 90
    while time.time() < t_end:
        d = draws(gpid)
        if d is not None and d >= 6:
            break
        time.sleep(1)
    time.sleep(8)
    for name, n, wait in (("start", 40, 8), ("cross", 40, 6), ("cross", 40, 5), ("cross", 40, 0)):
        press_raw(MASK[name], n); time.sleep(wait)
    t_end = time.time() + 300
    while time.time() < t_end:
        d = draws(gpid)
        if d is not None and d >= 150:
            break
        time.sleep(1)
    time.sleep(8)
    print("village draws:", draws(gpid))
    print("shot:", shot(gpid, "start_village"))


def cmd_press(a):
    s = load()
    if not s:
        sys.exit("no session")
    mask = 0
    for b in a.buttons.split(","):
        b = b.strip().lower()
        if b:
            mask |= MASK[b]
    lx = ly = None
    if a.stick:
        mask |= 0x10000
        lx, ly = (int(v) for v in a.stick.split(","))
    ok = press_raw(mask, a.n, lx, ly)
    print("pressed 0x%X x%d%s %s" % (mask, a.n, "" if lx is None else " stick %d,%d" % (lx, ly), "consumed" if ok else "NOT CONSUMED"))


def cmd_shot(a):
    s = load()
    p = shot(s["game_pid"], a.name)
    print(p)


def cmd_status(a):
    s = load()
    print("session:", s or "none", "| game procs:", game_procs(), "| draws:", draws(s["game_pid"]) if s else None)


def cmd_stop(a):
    s = load()
    if not s:
        sys.exit("no session")
    pid = s["game_pid"]
    if any(p == pid for p, _ in game_procs()):
        ps("Stop-Process -Id %d -Force" % pid)
        time.sleep(3)
        print("stopped own pid", pid)
    os.replace(SJ, SJ + ".old")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="c", required=True)
    p = sub.add_parser("start"); p.add_argument("--bat", default="PLAY_Strikeforce_1806voice.bat"); p.add_argument("--secs", type=int, default=125); p.set_defaults(f=cmd_start)
    p = sub.add_parser("press"); p.add_argument("buttons"); p.add_argument("--n", type=int, default=12); p.add_argument("--stick", default=""); p.set_defaults(f=cmd_press)
    p = sub.add_parser("shot"); p.add_argument("name"); p.set_defaults(f=cmd_shot)
    sub.add_parser("status").set_defaults(f=cmd_status)
    sub.add_parser("stop").set_defaults(f=cmd_stop)
    a = ap.parse_args(); a.f(a)


if __name__ == "__main__":
    main()
