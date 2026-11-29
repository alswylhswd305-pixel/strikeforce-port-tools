SAUD Recomp Doctor - prototype 0.1
Requires Python 3.8+; no external dependencies.
Windows: extract ZIP and double-click TRY_DEMO.bat.
The demo uses synthetic data, NOT Strikeforce data.
Commands:
  py -3 doctor.py locks native.jsonl
  py -3 doctor.py compare reference.jsonl native.jsonl
  py -3 doctor.py run --timeout 120 -- C:\path\game.exe
Run captures stdout/stderr and exit status; timeout terminates the direct process, not necessarily its children. Timeout is not proof of a hang. Logs are overwritten each run.
Integration: instrument your native runtime and reference emulator to emit JSONL at equivalent checkpoints. Each checkpoint requires event=checkpoint, name and state (normalized comparable values, not raw pointers). Lock events require event=acquire/release/wait/cancel, thread and lock. Emit ordered events; assumes exclusive nonrecursive locks. Cycles are suspected deadlocks, not proof. No automatic instrumentation, patches, game files, or Windows debugger integration. Keep traces local. The tools do not modify the game or repository.
