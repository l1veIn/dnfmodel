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

Body parts of the original (measure_original()["parts"], version 2). The client has no skeleton: no value here is a real
joint. Every value says where it came from, and the readers keep these apart:

    layer_centre   the box or centre of one named layer (face layer = head, upper coat = torso, weapon layers = weapon).
    contour_proxy  read off a layer's outline: top edge of the upper coat (neck and shoulders), top edge of the lower garment
                   (waist and hips), shoe-layer ends (soles), skin-layer arm ends and weapon/skin contact (hands), the line
                   from hips to head (lean). Near the joint, not on it.
    template       taken from a checked table shipped with the tool (a class preset), not measured here.
    agent          a point the agent read off the picture.
    unknown        nothing reliable in this frame (layer hidden or not drawn): never a pass, never a zero.

with a confidence (high / medium / low / none) and "joint": false. Feet and hands are listed by screen side (left to right),
never as the character's left or right.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import numpy as np

VERSION = 3          # bump when a measurement changes meaning: every cache entry is recomputed (2: body parts, composite
                     # hash; 3: torso layer drawn in nearly every frame, face fallback for classes without a base face)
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


def _drawn_share(source, layer, frames):
    """Share of the frames in which a layer draws anything, from the IMG index (no decoding). None if the reader can't say."""
    get = getattr(source, "archive", None)
    if get is None:
        return None
    try:
        img = get(layer)
        return sum(1 for i in range(frames) if i < img.count and img.resolve(i)["width"] > 1) / max(1, frames)
    except (OSError, KeyError, ValueError, IndexError):
        return None


def _torso_layer(P, source, standing):
    """The upper coat layer: of the coat layers drawn in (nearly) every frame, the one drawn highest on the standing frames
    (the front coat of a fighter, not the coat tail behind the legs). A collar or sleeve layer that many frames leave out
    (gunblader and priest coat c) would leave the torso unknown there."""
    coats = [layer for layer in P.order if layer.startswith("coat/")]
    shares = {layer: _drawn_share(source, layer, P.frames) for layer in coats}
    known = [v for v in shares.values() if v is not None]
    if known:
        top = max(known)
        coats = [layer for layer in coats if shares[layer] is None or shares[layer] >= 0.9 * top]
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


def head_layers(P, game, tries=12):
    """Face layers to read the head from when the base costume has no face layer in P.order (archer, knight, imperial knight
    have no face 0000; demonic lancer, male fighter, thief and female priest only a face1 0000 that most frames leave empty):
    of the class's complete face layers (all frames, all letters of one code), the code drawn in the most frames, the lowest
    code on a tie. Faces of all costumes sit on the same head, so the box centre still follows the head."""
    if any(layer.startswith("face/") for layer in P.order):
        return []
    path = Path(game) / f"{P.pack}_avatar_face.NPK"
    if not path.is_file():
        return []
    from dnf_resources import ImgArchive, read_npk
    short = P.body.split("/")[-1].split("_")[0]
    found = {}
    for r in read_npk(path):
        name = r["path"].rsplit("/", 1)[1]
        m = re.fullmatch(rf"{short}_face(\d+)([a-z])\.img", name)
        if m and (r.get("frame_count") or 0) >= P.frames and r["path"] == P.prefix + "face/" + name:
            found.setdefault(int(m[1]), []).append(r)
    best = None
    with path.open("rb") as stream:
        for code in sorted(found)[:tries]:
            drawn = np.zeros(P.frames, bool)
            for r in found[code]:
                stream.seek(r["offset"])
                img = ImgArchive(stream.read(r["length"]))
                drawn |= np.array([i < img.count and img.resolve(i)["width"] > 1 for i in range(P.frames)])
            share = float(drawn.mean())
            if best is None or share > best[0]:
                best = (share, code)
    if not best or best[0] == 0:
        return []
    return sorted("face/" + r["path"].rsplit("/", 1)[1][:-4] for r in found[best[1]])


