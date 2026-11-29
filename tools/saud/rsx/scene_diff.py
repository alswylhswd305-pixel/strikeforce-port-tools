# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Compare two saved screenshots of the same scene and camera, at their original resolution."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from saud_recovery.rsx.rsx_recovery import image_metrics

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--out", type=Path, help="a new PNG file for the comparison")
    args = parser.parse_args()
    metrics = image_metrics(args.before, args.after)
    with Image.open(args.before) as old, Image.open(args.after) as new:
        before, after = old.convert("RGB"), new.convert("RGB")
    diff = ImageChops.difference(before, after)
    width, height = before.size
    sheet = Image.new("RGB", (width * 3, height + 24), "#171717")
    caption = ImageDraw.Draw(sheet)
    for i, (title, pic) in enumerate((("Before", before), ("After", after), ("Absolute RGB difference", diff))):
        caption.text((i * width + 5, 5), title, fill="white")
        sheet.paste(pic, (i * width, 24))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    dest = args.out or HERE / "out/scene_diff" / f"{stamp}.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as output:
        sheet.save(output, format="PNG")
    print(json.dumps(metrics, indent=2))
    print("Identical RGB pixels." if diff.getbbox() is None else f"Changed pixel bounds (left, top, right, bottom): {diff.getbbox()}")
    print(f"Before / after / difference: {dest.resolve()}")

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
