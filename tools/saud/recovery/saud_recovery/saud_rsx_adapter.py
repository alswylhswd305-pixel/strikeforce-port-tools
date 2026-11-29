#!/usr/bin/env python
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""saud_rsx_adapter.py -- convert one of OUR RenderDoc D3D12 captures (.rdc) into the JSONL trace of SAUD_RSX_Graphics_Recovery.

  python saud_rsx_adapter.py CAPTURE.rdc [--frame ID] [--out FILE.jsonl]

Only things that are in the capture are emitted:
  clear    ClearDepthStencilView (depth_only=true) / ClearRenderTargetView (depth_only=false)
  draw     DrawInstanced with the state that was effective at that draw: has_depth / has_color (a target is bound), depth_test,
           depth_write, blend, cull, depth_func (from the bound pipeline state), color_mask (none when no colour target is bound)
           and `pass` = shadow / main / post, an ASSUMED name derived from the bound targets (depth-only = shadow).
  flush    ExecuteCommandLists; mid_frame=true when more draws follow it in the same capture
  present  IDXGISwapChain::Present
  end      End of Capture (a RenderDoc capture is a complete frame by construction)
NOT emitted (unknown, so the comparator reports unknown rather than a false match): draw IDs (no semantic alignment with RPCS3 exists),
role, shader_semantic, depth_offset, and `drop` events (dropped draws never reach a capture; see the drop counters in play_logs/*_stdout.log).
"""
import argparse, json, os, re, sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, TOOLS)
import rdc_passes as rp

FUNC = {"LESS": "less", "LESS_EQUAL": "lequal", "GREATER": "greater", "GREATER_EQUAL": "gequal", "EQUAL": "equal", "NOT_EQUAL": "notequal", "ALWAYS": "always", "NEVER": "never"}


def other_events(xml):
    out = []
    for _, el in ET.iterparse(xml, events=("end",)):
        if el.tag != "chunk":
            continue
        nm = el.get("name"); idx = int(el.get("chunkIndex", 0))
        if nm == "ID3D12GraphicsCommandList::ClearDepthStencilView":
            out.append((idx, "clear", dict(depth_only=True)))
        elif nm == "ID3D12GraphicsCommandList::ClearRenderTargetView":
            out.append((idx, "clear", dict(depth_only=False)))
        elif nm == "ID3D12CommandQueue::ExecuteCommandLists":
            out.append((idx, "flush", {}))
        elif nm == "IDXGISwapChain::Present":
            out.append((idx, "present", {}))
        elif nm == "Internal::End of Capture":
            out.append((idx, "end", {}))
        el.clear()
    return out


def build(frame, an, passes_by_chunk, others):
    res, pso = an["res"], an["pso"]
    ev = []
    for d in an["draws"]:
        s = pso.get(d["pso"], {})
        has_color = bool(d["rt"])
        e = dict(frame=frame, event="draw", **{"pass": passes_by_chunk.get(d["chunk"], "post")},
                 has_depth=d["ds"] is not None, has_color=has_color,
                 depth_test=s.get("zen") in ("1", "true", True), depth_write=s.get("zw") == "ALL", blend=s.get("blend") == "true",
                 cull=(s.get("cull") not in (None, "NONE")),
                 color_mask=("none" if not has_color else ("all" if "ALL" in (s.get("wmask") or "") else (s.get("wmask") or "unknown"))))
        if s.get("zf") in FUNC:
            e["depth_func"] = FUNC[s["zf"]]
        ev.append((d["chunk"], e))
    for idx, kind, extra in others:
        ev.append((idx, dict(frame=frame, event=kind, **extra)))
    ev.sort(key=lambda x: x[0])
    out = [e for _, e in ev]
    last_draw = max((i for i, e in enumerate(out) if e["event"] == "draw"), default=-1)
    for i, e in enumerate(out):
        if e["event"] == "flush":
            e["mid_frame"] = i < last_draw
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture"); ap.add_argument("--frame"); ap.add_argument("--out")
    a = ap.parse_args()
    cache = os.path.join(TOOLS, "out", "rdc_cache")
    xml = rp.to_xml(a.capture, cache)
    an = rp.analyse(xml)
    passes = rp.build_passes(an)
    by_chunk = {}
    # map every draw to its pass name using the same grouping rule as rdc_passes (consecutive draws with the same targets)
    cur = None; name = None; k = 0
    groups = []
    for d in an["draws"]:
        key = (tuple(d["rt"]), d["ds"])
        if key != cur:
            cur = key; groups.append([])
        groups[-1].append(d["chunk"])
    for g, p in zip(groups, passes):
        nm = {"shadow/depth-only": "shadow", "main scene": "main"}.get(p["guess"], "post")
        for c in g:
            by_chunk[c] = nm
    m = re.search(r"frame(\d+)", os.path.basename(a.capture))
    frame = a.frame or ("village-f" + (m.group(1) if m else "x"))
    ev = build(frame, an, by_chunk, other_events(xml))
    counts = {}
    for e in ev:
        counts[e["event"]] = counts.get(e["event"], 0) + 1
    print("capture:", os.path.basename(a.capture), "| frame id:", frame, "| events:", counts)
    pc = {}
    for e in ev:
        if e["event"] == "draw":
            pc[e["pass"]] = pc.get(e["pass"], 0) + 1
    print("draws per assumed pass:", pc)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            for e in ev:
                f.write(json.dumps(e) + "\n")
        print("wrote", a.out)


if __name__ == "__main__":
    main()
