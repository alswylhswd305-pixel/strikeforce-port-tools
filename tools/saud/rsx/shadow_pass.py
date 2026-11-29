# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""List every submitted shadow mesh and which draws changed depth in a saved native frame."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from rdc_export import QRD

def capture_report(cap, depth):
    with cap.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    out = HERE / "out/shadow_meshes"
    out.mkdir(parents=True, exist_ok=True)
    prefix = f"{cap.stem}_{digest[:16]}_{depth or 'auto'}_v2_"
    for path in sorted(out.glob(prefix + "*.json"), reverse=True):
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if "targets" in cached:
            return cached["targets"], path
    path = out / f"{prefix}{time.time_ns()}.json"
    env = dict(os.environ, SF_MESH_CAPTURE=str(cap), SF_MESH_RESULT=str(path), SF_MESH_DEPTH=depth)
    subprocess.run([QRD, "--python", str(HERE / "shadow_replay.py")], cwd=ROOT,
                   env=env, timeout=240, check=True)
    result = json.loads(path.read_text(encoding="utf-8"))
    if "targets" not in result:
        raise ValueError(result.get("error", "RenderDoc returned no geometry report"))
    return result["targets"], path

def log_only(log, frame):
    summary = f"SHADOW_TRACE_FRAME v1 frame={frame} ".encode()
    detail = f"SHADOW_TRACE v1 frame={frame} ".encode()
    row = None
    has_draws = False
    with log.open("rb") as stream:
        for line in stream:
            if line.startswith(detail):
                has_draws = True
            elif line.startswith(summary):
                row = line.decode(errors="replace").strip()
    if row is None and not has_draws:
        raise ValueError(f"Frame {frame} was not recorded in {log.name}")
    if row:
        print(row, flush=True)
    print("Mesh identity UNKNOWN in this text format.", flush=True)
    if not has_draws:
        print("No per-draw lines for this frame. The caster list is unknown.")
        return
    if row is None or "cap_hit=1" in row:
        print("Partial trace. Program and draw counts below are lower bounds.", flush=True)
    print("Program groups from the recorded texture units:", flush=True)
    subprocess.run([sys.executable, "-I", "-B", str(HERE / "saud_recovery/casters_vs_receivers.py"),
                    str(log), str(frame)], check=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frame", type=int)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--capture", type=Path, help="select a capture if several sessions use the same frame number")
    source.add_argument("--log", type=Path, help="inspect a native SHADOW_TRACE text log without replay")
    parser.add_argument("--depth-id", type=int, help="inspect a particular depth-only RenderDoc resource")
    args = parser.parse_args()
    if args.log:
        return log_only(args.log, args.frame)
    if args.capture:
        caps = [args.capture.resolve()]
        if not caps[0].stem.endswith(f"_frame{args.frame}"):
            raise ValueError("The named capture does not match the requested frame")
    else:
        caps = list((ROOT / "sfauto/captures").glob(f"*_frame{args.frame}.rdc"))
    if len(caps) != 1:
        raise ValueError(f"Found {len(caps)} saved captures for frame {args.frame}. Supply --capture or --log.")
    depth = "" if args.depth_id is None else str(args.depth_id)
    targets, path = capture_report(caps[0], depth)
    labels = json.loads((HERE / "shadow_mesh_labels.json").read_text(encoding="utf-8"))
    print(f"{caps[0].name} | offline report {path}")
    if not targets:
        print("No matching depth-only draws found. Check the capture or select a depth resource with --depth-id.")
    for target, meshes in targets.items():
        statuses = [changed for events in meshes.values() for _, changed in events]
        print(f"Depth target {target}, {len(statuses)} submitted draws, {statuses.count(True)} changed depth, "
              f"{statuses.count(False)} left depth identical, {statuses.count(None)} unknown.")
        print("Events: + changed depth, = identical depth, ? unknown. IDs group identical triangle sets across instances.")
        for key, events in sorted(meshes.items(), key=lambda item: (item[0] not in labels, item[0])):
            label = labels[key]["label"] if key in labels else ("unknown layout or empty input" if key == "unidentified" else "unnamed geometry")
            markers = {True: "+", False: "=", None: "?"}
            annotated = ",".join(f"{eid}{markers[changed]}" for eid, changed in events)
            print(f"{key[:16]}  {label}  draws {len(events)}  events {annotated}")
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
