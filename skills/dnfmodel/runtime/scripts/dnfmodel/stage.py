"""Production stages of a character, shared by plan, status, resume, the workbench and export.

    dnfmodel stage <project> [--json]                          phase, the four levels of every action group, next batches
    dnfmodel stage <project> --agent-ok 走路 --note "..."        the agent looked at a whole group (bound to its pixels)
    dnfmodel stage <project> --agent-redraw 走路 --note "..."    the agent looked and the group needs a redraw
    dnfmodel stage <project> --attempt 走路 --frames 12,13 --check support --score 0.6 --candidate a.png [--fixed]
    dnfmodel stage <project> --resolve KEY | --more-tries KEY --note "玩家说再试一次"
    dnfmodel stage <project> --ask paid|auth|scope --note "..." | --answer N --note "..."

Phases (the player never needs these names; status turns them into plain next steps):

- phase1a  the pilot: casual idle and run (plan.pilot), shown armed next to the original. The player approves it.
- phase1b  after the player said "满意继续全套" (brief scope.after_pilot=full): battle idle, walk and the normal jump, plus
           other idle/run loops of the class. The agent checks and repairs them itself, then shows them to the player once.
- phase2   every other action, in batches by pose (standing, low, lying never share a row), phase (wind-up, charge, hold
           and landing first) and hold time; fast transitions last.
- stopped  the player only wanted the pilot. await_scope: pilot approved, nobody has said whether the full set follows.
- final / done: every group drawn and checked, waiting for the player's look at the whole set / exported since.

Every action group has four levels, recorded apart and each bound to the frames' pixels (plan.frame_sha):

- drawn    all frames of the group exist;
- machine  program checks ran on these pixels: grip check reports (output/<out>/qa/grip/*/report.json, bound to the frame
           sha the first time a report newer than the frame is seen) and the motion review (motion.current_state);
- agent    the agent looked: `stage --agent-ok`, or every motion finding reviewed (motion --review) and every grip frame
           to look at recorded (sheet check --grip-ok / anchors);
- player   the player's approval (plan.approve_pilot / approve_actions).

A changed frame voids only the levels of its own group. Records are kept as history: a restore that brings back the very
pixels a record was made on makes that record count again. design/<id>/stage.json survives restores (history.KEEP_LOGS).

Automatic repairs: one place (action + frames + check) is retried by the agent at most twice. Every attempt keeps its
candidate (copied to design/<id>/stage_candidates/) and score; the best is kept, and what two attempts did not solve is
collected for the player to look at once. More tries, paid services or a larger scope are separate player decisions.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import statistics
from pathlib import Path

from .common import UserError, env, now, out_dir, patch_data, read_json, read_jsonl, resolve_project, write_json
from . import plan as plans

SCHEMA = 1
MAX_AUTO = 2            # automatic repair attempts per place before the player looks
HISTORY = 6             # earlier records kept per group / frame
PHASE1B_FAMILIES = ("battle_idle", "walk", "jump")
CORE_LOOPS = ("idle", "run")
KEY_PHASE = re.compile("起手|准备|预备|蓄力|蓄|定格|落地|着地|收招|收刀|收势|收|架势|举")
PHASES = ("setup", "phase1a", "await_scope", "stopped", "phase1b", "phase2", "final", "done")
PHASE_TEXT = {
    "setup": "还没建立职业工程",
    "phase1a": "第一步：小样（待机和跑步）",
    "await_scope": "小样已确认，等玩家决定要不要做全套",
    "stopped": "玩家只要小样，停在这里（随时可以接着做全套）",
    "phase1b": "第二步：常用动作（战斗待机、走路、跳跃）",
    "phase2": "第三步：其余动作，分批画",
    "final": "全部画完并自查过，等玩家看全套",
    "done": "已导出最新版本",
}
NO_CLIPS_TEXT = "没有动作分段，无法检查"
NO_CLIPS = ("这个工程没有动作分段（design/<工程>/clips.json），程序没法按动作分组检查，也不能算“画完并自查过”。"
            "先看原版总图整理 clips.json（每个原始帧位恰好出现一次），再跑动作检查和握点检查。")
FAMILY_TEXT = {"battle_idle": "战斗待机", "walk": "走路", "jump": "普通跳跃"}


# ---------------------------------------------------------------- the record


def path_of(design):
    return env.DESIGN / design / "stage.json"


def candidates_dir(design):
    return env.DESIGN / design / "stage_candidates"


def load(design):
    data = read_json(path_of(design), {}) or {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("schema", SCHEMA)
    return _migrate(data)


SHAPES = {"repairs": dict, "agent": dict, "grip": dict}


def _migrate(record):
    """Records written by older versions: parts of the wrong shape are set aside (kept under "unreadable"), and repair
    places keyed by an older spelling of the check ("跑步|10|握持") are merged into today's key, attempts and all, so "at
    most two automatic tries per place" survives an upgrade."""
    for key, kind in SHAPES.items():
        if key in record and not isinstance(record[key], kind):
            record.setdefault("unreadable", {})[key] = record.pop(key)
    grip = record.get("grip") or {}
    for slot, rows in list(grip.items()):
        if not isinstance(rows, list):
            grip.pop(slot)
            continue
        grip[slot] = [o for o in rows if isinstance(o, dict) and {"sha", "weapon", "report_mtime"} <= set(o)]
    repairs = record.get("repairs") or {}
    for old_key, r in list(repairs.items()):
        if not isinstance(r, dict) or not isinstance(r.get("attempts", []), list):
            record.setdefault("unreadable", {}).setdefault("repairs", {})[old_key] = repairs.pop(old_key)
            continue
        parts = old_key.split("|")
        if len(parts) != 3:
            continue
        check = normalize_check(r.get("check") or parts[2])
        new_key = "|".join(parts[:2] + [check])
        if new_key == old_key:
            continue
        r = repairs.pop(old_key)
        into = repairs.get(new_key)
        if into is None:
            repairs[new_key] = dict(r, key=new_key, check=check)
            continue
        attempts = sorted((into.get("attempts") or []) + (r.get("attempts") or []), key=lambda a: str(a.get("t", "")))
        for n, a in enumerate(attempts, 1):
            a["n"] = n
        into.update(attempts=attempts, extra=max(int(into.get("extra", 0)), int(r.get("extra", 0))))
        if "escalated" in (into.get("status"), r.get("status")):
            into["status"] = "escalated"
        if attempts and all("score" in a for a in attempts):
            into["best"] = max(attempts, key=lambda a: (a["score"], a["n"]))["n"]
    for r in repairs.values():
        tries = r.get("attempts") or []
        if tries and r.get("best") is None and all(isinstance(a, dict) and "score" in a and "n" in a for a in tries):
            r["best"] = max(tries, key=lambda a: (a["score"], a["n"]))["n"]
    return record


def save(design, record):
    record.update(schema=SCHEMA, updated=now())
    write_json(path_of(design), record)
    return record


def _save_observations(design, record):
    """Save what a read (summary, restore) learned - grip observations and the pose cache - into the record as it is on
    disk now, so a summary running beside a command that records something never writes back an older record."""
    with plans.locked(path_of(design)):
        fresh = load(design)
        grip = fresh.setdefault("grip", {})
        for slot, rows in (record.get("grip") or {}).items():
            have = grip.setdefault(slot, [])
            known = {(o["sha"], o["weapon"], o["report_mtime"]) for o in have}
            have[:0] = [o for o in rows if (o["sha"], o["weapon"], o["report_mtime"]) not in known]
            del have[HISTORY * 2:]
        if record.get("poses"):
            fresh["poses"] = record["poses"]
        save(design, fresh)


# ---------------------------------------------------------------- what the project has


def _kit_motion():
    from .motion import _kit
    return _kit()[0]


def _clip_names(design):
    """{action: [clip names]}: the clip names keep words like 起手 or 落地 that the action name may not have."""
    data = read_json(env.DESIGN / design / "clips.json", {}) or {}
    out = {}
    for clip in data.get("clips", []):
        if isinstance(clip, dict):
            out.setdefault(clip.get("action") or clip.get("name") or "", []).append(clip.get("name") or "")
    return out


def scope(design):
    """What follows the pilot and who said so: dict(after=full|stop|ask, by=player|recommended|unknown).

    scope.after_pilot is the answer; a player who chose the full or deluxe preset has said "the full set" as well."""
    from . import brief as briefs
    try:
        brief = briefs.load(design)
    except Exception:  # noqa: BLE001 - legacy project: nobody decided anything
        return dict(after="ask", by="unknown", brief=False)
    answers = brief.get("answers") or {}
    item = answers.get("scope.after_pilot") or {}
    if item:
        return dict(after=item.get("value") or "ask", by="player" if item.get("source") == "user" else "recommended", brief=True)
    preset = answers.get("scope.preset") or {}
    if preset.get("value") in ("full", "deluxe"):
        return dict(after="full", by="player" if preset.get("source") == "user" else "recommended", brief=True)
    return dict(after="ask", by="unknown", brief=True)


