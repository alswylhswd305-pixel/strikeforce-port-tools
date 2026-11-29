# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_vs_flow.py -- classify the control flow of the cached guest vertex shaders (read-only analysis).

For every guest_vp2 source in the shader cache: list the program-counter blocks ('if (_pc == N) {'), every '_pc = ...;'
assignment and whether it is a compile-time constant ('_pc = 40;', '_pc = true ? 48 : 40;', '_pc = false ? a : b;'),
a data-dependent choice, a call/return through the _cs stack, or a backward jump. A shader whose path from pc 0 is all
constant, forward and call-free could be emitted as straight-line code (no 16384-iteration loop).
"""
import glob, os, re, struct, sys, collections
sys.path.insert(0, os.path.dirname(__file__))

def sources(d):
    for p in sorted(glob.glob(os.path.join(d, "*.sfsc"))):
        b = open(p, "rb").read()
        if b[:8] != b"SFSC1812": continue
        n = struct.unpack_from("<Q", b, 8)[0]; src = b[16:16 + n].decode("latin1")
        o = 16 + n; L = struct.unpack_from("<I", b, o)[0]; name = b[o + 4:o + 4 + L].decode()
        if name == "guest_vp2": yield os.path.basename(p), src

blk = re.compile(r"if \(_pc == (-?\d+)\) \{")
asg = re.compile(r"_pc = ([^;]+);")

def analyse(src):
    pos = [(m.start(), int(m.group(1))) for m in blk.finditer(src)]
    kinds = collections.Counter(); back = 0
    for m in asg.finditer(src):
        rhs = m.group(1).strip()
        cur = max([b for s, b in pos if s < m.start()], default=None)
        if re.fullmatch(r"-?\d+", rhs): tgt = int(rhs); kinds["const"] += 1
        elif re.fullmatch(r"(true|false) \? -?\d+ : -?\d+", rhs):
            t, a, b = re.match(r"(true|false) \? (-?\d+) : (-?\d+)", rhs).groups(); tgt = int(a if t == "true" else b); kinds["const_ternary"] += 1
        elif "_cs" in rhs: kinds["call_return"] += 1; continue
        else: kinds["dynamic"] += 1; continue
        if cur is not None and tgt >= 0 and tgt <= cur: back += 1
    calls = len(re.findall(r"_cs\[_csp\+\+\]", src))
    return len(pos), kinds, back, calls

def main():
    d = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "shadercache_golden_g3")
    tot = collections.Counter(); n = 0; linear = 0
    for name, src in sources(d):
        nb, k, back, calls = analyse(src); n += 1
        ok = k["dynamic"] == 0 and k["call_return"] == 0 and back == 0 and calls == 0
        linear += ok
        tot["blocks"] += nb; tot.update(k); tot["backward"] += back; tot["calls"] += calls
        print(f"{name}: blocks={nb} const={k['const']} const_ternary={k['const_ternary']} dynamic={k['dynamic']} call/ret={k['call_return']} calls={calls} backward={back} -> {'STRAIGHT-LINE OK' if ok else 'needs loop'}")
    print(f"\n{n} guest vertex shaders; straight-line candidates {linear}; totals {dict(tot)}")

main()
