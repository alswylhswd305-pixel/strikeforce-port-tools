# Local patches to ps3recomp (MIT)

Unified diffs against **ps3recomp v0.20.0** (sp00nznet/ps3recomp, MIT licence, Copyright (c) Ned Heller / sp00nznet).
These patches modify ps3recomp files, so — as stated in the repository `NOTICE` — they keep ps3recomp's own **MIT** licence,
not the AGPL/commercial dual licence of the rest of `tools/saud/`. The context lines are ps3recomp's own code.

Apply from a clean v0.20.0 checkout: `git apply tools/saud/patches/ps3recomp/<file>.patch` (all 12 were checked with
`patch -p1 --dry-run` against the v0.20.0 tag). The `cellAtrac.c/.h` patches are already published in `patches/audio-fixes/`.

| Patch | Area |
|---|---|
| libs_spurs_spurs_pm.c.patch | SPURS policy module |
| libs_video_rsx_fp_decompiler.c/.h.patch, libs_video_rsx_vp_decompiler.c.patch | RSX shader decompilers |
| libs_video_cellGcmSys.c.patch, libs_video_rsx_commands.c/.h.patch | GCM / RSX command processing |
| libs_input_cellPad.c.patch | pad input (PAD_FILE replay hook) |
| runtime_ppu_ppu_sysprx.cpp.patch | PPU sysprx HLE |
| runtime_spu_spu_interp.c.patch, runtime_spu_spu_lifted_job.h.patch | SPU interpreter / lifted jobs |
| runtime_syscalls_sys_event.c.patch | sys_event syscalls |

Behaviour is not verified for other games. No game code, addresses tables or RPCS3 code are included.
