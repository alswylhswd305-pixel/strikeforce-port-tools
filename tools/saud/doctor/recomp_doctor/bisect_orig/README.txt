SAUD Auto Bisect v0.1 — Python 3 + Git
Run TRY_DEMO.bat for synthetic tests.
Claude integration: create a trusted external Python test script that builds the candidate in its current working directory and checks one reproducible regression. Exit 0 = good, 1 = confirmed regression, 125 = inconclusive/build failure. Never return 1 for unrelated build failures. Keep game assets outside the temporary worktree and never commit them. Use isolated build outputs and saves. The script must not modify the original repository or external game data.
Example:
python auto_bisect.py --repo "C:\port" --good GOOD_COMMIT --bad BAD_COMMIT --test "C:\tests\check_voice.py"
Uses a disposable detached Git worktree; cleans candidate files between tests. Original checkout is not switched. Report: bisect_report.json. Only first-parent history is searched. Assumes a deterministic, monotonic regression. Candidate is not proof; reproduce on its parent and itself, inspect diff. No automatic patching. Does not diagnose bugs that existed from the first build. Review trusted test scripts before executing; subprocesses are not sandboxed.
