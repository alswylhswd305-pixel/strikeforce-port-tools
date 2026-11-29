# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_battle_bench.py -- reproduce an operator's recorded play session automatically (SAUD AutoTester, battle mode).

  python sf_battle_bench.py --bat PLAY_Strikeforce_CANDIDATE_G9.bat --rec sfauto/recordings/20261129-023453
                            [--extra 30] [--snaps 1508:12,5053:12,5448:20] [--label x]

  1. SANDBOX save root = the live gamedata tree with the save snapshot the recording started from
     (sfauto/save_backups/auto_<session>); the player's save is never used or written,
  2. starts the launcher with PAD_NO_XINPUT=1 (real pad ignored) and PS3_MUTE=1, window placed aside,
  3. sf_sync_replay.py replays the recording in step with the game's load points (anchors), crowd profiler runs,
  4. optional guest-memory snapshots (sf_devmem.py, read-only) N seconds after given anchors (Developer Mode mapping),
  5. screenshots every 10 s; stops ITS OWN game process after the replay (+ --extra s) or on desync,
  6. report.md: anchors reached, desync point, per-section frame stats (this run vs the recorded run), stalls.
Requires operator permission to launch. Refuses to run if a game is already running.
"""
import argparse, datetime, glob, json, os, re, shutil, statistics, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__)); T = os.path.abspath(os.path.join(HERE, "..", ".."))
SF = os.path.join(T, "sfauto"); LOGS = os.path.join(T, "play_logs"); NOWIN = 0x08000000
PAD = os.path.join(SF, "ringwatch_work", "pad.txt"); PY = [sys.executable, "-I", "-B"]
AP = argparse.ArgumentParser(); AP.add_argument("--bat", required=True); AP.add_argument("--rec", required=True)
AP.add_argument("--extra", type=float, default=30); AP.add_argument("--label", default="")
AP.add_argument("--snaps", default=""); AP.add_argument("--env", action="append", default=[], help="extra K=V for the game (A/B switches)")
AP.add_argument("--anchor-timeout", type=float, default=120.0, help="seconds to wait for a load point before reporting desync")
AP.add_argument("--prof-draws", type=int, default=4000, help="per-frame draw count that triggers the CPU profile (4000 = crowd; ~1000 = village)")
AP.add_argument("--until-anchor", default="", help="ID[:s] replay only up to this load point, then leave the game to sf_devwalk (use a long --extra)")
AP.add_argument("--save-dir", default="", help="savedata folder to use as the sandbox save instead of the recording's own start snapshot")
AP.add_argument("--kbm", action="store_true", help="keyboard+mouse test (sf_kbm_test.py): keep the [sf-kbm] keyboard on and SDL3 off so port 0 is the keyboard")
A = AP.parse_args()

def ps(cmd, timeout=90):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd], capture_output=True,
                          text=True, errors="replace", timeout=timeout, creationflags=NOWIN).stdout
def game_procs():
    out = ps("Get-CimInstance Win32_Process -Filter \"Name='MyGameRecomp.exe'\" | % { \"$($_.ProcessId),$($_.ParentProcessId)\" }")
    return [tuple(int(x) for x in l.split(",")) for l in out.split() if "," in l]
def alive(pid): return any(p == pid for p, _ in game_procs())

rec = os.path.abspath(A.rec); info = json.load(open(os.path.join(rec, "session.json"), encoding="utf-8"))
m = re.search(r"(\d{8}-\d{6})$", info.get("session") or "")
snap_src = os.path.join(SF, "save_backups", "auto_" + m.group(1), "savedata") if m else None
if A.save_dir: snap_src = os.path.abspath(A.save_dir)   # a generated sandbox save (e.g. sf_savegen.py); copied, never written back
if not snap_src or not os.path.isdir(snap_src): sys.exit(f"no save snapshot for this recording ({snap_src})")
if game_procs(): sys.exit("a game is already running: not launching")
# [housekeeping 2026-11-29] the disk filled during a long sweep: rotate test output and refuse to start below 20 GB free
sys.path.insert(0, HERE)
import sf_housekeeping as HK
if not HK.run(keep_latest=20, min_free_gb=20.0, say=lambda s: None): sys.exit("less than 20 GB free after housekeeping: not launching")
want_snaps = [(x.split(":")[0], float(x.split(":")[1])) for x in A.snaps.split(",") if x]
TS = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
RD = os.path.join(SF, "battle_bench", TS + ("_" + A.label if A.label else "")); os.makedirs(os.path.join(RD, "shots"))
log = open(os.path.join(RD, "run_log.txt"), "a", encoding="utf-8")
def say(s): line = time.strftime("%H:%M:%S ") + s; print(line, flush=True); log.write(line + "\n"); log.flush()

sandbox = os.path.join(RD, "sandbox_gamedata")
shutil.copytree(os.path.join(SF, "state_ringwatch", "gamedata"), sandbox)
shutil.copytree(snap_src, os.path.join(sandbox, "dev_hdd0", "home", "00000001", "savedata"), dirs_exist_ok=True)
say(f"sandbox save = {snap_src}")
open(PAD, "w").close()
before = set(os.listdir(LOGS))
# PAD_NO_KEYBOARD: [sf-kbm] must never capture a person's mouse/keyboard during an automated test
env = ["PAD_NO_XINPUT=1", "SF_SDL3_OFF=1" if A.kbm else "PAD_NO_KEYBOARD=1", "PS3_MUTE=1", "PS3_GAMEDATA_ROOT=" + sandbox] + [kv for kv in A.env if "=" in kv]
say("game env " + " ".join(env[4:]) if len(env) > 4 else "game env: launcher defaults")
cl = "cmd.exe /c " + "".join("set %s&& " % kv for kv in env) + "call " + os.path.join(T, A.bat)
cmd = ("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
       "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine='%s'; CurrentDirectory='%s'; ProcessStartupInformation=$si}; "
       "\"$($r.ReturnValue),$($r.ProcessId)\"") % (cl.replace("'", "''"), T)
out = ps(cmd).strip(); t_launch = time.time(); say("launch -> " + out)
rv, cmdpid = (int(x) for x in out.split(",")[:2])
gpid = None
for _ in range(60):
    for p, pp in game_procs():
        if pp == cmdpid: gpid = p
    if gpid: break
    time.sleep(0.5)
if not gpid: say("game pid not found"); sys.exit(5)
say(f"our game pid {gpid}")
subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File",
                  os.path.join(SF, "winplace.ps1"), "-ProcId", str(gpid)], creationflags=NOWIN)
stderr = None
for _ in range(100):
    new = [n for n in os.listdir(LOGS) if n not in before and n.endswith("_stderr.log")]
    if new: stderr = os.path.join(LOGS, new[0]); break
    time.sleep(0.1)
session = os.path.basename(stderr)[:-len("_stderr.log")] if stderr else None
say(f"session {session}")
rlog = os.path.join(RD, "replay_events.jsonl")
rep = subprocess.Popen(PY + [os.path.join(HERE, "sf_sync_replay.py"), "play", rec, "--pad-file", PAD, "--stderr", stderr or "",
                             "--log", rlog, "--t0", str(t_launch), "--anchor-timeout", str(A.anchor_timeout)]
                            + (["--until-anchor", A.until_anchor] if A.until_anchor else []),
                       stdout=open(os.path.join(RD, "replay_out.txt"), "w"), stderr=subprocess.STDOUT, creationflags=NOWIN)
csv = os.path.join(LOGS, session + "_frames.csv") if session else None
mp = None
mm = re.search(r"exe_copies\\([^\\]+)\\MyGameRecomp\.exe", open(os.path.join(T, A.bat), encoding="latin1").read())
if mm: mp = next(iter(sorted(glob.glob(os.path.join(SF, "*", "build*", "MyGameRecomp_" + mm.group(1) + ".map")))), None)
prof = None; t0 = time.time(); i = 0; done_at = None; snaps_done = set(); pending = []
while alive(gpid):
    now = time.time()
    if prof is None and csv and os.path.exists(csv):
        prof = subprocess.Popen(PY + [os.path.join(HERE, "sf_crowd_profile.py"), "--pid", str(gpid), "--csv", csv, "--map", mp or os.devnull,
                                      "--out", os.path.join(RD, "profiles"), "--draws", str(A.prof_draws), "--secs", "15", "--shots", "2",
                                      "--timeout", "3600"], creationflags=NOWIN)
    if want_snaps and os.path.exists(rlog):
        for l in open(rlog, encoding="utf-8"):
            e = json.loads(l)
            if e["ev"] == "anchor":
                for aid, delay in want_snaps:
                    key = f"{aid}@{e['k']}+{delay:g}s"   # delay in the key: several snapshots after one anchor (fixed 2026-11-29)
                    if e["id"] == aid and key not in snaps_done: snaps_done.add(key); pending.append((e["wall"] + delay, key))
    for due, key in list(pending):
        if now >= due:
            pending.remove((due, key)); out_snap = os.path.join(RD, f"mem_{key.replace('@', '_k')}.snap")
            r = subprocess.run(PY + [os.path.join(HERE, "sf_devmem.py"), "snap", "--pid", str(gpid), "--out", out_snap],
                               capture_output=True, text=True, timeout=300)
            say(f"snapshot {key}: {(r.stdout or r.stderr).strip()[-160:]}")
    if i % 30 == 0:   # [housekeeping] every 30 s (was 10 s: 1,509 periodic shots = 2.4 GB in one day)
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(SF, "fix1803_scissor", "shot_pw.ps1"),
                        "-ProcId", str(gpid), "-Out", os.path.join(RD, "shots", f"t{int(now - t0):04d}.png")],
                       capture_output=True, timeout=40, creationflags=NOWIN)
    if rep.poll() is not None and done_at is None: done_at = now; say(f"replay finished rc={rep.returncode} at {now - t0:.0f} s")
    if done_at and now - done_at >= A.extra and not pending: break
    if now - t0 > 1500: say("time limit"); break
    time.sleep(1); i += 1
if rep.poll() is None: rep.terminate()
if alive(gpid): ps(f"Stop-Process -Id {gpid} -Force"); say(f"closed own game pid {gpid}")
time.sleep(4)
if prof and prof.poll() is None: prof.terminate()
try:
    with open(PAD, "w"): pass
except OSError: pass

# ---------- report ----------
ev = [json.loads(l) for l in open(rlog, encoding="utf-8")] if os.path.exists(rlog) else []
plan = json.load(open(os.path.join(rec, "sync_plan.json"), encoding="utf-8"))
def frames(path):
    rows = []
    for l in open(path, errors="replace"):
        p = l.split(",")
        if p[0].isdigit(): rows.append((int(p[1]), float(p[3]), int(p[6])))
    return rows
def stats(rows, a, b):
    s = [r for r in rows if a <= r[0] < b]
    if len(s) < 5: return None
    dts = sorted(r[1] for r in s); crowd = [r[1] for r in s if r[2] >= 4000]
    q = lambda p: dts[min(len(dts) - 1, int(p * len(dts)))]
    return dict(n=len(s), fps=round(len(s) / ((b - a) / 1000), 1), p50=round(q(.5), 1), p95=round(q(.95), 1), slow50=sum(1 for d in dts if d > 50),
                crowd_fps=round(1000 / statistics.mean(crowd), 1) if len(crowd) >= 5 else None)
anch = [e for e in ev if e["ev"] == "anchor"]
txt = [f"# Battle bench {os.path.basename(RD)}", "", f"- launcher `{A.bat}`, recording `{rec}`, session `{session}`",
       f"- replay: " + "; ".join(f"{e['ev']}" + (f" {e.get('id')}" if 'id' in e else "") for e in ev if e["ev"] in ("end", "desync")),
       f"- anchors reached: {len(anch)} of {len(plan['anchors'])} ("
       + ", ".join(f"{e['id']} lead {e['lead_s']:+.1f}s wait {e['waited_s']:.0f}s" for e in anch) + ")",
       f"- retries: {sum(1 for e in ev if e['ev'] == 'retry')}; polls/s samples: "
       + ", ".join(str(e['polls_per_s']) for e in ev if e['ev'] == 'stat')[:300], ""]
if csv and os.path.exists(csv):
    new_rows = frames(csv); old_rows = frames(os.path.join(LOGS, plan["session"] + "_frames.csv")); st0 = plan["start_wall_ms"]
    txt += ["| section (from anchor) | recorded fps / p95 / >50ms / crowd fps | this run fps / p95 / >50ms / crowd fps |", "|---|---|---|"]
    an = plan["anchors"]
    for j, e in enumerate(anch):
        a_old = st0 + an[e["k"]]["mid"] * 1000; b_old = st0 + (an[e["k"] + 1]["mid"] if e["k"] + 1 < len(an) else plan["end_s"]) * 1000
        a_new = e["tick"]; b_new = anch[j + 1]["tick"] if j + 1 < len(anch) else (new_rows[-1][0] if new_rows else a_new)
        so, sn = stats(old_rows, a_old, b_old), stats(new_rows, a_new, b_new)
        f = lambda s: "-" if not s else f"{s['fps']} / {s['p95']} / {s['slow50']} / {s['crowd_fps']}"
        txt.append(f"| {e['id']} | {f(so)} | {f(sn)} |")
if session:
    txt += ["", subprocess.run(PY + [os.path.join(HERE, "sf_stall_report.py"), session, "--min", "100", "--out", os.path.join(RD, "stalls.md")],
                               capture_output=True, text=True, timeout=600).stdout[-3000:]]
open(os.path.join(RD, "report.md"), "w", encoding="utf-8").write("\n".join(txt))
say("report " + os.path.join(RD, "report.md"))
