"""Read-only motion review of a project, action by action: the original's own motion, the new drawing's, and where they differ.

    dnfmodel motion <project> [--clip 名字 ...] [--json]     analyse and write design/<id>/motion/report.json (+ .md, evidence)
    dnfmodel motion <project> --original                      the original's readable summary per action (no drawing needed)
    dnfmodel motion <project> --review ID --verdict ok|redraw --note "..."   the agent's visual judgement of one finding
    dnfmodel motion <project> --points 9:head=250,283;feet=232,385|257,380    key points the agent read off a new frame

The program measures; the agent looks. A finding says what was expected (from the original and the class rules), what the
drawing does, how sure the measurement is, which picture to look at and what to do; it never moves, stretches or redraws a
frame. Checks without data say "no_data", never "pass". Every result is bound to the frames' pixels, the action groups, the
equipment and the rules version: when one of them changes, only the affected groups count as unchecked again.

The original is read from the game client's layers when one is there (kit/motion_tracks.py, cached per class skeleton under
<workspace>/kb/motion, so another character of the same class reuses it); without a client the reference composites are
measured as pictures, with lower confidence.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .common import UserError, env, now, out_dir, patch_data, read_json, write_json
from . import plan as plans

ANALYSIS = 1


def _kit():
    for p in (str(env.KIT_SCRIPTS), str(env.HERE)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from kit import motion, motion_tracks
    return motion, motion_tracks


def _design(pid):
    from .common import resolve_project
    row = resolve_project(pid)
    design = row.get("current") or row["designs"][0]
    data = patch_data(design)
    if not data:
        raise UserError(f"工程 {row['id']} 还没有建立职业工程（dnfmodel new）。")
    return row, design, data


def folder(design):
    return env.DESIGN / design / "motion"


def _sha(path):
    return hashlib.sha1(path.read_bytes()).hexdigest()[:16] if path.is_file() else None


def clips_sha(design):
    path = env.DESIGN / design / "clips.json"
    return _sha(path)


# ---------------------------------------------------------------- the original


def _client(design):
    """(P, source, game) of this project's class on the game client. Raises when there is no client or no kit: that, and
    only that, is "no client"."""
    os.environ["PATCH_ID"] = design
    from kit import source
    from kit.config import P
    from dnf_paths import require_game
    if P is None or P.id != design:
        raise RuntimeError("kit loaded for another project")
    return P, source, require_game()


def client_fingerprint(design):
    """The fingerprint of the client files the original analysis reads (kit motion_tracks.fingerprint), or None without a
    client. A group measured under another fingerprint (the client was updated) or from the composites while a client is
    here now is out of date."""
    try:
        _, tracks = _kit()
        P, _, game = _client(design)
        return tracks.fingerprint(P, game)
    except BaseException as exc:  # noqa: BLE001 - no client, no kit: nothing to compare with
        if isinstance(exc, KeyboardInterrupt):
            raise
        return None


def original(design, data, log=None):
    """({slot: measurement}, info). From the client's layers when possible, else from the reference composite pictures.

    Only a missing client or kit falls back quietly. A client that is there but fails to measure (a broken cache, a reader
    error) gets one more try without the cache; if it still fails the composites are used and info says it was an error,
    not "no client"."""
    _, tracks = _kit()
    try:
        client = _client(design)
    except BaseException as exc:  # noqa: BLE001 - no client (or no kit): measure the composites instead, and say so
        if isinstance(exc, KeyboardInterrupt):
            raise
        client, why, error = None, str(exc) or type(exc).__name__, False
    if client is not None:
        P, source, game = client
        cache = env.WORK / "kb" / "motion"
        for attempt in (1, 2):
            try:
                rows, info = tracks.original_tracks(P, source, game, cache, log=log)
                info["source"] = "layers"
                return rows, info
            except Exception as exc:  # noqa: BLE001 - try again without the cache, then say what failed
                why, error = f"{type(exc).__name__}: {exc}", True
                bad = cache / f"{tracks.skeleton_key(P)}.json"
                if attempt == 1 and bad.is_file():
                    bad.replace(bad.with_name(bad.name + ".bad"))
                    continue
                break
    ref = env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames"
    rows = {}
    for path in sorted(ref.glob("[0-9][0-9][0-9][0-9].png")):
        rows[int(path.stem)] = None  # filled per group (relative head and torso need the group's first frame)
    return rows, dict(source="composite", reason=why, error=error, path=str(ref))


def _composite_group(design, data, slots):
    _, tracks = _kit()
    ref = env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames"
    images = [Image.open(ref / f"{s:04d}.png") for s in slots if (ref / f"{s:04d}.png").is_file()]
    if len(images) != len(slots):
        return None
    return tracks.image_track(images)


def _layer_rows(rows, slots):
    """Original layer measurements of one group as relative head and torso offsets from its first frame, like image_track.
    Body parts the class data may add (parts: hands, shoulders, hips, soles, lean ...) are passed through untouched."""
    out = []
    first = rows[slots[0]]
    for s in slots:
        m = rows[s]
        rel = lambda key: None if m.get(key) is None or first.get(key) is None else [m[key][0] - first[key][0], m[key][1] - first[key][1]]  # noqa: E731
        out.append(dict(box=m.get("box"), feet=m.get("feet") or [], bottom=m.get("shoe_bottom"), head=rel("face"),
                        torso=rel("torso"), face=m.get("face"), torso_abs=m.get("torso"), source=m.get("source"),
                        face_box=m.get("face_box"), torso_box=m.get("torso_box"), parts=m.get("parts") or {},
                        delay_ms=m.get("delay_ms")))
    return out


# ---------------------------------------------------------------- the checks


def _series(rows, key, axis):
    vals = [r[key][axis] if r.get(key) is not None else None for r in rows]
    return None if any(v is None for v in vals) else [float(v) for v in vals]


def _sides(rows):
    """Bottom and x per screen side when every frame shows two feet; else one series of the lowest point."""
    if all(len(r["feet"]) == 2 for r in rows):
        return [dict(bottom=[r["feet"][k]["bottom"] for r in rows], x=[r["feet"][k]["x"] for r in rows]) for k in (0, 1)], True
    if all(r["feet"] for r in rows):
        return [dict(bottom=[max(f["bottom"] for f in r["feet"]) for r in rows], x=[np.mean([f["x"] for f in r["feet"]]) for r in rows])], False
    return [], False


def _rng(values):
    return float(max(values) - min(values)) if values else 0.0


def _rel(values):
    return [round(v - values[0], 1) for v in values]


def check_group(name, slots, orig, new, rule, frames_text):
    """Findings and per-check states for one action. orig/new: per-frame rows (same length as slots)."""
    t = rule["thresholds"]
    found, states = [], {}
    loop = rule["loop"]

    def add(check, expected, actual, frames, confidence, suggestion, severity="problem"):
        if confidence == "low":  # an estimate the eye has to confirm: listed for review, never called a defect by itself
            severity = "suggest"
            suggestion += "（位置是按图估计的，先看证据图；看清楚后可用 dnfmodel motion --points 标出头和脚再查）"
        found.append(dict(check=check, action=name, frames=frames, expected=expected, actual=actual, confidence=confidence,
                          suggestion=suggestion, severity=severity))

    checks = rule["checks"]
    # 1. feet: each screen-side foot tracked on its own (idle families), the original's own heel lift allowed.
    if "feet_planted" in checks:
        o_sides, o_two = _sides(orig)
        n_sides, n_two = _sides(new)
        if not o_sides or not n_sides:
            states["feet_planted"] = "no_data"
        else:
            flag = False
            together = ""
            if len(n_sides) == 2 and len(o_sides) == 2:
                d0, d1 = np.diff(n_sides[0]["bottom"]), np.diff(n_sides[1]["bottom"])
                if d0.any() and np.array_equal(np.sign(d0), np.sign(d1)) and not np.diff(o_sides[0]["bottom"]).any() \
                        and not np.diff(o_sides[1]["bottom"]).any():
                    together = "（两脚同向一起上下，原版两脚都固定：多半是整格在上下跳，不是抬脚）"
            pairs = list(zip(o_sides, n_sides)) if len(o_sides) == len(n_sides) else [(dict(bottom=[max(s["bottom"][k] for s in o_sides) for k in range(len(slots))], x=o_sides[0]["x"]), n_sides[0])]
            conf = "medium" if (o_two and n_two) else "low"
            for side, (o, n) in enumerate(pairs):
                where = ("画面左侧脚" if side == 0 else "画面右侧脚") if len(pairs) == 2 else "脚底"
                if _rng(n["bottom"]) > _rng(o["bottom"]) + t["foot_drift_px"]:
                    flag = True
                    add("feet_planted", f"{where}原版 y {[int(v) for v in o['bottom']]}", f"新版 y {[int(v) for v in n['bottom']]}{together}",
                        frames_text, conf, "看脚是否在漂：原版这只脚" + ("不动" if _rng(o["bottom"]) == 0 else f"只动 {int(_rng(o['bottom']))}px")
                        + "。轻微同向微动可以复核后保留，明显上下漂就重画脚部或整格，不要只平移脚。",
                        "suggest" if _rng(n["bottom"]) - _rng(o["bottom"]) <= 2 else "problem")
                if _rng(n["x"]) > _rng(o["x"]) + t["foot_slide_px"]:
                    flag = True
                    add("feet_planted", f"{where}原版 x 变化 {int(_rng(o['x']))}px", f"新版 x 变化 {int(_rng(n['x']))}px", frames_text,
                        conf, "脚在滑：站立动作的脚应踩在原地，重画脚的位置。")
            if len(o_sides) == 2 and len(n_sides) == 2:
                gap_o = float(np.median(o_sides[0]["bottom"]) - np.median(o_sides[1]["bottom"]))
                gap_n = float(np.median(n_sides[0]["bottom"]) - np.median(n_sides[1]["bottom"]))
                if abs(gap_n - gap_o) >= t.get("foot_level_px", TRIAL["foot_level_px"]):
                    flag = True
                    add("feet_planted", f"原版两脚底高度差 {gap_o:+.0f}px（画面左减右；站姿透视，两脚本来不等高）",
                        f"新版高度差 {gap_n:+.0f}px" + ("（被拉平了）" if abs(gap_n) <= 1 else ""), frames_text, conf,
                        "两只脚的前后站位（高度差）和原版不一样：照原版让一只脚靠后（更高），不要把两脚拉平；整只脚重画，不要只平移鞋。",
                        "suggest" if abs(gap_n - gap_o) < 5 else "problem")
            states["feet_planted"] = "flag" if flag else "pass"
    # 2. head and torso: amplitude, phase and single-frame jumps against the original's own rhythm.
    for part, label in (("head", "头部"), ("torso", "躯干")):
        check = f"{part}_rhythm"
        if check not in checks:
            continue
        flag, nodata = False, False
        for axis, axis_name in ((0, "x"), (1, "y")):
            o, n = _series(orig, part, axis), _series(new, part, axis)
            if o is None or n is None:
                nodata = True
                continue
            o_r, n_r = _rng(o), _rng(n)
            src = (new[0].get("source") or {}).get(part) if new else None
            conf = "medium" if src in ("agent", "prior") and abs(_rng(n) - _rng(o)) >= 4 else "low"
            if o_r >= 2 and n_r <= int(o_r * t["stiff_ratio"]):
                flag = True
                add(check, f"原版{label} {axis_name} 相对首帧 {_rel(o)}（起伏 {int(o_r)}px）", f"新版 {_rel(n)}（起伏 {int(n_r)}px）",
                    frames_text, conf, f"{label}锁死：原版有节奏地动，新版几乎不动。重画几幅姿势，不要用像素微动代替。")
            elif n_r > o_r * t["wild_ratio"] + t["wild_extra_px"]:
                flag = True
                add(check, f"原版{label} {axis_name} {_rel(o)}（{int(o_r)}px）", f"新版 {_rel(n)}（{int(n_r)}px）", frames_text, conf,
                    f"{label}晃得比原版大很多：看是否漂移或每帧比例不一，整组看再决定重画哪几格。")
            elif o_r >= 2 and n_r >= 2 and np.corrcoef(o, n)[0, 1] < 0:
                flag = True
                add(check, f"原版{label} {axis_name} {_rel(o)}", f"新版 {_rel(n)}", frames_text, conf,
                    f"{label}起伏和原版反相（原版向下时新版向上）：核对格子顺序和每格姿势。", "suggest")
        states[check] = "no_data" if nodata and not flag else "flag" if flag else "pass"
    # 3. single-frame jumps of the head, and the loop seam.
    if "jumps" in checks or "seam" in checks:
        flag, nodata = False, False
        for axis, axis_name in ((0, "x"), (1, "y")):
            o, n = _series(orig, "head", axis), _series(new, "head", axis)
            if o is None or n is None:
                nodata = True
                continue
            pairs = list(range(len(n) - 1)) + ([len(n) - 1] if loop and "seam" in checks and len(n) > 2 else [])
            for k in pairs:
                k2 = (k + 1) % len(n)
                extra = abs(n[k2] - n[k]) - abs(o[k2] - o[k])
                if extra > t["jump_px"]:
                    flag = True
                    seam = k2 == 0
                    add("seam" if seam else "jumps", f"原版这一步{axis_name} 变 {int(abs(o[k2] - o[k]))}px",
                        f"新版变 {int(abs(n[k2] - n[k]))}px", [slots[k] + 1, slots[k2] + 1], "low",
                        ("循环接缝处头部跳了：首尾两格对不上。" if seam else "相邻两帧头部突跳：看这两格，单格比例或位置不对就重画这一格。"))
        states["jumps"] = "no_data" if nodata and not flag else "flag" if flag else "pass"
        if "seam" in checks and loop:
            seam_hit = any(f["check"] == "seam" for f in found)
            states["seam"] = "flag" if seam_hit else "no_data" if nodata else "pass"
    # 4. walking and running: the same support and airborne phases, and two half cycles that match each other.
    if "support" in checks:
        o_b, n_b = [r.get("bottom") for r in orig], [r.get("bottom") for r in new]
        if None in o_b or None in n_b:
            states["support"] = "no_data"
        else:
            o_air = [b < max(o_b) - t["airborne_px"] for b in o_b]
            n_air = [b < max(n_b) - t["airborne_px"] for b in n_b]
            wrong = [slots[k] + 1 for k in range(len(slots)) if o_air[k] != n_air[k]]
            if wrong:
                add("support", "原版腾空帧 " + str([slots[k] + 1 for k in range(len(slots)) if o_air[k]] or "无"),
                    "新版腾空帧 " + str([slots[k] + 1 for k in range(len(slots)) if n_air[k]] or "无"), wrong, "medium",
                    "着地和腾空的帧和原版不同：走路每一步都有一只脚着地，跑步的腾空帧两脚离地。看这几格的脚。")
            states["support"] = "flag" if wrong else "pass"
    if "half_cycles" in checks and len(slots) >= 4 and len(slots) % 2 == 0:
        h = len(slots) // 2
        o, n = _series(orig, "head", 1), _series(new, "head", 1)
        if o is None or n is None:
            states["half_cycles"] = "no_data"
        else:
            o_d = max(abs(o[k] - o[k + h]) for k in range(h))
            n_d = max(abs(n[k] - n[k + h]) for k in range(h))
            bad = o_d <= 1 and n_d > o_d + 2
            if bad:
                add("half_cycles", f"原版两步头部高度一致（差 {int(o_d)}px）", f"新版第二步和第一步差 {int(n_d)}px",
                    [slots[0] + 1, slots[-1] + 1], "low", "两个半周期不对称：第二步的姿势或比例和第一步不一样，对照第一步重画。", "suggest")
            states["half_cycles"] = "flag" if bad else "pass"
    # 5. jumps: take-off, rise, fall and landing, never a fixed foot line in the air.
    if "jump_phases" in checks:
        o_b, n_b = [r.get("bottom") for r in orig], [r.get("bottom") for r in new]
        if None in o_b or None in n_b:
            states["jump_phases"] = "no_data"
        else:
            ground = max(o_b)
            wrong = []
            for k in range(len(slots)):
                on_ground = o_b[k] >= ground - 1
                limit = 3 if on_ground else 8
                if abs(n_b[k] - o_b[k]) > limit:
                    wrong.append((slots[k] + 1, int(o_b[k]), int(n_b[k]), on_ground))
            if wrong:
                add("jump_phases", "原版脚底 " + "、".join(f"#{f} {o}" for f, o, _, _ in wrong),
                    "新版 " + "、".join(f"#{f} {n}" for f, _, n, _ in wrong), [w[0] for w in wrong], "medium",
                    "起跳和落地帧要踩在地面线上，空中帧的高度跟原版走：看这几格整体高度或腿的姿势，不要把空中脚锁在地面。")
            states["jump_phases"] = "flag" if wrong else "pass"
    # 6. absolute position: a whole group moved off the original is not hidden by comparing only relative motion.
    if "absolute" in checks:
        o_c = [((r["box"][0] + r["box"][2]) / 2) for r in orig if r.get("box")]
        n_c = [((r["box"][0] + r["box"][2]) / 2) for r in new if r.get("box")]
        if len(o_c) != len(slots) or len(n_c) != len(slots):
            states["absolute"] = "no_data"
        else:
            dx = float(np.median(n_c) - np.median(o_c))
            bad = abs(dx) > t["group_offset_px"]
            if bad:
                add("absolute", f"原版整组中心 x {round(float(np.median(o_c)))}", f"新版 {round(float(np.median(n_c)))}（偏 {round(dx)}px）",
                    frames_text, "medium", "整组人物整体偏离原版位置：核对导入对齐方式；不要用整组平移掩盖单帧问题。", "suggest")
            states["absolute"] = "flag" if bad else "pass"
    return found, states


# ---------------------------------------------------------------- round 4: images, walk and run, consistency
#
# The checks above compare positions. These add what a position cannot show: a part of the picture that pops for one
# frame, a body that breaks apart or is cut by the cell, a held pose that jitters, cells in the wrong order, colours and
# height that change inside a group or between batches, and the walk and run relations (arms against legs, support foot,
# lean). Every limit is measured against the original's own motion in the same group (stable is not frozen, consistent is
# not identical); the numbers below are trial suggestions (试验建议) from the 赤燕 female fighter acceptance and synthetic
# cases, overridable by name in motion_rules.json "thresholds". They are never gates: a finding is a lead with a picture.

TRIAL = dict(
    foot_level_px=3,       # 试验建议: the height gap between the two feet differing this much from the original's = levelled feet
    heel_min_px=0.75,      # 试验建议: an original sole line moving this much (mean px) is a foot allowed to move (heel lift)
    heel_still_px=0.25,    # 试验建议: a new sole line moving less than this is locked
    region_extra=0.15,     # 试验建议: one step's silhouette change outside head and torso beyond the original's own (share of union)
    region_ratio=1.6,      # 试验建议: ... and this many times the original's own change
    hold_same=0.02,        # 试验建议: original neighbours whose outlines differ in less than this share are one held pose (inferred)
    hold_jitter=0.06,      # 试验建议: a held pose of the new drawing may differ this much in outline between its frames
    flash_px=6,            # 试验建议: centroid jump beyond the original's own step, at least this many px ...
    flash_frac=0.06,       # 试验建议: ... and this share of the figure height
    cut_run_px=10,         # 试验建议: an opaque straight run this long on the box edge reads as cut by the cell
    piece_frac=0.004,      # 试验建议: a separate piece counts from this share of the figure area (at least 12 px)
    area_drop=0.22,        # 试验建议: a frame's area against the original, this far under the group's usual ratio = part missing
    height_tol=0.08,       # 试验建议: a frame's height against the original, this far off the group's usual ratio
    area_grow=0.18,        # 试验建议: a frame's area against the original, this far over the group's usual ratio = drawn bigger
    palette_extra=0.06,    # 试验建议: one frame's colour distance to its group beyond the original frame's own
    palette_abs=0.10,      # 试验建议: ... and at least this (half L1 of 512-bin histograms)
    palette_rel=1.8,       # 试验建议: ... and this many times the group's median distance
    color_min_share=0.03,  # 试验建议: a main colour covers at least this share of the figure
    color_shift=42,        # 试验建议: RGB distance of one main colour's mean that reads as another colour
    color_drop=0.2,        # 试验建议: a main colour falling under this share of its usual share
    face_abs=0.10,         # 试验建议: face crop difference to the group's median face (0..1)
    face_rel=2.5,          # 试验建议: ... and this many times the group's median difference
    batch_extra=0.5,       # 试验建议: a batch's colour shift beyond the within-batch spread (factor)
    order_margin=0.08,     # 试验建议: a frame overlapping another original frame this much better than its own (IoU)
    lean_px=3,             # 试验建议: lean (head minus torso offset) varying this much more than the original's
    arm_px=6,              # 试验建议: an arm or leg extent moving at least this much in the original is a swing
    swing_corr=0.0,        # 试验建议: swing series correlating under this with the original's are out of phase
    spread_corr=0.3,       # 试验建议: feet spread correlating under this with the original's do not alternate like it
    support_px=8,          # 试验建议: torso over the support foot this much further than the original's
    chain_ratio=0.25,      # 试验建议: upper arm or forearm length varying this much inside a group
)

FAMILY_EXTRA = {
    "idle": ["heel_lift", "region_jump", "hold", "integrity", "palette", "colors", "face", "height"],
    "battle_idle": ["heel_lift", "region_jump", "hold", "integrity", "palette", "colors", "face", "height"],
    "walk": ["arm_swing", "far_arm", "same_side", "feet_alternate", "support_side", "torso_lean", "arm_chain",
             "region_jump", "integrity", "palette", "colors", "face", "height"],
    "run": ["arm_swing", "far_arm", "same_side", "feet_alternate", "support_side", "torso_lean", "arm_chain",
            "region_jump", "integrity", "palette", "colors", "face", "height"],
    "jump": ["jump_order", "order", "region_jump", "flash", "hold", "integrity", "palette", "colors", "face", "height"],
}
FAMILY_EXTRA_DEFAULT = ["order", "region_jump", "flash", "hold", "integrity", "palette", "colors", "face", "height"]
CORE_FAMILIES = ("idle", "battle_idle", "walk", "run", "jump")
# Checks that need hand or joint points (class data or the agent's --points). Without them the agent judges the hands board:
# the group lists them under agent_needed ("还要看图") and they never count as passed, but they do not hold the group's
# other checks back as "no data".
NEEDS_POINTS = ("same_side", "arm_chain")

LABELS = dict(feet_planted="双脚站稳", heel_lift="原版抬跟", head_rhythm="头部节奏", torso_rhythm="躯干节奏", jumps="头部突跳",
              seam="循环接缝", support="着地与腾空", half_cycles="前后两步", jump_phases="跳跃高度", absolute="整组位置",
              region_jump="局部突变", hold="定格抖动", flash="快速闪跳", integrity="身体完整", order="格子顺序",
              jump_order="跳跃阶段顺序", palette="颜色稳定", colors="主色突变", face="脸部一致", height="身高突变",
              arm_swing="摆臂节奏", far_arm="远侧手臂", same_side="顺拐", feet_alternate="双脚交替", support_side="支撑脚与重心",
              torso_lean="躯干倾角", arm_chain="肩肘腕连贯", batch_drift="批次风格", identity="与小样一致")


def checks_of(rule):
    """The rule's checks and the round-4 ones of its family, in order, without repeats."""
    return list(dict.fromkeys(list(rule["checks"]) + FAMILY_EXTRA.get(rule["family"], FAMILY_EXTRA_DEFAULT)))


