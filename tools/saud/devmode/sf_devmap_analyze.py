# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_devmap_analyze.py -- Developer Mode field mapping from one battle-bench run's memory snapshots.

  python sf_devmap_analyze.py <battle_bench run dir>

1. finds where the save image (APP.BIN the run loaded) sits in guest memory in each snapshot,
2. for that region, lists save offsets whose value differs between the snapshots (village -> quest -> battle),
   and compares them with the save file, so a field = (save offset, guest address, values per game state).
Writes devmap.md in the run folder. Read-only.
"""
import glob, importlib.util, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sp = importlib.util.spec_from_file_location("sf_devmem", os.path.join(HERE, "sf_devmem.py")); DM = importlib.util.module_from_spec(sp); sp.loader.exec_module(DM)

rd = os.path.abspath(sys.argv[1])
save = os.path.join(rd, "sandbox_gamedata", "dev_hdd0", "home", "00000001", "savedata", "BLUS30471-SAVEDATA", "APP.BIN")
img = open(save, "rb").read(); L = len(img)
snaps = sorted(glob.glob(os.path.join(rd, "mem_*.snap")), key=os.path.getmtime)
out = [f"# Developer Mode field map: {os.path.basename(rd)}", "", f"save image {save} ({L} bytes)", ""]
views = {}
for s in snaps:
    vb, regs = DM.load(s); name = os.path.basename(s)[4:-5]
    hits = {}
    for off in range(0, L - 64, 2048):
        c = img[off:off + 64]
        if c.count(0) > 48: continue
        for ga, d in regs:
            i = d.find(c)
            while i >= 0: hits.setdefault(ga + i - off, 0); hits[ga + i - off] += 1; i = d.find(c, i + 1)
    top = sorted(hits.items(), key=lambda kv: -kv[1])[:4]
    out.append(f"## {name}: save image copies at " + ", ".join(f"0x{b:08X} ({n} chunks)" for b, n in top))
    # extract the best copy's bytes
    if top:
        base = top[0][0]; buf = bytearray(L)
        for ga, d in regs:
            lo, hi = max(ga, base), min(ga + len(d), base + L)
            if lo < hi: buf[lo - base:hi - base] = d[lo - ga:hi - ga]
        views[name] = (base, bytes(buf))
names = list(views)
out += ["", "## Save offsets that differ (file vs live copies)", "", "| save off | file | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
diffs = sorted({i for n in names for i in range(L) if views[n][1][i] != img[i]} | {i for a in names for b in names for i in range(0) })
rows = 0
for i in diffs:
    if rows >= 400: out.append("| ... | (truncated) |"); break
    out.append(f"| 0x{i:05X} | {img[i]:02X} | " + " | ".join(f"{views[n][1][i]:02X}" for n in names) + " |"); rows += 1
out.append(f"\n{len(diffs)} differing save bytes in total")
open(os.path.join(rd, "devmap.md"), "w", encoding="utf-8").write("\n".join(out))
print("\n".join(out[:12])); print(f"... {len(diffs)} differing bytes -> {os.path.join(rd, 'devmap.md')}")
