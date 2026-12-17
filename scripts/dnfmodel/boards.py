"""Review boards: one dense picture per question, so the agent judges a whole action in one look.

    dnfmodel boards <project> --clip 名字 [--kind faces|feet|hands|tracks|seam|near|diff|all] [--frames 19,20] [--before 快照]
                    [--weapon 装备id|名字|all]

    faces   every face of the action side by side, cut where the original's face is (original above, new below; the first
            column is the confirmed sample's face when there is one)
    feet    the sole line of every frame drawn on one picture: original, new, and both together, with the ground line
    hands   each hand (grip point or class hand point) of every frame enlarged, original above new, with the weapon when the
            game client is there to draw it; --weapon draws the workbench's own equipment overlay instead (one hands board
            per equipment with all), for every frame, warned or not
    tracks  line charts of head, torso, feet (and hands or arm reach) frame by frame, original dashed grey, new in colour
    seam    the last two and first two frames of a loop and what changes from the last back to the first
    near    the frames of a finding with their neighbours, original, new and what changed from the previous frame
    diff    before and after a change (a snapshot), with the changed pixels marked

Each command prints the PNG paths and a short checklist for the agent: what to look at, how to judge, which command records
the judgement. Boards only read frames; nothing here moves, redraws or writes a frame. Labels on the pictures are ASCII
(#frame numbers, orig/new) so they render without a CJK font; the words are in the checklist.
"""
from __future__ import annotations

import colorsys
import re

import numpy as np
from PIL import Image, ImageDraw

from .common import UserError, emit, env, out_dir, read_json

KINDS = ("faces", "feet", "hands", "tracks", "seam", "near", "diff")
BG = (52, 58, 72, 255)
INK = (225, 228, 235, 255)
DIM = (150, 156, 170, 255)
MAX_W = 2400


def _folder(ctx):
    from .motion import folder
    return folder(ctx.design) / "boards"


def _arr(im):
    return np.asarray(im.convert("RGBA"))


def _window(images, pad=6):
    boxes = [im.getbbox() for im in images if im is not None and im.getbbox()]
    if not boxes:
        return None
    return [max(0, min(b[0] for b in boxes) - pad), max(0, min(b[1] for b in boxes) - pad),
            min(500, max(b[2] for b in boxes) + pad), min(500, max(b[3] for b in boxes) + pad)]


def _tile(im, box, zoom):
    w, h = box[2] - box[0], box[3] - box[1]
    out = Image.new("RGBA", (w * zoom, h * zoom), BG)
    if im is not None:
        out.alpha_composite(im.crop(tuple(box)).resize((w * zoom, h * zoom), Image.Resampling.NEAREST))
    return out


def _colour(k, n, light=0.62):
    r, g, b = colorsys.hls_to_rgb(k / max(1, n), light, 0.75)
    return (int(r * 255), int(g * 255), int(b * 255), 255)


def _save(board, ctx, g, kind, frames=None):
    folder = _folder(ctx)
    folder.mkdir(parents=True, exist_ok=True)
    first = (g["slots"][0] + 1) if g else min(frames or [0])
    suffix = ("_" + "-".join(map(str, frames[:6]))) if frames and kind in ("near", "faces", "diff") else ""
    path = folder / f"{first:04d}_{kind}{suffix}.png"
    board.convert("RGB").save(path)
    return env.rel(path)


