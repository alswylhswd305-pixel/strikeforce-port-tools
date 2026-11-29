# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_sync_replay.py -- SAUD Replay v2: replay a recorded session in step with the game's own load points.

  python sf_sync_replay.py plan <rec>        -> <rec>/sync_plan.json, prints the anchors (offline, no game)
  python sf_sync_replay.py play <rec> --pad-file F --stderr <new run's stderr log> --log <events.jsonl> [--t0 EPOCH]

Why a v2: saud_replay.py turns the recording into holds of N pad polls at a fixed 60 polls/s. The game does not poll
at a fixed rate (the operator's battle ran at 22 fps) and load times differ run to run, so presses drift, and one
early or late press in a menu sends the run somewhere else. Here:
  * input follows the RECORDED WALL CLOCK (the operator's own timing). It is written to PAD_FILE as 2-poll holds that
    are refreshed continuously, so a change reaches the game within ~2 polls whatever the poll rate is;
  * the recorded run's asset-cache opens (the game's load points, from its stderr log) become ANCHORS. When the replay
    reaches an anchor's time before the new run has opened that asset, input pauses (stick centred, no buttons) until
    it does; when the new run gets there first, the replay jumps ahead to the anchor. Load-time differences therefore
    never shift the inputs that follow a load. The replay clock never runs backwards (no press is sent twice);
  * if an anchor does not come, the last confirm press (START/CROSS) before it is repeated (at most 3 times, what a
    player does when a press did not register); after --anchor-timeout seconds the run is reported DESYNCED there.
Original log timing comes from the [sf-ft] SLOW frame lines (about one per second), so each anchor is a window
[lb, ub] in recorded time: the replay waits at ub and jumps to the middle.
Exit codes: 0 replayed to the end, 2 desynced (log says where), 3 missing input files.
"""
import argparse, bisect, ctypes, importlib.util, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LOGS = os.path.join(ROOT, "play_logs")
_spec = importlib.util.spec_from_file_location("saud_replay", os.path.join(HERE, "saud_replay.py"))
SR = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(SR)
OPEN_RE = re.compile(rb"open '/dev_hdd1/cache/BLUS30471/(\d+)'")
CONFIRM = SR.PS3["START"] | SR.PS3["CROSS"]
def tick():
    """Local time of day in ms: the SAME clock as the frame log's wall_ms column (rsx_d3d12_backend.c ft_wall_ms uses
    GetLocalTime) and the recorder's start_wall_ms. (Fixed 2026-11-29: GetTickCount64 was used before = wrong domain.)"""
    t = time.localtime(); f = time.time() % 1
    return int(((t.tm_hour * 60 + t.tm_min) * 60 + t.tm_sec) * 1000 + f * 1000)

def build_plan(rec, gap=1.5):
    info = json.load(open(os.path.join(rec, "session.json"), encoding="utf-8"))
    sess, st = info["session"], info["start_wall_ms"]; end_s = (info["stop_wall_ms"] - st) / 1000.0
    mp = SR.load_map(); segs = []; cur = None; t_prev = 0.0
    for l in open(os.path.join(rec, "inputs.jsonl"), encoding="utf-8"):
        if not l.strip(): continue
        e = json.loads(l); s = SR.to_ps3(e, mp)
        if s != cur:
            if cur is not None: segs.append((t_prev, e["t_ms"] / 1000.0, cur))
            cur = s; t_prev = e["t_ms"] / 1000.0
    if cur is not None: segs.append((t_prev, end_s, cur))
    out_segs = []
    for a, b, (mask, stick) in segs:
        if b <= a: continue
        if stick is not None: out_segs.append([round(a, 3), round(b, 3), mask | 0x10000, stick[0], stick[1]])
        elif mask: out_segs.append([round(a, 3), round(b, 3), mask, -1, -1])
        else: out_segs.append([round(a, 3), round(b, 3), 0x10000, 128, 128])
    wall = {}
    for l in open(os.path.join(LOGS, sess + "_frames.csv"), errors="replace"):
        p = l.split(",")
        if p[0].isdigit(): wall[int(p[0])] = int(p[1])
    rows = []; pend = []; prev = None
    for l in open(os.path.join(LOGS, sess + "_stderr.log"), "rb"):
        m = re.match(rb"\[sf-ft\] \S+ SLOW frame n=(\d+)", l)
        if m:
            n = int(m.group(1)); rows += [(oid, pn, n) for oid, pn in pend]; pend = []; prev = n; continue
        m = OPEN_RE.search(l)
        if m: pend.append((m.group(1).decode(), prev))
    rows += [(oid, pn, None) for oid, pn in pend]
    anchors = []; last_lb = -99.0
    for oid, pn, nn in rows:
        lb = (wall[pn] - st) / 1000.0 if pn in wall else 0.0
        ub = (wall[nn] - st) / 1000.0 if nn in wall else lb + 2.0
        if lb - last_lb > gap and lb >= 1.0 and ub < end_s:
            anchors.append({"id": oid, "lb": round(lb, 3), "ub": round(ub, 3), "mid": round((lb + ub) / 2, 3)})
        last_lb = lb
    plan = {"rec": rec, "session": sess, "start_wall_ms": st, "end_s": round(end_s, 3), "segments": out_segs, "anchors": anchors}
    json.dump(plan, open(os.path.join(rec, "sync_plan.json"), "w", encoding="utf-8"), indent=0)
    return plan

