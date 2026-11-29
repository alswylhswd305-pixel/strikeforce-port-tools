# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Map stopped SAUD recordings to observed cache IDs. Run from any directory.
  python -I -B sfauto/tools/sf_recording_coverage.py [YYYYMMDD-HHMMSS ...] [--out new.md]
Project-reviewed ordered fingerprints and recording-specific stage evidence live in sf_stage_fingerprints.json.
"""
import argparse
import datetime as dt
import json
import re
import sys
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RECORDINGS = ROOT / "sfauto/recordings"
DAY = 86_400_000
CLOCK = re.compile(rb"^\[sf-ft\] (\d\d):(\d\d):(\d\d)\.(\d{3})\b")
ASSET = re.compile(rb"^\[fs\] open '/dev_hdd1/cache/BLUS30471/(\d+)' -> fd \d+\b")
STAMP = re.compile(r"\d{8}-\d{6}")
sys.path.insert(0, str(HERE))
from sf_stall_report import load_frames

def absolute_wall(wall, previous):
    """Lift a wire-clock time to the session's timeline across local midnight."""
    value = previous // DAY * DAY + wall
    if value < previous - DAY // 2:
        value += DAY
    return value

def asset_batches(path, start_wall):
    previous = None
    batch = []
    with path.open("rb") as stream:
        for line in stream:
            mark = CLOCK.match(line)
            if mark:
                h, m, s, ms = map(int, mark.groups())
                wall = absolute_wall(((h*60+m)*60+s)*1000+ms, previous if previous is not None else start_wall)
                if previous is not None and wall < previous:
                    raise ValueError("nonmonotonic stderr clock")
                if batch:
                    yield previous, wall, batch
                    batch = []
                previous = wall
            elif line.startswith(b"[fs] open"):
                match = ASSET.match(line)
                if match:
                    batch.append(match[1].decode("ascii"))
    if batch:
        yield previous, None, batch

def evidence_window(info, session_time):
    def boundary(key):
        date = dt.datetime.fromisoformat(info[key]).date()
        return (date - session_time.date()).days * DAY + int(info[key+"_wall_ms"])
    start, stop = boundary("start"), boundary("stop")
    if stop <= start:
        raise ValueError("invalid recording window")
    return start, stop

def render_window(name, session, info, batches, frames, rules):
    start, stop = evidence_window(info, session)
    inside_frames = [n for wall,n in frames if start <= wall < stop]
    tail = deque(maxlen=max((len(r["assets"]) for r in rules), default=0))
    timeline, opened, areas, stages = [], [], [], []
    uncertain = []
    for lo, hi, ids in batches:
        matches = []
        internal = lo is not None and hi is not None and start <= lo and hi < stop
        if not internal and (hi is None or hi >= start) and (lo is None or lo < stop):
            uncertain.extend(ids)
        for asset in ids:
            tail.append(asset)
            if internal:
                for rule in rules:
                    if list(tail)[-len(rule["assets"]):] != rule["assets"]:
                        continue
                    label = rule["area"]
                    scoped = rule.get("observations", {}).get(name, {})
                    if scoped.get("stage"):
                        stages.append(scoped["stage"] + " (" + scoped["source"] + ")")
                    if label not in matches:
                        matches.append(label)
                    if label not in areas:
                        areas.append(label)
        if internal:
            opened.extend(ids)
            timeline.append((lo, hi, ids, matches))
    lines = ["", "## " + name, "",
             f"- Game log prefix: {info['session']}. Replay inputs: {info.get('input_events', 'unknown')}.",
             f"- Recording window: {info['start']} to {info['stop']} (stop excluded).",
             f"- Recorded frames: {len(inside_frames)}. Crowd frames (at least 4,000 draws): {sum(n >= 4000 for n in inside_frames)}.",
             f"- Successful cache opens fully bracketed inside the recording: {len(opened)} ({len(set(opened))} distinct IDs).",
             "- Named quest/stage confirmed in this recording: " + (", ".join(dict.fromkeys(stages)) or "UNKNOWN."),
             "- Associated location fingerprints: " + (", ".join(areas) or "none recognized") + "."]
    if uncertain:
        lines.append("- Boundary or unbracketed opens excluded from that count: " + ", ".join(uncertain) + ".")
    lines += ["", "| Seconds from recording start (bounds) | Opened cache IDs in log order | Matching fingerprint |",
              "|---|---|---|"]
    for lo, hi, ids, matches in timeline:
        lines.append(f"| {(lo-start)/1000:.3f} to {(hi-start)/1000:.3f} | {', '.join(ids)} | {', '.join(matches) or '—'} |")
    if not timeline:
        lines.append("| — | No fully bracketed successful opens | UNKNOWN |")
    return lines

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recordings", nargs="*", help="completed recorder folder names")
    parser.add_argument("--out", type=Path, help="new Markdown file (default: stdout)")
    args = parser.parse_args()
    rules = json.loads((HERE/"sf_stage_fingerprints.json").read_text(encoding="utf-8"))
    names = args.recordings or sorted(p.name for p in RECORDINGS.iterdir() if STAMP.fullmatch(p.name))
    sections = ["# Real-play recording coverage", "",
                "Counts cover stopped recorder windows. Each listed open has a successful file descriptor and a timestamped log line on each side inside the same window. Locations use ordered asset IDs across the session; a matched suffix can include an earlier open. Cache IDs can be shared or prefetched. A named stage requires recording-specific evidence.",
                "", "## Fingerprint references", ""]
    for rule in rules:
        sections.append("- " + ", ".join(rule["assets"]) + " — " + rule["area"] + ". Source: " + rule["source"] + ".")
    sessions = {}
    for name in dict.fromkeys(names):
        if not STAMP.fullmatch(name):
            parser.error("expected a recorder timestamp, e.g. 20261129-023453")
        directory = RECORDINGS/name
        try:
            info = json.loads((directory/"session.json").read_text(encoding="utf-8-sig"))
            if not info.get("stop") or not (directory/"report.md").is_file():
                raise ValueError("stopped recorder report is unavailable")
            prefix = info["session"]
            match = re.fullmatch(r"[A-Za-z0-9_-]+_(\d{8}-\d{6})", prefix or "")
            if not match:
                raise ValueError("no valid game session in recorder metadata")
            start = dt.datetime.strptime(match[1], "%Y%m%d-%H%M%S")
            if prefix not in sessions:
                clock = ((start.hour*60+start.minute)*60+start.second)*1000
                batches = list(asset_batches(ROOT/"play_logs"/(prefix+"_stderr.log"), clock))
                frames = []
                for row in load_frames(prefix):
                    wall = absolute_wall(int(row["wall_ms"]), clock)
                    if frames and wall < clock:
                        raise ValueError("nonmonotonic CSV clock")
                    frames.append((wall, int(row["draws"])))
                    clock = wall
                sessions[prefix] = batches, frames
            sections.extend(render_window(name, start, info, *sessions[prefix], rules))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            sections.extend(["", "## "+name, "", f"UNKNOWN — {exc}"])
    report = "\n".join(sections) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            f.write(report)
    else:
        sys.stdout.buffer.write(report.encode("utf-8"))

if __name__ == "__main__":
    main()