def _shas(design, data, slots):
    return {s: plans.frame_sha(design, data, s) for s in slots}


def _frames_text(slots):
    """Player frame numbers (from 1) as short ranges: 5–9、43–49."""
    nums = sorted(s + 1 for s in slots)
    parts, start = [], None
    for k, n in enumerate(nums):
        if start is None:
            start = n
        if k + 1 == len(nums) or nums[k + 1] != n + 1:
            parts.append(f"{start}–{n}" if n > start else f"{n}")
            start = None
    return "、".join(parts)


# ---------------------------------------------------------------- machine level: grip reports bound to pixels


def _grip_reports(out):
    rows = []
    for path in sorted((out / "qa" / "grip").glob("*/report.json")) if out else []:
        try:
            report = read_json(path)
        except (OSError, ValueError, UserError):
            continue
        rows.append((path.parent.name, path.stat().st_mtime, report))
    return rows


def observe(design, data=None, record=None):
    """Bind grip check results to the pixels they were made on. A report counts for a frame only if it is newer than the
    frame file and newer than the last restore (a restored frame keeps its old file time). Returns True if anything new."""
    data = data if data is not None else (patch_data(design) or {})
    out = out_dir(design, data) if data else None
    if not out:
        return False
    record = record if record is not None else load(design)
    after = float(record.get("restored_at_epoch") or 0)
    grip = record.setdefault("grip", {})
    changed = False
    native = out / "native_frames"
    for weapon, mtime, report in _grip_reports(out):
        if mtime <= after and not any(r.get("frame_sha") for r in report.get("rows", [])[:1]):
            continue
        for row in report.get("rows", []):
            slot = row.get("slot")
            if slot is None:
                continue
            path = native / f"{int(slot):04d}.png"
            if row.get("frame_sha"):  # the report says which pixels it checked: no guessing from file times
                sha = row["frame_sha"]
            elif not path.is_file() or path.stat().st_mtime > mtime:
                continue
            else:
                sha = plans.frame_sha(design, data, slot)
            flagged = any((e or {}).get("notes") for e in (row.get("equipment") or {}).values())
            manual = row.get("origin") in ("special", "unknown") or len(row.get("points") or []) > 1
            # Is the weapon there in the original at all (grip_check measures its layer)? An explicit "holds nothing" with
            # the weapon in the air is a throw or a drop, looked at frame by frame; without it the hold does not apply.
            gear = any(((e or {}).get("original") or {}).get("visible") for e in (row.get("equipment") or {}).values())
            seen = grip.setdefault(str(slot), [])
            hit = next((o for o in seen if o["sha"] == sha and o["weapon"] == weapon and o["report_mtime"] == mtime), None)
            if hit:
                if "gear" not in hit:  # recorded before this field: the same report says it
                    hit.update(gear=gear, origin=row.get("origin"))
                    changed = True
                continue
            seen.insert(0, dict(sha=sha, weapon=weapon, flagged=flagged, manual=manual, gear=gear, origin=row.get("origin"),
                                report_mtime=mtime, t=now()))
            del seen[HISTORY * 2:]
            changed = True
    return changed


def _grip_applies(data, slots, record, reports):
    hints = data.get("review_frames") or {}
    if any(k in (hints.get(str(s)) or {}) for s in slots for k in ("grip", "grip_candidates", "no_grip")):
        return True
    return reports or any(str(s) in (record.get("grip") or {}) for s in slots)


def _grip_kind(data, slot):
    """set | none | unknown: what patch.json says the original holds in this frame (kit/grips.py, read the one way)."""
    meta = (data.get("review_frames") or {}).get(str(slot))
    try:
        from kit import grips
        return grips.parse(meta)["kind"]
    except ImportError:  # no kit (a stripped install): read the same fields directly
        meta = meta or {}
        if meta.get("no_grip") or ("grip" in meta and not meta.get("grip")):
            return "none"
        return "set" if meta.get("grip") or meta.get("grip_candidates") else "unknown"


def _grip_group(design, data, slots, shas, record, reports):
    """pass | flag | manual | unchecked | n/a for one drawn group, with the frames behind it.

    Four kinds of frames are kept apart: grip points to look at; "unknown" (nobody recorded what the original holds: a
    manual frame whose next step is `sheet targets`); explicitly holding nothing (`sheet targets --none`, or the reference's
    no-grip poses) with no weapon in the original - the hold does not apply ("none"), the group look still does; and
    explicitly nothing while the original's weapon is in the air (a throw, a drop) - looked at frame by frame (manual).
    A covered hand (hidden) is recorded by the agent's look, see _group."""
    if not _grip_applies(data, slots, record, reports):
        return "n/a", {}
    seen = record.get("grip") or {}
    flagged, manual, unchecked, none = [], [], [], []
    for s in slots:
        obs = [o for o in seen.get(str(s), []) if o["sha"] == shas.get(s)]
        if not obs:
            unchecked.append(s)
            continue
        latest = {}
        for o in obs:  # newest first: one result per equipment folder
            latest.setdefault(o["weapon"], o)
        if any(o["flagged"] for o in latest.values()):
            flagged.append(s)
        elif _grip_kind(data, s) == "none":
            (manual if any(o.get("gear", True) for o in latest.values()) else none).append(s)
        elif any(o["manual"] for o in latest.values()):
            manual.append(s)
    frames = dict(flagged=flagged, manual=manual, unchecked=unchecked, none=none)
    if none and len(none) == len(slots):
        return "n/a", frames
    state = "unchecked" if unchecked else "flag" if flagged else "manual" if manual else "pass"
    return state, frames


# ---------------------------------------------------------------- agent level


def _valid(records, shas, slots):
    """The newest record made on exactly these pixels, else None."""
    for r in records or []:
        frames = r.get("frames") or {}
        if all(frames.get(str(s)) == shas.get(s) and shas.get(s) for s in slots):
            return r
    return None


def _motion_findings(report, name, reviews=None, shas=None):
    """Findings of one action (its group and the identity checks), each with its status on the current pixels: the saved
    report is only rewritten by the next motion run, so an agent review given since (motion --review) is applied here."""
    g = next((g for g in report.get("groups", []) if g.get("action") == name), None)
    rows = list((g or {}).get("findings", []))
    rows += [f for f in ((report.get("identity") or {}).get("findings") or []) if f.get("action") == name]
    out = []
    for f in rows:
        f = dict(f)
        r = (reviews or {}).get(f.get("id"))
        frames = [fr - 1 for fr in range(min(f.get("frames") or [0]), max(f.get("frames") or [0]) + 1)]
        bound = (r or {}).get("frames_sha") or {}
        # every frame the review was bound to (the group, or for consistency findings every measured frame) as it is now
        keys = {str(s) for s in frames} | set(bound)
        if r and frames and all((shas or {}).get(int(k)) == bound.get(k) for k in keys if (shas or {}).get(int(k))):
            f["status"] = {"ok": "agent_ok", "redraw": "agent_redraw"}.get(r.get("verdict"), f.get("status"))
        out.append(f)
    return out


def _report_points(design, data, slot):
    try:
        from .sheet import _report_points as points
        return points(design, data, slot)
    except Exception:  # noqa: BLE001 - only decides which next step to name
        return []


def _slots_text(slots):
    """File numbers (from 0) as short ranges for a command line: 9-16,20."""
    return _frames_text([s - 1 for s in slots]).replace("、", ",").replace("–", "-")


def _grip_looked(design, data, slot, review):
    """Someone looked at this frame's hold on the current pixels (a covered hand counts as looked at, not as passed)."""
    st = plans.grip_state(design, data, slot, review)
    return bool(st) and st["state"] in ("looked", "anchored", "hidden")


# ---------------------------------------------------------------- poses of the original (for batching)


def _poses(design, data, record):
    """{slot: [height, width]} of the original reference frames, cached in stage.json by folder signature."""
    ref = env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames"
    files = sorted(ref.glob("[0-9][0-9][0-9][0-9].png")) if ref.is_dir() else []
    if not files:
        return {}, False
    sig = f"{len(files)}:{max(p.stat().st_mtime_ns for p in files)}"
    cache = record.get("poses") or {}
    if cache.get("sig") == sig:
        return {int(k): v for k, v in cache["frames"].items()}, False
    from PIL import Image
    frames = {}
    for p in files:
        with Image.open(p) as im:
            box = im.convert("RGBA").getchannel("A").getbbox()
        if box:
            frames[int(p.stem)] = [box[3] - box[1], box[2] - box[0]]
    record["poses"] = dict(sig=sig, frames={str(k): v for k, v in frames.items()})
    return frames, True


def _pose_kind(hw, standing):
    h, w = hw
    if w >= 1.25 * h:
        return "lying"
    if standing and h < 0.72 * standing:
        return "low"
    return "stand"


