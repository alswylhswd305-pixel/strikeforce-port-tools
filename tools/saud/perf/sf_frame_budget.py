# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_frame_budget.py -- SAUD per-frame budget split from a FRAMELOG csv (one row per present).

  python sf_frame_budget.py SESSION_frames.csv [--min-draws 2000] [--from WALL_MS --to WALL_MS]

Prints, for frames with >= --min-draws draws (default 2000 = crowd), the mean of every timing column and the derived
render-thread budget:  dt = render_frame (rf: fence wait + prepass + record/submit) + other (draw path + FIFO + guest wait)
and, in [sf-gputime] builds, GPU busy per frame (gpu_ms), submit->GPU start (gpu_lag_ms) and GPU utilisation.
"""
import argparse, csv, statistics as S

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("csv"); ap.add_argument("--min-draws", type=float, default=2000)
    ap.add_argument("--max-draws", type=float, default=1e9)
    ap.add_argument("--from", dest="w0", type=float, default=0); ap.add_argument("--to", dest="w1", type=float, default=1e12)
    a = ap.parse_args()
    rows = list(csv.DictReader(l for l in open(a.csv, errors="replace") if not l.startswith("#")))
    f = lambda r, k: float(r[k]) if r.get(k) not in (None, "") else 0.0
    C = [r for r in rows if a.min_draws <= f(r, "draws") <= a.max_draws and a.w0 <= f(r, "wall_ms") <= a.w1]
    print(f"{len(rows)} frames, {len(C)} with {a.min_draws:.0f} <= draws <= {a.max_draws:.0f}")
    if len(C) < 5: return 1
    m = {k: S.mean(f(r, k) for r in C) for k in rows[0].keys() if k not in ("n", "wall_ms", "t_ms")}
    dts = sorted(f(r, "dt_ms") for r in C)
    print(f"fps {1000 / m['dt_ms']:.1f}  dt mean {m['dt_ms']:.2f} p50 {dts[len(dts)//2]:.2f} p95 {dts[int(.95*len(dts))]:.2f} ms  draws {m['draws']:.0f}  batches {m['batches']:.2f}")
    print(f"render_frame {m['rf_ms']:.2f} = fence wait {m['fence_ms']:.2f} + prepass {m['pre_ms']:.2f} (srv {m['srv_ms']:.2f}, pso {m['pso_ms']:.2f}, tex {m['tex_ms']:.2f})"
          f" + rest {m['rf_ms'] - m['fence_ms'] - m['pre_ms']:.2f}")
    print(f"other {m['other_ms']:.2f} (draw path {m['draw_ms']:.2f})  present call {m['present_ms']:.2f}")
    if "gpu_ms" in m and m["gpu_ms"] > 0:
        print(f"GPU busy {m['gpu_ms']:.2f} ms/frame ({100 * m['gpu_ms'] / m['dt_ms']:.0f} % of the frame), per batch "
              f"{m['gpu_ms'] / max(m['gpu_n'], 1e-9):.2f} ms, submit->start {m['gpu_lag_ms'] / max(m['gpu_n'], 1e-9):.2f} ms")
        print(f"CPU render thread busy (dt - fence wait) {m['dt_ms'] - m['fence_ms']:.2f} ms/frame")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
