#!/usr/bin/env python
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""saud_audio_adapter.py -- turn OUR native voice logs into the JSONL trace format of SAUD_Original_Audio_Recovery.

  python saud_audio_adapter.py LOG [--out FILE.jsonl]            write one trace
  python saud_audio_adapter.py LOG --summary                     only print what was observed

Rules (INTEGRATION.md): emit an event ONLY for evidence that is in the log; a stage with no evidence is simply absent
(the comparator then reports it as not_observed = UNKNOWN, never as success).

Clip identity (same semantic ID in every run, not a pointer or timestamp):  voice/end<N>#k
  N = the decoded length in samples that the game passes to cellAtracSetData (the `end=` of the SetData line), k = how many
  times that clip was seen earlier in the same log + 1.  Only ch=1 clips on the voice decoder handle are voice lines; the
  6-channel BGM streams are ignored.  When Voice.bin reads are logged (SF_FSTRACE=1) the byte offset is added as `offset`.

Stages (what each one means in OUR logs):
  request  the clip was handed to the ATRAC decoder: `[sf-atrac] fn=SetData` / `[cellAtrac] SetData` (ch=1)
  open     the clip's bytes were read from Voice.bin (needs the [sf-fstrace] cellFsRead line; offset+size must match SetData total)
  decode   status error  : cellAtracGetStreamDataInfo returned a non-zero rc for the clip's handle before any decode
                           (this is how the pre-fix build lost every voice: rc=0x80610341, decoder deleted undecoded)
           status ok     : the [sf-vzero] summary of that clip shows decode calls > 0, no failed call, not all calls all-zero (frames = PCM frames)
           status silent : every decode call returned an all-zero block
  submit / mix / output   NOT observable from these logs -> never emitted.