def _th(rule, key):
    return float((rule.get("thresholds") or {}).get(key, TRIAL[key]))


def _corr(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3 or a.std() == 0 or b.std() == 0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


# -- per-frame picture measurements


def masks_of(images):
    return [np.asarray(im)[..., 3] >= 128 for im in images]


def _pieces(mask, frac):
    from scipy import ndimage
    labels, count = ndimage.label(mask, structure=np.ones((3, 3)))
    if not count:
        return []
    sizes = ndimage.sum(mask, labels, range(1, count + 1))
    least = max(12.0, frac * float(mask.sum()))
    return sorted((int(s) for s in sizes if s >= least), reverse=True)


def _edge_runs(mask, b):
    """Longest opaque run along each edge of the box (top, left, right): {edge: (length, start)}. A straight cut by the cell
    shows as a long run."""
    def run(line):
        best, start, cur = (0, 0), 0, 0
        for i, v in enumerate(line):
            if v:
                if cur == 0:
                    start = i
                cur += 1
                if cur > best[0]:
                    best = (cur, start)
            else:
                cur = 0
        return best
    x0, y0, x1, y1 = b
    return dict(top=run(mask[y0, x0:x1]), left=run(mask[y0:y1, x0]), right=run(mask[y0:y1, x1 - 1]))


def _cut_edges(new_mask, orig_mask, least):
    """Edges of the new figure that look cut by the cell: a straight opaque run of at least `least` px on the box edge with
    the original's figure reaching past that edge along the run (what the cut took away). A boot heel or a flat hair bow
    the original does not reach past is not a cut."""
    b = motion_box(new_mask)
    if b is None:
        return []
    x0, y0, x1, y1 = b
    out = []
    for edge, (length, start) in _edge_runs(new_mask, b).items():
        if length < least:
            continue
        # at least 3 px past the edge: a 1-2 px offset between the two pictures is no cut
        if edge == "top":
            beyond = orig_mask[max(0, y0 - 14):max(0, y0 - 2), x0 + start:x0 + start + length].sum()
        elif edge == "left":
            beyond = orig_mask[y0 + start:y0 + start + length, max(0, x0 - 14):max(0, x0 - 2)].sum()
        else:
            beyond = orig_mask[y0 + start:y0 + start + length, x1 + 2:x1 + 14].sum()
        if beyond >= least:
            out.append(edge)
    return out


def sole_lines(alpha_mask, feet):
    """Per foot piece: {column: lowest opaque row} inside the piece's columns and rows. The sole line shows a heel or toe
    rising even when the lowest pixel stays put."""
    out = []
    for f in feet or []:
        left, right = int(f.get("left", f["x"])), int(f.get("right", f["x"]))
        top, bottom = int(f.get("top", f["bottom"])), int(f["bottom"])
        line = {}
        reach = max(4, int(0.35 * (bottom - top)))  # the ankle above a narrow sole is not the sole
        for x in range(left, right + 1):
            col = np.nonzero(alpha_mask[top:bottom + 1, x])[0] if 0 <= x < alpha_mask.shape[1] else []
            if len(col) and top + int(col.max()) >= bottom - reach:
                line[x] = top + int(col.max())
        out.append(line)
    return out


def _sole_motion(lines):
    """How much one screen-side foot's sole line moves over the group: max over frames of the mean |row - first row|."""
    if not lines or any(not ln for ln in lines):
        return None
    first, worst = lines[0], 0.0
    for ln in lines[1:]:
        shared = [x for x in ln if x in first]
        if len(shared) < 3:
            return None
        worst = max(worst, float(np.mean([abs(ln[x] - first[x]) for x in shared])))
    return worst


def _pixel_change(a, b):
    """Share of the union of two RGBA frames whose pixels differ (alpha or colour by more than 24)."""
    ma, mb = a[..., 3] >= 128, b[..., 3] >= 128
    union = ma | mb
    if not union.any():
        return 0.0
    diff = (ma != mb) | (np.abs(a[..., :3].astype(int) - b[..., :3].astype(int)).max(2) > 24)
    return float((diff & union).sum() / union.sum())


def _xor_aligned(ma, mb, keep=None, shift=2):
    """_xor_share after the best whole-picture shift of up to `shift` px: a shape change, not a 1 px bob (the bob is the
    feet, head and absolute checks' business)."""
    both = ma | mb
    ys, xs = np.nonzero(both)
    if not len(xs):
        return 0.0
    y0, y1 = max(0, ys.min() - shift), min(ma.shape[0], ys.max() + shift + 1)
    x0, x1 = max(0, xs.min() - shift), min(ma.shape[1], xs.max() + shift + 1)
    a, b = ma[y0:y1, x0:x1], mb[y0:y1, x0:x1]
    k = keep[y0:y1, x0:x1] if keep is not None else None
    best = None
    for dy in range(-shift, shift + 1):
        for dx in range(-shift, shift + 1):
            v = _xor_share(a, np.roll(np.roll(b, dy, 0), dx, 1), k)
            best = v if best is None else min(best, v)
    return best


def _xor_share(ma, mb, keep=None):
    union = ma | mb
    if keep is not None:
        union = union & keep
    if not union.any():
        return 0.0
    return float(((ma ^ mb) & union).sum() / union.sum())


def _outside(shape, rows, pad=3):
    """Mask of everything but the original's face and upper coat boxes of these frames (layers mode only)."""
    keep = np.ones(shape, bool)
    for r in rows:
        for key in ("face_box", "torso_box"):
            b = r.get(key)
            if b:
                keep[max(0, b[1] - pad):b[3] + pad, max(0, b[0] - pad):b[2] + pad] = False
    return keep if any(r.get("face_box") for r in rows) else None


def _centroid(mask):
    ys, xs = np.nonzero(mask)
    return (float(xs.mean()), float(ys.mean())) if len(xs) else None


def _height(mask):
    ys = np.nonzero(mask.any(1))[0]
    return float(ys[-1] - ys[0] + 1) if len(ys) else None


# -- colours


def _figure_pixels(img, step=1):
    a = img[..., 3] >= 128
    ys, xs = np.nonzero(a)
    if step > 1:
        ys, xs = ys[::step], xs[::step]
    return img[ys, xs, :3].astype(np.float32), ys


def palette_centres(images, k=8):
    """Main colours of a set of frames: k-means in RGB from the most common coarse colours (deterministic)."""
    px = np.concatenate([_figure_pixels(np.asarray(im), 2)[0] for im in images]) if images else np.zeros((0, 3), np.float32)
    if not len(px):
        return np.zeros((0, 3), np.float32)
    q = (px // 32).astype(int)
    idx = q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2]
    counts = np.bincount(idx, minlength=512)
    centres = []
    for b in np.argsort(-counts):
        if counts[b] < max(8, 0.005 * len(px)):
            break
        c = px[idx == b].mean(0)
        if all(np.linalg.norm(c - x) > 40 for x in centres):
            centres.append(c)
        if len(centres) == k:
            break
    centres = np.array(centres, np.float32)
    for _ in range(8):
        lab = np.argmin(((px[:, None, :] - centres[None]) ** 2).sum(2), 1)
        for j in range(len(centres)):
            if (lab == j).any():
                centres[j] = px[lab == j].mean(0)
    return centres


def colour_stats(img, centres):
    """Per main colour: share of the figure, mean RGB, mean height in the figure (0 top .. 1 bottom)."""
    px, ys = _figure_pixels(np.asarray(img))
    k = len(centres)
    if not len(px) or not k:
        return dict(share=np.zeros(k), mean=np.zeros((k, 3)), y=np.full(k, np.nan))
    lab = np.argmin(((px[:, None, :] - centres[None]) ** 2).sum(2), 1)
    top, bottom = ys.min(), max(ys.max(), ys.min() + 1)
    share, mean, yy = np.zeros(k), np.zeros((k, 3)), np.full(k, np.nan)
    for j in range(k):
        sel = lab == j
        share[j] = sel.mean()
        if sel.any():
            mean[j] = px[sel].mean(0)
            yy[j] = float((ys[sel].mean() - top) / (bottom - top))
    return dict(share=share, mean=mean, y=yy)


def _hist(img, bits=3):
    px, _ = _figure_pixels(np.asarray(img))
    if not len(px):
        return np.zeros(1 << (3 * bits))
    q = px.astype(int) >> (8 - bits)
    idx = (q[:, 0] << (2 * bits)) | (q[:, 1] << bits) | q[:, 2]
    h = np.bincount(idx, minlength=1 << (3 * bits)).astype(float)
    return h / h.sum()


def _hex(c):
    return "#%02x%02x%02x" % tuple(int(round(v)) for v in c)


def _where(y):
    if y != y:  # nan
        return "人物"
    return "人物上部（多为头发、头部）" if y < 0.3 else "人物中部（多为上衣、手臂）" if y < 0.65 else "人物下部（多为腿、鞋）"


def _face_crop(img, centre, r):
    x, y = int(round(centre[0])), int(round(centre[1]))
    a = np.asarray(img).astype(np.float32)
    h, w = a.shape[:2]
    out = np.zeros((2 * r + 1, 2 * r + 1, 4), np.float32)
    x0, y0, x1, y1 = x - r, y - r, x + r + 1, y + r + 1
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = a[sy0:sy1, sx0:sx1]
    return out


def _crop_distance(a, b, shift=2):
    best = None
    for dy in range(-shift, shift + 1):
        for dx in range(-shift, shift + 1):
            bb = np.roll(np.roll(b, dy, 0), dx, 1)
            w = np.maximum(a[..., 3], bb[..., 3]) / 255.0
            if w.sum() < 1:
                continue
            d = float((np.abs(a[..., :3] - bb[..., :3]).mean(2) * w).sum() / w.sum() / 255.0
                      + np.abs(a[..., 3] - bb[..., 3]).mean() / 255.0 * 0.5)
            best = d if best is None else min(best, d)
    return best


# -- point data (class parts of the original, agent points of a drawing)


def part_points(row, *names):
    """Points of a body part from a measurement row: row[name] or row["parts"][name], as [x, y], [[x, y], ...], {x, y}, or a
    dict holding them under value / points / xy (plus source, confidence, visible), the way kit/motion_tracks.py parts
    (version 2+) and the agent's --points give them. Hidden, unknown or missing -> None (no data, never an empty pass).
    Aliases: shoulders = neck_shoulder, hips = hip."""
    alias = dict(shoulders=("shoulders", "neck_shoulder"), hips=("hips", "hip"))
    keys = [k for name in names for k in alias.get(name, (name,))]

    def pts_of(v):
        if isinstance(v, dict) and "x" in v and "y" in v:
            return [[float(v["x"]), float(v["y"])]]
        if isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(t, (int, float)) and not isinstance(t, bool) for t in v):
            return [[float(v[0]), float(v[1])]]
        out = []
        for p in v if isinstance(v, (list, tuple)) else []:
            out += pts_of(p) or []
        return out

    for name in keys:
        for holder in (row, row.get("parts") or {}):
            v = holder.get(name) if isinstance(holder, dict) else None
            if v is None:
                continue
            if isinstance(v, dict) and not ("x" in v and "y" in v):
                if v.get("source") == "unknown" or v.get("confidence") == "none" or v.get("visible") is False:
                    return None
                v = next((v[k] for k in ("points", "value", "xy") if v.get(k) is not None), None)
                if v is None:
                    continue
            pts = pts_of(v)
            return pts or None
    return None


