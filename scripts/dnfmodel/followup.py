"""Keeping the workbench issues true to the pixels, and the agent's replies the player can read.

    dnfmodel issue-reopen <project> <n> "原因"     back to 待修 (an undo, a restore, a fix that did not hold)
    dnfmodel issue-ask    <project> <n> "说明"     looked at it, changed nothing, the player is asked to explain (状态：等玩家说明)

An issue marked fixed records the fingerprints of its frames (dnfmodel issue-fix). When a later undo, rollback or snapshot
restore gives those frames other pixels, the fix the player was asked to review is no longer on screen: the issue goes back
to 待修 by itself, with the reason in its history, so nobody reviews a picture that is not there any more.
"""
from __future__ import annotations

from .common import UserError, emit, env, resolve_project

STATUS_TEXT = {"open": "待修", "fixed": "已修待复核", "need_info": "看过没改，等玩家说明", "verified": "已复核", "withdrawn": "已撤回"}


def _modules():
    env.add_paths()
    import issues
    import player
    return issues, player


def _design(text):
    row = resolve_project(text)
    design = row.get("current") or next(iter(row.get("designs") or []), None)
    if not design or not (env.DESIGN / design / "patch.json").exists():
        raise UserError(f"{row.get('name') or row['id']}（{row['id']}）还没有建立职业工程，没有问题单。")
    return row, design


def _item(design, number):
    issues, _ = _modules()
    item = next((i for i in issues.replay(design)["issues"] if i["issue"] == int(number)), None)
    if item is None:
        raise UserError(f"没有 #{number} 号问题。用 dnfmodel issues <工程> 查看。")
    return item


def slots_of(item):
    return sorted({int(s) for s in item.get("frames") or []} | {int(m["frame"]) for m in item.get("marks") or [] if "frame" in m})


def fixed_shas(item):
    """The frame fingerprints written with the last "fixed" event (None for fixes recorded before they were kept)."""
    last = next((h for h in reversed(item.get("history") or []) if h.get("op") == "fixed"), None)
    return (last or {}).get("frames_sha")


def current_shas(design, slots):
    _, player = _modules()
    return player.frame_shas(design, slots)


def reopen(design, number, reason, by="agent"):
    issues, _ = _modules()
    reason = (reason or "").strip()
    if not reason:
        raise UserError("要写退回的原因，例如 \"撤销了返修，第 21 帧回到修改前\"。")
    return issues.append(design, dict(op="reopen", by=by, issue=int(number), note=reason))


def reopen_changed(design, reason, before=None, numbers=None, slots=None):
    """Fixed issues whose frames no longer show the fix go back to 待修. A fix carries its frames' fingerprints; for an older
    fix without them, before ({slot: fingerprint} taken just before the change) tells which frames the change touched.
    numbers / slots narrow the issues looked at (a repair job: its own issue and any fix of its frame); both None: all.
    Returns the reopened issue numbers."""
    issues, _ = _modules()
    out = []
    for item in issues.replay(design)["issues"]:
        if item["status"] != "fixed":
            continue
        mine = slots_of(item)
        if (numbers is not None or slots is not None) and item["issue"] not in (numbers or ()) \
                and not set(mine) & set(slots or ()):
            continue
        if not mine:
            continue
        now_ = current_shas(design, mine)
        recorded = fixed_shas(item)
        if recorded:
            changed = [int(s) for s, sha in recorded.items() if now_.get(str(s)) != sha]
        elif before is not None:
            changed = [s for s in mine if before.get(str(s)) != now_.get(str(s))]
        else:
            changed = []
        if changed:
            frames = "、".join(str(s + 1) for s in sorted(changed))
            reopen(design, item["issue"], f"{reason}：第 {frames} 帧回到了修改前，之前说的“已修”不算数，重新待修。")
            out.append(item["issue"])
    return out


def fixed_frames_now(design):
    """{slot: fingerprint} of every frame a fixed issue covers, taken before a change that may undo fixes."""
    issues, _ = _modules()
    slots = sorted({s for i in issues.replay(design)["issues"] if i["status"] == "fixed" for s in slots_of(i)})
    return current_shas(design, slots) if slots else {}


def after_undo(design, job, label, before=None):
    """Called by repair undo / rollback after the frame was written back."""
    try:
        return reopen_changed(design, f"{label}（返修单 {job['id']}）", before=before,
                              numbers=[job["issue"]] if job.get("issue") is not None else [], slots=[job["slot"]])
    except UserError:
        return []


def ask(design, number, note):
    issues, _ = _modules()
    note = (note or "").strip()
    if not note:
        raise UserError("要写给玩家的话：看到了什么、为什么没改、需要玩家说明什么。")
    item = _item(design, number)
    if item["status"] in ("verified", "withdrawn"):
        raise UserError(f"#{number} 已经{STATUS_TEXT[item['status']]}，不需要再问玩家。")
    return issues.append(design, dict(op="need_info", by="agent", issue=int(number), note=note))


def cmd_reopen(a):
    row, design = _design(a.project)
    item = _item(design, a.number)
    if item["status"] == "open":
        return emit(dict(project=row["id"], issue=a.number, status="open", changed=False), a.json, f"#{a.number} 本来就是待修。")
    reopen(design, a.number, a.note)
    emit(dict(project=row["id"], issue=a.number, status="open", changed=True), a.json,
         f"#{a.number}（{item['unit']}）已退回待修：{a.note.strip()}")


def cmd_ask(a):
    row, design = _design(a.project)
    item = _item(design, a.number)
    ask(design, a.number, a.note)
    frames = "、".join(str(s + 1) for s in slots_of(item))
    emit(dict(project=row["id"], issue=a.number, status="need_info"), a.json,
         f"#{a.number}（{item['unit']}" + (f" 第 {frames} 帧" if frames else "") + "）记为“看过没改，等玩家说明”。"
         "玩家在工作台能看到这句话；玩家补充说明或退回后它回到待修。")


def register(add):
    sp = add("issue-reopen", cmd_reopen, "把问题单退回待修（撤销了修改、修改没生效）并写明原因")
    sp.add_argument("project")
    sp.add_argument("number", type=int)
    sp.add_argument("note", help="退回的原因")
    sp = add("issue-ask", cmd_ask, "看过但没改：把问题单记为“等玩家说明”，附上给玩家的话（工作台可见）")
    sp.add_argument("project")
    sp.add_argument("number", type=int)
    sp.add_argument("note", help="给玩家的话：看到了什么、为什么没改、要玩家说明什么")
    return sp