SOURCES = ("layer_centre", "contour_proxy", "template", "agent", "unknown")
FIST = "weapon_center"     # patch.json hand_detect of fist weapons: the piece drawn over the fist is the hand
SAME_HAND = 14             # px: two weapon contacts closer than this are one hand (kit/hands.py)
ARM_HALF_WIDTH = 4         # px: skin thinner than this is an arm (kit/hands.py)
EDGE_ROWS = 3              # rows of a layer's top edge read as the neck line or the waistband


def part(value, source, confidence, method, **extra):
    """One measured body part: value plus where it came from. joint is always False: the client has no skeleton."""
    assert source in SOURCES
    return dict(value=value, source=source, confidence=confidence, method=method, joint=False, visible=value is not None,
                **extra)


def unknown(why):
    return part(None, "unknown", "none", why)


def _top_edge(mask):
    """[x, y] of a mask's top edge: the mean x of its first EDGE_ROWS rows, and the top row; and the width a few rows down."""
    rows = np.nonzero(mask.any(1))[0]
    if not len(rows):
        return None, None
    top = int(rows[0])
    xs = np.nonzero(mask[top:top + EDGE_ROWS].any(0))[0]
    lower = mask[min(top + 6, mask.shape[0] - 1)]
    span = np.nonzero(lower)[0]
    return [round(float(xs.mean()), 1), top], (int(span.max() - span.min() + 1) if len(span) else None)


def _soles(shoes, feet):
    """Per foot piece: the lowest rows' left and right ends (screen sides). Which end is toe or heel depends on facing."""
    out = []
    for f in feet:
        band = shoes[max(0, f["bottom"] - 2):f["bottom"] + 1, f["left"]:f["right"] + 1]
        xs = np.nonzero(band.any(0))[0]
        if not len(xs):
            continue
        out.append(dict(x=f["x"], bottom=f["bottom"], top=f["top"], sole=[int(f["left"] + xs.min()), int(f["left"] + xs.max())],
                        width=f["right"] - f["left"] + 1))
    return out


def _weapon_axis(mask):
    ys, xs = np.nonzero(mask)
    if len(xs) < 3:
        return None
    pts = np.stack([xs, ys], 1).astype(np.float64)
    pts -= pts.mean(0)
    axis = np.linalg.svd(pts, full_matrices=False)[2][0]
    angle = float(np.degrees(np.arctan2(axis[1], axis[0])))
    return round((angle + 90) % 180 - 90, 1)  # -90..90, 0 = horizontal on screen


def _weapon_hands(P, skin, pieces_masks, shoes):
    """Hands holding the weapon: pieces of the weapon layers that touch the skin layer. A fist weapon's own centre is the fist
    (kit/hands.py: 3.5 px from hand-marked fists); for other weapons the contact patch's centre, near the grip."""
    from scipy import ndimage
    fist = getattr(P, "hand_detect", None) == FIST
    found = []
    for mask in pieces_masks:
        labels, count = ndimage.label(mask, structure=np.ones((3, 3)))
        for k in range(1, count + 1):
            piece = labels == k
            n = int(piece.sum())
            if n < 20:
                continue
            near = ndimage.binary_dilation(piece, iterations=2) & skin & ~shoes
            if near.sum() < (1 if fist else 6):
                continue
            ys, xs = np.nonzero(piece if fist else near)
            found.append([float(xs.mean()), float(ys.mean()), n])
    merged = []
    for x, y, n in found:
        for m in merged:
            if (x - m[0]) ** 2 + (y - m[1]) ** 2 < SAME_HAND ** 2:
                m[0], m[1], m[2] = (m[0] * m[2] + x * n) / (m[2] + n), (m[1] * m[2] + y * n) / (m[2] + n), m[2] + n
                break
        else:
            merged.append([x, y, n])
    merged.sort(key=lambda m: m[0])
    return [[round(m[0], 1), round(m[1], 1)] for m in merged], fist


