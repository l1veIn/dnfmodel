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


def original(design, data, log=None):
    """({slot: measurement}, info). From the client's layers when possible, else from the reference composite pictures."""
    _, tracks = _kit()
    try:
        os.environ["PATCH_ID"] = design
        from kit import source
        from kit.config import P
        from dnf_paths import require_game
        if P is None or P.id != design:
            raise RuntimeError("kit loaded for another project")
        rows, info = tracks.original_tracks(P, source, require_game(), env.WORK / "kb" / "motion", log=log)
        info["source"] = "layers"
        return rows, info
    except BaseException as exc:  # noqa: BLE001 - no client (or no kit): measure the composites instead, and say so
        if isinstance(exc, KeyboardInterrupt):
            raise
        why = str(exc) or type(exc).__name__
    ref = env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames"
    rows = {}
    for path in sorted(ref.glob("[0-9][0-9][0-9][0-9].png")):
        rows[int(path.stem)] = None  # filled per group (relative head and torso need the group's first frame)
    return rows, dict(source="composite", reason=why, path=str(ref))


def _composite_group(design, data, slots):
    _, tracks = _kit()
    ref = env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames"
    images = [Image.open(ref / f"{s:04d}.png") for s in slots if (ref / f"{s:04d}.png").is_file()]
    if len(images) != len(slots):
        return None
    return tracks.image_track(images)


def _layer_rows(rows, slots):
    """Original layer measurements of one group as relative head and torso offsets from its first frame, like image_track."""
    out = []
    first = rows[slots[0]]
    for s in slots:
        m = rows[s]
        rel = lambda key: None if m.get(key) is None or first.get(key) is None else [m[key][0] - first[key][0], m[key][1] - first[key][1]]  # noqa: E731
        out.append(dict(box=m.get("box"), feet=m.get("feet") or [], bottom=m.get("shoe_bottom"), head=rel("face"),
                        torso=rel("torso"), face=m.get("face"), torso_abs=m.get("torso"), source=m.get("source")))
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


