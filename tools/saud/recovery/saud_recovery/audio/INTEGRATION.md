# Integration handoff for Claude / Grok

Goal: original PS3 sound fidelity in native Windows Strikeforce; RPCS3 is a reference only, never a final runtime dependency. This toolkit is a standalone diagnostic prototype, not a drop-in engine patch. Reuse existing voicefreeze, atrac-validator, sfauto and sf_doctor/sf_regress instrumentation rather than duplicating it. Read the current local engine and logs; the public repo is not the complete native engine.

## 1. Evidence first
- Preserve stable EXE, configuration and saves. Work on a separate test branch/copy. Start with old logs. Run the supplied 10 synthetic tests before integration.
- Select one reproducible missing spoken line, same language, save, input sequence and scene. Capture the same voice instance in RPCS3 and native. Do not compare unmatched durations. Use voice-only taps before the mixer when possible. A final mixed recording cannot isolate voice.
- Add low-volume structured trace points at voice request, asset open/read, decoded PCM, submission, mix, and device output. Only emit events for evidence observed; if a reference tap is unavailable, leave it missing. Never synthesize success.

## 2. Normalized trace format (JSONL)
Each line: {"clip":"scene01/voice_bank_7/line_3#1","stage":"decode","status":"ok","frames":1024}
Stages: request, open, decode, submit, mix, output. Status: ok, error, silent. `frames` optional, nonnegative PCM frames only (not bytes); omit for non-PCM events. Use same semantic clip instance ID across runs (not pointer or local timestamp). Optional extra fields can carry return code, timestamp, queue ID, channels, sample rate, byte count, task ID, and path hash. Keep local-only logs. The comparator aggregates stage statuses; it does not verify temporal order or repeated-event correspondence. Split retries into distinct instances when possible. Mark silent only where a known audible reference signal is expected; zero samples can be legitimate silence. Trace gaps are not proof of failed execution.

## 3. Root-cause decision tree
- Request/open missing: verify voice trigger, selected language, file/bank index, read offset, return value.
- Decode differs: inspect streaming buffer updates and the seven ATRAC streaming NIDs described in docs/ps3_recomp_playbook.md (GetStreamDataInfo, AddStreamData, second-buffer handling, remain-frame). Verify decoded frame counts, format, and error codes. Existing tools/atrac-validator can check asset headers; do not mistake successful header check for successful decode.
- Submit differs: validate signed PCM endian, actual channel layout, sample rate, queue state, notification delivery, task lifetime. Use raw-to-wav only with evidence-backed settings; compare the result to reference before any engine change.
- Mix differs: check voice routing, actual gain and notify queue registration. The playbook documents a past SetNotifyEventQueue(0) remap, AUDIO_RATE=1 AUDIO_PEAK=1 diagnostics, and 6ch decoder acceptance. Verify current behavior first; do not blindly reapply old patches or assume these are the current cause. Mixer peak can be nonzero due to music while voices remain absent.
- Output differs: inspect actual host format, channel mapping, underflows, mute/volume and output device. Do not apply noise reduction, upscaling, normalization, generated voices or arbitrary resampling as a substitute for original audio.
- If tasks never exit or audio workers block, correlate with SPURS lifecycle trace and actual task ID/generation. A suspected cycle is not proof. Do not inflate the pool, force counters, fake success returns or remove waits without evidence.

## 4. Acceptance gates
- Establish a known-good and known-bad voice capture and run the tool on both. Parse JSON rather than treating process exit code as equality. Require the expected stage events; absence is UNKNOWN. Include test for music playing while voice is absent.
- Match PCM at equivalent decoded pre-mixer tap when possible; exact comparison requires alignment, format, and channel order. A different legitimate decoder can produce small numerical differences; report and justify tolerance separately, never hide differences. For output audio, verify timing, audible voice, channel layout and lack of clipping/dropouts with reference and human listening. No full-game claim from one clip.
- Apply one evidence-backed engine fix at a time. Rebuild isolated, run sf_regress and voice test, then validate multiple dialogues, battle voices, cutscenes, music/SFX, repeated stage transitions, save/load and clean exit. Keep stable binaries unchanged until explicit approval.
- Report: confirmed defect, exact source location, patch, before/after capture and test, outstanding risks, number of launches, and unknown results. Do not commit game binaries, assets, firmware, keys or captures. Follow existing project licenses.

## Prompt
Inspect this folder and INTEGRATION.md. Integrate the read-only diagnostics into the existing pipeline, find the first evidenced divergence of the missing original character voice, and implement the smallest verified native-engine fix on an isolated copy. Reuse logs first and automate one matched capture when needed. Preserve the original PS3 sound, do not synthesize voices, and do not mark issues closed without actual validation. Return the root cause and before/after evidence.
