# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""SAUD Gameplay Recorder -- one floating button on the left edge of the screen (runs outside the game engine).

  Red    = not recording. Click: start (launches the golden build if the game is not running) and record.
  Green  = recording. Click: stop and save. (Also stops by itself when the game exits.)
  Yellow = saved and analysed; the session is ready. Click: back to red for a new recording.

The button fades when the mouse is away and shows when the mouse comes near; recording does not depend on it.
What is recorded (only while the game is running; controller input only while the game window has focus):
  * controller state changes (XInput: buttons, triggers, sticks) with millisecond timestamps -> inputs.jsonl
  * the game's own logs for the recorded time window (frame-time CSV + stderr, written by the exe anyway)
After stopping it analyses the window with the existing SAUD tools (sf_stall_report, sf_regress, voice_check) and
writes report.md + session.json into sfauto/recordings/<timestamp>/. Nothing touches the game process itself.
Lightweight: the recorder runs at below-normal priority and polls the controller at 125 Hz.
"""
import ctypes, ctypes.wintypes as wt, datetime, glob, json, os, subprocess, sys, threading, time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LOGS = os.path.join(ROOT, "play_logs")
RECS = os.path.join(ROOT, "sfauto", "recordings")
GAME_BAT = os.path.join(ROOT, sys.argv[1] if len(sys.argv) > 1 else "PLAY_Strikeforce_GOLDEN_G7.bat")   # default: the current golden build
EXE_NAME = "MyGameRecomp.exe"
PY = sys.executable.replace("pythonw.exe", "python.exe")
NOWIN = 0x08000000
COLORS = {"red": "#d02020", "green": "#20b030", "yellow": "#e8c020", "busy": "#208030"}

k32 = ctypes.windll.kernel32; u32 = ctypes.windll.user32
k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)   # BELOW_NORMAL_PRIORITY_CLASS

class XGAMEPAD(ctypes.Structure):
    _fields_ = [("wButtons", wt.WORD), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short), ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]
class XSTATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wt.DWORD), ("Gamepad", XGAMEPAD)]
try: XInputGetState = ctypes.WinDLL("xinput1_4.dll").XInputGetState
except OSError: XInputGetState = ctypes.WinDLL("xinput9_1_0.dll").XInputGetState

def game_pids():
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                         creationflags=NOWIN).stdout
    pids = []
    for line in out.splitlines():
        p = [x.strip('"') for x in line.split('","')]
        if len(p) > 1 and p[0].strip('"').lower() == EXE_NAME.lower():
            try: pids.append(int(p[1]))
            except ValueError: pass
    return pids

def fg_pid():
    p = wt.DWORD(); u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), ctypes.byref(p)); return p.value

def find_map():
    """Linker map of the exe the launcher starts (exe_copies\\<name>\\ -> sfauto\\*\\build\\MyGameRecomp_<name>.map)."""
    try:
        txt = open(GAME_BAT, encoding="latin1").read()
        import re
        m = re.search(r"exe_copies\\([^\\]+)\\MyGameRecomp\.exe", txt)
        if not m: return None
        hits = sorted(glob.glob(os.path.join(ROOT, "sfauto", "*", "build*", "MyGameRecomp_" + m.group(1) + ".map")))   # build_n3b etc. too
        return hits[0] if hits else None
    except OSError:
        return None

def newest_session(after_ts):
    """play_logs prefix of the game session that is writing now (stderr modified after recording start)."""
    c = [p for p in glob.glob(os.path.join(LOGS, "*_stderr.log")) if os.path.getmtime(p) >= after_ts - 5]
    if not c: return None
    p = max(c, key=os.path.getctime)
    return os.path.basename(p)[:-len("_stderr.log")]

class Recorder:
    def __init__(self):
        self.state = "red"; self.inputs = []; self.stop_evt = threading.Event(); self.dir = None; self.info = {}
        self.root = tk.Tk(); self.root.overrideredirect(True); self.root.attributes("-topmost", True)
        self.alpha = 0.85; self.root.attributes("-alpha", self.alpha)
        sh = self.root.winfo_screenheight(); self.W, self.H = 18, 64
        self.root.geometry(f"{self.W}x{self.H}+0+{sh // 2 - self.H // 2}")
        self.c = tk.Canvas(self.root, width=self.W, height=self.H, highlightthickness=0, bg="black"); self.c.pack()
        self.rect = self.c.create_rectangle(0, 0, self.W, self.H, fill=COLORS["red"], outline="")
        self.c.bind("<Button-1>", self.click); self.tick()

    def set(self, s):
        self.state = s; self.c.itemconfig(self.rect, fill=COLORS["busy" if s == "analysing" else s])

    def tick(self):   # fade with mouse distance; watch for the game exiting while recording
        x, y = self.root.winfo_pointerxy(); bx, by = self.root.winfo_rootx(), self.root.winfo_rooty()
        near = x < bx + self.W + 90 and by - 90 < y < by + self.H + 90
        target = 0.9 if near else 0.12
        self.alpha += (target - self.alpha) * 0.35; self.root.attributes("-alpha", round(self.alpha, 2))
        if self.state == "green" and self.info.get("pid") and int(time.time()) % 2 == 0:
            if self.info["pid"] not in game_pids(): self.stop("game exited")
        self.root.after(100, self.tick)

    def click(self, _e):
        if self.state == "red": threading.Thread(target=self.start, daemon=True).start()
        elif self.state == "green": self.stop("button")
        elif self.state == "yellow": self.set("red")

    def start(self):
        self.set("green"); t0 = time.time()
        pids = game_pids()
        if not pids:   # the operator's click is the request to play: start the golden build
            subprocess.Popen(["cmd.exe", "/c", "start", "", GAME_BAT], cwd=ROOT, creationflags=NOWIN)
            for _ in range(60):
                time.sleep(1); pids = game_pids()
                if pids: break
        if not pids: self.set("red"); return
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = os.path.join(RECS, ts); os.makedirs(self.dir, exist_ok=True)
        now = datetime.datetime.now()
        self.info = {"pid": pids[0], "start_epoch": t0, "start_wall_ms": int((now - now.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds() * 1000),
                     "start": now.isoformat(timespec="seconds"), "golden_launcher": os.path.basename(GAME_BAT)}
        self.inputs = []; self.stop_evt.clear(); self.prof = None
        threading.Thread(target=self.poll_inputs, daemon=True).start()
        threading.Thread(target=self.start_profiler, daemon=True).start()

    def start_profiler(self):
        """Crowded-battle CPU profile without operator effort: sf_crowd_profile watches the game's own frame log and
        samples the busiest threads for 15 s (twice, 60 s apart) when a frame reaches 4,000 draws."""
        csv_path = None
        for _ in range(90):                       # the session's frame log appears a few seconds after launch
            if self.stop_evt.is_set(): return
            s = newest_session(self.info["start_epoch"] - 3600)
            p = os.path.join(LOGS, s + "_frames.csv") if s else None
            if p and os.path.exists(p) and os.path.getmtime(p) >= self.info["start_epoch"] - 5: csv_path = p; break
            time.sleep(1)
        if not csv_path: return
        args = [PY, "-I", "-B", os.path.join(HERE, "sf_crowd_profile.py"), "--pid", str(self.info["pid"]), "--csv", csv_path,
                "--out", os.path.join(self.dir, "profiles"), "--draws", "4000", "--secs", "15", "--shots", "2", "--timeout", "14400"]
        m = find_map()
        args += ["--map", m] if m else ["--map", os.devnull]
        try: self.prof = subprocess.Popen(args, cwd=HERE, creationflags=NOWIN | 0x00004000)   # BELOW_NORMAL_PRIORITY_CLASS
        except Exception: self.prof = None

    def poll_inputs(self):
        k32.SetThreadPriority(k32.GetCurrentThread(), -1)   # below normal
        last = None; st = XSTATE(); t0 = time.perf_counter(); pid = self.info["pid"]
        while not self.stop_evt.is_set():
            if fg_pid() == pid:
                for pad in range(4):
                    if XInputGetState(pad, ctypes.byref(st)) == 0:
                        g = st.Gamepad
                        cur = (pad, g.wButtons, g.bLeftTrigger, g.bRightTrigger, g.sThumbLX, g.sThumbLY, g.sThumbRX, g.sThumbRY)
                        if cur != last:
                            self.inputs.append({"t_ms": round((time.perf_counter() - t0) * 1000, 1), "pad": pad, "buttons": g.wButtons,
                                                "lt": g.bLeftTrigger, "rt": g.bRightTrigger, "lx": g.sThumbLX, "ly": g.sThumbLY,
                                                "rx": g.sThumbRX, "ry": g.sThumbRY})
                            last = cur
                        break
            time.sleep(0.008)

    def stop(self, why):
        if self.state != "green": return
        self.stop_evt.set(); self.set("analysing")
        if getattr(self, "prof", None) and self.prof.poll() is None:
            try: self.prof.terminate()            # our own profiler process only
            except Exception: pass
        now = datetime.datetime.now()
        self.info.update(stop=now.isoformat(timespec="seconds"), stop_reason=why,
                         stop_wall_ms=int((now - now.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds() * 1000),
                         session=newest_session(self.info["start_epoch"]), input_events=len(self.inputs))
        threading.Thread(target=self.analyse, daemon=True).start()

    def analyse(self):
        k32.SetThreadPriority(k32.GetCurrentThread(), -2)
        d = self.dir; info = self.info
        with open(os.path.join(d, "inputs.jsonl"), "w", encoding="utf-8") as f:
            for e in self.inputs: f.write(json.dumps(e) + "\n")
        with open(os.path.join(d, "session.json"), "w", encoding="utf-8") as f: json.dump(info, f, indent=1)
        rep = ["# SAUD recording " + os.path.basename(d), "", f"- window: {info['start']} -> {info['stop']} ({info['stop_reason']})",
               f"- game session logs: play_logs/{info.get('session')}_*", f"- controller events recorded: {info['input_events']}", ""]
        s = info.get("session")
        def run(args, timeout=600):
            try: return subprocess.run([PY, "-I", "-B"] + args, capture_output=True, text=True, timeout=timeout, cwd=HERE,
                                       creationflags=NOWIN).stdout
            except Exception as e: return f"(failed: {e})"
        if s:
            st = run(["sf_stall_report.py", s, "--min", "100", "--from-wall-ms", str(info["start_wall_ms"]),
                      "--to-wall-ms", str(info["stop_wall_ms"]), "--out", os.path.join(d, "stalls.md")])
            rep += ["## Freezes and stutters (this recording only)", "", st[:20000], ""]
            se = os.path.join(LOGS, s + "_stderr.log")
            rep += ["## Health (sf_regress on the session log)", "", "```", run([os.path.join("recomp_doctor", "sf_regress.py"), "--log", se])[-3000:], "```", ""]
            rep += ["## Voice", "", "```", run(["voice_check.py", se])[-1500:], "```"]
        pdir = os.path.join(d, "profiles")
        profs = sorted(glob.glob(os.path.join(pdir, "profile_*.txt")))
        rep += ["", "## Crowded-battle CPU profiles (taken automatically at >= 4,000 draws per frame)", ""]
        if not profs: rep.append("none: no frame reached 4,000 draws during this recording")
        for p in profs:
            rep += ["### " + os.path.basename(p), "```", open(p, encoding="utf-8", errors="replace").read()[:4000], "```"]
        rep += ["", "## Replay script", "", run(["saud_replay.py", "convert", d]).strip(),
                "(replay into a running game: python sfauto/tools/saud_replay.py play " + d + ")"]
        with open(os.path.join(d, "report.md"), "w", encoding="utf-8") as f: f.write("\n".join(rep))
        self.root.after(0, lambda: self.set("yellow"))

if __name__ == "__main__":
    os.makedirs(RECS, exist_ok=True)
    Recorder().root.mainloop()
