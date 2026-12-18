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

import contextlib
import hashlib
import os
import re
import threading
import time
from pathlib import Path

from .common import UserError, env, now, patch_data, projects, read_json, write_json

IDLE = re.compile("待机|站立|idle|stand", re.I)
RUN = re.compile("跑|奔|run", re.I)
NOT_IDLE = re.compile("抬手|战斗|攻击|受击|起身|倒地")


def path_of(design):
    return env.DESIGN / design / "production.json"


# ---------------------------------------------------------------- one writer at a time
#
# Records that are read, changed and written back (production.json, stage.json, motion reviews and points, the workbench
# decision log) are updated under a lock shared by every process of this workspace, so two commands run side by side never
# drop each other's change. The lock files live in <workspace>/.local/locks (never in a design folder, so snapshots and
# restores do not see them). Re-entrant inside one thread; a lock held longer than `timeout` seconds is an error, not a wait
# forever.

_LOCAL = threading.local()
_THREAD_LOCKS = {}
_GUARD = threading.Lock()


def _lock_file(path):
    key = hashlib.sha1(os.path.normcase(str(Path(path).resolve())).encode("utf-8")).hexdigest()[:20]
    return env.WORK / ".local" / "locks" / f"{key}.lock"


@contextlib.contextmanager
def locked(path, timeout=60.0):
    """Exclusive access to the record at `path` for the duration of the block (all processes of the workspace)."""
    lock_path = _lock_file(path)
    held = getattr(_LOCAL, "held", None)
    if held is None:
        held = _LOCAL.held = {}
    if held.get(lock_path):
        held[lock_path] += 1
        try:
            yield
        finally:
            held[lock_path] -= 1
        return
    with _GUARD:
        thread_lock = _THREAD_LOCKS.setdefault(lock_path, threading.Lock())
    if not thread_lock.acquire(timeout=timeout):
        raise UserError(f"另一个命令正在写同一份记录（{env.rel(path)}），等了 {timeout:g} 秒还没写完。稍后再试。")
    stream = None
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        stream = open(lock_path, "a+b")
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise UserError(f"另一个命令正在写同一份记录（{env.rel(path)}），等了 {timeout:g} 秒还没写完。稍后再试。") from None
                time.sleep(0.02)
        held[lock_path] = 1
        try:
            yield
        finally:
            held.pop(lock_path, None)
            try:
                if os.name == "nt":
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        if stream is not None:
            stream.close()
        thread_lock.release()


def update_json(path, change, default=None):
    """Read the JSON record at `path`, let change(record) edit it in place (or return a new one), write it atomically; all
    under locked(path). Returns the written record."""
    with locked(path):
        record = read_json(path, {} if default is None else default)
        record = record if record is not None else ({} if default is None else default)
        result = change(record)
        record = record if result is None else result
        write_json(path, record)
        return record


def load(design):
    return read_json(path_of(design), {}) or {}


def save(design, plan):
    plan.update(schema=1, updated=now())
    write_json(path_of(design), plan)
    return plan


def clips(design):
    """Action groups of the project: {action name: [frame numbers]} in the order of clips.json, checked (clip_problems):
    a reversed or unreadable range is left out, frames outside the project are dropped, a frame already in an earlier
    clip is not counted twice, a group left with no frame is dropped."""
    return _checked_clips(design)[0]


def clip_problems(design):
    """What is wrong with clips.json, one sentence each (Chinese, for stage's gaps). Empty when it is fine."""
    return _checked_clips(design)[1]


