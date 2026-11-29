# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_mtc_report.py -- SAUD Mouse Tail Catcher report: where PPU threads wait, and what changed between two runs.

  python sf_mtc_report.py RUN_stderr.log [--from S --to S]                  per thread: wait ms/s by (syscall, caller)
  python sf_mtc_report.py A_stderr.log B_stderr.log [--from S --to S] [--top 15]   A/B: which waits grew or shrank

Input: the [mtc] lines a build with [sf-mtc] prints (SF_MTC=1), one block per second:
  [mtc] t=12s host_tid=... ppu_tid=0x... in_syscalls=640 ms/s
  [mtc]    sc=141 timer_usleep  calls= 1234 wait=  215.0 ms max= 1.20 ms caller=func_00528168
Threads are matched across runs by ppu_tid. --from/--to select seconds since the game started (e.g. the village).
Generic: no title knowledge.
"""
import argparse, collections, re, sys

HDR = re.compile(r"\[mtc\] t=(\d+)s host_tid=(\d+) ppu_tid=(\d+) in_syscalls=([\d.]+) ms/s")
ENT = re.compile(r"\[mtc\]\s+sc=(\d+) (\S+)\s+calls=\s*(\d+) wait=\s*([\d.]+) ms max=\s*([\d.]+) ms caller=(\S+)")

def parse(path, t0, t1):
    per = collections.defaultdict(lambda: collections.defaultdict(float))   # ppu_tid -> (sc,name,caller) -> ms
    tot = collections.defaultdict(float); secs = set(); cur = None
    for l in open(path, "rb"):
        l = l.decode("latin1", "replace")
        m = HDR.search(l)
        if m:
            t = int(m.group(1)); cur = None
            if t0 <= t <= t1: cur = m.group(3); secs.add(t); tot[cur] += float(m.group(4))
            continue
        m = ENT.search(l)
        if m and cur is not None:
            per[cur][(int(m.group(1)), m.group(2), m.group(6))] += float(m.group(4))
    n = max(1, len(secs))
    return {k: {kk: v / n for kk, v in d.items()} for k, d in per.items()}, {k: v / n for k, v in tot.items()}, n

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("logs", nargs="+"); ap.add_argument("--from", dest="t0", type=int, default=0)
    ap.add_argument("--to", dest="t1", type=int, default=10 ** 9); ap.add_argument("--top", type=int, default=12)
    a = ap.parse_args()
    if len(a.logs) == 1:
        per, tot, n = parse(a.logs[0], a.t0, a.t1)
        print(f"{n} s sampled")
        for tid in sorted(tot, key=lambda k: -tot[k]):
            print(f"ppu_tid {tid}: in syscalls {tot[tid]:.0f} ms/s")
            for (sc, name, caller), ms in sorted(per[tid].items(), key=lambda kv: -kv[1])[:a.top]:
                print(f"   {ms:7.1f} ms/s  sc={sc:<4} {name:<20} {caller}")
        return
    (pa, ta, na), (pb, tb, nb) = parse(a.logs[0], a.t0, a.t1), parse(a.logs[1], a.t0, a.t1)
    print(f"A: {a.logs[0]} ({na} s)\nB: {a.logs[1]} ({nb} s)")
    for tid in sorted(set(ta) | set(tb), key=lambda k: -(tb.get(k, 0) + ta.get(k, 0))):
        print(f"ppu_tid {tid}: in syscalls A {ta.get(tid, 0):.0f} ms/s  B {tb.get(tid, 0):.0f} ms/s  (B-A {tb.get(tid, 0) - ta.get(tid, 0):+.0f})")
        keys = set(pa.get(tid, {})) | set(pb.get(tid, {}))
        rows = sorted(keys, key=lambda k: -abs(pb.get(tid, {}).get(k, 0) - pa.get(tid, {}).get(k, 0)))[:a.top]
        for k in rows:
            va, vb = pa.get(tid, {}).get(k, 0), pb.get(tid, {}).get(k, 0)
            print(f"   A {va:7.1f}  B {vb:7.1f}  ({vb - va:+7.1f}) ms/s  sc={k[0]:<4} {k[1]:<20} {k[2]}")

if __name__ == "__main__":
    sys.exit(main())
