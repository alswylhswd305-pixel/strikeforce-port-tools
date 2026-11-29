# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""saud.formal -- SAUD Formal Validator for SPU instruction semantics (Z3 + angr).

What is proved, per instruction:
  For ALL register values (and, for immediate forms, ALL encodable immediate field values), the x86-64 machine code that
  the game build's compiler produces for the ps3recomp SPU helper the lifter emits (spu_<mn>, runtime/spu/spu_helpers.h,
  compiled with the build's own flags incl. -msse4.1) computes exactly the value of an independent model of the SPU ISA
  v1.2 instruction (SPEC below, written from the ISA pages, not from the helper code).
How:
  1. Immediate contract, checked exhaustively (no assumption): a real instruction word of that mnemonic is taken from the
     given SPU ELFs, its immediate field is set to every possible value, the word is decoded and lifted with the real
     spu_disasm/spu_lifter, and the literal passed to the helper is read back. The literal must equal one of
     {field, sign-extended field, field & mask}; that mapping is then used symbolically.
  2. The helpers are wrapped (out, in pointers) and compiled into a DLL with clang-cl and the build flags.
  3. angr symbolically executes each wrapper's compiled machine code (VEX lifting of the real x86/SSE code) with
     symbolic 4x32-bit register inputs and a symbolic immediate field; every finished path's output is compared to SPEC
     with Z3 under that path's constraints. UNSAT on every path = PROVEN. SAT = a concrete COUNTEREXAMPLE is printed.
     A path angr cannot model (unsupported x86 instruction, timeout) = UNPROVEN (never counted as proven).
Not covered (reported as such): floating point, loads/stores, branches, channels; the SPU interpreter itself.
Scope rule: the report states exactly which mnemonics are proven; nothing else is claimed.

  python -m saud formal [--ops a,sf,...] [--elf-dir DIR] [--report FILE] [--profile profiles/strikeforce/profile.json]
