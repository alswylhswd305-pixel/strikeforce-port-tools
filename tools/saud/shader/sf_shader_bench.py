# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_shader_bench.py -- offline compile-time benchmark of the game's real shaders (read-only).

  python sf_shader_bench.py [cache_dir] [--flags 0,4,16384]

Reads every *.sfsc file of the persistent shader cache ([sf-sc1812] format: "SFSC1812" | u64 n | HLSL source |
u32 len+name | u32 len+entry | u32 len+target | u32 f1 f2 | u64 bloblen | blob), recompiles each source with the system
d3dcompiler_47.dll under each flag set and reports compile time and output size. Flags: 0 = what the game uses
(optimization level 1), 4 = D3DCOMPILE_SKIP_OPTIMIZATION, 16384 = OPTIMIZATION_LEVEL0, 32768 = LEVEL3.
It also checks that recompiling with the game's own flags reproduces the cached bytecode (proves the bench is faithful).
"""
import ctypes, glob, os, struct, sys, time

d3dc = ctypes.WinDLL("d3dcompiler_47.dll")
D3DCompile = d3dc.D3DCompile
D3DCompile.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p,
                       ctypes.c_char_p, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p)]

def blob_bytes(p):
    vt = ctypes.cast(ctypes.cast(p, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    getptr = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(vt[3]); getsz = ctypes.WINFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p)(vt[4])
    rel = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])
    data = ctypes.string_at(getptr(p), getsz(p)); rel(p); return data

def parse(path):
    b = open(path, "rb").read()
    if b[:8] != b"SFSC1812": return None
    o = 8; n = struct.unpack_from("<Q", b, o)[0]; o += 8; src = b[o:o + n]; o += n; s = []
    for _ in range(3):
        L = struct.unpack_from("<I", b, o)[0]; o += 4; s.append(b[o:o + L]); o += L
    f1, f2 = struct.unpack_from("<II", b, o); o += 8; bl = struct.unpack_from("<Q", b, o)[0]; o += 8
    return dict(src=src, name=s[0], entry=s[1], target=s[2], f1=f1, f2=f2, blob=b[o:o + bl])

def comp(e, flags):
    code = ctypes.c_void_p(); err = ctypes.c_void_p(); t = time.perf_counter()
    hr = D3DCompile(e["src"], len(e["src"]), e["name"], None, None, e["entry"], e["target"], flags, e["f2"], ctypes.byref(code), ctypes.byref(err))
    dt = (time.perf_counter() - t) * 1000
    if err.value: blob_bytes(err)
    return (hr & 0xFFFFFFFF), dt, (blob_bytes(code) if code.value else b"")

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    d = args[0] if args else os.path.join(os.path.dirname(__file__), "..", "shadercache_golden_g3")
    fl = [0, 4, 16384]
    for a in sys.argv[1:]:
        if a.startswith("--flags"): fl = [int(x) for x in a.split("=", 1)[1].split(",")]
    ents = [e for e in (parse(p) for p in sorted(glob.glob(os.path.join(d, "*.sfsc")))) if e]
    print(f"{len(ents)} shaders in {d}")
    tot = {f: 0.0 for f in fl}; same = 0; fails = {f: 0 for f in fl}; rows = []
    for e in ents:
        r = {}
        for f in fl:
            hr, dt, code = comp(e, f); tot[f] += dt; r[f] = (dt, len(code), hr)
            if hr != 0: fails[f] += 1
            if f == e["f1"] and code == e["blob"]: same += 1
        rows.append((r[fl[0]][0], e["name"].decode(), e["target"].decode(), r))
    rows.sort(reverse=True)
    print("faithful: recompiling with the game's flags reproduced the cached bytecode for", same, "of", len(ents))
    print("totals ms:", {f: round(tot[f], 1) for f in fl}, "failures:", fails)
    print("slowest 12 (ms and bytes per flag set):")
    for t0, nm, tg, r in rows[:12]:
        print(f"  {nm:10s} {tg}  " + "  ".join(f"f{f}: {r[f][0]:7.1f} ms {r[f][1]:6d} B" for f in fl))

if __name__ == "__main__":
    main()