def _band_extent(mask, y0, y1, axis_x):
    """Front (right of the axis) and back (left) extent of the figure inside rows y0..y1. DNF sprites face right."""
    y0, y1 = max(0, int(y0)), min(mask.shape[0], int(y1))
    cols = np.nonzero(mask[y0:y1].any(0))[0] if y1 > y0 else []
    if not len(cols):
        return None, None
    return float(cols.max() - axis_x), float(axis_x - cols.min())


def image_checks(name, slots, rule, orig, new, orig_images, new_images):
    """Picture checks of one drawn group: region jumps, held-pose jitter, flashes, integrity, cell order, jump order,
    colours, faces and height, and the walk/run relations. orig/new: measurement rows; images: RGBA PIL images in world
    coordinates. Returns (findings, states) in the format of check_group."""
    checks = checks_of(rule)
    found, states = [], {}
    loop = rule["loop"]
    n = len(slots)
    frames = lambda ks: [slots[k] + 1 for k in ks]  # noqa: E731

    def add(check, expected, actual, ks, confidence, suggestion, severity="problem"):
        if confidence == "low":
            severity = "suggest"
        found.append(dict(check=check, action=name, frames=frames(ks) if ks else [slots[0] + 1, slots[-1] + 1],
                          expected=expected, actual=actual, confidence=confidence, suggestion=suggestion, severity=severity))

    if orig_images is None or new_images is None or len(orig_images) != n or len(new_images) != n:
        for c in checks:
            if c not in states and c not in rule["checks"]:
                states[c] = "no_data"
        return found, states
    O = [np.asarray(im.convert("RGBA")) for im in orig_images]
    N = [np.asarray(im.convert("RGBA")) for im in new_images]
    om, nm = [o[..., 3] >= 128 for o in O], [x[..., 3] >= 128 for x in N]
    steps = list(range(n - 1)) + ([n - 1] if loop and n > 2 else [])

    # held poses of the original: neighbours with the same outline (inferred from pixels when no timing is known)
    held = [_xor_aligned(om[k], om[k + 1]) < _th(rule, "hold_same") for k in range(n - 1)] + [False]

    if "heel_lift" in checks:
        ok = all(len(r.get("feet") or []) == 2 for r in new) and all(len(r.get("feet") or []) == 2 for r in orig)
        if not ok:
            states["heel_lift"] = "no_data"
        else:
            from_img = [om[k] for k in range(n)]
            flag = False
            for side in (0, 1):
                o_lines = [sole_lines(from_img[k], [orig[k]["feet"][side]])[0] for k in range(n)]
                n_lines = [sole_lines(nm[k], [new[k]["feet"][side]])[0] for k in range(n)]
                a_o, a_n = _sole_motion(o_lines), _sole_motion(n_lines)
                if a_o is None or a_n is None:
                    continue
                if a_o >= _th(rule, "heel_min_px") and a_n < _th(rule, "heel_still_px"):
                    flag = True
                    add("heel_lift", f"原版{'画面左侧' if side == 0 else '画面右侧'}脚的鞋底线有起伏（平均 {a_o:.1f}px：抬跟或踮脚）",
                        f"新版这只脚完全不动（{a_n:.1f}px）", None, "medium",
                        "原版允许这只脚抬跟，新版把它锁死了，看起来会僵：照原版重画这只脚的抬跟，不要只复制同一条腿。", "suggest")
            states["heel_lift"] = "flag" if flag else "pass"

    if "region_jump" in checks:
        flag = False
        for k in steps:
            k2 = (k + 1) % n
            if held[k] and "hold" in checks:
                continue  # a held pose is the hold check's
            keep = _outside(om[k].shape, [orig[k], orig[k2]])
            c_o, c_n = _xor_aligned(om[k], om[k2], keep), _xor_aligned(nm[k], nm[k2], keep)
            if c_n - c_o > _th(rule, "region_extra") and c_n > c_o * _th(rule, "region_ratio"):
                flag = True
                seam = k2 == 0
                add("region_jump", f"原版这一步{'头和躯干以外' if keep is not None else '整体轮廓'}变化 {c_o:.0%}",
                    f"新版变化 {c_n:.0%}" + ("（循环首尾）" if seam else ""), [k, k2], "medium",
                    ("循环首尾接不上：" if seam else "") + "这一步里头发、飘带、四肢或衣摆突然变了一大块，原版没有：看相邻画面，"
                    "单格画得不一样就照前后格重画这一格。")
        states["region_jump"] = "flag" if flag else "pass"

    if "hold" in checks:
        runs, cur = [], []
        for k in range(n - 1):
            if held[k]:
                cur = cur or [k]
                cur.append(k + 1)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        bad = False
        for run in runs:
            ch = [_xor_aligned(nm[k], nm[k + 1]) for k in run[:-1]]
            if max(ch) > _th(rule, "hold_jitter"):
                bad = True
                add("hold", f"原版第 {slots[run[0]] + 1}–{slots[run[-1]] + 1} 帧轮廓相同（停留姿势，按像素推断）",
                    "新版相邻格轮廓变化 " + "、".join(f"{c:.0%}" for c in ch), run, "medium",
                    "原版在这里定格，新版每格都不一样，播放时会抖：可以用同一幅新画稿填这几格（原版也是这么做的），或者把差异改小。")
        states["hold"] = "flag" if bad else "pass"

    if "flash" in checks:
        flag = False
        for k in range(n - 1):
            co, co2, cn, cn2 = _centroid(om[k]), _centroid(om[k + 1]), _centroid(nm[k]), _centroid(nm[k + 1])
            h = _height(om[k]) or 1
            if None in (co, co2, cn, cn2):
                continue
            d_o, d_n = np.hypot(co2[0] - co[0], co2[1] - co[1]), np.hypot(cn2[0] - cn[0], cn2[1] - cn[1])
            if d_n - d_o > max(_th(rule, "flash_px"), _th(rule, "flash_frac") * h):
                flag = True
                add("flash", f"原版这一步人物重心移动 {d_o:.0f}px", f"新版移动 {d_n:.0f}px", [k, k + 1], "medium",
                    "快速过渡也不能闪跳：看这两格，人物整体位置或大小跳了就照原版位置重画（不要整格平移掩盖）。")
        states["flash"] = "flag" if flag else "pass"

    if "integrity" in checks:
        flag = False
        ratios = [float(nm[k].sum()) / max(1.0, float(om[k].sum())) for k in range(n)]
        med = float(np.median(ratios))
        for k in range(n):
            p_o, p_n = _pieces(om[k], _th(rule, "piece_frac")), _pieces(nm[k], _th(rule, "piece_frac"))
            if len(p_n) > len(p_o):
                flag = True
                add("integrity", f"原版第 {slots[k] + 1} 帧人物是 {len(p_o)} 块", f"新版断成 {len(p_n)} 块（另有 {sum(p_n[1:])} 像素没连上）",
                    [k], "medium", "身体断开或有漏件、碎块：看这一格的手臂、腿和发梢是否断了，补上连接或删掉碎块。")
            if ratios[k] < med * (1 - _th(rule, "area_drop")):
                flag = True
                add("integrity", f"这组新版面积通常是原版的 {med:.2f} 倍", f"第 {slots[k] + 1} 帧只有 {ratios[k]:.2f} 倍",
                    [k], "medium", "这一格比同组其他格小一大块：可能漏画了手、腿或头发，或被裁掉，看证据图。")
            b_n = motion_box(nm[k])
            if b_n is None:
                continue
            touch = [side for side, hit in (("左", b_n[0] == 0), ("上", b_n[1] == 0), ("右", b_n[2] >= nm[k].shape[1]),
                                            ("下", b_n[3] >= nm[k].shape[0])) if hit]
            cut = _cut_edges(nm[k], om[k], int(_th(rule, "cut_run_px")))
            if touch or cut:
                flag = True
                add("integrity", "原版轮廓边缘是自然收尾的", "新版" + ("贴到画布边：" + "、".join(touch) if touch else "")
                    + ("轮廓" + "、".join({"top": "上", "left": "左", "right": "右"}[c] for c in cut) + "边是一条直线（像被格子裁掉）" if cut else ""),
                    [k], "medium", "人物被裁切：重新导入时放大格子或换一张没有裁切的画稿，不要拼接。")
        states["integrity"] = "flag" if flag else "pass"

    if "order" in checks and n >= 2:
        iou = lambda a, b: float((a & b).sum() / max(1, (a | b).sum()))  # noqa: E731
        flag = False
        for k in range(n):
            own = iou(nm[k], om[k])
            for j in range(n):
                if j == k or iou(om[j], om[k]) > 0.8:
                    continue
                other = iou(nm[k], om[j])
                if other > own + _th(rule, "order_margin"):
                    flag = True
                    add("order", f"第 {slots[k] + 1} 帧应该是原版第 {slots[k] + 1} 帧的姿势（重合 {own:.2f}）",
                        f"它和原版第 {slots[j] + 1} 帧更重合（{other:.2f}）", [k, j], "medium",
                        "格子顺序或切图可能错了：对照原版这两帧的姿势；是切错就按格重新导入（--order），不是就记为看过没问题。")
                    break
        states["order"] = "flag" if flag else "pass"

    if "jump_order" in checks:
        o_b, n_b = [r.get("bottom") for r in orig], [r.get("bottom") for r in new]
        if None in o_b or None in n_b or n < 3:
            states["jump_order"] = "no_data"
        else:
            wrong = []
            for k in range(n - 1):
                d_o, d_n = o_b[k + 1] - o_b[k], n_b[k + 1] - n_b[k]
                if abs(d_o) >= 3 and abs(d_n) >= 2 and np.sign(d_o) != np.sign(d_n):
                    wrong.append(k)
            apex_o, apex_n = int(np.argmin(o_b)), int(np.argmin(n_b))
            moved = abs(apex_o - apex_n) >= 2 and max(o_b) - min(o_b) >= 6
            if wrong or moved:
                ks = sorted({k for w in wrong for k in (w, w + 1)} | ({apex_o, apex_n} if moved else set()))
                add("jump_order", f"原版最高点在第 {slots[apex_o] + 1} 帧，" + ("、".join(f"#{slots[k] + 1}→#{slots[k + 1] + 1}"
                                                                         f"{'上升' if o_b[k + 1] < o_b[k] else '下落'}" for k in wrong) or "各步方向一致"),
                    f"新版最高点在第 {slots[apex_n] + 1} 帧，" + ("、".join(f"#{slots[k] + 1}→#{slots[k + 1] + 1}"
                                                                 f"{'上升' if n_b[k + 1] < n_b[k] else '下落'}" for k in wrong) or "方向一致"),
                    ks, "medium", "起跳、上升、最高点、下落、着地的顺序和原版不一样：先核对切图顺序，再看这几格的高度。")
            states["jump_order"] = "flag" if (wrong or moved) else "pass"

    if "palette" in checks:
        h_n, h_o = [_hist(x) for x in N], [_hist(o) for o in O]
        med_n, med_o = np.median(h_n, 0), np.median(h_o, 0)
        d_n = [float(np.abs(h - med_n).sum() / 2) for h in h_n]
        d_o = [float(np.abs(h - med_o).sum() / 2) for h in h_o]
        usual = float(np.median(d_n))
        bad = [k for k in range(n) if d_n[k] > d_o[k] + _th(rule, "palette_extra") and d_n[k] > _th(rule, "palette_abs")
               and d_n[k] > usual * _th(rule, "palette_rel")]
        for k in bad:
            add("palette", f"同组其他格颜色差约 {usual:.2f}（原版这一格 {d_o[k]:.2f}）", f"第 {slots[k] + 1} 帧颜色差 {d_n[k]:.2f}",
                [k], "medium", "这一格配色和同组明显不同（常见于另一批次重画的格）：看脸部拼图和证据图，颜色或画风变了就照同组重画。")
        states["palette"] = "flag" if bad else "pass"

    if "colors" in checks and n >= 2:
        centres = palette_centres(new_images, 6)
        stats = [colour_stats(x, centres) for x in N]
        share = np.array([s["share"] for s in stats])
        means = np.array([s["mean"] for s in stats])
        flag = False
        for j in range(len(centres)):
            med_share = float(np.median(share[:, j]))
            if med_share < _th(rule, "color_min_share"):
                continue
            med_mean = np.median(means[share[:, j] > 0, j], 0) if (share[:, j] > 0).any() else centres[j]
            for k in range(n):
                shift = float(np.linalg.norm(means[k, j] - med_mean)) if share[k, j] > 0 else 0.0
                gone = share[k, j] < med_share * _th(rule, "color_drop")
                if shift > _th(rule, "color_shift") or gone:
                    flag = True
                    where = _where(float(np.nanmean([s["y"][j] for s in stats])))
                    add("colors", f"{where}的主色 {_hex(med_mean)} 平常占 {med_share:.0%}",
                        f"第 {slots[k] + 1} 帧" + (f"这块颜色几乎没了（{share[k, j]:.0%}）" if gone else f"变成 {_hex(means[k, j])}"),
                        [k], "low", "一格里肤色、发色、衣服主色或配饰突然变了或消失：看这一格，是姿势挡住了就记为没问题，颜色画错就重画。")
        states["colors"] = "flag" if flag else "pass"

    if "face" in checks:
        # frames whose original face layer is hidden (back turned, covered) are occluded: never compared, never passed
        layers = any(r.get("face_box") for r in orig)
        boxes = [r.get("face_box") for r in orig]
        widths = [b[2] - b[0] for b in boxes if b]
        r = max(10, int(max(widths) * 0.9)) if widths else 12
        crops, valid = [], []
        for k in range(n):
            at = new[k].get("head_at")
            if at is None or (layers and not boxes[k]):
                continue
            c = _face_crop(N[k], at, r)
            if (c[..., 3] >= 128).mean() < 0.25:
                continue
            crops.append(c)
            valid.append(k)
        if len(valid) < 2:
            states["face"] = "no_data"
        else:
            med = np.median(np.stack(crops), 0)
            d = [_crop_distance(c, med) for c in crops]
            if any(v is None for v in d):
                states["face"] = "no_data"
            else:
                usual = float(np.median(d))
                bad = [i for i in range(len(valid)) if d[i] > _th(rule, "face_abs") and d[i] > usual * _th(rule, "face_rel")]
                for i in bad:
                    k = valid[i]
                    add("face", f"同组脸部和中间值差约 {usual:.2f}", f"第 {slots[k] + 1} 帧差 {d[i]:.2f}", [k], "low",
                        "这一格的脸（五官、发型、比例）和同组不一样：看脸部拼图，画成另一个人就重画这一格的头部。")
                states["face"] = "flag" if bad else "pass"

    if "height" in checks:
        ratios = []
        for k in range(n):
            h_o, h_n = _height(om[k]), _height(nm[k])
            ratios.append(None if not h_o or not h_n else h_n / h_o)
        if None in ratios:
            states["height"] = "no_data"
        else:
            med = float(np.median(ratios))
            areas = [float(nm[k].sum()) / max(1.0, float(om[k].sum())) for k in range(n)]
            med_a = float(np.median(areas))
            bad = [k for k in range(n) if abs(ratios[k] / med - 1) > _th(rule, "height_tol")
                   or areas[k] / med_a - 1 > _th(rule, "area_grow")]
            for k in bad:
                d_h, d_a = ratios[k] / med - 1, areas[k] / med_a - 1
                # height and area agreeing (both up or both down) is a scale change; disagreeing is mostly hair, a skirt
                # or a pose reaching further than the original's (the picture decides)
                agree = d_a > _th(rule, "area_grow") or (d_h * d_a > 0 and abs(d_a) > 0.05)
                add("height", f"这组新版身高通常是原版的 {med:.2f} 倍、面积 {med_a:.2f} 倍",
                    f"第 {slots[k] + 1} 帧身高 {ratios[k]:.2f} 倍、面积 {areas[k]:.2f} 倍" + ("" if agree else
                                                                                  "（身高和面积变化不一致，多半是头发、衣摆或姿势伸展不同）"),
                    [k], "medium" if agree else "low",
                    "人物在这一格突然变高/变矮或整体变大（比例不一致）：照同组比例重画或重新导入这一格（不要只拉伸）。")
            states["height"] = "flag" if bad else "pass"

    # walk and run: arms against legs, the support foot, lean
    if rule["family"] in ("walk", "run"):
        _walk_checks(name, slots, rule, orig, new, om, nm, checks, states, add)
    return found, states


