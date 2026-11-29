# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_sampler.py -- no-install sampling CPU profiler for a running MyGameRecomp.exe (read-only analysis tool).

  python sf_sampler.py --pid PID --secs 20 --map <exe .map> [--hz 500] [--threads 4] [--out report.txt]

How: picks the N busiest threads of PID (by CPU time growth over 1 s), then for --secs samples each one at --hz:
SuspendThread -> GetThreadContext(RIP) -> ResumeThread (the same method sampling profilers use; each thread is paused for
microseconds). RIPs inside the exe are mapped to the nearest preceding symbol of the linker .map (MSVC/lld format,
'0001:off name VA obj'). Output: per thread, % of samples per function and per object file. It never writes into the
game, never kills it, and only opens the PID given.  Validate first on a process you started (see --selftest).
"""
import argparse, bisect, ctypes, ctypes.wintypes as wt, os, re, subprocess, sys, time, collections

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
TH32CS_SNAPTHREAD = 0x4
THREAD_ACCESS = 0x0002 | 0x0008 | 0x0040   # SUSPEND_RESUME | GET_CONTEXT | QUERY_INFORMATION
PROCESS_ACCESS = 0x0400 | 0x0010           # QUERY_INFORMATION | VM_READ
CONTEXT_CONTROL = 0x00100001

class THREADENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ThreadID", wt.DWORD), ("th32OwnerProcessID", wt.DWORD),
                ("tpBasePri", ctypes.c_long), ("tpDeltaPri", ctypes.c_long), ("dwFlags", wt.DWORD)]

k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.OpenThread.restype = wt.HANDLE
k32.OpenProcess.restype = wt.HANDLE
k32.SuspendThread.argtypes = [wt.HANDLE]; k32.ResumeThread.argtypes = [wt.HANDLE]
k32.GetThreadContext.argtypes = [wt.HANDLE, ctypes.c_void_p]
k32.GetThreadTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
k32.CloseHandle.argtypes = [wt.HANDLE]

def threads_of(pid):
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    te = THREADENTRY32(); te.dwSize = ctypes.sizeof(te); out = []
    ok = k32.Thread32First(snap, ctypes.byref(te))
    while ok:
        if te.th32OwnerProcessID == pid: out.append(te.th32ThreadID)
        ok = k32.Thread32Next(snap, ctypes.byref(te))
    k32.CloseHandle(snap); return out

def cpu100ns(h):
    c, e, kt, ut = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
    if not k32.GetThreadTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)): return 0
    f = lambda t: (t.dwHighDateTime << 32) | t.dwLowDateTime
    return f(kt) + f(ut)

def exe_base(pid):
    hp = k32.OpenProcess(PROCESS_ACCESS, False, pid)
    mods = (ctypes.c_void_p * 1)(); need = wt.DWORD()
    psapi.EnumProcessModules(wt.HANDLE(hp), mods, ctypes.sizeof(mods), ctypes.byref(need))
    k32.CloseHandle(hp); return mods[0] or 0

class MODULEINFO(ctypes.Structure):
    _fields_ = [("lpBaseOfDll", ctypes.c_void_p), ("SizeOfImage", wt.DWORD), ("EntryPoint", ctypes.c_void_p)]

def modules(pid):
    """[(base, end, name)] of every module loaded in PID, to name samples outside the exe."""
    hp = k32.OpenProcess(PROCESS_ACCESS, False, pid)
    arr = (ctypes.c_void_p * 1024)(); need = wt.DWORD(); out = []
    if psapi.EnumProcessModulesEx(wt.HANDLE(hp), arr, ctypes.sizeof(arr), ctypes.byref(need), 3):
        for i in range(min(1024, need.value // ctypes.sizeof(ctypes.c_void_p))):
            mi = MODULEINFO(); nm = ctypes.create_unicode_buffer(260)
            psapi.GetModuleInformation(wt.HANDLE(hp), ctypes.c_void_p(arr[i]), ctypes.byref(mi), ctypes.sizeof(mi))
            psapi.GetModuleBaseNameW(wt.HANDLE(hp), ctypes.c_void_p(arr[i]), nm, 260)
            out.append((mi.lpBaseOfDll or 0, (mi.lpBaseOfDll or 0) + mi.SizeOfImage, nm.value))
    k32.CloseHandle(hp); out.sort(); return out

def dll_exports(name):
    """(sorted RVAs, names) of a system DLL's exports, read from THIS process (system DLLs share one base per boot)."""
    try:
        h = ctypes.WinDLL(name)._handle
    except OSError:
        return 0, [], []
    rd = lambda off, n: ctypes.string_at(h + off, n)
    u32 = lambda off: int.from_bytes(rd(off, 4), "little"); u16 = lambda off: int.from_bytes(rd(off, 2), "little")
    pe = u32(0x3C); exp = u32(pe + 0x88)
    if not exp: return h, [], []
    nnames, fn_tab, nm_tab, ord_tab = u32(exp + 0x18), u32(exp + 0x1C), u32(exp + 0x20), u32(exp + 0x24)
    out = []
    for i in range(nnames):
        nm = ctypes.string_at(h + u32(nm_tab + 4 * i)).decode("latin1")
        out.append((u32(fn_tab + 4 * u16(ord_tab + 2 * i)), nm))
    out.sort(); return h, [r for r, _ in out], [n for _, n in out]

