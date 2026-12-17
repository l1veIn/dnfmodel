"""Triage sprite contact using the same equipment layers and edits as the review board.

This reports visible pixel changes, never a verdict on anatomy. It does not move
the artwork, create user issues, install a package or overwrite project metadata.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import numpy as np
from PIL import Image, ImageDraw


def distance(mask, point):
    y, x = np.nonzero(mask)
    if not x.size:
        return None
    return round(float(np.sqrt(np.min((x - point[0]) ** 2 + (y - point[1]) ** 2))), 1)


def measure(bare, equipped, points):
    """Measure on the transparent canvas before adding any background."""
    a, b = np.asarray(bare), np.asarray(equipped)
    solid = a[:, :, 3] > 0
    changed = (a[:, :, 3] != b[:, :, 3]) | ((solid | (b[:, :, 3] > 0)) &
              (np.abs(a[:, :, :3].astype(np.int16) - b[:, :, :3]).sum(axis=2) >= 12))
    touch = (np.any(solid & changed) or np.any(solid[1:] & changed[:-1])
             or np.any(solid[:-1] & changed[1:]) or np.any(solid[:, 1:] & changed[:, :-1])
             or np.any(solid[:, :-1] & changed[:, 1:]))
    return dict(visible=int(changed.sum()), touch=bool(touch),
                body=[distance(a[:, :, 3] >= 96, p) for p in points],
                gear=[distance(changed, p) for p in points])


def compare(src, dst):
    notes = []
    if src["visible"] and not dst["visible"]:
        notes.append("新版未见装备")
    elif src["touch"] and dst["visible"] and not dst["touch"]:
        notes.append("装备与人物分离")
    for n, (ref, actual, before, after) in enumerate(
            zip(src["body"], dst["body"], src["gear"], dst["gear"], strict=True), 1):
        if ref is not None and ref <= 2 and (actual is None or actual > 2):
            notes.append(f"握点{n}附近缺少人物像素")
        if before is not None and before <= 6 and after is not None and after > before + 4:
            notes.append(f"握点{n}附近装备偏远")
    return notes


def anchors(info, detect):
    """(points, origin). One reading of review_frames for every tool (kit/grips.py): [x, y], [[x, y], [x, y]], candidates,
    explicit no grip. Explicit empty slots (e.g. the 11 special poses of the female slayer) must not turn into false grips
    on a sleeve or leg."""
    from . import grips
    parsed = grips.parse(info)
    if parsed["kind"] == "set":
        return parsed["points"], "reference" if parsed["source"] in grips.CHECKED else "estimated"
    if parsed["kind"] == "none":
        return [], "special"
    points = [[round(x), round(y)] for x, y, *_ in detect()]
    return points, "estimated" if points else "unknown"


def detail(path, images, points, frame):
    # Same crop for all columns. Keep the whole pose if no grip can be inferred.
    layouts = []
    if points:
        layouts = [(x-28, y-28, x+28, y+28) for x, y in points]
    else:
        boxes = [im.getbbox() for im in images if im.getbbox()]
        layouts = [(min(b[0] for b in boxes), min(b[1] for b in boxes),
                    max(b[2] for b in boxes), max(b[3] for b in boxes))] if boxes else [(0, 0, 56, 56)]
    w, h = layouts[0][2]-layouts[0][0], layouts[0][3]-layouts[0][1]
    zoom = 4 if points else max(1, min(4, 380 // max(w, h)))
    w, h = w * zoom, h * zoom
    board = Image.new("RGB", (3*w, 22+len(layouts)*h), "#35445b")
    pen = ImageDraw.Draw(board)
    for col, (label, im) in enumerate(zip(("Original", "New", "New / no gear"), images)):
        pen.text((col*w+4, 4), f"#{frame} {label}", fill="white")
        for row, box in enumerate(layouts):
            tile = im.crop(box).resize((w, h), Image.Resampling.NEAREST)
            x, y = col*w, 22+row*h
            board.paste(tile, (x, y), tile)
            if points:
                cx, cy = x+w//2+zoom//2, y+h//2+zoom//2
                pen.ellipse((cx-21, cy-21, cx+21, cy+21), outline="#ffce64", width=2)
    board.save(path)


def _fingerprint(frame_file, design, slot):
    """The frame fingerprint every dnfmodel record binds to (plan.pixels_sha: the file plus the workbench pixel edit that
    this check paints over it), so a report row names the pixels it measured."""
    try:
        from dnfmodel.plan import pixels_sha
    except ImportError:  # a kit without the dnfmodel package: the file alone, as before
        return hashlib.sha1(frame_file.read_bytes()).hexdigest()[:16]
    return pixels_sha(frame_file, design, slot)


def run(patch, choice=None):
    from .config import ROOT
    from . import source, hands, review_page
    from workbench.character_preview import load
    from workbench.frame_edit import FrameEditor
    overlay = load(patch.id, ROOT, patch, source)
    if not overlay:
        raise SystemExit("该项目未配置工作台装备。先核对 character_preview.json。")
    kinds = list(overlay.weapons) if choice == "all" else [choice or overlay.default]
    if any(k not in overlay.weapons for k in kinds):
        raise SystemExit("可用装备 " + ", ".join(overlay.weapons))
    editor = FrameEditor(ROOT, patch.id, patch.canvas, patch.frames, source.native_world, review_page._new)
    hints = patch.data.get("review_frames", {})
    complete_map = (patch.cls == "swordman" and patch.equipment == "atequipment"
                    and patch.frames == 246 and all(str(i) in hints for i in range(246)))
    actions = {i: c.get("action") or c["name"] for c in patch.clips() for i in range(c["start"], c["end"]+1)}
    folder = patch.out / "qa" / "grip" / (choice or overlay.default)
    folder.mkdir(parents=True, exist_ok=True)
    rows, missing = [], []
    for i in range(patch.frames):
        if not (patch.out / "native_frames" / f"{i:04d}.png").is_file():
            missing.append(i+1)
            continue
        original, revised = source.native_world(i), editor.render(i)
        hint = hints.get(str(i), {})
        if complete_map and not hint.get("grip"):
            hint = dict(hint, no_grip=True)
        points, origin = anchors(hint, lambda: hands.sprite_hands(i))
        frame_file = patch.out / "native_frames" / f"{i:04d}.png"
        row = dict(frame=i+1, slot=i, action=actions.get(i), origin=origin, points=points, equipment={},
                   frame_sha=_fingerprint(frame_file, patch.id, i))
        for kind in kinds:
            split = i in overlay.foreground and overlay.trial.get("default_enabled")
            left = overlay.compose(original, i, "native", kind)
            right = overlay.compose(revised, i, "new", kind + (":split" if split else ""))
            boxes = [im.getbbox() for im in (original, revised, left, right) if im.getbbox()]
            box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                   max(b[2] for b in boxes), max(b[3] for b in boxes)) if boxes else (0, 0, 1, 1)
            local = [(x-box[0], y-box[1]) for x, y in points]
            src = measure(original.crop(box), left.crop(box), local)
            dst = measure(revised.crop(box), right.crop(box), local)
            notes = compare(src, dst)
            record = dict(original=src, new=dst, notes=notes)
            if notes or origin == "unknown" or len(points) > 1:
                path = folder / f"{i+1:04d}_{kind}.png"
                detail(path, (left, right, revised), points, i+1)
                record["detail"] = path.name
            row["equipment"][kind] = record
        rows.append(row)
    if not rows:
        raise SystemExit("还没有可检查的成品帧。请先画完小样。")
    summary = dict(project=patch.id, frames=len(rows), total=patch.frames, comparisons=len(rows)*len(kinds),
                   anchors=dict(Counter(r["origin"] for r in rows)),
                   flagged=[r["frame"] for r in rows if any(e["notes"] for e in r["equipment"].values())],
                   manual=[r["frame"] for r in rows if r["origin"] in ("special", "unknown") or len(r["points"]) > 1],
                   two_grips=[r["frame"] for r in rows if len(r["points"]) > 1],
                   manual_means="manual 是这份报告自己看不准、要人看图的帧：无握点的特殊姿势、找不到握点、或有两个握点（两只手各自要看）。"
                                "它和 sheet 的“握点没核对”不是一回事：后者记的是导入后有没有人对过拳头位置，"
                                "manual 里的帧即使已经核对过也会一直列在这里。",
                   visual_review_required=True,
                   limits="只看握点附近人物和装备的像素是否接触，判断不了握住武器的是不是拳头：围巾、袖子、头发挡住握把也会通过。"
                          "flagged 为空不代表握对了，要看带装备的对照图。")
    path = folder / "report.json"
    path.write_text(json.dumps(dict(**summary, missing=missing, rows=rows),
                               ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    print(path)