def motion_box(mask):
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def _torso_band(o_row, n_row, mask_o):
    """Rows of the arm band (upper coat to as far below it again) and the body axis x, original and new."""
    tb = o_row.get("torso_box")
    if tb:
        y0, y1, axis_o = tb[1], tb[3] + (tb[3] - tb[1]), (tb[0] + tb[2]) / 2
    elif o_row.get("torso_at"):
        y0, y1, axis_o = o_row["torso_at"][1] - 11, o_row["torso_at"][1] + 22, o_row["torso_at"][0]
    else:
        return None
    axis_n = (n_row.get("torso_at") or [None])[0]
    if axis_n is None:
        axis_n = axis_o
    return y0, y1, axis_o, axis_n


def _walk_checks(name, slots, rule, orig, new, om, nm, checks, states, add):
    n = len(slots)
    bands = [_torso_band(orig[k], new[k], om[k]) for k in range(n)]
    have_band = all(b is not None for b in bands)
    # arms: front and back extent of the arm band (silhouette; cannot tell which arm is which)
    if "arm_swing" in checks or "far_arm" in checks:
        if not have_band:
            states["arm_swing"] = states["far_arm"] = "no_data"
        else:
            ext_o = [_band_extent(om[k], bands[k][0], bands[k][1], bands[k][2]) for k in range(n)]
            ext_n = [_band_extent(nm[k], bands[k][0], bands[k][1], bands[k][3]) for k in range(n)]
            if any(e[0] is None for e in ext_o + ext_n):
                states["arm_swing"] = states["far_arm"] = "no_data"
            else:
                flag_s = False
                for side, label in ((0, "身前"), (1, "身后")):
                    so, sn = [e[side] for e in ext_o], [e[side] for e in ext_n]
                    if _rng(so) < _th(rule, "arm_px"):
                        continue
                    c = _corr(so, sn)
                    if _rng(sn) <= _rng(so) * rule["thresholds"].get("stiff_ratio", 0.34):
                        flag_s = True
                        add("arm_swing", f"原版手臂{label}伸出量 {[int(v) for v in so]}（摆幅 {int(_rng(so))}px）",
                            f"新版 {[int(v) for v in sn]}（摆幅 {int(_rng(sn))}px）", None, "low",
                            f"手臂{label}几乎不摆（锁死）：看手部和轨迹拼图，照原版重画摆臂。")
                    elif c is not None and c < _th(rule, "swing_corr"):
                        flag_s = True
                        add("arm_swing", f"原版手臂{label}伸出量 {[int(v) for v in so]}", f"新版 {[int(v) for v in sn]}（和原版相关 {c:.2f}）",
                            None, "low", f"手臂{label}摆动的节奏和原版对不上（原版往前时新版往后）：看轨迹拼图，核对每格手臂的前后位置。")
                states["arm_swing"] = "flag" if flag_s else "pass"
                # the far arm swinging behind the back: frames where the original reaches far behind and the drawing does not
                bo, bn = [e[1] for e in ext_o], [e[1] for e in ext_n]
                rel_o = [v - float(np.median(bo)) for v in bo]
                rel_n = [v - float(np.median(bn)) for v in bn]
                miss = [k for k in range(n) if rel_o[k] >= _th(rule, "arm_px")
                        and rel_n[k] < rel_o[k] - max(_th(rule, "arm_px"), 0.5 * rel_o[k])]
                for k in miss:
                    add("far_arm", f"原版第 {slots[k] + 1} 帧身后比平常多伸出 {rel_o[k]:.0f}px（手臂后摆）",
                        f"新版只多 {rel_n[k]:.0f}px", [k], "low",
                        "远侧手臂的后摆可能丢了或变短（头发也会挡住，先看手部拼图）：远手在原版里看得见，新版就要画出来。")
                states["far_arm"] = "flag" if miss else "pass"
    # feet alternate: how far the legs reach in front of and behind the body, measured the same way on both pictures
    # (the shoe layers would see a lifted foot the drawing's lowest band cannot, so they are not compared with it)
    if "feet_alternate" in checks:
        if not have_band:
            states["feet_alternate"] = "no_data"
        else:
            def legs(mask, row, band, axis):
                ground = (motion_box(mask) or [0, 0, 0, band[1]])[3]
                y0 = band[1] + (ground - band[1]) * 0.45
                f, b = _band_extent(mask, y0, ground, axis)
                return None if f is None else f + b
            so = [legs(om[k], orig[k], bands[k], bands[k][2]) for k in range(n)]
            sn = [legs(nm[k], new[k], bands[k], bands[k][3]) for k in range(n)]
            if None in so or None in sn:
                states["feet_alternate"] = "no_data"
            elif _rng(so) < _th(rule, "arm_px"):
                states["feet_alternate"] = "pass"
            else:
                c = _corr(so, sn)
                bad = c is None or c < _th(rule, "spread_corr")
                if bad:
                    add("feet_alternate", f"原版两腿前后张开 {[int(v) for v in so]}px", f"新版 {[int(v) for v in sn]}px"
                        + (f"（和原版相关 {c:.2f}）" if c is not None else "（新版几乎不变）"), None, "medium",
                        "两脚交替的节奏和原版不同：看脚底叠加图和相邻画面，每一步前脚落地、后脚蹬地要和原版同一格出现。")
                states["feet_alternate"] = "flag" if bad else "pass"
    # support foot and the centre of mass over it (torso centre as the proxy)
    if "support_side" in checks:
        def support(r):
            f = r.get("feet") or []
            if len(f) != 2 or abs(f[0]["bottom"] - f[1]["bottom"]) < 2:
                return None
            return 0 if f[0]["bottom"] > f[1]["bottom"] else 1
        wrong, far = [], []
        compared = 0
        for k in range(n):
            s_o, s_n = support(orig[k]), support(new[k])
            if s_o is None or s_n is None:
                continue
            compared += 1
            if s_o != s_n:
                wrong.append(k)
                continue
            t_o = orig[k].get("torso_abs") or orig[k].get("torso_at")
            t_n = new[k].get("torso_at")
            if t_o and t_n:
                d_o = t_o[0] - orig[k]["feet"][s_o]["x"]
                d_n = t_n[0] - new[k]["feet"][s_n]["x"]
                if abs(d_n - d_o) > _th(rule, "support_px"):
                    far.append((k, d_o, d_n))
        if not compared:
            states["support_side"] = "no_data"
        else:
            if wrong:
                add("support_side", "原版着地（较低）的脚：" + "、".join(f"#{slots[k] + 1} 画面{'左' if support(orig[k]) == 0 else '右'}" for k in wrong),
                    "新版：" + "、".join(f"#{slots[k] + 1} 画面{'左' if support(new[k]) == 0 else '右'}" for k in wrong), wrong, "medium",
                    "支撑脚换错了：这几格踩地的是另一只脚，看脚底叠加图后重画腿。")
            for k, d_o, d_n in far:
                add("support_side", f"原版第 {slots[k] + 1} 帧躯干在支撑脚{'前' if d_o > 0 else '后'} {abs(d_o):.0f}px",
                    f"新版{'前' if d_n > 0 else '后'} {abs(d_n):.0f}px", [k], "low",
                    "重心和支撑脚的关系和原版不同（人会像要摔倒或往后坐）：看这一格的躯干和腿。")
            states["support_side"] = "flag" if (wrong or far) else "pass"
    if "torso_lean" in checks:
        def lean(rows):
            if any(r.get("head") is None or r.get("torso") is None for r in rows):
                return None
            return [r["head"][0] - r["torso"][0] for r in rows]
        lo, ln = lean(orig), lean(new)
        if lo is None or ln is None:
            states["torso_lean"] = "no_data"
        else:
            bad = _rng(ln) > _rng(lo) + _th(rule, "lean_px")
            if bad:
                add("torso_lean", f"原版头相对躯干的前后 {_rel(lo)}（变化 {_rng(lo):.0f}px）", f"新版 {_rel(ln)}（{_rng(ln):.0f}px）", None,
                    "low", "躯干前倾忽大忽小：跑步应保持差不多的前倾，看轨迹拼图里头和躯干两条线。")
            states["torso_lean"] = "flag" if bad else "pass"
    # with points the agent (or the class data) gave: near hand and near foot, shoulder-elbow-hand chain
    if "same_side" in checks:
        hands = [part_points(r, "hands") for r in new]
        soles = [part_points(r, "soles") for r in new]
        axis = [(r.get("torso_at") or [None])[0] for r in new]
        if any(h is None or len(h) < 1 for h in hands) or any(s is None or len(s) < 1 for s in soles) or None in axis:
            states["same_side"] = "no_data"
        else:
            hx = [hands[k][0][0] - axis[k] for k in range(n)]
            fx = [soles[k][0][0] - axis[k] for k in range(n)]
            c = _corr(hx, fx)
            o_h = [part_points(r, "hands") for r in orig]
            o_s = [part_points(r, "soles") for r in orig]
            c_o = None
            if all(o_h) and all(o_s) and all(r.get("torso_abs") for r in orig):
                c_o = _corr([o_h[k][0][0] - orig[k]["torso_abs"][0] for k in range(n)],
                            [o_s[k][0][0] - orig[k]["torso_abs"][0] for k in range(n)])
            bad = c is not None and c > 0.3 and (c_o is None or c_o < 0)
            if bad:
                add("same_side", "走跑时近侧手和近侧脚反向摆" + (f"（原版相关 {c_o:.2f}）" if c_o is not None else "（通用规则）"),
                    f"新版近侧手和近侧脚同向（相关 {c:.2f}）", None, "medium", "顺拐：同一侧的手脚一起往前。照原版重画手臂的前后。")
            states["same_side"] = "flag" if bad else "pass" if c is not None else "no_data"
    if "arm_chain" in checks:
        sh = [part_points(r, "shoulders") for r in new]
        el = [part_points(r, "elbows") for r in new]
        ha = [part_points(r, "hands", "wrists") for r in new]
        if any(v is None for v in sh + el + ha):
            states["arm_chain"] = "no_data"
        else:
            flag = False
            for arm in range(min(min(len(v) for v in sh), min(len(v) for v in el), min(len(v) for v in ha))):
                up = [float(np.hypot(*np.subtract(sh[k][arm], el[k][arm]))) for k in range(n)]
                fo = [float(np.hypot(*np.subtract(el[k][arm], ha[k][arm]))) for k in range(n)]
                for seg, vals, label in (("upper", up, "上臂"), ("fore", fo, "前臂")):
                    med = float(np.median(vals)) or 1.0
                    bad = [k for k in range(n) if abs(vals[k] / med - 1) > _th(rule, "chain_ratio")]
                    if bad:
                        flag = True
                        add("arm_chain", f"第 {arm + 1} 只手的{label}长度在同组约 {med:.0f}px",
                            "、".join(f"#{slots[k] + 1} {vals[k]:.0f}px" for k in bad), bad, "medium",
                            f"{label}忽长忽短，肩肘腕不连贯：重画这几格的手臂，不要拉伸。")
            states["arm_chain"] = "flag" if flag else "pass"


