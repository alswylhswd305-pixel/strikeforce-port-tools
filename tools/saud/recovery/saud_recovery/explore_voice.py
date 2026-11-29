# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import re, sys, os
LOGS = sys.argv[1:]
RE_READ = re.compile(r"\[sf-fstrace\] #\d+ t=([\d.]+) tid=(\d+) src=hle fn=cellFsRead .*gpath='([^']*Voice\.bin)' .* fd=(\d+) req=(\d+) nread=(\d+)")
RE_SEEK = re.compile(r"\[sf-fstrace\] #\d+ t=([\d.]+) tid=(\d+) src=hle fn=cellFsLseek .*gpath='([^']*Voice\.bin)' .* fd=(\d+) off=(\d+)")
RE_SET = re.compile(r"\[sf-atrac\] fn=SetData tid=\d+ h=(0x[0-9A-F]+) ch=(\d+) .* end=(\d+) .* total=(\d+) rc=")
RE_SET2 = re.compile(r"\[cellAtrac\] SetData handle=(0x[0-9A-F]+) ch=(\d+) frames=(\d+) first=\d+ end=(\d+)")
RE_GSDI = re.compile(r"\[sf-atrac\] fn=GetStreamDataInfo tid=\d+ h=(0x[0-9A-F]+) .*rc=(0x[0-9A-Fa-f]+)")
RE_VZ = re.compile(r"\[sf-vzero\] summary h=(0x[0-9A-F]+) ch=(\d+) decode_calls=(\d+) all_zero_calls=(\d+) failed_calls=(\d+) samples=(\d+) peak=([\d.]+) rms=([\d.]+)")
for p in LOGS:
    print("=====", os.path.basename(p))
    seeks = {}; reads = []; sets = []; gs = []; vz = []; sets2 = []
    for n, ln in enumerate(open(p, encoding="utf-8", errors="replace"), 1):
        if "Voice.bin" in ln and "sf-fstrace" in ln:
            m = RE_SEEK.search(ln)
            if m: seeks[m.group(4)] = int(m.group(5))
            m = RE_READ.search(ln)
            if m: reads.append((n, seeks.get(m.group(4)), int(m.group(5)), int(m.group(6))))
        elif ln.startswith("[sf-atrac] fn=SetData"):
            m = RE_SET.search(ln)
            if m and m.group(2) == "1": sets.append((n, m.group(1), int(m.group(3)), int(m.group(4))))
        elif ln.startswith("[cellAtrac] SetData handle="):
            m = RE_SET2.search(ln)
            if m and m.group(2) == "1": sets2.append((n, m.group(1), int(m.group(3)), int(m.group(4))))
        elif ln.startswith("[sf-atrac] fn=GetStreamDataInfo"):
            m = RE_GSDI.search(ln)
            if m and m.group(1) == "0x11E55028": gs.append((n, m.group(2)))
        elif ln.startswith("[sf-vzero] summary"):
            m = RE_VZ.search(ln)
            if m: vz.append((n, m.group(1), int(m.group(3)), int(m.group(4)), int(m.group(5)), int(m.group(6)), float(m.group(7))))
    print("Voice.bin reads: %d | ch1 SetData [sf-atrac]: %d | ch1 SetData [cellAtrac]: %d | voice-handle GSDI: %d | vzero summaries: %d" % (len(reads), len(sets), len(sets2), len(gs), len(vz)))
    for r in reads[:14]: print("   read line %d off=%s req=%d nread=%d" % r)
    for s in sets[:14]: print("   SetData line %d h=%s end=%d total=%d" % s)
    if not sets:
        for s in sets2[:14]: print("   cellAtrac SetData line %d h=%s frames=%d end=%d" % s)
    from collections import Counter
    print("   GSDI rc:", dict(Counter(rc for _, rc in gs)))
    for v in vz[:14]: print("   vzero line %d %s calls=%d zero=%d failed=%d samples=%d peak=%.3f" % v)
