"""Repairing one drawn frame at the right level, and checking what a change really touched.

Three levels, smallest first:

    1  shift    the whole frame is a little off (position, uniform size): translate and/or scale it uniformly. Never stretches
                one limb, never moves the original weapon. Reports feet, head and grip changes.
    2  local    one part is wrong (the front hand, a sleeve, a shoe): a package for an image model (crop, masks, prompt) and,
                when the generated picture comes back, only the pixels inside the edit mask (with a feathered edge inside
                the mask) are composited into the frame. Everything outside the mask stays byte-for-byte the same.
    3  whole    the frame has to be redrawn: imported as a candidate like the others, then checked against its neighbours
                (continuity, character consistency, the motion rules) before anyone may adopt it.

    dnfmodel repair prepare  <project> --frame 19 --part 前手 [--issue 1]   level 2 package (add --whole for level 3)
    dnfmodel repair shift    <project> --frame 19 --dy -2 [--scale 1.02]     level 1 candidate
    dnfmodel repair apply    <project> <job> --candidate picture.png [--whole]
    dnfmodel repair compare  <project> <job> [c1 c2 ...]
    dnfmodel repair adopt    <project> <job> <candidate> [--allow-approved --reason "..."] [--accept-warnings "..."]
    dnfmodel repair undo     <project> <job>           back to the frame before the last adoption
    dnfmodel repair rollback <project> <job>           back to the frame as it was when the job was prepared
    dnfmodel repair impact   <project> --job J [--candidate c1] | --snapshot NAME | --before DIR  [--frame 19 --part 前手]
    dnfmodel repair list     <project> [job]

Jobs live in design/<design>/repair/<job>/. Candidates never touch the frame; adopting one writes the frame after a project
snapshot and a copy of the exact previous file, so undo gives back the same bytes. Frames of actions the player approved
need an explicit --allow-approved with the player's words, and the action then waits for the player's new look.

Frame numbers: --frame is the number the player sees in the workbench (1-based, "第 19 帧"); --slot is the file number
(0018.png). Body regions come from the original's layers when the game client is there (face, hair, coat, pants, shoes, skin
split into head / arm / leg by its neighbours, hands from the weapon pieces); without a client from height bands of the
original outline, and every report says which one it used. The measurements are clues for the agent, who looks at the board.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .common import UserError, emit, env, now, out_dir, patch_data, read_json, read_jsonl, stamp, write_json
from . import baseline, plan as plans

CANVAS = 500
VISIBLE = 128
GRAY = (128, 128, 128)
COLOR_TOL = 24          # a visible pixel whose colour moved less than this (0-255, any channel) counts as unchanged
OUT_TOTAL = 30          # pixels changed outside the scope before it is a warning
OUT_REGION = 20         # ... or in one body region
HAND_R = 9              # radius of the hand region around a hand point
SHIFT_LIMIT = 0.10      # a uniform scale beyond this is a redraw, not a fix

REGIONS = ("other", "hair", "head", "headwear", "neck", "torso", "arm", "hand", "legs", "feet")
ZH = dict(other="其他", hair="头发", head="头/脸", headwear="头饰", neck="颈饰/飘带", torso="躯干", arm="手臂/袖", hand="手",
          legs="腿", feet="脚")
COLORS = dict(other=(150, 150, 150), hair=(150, 90, 230), head=(255, 206, 100), headwear=(255, 150, 210), neck=(80, 220, 220),
              torso=(90, 140, 255), arm=(255, 140, 60), hand=(255, 60, 60), legs=(80, 200, 110), feet=(200, 200, 60))
IDX = {name: k for k, name in enumerate(REGIONS)}
LAYER_CLASS = dict(face="head", hair="hair", cap="headwear", neck="neck", coat="torso", belt="torso", pants="legs", shoes="feet")

# Words a player or agent uses for a part -> (regions, hand choice, hand radius). Longest key wins.
PARTS = {
    "前手": ((), "front", 12), "后手": ((), "back", 12), "左手": ((), "left", 12), "右手": ((), "right", 12),
    "手": ((), "auto", 12), "拳": ((), "auto", 12), "拳头": ((), "auto", 12), "拳套": ((), "auto", 12), "手指": ((), "auto", 10),
    "腕": ((), "auto", 16), "手腕": ((), "auto", 16), "前手腕": ((), "front", 16), "后手腕": ((), "back", 16),
    "袖": (("arm",), None, 0), "袖子": (("arm",), None, 0), "手臂": (("arm",), None, 0), "胳膊": (("arm",), None, 0),
    "肘": (("arm",), None, 0), "前臂": (("arm",), None, 0), "前手臂": (("arm",), "front", 0), "后手臂": (("arm",), "back", 0),
    "鞋": (("feet",), None, 0), "鞋子": (("feet",), None, 0), "靴": (("feet",), None, 0), "靴子": (("feet",), None, 0),
    "脚": (("feet",), None, 0), "腿": (("legs",), None, 0), "膝": (("legs",), None, 0), "裤": (("legs",), None, 0),
    "裙": (("legs",), None, 0), "短裤": (("legs",), None, 0),
    "头发": (("hair",), None, 0), "马尾": (("hair",), None, 0), "辫子": (("hair",), None, 0), "刘海": (("hair",), None, 0),
    "发饰": (("headwear", "hair"), None, 0), "头饰": (("headwear", "hair"), None, 0), "蝴蝶结": (("headwear", "hair"), None, 0),
    "帽": (("headwear",), None, 0), "帽子": (("headwear",), None, 0),
    "脸": (("head",), None, 0), "眼": (("head",), None, 0), "眼睛": (("head",), None, 0), "表情": (("head",), None, 0),
    "头": (("head", "hair", "headwear"), None, 0),
    "飘带": (("neck",), None, 0), "披巾": (("neck",), None, 0), "围巾": (("neck",), None, 0), "披风": (("neck",), None, 0),
    "丝带": (("neck",), None, 0), "颈饰": (("neck",), None, 0),
    "上衣": (("torso",), None, 0), "衣服": (("torso",), None, 0), "躯干": (("torso",), None, 0), "腰带": (("torso",), None, 0),
    "身体": (("torso",), None, 0),
}


# ---------------------------------------------------------------- small helpers


def _design(pid):
    from .common import resolve_project
    row = resolve_project(pid)
    design = row.get("current") or row["designs"][0]
    data = patch_data(design)
    if not data:
        raise UserError(f"工程 {row['id']} 还没有建立职业工程（dnfmodel new）。")
    return row, design, data


def _native(design, data):
    return out_dir(design, data) / "native_frames"


def _frame_path(design, data, slot):
    return _native(design, data) / f"{int(slot):04d}.png"


def _load(path):
    return Image.open(path).convert("RGBA")


def _sha(path):
    import hashlib
    path = Path(path)
    return hashlib.sha1(path.read_bytes()).hexdigest()[:16] if path.is_file() else None


def _vis(image):
    return np.asarray(image.getchannel("A")) >= VISIBLE


def _box(mask):
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def _union(*boxes):
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _grow(box, pad, limit=CANVAS):
    return [max(0, box[0] - pad), max(0, box[1] - pad), min(limit, box[2] + pad), min(limit, box[3] + pad)]


def _disk(points, radius):
    yy, xx = np.mgrid[0:CANVAS, 0:CANVAS]
    out = np.zeros((CANVAS, CANVAS), bool)
    for x, y in points:
        out |= (xx - x) ** 2 + (yy - y) ** 2 <= radius ** 2
    return out


def _dilate(mask, n):
    from scipy import ndimage
    return ndimage.binary_dilation(mask, iterations=n) if n > 0 else mask.copy()


def _font(size=13):
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc", "NotoSansCJK-Regular.ttc", "wqy-microhei.ttc"):
        for base in (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", Path("/usr/share/fonts")):
            path = base / name
            if path.is_file():
                try:
                    return ImageFont.truetype(str(path), size), True
                except OSError:
                    continue
    return ImageFont.load_default(), False


def _actions(design):
    return plans.clips(design)


def _action_of(design, slot):
    return next((name for name, slots in _actions(design).items() if slot in slots), None)


def _frame_fp(design, data, slot):
    """The frame's fingerprint as every record names it (plan.frame_sha: the file plus a workbench pixel edit)."""
    return plans.frame_sha(design, data, slot)