# ---------------------------------------------------------------- consistency across groups and batches


def batches_of(design):
    """{slot: batch} from the latest real import of each frame (sheets/<batch>/placement.json)."""
    out, when = {}, {}
    for path in sorted((env.DESIGN / design / "sheets").glob("*/placement.json")):
        rec = read_json(path, {}) or {}
        for imp in rec.get("imports", []):
            if imp.get("dry_run"):
                continue
            t = imp.get("t") or ""
            for f in imp.get("frames", []):
                s = f.get("slot")
                if s is not None and t >= when.get(s, ""):
                    out[s], when[s] = imp.get("batch") or path.parent.name, t
    return out


def confirmed_sample(design):
    """(slots, note) of the sample the player confirmed (production.json pilot + approval), or ([], why)."""
    prod = read_json(env.DESIGN / design / "production.json", {}) or {}
    pilot = prod.get("pilot") or {}
    slots = [int(s) for s in pilot.get("slots") or []]
    if not slots:
        return [], "没有小样记录"
    approved = prod.get("pilot_approved") or prod.get("approved_actions")
    if not approved:
        return [], "小样还没有被确认"
    note = "小样（" + "、".join(pilot.get("actions") or []) + "）"
    if prod.get("reapproval"):
        note += "；其中 " + "、".join(prod["reapproval"]) + " 改过、待重新确认"
    return slots, note