def analyse(pid, actions=(), write=True, log=None):
    """The motion report of these actions (all drawn ones by default). Writes design/<id>/motion/ unless write=False."""
    row, design, data = _design(pid)
    motion, tracks = _kit()
    rules = motion.load_rules()
    groups = plans.clips(design)
    if actions:
        missing = [a for a in actions if a not in groups]
        if missing:
            raise UserError(f"没有动作“{'、'.join(missing)}”。可选：" + "、".join(groups))
        groups = {a: groups[a] for a in actions}
    native = out_dir(design, data) / "native_frames"
    have = plans.drawn(design, data)
    orig_rows, orig_info = original(design, data, log)
    points = read_json(folder(design) / "points.json", {}) or {}
    ref = env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames"
    reviews = _reviews(design)
    equipment = ((data.get("weapon") or {}).get("kind"))
    results, findings = [], []
    for name, slots in groups.items():
        rule = motion.rules_for(name, data, rules)
        drawn = [s for s in slots if s in have]
        entry = dict(action=name, family=rule["family"], loop=rule["loop"], loop_source=rule["loop_source"],
                     frames=[s + 1 for s in slots], drawn=len(drawn), source=rule["source"], class_gap=rule["gap"],
                     sequence=dict(slots=slots, order="资源槽顺序（推断：没有读到 ANI 播放序列）",
                                   durations=[(data.get("review_frames") or {}).get(str(s), {}).get("delay_ms") for s in slots]),
                     checks={}, findings=[])
        if len(drawn) < len(slots):
            entry["checks"] = {c: "no_data" for c in rule["checks"]}
            entry["state"] = "not_drawn" if not drawn else "partial"
            results.append(entry)
            continue
        if orig_info["source"] == "layers":
            orig = _layer_rows(orig_rows, slots)
        else:
            orig = _composite_group(design, data, slots)
            if orig is None:
                entry["checks"] = {c: "no_data" for c in rule["checks"]}
                entry["state"] = "no_original"
                results.append(entry)
                continue
        new_images = [Image.open(native / f"{s:04d}.png").convert("RGBA") for s in slots]
        marks = {k: points[str(s)] for k, s in enumerate(slots) if str(s) in points}
        if orig_info["source"] == "layers":
            priors = dict(head=[orig_rows[s].get("face") for s in slots], torso=[orig_rows[s].get("torso") for s in slots])
        else:
            priors = dict(head=[r.get("head_at") for r in orig], torso=[r.get("torso_at") for r in orig])
        new = tracks.image_track(new_images, marks, priors)
        frames_text = [slots[0] + 1, slots[-1] + 1]
        found, states = check_group(name, slots, orig, new, rule, frames_text)
        shas = {str(s): _sha(native / f"{s:04d}.png") for s in slots}
        for k, f in enumerate(found):
            f["id"] = f"{name}:{f['check']}:{'-'.join(map(str, f['frames']))}:{k}"
            r = reviews.get(f["id"])
            f["status"] = "open"
            if r and all(shas.get(str(fr - 1)) == r["frames_sha"].get(str(fr - 1)) for fr in range(f["frames"][0], f["frames"][-1] + 1)
                         if str(fr - 1) in shas):
                f["status"] = {"ok": "agent_ok", "redraw": "agent_redraw"}[r["verdict"]]
                f["review_note"] = r["note"]
        if found and write:
            orig_images = [Image.open(ref / f"{s:04d}.png").convert("RGBA") for s in slots]
            ev = _evidence(folder(design) / "evidence" / f"{slots[0] + 1:04d}_{len(slots)}.png", slots, orig_images, new_images,
                           orig, new)
            for f in found:
                f["evidence"] = env.rel(ev) if ev else None
        entry.update(checks=states, findings=found, frames_sha=shas,
                     state="flag" if any(f["status"] in ("open", "agent_redraw") for f in found) else
                     "no_data" if any(v == "no_data" for v in states.values()) else "pass",
                     head_source=(new[0].get("source") or {}).get("head"), original_source=orig_info["source"],
                     rule=dict(prompt=rule["prompt"], known=rule["known"], inferred=rule["inferred"], review=rule["review"]))
        findings += found
        results.append(entry)
    report = dict(schema=1, project=row["id"], design=design, t=now(), analysis=ANALYSIS, rules_version=rules["version"],
                  clips_sha=clips_sha(design), equipment=equipment, original=orig_info, groups=results,
                  findings=len(findings), open=sum(f["status"] == "open" for f in findings),
                  problems=sum(f["status"] == "open" and f["severity"] == "problem" for f in findings),
                  summary=dict(checked=sum(g.get("state") in ("pass", "flag", "no_data") for g in results),
                               flagged=[g["action"] for g in results if g.get("state") == "flag"],
                               passed=[g["action"] for g in results if g.get("state") == "pass"],
                               no_data=[g["action"] for g in results if g.get("state") == "no_data"],
                               not_drawn=[g["action"] for g in results if g.get("state") in ("not_drawn", "partial")]),
                  note="程序只量位置和节奏：脸层、上衣层、鞋层（原版）和画稿的头、躯干、脚。看不出拳头是否握住、遮挡对不对、"
                       "表情和服装是否一致，这些由 Agent 看证据图判断。没数据的检查记为 no_data，不算通过。阈值是试验建议。")
    if write:
        target = folder(design)
        target.mkdir(parents=True, exist_ok=True)
        if not actions:
            write_json(target / "report.json", report)
        else:  # a partial run updates only its groups in the saved report
            old = read_json(target / "report.json", {}) or {}
            keep = [g for g in old.get("groups", []) if g["action"] not in groups]
            merged = dict(report, groups=keep + results)
            write_json(target / "report.json", merged)
        (target / "report.md").write_text(as_text(report), "utf-8", newline="\n")
    return report


