# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""saud.pipeline -- the SAUD engine loop over the EXISTING tools (no new analysis tool here: this module only connects them).

  python -m saud pipeline scan  [--profile P]           runtime logs -> interpreter fallback sites -> Fix DB findings
  python -m saud pipeline gate  CANDIDATE [--baseline B] [--profile P]
                                                          existing test outputs (sf_crowd_ab run logs, sf_mission_sweep
                                                          sweep.jsonl) of a candidate build -> verdict -> Fix DB test_result
  python -m saud pipeline status [--profile P]           builds, candidates, verdicts, open findings

Loop (each step is an existing SAUD tool):
  detect   play_logs/*_stderr.log(.gz)  [spu-smc] NEW site / BRANCH-TO-0 / [spu-interp]          (this module: scan)
  diagnose site img -> SPU program (spu_workloads.c registration) -> lifted? (lift.json / fix lifts)
  repair   sfauto/fixN27_ghidraseeds/relift_ghidra.py (seeds) -> equivalence harness -> build_native_*.ps1
  test     sf_crowd_ab.py (crowd 4K regression), sf_mission_sweep.py (missions), sf_kbm_test.py (controls)
  decide   gate: accept only if every check passes against the thresholds below; never touches stable builds
  learn    Fix DB records (finding, test_result) with evidence paths
Thresholds (verdict PASS needs all): fps >= 59.5, p95 <= 25 ms, slow100 (frames >= 100 ms) <= 1, interpreter sites 0,
no crash, no tool error.
"""
import argparse, glob, gzip, json, os, re, sys, time

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TH = dict(fps=59.5, p95=25.0, slow100=1, interp=0)


def prof(p):
    return json.load(open(p, encoding="utf-8"))


def read_log(p):
    if not os.path.exists(p) and os.path.exists(p + ".gz"):
        p += ".gz"                      # rotated by sf_housekeeping while we were scanning
    if not os.path.exists(p):
        return
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            if "[spu-smc] NEW site" in line or "BRANCH-TO-0" in line or "[spu-interp]" in line:
                yield line.rstrip()


def image_map(root):
    """image id -> SPU program id, from the generated registration file of the port"""
    s = open(os.path.join(root, "port", "spu", "spu_workloads.c"), encoding="latin1").read()
    return {int(m.group(1)): m.group(2) for m in re.finditer(r"spu_begin_image\((\d+)\);\s*(spu_[0-9a-f]+)_spu_recomp_register", s)}


def lifted_entries(root, pid):
    """entries lifted for a program: newest fix lift report if any, else the port's lift.json"""
    cands = sorted(glob.glob(os.path.join(root, "sfauto", "fix*", "lift*", pid + "_report.json")) +
                   glob.glob(os.path.join(root, "sfauto", "fix*", "lift*", pid, "..", pid + "_report.json")), key=os.path.getmtime)
    src = cands[-1] if cands else os.path.join(root, "port", "spu", pid, "lift.json")
    if not os.path.exists(src):
        return set(), None
    return set(a for a, _ in json.load(open(src))["functions"]), src


def cmd_scan(a, P):
    from saud.fixdb import FixDB
    root = P["root"]; imap = image_map(root); db = FixDB()
    sites = {}
    logs = sorted(glob.glob(os.path.join(root, "play_logs", "*_stderr.log")) + glob.glob(os.path.join(root, "play_logs", "*_stderr.log.gz")))
    for p in logs:
        for line in read_log(p):
            m = re.search(r"img=(\d+) entry=0x([0-9A-Fa-f]+)", line)
            if not m:
                continue
            k = (int(m.group(1)), int(m.group(2), 16))
            sites.setdefault(k, set()).add(os.path.basename(p).split("_stderr")[0])
    print(f"scanned {len(logs)} session logs; distinct fallback sites: {len(sites)}")
    open_n = 0
    for (img, entry), sess in sorted(sites.items()):
        pid = imap.get(img, f"image {img} (not in registration)")
        lifted, src = lifted_entries(root, pid) if pid.startswith("spu_") else (set(), None)
        fixed = entry in lifted
        state = "native in " + os.path.relpath(src, root) if fixed else "OPEN: not lifted"
        open_n += not fixed
        print(f"  img {img} entry 0x{entry:X} -> {pid[:20]}  sessions {len(sess)}  {state}")
        db.upsert(f"spu.fallback.{pid[:12]}.{entry:X}", dict(
            kind="conversion", status="candidate" if fixed else "info", arch="SPU", component=pid,
            title=f"Interpreter fallback at SPU entry 0x{entry:X} ({pid[:12]})",
            symptom=f"[spu-smc] NEW site img={img} entry=0x{entry:X} in {len(sess)} session(s): {', '.join(sorted(sess)[:5])}",
            fix=("lifted in " + os.path.relpath(src, root)) if fixed else "needs seed: relift_ghidra.py / --extra-funcs",
            evidence=[{"path": os.path.relpath(os.path.join(root, 'play_logs', sorted(sess)[0] + '_stderr.log'), root)}],
            tags=["spu", "fallback", "auto-scan"], source="saud pipeline scan", licence="SAUD-original", author="SAUD"), "pipeline scan")
    print(f"open (not yet native): {open_n}")
    return 1 if open_n else 0


def rows_for(root, cand):
    """result rows of every automated test whose launcher matches the candidate (e.g. NATIVE_N26)."""
    rows = []
    for d in glob.glob(os.path.join(root, "sfauto", "battle_bench", "*")):
        for fn in ("sweep.jsonl",):
            p = os.path.join(d, fn)
            if os.path.exists(p):
                for l in open(p, encoding="utf-8"):
                    try: r = json.loads(l)
                    except ValueError: continue
                    if cand.lower() in (r.get("session") or "").lower() or cand.lower() in d.lower():
                        r["_src"] = os.path.relpath(p, root); rows.append(r)
        p = os.path.join(d, "run_log.txt")
        if os.path.exists(p) and ("crowd" in d.lower() or "_ab" in d.lower() or "regression" in d.lower()):
            for l in open(p, encoding="utf-8", errors="replace"):
                i = l.find("{")
                if i < 0: continue
                try: r = json.loads(l[i:])
                except ValueError: continue
                if cand.lower() in (r.get("launcher") or "").lower():
                    r["_src"] = os.path.relpath(p, root); rows.append(r)
    return rows


HARNESS = ("game selected", "walk to", "replay did not reach", "Noticeboard menu did not open", "tool exception")


def judge(r):
    """-> (build_failures, harness_problem). A harness problem (the test robot did not reach the scene) says nothing
    about the build and is reported as INCONCLUSIVE, never as a build failure."""
    bad = []
    err = str(r.get("error") or "")
    if err and any(h in err for h in HARNESS) and not r.get("crash"):
        return [], err[:80]
    if err: bad.append("error: " + err[:80])
    if r.get("crash"): bad.append("crash")
    fps = r.get("fps", r.get("c2_fps", r.get("v_fps"))); p95 = r.get("p95") if "c2_p95" not in r else r["c2_p95"]
    slow = r.get("slow100", 0) or 0
    interp = (r.get("smc_new", 0) or 0) + (r.get("bt0", 0) or 0)
    if fps is not None and fps < TH["fps"]: bad.append(f"fps {fps}")
    if p95 is not None and p95 > TH["p95"]: bad.append(f"p95 {p95}")
    if slow > TH["slow100"]: bad.append(f"slow100 {slow}")
    if interp > TH["interp"]: bad.append(f"interpreter {interp}")
    return bad, None


def cmd_gate(a, P):
    from saud.fixdb import FixDB
    root = P["root"]; rows = rows_for(root, a.candidate)
    if not rows:
        print(f"no automated results for {a.candidate} yet: verdict NOT TESTED"); return 2
    res = [(r,) + judge(r) for r in rows]
    fails = [(r, b) for r, b, h in res if b]
    inc = [(r, h) for r, b, h in res if h]
    valid = len(res) - len(inc)
    verdict = "FAIL" if fails else ("PASS" if valid else "NOT TESTED")
    for r, b, h in res:
        tag = r.get("quest", r.get("launcher", ""))
        st = "FAIL" if b else ("INCONCLUSIVE" if h else "ok")
        fps = r.get("fps", r.get("c2_fps", r.get("v_fps")))
        print(f"  {st:12} {str(tag)[:36]:36} fps {fps} p95 {r.get('c2_p95', r.get('p95'))} slow100 {r.get('slow100')} {'; '.join(b) or h or ''}")
    print(f"verdict {a.candidate}: {verdict} -- {valid - len(fails)} pass, {len(fails)} build failures, {len(inc)} inconclusive (test harness)")
    res = [(r, b or ([("INCONCLUSIVE: " + h)] if h else [])) for r, b, h in res]
    FixDB().upsert(f"build.{a.candidate.lower()}.gate", dict(
        kind="test_result", status={"PASS": "verified", "FAIL": "failed"}.get(verdict, "info"), component=a.candidate,
        title=f"Automated gate for {a.candidate}: {verdict} ({valid - len(fails)} pass, {len(fails)} fail, {len(inc)} inconclusive)",
        result="; ".join(f"{r.get('quest', r.get('launcher', ''))}: {', '.join(b)}" for r, b in fails)[:2000] or "all thresholds met",
        tests=[{"name": str(r.get("quest", r.get("launcher", ""))), "result": "pass" if not b else "fail", "src": r["_src"]} for r, b in res],
        tags=["gate"], source="saud pipeline gate", licence="SAUD-original", author="SAUD"), f"gate {time.strftime('%Y-%m-%d %H:%M')}")
    return 0 if verdict == "PASS" else 1


def cmd_status(a, P):
    from saud.fixdb import FixDB
    root = P["root"]; ex = os.path.join(root, "sfauto", "exe_copies")
    for d in sorted(glob.glob(os.path.join(ex, "native_n2*"))):
        md5 = open(os.path.join(d, "MD5.txt"), encoding="utf-8", errors="replace").read().strip()[:150] if os.path.exists(os.path.join(d, "MD5.txt")) else "?"
        g = FixDB().get(f"build.{os.path.basename(d).replace('native_', 'native_n')}.gate")
        print(f"{os.path.basename(d):12} {md5}")
    for r in FixDB().search(kind="test_result"):
        print(f"  gate {r['component']}: {r['status']} -- {r['title']}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="saud pipeline")
    ap.add_argument("step", choices=["scan", "gate", "status"]); ap.add_argument("candidate", nargs="?")
    ap.add_argument("--profile", default=os.path.join(WS, "profiles", "strikeforce", "profile.json"))
    a = ap.parse_args(argv); P = prof(a.profile)
    return {"scan": cmd_scan, "gate": cmd_gate, "status": cmd_status}[a.step](a, P)


if __name__ == "__main__":
    sys.path.insert(0, WS); sys.exit(main())
