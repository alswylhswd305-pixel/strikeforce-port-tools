# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_ghidra_spu.py -- independent SPU function discovery with Ghidra + GhidraSPU (aleph-void fork, Apache-2.0) and a
cross-check of ps3recomp's spu_lifter output. Reusable for any PS3 title: needs only the SPU ELFs and the lifter's
function lists.

  python sf_ghidra_spu.py [--images port/spu] [--only ID_PREFIX]

For every <images>/<id>/image.elf (lifter list = <id>/lift.json "functions" [[start, end], ...]):
  1. Ghidra headless (portable copy sfauto/third_party/ghidra_saud, own settings dir), language SPU:BE:32:default,
     pre-script SaudSpuPre.java (Aggressive Instruction Finder, scalar operand references, switch tables), post-script
     SaudSpuDump.java -> out/ghidra_spu/<id>.json (functions, disassembled ranges, computed-branch targets).
  2. Compare:  ghidra_code_not_lifted   = instruction addresses Ghidra decoded that no lifted function covers
               ghidra_entries_not_lifted = Ghidra function entries / resolved computed targets that are not lifted entries
                                           (missing entry points: a hand-off to the interpreter if ever reached)
               gap_candidates           = unlifted gaps that follow a return/branch (`bi`, `br`, `bra`, `stop`) and hold
                                           > 2 non-zero words (the static walk-back that found a hidden SPU entry in N25)
