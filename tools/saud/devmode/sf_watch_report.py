# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_watch_report.py -- turn an [sf-watch] trace (trace_t1 exe) into "game function -> save fields it touches".

  python sf_watch_report.py <play_logs\trace_t1_<TS>_watch.csv> [--map <MyGameRecomp_trace_t1.map>] [--frames <frames.csv>]

Host RIP (relative to the image base) is resolved with the link map to the nearest preceding symbol; recompiled game
functions are named func_XXXXXXXX = their guest address. Guest LR (the caller) is shown as a guest address.
Output (next to the csv): <name>_report.md with
  * per game function: reads/writes, save-offset ranges, hits, first time (s since the run's first frame),
  * per save-offset block (64 bytes): which functions touch it (a field map in the making).
"""
import argparse, bisect, collections, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
AP = argparse.ArgumentParser(); AP.add_argument("csv")
AP.add_argument("--map", default=os.path.join(HERE, "..", "fixT1_watch", "build", "MyGameRecomp_trace_t1.map"))
AP.add_argument("--frames"); A = AP.parse_args()

syms = []
for l in open(A.map, errors="replace"):
    m = re.match(r"\s*\w{4}:\w{8}\s+(\S+)\s+([0-9a-fA-F]{16})\s", l)
    if m and m.group(2).startswith("00000001400"):
        nm = m.group(1); g = re.search(r"func_[0-9A-Fa-f]{8}", nm)
        syms.append((int(m.group(2), 16) - 0x140000000, g.group(0) if g else nm.lstrip("?").split("@@")[0]))
syms.sort(); addrs = [s[0] for s in syms]
def sym(rel):
    i = bisect.bisect_right(addrs, rel) - 1
    return syms[i][1] if i >= 0 else "?"

t0 = None
if A.frames and os.path.exists(A.frames):
    for l in open(A.frames, errors="replace"):
        p = l.split(",")
        if p[0].isdigit(): t0 = int(p[1]); break
rows = []; head = ""
for l in open(A.csv, errors="replace"):
    if l.startswith("#"): head = l.strip(); continue
    p = l.strip().split(",")
    if len(p) != 6 or not p[0].startswith("0x"): continue
    rows.append(dict(off=int(p[0], 16), w=int(p[1]), rip=int(p[2], 16), lr=int(p[3], 16), hits=int(p[4]), tick=int(p[5])))
if t0 is None and rows: t0 = min(r["tick"] for r in rows)
byf = collections.defaultdict(lambda: dict(r=0, w=0, offs=set(), first=1e18, lrs=collections.Counter()))
byblk = collections.defaultdict(collections.Counter)
for r in rows:
    f = sym(r["rip"]); d = byf[f]
    d["w" if r["w"] else "r"] += r["hits"]; d["offs"].add(r["off"]); d["first"] = min(d["first"], r["tick"]); d["lrs"][r["lr"]] += r["hits"]
    byblk[r["off"] // 64 * 64][f + ("(W)" if r["w"] else "")] += r["hits"]
def ranges(offs):
    o = sorted(offs); out = []; s = e = o[0]
    for x in o[1:]:
        if x <= e + 8: e = x
        else: out.append((s, e)); s = e = x
    out.append((s, e)); return ", ".join(f"0x{a:05X}" + (f"-0x{b:05X}" if b != a else "") for a, b in out[:8]) + (" ..." if len(out) > 8 else "")
txt = [f"# sf-watch report: {os.path.basename(A.csv)}", "", head, "", f"{len(rows)} (offset, function, caller) entries", "",
       "## Game functions touching the progress structure", "", "| function | reads | writes | first (s) | save offsets | top callers (guest LR) |", "|---|---|---|---|---|---|"]
for f, d in sorted(byf.items(), key=lambda kv: kv[1]["first"]):
    txt.append(f"| {f} | {d['r']} | {d['w']} | {(d['first'] - t0) / 1000:.1f} | {ranges(d['offs'])} | "
               + ", ".join(f"0x{lr:08X}" for lr, _ in d["lrs"].most_common(3)) + " |")
txt += ["", "## Save-offset blocks (64 bytes) and who touches them", "", "| block | functions (hits) |", "|---|---|"]
for b in sorted(byblk):
    txt.append(f"| 0x{b:05X} | " + ", ".join(f"{k} {v}" for k, v in byblk[b].most_common(5)) + " |")
out = A.csv[:-4] + "_report.md"; open(out, "w", encoding="utf-8").write("\n".join(txt)); print(out); print("\n".join(txt[:30]))