def _batch_height(slots, img, orig):
    """Median visible height of these drawn frames against the original's (None when nothing could be measured)."""
    ratios = []
    for s in slots:
        o = orig(s) if orig else None
        n = img(s)
        if o is None or n is None:
            continue
        h_o = _height(np.asarray(o.convert("RGBA"))[..., 3] >= 128)
        h_n = _height(np.asarray(n.convert("RGBA"))[..., 3] >= 128)
        if h_o and h_n:
            ratios.append(h_n / h_o)
    return float(np.median(ratios)) if ratios else None


def identity_checks(design, data, groups, have, native, rules, override=None, orig=None):
    """Colours and size of every batch and colours of every action against the confirmed sample. orig(slot): the original
    frame image, for the size of each batch against the original (regression D-3: a pilot batch 12 % shorter than the frames
    placed beside it passed, the colours being the same). Returns dict(checks, findings, sample, batches)."""
    t = dict(TRIAL, **{k: v for k, v in (rules.get("thresholds") or {}).items() if isinstance(v, (int, float))})
    sample, note = confirmed_sample(design)
    sample = [s for s in sample if s in have]
    batches = batches_of(design)
    found, states = [], {}
    images = {}

    def img(s):
        if s not in images:
            images[s] = (override or {}).get(s) or plans.frame_image(design, data, s)
        return images[s]

    def stats_of(slots, centres):
        st = [colour_stats(img(s), centres) for s in slots]
        share = np.mean([x["share"] for x in st], 0)
        mean = np.zeros((len(centres), 3))
        for j in range(len(centres)):
            w = np.array([x["share"][j] for x in st])
            if w.sum() > 0:
                mean[j] = (np.array([x["mean"][j] for x in st]) * w[:, None]).sum(0) / w.sum()
        return share, mean, st

    ref_slots, ref_note = sample, note
    by_batch = {}
    for s in sorted(have):
        by_batch.setdefault(batches.get(s, "未知批次"), []).append(s)
    if not ref_slots and by_batch:
        first = min((b for b in by_batch if b != "未知批次"), key=lambda b: min(by_batch[b]), default=None)
        if first:
            ref_slots, ref_note = by_batch[first], f"没有确认过的小样，暂以最早的批次 {first} 为参照"
    if not ref_slots:
        return dict(checks={"batch_drift": "no_data", "identity": "no_data"}, findings=[], sample=dict(slots=[], note=note), batches={})
    centres = palette_centres([img(s) for s in ref_slots], 8)
    ref_share, ref_mean, ref_st = stats_of(ref_slots, centres)
    spread = []
    for j in range(len(centres)):
        vals = [np.linalg.norm(x["mean"][j] - ref_mean[j]) for x in ref_st if x["share"][j] > 0.01]
        spread.append(float(np.median(vals)) if vals else 0.0)

    def drift(slots):
        share, mean, _ = stats_of(slots, centres)
        out = []
        for j in range(len(centres)):
            if ref_share[j] < t["color_min_share"]:
                continue
            if share[j] < ref_share[j] * t["color_drop"]:
                out.append(("gone", j, share[j], None))
            elif share[j] > 0.005:
                shift = float(np.linalg.norm(mean[j] - ref_mean[j]))
                if shift > max(t["color_shift"], spread[j] * (1 + t["batch_extra"]) + t["color_shift"] / 2):
                    out.append(("shift", j, share[j], mean[j]))
        return out

    def describe(items):
        parts = []
        for kind, j, share, mean in items:
            where = _where(float(np.nanmean([x["y"][j] for x in ref_st])))
            parts.append(f"{where}主色 {_hex(ref_mean[j])}（小样占 {ref_share[j]:.0%}）" +
                         (f"几乎没有（{share:.0%}）" if kind == "gone" else f"变成 {_hex(mean)}"))
        return "；".join(parts)

    batch_rows = {}
    flag_b = False
    ref_height = _batch_height(ref_slots, img, orig)
    for b, slots in sorted(by_batch.items(), key=lambda kv: min(kv[1])):
        items = [i for i in drift(slots) if i[0] == "shift"]  # a batch of other poses may hide a colour: only shifts
        height = _batch_height(slots, img, orig)
        batch_rows[b] = dict(frames=[s + 1 for s in slots], shifts=len(items), height=None if height is None else round(height, 3))
        if items and set(slots) - set(ref_slots):
            flag_b = True
            found.append(dict(check="batch_drift", action="人物一致性", frames=[s + 1 for s in slots],
                              measured=sorted(set(slots) | set(ref_slots)), expected=f"参照：{ref_note}", actual=f"批次 {b}：" + describe(items), confidence="medium",
                              severity="problem", suggestion="这一批的颜色和确认过的小样不同（画风漂移）：并排看这批和小样的脸部拼图，"
                              "确实变了就按小样的配色重画这一批，不要只调色。"))
        if height and ref_height and set(slots) - set(ref_slots) and abs(height / ref_height - 1) > t["height_tol"]:
            flag_b = True
            diff = round((height / ref_height - 1) * 100)
            found.append(dict(check="batch_drift", action="人物身高", frames=[s + 1 for s in slots],
                              measured=sorted(set(slots) | set(ref_slots)), expected=f"参照：{ref_note}，身高通常是原版的 {ref_height:.2f} 倍",
                              actual=f"批次 {b}：身高通常是原版的 {height:.2f} 倍，{'高' if diff > 0 else '矮'} {abs(diff)}%", confidence="medium",
                              severity="problem", suggestion="同一个角色在不同批次里大小不一样（常见原因：导入时按身高缩放，帽子、角、翅膀把人物缩小了）："
                              "并排看两批，以玩家确认过的那批为准；导入的那批不对就用 sheet import --scale 重新导入，不要拉伸已有的帧。"))
    states["batch_drift"] = "flag" if flag_b else "pass"
    flag_i = False
    if not sample:
        states["identity"] = "no_data"
    else:
        for name, slots in groups.items():
            if not all(s in have for s in slots) or set(slots) <= set(sample):
                continue
            items = drift(slots)
            if items:
                flag_i = True
                found.append(dict(check="identity", action=name, frames=[slots[0] + 1, slots[-1] + 1],
                                  measured=sorted(set(slots) | set(ref_slots)), expected=f"和{note}一致",
                                  actual=describe(items), confidence="low" if all(i[0] == "gone" for i in items) else "medium",
                                  severity="suggest" if all(i[0] == "gone" for i in items) else "problem",
                                  suggestion="这组的主要颜色或配饰和小样不同：看脸部拼图（第一列是小样），是姿势挡住了就记为没问题，"
                                             "颜色、发型或配饰变了就照小样重画。"))
        states["identity"] = "flag" if flag_i else "pass"
    return dict(checks=states, findings=found, sample=dict(slots=[s + 1 for s in ref_slots], note=ref_note), batches=batch_rows)


def _priority(f, family, holds_frames):
    """high: a problem in a frequent action or on a held frame (the player looks at it longest); normal; low: a lead
    measured from the picture only."""
    on_hold = bool(set(f["frames"]) & set(holds_frames))
    if f["severity"] == "problem" and (family in CORE_FAMILIES or on_hold):
        return "high"
    if f["confidence"] == "low" and not on_hold:
        return "low"
    return "high" if on_hold else "normal"


BOARD_FOR = dict(feet_planted=["feet", "tracks"], heel_lift=["feet"], support=["feet", "tracks"], jump_phases=["feet", "tracks"],
                 jump_order=["tracks", "near"], head_rhythm=["tracks", "faces"], torso_rhythm=["tracks"], jumps=["near", "tracks"],
                 seam=["seam"], half_cycles=["tracks"], absolute=["tracks"], region_jump=["near"], hold=["near"], flash=["near"],
                 integrity=["near"], order=["near"], palette=["faces", "near"], colors=["near", "faces"], face=["faces"],
                 height=["near", "faces"], arm_swing=["hands", "tracks"], far_arm=["hands"], same_side=["hands", "feet"],
                 feet_alternate=["feet"], support_side=["feet"], torso_lean=["tracks"], arm_chain=["hands"],
                 identity=["faces"], batch_drift=["faces"])


# ---------------------------------------------------------------- report


