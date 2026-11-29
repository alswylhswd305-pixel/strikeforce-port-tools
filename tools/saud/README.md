# SAUD toolkit — one tool, one entry point

Diagnostic, testing and workflow tools written by Saud Hamad Alsuwailih while porting *Dynasty Warriors: Strikeforce*
(PS3, BLUS30471) to a native Windows build with [ps3recomp](https://github.com/sp00nznet/ps3recomp) (static recompilation, D3D12).
Most tools are read-only: they read logs, captures and (Developer Mode) the memory of a game process **you** started.

**No game code, assets, saves, firmware, captures, lifted PPU/SPU code or memory-address tables are included.**
You supply your own legally dumped game and your own logs. See `NOTICE.md`.

## Licence
Free for individuals under **AGPL-3.0-or-later**; companies that do not want the AGPL obligations need the paid
**commercial licence** — see the repository's `LICENSE`, `COMMERCIAL-LICENSE.md`, `NOTICE.md`.
Exception: `patches/ps3recomp/` modifies ps3recomp and keeps ps3recomp's **MIT** licence.

## One entry point
```
python tools/saud/saud.py list              # every tool, grouped by role
python tools/saud/saud.py sf_doctor --help  # run any tool by name
python tools/saud/saud.py perf/sf_sampler   # ROLE/TOOL if a name is ambiguous
python tools/saud/saud.py engine fixdb stats  # SAUD Universal Recomp core (python -m saud)
python tools/saud/saud.py test              # pure-python self-tests
```
`saud.py` is a thin dispatcher: it puts every role folder on `PYTHONPATH` and runs the tool unchanged.

## Roles

| Folder | Role | Main tools |
|---|---|---|
| `doctor/recomp_doctor/` | Log doctor + regression checks + **auto-bisect** (`bisect_orig/`) | `sf_doctor`, `sf_regress`, `auto_bisect`, `validate_bisect`, `zip_peek` |
| `recovery/saud_recovery/` | Audio + RSX recovery: reference-vs-native trace comparison | `audio_recovery`, `rsx_recovery`, `saud_audio_adapter`, `saud_rsx_adapter`, `run_audio_compare`, `casters_vs_receivers`, `explore_voice` |
| `audio/` | Audio / voice checks | `sf_audio_check`, `voice_check`, `sf_voice_probe` |
| `rsx/` | RenderDoc capture & pass export, shadow pass, frame/image diff | `rdc_capture_burst`, `rdc_export`, `rdc_passes`, `rdc_ui_textures`, `rdc_launch_*`, `attr1_scope_replay`, `shadow_pass`, `shadow_replay`, `scene_diff`, `imgdiff` |
| `perf/` | Profiling & performance | `sf_sampler` (Mouse Tail Catcher sampler), `sf_mtc_report`, `sf_stall_report`, `sf_crowd_profile`, `sf_frame_budget`, `sf_battle_bench`, `sf_housekeeping`, `frame_monitor/`, `frametime/analyze_ft` |
| `shader/` | Shader compile benchmark, vertex-shader flow | `sf_shader_bench`, `sf_vs_flow`, `sf_vs_linearize` |
| `coverage/` | Native-code coverage & HLE audits | `sf_native_coverage`, `sf_coverage`, `sf_recording_coverage`, `sf_hle_audit`, `audit_handlers` |
| `analysis/` | Static analysis of your own ELF, Ghidra SPU cross-check | `sf_explorer`, `callers`, `lr_diff`, `sf_ghidra_spu`, `ghidra_scripts/*.java` |
| `recorder/` | Gameplay recorder + replay (PAD_FILE) | `saud_recorder.pyw`, `saud_replay`, `sf_sync_replay`, `SAUD_RECORDER.bat.example` |
| `devmode/` | Developer Mode (read-only guest memory) | `sf_devmem`, `sf_devmap_analyze`, `sf_posfind`, `sf_watch_report` |
| `pipeline/` | Session/pipeline drivers + **SAUD Universal Recomp** engine | `sf_pipeline`, `sf_session`, `engine/saud/` (`fixdb`, `formal`, `pipeline`), `engine/profiles/profile.example.json` |
| `patches/ps3recomp/` | 12 local ps3recomp patches (MIT) vs v0.20.0 | see its README |

## Requirements and limits
* Python 3.10+. Some tools need Pillow/numpy, RenderDoc's Python module (`renderdoc`), Ghidra, or Windows.
* Path placeholders: `<WORKDIR>` (your port work folder), `<EBOOT_ELF>` (your own decrypted EBOOT.elf), `<PS3_DEV_FLASH>`
  (your own firmware dev_flash). Replace them before use. Many tools still assume the author's layout `<WORKDIR>/sfauto/...`.
* Several tools need engine-side hooks that live in the private port (PAD_FILE input hook, `[sf-watch]`/`[sf-fps]` log tags,
  frame-time CSVs). `shadow_pass` expects your own `shadow_mesh_labels.json`; `sf_recording_coverage` expects your own
  `sf_stage_fingerprints.json` (both are game-derived and not shipped).
* `engine/saud/__main__.py` references `function_finder` and `toolchain` modules that are not published yet; `fixdb`,
  `formal` and `pipeline` are. `formal`/`pipeline` default to `profiles/strikeforce/profile.json`; pass
  `--profile engine/profiles/profile.example.json` (filled in) instead.
* Not published (game data or depends on it): mission/quest/progress/save tools that embed Strikeforce memory
  addresses or save offsets (`sf_quests`, `sf_mission_sweep`, `sf_missionsel`, `sf_devwalk`, `sf_progress`, `sf_savegen`,
  `sf_village_npcs`, and the tools built on them).