def _arm_ends(skin, shoes, centre_xy):
    """Thin parts of the skin layer (arms; shins near a shoe are removed) and, per piece, the pixel farthest from the torso:
    where a hand is when nothing covers it. A candidate only: a raised knee or loose hair can be thin too."""
    from scipy import ndimage
    thick = ndimage.binary_opening(skin, iterations=ARM_HALF_WIDTH)
    arms = skin & ~ndimage.binary_dilation(thick, iterations=2) & ~ndimage.binary_dilation(shoes, iterations=6)
    labels, count = ndimage.label(arms, structure=np.ones((3, 3)))
    if not count or centre_xy is None:
        return []
    sizes = ndimage.sum(arms, labels, range(1, count + 1))
    out = []
    for k in np.argsort(sizes)[::-1][:2]:
        if sizes[k] < 15:
            continue
        ys, xs = np.nonzero(labels == k + 1)
        d = (xs - centre_xy[0]) ** 2 + (ys - centre_xy[1]) ** 2
        j = int(np.argmax(d))
        out.append([int(xs[j]), int(ys[j])])
    out.sort(key=lambda p: p[0])
    return out


def measure_parts(P, alphas, weapon, face, torso_box, torso_layer, shoes, feet, body_box):
    """Body parts of one original frame from its layers' alpha masks (see the module docstring for the sources)."""
    parts = {}
    parts["head"] = part(centre(face), "layer_centre", "high", "脸层外框中心（头部代理，不是头骨中心）") if face \
        else unknown("这一帧没有画脸层（转身、遮挡或特写）")
    torso = alphas.get(torso_layer) if torso_layer else None
    if torso is not None and torso.any():
        parts["torso"] = part(centre(torso_box), "layer_centre", "high", f"上衣层 {torso_layer} 外框中心（躯干代理）")
        neck, span = _top_edge(torso)
        parts["neck_shoulder"] = part(neck, "contour_proxy", "medium", "上衣层上沿（颈肩代理；领口和披肩会改变它）",
                                      span=span)
    else:
        parts["torso"] = unknown("这一帧没有上衣层")
        parts["neck_shoulder"] = unknown("这一帧没有上衣层")
    lower = np.zeros((P.canvas, P.canvas), bool)
    for layer, a in alphas.items():
        if layer.startswith("pants/"):
            lower |= a
    if lower.any():
        hip, span = _top_edge(lower)
        torso_y = centre(torso_box)[1] if torso_box else None
        conf = "medium" if torso_y is None or hip[1] > torso_y else "low"  # a waistband above the chest is not the waist
        parts["hip"] = part(hip, "contour_proxy", conf, "下装层上沿（腰髋代理；高腰裙、连衣裙会偏高）", span=span)
    else:
        parts["hip"] = unknown("这一帧没有下装层（裙装可能画在上衣层）")
    soles = _soles(shoes, feet)
    parts["feet"] = part(soles or None, "contour_proxy", "high" if soles else "none",
                         "鞋层连通块：底边 y 和最低几行的左右端（按画面左右；脚尖脚跟取决于朝向，未判定）") if soles \
        else unknown("这一帧没有画鞋层（腾空遮挡或特写）")
    skin = alphas.get(P.body)
    skin = skin if skin is not None else np.zeros((P.canvas, P.canvas), bool)
    if weapon["masks"]:
        union = np.zeros((P.canvas, P.canvas), bool)
        for m in weapon["masks"]:
            union |= m
        if union.any():
            b = box(union, 1)
            parts["weapon"] = part(dict(centre=centre(b), box=b, axis_deg=_weapon_axis(union), area=int(union.sum())),
                                   "layer_centre", "high", f"武器层 {weapon['kind']} 外框（{'、'.join(weapon['layers'])}）")
            hands, fist = _weapon_hands(P, skin, weapon["masks"], shoes)
            parts["grips"] = part(hands or None, "contour_proxy", ("medium" if fist else "low") if hands else "none",
                                  ("拳套类武器块的中心（贴着皮肤层）" if fist else "武器块与皮肤层的接触中心") +
                                  "；按画面左右列出，不代表左右手") if hands else unknown("武器没有碰到皮肤层：这一帧可能没握住，或手被挡住")
        else:
            parts["weapon"] = unknown("这一帧没有画武器层")
            parts["grips"] = unknown("这一帧没有画武器层")
    else:
        parts["weapon"] = unknown(weapon.get("why") or "没有选装备")
        parts["grips"] = unknown(weapon.get("why") or "没有选装备")
    ends = _arm_ends(skin, shoes, centre(torso_box) or centre(body_box))
    parts["hands"] = part(ends or None, "contour_proxy", "low" if ends else "none",
                          "皮肤层细长部分（手臂）离躯干最远的点：只是候选，抬膝和散发也可能被算进来") if ends \
        else unknown("皮肤层上找不到手臂末端（手臂贴身或被挡）")
    base = parts["hip"]["value"] if parts["hip"]["visible"] else None
    if base is None and soles:
        base = [float(np.mean([s["x"] for s in soles])), max(s["bottom"] for s in soles)]
    if face and base is not None:
        head = centre(face)
        angle = float(np.degrees(np.arctan2(head[0] - base[0], base[1] - head[1])))
        parts["lean"] = part(round(angle, 1), "contour_proxy", "medium" if parts["hip"]["visible"] else "low",
                             ("下装上沿" if parts["hip"]["visible"] else "鞋底中点") + "到脸层中心的连线与竖直方向的夹角（度，正=上身偏向画面右）")
    else:
        parts["lean"] = unknown("缺脸层或腰脚位置，算不出倾斜")
    parts["size"] = part(dict(width=body_box[2] - body_box[0], height=body_box[3] - body_box[1]) if body_box else None,
                         "layer_centre", "high" if body_box else "none", "全部人物图层合起来的外框宽高（含头发、衣摆）") if body_box \
        else unknown("这一帧没有人物图层")
    return parts


