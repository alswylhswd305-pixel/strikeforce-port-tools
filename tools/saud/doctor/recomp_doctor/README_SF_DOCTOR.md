# recomp_doctor -- SAUD Recomp Doctor + SAUD Auto Bisect, integrated with the Strikeforce port

Test copy only. Everything here **reads logs**; nothing starts the game unless you pass `--run` to `sf_regress.py`.
The stable builds (`exe_copies/1806`, `exe_copies/1806voice`) are never written by these tools.

## What was inspected
| source | what it is | verdict |
|---|---|---|
| `Desktop\SAUD_Recomp_Doctor` (6 files, 5.6 KB) | `doctor.py`: lock wait-for-graph cycles (`locks`), checkpoint diff (`compare`), timed command runner (`run`) | read in full; no network, no writes outside its cwd. Copied unchanged to `orig/` (SHA-256 `EA114263...BD05`). |
| `Downloads\SAUD_Auto_Bisect.zip` (4 files, 4.3 KB) | `auto_bisect.py`: git first-parent bisect in a disposable worktree | read in full; extracted into an empty folder `bisect_orig/`; no path traversal. |

## What is here
| file | purpose |
|---|---|
| `orig/`, `bisect_orig/` | the two tools exactly as received |
| `sf_doctor.py` | adapters + scanner: `index`, `scan`, `events`, `locks`, `compare`, `bisect` (uses `orig/doctor.py` and `bisect_orig/auto_bisect.py`) |
| `sf_regress.py` | repeatable PASS/FAIL checks: verdict, task pool, village reached, voice fix, lock cycles (offline by default; `--run` launches the harness) |
| `test_doctor_extra.py`, `test_sf_doctor.py`, `validate_bisect.py` | validation (30 unit tests + 10 end-to-end checks) |
| `zip_peek.py` | list/extract a zip safely (refuses path traversal, flags executables) |

Run from the test copy root:
```
python -I sfauto/tools/recomp_doctor/sf_doctor.py scan                 (verdict for every play_log; cached, ~1 s after the first pass)
python -I sfauto/tools/recomp_doctor/sf_regress.py                     (offline check of the 3 newest logs)
python -I sfauto/tools/sf_pipeline.py doctor regress                   (same, via the pipeline)
python -I sfauto/tools/recomp_doctor/sf_regress.py --run               (ONLINE: boot -> village with PLAY_Strikeforce_1806voice.bat, ~7 min, then the same checks)
```

## How the tools were validated before use (2026-11-28)
* Doctor: its own 4 tests pass; my 16 extra tests (3-thread cycles, chains, resolved waits, self-wait, non-owner release, malformed input, timeout, cwd-only logging) pass.
  Known limitation, tested and documented: `suspected_cycles` lists every cycle ever seen, so `sf_doctor.py locks` only reports cycles that are **still pending at the end**.
* Bisect: its own 4 tests pass; `validate_bisect.py` builds a throwaway 14-commit repo and checks it names the exact commit, leaves HEAD/status untouched,
  leaves no worktree, stops on an inconclusive midpoint (exit 2) and on a timeout, and rejects good-after-bad.
* Adapter bug found by validation and fixed: a synthetic "owner acquires" event cleared the owner's pending wait and hid a plain 2-thread deadlock.
* Scanner, against ground truth already established by earlier sessions: the documented SPURS freeze (`stubs1792pad_20261127-214756`) is the **only** FREEZE-SUSPECT among 80 logs;
  44 later runs are HEALTHY; the 1793 stage-3 "freeze" (a menu, not a hang per its notes) is not flagged. `[mfc] REJECTED ... size=0` appears in every run (8 lines): baseline noise, never a verdict by itself.
* Negative controls: the regression FAILs on the 1792 freeze log and on the silent-voice session (15 clips got `ALLDATA_IS_ONMEMORY`), and PASSes the fixed-voice session.
* Log bisect: on the monotonic predicate `has_frame_counter` it returns exactly the linear-search answer (`blackdiag1794_20261127-225838`). On non-monotonic predicates it refuses or warns.

## Known limits
* 35 older logs have no frame counter in stderr or stdout -> verdict UNKNOWN (never guessed). 6 logs over 150 MB are not scanned (`--max-mb`).
* Lock analysis is only as good as `[LWM-BLOCK]/[LWM-GOT]`, which the runtime caps at ~40 pairs per run, and there are no release lines: results are *suspected*, not proof.
* The native-vs-RPCS3 file comparison only means something when the native run is as long as the RPCS3 run (movies 007/013 are late-game).
* Git bisect itself does not apply to this project (the test copy is not a repository; `ps3recomp/` has 3 commits and 90 uncommitted edits). Use the **log bisect** over chronological runs instead.
