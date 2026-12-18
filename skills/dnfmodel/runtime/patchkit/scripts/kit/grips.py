"""One reading of a frame's grip points (where the original sprite holds its weapon) for every tool.

patch.json review_frames["<slot>"] has been written by different tools over time. All of these mean the same to every reader
(sheet plan/import/check, grip-check, the workbench, export, status):

    {"grip": [x, y]}                              one grip point, checked by hand              source "reference"
    {"grip": [x, y], "estimated": true}           one grip point the tool estimated             source "estimated"
    {"grip": [[x, y], [x, y]], ...}               two grips (two fists, a two-handed hold), same flags
    {"grip": ..., "grip_source": "detected"}      where it came from: reference | estimated | detected | agent
    {"grip_candidates": [[x, y], ...]}            candidates nobody has confirmed               source "candidate"
    {"grip": null} / {"grip": []} / {"no_grip": true}   this frame holds nothing                 kind "none"
    nothing                                       unknown: a tool may detect, and says it did   kind "unknown"

Points are world coordinates on the 500x500 canvas, in a fixed order: grip 1, grip 2. The order is the order they were
recorded in, not "left hand / right hand": which hand of the character holds which grip is a visual judgement. Every hand is
reviewed on its own; an anchor or a confirmation for grip 1 says nothing about grip 2.

Nothing here detects, moves or draws anything.
"""
from __future__ import annotations

CHECKED = ("reference", "agent")          # someone looked at the original and put the point there
GUESSED = ("estimated", "detected", "candidate")


def _point(value):
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                                    for v in value):
        return [int(round(value[0])), int(round(value[1]))]
    return None


def points_of(value):
    """[x, y] or [[x, y], ...] -> [[x, y], ...]; anything else -> []."""
    one = _point(value)
    if one:
        return [one]
    if isinstance(value, (list, tuple)):
        return [p for p in (_point(v) for v in value) if p]
    return []


def parse(meta):
    """dict(kind = set | none | unknown, points = [[x, y], ...], source = reference | estimated | detected | agent | candidate | None)."""
    meta = meta or {}
    if meta.get("no_grip"):
        return dict(kind="none", points=[], source=meta.get("grip_source") or "reference")
    if "grip" in meta:
        points = points_of(meta.get("grip"))
        if not points:
            return dict(kind="none", points=[], source=meta.get("grip_source") or "reference")
        source = meta.get("grip_source") or ("estimated" if meta.get("estimated") else "reference")
        return dict(kind="set", points=points, source=source)
    candidates = points_of(meta.get("grip_candidates"))
    if candidates:
        return dict(kind="set", points=candidates, source="candidate")
    return dict(kind="unknown", points=[], source=None)


def of(data, slot):
    """parse() for one slot of a patch.json dict."""
    return parse(((data or {}).get("review_frames") or {}).get(str(slot)))


def record(points, source):
    """The review_frames fields for these points, in the form every reader understands (one point stays [x, y])."""
    points = points_of(points)
    if not points:
        return {"grip": None}
    out = {"grip": points[0] if len(points) == 1 else points, "grip_source": source}
    if source in GUESSED:
        out["estimated"] = True
    return out


# The review state of one hand of a drawn frame (production.json grip_review[slot].hands). "hidden": the agent looked and
# this hand is covered (by a sleeve, the body, a scarf), so the hold cannot be seen: neither a passed check nor a missing one.
HAND_STATES = {
    "anchored": "导入时拳头按握点对齐",
    "looked": "Agent 看过，握住了",
    "hidden": "Agent 看过：这只手被挡住，看不到握持（不算核对通过，也不算没核对）",
    "unverified": "还没人看",
}


def hand_label(state):
    return HAND_STATES.get(state or "unverified", state or "")


def label(info, hands=None):
    """Short Chinese description for reports: '2 个握点（工具估计）'. hands: the review state per grip, added per hand."""
    if info["kind"] == "none":
        return "无握点"
    if info["kind"] == "unknown":
        return "没有登记握点"
    words = {"reference": "人工核对", "agent": "Agent 看图登记", "estimated": "工具估计", "detected": "工具检测",
             "candidate": "候选，未确认"}.get(info["source"], info["source"] or "")
    text = f"{len(info['points'])} 个握点（{words}）"
    if hands:
        text += "；" + "；".join(f"握点 {k + 1}：{hand_label(h)}" for k, h in enumerate(hands))
    return text
