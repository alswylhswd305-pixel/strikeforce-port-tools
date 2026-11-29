# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""validate_bisect.py -- end-to-end check of SAUD Auto Bisect on a THROWAWAY git repository (temp dir, never the project).
Builds 14 commits; the regression is introduced at commit #9 (0-based 8).  Checks:
  1. the tool names exactly that commit,
  2. the original checkout/HEAD/status are unchanged and no worktree is left behind,
  3. an inconclusive test (exit 125) stops without guessing and reports status=inconclusive,
  4. a timeout is treated as inconclusive.
Run: python validate_bisect.py        (exit 0 = all checks passed)"""
import json, os, pathlib, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
TOOL = HERE / "bisect_orig" / "auto_bisect.py"


def git(repo, *a):
    return subprocess.check_output(["git", "-C", str(repo), *a], text=True).strip()


def make_repo(tmp):
    repo = pathlib.Path(tmp) / "repo"; repo.mkdir()
    git(repo, "init", "-q"); git(repo, "config", "user.email", "t@t"); git(repo, "config", "user.name", "t")
    shas = []
    for i in range(14):
        (repo / "state.txt").write_text("BAD" if i >= 8 else "GOOD", encoding="utf-8")
        (repo / "n.txt").write_text(str(i), encoding="utf-8")
        git(repo, "add", "-A"); git(repo, "commit", "-q", "-m", "c%d" % i); shas.append(git(repo, "rev-parse", "HEAD"))
    return repo, shas


def run_tool(repo, good, bad, test, report, timeout=60):
    return subprocess.run([sys.executable, str(TOOL), "--repo", str(repo), "--good", good, "--bad", bad, "--test", str(test),
                           "--timeout", str(timeout), "--report", str(report)], capture_output=True, text=True)


def main():
    ok = True
    def check(name, cond, extra=""):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name + (" " + extra if extra and not cond else ""))
        ok &= bool(cond)
    with tempfile.TemporaryDirectory(prefix="bisect_validate_") as tmp:
        repo, shas = make_repo(tmp)
        good_test = pathlib.Path(tmp) / "check.py"
        good_test.write_text("import sys,pathlib; sys.exit(1 if pathlib.Path('state.txt').read_text()=='BAD' else 0)", encoding="utf-8")
        head0, status0 = git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain")
        rep = pathlib.Path(tmp) / "report.json"
        r = run_tool(repo, shas[0], shas[-1], good_test, rep)
        data = json.loads(rep.read_text())
        check("names the first bad commit (#8)", data.get("candidate") == shas[8], r.stdout + r.stderr)
        check("status is candidate_only", data.get("status") == "candidate_only")
        check("search is logarithmic (<= 6 tests for 14 commits)", len(data.get("tests", [])) <= 6, str(len(data.get("tests", []))))
        check("original HEAD unchanged", git(repo, "rev-parse", "HEAD") == head0)
        check("original status unchanged", git(repo, "status", "--porcelain") == status0)
        check("no worktree left behind", "candidate" not in git(repo, "worktree", "list"))
        inc = pathlib.Path(tmp) / "inc.py"
        inc.write_text("import sys,pathlib; n=int(pathlib.Path('n.txt').read_text()); sys.exit(125 if n==6 else (1 if n>=8 else 0))", encoding="utf-8")
        rep2 = pathlib.Path(tmp) / "report2.json"
        r2 = run_tool(repo, shas[0], shas[-1], inc, rep2)
        d2 = json.loads(rep2.read_text())
        check("inconclusive midpoint stops without guessing", d2.get("status") == "inconclusive" and "candidate" not in d2, r2.stdout + r2.stderr)
        check("exit code 2 on inconclusive", r2.returncode == 2)
        slow = pathlib.Path(tmp) / "slow.py"
        slow.write_text("import time; time.sleep(30)", encoding="utf-8")
        rep3 = pathlib.Path(tmp) / "report3.json"
        r3 = run_tool(repo, shas[0], shas[-1], slow, rep3, timeout=2)
        d3 = json.loads(rep3.read_text())
        check("timeout is inconclusive (125)", d3.get("status") == "inconclusive")
        r4 = run_tool(repo, shas[-1], shas[0], good_test, pathlib.Path(tmp) / "r4.json")
        check("good after bad is rejected", r4.returncode != 0)
    print("ALL PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
