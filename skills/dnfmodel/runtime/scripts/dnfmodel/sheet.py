"""From one AI-drawn action sheet to frames in the project, the same way for every class and every character.

The agent's session draws the art. This module does the repeatable, measurable part around it, so a new session does not have
to write its own cutting and placing script each time:

    sheet plan    original poses of the chosen frames as a reference board (plain, with grip dots, and a numbered key for the
                  agent), and a generation prompt built from the visual bible, the style and each action's review notes.
    sheet import  the generated sheet -> one figure per frame: background and fringe removal, near-transparent noise
                  dropped, figures found even on irregular grids and different sizes, one scale per sheet from the original
                  poses' visible heights, feet and silhouette registered to the original frame (or the fist onto the grip
                  when the agent gives where the fist is), written to native_frames/ after a snapshot. Actions the player
                  approved are never overwritten unless asked.
    sheet check   per frame: visible height against the original and the rest of the batch, feet against the original
                  ground line, stray pixels, and a board with the weapon on, zoomed at each grip, for the agent to LOOK at.

What the eye decides (is that the fist, which hand is in front, is the pose right) stays with the agent: it can pass boxes,
the reading order, a fist or foot point per frame and small corrections. Nothing here stretches limbs, warps a pose or copies
the original character into a frame. A frame that does not fit is reported for redrawing, never forced.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .common import UserError, env, now, out_dir, patch_data, read_json, stamp, write_json
from . import plan as plans

CANVAS = 500
VISIBLE = 128          # a pixel counts as part of the figure from this alpha on; fainter pixels are matting noise
NOISE = 40             # below this alpha a generated pixel is dropped before anything else
GRAY = (128, 128, 128)


# ---------------------------------------------------------------- helpers


def _design(pid):
    from .common import resolve_project
    row = resolve_project(pid)
    design = row.get("current") or row["designs"][0]
    data = patch_data(design)
    if not data:
        raise UserError(f"工程 {row['id']} 还没有建立职业工程（dnfmodel new）。")
    return row, design, data


def folder(design, batch=None):
    base = env.DESIGN / design / "sheets"
    return base / batch if batch else base


def _reference_dir(design, data):
    return env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames"


def original(design, data, slot):
    """The original character at this frame in world coordinates (500x500), as prepared by `new`."""
    path = _reference_dir(design, data) / f"{slot:04d}.png"
    if not path.is_file():
        raise UserError(f"缺原版参考帧 {path.name}。先运行 dnfmodel patch {design} composites 重新整理原版（需要游戏客户端）。")
    return Image.open(path).convert("RGBA")


def visible_box(alpha, threshold=VISIBLE):
    """Bounding box of pixels that are really there; near-transparent noise is ignored."""
    ys, xs = np.nonzero(np.asarray(alpha) >= threshold)
    if not len(xs):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _feet_x(mask, box):
    """Horizontal centre of the lowest fifth of the figure: where it stands."""
    x0, y0, x1, y1 = box
    band = mask[max(y0, y1 - max(3, (y1 - y0) // 5)):y1, x0:x1]
    xs = np.nonzero(band.any(0))[0]
    return x0 + (xs.min() + xs.max() + 1) / 2 if len(xs) else (x0 + x1) / 2


def _kit():
    """The patch kit's pure helpers (grip reading, motion rules), importable without a game client."""
    for p in (str(env.KIT_SCRIPTS), str(env.HERE)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from kit import grips
    return grips


def _grip_info(data, slot):
    """The original frame's grip targets, read the one way every tool reads them (kit/grips.py)."""
    return _kit().of(data, slot)


def _grips(data, slot):
    """Grip points of the original frame: ([[x, y], ...], explicitly_none). One or two points; may be estimates."""
    info = _grip_info(data, slot)
    return info["points"], info["kind"] == "none"


def detect_targets(design, data, slots):
    """Fill in grip targets nobody recorded, from the original weapon layers (the same detection grip-check uses), and save
    them in patch.json marked as the tool's estimate. Without a game client nothing happens. Returns the slots filled."""
    unknown = [s for s in slots if _grip_info(data, s)["kind"] == "unknown"]
    if not unknown or not data.get("weapon"):
        return []
    try:
        os.environ["PATCH_ID"] = design
        _kit()
        from kit.hands import sprite_hands
    except BaseException:  # noqa: BLE001 - no client or no kit: targets stay unknown and every report says so
        return []
    grips, found = _kit(), []
    for s in unknown:
        try:
            points = [[round(x), round(y)] for x, y, *_ in sprite_hands(s)]
        except BaseException:  # noqa: BLE001
            continue
        if points:
            data.setdefault("review_frames", {}).setdefault(str(s), {}).update(grips.record(points, "detected"))
            found.append(s)
    if found:
        write_json(env.DESIGN / design / "patch.json", data)
    return found


def set_targets(pid, text=None, none=(), detect=False, slots=()):
    """What the original holds where, per frame: show, set from the agent's reading of the original (world coordinates), mark
    as holding nothing, or detect the unknown ones. The fists of a drawing are placed on these targets."""
    row, design, data = _design(pid)
    grips = _kit()
    changed = []
    for slot, hands in (_parse_points(text) if text else {}).items():
        if any(h is None for h in hands):
            raise UserError("--set 要给出这一帧全部握点，例如 0:236,324|262,314。")
        data.setdefault("review_frames", {}).setdefault(str(slot), {}).update(grips.record(hands, "agent"))
        for k in ("no_grip", "grip_candidates"):
            data["review_frames"][str(slot)].pop(k, None)
        changed.append(slot)
    for slot in none:
        meta = data.setdefault("review_frames", {}).setdefault(str(slot), {})
        meta.update(grip=None, grip_source="agent")
        meta.pop("estimated", None)
        changed.append(slot)
    if changed:
        write_json(env.DESIGN / design / "patch.json", data)
    found = detect_targets(design, data, list(slots) or list(range(int(data.get("frames") or 0)))) if detect else []
    shown = list(slots) or sorted({*changed, *found})
    table = []
    for s in shown:
        info = grips.of(data, s)
        table.append(dict(slot=s, frame=s + 1, kind=info["kind"], source=info["source"], points=info["points"], text=grips.label(info)))
    return dict(project=row["id"], changed=sorted(changed), detected=found, targets=table)


def _actions_of(design):
    return plans.clips(design)


def resolve_slots(design, data, actions=(), slots=()):
    """Frame numbers for these action names and/or explicit numbers, in the order given. Defaults to the pilot."""
    groups = _actions_of(design)
    # The reference index only without clips.json: it keeps the groups of the day `dnfmodel new` ran (plan._candidates).
    index = {} if groups else {p["action"]: p["slots"] for p in plans.reference_index(design, data) if p.get("action")}
    out, names = [], []
    for name in actions:
        hit = groups.get(name) or index.get(name)
        if not hit:
            raise UserError(f"没有动作“{name}”。可选：" + "、".join(groups or index))
        names.append(name)
        out += [i for i in hit if i not in out]
    out += [int(i) for i in slots if int(i) not in out]
    if not out:
        p = plans.pilot(design, data)
        out, names = list(p["slots"]), list(p["actions"])
    total = data.get("frames")
    if total and any(not 0 <= i < total for i in out):
        raise UserError(f"帧号要在 0–{total - 1} 之间。")
    return out, names


# ---------------------------------------------------------------- plan


PROMPT = """# 动作表出图说明：{title}
{alerts}
把下面这段连同两张图一起交给当前会话的出图能力。图 1：角色设定（{identity_source}）。图 2：`{pose_file}`（原版姿势，{cols} 列 × {rows} 行，共 {count} 格，从左到右、从上到下）。

---

A clean sprite animation sheet for a 2D side-view action game (Dungeon Fighter style).

Image 1 is the only authority for the character: {identity}
Keep the same face, hair, costume, colors and body proportions as Image 1 in every cell. {style}

Image 2 shows {count} poses of a game sprite in a grid of {cols} columns and {rows} rows. It decides only the pose, never the
costume.{layout} Redraw every cell with the character from Image 1, in the same cell, in the same order, at the same size:
- Same head position and tilt, same torso lean, same facing (facing right unless the pose clearly faces left).
- Each arm exactly as in that cell, shoulder to elbow to hand; each hand where the sprite's hand is.{fist_line}
- Feet exactly where the sprite's feet are. Every cell shares one scale: the character is the same height in every cell
  of this sheet, measured standing.
- Long hair, scarves, sleeves and hems follow the motion: they trail behind and lag a little, never lead.
{motion}
Draw the whole figure in every cell with nothing cut off, and leave clear empty space between cells so no two figures touch.
Background: one flat uniform color, RGB 128 128 128 (or real transparency), no gradient, no floor, no shadow, no grid lines,
no frames, no numbers, no text, no effects. Clean pixel-art friendly shapes with clear dark outlines.

---

拿到图后保存为 PNG，然后运行：

    dnfmodel sheet import {project} <图片路径> --batch {batch}

如果模型改了格子顺序、漏格或多画了，先看 `{key_file}`（带帧号的对照），用 `--order` 或 `--boxes` 告诉工具每个人物对应哪一帧。

## 格子对照（给 Agent 看，不交给出图模型）

格子按从左到右、从上到下数；工作台帧号从 1 开始，文件序号 = 帧号 − 1。导入时按这张表的顺序切图。

{index}

排表规则：一个动作整组放进同一张表，不要拆开动作去填满表格，也不要把别的动作塞进来凑数，格子不够就分两张表；躺、站、高高腾空的姿势分行排，不混在一行。

## 动作规则（给 Agent 复核用，数字留给检查程序和 Agent，不写进出图提示）

{rules}
"""


def plan(pid, actions=(), slots=(), batch=None, cols=None, zoom=None, record_pilot=None, context_actions=None):
    """Reference boards and the prompt for drawing these frames as one sheet.

    context_actions: the actions these explicit frames belong to (a stage batch: only the frames still missing), named in
    the prompt and the record; the frames are exactly `slots`."""
    row, design, data = _design(pid)
    chosen, names = resolve_slots(design, data, actions, slots)
    if context_actions:
        names = list(context_actions)
    pilot = plans.pilot(design, data)
    is_pilot = not (actions or slots) or bool(record_pilot)
    if is_pilot and (record_pilot or not pilot["recorded"]):
        plans.set_pilot(design, names, () if names else chosen, source="agent")
    batch = batch or ("pilot" if is_pilot else f"batch_{stamp()}")
    target = folder(design, batch)
    target.mkdir(parents=True, exist_ok=True)
    detected = detect_targets(design, data, chosen)
    frames = [original(design, data, i) for i in chosen]
    boxes = [visible_box(f.getchannel("A")) for f in frames]
    if any(b is None for b in boxes):
        raise UserError("有原版帧是空的，先核对动作分段。")
    groups = _actions_of(design)
    kinds = pose_kinds(design, data, boxes, groups)
    # Rows never mix lying, standing and high airborne poses: each kind starts its own row (cut order and outline check
    # both depend on it). One kind keeps the plain grid.
    order, places, cols = layout(kinds, cols)
    chosen, frames, boxes, kinds = [chosen[i] for i in order], [frames[i] for i in order], [boxes[i] for i in order], \
        [kinds[i] for i in order]
    rows = max(r for r, _ in places) + 1
    left = min(b[0] for b in boxes) - 14
    top = min(b[1] for b in boxes) - 14
    right = max(b[2] for b in boxes) + 14
    bottom = max(b[3] for b in boxes) + 14
    cw, ch = right - left, bottom - top
    zoom = zoom or max(2, min(6, int(1400 / (cols * cw))))
    gap = max(24, cw // 3) * zoom // 2
    width, height = cols * cw * zoom + (cols - 1) * gap, rows * ch * zoom + (rows - 1) * gap
    boards = {k: Image.new("RGBA", (width, height), GRAY + (255,)) for k in ("pose", "pose_grip", "key")}
    action_of = {s: name for name, group in groups.items() for s in group}
    cells = []
    guessed_sources = _kit().GUESSED
    for k, (slot, image) in enumerate(zip(chosen, frames)):
        prow, pcol = places[k]
        x, y = pcol * (cw * zoom + gap), prow * (ch * zoom + gap)
        crop = image.crop((left, top, right, bottom)).resize((cw * zoom, ch * zoom), Image.Resampling.NEAREST)
        grips, _ = _grips(data, slot)
        # Points only a tool estimated (no guide for the class, detected from layers) may sit on a knee or a skirt: they go
        # on the Agent's key board as open "?" circles and never on the sheet the image model is told to follow (review3 H3).
        estimated = bool(grips) and _grip_info(data, slot)["source"] in guessed_sources
        for name, board in boards.items():
            board.alpha_composite(crop, (x, y))
            draw = ImageDraw.Draw(board)
            if name == "key" or (name == "pose_grip" and not estimated):
                for n, (gx, gy) in enumerate(grips, 1):
                    cx, cy = x + (gx - left) * zoom, y + (gy - top) * zoom
                    r = max(3, zoom * 2)
                    if estimated:
                        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 0, 255, 255), width=max(1, zoom // 2))
                        draw.text((cx + r + 2, cy - r - 2), f"{n}?" if len(grips) > 1 else "?", fill=(255, 0, 255, 255))
                        continue
                    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 0, 255, 255))
                    if name == "key" and len(grips) > 1:
                        draw.text((cx + r + 2, cy - r - 2), str(n), fill=(255, 0, 255, 255))
            if name == "key":
                draw.rectangle((x, y, x + cw * zoom - 1, y + ch * zoom - 1), outline=(255, 230, 120, 255))
                draw.text((x + 4, y + 4), f"{k + 1}: #{slot + 1} f{slot:04d}", fill=(255, 255, 255, 255))
        info = _grip_info(data, slot)
        cells.append(dict(index=k + 1, row=prow + 1, col=pcol + 1, slot=slot, frame=slot + 1, action=action_of.get(slot), pose=kinds[k],
                          cell=[x, y, x + cw * zoom, y + ch * zoom], grips=grips, grip_source=info["source"], grip_kind=info["kind"],
                          grip_estimated=estimated))
    for name, board in boards.items():
        board.convert("RGB").save(target / f"{name}.png")
    anchor = None if is_pilot else _anchor_board(design, data, target / "anchor.png")
    identity = (data.get("character") or {}).get("identity") or ""
    if not identity or "TODO" in identity:
        identity = "(write the character's look here from the visual bible before drawing)"
    style = _style_line(design)
    warnings, notes = split_groups(design, data, chosen, groups)
    guessed = [n for n in names if n in plans.inferred_actions(design)]
    if guessed:
        warnings.append(f"这个职业没有手写指南：「{'、'.join(guessed)}」的分段是工具按预设和画面测量推断的，没有逐帧核实。"
                        "先看原版总图（materials/<工程>_source 里的 contact 图或 dnfmodel classdb --project 的说明）确认这几帧确实是这个动作，"
                        "不对就改 clips.json 再出表。")
    stale = {n: v for n, v in plans.stale_reference(design, data).items() if n in names or set(v[0]) & set(chosen)}
    if stale:
        warnings.append("小样参考图（pilot/index.json）是建工程时的旧分段：" + "；".join(
            f"「{n}」当时是第 {frames_text([s + 1 for s in old])} 帧，现在 clips.json " + (f"是第 {frames_text([s + 1 for s in new])} 帧" if new else "没有这一组")
            for n, (old, new) in stale.items()) + "。这次按 clips.json 出表，别再拿旧的 clean/gear 参考图对照。")
    estimated = [c["slot"] for c in cells if c["grip_estimated"]]
    if estimated:
        warnings.append(f"第 {frames_text(sorted(s + 1 for s in estimated))} 帧的握点是工具估计的，没人在原版上核对过，可能落在膝盖、裙摆上。"
                        "交给出图模型的姿势图没画这些点，提示词也不让模型把拳头放上去，这几格的手照原版姿势画。"
                        "先看 key.png 上带“?”的空心圈和原版：点确实在原版的手上，就用 dnfmodel sheet targets "
                        f"{row['id']} --set <文件序号>:x,y 登记后重新 plan；这一帧手里没拿东西就用 --none <文件序号>。")
    dotted = [c for c in cells if c["grips"] and not c["grip_estimated"]]
    if dotted and len(dotted) < len(cells):
        fist_line = (" A magenta dot marks where a\n  closed bare fist goes (the game draws the weapon into that fist): put the centre of the fist on"
                     " the dot. Cells without a dot:\n  keep both hands exactly where the sprite's hands are. No weapon, no props.")
    elif dotted:
        fist_line = (" A magenta dot marks where a\n  closed bare fist goes (the game draws the weapon into that fist): put the centre of the fist on"
                     " the dot. No weapon, no props.")
    else:
        fist_line = " No weapon, no props."
    motion, rules_text, rule_rows = _motion_lines(data, cells, groups, design, plans.inferred_actions(design), warnings)
    refs = [p for p in (env.DESIGN / design).glob("front.*")]
    alerts = "".join(f"\n> 注意：{w}\n" for w in warnings) + "".join(f"\n> 说明：{n}\n" for n in notes)
    prompt = PROMPT.format(title=f"{row['name']} · {'、'.join(names) or '指定帧'}", identity=identity, style=style, motion=motion,
                           count=len(chosen), cols=cols, rows=rows, pose_file=env.rel(target / "pose_grip.png"),
                           key_file=env.rel(target / "key.png"), project=row["id"], batch=batch,
                           identity_source=env.rel(refs[0]) if refs else "玩家给的参考图或已确认的小样",
                           alerts=alerts, layout=_layout_line(cells), index=_index_table(cells), rules=rules_text, fist_line=fist_line)
    if anchor:
        prompt = prompt.replace("Image 1 is the only authority for the character:",
                                "Image 3 shows frames of this character the player already approved: match their size, palette, "
                                "line weight and pixel density exactly. Image 1 is the authority for the character:")
        prompt = prompt.replace("拿到图后保存为 PNG", f"另附图 3：`{env.rel(anchor)}`（玩家确认过的小样帧，保证跨批次一致）。\n\n拿到图后保存为 PNG")
    (target / "prompt.md").write_text(prompt, "utf-8", newline="\n")
    record = dict(schema=2, batch=batch, actions=names, slots=chosen, cols=cols, rows=rows, zoom=zoom, cell=[cw, ch],
                  board=[width, height], world_window=[left, top, right, bottom], cells=cells, created=now(), pilot=is_pilot,
                  frames_text=frames_text([s + 1 for s in chosen]), warnings=warnings, notes=notes, rules=rule_rows)
    write_json(target / "batch.json", record)
    return dict(batch=batch, folder=env.rel(target), slots=chosen, actions=names, pose=env.rel(target / "pose_grip.png"),
                frames_text=frames_text([s + 1 for s in chosen]), warnings=warnings, notes=notes,
                cells=[{k: c[k] for k in ("index", "row", "col", "frame", "action", "pose")} for c in cells],
                targets_detected=[s + 1 for s in detected],
                targets_estimated=sorted(s + 1 for s in estimated),
                no_target=[c["slot"] + 1 for c in cells if c["grip_kind"] == "unknown"] if data.get("weapon") else [],
                anchor=env.rel(anchor) if anchor else None,
                pose_plain=env.rel(target / "pose.png"), key=env.rel(target / "key.png"), prompt=env.rel(target / "prompt.md"),
                pilot=is_pilot)


