# saud_recovery -- SAUD Original Audio Recovery + SAUD RSX Graphics Recovery, integrated (test copy only)

Inputs came from `sfauto\incoming\` (left untouched; copies live in `audio/` and `rsx/`). Neither tool uses the network; both run on the
standard library (+ Pillow for images, already installed). No game was launched for this work; every result below comes from existing logs and captures.

| file | purpose |
|---|---|
| `audio/`, `rsx/` | the two tools exactly as received (SHA-256 audio `F5ADB3DF...53AE5D`, rsx `EAFFF09E...4AB954`) |
| `saud_audio_adapter.py` | our `play_logs/*_stderr.log` -> audio trace JSONL (clip id `voice/end<samples>#k`; stages request/open/decode only; the rest is never invented) |
| `run_audio_compare.py` | runs the audio tool's `trace`, parses its JSON and summarises only clips observed in both traces |
| `saud_rsx_adapter.py` | our RenderDoc `.rdc` -> RSX trace JSONL (clear/draw/flush/present/end with the state effective at each draw; no draw IDs, no `drop`) |
| `casters_vs_receivers.py` | which vertex programs draw into the shadow map and which only sample it (from the game's SHADOW_TRACE lines) |
| `test_saud_audio_adapter.py`, `test_saud_rsx_adapter.py` | 11 + 8 tests; with the tools' own 10 + 14 the suite is 43 tests |
| `explore_voice.py` | throwaway log explorer used while designing the adapter |

```
python -I sfauto/tools/saud_recovery/saud_audio_adapter.py play_logs/<log>_stderr.log --out sfauto/tools/out/saud/x.jsonl
python -I sfauto/tools/saud_recovery/run_audio_compare.py good.jsonl bad.jsonl
python -I sfauto/tools/saud_recovery/saud_rsx_adapter.py sfauto/captures/<capture>.rdc --out sfauto/tools/out/saud/rsx_x.jsonl
python -I sfauto/tools/saud_recovery/rsx/rsx_recovery.py --out NEW_REPORT.json inspect sfauto/tools/out/saud/rsx_x.jsonl     (report path must not exist)
```

Rules kept: absence of an event is `not_observed` (unknown), never success; `submit`, `mix` and `output` are never emitted because our logs do not observe them;
the two image/draw comparisons that need an RPCS3 counterpart are reported UNKNOWN because none exists in the project.
