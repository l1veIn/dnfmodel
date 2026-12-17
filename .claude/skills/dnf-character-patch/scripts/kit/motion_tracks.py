"""Measured motion of the original sprite and of a new drawing: where the head, the torso and each foot are, frame by frame.

Two sources, never mixed up in a report:

    layers     the original, read layer by layer from the game client (kit/source.py): the face layer's box centre stands for
               the head, the upper coat layer's for the torso, the shoe layers split into feet by connected pieces. Hair, skirts
               and coat tails are never used as head or feet. Confidence "high".
    image      one RGBA picture (a new drawing, or the original composite when no client is there): feet from the lowest band of
               the figure, head and torso by matching a patch of the group's first frame (relative motion only). Confidence
               "medium" for feet, "low" for head and torso unless the agent marked points (design/<id>/motion/points.json).

Coordinates are the 500x500 world canvas, x to the right, y down. Feet are listed by screen side (left to right on screen),
not by the character's left or right foot, and shoe layer a/b is not a foot: one layer can hold both feet.

The analysis of the original depends only on the class skeleton and the client files, so it is cached per skeleton in
<workspace>/kb/motion/ and shared by every character of that class; a new client (other file sizes or dates) or a new
analysis version recomputes it, frame by frame only where needed. Nothing here draws, moves or writes a frame.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

VERSION = 1          # bump when a measurement changes meaning: every cache entry is recomputed
ALPHA = 1            # a layer pixel counts from this alpha on (the box centre of what the layer draws)
FIGURE = 128         # a pixel of a single-layer picture counts as figure from this alpha on


# ---------------------------------------------------------------- pure measurements


def box(alpha, threshold=ALPHA):
    ys, xs = np.nonzero(np.asarray(alpha) >= threshold)
    if not len(xs):
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def centre(b):
    return None if b is None else [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]


def feet_from_mask(mask, band=None, min_area=6):
    """Foot pieces of a mask holding only feet (shoe layers) or the lowest band of a figure: [{x, bottom, top, left, right}]
    sorted by screen x. bottom is the lowest pixel row (inclusive). Pieces closer than 3 px are one foot."""
    from scipy import ndimage
    m = np.asarray(mask, bool)
    if band is not None:
        cut = np.zeros_like(m)
        cut[band[0]:band[1]] = m[band[0]:band[1]]
        m = cut
    if not m.any():
        return []
    labels, count = ndimage.label(ndimage.binary_dilation(m, iterations=1), structure=np.ones((3, 3)))
    labels = labels * m
    out = []
    for k, sl in enumerate(ndimage.find_objects(labels), 1):
        if sl is None:
            continue
        piece = labels[sl] == k
        if piece.sum() < min_area:
            continue
        ys, xs = np.nonzero(piece)
        out.append(dict(x=round(float(sl[1].start + xs.mean()), 1), bottom=int(sl[0].start + ys.max()),
                        top=int(sl[0].start + ys.min()), left=int(sl[1].start + xs.min()), right=int(sl[1].start + xs.max())))
    out.sort(key=lambda f: f["x"])
    return out


def figure_feet(alpha, threshold=FIGURE):
    """Feet of a single-layer figure: pieces of its lowest band (an eighth of its height, at least 6 px). A long skirt or
    coat that reaches as low as the shoes joins them, which the caller sees as one wide piece (confidence goes down)."""
    a = np.asarray(alpha) >= threshold
    b = box(a, 1)
    if b is None:
        return [], None
    height = b[3] - b[1]
    band = max(6, height // 8)
    return feet_from_mask(a, (b[3] - band, b[3])), b


def match_offset(reference, image, region, search=10, centre=(0, 0), penalty=0.5):
    """Best (dx, dy) moving `region` (x0, y0, x1, y1) of `reference` onto `image` (alpha-weighted absolute difference over
    RGBA, within +-search px), and the matching cost. Used for relative head and torso motion of a drawing."""
    ref = np.asarray(reference, np.float32)
    img = np.asarray(image, np.float32)
    x0, y0, x1, y1 = region
    patch = ref[y0:y1, x0:x1]
    if patch.size == 0 or patch[..., 3].max() < FIGURE:
        return None, None
    weight = (patch[..., 3] >= FIGURE).astype(np.float32)
    best = (None, None)
    h, w = img.shape[:2]
    cx, cy = centre
    for dy in range(cy - search, cy + search + 1):
        for dx in range(cx - search, cx + search + 1):
            ax0, ay0, ax1, ay1 = x0 + dx, y0 + dy, x1 + dx, y1 + dy
            if ax0 < 0 or ay0 < 0 or ax1 > w or ay1 > h:
                continue
            cand = img[ay0:ay1, ax0:ax1]
            cand_w = (cand[..., 3] >= FIGURE).astype(np.float32)
            union = np.maximum(weight, cand_w).sum()
            if not union:
                continue
            cost = float((np.abs(cand - patch).sum(2) * np.maximum(weight, cand_w)).sum() / union) \
                + penalty * (abs(dx - cx) + abs(dy - cy))
            if best[1] is None or cost < best[1]:
                best = ((dx, dy), cost)
    return best


def image_regions(alpha):
    """Head and torso bands of a standing figure picture for match_offset: the top sixth and the band from a fifth to two
    fifths of its height, inside the figure's box. Rough on purpose: only their motion is compared."""
    b = box(np.asarray(alpha) >= FIGURE, 1)
    if b is None:
        return None
    h = b[3] - b[1]
    return dict(head=[b[0], b[1], b[2], b[1] + max(8, h // 6)],
                torso=[b[0], b[1] + h // 5, b[2], b[1] + 2 * h // 5], box=b)


HALF = dict(head=9, torso=11)   # half size of the matched patch around a prior point


def image_track(images, points=None, priors=None):
    """Measurements of single-layer pictures of one action, in order: per frame feet, bottom, box, and head and torso offsets
    relative to the first frame (None where the match failed). points: {index: {"head": [x, y], "feet": [[x, y], ...]}} the
    agent marked, which win over estimates.

    priors: {"head": [[x, y] per frame], "torso": [...]} where the original's face and upper coat are in each frame. The new
    drawing is imported onto the original's pose, so its face is near there: a small patch of the first new frame at the
    original face is followed through the group, searched around each frame's original face. This follows the face, not a
    ponytail or a hat that the top of the figure would give; without priors the top band is used (low confidence)."""
    points = points or {}
    priors = priors or {}
    rows, first, regions = [], None, None
    for k, im in enumerate(images):
        rgba = np.asarray(im.convert("RGBA"))
        feet, b = figure_feet(rgba[..., 3])
        row = dict(box=b, feet=feet, bottom=None if b is None else b[3] - 1, head=None, torso=None, head_at=None, torso_at=None,
                   source=dict(feet="image", head="prior" if priors.get("head") else "image",
                               torso="prior" if priors.get("torso") else "image"))
        if first is None and b is not None:
            first, regions = rgba, image_regions(rgba[..., 3])
            for part in ("head", "torso"):
                p = (priors.get(part) or [None])[0]
                if p:
                    x, y, h = int(round(p[0])), int(round(p[1])), HALF[part]
                    regions[part] = [x - h, y - h, x + h + 1, y + h + 1]
            row["head"], row["torso"] = [0, 0], [0, 0]
        elif regions:
            for part in ("head", "torso"):
                track = priors.get(part)
                centre = (0, 0)
                if track and track[0] and k < len(track) and track[k]:
                    centre = (int(round(track[k][0] - track[0][0])), int(round(track[k][1] - track[0][1])))
                offset, _ = match_offset(first, rgba, regions[part], search=8 if track else 10, centre=centre,
                                         penalty=0.15 if track else 0.5)
                row[part] = None if offset is None else list(offset)
        if regions:
            for part in ("head", "torso"):
                if row[part] is not None:
                    r = regions[part]
                    row[part + "_at"] = [(r[0] + r[2]) / 2 + row[part][0], (r[1] + r[3]) / 2 + row[part][1]]
        mark = points.get(k) or points.get(str(k)) or {}
        if mark.get("head") and regions:
            anchor = points.get(0) or points.get("0") or {}
            if anchor.get("head"):
                row["head"] = [mark["head"][0] - anchor["head"][0], mark["head"][1] - anchor["head"][1]]
                row["source"]["head"] = "agent"
        if mark.get("feet"):
            row["feet"] = [dict(x=float(x), bottom=int(y), top=int(y), left=int(x), right=int(x)) for x, y in mark["feet"]]
            row["source"]["feet"] = "agent"
        rows.append(row)
    return rows


# ---------------------------------------------------------------- the original, from the client's layers


def fingerprint(P, game):
    """What the original analysis depends on: the skeleton and the client files it reads (name, size, modification time)."""
    parts = sorted({layer.split("/")[0] for layer in P.order} | {"shoes", "face", "coat"})
    files = [f"{P.pack}_avatar_{p}.NPK" for p in parts]
    if P.weapon:
        files.append(f"{P.pack}_weapon_{P.weapon['kind']}.NPK")
    stats = []
    for name in files:
        path = Path(game) / name
        st = path.stat() if path.is_file() else None
        stats.append([name, st.st_size if st else None, st.st_mtime_ns if st else None])
    text = json.dumps(dict(version=VERSION, pack=P.pack, prefix=P.prefix, frames=P.frames, order=list(P.order), files=stats))
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def skeleton_key(P):
    return f"{P.cls}_{P.equipment}_{P.body.split('/')[-1].split('_')[0]}_{P.frames}"


def _torso_layer(P, source, standing):
    """The upper coat layer: of the coat layers, the one drawn highest on the standing frames (the front coat of a fighter,
    not the coat tail behind the legs)."""
    coats = [layer for layer in P.order if layer.startswith("coat/")]
    best = None
    for layer in coats:
        ys = []
        for i in standing:
            b = box(np.asarray(source.layer_world(layer, i))[..., 3])
            if b:
                ys.append((b[1] + b[3]) / 2)
        if ys and (best is None or np.median(ys) < best[1]):
            best = (layer, float(np.median(ys)))
    return best[0] if best else None


def measure_original(P, source, i, torso_layer):
    """One original frame from its layers."""
    face = None
    for layer in P.order:
        if layer.startswith("face/"):
            b = box(np.asarray(source.layer_world(layer, i))[..., 3])
            if b:
                face = b if face is None else [min(face[0], b[0]), min(face[1], b[1]), max(face[2], b[2]), max(face[3], b[3])]
    torso = box(np.asarray(source.layer_world(torso_layer, i))[..., 3]) if torso_layer else None
    shoes = np.zeros((P.canvas, P.canvas), bool)
    for layer in P.order:
        if layer.startswith("shoes/"):
            shoes |= np.asarray(source.layer_world(layer, i))[..., 3] >= ALPHA
    body = np.zeros((P.canvas, P.canvas), bool)
    for layer in P.order:
        body |= np.asarray(source.layer_world(layer, i))[..., 3] >= ALPHA
    feet = feet_from_mask(shoes)
    return dict(face=centre(face), face_box=face, torso=centre(torso), torso_box=torso, feet=feet,
                shoe_bottom=max((f["bottom"] for f in feet), default=None), box=box(body, 1),
                source=dict(face="layers", torso=torso_layer and "layers", feet="layers"))


def original_tracks(P, source, game, cache_dir, frames=None, log=None):
    """{slot: measurement} for these frames (all by default), from the cache when it still matches the client."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{skeleton_key(P)}.json"
    fp = fingerprint(P, game)
    data = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text("utf-8"))
        except ValueError:
            data = {}
    if data.get("fingerprint") != fp or data.get("version") != VERSION:
        data = dict(fingerprint=fp, version=VERSION, skeleton=skeleton_key(P), frames={})
    wanted = list(range(P.frames)) if frames is None else list(frames)
    todo = [i for i in wanted if str(i) not in data["frames"]]
    if todo:
        if "torso_layer" not in data:
            data["torso_layer"] = _torso_layer(P, source, range(P.standing[0], P.standing[1] + 1))
        for i in todo:
            data["frames"][str(i)] = measure_original(P, source, i, data["torso_layer"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        tmp.replace(path)
        if log:
            log(f"原版动作数据：新算 {len(todo)} 帧，复用 {len(wanted) - len(todo)} 帧（{path.name}）")
    return {i: data["frames"][str(i)] for i in wanted}, dict(path=str(path), fingerprint=fp, torso_layer=data.get("torso_layer"),
                                                             computed=len(todo), reused=len(wanted) - len(todo))
