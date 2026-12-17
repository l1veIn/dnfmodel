"""The production plan: decisions made while drawing, kept in design/<id>/production.json so any later session continues them.

The brief (brief.json) records what the player wants. This file records what the production has fixed since then:

- which actions and frame numbers form the pilot (the first one or two actions the player looks at), chosen once and used by
  status, resume, the sheet tools and the workbench alike, instead of being guessed from action names each time;
- whether the player has approved the pilot, and what happens after that (the scope answer of the brief says whether the
  full set follows automatically or needs another decision);
- actions the player approved, which later batches must not overwrite.

Nothing here draws or changes frames.
"""
from __future__ import annotations

import re

from .common import UserError, env, now, patch_data, read_json, write_json

IDLE = re.compile("待机|站立|idle|stand", re.I)
RUN = re.compile("跑|奔|run", re.I)
NOT_IDLE = re.compile("抬手|战斗|攻击|受击|起身|倒地")


def path_of(design):
    return env.DESIGN / design / "production.json"


def load(design):
    return read_json(path_of(design), {}) or {}


def save(design, plan):
    plan.update(schema=1, updated=now())
    write_json(path_of(design), plan)
    return plan


def clips(design):
    """Action groups of the project: {action name: [frame numbers]} in the order of clips.json."""
    data = read_json(env.DESIGN / design / "clips.json", {}) or {}
    groups = {}
    for clip in data.get("clips", []):
        groups.setdefault(clip.get("action") or clip["name"], []).extend(range(clip["start"], clip["end"] + 1))
    return groups


def reference_index(design, data=None):
    data = data if data is not None else (patch_data(design) or {})
    path = env.MATERIALS / (data.get("materials") or f"{design}_source") / "pilot" / "index.json"
    try:
        return read_json(path, []) or []
    except (OSError, ValueError, UserError):
        return []


def drawn(design, data=None):
    from .common import out_dir
    data = data if data is not None else (patch_data(design) or {})
    out = out_dir(design, data) if data else None
    folder = out / "native_frames" if out else None
    if not folder or not folder.is_dir():
        return set()
    return {int(p.stem) for p in folder.glob("[0-9][0-9][0-9][0-9].png")}


def _candidates(design, data):
    """(action, slots) pairs the pilot can be made of: the reference index first, then clips.json."""
    rows = [(p["action"], list(p["slots"])) for p in reference_index(design, data) if p.get("action") and p.get("slots")]
    known = {a for a, _ in rows}
    rows += [(a, s) for a, s in clips(design).items() if a not in known]
    return rows


def guess_pilot(design, data=None):
    """The idle and run actions when nobody chose them: the most complete idle and run groups win, so a project whose
    agent drew 叉腰待机 is not judged by the plain 待机 group. Returns (actions, slots, how)."""
    data = data if data is not None else (patch_data(design) or {})
    have = drawn(design, data)
    rows = _candidates(design, data)
    picked = []
    for pattern in (IDLE, RUN):
        group = [(a, s) for a, s in rows if pattern.search(a) and not (pattern is IDLE and NOT_IDLE.search(a))]
        if not group:
            continue
        best = max(group, key=lambda r: (all(i in have for i in r[1]), sum(i in have for i in r[1]), -group.index(r)))
        picked.append(best)
    if picked:
        return [a for a, _ in picked], sorted({i for _, s in picked for i in s}), "按动作名和已画的帧推断"
    if data.get("class") == "swordman" and data.get("frames") == 246:
        return ["叉腰待机", "跑步"], list(range(9, 13)) + list(range(151, 159)), "女鬼剑历史默认"
    standing = data.get("standing_frames")
    if isinstance(standing, list) and len(standing) == 2:
        return ["待机"], list(range(standing[0], standing[1] + 1)), "工程配置的站立帧"
    return [], [], "未找到待机和跑步动作"


def pilot(design, data=None):
    """The pilot as recorded, else as guessed: dict(actions, slots, source, recorded, approved)."""
    plan = load(design)
    record = plan.get("pilot") or {}
    if record.get("slots"):
        actions, slots, how = record.get("actions", []), sorted(record["slots"]), record.get("source", "agent")
        recorded = True
    else:
        actions, slots, how = guess_pilot(design, data)
        recorded = False
    return dict(actions=actions, slots=slots, source=how, recorded=recorded, approved=plan.get("pilot_approved"))