POSE_TEXT = {"stand": "站姿", "low": "低姿（蹲、伏、矮身）", "lying": "横向舒展（躺倒、扑出）", "mixed": "一组里高矮或站躺不同，按行分开",
             "unknown": "缺原版参考图，没法按姿势分"}


# ---------------------------------------------------------------- the summary


def _context(design, data):
    kmotion = _kit_motion()
    rules = kmotion.load_rules()
    groups = plans.clips(design)
    have = plans.drawn(design, data)
    shas = {s: plans.frame_sha(design, data, s) for s in have}
    families = {}
    for name in groups:
        r = kmotion.rules_for(name, data, rules)
        families[name] = dict(family=r["family"], label=r["family_label"], gap=r["gap"],
                              tier=kmotion.review_for(name, data.get("motion_review")).get("tier"))
    return groups, have, shas, families


def _phase_groups(design, data, groups, families, pilot):
    """(pilot groups, phase1b groups, phase2 groups, gaps)."""
    p1a = [a for a in pilot["actions"] if a in groups]
    if not p1a and pilot["slots"]:
        want = set(pilot["slots"])
        p1a = [a for a, s in groups.items() if want & set(s)]
    rest = [a for a in groups if a not in p1a]
    p1b = [a for a in rest if families[a]["family"] in PHASE1B_FAMILIES]
    p1b += [a for a in rest if families[a]["family"] in CORE_LOOPS and a not in p1b]
    order = {f: k for k, f in enumerate(PHASE1B_FAMILIES + CORE_LOOPS)}
    p1b.sort(key=lambda a: (order[families[a]["family"]], list(groups).index(a)))
    p2 = [a for a in rest if a not in p1b]
    gaps = []
    for fam in PHASE1B_FAMILIES:
        if not any(families[a]["family"] == fam for a in groups):
            gaps.append(f"没找到{FAMILY_TEXT[fam]}这一组：按动作名认不出来（这个职业可能没有单独的这一组，或 clips.json 里还叫“待辨认”）。"
                        "看原版总图确认后在 clips.json 改名，或在 patch.json motion_rules 里给那一组写 family。")
    if not any(families[a]["family"] == "idle" for a in groups):
        gaps.append("没找到休闲待机这一组：小样用的是推断的帧，先看原版总图确认。")
    if not any(families[a]["family"] == "run" for a in groups):
        gaps.append("没找到跑步这一组：小样用的是推断的帧，先看原版总图确认。")
    unnamed = [a for a in groups if a.startswith("待辨认")]
    if unnamed:
        gaps.append(f"还有 {len(unnamed)} 组动作没命名（待辨认），按名字认不出种类，先看原版总图整理 clips.json。")
    if families and next(iter(families.values()))["gap"]:
        gaps.append(next(iter(families.values()))["gap"])
    return p1a, p1b, p2, gaps


def _group(design, data, name, slots, phase, ctx):
    have, shas, families, record, motion_state, report, review, reports, approvals, again, reviews, unverified_all, hidden_all = ctx
    fam = families[name]
    got = [s for s in slots if s in have]
    g = dict(action=name, family=fam["family"], family_label=fam["label"], phase=phase, slots=list(slots),
             frames=[s + 1 for s in slots], frames_text=_frames_text(slots))
    complete = len(got) == len(slots) and bool(slots)
    g["drawn"] = dict(state="complete" if complete else "partial" if got else "none", have=len(got), total=len(slots),
                      missing=[s + 1 for s in slots if s not in have])
    # player level: independent of the others, kept even when frames are missing
    pstate = approvals.get(name)
    if name in again:
        g["player"] = dict(state="asked_again", text="按要求重画过，要请玩家再看一遍")
    elif pstate == "current":
        g["player"] = dict(state="approved", text="玩家已确认")
    elif pstate == "changed":
        g["player"] = dict(state="changed", text="画面和玩家确认时不同，要请玩家再看一遍")
    elif pstate == "unrecorded":
        g["player"] = dict(state="unrecorded", text=plans.UNRECORDED_TEXT)
    elif pstate == "missing":
        g["player"] = dict(state="missing", text="玩家确认过的帧现在缺了，重画后再请玩家看")
    else:
        g["player"] = dict(state="none", text="玩家还没看过")
    g["grip_hidden"] = [s + 1 for s in slots if s in hidden_all]
    if not complete:
        g["machine"] = dict(state="not_drawn", motion=None, grip=None, text="帧还没画齐")
        g["agent"] = dict(state="not_drawn", text="帧还没画齐", pending=[])
        g["done"] = False
        return g
    mstate = motion_state.get(name, "unchecked")
    gstate, gframes = _grip_group(design, data, slots, shas, record, reports)
    if g["grip_hidden"] and gstate in ("pass", "manual", "n/a"):
        gstate = "hidden"  # a covered hand: looked at, never a passed hold
    if mstate in ("unchecked", "stale") or gstate == "unchecked":
        todo = []
        if mstate in ("unchecked", "stale"):
            todo.append("动作检查" + ("（画面改过）" if mstate == "stale" else ""))
        if gstate == "unchecked":
            todo.append("握点检查")
        machine = dict(state="todo", text="要跑" + "和".join(todo))
    elif mstate == "flag" or gstate == "flag":
        machine = dict(state="flag", text="程序检查有发现，要看图")
    elif mstate == "no_data":
        machine = dict(state="no_data", text="缺原版数据，程序量不出来，要看图判断")
    elif gstate == "hidden":
        machine = dict(state="hidden", text=f"第 {_frames_text([f - 1 for f in g['grip_hidden']])} 帧的手被挡住，看不到握持："
                                            "Agent 看过，但不算核对通过")
    else:
        machine = dict(state="pass", text="程序检查通过" + ("（有要人看的特殊握点帧）" if gstate == "manual" else ""))
    if mstate == "no_data":
        mg = next((r for r in (report or {}).get("groups", []) if r.get("action") == name), None) or {}
        if mg.get("missing_original"):
            from .motion import missing_original_text
            machine["text"] += "；" + missing_original_text(design, mg["missing_original"])
    machine.update(motion=mstate, grip=gstate, grip_frames={k: [s + 1 for s in v] for k, v in gframes.items()})
    g["machine"] = machine
    # agent level
    group_shas = {s: shas.get(s) for s in slots}
    own = _valid((record.get("agent") or {}).get(name), group_shas, slots)
    findings = _motion_findings(report, name, reviews, shas) if mstate in ("pass", "flag", "no_data") else []
    open_f = [f for f in findings if f.get("status") == "open"]
    redraw_f = [f for f in findings if f.get("status") == "agent_redraw"]
    look = sorted(set(gframes.get("flagged", [])) | set(gframes.get("manual", [])))
    unlooked = [s for s in look if not _grip_looked(design, data, s, review)]
    # explicitly holding nothing: an unverified fist record from an earlier import says nothing (there is no fist to check)
    unverified = [s for s in slots if s in unverified_all and _grip_kind(data, s) != "none"]
    pending = []
    if open_f:
        pending.append(f"{len(open_f)} 条动作检查发现没看（dnfmodel motion 报告里的证据图，看完用 motion --review）")
    grip_todo = sorted(set(unlooked) | set(unverified))
    # Frames nobody can confirm yet: no grip point anywhere (patch.json says nothing, the report measured none). Asking for
    # --grip-ok there loops (sheet check refuses a frame without a point): the next step is to say what the original holds.
    untargeted = [s for s in grip_todo if _grip_kind(data, s) == "unknown" and not _report_points(design, data, s)]
    lookable = [s for s in grip_todo if s not in untargeted]
    if lookable:
        pending.append(f"第 {_frames_text(lookable)} 帧的握持没人看过（看带装备的检查图后记下：dnfmodel sheet check {design} "
                       f"--frames {_frames_text(lookable).replace('、', ',').replace('–', '-')} --grip-ok --hand both --note \"看到了什么\"；"
                       "拳头不在握把上就用 --anchors 重导）")
    if untargeted:
        pending.append(f"第 {_frames_text(untargeted)} 帧没有登记原版握点，还不能确认握持。先看原版这几帧："
                       f"手里没拿武器就 dnfmodel sheet targets {design} --none {_slots_text(untargeted)}（握持记为不适用，整组仍要看）；"
                       f"拿着就 --set <文件序号>:x,y 登记世界坐标；有游戏客户端可先 --detect")
    if (own and own.get("verdict") == "redraw") or redraw_f:
        agent = dict(state="redraw", text="Agent 看过，要重画：" + ((own or {}).get("note") or (redraw_f[0].get("review_note") if redraw_f else "")))
    elif machine["state"] == "todo":
        agent = dict(state="waiting", text="先跑程序检查，再看图")
    elif pending:
        agent = dict(state="todo", text="还有要看的地方")
    elif own:
        agent = dict(state="ok", text="Agent 看过整组：" + (own.get("note") or ""), source="record", t=own.get("t"))
    elif findings and all(f.get("status") == "agent_ok" for f in findings):
        agent = dict(state="ok", text="Agent 看过每条检查发现的证据图，没问题", source="motion_reviews")
    else:
        agent = dict(state="todo", text="Agent 还没看过这一组（看带装备对照后 dnfmodel stage --agent-ok 记下）")
    agent["pending"] = pending
    agent["grip_todo"] = [s + 1 for s in grip_todo]
    g["agent"] = agent
    g["done"] = agent["state"] == "ok"
    return g