def _evidence(path, slots, orig_images, new_images, orig_rows, new_rows):
    """Original row over new row, same world window, head and feet marked: what to look at for this action."""
    boxes = [im.getbbox() for im in orig_images + new_images if im.getbbox()]
    if not boxes:
        return None
    left, top = max(0, min(b[0] for b in boxes) - 6), max(0, min(b[1] for b in boxes) - 6)
    right, bottom = min(500, max(b[2] for b in boxes) + 6), min(500, max(b[3] for b in boxes) + 6)
    w, h = right - left, bottom - top
    zoom = 2 if w * len(slots) * 2 <= 2400 else 1
    board = Image.new("RGBA", (len(slots) * w * zoom, 2 * h * zoom + 36), (52, 58, 72, 255))
    draw = ImageDraw.Draw(board)
    for k, slot in enumerate(slots):
        for row, (im, m) in enumerate(((orig_images[k], orig_rows[k]), (new_images[k], new_rows[k]))):
            tile = im.crop((left, top, right, bottom)).resize((w * zoom, h * zoom), Image.Resampling.NEAREST)
            x, y = k * w * zoom, 18 + row * (h * zoom + 18)
            board.alpha_composite(tile, (x, y))
            for f in m.get("feet") or []:
                fx, fy = (f["x"] - left) * zoom + x, (f["bottom"] - top) * zoom + y
                draw.line((fx - 5, fy, fx + 5, fy), fill=(80, 220, 120, 255), width=2)
            if m.get("face"):
                fx, fy = (m["face"][0] - left) * zoom + x, (m["face"][1] - top) * zoom + y
                draw.ellipse((fx - 3, fy - 3, fx + 3, fy + 3), outline=(255, 206, 100, 255), width=2)
        draw.text((k * w * zoom + 3, 2), f"#{slot + 1}", fill=(235, 235, 235, 255))
    draw.text((3, 18 + h * zoom + 2), "original (top) / new (bottom): green = feet, yellow = face layer", fill=(200, 200, 200, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    board.convert("RGB").save(path)
    return path


def _reviews(design):
    return read_json(folder(design) / "reviews.json", {}) or {}


POINT_KEYS = ("hands", "soles", "shoulders", "elbows", "wrists", "hips", "toes", "heels")


def _holds(data, slots, orig):
    """Frames shown for a long time (delay_ms >= 200 from patch.json or the class data), and where that came from."""
    hits, source = [], None
    for k, s in enumerate(slots):
        d = ((data.get("review_frames") or {}).get(str(s)) or {}).get("delay_ms")
        if d is None and orig and orig[k].get("delay_ms") is not None:
            d = orig[k]["delay_ms"]
        if d is not None:
            source = "delay_ms"
            if d >= 200:
                hits.append(s + 1)
    return hits, source


class Context:
    """What one project's motion checks and boards read: rules, the original's rows, the frames. Loaded once per run."""

    def __init__(self, pid, log=None, frames=None):
        """frames: {slot: PIL image or path} that stand in for those native frames (a repair candidate judged before anyone
        adopts it); they count as drawn."""
        self.row, self.design, self.data = _design(pid)
        self.motion, self.tracks = _kit()
        self.rules = self.motion.load_rules()
        self.groups = plans.clips(self.design)
        self.native = out_dir(self.design, self.data) / "native_frames"
        self.have = plans.drawn(self.design, self.data)
        self.orig_rows, self.orig_info = original(self.design, self.data, log)
        self.points = read_json(folder(self.design) / "points.json", {}) or {}
        self.ref = env.MATERIALS / (self.data.get("materials") or f"{self.design}_source") / "reference_composite" / "frames"
        self._cache = {}
        self.override = {}
        for slot, value in (frames or {}).items():
            im = value if isinstance(value, Image.Image) else Image.open(value)
            self.override[int(slot)] = im.convert("RGBA")
            self._cache[("new", int(slot))] = self.override[int(slot)]
        self.have = set(self.have) | set(self.override)

    def sha(self, slot):
        """Content hash of the new frame as checked: the stand-in's pixels, else the file's bytes."""
        if slot in self.override:
            im = self.override[slot]
            return hashlib.sha1(im.tobytes() + str(im.size).encode()).hexdigest()[:16]
        return plans.frame_sha(self.design, self.data, slot)

    def image(self, which, slot):
        key = (which, slot)
        if key not in self._cache:
            if which == "new":  # the pixels the NPK build and the workbench show: the file plus a workbench pixel edit
                self._cache[key] = plans.frame_image(self.design, self.data, slot)
            else:
                path = self.ref / f"{slot:04d}.png"
                self._cache[key] = Image.open(path).convert("RGBA") if path.is_file() else None
        return self._cache[key]

    def group(self, name, slots=None):
        """dict(rule, slots, orig, new, orig_images, new_images, holds) for one action; orig/new None when not drawn or no
        original."""
        slots = slots or self.groups[name]
        rule = self.motion.rules_for(name, self.data, self.rules)
        g = dict(name=name, slots=slots, rule=rule, orig=None, new=None, orig_images=None, new_images=None,
                 drawn=[s for s in slots if s in self.have])
        if self.orig_info["source"] == "layers":
            g["orig"] = _layer_rows(self.orig_rows, slots)
        else:
            g["orig"] = _composite_group(self.design, self.data, slots)
        oi = [self.image("orig", s) for s in slots]
        g["orig_images"] = oi if all(oi) else None
        g["holds"], g["hold_source"] = _holds(self.data, slots, g["orig"])
        if len(g["drawn"]) < len(slots) or g["orig"] is None:
            return g
        g["new_images"] = [self.image("new", s) for s in slots]
        marks = {k: self.points[str(s)] for k, s in enumerate(slots) if str(s) in self.points}
        if self.orig_info["source"] == "layers":
            priors = dict(head=[self.orig_rows[s].get("face") for s in slots], torso=[self.orig_rows[s].get("torso") for s in slots])
        else:
            priors = dict(head=[r.get("head_at") for r in g["orig"]], torso=[r.get("torso_at") for r in g["orig"]])
        g["new"] = self.tracks.image_track(g["new_images"], marks, priors)
        for k, mark in marks.items():  # body parts the agent marked (hands as near|far, soles as near|far ...)
            for key in POINT_KEYS:
                if mark.get(key):
                    g["new"][k][key] = dict(points=mark[key], source="agent", confidence="medium")
        return g


def analyse(pid, actions=(), write=True, log=None, boards=True, frames=None):
    """The motion report of these actions (all drawn ones by default). Writes design/<id>/motion/ unless write=False.
    With boards (and write) every finding gets the review boards that show it (dnfmodel boards).
    frames: {slot: PIL image or path} judged in place of those native frames (a candidate before adoption). Such a report is
    only returned: nothing is written (no report, no boards, no evidence), whatever write says."""
    if frames:
        write = False
    ctx = Context(pid, log, frames)
    row, design, data, rules = ctx.row, ctx.design, ctx.data, ctx.rules
    groups = ctx.groups
    if actions:
        missing = [a for a in actions if a not in groups]
        if missing:
            raise UserError(f"没有动作“{'、'.join(missing)}”。可选：" + "、".join(groups))
        groups = {a: groups[a] for a in actions}
    native, have, orig_info = ctx.native, ctx.have, ctx.orig_info
    reviews = _reviews(design)
    migrated = {}  # reviews written under the old position-based ids, found again under the new id
    current_clips = clips_sha(design)
    equipment = ((data.get("weapon") or {}).get("kind"))
    results, findings = [], []
    for name, slots in groups.items():
        g = ctx.group(name, slots)
        rule = g["rule"]
        all_checks = checks_of(rule)
        entry = dict(action=name, rules_version=rules["version"], analysis=ANALYSIS, clips_sha=current_clips, equipment=equipment,
                     family=rule["family"], loop=rule["loop"], loop_source=rule["loop_source"],
                     frames=[s + 1 for s in slots], drawn=len(g["drawn"]), source=rule["source"], class_gap=rule["gap"],
                     sequence=dict(slots=slots, order="资源槽顺序（推断：没有读到 ANI 播放序列）",
                                   durations=[(data.get("review_frames") or {}).get(str(s), {}).get("delay_ms") for s in slots]),
                     holds=dict(frames=g["holds"], source=g["hold_source"] or "缺时长资料：定格只按原版相同的相邻画面推断"),
                     checks={}, findings=[])
        if len(g["drawn"]) < len(slots):
            entry["checks"] = {c: "no_data" for c in all_checks}
            entry["state"] = "not_drawn" if not g["drawn"] else "partial"
            results.append(entry)
            continue
        if g["orig"] is None:
            entry["checks"] = {c: "no_data" for c in all_checks}
            entry["state"] = "no_original"
            ref = env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames"
            entry["missing_original"] = [f"{s:04d}.png" for s in slots if not (ref / f"{s:04d}.png").is_file()]
            entry["note"] = missing_original_text(row["id"], entry["missing_original"])
            entry["frames_sha"] = {str(s): ctx.sha(s) for s in slots}
            results.append(entry)
            continue
        orig, new = g["orig"], g["new"]
        frames_text = [slots[0] + 1, slots[-1] + 1]
        found, states = check_group(name, slots, orig, new, rule, frames_text)
        more, more_states = image_checks(name, slots, rule, orig, new, g["orig_images"], g["new_images"])
        found += more
        states.update({k: v for k, v in more_states.items() if k not in states or states[k] != "flag"})
        for c in all_checks:
            states.setdefault(c, "no_data")
        shas = {str(s): ctx.sha(s) for s in slots}
        _assign_ids(found, lambda f: f"{name}:{f['check']}:{'-'.join(map(str, f['frames']))}")
        for f in found:
            f["label"] = LABELS.get(f["check"], f["check"])
            f["priority"] = _priority(f, rule["family"], g["holds"])
            r = _review_of(f, reviews, migrated)
            f["status"] = "open"
            if r and all(shas.get(str(fr - 1)) == r["frames_sha"].get(str(fr - 1)) for fr in range(min(f["frames"]), max(f["frames"]) + 1)
                         if str(fr - 1) in shas):
                f["status"] = {"ok": "agent_ok", "redraw": "agent_redraw"}[r["verdict"]]
                f["review_note"] = r["note"]
        if found and write:
            orig_images = g["orig_images"] or [Image.new("RGBA", (500, 500)) for _ in slots]
            ev = _evidence(folder(design) / "evidence" / f"{slots[0] + 1:04d}_{len(slots)}.png", slots, orig_images, g["new_images"],
                           orig, new)
            made = {}
            if boards:
                from . import boards as board_mod
                kinds = sorted({k for f in found for k in BOARD_FOR.get(f["check"], ["near"])})
                for f in found:
                    f["boards"] = {}
                    for kind in BOARD_FOR.get(f["check"], ["near"]):
                        key = (kind, tuple(f["frames"]) if kind == "near" else ())
                        if key not in made:
                            try:
                                made[key] = board_mod.render(ctx, g, kind, frames=f["frames"] if kind == "near" else None)
                            except Exception as exc:  # noqa: BLE001 - a board that cannot be drawn never hides the finding
                                made[key] = dict(path=None, why=str(exc))
                        if made[key].get("path"):
                            f["boards"][kind] = made[key]["path"]
                del kinds
            for f in found:
                f["evidence"] = env.rel(ev) if ev else None
        eye = [c for c in NEEDS_POINTS if states.get(c) == "no_data"]
        entry.update(checks=states, findings=found, frames_sha=shas, agent_needed=[LABELS[c] for c in eye],
                     state="flag" if any(f["status"] in ("open", "agent_redraw") for f in found) else
                     "no_data" if any(v == "no_data" for k, v in states.items() if k not in NEEDS_POINTS) else "pass",
                     head_source=(new[0].get("source") or {}).get("head"), original_source=orig_info["source"],
                     original_fingerprint=orig_info.get("fingerprint"),
                     rule=dict(prompt=rule["prompt"], known=rule["known"], inferred=rule["inferred"], review=rule["review"]))
        findings += found
        results.append(entry)
    ident = identity_checks(design, data, ctx.groups, have, native, rules, ctx.override, orig=lambda s: ctx.image("orig", s))
    _assign_ids(ident["findings"], _identity_base, old_prefix=lambda f: f"{f['action']}:{f['check']}:{'-'.join(map(str, f['frames'][:2]))}")
    for f in ident["findings"]:
        f["label"] = LABELS.get(f["check"], f["check"])
        f["priority"] = "high" if f["severity"] == "problem" else "low"
        # Bound to every frame the comparison measured (the group or batch and the confirmed sample), as measured now.
        f["frames_sha"] = {str(s): ctx.sha(s) for s in f.pop("measured", None) or [fr - 1 for fr in f["frames"]]}
        r = _review_of(f, reviews, migrated)
        f["status"] = "open"
        if r and r.get("frames_sha") and all(f["frames_sha"].get(k2) == v for k2, v in r["frames_sha"].items()) \
                and set(r["frames_sha"]) >= set(f["frames_sha"]):
            f["status"] = {"ok": "agent_ok", "redraw": "agent_redraw"}[r["verdict"]]
            f["review_note"] = r["note"]
        if write and boards:
            from . import boards as board_mod
            target = f["action"] if f["action"] in ctx.groups else None
            try:
                b = board_mod.render(ctx, ctx.group(target) if target else None, "faces",
                                     frames=None if target else [fr for fr in f["frames"]])
                f["boards"] = {"faces": b["path"]} if b.get("path") else {}
            except Exception as exc:  # noqa: BLE001
                f["boards"] = {}
                f["board_error"] = str(exc)
    report = dict(schema=1, project=row["id"], design=design, t=now(), analysis=ANALYSIS, rules_version=rules["version"],
                  clips_sha=current_clips, equipment=equipment, original=orig_info, groups=results, identity=ident,
                  thresholds=dict(rules=rules.get("thresholds"), trial=TRIAL, note="TRIAL 是本模块的试验建议；motion_rules.json 同名阈值优先。"),
                  note="程序只量位置、轮廓和颜色：脸层、上衣层、鞋层（原版）和画稿的头、躯干、脚、轮廓、主色。看不出拳头是否握住、遮挡对不对、"
                       "表情是否传神，这些由 Agent 看审核拼图判断（dnfmodel boards）。没数据的检查记为 no_data，不算通过。阈值是试验建议。")
    if write:
        target = folder(design)
        target.mkdir(parents=True, exist_ok=True)
        with plans.locked(target / "report.json"):
            if actions:  # a partial run updates only its groups; the others keep their own rules version and pixels
                old = read_json(target / "report.json", {}) or {}
                order = list(ctx.groups)
                keep = [_legacy_group(g, old) for g in old.get("groups", []) if g.get("action") not in groups]
                merged = keep + results
                merged.sort(key=lambda g: order.index(g["action"]) if g.get("action") in order else len(order))
                report["groups"] = merged
                report["partial"] = dict(actions=list(groups), t=report["t"])
            _totals(report, rules["version"], current_clips, equipment)
            write_json(target / "report.json", report)
            (target / "report.md").write_text(as_text(report), "utf-8", newline="\n")
        if migrated:
            with plans.locked(target / "reviews.json"):
                saved = _reviews(design)
                for new_id, r in migrated.items():
                    saved.setdefault(new_id, r)
                write_json(target / "reviews.json", saved)
    else:
        _totals(report, rules["version"], current_clips, equipment)
    return report


def _legacy_group(g, report):
    """A group of an older report: its own versions if it has them, else the report's (whatever run wrote it last)."""
    g = dict(g)
    for key in ("rules_version", "clips_sha", "analysis", "equipment"):
        g.setdefault(key, report.get(key))
    return g


def _group_current(g, rules_version, clips, equipment):
    """True when a group was measured with the current rules, action groups and analysis (pixels are checked apart)."""
    return (g.get("rules_version") == rules_version and g.get("clips_sha") == clips and g.get("analysis", ANALYSIS) == ANALYSIS
            and g.get("equipment") == equipment)


def _totals(report, rules_version, clips, equipment):
    """Counts and the summary over every group of the (merged) report and the identity checks. A group measured under other
    rules or other action groups is listed as stale, never as passed or flagged."""
    groups = report.get("groups", [])
    current = [g for g in groups if _group_current(g, rules_version, clips, equipment)]
    stale = [g["action"] for g in groups if g not in current and g.get("state") in ("pass", "flag", "no_data", "no_original")]
    every = [f for g in groups for f in g.get("findings", [])] + list((report.get("identity") or {}).get("findings", []))
    report.update(findings=len(every), open=sum(f["status"] == "open" for f in every),
                  problems=sum(f["status"] == "open" and f["severity"] == "problem" for f in every),
                  high=sum(f["status"] == "open" and f.get("priority") == "high" for f in every),
                  summary=dict(checked=sum(g.get("state") in ("pass", "flag", "no_data", "no_original") for g in current),
                               flagged=[g["action"] for g in current if g.get("state") == "flag"],
                               passed=[g["action"] for g in current if g.get("state") == "pass"],
                               no_data=[g["action"] for g in current if g.get("state") in ("no_data", "no_original")],
                               no_original={g["action"]: g.get("missing_original") or [] for g in current
                                            if g.get("state") == "no_original"},
                               not_drawn=[g["action"] for g in groups if g.get("state") in ("not_drawn", "partial")],
                               stale=stale))
    return report


def _assign_ids(found, base, old_prefix=None):
    """Stable ids: the action, the check and the frames (never a position in a list, which shifts when another finding comes
    or goes). Two findings with the same base get a short hash of what was expected (the original's measurement) after it.
    old_prefix(f): how the id began before this scheme (the old id was that prefix and ':<position>')."""
    bases = [base(f) for f in found]
    for f, b in zip(found, bases):
        f["id"] = b if bases.count(b) == 1 else f"{b}:h{hashlib.sha1(str(f.get('expected', '')).encode('utf-8')).hexdigest()[:6]}"
        f["_old"] = (old_prefix or base)(f)
        f["_unique_old"] = [(old_prefix or base)(x) for x in found].count(f["_old"]) == 1
    seen = {}
    for f in found:  # same base and the same expectation: number them in order (last resort)
        n = seen.get(f["id"], 0)
        seen[f["id"]] = n + 1
        if n:
            f["id"] = f"{f['id']}#{n + 1}"


def _identity_base(f):
    frames = f["frames"]
    span = f"{frames[0]}-{frames[-1]}" if len(frames) > 1 else f"{frames[0]}"
    return f"{f['action']}:{f['check']}:{span}" + (f"n{len(frames)}" if len(frames) > 2 else "")


def _review_of(f, reviews, migrated):
    """The agent's review of a finding: under its id, else (a review written before ids were stable) under the old
    position-based id when only one finding of this kind could have had it. Marks a found old review for saving."""
    old_prefix, unique = f.pop("_old", None), f.pop("_unique_old", False)
    r = reviews.get(f["id"])
    if r or not (old_prefix and unique):
        return r
    pattern = re.compile(re.escape(old_prefix) + r":\d+")
    hits = [k for k in reviews if pattern.fullmatch(k)]
    if len(hits) == 1:
        migrated[f["id"]] = dict(reviews[hits[0]], migrated_from=hits[0])
        return reviews[hits[0]]
    return None


def current_state(design, data=None):
    """{action: pass | flag | no_data | stale | unchecked} from the saved report. Each group is bound to its own pixels
    (plan.frame_sha, workbench edits included), the rules version, the action groups and the equipment it was measured
    with: anything else makes it stale. The workbench, stage, status and export all read this."""
    data = data if data is not None else (patch_data(design) or {})
    report = read_json(folder(design) / "report.json", {}) or {}
    native = out_dir(design, data) / "native_frames" if data else None
    out = {}
    if not report or not native:
        return {name: "unchecked" for name in plans.clips(design)}
    motion, _ = _kit()
    rules_version = motion.load_rules()["version"]
    clips = clips_sha(design)
    equipment = (data.get("weapon") or {}).get("kind")
    groups = {g["action"]: _legacy_group(g, report) for g in report.get("groups", [])}
    client = {}   # the client fingerprint, looked up once and only when a checked group needs it
    shas = {}
    for name, slots in plans.clips(design).items():
        g = groups.get(name)
        if not g or g.get("state") not in ("pass", "flag", "no_data", "no_original"):
            out[name] = "unchecked"
            continue
        recorded = g.get("frames_sha") or {}
        for s in slots:
            if s not in shas:
                shas[s] = plans.frame_sha(design, data, s)
        if not _group_current(g, rules_version, clips, equipment) or any(shas[s] != recorded.get(str(s)) for s in slots) \
                or _original_changed(g, design, client):
            out[name] = "stale"
        else:
            out[name] = "no_data" if g["state"] == "no_original" else g["state"]   # no original to compare with: missing data
    return out


def _original_changed(g, design, client):
    """True when the original a group was measured against is not the one there is now: measured from the composites (no
    client) and a client is here now, or measured from a client whose files changed since (an update)."""
    if g.get("state") not in ("pass", "flag", "no_data") or not g.get("original_source"):
        return False
    if "fp" not in client:
        client["fp"] = client_fingerprint(design)
    now_fp = client["fp"]
    if now_fp is None:
        return False   # no client now: what was measured stands (and says where it came from)
    if g["original_source"] == "composite":
        return True
    return bool(g.get("original_fingerprint")) and g["original_fingerprint"] != now_fp


def missing_original_text(pid, files):
    """What a group without its original frames needs, in the player's words for the agent."""
    if not files:
        return "缺原版数据，程序量不出来"
    return (f"缺原版参考帧 {'、'.join(files[:8])}{' 等' if len(files) > 8 else ''}，这一组程序量不出来（算缺数据，不算通过）。"
            f"先运行 dnfmodel patch {pid} composites 重新整理原版（需要游戏客户端）。")


def review(pid, finding, verdict, note):
    """The agent looked at the evidence of one finding: ok (the measurement was misleading) or redraw. Bound to the pixels the
    finding measured (as the report recorded them), never to whatever the files are now."""
    row, design, data = _design(pid)
    if verdict not in ("ok", "redraw"):
        raise UserError("--verdict 只能是 ok（看过，没问题）或 redraw（要重画）。")
    if not (note or "").strip():
        raise UserError("要写一句看到了什么，例如 --note \"证据图里脚跟抬起是原版就有的，不是漂移\"。")
    report = read_json(folder(design) / "report.json", {}) or {}
    hit = next((f for g in report.get("groups", []) for f in g.get("findings", []) if f["id"] == finding), None)
    ident = next((f for f in (report.get("identity") or {}).get("findings", []) if f["id"] == finding), None)
    if not hit and not ident:
        raise UserError(f"报告里没有 {finding}。先运行 dnfmodel motion {row['id']}，用报告里的 id。")
    if hit:
        group = next(g for g in report["groups"] if any(f["id"] == finding for f in g.get("findings", [])))
        shas = group.get("frames_sha", {})
    elif ident.get("frames_sha"):
        shas = ident["frames_sha"]
    else:  # a report from before identity findings kept their pixels: nothing to bind to but the measured frames' range
        raise UserError(f"{finding} 来自旧版报告，没有记下测量时的画面。先重新运行 dnfmodel motion {row['id']}，再按新报告复核。")
    target = folder(design) / "reviews.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    plans.update_json(target, lambda reviews: reviews.__setitem__(
        finding, dict(verdict=verdict, note=note.strip(), t=now(), frames_sha=shas)))
    return dict(project=row["id"], finding=finding, verdict=verdict)


