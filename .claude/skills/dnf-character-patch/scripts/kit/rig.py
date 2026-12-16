"""Arm rig: a body that must not move and arms that must land exactly on the weapon grips, frame after frame.

Drawn frame by frame, an action like a ground-pound never holds still: each cell gets a new body, and the fists miss the grips
the game draws the weapon at (Gemini mounted punches failed four times: "整个动作都碎了", "锤击还是有问题"). Cutout animation
solves both by construction. The model draws three parts once, from a finished drawing of the base frame:

  cell 1  the same drawing with both arms removed at the shoulders
  cell 2  the near arm alone, straight and horizontal, shoulder at the left, fist at the right
  cell 3  the far arm alone, the same way

Then every frame is composed here: far arm, body, near arm, each arm bent with two-bone IK from its shoulder so the fist center
lands on that frame's grip. Body pixels are identical in every frame; the fists sit on the grips to the pixel.

design/<id>/rigs.json:
  {"mount": {"base": 103, "frames": [103, 104, 105, 106, 107, 108],
             "shoulders": {"near": [266, 330], "far": [255, 331]},     world px, read off parts/refs/rig_mount_body.png
             "bend": {"near": "down", "far": [285, 305]},               elbow side ("down", "up", "left", "right") or a world
                                                                        point the elbow stays nearest to (no flipping)
             "pick": "far_is_higher",                                   which grip belongs to which arm
             "upper": {"near": 0.38, "far": 0.5}}                      upper arm share of the arm length (where the arm bends:
                                                                        at the sleeve cuff looks right)

  patch.py <id> rig-refs <name>      board in parts/refs/rig_<name>.png
  patch.py <id> rig-draw <name> [--version=N]    paid, one 16:9 image, about $0.22
  patch.py <id> rig-parts <name> [--version=N]   cuts the parts, writes parts/rig/<name>/ and rig_<name>_body.png with a world grid
  patch.py <id> rig-vary <name> [--version=N]       paid: the armless body in one cell per frame, only hair, tail and coat tails move
  patch.py <id> rig-vary-cut <name> [--version=N]   keeps from each cell only what lies outside her body: parts/rig/<name>/body_<slot>.png
  patch.py <id> rig-apply <name>     writes each frame's hd/ (old copies in hd_before_rig/), then run final

A ground-pound is not one still body ("锤击不能只画一张…全身动作幅度小，但是每个部位都有微动"). Two layers of life on top of the
one body, both kept small so it stays stable: "motion": {"amount": 0.6, "planted": 0.8} sways the body as the source's mannequin
moves from the base frame (process.source_micro, times `amount`, nothing below `planted` of her height: the kneeling shin stays
put), and the shoulders move with it, so the arms follow; rig-vary gives each frame its own hair ends, tail and coat tails.
"""
from __future__ import annotations

import json
import math
import shutil

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from .art import matte
from .config import P
from .handfix import _hd_world, _row
from .hands import sprite_hands
from .sheets import BACKDROP, SIZES, submit

SPEC = P.run / "rigs.json"
CELLS = 3

PROMPT = """Image 1 is a board: cell 1 (left) holds one finished drawing of an anime catgirl; cells 2 and 3 are empty. Image 2 is her character sheet.

Cell 1: redraw her EXACTLY as drawn, same pose, same place and size, same head, face, ears, hair, tail, top, skirt, coat tails, legs and boots, but with BOTH ARMS REMOVED at the shoulders: no arms, no hands, no sleeves at all. Her bare shoulders end in small smooth rounded caps. Paint in the chest, neck, hair and clothes that the arms were covering.

Cell 2: ONLY her near arm (the one closer to the viewer) on its own, at exactly the same scale as in cell 1: fully straight and horizontal, the rounded shoulder end at the LEFT, a tightly closed fist at the RIGHT seen from the side, knuckles pointing right. Dress it as in Image 2: {sleeve}
Cell 3: ONLY her far arm on its own, drawn the same way: straight and horizontal, shoulder at the left, closed fist at the right, same sleeve.

No body, hair or other parts in cells 2 and 3. Same clean cel shading and outlines as Image 1. Background: flat uniform medium gray RGB 128 128 128, no grid lines, no text."""


