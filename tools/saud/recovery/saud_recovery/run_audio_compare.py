# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""run_audio_compare.py REF.jsonl NAT.jsonl -- run SAUD audio_recovery.py `trace` and summarise ONLY clips observed in both traces
(a clip missing from the native trace means 'that line was not spoken in that session', not a defect).  Parses the tool's JSON; never trusts the exit code."""
import json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ref, nat = sys.argv[1], sys.argv[2]
r = subprocess.run([sys.executable, os.path.join(HERE, "audio", "audio_recovery.py"), "trace", ref, nat], capture_output=True, text=True)
if r.returncode != 0:
    sys.exit("tool error (exit %d): %s" % (r.returncode, r.stderr.strip()))
rep = json.loads(r.stdout)
nat_clips = {json.loads(l)["clip"] for l in open(nat, encoding="utf-8") if l.strip()}
matched = [c for c in rep["clips"] if c["clip"] in nat_clips]
print("reference clips: %d | native clips: %d | observed in BOTH: %d" % (len(rep["clips"]), len(nat_clips), len(matched)))
first = {}
for c in matched:
    first[c["first_observed_difference"]] = first.get(c["first_observed_difference"], 0) + 1
print("first observed divergence stage over the matched clips:", first)
for c in matched:
    cells = " ".join("%s:%s/%s" % (s["stage"][:3], s["reference"], s["native"]) for s in c["stages"] if not (s["reference"] == "not_observed" and s["native"] == "not_observed"))
    print("  %-22s first_diff=%-8s %s" % (c["clip"], c["first_observed_difference"], cells))
print("reference-only clips (not spoken in the native session): %d | native-only: %d" % (len(rep["clips"]) - len(matched), len(rep["native_only"])))