def set_points(pid, text):
    """Key points the agent read off new frames, world coordinates: '9:head=250,283;feet=232,385|257,380' (one frame per
    --points; several with ' / '). Used instead of the picture estimates, marked as the agent's."""
    row, design, data = _design(pid)
    given = {}
    for part in str(text).split("/"):
        part = part.strip()
        if not part:
            continue
        try:
            slot, body = part.split(":", 1)
            entry = {}
            for item in body.split(";"):
                key, value = item.split("=", 1)
                pts = [[float(v) for v in xy.split(",")] for xy in value.split("|")]
                entry[key.strip()] = pts[0] if key.strip() == "head" else pts
            given[str(int(slot))] = entry
        except ValueError:
            raise UserError(f"看不懂“{part}”。格式：文件序号:head=x,y;feet=x,y|x,y，多帧用 / 隔开。") from None
    folder(design).mkdir(parents=True, exist_ok=True)
    points = plans.update_json(folder(design) / "points.json", lambda saved: saved.update(given))
    return dict(project=row["id"], points=points)


def original_summary(pid, log=None):
    """The original's motion per action in words and per frame: what moves, what stays, where the feet stand."""
    row, design, data = _design(pid)
    motion, tracks = _kit()
    rules = motion.load_rules()
    orig_rows, info = original(design, data, log)
    out = []
    for name, slots in plans.clips(design).items():
        rule = motion.rules_for(name, data, rules)
        if info["source"] == "layers":
            rows = _layer_rows(orig_rows, slots)
        else:
            rows = _composite_group(design, data, slots) or []
        if not rows:
            continue
        parts = {}
        for part, label in (("head", "脸层中心（头部代理）"), ("torso", "上衣层中心（躯干代理）")):
            xs, ys = _series(rows, part, 0), _series(rows, part, 1)
            if xs is None:
                parts[part] = dict(label=label, kind="遮挡不可判")
                continue
            r = max(_rng(xs), _rng(ys))
            parts[part] = dict(label=label, x=_rel(xs), y=_rel(ys),
                               kind="固定" if r == 0 else "按相位小幅移动" if r <= 3 else "大幅移动")
        sides, two = _sides(rows)
        feet = [dict(side=("画面左" if k == 0 else "画面右") if two else "最低点", bottom=[int(v) for v in s["bottom"]],
                     kind="固定" if _rng(s["bottom"]) == 0 and _rng(s["x"]) <= 1 else "移动") for k, s in enumerate(sides)]
        text = [f"{name}（第 {slots[0] + 1}–{slots[-1] + 1} 帧，{rule['family_label']}，{'循环' if rule['loop'] else '单次'}"
                f"{'，按动作名推断' if 'family' in rule['loop_source'] else ''}）"]
        for p in parts.values():
            text.append(f"  {p['label']}：{p['kind']}" + (f"，x {p['x']} y {p['y']}" if "x" in p else ""))
        for f in feet:
            text.append(f"  {f['side']}脚底 y {f['bottom']}（{f['kind']}）")
        out.append(dict(action=name, frames=[s + 1 for s in slots], family=rule["family"], loop=rule["loop"],
                        loop_source=rule["loop_source"], parts=parts, feet=feet, known=rule["known"], inferred=rule["inferred"],
                        rows=[dict(frame=s + 1, slot=s, **{k: v for k, v in r.items() if k in ("feet", "bottom", "head", "torso", "face")})
                              for s, r in zip(slots, rows)], text="\n".join(text)))
    result = dict(project=row["id"], original=info, coords="500x500 世界坐标，x 向右 y 向下；脚按画面左右列出，不代表角色左右脚",
                  groups=out)
    folder(design).mkdir(parents=True, exist_ok=True)
    write_json(folder(design) / "original.json", result)
    (folder(design) / "原版动作.md").write_text("\n\n".join(g["text"] for g in out), "utf-8", newline="\n")
    return result


def as_text(report):
    o = report["original"]
    where = ("客户端图层" if o["source"] == "layers" else
             f"参考合成图（读客户端图层出错：{o.get('reason')}；改用参考合成图，置信度低）" if o.get("error") else
             "参考合成图（没有客户端，置信度低）")
    lines = [f"动作检查（{report['project']}，原版来自{where}）"]
    s = report["summary"]
    lines.append(f"通过 {len(s['passed'])} 组，有发现 {len(s['flagged'])} 组（其中要处理的问题 {report.get('problems', 0)} 条、"
                 f"高优先级 {report.get('high', 0)} 条，其余是待看图确认的线索），缺数据 {len(s['no_data'])} 组，未画完 {len(s['not_drawn'])} 组"
                 + (f"，按旧规则或旧分段量的 {len(s['stale'])} 组要重查（{'、'.join(s['stale'][:6])}）" if s.get("stale") else "") + "。")
    for action, files in (s.get("no_original") or {}).items():
        lines.append(f"{action}：" + missing_original_text(report["project"], files))
    ident = report.get("identity") or {}
    every = [(g["action"], f) for g in report["groups"] for f in g.get("findings", [])] + [(f["action"], f) for f in ident.get("findings", [])]
    order = {"high": 0, "normal": 1, "low": 2}
    eye = [f"{g['action']}（{'、'.join(g['agent_needed'])}）" for g in report["groups"] if g.get("agent_needed")]
    if eye:
        lines.append("没有手部点、要 Agent 看手部拼图判断的：" + "；".join(eye) + "。")
    for action, f in sorted(every, key=lambda af: order.get(af[1].get("priority"), 1)):
        frames = f["frames"]
        where = (f"第 {frames[0]}–{frames[-1]} 帧" if len(frames) == 2 and frames[1] - frames[0] > 1 else
                 "第 " + "、".join(map(str, frames[:12])) + (" 等" if len(frames) > 12 else "") + " 帧")
        mark = {"open": "", "agent_ok": "（Agent 看过：没问题）", "agent_redraw": "（Agent 看过：要重画）"}[f["status"]]
        kind = "问题" if f["severity"] == "problem" else "线索"
        pri = {"high": "【高】", "low": "【低】"}.get(f.get("priority"), "")
        boards = f.get("boards") or {}
        lines.append(f"- {pri}{kind}：{action} {where}［{f.get('label', f['check'])}，置信度 {f['confidence']}］{mark}\n  预期：{f['expected']}\n"
                     f"  实际：{f['actual']}\n  建议：{f['suggestion']}" + (f"\n  看：{f['evidence']}" if f.get("evidence") else "")
                     + ("".join(f"\n  拼图（{k}）：{v}" for k, v in boards.items())) + f"\n  id：{f['id']}")
    if ident.get("sample"):
        sample = ident["sample"].get("slots") or []
        lines.append(f"人物一致性参照：{ident['sample'].get('note')}"
                     + (f"（第 {'、'.join(map(str, sample[:12]))} 帧）" if sample else "（没有参照帧，人物一致性没法查）"))
    lines.append(report["note"])
    return "\n".join(lines)
