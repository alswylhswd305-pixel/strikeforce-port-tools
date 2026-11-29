# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""rdc_launch_attr1.py -- start the 1809attr1 exe under renderdoccmd (same Win32_Process Create method as
rdc_capture_burst.py, which produced .rdc files), WITHOUT automated input, so a person can play.
Prints the game pid.  Env SF_ATTR1_DEFAULT_X from argv[1] (default 1).  Does not stop anything.
Operator approval is required before running this."""
import os, subprocess, sys, time

T = r"<WORKDIR>"
SF = os.path.join(T, "sfauto")
EXE = os.path.join(SF, "exe_copies", "1809attr1", "MyGameRecomp.exe")
ELF = r"<EBOOT_ELF>"
RDCMD = r"C:\Program Files\RenderDoc\renderdoccmd.exe"
TS = time.strftime("%Y%m%d-%H%M%S")
TEMPLATE = os.path.join(SF, "captures", "attr1on_1809_" + TS)
LOGP = os.path.join(T, "play_logs", "attr1rdc2_" + TS)
x = sys.argv[1] if len(sys.argv) > 1 else "1"
env = {
    "SF_ATTR1_DEFAULT_X": x,
    "SF_ATRAC_ONMEM_OK": "1",
    "PS3_VFS_ROOT": os.path.join(T, r"vfs\dev_bdvd"),
    "PS3_HDD0_ROOT": os.path.join(SF, r"state_ringwatch\hdd0"),
    "PS3_HDD1_ROOT": os.path.join(SF, r"state_ringwatch\hdd1"),
    "PS3_GAMEDATA_ROOT": os.path.join(SF, r"state_ringwatch\gamedata"),
    "PS3_DEV_FLASH": r"<PS3_DEV_FLASH>",
    "PS3_TITLE": "[RDC-1809attr1] ps3recomp",
    "PS3_HLE_TOP": "0", "SPU_INTERP_UNLIFTED": "1", "SPU_INTERP_MISS": "1", "OSK_AUTO_TEXT": "Saud",
    "SF_PADMAP": os.path.join(T, "Strikeforce_buttons.ini"),
    "PAD_FILE": os.path.join(SF, "ringwatch_work", "pad.txt"),
    "SF_HLE_LRLOG": "1", "SF_HLE_LRLOG_DUMP": "5", "PS3_FSLOG": "1", "SF_SPURSFIX": "1", "SF_GATEFIX": "1",
    "SF_HIDPI": "1", "D3D12_DROP_STATS_EVERY": "300", "RSX_CENSUS": "60,2", "FPS_CAP": "0", "SF_SHLOG": "1",
    "SF_LWCOND": "1", "SF_ATRAC_LOG": "0",
}
sets = "".join("set %s=%s&& " % (k, v) for k, v in env.items())
cl = ('cmd.exe /c %s"%s" capture --working-dir "%s" --capture-file "%s" --opt-hook-children --wait-for-exit '
      '"%s" "%s" 1>"%s_stdout.log" 2>"%s_stderr.log"'
      % (sets, RDCMD, os.path.join(T, "play_cwd"), TEMPLATE, EXE, ELF, LOGP, LOGP))
ps = ("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
      "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments "
      "@{CommandLine='%s'; CurrentDirectory='%s'; ProcessStartupInformation=$si}; \"$($r.ReturnValue),$($r.ProcessId)\""
      % (cl.replace("'", "''"), T))
out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                     capture_output=True, text=True).stdout.strip()
print("create:", out, "template:", TEMPLATE, "log:", LOGP + "_stderr.log")
