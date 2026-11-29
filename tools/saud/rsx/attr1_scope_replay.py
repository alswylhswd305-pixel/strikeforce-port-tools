# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""qrenderdoc worker: for every 256-byte-stride draw in a capture, report the vertex shader, whether the shader reads
ATTR1 (input-signature used mask) and whether ATTR1 is constant across the draw's vertices (= the port filled it from the
disabled-attribute constant).  Read-only.  Env: SF_A1_CAPTURE, SF_A1_RESULT."""
import json
import os
import struct

import renderdoc as rd

WANT = set(int(x) for x in os.environ.get("SF_A1_EVENTS", "").split(",") if x)
WANTED = {}
cap_path = os.environ["SF_A1_CAPTURE"]
out_path = os.environ["SF_A1_RESULT"]

def draws(actions):
    for a in actions:
        if a.flags & rd.ActionFlags.Drawcall:
            yield a
        yield from draws(a.children)

def main(controller):
    sf = controller.GetStructuredFile()
    rows = {}
    for a in draws(controller.GetRootActions()):
        controller.SetFrameEvent(a.eventId, False)
        st = controller.GetPipelineState()
        vbs = st.GetVBuffers()
        if not vbs or vbs[0].byteStride != 256:
            continue
        vs = st.GetShader(rd.ShaderStage.Vertex)
        refl = st.GetShaderReflection(rd.ShaderStage.Vertex)
        if refl is None:
            continue
        used = 0
        for s in refl.inputSignature:
            if s.semanticName.upper() == "ATTR" and s.semanticIndex == 1:
                used = int(s.channelUsedMask)
        n = a.numIndices if a.numIndices else a.numVertices
        indexed = bool(a.flags & rd.ActionFlags.Indexed)
        # constant-ness of ATTR1 over (up to) the first 128 vertex slots of the buffer range
        vb = vbs[0]
        cnt = min(128, n)
        if indexed:
            # the port writes a non-indexed expanded buffer for most draws; indexed draws are left out of the constant test
            const = None
            first = None
        else:
            data = controller.GetBufferData(vb.resourceId, vb.byteOffset + a.vertexOffset * 256, cnt * 256)
            vals = [struct.unpack_from("<4f", data, i * 256 + 16) for i in range(len(data) // 256)]
            const = all(v == vals[0] for v in vals) if vals else None
            first = [round(x, 4) for x in vals[0]] if vals else None
        key = str(vs)
        r = rows.setdefault(key, dict(vs=key, draws=0, reads_attr1_mask=used, const_attr1=0, varying_attr1=0,
                                      unknown=0, first_values={}, events=[]))
        r["draws"] += 1
        if const is True:
            r["const_attr1"] += 1
            r["first_values"][str(first)] = r["first_values"].get(str(first), 0) + 1
        elif const is False:
            r["varying_attr1"] += 1
        else:
            r["unknown"] += 1
        if len(r["events"]) < 6:
            r["events"].append(a.eventId)
        if a.eventId in WANT:
            WANTED[a.eventId] = dict(vs=key, draws_n=n, indexed=indexed, const=const, first=first, reads=used)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(dict(capture=cap_path, shaders=list(rows.values()), wanted=WANTED), f, indent=1)

result = {}

def work(controller):
    global result
    try:
        main(controller)
    except Exception as exc:
        result = {"error": repr(exc)}

try:
    pyrenderdoc.LoadCapture(cap_path, rd.ReplayOptions(), cap_path, False, False)
    pyrenderdoc.Replay().BlockInvoke(work)
except Exception as exc:
    result = {"error": repr(exc)}
if result:
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f)
os._exit(0)
