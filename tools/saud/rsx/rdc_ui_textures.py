#!/usr/bin/env python
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""rdc_ui_textures.py -- SAUD UI Asset Intelligence, capture side: every texture the pixel shaders of a RenderDoc capture
sample, saved once as PNG, with the draws that use it (event id, index count, render target, position in the frame).
UI/HUD draws are the late, small draws into the back-buffer-sized target; the report lists them so the glyph atlas a
button prompt comes from, and the draw that renders it, are identified from the real frame (not guessed).

  python sfauto/tools/rdc_ui_textures.py CAPTURE.rdc [--out DIR] [--timeout 600]
Output: DIR/<capture>_tex/{tex_<id>.png, textures.json, log.txt}
Process rule (as rdc_export.py): starts ONE qrenderdoc.exe and only stops that PID on timeout.
"""
import argparse, os, subprocess, sys, time
QRD = r"C:\Program Files\RenderDoc\qrenderdoc.exe"
HERE = os.path.dirname(os.path.abspath(__file__))

TEMPLATE = r'''
import os, json, traceback
import renderdoc as rd
CAP = %(cap)r
OUT = %(out)r
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "log.txt"), "w")
def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n"); LOG.flush()
def flatten(actions, acc):
    for a in actions:
        if a.flags & rd.ActionFlags.Drawcall:
            acc.append(a)
        flatten(a.children, acc)
def ps_textures(ps):
    ids = []
    try:   # RenderDoc >= 1.32: descriptor API
        for d in ps.GetReadOnlyResources(rd.ShaderStage.Pixel):
            r = d.descriptor.resource
            if r != rd.ResourceId.Null(): ids.append(r)
    except Exception:
        for arr in ps.GetReadOnlyResources(rd.ShaderStage.Pixel):
            for b in arr.resources:
                if b.resourceId != rd.ResourceId.Null(): ids.append(b.resourceId)
    return ids
def work(c):
    try:
        tex = {t.resourceId: t for t in c.GetTextures()}
        draws = []; flatten(c.GetRootActions(), draws)
        use = {}
        for i, a in enumerate(draws):
            c.SetFrameEvent(a.eventId, False)
            ps = c.GetPipelineState()
            outs = [o.resource for o in ps.GetOutputTargets() if o.resource != rd.ResourceId.Null()]
            for r in ps_textures(ps):
                if r in tex and r not in outs:
                    use.setdefault(r, []).append(dict(eid=a.eventId, idx=i, n=len(draws), indices=a.numIndices,
                                                      target=str(outs[0]) if outs else "", tw=tex[outs[0]].width if outs and outs[0] in tex else 0))
        rows = []
        for r, us in use.items():
            t = tex[r]
            if t.width > 2048 or t.height > 2048: continue
            name = str(r).replace("ResourceId::", "")
            p = os.path.join(OUT, "tex_%%s.png" %% name)
            ts = rd.TextureSave(); ts.resourceId = r; ts.destType = rd.FileType.PNG; ts.mip = 0
            ts.slice.sliceIndex = 0; ts.alpha = rd.AlphaMapping.Preserve
            try: c.SaveTexture(ts, p)
            except Exception as e: log("save fail", name, e); continue
            rows.append(dict(id=name, w=t.width, h=t.height, fmt=str(t.format.Name()), draws=len(us),
                             first_frac=round(us[0]["idx"] / max(1, us[0]["n"]), 3), last_frac=round(us[-1]["idx"] / max(1, us[-1]["n"]), 3),
                             uses=us[:12]))
        json.dump(rows, open(os.path.join(OUT, "textures.json"), "w"), indent=1)
        log("draws", len(draws), "textures", len(rows)); log("DONE")
    except Exception:
        log("EXCEPTION", traceback.format_exc())
try:
    pyrenderdoc.LoadCapture(CAP, rd.ReplayOptions(), CAP, False, False)
    pyrenderdoc.Replay().BlockInvoke(lambda c: None)
    pyrenderdoc.Replay().BlockInvoke(work)
except Exception:
    log("EXCEPTION top", traceback.format_exc())
LOG.close()
os._exit(0)
'''


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("cap"); ap.add_argument("--out", default=os.path.join(HERE, "out", "ui_textures"))
    ap.add_argument("--timeout", type=float, default=600); a = ap.parse_args()
    cap = os.path.abspath(a.cap); out = os.path.join(os.path.abspath(a.out), os.path.splitext(os.path.basename(cap))[0] + "_tex")
    os.makedirs(out, exist_ok=True); script = os.path.join(out, "_script.py")
    open(script, "w").write(TEMPLATE % dict(cap=cap, out=out))
    p = subprocess.Popen([QRD, "--python", script]); t0 = time.time()
    while p.poll() is None and time.time() - t0 < a.timeout: time.sleep(2)
    if p.poll() is None:
        print("timeout: stopping my own qrenderdoc pid %d" % p.pid); p.kill()
    print(open(os.path.join(out, "log.txt")).read()[-1500:] if os.path.exists(os.path.join(out, "log.txt")) else "no log")
    print("out", out)


if __name__ == "__main__":
    main()