"""
import argparse, datetime, json, os, re, struct, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__)); WS = os.path.dirname(HERE)

# ---------------------------------------------------------------------------------------------------------------
# Immediate fields: (bit position of the field's LSB in the 32-bit word, width)
I10, I7, I16 = (14, 10), (14, 7), (7, 16)
# op -> (helper, input registers, immediate field or None)
OPS = {
    # word / halfword arithmetic and logic
    "a": ("spu_a", 2, None), "sf": ("spu_sf", 2, None), "ah": ("spu_ah", 2, None), "sfh": ("spu_sfh", 2, None),
    "and": ("spu_and", 2, None), "andc": ("spu_andc", 2, None), "or": ("spu_or", 2, None), "orc": ("spu_orc", 2, None),
    "xor": ("spu_xor", 2, None), "nand": ("spu_nand", 2, None), "nor": ("spu_nor", 2, None), "eqv": ("spu_eqv", 2, None),
    "selb": ("spu_selb", 3, None), "shufb": ("spu_shufb", 3, None),
    "ceq": ("spu_ceq", 2, None), "ceqh": ("spu_ceqh", 2, None), "ceqb": ("spu_ceqb", 2, None),
    "cgt": ("spu_cgt", 2, None), "cgth": ("spu_cgth", 2, None), "cgtb": ("spu_cgtb", 2, None),
    "clgt": ("spu_clgt", 2, None), "clgth": ("spu_clgth", 2, None), "clgtb": ("spu_clgtb", 2, None),
    "cg": ("spu_cg", 2, None), "bg": ("spu_bg", 2, None),
    "addx": ("spu_addx", 3, None), "sfx": ("spu_sfx", 3, None), "cgx": ("spu_cgx", 3, None), "bgx": ("spu_bgx", 3, None),
    "mpy": ("spu_mpy", 2, None), "mpyu": ("spu_mpyu", 2, None), "mpyh": ("spu_mpyh", 2, None), "mpyhh": ("spu_mpyhh", 2, None),
    "mpya": ("spu_mpya", 3, None),
    "shl": ("spu_shl", 2, None), "shlh": ("spu_shlh", 2, None), "rot": ("spu_rot", 2, None), "roth": ("spu_roth", 2, None),
    "rotm": ("spu_rotm", 2, None), "rotma": ("spu_rotma", 2, None), "rothm": ("spu_rothm", 2, None), "rothma": ("spu_rothma", 2, None),
    "shlqby": ("spu_shlqby", 2, None), "rotqby": ("spu_rotqby", 2, None), "rotqmby": ("spu_rotqmby", 2, None),
    "shlqbi": ("spu_shlqbi", 2, None), "rotqbi": ("spu_rotqbi", 2, None),
    "xsbh": ("spu_xsbh", 1, None), "xshw": ("spu_xshw", 1, None), "xswd": ("spu_xswd", 1, None),
    "clz": ("spu_clz", 1, None), "cntb": ("spu_cntb", 1, None),
    "fsm": ("spu_fsm", 1, None), "fsmh": ("spu_fsmh", 1, None), "fsmb": ("spu_fsmb", 1, None),
    "gb": ("spu_gb", 1, None), "gbh": ("spu_gbh", 1, None), "gbb": ("spu_gbb", 1, None),
    "avgb": ("spu_avgb", 2, None), "absdb": ("spu_absdb", 2, None), "sumb": ("spu_sumb", 2, None), "orx": ("spu_orx", 1, None),
    # immediate forms
    "ai": ("spu_ai", 1, I10), "ahi": ("spu_ahi", 1, I10), "andi": ("spu_andi", 1, I10), "andbi": ("spu_andbi", 1, I10),
    "ori": ("spu_ori", 1, I10), "xori": ("spu_xori", 1, I10),
    "ceqi": ("spu_ceqi", 1, I10), "cgti": ("spu_cgti", 1, I10), "clgti": ("spu_clgti", 1, I10),
    "shli": ("spu_shli", 1, I7), "roti": ("spu_roti", 1, I7), "rotmi": ("spu_rotmi", 1, I7), "rotmai": ("spu_rotmai", 1, I7),
    "shlqbyi": ("spu_shlqbyi", 1, I7), "rotqbyi": ("spu_rotqbyi", 1, I7), "rotqmbyi": ("spu_rotqmbyi", 1, I7),
    "il": ("spu_il", 0, I16), "ilh": ("spu_ilh", 0, I16), "ilhu": ("spu_ilhu", 0, I16), "iohl": ("spu_iohl", 1, I16),
    "fsmbi": ("spu_fsmbi", 0, I16),
}


# ---------------------------------------------------------------------------------------------------------------
# Independent ISA model (SPU ISA v1.2). A register is modelled as R = Concat(word0, word1, word2, word3), so SPU bit 0
# is R bit 127 and SPU byte P is R[127-8P : 120-8P]. Storage mapping (runtime): _u32[i] = SPU word i, little-endian.
def spec(op, R, f):
    import z3
    Ex, Cat, BV = z3.Extract, z3.Concat, z3.BitVecVal

    def W(x): return [Ex(127 - 32 * i, 96 - 32 * i, x) for i in range(4)]
    def H(x): return [Ex(127 - 16 * i, 112 - 16 * i, x) for i in range(8)]
    def B(x): return [Ex(127 - 8 * i, 120 - 8 * i, x) for i in range(16)]
    def cat(l): return Cat(*l)
    def mask(c, n): return z3.If(c, BV(-1, n), BV(0, n))
    def sx(v, n): return z3.SignExt(n - v.size(), v)
    def zx(v, n): return z3.ZeroExt(n - v.size(), v)
    def lanes(fn, split, *xs): return cat([fn(*t) for t in zip(*[split(x) for x in xs])])
    a = R[0] if R else None; b = R[1] if len(R) > 1 else None; c = R[2] if len(R) > 2 else None
    fld = f  # immediate field as a bit-vector of its own width (or None)

    def shl_w(v, cnt, n):    # logical left, count >= n -> 0
        return z3.If(z3.UGE(cnt, n), BV(0, n), v << cnt)
    def shr_w(v, cnt, n):
        return z3.If(z3.UGE(cnt, n), BV(0, n), z3.LShR(v, cnt))
    def sar_w(v, cnt, n):
        return z3.If(z3.UGE(cnt, n), v >> (n - 1), v >> cnt)
    def neg(v, m): return (-v) & m

    if op == "a": return lanes(lambda x, y: x + y, W, a, b)
    if op == "sf": return lanes(lambda x, y: y - x, W, a, b)
    if op == "ah": return lanes(lambda x, y: x + y, H, a, b)
    if op == "sfh": return lanes(lambda x, y: y - x, H, a, b)
    if op == "and": return a & b
    if op == "andc": return a & ~b
    if op == "or": return a | b
    if op == "orc": return a | ~b
    if op == "xor": return a ^ b
    if op == "nand": return ~(a & b)
    if op == "nor": return ~(a | b)
    if op == "eqv": return ~(a ^ b)
    if op == "selb": return (c & b) | (~c & a)
    if op == "shufb":
        cb, ab, bb = B(c), B(a), B(b); src = ab + bb; out = []
        for t in range(16):
            s = cb[t]; sel = s & 0x1F
            v = src[0]
            for j in range(1, 32): v = z3.If(sel == j, src[j], v)
            v = z3.If((s & 0xC0) == 0x80, BV(0, 8), v)
            v = z3.If((s & 0xE0) == 0xC0, BV(0xFF, 8), v)
            v = z3.If((s & 0xE0) == 0xE0, BV(0x80, 8), v)
            out.append(v)
        return cat(out)
    cmp = {"ceq": (W, lambda x, y: x == y), "ceqh": (H, lambda x, y: x == y), "ceqb": (B, lambda x, y: x == y),
           "cgt": (W, lambda x, y: x > y), "cgth": (H, lambda x, y: x > y), "cgtb": (B, lambda x, y: x > y),
           "clgt": (W, z3.UGT), "clgth": (H, z3.UGT), "clgtb": (B, z3.UGT)}
    if op in cmp:
        sp, fn = cmp[op]; return lanes(lambda x, y: mask(fn(x, y), x.size()), sp, a, b)
    if op == "cg": return lanes(lambda x, y: zx(Ex(32, 32, zx(x, 33) + zx(y, 33)), 32), W, a, b)
    if op == "bg": return lanes(lambda x, y: z3.If(z3.UGE(y, x), BV(1, 32), BV(0, 32)), W, a, b)
    if op == "addx": return lanes(lambda x, y, t: x + y + (t & 1), W, a, b, c)
    if op == "sfx": return lanes(lambda x, y, t: y + ~x + (t & 1), W, a, b, c)
    if op == "cgx": return lanes(lambda x, y, t: zx(Ex(32, 32, zx(x, 33) + zx(y, 33) + zx(t & 1, 33)), 32), W, a, b, c)
    if op == "bgx":
        return lanes(lambda x, y, t: z3.If((t & 1) == 1, z3.If(z3.UGE(y, x), BV(1, 32), BV(0, 32)),
                                            z3.If(z3.UGT(y, x), BV(1, 32), BV(0, 32))), W, a, b, c)
    lo, hi = (lambda x: Ex(15, 0, x)), (lambda x: Ex(31, 16, x))
    if op == "mpy": return lanes(lambda x, y: sx(lo(x), 32) * sx(lo(y), 32), W, a, b)
    if op == "mpyu": return lanes(lambda x, y: zx(lo(x), 32) * zx(lo(y), 32), W, a, b)
    if op == "mpyh": return lanes(lambda x, y: (zx(hi(x), 32) * zx(lo(y), 32)) << 16, W, a, b)
    if op == "mpyhh": return lanes(lambda x, y: sx(hi(x), 32) * sx(hi(y), 32), W, a, b)
    if op == "mpya": return lanes(lambda x, y, z: sx(lo(x), 32) * sx(lo(y), 32) + z, W, a, b, c)
    if op == "shl": return lanes(lambda x, y: shl_w(x, y & 0x3F, 32), W, a, b)
    if op == "shlh": return lanes(lambda x, y: shl_w(x, y & 0x1F, 16), H, a, b)
    if op == "rot": return lanes(lambda x, y: z3.RotateLeft(x, y & 0x1F), W, a, b)
    if op == "roth": return lanes(lambda x, y: z3.RotateLeft(x, y & 0xF), H, a, b)
    if op == "rotm": return lanes(lambda x, y: shr_w(x, neg(y, 0x3F), 32), W, a, b)
    if op == "rotma": return lanes(lambda x, y: sar_w(x, neg(y, 0x3F), 32), W, a, b)
    if op == "rothm": return lanes(lambda x, y: shr_w(x, neg(y, 0x1F), 16), H, a, b)
    if op == "rothma": return lanes(lambda x, y: sar_w(x, neg(y, 0x1F), 16), H, a, b)

    def qbytes_shl(x, s):           # quadword shift left by s bytes (s >= 16 -> 0)
        return z3.If(z3.UGE(s, 16), BV(0, 128), x << (zx(s, 128) * 8))
    def qbytes_rot(x, s): return z3.RotateLeft(x, zx(s & 0xF, 128) * 8)
    def qbytes_shr(x, s): return z3.If(z3.UGE(s, 16), BV(0, 128), z3.LShR(x, zx(s, 128) * 8))
    w0 = lambda x: W(x)[0]
    if op == "shlqby": return qbytes_shl(a, w0(b) & 0x1F)
    if op == "rotqby": return qbytes_rot(a, w0(b))
    if op == "rotqmby": return qbytes_shr(a, neg(w0(b), 0x1F))
    if op == "shlqbi": return a << zx(w0(b) & 7, 128)
    if op == "rotqbi": return z3.RotateLeft(a, zx(w0(b) & 7, 128))
    if op == "xsbh": return lanes(lambda x: sx(Ex(7, 0, x), 16), H, a)
    if op == "xshw": return lanes(lambda x: sx(Ex(15, 0, x), 32), W, a)
    if op == "xswd": return cat([sx(Ex(31, 0, d), 64) for d in (Ex(127, 64, a), Ex(63, 0, a))])
    if op == "clz":
        def clz(x):
            r = BV(32, 32)
            for i in range(32): r = z3.If(Ex(i, i, x) == 1, BV(31 - i, 32), r)
            return r
        return lanes(clz, W, a)
    if op == "cntb": return lanes(lambda x: sum(zx(Ex(i, i, x), 8) for i in range(8)), B, a)
    if op in ("fsm", "fsmh", "fsmb"):
        n = {"fsm": 4, "fsmh": 8, "fsmb": 16}[op]; sz = 128 // n; v = w0(a)
        return cat([mask(Ex(n - 1 - i, n - 1 - i, v) == 1, sz) for i in range(n)])
    if op in ("gb", "gbh", "gbb"):
        sp = {"gb": W, "gbh": H, "gbb": B}[op]; ls = sp(a); n = len(ls)
        g = cat([Ex(0, 0, x) for x in ls])
        return Cat(zx(g, 32), BV(0, 96))
    if op == "avgb": return lanes(lambda x, y: Ex(8, 1, zx(x, 9) + zx(y, 9) + 1), B, a, b)
    if op == "absdb": return lanes(lambda x, y: z3.If(z3.UGT(x, y), x - y, y - x), B, a, b)
    if op == "sumb":
        def s4(x): bs = [Ex(31 - 8 * i, 24 - 8 * i, x) for i in range(4)]; return sum(zx(t, 16) for t in bs)
        return cat([Cat(s4(y), s4(x)) for x, y in zip(W(a), W(b))])
    if op == "orx": return Cat(W(a)[0] | W(a)[1] | W(a)[2] | W(a)[3], BV(0, 96))
    # ---- immediates: fld = raw field bits ----
    if op in ("ai", "andi", "ori", "xori", "ceqi", "cgti", "clgti"):
        k = sx(fld, 32)
        fn = {"ai": lambda x: x + k, "andi": lambda x: x & k, "ori": lambda x: x | k, "xori": lambda x: x ^ k,
              "ceqi": lambda x: mask(x == k, 32), "cgti": lambda x: mask(x > k, 32), "clgti": lambda x: mask(z3.UGT(x, k), 32)}[op]
        return lanes(fn, W, a)
    if op == "ahi": k = sx(fld, 16); return lanes(lambda x: x + k, H, a)
    if op == "andbi": k = Ex(7, 0, fld); return lanes(lambda x: x & k, B, a)
    if op == "shli": return lanes(lambda x: shl_w(x, zx(fld, 32) & 0x3F, 32), W, a)
    if op == "roti": return lanes(lambda x: z3.RotateLeft(x, zx(fld, 32) & 0x1F), W, a)
    if op == "rotmi": return lanes(lambda x: shr_w(x, neg(zx(fld, 32), 0x3F), 32), W, a)
    if op == "rotmai": return lanes(lambda x: sar_w(x, neg(zx(fld, 32), 0x3F), 32), W, a)
    if op == "shlqbyi": return qbytes_shl(a, zx(fld, 32) & 0x1F)
    if op == "rotqbyi": return qbytes_rot(a, zx(fld, 32))
    if op == "rotqmbyi": return qbytes_shr(a, neg(zx(fld, 32), 0x1F))
    if op == "il": return cat([sx(fld, 32)] * 4)
    if op == "ilh": return cat([fld] * 8)
    if op == "ilhu": return cat([Cat(fld, BV(0, 16))] * 4)
    if op == "iohl": return lanes(lambda x: x | zx(fld, 32), W, a)
    if op == "fsmbi": return cat([mask(Ex(15 - i, 15 - i, fld) == 1, 8) for i in range(16)])
    raise KeyError(op)


# ---------------------------------------------------------------------------------------------------------------
def load_profile(p):
    return json.load(open(p, encoding="utf-8")) if p and os.path.exists(p) else {}


def sample_words(elf_dir, tools):
    """first real instruction word per mnemonic found in the SPU ELFs (images used by the game)."""
    sys.path.insert(0, tools)
    from spu_disasm import spu_decode
    found = {}
    for root, _, files in os.walk(elf_dir):
        for fn in files:
            if fn != "image.elf" and not fn.endswith(".elf"):
                continue
            b = open(os.path.join(root, fn), "rb").read()
            if b[:4] != b"\x7fELF":
                continue
            phoff = struct.unpack_from(">I", b, 28)[0]; n = struct.unpack_from(">H", b, 44)[0]
            for k in range(n):
                t, off, va, pa, fs, ms, fl, al = struct.unpack_from(">IIIIIIII", b, phoff + 32 * k)
                if t != 1 or not fl & 1:
                    continue
                for o in range(0, fs - 3, 4):
                    w = struct.unpack_from(">I", b, off + o)[0]
                    m = spu_decode(w, va + o).mnemonic
                    if m in OPS and m not in found:
                        found[m] = w
    return found


def lifter_literal(tools, word):
    sys.path.insert(0, tools)
    import spu_lifter as L
    from spu_disasm import spu_decode
    d = spu_decode(word, 0x4000)
    lf = L.SPULifter(prefix="z_"); lf.func_starts = {0x4004}
    body = "\n".join(lf.lift_function([d], 0x4000, 0x4004).body_lines)
    m = re.search(r"= (spu_\w+)\((.*)\);", body)
    return d.mnemonic, m.group(1) if m else None, (m.group(2).split(",")[-1].strip() if m else None)


def immediate_contract(op, word, tools):
    """Exhaustive: the literal the lifter emits for every value of the field. Returns mapping kind or a failure."""
    helper, nin, (pos, width) = OPS[op]
    lits = {}
    for v in range(1 << width):
        w = (word & ~(((1 << width) - 1) << pos)) | (v << pos)
        mn, h, lit = lifter_literal(tools, w)
        if mn != op or h != helper:
            return None, f"field {v}: decodes as {mn}/{h}"
        lits[v] = int(lit, 0)
    sext = lambda v: v - (1 << width) if v >> (width - 1) else v
    for kind, fn in (("zero-extended", lambda v: v), ("sign-extended", sext)):
        if all(lits[v] == fn(v) for v in lits):
            return kind, None
    bad = [(v, lits[v]) for v in list(lits)[:4]]
    return None, f"literal is neither the field nor its sign extension: {bad}"


def build_dll(ops, prof, outdir):
    os.makedirs(outdir, exist_ok=True)
    src = ["/* GENERATED by saud.formal: one exported wrapper per SPU helper (pointers in/out). */",
           '#include "spu_helpers.h"']
    for op in ops:
        helper, nin, imm = OPS[op]
        args = ", ".join(["u128* o"] + [f"const u128* r{i}" for i in range(nin)] + (["int32_t k"] if imm else []))
        call = ", ".join([f"*r{i}" for i in range(nin)] + (["k"] if imm else []))
        src.append(f"__declspec(dllexport) void f_{op}({args}) {{ *o = {helper}({call}); }}")
    src.append("int __stdcall _DllMainCRTStartup(void* h, unsigned r, void* p) { (void)h; (void)r; (void)p; return 1; }")
    c = os.path.join(outdir, "saud_formal_ops.c"); open(c, "w").write("\n".join(src) + "\n")
    dll = os.path.join(outdir, "saud_formal_ops.dll")
    cmd = [prof["clang_cl"], "/nologo", "-TC"] + prof["spu_cflags"] + [f"-I{d}" for d in prof["spu_includes"]] + \
          ["/LD", "-w", f"/Fe{dll}", f"/Fo{os.path.join(outdir, 'saud_formal_ops.obj')}", c, "/link", "/NOENTRY", "/NODEFAULTLIB"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("DLL build failed:\n" + (r.stdout + r.stderr)[-3000:])
    return dll


def prove(proj, op, contract, timeout):
    import angr, claripy, z3
    helper, nin, imm = OPS[op]
    sym = proj.loader.find_symbol(f"f_{op}")
    if sym is None:
        return dict(op=op, result="UNPROVEN", why="symbol missing")
    base = 0x7F000000; out = base; ins = [base + 0x100 * (i + 1) for i in range(nin)]
    words = [[claripy.BVS(f"r{i}w{j}", 32) for j in range(4)] for i in range(nin)]
    fld = claripy.BVS("field", imm[1]) if imm else None
    if imm:
        k = fld.sign_extend(32 - imm[1]) if contract == "sign-extended" else fld.zero_extend(32 - imm[1])
    args = [out] + ins + ([k] if imm else [])
    st = proj.factory.call_state(sym.rebased_addr, *args, add_options={angr.options.ZERO_FILL_UNCONSTRAINED_MEMORY,
                                                                       angr.options.ZERO_FILL_UNCONSTRAINED_REGISTERS})
    for i, p in enumerate(ins):
        for j in range(4):
            st.memory.store(p + 4 * j, words[i][j], endness="Iend_LE")
    sm = proj.factory.simulation_manager(st)
    t0 = time.time()
    sm.run(n=4000)
    paths = sm.deadended
    if sm.errored or sm.active or not paths:
        why = (repr(sm.errored[0].error)[:200] if sm.errored else ("still active" if sm.active else "no finished path"))
        return dict(op=op, result="UNPROVEN", why=why, secs=round(time.time() - t0, 1))
    # Z3 model of the inputs, mapped to SPEC's register view: R = Concat(w0, w1, w2, w3)
    zw = [[z3.BitVec(f"r{i}w{j}", 32) for j in range(4)] for i in range(nin)]
    R = [z3.Concat(*zw[i]) for i in range(nin)]
    zf = z3.BitVec("field", imm[1]) if imm else None
    want = spec(op, R, zf)
    for s in paths:
        got = [s.memory.load(out + 4 * j, 4, endness="Iend_LE") for j in range(4)]
        sol = z3.Solver(); sol.set("timeout", int(timeout * 1000))
        conv = claripy.backends.z3.convert
        g = z3.Concat(*[conv(x) for x in got])
        for cst in s.solver.constraints:
            sol.add(conv(cst))
        sol.add(g != want)
        r = sol.check()
        if r == z3.sat:
            m = sol.model()
            ex = {str(d): hex(m[d].as_long()) for d in m.decls() if str(d).startswith(("r", "field"))}
            return dict(op=op, result="COUNTEREXAMPLE", inputs=ex, got=hex(m.eval(g, True).as_long()),
                        want=hex(m.eval(want, True).as_long()), secs=round(time.time() - t0, 1))
        if r != z3.unsat:
            return dict(op=op, result="UNPROVEN", why=f"solver {r}", secs=round(time.time() - t0, 1))
    return dict(op=op, result="PROVEN", paths=len(paths), immediate=contract, secs=round(time.time() - t0, 1))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="saud formal")
    ap.add_argument("--profile", default=os.path.join(WS, "profiles", "strikeforce", "profile.json"))
    ap.add_argument("--ops", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--timeout", type=float, default=120)
    a = ap.parse_args(argv)
    prof = load_profile(a.profile)
    ops = [o for o in (a.ops.split(",") if a.ops else OPS) if o]
    tools = prof["ps3recomp_tools"]
    samples = sample_words(prof["spu_elf_dir"], tools)
    contracts, rows = {}, []
    for op in ops:
        if OPS[op][2]:
            if op not in samples:
                rows.append(dict(op=op, result="UNPROVEN", why="no instruction of this kind in the given SPU programs")); continue
            kind, err = immediate_contract(op, samples[op], tools)
            if err:
                rows.append(dict(op=op, result="CONTRACT-MISMATCH", why=err)); continue
            contracts[op] = kind
    todo = [op for op in ops if not any(r["op"] == op for r in rows)]
    out = os.path.join(WS, "build", "formal")
    dll = build_dll(todo, prof, out)
    import angr, logging
    logging.getLogger("angr").setLevel(logging.ERROR); logging.getLogger("cle").setLevel(logging.ERROR)
    proj = angr.Project(dll, auto_load_libs=False)
    for op in todo:
        try:
            r = prove(proj, op, contracts.get(op), a.timeout)
        except Exception as ex:
            r = dict(op=op, result="UNPROVEN", why=f"{type(ex).__name__}: {str(ex)[:200]}")
        r["in_game_programs"] = op in samples
        rows.append(r); print(json.dumps(r), flush=True)
    rows.sort(key=lambda r: r["op"])
    cnt = {k: sum(1 for r in rows if r["result"] == k) for k in ("PROVEN", "COUNTEREXAMPLE", "CONTRACT-MISMATCH", "UNPROVEN")}
    rep = a.report or os.path.join(WS, "docs", f"FORMAL_SPU_{datetime.date.today():%Y%m%d}.md")
    with open(rep, "w", encoding="utf-8") as f:
        f.write(f"# SAUD Formal Validator: SPU helper semantics ({datetime.datetime.now():%Y-%m-%d %H:%M})\n\n")
        f.write("Proof = for ALL inputs (and all immediate field values), the compiled x86-64 code of the helper equals the "
                "independent SPU ISA model (Z3 over angr's symbolic execution of the DLL built with the game's SPU flags). "
                "Only the mnemonics marked PROVEN are proven; the rest are not claimed. Floating point, memory, branches and "
                "channels are out of scope and remain covered only by the randomized equivalence harness.\n\n")
        f.write(f"Summary: {cnt}\n\n| op | result | immediate contract | paths | seconds | detail |\n|---|---|---|---|---|---|\n")
        for r in rows:
            det = r.get("why") or (f"inputs {r['inputs']} got {r['got']} want {r['want']}" if r["result"] == "COUNTEREXAMPLE" else "")
            f.write(f"| {r['op']} | {r['result']} | {r.get('immediate') or ''} | {r.get('paths', '')} | {r.get('secs', '')} | {det} |\n")
    json.dump(rows, open(rep.replace(".md", ".json"), "w"), indent=1)
    print("summary", cnt, "report", rep)
    return 0 if not cnt["COUNTEREXAMPLE"] and not cnt["CONTRACT-MISMATCH"] else 2


if __name__ == "__main__":
    sys.exit(main())
