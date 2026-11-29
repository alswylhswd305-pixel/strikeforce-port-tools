#!/usr/bin/env python
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""voice_check.py -- verdict on the voice fix from a hand-play log (SF_ATRAC_LOG=1, SF_VOICE_ZLOG=1).

  python sfauto/tools/voice_check.py [STDERR_LOG]        (default: newest game session in play_logs)

Counts, per atrac handle: GetStreamDataInfo return codes, DecodeFrame lines, decode failures, and the
[sf-vzero] statistics (all-zero decode calls, peak, rms, deleted-without-decoding).  Read only; safe on a log
the game is still writing.
"""
import os, re, sys, collections
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
from saud_recovery import saud_audio_adapter


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    if len(sys.argv) > 2:
        sys.exit("Usage: voice_check.py [STDERR_LOG]")
    if len(sys.argv) == 2:
        p = Path(sys.argv[1])
    else:
        logs = Path(ROOT) / "play_logs"
        # Use either stream to select a session, then read that session's stderr.
        # Never skip a newer uninstrumented session in favour of an older success.
        candidates = [p for pattern in ("*_stderr.log", "*_stdout.log", "*/stderr.log", "*/stdout.log")
                      for p in logs.glob(pattern) if p.is_file()]
        if not candidates:
            print("VOICE DECODE UNKNOWN - no game logs found")
            return
        latest = max(candidates, key=lambda f: (f.stat().st_mtime_ns, str(f)))
        p = latest.with_name(latest.name.removesuffix("stdout.log") + "stderr.log") if latest.name.endswith("stdout.log") else latest
    if not p.is_file():
        print("VOICE DECODE UNKNOWN - missing stderr log", p)
        return
    print("log:", p, "(%d bytes)" % os.path.getsize(p))
    gsdi = collections.Counter(); dec = collections.Counter(); nodata = collections.Counter(); setdata = collections.Counter()
    zsum, zcalls, zfail = [], collections.Counter(), 0
    flags = []
    voice_peaks = {}
    with open(p, encoding="utf-8", errors="replace") as f:
        for line_number, ln in enumerate(f, 1):
            if ln.startswith("[sf-atrac] fn="):
                m = re.match(r"\[sf-atrac\] fn=(\w+) tid=\d+ h=(0x[0-9A-F]+)", ln)
                if not m:
                    continue
                fn, h = m.group(1), m.group(2)
                if fn == "GetStreamDataInfo":
                    r = re.search(r"rc=(0x[0-9A-Fa-f]+)", ln)
                    gsdi[(h, r.group(1) if r else "?")] += 1
                elif fn == "DecodeFrame":
                    dec[h] += 1
                elif fn in ("DecodeNoData", "DecodeError"):
                    nodata[h] += 1
                elif fn == "SetData":
                    setdata[h] += 1
            elif ln.startswith("[sf-vzero]"):
                if "summary" in ln:
                    zsum.append(ln.strip())
                    peak_match = re.search(r"\bpeak=([0-9.eE+-]+)", ln)
                    if peak_match:
                        voice_peaks[line_number] = float(peak_match[1])
                elif "FAILED" in ln:
                    zfail += 1
                else:
                    m = re.search(r"h=(0x[0-9A-F]+) .*allzero=(\d)", ln)
                    if m:
                        zcalls[(m.group(1), m.group(2))] += 1
            elif "SF_ATRAC_ONMEM_OK=" in ln and ln.startswith("[sf-1808voice]"):
                flags.append(ln.strip())
    print("fix switch:", flags or "not observed")
    print("\nGetStreamDataInfo return codes per handle:")
    for (h, rc), n in sorted(gsdi.items()):
        print("  %s rc=%s x%d" % (h, rc, n))
    print("\nSetData per handle:", dict(setdata))
    print("DecodeFrame per handle:", dict(dec))
    print("DecodeNoData/Error per handle:", dict(nodata))
    print("\n[sf-vzero] sampled decode lines (allzero flag) per handle:", dict(zcalls), " decode FAILED lines:", zfail)
    print("[sf-vzero] summaries (%d):" % len(zsum))
    for s in zsum[:40]:
        print("  ", s[:200])
    # Use the integration's mono SetData requests, including logs with tracing off.
    # Decoder handles are reused and stereo effects can also emit summary lines.
    clips, notes = saud_audio_adapter.parse(p)
    summaries = []
    next_request = {}
    for clip in reversed(clips):
        handle = clip["handle"]
        summary = clip.get("vz")
        if summary and summary["handle"] == handle and clip["line"] < summary["line"] < next_request.get(handle, float("inf")):
            summaries.append(summary)
        else:
            clip.pop("vz", None)
        next_request[handle] = clip["line"]
    events = saud_audio_adapter.to_events(clips)
    totals = {
        "requested": len(clips), "clips": len(summaries),
        "calls": sum(s["calls"] for s in summaries),
        "zero": sum(s["zero"] for s in summaries),
        "failed": sum(s["failed"] for s in summaries),
        "deleted_undecoded": sum(s["calls"] == 0 for s in summaries),
    }
    peak = max((voice_peaks.get(s["line"], 0.0) for s in summaries), default=0.0)
    print("\nVOICE TOTALS:", totals, "peak=%.3f" % peak)
    for note in notes:
        print(note)
    bad = any(e["stage"] == "decode" and e["status"] in ("error", "silent") for e in events)
    all_decoded = bool(clips) and len(summaries) == len(clips) and all(
        s["samples"] > 0 and s["calls"] > s["zero"] for s in summaries)
    if bad or totals["failed"] or totals["deleted_undecoded"]:
        print("VOICE DECODE FAILED - decoder error, fully silent clip or deletion before decoding")
    elif all_decoded:
        print("VOICE DECODE OK - non-silent PCM recorded for all %d requested clips" % len(clips))
    else:
        print("VOICE DECODE UNKNOWN - %d requests and %d attributable summaries" % (len(clips), len(summaries)))
    if bad or totals["zero"] or totals["failed"] or totals["deleted_undecoded"]:
        print("VERDICT: NOT CONFIRMED - the voice log contains a decode error, silence or an undecoded clip")
    elif not clips:
        print("VERDICT: UNKNOWN - no mono voice request observed")
    elif len(summaries) != len(clips):
        print("VERDICT: UNKNOWN - %d voice requests, %d attributable decode summaries" %
              (len(clips), len(summaries)))
    elif not all_decoded:
        print("VERDICT: UNKNOWN - incomplete evidence of non-silent PCM")
    elif not any(re.search(r"\bSF_ATRAC_ONMEM_OK=1\b", flag) for flag in flags) or not all(c["gsdi"] for c in clips):
        print("VERDICT: UNKNOWN - incomplete fix-switch or GetStreamDataInfo evidence")
    else:
        print("VERDICT: FIX CONFIRMED - %d voice clips decoded (%d decode calls), no all-zero block, no failure, none deleted undecoded" %
              (len(clips), totals["calls"]))


if __name__ == "__main__":
    main()
