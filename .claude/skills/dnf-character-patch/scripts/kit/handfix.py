"""Hand-fix sheets: move fists onto the weapon grips without redrawing the rest of her.

A pose sheet gets the pose right, but a model draws arms a little longer or lower than the sprite's, so fists land 5-15 world px
from the grip, and bending an arm further than about 10 px shows. Here her own finished drawings go back to the model instead of the
source pose: each frame's HD drawing is placed on the board in world coordinates at one common zoom, with a magenta dot on every grip,
and the model only moves the arms. Because the board is built from world coordinates, the result maps straight back: no scale is
guessed. Each new cell is aligned to its old one on the parts away from the hands, and only pixels near the grips are taken from it.

design/<id>/hand_fixes.json: {"fix_a": {"frames": [29, 35, 37, ...], "radius": 34, "note": "extra prompt text"}}   (up to 8 frames per sheet, 4 x 2)
Variants: {"frames": [109, 110, 111, 112], "from": 109, "apply": "whole", "prompt": "..."} puts the finished drawing of frame 109
in every cell and asks for the changes in "prompt" ({count} is the number of cells); each new cell becomes that frame's drawing.
With a "loose" hold on top, the body stays the base's while hair, tail and cloth differ per frame (Gemini buff tail).
"apply": "loose" takes only what lies outside the grown mannequin and below the chin (tail, hair ends), and "save_to": "tail" writes
the result to clips/<clip>/variants/tail/ instead of hd/, for derive() to sway (Gemini fighting stance tail).

A fist still short after one pass (raised arms drawn too short) goes on a second sheet, built from the fixed drawing, with a "note"
saying the arm must stretch fully to the dot.

  patch.py <id> handfix-refs <name>          board in parts/refs/handfix_<name>.png (and _marked with frame numbers)
  patch.py <id> handfix-draw <name> [--version=N]    paid, one 16:9 image, about $0.22
  patch.py <id> handfix-apply <name> [--version=N]   writes the clips' hd/<slot>.png (old copies in hd_before_handfix/); then run final
"""
from __future__ import annotations

import json
import shutil

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from .art import matte, placement
from .config import P
from .hands import sprite_hands
from .sheets import BACKDROP, GRIP_DOT, SIZES, submit

SPEC = P.run / "hand_fixes.json"
COLS, ROWS = 4, 2

PROMPT = """Image 1 is a sheet of {count} finished drawings of the same anime character, in a {cols} by {rows} grid on a flat gray background.

Redraw this sheet exactly as it is: every cell keeps the same character, the same pose, the same place and size in its cell, the same face, hair, ears, clothes, sleeves, tail, legs, boots and colors. Change ONLY her arms and hands.

In each cell there are solid magenta dots. Each dot marks exactly where one of her closed bare fists must be: move that fist so the center of the fist sits right on the center of the dot, and bend that arm at the shoulder and elbow naturally so it reaches there. Draw the fist and forearm clearly, in front of her hair, sleeves and coat; where a fist is moved, remove the old arm completely so she never has an extra arm or hand. Where a fist already sits on its dot, leave that arm unchanged. Remove all magenta: no dots remain in your drawing.

Same clean cel shading and outlines as Image 1. Background: flat uniform medium gray RGB 128 128 128, no grid lines, no numbers, no text.
"""


def _spec(name):
    return json.loads(SPEC.read_text("utf-8"))[name]


def _row(slot):
    for clip in P.clips():
        if clip["start"] <= slot <= clip["end"]:
            folder = P.out / "clips" / clip["id"]
            report = json.loads((folder / "selection.json").read_text("utf-8"))
            return folder, report, next(r for r in report["frames"] if r["slot"] == slot)
    raise SystemExit(f"frame {slot} is in no clip")