def _spec(name):
    return json.loads(SPEC.read_text("utf-8"))[name]


def layout(name):
    spec = _spec(name)
    width, height = SIZES["16:9"]
    cell = (width // CELLS, height)
    box = Image.open(P.out / f"native_frames/{spec['base']:04d}.png").getchannel("A").getbbox()
    box = (box[0] - 12, box[1] - 12, box[2] + 12, box[3] + 12)
    zoom = min(cell[0] / (box[2] - box[0]), cell[1] / (box[3] - box[1]))
    world_xy = ((box[0] + box[2]) / 2 - cell[0] / zoom / 2, (box[1] + box[3]) / 2 - cell[1] / zoom / 2)
    return dict(cell=cell, zoom=zoom, world_xy=world_xy, width=width, height=height)


def _base_tile(name, lay):
    hd, left, top, per = _hd_world(_spec(name)["base"])
    factor = lay["zoom"] * per
    big = hd.resize((round(hd.width * factor), round(hd.height * factor)), Image.Resampling.LANCZOS)
    tile = Image.new("RGBA", lay["cell"])
    tile.alpha_composite(big, (round((left - lay["world_xy"][0]) * lay["zoom"]), round((top - lay["world_xy"][1]) * lay["zoom"])))
    return tile


def refs(name):
    lay = layout(name)
    board = Image.new("RGB", (lay["width"], lay["height"]), BACKDROP)
    tile = _base_tile(name, lay)
    board.paste(tile, (0, 0), tile)
    (P.parts / "refs").mkdir(parents=True, exist_ok=True)
    path = P.parts / f"refs/rig_{name}.png"
    board.save(path)
    print(path)
    return path


def draw(name, version=1):
    path = refs(name)
    prompt = PROMPT.replace("{sleeve}", _spec(name).get("sleeve", "the same sleeve and cuff as on that arm in cell 1."))
    tag = f"rig_{name}_v{version}"
    (P.parts / "prompts").mkdir(parents=True, exist_ok=True)
    (P.parts / "prompts" / f"{tag}.txt").write_text(prompt, "utf-8")
    return submit(tag, prompt, [path, P.master], "16:9", resolution="2k")


def _folder(name):
    return P.out / "parts" / "rig" / name


def parts(name, version=1):
    """Cut the three cells; the body goes back to world coordinates at board zoom, the arms are measured."""
    lay = layout(name)
    raw = Image.open(P.parts / f"raw/rig_{name}_v{version}_0.png").convert("RGB").resize((lay["width"], lay["height"]), Image.Resampling.LANCZOS)
    out = _folder(name)
    out.mkdir(parents=True, exist_ok=True)
    w = lay["cell"][0]
    # "body_version": keep the body of an earlier drawing when only the arms were redrawn (the shoulders stay where they were read).
    body_version = _spec(name).get("body_version", version)
    body_raw = raw if body_version == version else Image.open(P.parts / f"raw/rig_{name}_v{body_version}_0.png").convert("RGB").resize((lay["width"], lay["height"]), Image.Resampling.LANCZOS)
    body = matte(body_raw.crop((0, 0, w, lay["height"])))
    body.save(out / "body.png")
    info = dict(zoom=lay["zoom"], world_xy=lay["world_xy"])
    for k, arm in ((1, "near"), (2, "far")):
        image = matte(raw.crop((k * w, 0, (k + 1) * w, lay["height"])))
        box = image.getchannel("A").getbbox()
        image = image.crop(box)
        alpha = np.asarray(image.getchannel("A")) > 0
        # Joints on the arm's own picture: shoulder at the left end, fist center a fist's half-height in from the right end.
        rgb = np.asarray(image.convert("RGB"), np.int32)
        # Skin, not sleeve: the bell sleeve hangs below the fist and would pull its center down.
        skin = alpha & (rgb[..., 0] > 150) & (rgb[..., 0] - rgb[..., 2] > 25)
        left = skin[:, : max(4, image.width // 10)]
        ys, xs = np.nonzero(left)
        shoulder = (float(xs.mean()), float(ys.mean()))
        right_from = int(image.width * 0.85)
        ys, xs = np.nonzero(skin[:, right_from:])
        fist = (float(xs.mean() + right_from), float(ys.mean()))
        image.save(out / f"{arm}.png")
        info[arm] = dict(shoulder=shoulder, fist=fist, length_world=(fist[0] - shoulder[0]) / lay["zoom"])
    (out / "parts.json").write_text(json.dumps(info, indent=1), "utf-8")
    # The body on a world grid, to read the shoulder points from.
    grid = Image.new("RGBA", body.size, BACKDROP + (255,))
    grid.alpha_composite(body)
    pen = ImageDraw.Draw(grid)
    for wx in range(int(lay["world_xy"][0]) // 5 * 5, int(lay["world_xy"][0] + w / lay["zoom"]) + 1, 5):
        x = (wx - lay["world_xy"][0]) * lay["zoom"]
        pen.line((x, 0, x, grid.height), fill=(255, 255, 0, 90) if wx % 10 else (255, 255, 0, 200), width=1)
        if wx % 10 == 0:
            pen.text((x + 2, 2), str(wx), fill=(255, 255, 0))
    for wy in range(int(lay["world_xy"][1]) // 5 * 5, int(lay["world_xy"][1] + lay["height"] / lay["zoom"]) + 1, 5):
        y = (wy - lay["world_xy"][1]) * lay["zoom"]
        pen.line((0, y, grid.width, y), fill=(0, 255, 255, 90) if wy % 10 else (0, 255, 255, 200), width=1)
        if wy % 10 == 0:
            pen.text((2, y + 2), str(wy), fill=(0, 255, 255))
    for hand in sprite_hands(_spec(name)["base"]):
        x, y = (hand[0] - lay["world_xy"][0]) * lay["zoom"], (hand[1] - lay["world_xy"][1]) * lay["zoom"]
        pen.ellipse((x - 6, y - 6, x + 6, y + 6), outline=(255, 0, 255), width=3)
    grid.save(P.parts / f"refs/rig_{name}_body.png")
    print(json.dumps(info, indent=1))
    print(P.parts / f"refs/rig_{name}_body.png")


VARY_PROMPT = """Image 1 is a sheet of {count} copies of the same finished drawing of an anime catgirl without arms, in a 3 by 2 grid on a flat gray background.

Redraw every cell keeping her EXACTLY as drawn: same kneeling pose, same place and size in the cell, same head, face, ears, body, clothes, legs and boots, and still NO arms. She is hammering punches, so only her loose parts bounce a little, a different moment in each cell: the ends of her long hair, her fluffy tail and her coat tails sway slightly up and down and side to side, never far from where they are. Same clean cel shading and outlines as Image 1. Background: flat uniform medium gray RGB 128 128 128, no grid lines, no text."""


def _vary_layout(name):
    body = Image.open(_folder(name) / "body.png").convert("RGBA")
    box = body.getchannel("A").getbbox()
    box = (box[0] - 20, box[1] - 20, box[2] + 20, box[3] + 20)
    width, height = SIZES["16:9"]
    cell = (width // 3, height // 2)
    f = min(cell[0] / (box[2] - box[0]), cell[1] / (box[3] - box[1]))
    return body, box, cell, f, width, height


def vary_draw(name, version=1):
    spec = _spec(name)
    body, box, cell, f, width, height = _vary_layout(name)
    tile = body.crop(box)
    tile = tile.resize((round(tile.width * f), round(tile.height * f)), Image.Resampling.LANCZOS)
    board = Image.new("RGB", (width, height), BACKDROP)
    for k in range(len(spec["frames"])):
        cx, cy = (k % 3) * cell[0], (k // 3) * cell[1]
        board.paste(tile, (cx + (cell[0] - tile.width) // 2, cy + (cell[1] - tile.height) // 2), tile)
    path = P.parts / f"refs/rig_{name}_vary.png"
    board.save(path)
    tag = f"rigvary_{name}_v{version}"
    prompt = VARY_PROMPT.replace("{count}", str(len(spec["frames"])))
    (P.parts / "prompts" / f"{tag}.txt").write_text(prompt, "utf-8")
    return submit(tag, prompt, [path], "16:9", resolution="2k")


def vary_cut(name, version=1):
    """Each cell back onto body.png's frame, registered on the body, and only the loose parts taken from it."""
    from .source import pose_world
    spec = _spec(name)
    info = json.loads((_folder(name) / "parts.json").read_text("utf-8"))
    body, box, cell, f, width, height = _vary_layout(name)
    raw = Image.open(P.parts / f"raw/rigvary_{name}_v{version}_0.png").convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    tile_w, tile_h = round((box[2] - box[0]) * f), round((box[3] - box[1]) * f)
    old = np.asarray(body, np.float32)
    # The lock: her mannequin grown a little, and her head, in body.png pixels (board zoom from world_xy).
    zoom, (wx, wy) = info["zoom"], info["world_xy"]
    mannequin = np.asarray(pose_world(spec["base"]))[..., 3] > 0
    rows = np.nonzero(mannequin.any(1))[0]
    head = mannequin.copy()
    head[int(rows.min() + 0.13 * (rows.max() - rows.min())):] = False
    lock = np.zeros(old.shape[:2], bool)
    for part, grow in ((mannequin, spec.get("body_grow", 3)), (head, spec.get("head_lock", 9))):
        part = ndimage.binary_dilation(part, iterations=grow)
        image = Image.fromarray(part.astype(np.uint8) * 255).transform(body.size, Image.Transform.AFFINE, (1 / zoom, 0, wx, 0, 1 / zoom, wy), resample=Image.Resampling.NEAREST)
        lock |= np.asarray(image) > 0
    for k, slot in enumerate(spec["frames"]):
        cx, cy = (k % 3) * cell[0] + (cell[0] - tile_w) // 2, (k // 3) * cell[1] + (cell[1] - tile_h) // 2
        piece = matte(raw.crop((cx - 20, cy - 20, cx + tile_w + 20, cy + tile_h + 20)))
        canvas = Image.new("RGBA", body.size)
        big = piece.resize((round(piece.width / f), round(piece.height / f)), Image.Resampling.LANCZOS)
        canvas.alpha_composite(big, (box[0] - round(20 / f), box[1] - round(20 / f)))
        new = np.asarray(canvas, np.float32)
        steady = lock & (old[..., 3] > 128)
        best, score = (0, 0), None
        for dy in range(-12, 13, 2):
            for dx in range(-12, 13, 2):
                cost = (np.abs(np.roll(np.roll(new[..., 3], dy, 0), dx, 1) - old[..., 3]) * steady).sum()
                if score is None or cost < score:
                    best, score = (dx, dy), cost
        new = np.roll(np.roll(new, best[1], 0), best[0], 1)
        weight = ndimage.gaussian_filter((~lock).astype(np.float32), 2)[..., None]
        pa, pb = old.copy(), new.copy()
        pa[..., :3] *= pa[..., 3:] / 255
        pb[..., :3] *= pb[..., 3:] / 255
        out = pa * (1 - weight) + pb * weight
        alpha = np.maximum(out[..., 3:], 1e-3)
        out[..., :3] = np.where(out[..., 3:] > 0.5, out[..., :3] * 255 / alpha, 0)
        Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA").save(_folder(name) / f"body_{slot}.png")
        print("rig vary", name, "frame", slot, "registered", best, flush=True)


def _motion(name, slot):
    """The source's sway from the base frame, scaled down, with the planted part of her held still."""
    from .process import source_micro
    spec = _spec(name).get("motion")
    if not spec or slot == _spec(name)["base"]:
        return None
    micro = source_micro(_spec(name)["base"], slot)
    amount, planted = spec.get("amount", 0.6), spec.get("planted", 0.8)
    out = {}
    for key in ("shear", "lift"):
        points = [[t, v * amount] for t, v in micro[key] if t < planted] + [[planted, 0], [1, 0]]
        out[key] = sorted(points)
    return out


def _ik(shoulder, target, upper, lower, bend):
    """Elbow of a two-bone arm reaching from shoulder toward target; the fist stops at full reach."""
    sx, sy = shoulder
    dx, dy = target[0] - sx, target[1] - sy
    d = max(1e-6, min(math.hypot(dx, dy), upper + lower - 1e-6))
    a = math.atan2(dy, dx)
    cos_e = (upper ** 2 + d ** 2 - lower ** 2) / (2 * upper * d)
    off = math.acos(max(-1.0, min(1.0, cos_e)))
    options = [a + off, a - off]
    elbows = [(sx + upper * math.cos(t), sy + upper * math.sin(t)) for t in options]
    if isinstance(bend, (list, tuple)):
        # A point in rig pixels: the elbow nearest to it, so it never flips side from frame to frame.
        key = lambda e: (e[0] - bend[0]) ** 2 + (e[1] - bend[1]) ** 2
    else:
        key = {"down": lambda e: -e[1], "up": lambda e: e[1], "left": lambda e: e[0], "right": lambda e: -e[0]}[bend]
    elbow = min(elbows, key=key)
    fist = (sx + d * math.cos(a), sy + d * math.sin(a)) if math.hypot(dx, dy) > upper + lower else target
    return elbow, fist


def _segment(image, start, end, src_from, src_to, canvas, overlap):
    """Paste the part of `image` between x = src_from and src_to (a horizontal bone) so it runs from start to end on canvas."""
    piece = image.crop((max(0, int(src_from - overlap)), 0, min(image.width, int(src_to + overlap)), image.height))
    origin_x = max(0, int(src_from - overlap))
    bone_len = src_to - src_from
    length = math.hypot(end[0] - start[0], end[1] - start[1])
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    s = length / bone_len if bone_len else 1.0
    s = 1.0 if abs(s - 1) < 0.08 else s  # keep the drawing unless the bone really must stretch
    # Output pixel p maps to input: rotate back around start, scale, then into piece coordinates (bone axis at row cy).
    cy = image.height / 2
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    a, b = cos_a / s, sin_a / s
    d, e = -sin_a, cos_a
    c = src_from - origin_x - (a * start[0] + b * start[1])
    f = cy - (d * start[0] + e * start[1])
    layer = piece.transform(canvas.size, Image.Transform.AFFINE, (a, b, c, d, e, f), resample=Image.Resampling.BICUBIC)
    canvas.alpha_composite(layer)


def _arm(canvas, part, joints, shoulder_px, target_px, upper_share, bend, scale):
    image = part
    if scale != 1:
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    sh = (joints["shoulder"][0] * scale, joints["shoulder"][1] * scale)
    fi = (joints["fist"][0] * scale, joints["fist"][1] * scale)
    # Recenter the bone axis on the picture's middle row, which _segment assumes.
    shift_y = image.height / 2 - (sh[1] + fi[1]) / 2
    if abs(shift_y) > 0.5:
        moved = Image.new("RGBA", image.size)
        moved.alpha_composite(image, (0, round(shift_y)))
        image = moved
    length = fi[0] - sh[0]
    upper, lower = length * upper_share, length * (1 - upper_share)
    elbow, fist = _ik(shoulder_px, target_px, upper, lower, bend)
    elbow_x = sh[0] + upper
    _segment(image, shoulder_px, elbow, sh[0], elbow_x, canvas, overlap=sh[0] + 2)
    # The forearm keeps everything past the elbow, the fist included, and overlaps back over the elbow joint.
    tail = image.width - fi[0]
    end = (fist[0] + (fist[0] - elbow[0]) / max(lower, 1e-6) * tail, fist[1] + (fist[1] - elbow[1]) / max(lower, 1e-6) * tail)
    _segment(image, elbow, end, elbow_x, image.width, canvas, overlap=image.height * 0.12)
    return elbow, fist


def apply(name):
    spec = _spec(name)
    folder = _folder(name)
    info = json.loads((folder / "parts.json").read_text("utf-8"))
    zoom, (wx0, wy0) = info["zoom"], info["world_xy"]
    arms = {k: Image.open(folder / f"{k}.png").convert("RGBA") for k in ("near", "far")}
    hd0, _, _, per0 = _hd_world(spec["base"])
    k = 1 / per0  # rig canvas: HD resolution of the base frame, in world coordinates from 0
    size = round(P.canvas * k)

    def px(point):
        return (point[0] * k, point[1] * k)

    from .sheets import micro as warp
    for slot in spec["frames"]:
        body = Image.open(folder / f"body_{slot}.png").convert("RGBA") if (folder / f"body_{slot}.png").exists() else Image.open(folder / "body.png").convert("RGBA")
        motion = _motion(name, slot)
        body_layer = Image.new("RGBA", (size, size))
        big = body.resize((round(body.width * k / zoom), round(body.height * k / zoom)), Image.Resampling.LANCZOS)
        body_layer.alpha_composite(big, (round(wx0 * k), round(wy0 * k)))
        shoulders = {arm: px(spec["shoulders"][arm]) for arm in ("near", "far")}
        if motion:
            # Warp only around the body (the full rig canvas is ~5000 px square), with room for the sway.
            bb = body_layer.getbbox()
            margin = round(8 * k)
            crop = (max(0, bb[0] - margin), max(0, bb[1] - margin), min(size, bb[2] + margin), min(size, bb[3] + margin))
            moved = warp(body_layer.crop(crop), motion, k)
            body_layer = Image.new("RGBA", (size, size))
            body_layer.paste(moved, crop[:2])
            # The shoulders ride with the body, so the arms come from where the warped shoulders are.
            top, bottom = bb[1], bb[3]
            for arm, (x, y) in shoulders.items():
                t = (y - top) / (bottom - top)
                dx = float(np.interp(t, *zip(*motion["shear"]))) * k
                dy = float(np.interp(t, *zip(*motion["lift"]))) * k
                shoulders[arm] = (x + dx, y + dy)
        grips = sorted(sprite_hands(slot), key=lambda h: h[1])
        targets = {"far": grips[0][:2], "near": grips[-1][:2]} if spec.get("pick", "far_is_higher") == "far_is_higher" else {"near": grips[0][:2], "far": grips[-1][:2]}
        if slot in spec.get("swap", []):
            # The game fixes where the two fist weapons are, not which hand holds which: swapping hands at a strike frame turns
            # one fist pounding twice into left and right taking turns ("左右拳交替") with both weapons still on fists.
            targets = {"far": targets["near"], "near": targets["far"]}
        canvas = Image.new("RGBA", (size, size))
        layers = {}
        for arm in ("far", "near"):
            layer = Image.new("RGBA", (size, size))
            joints = info[arm]
            # Arm picture pixels -> rig pixels: the board zoom to world, then world to rig.
            scale = k / zoom * spec.get("arm_scale", {}).get(arm, 1.0)
            bend = spec["bend"][arm]
            bend = px(bend) if isinstance(bend, list) else bend
            upper = spec.get("upper", 0.5)
            upper = upper.get(arm, 0.5) if isinstance(upper, dict) else upper
            _arm(layer, arms[arm], joints, shoulders[arm], px(targets[arm]), upper, bend, scale)
            layers[arm] = layer
        canvas.alpha_composite(layers["far"])
        canvas.alpha_composite(body_layer)
        canvas.alpha_composite(layers["near"])
        # Into this frame's HD picture.
        clip_folder, _, _ = _row(slot)
        hd, left, top, per = _hd_world(slot)
        back = canvas.transform(hd.size, Image.Transform.AFFINE, (k * per, 0, k * left, 0, k * per, k * top), resample=Image.Resampling.BICUBIC)
        keep = clip_folder / "hd_before_rig"
        keep.mkdir(exist_ok=True)
        if not (keep / f"{slot:04d}.png").exists():
            shutil.copyfile(clip_folder / f"hd/{slot:04d}.png", keep / f"{slot:04d}.png")
        back.save(clip_folder / f"hd/{slot:04d}.png")
        print("rig", name, "frame", slot, "targets", {a: tuple(round(v) for v in t) for a, t in targets.items()}, flush=True)
