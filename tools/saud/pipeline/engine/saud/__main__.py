# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""saud -- SAUD Universal Recomp command line.

  python -m saud fixdb stats | search [TEXT] [--kind K] [--status S] [--arch A] | show KEY | history KEY
                       rollback KEY | export FILE [--all] | import FILE | match PROFILE.json | verify-evidence [--root DIR]
  python -m saud find-spu  --images DIR [--ghidra] [--out DIR]       (saud.function_finder)
  python -m saud formal    [--ops a,sf,...] [--report FILE]          (saud.formal)
  python -m saud tools                                               (external toolchain detection, saud.toolchain)
Options: --db PATH (default db/saud_fixdb.sqlite)
"""
import argparse, json, os, sys


def cmd_fixdb(a):
    from saud.fixdb import FixDB
    db = FixDB(a.db) if a.db else FixDB()
    s = a.sub
    if s == "stats":
        print(json.dumps(db.stats(), indent=1))
    elif s == "search":
        for r in db.search(a.arg or "", kind=a.kind, status=a.status, arch=a.arch):
            print(f"{r['key']:44} v{r['version']:<2} {r['kind']:17} {r['status']:9} {r['title'][:90]}")
    elif s == "show":
        print(json.dumps(db.get(a.arg), indent=1, ensure_ascii=False))
    elif s == "history":
        for r in db.history(a.arg):
            print(f"v{r['version']} {'*' if r['active'] else ' '} {r['created']} {r['status']:9} {r['note'] or ''}")
    elif s == "rollback":
        print("new version", db.rollback(a.arg))
    elif s == "export":
        print(db.export(a.arg, a.all), "records ->", a.arg)
    elif s == "import":
        print(db.import_(a.arg), "records added or changed")
    elif s == "match":
        prof = json.load(open(a.arg, encoding="utf-8"))
        for r, sat, miss in db.match(prof):
            print(f"{'CANDIDATE' if not miss else 'blocked  '} {r['key']:44} ok={sat} missing={miss}")
        print("(offers only: nothing is applied; a fix is reused only after its own tests pass on the new game)")
    elif s == "verify-evidence":
        root = a.root or os.getcwd(); bad = 0
        for r in db.search():
            for e in r.get("evidence") or []:
                if not os.path.exists(os.path.join(root, e["path"])):
                    bad += 1
                    print(f"MISSING {r['key']}: {e['path']}")
        print("evidence paths missing:", bad)
        return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(prog="saud")
    ap.add_argument("--db", default="")
    sp = ap.add_subparsers(dest="cmd", required=True)
    f = sp.add_parser("fixdb")
    f.add_argument("sub", choices=["stats", "search", "show", "history", "rollback", "export", "import", "match", "verify-evidence"])
    f.add_argument("arg", nargs="?")
    f.add_argument("--kind"); f.add_argument("--status"); f.add_argument("--arch"); f.add_argument("--all", action="store_true")
    f.add_argument("--root")
    sp.add_parser("find-spu", add_help=False)
    sp.add_parser("formal", add_help=False)
    sp.add_parser("tools")
    sp.add_parser("pipeline", add_help=False)
    a, a.rest = ap.parse_known_args()      # sub-tools parse their own options
    if a.cmd == "pipeline":
        from saud import pipeline
        return pipeline.main(a.rest)
    if a.cmd == "fixdb":
        return cmd_fixdb(a) or 0
    if a.cmd == "find-spu":
        from saud import function_finder
        return function_finder.main(a.rest)
    if a.cmd == "formal":
        from saud import formal
        return formal.main(a.rest)
    if a.cmd == "tools":
        from saud import toolchain
        return toolchain.main()


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.exit(main())