def _weapon(P, source, i):
    """Weapon layer masks of this frame, or why there are none."""
    w = getattr(P, "weapon", None)
    if not w or not w.get("layers"):
        return dict(masks=[], why="没有选装备", kind=None, layers=[])
    world = getattr(source, "weapon_world", None)
    if world is None:
        return dict(masks=[], why="读不到武器层", kind=w.get("kind"), layers=w["layers"])
    masks = []
    try:
        for layer in w["layers"]:
            masks.append(np.asarray(world(i, layer))[..., 3] >= ALPHA)
    except (OSError, KeyError, ValueError, IndexError, NotImplementedError) as exc:
        return dict(masks=[], why=f"读不到武器层（{exc}）", kind=w.get("kind"), layers=w["layers"])
    return dict(masks=masks, kind=w.get("kind"), layers=list(w["layers"]))


def measure_original(P, source, i, torso_layer, head=()):
    """One original frame from its layers. Fields face/torso/feet/shoe_bottom/box/source are what scripts/dnfmodel/motion.py
    reads (unchanged since version 1); parts, areas and sha are the body parts above, per-layer pixel counts and the hash of
    the composited frame (the same pixels mean the same picture: repeated frames)."""
    images = {layer: np.asarray(source.layer_world(layer, i)) for layer in P.order}
    alphas = {layer: im[..., 3] >= ALPHA for layer, im in images.items()}
    face = None
    for layer in list(P.order) + [h for h in head if h not in images]:
        if layer not in images:
            images[layer] = np.asarray(source.layer_world(layer, i))
        if layer.startswith("face/"):
            b = box(images[layer][..., 3])
            if b:
                face = b if face is None else [min(face[0], b[0]), min(face[1], b[1]), max(face[2], b[2]), max(face[3], b[3])]
    if torso_layer and torso_layer not in images:
        images[torso_layer] = np.asarray(source.layer_world(torso_layer, i))
        alphas[torso_layer] = images[torso_layer][..., 3] >= ALPHA
    torso = box(images[torso_layer][..., 3]) if torso_layer else None
    shoes = np.zeros((P.canvas, P.canvas), bool)
    for layer in P.order:
        if layer.startswith("shoes/"):
            shoes |= alphas[layer]
    body = np.zeros((P.canvas, P.canvas), bool)
    for layer in P.order:
        body |= alphas[layer]
    feet = feet_from_mask(shoes)
    body_box = box(body, 1)
    weapon = _weapon(P, source, i)
    parts = measure_parts(P, alphas, weapon, face, torso, torso_layer, shoes, feet, body_box)
    if face and head:
        parts["head"].update(confidence="medium", method=f"脸层 {'、'.join(head)} 外框中心（基础外观没有 0000 号脸层，用这个职业编号最小的完整脸层；头部代理）")
    from PIL import Image
    world = Image.new("RGBA", (P.canvas, P.canvas))
    for layer in P.order:  # head-only face layers are measured, not drawn
        world.alpha_composite(Image.fromarray(images[layer], "RGBA") if images[layer].dtype == np.uint8
                              else Image.fromarray(images[layer].astype(np.uint8), "RGBA"))
    areas = {layer: int(a.sum()) for layer, a in alphas.items()}
    for h in head:
        areas[h] = int((images[h][..., 3] >= ALPHA).sum())
    if weapon["masks"]:
        areas["weapon"] = int(sum(int(m.sum()) for m in weapon["masks"]))
    return dict(face=centre(face), face_box=face, torso=centre(torso), torso_box=torso, feet=feet,
                shoe_bottom=max((f["bottom"] for f in feet), default=None), box=body_box,
                source=dict(face="layers", torso=torso_layer and "layers", feet="layers"),
                parts=parts, areas=areas, sha=hashlib.sha1(world.tobytes()).hexdigest()[:16])