def current_state(design, data=None):
    """{action: pass | flag | no_data | stale | unchecked} from the saved report, bound to the current frames, groups and rules."""
    data = data if data is not None else (patch_data(design) or {})
    report = read_json(folder(design) / "report.json", {}) or {}
    native = out_dir(design, data) / "native_frames" if data else None
    out = {}
    if not report or not native:
        return {name: "unchecked" for name in plans.clips(design)}
    motion, _ = _kit()
    rules_version = motion.load_rules()["version"]
    same_clips = report.get("clips_sha") == clips_sha(design)
    groups = {g["action"]: g for g in report.get("groups", [])}
    for name, slots in plans.clips(design).items():
        g = groups.get(name)
        if not g or g.get("state") not in ("pass", "flag", "no_data"):
            out[name] = "unchecked"
        elif not same_clips or report.get("rules_version") != rules_version or \
                any(_sha(native / f"{s:04d}.png") != (g.get("frames_sha") or {}).get(str(s)) for s in slots):
            out[name] = "stale"
        else:
            out[name] = g["state"]
    return out


def review(pid, finding, verdict, note):
    """The agent looked at the evidence of one finding: ok (the measurement was misleading) or redraw. Bound to the pixels."""
    row, design, data = _design(pid)
    if verdict not in ("ok", "redraw"):
        raise UserError("--verdict 只能是 ok（看过，没问题）或 redraw（要重画）。")
    if not (note or "").strip():
        raise UserError("要写一句看到了什么，例如 --note \"证据图里脚跟抬起是原版就有的，不是漂移\"。")
    report = read_json(folder(design) / "report.json", {}) or {}
    hit = next((f for g in report.get("groups", []) for f in g.get("findings", []) if f["id"] == finding), None)
    if not hit:
        raise UserError(f"报告里没有 {finding}。先运行 dnfmodel motion {row['id']}，用报告里的 id。")
    group = next(g for g in report["groups"] if any(f["id"] == finding for f in g.get("findings", [])))
    reviews = _reviews(design)
    reviews[finding] = dict(verdict=verdict, note=note.strip(), t=now(), frames_sha=group.get("frames_sha", {}))
    write_json(folder(design) / "reviews.json", reviews)
    return dict(project=row["id"], finding=finding, verdict=verdict)


def set_points(pid, text):
    """Key points the agent read off new frames, world coordinates: '9:head=250,283;feet=232,385|257,380' (one frame per
    --points; several with ' / '). Used instead of the picture estimates, marked as the agent's."""
    row, design, data = _design(pid)
    points = read_json(folder(design) / "points.json", {}) or {}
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
            points[str(int(slot))] = entry
        except ValueError:
            raise UserError(f"看不懂“{part}”。格式：文件序号:head=x,y;feet=x,y|x,y，多帧用 / 隔开。") from None
    folder(design).mkdir(parents=True, exist_ok=True)
    write_json(folder(design) / "points.json", points)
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
    lines = [f"动作检查（{report['project']}，原版来自{'客户端图层' if report['original']['source'] == 'layers' else '参考合成图（没有客户端，置信度低）'}）"]
    s = report["summary"]
    lines.append(f"通过 {len(s['passed'])} 组，有发现 {len(s['flagged'])} 组（其中要处理的问题 {report.get('problems', 0)} 条，"
                 f"其余是待看图确认的线索），缺数据 {len(s['no_data'])} 组，未画完 {len(s['not_drawn'])} 组。")
    for g in report["groups"]:
        for f in g.get("findings", []):
            frames = f["frames"]
            where = f"第 {frames[0]}–{frames[-1]} 帧" if len(frames) == 2 and frames[1] - frames[0] > 1 else "第 " + "、".join(map(str, frames)) + " 帧"
            mark = {"open": "", "agent_ok": "（Agent 看过：没问题）", "agent_redraw": "（Agent 看过：要重画）"}[f["status"]]
            kind = "问题" if f["severity"] == "problem" else "线索"
            lines.append(f"- {kind}：{g['action']} {where}［{f['check']}，置信度 {f['confidence']}］{mark}\n  预期：{f['expected']}\n  实际：{f['actual']}\n"
                         f"  建议：{f['suggestion']}" + (f"\n  看：{f['evidence']}" if f.get("evidence") else "") + f"\n  id：{f['id']}")
    lines.append(report["note"])
    return "\n".join(lines)
