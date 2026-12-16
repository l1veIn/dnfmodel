"""Frames that must not flicker: one drawing, with only some parts moving. Applied by `final` after the hands, on native frames.

Separate drawings of an almost-still pose never match pixel for pixel, so the face, buttons and hair jitter. design/<id>/holds.json
names groups of frames that share a base frame, and says which part may come from each frame's own drawing:

  {"clip_004_008": {"frames": [4, 5, 6, 7, 8], "base": 4, "mode": "feet", "ankle": 12},
   "buff": {"frames": [109, 110, 111, 112], "base": 109, "mode": "loose", "body_grow": 3},
   "wind_up": {"frames": [74, 75, 76, 77], "base": 74, "mode": "source", "grow": 6}}

  feet    Below the ankle line (`ankle` world px above the base's soles) every frame is the base: the boots are rooted. Above it each
          frame keeps its own drawing, so the body really sways (Gemini fighter fighting stance: "脚踝以下不动，从脚踝往上整个身体微微摆动").
          Each frame is first shifted so its boots sit on the base's boots, or the seam would step.
  loose   Inside the source body (the gray mannequin of `pose_ref`, grown by `body_grow` px) every frame is the base; outside it, where
          only hair, tail, coat tails and sleeve hems are, each frame keeps its own drawing ("全身都不动，头发衣服微动").
  source  Each frame keeps its own drawing only where the source sprite itself changes from the base frame, grown by `grow` px (a
          wind-up where only one hand moves, kneeling punches where the knees never move); everything else is the base.
  loose with "free_below": 0.5 also frees everything below that fraction of the mannequin, so a tail over the legs stays whole.
  loose with "head_lock": 7 also locks the head and everything within 7 px of it: hair that swings must not move her scalp, only
          the long back hair and the ahoge ("需要头发动的时候总是把头皮也动了，实际上只需要动后面的头发和呆毛即可").
  loose with "follow": true moves the base, above the ankle line (`ankle`, default 12), by the mannequin's own shift for that frame:
          a body that sways 1 px while the hair flies (Gemini throw launch: "脚踝以上身体有一个微动").
  diff    For variant frames made from the base drawing (handfix "from" with "apply": "whole"): each frame keeps only the connected
          areas where it differs from the base that reach within `reach` px (default 20) of a grip, of this frame or the base; the
          rest, face included, is the base pixel for pixel. Arms that strike from a body that must not move (Gemini mounted
          punches: "整体躯干、跪地的小腿动作幅度足够小").
  head    Each frame keeps its own drawing except the head (mannequin rows above `chin`, default 0.13, plus `pad` px each side),
          which is the base's head moved by the source head's own motion: the body sways as drawn, the face never changes.

Seams are feathered over `feather` px (default 2). A frame is aligned to the base by the shift (within 4 px) that best matches the
region it takes from the base.
"""
from __future__ import annotations

import json

import numpy as np
from PIL import Image
from scipy import ndimage

from .config import P
from .source import native_world, pose_world

FRAMES = P.out / "native_frames"
SPEC = P.run / "holds.json"


def _rgba(i):
    return np.asarray(Image.open(FRAMES / f"{i:04d}.png").convert("RGBA")).astype(np.float32)


def _shift(a, dx, dy):
    return np.roll(np.roll(a, dy, 0), dx, 1)


def _align(base, frame, region, reach=4):
    """The shift of `frame` that best matches `base` inside `region`, by alpha and color."""
    best, score = (0, 0), float("inf")
    rows = np.nonzero(region.any(1))[0]
    if not len(rows):
        return best
    top, bottom = max(int(rows.min()) - reach, 0), int(rows.max()) + reach + 1
    b = base[top:bottom]
    r = region[top:bottom]
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            f = _shift(frame, dx, dy)[top:bottom]
            solid = r & ((b[..., 3] > 128) | (f[..., 3] > 128))
            if not solid.any():
                continue
            cost = (np.abs(b - f).max(2) * solid).sum() / solid.sum() + 0.5 * (abs(dx) + abs(dy))
            if cost < score:
                best, score = (dx, dy), cost
    return best