def _write_frame(src, path):
    """Replace a frame file in one step: copy beside it, then rename over it. An interruption leaves either the old or the
    new file, never half of one."""
    path = Path(path)
    tmp = path.with_name(f".{path.stem}.{os.getpid()}.tmp")
    try:
        shutil.copyfile(src, tmp)
        env.replace_file(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


# ---------------------------------------------------------------- the automatic attempt count (dnfmodel stage)
#
# Every candidate a repair job makes is one automatic attempt at one place (the action, the frame and what is repaired):
# stage refuses a third one at the same place and collects the best for the player. The place's check is the repaired
# area ("repair:hand", "repair:feet", "repair:whole", "repair:shift" ...), the same however the part was worded.


def _area(job):
    if job.get("kind") == "shift":
        return "shift"
    part = job.get("part") or ""
    key = max((k for k in PARTS if k in part), key=len, default=None)
    if key:
        regions, hand, _ = PARTS[key]
        return "hand" if hand else (regions[0] if regions else "part")
    if job.get("region"):
        return "region"
    if job.get("marks"):
        return "marked"
    return "whole" if job.get("level") == 3 else "part"


def _place(design, job=None, slot=None, area=None):
    """(action, [frame], check) of a job's place, or None when the frame belongs to no action group."""
    slot = job["slot"] if job is not None else slot
    action = _action_of(design, slot)
    if not action:
        return None
    return action, [slot + 1], f"repair:{area or _area(job)}"


def _attempt_allowed(design, data, place):
    """Raise (stage's own message) when this place already had its automatic attempts."""
    if place:
        from . import stage
        stage.record_attempt(design, place[0], place[1], place[2], None, data=data, precheck=True)


def _record_attempt(design, data, place, job, cid, result_path, warnings):
    """Count one candidate as an attempt. Score: fewer automatic warnings is better (a clue, the agent still looks)."""
    if not place:
        return None
    from . import stage
    return stage.record_attempt(design, place[0], place[1], place[2], -float(len(warnings)), candidate=result_path,
                                note=f"返修单 {job['id']} 候选 {cid}（评分 = 负的告警条数，只是线索）", data=data,
                                source="repair", extra=dict(job=job["id"], candidate_id=cid))


def _slot_of(a, data):
    """--slot is the file number, --frame the workbench number (1-based)."""
    if getattr(a, "slot", None) is not None:
        slot = int(a.slot)
    elif getattr(a, "frame", None):
        slot = int(str(a.frame).split(",")[0]) - 1
    else:
        return None
    total = data.get("frames")
    if slot < 0 or (total and slot >= total):
        raise UserError(f"帧号超出范围：工作台帧号要在 1–{total}（文件序号 0–{total - 1 if total else '?'}）。")
    return slot


def _issue(design, number):
    """(slots, marks, note) of one review issue from workbench/issues.jsonl."""
    rows = read_jsonl(env.DESIGN / design / "workbench" / "issues.jsonl")
    opened = next((r for r in rows if r.get("op") == "open" and int(r.get("issue", -1)) == int(number)), None)
    if not opened:
        raise UserError(f"问题单里没有 #{number}。用 patch.py <项目> issues 看已有问题。")
    return [int(s) for s in opened.get("frames") or []], opened.get("marks") or [], opened.get("note") or ""


# ---------------------------------------------------------------- body regions


def _kit_layers(design):
    os.environ["PATCH_ID"] = design
    for p in (str(env.KIT_SCRIPTS), str(env.HERE)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from dnf_paths import require_game
    require_game()
    from kit import source
    from kit.config import P
    if P is None or P.id != design:
        raise RuntimeError("kit loaded for another project")
    return P, source


def _layer_labels(design, slot):
    """Region of every original pixel from the client's layers (topmost layer wins), and the hands on the weapon pieces."""
    from scipy import ndimage
    P, source = _kit_layers(design)
    top = np.full((P.canvas, P.canvas), -1, np.int16)
    SKIN = -2
    for layer in P.order:  # back to front
        a = np.asarray(source.layer_world(layer, slot))[..., 3] >= 32
        part = layer.split("/")[0]
        top[a] = SKIN if part == "skin" else IDX[LAYER_CLASS.get(part, "other")]
    skin = top == SKIN
    known = top >= 0
    if skin.any():
        if known.any():
            # Bare skin belongs to what it comes out of: next to the face or hair it is the head and neck, next to the trousers
            # or shoes a leg, next to the coat an arm (the sleeves are where the arms come out).
            _, (iy, ix) = ndimage.distance_transform_edt(~known, return_indices=True)
            near = top[iy, ix]
            head = np.isin(near, [IDX["head"], IDX["hair"], IDX["headwear"], IDX["neck"]])
            leg = np.isin(near, [IDX["legs"], IDX["feet"]])
            mapped = np.where(head, IDX["head"], np.where(leg, IDX["legs"], IDX["arm"]))
            top[skin] = mapped[skin]
        else:
            top[skin] = IDX["other"]
    hands = []
    try:
        from kit.hands import sprite_hands
        hands = [[int(round(x)), int(round(y))] for x, y, *_ in sprite_hands(slot)]
    except BaseException as exc:  # noqa: BLE001 - grips from patch.json still give hands
        if isinstance(exc, KeyboardInterrupt):
            raise
    return top, hands


def _band_labels(design, data, slot):
    """Without a client: height bands of the original outline (head, torso, legs, feet). Arms and hair are not separable."""
    from . import sheet
    ref = sheet.original(design, data, slot)
    a = _vis(ref)
    top = np.full((CANVAS, CANVAS), -1, np.int16)
    box = _box(a)
    if box is None:
        return top
    h = max(1, box[3] - box[1])
    rel = (np.arange(CANVAS)[:, None] - box[1]) / h
    lab = np.where(rel < 0.2, IDX["head"], np.where(rel < 0.52, IDX["torso"], np.where(rel < 0.88, IDX["legs"], IDX["feet"])))
    lab = np.broadcast_to(lab, (CANVAS, CANVAS))
    top[a] = lab[a]
    return top


def _patch_grips(data, slot):
    for p in (str(env.KIT_SCRIPTS), str(env.HERE)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from kit import grips
    return grips.of(data, slot)["points"]


def regions(design, data, slot):
    """(labels 500x500 for every canvas pixel, info): each pixel takes the region of the nearest original pixel, and pixels near
    a hand point are the hand. A new drawing follows the original pose, so this tells which body part a changed pixel is."""
    from scipy import ndimage
    try:
        base, hands = _layer_labels(design, slot)
        source = "layers"
        why = "原版客户端图层（脸、头发、上衣、裤子、鞋；皮肤按相邻部件分成头、手臂、腿）"
    except BaseException as exc:  # noqa: BLE001
        if isinstance(exc, KeyboardInterrupt):
            raise
        base, hands = _band_labels(design, data, slot), []
        source = "outline"
        why = f"没有客户端图层（{str(exc) or type(exc).__name__}），按原版轮廓高度估计：头、躯干、腿、脚；分不出头发和手臂"
    grip_points = _patch_grips(data, slot)
    for p in grip_points:
        if not any((p[0] - h[0]) ** 2 + (p[1] - h[1]) ** 2 <= 36 for h in hands):
            hands.append(list(p))
    known = base >= 0
    if known.any():
        _, (iy, ix) = ndimage.distance_transform_edt(~known, return_indices=True)
        full = base[iy, ix].astype(np.int16)
    else:
        full = np.full((CANVAS, CANVAS), IDX["other"], np.int16)
    if hands:
        near = _disk(hands, HAND_R) & ~np.isin(full, [IDX["head"], IDX["hair"], IDX["headwear"]])
        full[near] = IDX["hand"]
    return full, dict(source=source, how=why, hands=hands, grips=grip_points)


def _region_counts(labels, mask):
    counts = np.bincount(labels[mask].ravel(), minlength=len(REGIONS))
    return {ZH[REGIONS[k]]: int(n) for k, n in sorted(enumerate(counts), key=lambda kv: -kv[1]) if n}


AGENT_HAND_KEYS = {"front": "front_hand", "back": "back_hand"}
SIDE_WORDS = {"front": "前手", "back": "后手", "left": "左手", "right": "右手"}


def _agent_hands(design, slot):
    """Hands the agent marked on this frame with `dnfmodel motion --points <file number>:back_hand=x,y` (or front_hand,
    or hands=x,y|x,y): {"front_hand": [x, y], "back_hand": [x, y], "hands": [[x, y], ...]} as far as given."""
    saved = read_json(env.DESIGN / design / "motion" / "points.json", {}) or {}
    entry = saved.get(str(slot)) or {}
    out = {}
    for key in ("front_hand", "back_hand", "hands"):
        pts = [[int(round(float(v[0]))), int(round(float(v[1])))] for v in (entry.get(key) or [])
               if isinstance(v, (list, tuple)) and len(v) == 2]
        if pts:
            out[key] = pts[0] if key != "hands" else pts
    return out


def _pick_hands(hands, choice, marks, agent=None):
    """Which hand point(s) a word means. DNF sprites face right (inferred from the class sheets): the front hand is the one
    further right on screen. Front, back, left and right are only told apart when two hands are known: one recorded grip
    point may be either hand, so it is never handed out as "the back hand" (review3 H1)."""
    agent = agent or {}
    if choice in AGENT_HAND_KEYS and agent.get(AGENT_HAND_KEYS[choice]):
        return [agent[AGENT_HAND_KEYS[choice]]], f"{SIDE_WORDS[choice]}用 Agent 标的点（dnfmodel motion --points）"
    if choice in SIDE_WORDS and len(agent.get("hands") or []) >= 2:
        hands = agent["hands"]
    if not hands:
        return [], "这一帧没有手的位置（没有握点记录，也读不到原版武器图层）"
    if choice in SIDE_WORDS and len(hands) < 2:
        x, y = hands[0]
        return [], (f"这一帧只记了一个握点 ({x},{y})，分不出它是前手还是后手，没有用它定{SIDE_WORDS[choice]}的位置")
    if choice in ("front", "right"):
        return [max(hands, key=lambda p: p[0])], ("前手按画面上更靠右的手（推断：角色面朝右）" if choice == "front" else "右手按画面右侧理解")
    if choice in ("back", "left"):
        return [min(hands, key=lambda p: p[0])], ("后手按画面上更靠左的手（推断：角色面朝右）" if choice == "back" else "左手按画面左侧理解")
    if marks:
        hit = {tuple(min(hands, key=lambda p: (p[0] - m[0]) ** 2 + (p[1] - m[1]) ** 2)) for m in marks}
        return [list(p) for p in hit], "按玩家标记找最近的手"
    if len(hands) == 1:
        return hands, "这一帧只有一只手有握点"
    return hands, "没说哪只手，两只手都在范围内"


def _mark_hand_hint(slot, choice):
    key = AGENT_HAND_KEYS.get(choice, "back_hand")
    return (f"先看 context 图找到{SIDE_WORDS.get(choice, '这只手')}，再用 dnfmodel motion <工程> --points {slot}:{key}=x,y 标出来"
            f"（{slot} 是文件序号，即第 {slot + 1} 帧；x,y 是世界坐标），或用 --region x,y,w,h 给出范围、--issue 带上玩家标记。"
            "不要拿另一只手的握点代替。")


def scope_mask(design, data, slot, labels, info, before, part=None, region=None, marks=()):
    """The edit mask for a part name, a world rectangle and/or player marks. Returns (mask, notes)."""
    notes = []
    mask = np.zeros((CANVAS, CANVAS), bool)
    figure = _vis(before)
    try:
        from . import sheet
        figure |= _vis(sheet.original(design, data, slot))
    except UserError:
        pass
    mark_points = [(int(m["x"]), int(m["y"])) for m in marks]
    if region:
        x, y, w, h = region
        mask[max(0, y):min(CANVAS, y + h), max(0, x):min(CANVAS, x + w)] = True
        notes.append(f"范围 {x},{y},{w},{h}（世界坐标）")
    if part:
        key = max((k for k in PARTS if k in part), key=len, default=None)
        if key is None:
            raise UserError(f"不认识部位“{part}”。可用：" + "、".join(sorted(PARTS, key=len)) + "；其他部位用 --region x,y,w,h（Agent 看图决定）。")
        classes, choice, radius = PARTS[key]
        hand_points = []
        if choice:
            hand_points, why = _pick_hands(info["hands"], choice, mark_points, _agent_hands(design, slot))
            notes.append(why)
        if radius:
            if not hand_points:
                if not mark_points:
                    if choice in SIDE_WORDS:
                        raise UserError(f"第 {slot + 1} 帧找不到{SIDE_WORDS[choice]}的位置：{why}。" + _mark_hand_hint(slot, choice))
                    raise UserError(f"第 {slot + 1} 帧找不到手的位置：用 --region x,y,w,h 给出范围（Agent 看图决定），或用 --issue 带上玩家的标记。")
                hand_points = mark_points
                notes.append(f"{key}：按玩家标记 {mark_points} 定范围")
            disk = _disk(hand_points, radius)
            # Where the hand is drawn now (it may be the wrong place) belongs to the edit too.
            drawn = figure & (labels == IDX["hand"]) & _dilate(disk, 6)
            part_mask = disk | _dilate(drawn, 2)
            if mark_points:
                part_mask |= _disk(mark_points, 8)
            if not (choice in SIDE_WORDS and hand_points is mark_points):
                origin = ("Agent 标的点" if "motion --points" in (why if choice else "") else
                          "原版武器图层" if info["source"] == "layers" else "握点记录")
                notes.append(f"{key}：以 {hand_points} 为中心半径 {radius} px（手的位置来自{origin}）")
        else:
            part_mask = figure & np.isin(labels, [IDX[c] for c in classes])
            if hand_points:
                part_mask &= _disk(hand_points, 34)
            if not part_mask.any():
                if not mark_points:
                    raise UserError(f"第 {slot + 1} 帧按{'原版图层' if info['source'] == 'layers' else '轮廓'}找不到“{key}”：用 --region x,y,w,h"
                                    "（Agent 看图决定）或 --issue 带上玩家标记。")
                part_mask = _disk(mark_points, 14)
                notes.append(f"{key}：原版里分不出这个部位，按玩家标记取半径 14 px")
            else:
                part_mask = _dilate(part_mask, 3)
                notes.append(f"{key}：{'、'.join(ZH[c] for c in classes)}区域（{'原版图层' if info['source'] == 'layers' else '轮廓估计'}）外扩 3 px")
        mask |= part_mask
    if mark_points and not part and not region:
        radius = max([14] + [3 * int(m.get("r", 5)) for m in marks])
        mask |= _disk(mark_points, radius)
        notes.append(f"玩家标记 {mark_points} 周围半径 {radius} px")
    return mask, notes


def _feather(mask, feather):
    """Weights inside the mask: 1 deep inside, falling towards the mask edge over `feather` px, 0 outside."""
    from scipy import ndimage
    if not mask.any():
        return np.zeros(mask.shape, np.float32)
    inside = ndimage.distance_transform_edt(mask)
    return np.clip(inside / max(1, feather + 1), 0, 1).astype(np.float32) * mask if feather > 0 else mask.astype(np.float32)


# ---------------------------------------------------------------- compositing and alignment


def compose(before, candidate, weight):
    """Candidate inside the weighted mask, the frame itself outside: outside pixels are copied, never recomputed."""
    b = np.asarray(before, np.float32) / 255
    c = np.asarray(candidate, np.float32) / 255
    w = weight[..., None]
    pre = w * c[..., :3] * c[..., 3:] + (1 - w) * b[..., :3] * b[..., 3:]
    alpha = w[..., 0] * c[..., 3] + (1 - w[..., 0]) * b[..., 3]
    band = (weight > 0) & (weight < 1)
    hard = np.where(band, (alpha >= 0.5).astype(np.float32), alpha)  # crisp pixel-art edges in the blend band
    colour = np.where(alpha[..., None] > 1e-4, pre / np.maximum(alpha, 1e-4)[..., None], 0)
    out = np.dstack([np.clip(colour, 0, 1), hard])
    out = (out * 255).round().astype(np.uint8)
    touched = weight > 0
    out[touched & (out[..., 3] == 0)] = 0
    full = weight >= 1
    out[full] = np.asarray(candidate)[full]
    out[~touched] = np.asarray(before)[~touched]
    return Image.fromarray(out, "RGBA")


def _seams(before, result, mask):
    """Pixels just inside the mask edge where the figure used to continue across the edge and now stops: an arm that no
    longer connects, a sleeve cut off."""
    from scipy import ndimage
    inner = mask & ~ndimage.binary_erosion(mask)
    outer = _dilate(mask, 1) & ~mask
    vb, vr = _vis(before), _vis(result)
    touching = _dilate(outer & vb, 1)
    cut = inner & touching & vb & ~vr
    return int(cut.sum())


def _figure_of(path):
    """(rgb, alpha) float arrays of the main figure in a generated picture, background removed (the sheet importer's own
    cleaning), cropped to it."""
    from . import sheet
    rgb, alpha, info = sheet._load_sheet(path)  # noqa: SLF001 - one cleaning for sheets and repair candidates
    boxes, _ = sheet.find_figures(alpha, 1)
    x0, y0, x1, y1 = boxes[0]
    return rgb[y0:y1, x0:x1], alpha[y0:y1, x0:x1], info


def _correlate(target, weight, sprite):
    """Dice score of the sprite's mask against the target mask (weighted) for every placement. Returns (score, x, y)."""
    from scipy.signal import fftconvolve
    a = sprite.astype(np.float32)
    wt = (weight * target).astype(np.float32)
    inter = fftconvolve(wt, a[::-1, ::-1], mode="valid") if a.shape[0] <= CANVAS and a.shape[1] <= CANVAS else None
    if inter is None:
        return -1, 0, 0
    cover = fftconvolve(weight.astype(np.float32), a[::-1, ::-1], mode="valid")
    total = cover + wt.sum()
    dice = 2 * inter / np.maximum(total, 1e-3)
    y, x = np.unravel_index(int(np.argmax(dice)), dice.shape)
    return float(dice[y, x]), int(x), int(y)


def align(path, reference, weight, scale=None, offset=None):
    """A generated picture of a whole figure placed on the 500x500 canvas over `reference` (the frame): one uniform scale and
    a translation, found by matching the silhouette where `weight` > 0 (around the edit for a local repair). Returns (image,
    info)."""
    from . import sheet
    rgb, alpha, info = _figure_of(path)
    target = _vis(reference)
    tb = _box(target)
    if tb is None:
        raise UserError("这一帧是空的，没法对齐候选图。")
    fb = _box(alpha >= 0.5)
    s0 = (tb[3] - tb[1]) / max(1, fb[3] - fb[1])
    scales = [float(scale)] if scale else [s0 * (1 + k / 100) for k in range(-8, 9)]
    best = None
    for s in scales:
        sprite, _ = sheet._downscale(rgb, alpha, s)  # noqa: SLF001
        m = _vis(sprite)
        if offset:
            x, y = offset
            score = None
        else:
            score, x, y = _correlate(target, weight, m)
        if best is None or (score is not None and score > best[0]):
            best = (score if score is not None else 0, s, x, y, sprite)
        if offset:
            break
    score, s, x, y, sprite = best
    world = Image.new("RGBA", (CANVAS, CANVAS))
    sheet._paste_clipped(world, sprite, int(x), int(y))  # noqa: SLF001
    return world, dict(kind="figure", scale=round(s, 4), offset=[int(x), int(y)], match=None if score is None else round(score, 3),
                       background=info.get("background"), auto=not (scale or offset))


def _from_context(path, job):
    """A picture returned at the size of context.png (or of the crop itself): background keyed out, scaled back, put back
    where the crop came from."""
    from . import sheet
    x0, y0, x1, y1 = job["crop"]
    zoom = job["zoom"]
    image = Image.open(path)
    has_alpha = image.mode in ("RGBA", "LA") and np.asarray(image.convert("RGBA"))[..., 3].min() < 250
    rgb, alpha, info = sheet._load_sheet(path, "auto" if has_alpha else "#%02x%02x%02x" % GRAY)  # noqa: SLF001
    w, h = x1 - x0, y1 - y0
    scale = 1.0 if image.size == (w, h) else 1.0 / zoom
    sprite, _ = sheet._downscale(rgb, alpha, scale)  # noqa: SLF001
    if sprite.size != (w, h):
        sprite = sprite.resize((w, h), Image.Resampling.NEAREST)
    world = Image.new("RGBA", (CANVAS, CANVAS))
    world.alpha_composite(sprite, (x0, y0))
    return world, dict(kind="context", scale=scale, offset=[x0, y0], background=info.get("background"))


def candidate_image(path, job, before, weight_hint, scale=None, offset=None):
    """Any returned picture as a 500x500 world frame: a full frame as is, a context-sized picture back into its crop, any other
    picture of the figure aligned to the frame."""
    path = Path(path)
    if not path.is_file():
        raise UserError(f"找不到候选图 {path}。")
    image = Image.open(path)
    x0, y0, x1, y1 = job["crop"]
    w, h = x1 - x0, y1 - y0
    if image.size == (CANVAS, CANVAS) and image.mode in ("RGBA", "LA", "P") and not (scale or offset):
        return image.convert("RGBA"), dict(kind="frame")
    if image.size in ((w * job["zoom"], h * job["zoom"]), (w, h)) and not (scale or offset):
        return _from_context(path, job)
    return align(path, before, weight_hint, scale, offset)


# ---------------------------------------------------------------- measurements


def changed(a, b, tol=COLOR_TOL):
    A = np.asarray(a, np.int16)
    B = np.asarray(b, np.int16)
    va, vb = A[..., 3] >= VISIBLE, B[..., 3] >= VISIBLE
    colour = np.abs(A[..., :3] - B[..., :3]).max(2) > tol
    return (va != vb) | (va & vb & colour)


def impact_frame(before, after, labels, scope=None, scope_name=""):
    """Which pixels changed, in which body regions, and how much of it lies outside the intended scope."""
    diff = changed(before, after)
    figure = int((_vis(before) | _vis(after)).sum())
    out = dict(changed=int(diff.sum()), box=_box(diff), figure=figure,
               share=round(float(diff.sum()) / max(1, figure), 3), regions=_region_counts(labels, diff), warnings=[])
    if scope is not None:
        inside = diff & scope
        outside = diff & ~scope
        out["scope"] = dict(inside=int(inside.sum()), outside=int(outside.sum()), outside_regions=_region_counts(labels, outside),
                            inside_regions=_region_counts(labels, inside))
        big = {k: n for k, n in out["scope"]["outside_regions"].items() if n >= OUT_REGION}
        if outside.sum() >= OUT_TOTAL or big:
            parts = "、".join(f"{k} {n} 像素" for k, n in (big or out["scope"]["outside_regions"]).items())
            out["warnings"].append(f"修改范围外变了 {int(outside.sum())} 个像素：{parts}。"
                                   f"{'要求只改' + scope_name + '，' if scope_name else ''}这些地方应该保持原样")
    return out


def _iou(a, b):
    u = (a | b).sum()
    return float((a & b).sum()) / u if u else 1.0


def _hist(image):
    arr = np.asarray(image)
    vis = arr[..., 3] >= VISIBLE
    if not vis.any():
        return None
    q = (arr[vis][:, :3] // 32).astype(np.int32)
    h = np.bincount(q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2], minlength=512).astype(np.float32)
    return h / h.sum()


def _hdist(a, b):
    if a is None or b is None:
        return None
    return round(float(np.abs(a - b).sum() / 2), 3)


def _original(design, data, slot):
    from . import sheet
    try:
        return sheet.original(design, data, slot)
    except UserError:
        return None


def continuity(design, data, slot, before, after, frames=None):
    """After against its neighbours in the same action, measured the same way for before and for the original: silhouette
    overlap, how far top and bottom jump, and how far the colours drift (character consistency)."""
    action = _action_of(design, slot)
    if action is None:
        return dict(action=None, neighbours=[], flags=[], note="这一帧不属于任何动作组，没有相邻帧可比")
    slots = _actions(design)[action]
    k = slots.index(slot)
    native = _native(design, data)
    frames = frames or {}
    rows, flags = [], []
    o_self = _original(design, data, slot)
    for n in ([slots[k - 1]] if k > 0 else []) + ([slots[k + 1]] if k + 1 < len(slots) else []):
        path = native / f"{n:04d}.png"
        if n in frames:
            nb = frames[n]
        elif path.is_file():
            nb = _load(path)
        else:
            rows.append(dict(slot=n, frame=n + 1, state="no_data", note="相邻帧还没画"))
            continue
        vn, vb, va = _vis(nb), _vis(before), _vis(after)
        on = _original(design, data, n)
        row = dict(slot=n, frame=n + 1, iou_before=round(_iou(vb, vn), 3), iou_after=round(_iou(va, vn), 3))
        bn, bb, ba = _box(vn), _box(vb), _box(va)
        if on is not None and o_self is not None:
            vo, von = _vis(o_self), _vis(on)
            row["iou_original"] = round(_iou(vo, von), 3)
            bo, bon = _box(vo), _box(von)
            if bn and bb and ba and bo and bon:
                want = (bo[1] - bon[1], bo[3] - bon[3])
                row["top_jump_before"] = abs((bb[1] - bn[1]) - want[0])
                row["top_jump_after"] = abs((ba[1] - bn[1]) - want[0])
                row["bottom_jump_before"] = abs((bb[3] - bn[3]) - want[1])
                row["bottom_jump_after"] = abs((ba[3] - bn[3]) - want[1])
        hn = _hist(nb)
        row["colour_before"] = _hdist(_hist(before), hn)
        row["colour_after"] = _hdist(_hist(after), hn)
        if row["iou_after"] < row["iou_before"] - 0.08 and row["iou_after"] < row.get("iou_original", 1) - 0.05:
            flags.append(f"和第 {n + 1} 帧的轮廓重合从 {row['iou_before']} 降到 {row['iou_after']}（原版 {row.get('iou_original')}）：连贯性变差")
        for key, word in (("top", "头顶"), ("bottom", "脚底")):
            jb, ja = row.get(f"{key}_jump_before"), row.get(f"{key}_jump_after")
            if ja is not None and ja > 6 and ja > jb + 3:
                flags.append(f"和第 {n + 1} 帧比，{word}多跳了 {ja} px（修改前 {jb} px，按原版的相对位置算）")
        cb, ca = row["colour_before"], row["colour_after"]
        if cb is not None and ca is not None and ca > cb + 0.06 and ca > 1.5 * cb:
            flags.append(f"和第 {n + 1} 帧的配色差别从 {row['colour_before']} 变成 {row['colour_after']}：可能不像同一个角色（发色、衣服颜色）")
        rows.append(row)
    return dict(action=action, neighbours=rows, flags=flags)


def grip_effect(before, after, info):
    """For every hand point: how far the nearest drawn pixel is, before and after. The weapon is drawn at these points and is
    never moved, so a hand that leaves its point leaves the weapon floating."""
    from scipy import ndimage
    rows, flags = [], []
    if not info.get("hands"):
        return dict(hands=[], flags=[], note="这一帧没有握点，不查武器")
    db = ndimage.distance_transform_edt(~_vis(before))
    da = ndimage.distance_transform_edt(~_vis(after))
    for k, (x, y) in enumerate(info["hands"], 1):
        if not (0 <= x < CANVAS and 0 <= y < CANVAS):
            continue
        b, a = round(float(db[y, x]), 1), round(float(da[y, x]), 1)
        rows.append(dict(hand=k, point=[x, y], before=b, after=a))
        if a > max(4.0, b + 3):
            flags.append(f"握点 {k}（{x},{y}）原来离画稿 {b} px，现在 {a} px：武器会悬空，看拼图里带武器的样子")
    return dict(hands=rows, flags=flags, note="武器按原版握点画上去，不会移动；这里只量手和握点的距离，两只手是否握好要看图。")


def _finding_key(f):
    return (f.get("check"), tuple(f.get("frames") or ()), f.get("severity"))


def motion_check(pid, design, data, slot, image, baseline):
    """The motion rules of the frame's action with `image` in place, against the same rules with `baseline` in place (the
    frame before the change). Returns the findings that are new with the image, and the ones it resolved."""
    action = _action_of(design, slot)
    if action is None:
        return dict(state="no_data", note="这一帧不属于任何动作组")
    slots = _actions(design)[action]
    have = plans.drawn(design, data)
    if any(s not in have and s != slot for s in slots):
        return dict(action=action, state="no_data", note=f"“{action}”还没画全，动作检查要等整组画完")
    try:
        from . import motion
        # analyse(frames=...) judges these pictures in place of the project's frames and writes nothing.
        after = motion.analyse(pid, [action], write=False, boards=False, frames={slot: image})
        current = motion.analyse(pid, [action], write=False, boards=False, frames={slot: baseline})
    except Exception as exc:  # noqa: BLE001 - the repair is still judged by the other checks; this one says it has no data
        return dict(action=action, state="no_data", note=f"动作检查没能运行：{type(exc).__name__}: {exc}")
    g = next((g for g in after.get("groups", []) if g["action"] == action), {})
    old = next((g for g in (current or {}).get("groups", []) if g["action"] == action), {})
    before_keys = {_finding_key(f) for f in old.get("findings", [])}
    new = [f for f in g.get("findings", []) if _finding_key(f) not in before_keys]
    gone = [f for f in old.get("findings", []) if _finding_key(f) not in {_finding_key(x) for x in g.get("findings", [])}]
    brief = lambda f: dict(check=f["check"], frames=f["frames"], severity=f["severity"], expected=f.get("expected"),  # noqa: E731
                           actual=f.get("actual"), suggestion=f.get("suggestion"))
    return dict(action=action, state=g.get("state"), state_before=old.get("state"), original=(after.get("original") or {}).get("source"),
                new=[brief(f) for f in new], resolved=[brief(f) for f in gone],
                flags=[f"动作检查新出现{'问题' if f['severity'] == 'problem' else '线索'}：{f['check']}（第 {'、'.join(map(str, f['frames']))} 帧）"
                       f"预期 {f.get('expected')}，实际 {f.get('actual')}" for f in new])


def protection(design, data, slot):
    """Is this frame part of an action the player approved (as the pixels are now)?"""
    protected = plans.protected_slots(design, data)
    action = protected.get(slot)
    states = plans.approval_states(design, data)
    group = _action_of(design, slot)
    pilot = plans.pilot(design, data)
    return dict(protected=bool(action), action=action or group, approval=states.get(group),
                pilot=slot in pilot.get("slots", []), pilot_approved=bool(pilot.get("approved")))


def evaluate(pid, design, data, slot, before, after, labels, info, scope=None, scope_name="", level=2, mask=None, baseline=None):
    imp = impact_frame(before, after, labels, scope, scope_name)
    cont = continuity(design, data, slot, before, after)
    grip = grip_effect(before, after, info)
    mot = motion_check(pid, design, data, slot, after, baseline if baseline is not None else before) if level >= 2 else dict(state="skipped", note="一级只平移缩放，动作检查看位置报告")
    seams = _seams(before, after, mask) if mask is not None and level == 2 else 0
    warnings = list(imp["warnings"]) + cont["flags"] + grip["flags"] + mot.get("flags", [])
    if seams > 3:
        warnings.append(f"修改范围边缘有 {seams} 个像素断开：原来连着的手臂或衣服在边缘处断了，看拼图里的红框边缘")
    return dict(impact=imp, continuity=cont, grips=grip, motion=mot, seam_breaks=seams, warnings=warnings,
                protection=protection(design, data, slot), regions_source=info["source"], regions_how=info["how"])


# ---------------------------------------------------------------- boards


_WEAPON = {"value": None}   # the equipment boards are drawn with: --weapon, else the job's, else the project default


def _armed_fn(design):
    """A function drawing the chosen equipment onto a frame (the workbench's own overlay), or None without a game client."""
    try:
        os.environ["PATCH_ID"] = design
        for p in (str(env.KIT_SCRIPTS), str(env.HERE)):
            if p not in sys.path:
                sys.path.insert(0, p)
        from kit import source
        from kit.config import P
        from workbench.character_preview import load
        overlay = load(design, env.WORK, P, source)
    except BaseException as exc:  # noqa: BLE001 - boards are still useful without the weapon
        if isinstance(exc, KeyboardInterrupt):
            raise
        return None
    kind = overlay.default
    wanted = _WEAPON["value"]
    if wanted:
        hit = [o["id"] for o in overlay.options if wanted in (o["id"], o["label"]) or wanted in o["label"]]
        if not hit:
            raise UserError(f"没有装备“{wanted}”。可选：" + "、".join(f"{o['label']}（{o['id']}）" for o in overlay.options))
        kind = hit[0]
    return lambda image, slot, side="new": overlay.compose(image, slot, side, kind)


def _weapon_from(job):
    if not _WEAPON["value"] and job.get("weapon"):
        _WEAPON["value"] = job["weapon"]


def _tile(image, window, zoom, bg=(70, 76, 92, 255)):
    x0, y0, x1, y1 = window
    tile = Image.new("RGBA", (x1 - x0, y1 - y0), bg)
    tile.alpha_composite(image.crop(window))
    return tile.resize(((x1 - x0) * zoom, (y1 - y0) * zoom), Image.Resampling.NEAREST)


def _heat(before, after, labels, scope, window, zoom):
    """Changed pixels: green inside the scope, red outside (or by body region without a scope); unchanged figure grey."""
    diff = changed(before, after)
    vis = _vis(before) | _vis(after)
    arr = np.zeros((CANVAS, CANVAS, 4), np.uint8)
    arr[vis] = (95, 100, 112, 255)
    if scope is not None:
        arr[diff & scope] = (70, 220, 110, 255)
        arr[diff & ~scope] = (255, 60, 60, 255)
    else:
        for name in REGIONS:
            arr[diff & (labels == IDX[name])] = (*COLORS[name], 255)
    image = Image.fromarray(arr, "RGBA")
    if scope is not None:
        from scipy import ndimage
        edge = scope & ~ndimage.binary_erosion(scope)
        e = np.asarray(image).copy()
        e[edge] = (255, 255, 255, 255)
        image = Image.fromarray(e, "RGBA")
    return _tile(image, window, zoom, (40, 44, 54, 255))


def _region_tile(labels, figure, window, zoom):
    arr = np.zeros((CANVAS, CANVAS, 4), np.uint8)
    for name in REGIONS:
        arr[figure & (labels == IDX[name])] = (*COLORS[name], 255)
    return _tile(Image.fromarray(arr, "RGBA"), window, zoom, (40, 44, 54, 255))


def _zoom_pair(before, after, before_armed, after_armed, box, tw, th):
    """The scope area of before (top row) and after (bottom row), bare and with the weapon, as large as fits one tile."""
    w, h = box[2] - box[0], box[3] - box[1]
    cols = 2 if before_armed is not None else 1
    z = max(1, min((tw - 4) // cols // max(w, 1), (th - 4) // 2 // max(h, 1)))
    tile = Image.new("RGBA", (tw, th), (40, 44, 54, 255))
    for r, pair in enumerate(((before, before_armed), (after, after_armed))):
        for c, image in enumerate(pair[:cols]):
            tile.alpha_composite(_tile(image, box, z), (2 + c * (w * z + 2), r * (th // 2) + 2))
    return tile


def _onion(after, prev, nxt, window, zoom):
    base = Image.new("RGBA", (CANVAS, CANVAS))
    for colour, (n, img) in [((90, 170, 255, 110), p) for p in prev] + [((255, 170, 60, 110), q) for q in nxt]:
        ghost = np.zeros((CANVAS, CANVAS, 4), np.uint8)
        vis = np.asarray(img)[..., 3] >= VISIBLE
        ghost[vis] = colour
        base.alpha_composite(Image.fromarray(ghost, "RGBA"))
    base.alpha_composite(after)
    return _tile(base, window, zoom)


def board(path, design, data, slot, before, after, labels, scope=None, title="", lines=(), neighbours=None):
    """One picture for the agent: original | before | after (weapon on when the client is there) | changes | regions, and
    below: previous frame | after | next frame | onion skin."""
    armed = _armed_fn(design)
    orig = _original(design, data, slot)
    orig = orig if orig is not None else Image.new("RGBA", (CANVAS, CANVAS))
    if neighbours is None:
        neighbours = []
        action = _action_of(design, slot)
        if action:
            slots = _actions(design)[action]
            k = slots.index(slot)
            for n in ([slots[k - 1]] if k > 0 else []) + ([slots[k + 1]] if k + 1 < len(slots) else []):
                p = _frame_path(design, data, n)
                if p.is_file():
                    neighbours.append((n, _load(p)))
    boxes = [_box(_vis(im)) for im in [orig, before, after] + [im for _, im in neighbours]]
    window = _grow(_union(*boxes) or [0, 0, CANVAS, CANVAS], 10)
    w, h = window[2] - window[0], window[3] - window[1]
    zoom = max(1, min(4, 300 // max(w, h, 1)))
    tw, th = w * zoom, h * zoom
    font, cjk = _font(13)
    head = 22
    pad = 8
    top_cols = [("原版" if cjk else "original", armed(orig, slot, "native") if armed else orig),
                ("修改前" if cjk else "before", armed(before, slot, "new") if armed else before),
                ("修改后" if cjk else "after", armed(after, slot, "new") if armed else after)]
    heat = _heat(before, after, labels, scope, window, zoom)
    regions_tile = _region_tile(labels, _vis(before) | _vis(after), window, zoom)
    prev = [(n, im) for n, im in neighbours if n < slot][:1]
    nxt = [(n, im) for n, im in neighbours if n > slot][:1]
    bottom = [(f"#{n + 1}", im, n) for n, im in prev] + [("修改后" if cjk else "after", after, slot)] + [(f"#{n + 1}", im, n) for n, im in nxt]
    text_lines = [title] + list(lines)
    text_h = 18 * len(text_lines) + 8
    width = pad + 5 * (tw + pad)
    height = text_h + 2 * (th + head + pad) + pad + 18
    canvas = Image.new("RGBA", (max(width, 600), height), (52, 58, 72, 255))
    draw = ImageDraw.Draw(canvas)
    y = 4
    for line in text_lines:
        draw.text((pad, y), line if cjk else line.encode("ascii", "replace").decode(), fill=(240, 240, 240, 255), font=font)
        y += 18
    y = text_h
    tiles = [(name, _tile(im, window, zoom)) for name, im in top_cols]
    tiles += [(("变化：绿=范围内 红=范围外 白框=范围" if scope is not None else "变化（按身体分区着色）") if cjk else
               ("diff: green in scope, red outside" if scope is not None else "diff by body region"), heat),
              ("身体分区" if cjk else "regions", regions_tile)]
    for k, (name, tile) in enumerate(tiles):
        x = pad + k * (tw + pad)
        draw.text((x, y), name, fill=(220, 220, 220, 255), font=font)
        canvas.alpha_composite(tile, (x, y + head))
    y += th + head + pad
    row = [(name, _tile(armed(im, n, "new") if armed else im, window, zoom)) for name, im, n in bottom]
    row.append(("叠影：蓝=前一帧 橙=后一帧" if cjk else "onion: blue prev, orange next", _onion(after, prev, nxt, window, zoom)))
    if scope is not None and scope.any():
        row.append(("放大：上=前 下=后 右=带武器" if cjk else "scope zoom: before / after, right = armed",
                    _zoom_pair(before, after, armed(before, slot, "new") if armed else None,
                               armed(after, slot, "new") if armed else None, _grow(_box(scope), 6), tw, th)))
    for k, (name, tile) in enumerate(row):
        x = pad + k * (tw + pad)
        draw.text((x, y), name, fill=(220, 220, 220, 255), font=font)
        canvas.alpha_composite(tile, (x, y + head))
    y += th + head + 2
    x = pad
    for n in REGIONS[1:]:
        draw.rectangle((x, y + 3, x + 10, y + 13), fill=(*COLORS[n], 255))
        label = ZH[n] if cjk else n
        draw.text((x + 14, y), label, fill=(220, 220, 220, 255), font=font)
        x += 14 + int(draw.textlength(label, font=font)) + 12
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(path)
    return path


# ---------------------------------------------------------------- jobs


def _repair_dir(design):
    return env.DESIGN / design / "repair"


def _job_dir(design, job):
    return _repair_dir(design) / job


def _jobs(design):
    base = _repair_dir(design)
    return sorted(p.name for p in base.glob("r[0-9][0-9][0-9]*") if (p / "job.json").is_file()) if base.is_dir() else []


def _load_job(design, job):
    path = _job_dir(design, job) / "job.json"
    if not path.is_file():
        raise UserError(f"没有返修单 {job}。已有：{'、'.join(_jobs(design)) or '无'}（dnfmodel repair list）。")
    return read_json(path)


def _save_job(design, job):
    job["updated"] = now()
    write_json(_job_dir(design, job["id"]) / "job.json", job)


def _new_job_id(design):
    base = _repair_dir(design)
    base.mkdir(parents=True, exist_ok=True)
    n = 1 + max([int(name[1:4]) for name in _jobs(design) if name[1:4].isdigit()] + [0])
    while (base / f"r{n:03d}").exists():
        n += 1
    return f"r{n:03d}"


def _mask_image(weight):
    return Image.fromarray((np.clip(weight, 0, 1) * 255).round().astype(np.uint8), "L")


def _job_mask(design, job):
    folder = _job_dir(design, job["id"])
    path = folder / "mask.png"
    if not path.is_file():
        return None, None
    weight = np.asarray(Image.open(path).convert("L"), np.float32) / 255
    return weight, weight > 0


def _flat(image, window, zoom, bg=GRAY):
    tile = Image.new("RGBA", (window[2] - window[0], window[3] - window[1]), (*bg, 255))
    tile.alpha_composite(image.crop(window))
    return tile.convert("RGB").resize((tile.width * zoom, tile.height * zoom), Image.Resampling.NEAREST)


PROMPT = """# {title}：第 {frame} 帧（文件 {slot:04d}.png，动作“{action}”）返修包

返修级别：{level_text}
要解决的问题：{problem}
修改范围：{scope_text}

## 中文提示（给出图工具）
{zh}

## English prompt
{en}

## 附带的图（都在本文件夹）
- context.png：要改的画面（{cw}×{ch}，原画面放大 {zoom} 倍，纯灰 #808080 背景）。返回的图要和它尺寸完全一样。
- mask_context.png：白色是允许修改的范围，黑色必须保持原像素。context_marked.png 上红框是同一个范围。
- protect_context.png：白色是必须保持的人物像素（范围外的头发、脸、衣服、腿、脚等）。
- reference_original.png：原版同一帧同一位置{armed}，只用来参考姿势、手的位置和握持，不要画成原版角色的样子。
- regions.png：工具推断的身体分区（{regions_source}）。
{refs}
## 导回
dnfmodel repair apply {pid} {job} --candidate <生成的图>{whole_flag}
导入后只把{apply_text}合成回这一帧；候选不会直接覆盖，看过拼图再 dnfmodel repair adopt。
"""


PART_EN = {"前手": "front hand", "后手": "back hand", "左手": "left hand (screen left)", "右手": "right hand (screen right)",
           "手": "hand", "拳": "fist", "拳头": "fist", "拳套": "glove", "腕": "wrist", "手腕": "wrist", "袖": "sleeve", "袖子": "sleeve",
           "手臂": "arm", "胳膊": "arm", "肘": "elbow", "鞋": "shoe", "靴": "boot", "脚": "foot", "腿": "leg", "头发": "hair",
           "马尾": "ponytail", "发饰": "hair ornament", "头饰": "head ornament", "蝴蝶结": "hair bow", "飘带": "ribbon", "披巾": "shawl",
           "围巾": "scarf", "披风": "cape", "脸": "face", "眼": "eyes", "表情": "expression", "上衣": "jacket", "腰带": "belt"}


def _part_en(part):
    if not part:
        return None
    key = max((k for k in PART_EN if k in part), key=len, default=None)
    return f"{PART_EN[key]} ({part})" if key else part


def _prompt_texts(level, part, problem, identity, hands_rule, target, cw, ch):
    problem = (problem or "").rstrip("。.！!；; ")
    identity = (identity or "").rstrip("。. ")
    part_en = _part_en(part)
    keep_zh = "头发、脸、衣服、腿、脚和背景都不要动，颜色、描边、像素位置保持原样"
    keep_en = "Do not touch the hair, face, clothes, legs, feet or background: keep their colours, outlines and pixel positions"
    target_zh = f"{part or '要改的部位'}的位置以 context 图上 ({target[0]}, {target[1]}) 为中心（原版握点，换武器时武器画在这里）。" if target else ""
    target_en = f"Centre the {part_en or 'repaired part'} at ({target[0]}, {target[1]}) in context.png (the original grip point; weapons are drawn there)." if target else ""
    if level == 3:
        zh = (f"重画这张图里的整个人物，保持同一个角色：{identity}。保持原来的姿势和朝向，像素画风、描边粗细、调色板、光照和现在一致。"
              f"要解决：{problem}。玩家没提到的地方（发型、发色、脸、服装、腿和鞋）保持和现在一样。{target_zh}{hands_rule or ''}"
              f"输出与 context.png 相同尺寸（{cw}×{ch}）的一张图，纯灰 #808080 背景，人物位置和大小不变，不加文字、边框、阴影或新背景。")
        en = (f"Redraw the whole character in this image as the same character: {identity}. Keep the pose, facing and size; same pixel-art "
              f"style, outline weight, palette and lighting. Fix: {problem}. Everything the player did not mention stays as it is now. "
              f"{target_en} {hands_rule or ''} Output one image exactly {cw}x{ch} on a flat #808080 grey background, figure in the same "
              f"place and size, no text, frame, shadow or new background.")
    else:
        zh = (f"只修改 mask_context.png 白色区域（context_marked.png 红框内）里的{part or '部位'}：{problem}。白色以外的每个像素必须保持不变，"
              f"{keep_zh}。新画的部分要和范围边缘原有的手臂、衣服自然接上，像素画风、描边粗细、调色板和光照与周围一致，同一个角色：{identity}。"
              f"{target_zh}{hands_rule or ''}输出与 context.png 完全相同尺寸（{cw}×{ch}）的整张图，纯灰 #808080 背景，不缩放、不移动画面，不加文字或边框。")
        en = (f"Edit ONLY the white area of mask_context.png (red outline in context_marked.png): the {part_en or 'part'} — {problem}. Every pixel "
              f"outside the white area must stay exactly as it is. {keep_en}. The new part must connect cleanly to the existing arm and "
              f"clothes at the edge of the area, in the same pixel-art style, outline weight, palette and lighting, same character: "
              f"{identity}. {target_en} {hands_rule or ''} Return the full image at exactly {cw}x{ch}, flat #808080 grey background, "
              f"no scaling or shifting, no text or border.")
    return zh, en


def prepare(pid, slot, part=None, region=None, issue=None, whole=False, feather=2, problem=None):
    row, design, data = _design(pid)
    marks, note = [], ""
    if issue is not None:
        slots, all_marks, note = _issue(design, issue)
        if slot is None:
            if len(slots) != 1:
                raise UserError(f"问题单 #{issue} 涉及 {len(slots)} 帧，用 --frame 指定这次返修哪一帧。")
            slot = slots[0]
        marks = [m for m in all_marks if int(m.get("frame", slot)) == slot]
    if slot is None:
        raise UserError("要说明返修哪一帧：--frame 19（工作台帧号）或 --slot 18（文件序号），或 --issue 问题单号。")
    path = _frame_path(design, data, slot)
    if not path.is_file():
        raise UserError(f"第 {slot + 1} 帧还没画，不需要返修：直接按动作表画。")
    if not whole and not (part or region or marks):
        raise UserError("局部返修要有范围：--part 前手（Agent 按玩家的话选部位）、--region x,y,w,h，或 --issue 带玩家标记。整帧重画用 --whole。")
    before = _load(path)
    labels, info = regions(design, data, slot)
    mask, notes = scope_mask(design, data, slot, labels, info, before, part, region, marks) if (part or region or marks) \
        else (np.zeros((CANVAS, CANVAS), bool), [])
    level = 3 if whole else 2
    visual = baseline.context(row["id"])
    job_id = _new_job_id(design)
    folder = _job_dir(design, job_id)
    folder.mkdir(parents=True)
    shutil.copy2(path, folder / "original.png")
    weight = _feather(mask, feather)
    figure = _vis(before)
    if level == 2:
        crop = _grow(_box(mask), 36)
    else:
        ref = _original(design, data, slot)
        crop = _grow(_union(_box(figure), _box(mask), _box(_vis(ref if ref is not None else before))), 16)
    w, h = crop[2] - crop[0], crop[3] - crop[1]
    zoom = int(max(2, min(8, 640 // max(w, h))))
    mark_notes = _mark_notes(marks, figure, crop, issue)
    context = _flat(before, crop, zoom)
    context.save(folder / "context.png")
    marked = context.copy().convert("RGBA")
    if mask.any():
        from scipy import ndimage
        edge = (mask & ~ndimage.binary_erosion(mask))[crop[1]:crop[3], crop[0]:crop[2]]
        e = Image.fromarray((edge * 255).astype(np.uint8), "L").resize((w * zoom, h * zoom), Image.Resampling.NEAREST)
        red = Image.new("RGBA", marked.size, (255, 40, 40, 255))
        marked.paste(red, (0, 0), e)
    marked.convert("RGB").save(folder / "context_marked.png")
    _mask_image(weight).save(folder / "mask.png")
    edit_zoomed = _mask_image((weight > 0).astype(np.float32)).crop(crop).resize((w * zoom, h * zoom), Image.Resampling.NEAREST)
    edit_zoomed.save(folder / "mask_context.png")
    protect = figure & ~_dilate(mask, 1) if level == 2 else np.zeros_like(figure)
    _mask_image(protect.astype(np.float32)).save(folder / "protect.png")
    _mask_image(protect.astype(np.float32)).crop(crop).resize((w * zoom, h * zoom), Image.Resampling.NEAREST).save(folder / "protect_context.png")
    orig = _original(design, data, slot)
    armed = _armed_fn(design)
    if orig is not None:
        _flat(armed(orig, slot, "native") if armed else orig, crop, zoom).save(folder / "reference_original.png")
    reg = _region_tile(labels, figure, crop, zoom)
    reg_bg = Image.new("RGBA", reg.size, (40, 44, 54, 255))
    reg_bg.alpha_composite(reg)
    reg_bg.convert("RGB").save(folder / "regions.png")
    # Confirmed drawings of the same character for the model to match: the neighbours in this action, the approved pilot.
    refs, ref_lines = [], []
    action = _action_of(design, slot)
    approved = plans.protected_slots(design, data)
    if action:
        slots = _actions(design)[action]
        k = slots.index(slot)
        for n in ([slots[k - 1]] if k > 0 else []) + ([slots[k + 1]] if k + 1 < len(slots) else []):
            p = _frame_path(design, data, n)
            if p.is_file():
                target = folder / "approved" / f"neighbour_{n + 1:03d}.png"
                target.parent.mkdir(exist_ok=True)
                _flat(_load(p), crop, zoom).save(target)
                state = "玩家确认过的动作" if n in approved and not plans.edit_record(design, n).strip() else "同一动作的相邻帧"
                refs.append(env.rel(target))
                ref_lines.append(f"- approved/{target.name}：第 {n + 1} 帧（{state}），同一位置，保持同一个角色和画法。")
    character = data.get("character") or {}
    ref_image = character.get("reference_image")
    if ref_image:
        ref_lines.append(f"- 角色参考图：{ref_image}（玩家给的设定图，确定外观）")
    target_point = None
    hand_pick = None
    if part:
        key = max((k for k in PARTS if k in part), key=len, default=None)
        if key and PARTS[key][1]:
            picked, _ = _pick_hands(info["hands"], PARTS[key][1], [(m["x"], m["y"]) for m in marks], _agent_hands(design, slot))
            if picked:
                hand_pick = picked[0]
                target_point = [(hand_pick[0] - crop[0]) * zoom + zoom // 2, (hand_pick[1] - crop[1]) * zoom + zoom // 2]
    problem = problem or note or (f"{part}需要修正" if part else "整帧需要重画")
    identity = character.get("identity") or row.get("character") or ""
    identity_notes = []
    if not identity.strip() or "TODO" in identity:  # never hand patch.json's placeholder to the image model
        identity = "(write the character's look here from the visual bible before drawing)"
        identity_notes.append("patch.json 里还没写角色外观（character.identity 是空的或 TODO）：提示词里留了占位句，"
                                         "出图前按视觉设定把它换成一句外观描述，或先补 patch.json 再重新 prepare。")
    zh, en = _prompt_texts(level, part, problem, identity, character.get("hands_rule") or "", target_point, w * zoom, h * zoom)
    attached = []
    if visual["active"]:
        # Each repair package is portable and keeps the exact set seen by the artist.
        for i, source in enumerate(visual["references"]):
            name = "baseline/board.png" if i == 0 else f"baseline/frame_{i}.png"
            target = folder / name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(env.WORK / source, target)
            attached.append(name)
            features = [baseline.PARTS[k] for k, item in visual["parts"].items() if item["image"] == source]
            ref_lines.append(f"- {name}：" + ("、".join(features) + "的透明原图" if features else "玩家确认的视觉基准"))
        refs.extend(env.rel(folder / name) for name in attached)
        zh += "\n仅在允许修改的范围内，" + visual["prompt"].replace(visual["board"], attached[0])
        en += "\nWithin the allowed edit area only, match the approved appearance in baseline/board.png. Keep the target pose."
    scope_text = "；".join(notes) if notes else ("整帧（没有指定部位）" if level == 3 else "")
    inside_regions = _region_counts(labels, mask & (figure | _dilate(figure, 2))) if mask.any() else {}
    text = PROMPT.format(title=data.get("title") or row.get("name"), frame=slot + 1, slot=slot, action=action or "无",
                         level_text="二级 局部修复（只改范围内，范围外像素保持不变）" if level == 2 else "三级 整帧重画（作为候选导入，必须检查相邻帧和角色一致性）",
                         problem=problem, scope_text=scope_text + (f"。范围内的身体部位：{'、'.join(f'{k} {n}' for k, n in inside_regions.items())} 像素" if inside_regions else ""),
                         zh=zh, en=en, cw=w * zoom, ch=h * zoom, zoom=zoom, armed="（带默认武器）" if armed else "",
                         regions_source=info["how"], refs="\n".join(ref_lines) + ("\n" if ref_lines else ""), pid=row["id"], job=job_id,
                         whole_flag=" --whole" if level == 3 else "",
                         apply_text="范围内（含边缘羽化）的像素" if level == 2 else "整帧，并检查相邻帧连续性和角色一致性")
    (folder / "prompt.md").write_text(text, "utf-8", newline="\n")
    job = dict(schema=1, id=job_id, project=row["id"], design=design, slot=slot, frame=slot + 1, level=level,
               kind="local" if level == 2 else "whole", part=part, region=region, issue=issue, marks=marks, problem=problem,
               scope_notes=notes, scope_box=_box(mask), crop=crop, zoom=zoom, feather=feather, hand=hand_pick,
               regions_source=info["source"], base_sha=_frame_fp(design, data, slot), created=now(), status="prepared", candidates=[], adoptions=[],
               references=refs, reference_image=ref_image, baseline=visual, weapon=_WEAPON["value"], warnings=mark_notes + identity_notes)
    _save_job(design, job)
    files = ["original.png", "context.png", "context_marked.png", "mask.png", "mask_context.png", "protect.png",
             "protect_context.png", "reference_original.png" if orig is not None else None, "regions.png", "prompt.md"]
    return dict(project=row["id"], job=job_id, folder=env.rel(folder), frame=slot + 1, slot=slot, level=level, scope=notes,
                scope_box=job["scope_box"], inside_regions=inside_regions, crop=crop, zoom=zoom, regions=info["how"],
                files=[f for f in files if f] + attached, references=refs, baseline=visual,
                protection=protection(design, data, slot), warnings=mark_notes + identity_notes,
                next=(f"先别出图：看 {env.rel(folder / 'context_marked.png')} 和工作台里的画面，核对玩家标的位置（见上面的 ⚠）。"
                      + (f"看不出玩家指哪里就用 dnfmodel issue-ask {row['id']} {issue} \"想问的话\" 问玩家，" if issue is not None else "")
                      + f"这张返修单用不上就 dnfmodel repair drop {row['id']} {job_id} --reason \"原因\" 作废；"
                      f"确认就是这一处后，再按 prompt.md 生成候选，dnfmodel repair apply {row['id']} {job_id} --candidate <图>")
                if mark_notes else
                f"把 {env.rel(folder / 'context.png')}、{'baseline/board.png、' if attached else ''}prompt.md 交给出图工具，"
                f"生成后 dnfmodel repair apply {row['id']} {job_id} --candidate <图>")


MARK_NEAR = 6   # px: a player's mark this far or less from the drawn figure counts as on the figure


def _mark_notes(marks, figure, crop, issue):
    """Warnings for player marks that do not sit on the figure or fall outside the repair crop: the agent has to look at
    context_marked.png and may have to ask the player what was meant (dnfmodel issue-ask), not repair a guess."""
    notes = []
    ys, xs = np.nonzero(figure)
    for m in marks:
        if "x" not in m or "y" not in m:
            continue
        x, y = int(m["x"]), int(m["y"])
        far = None if not len(xs) else float(np.sqrt(np.min((xs - x) ** 2 + (ys - y) ** 2)))
        where = f"玩家在第 {int(m.get('frame', 0)) + 1} 帧标的点 ({x},{y})"
        if far is None or far > MARK_NEAR:
            notes.append(f"{where}不在人物身上（离人物轮廓约 {round(far) if far is not None else '?'} px）：先看 context_marked.png 和工作台里的画面，"
                         "确认玩家指的是哪里；看不出来就用 dnfmodel issue-ask " + (f"<工程> {issue} " if issue is not None else "")
                         + "\"说明\" 问玩家，不要按猜的部位修。")
        elif not (crop[0] <= x < crop[2] and crop[1] <= y < crop[3]):
            notes.append(f"{where}在这次返修范围外（范围 {crop}）：返修的部位可能和玩家说的不是一处，先核对。")
    return notes


def _next_candidate(job):
    return f"c{1 + len(job['candidates'])}"


def _record_candidate(pid, row, design, data, job, before, result, aligned, how, level, source=None, extra=None):
    folder = _job_dir(design, job["id"])
    cid = _next_candidate(job)
    target = folder / "candidates" / cid
    target.mkdir(parents=True)
    if source:
        shutil.copy2(source, target / f"input{Path(source).suffix or '.png'}")
    if aligned is not None:
        aligned.save(target / "aligned.png")
    result.save(target / "result.png")
    labels, info = regions(design, data, job["slot"])
    weight, mask = _job_mask(design, job)
    has_scope = mask is not None and mask.any()
    scope = _dilate(mask, 1) if has_scope and level == 2 else (_dilate(mask, 4) if has_scope and level == 3 else None)
    scope_name = job.get("part") or ("标记的地方" if job.get("marks") else ("指定范围" if job.get("region") else ""))
    report = evaluate(pid, design, data, job["slot"], before, result, labels, info, scope, scope_name, level, mask if level == 2 else None)
    report.update(candidate=cid, level=level, how=how, **(extra or {}))
    if level == 2:
        outside = changed(before, result) & ~mask
        report["outside_mask_changed"] = int(outside.sum())
    lines = [f"返修单 {job['id']} 候选 {cid}：第 {job['frame']} 帧，{['', '一级 平移/缩放', '二级 局部', '三级 整帧'][level]}",
             f"变化 {report['impact']['changed']} 像素（人物 {report['impact']['figure']}）；按部位："
             + "、".join(f"{k} {n}" for k, n in list(report['impact']['regions'].items())[:6])]
    if report["impact"].get("scope"):
        s = report["impact"]["scope"]
        lines.append(f"范围内 {s['inside']}，范围外 {s['outside']}" + (("：" + "、".join(f"{k} {n}" for k, n in s['outside_regions'].items())) if s['outside'] else ""))
    lines += [f"! {w}" for w in report["warnings"][:6]]
    b = board(target / "board.png", design, data, job["slot"], before, result, labels, scope, lines[0], lines[1:])
    report["board"] = env.rel(b)
    write_json(target / "report.json", report)
    (target / "report.md").write_text(_report_text(report, job), "utf-8", newline="\n")
    entry = dict(id=cid, level=level, t=now(), source=str(source) if source else None, how=how, base_sha=_frame_fp(design, data, job["slot"]),
                 result=env.rel(target / "result.png"), sha=_sha(target / "result.png"), board=env.rel(b),
                 warnings=report["warnings"], changed=report["impact"]["changed"],
                 outside=(report["impact"].get("scope") or {}).get("outside"))
    job["candidates"].append(entry)
    job["status"] = "candidates"
    _save_job(design, job)
    attempt = _record_attempt(design, data, _place(design, job), job, cid, target / "result.png", report["warnings"])
    return dict(project=row["id"], job=job["id"], candidate=cid, level=level, board=env.rel(b), report=env.rel(target / "report.json"),
                attempt=attempt,
                warnings=report["warnings"], impact=report["impact"], continuity=report["continuity"], grips=report["grips"],
                motion=report["motion"], protection=report["protection"], how=how,
                next=f"看拼图 {env.rel(b)}；满意就 dnfmodel repair adopt {row['id']} {job['id']} {cid}")


def _report_text(report, job):
    imp = report["impact"]
    lines = [f"# 返修单 {job['id']} 候选 {report['candidate']}（第 {job['frame']} 帧，{['', '一级', '二级', '三级'][report['level']]}）", "",
             f"- 身体分区来源：{report['regions_how']}",
             f"- 变化像素：{imp['changed']}（人物 {imp['figure']}，占 {round(imp['share'] * 100, 1)}%），范围 {imp['box']}",
             "- 按部位：" + ("、".join(f"{k} {n}" for k, n in imp["regions"].items()) or "无")]
    if imp.get("scope"):
        s = imp["scope"]
        lines.append(f"- 修改范围内 {s['inside']}，范围外 {s['outside']}：" + ("、".join(f"{k} {n}" for k, n in s["outside_regions"].items()) or "无"))
    if "outside_mask_changed" in report:
        lines.append(f"- 掩码外改变的像素：{report['outside_mask_changed']}（局部合成应为 0）")
    c = report["continuity"]
    for n in c.get("neighbours", []):
        if "iou_after" in n:
            lines.append(f"- 相邻第 {n['frame']} 帧：轮廓重合 修改前 {n['iou_before']} → 修改后 {n['iou_after']}（原版 {n.get('iou_original')}），"
                         f"配色差 {n['colour_before']} → {n['colour_after']}")
    for g in report["grips"].get("hands", []):
        lines.append(f"- 握点 {g['hand']} {g['point']}：离画稿 {g['before']} → {g['after']} px")
    m = report["motion"]
    lines.append(f"- 动作检查（{m.get('action')}）：{m.get('state_before')} → {m.get('state')}；新出现 {len(m.get('new', []))} 条，消失 {len(m.get('resolved', []))} 条"
                 + (f"（{m['note']}）" if m.get("note") else ""))
    p = report["protection"]
    lines.append(f"- 已确认保护：{'是，' + p['action'] + ' 已由玩家确认，采用要 --allow-approved' if p['protected'] else '否'}")
    lines.append("")
    lines += [f"- ⚠ {w}" for w in report["warnings"]] or ["- 没有自动告警（仍要看拼图）"]
    lines += ["", f"拼图：{report['board']}", "", "数字只是线索：手是否握好、接缝是否自然、像不像同一个角色，要看拼图判断。"]
    return "\n".join(lines) + "\n"


def _live(job):
    """A job that was dropped (repair drop) takes no candidates and adopts nothing."""
    if job.get("status") == "dropped":
        why = (job.get("dropped") or {}).get("reason") or ""
        raise UserError(f"返修单 {job['id']} 已作废{('（' + why + '）') if why else ''}，不能再用。需要时重新 dnfmodel repair prepare 一张。")
    return job


def drop(pid, job_id, reason=""):
    """Mark a prepared job as not to be used (a guess at what the player meant, a mark off the figure): it stays on disk and in
    the list as 作废, takes no candidates, and nothing in the frames changes (review3 L1)."""
    row, design, data = _design(pid)
    job = _load_job(design, job_id)
    if job.get("status") in ("adopted", "adopting"):
        raise UserError(f"返修单 {job_id} 的候选已经采用到画面里，不能直接作废：先 dnfmodel repair undo {row['id']} {job_id}，再作废。")
    if job.get("status") == "dropped":
        return dict(project=row["id"], job=job_id, status="dropped", already=True)
    job["status"] = "dropped"
    job["dropped"] = dict(t=now(), reason=(reason or "").strip())
    _save_job(design, job)
    return dict(project=row["id"], job=job_id, status="dropped", reason=job["dropped"]["reason"])


def apply(pid, job_id, candidate, whole=False, scale=None, offset=None):
    row, design, data = _design(pid)
    job = _live(_load_job(design, job_id))
    _weapon_from(job)
    path = _frame_path(design, data, job["slot"])
    if not path.is_file():
        raise UserError(f"第 {job['frame']} 帧的文件不见了，先恢复它（dnfmodel repair rollback 或快照）。")
    _attempt_allowed(design, data, _place(design, job))
    before = _load(path)
    level = 3 if (whole or job["level"] == 3) else 2
    weight, mask = _job_mask(design, job)
    if level == 2 and (mask is None or not mask.any()):
        raise UserError(f"返修单 {job['id']} 没有修改范围（整帧单），用 --whole 导入整帧候选。")
    if level == 2:
        hint = (_dilate(mask, 30) & ~mask).astype(np.float32) + 0.25 * (~mask)
    else:
        hint = np.ones((CANVAS, CANVAS), np.float32)
    aligned, how = candidate_image(candidate, job, before, hint, scale, offset)
    result = compose(before, aligned, weight) if level == 2 else aligned
    return _record_candidate(pid, row, design, data, job, before, result, aligned, how, level, candidate)


def shift(pid, slot=None, job_id=None, dx=0, dy=0, scale=1.0, auto=False):
    """Level 1: the whole frame moved and/or scaled uniformly about the feet, as a candidate."""
    row, design, data = _design(pid)
    if job_id:
        job = _load_job(design, job_id)
        _weapon_from(job)
        slot = job["slot"]
    elif slot is None:
        raise UserError("要说明哪一帧：--frame 19（工作台帧号）或 --slot 18。")
    path = _frame_path(design, data, slot)
    if not path.is_file():
        raise UserError(f"第 {slot + 1} 帧还没画。")
    scale = float(scale or 1.0)
    if abs(scale - 1) > SHIFT_LIMIT:
        raise UserError(f"整体缩放 {round(scale * 100)}% 超过 ±{int(SHIFT_LIMIT * 100)}%：比例差这么多应该重画这一帧（三级），不是缩放。")
    _attempt_allowed(design, data, _place(design, job if job_id else None, slot, None if job_id else "shift"))
    before = _load(path)
    vis = _vis(before)
    box = _box(vis)
    if box is None:
        raise UserError("这一帧是空的。")
    from . import sheet
    orig = _original(design, data, slot)
    feet_now = (sheet._feet_x(vis, box), box[3])  # noqa: SLF001
    if auto:
        if orig is None:
            raise UserError("没有原版参考帧，不能自动对齐脚底。")
        ov = _vis(orig)
        ob = _box(ov)
        dx = int(round(sheet._feet_x(ov, ob) - feet_now[0]))  # noqa: SLF001
        dy = int(ob[3] - box[3])
    sprite = before.crop(box)
    if scale != 1.0:
        sprite = sprite.resize((max(1, round(sprite.width * scale)), max(1, round(sprite.height * scale))), Image.Resampling.NEAREST)
    # Scale about the feet: the bottom centre of the figure stays where it was, then the shift.
    fx = feet_now[0] - box[0]
    x = int(round(box[0] + fx - fx * scale)) + int(dx)
    y = int(round(box[3] - sprite.height)) + int(dy)
    result = Image.new("RGBA", (CANVAS, CANVAS))
    sheet._paste_clipped(result, sprite, x, y)  # noqa: SLF001
    lost = int(vis.sum()) - int(_vis(result).sum()) if scale == 1.0 else None
    if lost:
        raise UserError(f"移动后有 {lost} 个像素出了画布：移动太多。")
    rb = _box(_vis(result))
    # The drawing itself must not change: moved back, every pixel is the frame's own (scale 1), or it is a plain uniform scale.
    back = Image.new("RGBA", (CANVAS, CANVAS))
    sheet._paste_clipped(back, result.crop(rb), rb[0] - int(dx), rb[1] - int(dy))  # noqa: SLF001
    kept = bool(np.array_equal(np.asarray(back), np.asarray(before))) if scale == 1.0 else None
    report = dict(dx=int(dx), dy=int(dy), scale=scale, before_box=box, after_box=rb, shape_kept=kept,
                  shape_note="移回原位后和原帧逐像素相同" if kept else ("等比缩放（最近邻），没有单独拉伸任何部位" if kept is None else "移回后不一致：检查是否出了画布"))
    if orig is not None:
        ob = _box(_vis(orig))
        report.update(foot_vs_original_before=box[3] - ob[3], foot_vs_original_after=rb[3] - ob[3],
                      head_vs_original_before=box[1] - ob[1], head_vs_original_after=rb[1] - ob[1],
                      height_vs_original_before=round((box[3] - box[1]) / max(1, ob[3] - ob[1]), 3),
                      height_vs_original_after=round((rb[3] - rb[1]) / max(1, ob[3] - ob[1]), 3))
    if not job_id:
        job_id = _new_job_id(design)
        folder = _job_dir(design, job_id)
        folder.mkdir(parents=True)
        shutil.copy2(path, folder / "original.png")
        job = dict(schema=1, id=job_id, project=row["id"], design=design, slot=slot, frame=slot + 1, level=1, kind="shift", part=None,
                   region=None, issue=None, marks=[], problem="整帧位置或大小微调", scope_notes=[], scope_box=None,
                   crop=_grow(box, 16), zoom=1, feather=0, base_sha=_frame_fp(design, data, slot), created=now(), status="prepared", candidates=[],
                   adoptions=[], weapon=_WEAPON["value"])
        _save_job(design, job)
    how = dict(kind="shift", **report, note="只做整体平移和等比缩放（最近邻），没有拉伸单个肢体，原版武器不动")
    out = _record_candidate(pid, row, design, data, job, before, result, None, how, 1)
    out["shift"] = report
    return out


def compare(pid, job_id, ids=()):
    row, design, data = _design(pid)
    job = _live(_load_job(design, job_id))
    _weapon_from(job)
    cands = [c for c in job["candidates"] if not ids or c["id"] in ids]
    if not cands:
        raise UserError(f"返修单 {job_id} 还没有候选（dnfmodel repair apply）。")
    folder = _job_dir(design, job_id)
    before = _load(folder / "original.png")
    labels, _ = regions(design, data, job["slot"])
    _, mask = _job_mask(design, job)
    images = [(c, _load(env.WORK / c["result"])) for c in cands]
    armed = _armed_fn(design)
    window = _grow(_union(*[_box(_vis(im)) for _, im in images], _box(_vis(before))), 10)
    w, h = window[2] - window[0], window[3] - window[1]
    zoom = max(1, min(3, 260 // max(w, h, 1)))
    font, cjk = _font(13)
    pad, head = 8, 64
    tw, th = w * zoom, h * zoom
    cols = 1 + len(images)
    canvas = Image.new("RGBA", (pad + cols * (tw + pad), pad + head + 2 * (th + pad) + 10), (52, 58, 72, 255))
    draw = ImageDraw.Draw(canvas)
    scope = _dilate(mask, 1) if mask is not None and mask.any() else None
    columns = [("修改前" if cjk else "before", before, None)] + [(c["id"], im, c) for c, im in images]
    rows = []
    for k, (name, im, c) in enumerate(columns):
        x = pad + k * (tw + pad)
        text = [name]
        if c:
            text.append(f"L{c['level']} {'变化' if cjk else 'changed'} {c['changed']}")
            text.append((f"范围外 {c['outside']}" if cjk else f"outside {c['outside']}") if c.get("outside") is not None else "")
            text.append((f"告警 {len(c['warnings'])}" if cjk else f"warnings {len(c['warnings'])}"))
            rows.append(dict(id=c["id"], level=c["level"], changed=c["changed"], outside=c.get("outside"), warnings=c["warnings"],
                             board=c["board"]))
        for n, t in enumerate(text):
            draw.text((x, pad + n * 15), t if cjk else t.encode("ascii", "replace").decode(), fill=(235, 235, 235, 255), font=font)
        canvas.alpha_composite(_tile(armed(im, job["slot"], "new") if armed else im, window, zoom), (x, pad + head))
        if c:
            canvas.alpha_composite(_heat(before, im, labels, scope if c["level"] != 1 else None, window, zoom), (x, pad + head + th + pad))
    path = folder / f"compare_{stamp()}.png"
    canvas.convert("RGB").save(path)
    return dict(project=row["id"], job=job_id, board=env.rel(path), candidates=rows,
                note="上排带武器的画面，下排变化（绿=范围内，红=范围外）。选范围外变化少、手和接缝看起来对的候选。")


def _plan_entries(design, action):
    plan = plans.load(design)
    return dict(approved=(plan.get("approved_actions") or {}).get(action), reapproval=(plan.get("reapproval") or {}).get(action),
                pilot_approved=plan.get("pilot_approved"))


def _restore_plan_entries(design, action, saved):
    plan = plans.load(design)
    if saved.get("approved") is not None:
        plan.setdefault("approved_actions", {})[action] = saved["approved"]
    else:
        (plan.get("approved_actions") or {}).pop(action, None)
    if saved.get("reapproval") is not None:
        plan.setdefault("reapproval", {})[action] = saved["reapproval"]
    else:
        (plan.get("reapproval") or {}).pop(action, None)
    if saved.get("pilot_approved") is not None:
        plan["pilot_approved"] = saved["pilot_approved"]
    plans.save(design, plan)


def adopt(pid, job_id, cid, allow_approved=False, reason=None, accept_warnings=None):
    row, design, data = _design(pid)
    job = _live(_load_job(design, job_id))
    cand = next((c for c in job["candidates"] if c["id"] == cid), None)
    if cand is None:
        raise UserError(f"返修单 {job_id} 没有候选 {cid}。可选：{'、'.join(c['id'] for c in job['candidates']) or '无'}。")
    path = _frame_path(design, data, job["slot"])
    if _frame_fp(design, data, job["slot"]) != cand["base_sha"]:
        raise UserError(f"第 {job['frame']} 帧在做出候选 {cid} 之后又改过：候选是按旧画面合成的。重新 dnfmodel repair apply 一次再采用。")
    prot = protection(design, data, job["slot"])
    if prot["protected"]:
        if not allow_approved:
            raise UserError(f"“{prot['action']}”已经由玩家确认，采用会改掉第 {job['frame']} 帧。只有玩家明确要求改这一帧时，"
                            f"加 --allow-approved --reason \"玩家原话\"；采用后这个动作要请玩家再看一遍。")
        if not (reason or "").strip():
            raise UserError("--allow-approved 要写 --reason：玩家要求改这一帧的原话。")
    if cand["warnings"] and not (accept_warnings or "").strip():
        raise UserError(f"候选 {cid} 有 {len(cand['warnings'])} 条告警：\n- " + "\n- ".join(cand["warnings"])
                        + f"\n先看拼图 {cand['board']}。看过、确认这样可以时加 --accept-warnings \"看到了什么、为什么可以\"；否则换候选或局部返修。")
    from . import history
    snap = history.snapshot(row["id"], f"返修前_{job_id}_{cid}", quiet=True)
    folder = _job_dir(design, job_id)
    n = len(job["adoptions"]) + 1
    keep = folder / "adoptions" / f"{n:02d}_before.png"
    keep.parent.mkdir(exist_ok=True)
    shutil.copy2(path, keep)
    action = prot["action"]
    saved = _plan_entries(design, action) if prot["protected"] else {}
    # Written down before the frame changes, so an interruption (Ctrl-C, a stuck check) never leaves a changed frame that
    # the job does not know about: undo finds this entry and the copy of the previous file.
    entry = dict(n=n, candidate=cid, level=cand["level"], t=now(), snapshot=snap["name"], before=env.rel(keep), before_sha=_sha(keep),
                 result_sha=cand.get("sha"), after_sha=None, state="writing", action=action, protected=prot["protected"],
                 reason=reason, accepted_warnings=accept_warnings, plan_saved=saved if prot["protected"] else None)
    job["adoptions"].append(entry)
    job["status"] = "adopting"
    _save_job(design, job)
    _write_frame(env.WORK / cand["result"], path)
    if prot["protected"]:
        plans.needs_reapproval(design, [action])
    entry.update(after_sha=_frame_fp(design, data, job["slot"]), state="written")
    job["status"] = "adopted"
    _save_job(design, job)
    place = _place(design, job)
    if place:  # the adopted candidate's attempt (a candidate made before attempts were counted is counted now)
        from . import stage
        key = stage._key(place[0], place[1], stage.normalize_check(place[2]))  # noqa: SLF001
        if not stage.mark_attempt(design, key, dict(job=job_id, candidate_id=cid), adopted=now()):
            try:
                _record_attempt(design, data, place, job, cid, env.WORK / cand["result"], cand.get("warnings") or [])
                stage.mark_attempt(design, key, dict(job=job_id, candidate_id=cid), adopted=now())
            except UserError:
                pass  # the place already had its attempts: the adoption itself is the player's or agent's choice
    after_motion = None
    if action and all(s in plans.drawn(design, data) for s in _actions(design).get(action, [])):
        try:
            from . import motion
            rep = motion.analyse(row["id"], [action])
            g = next((g for g in rep["groups"] if g["action"] == action), {})
            after_motion = dict(action=action, state=g.get("state"), findings=len(g.get("findings", [])))
        except Exception as exc:  # noqa: BLE001
            after_motion = dict(action=action, state="no_data", note=f"{type(exc).__name__}: {exc}")
    entry["motion_after"] = after_motion
    entry["state"] = "done"
    _save_job(design, job)
    issue_hint = (f"问题单 #{job['issue']}：在工作台复核后用 dnfmodel issue-fix {row['id']} {job['issue']} \"说明\" 标记已修待复核。"
                  if job.get("issue") is not None else None)
    edited = bool(plans.edit_record(design, job["slot"]).strip())
    return dict(project=row["id"], job=job_id, adopted=cid, frame=job["frame"], snapshot=snap["name"], before_copy=env.rel(keep),
                reapproval=[action] if prot["protected"] else [], motion=after_motion, issue=issue_hint,
                undo=f"dnfmodel repair undo {row['id']} {job_id}",
                note="握点核对记录绑定画面，这一帧的握点要重新看一遍（工作台带武器）。"
                     + ("这一帧在工作台有手改像素，导出时会叠在新画面上：在工作台打开这一帧确认手改还对。" if edited else ""))


def _write_back(design, data, job, target_file, label, force=False, expect_sha=None, expect_file=None):
    """expect_sha: the frame's fingerprint after the adoption; expect_file: the raw file hash to accept when the adoption
    was interrupted before its fingerprint was written down."""
    path = _frame_path(design, data, job["slot"])
    if not force and expect_sha and _frame_fp(design, data, job["slot"]) != expect_sha:
        raise UserError(f"第 {job['frame']} 帧在采用之后又被别的操作改过，撤销会把那次修改也丢掉。确认要丢掉时加 --force。")
    if not force and not expect_sha and expect_file and _sha(path) not in (expect_file, None):
        raise UserError(f"第 {job['frame']} 帧和上次采用写入的画面不同，撤销会把别的修改也丢掉。确认要丢掉时加 --force。")
    folder = _job_dir(design, job["id"])
    keep = folder / "adoptions" / f"{stamp()}_{label}_replaced.png"
    keep.parent.mkdir(exist_ok=True)
    if path.is_file():
        shutil.copy2(path, keep)
    _write_frame(target_file, path)
    return keep


def undo(pid, job_id, force=False):
    row, design, data = _design(pid)
    job = _load_job(design, job_id)
    live = [a for a in job["adoptions"] if not a.get("undone")]
    if not live:
        raise UserError(f"返修单 {job_id} 没有可撤销的采用。")
    last = live[-1]
    from . import followup
    shas_before = followup.fixed_frames_now(design)
    keep = _write_back(design, data, job, env.WORK / last["before"], "undo", force, last.get("after_sha"), last.get("result_sha"))
    if last.get("action") and last.get("plan_saved"):
        _restore_plan_entries(design, last["action"], last["plan_saved"])
    last["undone"] = now()
    last["undo_copy"] = env.rel(keep)
    job["status"] = "adopted" if len(live) > 1 else "candidates"
    _save_job(design, job)
    restored = _sha(_frame_path(design, data, job["slot"]))
    reopened = followup.after_undo(design, job, f"撤销返修，第 {job['frame']} 帧", shas_before)
    try:
        plans.revive_approvals(design)
    except Exception:  # noqa: BLE001 - the undo itself is what matters
        pass
    return dict(project=row["id"], job=job_id, undone=last["candidate"], frame=job["frame"], same_as_before=restored == last["before_sha"],
                replaced_copy=env.rel(keep), approval=protection(design, data, job["slot"]), reopened_issues=reopened)


def rollback(pid, job_id, force=False):
    row, design, data = _design(pid)
    job = _load_job(design, job_id)
    original = _job_dir(design, job_id) / "original.png"
    live = [a for a in job["adoptions"] if not a.get("undone")]
    if not live and not force:
        if _sha(_frame_path(design, data, job["slot"])) == _sha(original):
            return dict(project=row["id"], job=job_id, frame=job["frame"], changed=False, note="这一帧本来就是返修前的样子。")
        raise UserError("这个返修单没有采用过候选，现在的画面是别的操作改的。确认要回到返修单建立时的画面再加 --force。")
    from . import followup
    shas_before = followup.fixed_frames_now(design)
    keep = _write_back(design, data, job, original, "rollback", force, live[-1].get("after_sha") if live else None,
                       live[-1].get("result_sha") if live else None)
    first = live[0] if live else None
    if first and first.get("action") and first.get("plan_saved"):
        _restore_plan_entries(design, first["action"], first["plan_saved"])
    for a in live:
        a["undone"] = now()
    job["status"] = "rolled_back"
    job.setdefault("events", []).append(dict(op="rollback", t=now(), copy=env.rel(keep)))
    _save_job(design, job)
    reopened = followup.after_undo(design, job, f"回到返修前，第 {job['frame']} 帧", shas_before)
    try:
        plans.revive_approvals(design)
    except Exception:  # noqa: BLE001 - the undo itself is what matters
        pass
    return dict(project=row["id"], job=job_id, frame=job["frame"], changed=True,
                same_as_prepared=_sha(_frame_path(design, data, job["slot"])) == _sha(original), replaced_copy=env.rel(keep),
                approval=protection(design, data, job["slot"]), reopened_issues=reopened)


# ---------------------------------------------------------------- impact of any change


def _snapshot_frames(pid, name):
    from . import history
    rows = history.snapshots(pid)
    hit = next((r for r in rows if r["name"] == name), None) or next((r for r in rows if r.get("label") == name), None) \
        or next((r for r in rows if name in r["name"]), None)
    if not hit:
        raise UserError("找不到这个快照。可选：" + "、".join(r["name"] for r in rows[:8]))
    return env.BACKUPS / pid / hit["name"] / "output" / "native_frames", hit["name"]


def _frames_in(folder):
    folder = Path(folder)
    return {int(p.stem): p for p in folder.glob("[0-9][0-9][0-9][0-9].png")} if folder.is_dir() else {}


def impact(pid, job_id=None, cid=None, snapshot=None, before_dir=None, frames=(), part=None, region=None, issue=None):
    """What a change touched. With a job: one candidate (or the adopted frame) against the frame before. With a snapshot or a
    folder: every frame of the project against it - which frames changed at all, and for each the body regions, the pixels
    outside the intended scope, approved actions, neighbours and grips."""
    row, design, data = _design(pid)
    if job_id:
        job = _load_job(design, job_id)
        _weapon_from(job)
        folder = _job_dir(design, job_id)
        if cid:
            cand = next((c for c in job["candidates"] if c["id"] == cid), None)
            if not cand:
                raise UserError(f"返修单 {job_id} 没有候选 {cid}。")
            rep = read_json(folder / "candidates" / cid / "report.json")
            return dict(project=row["id"], job=job_id, candidate=cid, board=rep["board"], warnings=rep["warnings"], impact=rep["impact"],
                        continuity=rep["continuity"], grips=rep["grips"], motion=rep["motion"], protection=rep["protection"])
        before_map = {job["slot"]: folder / "original.png"}
        only = job["slot"]
        intended = [job["slot"]]
        part, region = part or job.get("part"), region or job.get("region")
        marks = job.get("marks") or []
        out_base = folder / f"impact_{stamp()}"
        label = f"返修单 {job_id}"
    else:
        if snapshot:
            src, name = _snapshot_frames(row["id"], snapshot)
            label = f"快照 {name}"
        elif before_dir:
            src, label = Path(before_dir), f"文件夹 {before_dir}"
        else:
            raise UserError("要说明和什么比：--job 返修单、--snapshot 快照名，或 --before 帧文件夹。")
        before_map = _frames_in(src)
        if not before_map:
            raise UserError(f"{label} 里没有帧文件。")
        intended = list(frames)
        marks = []
        if issue is not None:
            slots, all_marks, _ = _issue(design, issue)
            intended = intended or slots
            marks = all_marks
        out_base = _repair_dir(design) / "impact" / stamp()
        only = None
    now_map = _frames_in(_native(design, data))
    if only is not None:
        now_map = {k: v for k, v in now_map.items() if k == only}
    keys = sorted(set(before_map) | set(now_map))
    changed_frames, same_bytes, added, removed = [], 0, [], []
    for s in keys:
        b, a = before_map.get(s), now_map.get(s)
        if b is None:
            added.append(s)
            continue
        if a is None:
            removed.append(s)
            continue
        if b.read_bytes() == a.read_bytes():
            same_bytes += 1
            continue
        if changed(_load(b), _load(a)).any():
            changed_frames.append(s)
        else:
            same_bytes += 1
    unexpected = [s for s in changed_frames + added + removed if intended and s not in intended]
    out_base.mkdir(parents=True, exist_ok=True)
    per, boards, warnings = [], [], []
    if unexpected:
        warnings.append(f"这些帧不在要改的范围里却变了：第 {'、'.join(str(s + 1) for s in unexpected[:20])} 帧")
    if removed:
        warnings.append(f"这些帧不见了：第 {'、'.join(str(s + 1) for s in removed[:20])} 帧")
    plan = plans.load(design)
    approved = plan.get("approved_actions") or {}
    reapproval = plan.get("reapproval") or {}
    groups = _actions(design)
    for s in changed_frames[:24]:
        before, after = _load(before_map[s]), _load(now_map[s])
        labels, info = regions(design, data, s)
        scope, scope_name = None, ""
        if s in intended and (part or region or marks):
            frame_marks = [m for m in marks if int(m.get("frame", s)) == s]
            mask, _ = scope_mask(design, data, s, labels, info, before, part, region, frame_marks)
            scope, scope_name = _dilate(mask, 4), part or "标记的地方"
        rep = evaluate(row["id"], design, data, s, before, after, labels, info, scope, scope_name, 3, baseline=before)
        action = _action_of(design, s)
        rep["approved_action"] = action if action in approved or action in reapproval else None
        if rep["approved_action"]:
            state = "已确认，画面已变（需要玩家再看）" if action in reapproval or plans.approval_states(design, data).get(action) == "changed" \
                else "已确认"
            rep["warnings"].append(f"第 {s + 1} 帧属于玩家确认过的“{action}”（{state}）")
        lines = [f"{label} → 现在：第 {s + 1} 帧", f"变化 {rep['impact']['changed']} 像素；按部位：" +
                 "、".join(f"{k} {n}" for k, n in list(rep['impact']['regions'].items())[:6])]
        if rep["impact"].get("scope"):
            sc = rep["impact"]["scope"]
            lines.append(f"范围（{scope_name}）内 {sc['inside']}，范围外 {sc['outside']}：" + "、".join(f"{k} {n}" for k, n in sc["outside_regions"].items()))
        lines += [f"! {w}" for w in rep["warnings"][:5]]
        b = board(out_base / f"frame_{s + 1:03d}.png", design, data, s, before, after, labels, scope, lines[0], lines[1:])
        rep["board"] = env.rel(b)
        boards.append(b)
        per.append(dict(slot=s, frame=s + 1, action=action, **rep))
        warnings += [f"第 {s + 1} 帧：{w}" for w in rep["warnings"]]
    if len(changed_frames) > 24:
        warnings.append(f"变了 {len(changed_frames)} 帧，只详细分析了前 24 帧")
    board_path = None
    if boards:
        tiles = [Image.open(p) for p in boards[:8]]
        width = max(t.width for t in tiles)
        sheet_img = Image.new("RGB", (width, sum(t.height for t in tiles) + 6 * len(tiles)), (30, 32, 40))
        y = 0
        for t in tiles:
            sheet_img.paste(t, (0, y))
            y += t.height + 6
        board_path = out_base / "board.png"
        sheet_img.save(board_path)
    affected = sorted({p["action"] for p in per if p.get("approved_action")})
    result = dict(project=row["id"], compared=label, frames_total=len(keys), changed=[s + 1 for s in changed_frames],
                  unchanged=same_bytes, added=[s + 1 for s in added], removed=[s + 1 for s in removed],
                  intended=[s + 1 for s in intended], unexpected=[s + 1 for s in unexpected], approved_actions_affected=affected,
                  frames=per, warnings=warnings, board=env.rel(board_path) if board_path else None, folder=env.rel(out_base),
                  note="“其他帧没变”只说明改动没有扩散；要改的那一帧是不是只改了该改的地方，看每帧的范围外变化和拼图。")
    write_json(out_base / "report.json", result)
    (out_base / "report.md").write_text(_impact_text(result), "utf-8", newline="\n")
    return result


def _impact_text(r):
    lines = [f"# 影响范围：{r['compared']} → 现在（{r['project']}）", "",
             f"- 比较 {r['frames_total']} 帧：变了 {len(r['changed'])} 帧 {r['changed'][:20]}，没变 {r['unchanged']} 帧"
             + (f"，新增 {r['added']}" if r["added"] else "") + (f"，缺少 {r['removed']}" if r["removed"] else ""),
             f"- 要改的帧：{r['intended'] or '没指定'}；意外变化：{r['unexpected'] or '无'}",
             f"- 受影响的已确认动作：{'、'.join(r['approved_actions_affected']) or '无'}", ""]
    for f in r["frames"]:
        imp = f["impact"]
        lines.append(f"## 第 {f['frame']} 帧（{f.get('action') or '无动作组'}）")
        lines.append(f"- 身体分区来源：{f['regions_how']}")
        lines.append(f"- 变化 {imp['changed']} 像素（人物 {imp['figure']}，{round(imp['share'] * 100, 1)}%）：" + "、".join(f"{k} {n}" for k, n in imp["regions"].items()))
        if imp.get("scope"):
            s = imp["scope"]
            lines.append(f"- 范围内 {s['inside']}，范围外 {s['outside']}：" + ("、".join(f"{k} {n}" for k, n in s["outside_regions"].items()) or "无"))
        for n in f["continuity"].get("neighbours", []):
            if "iou_after" in n:
                lines.append(f"- 相邻第 {n['frame']} 帧：轮廓重合 {n['iou_before']} → {n['iou_after']}（原版 {n.get('iou_original')}），配色差 {n['colour_before']} → {n['colour_after']}")
        for g in f["grips"].get("hands", []):
            lines.append(f"- 握点 {g['hand']} {g['point']}：离画稿 {g['before']} → {g['after']} px")
        m = f["motion"]
        lines.append(f"- 动作检查：{m.get('state_before')} → {m.get('state')}，新出现 {len(m.get('new', []))} 条" + (f"（{m['note']}）" if m.get("note") else ""))
        lines += [f"- ⚠ {w}" for w in f["warnings"]]
        lines.append(f"- 拼图：{f['board']}")
        lines.append("")
    lines += [f"- ⚠ {w}" for w in r["warnings"]] or ["- 没有自动告警"]
    lines += ["", r["note"]]
    return "\n".join(lines) + "\n"


def listing(pid, job_id=None):
    row, design, data = _design(pid)
    if job_id:
        return _load_job(design, job_id)
    rows = []
    for name in _jobs(design):
        j = read_json(_job_dir(design, name) / "job.json")
        rows.append(dict(job=name, frame=j["frame"], level=j["level"], part=j.get("part"), issue=j.get("issue"), status=j["status"],
                         candidates=[c["id"] for c in j["candidates"]],
                         adopted=[a["candidate"] for a in j["adoptions"] if not a.get("undone")]))
    return dict(project=row["id"], jobs=rows)


# ---------------------------------------------------------------- command line


def _region_arg(text):
    if not text:
        return None
    parts = [int(float(v)) for v in str(text).replace("，", ",").split(",")]
    if len(parts) != 4 or parts[2] <= 0 or parts[3] <= 0:
        raise UserError("--region 要写成 x,y,宽,高（500×500 世界坐标）。")
    return parts


def _offset_arg(text):
    if not text:
        return None
    parts = [int(float(v)) for v in str(text).replace("，", ",").split(",")]
    if len(parts) != 2:
        raise UserError("--offset 要写成 x,y（候选人物左上角放在世界坐标的位置）。")
    return parts


def _text(action, r):
    if action == "prepare":
        return (f"返修单 {r['job']}：第 {r['frame']} 帧，{'二级 局部' if r['level'] == 2 else '三级 整帧'}。\n范围：{'；'.join(r['scope']) or '整帧'}\n"
                f"身体分区：{r['regions']}\n文件夹 {r['folder']}（{'、'.join(r['files'])}）\n"
                + ("注意：这一帧属于玩家确认过的“" + r['protection']['action'] + "”，采用时需要玩家授权。\n" if r["protection"]["protected"] else "")
                + "".join(f"⚠ {w}\n" for w in r.get("warnings") or [])
                + f"下一步：{r['next']}")
    if action in ("apply", "shift"):
        imp = r["impact"]
        if action == "shift":
            lines = [f"候选 {r['candidate']}（返修单 {r['job']}，一级 整体移动/缩放）：{r['shift']['shape_note']}"]
        else:
            lines = [f"候选 {r['candidate']}（返修单 {r['job']}，{['', '一级', '二级', '三级'][r['level']]}）：变化 {imp['changed']} 像素，按部位 "
                     + "、".join(f"{k} {n}" for k, n in list(imp['regions'].items())[:6])]
        if imp.get("scope"):
            lines.append(f"范围内 {imp['scope']['inside']}，范围外 {imp['scope']['outside']}")
        if action == "shift":
            s = r["shift"]
            lines.append(f"平移 ({s['dx']},{s['dy']})，缩放 {s['scale']}；脚底比原版 {s.get('foot_vs_original_before')} → {s.get('foot_vs_original_after')} px，"
                         f"头顶比原版 {s.get('head_vs_original_before')} → {s.get('head_vs_original_after')} px")
        for g in r["grips"].get("hands", []):
            lines.append(f"握点 {g['hand']} {g['point']}：离画稿 {g['before']} → {g['after']} px")
        lines += [f"⚠ {w}" for w in r["warnings"]] or ["没有自动告警（仍要看拼图）"]
        lines.append(f"拼图：{r['board']}")
        lines.append(f"下一步：{r['next']}")
        return "\n".join(lines)
    if action == "compare":
        return "\n".join([f"比较图：{r['board']}"] + [f"{c['id']}（{c['level']} 级）：变化 {c['changed']}，范围外 {c['outside']}，告警 {len(c['warnings'])}"
                                                    for c in r["candidates"]] + [r["note"]])
    if action == "adopt":
        return (f"已采用 {r['adopted']} 到第 {r['frame']} 帧。采用前快照 {r['snapshot']}，原文件另存 {r['before_copy']}。"
                + (f"\n“{'、'.join(r['reapproval'])}”要请玩家再看一遍。" if r["reapproval"] else "")
                + (f"\n{r['issue']}" if r.get("issue") else "") + f"\n{r['note']}\n撤销：{r['undo']}")
    if action in ("undo", "rollback"):
        if action == "undo":
            text = f"已撤销 {r['undone']}，第 {r['frame']} 帧{'和采用前逐字节相同' if r['same_as_before'] else '已写回（和采用前不同，检查！）'}。"
        else:
            text = r.get("note") or f"第 {r['frame']} 帧已回到返修单建立时的画面（{'一致' if r['same_as_prepared'] else '不一致，检查！'}）。"
        if r.get("reopened_issues"):
            text += ("\n问题单 " + "、".join(f"#{n}" for n in r["reopened_issues"]) + " 已自动退回“待修”（画面回到了修改前，原因记在问题单里）。"
                     "告诉玩家这一处现在是改之前的样子。")
        return text
    if action == "impact":
        if "candidate" in r:
            return "\n".join([f"候选 {r['candidate']}：拼图 {r['board']}"] + [f"⚠ {w}" for w in r["warnings"]])
        return _impact_text(r)
    if action == "list":
        if "jobs" not in r:
            return json.dumps(r, ensure_ascii=False, indent=2)
        return "\n".join(f"{j['job']} 第 {j['frame']} 帧 {j['level']} 级 {j.get('part') or ''} "
                         f"{'作废' if j['status'] == 'dropped' else j['status']} 候选 {j['candidates']} 采用 {j['adopted']}"
                         for j in r["jobs"]) or "还没有返修单。"
    if action == "drop":
        return f"返修单 {r['job']} 已作废" + (f"（{r.get('reason')}）" if r.get("reason") else "") + "，画面没有改动。"
    return json.dumps(r, ensure_ascii=False, indent=2)


def cmd_repair(a):
    action = a.action
    rest = list(a.rest or [])
    _WEAPON["value"] = a.weapon
    if action == "list":
        r = listing(a.project, rest[0] if rest else None)
        return emit(r, a.json, _text(action, r))
    _, design, data = _design(a.project)
    slot = _slot_of(a, data)
    if action == "prepare":
        r = prepare(a.project, slot, a.part, _region_arg(a.region), a.issue, a.whole, a.feather, a.problem)
    elif action == "shift":
        r = shift(a.project, slot, rest[0] if rest else None, a.dx, a.dy, a.scale or 1.0, a.auto)
    else:
        if action != "impact" and not rest:
            raise UserError(f"repair {action} 要给返修单号，例如 dnfmodel repair {action} {a.project} r001 ...（dnfmodel repair list 查看）。")
        if action == "apply":
            if not a.candidate:
                raise UserError("要给候选图：--candidate <生成的图>。")
            r = apply(a.project, rest[0], a.candidate, a.whole, a.scale, _offset_arg(a.offset))
        elif action == "compare":
            r = compare(a.project, rest[0], rest[1:])
        elif action == "adopt":
            if len(rest) < 2:
                raise UserError("要说明采用哪个候选：dnfmodel repair adopt <项目> <返修单> <候选，如 c1>。")
            r = adopt(a.project, rest[0], rest[1], a.allow_approved, a.reason, a.accept_warnings)
        elif action == "drop":
            r = drop(a.project, rest[0], a.reason or "")
        elif action == "undo":
            r = undo(a.project, rest[0], a.force)
        elif action == "rollback":
            r = rollback(a.project, rest[0], a.force)
        elif action == "impact":
            frames = [int(v) - 1 for v in str(a.frame).replace("，", ",").split(",") if v.strip()] if a.frame else \
                ([int(a.slot)] if a.slot is not None else [])
            r = impact(a.project, a.job or (rest[0] if rest else None), a.cand or (rest[1] if len(rest) > 1 else None), a.snapshot, a.before,
                       frames, a.part, _region_arg(a.region), a.issue)
        else:
            raise UserError(f"不认识的操作 {action}。")
    emit(r, a.json, _text(action, r))


def register(add):
    sp = add("repair", cmd_repair, "返修一帧（一级整体微调、二级局部、三级整帧候选）和检查改动的影响范围")
    sp.add_argument("action", choices=["prepare", "shift", "apply", "compare", "adopt", "undo", "rollback", "impact", "list", "drop"],
                    help="prepare 局部/整帧返修包；shift 一级平移缩放；apply 导入候选；compare 比较候选；adopt 采用；undo 撤销上次采用；"
                         "rollback 回到返修前；impact 影响范围；list 返修单；drop 作废用不上的返修单（--reason 写原因）")
    sp.add_argument("project")
    sp.add_argument("rest", nargs="*", help="返修单号（r001）和候选（c1 c2 ...）")
    sp.add_argument("--frame", help="工作台帧号（从 1 开始，玩家说的“第 19 帧”）；impact 可写多个：19,20")
    sp.add_argument("--slot", type=int, help="文件序号（0018.png 写 18）")
    sp.add_argument("--part", help="部位：前手、后手、手、腕、袖、手臂、鞋、腿、头发、发饰、飘带、脸……")
    sp.add_argument("--region", help="修改范围 x,y,宽,高（500×500 世界坐标），Agent 看图决定")
    sp.add_argument("--issue", type=int, help="问题单号：取它的帧和玩家标记")
    sp.add_argument("--problem", help="要解决的问题（写进提示词），默认取问题单说明")
    sp.add_argument("--whole", action="store_true", help="三级：整帧重画包 / 把候选作为整帧导入")
    sp.add_argument("--feather", type=int, default=2, help="掩码内侧的羽化宽度（像素，默认 2）")
    sp.add_argument("--candidate", help="apply：生成的候选图")
    sp.add_argument("--scale", type=float, help="apply：候选人物的缩放（默认自动）；shift：整体等比缩放（±10%% 内）")
    sp.add_argument("--offset", help="apply：候选人物左上角的世界坐标 x,y（默认自动对齐）")
    sp.add_argument("--dx", type=int, default=0, help="shift：水平移动像素")
    sp.add_argument("--dy", type=int, default=0, help="shift：垂直移动像素")
    sp.add_argument("--auto", action="store_true", help="shift：脚底对齐原版")
    sp.add_argument("--allow-approved", action="store_true", help="adopt：玩家明确要求改已确认动作里的这一帧")
    sp.add_argument("--reason", help="adopt：玩家要求改这一帧的原话（配合 --allow-approved）；drop：作废的原因")
    sp.add_argument("--accept-warnings", help="adopt：看过拼图后接受告警的说明")
    sp.add_argument("--force", action="store_true", help="undo/rollback：画面在采用后被别的操作改过也写回")
    sp.add_argument("--weapon", help="拼图里画哪件装备（工作台的装备名或 id，如 东方棍、tonfa）；默认用返修单记下的或工程默认装备")
    sp.add_argument("--job", help="impact：返修单号")
    sp.add_argument("--cand", help="impact：候选号")
    sp.add_argument("--snapshot", help="impact：和这个快照比")
    sp.add_argument("--before", help="impact：和这个帧文件夹比")
    return sp
