# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""sf_hle_audit.py -- SAUD HLE import audit: every system function the EBOOT imports, its handler status, whether
REACHABLE native code can call it (static), and how often the game called it (runtime handler table).

  python sf_hle_audit.py [--out tools/out/HLE_IMPORT_AUDIT_20261129.md]

Static status: sfauto/coverage_tools/syscall_coverage.py classifier (registration + handler body heuristic).
Runtime: play_cwd/stubhit_table.tsv (written by the runtime: NID, handler name with tag, kind, call count...) -- a
handler registered in a game-specific .inc (e.g. [sfm], [sf1804]) shows up here even when the static scan misses it.
Reachability: callers of the import stub (out/EBOOT.imports.json "stub") in the sf_explorer call graph, intersected with
the functions reachable from the 6,044 OPD descriptors + entry.
Final class: OK (implemented) | RUNTIME-HANDLED (static scan missed a tagged handler) | UNREACHABLE (stub/missing, no
reachable caller) | REACHABLE-NOT-CALLED (stub/missing, reachable, never called in logged sessions -> needs review) |
USED-NOT-IMPLEMENTED (called, no real handler -> must fix).
"""
import argparse, collections, json, os, re, sqlite3, struct, sys
from pathlib import Path
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "sfauto", "coverage_tools"))
import sf_explorer as E
import syscall_coverage as SC

def reachable(db, e):
    lifted = set(a for (a,) in db.execute("select addr from funcs"))
    roots = set()
    for sva, so, sfs in e.segs:
        for i in range(0, sfs - 8, 4):
            c, t = struct.unpack_from(">II", e.b, so + i)
            if t == e.toc and c in lifted: roots.add(c)
    calls = collections.defaultdict(set)
    for a, c in db.execute("select caller,callee from calls"): calls[a].add(c)
    reach, st = set(), list(roots)
    while st:
        x = st.pop()
        if x in reach: continue
        reach.add(x); st.extend(calls[x] - reach)
    return reach

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default=os.path.join(HERE, "out", "HLE_IMPORT_AUDIT_20261129.md")); a = ap.parse_args()
    root = Path(ROOT); imports = SC.load_imports(root / "out" / "EBOOT.imports.json"); wanted = {r["nid_int"] for r in imports}
    regs, file_text = SC.scan_registrations(root, wanted); di = SC.index_definitions(root); names = SC.load_name_hints(root, file_text, regs)
    raw = json.load(open(root / "out" / "EBOOT.imports.json"))
    stub_of = {int(r["nid"], 16): int(r["stub"], 16) for r in raw}
    rt = {}
    tsv = root / "play_cwd" / "stubhit_table.tsv"
    if tsv.exists():
        for l in open(tsv, encoding="latin1"):
            p = l.rstrip("\n").split("\t")
            if len(p) > 3 and p[0].startswith("0x"):
                try: rt[int(p[0], 16)] = (p[1], p[2], int(p[3]))
                except ValueError: pass
    db = sqlite3.connect(os.path.join(ROOT, "sfauto", "explorer", "index.db")); e = E.Elf(E.ELF); reach = reachable(db, e)
    rows = []; cnt = collections.Counter()
    for imp in imports:
        nid = imp["nid_int"]; win = SC.winning_reg(regs.get(nid, [])); name = re.sub(r"\[.*?\]", "", names.get(nid) or (win.get("name") if win else "") or "").strip()
        if not win: st = "missing"
        else:
            fn = (win.get("fn") or name or "").split("::")[-1]; body = None
            for k in (fn, name):
                if k and di.get(k.split("::")[-1]): body = di[k.split("::")[-1]][0][1]; break
            st = SC.classify_body(body)[0] if body else "uncertain"
        stub = stub_of.get(nid); callers = [c for (c,) in db.execute("select distinct caller from calls where callee=?", (stub,))] if stub else []
        rcall = [c for c in callers if c in reach]
        r_name, r_kind, r_calls = rt.get(nid, ("", "", 0))
        if st in ("implemented", "partial"): cls = "OK"
        elif r_kind == "handler" and r_calls: cls = "RUNTIME-HANDLED"
        elif r_calls: cls = "USED-NOT-IMPLEMENTED"
        elif not rcall: cls = "UNREACHABLE"
        else: cls = "REACHABLE-NOT-CALLED"
        cnt[cls] += 1
        rows.append((cls, imp["module"], name or imp["nid"], imp["nid"], st, r_name, r_calls, len(callers), len(rcall)))
    order = {"USED-NOT-IMPLEMENTED": 0, "REACHABLE-NOT-CALLED": 1, "RUNTIME-HANDLED": 2, "UNREACHABLE": 3, "OK": 4}
    rows.sort(key=lambda r: (order[r[0]], r[1], r[2]))
    md = ["# HLE import audit — BLUS30471 EBOOT, 2026-11-29", "", f"{len(rows)} imports: " + ", ".join(f"{k} {v}" for k, v in cnt.most_common()), "",
          "| class | module | function | NID | static status | runtime handler | calls (last run) | stub callers | reachable callers |", "|---|---|---|---|---|---|---|---|---|"]
    md += [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} | {r[6]} | {r[7]} | {r[8]} |" for r in rows]
    open(a.out, "w", encoding="utf-8").write("\n".join(md) + "\n"); print("\n".join(md[:3])); print("report", a.out)
    for r in rows:
        if r[0] in ("USED-NOT-IMPLEMENTED", "REACHABLE-NOT-CALLED"): print(" ", r)

if __name__ == "__main__":
    main()
