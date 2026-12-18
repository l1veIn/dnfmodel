"""Write clearly-marked PLACEHOLDER frames for pipeline tests. They are not drawings and must never be shown as one.

Each frame is the original composite turned into a flat magenta silhouette with a "TEST" band, so a reviewer can tell at a
glance it is a stand-in. It keeps the original outline (and so the original grip points), which is all the pipeline tests
need: world coordinates, alpha, grip-check, workbench, NPK build and readback.

    python tests/placeholder_frames.py <workspace> <project> [pilot|all]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def write(work: Path, design: str, which: str = "pilot") -> list[int]:
    data = json.loads((work / "design" / design / "patch.json").read_text("utf-8"))
    source = work / "materials" / data["materials"] / "reference_composite" / "frames"
    if which == "pilot":
        index = json.loads((work / "materials" / data["materials"] / "pilot" / "index.json").read_text("utf-8"))
        slots = sorted({s for part in index for s in part["slots"]})
    else:
        slots = list(range(int(data["frames"])))
    target = work / "output" / data["out"] / "native_frames"
    target.mkdir(parents=True, exist_ok=True)
    for slot in slots:
        image = Image.open(source / f"{slot:04d}.png").convert("RGBA")
        alpha = image.getchannel("A")
        flat = Image.new("RGBA", image.size, (230, 40, 200, 255))
        flat.putalpha(alpha)
        box = alpha.getbbox()
        if box:
            draw = ImageDraw.Draw(flat)
            y = (box[1] + box[3]) // 2
            draw.rectangle((box[0], y - 3, box[2], y + 3), fill=(255, 255, 255, 255))
        flat.save(target / f"{slot:04d}.png")
    (target.parent / "PLACEHOLDER_FRAMES.txt").write_text("这些帧是自动测试用的占位图，不是角色绘制结果。\n", "utf-8")
    return slots


if __name__ == "__main__":
    slots = write(Path(sys.argv[1]), sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "pilot")
    print(f"placeholder frames: {len(slots)}")
