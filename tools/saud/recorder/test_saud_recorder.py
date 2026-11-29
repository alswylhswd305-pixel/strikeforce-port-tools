# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Offline test of saud_recorder.pyw without clicking: process detection, controller polling, and the full
save + analyse step on an existing session window. Writes into sfauto/recordings/_selftest_<ts>/ only."""
import importlib.util, os, sys, time, datetime, json
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("rec", os.path.join(HERE, "saud_recorder.pyw")); rec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rec)
print("game pids:", rec.game_pids())
st = rec.XSTATE(); pads = [p for p in range(4) if rec.XInputGetState(p, rec.ctypes.byref(st)) == 0]
print("controllers connected:", pads)
r = rec.Recorder(); r.root.withdraw()
sess = sys.argv[1]; w0, w1 = int(sys.argv[2]), int(sys.argv[3])
r.dir = os.path.join(rec.RECS, "_selftest_" + datetime.datetime.now().strftime("%H%M%S")); os.makedirs(r.dir)
r.inputs = [{"t_ms": 0.0, "pad": 0, "buttons": 0x1000, "lt": 0, "rt": 0, "lx": 0, "ly": 0, "rx": 0, "ry": 0}]
r.info = {"pid": 0, "start": "test", "stop": "test", "stop_reason": "selftest", "start_wall_ms": w0, "stop_wall_ms": w1,
          "session": sess, "input_events": 1}
r.state = "analysing"; t = time.time(); r.analyse(); r.root.update()
print("analyse took %.1f s; state now %s; files: %s" % (time.time() - t, r.state, sorted(os.listdir(r.dir))))
print(open(os.path.join(r.dir, "report.md"), encoding="utf-8").read()[:1500])
r.root.destroy()