def _ctx(design, data, record, have, shas, families):
    try:
        from . import motion
        motion_state = motion.current_state(design, data)
        report = read_json(motion.folder(design) / "report.json", {}) or {}
        reviews = read_json(motion.folder(design) / "reviews.json", {}) or {}
    except Exception:  # noqa: BLE001 - the stage view must show even if the motion review cannot load
        motion_state, report, reviews = {}, {}, {}
    approvals = plans.approval_states(design, data)
    again = set(plans.reapproval_pending(design, data))
    out = out_dir(design, data)
    reports = bool(out) and any((out / "qa" / "grip").glob("*/report.json"))
    unverified_all = set(plans.unverified_grips(design, data))
    hidden_all = set(plans.hidden_grips(design, data))
    return (have, shas, families, record, motion_state, report, plans.grip_review(design), reports, approvals, again, reviews,
            unverified_all, hidden_all)


def frames_digest(design, data=None):
    """One fingerprint of every drawn frame as exported (plan.frame_sha of each, workbench edits included): what an export
    record names, so "exported the latest version" compares pixels, not file times (a restore keeps old file times)."""
    data = data if data is not None else (patch_data(design) or {})
    digest = hashlib.sha1()
    for s in sorted(plans.drawn(design, data)):
        digest.update(f"{s}:{plans.frame_sha(design, data, s)};".encode("ascii"))
    return digest.hexdigest()[:20]


def _exported_since(design, data, have):
    """True when the last export was made from exactly the frames there are now."""
    rows = [r for r in read_jsonl(env.DESIGN / design / "exports.jsonl") if r.get("op", "export") == "export"]
    if not rows:
        return False
    last = rows[-1]
    if last.get("frames_digest"):
        return last["frames_digest"] == frames_digest(design, data)
    # An export recorded before the digest: only file times are known, and they cannot be trusted after a restore.
    out = out_dir(design, data)
    newest = max(((out / "native_frames" / f"{s:04d}.png").stat().st_mtime for s in have), default=0)
    from datetime import datetime
    try:
        when = datetime.fromisoformat(last["t"]).timestamp() if last.get("t") else 0
    except ValueError:
        return False
    restored = float(load(design).get("restored_at_epoch") or 0)
    return bool(when) and when >= newest and restored < when


def _compute(design, data, limit=3):
    record = load(design)
    dirty = observe(design, data, record)
    groups, have, shas, families = _context(design, data)
    pilot = plans.pilot(design, data)
    sc = scope(design)
    p1a, p1b, p2, gaps = _phase_groups(design, data, groups, families, pilot)
    gaps = plans.clip_problems(design) + gaps
    # Without action groups nothing can be checked group by group: never "drawn and checked", whatever the frame count says.
    no_clips = not groups
    grouped = {s for v in groups.values() for s in v}
    ungrouped = sorted(s for s in have if s not in grouped)
    if no_clips:
        gaps = [NO_CLIPS]
    elif ungrouped:
        gaps.append(f"第 {_frames_text(ungrouped)} 帧画了，但不在任何动作分段里：程序没检查过这些帧。先在 clips.json 里补上分段。")
    ctx = _ctx(design, data, record, have, shas, families)
    rows = [_group(design, data, a, groups[a], ph, ctx) for ph, names in (("phase1a", p1a), ("phase1b", p1b), ("phase2", p2))
            for a in names]
    by = {g["action"]: g for g in rows}
    poses, fresh = _poses(design, data, record)
    dirty = dirty or fresh
    _pose_of(rows, poses, families)
    beyond = [s for s in have if s not in set(pilot["slots"])]
    legacy = sc["by"] == "unknown" and not sc["brief"] and bool(beyond)
    total = data.get("frames")
    full = bool(total) and len(have) >= total
    # The player approved the pilot once (an older record without its pixels, or pixels changed since) and the work went on
    # past it: they are asked to look again (waiting "reapprove"), the project is not sent back to step one (review3 M5).
    look_again = (not pilot["approved"] and bool(pilot.get("approved_record")) and bool(beyond)
                  and all(s in have for s in pilot["slots"]))   # pilot frames missing (an earlier snapshot): draw them first
    if not data:
        phase = "setup"
    elif not pilot["approved"] and not legacy and not look_again:
        phase = "phase1a"
    elif not legacy and sc["after"] == "stop":
        phase = "stopped"
    elif not legacy and not (look_again and full) and (sc["after"] != "full" or sc["by"] != "player"):
        phase = "await_scope"
    elif no_clips:
        phase = "phase2"
    elif not all(by[a]["done"] for a in p1b):
        phase = "phase1b"
    elif not all(by[a]["done"] for a in p2) or not full or ungrouped:
        phase = "phase2"
    elif _exported_since(design, data, have):
        phase = "done"
    else:
        phase = "final"
    if dirty:
        _save_observations(design, record)
    return dict(record=record, design=design, groups=rows, by=by, p1a=p1a, p1b=p1b, p2=p2, gaps=gaps, pilot=pilot, scope=sc, legacy=legacy,
                phase=phase, have=have, full=full, families=families, poses=poses, no_clips=no_clips, ungrouped=ungrouped)


