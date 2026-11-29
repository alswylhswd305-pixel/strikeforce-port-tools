# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_stall_report.py -- every freeze/stutter of REAL play sessions, with its cause and its location (read-only).

  python sf_stall_report.py SESSION [SESSION ...] [--min 100] [--out report.md]
  SESSION = play_logs prefix, e.g. golden_g7_20261129-014845 (needs <prefix>_frames.csv from FRAMELOG=1 and
            <prefix>_stderr.log; the per-frame CSV and the '[sf-ft] ... SLOW frame n=' markers come from the exe).

For each frame with dt >= --min ms it reports:
  cause   from the frame's own timing columns: shader-compile (vs/fp misses), pipeline-create (pso misses, render_frame
          dominant), cpu-vertex (draw callbacks), cpu-submit (render_frame), gpu-wait (fence), guest (time outside the
          renderer: PPU/SPU work, loading, waits for the guest command stream)
  where   location fingerprint = the last asset-cache ids the game opened (/dev_hdd1/cache/<title>/<id>) before the
          stall, plus movie/BGM events since the previous slow frame
Then it groups stalls of all sessions by location so the same place can be compared across builds.
Generic except the cache path pattern, which is a parameter (--cachepat).
"""
import argparse, csv, collections, os, re, statistics as st

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LOGS = os.path.join(ROOT, "play_logs")

def load_frames(prefix):
    p = os.path.join(LOGS, prefix + "_frames.csv")
    f = open(p, errors="replace"); f.readline()
    rows = []
    for r in csv.DictReader(f):
        try: rows.append({k: float(v) for k, v in r.items() if k and v not in (None, "")})
        except ValueError: pass
    return rows

def scan_stderr(prefix, cachepat):
    """frame n of each SLOW marker -> (cache ids opened up to that point (last 6), events since previous marker)."""
    rx_mark = re.compile(r"^\[sf-ft\] \d\d:\d\d:\d\d\.\d+ SLOW frame n=(\d+)")
    rx_cache = re.compile(cachepat)
    ctx = {}; last_ids = collections.deque(maxlen=6); since = collections.Counter()
    with open(os.path.join(LOGS, prefix + "_stderr.log"), errors="replace") as f:
        for line in f:
            m = rx_mark.match(line)
            if m:
                ctx[int(m.group(1))] = (tuple(last_ids), dict(since)); since = collections.Counter(); continue
            c = rx_cache.search(line)
            if c: last_ids.append(c.group(1)); since["asset_open"] += 1; continue
            if line.startswith("[sf-movie]"): since["movie"] += 1
            elif "BGMLink" in line: since["bgm"] += 1
            elif line.startswith("[SF-FLUSH]"): since["vb_flush"] += 1
            elif line.startswith("[sf-sc1812] miss"): since["shader_compile"] += 1
            elif line.startswith("[sf-psolib] miss"): since["pipeline_create"] += 1
    return ctx

def cause(r):
    dt = r.get("dt_ms", 0)
    if (r.get("vs_miss", 0) + r.get("fp_miss", 0)) > 0 and r.get("vs_ms", 0) + r.get("fp_ms", 0) > 0.4 * dt: return "shader-compile"
    parts = {"cpu-vertex": r.get("draw_ms", 0), "cpu-submit": r.get("rf_ms", 0) - r.get("fence_ms", 0),
             "gpu-wait": r.get("fence_ms", 0), "guest": r.get("other_ms", 0)}
    k = max(parts, key=parts.get)
    if k == "cpu-submit" and r.get("pso_miss", 0) > 0: return "pipeline-create"
    return k

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("sessions", nargs="+"); ap.add_argument("--min", type=float, default=100)
    ap.add_argument("--out"); ap.add_argument("--cachepat", default=r"open '/dev_hdd1/cache/[A-Z0-9]+/(\d+)'")
    ap.add_argument("--from-wall-ms", type=float, help="only frames at/after this local time (ms since midnight, as in the CSV)")
    ap.add_argument("--to-wall-ms", type=float, help="only frames before this local time")
    a = ap.parse_args(); out = []; byloc = collections.defaultdict(list)
    for s in a.sessions:
        rows = load_frames(s); ctx = scan_stderr(s, a.cachepat)
        if a.from_wall_ms is not None: rows = [r for r in rows if r.get("wall_ms", 0) >= a.from_wall_ms]
        if a.to_wall_ms is not None: rows = [r for r in rows if r.get("wall_ms", 0) < a.to_wall_ms]
        if not rows: out.append(f"\n## {s}\nno frames in the requested window"); continue
        dts = [r["dt_ms"] for r in rows if "dt_ms" in r]; total_s = sum(dts) / 1000
        stalls = [r for r in rows if r.get("dt_ms", 0) >= a.min and r.get("n", 0) > 20]   # skip boot frames
        crowd = [r for r in rows if r.get("draws", 0) >= 4000]
        out.append(f"\n## {s}\n{len(rows)} frames, {total_s:.0f} s, median {st.median(dts):.1f} ms; stalls >= {a.min:.0f} ms: {len(stalls)}"
                   f" (>= 250 ms: {sum(r['dt_ms'] >= 250 for r in stalls)}, >= 1 s: {sum(r['dt_ms'] >= 1000 for r in stalls)})")
        if crowd:
            cd = sorted(r["dt_ms"] for r in crowd)
            out.append(f"crowd frames (>= 4000 draws): {len(crowd)}, median {st.median(cd):.1f} ms ({1000/st.median(cd):.1f} fps), p95 {cd[int(len(cd)*.95)]:.1f} ms")
        cc = collections.Counter(cause(r) for r in stalls)
        out.append("stall causes: " + ", ".join(f"{k} {v}" for k, v in cc.most_common()))
        out.append("| n | t (s) | dt ms | cause | draws | vs/fp/pso miss | location (last asset ids) | events since previous slow frame |")
        out.append("|---|---|---|---|---|---|---|---|")
        for r in sorted(stalls, key=lambda r: -r["dt_ms"])[:25]:
            n = int(r["n"]); ids, ev = ctx.get(n, ((), {}))
            loc = ",".join(ids[-3:]) or "-"
            out.append(f"| {n} | {r['t_ms']/1000:.1f} | {r['dt_ms']:.0f} | {cause(r)} | {int(r.get('draws',0))} | "
                       f"{int(r.get('vs_miss',0))}/{int(r.get('fp_miss',0))}/{int(r.get('pso_miss',0))} | {loc} | "
                       f"{', '.join(f'{k}={v}' for k, v in sorted(ev.items())) or '-'} |")
        for r in stalls:
            ids, _ = ctx.get(int(r["n"]), ((), {}))
            if ids: byloc[ids[-1]].append((s, r["dt_ms"], cause(r)))
    out.append("\n## Same location across sessions (stalls grouped by the last asset id opened before them)")
    out.append("| last asset id | sessions | stalls | worst ms | causes |"); out.append("|---|---|---|---|---|")
    for loc, v in sorted(byloc.items(), key=lambda kv: -max(x[1] for x in kv[1]))[:30]:
        ss = sorted({x[0] for x in v})
        out.append(f"| {loc} | {', '.join(ss)} | {len(v)} | {max(x[1] for x in v):.0f} | "
                   f"{', '.join(f'{k} {c}' for k, c in collections.Counter(x[2] for x in v).most_common())} |")
    text = "\n".join(out); print(text)
    if a.out: open(a.out, "w", encoding="utf-8").write("# Stall report (real play sessions)\n" + text)

if __name__ == "__main__":
    main()
