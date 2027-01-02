"""Contact sheets of clips, to judge which skills/actions read well. Usage:
   probe_clips.py <out.png> <role> skill:<id>[:option] | act:<name> ...
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent))
import engine as E


def sheet(role, specs, columns=10):
    rows = []
    for spec in specs:
        kind, _, rest = spec.partition(":")
        try:
            if kind == "skill":
                parts = rest.split(":")
                clip = E.skill_clip(role, int(parts[0]), (int(parts[1]) if parts[1].isdigit() else parts[1]) if len(parts) > 1 else None)
            else:
                clip = E.action_clip(role, rest)
            box = E.clip_bounds(clip)
        except Exception as error:  # report and continue with the rest
            print("FAIL", spec, type(error).__name__, error)
            continue
        w, h = int(box[2] - box[0]) + 8, int(box[3] - box[1]) + 8
        w, h = min(w, 700), min(h, 420)
        cells = []
        for n in range(columns):
            canvas = np.full((h, w, 3), 46.0, dtype=np.float32)
            time = clip.duration * n / max(1, columns - 1) if not clip.loop else clip.duration * n / columns
            E.draw_clip(canvas, clip, time, (4 - box[0] if w < 700 else 350, 4 - box[1] if h < 420 else 330))
            cells.append(canvas)
        strip = Image.fromarray(np.concatenate(cells, axis=1).astype(np.uint8))
        scale = min(1.0, 2400 / strip.width)
        strip = strip.resize((int(strip.width * scale), int(strip.height * scale)), Image.NEAREST if scale == 1 else Image.BILINEAR)
        ImageDraw.Draw(strip).text((4, 2), f"{spec} {clip.name} {clip.duration:.0f}ms tracks={len(clip.tracks)} box={[int(v) for v in box]}", fill=(255, 255, 0))
        rows.append(strip)
        print("OK", spec, clip.name, clip.duration, [int(v) for v in box])
    width = max(r.width for r in rows)
    out = Image.new("RGB", (width, sum(r.height for r in rows)), (20, 20, 20))
    y = 0
    for r in rows:
        out.paste(r, (0, y))
        y += r.height
    return out


if __name__ == "__main__":
    sheet(sys.argv[2], sys.argv[3:]).save(sys.argv[1])
