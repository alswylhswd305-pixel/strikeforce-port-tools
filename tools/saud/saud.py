#!/usr/bin/env python3
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""saud.py -- single entry point for the SAUD toolkit (thin dispatcher; it does not change any tool's logic).

  python tools/saud/saud.py list [ROLE]          list every tool, grouped by role
  python tools/saud/saud.py TOOL [ARGS...]       run a tool by name (e.g. sf_doctor, sf_stall_report, rsx_recovery)
  python tools/saud/saud.py ROLE/TOOL [ARGS...]  same, when a name is ambiguous
  python tools/saud/saud.py engine [ARGS...]     the SAUD Universal Recomp core (`python -m saud`: fixdb, formal, ...)
  python tools/saud/saud.py test                 run the pure-python self-tests (test_*.py) found in the toolkit

Every role folder (and ../coverage_tools for sf_hle_audit) is put on PYTHONPATH, so tools that import each other
keep working after the reorganisation.
"""
import os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROLES = {
    "doctor":   "log doctor, regression checks and git auto-bisect (doctor/recomp_doctor, bisect in bisect_orig/)",
    "recovery": "audio + RSX recovery: reference-vs-native trace comparison and adapters (recovery/saud_recovery)",
    "audio":    "audio / voice checks on logs and captures",
    "rsx":      "RenderDoc capture, pass export, shadow-pass and frame/image diff tools",
    "perf":     "sampling profiler, stall/frame-time reports, battle bench, frame monitor",
    "shader":   "shader compile benchmark and vertex-shader flow analysis",
    "coverage": "native-code coverage, HLE import audit, handler audit, recording coverage",
    "analysis": "static analysis of your own ELF (call graph explorer, callers) and Ghidra SPU cross-check",
    "recorder": "gameplay recorder and replay (PAD_FILE)",
    "devmode":  "Developer Mode: read-only guest-memory reader, snapshot diff, position finder, watch report",
    "pipeline": "automated session / pipeline drivers and the SAUD Universal Recomp engine (pipeline/engine)",
}
SKIP_DIRS = {"__pycache__", "demo", "ghidra_scripts", "engine"}


def tools():
    out = {}
    for role in ROLES:
        base = os.path.join(HERE, role)
        for dp, dn, fn in os.walk(base):
            dn[:] = [d for d in dn if d not in SKIP_DIRS]
            for f in sorted(fn):
                if f.endswith((".py", ".pyw")) and not f.startswith(("test_", "__")):
                    out.setdefault(os.path.splitext(f)[0], []).append((role, os.path.join(dp, f)))
    return out


def env():
    e = dict(os.environ)
    paths = [os.path.join(HERE, "pipeline", "engine"), os.path.join(HERE, "recovery")]
    for role in ROLES:
        for dp, dn, fn in os.walk(os.path.join(HERE, role)):
            dn[:] = [d for d in dn if d not in SKIP_DIRS]
            paths.append(dp)
    paths.append(os.path.normpath(os.path.join(HERE, "..", "coverage_tools")))
    e["PYTHONPATH"] = os.pathsep.join(paths + ([e["PYTHONPATH"]] if e.get("PYTHONPATH") else []))
    return e


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__); return 0
    cmd, rest = argv[0], argv[1:]
    t = tools()
    if cmd == "list":
        want = rest[0] if rest else None
        for role, desc in ROLES.items():
            if want and role != want: continue
            names = sorted(n for n, v in t.items() if any(r == role for r, _ in v))
            print(f"\n[{role}] {desc}")
            for n in names: print("   ", n)
        print("\n[engine] python saud.py engine --help   (SAUD Universal Recomp core)")
        return 0
    if cmd == "engine":
        return subprocess.call([sys.executable, "-m", "saud"] + rest, cwd=os.path.join(HERE, "pipeline", "engine"), env=env())
    if cmd == "test":
        bad = 0
        for dp, dn, fn in os.walk(HERE):
            dn[:] = [d for d in dn if d != "__pycache__"]
            for f in sorted(fn):
                if f.startswith("test_") and f.endswith(".py"):
                    r = subprocess.call([sys.executable, f], cwd=dp, env=env())
                    print(("ok  " if r == 0 else "FAIL"), os.path.relpath(os.path.join(dp, f), HERE)); bad += r != 0
        return 1 if bad else 0
    role = None
    if "/" in cmd: role, cmd = cmd.split("/", 1)
    cmd = os.path.splitext(cmd)[0]
    hits = [h for h in t.get(cmd, []) if role in (None, h[0])]
    if not hits:
        print(f"unknown tool '{cmd}'. Try: python saud.py list"); return 2
    if len(hits) > 1:
        print("ambiguous, use ROLE/TOOL:", ", ".join(f"{r}/{cmd}" for r, _ in hits)); return 2
    path = hits[0][1]
    return subprocess.call([sys.executable, path] + rest, cwd=os.path.dirname(path), env=env())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