def read_cache(path):
    """The cache as a dict, or {} (recompute) when it is missing, cut, or not the cache's shape (null, a list, frames that
    are not a dict): a broken cache is computed again, never taken for "no client"."""
    try:
        data = json.loads(Path(path).read_text("utf-8")) if Path(path).is_file() else {}
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("frames", {}), dict):
        return {}
    return data


def original_tracks(P, source, game, cache_dir, frames=None, log=None):
    """{slot: measurement} for these frames (all by default), from the cache when it still matches the client."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{skeleton_key(P)}.json"
    fp = fingerprint(P, game)
    data = read_cache(path)
    if data.get("fingerprint") != fp or data.get("version") != VERSION:
        data = dict(fingerprint=fp, version=VERSION, skeleton=skeleton_key(P), frames={})
    wanted = list(range(P.frames)) if frames is None else list(frames)
    todo = [i for i in wanted if str(i) not in data["frames"]]
    if todo:
        if "torso_layer" not in data:
            data["torso_layer"] = _torso_layer(P, source, range(P.standing[0], P.standing[1] + 1))
        if "head_layers" not in data:
            try:
                data["head_layers"] = head_layers(P, game)
            except (OSError, ValueError):
                data["head_layers"] = []
        for i in todo:
            data["frames"][str(i)] = measure_original(P, source, i, data["torso_layer"], data["head_layers"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        tmp.replace(path)
        if log:
            log(f"原版动作数据：新算 {len(todo)} 帧，复用 {len(wanted) - len(todo)} 帧（{path.name}）")
    return {i: data["frames"][str(i)] for i in wanted}, dict(path=str(path), fingerprint=fp, torso_layer=data.get("torso_layer"),
                                                             head_layers=data.get("head_layers") or [],
                                                             computed=len(todo), reused=len(wanted) - len(todo))
