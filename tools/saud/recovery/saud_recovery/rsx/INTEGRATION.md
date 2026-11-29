# Integration for Strikeforce (Windows native / PS3 reference)

Goal: fidelity to PS3, not enhancements. This package is a read-only diagnostic prototype, not an RSX translator or a patch. Preserve the stable EXE and use a separate worktree/build. Reuse sfauto, gfx_bisect, rsx_census, RenderDoc exports and PAD_SCRIPT before adding instrumentation. Do not publish game captures or dumps. No network is used by the script.

## 1. Reproduce and classify
- Capture the same scripted input, scene, camera, frame milestone and resolution on RPCS3 and native. Repeat to establish normal variability. Avoid comparing a photo of the TV against a GPU export as if it were pixel-identical. Use the actual presented capture when possible and separately observe the physical display.
- Capture the native GPU color target after the scene, and the final presented frame. Use `triage reference.png gpu.png display.png --roi X Y W H` excluding HUD. A nonblack GPU image and black display suggests present/composite/swapchain/display capture; a black GPU image suggests looking upstream. Neither is proof.
- If physical TV differs from window capture, check windowed vs borderless/fullscreen, output color space/HDR, swapchain format and monitor output independently. Never force a debug knob in the release.

## 2. Trace schema (JSONL, one event per line)
Adapter is intentionally not supplied: the local backend/export format is not available here. Convert your existing logs or add instrumentation on a test branch; never label inferred events as observations. `frame` is a shared semantic milestone ID (not a raw frame counter), `event` is clear/draw/flush/present/drop/end. Use `end` only when a complete capture of that frame is confirmed. `pass` and `draw` are semantic identifiers aligned between reference and port; do not use unrelated host pointers or draw indices when passes differ. All draw IDs must be unique within a pass/frame. If you cannot align reliably, leave IDs missing and the comparator returns unknown. Record actual effective state at draw, not only requested state.

Example: `{"frame":"village-1","event":"draw","pass":"shadow","draw":"character-0","role":"depth_required","has_depth":true,"depth_offset":0,"has_color":false,"depth_test":true,"depth_write":true,"blend":false,"cull":true,"color_mask":"none","depth_func":"less","shader_semantic":"shadow_depth"}`

Use `depth_offset` as integer bytes, not a string; zero is valid. `role=depth_required` only if the pass really requires depth. Boolean fields must be real JSON booleans. `depth_only` on clear and `mid_frame` on flush indicate measured operation types. For dropped draws include `reason`, e.g. `upload_empty`. `color_mask`, `depth_func`, `shader_semantic` must be normalized between backends; omit when unknown. No addresses are compared as identity. Unknown state fields remain unknown.

## 3. Commands
```
python rsx_recovery.py --out native_report.json inspect native.jsonl
python rsx_recovery.py --out compare_report.json compare reference.jsonl native.jsonl
python rsx_recovery.py image reference.png native.png --roi 0 0 1280 600
python rsx_recovery.py triage reference.png gpu.png display.png
```
Use new report names; existing files never overwritten. Exit code 0 means analysis completed, not a graphics pass; 2 means input/dependency error. The report gives suspected signatures and observed differences, not automatic fixes. For large logs normalize relevant frames first; the trace reader stores events in memory.

## 4. Known prior regression signatures (project playbook)
Check if these previously repaired issues recur; do not assume the current build has them:
- Depth-only clear or mid-frame flush causing early Present: `PRESENT_AFTER_*_SUSPECT`, `DRAW_AFTER_PRESENT`. Verify frame boundaries and GPU pixel history. Preserve the frame across buffer flushes.
- Dropped draw records / upload buffer overflow: `DRAW_DROP`; inspect `D3D12_DROP_STATS_EVERY=60 VP_SUBMIT=3`, `upload_empty`, present-gate and offscreen composition.
- Depth offset zero misinterpreted as no depth: `ZERO_DEPTH_SENTINEL_SUSPECT`. Compare explicit has-depth state and resource lifetime; don't force depth off as a repair.
- Missing shadow pass or changed state: compare semantic draws; trace target, depth write, shader constants, sampling, barriers and compositing. Missing data is UNKNOWN, not PASS.
Source: https://github.com/alswylhswd305-pixel/strikeforce-port-tools/blob/main/docs/ps3_recomp_playbook.md

## 5. Acceptance
For each candidate fix, show reference/native captures before and after (same scene), trace evidence, and a repeatable regression test. Verify shadows, lighting, stage 3 physical display, HUD, village and mission transitions, and audio/input via existing test harness. Preserve stable build and original PS3 visuals. One patch at a time. Do not mark fixed from a log signature alone. Keep captures local. No game assets or executable included.
