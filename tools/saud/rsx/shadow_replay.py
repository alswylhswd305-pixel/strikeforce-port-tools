# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Read native shadow geometry from a saved RenderDoc capture (qrenderdoc worker)."""
import hashlib
import json
import math
import os
import struct
from pathlib import Path

import renderdoc as rd

def draws(actions):
    for action in actions:
        if action.flags & rd.ActionFlags.Drawcall:
            yield action
        yield from draws(action.children)

def geometry(controller, action, state):
    buffers = state.GetVBuffers()
    if not buffers:
        return None
    vb = buffers[0]
    if (state.GetPrimitiveTopology() != rd.Topology.TriangleList or
            vb.byteStride != 256 or action.flags & rd.ActionFlags.Indexed or
            action.numInstances != 1 or action.numIndices % 3):
        return None
    size = action.numIndices * vb.byteStride
    offset = vb.byteOffset + action.vertexOffset * vb.byteStride
    data = controller.GetBufferData(vb.resourceId, offset, size)
    if len(data) != size:
        raise ValueError("Incomplete vertex read at event %d" % action.eventId)
    corners = struct.Struct("<fff").unpack_from
    tris = set()
    for i in range(0, size, 3 * vb.byteStride):
        pts = sorted(corners(data, i + k * vb.byteStride) for k in range(3))
        if any(not math.isfinite(value) for pt in pts for value in pt):
            return None
        if pts[0] != pts[1] and pts[1] != pts[2]:
            tris.add(struct.pack("<9f", *(v if v else 0.0 for pt in pts for v in pt)))
    if not tris:
        return None
    return hashlib.sha256(b"".join(sorted(tris))).hexdigest()

def depth_changed(controller, texture, eid):
    # The current capture format stores little-endian D24 followed by stencil.
    # Compare just the depth bits, on either side of this exact draw event.
    fmt = texture.format
    packed = fmt.type == rd.ResourceFormatType.D24S8
    plain = fmt.type == rd.ResourceFormatType.Regular and fmt.compByteWidth in (2, 4)
    if not (packed or plain) or (texture.msSamp, texture.arraysize, texture.mips) != (1, 1, 1):
        return None
    sub = rd.Subresource()
    controller.SetFrameEvent(eid - 1, False)
    before = controller.GetTextureData(texture.resourceId, sub)
    controller.SetFrameEvent(eid, False)
    after = controller.GetTextureData(texture.resourceId, sub)
    pixel_size = 4 if packed else fmt.compByteWidth
    if len(before) != texture.width * texture.height * pixel_size or len(after) != len(before):
        return None
    if before == after:
        return False
    return any(before[i::4] != after[i::4] for i in range(3)) if packed else True

def scan(controller):
    textures = {t.resourceId: t for t in controller.GetTextures()}
    selected = os.environ.get("SF_MESH_DEPTH", "")
    found = {}
    for a in draws(controller.GetRootActions()):
        # The port's captured village shadow target is depth-only, 1024 by 1024.
        # Filter action metadata before replaying the selected draws.
        ds = a.depthOut
        if ds not in textures or any(r != rd.ResourceId.Null() for r in a.outputs):
            continue
        tex = textures[ds]
        target = str(ds).split("::")[-1]
        if selected and target != selected:
            continue
        if not selected and (tex.width, tex.height) != (1024, 1024):
            continue
        changed = depth_changed(controller, tex, a.eventId)
        controller.SetFrameEvent(a.eventId, False)
        state = controller.GetPipelineState()
        if state.GetDepthTarget().resource != ds:
            raise ValueError("Replay depth target differs at event %d" % a.eventId)
        key = geometry(controller, a, state) or "unidentified"
        found.setdefault(target, {}).setdefault(key, []).append([a.eventId, changed])
    return found

def work(controller):
    global result
    try:
        result = {"targets": scan(controller)}
    except Exception as exc:
        result = {"error": repr(exc)}

cap = os.environ["SF_MESH_CAPTURE"]
result = {}
try:
    pyrenderdoc.LoadCapture(cap, rd.ReplayOptions(), cap, False, False)
    pyrenderdoc.Replay().BlockInvoke(work)
except Exception as exc:
    result = {"error": repr(exc)}
with Path(os.environ["SF_MESH_RESULT"]).open("x", encoding="utf-8") as stream:
    json.dump(result, stream)
os._exit(0)
