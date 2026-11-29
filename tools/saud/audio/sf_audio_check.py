# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_audio_check.py -- SAUD automated audio check of the game's final mix (no speakers, no recording tools).

  python sf_audio_check.py RUN_mix.f32 [OTHER_mix.f32 ...]

Input: raw f32le stereo 48 kHz written by cellAudio when AUDIO_WAV=<file> is set (sf_crowd_ab.py --audio-wav does it;
PS3_MUTE silences only the device, the dump is the real mix). Per file:
  * duration, overall RMS / peak (dBFS), clipped samples (|x| >= 1.0), NaN/Inf samples;
  * loudness timeline (RMS per 5 s) and DROPOUTS: runs of >= 100 ms exact digital silence that start after audio has
    begun and end before the last 2 s (a mixer stall or a lost block shows up here; quiet music does not);
  * channel balance (L vs R RMS).
Several files: the same table side by side, for A/B of two builds on the same automated route.
"""
import math, os, struct, sys
import numpy as np

SR = 48000

def analyse(path):
    a = np.fromfile(path, dtype="<f4")
    if a.size < 2: return dict(path=path, error="empty")
    a = a[: a.size // 2 * 2].reshape(-1, 2)
    bad = int(np.count_nonzero(~np.isfinite(a)))
    a = np.nan_to_num(a, nan=0.0, posinf=0.0, neginf=0.0)
    mono = np.abs(a).max(axis=1)
    db = lambda x: 20 * math.log10(x) if x > 1e-12 else -240.0
    rms = float(np.sqrt(np.mean(a.astype(np.float64) ** 2)))
    # dropouts: exact silence runs >= 100 ms between first sound and the last 2 s
    nz = np.nonzero(mono > 0)[0]
    drops = []
    if nz.size:
        first, last = int(nz[0]), int(min(nz[-1], len(mono) - 2 * SR))
        silent = mono[first:last] == 0
        if silent.size:
            edges = np.diff(np.concatenate(([0], silent.astype(np.int8), [0])))
            starts, ends = np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]
            for s0, e0 in zip(starts, ends):
                if e0 - s0 >= SR // 10: drops.append(((first + s0) / SR, (e0 - s0) / SR))
    seg = 5 * SR; tl = []
    for i in range(0, len(a), seg):
        b = a[i:i + seg].astype(np.float64); tl.append(db(float(np.sqrt(np.mean(b ** 2)))) if b.size else -240.0)
    l, r = (float(np.sqrt(np.mean(a[:, k].astype(np.float64) ** 2))) for k in (0, 1))
    return dict(path=path, secs=len(a) / SR, rms_db=db(rms), peak_db=db(float(mono.max())), clipped=int(np.count_nonzero(np.abs(a) >= 1.0)),
                nonfinite=bad, dropouts=drops, timeline=tl, lr_db=db(l) - db(r), first_sound=(int(nz[0]) / SR if nz.size else None))

def main():
    if len(sys.argv) < 2: print(__doc__); return 2
    res = [analyse(p) for p in sys.argv[1:]]
    for r in res:
        print(f"== {os.path.basename(r['path'])}")
        if "error" in r: print("  ", r["error"]); continue
        print(f"   {r['secs']:.1f} s, first sound at {r['first_sound']:.1f} s, RMS {r['rms_db']:.1f} dBFS, peak {r['peak_db']:.1f} dBFS, "
              f"clipped {r['clipped']}, NaN/Inf {r['nonfinite']}, L-R {r['lr_db']:+.1f} dB")
        print(f"   dropouts (>=100 ms digital silence mid-run): {len(r['dropouts'])}" +
              ("  " + ", ".join(f"{t:.1f}s+{d*1000:.0f}ms" for t, d in r["dropouts"][:12]) if r["dropouts"] else ""))
        print("   RMS per 5 s (dBFS): " + " ".join(f"{x:.0f}" for x in r["timeline"]))
    return 0

if __name__ == "__main__":
    sys.exit(main())