def _zoom_for(cols, width, limit=MAX_W, most=6):
    return max(1, min(most, limit // max(1, cols * width)))


def _diff_tile(a, b, box, zoom):
    """What changed from a to b inside box: red = only in a, green = only in b, yellow = colour changed."""
    if a is None or b is None:
        return _tile(None, box, zoom)
    A, B = _arr(a)[box[1]:box[3], box[0]:box[2]], _arr(b)[box[1]:box[3], box[0]:box[2]]
    ma, mb = A[..., 3] >= 128, B[..., 3] >= 128
    out = np.zeros(A.shape, np.uint8)
    out[..., :3] = 60
    out[..., 3] = 255
    both = ma & mb
    grey = (B[..., :3].mean(2) * 0.35).astype(np.uint8)
    for c in range(3):
        out[..., c] = np.where(mb, grey + 40, out[..., c])
    changed = both & (np.abs(A[..., :3].astype(int) - B[..., :3].astype(int)).max(2) > 24)
    out[ma & ~mb] = (235, 70, 70, 255)
    out[mb & ~ma] = (80, 220, 110, 255)
    out[changed] = (240, 200, 60, 255)
    im = Image.fromarray(out, "RGBA")
    return im.resize((im.width * zoom, im.height * zoom), Image.Resampling.NEAREST)


def _grid(rows, labels, header, zoom_note=""):
    """rows: list of lists of tiles (same size per column); labels: row names; header: column texts."""
    cols = max(len(r) for r in rows)
    tw = max(t.width for r in rows for t in r)
    th = [max(t.height for t in r) for r in rows]
    left = 46
    board = Image.new("RGBA", (left + cols * (tw + 4), 16 + sum(h + 4 for h in th) + 14), BG)
    draw = ImageDraw.Draw(board)
    for c, text in enumerate(header):
        draw.text((left + c * (tw + 4) + 2, 2), text, fill=INK)
    y = 16
    for r, (row, label) in enumerate(zip(rows, labels)):
        draw.text((2, y + 2), label, fill=DIM)
        for c, t in enumerate(row):
            board.alpha_composite(t, (left + c * (tw + 4), y))
        y += th[r] + 4
    if zoom_note:
        draw.text((2, board.height - 13), zoom_note, fill=DIM)
    return board


# ---------------------------------------------------------------- the boards


def _face_centre(ctx, g, k, which):
    slot = g["slots"][k] if g else k
    if which == "orig":
        if ctx.orig_info["source"] == "layers":
            f = (ctx.orig_rows.get(slot) or {}).get("face")
            if f:
                return f
        row = (g["orig"] or [None] * len(g["slots"]))[k] if g and g.get("orig") else None
        if row and row.get("head_at"):
            return row["head_at"]
    else:
        row = g["new"][k] if g and g.get("new") else None
        if row and row.get("head_at"):
            return row["head_at"]
        if ctx.orig_info["source"] == "layers":
            f = (ctx.orig_rows.get(slot) or {}).get("face")
            if f:
                return f
    im = ctx.image("orig" if which == "orig" else "new", slot)
    b = im.getbbox() if im is not None else None
    return None if not b else [(b[0] + b[2]) / 2, b[1] + (b[3] - b[1]) * 0.1]


def _face_radius(ctx, slots):
    if ctx.orig_info["source"] == "layers":
        widths = [((ctx.orig_rows.get(s) or {}).get("face_box") or [0, 0, 0, 0]) for s in slots]
        w = max((b[2] - b[0]) for b in widths) if widths else 0
        if w:
            return max(12, int(w * 1.3))
    return 16


def board_faces(ctx, g, frames=None):
    slots = g["slots"] if g else [f - 1 for f in frames]
    r = _face_radius(ctx, slots)
    zoom = _zoom_for(len(slots) + 1, 2 * r + 1, most=5)
    from .motion import confirmed_sample
    sample, _ = confirmed_sample(ctx.design)
    sample = [s for s in sample if s in ctx.have]
    header, orig_row, new_row = [], [], []

    def crop(which, slot, centre):
        im = ctx.image(which, slot)
        if im is None or centre is None:
            return _tile(None, [0, 0, 2 * r + 1, 2 * r + 1], zoom)
        x, y = int(round(centre[0])), int(round(centre[1]))
        return _tile(im, [x - r, y - r, x + r + 1, y + r + 1], zoom)

    if sample:
        s0 = sample[0]
        sg = None
        for name, ss in ctx.groups.items():
            if s0 in ss:
                sg = ctx.group(name)
                break
        k0 = sg["slots"].index(s0) if sg else 0
        header.append(f"sample #{s0 + 1}")
        orig_row.append(crop("orig", s0, _face_centre(ctx, sg, k0, "orig") if sg else None))
        new_row.append(crop("new", s0, _face_centre(ctx, sg, k0, "new") if sg else None))
    for k, s in enumerate(slots):
        header.append(f"#{s + 1}")
        if g:
            co, cn = _face_centre(ctx, g, k, "orig"), _face_centre(ctx, g, k, "new")
        else:
            co = cn = None
            for name, ss in ctx.groups.items():
                if s in ss:
                    gg = ctx.group(name)
                    kk = gg["slots"].index(s)
                    co, cn = _face_centre(ctx, gg, kk, "orig"), _face_centre(ctx, gg, kk, "new")
                    break
        orig_row.append(crop("orig", s, co))
        new_row.append(crop("new", s, cn))
    board = _grid([orig_row, new_row], ["orig", "new"], header, f"face crops {2 * r + 1}px x{zoom}, centred on the original face layer")
    return board, [s + 1 for s in slots]


def _feet_of(ctx, g, which):
    rows = g["orig"] if which == "orig" else g["new"]
    return [r.get("feet") or [] for r in rows] if rows else [[] for _ in g["slots"]]


def board_feet(ctx, g, frames=None):
    from .motion import sole_lines
    slots = g["slots"]
    feet = {w: _feet_of(ctx, g, w) for w in ("orig", "new")}
    pieces = [f for w in feet for fr in feet[w] for f in fr]
    if not pieces:
        raise UserError("这组没有量到脚（遮挡或缺数据），不能画脚底叠加图。")
    x0 = min(int(f.get("left", f["x"])) for f in pieces) - 8
    x1 = max(int(f.get("right", f["x"])) for f in pieces) + 9
    y0 = min(int(f.get("top", f["bottom"])) for f in pieces) - 4
    y1 = max(int(f["bottom"]) for f in pieces) + 5
    zoom = max(2, min(8, 700 // max(1, x1 - x0)))
    w, h = (x1 - x0) * zoom, (y1 - y0) * zoom
    panels = []
    lines = {}
    for which in ("orig", "new"):
        out = []
        for k, s in enumerate(slots):
            im = ctx.image(which, s)
            mask = _arr(im)[..., 3] >= 128 if im is not None else np.zeros((500, 500), bool)
            out.append(sole_lines(mask, feet[which][k]))
        lines[which] = out
    ground = max(int(f["bottom"]) for fr in feet["orig"] for f in fr) if any(feet["orig"]) else None
    for title, which in (("orig soles", ("orig",)), ("new soles", ("new",)), ("both: orig grey, new colour", ("orig", "new"))):
        panel = Image.new("RGBA", (w, h + 14), BG)
        d = ImageDraw.Draw(panel)
        d.text((2, 1), title, fill=INK)
        for gx in range(0, x1 - x0, 5):
            d.line(((gx * zoom, 14), (gx * zoom, h + 14)), fill=(62, 68, 84, 255))
        for gy in range(y0, y1):
            if gy % 5 == 0:
                d.line(((0, 14 + (gy - y0) * zoom), (w, 14 + (gy - y0) * zoom)), fill=(62, 68, 84, 255))
        if ground is not None:
            gy = 14 + (ground - y0) * zoom + zoom // 2
            d.line(((0, gy), (w, gy)), fill=(120, 200, 255, 255), width=1)
        for wh in which:
            for k in range(len(slots)):
                col = (170, 170, 170, 255) if (wh == "orig" and len(which) == 2) else _colour(k, len(slots))
                for line in lines[wh][k]:
                    pts = [((x - x0) * zoom + zoom // 2, 14 + (y - y0) * zoom + zoom // 2) for x, y in sorted(line.items())]
                    if len(pts) >= 2:
                        d.line(pts, fill=col, width=2 if wh == "new" else 1)
        panels.append(panel)
    legend = Image.new("RGBA", (w, 16), BG)
    d = ImageDraw.Draw(legend)
    for k, s in enumerate(slots):
        d.text((4 + k * 34, 2), f"#{s + 1}", fill=_colour(k, len(slots)))
    # small crops of the feet themselves, original over new
    tz = max(1, min(3, (MAX_W // max(1, len(slots))) // max(1, x1 - x0)))
    crops = [[_tile(ctx.image(which, s), [x0, y0, x1, y1], tz) for s in slots] for which in ("orig", "new")]
    strip = _grid(crops, ["orig", "new"], [f"#{s + 1}" for s in slots])
    board = Image.new("RGBA", (max(3 * (w + 6), strip.width), h + 14 + 16 + 6 + strip.height), BG)
    for i, p in enumerate(panels):
        board.alpha_composite(p, (i * (w + 6), 0))
    board.alpha_composite(legend, (0, h + 14))
    board.alpha_composite(strip, (0, h + 14 + 16 + 6))
    return board, [s + 1 for s in slots]


def _hand_points(ctx, g, k):
    """Where to look for the hands of one frame: the project's grip points (checked or estimated), else the class data's
    weapon grips, else its hand candidates (low confidence)."""
    from .motion import part_points
    slot = g["slots"][k]
    try:
        from kit import grips
        info = grips.of(ctx.data, slot)
        if info["points"]:
            return info["points"], "grip"
    except Exception:  # noqa: BLE001 - grips need the kit; without it the class data or the arm band is shown instead
        pass
    row = (g["orig"] or [{}] * len(g["slots"]))[k] or {}
    for key in ("grips", "hands"):
        pts = part_points(row, key)
        if pts:
            return pts, key
    return [], None


def _armed(ctx, slot, im, which="new"):
    """The frame with the original weapon over it (needs the game client); (image, True) or (image, False). With --weapon
    the workbench overlay of that equipment (ctx.weapon_fn) draws it, the same composition the review page shows."""
    fn = getattr(ctx, "weapon_fn", None)
    if fn is not None and im is not None:
        return fn(im, slot, "native" if which == "orig" else "new"), True
    if im is None or not (ctx.data.get("weapon") or {}).get("layers") or ctx.orig_info.get("source") != "layers":
        return im, False
    try:
        from kit import source
        return source.armed(im, slot), True
    except Exception:  # noqa: BLE001 - no client: no weapon on the board, and the checklist says so
        return im, False


def board_hands(ctx, g, frames=None):
    slots = g["slots"]
    rows, labels = [], []
    r = 22
    zoom = _zoom_for(len(slots), 2 * r, most=4)
    hands = [_hand_points(ctx, g, k) for k in range(len(slots))]
    most = max((len(p) for p, _ in hands), default=0)
    armed_any = False
    if most:
        for hand in range(most):
            for which in ("orig", "new"):
                row = []
                for k, s in enumerate(slots):
                    pts = hands[k][0]
                    im = ctx.image(which, s)
                    im, armed = _armed(ctx, s, im, which)
                    armed_any |= armed
                    if hand < len(pts):
                        x, y = pts[hand]
                        t = _tile(im, [int(x) - r, int(y) - r, int(x) + r, int(y) + r], zoom)
                        d = ImageDraw.Draw(t)
                        c = r * zoom
                        d.ellipse((c - 3, c - 3, c + 3, c + 3), outline=(255, 90, 200, 255), width=1)
                    else:
                        t = _tile(None, [0, 0, 2 * r, 2 * r], zoom)
                    row.append(t)
                rows.append(row)
                labels.append(f"{which} h{hand + 1}")
        label = getattr(ctx, "weapon_kind", None)
        note = f"hand crops {2 * r}px x{zoom}; pink ring = original grip/hand point" + (
            f"; weapon {label} (workbench overlay)" if label and armed_any else "; weapon drawn" if armed_any else "; no weapon (no client)")
    else:
        for which in ("orig", "new"):
            row = []
            for k, s in enumerate(slots):
                tb = (g["orig"][k] or {}).get("torso_box") if g.get("orig") else None
                im = ctx.image(which, s)
                b = im.getbbox() if im is not None else None
                if not b:
                    row.append(_tile(None, [0, 0, 60, 40], zoom))
                    continue
                y0 = tb[1] - 4 if tb else b[1] + (b[3] - b[1]) // 5
                y1 = tb[3] + (tb[3] - tb[1]) + 4 if tb else b[1] + (b[3] - b[1]) // 2
                row.append(_tile(im, [b[0] - 4, y0, b[2] + 4, y1], zoom))
            rows.append(row)
            labels.append(which)
        note = "no hand points: arm band (upper coat and below) shown instead"
    board = _grid(rows, labels, [f"#{s + 1}" for s in slots], note)
    return board, [s + 1 for s in slots]


def _chart(title, series, frames, h=120, w=None):
    """series: [(label, values, colour, dashed)], values may hold None."""
    w = w or max(620, 56 * len(frames))
    vals = [v for _, vs, _, _ in series for v in vs if v is not None]
    panel = Image.new("RGBA", (w, h), (44, 49, 62, 255))
    d = ImageDraw.Draw(panel)
    d.text((4, 2), title, fill=INK)
    if not vals:
        d.text((4, h // 2), "no data", fill=DIM)
        return panel
    lo, hi = min(vals), max(vals)
    if hi - lo < 4:
        mid = (hi + lo) / 2
        lo, hi = mid - 2, mid + 2
    top, bottom, left, right = 16, h - 16, 34, w - 8
    X = lambda k: left + (right - left) * k / max(1, len(frames) - 1)  # noqa: E731
    Y = lambda v: top + (bottom - top) * (v - lo) / (hi - lo)  # noqa: E731 - y down, like the canvas
    for k, f in enumerate(frames):
        d.line(((X(k), top), (X(k), bottom)), fill=(58, 64, 80, 255))
        d.text((X(k) - 8, bottom + 2), f"#{f}", fill=DIM)
    d.text((2, top - 2), f"{lo:.0f}", fill=DIM)
    d.text((2, bottom - 10), f"{hi:.0f}", fill=DIM)
    legend_x = 12 + int(d.textlength(title)) + 16
    for label, vs, col, dashed in series:
        pts = [(X(k), Y(v)) for k, v in enumerate(vs) if v is not None]
        for a, b in zip(pts, pts[1:]):
            if dashed:
                for t in np.linspace(0, 1, 8)[::2]:
                    p0 = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                    p1 = (a[0] + (b[0] - a[0]) * min(1, t + 0.12), a[1] + (b[1] - a[1]) * min(1, t + 0.12))
                    d.line((p0, p1), fill=col, width=1)
            else:
                d.line((a, b), fill=col, width=2)
        for p in pts:
            d.ellipse((p[0] - 2, p[1] - 2, p[0] + 2, p[1] + 2), fill=col)
        d.text((legend_x, 2), ("- - " if dashed else "-- ") + label, fill=col)
        legend_x += int(d.textlength(("- - " if dashed else "-- ") + label)) + 14
    return panel


def board_tracks(ctx, g, frames=None):
    from .motion import _band_extent, _torso_band, part_points
    slots, orig, new = g["slots"], g["orig"] or [], g["new"] or []
    fr = [s + 1 for s in slots]
    grey, c1, c2 = (165, 165, 165, 255), (255, 190, 90, 255), (110, 200, 255, 255)

    def ser(rows, key, axis):
        return [None if not rows or rows[k].get(key) is None else rows[k][key][axis] for k in range(len(slots))]

    def side(rows, i):
        out = []
        for k in range(len(slots)):
            f = (rows[k].get("feet") or []) if rows else []
            out.append(f[i]["bottom"] if len(f) == 2 else (max(x["bottom"] for x in f) if f and i == 0 else None))
        return out

    panels = [
        _chart("head x (rel)", [("orig", ser(orig, "head", 0), grey, True), ("new", ser(new, "head", 0), c1, False)], fr),
        _chart("head y (rel, down)", [("orig", ser(orig, "head", 1), grey, True), ("new", ser(new, "head", 1), c1, False)], fr),
        _chart("torso x/y (rel)", [("orig x", ser(orig, "torso", 0), grey, True), ("new x", ser(new, "torso", 0), c1, False),
                                   ("orig y", ser(orig, "torso", 1), (120, 120, 120, 255), True), ("new y", ser(new, "torso", 1), c2, False)], fr),
        _chart("feet bottom y (screen L / R)", [("orig L", side(orig, 0), grey, True), ("new L", side(new, 0), c1, False),
                                                ("orig R", side(orig, 1), (120, 120, 120, 255), True), ("new R", side(new, 1), c2, False)], fr),
    ]
    hands_o = [part_points(r, "hands") for r in orig] if orig else []
    hands_n = [part_points(r, "hands") for r in new] if new else []
    if hands_n and all(hands_n) and hands_o and all(hands_o):
        panels.append(_chart("hand 1 x", [("orig", [h[0][0] for h in hands_o], grey, True), ("new", [h[0][0] for h in hands_n], c1, False)], fr))
    elif orig and new:
        om = [(_arr(ctx.image("orig", s))[..., 3] >= 128) for s in slots]
        nm = [(_arr(ctx.image("new", s))[..., 3] >= 128) for s in slots]
        bands = [_torso_band(orig[k], new[k], om[k]) for k in range(len(slots))]
        if all(bands):
            eo = [_band_extent(om[k], bands[k][0], bands[k][1], bands[k][2]) for k in range(len(slots))]
            en = [_band_extent(nm[k], bands[k][0], bands[k][1], bands[k][3]) for k in range(len(slots))]
            panels.append(_chart("arm reach front / back of torso (px)", [
                ("orig front", [e[0] for e in eo], grey, True), ("new front", [e[0] for e in en], c1, False),
                ("orig back", [e[1] for e in eo], (120, 120, 120, 255), True), ("new back", [e[1] for e in en], c2, False)], fr))
    w = max(p.width for p in panels)
    board = Image.new("RGBA", (w, sum(p.height + 4 for p in panels)), BG)
    y = 0
    for p in panels:
        board.alpha_composite(p, (0, y))
        y += p.height + 4
    return board, fr


def _strip(ctx, g, ks, diff_prev=True):
    slots = g["slots"]
    n = len(slots)
    imgs_o = [ctx.image("orig", slots[k]) for k in ks]
    imgs_n = [ctx.image("new", slots[k]) for k in ks]
    box = _window(imgs_o + imgs_n)
    if box is None:
        raise UserError("这些帧是空的，画不出拼图。")
    zoom = _zoom_for(len(ks), box[2] - box[0], most=3)
    rows = [[_tile(im, box, zoom) for im in imgs_o], [_tile(im, box, zoom) for im in imgs_n]]
    labels = ["orig", "new"]
    if diff_prev:
        loop = g["rule"]["loop"]
        prev = lambda which, k: ctx.image(which, slots[(k - 1) % n]) if (k > 0 or loop) else None  # noqa: E731
        rows.append([_diff_tile(prev("orig", k), ctx.image("orig", slots[k]), box, zoom) for k in ks])
        rows.append([_diff_tile(prev("new", k), ctx.image("new", slots[k]), box, zoom) for k in ks])
        labels += ["o chg", "n chg"]
    return _grid(rows, labels, [f"#{slots[k] + 1}" for k in ks],
                 "chg = change from the previous frame: red gone, green new, yellow recoloured")


def board_near(ctx, g, frames=None):
    slots = g["slots"]
    n = len(slots)
    want = [f - 1 for f in (frames or [slots[0] + 1, slots[-1] + 1])]
    ks = set()
    for s in want:
        if s in slots:
            k = slots.index(s)
            for d in (-1, 0, 1):
                kk = k + d
                if g["rule"]["loop"]:
                    kk %= n
                if 0 <= kk < n:
                    ks.add(kk)
    ks = sorted(ks) or list(range(n))
    if g["rule"]["loop"] and 1 < len(ks) < n:  # a loop: start after the largest circular gap, so a seam reads 3, 4, 1
        gaps = [((ks[(i + 1) % len(ks)] - ks[i]) % n, (i + 1) % len(ks)) for i in range(len(ks))]
        start = max(gaps)[1]
        ks = ks[start:] + ks[:start]
    return _strip(ctx, g, ks), [slots[k] + 1 for k in ks]


def board_seam(ctx, g, frames=None):
    slots = g["slots"]
    n = len(slots)
    if n < 3:
        raise UserError("这组少于 3 帧，没有循环接缝可看。")
    ks = [n - 2, n - 1, 0, 1]
    return _strip(ctx, g, ks), [slots[k] + 1 for k in ks]


def _snapshot_frames(ctx, before):
    """Folder of the frames before a change: a snapshot name (backups/<id>/<name>), a folder, or the latest snapshot."""
    from pathlib import Path
    root = env.BACKUPS / ctx.row["id"]
    if before:
        p = Path(before)
        for cand in (p / "output" / "native_frames", p, root / before / "output" / "native_frames"):
            if cand.is_dir():
                return cand, str(before)
        raise UserError(f"找不到修改前的版本“{before}”。用 dnfmodel snapshots {ctx.row['id']} 看可用的快照名。")
    snaps = sorted((d for d in root.glob("*") if (d / "output" / "native_frames").is_dir()), key=lambda d: d.name, reverse=True) \
        if root.is_dir() else []
    return (snaps[0] / "output" / "native_frames", snaps[0].name) if snaps else (None, None)


def board_diff(ctx, g, frames=None, before=None):
    folder, name = _snapshot_frames(ctx, before)
    if folder is None:
        raise UserError("没有修改前的版本（没有快照）：导入或返修前会自动存快照，之后才能对比。")
    slots = g["slots"] if not frames else [f - 1 for f in frames]
    old = [Image.open(folder / f"{s:04d}.png").convert("RGBA") if (folder / f"{s:04d}.png").is_file() else None for s in slots]
    new = [ctx.image("new", s) for s in slots]
    box = _window(old + new)
    if box is None:
        raise UserError("这些帧前后都是空的。")
    zoom = _zoom_for(len(slots), box[2] - box[0], most=3)
    rows = [[_tile(im, box, zoom) for im in old], [_tile(im, box, zoom) for im in new],
            [_diff_tile(a, b, box, zoom) for a, b in zip(old, new)]]
    board = _grid(rows, ["before", "after", "diff"], [f"#{s + 1}" for s in slots],
                  f"before = snapshot {re.sub(r'[^ -~]', '?', name)}; diff: red removed, green added, yellow recoloured")
    return board, [s + 1 for s in slots]


RENDER = dict(faces=board_faces, feet=board_feet, hands=board_hands, tracks=board_tracks, seam=board_seam, near=board_near,
              diff=board_diff)


def render(ctx, g, kind, frames=None, before=None):
    """One board. ctx: motion.Context; g: ctx.group(...) (None only for faces of loose frames). dict(kind, path, frames)."""
    if kind not in RENDER:
        raise UserError(f"没有“{kind}”这种拼图。可选：{'、'.join(KINDS)}")
    if g is not None and kind != "faces" and kind != "diff" and (g.get("new") is None and kind not in ("seam", "near")):
        if kind in ("feet", "tracks", "hands") and g.get("orig") is None:
            raise UserError("这组没有原版数据，画不出这张拼图。")
    if kind == "diff":
        board, shown = board_diff(ctx, g, frames, before)
    else:
        board, shown = RENDER[kind](ctx, g, frames)
    path = _save(board, ctx, g, kind + (f"_{ctx.weapon_kind}" if kind == "hands" and getattr(ctx, "weapon_kind", None) else ""),
                 frames if kind in ("near", "faces", "diff") else None)
    out = dict(kind=kind, path=path, frames=shown, size=list(board.size))
    if kind == "hands" and getattr(ctx, "weapon_kind", None):
        out["weapon"] = ctx.weapon_kind
    return out


# ---------------------------------------------------------------- checklist and command


CHECK = dict(
    faces=("脸部并排：上排原版、下排新版，同一位置裁切（有小样时第一列是确认过的小样）。",
           "逐格看五官位置、发型轮廓、发色肤色和脸型比例是否和小样同一个人；表情和转头跟原版走即可，"
           "不要求每格完全相同。某一格像换了人、脸变大变小或发色变了，就是问题。"),
    feet=("脚底叠加：左原版、中新版、右两者叠加（灰=原版，彩色=新版，每帧一种颜色，蓝线=原版地面）。",
          "待机/战斗待机：每只脚的鞋底线应该叠成一条（原版本来就有的抬跟可以有起伏），整条一起上下就是整格在漂；"
          "走跑跳：看着地帧鞋底是否落在蓝线上，空中帧不要锁在地面。两脚不必等高，按原版。"),
    hands=("双手放大：每只手（原版握点或手部点，粉圈）上排原版、下排新版；有客户端时叠了武器。",
           "看拳头/手掌是否在粉圈上、手腕到前臂是否连着、武器握把是否在掌心里、远侧手被挡住时是否合理；"
           "没有手部点时显示手臂区域，看两臂前后摆是否和原版同一格出现。"),
    tracks=("轨迹折线：头、躯干、脚底（以及手或手臂伸出量），原版灰色虚线，新版彩色实线。",
            "看形状不看绝对值：新版的起伏应和原版同起同落（幅度可略不同）；一条线完全平（锁死）、突然尖刺（突跳）、"
            "方向相反（反相）或两步不对称就记下帧号。按图估计的线只是线索，先看对应画面。"),
    seam=("循环接缝：最后两格接回最前两格，chg 行是相对上一格的变化（红=消失，绿=新增，黄=变色）。",
          "最后一格到第一格的变化应和组内其他相邻格差不多；新版这一步红绿特别多就是首尾接不上。"),
    near=("问题帧和前后相邻画面：原版、新版各一行，chg 行是相对上一格的变化。",
          "先确认测量说的那一格确实不一样，再判断是不是原版本来就有的变化（看 o chg 行）。"
          "新版单格突然多/少一块（头发、飘带、四肢）、断开、被裁、顺序错，就是问题。"),
    diff=("修改前后：before 快照、after 当前、diff 变化（红=去掉，绿=新增，黄=变色）。",
          "只该改的地方有颜色；脸、另一只手、鞋等没要求改的地方出现红绿黄，就是返修误伤了别处，要退回。"),
)


def checklist(pid, clip, made, findings):
    lines = [f"审核拼图（{clip}）："]
    for b in made:
        if b.get("path"):
            what, how = CHECK[b["kind"]]
            tag = f"（装备 {b['weapon']}）" if b.get("weapon") else ""
            lines.append(f"- {b['kind']}{tag}：{b['path']}\n  看什么：{what}\n  怎么判断：{how}")
        else:
            lines.append(f"- {b['kind']}：没画出来（{b.get('why')}）")
    lines.append("判断后记录：")
    if findings:
        for f in findings[:12]:
            fr = f["frames"]
            where = f"{fr[0]}–{fr[1]}" if len(fr) == 2 and fr[1] - fr[0] > 1 else "、".join(map(str, fr[:6]))
            lines.append(f"  {f['id']}（{f.get('label', f['check'])}，第 {where} 帧）")
        lines.append(f"  看过没问题：dnfmodel motion {pid} --review <上面的 id> --verdict ok --note \"看到了什么\"")
        lines.append(f"  要重画：dnfmodel motion {pid} --review <id> --verdict redraw --note \"哪一格、哪里不对\"")
    else:
        lines.append(f"  这组报告里没有发现。拼图里看出问题时，先在聊天里告诉玩家要返修的帧，或运行 dnfmodel motion {pid} --clip {clip} 重新检查。")
    lines.append(f"  测量位置不准（比如头被马尾带偏）：dnfmodel motion {pid} --points 文件序号(帧号减1):head=x,y;feet=x,y|x,y"
                 "（世界坐标；也可加 hands=近侧手|远侧手、soles=近侧脚|远侧脚、shoulders、elbows），再重新检查。")
    lines.append(f"  握点看过没问题：dnfmodel sheet check {pid} --slots <文件序号> --grip-ok --hand 1|2|both --note \"看到了什么\"")
    return "\n".join(lines)


def _overlay(design):
    """The workbench equipment overlay of a project (needs the game client), or None."""
    import os
    import sys
    try:
        os.environ["PATCH_ID"] = design
        for p in (str(env.KIT_SCRIPTS), str(env.HERE)):
            if p not in sys.path:
                sys.path.insert(0, p)
        from kit import source
        from kit.config import P
        from workbench.character_preview import load
        return load(design, env.WORK, P, source)
    except BaseException as exc:  # noqa: BLE001 - reported to the caller as "no overlay"
        if isinstance(exc, KeyboardInterrupt):
            raise
        return None


def weapon_kinds(overlay, wanted):
    """Equipment ids for --weapon: an id, a label (or part of one), or all."""
    if wanted == "all":
        return list(overlay.weapons)
    hit = [o["id"] for o in overlay.options if wanted in (o["id"], o["label"]) or wanted in o["label"]]
    if not hit:
        raise UserError(f"没有装备“{wanted}”。可选：" + "、".join(f"{o['label']}（{o['id']}）" for o in overlay.options) + "，或 all。")
    return hit[:1]


def make(pid, clip, kind="all", frames=None, before=None, weapon=None, overlay=None):
    """overlay: the workbench equipment overlay to use with weapon (tests); loaded from the game client otherwise."""
    from .motion import Context
    ctx = Context(pid)
    if clip not in ctx.groups:
        raise UserError(f"没有动作“{clip}”。可选：" + "、".join(ctx.groups))
    g = ctx.group(clip)
    if len(g["drawn"]) < len(g["slots"]):
        missing = [s + 1 for s in g["slots"] if s not in ctx.have]
        raise UserError(f"“{clip}”还没画齐（缺第 {'、'.join(map(str, missing[:12]))} 帧），画齐后再看拼图。")
    kinds = list(KINDS) if kind == "all" else [k.strip() for k in str(kind).split(",") if k.strip()]
    if kind == "all":
        if not g["rule"]["loop"]:
            kinds.remove("seam")
        if before is None and _snapshot_frames(ctx, None)[0] is None:
            kinds.remove("diff")
    weapons = [None]
    if weapon:
        overlay = overlay or _overlay(ctx.design)
        if overlay is None:
            raise UserError("--weapon 要用游戏客户端里的装备图层叠到画上，这台电脑现在读不到客户端或这个工程没有工作台装备设置"
                            "（先运行 打开补丁工作台.cmd --check）。不加 --weapon 仍可出不带装备的拼图。")
        weapons = weapon_kinds(overlay, weapon)
        if "hands" not in kinds:
            kinds.append("hands")
    made = []
    for k in kinds:
        for w in (weapons if k == "hands" else [None]):
            ctx.weapon_kind = w
            ctx.weapon_fn = (lambda im, s, side, _w=w: overlay.compose(im, s, side, _w)) if w else None
            try:
                made.append(render(ctx, g, k, frames=frames if k in ("near", "diff") else None, before=before))
            except UserError as exc:
                made.append(dict(kind=k, path=None, why=str(exc), **({"weapon": w} if w else {})))
    ctx.weapon_kind = ctx.weapon_fn = None
    report = read_json(__import__("dnfmodel.motion", fromlist=["folder"]).folder(ctx.design) / "report.json", {}) or {}
    found = [f for gr in report.get("groups", []) if gr["action"] == clip for f in gr.get("findings", [])]
    found += [f for f in (report.get("identity") or {}).get("findings", []) if f["action"] == clip]
    return dict(project=ctx.row["id"], clip=clip, frames=[s + 1 for s in g["slots"]], boards=made,
                findings=[dict(id=f["id"], check=f["check"], frames=f["frames"], status=f.get("status")) for f in found],
                checklist=checklist(ctx.row["id"], clip, made, found))


def _frames_arg(text):
    if not text:
        return None
    out = []
    for part in str(text).replace("，", ",").split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out += list(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return out or None


def cmd_boards(a):
    try:
        frames = _frames_arg(a.frames)
    except ValueError:
        raise UserError("--frames 写玩家帧号，如 19 或 19,20 或 18-21。") from None
    r = make(a.project, a.clip, a.kind, frames, a.before, weapon=a.weapon)
    emit(r, a.json, r["checklist"])


def register(add):
    sp = add("boards", cmd_boards, "审核拼图：一张图看完整组动作的脸、脚底、双手、轨迹、接缝、相邻帧和修改前后（只读，给 Agent 看图判断）")
    sp.add_argument("project")
    sp.add_argument("--clip", required=True, help="动作名（clips.json 里的名字）")
    sp.add_argument("--kind", default="all", help="faces、feet、hands、tracks、seam、near、diff 或 all（可用逗号连写）")
    sp.add_argument("--frames", help="near/diff：只看这些玩家帧号（及前后相邻），如 19 或 18-21")
    sp.add_argument("--before", help="diff：修改前的快照名或帧文件夹（默认最近的快照）")
    sp.add_argument("--weapon", help="hands：叠上工作台的这件装备再放大双手（装备 id、名字或 all＝每件装备各出一张），每一帧都出，"
                                     "不管 grip-check 有没有告警；要游戏客户端")