def _hd_world(slot):
    """Her HD drawing and where it lands in the world: (image, left, top, world px per HD px)."""
    folder, report, row = _row(slot)
    hd = Image.open(folder / f"hd/{slot:04d}.png").convert("RGBA")
    window = report["window"]
    size = int(round(window[2] * row["scale"]))
    # Before final's sole alignment: final starts from offset_before_ground and aligns again, so a drawing mapped with the
    # aligned offset would be aligned twice (Gemini mount frames 13 px low after a rig pass).
    offset = row.get("offset_before_ground", row["offset"])
    left, top = placement(window, row["scale"], offset[0] + row["track"][0], offset[1] + row["track"][1])
    return hd, left, top, size / hd.width


def layout(name):
    frames = _spec(name)["frames"]
    if len(frames) > COLS * ROWS:
        raise SystemExit(f"{name}: at most {COLS * ROWS} frames per hand-fix sheet")
    width, height = SIZES["16:9"]
    cell = (width // COLS, height // ROWS)
    boxes = []
    given = _spec(name).get("from")
    # "from" is one frame for every cell, or {"108": 107, "106": 105}: each cell redrawn from its own parent, for frames that follow
    # one another (Gemini mount: "109就是108的下一帧…104在109的基础上躯干再次回正").
    parent = (lambda slot: given.get(str(slot), slot)) if isinstance(given, dict) else (lambda slot: given if given is not None else slot)
    source = given
    for slot in frames:
        box = Image.open(P.out / f"native_frames/{parent(slot):04d}.png").getchannel("A").getbbox()
        # A variant's fists may land outside the base drawing (a punch down past her knee): the cell has to hold its grips too.
        for hand in (sprite_hands(slot) if source is not None and (not _spec(name).get("prompt") or _spec(name).get("dots")) else []):
            box = (min(box[0], int(hand[0]) - 16), min(box[1], int(hand[1]) - 16), max(box[2], int(hand[0]) + 16), max(box[3], int(hand[1]) + 16))
        boxes.append((box[0] - 10, box[1] - 10, box[2] + 10, box[3] + 10))
    zoom = min(min(cell[0] / (b[2] - b[0]), cell[1] / (b[3] - b[1])) for b in boxes)
    cells = []
    for k, (slot, box) in enumerate(zip(frames, boxes)):
        cx, cy = (k % COLS) * cell[0], (k // COLS) * cell[1]
        # World point at the cell's top-left corner: the box centered in the cell.
        wx = (box[0] + box[2]) / 2 - cell[0] / zoom / 2
        wy = (box[1] + box[3]) / 2 - cell[1] / zoom / 2
        cells.append(dict(slot=slot, shown=parent(slot), cell_xy=(cx, cy), world_xy=(wx, wy)))
    return dict(name=name, frames=frames, cell=cell, zoom=zoom, cells=cells, width=width, height=height)


def _render_cell(slot, c, lay):
    """Her HD drawing at board zoom, on a transparent cell."""
    hd, left, top, per = _hd_world(slot)
    factor = lay["zoom"] * per
    big = hd.resize((max(1, round(hd.width * factor)), max(1, round(hd.height * factor))), Image.Resampling.LANCZOS)
    tile = Image.new("RGBA", lay["cell"])
    tile.alpha_composite(big, (round((left - c["world_xy"][0]) * lay["zoom"]), round((top - c["world_xy"][1]) * lay["zoom"])))
    return tile


def refs(name):
    lay = layout(name)
    board = Image.new("RGB", (lay["width"], lay["height"]), BACKDROP)
    marked = None
    for c in lay["cells"]:
        tile = _render_cell(c["shown"], c, lay)
        board.paste(tile, c["cell_xy"], tile)
    marked = board.copy()
    pen, mpen = ImageDraw.Draw(board), ImageDraw.Draw(marked)
    radius = 2.6 * lay["zoom"]
    for c in lay["cells"]:
        for hand in (sprite_hands(c["slot"]) if (not _spec(name).get("prompt") or _spec(name).get("dots")) else []):
            x = c["cell_xy"][0] + (hand[0] - c["world_xy"][0]) * lay["zoom"]
            y = c["cell_xy"][1] + (hand[1] - c["world_xy"][1]) * lay["zoom"]
            for p in (pen, mpen):
                p.ellipse((x - radius, y - radius, x + radius, y + radius), fill=GRIP_DOT)
        mpen.text((c["cell_xy"][0] + 6, c["cell_xy"][1] + 4), f"frame {c['slot']} (user {c['slot'] + 1})", fill=(255, 255, 0))
    (P.parts / "refs").mkdir(parents=True, exist_ok=True)
    path = P.parts / f"refs/handfix_{name}.png"
    board.save(path)
    marked.save(P.parts / f"refs/handfix_{name}_marked.png")
    print(path)
    return path


def draw(name, version=1):
    lay = layout(name)
    path = refs(name)
    note = _spec(name).get("note")
    prompt = _spec(name).get("prompt") or PROMPT.format(count=len(lay["frames"]), cols=COLS, rows=ROWS)
    prompt = prompt.replace("{count}", str(len(lay["frames"])))
    if note:
        prompt += "\n" + note + "\n"
    tag = f"handfix_{name}_v{version}"
    (P.parts / "prompts").mkdir(parents=True, exist_ok=True)
    (P.parts / "prompts" / f"{tag}.txt").write_text(prompt, "utf-8")
    return submit(tag, prompt, [path], "16:9", resolution="2k")


def _body_lock(c, lay, spec):
    """In cell pixels: the mannequin of the shown frame grown by `body_grow`, plus its head (above `chin`) grown by `head_lock`."""
    from .source import pose_world
    body = np.asarray(pose_world(c["shown"]))[..., 3] > 0
    rows = np.nonzero(body.any(1))[0]
    head = body.copy()
    head[int(rows.min() + spec.get("chin", 0.13) * (rows.max() - rows.min())):] = False
    z = lay["zoom"]
    out = np.zeros((lay["cell"][1], lay["cell"][0]), bool)
    for part, grow in ((body, spec.get("body_grow", 3)), (head, spec.get("head_lock", 7))):
        part = ndimage.binary_dilation(part, iterations=grow)
        image = Image.fromarray(part.astype(np.uint8) * 255).transform(lay["cell"], Image.Transform.AFFINE,
                                                                         (1 / z, 0, c["world_xy"][0], 0, 1 / z, c["world_xy"][1]), resample=Image.Resampling.NEAREST)
        out |= np.asarray(image) > 0
    return out


def _shift(a, dx, dy):
    return np.roll(np.roll(a, dy, 0), dx, 1)


def apply(name, version=1):
    lay = layout(name)
    spec = _spec(name)
    raw = Image.open(P.parts / f"raw/handfix_{name}_v{version}_0.png").convert("RGB").resize((lay["width"], lay["height"]), Image.Resampling.LANCZOS)
    radius_world = spec.get("radius", 34)
    for c in lay["cells"]:
        slot = c["slot"]
        if slot in spec.get("skip", []):
            # "skip": a cell the model got wrong or cut off; listed after drawing, so the board layout stays the same.
            print("handfix", name, "frame", slot, "skipped")
            continue
        cx, cy = c["cell_xy"]
        old = np.asarray(_render_cell(c["shown"], c, lay)).astype(np.float32)
        new = np.asarray(matte(raw.crop((cx, cy, cx + lay["cell"][0], cy + lay["cell"][1])))).astype(np.float32)
        # Where the hands are, in cell pixels: the grips and the hands as drawn before.
        _, _, row = _row(slot)
        points = [(h[0], h[1]) for h in sprite_hands(slot)] + [tuple(h["found"]) for h in row.get("hands", []) if "found" in h]
        ys, xs = np.mgrid[0:lay["cell"][1], 0:lay["cell"][0]]
        near = np.zeros(xs.shape, bool)
        for wx, wy in points:
            px, py = (wx - c["world_xy"][0]) * lay["zoom"], (wy - c["world_xy"][1]) * lay["zoom"]
            near |= (xs - px) ** 2 + (ys - py) ** 2 <= (radius_world * lay["zoom"]) ** 2
        # Register the new cell on what should not have changed: her body away from the hands.
        steady = (old[..., 3] > 128) & ~near
        best, score = (0, 0), float("inf")
        step = max(1, int(lay["zoom"] // 2))
        for dy in range(-16, 17, step):
            for dx in range(-16, 17, step):
                moved = _shift(new, dx, dy)
                cost = (np.abs(moved[..., 3] - old[..., 3]) * steady).sum() / max(steady.sum(), 1)
                if cost < score:
                    best, score = (dx, dy), cost
        new = _shift(new, *best)
        if spec.get("apply") == "whole":
            # A variants sheet: every cell is the "from" frame redrawn with only loose parts changed; take all of it.
            near[:] = True
        elif spec.get("apply") == "loose":
            # Only what lies outside her body and below her chin: tail, hair ends, coat tails. Face and body stay the old drawing
            # pixel for pixel (Gemini fighting stance: "可以让尾巴也动一下，俏皮一点").
            near = ~_body_lock(c, lay, spec)
            if "free_nonskin_below" in spec:
                # The old tail lies partly over her legs, inside the body lock: there, everything that is not skin comes from the
                # new cell too, or the old tail stays behind under the new one ("尾巴甩动时候原始位置有残留").
                rows = np.nonzero(old[..., 3].max(1) > 128)[0]
                line = int(rows.min() + spec["free_nonskin_below"] * (rows.max() - rows.min()))
                skin = (old[..., 0] > 175) & (old[..., 0] - old[..., 2] > 20) & (old[..., 1] > 130)
                # Only tail-like color (light violet-blue fur): leg warmers, boots and coat tails stay the old drawing.
                tail = (old[..., 2] > 150) & (old[..., 2] - old[..., 1] > 35) & (old[..., :3].min(2) < 190)
                free = (old[..., 3] > 0) & ~skin & tail
                free[:line] = False
                near |= ndimage.binary_dilation(free, iterations=2) & ~ndimage.binary_dilation(skin & (old[..., 3] > 128), iterations=1)
        weight = ndimage.gaussian_filter(near.astype(np.float32), 1.5 * lay["zoom"])[..., None]
        pa, pb = old.copy(), new.copy()
        pa[..., :3] *= pa[..., 3:] / 255
        pb[..., :3] *= pb[..., 3:] / 255
        out = pa * (1 - weight) + pb * weight
        alpha = np.maximum(out[..., 3:], 1e-3)
        out[..., :3] = np.where(out[..., 3:] > 0.5, out[..., :3] * 255 / alpha, 0)
        tile = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA")
        # Back into the HD drawing's own frame, same size and place as before.
        folder, _, _ = _row(slot)
        hd, left, top, per = _hd_world(slot)
        factor = 1 / (lay["zoom"] * per)
        ox, oy = (left - c["world_xy"][0]) * lay["zoom"], (top - c["world_xy"][1]) * lay["zoom"]
        back = tile.transform(hd.size, Image.Transform.AFFINE, (1 / factor, 0, ox, 0, 1 / factor, oy), resample=Image.Resampling.BICUBIC)
        if spec.get("save_to"):
            # Kept beside hd/, for a clip entry {"from_slot": 4, "variant": "<save_to>"} that derive() sways with "micro".
            store = folder / "variants" / spec["save_to"]
            store.mkdir(parents=True, exist_ok=True)
            back.save(store / f"{slot:04d}.png")
            print("handfix", name, "frame", slot, "saved to", store, flush=True)
            continue
        keep = folder / "hd_before_handfix"
        keep.mkdir(exist_ok=True)
        if not (keep / f"{slot:04d}.png").exists():
            shutil.copyfile(folder / f"hd/{slot:04d}.png", keep / f"{slot:04d}.png")
        back.save(folder / f"hd/{slot:04d}.png")
        print("handfix", name, "frame", slot, "registered shift", best, "cost", round(score, 1), flush=True)