def _own_mask(group, i, base_rgba):
    mode = group["mode"]
    side = P.canvas
    if mode == "feet":
        rows = np.nonzero((base_rgba[..., 3] > 128).any(1))[0]
        line = int(rows.max()) + 1 - group.get("ankle", 12)
        own = np.zeros((side, side), bool)
        own[:line] = True
        return own
    if mode == "loose":
        body = np.asarray(pose_world(group["base"]))[..., 3] > 0
        own = ~ndimage.binary_dilation(body, iterations=group.get("body_grow", 3))
        if "head_lock" in group:
            rows = np.nonzero(body.any(1))[0]
            chin = int(rows.min() + group.get("chin", 0.13) * (rows.max() - rows.min()))
            head = body.copy()
            head[chin:] = False
            own &= ~ndimage.binary_dilation(head, iterations=group["head_lock"])
        if "free_below" in group:
            # Below this fraction of the mannequin's height every frame is its own: a tail that hangs over the legs must come whole
            # from one drawing, or the mannequin edge cuts it in two (Gemini buff: "尾巴好像是被切帧的").
            rows = np.nonzero(body.any(1))[0]
            line = int(rows.min() + group["free_below"] * (rows.max() - rows.min()))
            own[line:] = True
        return own
    if mode == "head":
        # Her own drawing everywhere but the head, which is the base's head moved as the source's head moves. Separately drawn
        # cells give a different head each time: "第五帧的头部是对的，6789的头扁扁的" (Gemini fighting stance).
        body = np.asarray(pose_world(group["base"]))[..., 3] > 0
        rows = np.nonzero(body.any(1))[0]
        chin = int(rows.min() + group.get("chin", 0.13) * (rows.max() - rows.min()))
        cols = np.nonzero(body[rows.min():chin].any(0))[0]
        head = np.zeros_like(body)
        pad = group.get("pad", 10)
        head[:chin, max(cols.min() - pad, 0):cols.max() + pad + 1] = True
        return ~head
    if mode == "diff":
        from .hands import sprite_hands
        frame = _rgba(i)
        dx, dy = _align(base_rgba, frame, base_rgba[..., 3] > 0)
        frame = _shift(frame, dx, dy)
        solid = (base_rgba[..., 3] > 128) | (frame[..., 3] > 128)
        differs = solid & ((np.abs(base_rgba - frame).max(2) > group.get("threshold", 48)))
        differs = ndimage.binary_opening(differs, iterations=1)
        labels, count = ndimage.label(ndimage.binary_dilation(differs, iterations=2))
        ys, xs = np.mgrid[0:side, 0:side]
        near = np.zeros((side, side), bool)
        for hx, hy, *_ in list(sprite_hands(i)) + list(sprite_hands(group["base"])):
            near |= (xs - hx) ** 2 + (ys - hy) ** 2 <= group.get("reach", 20) ** 2
        keep = np.unique(labels[near & (labels > 0)])
        own = np.isin(labels, keep) & (labels > 0)
        return ndimage.binary_dilation(own, iterations=group.get("grow", 2))
    if mode == "source":
        # With a mannequin, only the body's changes count: a braid or whip swinging in the source would free her own hair there,
        # pasting loose fragments of it (Gemini mounted punches).
        look = pose_world if P.pose_ref else native_world
        a, b = np.asarray(look(group["base"]), np.int32), np.asarray(look(i), np.int32)
        changed = (np.abs(a - b).max(2) > 24) & ((a[..., 3] > 0) | (b[..., 3] > 0))
        changed = ndimage.binary_opening(changed, iterations=1)
        return ndimage.binary_dilation(changed, iterations=group.get("grow", 6))
    raise SystemExit(f"holds.json: unknown mode {mode}")


def apply():
    if not SPEC.exists():
        return
    for name, group in json.loads(SPEC.read_text("utf-8")).items():
        base = _rgba(group["base"])
        report = []
        for i in group["frames"]:
            if i == group["base"]:
                continue
            frame = _rgba(i)
            own = _own_mask(group, i, base)
            if group["mode"] == "head":
                # The head follows the source's head, so the frame stays where it was drawn and the base head moves.
                a, b = np.asarray(pose_world(group["base"]))[..., 3] > 0, np.asarray(pose_world(i))[..., 3] > 0
                rows = np.nonzero(a.any(1))[0]
                band = slice(rows.min(), rows.min() + int(group.get("chin", 0.13) * (rows.max() - rows.min())))
                ya, xa = np.nonzero(a[band]); yb, xb = np.nonzero(b[band])
                hx, hy = int(round(xb.mean() - xa.mean())), int(round(yb.mean() - ya.mean()))
                moved = _shift(base, hx, hy)
                own = ~_shift(~own, hx, hy)
                dx, dy = 0, 0
                head_src = moved
            elif group.get("follow"):
                # The base body moves as the source's body does, above the ankles; the frame is placed on that moved base.
                a, b = np.asarray(pose_world(group["base"]))[..., 3] > 0, np.asarray(pose_world(i))[..., 3] > 0
                rows = np.nonzero((base[..., 3] > 128).any(1))[0]
                line = int(rows.max()) + 1 - group.get("ankle", 12)
                best, score = (0, 0), None
                for sy in range(-4, 5):
                    for sx in range(-4, 5):
                        cost = (_shift(a, sx, sy)[:line] ^ b[:line]).sum()
                        if score is None or cost < score:
                            best, score = (sx, sy), cost
                head_src = base.copy()
                head_src[:line] = _shift(base, *best)[:line]
                own[:line] = _shift(own, *best)[:line]
                dx, dy = _align(head_src, frame, ~own & (head_src[..., 3] > 0))
                frame = _shift(frame, dx, dy)
                print("hold", name, "frame", i, "body follows source by", best, flush=True)
            else:
                head_src = base
                # Align on what comes from the base, so the seam meets.
                dx, dy = _align(base, frame, ~own & (base[..., 3] > 0))
                frame = _shift(frame, dx, dy)
            feather = group.get("feather", 2)
            weight = ndimage.gaussian_filter(own.astype(np.float32), feather) if feather else own.astype(np.float32)
            weight = np.clip(weight, 0, 1)[..., None]
            # Premultiplied blend, so a seam over transparency does not darken.
            pa, pb = head_src.copy(), frame.copy()
            pa[..., :3] *= pa[..., 3:] / 255
            pb[..., :3] *= pb[..., 3:] / 255
            out = pa * (1 - weight) + pb * weight
            alpha = np.maximum(out[..., 3:], 1e-3)
            out[..., :3] = np.where(out[..., 3:] > 0.5, out[..., :3] * 255 / alpha, 0)
            out[..., 3] = np.where(out[..., 3] > 127, 255, 0)  # sprites are binary alpha
            # Pieces cut loose at a seam (a charm, an ahoge tip from another drawing) float as specks: drop the small islands.
            labels, count = ndimage.label(out[..., 3] > 0, structure=np.ones((3, 3)))
            if count > 1:
                sizes = ndimage.sum(np.ones_like(labels), labels, range(1, count + 1))
                out[..., 3][np.isin(labels, 1 + np.nonzero(sizes < group.get("speck", 40))[0])] = 0
            Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA").save(FRAMES / f"{i:04d}.png")
            report.append((i, (dx, dy), round(float(own.mean()), 3)))
        print("hold", name, group["mode"], "base", group["base"], "frame, shift, own share:", report, flush=True)
