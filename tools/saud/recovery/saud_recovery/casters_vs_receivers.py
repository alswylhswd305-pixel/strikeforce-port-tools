# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""casters_vs_receivers.py LOG FRAME -- from the game's own SHADOW_TRACE lines (per draw, per texture unit) of one frame:
which vertex programs (VP) draw INTO the shadow map (rt=0x0 zeta=0x3A0000, the depth-only pass) and which only RECEIVE it (a unit with
depth-compare enabled, smask != 0, in a colour pass).  Read only.  Limits: the tracer only prints draws that bind a shadow-related unit, so
a VP that neither casts nor receives is invisible here."""
import re, sys, collections
log, frame = sys.argv[1], sys.argv[2]
cast = collections.defaultdict(set); recv = collections.defaultdict(set); draws_cast = set(); draws_recv = set()
for ln in open(log, encoding="utf-8", errors="replace"):
    if not ln.startswith("SHADOW_TRACE v1 frame=" + frame + " "):
        continue
    kv = dict(x.split("=", 1) for x in ln[16:].split() if "=" in x)
    key = (kv["batch"], kv["draw"])
    if kv["zeta"] == "0x3A0000" and kv["rt"] == "0x0":
        cast[kv["vp"]].add(kv["fp"]); draws_cast.add(key + (kv["vp"],))
    elif int(kv["smask"], 16) and kv["rt"] != "0x0":
        recv[kv["vp"]].add(kv["fp"]); draws_recv.add(key + (kv["vp"],))
both = set(cast) & set(recv)
print("frame", frame)
print("VPs drawing into the shadow map (casters): %d  -> %s" % (len(cast), sorted(cast)))
print("VPs in colour passes that sample the shadow map (receivers): %d  -> %s" % (len(recv), sorted(recv)))
print("VPs that do both: %s" % sorted(both))
print("receiver-only VPs (never seen casting): %s" % sorted(set(recv) - set(cast)))
c = collections.Counter(d[2] for d in draws_cast); r = collections.Counter(d[2] for d in draws_recv)
print("draws per caster VP:", dict(c)); print("draws per receiver VP:", dict(r))