Report: out/GHIDRA_SPU_CROSSCHECK_<date>.md + .json
"""
import argparse, datetime, json, os, shutil, struct, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); SF = os.path.abspath(os.path.join(HERE, "..")); ROOT = os.path.dirname(SF)
GH = os.path.join(SF, "third_party", "ghidra_saud", "ghidra_12.2_PUBLIC"); OUT = os.path.join(HERE, "out", "ghidra_spu")
SCRATCH = os.path.join(os.environ.get("TEMP", HERE), "saud_ghidra_spu")

def segs(b):
    phoff = struct.unpack_from(">I", b, 28)[0]; n = struct.unpack_from(">H", b, 44)[0]; out = []
    for k in range(n):
        t, off, va, pa, fs, ms, fl, al = struct.unpack_from(">IIIIIIII", b, phoff + 32 * k)
        if t == 1 and fl & 1 and fs: out.append((off, va, fs))
    return out

def word(b, sg, pc):
    for off, va, fs in sg:
        if va <= pc < va + fs: return struct.unpack_from(">I", b, off + pc - va)[0]

def is_term(x):
    # bi (0x1A8 << 21), br (0x064 << 23), bra (0x060 << 23), stop (0), heq/halts are not terminators
    return x is not None and ((x >> 21) == 0x1A8 or (x >> 23) in (0x064, 0x060) or (x >> 21) == 0)

def run_ghidra(ids, src):
    os.makedirs(OUT, exist_ok=True); imp = os.path.join(SCRATCH, "import"); shutil.rmtree(SCRATCH, ignore_errors=True); os.makedirs(imp)
    for i in ids: shutil.copy2(os.path.join(src, i, "image.elf"), os.path.join(imp, i))
    cmd = ["cmd", "/c", os.path.join(GH, "support", "analyzeHeadless.bat"), SCRATCH, "saud_spu", "-import", imp,
           "-scriptPath", os.path.join(HERE, "ghidra_scripts"), "-preScript", "SaudSpuPre.java",
           "-postScript", "SaudSpuDump.java", OUT.replace("\\", "/") + "/{name}.json", "-deleteProject"]
    # SaudSpuDump writes to the path with {name} replaced by the program name
    log = open(os.path.join(OUT, "headless.log"), "w", encoding="utf-8", errors="replace")
    r = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, creationflags=0x40)   # IDLE priority: never disturb a running game test; log.close(); return r.returncode

def compare(i, src):
    b = open(os.path.join(src, i, "image.elf"), "rb").read(); sg = segs(b)
    lf = sorted(tuple(x) for x in json.load(open(os.path.join(src, i, "lift.json")))["functions"])
    g = json.load(open(os.path.join(OUT, i + ".json")))
    starts = set(a for a, _ in lf)
    def lifted(a): return any(s <= a < e for s, e in lf)
    gcode = [a for s, e in g["code_ranges"] for a in range(s, e, 4)]
    not_lifted = sorted(set(a for a in gcode if not lifted(a)))
    gent = set(a for a, _ in g["functions"]) | set(t for _, t in g["computed_targets"])
    ent_missing = sorted(a for a in gent if a not in starts and lifted(a) is False)
    ent_mid = sorted(a for a in gent if a not in starts and lifted(a))   # entry inside a lifted chunk: reachable natively only if the chunk is split
    gaps, cur = [], lf[0][0]
    for a, e in lf:
        if a > cur: gaps.append((cur, a))
        cur = max(cur, e)
    cands = [a for a, e in gaps if is_term(word(b, sg, a - 4)) and sum(1 for pc in range(a, e, 4) if word(b, sg, pc)) > 2]
    return dict(id=i, lifted_functions=len(lf), ghidra_functions=len(g["functions"]), ghidra_code_words=len(gcode),
                ghidra_code_not_lifted=len(not_lifted), first_not_lifted=[hex(x) for x in not_lifted[:8]],
                ghidra_entries_not_lifted=[hex(x) for x in ent_missing], ghidra_entries_mid_chunk=len(ent_mid),
                computed_targets=len(g["computed_targets"]), gap_candidates=[hex(x) for x in cands])

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--images", default=os.path.join(ROOT, "port", "spu")); ap.add_argument("--only", default="")
    ap.add_argument("--skip-ghidra", action="store_true"); a = ap.parse_args()
    ids = sorted(d for d in os.listdir(a.images) if d.startswith(a.only or "") and os.path.isfile(os.path.join(a.images, d, "image.elf"))
                 and os.path.isfile(os.path.join(a.images, d, "lift.json")))
    if not a.skip_ghidra: print("ghidra rc", run_ghidra(ids, a.images), "for", len(ids), "programs", flush=True)
    rows = []
    for i in ids:
        try: rows.append(compare(i, a.images))
        except Exception as ex: rows.append(dict(id=i, error=f"{type(ex).__name__}: {ex}"))
    d = datetime.date.today().strftime("%Y%m%d"); base = os.path.join(HERE, "out", f"GHIDRA_SPU_CROSSCHECK_{d}")
    json.dump(rows, open(base + ".json", "w"), indent=1)
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write(f"# Ghidra (GhidraSPU) vs spu_lifter: {len(rows)} SPU programs ({datetime.datetime.now():%Y-%m-%d %H:%M})\n\n")
        f.write("| program | lifted fn | Ghidra fn | Ghidra code words | Ghidra code NOT lifted | Ghidra entries not lifted | computed targets | gap candidates |\n|---|---|---|---|---|---|---|---|\n")
        for r in rows:
            if "error" in r: f.write(f"| {r['id'][:16]} | error: {r['error']} |\n"); continue
            f.write(f"| {r['id'][:16]} | {r['lifted_functions']} | {r['ghidra_functions']} | {r['ghidra_code_words']} | {r['ghidra_code_not_lifted']} {' '.join(r['first_not_lifted'])} | {' '.join(r['ghidra_entries_not_lifted']) or 0} | {r['computed_targets']} | {len(r['gap_candidates'])} {' '.join(r['gap_candidates'][:6])} |\n")
    print("report", base + ".md")
    for r in rows: print(r["id"][:16], {k: v for k, v in r.items() if k in ("ghidra_code_not_lifted", "ghidra_entries_not_lifted", "gap_candidates", "error")})

if __name__ == "__main__":
    main()