def _pose_of(rows, poses, families):
    if not poses:
        for g in rows:
            g["pose"] = "unknown"
        return
    idle = [poses[s][0] for g in rows if families[g["action"]]["family"] in ("idle", "battle_idle") for s in g["slots"] if s in poses]
    standing = statistics.median(idle) if idle else statistics.median(sorted(h for h, _ in poses.values())[len(poses) // 4:] or [0])
    for g in rows:
        kinds = [_pose_kind(poses[s], standing) for s in g["slots"] if s in poses]
        g["pose_rows"] = kinds
        g["pose"] = "unknown" if not kinds else kinds[0] if len(set(kinds)) == 1 else "mixed"
        hs = [poses[s][0] for s in g["slots"] if s in poses]
        g["height"] = int(statistics.median(hs)) if hs else None


def _priority(g, names, data):
    """0: wind-up, charge, hold or landing (seen longest), 1: ordinary, 2: fast transitions."""
    hints = data.get("review_frames") or {}
    holds = [s for s in g["slots"] if isinstance((hints.get(str(s)) or {}).get("delay_ms"), int) and hints[str(s)]["delay_ms"] >= 200]
    words = " ".join(names.get(g["action"], [])) + g["action"]
    if KEY_PHASE.search(words) or holds or g["family"] in ("cast", "down"):
        why = []
        if KEY_PHASE.search(words):
            why.append("起手、蓄力、定格或落地")
        if holds:
            why.append(f"有停留帧 {_frames_text(holds)}")
        if g["family"] in ("cast", "down") and not why:
            why.append("施法或倒地，姿势停留较久")
        return 0, "、".join(why)
    if g.get("tier") == "fast":
        return 2, "保完整、朝向、握持、无明显闪跳即可"
    return 1, "普通动作"


def _rows_of(g, width=8):
    """Sheet rows of one action: consecutive frames of the same pose, at most `width` per row. Never mixes poses in a row."""
    kinds = g.get("pose_rows") or ["unknown"] * len(g["slots"])
    rows, cur, kind = [], [], None
    for s, k in zip(g["slots"], kinds):
        if cur and (k != kind or len(cur) >= width):
            rows.append(dict(pose=kind, slots=cur))
            cur = []
        cur.append(s)
        kind = k
    if cur:
        rows.append(dict(pose=kind, slots=cur))
    return rows


def _batches(c, data, design, limit=3, size=24):
    phase = c["phase"]
    by = c["by"]

    def need(a):
        g = by[a]
        return [s for s in g["slots"] if s + 1 in g["drawn"]["missing"]]

    def batch(actions, reason, phase_name):
        slots = [s for a in actions for s in need(a)]
        rows = []
        for a in actions:
            kinds = dict(zip(by[a]["slots"], by[a].get("pose_rows") or []))
            todo = need(a)
            rows += [dict(r, action=a) for r in _rows_of(dict(slots=todo, pose_rows=[kinds.get(s, "unknown") for s in todo]))]
        return dict(actions=actions, slots=slots, frames_text=_frames_text(slots), reason=reason, phase=phase_name,
                    poses=sorted({by[a].get("pose", "unknown") for a in actions}), rows=rows)

    if phase == "phase1a":
        todo = [a for a in c["p1a"] if need(a)]
        if not todo and c["pilot"]["slots"] and not c["p1a"]:
            missing = [s for s in c["pilot"]["slots"] if s not in c["have"]]
            return [dict(actions=c["pilot"]["actions"], slots=missing, frames_text=_frames_text(missing), phase="phase1a",
                         reason="小样：先给玩家看待机和跑步", poses=["unknown"], rows=[dict(pose="unknown", slots=missing)])] if missing else []
        return [batch(todo, "小样：休闲待机和跑步，带装备和原版左右对照给玩家看", "phase1a")] if todo else []
    if phase == "phase1b":
        todo = [a for a in c["p1b"] if need(a)]
        return [batch(todo, "常用动作：玩家说满意继续全套后先补这几组，画完自查自修，再请玩家集中看一次", "phase1b")] if todo else []
    if phase != "phase2":
        return []
    names = _clip_names(design)
    todo = []
    for a in c["p2"]:
        if not need(a):
            continue
        g = dict(by[a], tier=c["families"][a]["tier"])
        prio, why = _priority(g, names, data)
        todo.append((prio, ("stand", "low", "lying", "mixed", "unknown").index(g.get("pose", "unknown")),
                     -(g.get("height") or 0), c["p2"].index(a), a, why))
    todo.sort()
    out, cur, cur_key, cur_why = [], [], None, []
    for prio, pose, _, _, a, why in todo:
        key = (prio, pose)
        n = len(need(a))
        mixed = by[a].get("pose") == "mixed"
        if cur and (key != cur_key or mixed or sum(len(need(x)) for x in cur) + n > size):
            out.append((cur, cur_key, cur_why))
            cur, cur_why = [], []
        cur.append(a)
        cur_why.append(why)
        cur_key = key
        if mixed:  # an action that goes from standing to lying gets its own sheet, rows split by pose
            out.append((cur, cur_key, cur_why))
            cur, cur_why, cur_key = [], [], None
    if cur:
        out.append((cur, cur_key, cur_why))
    result = []
    for actions, (prio, pose), whys in out[:limit]:
        pose_name = POSE_TEXT[("stand", "low", "lying", "mixed", "unknown")[pose]]
        lead = {0: "先做停留久、玩家看得清的姿势", 1: "姿势相近的一批", 2: "快速过渡，最后做"}[prio]
        detail = "；".join(sorted({w for w in whys if w}))
        result.append(batch(actions, f"{lead}（{pose_name}）" + (f"：{detail}" if detail else ""), "phase2"))
    return result


def _waiting(design, c):
    """What waits for the player: blocking decisions first, then things to look at together once."""
    out = []
    by = c["by"]
    pilot = c["pilot"]
    record = c["record"]
    unrecorded = [g["action"] for g in c["groups"] if g["player"]["state"] == "unrecorded"]
    if unrecorded:
        out.append(dict(kind="reapprove", blocking=True, actions=unrecorded,
                        text=f"玩家确认{'、'.join(unrecorded)}时没有记下当时的画面（旧版本的记录），请玩家再看一眼，再记一次确认。",
                        player=f"你之前确认过{'、'.join(unrecorded)}，这一版要你再看一眼才算数：满意就点“满意”或在聊天里说一声。"))
    again = [g["action"] for g in c["groups"] if g["player"]["state"] in ("asked_again", "changed")]
    if again:
        out.append(dict(kind="reapprove", blocking=True, actions=again,
                        text=f"玩家确认过的{'、'.join(again)}画面变了，请玩家再看一遍。",
                        player=f"你确认过的{'、'.join(again)}改过了，请再看一遍。"))
    if c["phase"] == "phase1a" and pilot["slots"] and all(s in c["have"] for s in pilot["slots"]):
        ready = all(by[a]["done"] for a in c["p1a"]) if c["p1a"] else not c.get("no_clips")
        out.append(dict(kind="approve_pilot", blocking=True, actions=pilot["actions"], ready=ready,
                        text="请玩家在工作台看待机和跑步（左原版右新版，带装备），满意就确认。" if ready else
                        "小样画好了，Agent 自查完就请玩家在工作台看待机和跑步并确认。",
                        player="待机和跑步画好了：左边原版，右边你的角色。满意就点“满意，继续全套”。" if ready else
                        "待机和跑步画好了，还在自查，查完会请你看。"))
    if c["phase"] == "await_scope":
        rec = c["scope"]["after"] == "full" and c["scope"]["by"] == "recommended"
        out.append(dict(kind="scope", blocking=True, actions=[],
                        text="访谈里推荐小样后接着做全套，但这不是玩家亲口说的：问一句要不要继续全套。" if rec else
                        "小样已确认，问玩家要不要继续做全部动作。",
                        player="小样确认了。要不要接着做全部动作？在聊天里说一声就行。"))
    looked = [a for a in c["p1b"] if by[a]["done"] and by[a]["player"]["state"] not in ("approved",)]
    if looked and c["phase"] in ("phase1b", "phase2", "final"):
        out.append(dict(kind="review_batch", blocking=False, actions=looked,
                        text=f"常用动作{'、'.join(looked)} Agent 已自查自修，请玩家有空时集中看一次（不用逐个批准）。",
                        player=f"{'、'.join(looked)}画好也自查过了，有空时一起看一次就行，不用逐个确认。"))
    stuck = [r for r in (record.get("repairs") or {}).values() if r.get("status") == "escalated"]
    if stuck:
        out.append(dict(kind="repairs", blocking=False, actions=sorted({r["action"] for r in stuck}),
                        keys=[r["key"] for r in stuck],
                        text="这些地方已试 2 次，交给玩家判断（不再自动修，各留了最好的一版，不挡导出）：" +
                        "；".join(f"{r['action']} 第 {r['frames_text']} 帧（{r['check']}）" for r in stuck),
                        player="这些地方修了两次还不太理想，各留了最好的一版，请你一起看一次：" +
                        "；".join(f"{r['action']} 第 {r['frames_text']} 帧" for r in stuck)))
    for q in record.get("requests") or []:
        if q.get("status") == "open":
            out.append(dict(kind="request_" + q["kind"], blocking=True, id=q["id"], actions=[],
                            text={"paid": "要用收费服务，需要玩家单独同意：", "auth": "需要玩家单独授权：",
                                  "scope": "要扩大范围，需要玩家同意："}[q["kind"]] + q.get("note", ""),
                            player={"paid": "要用收费服务，需要你单独同意：", "auth": "需要你单独同意：",
                                    "scope": "要多做一些，需要你同意："}[q["kind"]] + q.get("note", "")))
    if c["phase"] == "final":
        out.append(dict(kind="final_review", blocking=True, actions=[],
                        text="全部动作画完并自查过：请玩家在工作台集中看一次全套，满意就导出。",
                        player="全部动作画完也自查过了，请集中看一次全套，满意就点“满意，导出补丁”。"))
    return out


def self_check_text(c):
    """What the agent still has to check itself in the current phase, in plain words ('' when nothing)."""
    names = {"phase1a": c["p1a"], "phase1b": c["p1b"], "phase2": c["p2"]}.get(c["phase"], [])
    return _self_check(c["by"], names, c.get("design"))


def _self_check(by, names, design=None):
    todo = [a for a in names if by[a]["drawn"]["state"] == "complete" and not by[a]["done"]]
    if not todo:
        return ""
    run = [a for a in todo if by[a]["machine"]["state"] == "todo"]
    redraw = [a for a in todo if by[a]["agent"]["state"] == "redraw"]
    look = [a for a in todo if a not in run and a not in redraw]
    parts = []
    if run:
        pid = design or "<工程>"
        parts.append(f"给{'、'.join(run)}跑握点检查和动作检查（dnfmodel patch {pid} grip-check、dnfmodel motion {pid}）")
    if look:
        parts.append(f"看{'、'.join(look)}的带装备对照和检查证据图，没问题用 dnfmodel stage --agent-ok 记下，有问题局部重画"
                     "（同一处最多自动重试两次）")
    if redraw:
        parts.append(f"局部重画{'、'.join(redraw)}里标了要重画的帧，改完重跑检查")
    return "；".join(parts)


def _next(c, waiting, batches):
    phase = c["phase"]
    by = c["by"]
    if phase == "setup":
        return "先建立职业工程（dnfmodel new）。"
    if c.get("no_clips"):
        return NO_CLIPS

    def self_check(names):
        return _self_check(by, names, c.get("design"))

    if phase == "phase1a":
        if batches:
            b = batches[0]
            return f"画小样：{'、'.join(b['actions'])}，还差第 {b['frames_text']} 帧。"
        check = self_check(c["p1a"])
        return (f"小样画完了，请玩家看之前先自查：{check}。然后" if check else "小样画完了，") + "请玩家在工作台看待机和跑步并确认。"
    if phase == "stopped":
        return "玩家只要小样，已经停下。玩家想继续时运行 dnfmodel brief set <工程> scope.after_pilot=full。"
    if phase == "await_scope":
        ask = next((w for w in waiting if w["kind"] == "scope"), None)
        return ask["text"] if ask else "小样已确认，问玩家要不要继续做全部动作。"
    if phase in ("phase1b", "phase2"):
        names = c["p1b"] if phase == "phase1b" else c["p2"]
        redraw = [a for a in names if by[a]["agent"]["state"] == "redraw"]
        if redraw:
            return f"局部重画{'、'.join(redraw)}里 Agent 标了要重画的帧，改完重跑检查（同一处最多自动重试两次）。"
        if batches:
            b = batches[0]
            head = "接着画常用动作" if phase == "phase1b" else "接着画其余动作，下一批"
            return f"{head}：{'、'.join(b['actions'])}（第 {b['frames_text']} 帧，{b['reason']}）。画完先自查自修。"
        check = self_check(names)
        if check:
            return check + "。"
        if phase == "phase2" and not c["full"]:
            return "还有帧没画：按 dnfmodel stage 的批次补齐。"
        return "这一批画完也自查过了。"
    if phase == "final":
        return "全部动作画完并自查过：请玩家在工作台集中看一次全套，满意后导出（dnfmodel export）。"
    return "已经导出最新版本。玩家要改哪里再局部修。"


def summary(design, data=None, limit=3):
    """The production stage of one design as a dict (JSON-safe). See the module doc and output/.../agents/stage.md.

    Keys: schema, design, phase, phase_text, scope{after,by}, legacy, phases{phase1a,phase1b,phase2: {actions, done, drawn}},
    groups[{action, family, family_label, phase, slots, frames, frames_text, pose, drawn{state,have,total,missing},
    machine{state,motion,grip,grip_frames,text}, agent{state,text,pending}, player{state,text}, done}], gaps[], waiting[],
    next_batches[{actions, slots, frames_text, reason, phase, poses, rows}], repairs{open, escalated, resolved}, last_restore,
    counts{groups, drawn, machine, agent, player}, self_check, next."""
    data = data if data is not None else (patch_data(design) or {})
    if not data:
        return dict(schema=SCHEMA, design=design, phase="setup", phase_text=PHASE_TEXT["setup"], groups=[], gaps=[],
                    waiting=[], next_batches=[], repairs=dict(open=[], escalated=[], resolved=[]), counts={}, legacy=False,
                    scope=scope(design), phases={}, last_restore=None, next="先建立职业工程（dnfmodel new）。", no_clips=False,
                    ungrouped=[], grip_hidden=[])
    c = _compute(design, data)
    batches = _batches(c, data, design, limit)
    waiting = _waiting(design, c)
    groups = c["groups"]
    repairs = list((c["record"].get("repairs") or {}).values())

    def phase_view(names):
        return dict(actions=names, done=all(c["by"][a]["done"] for a in names),
                    drawn=sum(c["by"][a]["drawn"]["state"] == "complete" for a in names), total=len(names))

    events = [e for e in c["record"].get("events") or [] if e.get("op") == "restore"]
    if events:  # which groups the last restore touched still wait for a look (review3 L6: the line used to stay forever)
        e = events[0]
        events[0] = dict(e, still=[a for a in (e.get("changed") or []) + (e.get("missing") or [])
                                   if not _looked_since(design, data, c, a, e.get("t") or "")])
    return dict(schema=SCHEMA, design=design, phase=c["phase"],
                phase_text=NO_CLIPS_TEXT if c["no_clips"] else PHASE_TEXT[c["phase"]],
                no_clips=c["no_clips"], ungrouped=[s + 1 for s in c["ungrouped"]],
                grip_hidden=[dict(action=g["action"], frames=g["grip_hidden"]) for g in groups if g.get("grip_hidden")],
                scope={k: v for k, v in c["scope"].items() if k != "brief"}, legacy=c["legacy"],
                phases=dict(phase1a=phase_view(c["p1a"]), phase1b=phase_view(c["p1b"]), phase2=phase_view(c["p2"])),
                groups=[{k: v for k, v in g.items() if k != "pose_rows"} for g in groups], gaps=c["gaps"], waiting=waiting,
                next_batches=batches,
                repairs=dict(open=[_repair_view(r) for r in repairs if r.get("status") == "open"],
                             escalated=[_repair_view(r) for r in repairs if r.get("status") == "escalated"],
                             resolved=[r["key"] for r in repairs if r.get("status") == "resolved"]),
                last_restore=events[0] if events else None,
                counts=dict(groups=len(groups), drawn=sum(g["drawn"]["state"] == "complete" for g in groups),
                            machine=sum(g["machine"]["state"] in ("pass", "flag", "no_data", "hidden") for g in groups),
                            agent=sum(g["agent"]["state"] == "ok" for g in groups),
                            player=sum(g["player"]["state"] == "approved" for g in groups)),
                self_check=self_check_text(c), exported=export_view(design, data, c["have"]),
                next=_urgent_next(design) or _next(c, waiting, batches))


def export_view(design, data, have):
    """The last export, apart from the phase: an export is never blocked by what is still to look at, so "exported" and
    "every group looked at" are different facts. current: made from exactly the frames there are now. None: never exported."""
    rows = [r for r in read_jsonl(env.DESIGN / design / "exports.jsonl") if r.get("op", "export") == "export"]
    if not rows:
        return None
    last = rows[-1]
    folder = env.WORK / last["folder"] if last.get("folder") else None
    files = {}
    if folder and folder.is_dir():
        from .export import delivery
        files = delivery(folder, last.get("npk") or "")
    return dict(current=_exported_since(design, data, have), t=last.get("t"), npk=last.get("npk"), folder=last.get("folder"),
                files=files)


def _urgent_next(design):
    """Decisions, an unfinished import and workbench issues come first, said the same way as status and resume (review3 M3, M5)."""
    try:
        from . import status
        return status.urgent_next(design)
    except Exception:  # noqa: BLE001 - an unreadable review log must not hide the stage view
        finish = plans.interrupted_import_command(design)
        return f"先补完上次没做完的动作表导入：{finish}。图片已经有了，不用重新出图。" if finish else None


def next_batches(design, data=None, limit=3):
    """Suggested drawing batches for the current phase: [{actions, slots, reason, ...}]. Only advice: every frame that still
    has to be drawn is in some batch of its phase; whole actions are never split to fill a sheet."""
    data = data if data is not None else (patch_data(design) or {})
    if not data:
        return []
    return _batches(_compute(design, data), data, design, limit)


# ---------------------------------------------------------------- agent records


def _looked_since(design, data, c, action, t):
    """True when a group touched by a restore at time t has been dealt with: gone from clips.json, done, or looked at by the
    agent after t on the pixels it has now."""
    if action not in c["by"]:
        return True
    if c["by"][action]["done"]:
        return True
    rows = (c["record"].get("agent") or {}).get(action) or []
    if not rows or (rows[0].get("t") or "") <= t:
        return False
    frames = rows[0].get("frames") or {}
    return all(plans.frame_sha(design, data, int(s)) == sha for s, sha in frames.items())


def mark_agent(design, actions, verdict, note, data=None):
    """The agent looked at whole groups (armed comparison, evidence pictures): ok or redraw. Bound to the pixels."""
    with plans.locked(path_of(design)):
        if verdict not in ("ok", "redraw"):
            raise UserError("只能记 ok 或 redraw。")
        if not (note or "").strip():
            raise UserError("要写一句看到了什么，例如 --note \"开关装备看了整组，手脚和循环都对\"。")
        data = data if data is not None else (patch_data(design) or {})
        groups = plans.clips(design)
        have = plans.drawn(design, data)
        record = load(design)
        done = []
        for name in actions:
            if name not in groups:
                raise UserError(f"没有动作“{name}”。可选：" + "、".join(groups))
            missing = [s + 1 for s in groups[name] if s not in have]
            if missing:
                raise UserError(f"{name} 还缺第 {_frames_text([m - 1 for m in missing])} 帧，画齐后再看整组。")
            entry = dict(verdict=verdict, note=note.strip(), t=now(), frames={str(s): plans.frame_sha(design, data, s) for s in groups[name]})
            rows = record.setdefault("agent", {}).setdefault(name, [])
            rows.insert(0, entry)
            del rows[HISTORY:]
            done.append(name)
        save(design, record)
        return done


# ---------------------------------------------------------------- automatic repairs


def _key(action, frames, check):
    return f"{action}|{','.join(str(f) for f in sorted(frames))}|{check}"


# Words for the same check: one place is one count, however the agent spells the check.
CHECK_WORDS = {
    "grip": ("grip", "grips", "hold", "握持", "握点", "握", "握把", "拳头握", "持握", "grip_check", "握点检查"),
    "support": ("support", "支撑", "着地", "着地与腾空"),
    "feet_planted": ("feet_planted", "feet", "foot", "脚", "双脚站稳", "站稳", "落脚", "脚底", "滑步"),
    "visual": ("visual", "look", "eye", "看图", "目测", "人看", "看审核图"),
    "identity": ("identity", "一致性", "与小样一致", "人物一致性", "像不像"),
    "continuity": ("continuity", "连贯", "连续", "相邻帧", "接缝"),
}


def normalize_check(check):
    """One name per check: the motion check keys and their labels, the words above, else the text without case, spaces and
    punctuation (so "Grip", "grip " and "握持" are one place, "x+y" and "x*y" stay two)."""
    from .common import norm
    text = norm(check)
    if not text:
        return ""
    words = {norm(w): key for key, ws in CHECK_WORDS.items() for w in ws}
    try:
        from .motion import LABELS
        words.update({norm(k): k for k in LABELS})
        words.update({norm(v): k for k, v in LABELS.items()})
    except ImportError:  # pragma: no cover - motion always ships with stage
        pass
    if text.startswith("repair:"):
        return "repair:" + words.get(text[7:], text[7:])
    return words.get(text, text)


def _candidate_folder(design, key, action, frames_text, check):
    """Each place keeps its candidates in its own folder: a readable name plus a hash of the exact key, never shared."""
    safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", f"{action}_{frames_text}_{check}")[:48].strip("_") or "place"
    return candidates_dir(design) / f"{safe}_{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}"


def _repair_view(r):
    best = r.get("best")
    att = next((a for a in r.get("attempts", []) if a["n"] == best), None)
    return dict(key=r["key"], action=r["action"], frames=r["frames"], frames_text=r.get("frames_text"), check=r["check"],
                attempts=len(r.get("attempts", [])), limit=MAX_AUTO + r.get("extra", 0), status=r["status"],
                best=dict(n=att["n"], score=att["score"], candidate=att.get("candidate")) if att else None)


def _parse_frames(text):
    out = []
    for part in re.split(r"[,，、\s]+", str(text or "").strip()):
        if not part:
            continue
        if re.fullmatch(r"\d+[-–]\d+", part):
            a, b = (int(x) for x in re.split(r"[-–]", part))
            out.extend(range(a, b + 1))
        elif part.isdigit():
            out.append(int(part))
        else:
            raise UserError(f"看不懂帧号“{part}”。用工作台帧号（从 1 开始），如 --frames 19,25 或 --frames 10-17。")
    if not out:
        raise UserError("要给出这次修的帧号：--frames 19,25（工作台帧号，从 1 开始）。")
    return sorted(set(out))


def record_attempt(design, action, frames, check, score, candidate=None, note="", fixed=False, data=None, precheck=False,
                   source=None, extra=None):
    """One automatic repair attempt at one place. Refuses a third automatic attempt (the player looks instead).

    frames: player frame numbers (from 1). check: what was repaired, normalised (normalize_check) so one place has one count.
    score: higher is better (the agent's measure, e.g. 0-1). candidate: the image of this attempt, copied into
    design/<id>/stage_candidates/<place>/ so it is never lost. precheck: only raise if another attempt is not allowed now
    (dnfmodel repair asks before it makes a candidate). source/extra: who recorded it (repair apply/adopt) and their ids."""
    with plans.locked(path_of(design)):
        data = data if data is not None else (patch_data(design) or {})
        groups = plans.clips(design)
        if action not in groups:
            raise UserError(f"没有动作“{action}”。可选：" + "、".join(groups))
        frames = _parse_frames(frames) if not isinstance(frames, (list, tuple)) else sorted(set(int(f) for f in frames))
        outside = [f for f in frames if f - 1 not in groups[action]]
        if outside:
            raise UserError(f"第 {outside} 帧不在{action}里（{action} 是第 {_frames_text(groups[action])} 帧）。")
        if not (check or "").strip():
            raise UserError("要写这次修的是哪项检查：--check grip / support / feet_planted / 看图 等。")
        if score is None and not precheck:
            raise UserError("要给这次结果一个评分：--score（越高越好，例如 0–1）。")
        check = normalize_check(check)
        record = load(design)
        key = _key(action, frames, check)
        repairs = record.setdefault("repairs", {})
        r = repairs.get(key) or dict(key=key, action=action, frames=frames, frames_text=_frames_text([f - 1 for f in frames]),
                                     check=check, attempts=[], status="open", extra=0, t=now())
        limit = MAX_AUTO + int(r.get("extra", 0))
        if r["status"] == "resolved":
            raise UserError(f"这一处（{key}）已经修好了。要再改说明是新问题，换个 --check 写清楚。")
        if len(r["attempts"]) >= limit:
            r["status"] = "escalated"
            repairs[key] = r
            save(design, record)
            best = _repair_view(r)["best"]
            raise UserError(f"{action} 第 {r['frames_text']} 帧（{r['check']}）已试 {len(r['attempts'])} 次，交给玩家判断，不再自动重试。"
                            f"保留了最好的一版（第 {best['n']} 次，评分 {best['score']}" + (f"，{best['candidate']}" if best.get('candidate') else "")
                            + "），和其他没解决的地方一起给玩家看一次。玩家要求再试时用 dnfmodel stage <工程> --more-tries "
                            f"\"{key}\" --note \"玩家原话\"。")
        if precheck:
            return dict(key=key, attempts=len(r["attempts"]), limit=limit)
        repairs[key] = r
        n = len(r["attempts"]) + 1
        kept = None
        if candidate:
            src = Path(candidate)
            if not src.is_file():
                raise UserError(f"找不到候选图 {candidate}。")
            dest = _candidate_folder(design, key, action, r["frames_text"], check) / f"attempt_{n}{src.suffix.lower()}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            k = 1
            while dest.exists():  # never overwrite a kept candidate
                k += 1
                dest = dest.with_name(f"attempt_{n}_{k}{src.suffix.lower()}")
            shutil.copy2(src, dest)
            kept = env.rel(dest)
        r["attempts"].append(dict(n=n, t=now(), score=float(score), candidate=kept, source=str(candidate) if candidate else None,
                                  note=note or "", fixed=bool(fixed), by=source or "agent", **(extra or {})))
        r["best"] = max(r["attempts"], key=lambda a: (a["score"], a["n"]))["n"]
        if fixed:
            r["status"] = "resolved"
        elif len(r["attempts"]) >= limit:
            r["status"] = "escalated"
        save(design, record)
        return _repair_view(r)


def mark_attempt(design, key, match, **fields):
    """Add fields (adopted=..., ...) to the attempt of a place whose extra fields match `match`; False when there is none."""
    with plans.locked(path_of(design)):
        record = load(design)
        r = (record.get("repairs") or {}).get(key)
        hit = next((a for a in (r or {}).get("attempts", []) if all(a.get(k) == v for k, v in match.items())), None)
        if not hit:
            return False
        hit.update(fields)
        save(design, record)
        return True


def resolve(design, key, note=""):
    with plans.locked(path_of(design)):
        record = load(design)
        r = (record.get("repairs") or {}).get(key)
        if not r:
            raise UserError(f"没有这一处：{key}。用 dnfmodel stage <工程> --json 看 repairs 里的 key。")
        r.update(status="resolved", resolved=dict(t=now(), note=note))
        save(design, record)
        return _repair_view(r)


def more_tries(design, key, note):
    """The player asked for more attempts at one place: two more automatic tries."""
    with plans.locked(path_of(design)):
        if not (note or "").strip():
            raise UserError("要写下玩家的原话，例如 --note \"玩家说再试一次\"。")
        record = load(design)
        r = (record.get("repairs") or {}).get(key)
        if not r:
            raise UserError(f"没有这一处：{key}。")
        r["extra"] = int(r.get("extra", 0)) + MAX_AUTO
        r["status"] = "open"
        r.setdefault("player_allowed", []).append(dict(t=now(), note=note.strip()))
        save(design, record)
        return _repair_view(r)


# ---------------------------------------------------------------- separate player decisions


def ask(design, kind, note):
    with plans.locked(path_of(design)):
        if kind not in ("paid", "auth", "scope"):
            raise UserError("--ask 只能是 paid（收费服务）、auth（授权）或 scope（扩大范围）。")
        if not (note or "").strip():
            raise UserError("要写清楚问玩家什么，例如 --note \"跳跃要用收费模型重画，约 3 元\"。")
        record = load(design)
        rows = record.setdefault("requests", [])
        q = dict(id=len(rows) + 1, kind=kind, note=note.strip(), t=now(), status="open")
        rows.append(q)
        save(design, record)
        return q


def answer(design, ident, note):
    with plans.locked(path_of(design)):
        if not (note or "").strip():
            raise UserError("要写下玩家的回答，例如 --note \"玩家同意\" 或 --note \"玩家不要\"。")
        record = load(design)
        q = next((q for q in record.get("requests") or [] if str(q["id"]) == str(ident)), None)
        if not q:
            raise UserError(f"没有第 {ident} 个问题。")
        q.update(status="answered", answer=note.strip(), answered=now())
        save(design, record)
        return q


# ---------------------------------------------------------------- restore


def before_restore(design):
    """Called by history.restore before files change: bind the grip reports to the current pixels, return frame shas."""
    data = patch_data(design) or {}
    if not data:
        return {}
    record = load(design)
    if observe(design, data, record):
        _save_observations(design, record)
    return {s: plans.frame_sha(design, data, s) for s in plans.drawn(design, data)}


def after_restore(design, before, snapshot):
    """Called by history.restore after files changed: record which action groups changed. Records of other groups stay
    valid; the changed ones count again only if their pixels match a record. Returns dict(affected, text)."""
    with plans.locked(path_of(design)):
        data = patch_data(design) or {}
        record = load(design)
        import time
        record["restored_at_epoch"] = time.time()
        affected, gone = [], []
        if data:
            have = plans.drawn(design, data)
            after = {s: plans.frame_sha(design, data, s) for s in have}
            changed = {s for s in set(before) | set(after) if before.get(s) != after.get(s)}
            for name, slots in plans.clips(design).items():
                if changed & set(slots):
                    (gone if any(s not in have for s in slots) else affected).append(name)
        event = dict(op="restore", t=now(), snapshot=snapshot, changed=affected, missing=gone)
        record.setdefault("events", []).insert(0, event)
        del record["events"][20:]
        save(design, record)
        parts = []
        if affected:
            parts.append(f"画面变了的动作：{'、'.join(affected)}，这些要重新检查（和之前看过的画面一样的会自动认回）")
        if gone:
            parts.append(f"缺帧的动作：{'、'.join(gone)}，要重新画")
        text = ("；".join(parts) + "。其他动作的检查和确认照旧有效。") if parts else ("动作帧没有变化，检查和确认照旧有效。" if data else "")
        return dict(affected=affected, missing=gone, text=text)


# ---------------------------------------------------------------- text and command


LEVEL = {"not_drawn": "未画齐", "pass": "通过", "flag": "有发现", "no_data": "缺数据", "waiting": "等程序检查", "hidden": "手被挡住",
         "ok": "看过", "redraw": "要重画", "approved": "已确认", "none": "—", "changed": "要再看", "missing": "缺帧",
         "asked_again": "要再看", "unrecorded": "确认没记画面"}
TODO_TEXT = {"machine": "待跑", "agent": "待看"}


def _level(g, level):
    state = g[level]["state"]
    return TODO_TEXT[level] if state == "todo" else LEVEL.get(state, state)


def as_text(s):
    lines = [f"阶段：{s['phase_text']}"]
    if s.get("interrupted"):
        lines.insert(0, "⚠ " + s["interrupted"])
    if s.get("legacy"):
        lines.append("（旧工程：没有记录过阶段和确认，按现有画稿推断。）")
    names = {"phase1a": "小样", "phase1b": "常用动作", "phase2": "其余动作"}
    for key, label in names.items():
        p = (s.get("phases") or {}).get(key)
        if p and p["total"]:
            lines.append(f"{label}：画齐 {p['drawn']}/{p['total']} 组" + ("，自查完成。" if p["done"] else "。"))
    lines.append("每组：画好 / 程序检查 / Agent 复核 / 玩家确认")
    for g in s["groups"]:
        d = g["drawn"]
        drawn = "齐" if d["state"] == "complete" else f"{d['have']}/{d['total']}"
        lines.append(f"  {g['action']}（第 {g['frames_text']} 帧，{g['family_label']}）  {drawn} / {_level(g, 'machine')}"
                     f" / {_level(g, 'agent')} / {_level(g, 'player')}")
    for gap in s.get("gaps") or []:
        lines.append("缺口：" + gap)
    for w in s.get("waiting") or []:
        lines.append(("等玩家：" if w["blocking"] else "请玩家有空看：") + w["text"])
    for b in s.get("next_batches") or []:
        lines.append(f"下一批：{'、'.join(b['actions'])}（第 {b['frames_text']} 帧）— {b['reason']}")
    if s.get("last_restore") and s["last_restore"].get("still", True):
        e = s["last_restore"]
        lines.append(f"上次恢复快照 {e['snapshot']}：{'、'.join(e.get('still') or e['changed'] + e['missing'])} 受影响，还没重新看过。")
    lines.append("下一步：" + s["next"])
    return "\n".join(lines)


def _design(pid):
    row = resolve_project(pid)
    design = row.get("current") or (row.get("designs") or [None])[0]
    if not design:
        raise UserError(f"工程 {row['id']} 还没有设计文件夹。")
    return row, design


def cmd_stage(a):
    from .common import emit
    row, design = _design(a.project)
    if a.attempt:
        r = record_attempt(design, a.attempt, a.frames, a.check, a.score, a.candidate, a.note or "", a.fixed)
        left = r["limit"] - r["attempts"]
        text = (f"已记录第 {r['attempts']} 次修复（{r['action']} 第 {r['frames_text']} 帧，{r['check']}），最好的是第 {r['best']['n']} 次。"
                + ("已修好。" if r["status"] == "resolved" else f"还能自动再试 {left} 次。" if left > 0 else
                   f"已试 {r['attempts']} 次，交给玩家判断：留着最好的一版，和别的没解决的地方一起给玩家看一次，不再自动修这一处，也不挡导出。"))
        return emit(r, a.json, text)
    if a.resolve:
        r = resolve(design, a.resolve, a.note or "")
        return emit(r, a.json, f"已标记修好：{r['key']}")
    if a.more_tries:
        r = more_tries(design, a.more_tries, a.note)
        return emit(r, a.json, f"玩家同意再试：{r['key']} 还能自动试 {r['limit'] - r['attempts']} 次。")
    if a.agent_ok or a.agent_redraw:
        done = []
        if a.agent_ok:
            done += mark_agent(design, a.agent_ok, "ok", a.note)
        if a.agent_redraw:
            done += mark_agent(design, a.agent_redraw, "redraw", a.note)
        # What still keeps a group at "to look at" after this record (grips, findings): said here, not left to stage.
        still = {}
        if a.agent_ok:
            try:
                for g in summary(design).get("groups", []):
                    if g["action"] in done and (g.get("agent") or {}).get("state") != "ok":
                        still[g["action"]] = (g.get("agent") or {}).get("pending") or [(g.get("agent") or {}).get("text", "")]
            except Exception:  # noqa: BLE001 - the record is written; the reminder is a courtesy
                still = {}
        text = f"已记录 Agent 看过：{'、'.join(done)}（绑定当前画面，改动后要重看）。"
        if still:
            text += "但这些组还不算看完：" + "；".join(f"{k}：{'、'.join(v)}" for k, v in still.items())
        return emit(dict(project=row["id"], actions=done, verdict="ok" if a.agent_ok else "redraw", still_pending=still), a.json, text)
    if a.ask:
        q = ask(design, a.ask, a.note)
        return emit(q, a.json, f"已记下要单独问玩家的事（第 {q['id']} 个）：{q['note']}")
    if a.answer:
        q = answer(design, a.answer, a.note)
        return emit(q, a.json, f"已记下玩家的回答（第 {q['id']} 个）：{q['answer']}")
    s = summary(design, limit=a.batches)
    s["project"] = row["id"]
    from . import history
    s["interrupted"] = "\n⚠ ".join(x for x in (history.pending_text(row["id"]), plans.interrupted_import_text(design)) if x)
    return emit(s, a.json, as_text(s))


def register(add):
    sp = add("stage", cmd_stage, "制作阶段：小样→常用动作→其余动作；每组动作的画好、程序检查、Agent 复核、玩家确认，和下一批建议")
    sp.add_argument("project", nargs="?")
    sp.add_argument("--batches", type=int, default=3, help="最多列几批建议（默认 3）")
    sp.add_argument("--agent-ok", action="append", metavar="动作", help="Agent 看过整组没问题（可重复）")
    sp.add_argument("--agent-redraw", action="append", metavar="动作", help="Agent 看过整组，要重画（可重复）")
    sp.add_argument("--attempt", metavar="动作", help="记录一次自动修复：配合 --frames --check --score [--candidate] [--fixed]")
    sp.add_argument("--frames", help="工作台帧号（从 1 开始），如 19,25 或 10-17")
    sp.add_argument("--check", help="这次修的检查项，如 grip、support、feet_planted、看图")
    sp.add_argument("--score", type=float, help="这次结果的评分，越高越好")
    sp.add_argument("--candidate", help="这次修出来的候选图（会复制保存）")
    sp.add_argument("--fixed", action="store_true", help="这次修好了")
    sp.add_argument("--resolve", metavar="KEY", help="把一处修复标为已解决")
    sp.add_argument("--more-tries", metavar="KEY", help="玩家要求再试：这一处再给两次自动重试（--note 写玩家原话）")
    sp.add_argument("--ask", choices=["paid", "auth", "scope"], help="记下要单独问玩家的事：收费、授权、扩大范围")
    sp.add_argument("--answer", metavar="编号", help="记下玩家对第几个问题的回答")
    sp.add_argument("--note")
    return sp