def _anchor_board(design, data, path, limit=6):
    """The player's approved frames side by side on gray, as the style anchor for later sheets. None before approval."""
    approved = plans.load(design).get("approved_actions") or {}
    groups = plans.clips(design)
    native = out_dir(design, data) / "native_frames"
    slots = [s for name in approved for s in groups.get(name, []) if (native / f"{s:04d}.png").is_file()]
    if not slots:
        return None
    step = max(1, len(slots) // limit)
    images = [Image.open(native / f"{s:04d}.png").convert("RGBA") for s in slots[::step][:limit]]
    boxes = [visible_box(im.getchannel("A")) for im in images]
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    left, top = min(b[0] for b in boxes) - 8, min(b[1] for b in boxes) - 8
    right, bottom = max(b[2] for b in boxes) + 8, max(b[3] for b in boxes) + 8
    zoom = 3
    w, h = (right - left) * zoom, (bottom - top) * zoom
    board = Image.new("RGBA", (w * len(images), h), GRAY + (255,))
    for k, im in enumerate(images):
        board.alpha_composite(im.crop((left, top, right, bottom)).resize((w, h), Image.Resampling.NEAREST), (k * w, 0))
    board.convert("RGB").save(path)
    return path


def _style_line(design):
    from . import brief as briefs
    try:
        data = briefs.load(design)
    except UserError:
        return "Style: Dungeon Fighter-like pixel sprite, readable at small size."
    preset = briefs.answer(data, "style.preset") or "dnf_pixel"
    notes = briefs.answer(data, "style.notes")
    words = {"dnf_pixel": "Style: Dungeon Fighter-like pixel sprite, limited palette, crisp dark outlines, readable at small size.",
             "faithful": "Style: as close to Image 1's own rendering as a small sprite allows, crisp outlines.",
             "anime_pixel": "Style: fine anime pixel art, bright colors, clean thin outlines.",
             "chibi": "Style: chibi proportions as in Image 1, keep them identical in every cell.",
             "custom": "Style: as described by the player below."}.get(preset, "")
    return words + (f" Player's notes: {notes}." if notes and notes != "none" else "")


def frames_text(frames, en=False):
    """Player frame numbers as text: three or more in a row as a range, everything else one by one, so frames 19 and 25 are
    never written as '19-25'. en: for the model prompt ('19 and 25', '43-48 and 49')."""
    nums = sorted({int(f) for f in frames})
    parts, k = [], 0
    while k < len(nums):
        j = k
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        if j - k >= 2:
            parts.append(f"{nums[k]}{'-' if en else '–'}{nums[j]}")
        else:
            parts += [str(n) for n in nums[k:j + 1]]
        k = j + 1
    if not en:
        return "、".join(parts)
    if len(parts) < 2:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


POSES = {"upright": ("standing or crouching poses", "站立或下蹲"), "air": ("poses high in the air", "高高腾空"),
         "lying": ("lying or stretched-out low poses", "躺倒或贴地横向")}


def _rules():
    """kit/motion.py, the one entry point for motion rules (no game client needed)."""
    _kit()
    from kit import motion
    return motion


def _standing(design, data, groups):
    """(visible height, ground line) of the class's own standing pose: the first frame of the project's first idle group."""
    motion = _rules()
    for name, group in groups.items():
        if motion.rules_for(name, data, slots=group)["family"] in ("idle", "battle_idle"):
            try:
                box = visible_box(original(design, data, group[0]).getchannel("A"))
            except UserError:
                continue
            if box:
                return box[3] - box[1], box[3]
    return None


def pose_kinds(design, data, boxes, groups):
    """upright, air or lying per original frame, from its visible box against the class's standing pose (height and
    ground line): lying is low and long (under 0.62 of the standing height and at least 1.55 times as wide as high), air is
    far above the ground line (more than 0.45 of the standing height). Wide running strides, low lunges at 1.3-1.5 and
    ordinary jumps 0.2-0.36 above the ground (female gunner, mage, slayer originals) stay upright, so a run or a jump is
    not torn across rows; a knock-down, a slide or a flip is split off. Trial limits from four classes' originals."""
    ref = _standing(design, data, groups)
    height, ground = ref if ref else (max(b[3] - b[1] for b in boxes), max(b[3] for b in boxes))
    kinds = []
    for b in boxes:
        w, h = b[2] - b[0], b[3] - b[1]
        kinds.append("lying" if h < 0.62 * height and w >= 1.55 * h else "air" if ground - b[3] > 0.45 * height else "upright")
    return kinds


def layout(kinds, cols=None):
    """(reading order as indexes into kinds, (row, col) per cell in that order, cols). One kind: the plain grid. Several:
    each kind in its own rows, kinds in the order they first appear; the grid is as wide as the largest kind (at most 6)
    unless cols is given."""
    seen = list(dict.fromkeys(kinds))
    n = len(kinds)
    if len(seen) == 1:
        cols = cols or min(4, n)
        return list(range(n)), [(k // cols, k % cols) for k in range(n)], cols
    blocks = [[i for i in range(n) if kinds[i] == kind] for kind in seen]
    cols = cols or min(6, max(len(b) for b in blocks))
    order, places, row = [], [], 0
    for block in blocks:
        for k, i in enumerate(block):
            order.append(i)
            places.append((row + k // cols, k % cols))
        row += (len(block) + cols - 1) // cols
    return order, places, cols


def split_groups(design, data, slots, groups):
    """(warnings, notes) about action groups this batch takes only part of. A part of an undrawn group is a split made to fill
    a sheet (warning); a part of a drawn group riding along in another action's sheet is filler (warning); a part of a drawn
    group on its own sheet is a repair (note: replay the whole group afterwards)."""
    have = plans.drawn(design, data)
    batch = set(slots)
    warnings, notes = [], []
    touched = [name for name, group in groups.items() if batch & set(group)]
    for name, group in groups.items():
        mine = [s for s in group if s in batch]
        if not mine or len(mine) == len(group):
            continue
        rest = [s for s in group if s not in batch]
        whole = frames_text([s + 1 for s in group])
        others = [n for n in touched if n != name]
        if all(s in have for s in rest) and others:
            warnings.append(f"「{name}」只有第 {frames_text([s + 1 for s in mine])} 帧，混在「{'、'.join(others)}」的表里：返修这几帧请单独出表"
                            f"（--slots {','.join(map(str, mine))}），不要把别的动作的帧塞进来凑数。")
        elif all(s in have for s in rest):
            notes.append(f"局部返修：「{name}」这批只重画第 {frames_text([s + 1 for s in mine])} 帧，同组第 {whole} 帧的其余帧已画好；"
                         "导入后连同前后帧整组回放（导入会按整组重新检查）。")
        else:
            warnings.append(f"「{name}」被拆开了：这批只有第 {frames_text([s + 1 for s in mine])} 帧，同组第 {frames_text([s + 1 for s in rest])} "
                            f"帧不在这批，也还没画好。一个动作整组放进同一张表，不要拆开去填满别的表；用 --clip {name} 单独出这一组。")
    loose = [s for s in slots if not any(s in g for g in groups.values())]
    if loose:
        warnings.append(f"第 {frames_text([s + 1 for s in loose])} 帧不属于任何动作分段，先核对 clips.json，别把它们塞进别的动作表凑数。")
    return warnings, notes


def _cells_en(indexes):
    text = frames_text(indexes, en=True)
    return ("Cell " if len(indexes) == 1 else "Cells ") + text


POSE_SPLIT = 0.18  # TRIAL: outline change (aligned XOR share) from the first frame of a run that starts another pose. Measured
                   # on the client: breathing idles of 5 classes stay at or under 0.144 (女格斗家 battle idle); the inferred
                   # 女圣职者 待机 1-9 jumps to 0.195-0.38 when the hand goes to the chin (regression D-15).
HELD_FAMILIES = ("idle", "battle_idle")  # motion_rules families whose prompt asks for one pose held through the group


def pose_runs(design, data, group):
    """Runs of the original's frames that hold one pose: [[slot, ...], ...] in order; a single run when the pose holds (or
    the original frames cannot be read)."""
    from .motion import _xor_aligned
    masks = []
    for s in group:
        path = plans._reference_frame(design, data, s)
        if not path.is_file():
            return [list(group)]
        with Image.open(path) as im:
            masks.append(np.asarray(im.convert("RGBA").getchannel("A")) >= 128)
    runs, first = [[group[0]]], 0
    for k in range(1, len(group)):
        if _xor_aligned(masks[first], masks[k]) > POSE_SPLIT:
            runs.append([group[k]])
            first = k
        else:
            runs[-1].append(group[k])
    return runs


def _motion_lines(data, cells, groups, design=None, inferred=(), warnings=None):
    """(model prompt lines, the agent's rules section, per-action rule records). For the model: per action, which cells and
    a few spatial and phase relations from the shared rules; numbers stay out. For the agent: class facts with sources.
    An inferred group (no hand-written guide) whose original changes pose inside it gets per-cell pose lines instead of the
    family's "one held pose" rules, and a warning appended to `warnings`."""
    motion = _rules()
    by_action = {}
    for c in cells:
        by_action.setdefault(c["action"], []).append(c)
    lines, text, records, shown = [], [], [], set()
    for name, mine in by_action.items():
        group = groups.get(name) or [c["slot"] for c in mine]
        rule = motion.rules_for(name or "", data, slots=group)
        frames = [c["frame"] for c in mine]
        head = f"- {_cells_en([c['index'] for c in mine])} ("
        game = f"game frame{'s' if len(frames) > 1 else ''} {frames_text(frames, en=True)}"
        head += f"'{name}', {game}" if name else f"{game}, no action group"
        if name and len(mine) < len(group):
            head += f"; only {'this frame' if len(mine) == 1 else 'these frames'} of a {len(group)}-frame action, matching the frames around them"
        lines.append(head + "):")
        # Only the families whose rules say "one pose, breathing" (idle, battle idle): a run or an attack changes pose anyway.
        held = rule["family"] in HELD_FAMILIES
        runs = pose_runs(design, data, group) if design and held and name in inferred and len(group) > 1 else [group]
        if len(runs) > 1:
            index = {c["slot"]: c["index"] for c in mine}
            lines.append("  - The pose changes inside this action: copy each cell's sprite pose exactly, arms and hands included;"
                         " do not hold one pose through all of these cells. Feet stay where each sprite's feet are.")
            for run in runs:
                cells_here = [index[s] for s in run if s in index]
                if cells_here:
                    lines.append(f"  - {_cells_en(cells_here)}: " + ("one held pose, as in those sprites, only breathing between them."
                                                                    if len(cells_here) > 1 else "this pose, as in that sprite."))
            if warnings is not None:
                warnings.append(f"「{name}」的分段是推断的，原版在这一组里换了姿势：" + "；".join(
                    f"第 {frames_text([s + 1 for s in run])} 帧" for run in runs) + " 各是一个姿势（原版轮廓变化超过试验阈值 "
                    f"{round(POSE_SPLIT * 100)}%）。提示词已按格写姿势，没有要求整组保持同一姿势；先看原版总图，确实是两个动作就拆开 clips.json 再出表。")
        else:
            lines += [f"  - {p}" for p in rule["prompt"]]
        label = name or "未分段的帧"
        where = f"第 {frames_text(frames)} 帧" + (f"（整组第 {frames_text([s + 1 for s in group])} 帧）" if name and len(mine) < len(group) else "")
        text.append(f"- 「{label}」{where}：{rule['family_label']}，{'循环' if rule['loop'] else '单次'}。复核：{rule['review']}")
        if rule["class_label"] and rule["guide"] and not shown:
            text.insert(0, f"职业规则：{rule['class_label']}，指南见 dnfmodel Skill 的 {rule['guide']}。")
            shown.update(f["text"] for f in rule["facts"] if f["scope"] == "class")
            text[1:1] = [f"- 本职业通用{'已知' if f['kind'] == 'known' else '推断'}：{f['text']}（来源：{f['source']}）"
                         for f in rule["facts"] if f["scope"] == "class"] + [""]
        if rule["gap"]:
            text.append(f"  - 缺口：{rule['gap']}通用降级说明见 dnfmodel Skill 的 {rule['fallback_guide']}")
        for f in rule["facts"]:
            if f["text"] not in shown:
                text.append(f"  - {'已知' if f['kind'] == 'known' else '推断'}：{f['text']}（来源：{f['source']}）")
        records.append(dict(action=name, frames=frames, family=rule["family"], source=rule["source"], matched=rule["matched"],
                            guide=rule["guide"], gap=rule["gap"], version=rule["version"]))
    return "\n".join(lines), "\n".join(text), records


def _layout_line(cells):
    """For mixed pose kinds: which cells each row holds, so the model keeps the rows (and leaves short rows short)."""
    if len({c["pose"] for c in cells}) < 2:
        return ""
    rows = {}
    for c in cells:
        rows.setdefault(c["row"], []).append(c)
    parts = [f"row {r} holds {_cells_en([c['index'] for c in rc]).lower()} ({POSES[rc[0]['pose']][0]})" for r, rc in sorted(rows.items())]
    return (" The rows are grouped by pose height: " + "; ".join(parts) + ". Short rows stay short: leave the rest of the row "
            "empty, never move a figure into another row.")


def _index_table(cells):
    rows = ["| 格子 | 行 | 列 | 工作台帧号 | 文件序号 | 动作 | 原版姿态 |", "|---|---|---|---|---|---|---|"]
    rows += [f"| {c['index']} | {c['row']} | {c['col']} | 第 {c['frame']} 帧 | {c['slot']} | {c['action'] or '（未分段）'} | {POSES[c['pose']][1]} |"
             for c in cells]
    return "\n".join(rows)


# ---------------------------------------------------------------- import: matting and figures


def _load_sheet(path, background="auto"):
    """RGBA float arrays (premultiplied colour, alpha 0..1) with the background removed and matting noise dropped."""
    image = Image.open(path)
    rgba = np.asarray(image.convert("RGBA"), np.float32) / 255
    alpha = rgba[..., 3].copy()
    rgb = rgba[..., :3].copy()
    transparent = (alpha < 0.06).mean() > 0.05
    info = dict(size=list(image.size), background="transparent" if transparent else None)
    if background == "auto":
        background = "transparent" if transparent else "flat"
    if background != "transparent":
        if background == "flat":
            border = np.concatenate([rgb[:6].reshape(-1, 3), rgb[-6:].reshape(-1, 3), rgb[:, :6].reshape(-1, 3), rgb[:, -6:].reshape(-1, 3)])
            key = np.median(border, 0)
        else:
            text = background.lstrip("#")
            key = np.array([int(text[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255
        distance = np.abs(rgb - key).max(2)
        soft = np.clip((distance - 0.05) / 0.10, 0, 1)
        alpha = np.minimum(alpha, soft)
        # Unmix the key colour from soft edge pixels so no grey or green halo survives.
        a = np.maximum(alpha, 1e-3)[..., None]
        rgb = np.clip((rgb - (1 - a) * key) / a, 0, 1)
        info["background"] = "#%02x%02x%02x" % tuple(int(round(v * 255)) for v in key)
    noise = (alpha > 0) & (alpha < NOISE / 255)
    info["noise_pixels_dropped"] = int(noise.sum())
    alpha[alpha < NOISE / 255] = 0
    fringe = _fringe(rgb, alpha)
    info["fringe_pixels_dropped"] = int(fringe.sum())
    alpha[fringe] = 0
    return rgb, alpha, info


def _fringe(rgb, alpha):
    """A matting halo: vivid pixels of one hue along the figure's outer edge that the inside of the figure never uses.

    AI matting often leaves a red, magenta or green rim (the colour of the background it was cut from). It sits on the
    outermost two or three pixels and its hue is absent from the costume, so a hue the costume does use is never touched.
    """
    from scipy import ndimage
    mask = alpha >= 0.16
    if mask.sum() < 200:
        return np.zeros_like(mask)
    inner = ndimage.binary_erosion(mask, iterations=3)
    edge = mask & ~inner
    mx, mn = rgb.max(2), rgb.min(2)
    sat = (mx - mn) / np.maximum(mx, 1e-3)
    d = np.maximum(mx - mn, 1e-6)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    hue = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    vivid = (sat > 0.55) & (mx > 0.4)
    candidates = edge & vivid
    if candidates.sum() < max(30, 0.003 * edge.sum()):
        return np.zeros_like(mask)
    bins = (hue // 15).astype(int) % 24
    hist = np.bincount(bins[candidates], minlength=24)
    top = int(hist.argmax())
    band = [(top + k) % 24 for k in (-1, 0, 1)]
    in_band = np.isin(bins, band)
    if hist[band].sum() < 0.4 * candidates.sum():
        return np.zeros_like(mask)
    solid = inner & (alpha >= 0.9)  # a halo is half transparent even where it fills a gap between limbs
    costume = (solid & in_band & vivid).sum() / max(solid.sum(), 1)
    if costume > 0.004:  # the costume itself uses this colour: never erase it
        return np.zeros_like(mask)
    return edge & in_band & (sat > 0.4)


def _components(mask, link):
    from scipy import ndimage
    grown = ndimage.binary_dilation(mask, iterations=link) if link else mask
    labels, count = ndimage.label(grown, structure=np.ones((3, 3)))
    labels = labels * mask
    boxes = ndimage.find_objects(labels)
    rows = []
    for k, sl in enumerate(boxes, 1):
        if sl is None:
            continue
        area = int((labels[sl] == k).sum())
        if area:
            rows.append(dict(box=[sl[1].start, sl[0].start, sl[1].stop, sl[0].stop], area=area))
    return rows


def _gap(a, b):
    dx = max(0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0, max(a[1], b[1]) - min(a[3], b[3]))
    return max(dx, dy)


def find_figures(alpha, expected, link=None, rows_hint=None):
    """Boxes of the figures on a sheet in reading order (rows top to bottom, left to right). Irregular grids are fine.

    Rows are found from where the figures stand (the bottom of each box), not from their centres: a lying pose next to a
    standing one has its centre far lower, and grouping by centres put the standing figure of a fall sheet into its own
    row ahead of the three lying ones. With the sheet's planned row count the largest gaps between ground lines split it."""
    h, w = alpha.shape
    mask = alpha >= VISIBLE / 255
    link = link if link is not None else max(3, int(round(0.008 * max(h, w))))
    rows = _components(mask, link)
    if not rows:
        raise UserError("图里没有找到人物。检查背景是否纯色或透明。")
    big = max(r["area"] for r in rows)
    rows = [r for r in rows if r["area"] >= 0.02 * big]  # specks and stray strokes
    # Detached pieces (a hair strand, a ribbon) join the nearest figure while there are more pieces than frames.
    while len(rows) > expected:
        rows.sort(key=lambda r: r["area"])
        small = rows.pop(0)
        target = min(rows, key=lambda r: _gap(r["box"], small["box"]))
        if _gap(target["box"], small["box"]) > 6 * link and small["area"] > 0.25 * big:
            rows.append(small)
            break
        b = target["box"]
        target["box"] = [min(b[0], small["box"][0]), min(b[1], small["box"][1]), max(b[2], small["box"][2]), max(b[3], small["box"][3])]
        target["area"] += small["area"]
    rows.sort(key=lambda r: r["box"][3])
    heights = sorted(r["box"][3] - r["box"][1] for r in rows)
    tallest = heights[-1]
    bottoms = [r["box"][3] for r in rows]
    gaps = [(bottoms[k + 1] - bottoms[k], k) for k in range(len(rows) - 1)]
    if rows_hint and 1 < rows_hint <= len(rows):
        cuts = sorted(k for _, k in sorted(gaps, reverse=True)[:rows_hint - 1])
        # Only real breaks: a gap smaller than a third of the tallest figure is a pose in the air, not a new row.
        cuts = [k for k in cuts if bottoms[k + 1] - bottoms[k] > tallest / 3]
    else:
        cuts = [k for gap, k in gaps if gap > 0.45 * tallest]
    lines, start = [], 0
    for k in cuts:
        lines.append(rows[start:k + 1])
        start = k + 1
    lines.append(rows[start:])
    ordered = [r for line in lines for r in sorted(line, key=lambda r: r["box"][0])]
    return [r["box"] for r in ordered], len(lines)


def _segments_board(rgb, alpha, boxes, slots, path, problems=()):
    h, w = alpha.shape
    show = np.dstack([rgb, alpha])
    base = Image.new("RGBA", (w, h), (60, 66, 80, 255))
    base.alpha_composite(Image.fromarray((show * 255).astype(np.uint8), "RGBA"))
    draw = ImageDraw.Draw(base)
    for k, box in enumerate(boxes):
        bad = k in problems
        draw.rectangle(box, outline=(255, 80, 80, 255) if bad else (255, 230, 120, 255), width=3)
        label = f"{k + 1}: #{slots[k] + 1}" if k < len(slots) else f"{k + 1}: ?"
        draw.rectangle((box[0], box[1], box[0] + 8 * len(label) + 6, box[1] + 14), fill=(0, 0, 0, 200))
        draw.text((box[0] + 3, box[1] + 1), label, fill=(255, 255, 255, 255))
    scale = min(1.0, 1600 / max(w, h))
    if scale < 1:
        base = base.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    base.convert("RGB").save(path)


# ---------------------------------------------------------------- import: one figure to one frame


def _downscale(rgb, alpha, scale, line_keep=0.35):
    """Premultiplied box downscale that keeps thin dark lines, then hard alpha and no specks: a crisp sprite."""
    from scipy import ndimage
    h, w = alpha.shape
    size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
    pre = np.dstack([rgb * alpha[..., None], alpha]).astype(np.float32)
    small = np.stack([np.asarray(Image.fromarray(pre[..., c], "F").resize(size, Image.Resampling.BOX)) for c in range(4)], 2)
    a = small[..., 3]
    color = np.clip(small[..., :3] / np.maximum(a, 1e-4)[..., None], 0, 1)
    cell = max(1, int(round(1 / scale)))
    lum = np.where(alpha > 0.5, rgb.mean(2), 1.0).astype(np.float32)
    dark = ndimage.minimum_filter(lum, size=cell)
    small_dark = np.asarray(Image.fromarray(dark, "F").resize(size, Image.Resampling.BOX))
    current = color.mean(2)
    pull = np.clip(current - small_dark, 0, 1) * line_keep
    color = np.clip(color * (1 - pull / np.maximum(current, 1e-3))[..., None], 0, 1)
    solid = a >= 0.5
    labels, count = ndimage.label(solid, structure=np.ones((3, 3)))
    removed = 0
    if count > 1:
        sizes = np.bincount(labels.ravel())
        sizes[0] = 0
        main = sizes.argmax()
        near = ndimage.binary_dilation(labels == main, iterations=2)
        keep_ids = set(np.unique(labels[near])) | {i for i in range(1, count + 1) if sizes[i] >= 12}
        keep = np.isin(labels, list(keep_ids - {0}))
        removed = int((solid & ~keep).sum())
        solid &= keep
    out = np.zeros((size[1], size[0], 4), np.uint8)
    out[..., :3] = (color * 255).round().astype(np.uint8)
    out[..., 3] = solid * 255
    return Image.fromarray(out, "RGBA"), removed


POSE_IOU = 0.30        # TRIAL: a cell overlapping the original outline less than this does not show the same pose
BATCH_POSE_IOU = 0.50  # TRIAL: median of a batch below this: probably a sheet for another class or action (blind run: 0.43
                       # for a fighter sheet on swordman frames, 0.62-0.71 for the right class)


def _iou(a, b):
    inter = (a & b).sum()
    return float(inter / max((a | b).sum(), 1))


SCALE_GAP = 0.08   # TRIAL: the height scale and the sheet's own cell scale differing more than this needs a look (regression D-1:
                   # dragon girl and Doro 10-12 % under the cell scale, four ordinary characters within 2.4 %)
SCALE_WIN = 0.03   # TRIAL: the cell scale replaces the height scale when the body outlines fit better by at least this much
DRAWN_GAP = 0.08   # TRIAL: a batch this much taller or shorter (against the original) than the frames already drawn


def drawn_height_ratio(design, data, exclude=(), sample=40):
    """Median visible height of the frames already drawn (other than `exclude`) against the original's, over at most `sample`
    evenly spread frames, and how many were measured: (ratio, count), ratio None without any."""
    have = [s for s in sorted(plans.drawn(design, data)) if s not in set(exclude)]
    if len(have) > sample:
        have = [have[int(k * len(have) / sample)] for k in range(sample)]
    ratios = []
    for s in have:
        try:
            nb = visible_box(plans.frame_image(design, data, s).getchannel("A"))
            ob = visible_box(original(design, data, s).getchannel("A"))
        except (OSError, UserError, ValueError):
            continue
        if nb and ob and ob[3] - ob[1] > 0:
            ratios.append((nb[3] - nb[1]) / (ob[3] - ob[1]))
    return (float(np.median(ratios)) if ratios else None), len(ratios)


def _layout_scale(record, shape):
    """The scale the plan drew the sheet at (world px per picture px): the board was `zoom` times the world window, so a
    picture of the board's proportions at another size scales with it. None without a layout record or when the picture
    does not have the board's proportions (the model changed the layout, so its cells say nothing about size)."""
    if not record or not record.get("zoom") or not record.get("board"):
        return None
    width, height = record["board"]
    h, w = shape[:2]
    k = width / max(1, w)
    if abs((height / max(1, h)) / k - 1) > 0.03:
        return None
    return k / float(record["zoom"])


def _body_fit(rows, rgb, scale):
    """Median silhouette overlap with the original over the batch at this scale, after placing each figure on the original's
    feet: hats, horns, wings and big hair add to both outlines alike, so the scale whose body matches the original wins."""
    fits = []
    for r in rows:
        x0, y0, x1, y1 = r["box"]
        sprite, _ = _downscale(rgb[y0:y1, x0:x1], r["crop_alpha"], scale)
        if visible_box(sprite.getchannel("A")) is None:
            continue
        o_alpha = np.asarray(r["original"].getchannel("A")) >= VISIBLE
        ob = r["original_box"]
        fits.append(_place(sprite, o_alpha, (_feet_x(o_alpha, ob), ob[3]))[2])
    return float(np.median(fits)) if fits else 0.0


def _scale_check(record, shape, rgb, rows, height_scale, factor):
    """Regression D-1: scaling every figure to the original's height shrinks a character whose hat, horns, wings or hair make
    it taller than the original (Doro with her snowman hat to 0.80 of the approved drawing, the dragon girl to 0.86).
    The sheet's own layout gives a second scale; the one whose body fits the original's outline better is used. Returns
    dict(scale, height_scale, cell_scale, chosen, fit, note) or None when the sheet has no usable layout."""
    cell = _layout_scale(record, shape)
    if cell is None:
        return None
    out = dict(scale=height_scale, height_scale=round(height_scale, 4), cell_scale=round(cell, 4), chosen="height",
               gap=round(height_scale / cell - 1, 3), fit=None, note="")
    if abs(height_scale / cell - 1) <= SCALE_GAP:
        return out
    fit_h, fit_c = _body_fit(rows, rgb, height_scale), _body_fit(rows, rgb, cell)
    out["fit"] = dict(height=round(fit_h, 3), cell=round(fit_c, 3))
    taller = round((cell / height_scale - 1) * 100)  # how much taller than the original the cell scale makes the figure
    if fit_c >= fit_h + SCALE_WIN and factor == 1.0:
        out.update(scale=cell, chosen="cell")
        out["note"] = (f"按动作表格子的比例导入（缩放 {cell:.4f}），没有按身高缩放（{height_scale:.4f}）：按格子比例人物比原版"
                       f"{'高' if taller > 0 else '矮'} {abs(taller)}%，身体和原版轮廓更吻合（重合 {round(fit_c * 100)}% 对 "
                       f"{round(fit_h * 100)}%），多半是帽子、角、翅膀或发型让人物显得更高。看检查图确认大小对；要按身高缩放就加 --scale {height_scale:.4f}。")
    else:
        out["note"] = (f"按身高统一缩放为 {height_scale:.4f}，和动作表格子的比例（{cell:.4f}）差 {abs(round(out['gap'] * 100))}%。"
                       f"轮廓对比更像按身高（重合 {round(fit_h * 100)}% 对 {round(fit_c * 100)}%）。如果角色确实戴帽子、有角、翅膀或高发型，"
                       f"按身高缩放会把人物整体缩小；看检查图，确实小了就加 --scale {cell:.4f} 重新导入。")
    return out


def _place(sprite, origin_mask, feet, search=(14, 3)):
    """Offset of the sprite on the 500x500 canvas: feet on the original's ground line and feet centre, then a small search
    for the best silhouette overlap with the original pose. Returns (x, y, overlap)."""
    alpha = np.asarray(sprite.getchannel("A")) >= VISIBLE
    box = visible_box(sprite.getchannel("A"))
    if box is None:
        raise UserError("这一格切出来是空的。")
    ox, oy = feet
    fx = _feet_x(alpha, box)
    base_x, base_y = int(round(ox - fx)), int(round(oy - box[3]))
    best = (-1.0, base_x, base_y)
    h, w = alpha.shape
    total = alpha.sum() + origin_mask.sum()
    for dy in range(-search[1], search[1] + 1):
        for dx in range(-search[0], search[0] + 1):
            x, y = base_x + dx, base_y + dy
            x0, y0, x1, y1 = max(0, x), max(0, y), min(CANVAS, x + w), min(CANVAS, y + h)
            if x0 >= x1 or y0 >= y1:
                continue
            inter = (alpha[y0 - y:y1 - y, x0 - x:x1 - x] & origin_mask[y0:y1, x0:x1]).sum()
            iou = inter / max(total - inter, 1)
            score = iou - 0.012 * abs(dy) - 0.001 * abs(dx)
            if score > best[0]:
                best = (score, x, y)
    _, x, y = best
    inter = 0
    x0, y0, x1, y1 = max(0, x), max(0, y), min(CANVAS, x + w), min(CANVAS, y + h)
    if x0 < x1 and y0 < y1:
        inter = (alpha[y0 - y:y1 - y, x0 - x:x1 - x] & origin_mask[y0:y1, x0:x1]).sum()
    return x, y, float(inter / max(total - inter, 1))


SHORT = ("简写是 文件序号:x,y，多帧用分号隔开，例如 9:196,372;10:740,372。两只拳头用 | 隔开，按握点 1、2 的顺序：9:196,372|240,380；"
         "只给第 2 个握点：9#2:240,380。")


def _parse_points(text):
    """'9:196,372|240,380;10#2:740,372' -> {9: [[196, 372], [240, 380]], 10: [None, [740, 372]]}."""
    out = {}
    for part in str(text).replace("；", ";").replace("，", ",").replace("：", ":").replace("｜", "|").split(";"):
        if not part.strip():
            continue
        try:
            head, body = part.split(":", 1)
            slot, _, nth = head.strip().partition("#")
            hands = [[float(v) for v in xy.strip().strip("()").split(",")] for xy in body.split("|")]
            if any(len(h) != 2 for h in hands):
                raise ValueError
            if nth:
                if len(hands) != 1 or int(nth) < 1:
                    raise ValueError
                hands = [None] * (int(nth) - 1) + hands
            out[int(slot)] = hands
        except ValueError:
            raise UserError(f"看不懂“{part.strip()}”。{SHORT}") from None
    return out


def _hands(o):
    """The fists given for one frame, one entry per grip (None: not given): JSON {"hands": [[x, y], null]} or the older
    {"hand": [x, y], "grip": k}."""
    if o.get("hands") is not None:
        return [None if h is None else [float(h[0]), float(h[1])] for h in o["hands"]]
    if o.get("hand"):
        k = int(o.get("grip", 0))
        return [None] * k + [[float(o["hand"][0]), float(o["hand"][1])]]
    return []


def _load_overrides(value):
    """JSON (text or file) {slot: {hands | hand, grip, dx, dy, scale, align}}, or the short form for fists (see SHORT)."""
    if not value:
        return {}
    path = Path(value)
    text = path.read_text("utf-8") if path.is_file() else str(value)
    if not text.lstrip().startswith("{"):
        try:
            return {slot: {"hands": hands} for slot, hands in _parse_points(text).items()}
        except UserError as exc:
            raise UserError(f"--anchors {exc}") from None
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise UserError(f"--anchors 的 JSON 有误（{exc}）。也可以用简写：{SHORT}") from None
    return {int(k): v for k, v in data.items()}


def _shape(box):
    w, h = box[2] - box[0], box[3] - box[1]
    return float(np.log(max(w, 1) / max(h, 1)))


def _pose_order(rows, slots, given=False):
    """Does every cut figure have the outline of the pose planned for its cell? A lying figure read as a standing one (or the
    other way round) means the reading order is off. Returns None, or the mismatching cells, the order the outlines suggest
    and a sentence for the agent. The suggestion is never applied silently."""
    from scipy.optimize import linear_sum_assignment
    fig = [_shape(visible_box(r["crop_alpha"] * 255)) for r in rows]
    ori = [_shape(r["original_box"]) for r in rows]
    bad = [k for k in range(len(rows)) if abs(fig[k] - ori[k]) > 0.6]  # aspect differs more than 1.8x
    if not bad:
        return None
    # Squared distance in reading order: figures of the same outline keep their relative order.
    cost = np.array([[abs(fig[i] - ori[j]) + 0.005 * (i - j) ** 2 for j in range(len(rows))] for i in range(len(rows))])
    figs, cells = linear_sum_assignment(cost)
    best = [None] * len(rows)
    for i, j in zip(figs, cells):
        best[i] = slots[j]
    better = sum(abs(fig[i] - ori[slots.index(best[i])]) > 0.6 for i in range(len(rows))) < len(bad)
    text = ("第 " + "、".join(f"{k + 1} 个人物（对第 {slots[k] + 1} 帧）" for k in bad) + " 的轮廓和原版姿势对不上"
            "（一个躺着一个站着，或宽窄差一倍以上），切图顺序可能错了。")
    if better and best != list(slots):
        text += f"按轮廓推断的顺序是 {','.join(map(str, best))}。"
    elif given:
        text += "顺序是指定的，按指定的导入；如果确实画错了姿势，重画这几格。"
    return dict(cells=bad, order=",".join(map(str, best if better else slots)), text=text)


def import_sheet(pid, image, batch=None, order=None, boxes=None, anchors=None, background="auto", scale=None, align="auto",
                 replace_approved=False, dry_run=False, link=None):
    """Cut the generated sheet into this batch's frames and write them. Returns the per-frame report."""
    row, design, data = _design(pid)
    image = Path(image)
    if not image.is_file():
        raise UserError(f"找不到图片 {image}。")
    if batch and (folder(design, batch) / "batch.json").is_file():
        record = read_json(folder(design, batch) / "batch.json")
        slots = list(record["slots"])
    else:
        record = None
        slots = plans.pilot(design, data)["slots"]
        batch = batch or "pilot"
    if order:
        slots = [int(x) for x in str(order).replace("，", ",").split(",") if x.strip()] if isinstance(order, str) else list(order)
    if not slots:
        raise UserError("不知道这张图对应哪些帧。先运行 dnfmodel sheet plan，或用 --order 列出帧号（文件序号）。")
    target = folder(design, batch)
    target.mkdir(parents=True, exist_ok=True)
    rgb, alpha, info = _load_sheet(image, background)
    manual = json.loads(Path(boxes).read_text("utf-8")) if boxes and Path(str(boxes)).is_file() else (json.loads(boxes) if boxes else None)
    if manual:
        found = [list(map(int, b)) for b in manual]
        line_count = None
    else:
        found, line_count = find_figures(alpha, len(slots), link, (record or {}).get("rows") if not order else None)
    if len(found) != len(slots):
        board = target / "segments.png"
        _segments_board(rgb, alpha, found, slots, board)
        raise UserError(f"图里找到 {len(found)} 个人物，这批要 {len(slots)} 帧。看 {env.rel(board)}：人物粘在一起时用 --boxes 给出每格的框，"
                        "漏画或多画时重出这张图，或用 --order 只导入画好的那几帧。")
    overrides = _load_overrides(anchors)
    protected = plans.protected_slots(design)
    blocked = [s for s in slots if s in protected]
    # Frames the player approved (the pilot, a confirmed group) are never overwritten by a later sheet that happens to cover
    # them: those cells are cut (they keep the grid in step) and left out, and the result says so. --replace-approved only
    # when the player asked for that redraw.
    keep_approved = sorted(blocked) if blocked and not replace_approved else []
    if keep_approved and len(keep_approved) == len(slots) and not dry_run:
        names = sorted({protected[s] for s in blocked})
        raise UserError(f"这张图的第 {frames_text([s + 1 for s in blocked])} 帧都已经由玩家确认（{'、'.join(names)}），没有别的帧可导入，什么也没写。"
                        "只有玩家要求重画时才加 --replace-approved。")
    # Per-frame measurements of the figure on the sheet and the original pose.
    rows = []
    for k, (slot, box) in enumerate(zip(slots, found)):
        x0, y0, x1, y1 = box
        a = alpha[y0:y1, x0:x1].copy()
        # A neighbouring figure reaching into this box is not part of this frame.
        from scipy import ndimage
        labels, count = ndimage.label(a >= VISIBLE / 255, structure=np.ones((3, 3)))
        if count > 1:
            sizes = np.bincount(labels.ravel())
            sizes[0] = 0
            main = sizes.argmax()
            near = ndimage.binary_dilation(labels == main, iterations=max(3, int(0.03 * max(a.shape))))
            keep = np.isin(labels, list(set(np.unique(labels[near])) - {0}))
            a[~ndimage.binary_dilation(keep, iterations=2)] = 0
        vb = visible_box(a * 255)
        if vb is None:
            raise UserError(f"第 {k + 1} 格是空的。")
        src = original(design, data, slot)
        ob = visible_box(src.getchannel("A"))
        if ob is None:
            raise UserError(f"原版第 {slot + 1} 帧是空的，这一帧不该出现在动作表里。")
        rows.append(dict(slot=slot, box=box, crop_alpha=a, height=vb[3] - vb[1], original_box=ob, original=src,
                         ratio=(ob[3] - ob[1]) / max(1, vb[3] - vb[1])))
    order_note = _pose_order(rows, slots, given=bool(order or manual))
    if order_note and not dry_run and not (order or manual):
        board = target / "segments.png"
        _segments_board(rgb, alpha, found, slots, board, order_note["cells"])
        raise UserError(order_note["text"] + f" 看 {env.rel(board)} 核对，确认后用 --order {order_note['order']} 导入（或先加 --dry-run 试切）。")
    factor = float(plans.load(design).get("height_factor", 1.0))
    ratios = sorted(r["ratio"] for r in rows)
    sheet_scale = float(scale) if scale else float(np.median(ratios)) * factor
    notes = []
    scale_check = None
    if not scale:
        scale_check = _scale_check(record, alpha.shape, rgb, rows, sheet_scale, factor)
        if scale_check:
            sheet_scale = scale_check["scale"]
            if scale_check.get("note"):
                notes.append(scale_check["note"])
    # Which fists the agent gave, and which of them have a target on the original: a fist without a target cannot be placed,
    # and saying "give the fist" again would ask for what is already there.
    pairs, untargeted = {}, []
    for r in rows:
        hands = _hands(overrides.get(r["slot"], {}))
        grips, _ = _grips(data, r["slot"])
        pairs[r["slot"]] = [(k, h, grips[k]) for k, h in enumerate(hands) if h is not None and k < len(grips)]
        extra = [k + 1 for k, h in enumerate(hands) if h is not None and k >= len(grips)]
        if extra:
            untargeted.append((r["slot"], extra, _grip_info(data, r["slot"])))
    if untargeted:
        lines = []
        for slot, extra, info in untargeted:
            have = _kit().label(info)
            lines.append(f"第 {slot + 1} 帧给了拳头 {'、'.join(map(str, extra))}，原版这帧{have}")
        notes.append("；".join(lines) + "。缺的是原版的握点目标，不是拳头位置：先看原版姿势图，用 dnfmodel sheet targets "
                     f"{row['id']} --set <文件序号>:x,y|x,y 登记（世界坐标），或 --detect 让工具从原版武器图层估计，再重新导入。")
    if align == "grip-feet":
        # One scale for the whole sheet from fist-to-ground distances, so the fists reach the grips with the feet on the
        # ground. Bounded: a bigger difference means the arms are drawn wrong and must be redrawn, not scaled away.
        solved = []
        for r in rows:
            vb = visible_box(r["crop_alpha"] * 255)
            for _, hand, grip in pairs[r["slot"]]:
                reach = (r["box"][1] + vb[3]) - hand[1]
                if reach > 0:
                    solved.append((r["original_box"][3] - grip[1]) / reach)
        if not solved:
            if overrides:
                raise UserError("--align grip-feet：给了拳头位置，但这些帧的原版没有对应的握点目标。" + (notes[-1] if untargeted else ""))
            raise UserError("--align grip-feet 需要在 --anchors 里给出拳头位置（图片像素坐标）。")
        want = float(np.median(solved))
        limit = 0.08
        bounded = min(max(want, sheet_scale * (1 - limit)), sheet_scale * (1 + limit))
        if bounded != want:
            notes.append(f"拳头到脚底的距离要求缩放 {round(want / sheet_scale * 100)}%，超出 ±8%，已限制在 {round(bounded / sheet_scale * 100)}%。"
                         "手臂和原版差得太多，应该重画手臂。")
        else:
            notes.append(f"按拳头和脚底统一缩放为身高匹配值的 {round(want / sheet_scale * 100)}%。")
        sheet_scale = bounded
    report, frames = [], []
    for k, r in enumerate(rows):
        slot = r["slot"]
        o = overrides.get(slot, {})
        x0, y0, x1, y1 = r["box"]
        s = sheet_scale * float(o.get("scale", 1.0))
        if abs(s / sheet_scale - 1) > 0.10:
            raise UserError(f"第 {slot + 1} 帧的 scale 修正超过 10%。比例差这么多应该重画这一帧，而不是缩放。")
        sprite, specks = _downscale(rgb[y0:y1, x0:x1], r["crop_alpha"], s)
        o_alpha = np.asarray(r["original"].getchannel("A")) >= VISIBLE
        ob = r["original_box"]
        feet = (_feet_x(o_alpha, ob), ob[3])
        grips, no_grip = _grips(data, slot)
        mine = pairs[slot]
        mode = o.get("align") or (align if align != "auto" else ("grip" if mine else "fit"))
        if mode == "grip-feet":
            mode = "grip" if mine else "fit"
        residual = []
        if mode == "grip":
            if not mine:
                if _hands(o):
                    raise UserError(f"第 {slot + 1} 帧给了拳头位置，但原版这帧{_kit().label(_grip_info(data, slot))}，没有可对的握点目标。"
                                    f"用 dnfmodel sheet targets {row['id']} --set {slot}:x,y 登记原版握点（世界坐标），或 --detect。")
                raise UserError(f"第 {slot + 1} 帧要按握点对齐，需要在 --anchors 里给出这一格拳头的位置（图片像素坐标）。")
            # Several fists: one translation for the whole figure (never a per-hand stretch), then how far each fist
            # still is from its grip. A big rest means the arms are drawn apart differently from the original.
            shifts = [(gx - (hx - x0) * s, gy - (hy - y0) * s) for _, (hx, hy), (gx, gy) in mine]
            px, py = int(round(np.mean([a for a, _ in shifts]))), int(round(np.mean([b for _, b in shifts])))
            residual = [(k, round(float(np.hypot(px + (hx - x0) * s - gx, py + (hy - y0) * s - gy)), 1))
                        for k, (hx, hy), (gx, gy) in mine]
            overlap = None
        elif mode == "feet":
            sb = visible_box(sprite.getchannel("A"))
            fx = _feet_x(np.asarray(sprite.getchannel("A")) >= VISIBLE, sb)
            px, py, overlap = int(round(feet[0] - fx)), int(round(feet[1] - sb[3])), None
        else:
            px, py, overlap = _place(sprite, o_alpha, feet)
        px += int(o.get("dx", 0))
        py += int(o.get("dy", 0))
        world = Image.new("RGBA", (CANVAS, CANVAS))
        _paste_clipped(world, sprite, px, py)
        nb = visible_box(world.getchannel("A"))
        if nb is None:
            raise UserError(f"第 {slot + 1} 帧放到画布外面去了，检查 --anchors 的偏移。")
        flags = []
        if scale_check and scale_check["chosen"] == "height" and scale_check.get("fit"):
            flags.append(f"整批按身高缩放，比动作表格子的比例{'小' if scale_check['gap'] < 0 else '大'} "
                         f"{abs(round(scale_check['gap'] * 100))}%：带帽子、角、翅膀或高发型的角色会被整体缩小，看说明和检查图")
        # How much of the placed figure lies on the original's outline, whatever the alignment: a cell drawn for another
        # action, another class or another cell order hardly overlaps (女格斗家 sheet on 女鬼剑 frames 153 and 157: 7%).
        pose_iou = _iou(np.asarray(world.getchannel("A")) >= VISIBLE, o_alpha)
        if pose_iou < POSE_IOU:
            flags.append(f"这一格的姿势和原版第 {slot + 1} 帧不像（轮廓重合 {round(pose_iou * 100)}%，低于试验阈值 {round(POSE_IOU * 100)}%）："
                         "可能放错了动作表、格子顺序或职业，先看检查图再决定，不要直接导入")
        rel = (nb[3] - nb[1]) / max(1, ob[3] - ob[1])
        if abs(r["ratio"] / np.median(ratios) - 1) > 0.12:
            flags.append(f"高度和本批其他帧差 {round((np.median(ratios) / r['ratio'] - 1) * 100)}%：姿势或比例可能不对，看图决定是否重画")
        foot_delta = nb[3] - ob[3]
        if abs(foot_delta) > 4:
            flags.append(f"脚底比原版{'低' if foot_delta > 0 else '高'} {abs(foot_delta)} px")
        if nb[0] <= 0 or nb[1] <= 0 or nb[2] >= CANVAS or nb[3] >= CANVAS:
            flags.append("人物碰到画布边缘，可能被裁切")
        if mode == "grip" and abs(foot_delta) > 6:
            flags.append("按握点对齐后脚底偏离：手臂长度和原版不同，应局部重画手臂，不要拉伸")
        if any(d > 4 for _, d in residual):
            flags.append("两只拳头不能同时对上握点（" + "，".join(f"握点{k + 1}差 {d} px" for k, d in residual)
                         + "）：两手间距和原版不同，局部重画手臂，不要拉伸或单独挪手")
        if _hands(o) and not mine and grips == []:
            flags.append("给了拳头位置但原版这帧没有握点目标，按轮廓放的")
        anchored = {k for k, _, _ in mine} if mode == "grip" else set()
        frames.append((slot, world))
        report.append(dict(slot=slot, frame=slot + 1, sheet_box=r["box"], scale=round(s, 4), offset=[px, py], align=mode,
                           height_vs_original=round(rel, 3), foot_delta=int(foot_delta), overlap=None if overlap is None else round(overlap, 3),
                           pose_overlap=round(pose_iou, 3),
                           grips=grips, grip_source=_grip_info(data, slot)["source"], no_grip=no_grip,
                           hands_anchored=sorted(k + 1 for k in anchored), grip_residual=residual or None,
                           specks_removed=specks, flags=flags))
    # Against the frames already in the project (other batches, frames placed directly): the same character must keep one
    # size (regression D-1/D-3: a pilot imported at 0.86 of the approved drawings beside them, with nothing said).
    existing, measured = drawn_height_ratio(design, data, exclude=slots)
    mine = float(np.median([f["height_vs_original"] for f in report])) if report else None
    if existing and mine and abs(mine / existing - 1) > DRAWN_GAP:
        diff = round((mine / existing - 1) * 100)
        suggest = sheet_scale * existing / mine
        notes.append(f"这一批人物是原版的 {mine:.2f} 倍高，工程里已有的 {measured} 帧画稿通常是 {existing:.2f} 倍：这批{'高' if diff > 0 else '矮'}了 "
                     f"{abs(diff)}%。同一个角色要一样大：已有画稿是对的就加 --scale {suggest:.4f} 重新导入；这批才是对的，就把已有画稿也按这个大小重做。")
        for f in report:
            f["flags"].append(f"和工程里已有画稿的身高差 {abs(diff)}%（见说明）")
    poses = [f["pose_overlap"] for f in report]
    if poses and float(np.median(poses)) < BATCH_POSE_IOU:
        notes.append(f"整批的轮廓和原版重合偏低（中位 {round(float(np.median(poses)) * 100)}%，同一职业的动作表一般在 60% 以上，试验阈值 "
                     f"{round(BATCH_POSE_IOU * 100)}%）：先确认这张动作表是给这个工程（{data.get('class')}，{data.get('frames')} 帧）画的、"
                     "格子顺序和动作对得上。")
    if order_note:
        notes.append(order_note["text"])
        for k in order_note["cells"]:
            report[k]["flags"].append("轮廓和原版姿势对不上，核对切图顺序")
    result = dict(project=row["id"], design=design, batch=batch, image=str(image), sheet=info, sheet_scale=round(sheet_scale, 4),
                  height_factor=factor, scale_check={k: v for k, v in scale_check.items() if k != "note"} if scale_check else None,
                  frames=report, dry_run=dry_run, notes=notes,
                  suggested_order=order_note["order"] if order_note else None,
                  flagged=[f["frame"] for f in report if f["flags"]])
    seg = target / "segments.png"
    _segments_board(rgb, alpha, found, slots, seg, [k for k, f in enumerate(report) if f["flags"]])
    result["segments"] = env.rel(seg)
    if keep_approved:
        frames = [(slot, world) for slot, world in frames if slot not in keep_approved]
        report = [f for f in report if f["slot"] not in keep_approved]
        names = sorted({protected[s] for s in keep_approved})
        note = (f"第 {frames_text([s + 1 for s in keep_approved])} 帧是玩家已确认的{'、'.join(names)}，"
                + ("正式导入时不会覆盖" if dry_run else "这次没有覆盖，保留原画") + "（玩家要求重画时才加 --replace-approved）。")
        notes.append(note)
        result.update(frames=report, flagged=[f["frame"] for f in report if f["flags"]],
                      kept_approved=[s + 1 for s in keep_approved])
    if dry_run:
        preview = target / "dry_run"
        preview.mkdir(exist_ok=True)
        for slot, world in frames:
            world.save(preview / f"{slot:04d}.png")
        result["preview_folder"] = env.rel(preview)
        result["check"] = check(pid, [s for s, _ in frames], batch=batch, frames_dir=preview)["board"]
        return result
    from . import history
    unfinished = plans.import_in_progress(design)
    if unfinished and unfinished.get("snapshot"):
        # Finishing a killed import: "before the import" is the snapshot that import took, not the half-written frames now
        # (review3 L8: a new snapshot here would hold them, and restoring it would bring the broken frames back).
        snap = dict(name=unfinished["snapshot"])
    else:
        snap = history.snapshot(row["id"], f"导入前_{batch}", quiet=True)
    redrawn = sorted({protected[s] for s, _ in frames if s in protected})
    native = out_dir(design, data) / "native_frames"
    native.mkdir(parents=True, exist_ok=True)
    kept = target / "sources"
    kept.mkdir(exist_ok=True)
    from .common import sha256
    digest = sha256(image)
    # The same generated sheet imported again (a retry with other anchors) is kept once: earlier copy, same content.
    source_copy = next((p for p in sorted(kept.glob("*")) if p.is_file() and p.stat().st_size == Path(image).stat().st_size
                        and sha256(p) == digest), None)
    if source_copy is None:
        source_copy = kept / f"{stamp()}_{image.name}"
        shutil.copy2(image, source_copy)
    # Journal: until the end of this import its frames do not count as drawn (plan.drawn), and status / stage say to run
    # the same import again. Each frame is written whole (temporary file, then replace).
    journal = env.DESIGN / design / "sheet_import.json"
    write_json(journal, dict(state="writing", batch=batch, slots=[s for s, _ in frames], image=str(image),
                             source_copy=env.rel(source_copy), snapshot=snap["name"], t=now()))
    for slot, world in frames:
        tmp = native / f".{slot:04d}.png.tmp"
        world.save(tmp, format="PNG")
        os.replace(tmp, native / f"{slot:04d}.png")
    if redrawn:  # the approval was for the old drawing: the player has to look again (now that it is replaced)
        plans.needs_reapproval(design, redrawn)
        result["reapproval_needed"] = redrawn
    for f in report:  # the written pixels, as plan.frame_sha names them: a later change of the frame is visible
        f["sha"] = plans.frame_sha(design, data, f["slot"])
    result.update(snapshot_before=snap["name"], source_copy=env.rel(source_copy), source_sha256=digest)
    record_path = target / "placement.json"
    history_rows = read_json(record_path, {"imports": []}) if record_path.is_file() else {"imports": []}
    history_rows["imports"].append(dict({k: v for k, v in result.items() if k != "frames"}, t=now(),
                                        frames=[{k: v for k, v in f.items()} for f in report]))
    write_json(record_path, history_rows)
    states = {}
    for f in report:
        if not f["grips"]:
            states[f["slot"]] = (None, "")
            continue
        # One state per hand: only the fists the agent gave are anchored; the other hand still has to be looked at.
        hands = ["anchored" if k + 1 in f["hands_anchored"] else "unverified" for k in range(len(f["grips"]))]
        how = (f"握点 {'、'.join(map(str, f['hands_anchored']))} 按拳头位置对齐" if f["hands_anchored"] else f"没给拳头位置（{f['align']}）")
        states[f["slot"]] = (hands, f"导入时{how}（批次 {batch}）")
    plans.mark_grips(design, states, data=data)
    # checked=False until the check board and the motion review below are written: a process killed in between leaves
    # finished frames without their check, and status says to run sheet check (review3 L7).
    done = dict(state="done", batch=batch, slots=[s for s, _ in frames], snapshot=snap["name"], t=now(), checked=False)
    write_json(journal, done)
    result["grip_unverified"] = [f["frame"] for f in report if f["grips"] and len(f["hands_anchored"]) < len(f["grips"])]
    result["grip_unverified_hands"] = {f["frame"]: [k + 1 for k in range(len(f["grips"])) if k + 1 not in f["hands_anchored"]]
                                       for f in report if f["grips"] and len(f["hands_anchored"]) < len(f["grips"])}
    result["check"] = check(pid, [s for s, _ in frames], batch=batch)["board"]
    result["motion"] = motion_after(row["id"], design, data, [s for s, _ in frames])
    write_json(journal, dict(done, checked=True))
    return result


def motion_after(pid, design, data, slots):
    """After frames change: the motion review of every whole action group they belong to, frames outside this batch included
    (a new frame 19 is judged with 18 and 20). Groups not fully drawn yet are listed as waiting. Never fails the import."""
    groups = plans.clips(design)
    touched = [name for name, frames in groups.items() if any(s in frames for s in slots)]
    have = plans.drawn(design, data)
    ready = [n for n in touched if all(s in have for s in groups[n])]
    out = dict(checked=ready, waiting=[n for n in touched if n not in ready], groups={})
    if not ready:
        return out
    try:
        from . import motion
        report = motion.analyse(pid, ready)
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    for g in report["groups"]:
        out["groups"][g["action"]] = dict(state=g.get("state"), problems=sum(f["severity"] == "problem" for f in g.get("findings", [])),
                                          clues=sum(f["severity"] != "problem" for f in g.get("findings", [])))
    out["report"] = env.rel(motion.folder(design) / "report.md")
    return out


def _paste_clipped(world, sprite, x, y):
    """Paste even when part of the sprite falls outside the canvas (that part is lost and reported)."""
    x0, y0 = max(0, -x), max(0, -y)
    x1, y1 = min(sprite.width, CANVAS - x), min(sprite.height, CANVAS - y)
    if x0 < x1 and y0 < y1:
        world.alpha_composite(sprite.crop((x0, y0, x1, y1)), (x + x0, y + y0))


# ---------------------------------------------------------------- check


def _armed(design):
    """A function adding the project's default weapon to a frame, or None without a game client."""
    try:
        os.environ["PATCH_ID"] = design
        for p in (str(env.KIT_SCRIPTS), str(env.HERE)):
            if p not in sys.path:
                sys.path.insert(0, p)
        from kit import source
        from kit.config import P
        from workbench.character_preview import load
        overlay = load(design, env.WORK, P, source)
        return (lambda image, slot, side="new": overlay.compose(image, slot, side, overlay.default)), None
    except SystemExit as exc:
        return None, str(exc)
    except Exception as exc:  # noqa: BLE001 - the board is still useful without the weapon
        return None, f"{type(exc).__name__}: {exc}"


def confirm_grips(pid, slots, note, source="agent", hand=None, hidden=False):
    """Record that someone looked at the armed comparison of these frames and the hold is right. Needs what they saw, and
    for frames with two grips which hand was looked at (1, 2 or both): one fist being right says nothing about the other.
    hidden: the hand looked at is covered (a sleeve, the body, a scarf) so its hold cannot be seen. It is recorded as
    "hidden": looked at, neither a passed hold nor a missing check; a redraw of the frame makes it unverified again."""
    row, design, data = _design(pid)
    if not slots:
        raise UserError("要写明确认的是哪几帧：--slots 9-12（文件序号）。")
    if not (note or "").strip():
        raise UserError("确认握点要写一句看到了什么，例如 --note \"检查图第 10 帧拳头包住武器握点，肘部连贯\"。没看图就不要确认。")
    have = plans.drawn(design, data)
    missing = [s for s in slots if s not in have]
    if missing:
        raise UserError(f"这些帧还没画：{[s + 1 for s in missing]}（工作台帧号）。")
    two = [s for s in slots if len(_grips(data, s)[0]) > 1]
    if two and not hand:
        raise UserError(f"第 {'、'.join(str(s + 1) for s in two[:12])} 帧有两个握点，两只手要分别看：加 --hand 1、--hand 2，"
                        "或两只都看过再用 --hand both，并在 --note 里写两只手各自看到了什么。")
    word = "hidden" if hidden else "looked"
    states, skipped, from_report = {}, [], []
    for s in slots:
        grips, none = _grips(data, s)
        if none:
            # Recorded as holding nothing: there is no fist on a grip to check. What is looked at is the frame itself
            # (a throw or a drop: the weapon in the air, the hand empty), recorded as one look at the whole frame.
            states[s] = (word, note.strip())
            continue
        if not grips:
            # No target in patch.json, but the grip report (the same data stage asks about) measured one: that is what
            # the agent looked at on the armed comparison.
            grips = _report_points(design, data, s)
            if grips:
                from_report.append(s)
        if not grips:
            skipped.append(s)
            continue
        if hand in (None, "both", "all"):
            states[s] = ([word] * len(grips), note.strip())
        else:
            k = int(hand) - 1
            if k >= len(grips):
                raise UserError(f"第 {s + 1} 帧只有 {len(grips)} 个握点。")
            states[s] = ([(word if j == k else None) for j in range(len(grips))], note.strip())
    if not states:
        listed = ",".join(str(s) for s in skipped[:12])
        raise UserError(f"第 {'、'.join(str(s + 1) for s in skipped[:12])} 帧没有登记原版握点（patch.json 没有，握点检查报告里也没有），没有记录任何确认。"
                        f"先看原版这几帧：手里没拿武器就 dnfmodel sheet targets {row['id']} --none {listed}（握持记为不适用，整组仍要 stage --agent-ok）；"
                        f"拿着就 --set <文件序号>:x,y 登记世界坐标，有游戏客户端可用 --detect 估计，再确认。")
    plans.mark_grips(design, states, source=source, data=data)
    review = plans.grip_review(design)
    hidden_hands = {}
    for s in states:
        hands = (plans.grip_state(design, data, s, review) or {}).get("hands") or []
        if "hidden" in hands:
            hidden_hands[str(s + 1)] = [k + 1 for k, h in enumerate(hands) if h == "hidden"]
    return dict(project=row["id"], confirmed=[s + 1 for s in states], hand=hand or "all", state=word, hidden_hands=hidden_hands,
                skipped=[s + 1 for s in skipped], from_report=[s + 1 for s in from_report],
                unverified=[s + 1 for s in plans.unverified_grips(design, data)], still_to_look=_still_to_look(design, data))


def _report_points(design, data, slot):
    """Grip points the grip-check reports measured for this frame (the newest report that has the frame)."""
    out = out_dir(design, data)
    reports = sorted((out / "qa" / "grip").glob("*/report.json"), key=lambda p: p.stat().st_mtime, reverse=True) if out else []
    for path in reports:
        for r in (read_json(path, {}) or {}).get("rows", []):
            if r.get("slot") == slot and r.get("points"):
                return [list(map(int, p[:2])) for p in r["points"]]
    return []


def _still_to_look(design, data):
    """Player frame numbers stage still lists as 'nobody looked at the hold' (the same data stage uses)."""
    try:
        from . import stage
        s = stage.summary(design)
    except Exception:  # noqa: BLE001 - only a hint for the message
        return None
    left = set()
    for g in s.get("groups", []):
        for f in (g.get("agent") or {}).get("grip_todo", []) or []:
            left.add(f)
    return sorted(left)


def unreadable_text(slots, design=None, pid=None):
    """For frames whose file is there but is no drawing. Frames of an unfinished sheet import are told apart: their files
    may be whole, they only wait for the same import to finish (review3 M3); the rest are cut, empty or fully transparent."""
    pending = set((plans.import_in_progress(design) or {}).get("slots") or []) if design else set()
    waiting = [s for s in slots if s in pending]
    broken = [s for s in slots if s not in pending]
    parts = []
    if waiting:
        parts.append(f"第 {frames_text([s + 1 for s in waiting])} 帧是上次没做完的导入写的（文件本身可能是完整的），还不算画好、没有检查。"
                     f"不用重画也不用恢复快照：重新运行同一条导入补完：{plans.interrupted_import_command(design, pid)}。")
    if broken:
        files = "、".join(f"{s:04d}.png（第 {s + 1} 帧）" for s in broken[:8]) + (" 等" if len(broken) > 8 else "")
        parts.append(f"{files} 文件在，但读不出画面（文件不完整、是空的或全透明），不算画好、没有检查。"
                     "用 dnfmodel snapshots 找到画好时的快照、restore --frames-only 恢复，或重画这一帧。")
    return "".join(parts)


def check(pid, slots=None, batch=None, frames_dir=None, board_name=None):
    """Measure drawn frames against the original and each other, and draw a board to look at. Writes nothing else."""
    row, design, data = _design(pid)
    review = {} if frames_dir else plans.grip_review(design)
    native = Path(frames_dir) if frames_dir else out_dir(design, data) / "native_frames"
    files = sorted(int(p.stem) for p in native.glob("[0-9][0-9][0-9][0-9].png")) if native.is_dir() else []
    # Drawn frames only: a cut, empty or fully transparent file (or one of an unfinished import) is not a drawing.
    have = files if frames_dir else sorted(plans.drawn(design, data))
    wanted = list(slots) if slots else files
    unreadable = [s for s in wanted if s in files and s not in have]
    missing = [s for s in wanted if s not in files]
    slots = [s for s in wanted if s in have]
    if not slots:
        raise UserError("还没有画好的帧可以检查。" + (unreadable_text(unreadable, design, row["id"]) if unreadable else ""))
    armed, why = _armed(design)
    rows, cells = [], []
    groups = {s: name for name, frames in plans.clips(design).items() for s in frames}
    for slot in slots:
        new = Image.open(native / f"{slot:04d}.png").convert("RGBA")
        old = original(design, data, slot)
        a = np.asarray(new.getchannel("A"))
        nb, ob = visible_box(a), visible_box(old.getchannel("A"))
        faint = int(((a > 0) & (a < VISIBLE)).sum())
        loose = visible_box(a, 1)
        flags = []
        if nb is None:
            rows.append(dict(slot=slot, frame=slot + 1, flags=["空帧"]))
            continue
        ratio = (nb[3] - nb[1]) / max(1, ob[3] - ob[1])
        if faint:
            flags.append(f"{faint} 个半透明杂点（{'会把轮廓高度量大' if loose and (loose[3] - loose[1]) > (nb[3] - nb[1]) + 4 else '不影响轮廓'}）")
        foot = nb[3] - ob[3]
        if abs(foot) > 4:
            flags.append(f"脚底比原版{'低' if foot > 0 else '高'} {abs(foot)} px")
        if nb[0] <= 0 or nb[1] <= 0 or nb[2] >= CANVAS or nb[3] >= CANVAS:
            flags.append("碰到画布边缘")
        grips, no_grip = _grips(data, slot)
        state = plans.grip_state(design, data, slot, review) if grips and not frames_dir else None
        hold = state["state"] if state else None
        open_hands = []
        hand_states = (state.get("hands") if state and not state["stale"] else None) or None
        hidden_hands = [k + 1 for k, h in enumerate(hand_states or []) if h == "hidden"]
        if state and hold == "unverified":
            hands = state.get("hands") or ["unverified"] * len(grips)
            open_hands = [k + 1 for k, h in enumerate(hands) if h in (None, "unverified")] or list(range(1, len(grips) + 1))
            if state["stale"]:
                flags.append("握点没核对：画面在上次核对后改过，之前的核对作废，看检查图右侧的握点放大")
            elif len(grips) > 1 and len(open_hands) < len(grips):
                flags.append(f"握点没核对：握点 {'、'.join(map(str, open_hands))} 还没人看过（另一只手已核对），看检查图右侧的握点放大")
            else:
                flags.append("握点没核对：导入时没给拳头位置，看检查图右侧的握点放大")
        info = _grip_info(data, slot)
        rows.append(dict(slot=slot, frame=slot + 1, action=groups.get(slot), height_vs_original=round(ratio, 3), foot_delta=int(foot),
                         faint_pixels=faint, grips=grips, grip_source=info["source"], grip_target=_kit().label(info),
                         grip_review=hold, grip_open_hands=open_hands or None, grip_hidden_hands=hidden_hands or None,
                         grip_hands=_kit().label(info, hand_states) if hand_states else None,
                         notes=[f"握点 {'、'.join(map(str, hidden_hands))}：{_kit().hand_label('hidden')}"] if hidden_hands else [],
                         flags=flags))
        cells.append((slot, old, new, grips))
    # Height consistency within each action and across the batch.
    ratios = [r["height_vs_original"] for r in rows if "height_vs_original" in r]
    if ratios:
        mid = float(np.median(ratios))
        for r in rows:
            if "height_vs_original" in r and abs(r["height_vs_original"] / mid - 1) > 0.10:
                r["flags"].append(f"身高比本批中位数{'高' if r['height_vs_original'] > mid else '矮'} {abs(round((r['height_vs_original'] / mid - 1) * 100))}%")
    board = _check_board(design, data, cells, armed, batch, board_name)
    if not frames_dir:
        plans.import_checked(design, slots)
    return dict(project=row["id"], batch=batch, board=env.rel(board), weapon=None if armed is None else "default",
                weapon_note=why, frames=rows, missing=missing, unreadable=[s + 1 for s in unreadable],
                unreadable_note=unreadable_text(unreadable, design, row["id"]) if unreadable else "", flagged=[r["frame"] for r in rows if r["flags"]],
                grip_unverified=[r["frame"] for r in rows if r.get("grip_review") == "unverified"],
                grip_hidden={str(r["frame"]): r["grip_hidden_hands"] for r in rows if r.get("grip_hidden_hands")},
                no_target=[r["frame"] for r in rows if r.get("grip_target") == "没有登记握点"],
                note="自动数字只是线索。打开检查图逐帧看拳头是否握住武器、手肘肩膀是否连贯、头发飘带方向；常用动作要在工作台带武器播放复查。")


def _check_board(design, data, cells, armed, batch, name=None):
    """Per frame: original + weapon | new + weapon | new alone with grip and ground marks | both grips zoomed."""
    pad = 10
    boxes = [b for _, old, new, _ in cells for b in (visible_box(old.getchannel("A")), visible_box(new.getchannel("A"))) if b]
    left = max(0, min(b[0] for b in boxes) - 30)
    top = max(0, min(b[1] for b in boxes) - 30)
    right = min(CANVAS, max(b[2] for b in boxes) + 30)
    bottom = min(CANVAS, max(b[3] for b in boxes) + 16)
    w, h = right - left, bottom - top
    zoom_side, zoom = 36, 4
    zw = zoom_side * zoom
    row_h = max(h, zw) + 18
    hands = max([len(g) for *_, g in cells] + [1])
    width = pad + 3 * (w + pad) + 2 * hands * (zw + pad)
    board = Image.new("RGBA", (width, pad + len(cells) * (row_h + pad)), (52, 58, 72, 255))
    draw = ImageDraw.Draw(board)
    for k, (slot, old, new, grips) in enumerate(cells):
        y = pad + k * (row_h + pad)
        old_armed = armed(old, slot, "native") if armed else old
        new_armed = armed(new, slot, "new") if armed else new
        plain = new.copy()
        d = ImageDraw.Draw(plain)
        ob = visible_box(old.getchannel("A"))
        d.line((0, ob[3], CANVAS, ob[3]), fill=(80, 220, 120, 255))
        for n, (gx, gy) in enumerate(grips, 1):
            d.ellipse((gx - 3, gy - 3, gx + 3, gy + 3), outline=(255, 0, 255, 255), width=1)
            d.text((gx + 4, gy - 12), str(n), fill=(255, 0, 255, 255))
        for col, image in enumerate((old_armed, new_armed, plain)):
            board.alpha_composite(image.crop((left, top, right, bottom)), (pad + col * (w + pad), y + 16))
        draw.text((pad, y), f"#{slot + 1} f{slot:04d}  original+weapon | new+weapon | new, grip(magenta) ground(green)"
                  + ("  | zoom: grip N original, new" if grips else ""), fill=(235, 235, 235, 255))
        for n, (gx, gy) in enumerate(grips):
            # Every hand gets its own zoom pair: the second fist is checked as carefully as the first.
            box = (gx - zoom_side // 2, gy - zoom_side // 2, gx + zoom_side // 2, gy + zoom_side // 2)
            for col, image in enumerate((old_armed, new_armed)):
                patch = Image.new("RGBA", (zoom_side, zoom_side), (90, 98, 116, 255))
                patch.alpha_composite(image.crop(box))
                patch = patch.resize((zw, zw), Image.Resampling.NEAREST)
                x = pad + 3 * (w + pad) + (2 * n + col) * (zw + pad)
                board.alpha_composite(patch, (x, y + 16))
                draw.rectangle((x, y + 16, x + zw - 1, y + 16 + zw - 1), outline=(255, 0, 255, 255))
                draw.text((x + 3, y + 18), f"{n + 1}{'o' if col == 0 else 'n'}", fill=(255, 0, 255, 255))
    target = folder(design, batch) if batch else folder(design, "checks")
    target.mkdir(parents=True, exist_ok=True)
    path = target / (name or f"check_{stamp()}.png")
    board.convert("RGB").save(path)
    return path