class Tail:
    def __init__(s, path): s.path, s.pos, s.buf, s.opens = path, 0, b"", []
    def poll(s):
        try:
            with open(s.path, "rb") as f:
                f.seek(s.pos); data = f.read(); s.pos += len(data)
        except OSError: return
        s.buf += data; *lines, s.buf = s.buf.split(b"\n")
        for l in lines:
            m = OPEN_RE.search(l)
            if m: s.opens.append((m.group(1).decode(), time.time(), tick()))

def play(rec, pad, stderr, logp, t0, anchor_timeout, hold=2, until=None):
    plan = build_plan(rec); segs = plan["segments"]; anchors = plan["anchors"]; end_s = plan["end_s"]
    starts = [s[0] for s in segs]
    log = open(logp, "a", encoding="utf-8")
    def ev(kind, **kw):
        kw.update(ev=kind, wall=round(time.time(), 3), tick=tick()); log.write(json.dumps(kw) + "\n"); log.flush()
    try: ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception: pass
    tail = Tail(stderr); k = 0; p = 0
    base_orig, base_wall = 0.0, t0; paused = False; pause_t = 0.0; retries = 0; next_retry = 0.0; forced = None
    written = None; taken = 0; taken_last = 0; last_stat = time.time(); last_tail = 0.0; rc = 0
    ev("start", anchors=len(anchors), segments=len(segs), end_s=end_s, t0=t0)
    seg_end = [0.0]; stop_at = [None]   # --until-anchor: hand the game over (pad idle) N s after that anchor
    def state_at(t):
        i = bisect.bisect_right(starts, t) - 1
        if i < 0 or t >= segs[i][1]: seg_end[0] = t; return (0x10000, 128, 128)
        seg_end[0] = segs[i][1]
        return tuple(segs[i][2:5])
    def hold_for(st, orig):
        # cellPad clears the PAD_FILE stick flag BEFORE applying it on the last poll of each hold (buttons are applied),
        # so with 2-poll holds every other poll lost the stick and the character never walked (n3 runs, 2026-11-29).
        # A deflected stick gets a hold as long as its recorded segment (28 polls/s), capped at 12 for responsiveness.
        if st[1] >= 0 and (st[1], st[2]) != (128, 128):
            return max(hold, min(12, int((seg_end[0] - orig) * 28)))
        return hold
    while True:
        now = time.time()
        if now - last_tail >= 0.05:
            tail.poll(); last_tail = now
            while k < len(anchors):
                hit = next((j for j in range(p, len(tail.opens)) if tail.opens[j][0] == anchors[k]["id"]), None)
                if hit is None: break
                a = anchors[k]; cur = pause_t if paused else base_orig + (now - base_wall)
                new_orig = max(a["mid"], cur)
                ev("anchor", k=k, id=a["id"], orig_before=round(cur, 3), orig_after=round(new_orig, 3),
                   lead_s=round(cur - a["mid"], 3), waited_s=round(now - paused_since, 3) if paused else 0.0, retries=retries)
                base_orig, base_wall = new_orig, now; paused = False; retries = 0; forced = None
                p = hit + 1; k += 1
                if until and a["id"] == until[0] and stop_at[0] is None: stop_at[0] = now + until[1]
        if stop_at[0] is not None and now >= stop_at[0]:
            ev("until", id=until[0], orig=round(base_orig + (now - base_wall), 3)); break
        orig = pause_t if paused else base_orig + (now - base_wall)
        if not paused and k < len(anchors) and orig >= anchors[k]["ub"]:
            paused = True; pause_t = anchors[k]["ub"]; paused_since = now; next_retry = now + 8.0
            ev("pause", k=k, id=anchors[k]["id"], orig=round(pause_t, 3)); orig = pause_t
        if paused:
            # forced = list of (state, until): played in order. Retries 1-3 repeat the last confirm press (a press that did
            # not register); retries 4-9 first nudge 0.35 s further in the last recorded walking direction before that
            # anchor, then confirm (open-loop walking drifts a few steps in a 3D world; this is what a player does).
            while forced and now >= forced[0][1]: forced = forced[1:]
            if now >= next_retry and retries < 9:
                ub = anchors[k]["ub"]
                conf = [s for s in segs if s[1] <= ub + 0.01 and s[2] & CONFIRM]
                walk = [s for s in segs if s[1] <= ub + 0.01 and s[3] >= 0 and (s[3], s[4]) != (128, 128)]
                if conf:
                    c = conf[-1]; seq = []; t = now
                    if retries >= 3 and walk:
                        w = walk[-1]; seq.append(((w[2], w[3], w[4]), t + 0.35)); t += 0.35
                        seq.append(((0x10000, 128, 128), t + 0.25)); t += 0.25
                    # the recorded confirm SEQUENCE of the last 1.5 s before the load (talk + "yes" = two presses), with
                    # the operator's own spacing; a single press only opened the prompt (n3b_battle2, gate guard)
                    burst = [s for s in conf if s[0] >= anchors[k]["lb"] - 1.5] or [c]
                    for j, s in enumerate(burst):
                        seq.append(((s[2], s[3], s[4]), t + max(0.15, s[1] - s[0]))); t += max(0.15, s[1] - s[0])
                        gap = (burst[j + 1][0] - s[1]) if j + 1 < len(burst) else 0.0
                        if gap > 0: seq.append(((0x10000, 128, 128), t + gap)); t += gap
                    forced = seq; retries += 1
                    ev("retry", k=k, id=anchors[k]["id"], mask=hex(c[2]), at_orig=c[0], presses=len(burst), nudge=retries > 3)
                next_retry = now + 4.0
            if now - paused_since > anchor_timeout:
                ev("desync", k=k, id=anchors[k]["id"], orig=round(pause_t, 3), waited_s=round(now - paused_since, 1),
                   opens_seen=len(tail.opens), last_opens=[o[0] for o in tail.opens[-12:]]); rc = 2; break
            st = forced[0][0] if forced else (0x10000, 128, 128); seg_end[0] = orig
        else:
            if orig >= end_s: ev("end", orig=round(orig, 3), anchors_matched=k); break
            st = state_at(orig)
        try:
            empty = os.path.getsize(pad) == 0
        except OSError: empty = True
        if empty and written is not None: taken += 1; written = None
        if empty or st != written:          # compare the input state, not the hold length (which shrinks as time passes)
            cmd = "0x%05X %d" % (st[0], hold_for(st, orig)) + (" %d %d" % (st[1], st[2]) if st[1] >= 0 else "")
            try:
                with open(pad, "w") as f: f.write(cmd)
                written = st
            except OSError: pass
        if now - last_stat >= 5.0:
            ev("stat", orig=round(orig, 3), paused=paused, k=k, polls_per_s=round((taken - taken_last) / (now - last_stat), 1))
            taken_last = taken; last_stat = now
        time.sleep(0.001)
    try:
        with open(pad, "w"): pass
    except OSError: pass
    return rc

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("mode", choices=["plan", "play"]); ap.add_argument("rec")
    ap.add_argument("--pad-file", default=SR.DEFAULT_PAD); ap.add_argument("--stderr"); ap.add_argument("--log")
    ap.add_argument("--t0", type=float, default=0.0); ap.add_argument("--anchor-timeout", type=float, default=120.0)
    ap.add_argument("--until-anchor", default="", help="ID[:seconds] -- stop replaying (pad idle, exit 0) that long after this anchor")
    a = ap.parse_args(); rec = os.path.abspath(a.rec)
    until = (a.until_anchor.split(":")[0], float(a.until_anchor.split(":")[1]) if ":" in a.until_anchor else 0.0) if a.until_anchor else None
    for f in ("session.json", "inputs.jsonl"):
        if not os.path.exists(os.path.join(rec, f)): print("missing", f); sys.exit(3)
    if a.mode == "plan":
        pl = build_plan(rec)
        print(f"{len(pl['segments'])} input segments over {pl['end_s']:.1f} s; {len(pl['anchors'])} anchors:")
        for x in pl["anchors"]: print(f"  asset {x['id']:>5}  recorded at {x['lb']:7.2f}-{x['ub']:7.2f} s")
        sys.exit(0)
    sys.exit(play(rec, a.pad_file, a.stderr, a.log or os.path.join(rec, "sync_replay_log.jsonl"), a.t0 or time.time(), a.anchor_timeout,
                  until=until))
