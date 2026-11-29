# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_vs_linearize.py -- prototype of the straight-line rewrite for guest vertex shaders, plus an offline benchmark.

Rewrite (only when provably equivalent): the decompiler emits
    [loop] for (int _it = 0; _it < 16384 && _pc >= 0; _it++) { if (_pc == A) { BODY_A _pc = <t>; } if (_pc == B) {...} ... }
Every _pc assignment in these shaders is a compile-time constant ('_pc = 40;' or '_pc = true ? 48 : 40;'), so the
blocks executed, and their order, are fixed. The loop executes: pc 0's block, then (same or next iteration) the block of
its target, ... until _pc < 0. The rewrite emits exactly that sequence of BODY texts, without the loop and without the
_pc assignments. It refuses (returns None) if any block lacks exactly one trailing constant assignment, if a target
block does not exist, if a block would run twice (a cycle), or if the text contains calls/returns (_cs).

  python sf_vs_linearize.py [cache_dir]   -> compile time and success, original vs rewritten, for every cached VS
"""
import ctypes, glob, os, re, struct, sys, time
sys.path.insert(0, os.path.dirname(__file__))

LOOP = re.compile(r"\[loop\] for \(int _it = 0; _it < 16384 && _pc >= 0; _it\+\+\) \{")
BLK = re.compile(r"\s*if \(_pc == (-?\d+)\) \{")
ASG = re.compile(r"\s*_pc = (?:(-?\d+)|(true|false) \? (-?\d+) : (-?\d+));\s*(?:/\*[^*]*\*/\s*)?$")

def match_brace(s, i):
    """s[i] == '{' -> index of the matching '}'."""
    d = 0
    for j in range(i, len(s)):
        c = s[j]
        if c == "{": d += 1
        elif c == "}":
            d -= 1
            if d == 0: return j
    return -1

def linearize(src):
    if "_cs[" in src.replace("int _cs[8]", ""): return None
    m = LOOP.search(src)
    if not m: return None
    lo = m.end() - 1; hi = match_brace(src, lo)
    if hi < 0: return None
    inner = src[lo + 1:hi]; blocks = {}; order = []; i = 0
    while True:
        bm = BLK.match(inner, i)
        if not bm:
            if inner[i:].strip(): return None          # unexpected text between blocks
            break
        ob = bm.end() - 1; cb = match_brace(inner, ob)
        if cb < 0: return None
        body = inner[ob + 1:cb]
        lines = body.rstrip().split("\n")
        # the last non-comment line must be the single _pc assignment; FLOW comments may precede it
        k = len(lines) - 1
        am = ASG.match(lines[k]) if k >= 0 else None
        if not am: return None
        tgt = int(am.group(1)) if am.group(1) is not None else int(am.group(3) if am.group(2) == "true" else am.group(4))
        rest = "\n".join(lines[:k])
        if "_pc" in rest.replace("/* FLOW", ""): return None   # any other _pc use: refuse
        n = int(bm.group(1)); blocks[n] = (rest, tgt); order.append(n); i = cb + 1
    pc = 0; seen = set(); out = []
    while pc >= 0:
        if pc not in blocks or pc in seen: return None
        seen.add(pc); body, pc = blocks[pc]; out.append(body)
    return src[:m.start()] + "{ /* [sf-vslin] straight-line: " + ",".join(map(str, sorted(seen))) + " */\n" + "\n".join(out) + "\n    }" + src[hi + 1:]

def main():
    import sf_shader_bench as sb
    d = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "shadercache_golden_g3")
    tot0 = tot1 = 0.0; ok = refused = fail = 0
    for p in sorted(glob.glob(os.path.join(d, "*.sfsc"))):
        e = sb.parse(p)
        if not e or e["name"] != b"guest_vp2": continue
        src = e["src"].decode("latin1"); lin = linearize(src)
        if lin is None: refused += 1; continue
        hr0, t0, c0 = sb.comp(e, e["f1"])
        e2 = dict(e); e2["src"] = lin.encode("latin1")
        hr1, t1, c1 = sb.comp(e2, e["f1"])
        if hr1 != 0 or not c1: fail += 1; print("FAIL", os.path.basename(p)); continue
        ok += 1; tot0 += t0; tot1 += t1
        print(f"{os.path.basename(p)}: {t0:7.1f} ms -> {t1:6.1f} ms   {len(c0)} B -> {len(c1)} B")
    print(f"\nrewritten {ok}, refused {refused}, compile failures {fail}; total compile {tot0:.0f} ms -> {tot1:.0f} ms")

if __name__ == "__main__":
    main()
