"""Compact contact sheet of chosen prop animations: prop_sheet.py <prop> <out.jpg> [scale] <animation ...> (no names = list them)."""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
PROPS = ROOT / "output/release_video_v01/props"


def main(argv):
    spec = json.loads((PROPS / argv[0] / "prop.json").read_text("utf-8"))
    names = argv[2:]
    scale = 1.0
    if names and names[0].replace(".", "").isdigit():
        scale, names = float(names[0]), names[1:]
    if not names:
        for name, a in spec["animations"].items():
            print(f"{name}: {len(a['frames'])}f {a['duration']}ms loop={a['loop']}")
        print("patched:", [p.rsplit('/', 1)[-1] for p in spec.get("patched", [])])
        return
    rows = []
    for name in names:
        frames = spec["animations"][name]["frames"]
        boxes = [(f["ox"], f["oy"], f["ox"] + f["w"], f["oy"] + f["h"]) for f in frames if f["file"]]
        x0, y0, x1, y1 = min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)
        step = max(1, len(frames) // 14 + (1 if len(frames) % 14 and len(frames) > 14 else 0))
        picked = frames[::step]
        row = Image.new("RGB", (len(picked) * (x1 - x0 + 6), y1 - y0 + 16), (44, 48, 62))
        pen = ImageDraw.Draw(row)
        for n, f in enumerate(picked):
            if f["file"]:
                picture = Image.open(PROPS / argv[0] / f["file"]).convert("RGBA")
                if f.get("blend") == "add":
                    picture.putalpha(picture.convert("L").point(lambda v: min(255, v * 2)))
                row.paste(picture, (n * (x1 - x0 + 6) + f["ox"] - x0, 14 + f["oy"] - y0), picture)
        pen.text((2, 0), f"{name} {len(frames)}f {spec['animations'][name]['duration']}ms x[{x0},{x1}] y[{y0},{y1}]", fill=(255, 255, 255))
        if scale != 1:
            row = row.resize((max(1, int(row.width * scale)), max(1, int(row.height * scale))), Image.LANCZOS)
        rows.append(row)
    sheet = Image.new("RGB", (max(r.width for r in rows), sum(r.height for r in rows)), (20, 20, 28))
    y = 0
    for row in rows:
        sheet.paste(row, (0, y))
        y += row.height
    sheet.save(argv[1], quality=90)
    print(sheet.size)


if __name__ == "__main__":
    main(sys.argv[1:])