def _checked_clips(design):
    data = read_json(env.DESIGN / design / "clips.json", {}) or {}
    try:
        total = int((patch_data(design) or {}).get("frames") or 0)
    except (TypeError, ValueError, UserError):
        total = 0
    groups, problems, owner, names, last = {}, [], {}, {}, {}
    rows = data.get("clips", []) if isinstance(data, dict) else []
    for k, clip in enumerate(rows if isinstance(rows, list) else []):
        if not isinstance(clip, dict):
            problems.append(f"clips.json 第 {k + 1} 段不是动作分段，没用它。")
            continue
        name = clip.get("action") or clip.get("name") or f"第 {k + 1} 段"
        label = clip.get("name") or name
        try:
            start, end = int(clip["start"]), int(clip["end"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"clips.json 的“{label}”没有写清起止帧（start、end 要是数字），没用这一段。")
            continue
        if start > end:
            problems.append(f"clips.json 的“{label}”起止写反了（start {start} 大于 end {end}），没用这一段。改成 start {end}、end {start}。")
            continue
        # A piece that continues the same-named piece right before it is one action split in the class preset (the female
        # fighter's 跳跃 42–47 + 48): merged without a question. Only a name used again elsewhere is asked about (review3 M2).
        if label in names and last.get(label) != start - 1:
            problems.append(f"clips.json 里有两段重名的“{label}”（文件序号 {names[label]} 和 {start}–{end}），合成了一组：确认是不是同一个动作。")
        names.setdefault(label, f"{start}–{end}")
        last[label] = end
        frames = list(range(start, end + 1))
        outside = [s for s in frames if s < 0 or (total and s >= total)]
        if outside:
            problems.append(f"clips.json 的“{label}”超出了工程的帧（文件序号 {start}–{end}，工程只有 0–{total - 1 if total else '?'}），"
                            f"多出的 {len(outside)} 帧不算在这一组里。")
        frames = [s for s in frames if s not in outside]
        twice = [s for s in frames if s in owner and owner[s] != name]
        if twice:
            others = "、".join(sorted({owner[s] for s in twice}))
            problems.append(f"clips.json 的“{label}”和{others}有重复的帧（第 {twice[0] + 1}"
                            + (f"–{twice[-1] + 1}" if len(twice) > 1 else "") + " 帧），每一帧只能属于一个动作：只算在前面那一组。")
        frames = [s for s in frames if s not in owner or owner[s] == name]
        for s in frames:
            owner[s] = name
        if frames:
            groups.setdefault(name, []).extend(s for s in frames if s not in groups.get(name, []))
    return groups, problems


def reference_index(design, data=None):
    data = data if data is not None else (patch_data(design) or {})
    path = env.MATERIALS / (data.get("materials") or f"{design}_source") / "pilot" / "index.json"
    try:
        return read_json(path, []) or []
    except (OSError, ValueError, UserError):
        return []


_EMPTY = {}   # {(path, mtime_ns, size): True when no pixel is visible}


def _blank(path):
    """True when the PNG has no visible pixel (fully transparent), or cannot be read. Cached by file time and size."""
    try:
        st = path.stat()
    except OSError:
        return True
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in _EMPTY:
        try:
            from PIL import Image
            with Image.open(path) as im:
                im = im.convert("RGBA")
                _EMPTY[key] = im.getchannel("A").getbbox() is None
        except Exception:  # noqa: BLE001 - unreadable is not drawn
            _EMPTY[key] = True
        if len(_EMPTY) > 20000:
            _EMPTY.clear()
    return _EMPTY[key]


def _reference_frame(design, data, slot):
    return env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames" / f"{slot:04d}.png"


def import_in_progress(design):
    """The record of a sheet import that started writing frames and did not finish (killed, crashed), or None."""
    path = env.DESIGN / design / "sheet_import.json"
    try:
        record = read_json(path, None) if path.is_file() else None
    except (OSError, ValueError, UserError):
        record = None
    return record if isinstance(record, dict) and record.get("state") == "writing" else None


def interrupted_import_command(design, pid=None):
    """The command that finishes an unfinished sheet import: the same picture, the same batch (no new image is needed).
    None when no import is unfinished."""
    record = import_in_progress(design)
    if not record:
        return None
    image = record.get("image") or ""
    if not image or not Path(image).is_file():  # the picture was moved: the copy the import kept in sheets/<batch>/sources
        copy = record.get("source_copy")
        image = str(env.WORK / copy) if copy and (env.WORK / copy).is_file() else (image or "<动作表图片>")
    if pid is None:
        pid = next((r["id"] for r in projects() if design in (r.get("designs") or []) or r.get("current") == design), design)
    quoted = f'"{image}"' if " " in image else image
    return f"dnfmodel sheet import {pid} {quoted} --batch {record.get('batch') or 'pilot'}"


def unchecked_import(design):
    """The record of a sheet import that finished writing its frames but was stopped before its check board (review3 L7)."""
    path = env.DESIGN / design / "sheet_import.json"
    try:
        record = read_json(path, None) if path.is_file() else None
    except (OSError, ValueError, UserError):
        record = None
    return record if isinstance(record, dict) and record.get("state") == "done" and record.get("checked") is False else None


def import_checked(design, slots):
    """sheet check has measured these frames: an import stopped before its own check is checked now."""
    record = unchecked_import(design)
    if record and set(record.get("slots") or []) <= set(slots):
        write_json(env.DESIGN / design / "sheet_import.json", dict(record, checked=True, checked_by="sheet check", checked_t=now()))


def interrupted_import_text(design, pid=None):
    """One explanation of an unfinished sheet import, the same in status, stage, export and sheet check (review3 M3)."""
    record = import_in_progress(design)
    from .sheet import frames_text
    if not record:
        record = unchecked_import(design)
        if not record:
            return ""
        frames = [s + 1 for s in record.get("slots") or []]
        if pid is None:
            pid = next((r["id"] for r in projects() if design in (r.get("designs") or []) or r.get("current") == design), design)
        return (f"上次导入动作表（批次 {record.get('batch')}，第 {frames_text(frames)} 帧）帧已经放进工程，但导入后的检查（检查图和动作检查）"
                f"被中断了。不用重新导入：运行 dnfmodel sheet check {pid} --frames {','.join(map(str, frames))} 补上检查，"
                f"再运行 dnfmodel motion {pid}。")
    frames = [s + 1 for s in record.get("slots") or []]
    return (f"上次导入动作表（批次 {record.get('batch')}，第 {frames_text(frames) or '?'} 帧）没做完，这些帧暂时不算画好。"
            f"动作表图片已经有了，不用重新出图，也不用重画：重新运行同一条 sheet import 补完：{interrupted_import_command(design, pid)}"
            f"（导入前的快照：{record.get('snapshot') or '无'}）。")


def drawn(design, data=None):
    """File numbers of the frames that are drawn: a PNG in native_frames with something visible on it (a fully transparent
    frame counts only when the original frame is empty too), not left half-written by an unfinished sheet import."""
    from .common import out_dir
    data = data if data is not None else (patch_data(design) or {})
    out = out_dir(design, data) if data else None
    folder = out / "native_frames" if out else None
    if not folder or not folder.is_dir():
        return set()
    have = set()
    for p in folder.glob("[0-9][0-9][0-9][0-9].png"):
        slot = int(p.stem)
        if _blank(p):
            ref = _reference_frame(design, data, slot)
            if not ref.is_file() or not _blank(ref):
                continue
        have.add(slot)
    unfinished = import_in_progress(design)
    if unfinished:
        have -= set(unfinished.get("slots") or [])
    return have


def _candidates(design, data):
    """(action, slots) pairs the pilot can be made of. clips.json is the project's grouping, so it decides: the reference
    index (materials/<id>_source/pilot/index.json) is written once by `dnfmodel new` and keeps the groups of that day, so
    after the agent regrouped clips.json (the female priest's idle) its names and frames are out of date. It is used only
    without a clips.json."""
    groups = clips(design)
    if groups:
        return list(groups.items())
    return [(p["action"], list(p["slots"])) for p in reference_index(design, data) if p.get("action") and p.get("slots")]


def inferred_actions(design):
    """Names of clips.json groups marked "inferred" (`dnfmodel new` for a class without a hand-written guide)."""
    data = read_json(env.DESIGN / design / "clips.json", {}) or {}
    return {c.get("action") or c["name"] for c in data.get("clips", []) if c.get("inferred")}


def stale_reference(design, data=None):
    """Reference-index groups whose frames differ from clips.json now: {action: (index slots, clips slots or None)}."""
    groups = clips(design)
    out = {}
    for p in reference_index(design, data):
        name, slots = p.get("action"), list(p.get("slots") or [])
        if name and groups and groups.get(name) != slots:
            out[name] = (slots, groups.get(name))
    return out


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
    """The pilot as recorded, else as guessed: dict(actions, slots, source, recorded, approved, approved_record, approval_note).

    approved is the player's approval of the pilot AS IT IS NOW: after a restore to a snapshot without those frames, or with
    other drawings, the old approval stays in the record (approved_record) but no longer counts, and approval_note says why."""
    plan = load(design)
    record = plan.get("pilot") or {}
    if record.get("slots"):
        actions, slots, how = record.get("actions", []), sorted(record["slots"]), record.get("source", "agent")
        recorded = True
    else:
        actions, slots, how = guess_pilot(design, data)
        recorded = False
    given = plan.get("pilot_approved")
    approved, note = given, ""
    if given:
        have = drawn(design, data)
        frames = given.get("frames") or {}
        missing = [s for s in slots if s not in have]
        changed = [int(s) for s, sha in frames.items() if int(s) in have and frame_sha(design, data, int(s)) != sha]
        if missing:
            approved, note = None, f"之前确认的小样现在缺 {len(missing)}/{len(slots)} 帧（恢复了更早的快照？），要重新画好再请玩家确认"
        elif changed:
            approved, note = None, f"小样第 {'、'.join(str(s + 1) for s in sorted(changed)[:8])} 帧和玩家确认时的画面不同，要请玩家再看一遍"
        elif any(str(s) not in frames for s in slots):
            # An approval written by an older tool, without the pixels it was about: nobody can say it is still this drawing.
            approved, note = None, UNRECORDED_TEXT
    return dict(actions=actions, slots=slots, source=how, recorded=recorded, approved=approved, approved_record=given,
                approval_note=note)


def _frames_now(design, data, slots):
    """{slot: sha} of the drawn frames among these: what an approval is about."""
    have = drawn(design, data)
    return {str(s): frame_sha(design, data, s) for s in slots if s in have}


def set_pilot(design, actions=(), slots=(), source="agent"):
    """Fix the pilot to these actions (names from clips.json or the reference index) and/or explicit frame numbers."""
    with locked(path_of(design)):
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
    with locked(path_of(design)):
        info = pilot(design)
        have = drawn(design)
        missing = [i for i in info["slots"] if i not in have]
        if missing:
            raise UserError(f"小样还缺 {len(missing)} 帧（文件序号 {missing[:8]}），玩家还没法确认。")
        plan = load(design)
        if not plan.get("pilot"):
            plan["pilot"] = dict(actions=info["actions"], slots=info["slots"], source=info["source"], t=now())
        groups = clips(design)
        plan["pilot_approved"] = dict(t=now(), source=source, note=note, frames=_frames_now(design, None, info["slots"]))
        for action in info["actions"]:
            plan.setdefault("approved_actions", {})[action] = dict(t=now(), source=source, note=note or "小样确认",
                                                                   frames=_frames_now(design, None, groups.get(action, [])))
            (plan.get("reapproval") or {}).pop(action, None)
        save(design, plan)
        return plan


def approve_actions(design, actions, note="", source="user"):
    with locked(path_of(design)):
        groups = clips(design)
        plan = load(design)
        for name in actions:
            if name not in groups:
                raise UserError(f"没有动作“{name}”。可选：" + "、".join(groups))
            plan.setdefault("approved_actions", {})[name] = dict(t=now(), source=source, note=note,
                                                                 frames=_frames_now(design, None, groups[name]))
            (plan.get("reapproval") or {}).pop(name, None)
        save(design, plan)
        return plan.get("approved_actions", {})


def unlock(design, actions):
    with locked(path_of(design)):
        plan = load(design)
        for name in actions:
            (plan.get("approved_actions") or {}).pop(name, None)
        save(design, plan)
        return plan.get("approved_actions", {})


UNRECORDED_TEXT = "玩家确认时没有记下当时的画面（旧版本的记录），现在的画面是不是玩家看过的那一版没法核对，要请玩家再看一眼"


def _revived(plan, groups, design, data):
    """Actions redrawn after the player's approval (reapproval) whose frames are now byte for byte the ones the player
    approved (a restore or rollback to before the redraw): the approval holds again. {action: the approval record}."""
    out = {}
    for name, again in (plan.get("reapproval") or {}).items():
        previous = (again or {}).get("previous") or {}
        frames = previous.get("frames") or {}
        slots = groups.get(name, [])
        if slots and all(str(s) in frames for s in slots) and all(frame_sha(design, data, s) == frames[str(s)] for s in slots):
            out[name] = previous
    return out


def approvals(design, data=None):
    """The player's approvals that count now: the recorded ones plus redrawn ones whose approved pixels are back."""
    plan = load(design)
    groups = clips(design)
    out = dict(plan.get("approved_actions") or {})
    for name, record in _revived(plan, groups, design, data).items():
        out.setdefault(name, record)
    return out


def protected_slots(design, data=None):
    """Frame numbers of actions the player approved, as they are now: {slot: action}.

    Only a drawing the player saw is protected. A frame that is not there (a restore to an earlier snapshot) or that differs
    from the approved pixels has nothing approved to protect; approval_states() reports those actions for a new look."""
    groups = clips(design)
    have = drawn(design, data)
    out = {}
    for name, given in approvals(design, data).items():
        frames = given.get("frames")
        for i in groups.get(name, []):
            if i not in have:
                continue
            if frames is not None and str(i) in frames and frames[str(i)] != frame_sha(design, data, i):
                continue
            out[i] = name
    return out


def approval_states(design, data=None):
    """{action: current | missing | changed | unrecorded} for every approved action: missing - some approved frames are gone
    (a restore); changed - the frames differ from what the player approved; unrecorded - the approval (an older tool's)
    does not say which pixels it was about, so it cannot count as current. The record itself is never dropped."""
    groups = clips(design)
    have = drawn(design, data)
    out = {}
    for name, given in approvals(design, data).items():
        slots = groups.get(name, [])
        frames = given.get("frames") or {}
        if any(s not in have for s in slots):
            out[name] = "missing"
        elif any(str(s) in frames and frames[str(s)] != frame_sha(design, data, s) for s in slots):
            out[name] = "changed"
        elif any(str(s) not in frames for s in slots):
            out[name] = "unrecorded"
        else:
            out[name] = "current"
    return out


def groups_complete(design, data=None):
    """Actions whose frames are all drawn: the same rule the workbench uses to show an action in partial review."""
    have = drawn(design, data)
    return [a for a, s in clips(design).items() if s and all(i in have for i in s)]


# ---------------------------------------------------------------- grip review
#
# grip-check only sees whether character and weapon pixels meet near the original grip point; a scarf or sleeve over the
# handle passes it. So the tools never take silence for "the fist holds the weapon". Each grip point (hand) of a frame is
#   anchored   - imported with a fist position the agent read from the image, placed on that grip by the tool;
#   looked     - an agent or the player looked at the armed comparison and wrote down what they saw;
#   unverified - imported without either: nobody has checked this hand yet.
# A frame with two grips has two hands, reviewed one by one: an anchor for the first fist says nothing about the second.
# Every record is bound to the frame's pixels (frame_sha): when the frame file changes (a redraw, a repair) the record goes
# stale and counts as unverified again, while the old record stays in history for reference.


def grip_review(design):
    return load(design).get("grip_review") or {}


# ---------------------------------------------------------------- the frame fingerprint
#
# One fingerprint for "these exact pixels" that every record binds to (approvals, agent reviews, motion and grip checks,
# issue scenes, repairs, exports): sha1 of the native frame file, first 16 hex digits - and, when the workbench keeps a pixel
# edit for that frame (design/<design>/workbench/frame_edits/NNNN.json, painted over the file by the workbench, grip-check
# and the NPK build), the edit record (and the layer pictures it is painted on) as well. A frame without an edit keeps the
# plain file hash, so records made before edits were counted stay valid.


def file_sha(path):
    """sha1 of a file's bytes, first 16 hex digits, or None when there is no such file."""
    path = Path(path)
    return hashlib.sha1(path.read_bytes()).hexdigest()[:16] if path.is_file() else None


def edit_record(design, slot):
    """The bytes of the workbench pixel edit of one frame, b"" when there is none."""
    path = env.DESIGN / design / "workbench" / "frame_edits" / f"{int(slot):04d}.json"
    try:
        return path.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return b""


def pixels_sha(frame_path, design, slot):
    """The fingerprint of a frame file plus the workbench edit of that slot (see above). Used by kit/grip_check.py too."""
    frame_path = Path(frame_path)
    if not frame_path.is_file():
        return None
    data = frame_path.read_bytes()
    edit = edit_record(design, slot)
    if not edit.strip():
        return hashlib.sha1(data).hexdigest()[:16]
    digest = hashlib.sha1(data)
    digest.update(b"\0workbench-edit\0" + edit)
    config = env.DESIGN / design / "workbench" / "frame_edit.json"
    if config.is_file():  # a head-layer design: the edit is painted on its layer pictures, which count as well
        try:
            import json
            layers = json.loads(config.read_text("utf-8")).get("layers")
            folder = env.WORK / layers / f"{int(slot):03d}" if isinstance(layers, str) else None
        except (OSError, ValueError, AttributeError):
            folder = None
        for layer in sorted(folder.glob("*.png")) if folder and folder.is_dir() else []:
            digest.update(layer.name.encode("utf-8") + layer.read_bytes())
    return digest.hexdigest()[:16]


def frame_sha(design, data=None, slot=0):
    """The fingerprint of one drawn frame as it is exported (file + workbench edit), or None when it is not drawn."""
    from .common import out_dir
    data = data if data is not None else (patch_data(design) or {})
    path = out_dir(design, data) / "native_frames" / f"{int(slot):04d}.png" if data else None
    if not path:
        return None
    return pixels_sha(path, design, slot)


def frame_image(design, data=None, slot=0):
    """The frame's pixels as the NPK build and the workbench show them (RGBA), or None when it is not drawn."""
    from PIL import Image
    from .common import out_dir
    data = data if data is not None else (patch_data(design) or {})
    path = out_dir(design, data) / "native_frames" / f"{int(slot):04d}.png" if data else None
    if not path or not path.is_file():
        return None
    raw = lambda s: Image.open(path.parent / f"{int(s):04d}.png").convert("RGBA")  # noqa: E731
    if not edit_record(design, slot).strip():
        return raw(slot)
    try:
        import sys
        if str(env.HERE) not in sys.path:
            sys.path.insert(0, str(env.HERE))
        from workbench.frame_edit import FrameEditor
        editor = FrameEditor(env.WORK, design, int(data.get("canvas", 500)), int(data.get("frames") or slot + 1), raw, raw)
        return editor.render(int(slot)).convert("RGBA")
    except (ImportError, ValueError, OSError) as exc:
        raise UserError(f"第 {int(slot) + 1} 帧有工作台手改记录，但读不出来（{exc}）。在工作台重新打开这一帧检查。") from exc


def mark_grips(design, states, source="tool", data=None):
    """states: {slot: (state, note)} where state is one word for every hand, a list with one word per hand (None keeps that
    hand's earlier state), or None to remove the entry (a frame without a grip point)."""
    with locked(path_of(design)):
        plan = load(design)
        review = plan.setdefault("grip_review", {})
        for slot, (state, note) in states.items():
            if state is None:
                review.pop(str(slot), None)
                continue
            sha = frame_sha(design, data, slot)
            old = review.get(str(slot)) or {}
            seen = _seen(old)
            kept = (old if old.get("frame_sha") == sha else seen.get(sha)) if source != "agent" else None
            if kept and kept.get("state") in (None, "unverified"):
                kept = None
            # A tool re-marking a frame (sheet import of the same picture, a restore): what was already looked at on
            # exactly these pixels stays looked at, hand by hand.
            if kept and state == "unverified":
                review[str(slot)] = dict({k: v for k, v in kept.items() if k not in ("previous", "seen")}, frame_sha=sha,
                                         seen=seen, kept_by=source, t_kept=now())
                continue
            if kept and isinstance(state, (list, tuple)):
                had = kept.get("hands") or [kept.get("state")] * len(state)
                state = [had[k] if s in (None, "unverified") and k < len(had) and had[k] not in (None, "unverified") else s
                         for k, s in enumerate(state)]
            if isinstance(state, (list, tuple)):
                before = old.get("hands") or [old.get("state")] * len(state) if old.get("frame_sha") == sha else [None] * len(state)
                hands = [s or (before[k] if k < len(before) else None) or "unverified" for k, s in enumerate(state)]
            else:
                hands = None
            entry = dict(state=_overall(hands) if hands else state, hands=hands, note=note, source=source, t=now(), frame_sha=sha)
            if old and old.get("frame_sha") != sha:
                entry["previous"] = {k: v for k, v in old.items() if k not in ("previous", "seen")}
            entry["seen"] = seen
            review[str(slot)] = entry
        save(design, plan)
        return review


SEEN_KEEP = 8


def _seen(old):
    """{frame_sha: review} of earlier looks at this frame, the record being replaced included (newest last, at most
    SEEN_KEEP): a frame put back to pixels somebody already checked (restore, rollback) is checked again."""
    seen = dict(old.get("seen") or {})
    prev = old.get("previous")
    if prev and prev.get("frame_sha") and prev.get("state") not in (None, "unverified"):
        seen.setdefault(prev["frame_sha"], {k: v for k, v in prev.items() if k not in ("previous", "seen")})
    if old.get("frame_sha") and old.get("state") not in (None, "unverified"):
        seen.pop(old["frame_sha"], None)
        seen[old["frame_sha"]] = {k: v for k, v in old.items() if k not in ("previous", "seen")}
    return dict(list(seen.items())[-SEEN_KEEP:])


def _overall(hands):
    if any(h in (None, "unverified") for h in hands):
        return "unverified"
    # A hidden hand was looked at (it is covered, so there is no hold to judge): neither a passed hold nor a missing check.
    # The frame is "hidden" - looked at, listed apart wherever passed holds are counted.
    if "hidden" in hands:
        return "hidden"
    return "looked" if "looked" in hands else "anchored"


def grip_state(design, data=None, slot=0, review=None):
    """The current review of one frame: dict(state, hands, stale, note). stale: the frame changed after the record."""
    review = review if review is not None else grip_review(design)
    entry = review.get(str(slot))
    if not entry:
        return None
    current = frame_sha(design, data, slot)
    stale = bool(entry.get("frame_sha")) and entry["frame_sha"] != current
    if stale:
        earlier = _seen(entry).get(current)
        if earlier:  # these exact pixels were looked at before (put back by a restore or a rollback)
            entry, stale = dict(earlier, recalled=True), False
    hands = entry.get("hands")
    # Read the overall state from the hands, so records written when a hidden hand still counted as "looked" read right.
    state = "unverified" if stale else (_overall(hands) if hands else entry.get("state"))
    return dict(state=state, hands=["unverified"] * len(hands) if stale and hands else hands, stale=stale,
                note=entry.get("note"), recorded=entry.get("state"))


def _estimated_grip(meta):
    """True when the frame has grip points that only a tool estimated (detected, candidates, estimated=true): nobody put
    them on the original, so a drawing measured against them has not been checked by anyone."""
    try:
        from kit import grips
        parsed = grips.parse(meta)
        return parsed["kind"] == "set" and (parsed["source"] not in grips.CHECKED or bool((meta or {}).get("estimated")))
    except ImportError:  # no kit (a stripped install): read the same fields directly
        meta = meta or {}
        if meta.get("no_grip"):
            return False
        if "grip" in meta:
            return bool(meta.get("grip")) and (meta.get("estimated") or meta.get("grip_source") not in (None, "reference", "agent"))
        return bool(meta.get("grip_candidates"))


def _has_grip(meta):
    """True when the original frame has grip points (from the reference, the agent or only a tool's estimate)."""
    try:
        from kit import grips
        return grips.parse(meta)["kind"] == "set"
    except ImportError:  # no kit (a stripped install): read the same fields directly
        meta = meta or {}
        return not meta.get("no_grip") and bool(meta.get("grip") or meta.get("grip_candidates"))


def unverified_grips(design, data=None):
    """File numbers of drawn frames whose hold (any hand) nobody has checked on the current pixels.

    Two kinds: frames with a review record that is unverified or stale (imported without a fist position, or redrawn since),
    and frames with grip points but no record at all, whichever way they came in: drawn straight into native_frames, copied
    from an older drawing (regression D-2: 234 such frames of a female slayer were not counted because their grip points
    came from the reference sheet; a checked point on the original says nothing about the hand in the new drawing)."""
    data = data if data is not None else (patch_data(design) or {})
    have = set(drawn(design, data))
    review = grip_review(design)
    hints = data.get("review_frames") or {}
    out = []
    for s in have:
        state = grip_state(design, data, s, review) if str(s) in review else None
        if state is not None:
            if state["state"] == "unverified":
                out.append(s)
        elif _has_grip(hints.get(str(s))) or _estimated_grip(hints.get(str(s))):
            out.append(s)
    return sorted(out)


def hidden_grips(design, data=None):
    """File numbers of drawn frames with a hand the agent looked at but could not see (covered): on the current pixels."""
    data = data if data is not None else (patch_data(design) or {})
    have = set(drawn(design, data))
    review = grip_review(design)
    out = []
    for s in have:
        if str(s) in review:
            state = grip_state(design, data, s, review)
            if state and state["state"] == "hidden":
                out.append(s)
    return sorted(out)


def needs_reapproval(design, actions):
    """Approved actions were redrawn on the player's request: unlock them and ask the player to look again."""
    with locked(path_of(design)):
        plan = load(design)
        for name in actions:
            old = (plan.get("approved_actions") or {}).pop(name, None)
            plan.setdefault("reapproval", {})[name] = dict(t=now(), previous=old)
        save(design, plan)


def awaiting_reapproval(design, data=None):
    """Approved actions the player has to look at again: redrawn on request, or changed since the approval (a restore, a
    repair outside sheet import). Actions whose approved frames are simply gone are not here: they are drawn again first."""
    names = reapproval_pending(design, data)
    names += [n for n, state in approval_states(design, data).items() if state in ("changed", "unrecorded") and n not in names]
    return names


def revive_approvals(design, data=None):
    """After a restore or an undo: approvals of redrawn actions whose approved pixels are back become approvals again
    (protected from overwriting, changes after this show as changed). Returns the action names."""
    with locked(path_of(design)):
        plan = load(design)
        back = _revived(plan, clips(design), design, data)
        for name, record in back.items():
            plan.setdefault("approved_actions", {})[name] = dict(record, revived=now())
            plan["reapproval"].pop(name, None)
        if back:
            save(design, plan)
    return sorted(back)


def reapproval_pending(design, data=None):
    """Actions redrawn on request that the player has not looked at again (a redraw taken back by a restore is not)."""
    plan = load(design)
    revived = _revived(plan, clips(design), design, data)
    return [n for n in (plan.get("reapproval") or {}) if n not in revived]
