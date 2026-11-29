#!/usr/bin/env python
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_doctor.py -- Strikeforce native-port log doctor.  Integrates the SAUD Recomp Doctor (orig/doctor.py) and the
SAUD Auto Bisect search (bisect_orig/auto_bisect.py) with OUR logs, so existing play_logs are analysed before the game is launched again.

  python sf_doctor.py index  [--max-mb 150] [--dir play_logs]      scan every *_stderr.log once (cached in out/doctor/log_index.json)
  python sf_doctor.py scan   [LOG ...] [--max-mb 150]               verdict table (HEALTHY / DEGRADED / FREEZE-SUSPECT / CRASH / UNKNOWN)
  python sf_doctor.py events LOG [--out DIR]                        write native.jsonl (lock events + checkpoints) for doctor.py
  python sf_doctor.py locks  LOG                                    SAUD doctor lock analysis on LWM-BLOCK/LWM-GOT events
  python sf_doctor.py compare LOG --rpcs3 RPCS3.log                 checkpoint diff (files opened, movies) native vs RPCS3 reference
  python sf_doctor.py bisect --predicate NAME [--dir play_logs]     first log (by time) where a predicate flips, using auto_bisect.search

Everything here READS logs only.  No game, no process, no project source is touched.  Verdicts are heuristics ("suspected"), never proof.
"""
import argparse, collections, glob, importlib.util, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
OUT = os.path.join(HERE, "..", "out", "doctor")
LOGDIR = os.path.join(ROOT, "play_logs")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def doctor():
    return _load("saud_doctor", os.path.join(HERE, "orig", "doctor.py"))


def bisect_mod():
    return _load("saud_bisect", os.path.join(HERE, "bisect_orig", "auto_bisect.py"))


# ---------------------------------------------------------------- one-pass log scan
SIGS = {
    "task_pool_exhausted": re.compile(r"no free task id"),
    "sema_gave_up": re.compile(r"\[SEMA\] acquire gave up"),
    "crash": re.compile(r"EXCEPTION_|access violation|0xC0000005|Unhandled exception|\[CRASH\]"),
    "unresolved_indirect": re.compile(r"\[ppu\] unresolved indirect call"),
    "mfc_rejected": re.compile(r"\[mfc\] REJECTED"),
    "decode_error": re.compile(r"fn=DecodeError|decode FAILED"),
    "atrac_onmem_err": re.compile(r"fn=GetStreamDataInfo .*rc=0x80610341"),
    "atrac_gsdi_seen": re.compile(r"^\[sf-atrac\] fn=GetStreamDataInfo"),
}
RE_FLIPS = re.compile(r"^\[sf-frame\] flips=(\d+) rendered=(\d+)")
RE_DROPFLIPS = re.compile(r"\[D3D12 drops\] flips=(\d+)")
RE_PACE = re.compile(r"^\[sf-pace1801\] presents=\d+ in [\d.]+s = ([\d.]+) game fps")
RE_LWM_B = re.compile(r"^\[LWM-BLOCK\] tid=(\d+) lwm=0x([0-9A-Fa-f]+) owner=(\d+)")
RE_LWM_G = re.compile(r"^\[LWM-GOT\] tid=(\d+) lwm=0x([0-9A-Fa-f]+)")
RE_FSOPEN = re.compile(r"^\[fs\] open '([^']+)'")
RE_MOVIE = re.compile(r"^\[sf-movie\] OpenStream .*[\\/](movie\d+\.pam)")
RE_THREAD = re.compile(r'^\[SYS\] sys_ppu_thread_create tid=(\d+) name="([^"]*)" entry=0x([0-9A-Fa-f]+)')
RE_WAIT = re.compile(r"^\[WAIT\] (\w+)\((.*?)\) tid=(\d+)")


def scan_log(path):
    r = dict(path=path, size=os.path.getsize(path), mtime=os.path.getmtime(path), lines=0, sigs={}, first_line={},
             flips=[], rendered=[], fps=[], lwm=[], opens=[], movies=[], threads=[], last_wait={}, tail_marker="")
    cnt = collections.Counter(); first = {}
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for n, ln in enumerate(f, 1):
            r["lines"] = n
            c = ln[:1]
            if c == "[":
                m = RE_FLIPS.match(ln)
                if m:
                    r["flips"].append((n, int(m.group(1)))); r["rendered"].append((n, int(m.group(2)))); continue
                m = RE_PACE.match(ln)
                if m:
                    r["fps"].append((n, float(m.group(1)))); continue
                if ln.startswith("[LWM-"):
                    m = RE_LWM_B.match(ln)
                    if m and len(r["lwm"]) < 5000:
                        r["lwm"].append(("B", int(m.group(1)), m.group(2).upper(), int(m.group(3)), n)); continue
                    m = RE_LWM_G.match(ln)
                    if m and len(r["lwm"]) < 5000:
                        r["lwm"].append(("G", int(m.group(1)), m.group(2).upper(), 0, n)); continue
                elif ln.startswith("[sf-lc] task_create"):
                    r["task_create"] = r.get("task_create", 0) + 1
                elif ln.startswith("[sf-lc] task_exit"):
                    r["task_exit"] = r.get("task_exit", 0) + 1
                elif ln.startswith("[sf-lwc]"):
                    r["has_lwc"] = True
                elif ln.startswith("[fs] open"):
                    m = RE_FSOPEN.match(ln)
                    if m and len(r["opens"]) < 20000:
                        r["opens"].append((n, m.group(1)))
                elif ln.startswith("[sf-movie] OpenStream"):
                    m = RE_MOVIE.match(ln)
                    if m:
                        r["movies"].append((n, m.group(1)))
                elif ln.startswith("[SYS] sys_ppu_thread_create"):
                    m = RE_THREAD.match(ln)
                    if m and len(r["threads"]) < 2000:
                        r["threads"].append((n, int(m.group(1)), m.group(2), m.group(3).upper()))
                elif ln.startswith("[WAIT]"):
                    m = RE_WAIT.match(ln)
                    if m:
                        r["last_wait"][int(m.group(3))] = (n, m.group(1), m.group(2)[:60])
                        continue
            # cheap signature test: only lines containing a trigger word
            if ("no free" in ln or "gave up" in ln or "EXCEPTION" in ln or "access violation" in ln or "0xC0000005" in ln
                    or "Unhandled" in ln or "[CRASH]" in ln or "unresolved indirect" in ln or "REJECTED" in ln
                    or "DecodeError" in ln or "FAILED" in ln or "0x80610341" in ln or "fn=GetStreamDataInfo" in ln):
                for k, rx in SIGS.items():
                    if rx.search(ln):
                        cnt[k] += 1; first.setdefault(k, n)
    r["sigs"] = dict(cnt); r["first_line"] = first
    # fallback progress marker for older builds: "[D3D12 drops] flips=N" lines in the companion stdout log
    r["sflips"] = []
    so = path.replace("_stderr.log", "_stdout.log")
    if os.path.exists(so) and os.path.getsize(so) < 400 * 1024 * 1024:
        with open(so, "r", encoding="utf-8", errors="replace") as f:
            for n, ln in enumerate(f, 1):
                if ln.startswith("[D3D12 drops]"):
                    m = RE_DROPFLIPS.search(ln)
                    if m:
                        r["sflips"].append((n, int(m.group(1))))
        r["stdout_lines"] = n if r["sflips"] or os.path.getsize(so) else 0
    r["ver"] = 5
    return r


def verdict(r):
    """Return (verdict, reasons).  Heuristic -- see README_SF_DOCTOR.md for validation."""
    why = []
    s = r["sigs"]
    if s.get("crash"):
        return "CRASH", ["crash signature x%d (first line %d)" % (s["crash"], r["first_line"]["crash"])]
    if s.get("task_pool_exhausted"):
        why.append("SPURS task pool exhausted x%d (first line %d)" % (s["task_pool_exhausted"], r["first_line"]["task_pool_exhausted"]))
    if s.get("sema_gave_up"):
        why.append("semaphore acquire gave up x%d" % s["sema_gave_up"])
    tc, te = r.get("task_create", 0), r.get("task_exit", 0)
    if tc >= 100 and te == 0:
        why.append("%d SPURS tasks created and none ever exited: the 128-slot task pool fills up and never drains" % tc)
    fl = r["flips"]
    if len(fl) >= 4:
        tail = fl[-3:]
        if tail[0][1] == tail[1][1] == tail[2][1] and r["lines"] - tail[0][0] > 2000:
            why.append("frame counter stuck at flips=%d for the last 3 reports while the log kept growing (%d lines)" % (tail[0][1], r["lines"] - tail[0][0]))
    if why:
        return "FREEZE-SUSPECT", why
    fps = [v for _, v in r["fps"]]
    if len(fps) >= 6:
        low = sum(1 for v in fps[-6:] if v < 20)
        if low >= 4:
            return "DEGRADED", ["fps below 20 in %d of the last 6 pace reports (min %.1f)" % (low, min(fps[-6:]))]
    sf = r.get("sflips", [])
    if not fl and not fps and len(sf) >= 4:
        tail = sf[-3:]
        if tail[0][1] == tail[1][1] == tail[2][1]:
            return "FREEZE-SUSPECT", ["stdout frame counter stuck at flips=%d for the last 3 [D3D12 drops] reports" % tail[0][1]]
        return "HEALTHY", ["no crash/stall/pool signature; stdout flips advanced to %d (older build, stderr has no frame lines)" % sf[-1][1]]
    if not fl and not fps:
        return "UNKNOWN", ["no frame progress lines in stderr or stdout (older build or a very short run)"]
    return "HEALTHY", ["no crash/stall/pool signature; %d frame reports, last fps %s" % (len(fl), ("%.1f" % fps[-1]) if fps else "n/a")]


# ---------------------------------------------------------------- cache
def cache_path():
    os.makedirs(OUT, exist_ok=True)
    return os.path.join(OUT, "log_index.json")


def load_index():
    p = cache_path()
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def build_index(logdir, max_mb, paths=None, verbose=True):
    idx = load_index()
    files = paths or sorted(glob.glob(os.path.join(logdir, "*_stderr.log")), key=os.path.getmtime)
    skipped = []
    t0 = time.time()
    for p in files:
        key = os.path.abspath(p); st = os.stat(p)
        e = idx.get(key)
        if e and e["size"] == st.st_size and abs(e["mtime"] - st.st_mtime) < 1 and e.get("ver") == 5:
            continue
        if st.st_size > max_mb * 1024 * 1024:
            skipped.append((p, st.st_size)); continue
        ts = time.time(); r = scan_log(p); idx[key] = r
        if verbose:
            print("  scanned %-58s %6.1f MB %9d lines in %5.1fs" % (os.path.basename(p), st.st_size / 1e6, r["lines"], time.time() - ts), flush=True)
    json.dump(idx, open(cache_path(), "w"))
    if verbose:
        print("index: %d logs cached, %d skipped (> %d MB), %.0fs" % (len(idx), len(skipped), max_mb, time.time() - t0))
        for p, s in skipped:
            print("  skipped %s (%d MB)" % (os.path.basename(p), s // 1048576))
    return idx


# ---------------------------------------------------------------- events for the SAUD doctor
def lock_events(r):
    """LWM-BLOCK/LWM-GOT -> doctor events.  BLOCK shows the CURRENT owner field of the lwmutex, so it is emitted as an
    acquire by that owner (snapshot) followed by a wait; GOT is an acquire.  No release lines exist in our logs, so
    ownership is only as fresh as the last snapshot: results are SUSPECTED cycles only."""
    ev = []
    owner_of, pending = {}, {}
    for kind, tid, lock, owner, n in r["lwm"]:
        if kind == "B":
            if owner and owner != tid and owner_of.get(lock) != owner:
                # snapshot: the lwmutex's owner field says `owner` holds it.  The doctor clears a thread's pending wait on
                # every acquire, so re-emit the owner's wait right after, or a real deadlock would be hidden.
                ev.append(dict(event="acquire", thread=str(owner), lock=lock, line=n)); owner_of[lock] = owner
                if owner in pending:
                    ev.append(dict(event="wait", thread=str(owner), lock=pending[owner], line=n))
            ev.append(dict(event="wait", thread=str(tid), lock=lock, line=n)); pending[tid] = lock
        else:
            ev.append(dict(event="acquire", thread=str(tid), lock=lock, line=n)); owner_of[lock] = tid; pending.pop(tid, None)
    return ev


def dedupe(ev):
    """Keep the first occurrence of each checkpoint name.  RPCS3 opens a file once per thread/stage and the native
    player opens it once, so occurrence counts differ for reasons that are not bugs; the question is which FILES were reached."""
    seen, out = set(), []
    for e in ev:
        if e.get("event") == "checkpoint":
            if e["name"] in seen:
                continue
            seen.add(e["name"])
        out.append(e)
    return out


def checkpoints(r):
    ev = []
    for n, p in r["opens"]:
        if p.startswith("/dev_bdvd/"):
            ev.append(dict(event="checkpoint", name="open:" + p.split("/PS3_GAME/", 1)[-1], state={}, line=n))
    for n, m in r["movies"]:
        ev.append(dict(event="checkpoint", name="movie:" + m, state={}, line=n))
    return dedupe(ev)


RE_RPCS3_OPEN = re.compile(r"sys_fs_open\(\): fd=\d+, Regular file, '([^']+)'")


def rpcs3_checkpoints(path):
    ev = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for n, ln in enumerate(f, 1):
            m = RE_RPCS3_OPEN.search(ln)
            if m and m.group(1).startswith("/dev_bdvd/"):
                name = m.group(1).split("/PS3_GAME/", 1)[-1]
                ev.append(dict(event="checkpoint", name="open:" + name, state={}, line=n))
                if name.lower().endswith(".pam"):
                    ev.append(dict(event="checkpoint", name="movie:" + os.path.basename(name), state={}, line=n))
    return dedupe(ev)


# ---------------------------------------------------------------- commands
def resolve(paths, max_mb):
    if paths:
        return [os.path.abspath(p) for p in paths]
    return sorted(glob.glob(os.path.join(LOGDIR, "*_stderr.log")), key=os.path.getmtime)


def cmd_index(a):
    build_index(a.dir, a.max_mb)


def cmd_scan(a):
    files = resolve(a.logs, a.max_mb)
    idx = build_index(LOGDIR, a.max_mb, paths=files, verbose=False)
    print("%-52s %7s %9s  %-15s %s" % ("log", "MB", "lines", "verdict", "reason / signatures"))
    summ = collections.Counter()
    for p in files:
        r = idx.get(os.path.abspath(p))
        if not r:
            print("%-52s %7.1f %9s  %-15s %s" % (os.path.basename(p)[:52], os.path.getsize(p) / 1e6, "-", "NOT-SCANNED", "bigger than --max-mb"))
            summ["NOT-SCANNED"] += 1; continue
        v, why = verdict(r); summ[v] += 1
        if a.only and v not in a.only.split(","):
            continue
        print("%-52s %7.1f %9d  %-15s %s | %s" % (os.path.basename(p)[:52], r["size"] / 1e6, r["lines"], v, "; ".join(why)[:110],
                                                   ",".join("%s=%d" % kv for kv in sorted(r["sigs"].items()))))
    print("\nverdicts:", dict(summ))


def cmd_events(a):
    r = build_index(LOGDIR, 10 ** 6, paths=[os.path.abspath(a.log)], verbose=False)[os.path.abspath(a.log)]
    out = os.path.abspath(a.out or OUT); os.makedirs(out, exist_ok=True)
    name = os.path.basename(a.log).replace("_stderr.log", "")
    p = os.path.join(out, name + ".native.jsonl")
    ev = lock_events(r) + checkpoints(r)
    with open(p, "w", encoding="utf-8") as f:
        for e in ev:
            f.write(json.dumps(e) + "\n")
    print("wrote", p, "(%d events: %d lock, %d checkpoints)" % (len(ev), len(lock_events(r)), len(checkpoints(r))))
    return p


def cmd_locks(a):
    r = build_index(LOGDIR, 10 ** 6, paths=[os.path.abspath(a.log)], verbose=False)[os.path.abspath(a.log)]
    ev = lock_events(r)
    res = doctor().analyze(ev)
    # doctor lists every cycle ever seen; what matters for a freeze is a cycle that is STILL pending at the end
    pend = res["pending_waits"]
    active = []
    for c in res["suspected_cycles"]:
        if all(t in pend for t in c):
            active.append(c)
    print("lwmutex events: %d (log keeps only the first ~40 BLOCK/GOT pairs per run unless PS3_LWMUTEX_TRACE/in-pump)" % len(ev))
    print(json.dumps(dict(suspected_cycles_ever=res["suspected_cycles"], cycles_still_pending_at_end=active,
                          pending_waits=pend, warnings=res["warnings"][:5], event_counts=res["event_counts"]), indent=1))
    if r["last_wait"]:
        print("last [WAIT] per thread (event queue/flag/semaphore waits, no owner -> not part of the lock graph):")
        for t, (n, fn, args) in sorted(r["last_wait"].items())[:12]:
            print("  tid %-3d line %-8d %s(%s)" % (t, n, fn, args))


def cmd_compare(a):
    r = build_index(LOGDIR, 10 ** 6, paths=[os.path.abspath(a.log)], verbose=False)[os.path.abspath(a.log)]
    nat = checkpoints(r); ref = rpcs3_checkpoints(a.rpcs3)
    res = doctor().compare(ref, nat)
    miss_native = [d["checkpoint"][0] for d in res["differences"] if d.get("missing") == "native"]
    miss_ref = [d["checkpoint"][0] for d in res["differences"] if d.get("missing") == "reference"]
    print("reference checkpoints: %d, native: %d, matched: %d, comparable: %s" % (len(ref), len(nat), res["matched_checkpoints"], res["comparable"]))
    nm = sorted(set(miss_native)); rm = sorted(set(miss_ref))
    print("\nopened by RPCS3 but NOT by native (%d distinct):" % len(nm))
    for n in nm[:40]:
        print("   ", n)
    print("\nopened by native but not by RPCS3 (%d distinct):" % len(rm))
    for n in rm[:15]:
        print("   ", n)


PREDICATES = {
    # name: (description, function(record)->0 good / 1 bad / 125 unknown)
    "has_lwc_log": ("log contains the 1801 hybrid-lwcond banner", None),
    "voice_bin_opened": ("Voice.bin was opened", None),
    "task_pool_exhausted": ("SPURS task pool exhausted", None),
    "onmem_error_returned": ("cellAtracGetStreamDataInfo returned ALLDATA_IS_ONMEMORY", None),
}


def pred(name, r):
    if name == "voice_bin_opened":
        return 1 if any("Sound/Voice.bin" in p for _, p in r["opens"]) else 0
    if name == "task_pool_exhausted":
        return 1 if r["sigs"].get("task_pool_exhausted") else 0
    if name == "onmem_error_returned":
        return 1 if r["sigs"].get("atrac_onmem_err") else 0
    if name == "has_frame_counter":
        return 1 if (r["flips"] or r.get("sflips")) else 0
    if name == "has_lwc_log":
        return 1 if r.get("has_lwc") else 0
    raise SystemExit("unknown predicate " + name)


def cmd_bisect(a):
    idx = build_index(a.dir, a.max_mb, verbose=False)
    recs = sorted((r for r in idx.values() if r["lines"] >= 50), key=lambda r: r["mtime"])   # empty/aborted logs would break monotonicity
    if a.name:
        recs = [r for r in recs if a.name in os.path.basename(r["path"])]
    if len(recs) < 2:
        raise SystemExit("need at least two scanned logs")
    sig = bisect_mod().search
    t = lambda r: pred(a.predicate, r)
    first = recs[0], recs[-1]
    print("oldest: %s -> %s | newest: %s -> %s" % (os.path.basename(first[0]["path"]), t(first[0]), os.path.basename(first[1]["path"]), t(first[1])))
    try:
        res = sig(recs, t)
    except RuntimeError as e:
        raise SystemExit("not bisectable: %s (the predicate must be 0 on the oldest log and 1 on the newest, and flip once)" % e)
    i = recs.index(res)
    print("first log where '%s' is true: %s  (previous: %s)" % (a.predicate, os.path.basename(res["path"]), os.path.basename(recs[i - 1]["path"])))
    flips = sum(1 for x, y in zip(recs, recs[1:]) if t(x) != t(y))
    print("note: the predicate changes value %d time(s) over %d logs; bisect assumes exactly 1 (monotonic) -- %s" % (flips, len(recs), "OK" if flips == 1 else "NOT MONOTONIC, the answer is only one of the transitions"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="c", required=True)
    p = sub.add_parser("index"); p.add_argument("--dir", default=LOGDIR); p.add_argument("--max-mb", type=int, default=150); p.set_defaults(f=cmd_index)
    p = sub.add_parser("scan"); p.add_argument("logs", nargs="*"); p.add_argument("--max-mb", type=int, default=150); p.add_argument("--only", default=""); p.set_defaults(f=cmd_scan)
    p = sub.add_parser("events"); p.add_argument("log"); p.add_argument("--out", default=""); p.set_defaults(f=cmd_events)
    p = sub.add_parser("locks"); p.add_argument("log"); p.set_defaults(f=cmd_locks)
    p = sub.add_parser("compare"); p.add_argument("log"); p.add_argument("--rpcs3", required=True); p.set_defaults(f=cmd_compare)
    p = sub.add_parser("bisect"); p.add_argument("--predicate", required=True); p.add_argument("--dir", default=LOGDIR); p.add_argument("--max-mb", type=int, default=150)
    p.add_argument("--name", default=""); p.set_defaults(f=cmd_bisect)
    a = ap.parse_args(); a.f(a)


if __name__ == "__main__":
    main()