def set_pilot(design, actions=(), slots=(), source="agent"):
    """Fix the pilot to these actions (names from clips.json or the reference index) and/or explicit frame numbers."""
    data = patch_data(design) or {}
    groups = dict(_candidates(design, data))
    chosen, frames = [], set()
    for name in actions:
        hit = groups.get(name) or next((s for a, s in groups.items() if a.replace(" ", "") == name.replace(" ", "")), None)
        if hit is None:
            raise UserError(f"没有动作“{name}”。可选：" + "、".join(groups))
        chosen.append(next(a for a, s in groups.items() if s is hit or a == name))
        frames.update(hit)
    frames.update(int(s) for s in slots)
    total = data.get("frames")
    if not frames:
        raise UserError("要指定小样的动作名或帧号。")
    if total and any(not 0 <= i < total for i in frames):
        raise UserError(f"帧号要在 0–{total - 1} 之间（文件序号，从 0 开始）。")
    plan = load(design)
    old = plan.get("pilot") or {}
    plan["pilot"] = dict(actions=chosen, slots=sorted(frames), source=source, t=now())
    if old.get("slots") and sorted(old["slots"]) != sorted(frames):
        plan.pop("pilot_approved", None)  # a different pilot has not been approved yet
    save(design, plan)
    return plan["pilot"]


def approve_pilot(design, note="", source="user"):
    """The player looked at the pilot in the workbench and is happy with it."""
    info = pilot(design)
    have = drawn(design)
    missing = [i for i in info["slots"] if i not in have]
    if missing:
        raise UserError(f"小样还缺 {len(missing)} 帧（文件序号 {missing[:8]}），玩家还没法确认。")
    plan = load(design)
    if not plan.get("pilot"):
        plan["pilot"] = dict(actions=info["actions"], slots=info["slots"], source=info["source"], t=now())
    plan["pilot_approved"] = dict(t=now(), source=source, note=note)
    for action in info["actions"]:
        plan.setdefault("approved_actions", {})[action] = dict(t=now(), source=source, note=note or "小样确认")
        (plan.get("reapproval") or {}).pop(action, None)
    save(design, plan)
    return plan


def approve_actions(design, actions, note="", source="user"):
    groups = clips(design)
    plan = load(design)
    for name in actions:
        if name not in groups:
            raise UserError(f"没有动作“{name}”。可选：" + "、".join(groups))
        plan.setdefault("approved_actions", {})[name] = dict(t=now(), source=source, note=note)
        (plan.get("reapproval") or {}).pop(name, None)
    save(design, plan)
    return plan.get("approved_actions", {})


def unlock(design, actions):
    plan = load(design)
    for name in actions:
        (plan.get("approved_actions") or {}).pop(name, None)
    save(design, plan)
    return plan.get("approved_actions", {})


def protected_slots(design):
    """Frame numbers of actions the player approved: {slot: action}."""
    groups = clips(design)
    plan = load(design)
    out = {}
    for name in plan.get("approved_actions") or {}:
        for i in groups.get(name, []):
            out[i] = name
    return out


def groups_complete(design, data=None):
    """Actions whose frames are all drawn: the same rule the workbench uses to show an action in partial review."""
    have = drawn(design, data)
    return [a for a, s in clips(design).items() if s and all(i in have for i in s)]


# ---------------------------------------------------------------- grip review
#
# grip-check only sees whether character and weapon pixels meet near the original grip point; a scarf or sleeve over the
# handle passes it. So the tools never take silence for "the fist holds the weapon". Each frame with a grip point is
#   anchored   - imported with a fist position the agent read from the image, placed on the grip by the tool;
#   looked     - an agent or the player looked at the armed comparison and wrote down what they saw;
#   unverified - imported without either: nobody has checked the hold yet.
# A new import of a frame replaces its state.


def grip_review(design):
    return load(design).get("grip_review") or {}


def mark_grips(design, states, source="tool"):
    """states: {slot: (state, note)}; state None removes the entry (a frame without a grip point)."""
    plan = load(design)
    review = plan.setdefault("grip_review", {})
    for slot, (state, note) in states.items():
        if state is None:
            review.pop(str(slot), None)
        else:
            review[str(slot)] = dict(state=state, note=note, source=source, t=now())
    save(design, plan)
    return review


def unverified_grips(design, data=None):
    """File numbers of drawn frames whose hold nobody has checked."""
    have = set(drawn(design, data))
    return sorted(int(s) for s, r in grip_review(design).items() if r.get("state") == "unverified" and int(s) in have)


def needs_reapproval(design, actions):
    """Approved actions were redrawn on the player's request: unlock them and ask the player to look again."""
    plan = load(design)
    for name in actions:
        old = (plan.get("approved_actions") or {}).pop(name, None)
        plan.setdefault("reapproval", {})[name] = dict(t=now(), previous=old)
    save(design, plan)


def awaiting_reapproval(design):
    return list((load(design).get("reapproval") or {}).keys())
