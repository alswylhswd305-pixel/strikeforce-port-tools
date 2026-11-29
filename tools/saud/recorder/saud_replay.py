# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""saud_replay.py -- replay a SAUD Gameplay Recorder session into the game through PAD_FILE (cellPad's input file).

  python saud_replay.py convert sfauto/recordings/<ts>            -> <ts>/replay.txt (one PAD_FILE command per line)
  python saud_replay.py play    sfauto/recordings/<ts> [--pad-file F] [--from S] [--to S]
        feeds replay.txt into the running game's PAD_FILE (default: the path the golden launcher sets). It never starts
        or stops the game; start the game first (operator permission), then run this.

Conversion: the recorded XInput state stream becomes constant-input segments; each segment is one command
"mask n [lx ly]" = hold the PS3 button mask for n pad polls, with the left stick at (lx, ly) 0-255 (128 = centre).
Buttons are mapped with the same table the game uses (Strikeforce_buttons.ini: XBOX = PS3; default layout if absent).
Idle time becomes stick-centred holds (mask 0x10000) so the timeline keeps its length.
Limits (by the PAD_FILE interface): one left stick only (the right stick is not replayed), triggers are digital L2/R2,
and timing is in game pad polls, so it drifts with load times; replay is reliable for navigation and menus, not for
frame-exact combat. The game must be running with PAD_FILE set (all golden launchers set it).
"""
import argparse, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DEFAULT_PAD = os.path.join(ROOT, "sfauto", "ringwatch_work", "pad.txt")
POLLS_PER_S = 60.0          # cellPad holds count guest pad reports; the title polls once per frame
XBIT = dict(UP=0x0001, DOWN=0x0002, LEFT=0x0004, RIGHT=0x0008, START=0x0010, BACK=0x0020, LS=0x0040, RS=0x0080,
            LB=0x0100, RB=0x0200, A=0x1000, B=0x2000, X=0x4000, Y=0x8000)
PS3 = dict(SELECT=0x0001, L3=0x0002, R3=0x0004, START=0x0008, UP=0x0010, RIGHT=0x0020, DOWN=0x0040, LEFT=0x0080,
           L2=0x0100, R2=0x0200, L1=0x0400, R1=0x0800, TRIANGLE=0x1000, CIRCLE=0x2000, CROSS=0x4000, SQUARE=0x8000, NONE=0)
DEFAULT_MAP = dict(A="CROSS", B="CIRCLE", X="SQUARE", Y="TRIANGLE", LB="L1", RB="R1", LT="L2", RT="R2", BACK="SELECT",
                   START="START", LS="L3", RS="R3", UP="UP", DOWN="DOWN", LEFT="LEFT", RIGHT="RIGHT")

def load_map():
    m = dict(DEFAULT_MAP); p = os.path.join(ROOT, "Strikeforce_buttons.ini")
    if os.path.exists(p):
        for line in open(p, encoding="latin1"):
            line = line.split(";")[0].strip()
            mm = re.match(r"(\w+)\s*=\s*(\w+)", line)
            if mm and mm.group(1).upper() in m and mm.group(2).upper() in PS3: m[mm.group(1).upper()] = mm.group(2).upper()
    return m

def to_ps3(e, mp):
    mask = 0
    for x, bit in XBIT.items():
        if e["buttons"] & bit: mask |= PS3[mp[x]]
    if e["lt"] > 30: mask |= PS3[mp["LT"]]
    if e["rt"] > 30: mask |= PS3[mp["RT"]]
    lx, ly = e["lx"], e["ly"]
    if abs(lx) < 8000 and abs(ly) < 8000: return mask, None            # inside the dead zone: centred
    q = lambda v: max(0, min(255, (v + 32768) >> 8))
    sx, sy = q(lx), 255 - q(ly)                                        # PS3: up = 0
    return mask, (round(sx / 32) * 32 if sx < 240 else 255, round(sy / 32) * 32 if sy < 240 else 255)   # coarse steps merge jitter

def convert(rec_dir):
    mp = load_map(); ev = [json.loads(l) for l in open(os.path.join(rec_dir, "inputs.jsonl"), encoding="utf-8") if l.strip()]
    info = json.load(open(os.path.join(rec_dir, "session.json"), encoding="utf-8"))
    end_ms = (info.get("stop_wall_ms", 0) - info.get("start_wall_ms", 0)) or (ev[-1]["t_ms"] + 1000 if ev else 0)
    segs = []; t_prev = 0.0; cur = (0, None)
    for e in ev:
        st = to_ps3(e, mp)
        if st != cur:
            segs.append((cur, e["t_ms"] - t_prev)); cur = st; t_prev = e["t_ms"]
    segs.append((cur, max(0.0, end_ms - t_prev)))
    lines = []; t = 0.0
    for (mask, stick), dur in segs:
        n = max(1, round(dur / 1000.0 * POLLS_PER_S))
        if dur <= 0: continue
        if stick is None: stick_txt = "" if mask else " 128 128"
        else: stick_txt = f" {stick[0]} {stick[1]}"
        m = mask | (0x10000 if (stick is not None or not mask) else 0)
        lines.append(f"0x{m:05X} {n}{stick_txt}  # t={t/1000:.2f}s dur={dur/1000:.2f}s"); t += dur
    out = os.path.join(rec_dir, "replay.txt")
    open(out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"{len(ev)} recorded controller events -> {len(lines)} replay commands, {t/1000:.1f} s -> {out}")
    return out

def play(rec_dir, pad_file, t_from, t_to):
    path = os.path.join(rec_dir, "replay.txt")
    if not os.path.exists(path): path = convert(rec_dir)
    cmds = []
    for line in open(path, encoding="utf-8"):
        body, _, note = line.partition("#"); mm = re.search(r"t=([\d.]+)s", note)
        if body.strip(): cmds.append((float(mm.group(1)) if mm else 0.0, body.strip()))
    cmds = [c for c in cmds if t_from <= c[0] < t_to]
    print(f"replaying {len(cmds)} commands into {pad_file}")
    for i, (t, c) in enumerate(cmds):
        for _ in range(600):                      # wait until the game took the previous command (file emptied)
            if not os.path.exists(pad_file) or os.path.getsize(pad_file) == 0: break
            time.sleep(0.01)
        else:
            print(f"stopped at command {i}: the game did not take the previous one within 6 s (not running, or PAD_FILE unset)"); return 1
        open(pad_file, "w").write(c)
    print("replay finished"); return 0

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("mode", choices=["convert", "play"]); ap.add_argument("rec")
    ap.add_argument("--pad-file", default=DEFAULT_PAD); ap.add_argument("--from", dest="t_from", type=float, default=0.0)
    ap.add_argument("--to", dest="t_to", type=float, default=1e9)
    a = ap.parse_args()
    sys.exit(0 if a.mode == "convert" and convert(a.rec) else play(a.rec, a.pad_file, a.t_from, a.t_to))
