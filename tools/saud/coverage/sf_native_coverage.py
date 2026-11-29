# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_native_coverage.py -- SAUD Native Coverage: how much of the running game is native PC code, and what is not yet.

  python sf_native_coverage.py <session> [<session> ...] [--profiles DIR ...] [--out FILE]
      <session> = play_logs prefix, e.g. candidate_g8b_20261129-023449 (reads its _stderr.log / _stdout.log)
      --profiles: folders of sf_crowd_profile / sf_sampler profile_*.txt files (CPU time per thread and function)

Offline: reads logs only, never starts the game. Reports
  * PPU (Cell main CPU): lifted functions in the build, any PPU interpreter fallbacks seen,
  * SPU (8 co-processors): native dispatches vs whole images sent to the interpreter (SPU_INTERP_MISS: fingerprint,
    size, entry), code the game loads at run time that is interpreted (per image, LS address), self-modifying-code
    hand-offs, and -- from profiles -- the CPU share of every SPU thread spent in native code vs interpreter vs lookup,
  * GPU (RSX): runtime shader translations (cache misses) vs cache hits,
  * a list of what is left to convert, biggest cost first.
"""
import argparse, collections, glob, os, re

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LOGS = os.path.join(ROOT, "play_logs")
AP = argparse.ArgumentParser(); AP.add_argument("sessions", nargs="+"); AP.add_argument("--profiles", nargs="*", default=[])
AP.add_argument("--out"); A = AP.parse_args()

CAT = [("spu_interp", re.compile(r"^(spu_step|spu_interp\w*|spu_smc\w*|spu_microstep\w*|spu_exec\w*)$")),
       ("spu_lookup", re.compile(r"^(spu_lifted_lookup\w*|spu_lookup\w*)$")),
       ("spu_native", re.compile(r"^spu_[0-9a-f]{16,}_|_spu_func_|^spu_sfovl")),
       ("ppu_native", re.compile(r"func_[0-9A-F]{8}")),
       ("gpu_translate", re.compile(r"^(rsx_|vp_|upload_|render_frame|off_rt_|gcm_|cellGcm|sf1810_)")),
       ("os_driver", re.compile(r"^<module ")),
       ("vmx_math", re.compile(r"vmx_|^fmaf$"))]
def cat(name):
    for c, rx in CAT:
        if rx.search(name): return c
    return "runtime_other"

def parse_profile(p):
    threads = []; cur = None
    for l in open(p, encoding="utf-8", errors="replace"):
        m = re.match(r"== thread (\d+): CPU (\d+) ms", l)
        if m: cur = dict(tid=m.group(1), cpu=int(m.group(2)), cats=collections.Counter(), top=[]); threads.append(cur); continue
        if l.startswith("  -- "): cur = None if cur is None else dict(cur, _stop=True) if False else cur; continue
        m = re.match(r"\s+([\d.]+)%\s+(.+?)\s*$", l)
        if m and cur is not None and not cur.get("_objs"):
            nm = m.group(2); nm = re.sub(r"^\?(\w+)@@.*$", r"\1", nm); pct = float(m.group(1))
            if nm.endswith(".obj") or ".obj" in nm or nm.startswith("ps3recomp_runtime:"): cur["_objs"] = True; continue
            cur["cats"][cat(nm)] += pct; cur["top"].append((pct, nm))
        if l.strip().startswith("-- by object"):
            if cur is not None: cur["_objs"] = True
    return threads

out = ["# SAUD Native Coverage", ""]
todo = []
for s in A.sessions:
    logs = [os.path.join(LOGS, s + sfx) for sfx in ("_stderr.log", "_stdout.log")]
    disp = 0; miss = {}; unl = collections.defaultdict(set); smc = collections.Counter(); ppu_interp = 0; sc_miss = 0; pso_miss = 0
    images = collections.Counter()
    for p in logs:
        if not os.path.exists(p): continue
        for l in open(p, errors="replace"):
            if "dispatch HIT" in l:
                disp += 1; m = re.search(r"image=(\d+)", l)
                if m: images[m.group(1)] += 1
            elif "SPU_INTERP_MISS" in l:
                m = re.search(r"fp=(0x[0-9A-Fa-f]+) size=(\d+) entry=(0x[0-9A-Fa-f]+).*img=(\d+)", l)
                if m: miss[m.group(1)] = dict(size=int(m.group(2)), entry=m.group(3), img=m.group(4))
            elif "unlifted LS" in l:
                m = re.search(r"img=(\d+) \w+(?: into)? unlifted LS (0x[0-9A-Fa-f]+)", l)
                if m: unl[m.group(1)].add(m.group(2))
            elif "[spu-smc] microstep" in l:
                m = re.search(r"img=(\d+) pc=(0x[0-9A-Fa-f]+)", l); smc[m.group(1) if m else "?"] += 1
            elif re.search(r"\[ppu[^\]]*\].*interp", l, re.I): ppu_interp += 1
            elif "[sf-sc1812] miss" in l: sc_miss += 1
            elif "[sf-psolib] miss" in l: pso_miss += 1
    out += [f"## Session {s}", "",
            "| part of the PS3 | native PC code | still emulated / interpreted |", "|---|---|---|",
            f"| PPU (main CPU) | all game code lifted to C++ | interpreter fallbacks seen: {ppu_interp} |",
            f"| SPU jobs | {disp} dispatches to lifted C++ ({len(images)} images) | {len(miss)} whole image(s) interpreted; "
            f"run-time loaded code interpreted in {len(unl)} image(s) ({sum(len(v) for v in unl.values())} entry points); "
            f"self-modifying-code hand-offs {sum(smc.values())} |",
            f"| GPU (RSX) | translated to D3D12/HLSL, cached | shader translations at run time (cache misses): {sc_miss}, pipeline misses: {pso_miss} |", ""]
    for fp, d in miss.items():
        out.append(f"- **Whole SPU image in the interpreter**: fp {fp}, {d['size']} bytes, entry {d['entry']} (img {d['img']})")
        todo.append((1, f"Lift SPU image fp {fp} ({d['size']} bytes, entry {d['entry']}): runs fully interpreted"))
    for img, ls in unl.items():
        out.append(f"- **Run-time loaded SPU code, interpreted** in image {img}: LS " + ", ".join(sorted(ls)))
        todo.append((2, f"Capture + lift run-time loaded code of SPU image {img} (LS {', '.join(sorted(ls))})"))
    if sc_miss: todo.append((4, f"Ship a complete shader cache ({sc_miss} run-time shader translations in {s})"))
    out.append("")

profs = [p for d in A.profiles for p in sorted(glob.glob(os.path.join(d, "profile_*.txt")))]
if profs:
    out += ["## CPU time by kind of code (profiles)", "",
            "| profile | thread | CPU ms | SPU native | SPU interpreter | SPU lookup | PPU native | GPU translation | OS/driver | other |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    spu_tot = collections.Counter()
    for p in profs:
        for t in parse_profile(p):
            c = t["cats"]
            if t["cpu"] < 150: continue
            row = [c["spu_native"], c["spu_interp"], c["spu_lookup"], c["ppu_native"], c["gpu_translate"], c["os_driver"],
                   100 - sum(c[k] for k in ("spu_native", "spu_interp", "spu_lookup", "ppu_native", "gpu_translate", "os_driver"))]
            out.append(f"| {os.path.basename(os.path.dirname(p))}/{os.path.basename(p)[8:22]} | {t['tid']} | {t['cpu']} | "
                       + " | ".join(f"{x:.1f}%" for x in row) + " |")
            for k in ("spu_native", "spu_interp", "spu_lookup"): spu_tot[k] += c[k] * t["cpu"] / 100
    tot = sum(spu_tot.values())
    if tot:
        nat = 100 * spu_tot["spu_native"] / tot
        out += ["", f"**SPU native coverage by CPU time: {nat:.1f}%** "
                    f"(interpreter {100 * spu_tot['spu_interp'] / tot:.1f}%, lookup {100 * spu_tot['spu_lookup'] / tot:.1f}%)", ""]
        if nat < 99: todo.append((0, f"SPU time is only {nat:.0f}% native in these profiles: the interpreted image(s) above are the cost"))
out += ["## Left to convert (biggest first)", ""] + [f"{i + 1}. {t}" for i, (_, t) in enumerate(sorted(set(todo)))]
path = A.out or os.path.join(HERE, "out", "native_coverage_" + A.sessions[0] + ".md")
open(path, "w", encoding="utf-8").write("\n".join(out)); print("\n".join(out)); print("->", path)