def load_map(path):
    pref = 0x140000000; syms = []
    rx = re.compile(r"^\s*0001:[0-9a-fA-F]+\s+(\S+)\s+([0-9a-fA-F]{9,16})\s+(?:f\s+)?(?:i\s+)?(\S+)\s*$")
    for line in open(path, encoding="latin1"):
        m = re.search(r"Preferred load address is ([0-9a-fA-F]+)", line)
        if m: pref = int(m.group(1), 16); continue
        m = rx.match(line)
        if m: syms.append((int(m.group(2), 16) - pref, m.group(1), m.group(3)))
    syms.sort(); return [s[0] for s in syms], syms

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", type=int); ap.add_argument("--secs", type=float, default=20); ap.add_argument("--hz", type=float, default=500)
    ap.add_argument("--threads", type=int, default=4); ap.add_argument("--map"); ap.add_argument("--out"); ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--no-stack", action="store_true", help="RIP only (no caller attribution for samples outside the exe)")
    ap.add_argument("--stack-bytes", type=int, default=16384, help="stack bytes scanned for the calling exe frame")
    a = ap.parse_args()
    child = None
    if a.selftest:   # validate the mechanics on our own busy child process
        child = subprocess.Popen([sys.executable, "-I", "-c", "import time\nt=time.time()\nwhile time.time()-t<15:\n    sum(range(1000))"])
        a.pid = child.pid; time.sleep(1.0)
    tids = threads_of(a.pid)
    hs = {t: k32.OpenThread(THREAD_ACCESS, False, t) for t in tids}
    t0 = {t: cpu100ns(h) for t, h in hs.items() if h}; time.sleep(1.0)
    busy = sorted(((cpu100ns(h) - t0.get(t, 0)) / 1e4, t) for t, h in hs.items() if h)[::-1][: a.threads]
    base = exe_base(a.pid)
    ctx = ctypes.create_string_buffer(1232 + 16)
    addr = (ctypes.addressof(ctx) + 15) & ~15
    ctypes.c_uint32.from_address(addr + 0x30).value = CONTEXT_CONTROL
    samples = {t: [] for _, t in busy}; misses = 0
    # [2026-11-29] caller attribution for samples outside the exe (ntdll, drivers): while the thread is suspended, read
    # STACK_SCAN bytes at RSP; the first qword that points into the exe image is taken as the calling exe function
    # (stack-scan heuristic, labelled "~" in the report). --no-stack keeps the old RIP-only behaviour.
    hp_read = k32.OpenProcess(PROCESS_ACCESS, False, a.pid) if not a.no_stack else None
    STACK_SCAN = a.stack_bytes; sbuf = ctypes.create_string_buffer(STACK_SCAN); got = ctypes.c_size_t(0)
    ntdll_hist = {t: collections.Counter() for _, t in busy}   # leaf RIPs inside ntdll (resolved to exports below)
    callers = {t: [] for _, t in busy}
    period = 1.0 / a.hz; end = time.perf_counter() + a.secs
    while time.perf_counter() < end:
        for _, t in busy:
            h = hs[t]
            if k32.SuspendThread(h) == 0xFFFFFFFF: misses += 1; continue
            ctypes.c_uint32.from_address(addr + 0x30).value = CONTEXT_CONTROL
            ok = k32.GetThreadContext(h, ctypes.c_void_p(addr))
            rip = ctypes.c_uint64.from_address(addr + 0xF8).value if ok else 0
            stk = None
            if ok and hp_read and not (0 <= rip - base < 0x10000000):
                rsp = ctypes.c_uint64.from_address(addr + 0x98).value
                if k32.ReadProcessMemory(hp_read, ctypes.c_void_p(rsp), sbuf, STACK_SCAN, ctypes.byref(got)):
                    stk = sbuf.raw[:got.value]
            k32.ResumeThread(h)
            if ok:
                samples[t].append(rip); c = 0
                if stk:
                    for i in range(0, len(stk) - 7, 8):
                        q = int.from_bytes(stk[i:i + 8], "little")
                        if 0x1000 <= q - base < 0x10000000: c = q; break
                callers[t].append(c)
            else: misses += 1
        time.sleep(period)
    if hp_read: k32.CloseHandle(hp_read)
    for h in hs.values():
        if h: k32.CloseHandle(h)
    if child: child.wait()
    addrs, syms = load_map(a.map) if a.map else ([], [])
    mods = modules(a.pid) if (not child or child.poll() is None) else []
    def modname(r):
        for b, e, n in mods:
            if b <= r < e: return n
        return "unknown"
    lines = [f"pid {a.pid} exe base 0x{base:X} map symbols {len(syms)} secs {a.secs} hz {a.hz} context failures {misses}"]
    for ms, t in busy:
        rips = samples[t]; fn = collections.Counter(); ob = collections.Counter(); inexe = 0
        for r in rips:
            off = r - base
            if syms and 0 <= off < 0x10000000:
                i = bisect.bisect_right(addrs, off) - 1
                if i >= 0: fn[syms[i][1]] += 1; ob[syms[i][2]] += 1; inexe += 1; continue
            fn["<module " + (modname(r) if mods else "outside exe") + ">"] += 1
        n = max(1, len(rips))
        lines.append(f"\n== thread {t}: CPU {ms:.0f} ms in the 1 s probe, {len(rips)} samples, {100*inexe/n:.1f}% inside the exe")
        lines += [f"  {100*c/n:5.1f}%  {name}" for name, c in fn.most_common(25)]
        lines.append("  -- by object file:")
        lines += [f"  {100*c/n:5.1f}%  {name}" for name, c in ob.most_common(8)]
        nb, nr, nn = dll_exports("ntdll.dll")
        if nr:
            nc = collections.Counter()
            for r in rips:
                if mods and modname(r).lower() == "ntdll.dll":
                    j = bisect.bisect_right(nr, r - nb) - 1
                    nc[nn[j] if j >= 0 else "?"] += 1
            if nc:
                lines.append("  -- ntdll samples by nearest export:")
                lines += [f"  {100*c/n:5.1f}%  ntdll!{name}" for name, c in nc.most_common(10)]
        cs = callers.get(t) or []
        if syms and any(cs):
            cc = collections.Counter()
            for r, c in zip(rips, cs):
                if 0 <= r - base < 0x10000000: continue
                mod = modname(r) if mods else "outside exe"
                if c:
                    i = bisect.bisect_right(addrs, c - base) - 1
                    cc[f"{mod} <- ~{syms[i][1] if i >= 0 else hex(c - base)}"] += 1
                else: cc[f"{mod} <- (no exe frame in {STACK_SCAN} B)"] += 1
            lines.append("  -- samples outside the exe, by calling exe function (stack scan):")
            lines += [f"  {100*c/n:5.1f}%  {name}" for name, c in cc.most_common(15)]
    text = "\n".join(lines); print(text)
    if a.out: open(a.out, "w", encoding="utf-8").write(text)

if __name__ == "__main__":
    main()