"""
import argparse, json, os, re, sys

RE_SEEK = re.compile(r"\[sf-fstrace\] #\d+ .* fn=cellFsLseek .*gpath='[^']*Voice\.bin' .* fd=(\d+) off=(\d+)")
RE_READ = re.compile(r"\[sf-fstrace\] #\d+ .* fn=cellFsRead .*gpath='[^']*Voice\.bin' .* fd=(\d+) req=(\d+) nread=(\d+)")
RE_SET_SF = re.compile(r"\[sf-atrac\] fn=SetData tid=\d+ h=(0x[0-9A-Fa-f]+) ch=(\d+) .* end=(\d+) .* total=(\d+) rc=")
RE_SET_PLAIN = re.compile(r"\[cellAtrac\] SetData handle=(0x[0-9A-Fa-f]+) ch=(\d+) frames=(\d+) first=\d+ end=(\d+)")
RE_GSDI = re.compile(r"\[sf-atrac\] fn=GetStreamDataInfo tid=\d+ h=(0x[0-9A-Fa-f]+) .*?rc=(0x[0-9A-Fa-f]+)")
RE_VZ = re.compile(r"\[sf-vzero\] summary h=(0x[0-9A-Fa-f]+) ch=(\d+) decode_calls=(\d+) all_zero_calls=(\d+) failed_calls=(\d+) samples=(\d+)")


def parse(path):
    """-> (clips, notes). clips: list of dict(order, end, handle, line, total, offset, read_ok, gsdi_rc, vz)"""
    seeks, reads, clips, vz, notes = {}, [], [], [], []
    cur = None
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for n, ln in enumerate(f, 1):
            c = ln[:2]
            if c != "[s" and c != "[c" and c != "[n":
                continue
            if ln.startswith("[sf-fstrace]") and "Voice.bin" in ln:
                m = RE_SEEK.search(ln)
                if m:
                    seeks[m.group(1)] = int(m.group(2)); continue
                m = RE_READ.search(ln)
                if m:
                    reads.append(dict(line=n, offset=seeks.get(m.group(1)), req=int(m.group(2)), nread=int(m.group(3)), used=False))
                continue
            m = RE_SET_SF.match(ln)
            if m:
                if m.group(2) != "1":
                    continue
                cur = dict(order=len(clips), end=int(m.group(3)), handle=m.group(1).upper(), line=n, total=int(m.group(4)), gsdi=[], via="sf-atrac")
                clips.append(cur); continue
            m = RE_SET_PLAIN.match(ln)
            if m and not any(True for _ in [0] if clips and clips[-1]["line"] == n):
                if m.group(2) != "1":
                    continue
                # the plain [cellAtrac] line and the [sf-atrac] line describe the same SetData; keep the richer one
                if clips and clips[-1].get("via") == "sf-atrac" and abs(clips[-1]["line"] - n) <= 2:
                    continue
                cur = dict(order=len(clips), end=int(m.group(4)), handle=m.group(1).upper(), line=n, total=None, gsdi=[], via="cellAtrac")
                clips.append(cur); continue
            m = RE_GSDI.match(ln)
            if m and clips and clips[-1]["handle"] == m.group(1).upper():
                clips[-1]["gsdi"].append(m.group(2).upper()); continue
            m = RE_VZ.match(ln)
            if m and m.group(2) == "1":
                vz.append(dict(handle=m.group(1).upper(), calls=int(m.group(3)), zero=int(m.group(4)), failed=int(m.group(5)), samples=int(m.group(6)), line=n))
    # pair Voice.bin reads with SetData: nearest earlier unused read whose size equals the clip's total bytes
    for c in clips:
        if c["total"] is None:
            continue
        best = None
        for r in reads:
            if not r["used"] and r["line"] < c["line"] and r["req"] == c["total"]:
                best = r
        if best:
            best["used"] = True; c["offset"] = best["offset"]; c["read_ok"] = best["nread"] == best["req"]; c["read_line"] = best["line"]
    # decode summaries: only trustworthy when there is exactly one per voice clip (they are written when the decoder is deleted, in order)
    if vz and len(vz) == len(clips):
        for c, v in zip(clips, vz):
            c["vz"] = v
    elif vz:
        notes.append("%d [sf-vzero] summaries but %d voice clips: summaries NOT attributed to clips (unknown)" % (len(vz), len(clips)))
    if reads and not any("offset" in c for c in clips) and clips and clips[0]["total"] is not None:
        notes.append("Voice.bin reads present but none could be paired with a SetData by size")
    return clips, notes


def to_events(clips):
    ev, seen = [], {}
    for c in clips:
        seen[c["end"]] = seen.get(c["end"], 0) + 1
        cid = "voice/end%d#%d" % (c["end"], seen[c["end"]])
        extra = dict(handle=c["handle"], log_line=c["line"])
        ev.append(dict(clip=cid, stage="request", status="ok", **extra))
        if "offset" in c:
            ev.append(dict(clip=cid, stage="open", status="ok" if c["read_ok"] else "error", offset=c["offset"], bytes=c["total"], log_line=c["read_line"]))
        bad = [rc for rc in c["gsdi"] if rc not in ("0X0", "0X00000000") and int(rc, 16) != 0]
        if bad:
            ev.append(dict(clip=cid, stage="decode", status="error", api="cellAtracGetStreamDataInfo", rc=bad[0], log_line=c["line"]))
        elif "vz" in c:
            v = c["vz"]
            if v["failed"]:
                st = "error"
            elif v["calls"] == 0:
                st = "error"          # decoder deleted without a single decode call
            elif v["zero"] == v["calls"]:
                st = "silent"
            else:
                st = "ok"
            ev.append(dict(clip=cid, stage="decode", status=st, frames=v["samples"] if st == "ok" else 0, decode_calls=v["calls"], all_zero_calls=v["zero"], failed_calls=v["failed"], log_line=v["line"]))
    return ev


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log"); ap.add_argument("--out"); ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()
    clips, notes = parse(a.log)
    ev = to_events(clips)
    stages = {}
    for e in ev:
        stages[(e["stage"], e["status"])] = stages.get((e["stage"], e["status"]), 0) + 1
    print("log:", os.path.basename(a.log), "| voice clips:", len(clips), "| events:", len(ev))
    print("observed stage/status counts:", {"%s/%s" % k: v for k, v in sorted(stages.items())})
    for n in notes:
        print("note:", n)
    if a.out and not a.summary:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            for e in ev:
                f.write(json.dumps(e) + "\n")
        print("wrote", a.out)


if __name__ == "__main__":
    main()
