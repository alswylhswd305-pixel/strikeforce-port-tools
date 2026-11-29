# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_posfind.py -- SAUD Developer Mode: find an entity POSITION (x, y, z float triple) in guest memory from snapshots.

  python sf_posfind.py S1.snap S2.snap ... --still 0,1 --moving 1,2,3 [--min-move 1.0] [--max 40]

Snapshots come from sf_devmem.py snap (or sf_battle_bench.py --snaps). --still lists snapshot indices taken while the
entity stood still (its triple must be identical there); --moving lists consecutive indices between which it walked (x or
z must change by >= --min-move between each consecutive pair while y changes by less than the horizontal move).
Guest floats are big-endian. Prints candidate addresses with their values in every snapshot, grouped by value so
copies (camera target, render matrices) show together. Read-only; generic (any PS3 title with float positions).
"""
import argparse, importlib.util, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
_s = importlib.util.spec_from_file_location("sf_devmem", os.path.join(HERE, "sf_devmem.py"))
DM = importlib.util.module_from_spec(_s); _s.loader.exec_module(DM)

def floats(path):
    _, regs = DM.load(path)
    return {ga: np.frombuffer(d[:len(d) // 4 * 4], dtype=">f4").astype(np.float64) for ga, d in regs}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("snaps", nargs="+")
    ap.add_argument("--still", default=""); ap.add_argument("--moving", required=True)
    ap.add_argument("--min-move", type=float, default=1.0); ap.add_argument("--max", type=int, default=40)
    ap.add_argument("--lim", type=float, default=1e5, help="|coordinate| bound")
    a = ap.parse_args()
    S = [floats(p) for p in a.snaps]
    still = [int(x) for x in a.still.split(",") if x]; mov = [int(x) for x in a.moving.split(",") if x]
    out = []
    for ga in S[0]:
        arrs = [s.get(ga) for s in S]
        if any(x is None for x in arrs): continue
        n = min(len(x) for x in arrs) - 2
        if n <= 0: continue
        X = np.stack([x[:n] for x in arrs]); Y = np.stack([x[1:n + 1] for x in arrs]); Z = np.stack([x[2:n + 2] for x in arrs])
        with np.errstate(invalid="ignore", over="ignore"):
            ok = np.all(np.isfinite(X) & np.isfinite(Y) & np.isfinite(Z), axis=0)
            ok &= np.all((np.abs(X) < a.lim) & (np.abs(Y) < a.lim) & (np.abs(Z) < a.lim), axis=0)
            for i, j in zip(still, still[1:]):
                ok &= (X[i] == X[j]) & (Y[i] == Y[j]) & (Z[i] == Z[j])
            for i, j in zip(mov, mov[1:]):
                h = np.hypot(X[j] - X[i], Z[j] - Z[i])
                ok &= (h >= a.min_move) & (np.abs(Y[j] - Y[i]) < h)
            # a walk in a 3D world moves BOTH horizontal axes and lands on non-integer coordinates (UI/vertex data
            # in screen pixels is integral and moves along one axis)
            i0, i1 = mov[0], mov[-1]
            ok &= (np.abs(X[i1] - X[i0]) > 0.05) & (np.abs(Z[i1] - Z[i0]) > 0.05)
            ok &= (np.abs(X[i1] - np.round(X[i1])) > 1e-4) & (np.abs(Z[i1] - np.round(Z[i1])) > 1e-4)
        for k in np.nonzero(ok)[0]:
            out.append((ga + 4 * int(k), [(X[s][k], Y[s][k], Z[s][k]) for s in range(len(S))]))
    groups = {}
    for addr, vals in out:
        key = tuple(round(v, 1) for v in vals[-1])
        groups.setdefault(key, []).append((addr, vals))
    print(f"{len(out)} candidate triples in {len(groups)} value groups")
    for key, items in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:a.max]:
        addr, vals = items[0]
        print(f"group x{len(items)}: " + " ".join(f"0x{ad:08X}" for ad, _ in items[:6]) + (" ..." if len(items) > 6 else ""))
        print("    " + "  ".join(f"({x:.2f},{y:.2f},{z:.2f})" for x, y, z in vals))

if __name__ == "__main__":
    sys.exit(main())
