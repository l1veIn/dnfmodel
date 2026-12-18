"""The plain player view of the review page: what to look at now, what the agent has already checked, and the player's
button decisions. Read only, except the decision log.

Decisions are an append-only log, design/<id>/workbench/decisions.jsonl:
    {"op": "decide", "id": 3, "button": "pilot_continue", ...the scene...}     written by the page
    {"op": "ack", "id": 3, "by": "agent", "note": "..."}                      written by the agent after acting on it
A button never starts production by itself: the page says the decision was recorded and waits for the agent.

    dnfmodel decisions <project> [--all] [--json]                       decisions the agent has not acknowledged
    dnfmodel decisions <project> --ack <n> --note "what was done"       mark one as read and handled
    python scripts/workbench/player.py <design> overview                 what the plain view shows (JSON, development only)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dnfmodel_env import WORK as ROOT, TOOL  # noqa: E402  ROOT is the player workspace; code lives under TOOL
sys.path.insert(0, str(TOOL / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import issues  # noqa: E402

DESIGN = ROOT / "design"
OUTPUT = ROOT / "output"
IMAGES = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
STAGES = ("pilot", "full", "repair")
STAGE_TEXT = {"pilot": "小样", "full": "全套", "repair": "返修"}

# Every button the plain view has. "agent" tells the agent what the player asked for; the page never acts on it itself.
BUTTONS = {
    "pilot_continue": dict(stage="pilot", label="满意，继续全套",
                           agent="玩家满意小样。先用 dnfmodel 记录小样确认（绑定这些帧的 sha），再按计划画全套。"),
    "pilot_change": dict(stage="pilot", label="这里需要修改",
                         agent="玩家指出小样有地方要改，见同时提交的问题单（位置、帧、装备、图层都在单上）。"),
    "pilot_restyle": dict(stage="pilot", label="换一种风格",
                          agent="玩家想换一种画风，先问清或按附言调整设定，再重画小样。不要继续全套。"),
    "full_change": dict(stage="full", label="这里需要修改",
                        agent="玩家在全套里指出要改的地方，见同时提交的问题单。"),
    "full_export": dict(stage="full", label="满意，导出补丁",
                        agent="玩家满意全套，要导出。先查握点和待复核项，再导出 NPK 和对比 GIF；不安装、不上传。"),
    "repair_accept": dict(stage="repair", label="这次可以了",
                          agent="玩家接受这次修改，问题单已标为复核通过。"),
    "repair_previous": dict(stage="repair", label="还是上一个好",
                            agent="玩家觉得修改前更好：恢复修改前的画面（快照或候选里的 before），不要覆盖其他帧。"),
    "repair_more": dict(stage="repair", label="继续调整",
                        agent="玩家要求继续调整，问题单已退回，按附言再改。"),
}
TEXT_LIMIT = 200
SHA_LIMIT = 400
ACK_HINT = "处理后运行：dnfmodel decisions <工程ID> --ack <编号> --note \"做了什么\""


def log_path(ident):
    return DESIGN / ident / "workbench" / "decisions.jsonl"


def _project_id(ident):
    try:
        for row in json.loads((DESIGN / "projects.json").read_text("utf-8"))["projects"]:
            if ident in row.get("designs", []) or row.get("current") == ident:
                return row["id"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return ident


def patch_data(ident):
    try:
        return json.loads((DESIGN / ident / "patch.json").read_text("utf-8-sig"))
    except (OSError, ValueError):
        return {}


def frames_dir(ident, data=None):
    data = data if data is not None else patch_data(ident)
    if not data:
        return None
    return OUTPUT / data.get("out", f"{ident}_v{data.get('version', 1)}") / "native_frames"


def frame_sha(ident, slot, data=None):
    """The fingerprint dnfmodel plan uses for every record (plan.frame_sha: the frame file plus a workbench pixel edit)."""
    folder = frames_dir(ident, data)
    path = folder / f"{int(slot):04d}.png" if folder else None
    if not path or not path.is_file():
        return None
    try:
        from dnfmodel import plan
    except ImportError:  # an old runtime without the plan module: the file alone
        return hashlib.sha1(path.read_bytes()).hexdigest()[:16]
    return plan.pixels_sha(path, ident, slot)


def frame_shas(ident, slots, data=None):
    data = data if data is not None else patch_data(ident)
    return {str(s): frame_sha(ident, s, data) for s in sorted(set(slots))[:SHA_LIMIT]}


# ---------------------------------------------------------------- decisions


def read_log(ident):
    path = log_path(ident)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text("utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue  # a torn last line must not hide the others
    return rows


def decisions(ident, include_done=True):
    """Every decision with its acknowledgement folded in: status "pending" until the agent acks it."""
    out, acks = {}, {}
    for e in read_log(ident):
        if e.get("op") == "decide" and isinstance(e.get("id"), int):
            out[e["id"]] = dict(e, status="pending")
        elif e.get("op") == "ack" and isinstance(e.get("id"), int):
            acks[e["id"]] = e
    for n, ack in acks.items():
        if n in out:
            out[n].update(status="read", ack=dict(t=ack.get("t"), by=ack.get("by"), note=ack.get("note", "")))
    rows = sorted(out.values(), key=lambda d: d["id"])
    return rows if include_done else [d for d in rows if d["status"] == "pending"]


def pending(ident):
    return decisions(ident, include_done=False)


def _now():
    import datetime
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _log_lock(ident):
    """The decision log is numbered by reading it: one writer at a time across processes (dnfmodel plan.locked), and
    across the server's threads (issues.LOCK)."""
    import contextlib
    try:
        from dnfmodel import plan
        return plan.locked(log_path(ident))
    except ImportError:
        return contextlib.nullcontext()


def _append(ident, event):
    path = log_path(ident)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {"t": _now(), **event}
    with issues.LOCK:
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    return event


def _text(value, limit=TEXT_LIMIT):
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("bad text")
    return value


def check(ident, payload, units=None, extra=None):
    """Validate one button press from the page: the event to store (without its number), or ValueError. Writes nothing."""
    button = payload.get("button")
    if button not in BUTTONS:
        raise ValueError(f"unknown button {button!r}")
    spec = BUTTONS[button]
    note = _text(payload.get("note", ""), issues.NOTE_LIMIT)
    data = patch_data(ident)
    event = dict(op="decide", button=button, label=spec["label"], stage=spec["stage"], by="user",
                 project=_project_id(ident), design=ident, note=note, agent_hint=spec["agent"])
    asset, unit_id = payload.get("asset"), payload.get("unit")
    slots = []
    if unit_id is not None:
        if units is None:
            raise ValueError("unit given but the frames could not be read")
        found = units.get((asset, unit_id))
        if found is None:
            raise ValueError("unknown unit")
        event.update(asset=asset, unit=unit_id, frames_version=found.get("version"))
        slots = list(found.get("frames", []))
        frame = payload.get("frame")
        if frame is not None:
            if type(frame) is not int or frame not in slots:
                raise ValueError("frame outside the unit")
            event["frame"] = frame
    if button == "pilot_continue":
        slots = _pilot(ident, data).get("slots") or slots  # an approval is about every pilot frame, as dnfmodel plan records it
    if slots and asset in (None, "character"):
        event["frames_sha"] = frame_shas(ident, slots, data)
    context = issues.clean_context(payload.get("context"))
    if context:
        event["context"] = context
    for key in ("issue",):
        if payload.get(key) is not None:
            if type(payload[key]) is not int:
                raise ValueError(f"bad {key}")
            event[key] = payload[key]
    repair = payload.get("repair")
    if repair is not None:
        if not isinstance(repair, str) or not re.fullmatch(r"[A-Za-z0-9_.\-]{1,60}", repair):
            raise ValueError("bad repair id")
        event["repair"] = repair
    candidate = payload.get("candidate")
    if candidate is not None:
        event["candidate"] = _text(candidate, 120)
    key = payload.get("key")
    if key is not None:
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.:\-]{1,80}", key):
            raise ValueError("bad key")
        event["key"] = key
    event.update(extra or {})
    return event


def record(ident, payload, units=None, extra=None):
    """Validate one button press from the page and append it. units: {(asset, unit): unit} from the worker, or None when
    the decision names no unit. Returns the stored event."""
    return append_decision(ident, check(ident, payload, units, extra))


def append_decision(ident, event):
    """Number and append a decision that check() accepted."""
    with issues.LOCK, _log_lock(ident):
        event["id"] = max((d.get("id", 0) for d in read_log(ident) if d.get("op") == "decide"), default=0) + 1
        return _append(ident, event)


def find_key(ident, key):
    """The decision recorded with this idempotency key, or None."""
    if not key:
        return None
    return next((d for d in reversed(read_log(ident)) if d.get("op") == "decide" and d.get("key") == key), None)


class UnknownDecision(ValueError):
    """No decision with this number in the log."""


def ack(ident, number, note="", by="agent"):
    rows = decisions(ident)
    known = [d["id"] for d in rows]
    if number not in known:
        raise UnknownDecision(f"没有工作台决定 #{number}。" + (f"现有：{'、'.join(f'#{n}' for n in known[-10:])}。" if known else
                                                                 "工作台里还没有玩家的决定。"))
    done = next(d for d in rows if d["id"] == number)
    if done["status"] == "read":
        raise UnknownDecision(f"工作台决定 #{number} 已经记过处理（{done['ack'].get('t')}：{done['ack'].get('note')}），没有再记。"
                              "要补充说明请写在问题单或快照说明里。")
    return _append(ident, dict(op="ack", id=number, by=by, note=note))


# ---------------------------------------------------------------- what the agent has checked


def _pilot(ident, data):
    try:
        from dnfmodel import plan
        info = plan.pilot(ident, data or None)
        return dict(actions=list(info.get("actions") or []), slots=list(info.get("slots") or []),
                    approved=bool(info.get("approved")), note=info.get("approval_note") or "", recorded=bool(info.get("recorded")))
    except Exception as exc:  # noqa: BLE001 - an old runtime without the plan module: show what the files say
        record_ = {}
        try:
            record_ = json.loads((DESIGN / ident / "production.json").read_text("utf-8")).get("pilot") or {}
        except (OSError, ValueError):
            pass
        return dict(actions=list(record_.get("actions") or []), slots=list(record_.get("slots") or []), approved=False,
                    note="", recorded=bool(record_), error=str(exc)[:200])


def _jsonable(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _pick(raw, *keys):
    for key in keys:
        if isinstance(raw, dict) and raw.get(key) not in (None, "", [], {}):
            return raw[key]
    return None


def _label(value):
    if isinstance(value, dict):
        return str(value.get("label") or value.get("text") or value.get("title") or value.get("id") or value.get("name") or "")
    return "" if value is None else str(value)


PILOT_PHASES = ("setup", "phase1a", "await_scope", "stopped")
FULL_PHASES = ("phase1b", "phase2", "final", "done")


def stage_checks(ident, data):
    """stage.summary(design, data), passed through, plus a reading the page can show. Missing or broken: one plain line.
    Keys read (dnfmodel/stage.py): phase, phase_text, counts{groups, drawn, machine, agent, player}, waiting[{kind, text,
    actions, blocking}], repairs{escalated}, next, self_check. Anything else is only passed on in raw."""
    try:
        from dnfmodel import stage
        raw = _jsonable(stage.summary(ident, data))
    except Exception as exc:  # noqa: BLE001 - the stage module may not exist yet or may fail on an old project
        return dict(available=False, message="检查状态暂不可用", detail=f"{type(exc).__name__}: {exc}"[:200])
    if not isinstance(raw, dict):
        return dict(available=False, message="检查状态暂不可用", detail="stage.summary did not return a dict")
    phase = raw.get("phase") if isinstance(raw.get("phase"), str) else _label(_pick(raw, "stage", "current"))
    waiting = raw.get("waiting") if isinstance(raw.get("waiting"), list) else []
    waiting = [w if isinstance(w, dict) else dict(text=str(w)) for w in waiting if w]
    escalated = ((raw.get("repairs") or {}).get("escalated") or []) if isinstance(raw.get("repairs"), dict) else []
    counts = raw.get("counts") if isinstance(raw.get("counts"), dict) else {}
    counts = {k: v for k, v in counts.items() if isinstance(v, int) and not isinstance(v, bool)}
    return dict(available=True, phase=phase or "", stage=raw.get("phase_text") or phase or "",
                next=_label(raw.get("next")), self_check=_label(raw.get("self_check")), counts=counts,
                waiting=waiting, escalated=[e for e in escalated if isinstance(e, dict)], raw=raw)


def _sha16(path):
    return hashlib.sha1(path.read_bytes()).hexdigest()[:16] if path.is_file() else None


def motion_checks(ident, data):
    """design/<id>/motion/report.json read the way dnfmodel reads it (motion.current_state): a group counts as passed or
    flagged only on the frames, action groups and rules it was measured with; otherwise it is stale (to measure again)."""
    path = DESIGN / ident / "motion" / "report.json"
    if not path.is_file():
        return dict(state="missing", text="还没做动作测量。")
    try:
        report = json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return dict(state="broken", text="动作测量报告读不出来，需要 Agent 重新测量。")
    try:
        from dnfmodel import motion, plan
        states = motion.current_state(ident, data or None)
        complete = set(plan.groups_complete(ident, data or None))
    except Exception as exc:  # noqa: BLE001 - without the motion module nothing can be called checked
        return dict(state="broken", text="动作测量状态读不出来，需要 Agent 重新测量。", detail=f"{type(exc).__name__}: {exc}"[:200])
    current = {a for a, v in states.items() if v in ("pass", "flag", "no_data")}
    open_findings = [dict(id=f.get("id"), action=g.get("action"), severity=f.get("severity"), text=f.get("suggestion") or
                          f.get("check") or "", frames=f.get("frames"))
                     for g in report.get("groups", []) if g.get("action") in current
                     for f in g.get("findings", []) if f.get("status") == "open"]
    ident_open = [f for f in (report.get("identity") or {}).get("findings", []) if f.get("status") == "open"
                  and f.get("action") in current | {"人物一致性"}]
    clips_same = report.get("clips_sha") in (None, _sha16(DESIGN / ident / "clips.json"))
    return dict(state="ok", t=report.get("t"), checked=len(current),
                flagged=[a for a, v in states.items() if v == "flag"], passed=[a for a, v in states.items() if v == "pass"],
                no_data=[a for a, v in states.items() if v == "no_data"],
                not_drawn=[a for a, v in states.items() if v == "unchecked" and a not in complete],
                unchecked=[a for a, v in states.items() if v == "unchecked" and a in complete],
                stale=[a for a, v in states.items() if v == "stale"], clips_changed=not clips_same,
                open=len(open_findings) + len(ident_open),
                problems=sum(f.get("severity") == "problem" for f in open_findings + ident_open),
                findings=open_findings[:20], note=report.get("note", ""))


def grip_checks(ident, data):
    """Grip check reports; stale when the frames they measured changed since (by fingerprint, as dnfmodel status reads them:
    a restore brings back old files with old times, so file times alone are not trusted)."""
    out_folder = frames_dir(ident, data)
    out_folder = out_folder.parent if out_folder else None
    rows = []
    newest = 0
    if out_folder and (out_folder / "native_frames").is_dir():
        newest = max((p.stat().st_mtime for p in (out_folder / "native_frames").glob("[0-9][0-9][0-9][0-9].png")), default=0)
    try:
        from dnfmodel import status
        known = {r["weapon"]: r for r in status._grip(out_folder, ident, data or None)} if out_folder else {}  # noqa: SLF001
    except Exception:  # noqa: BLE001 - an old runtime: fall back to file times
        known = None
    for path in sorted((out_folder / "qa" / "grip").glob("*/report.json")) if out_folder else []:
        try:
            r = json.loads(path.read_text("utf-8-sig"))
        except (OSError, ValueError):
            rows.append(dict(weapon=path.parent.name, broken=True))
            continue
        info = (known or {}).get(path.parent.name)
        stale = bool(info["stale"]) if info is not None else path.stat().st_mtime < newest
        rows.append(dict(weapon=path.parent.name, frames=r.get("frames"), total=r.get("total"),
                         flagged=len(r.get("flagged") or []), manual=len(r.get("manual") or []),
                         missing=len(r.get("missing") or []), stale=stale,
                         stale_frames=(info or {}).get("stale", [])[:40],
                         t=time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))))
    return dict(state="ok" if rows else "missing", reports=rows,
                text="" if rows else "还没做握点检查。",
                note="握点检查只看装备和手的像素是否挨着，0 告警不等于两只手都贴合，常用动作仍要看图。")


# ---------------------------------------------------------------- repair candidates


def _classify(rel):
    low = rel.lower()
    if low.endswith(".gif") or "loop" in low or "循环" in rel:
        return "loop"
    if any(w in low for w in ("before", "orig", "old", "prev")) or "修改前" in rel or "原" in rel:
        return "before"
    if any(w in low for w in ("region", "diff", "mask", "area", "crop")) or "区域" in rel:
        return "region"
    if any(w in low for w in ("after", "cand", "new", "fixed", "result")) or "修改后" in rel or "候选" in rel:
        return "after"
    return "other"


def repairs(ident):
    """design/<id>/repair/<单号>/ as the repair step leaves it. The layout may still change, so read what is there: any JSON
    for slots/region/issue, images sorted by their names (before / after / region / loop). Unknown parts are left out."""
    root = DESIGN / ident / "repair"
    out = []
    if not root.is_dir():
        return out
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,60}", folder.name):
            continue
        manifest = {}
        for name in ("candidate.json", "repair.json", "manifest.json", "index.json", "result.json"):
            if (folder / name).is_file():
                try:
                    manifest = json.loads((folder / name).read_text("utf-8-sig"))
                    break
                except (OSError, ValueError):
                    continue
        if not manifest:
            for path in sorted(folder.glob("*.json")):
                try:
                    manifest = json.loads(path.read_text("utf-8-sig"))
                    break
                except (OSError, ValueError):
                    continue
        manifest = manifest if isinstance(manifest, dict) else {}
        files = {"before": [], "after": [], "region": [], "loop": [], "other": []}
        for path in sorted(folder.rglob("*"))[:200]:
            if path.is_file() and path.suffix.lower() in IMAGES:
                rel = path.relative_to(root).as_posix()
                files[_classify(path.relative_to(folder).as_posix())].append(rel)
        issue = manifest.get("issue")
        if not isinstance(issue, int):
            digits = re.match(r"(\d+)", folder.name)
            issue = int(digits.group(1)) if digits else None
        keep = {k: manifest[k] for k in ("slots", "frames", "region", "box", "status", "note", "unit", "action", "scope", "level",
                                         "candidates", "chosen", "t") if k in manifest}
        out.append(dict(id=folder.name, issue=issue, manifest=_jsonable(keep), files={k: v[:12] for k, v in files.items() if v}))
    return out


def repair_file(ident, rel):
    root = (DESIGN / ident / "repair").resolve()
    path = (root / rel).resolve()
    if root not in path.parents or not path.is_file() or path.suffix.lower() not in IMAGES:
        raise KeyError(rel)
    return path, IMAGES[path.suffix.lower()]


# ---------------------------------------------------------------- the overview the plain page reads


def overview(ident):
    if not (DESIGN / ident / "patch.json").exists():
        raise KeyError(ident)
    data = patch_data(ident)
    pilot = _pilot(ident, data)
    folder = frames_dir(ident, data)
    have = {int(p.stem) for p in folder.glob("[0-9][0-9][0-9][0-9].png")} if folder and folder.is_dir() else set()
    pilot["drawn"] = sum(1 for s in pilot["slots"] if s in have)
    state = issues.replay(ident)
    fixed = [i for i in state["issues"] if i["status"] == "fixed"]
    open_ = [i for i in state["issues"] if i["status"] == "open"]
    asked = [i for i in state["issues"] if i["status"] == "need_info"]
    stage = stage_checks(ident, data)
    found = repairs(ident)
    rows = decisions(ident)
    # Which part of the plain view comes first. The stage module decides when it can; otherwise the files do.
    guess = "pilot"
    # The player's own fixed issues wait for the player's look. Repairs the agent made on its own before the player approved
    # the pilot are not a stage of their own: the pilot (with its buttons) stays in front, with a link to the before/after.
    if fixed or (found and (pilot["approved"] or not pilot["slots"])):
        guess = "repair"
    elif pilot["approved"] or (data.get("frames") and len(have) > len(pilot["slots"] or [])) or not pilot["slots"]:
        guess = "full"
    exported = (stage.get("raw") or {}).get("exported") if stage.get("available") else None
    exported = exported if isinstance(exported, dict) else None
    if guess == "repair" and not fixed and exported and exported.get("current"):
        # Exported from exactly these frames, nothing of the player's waits for a look: the finished result comes first.
        # The agent's own earlier repairs stay reachable in the 返修 tab.
        guess = "full"
    current = guess
    if stage.get("available") and guess != "repair":
        if stage["phase"] in PILOT_PHASES:
            current = "pilot"
        elif stage["phase"] in FULL_PHASES:
            current = "full"
    # The stage module also knows when an approved pilot action was redrawn since: the player has to look again.
    again = {a for w in stage.get("waiting") or [] if w.get("kind") == "reapprove" for a in (w.get("actions") or [])}
    pilot["look_again"] = [a for a in pilot["actions"] if a in again]
    questions = []
    for w in stage.get("waiting") or []:
        acts = w.get("actions") if isinstance(w.get("actions"), list) else []
        questions.append(dict(kind="stage", what=w.get("kind"), blocking=bool(w.get("blocking")),
                              text=w.get("player") or _label(w) or json.dumps(w, ensure_ascii=False)[:200],   # player words (review3 L4)
                              unit=w.get("unit") or w.get("action") or (acts[0] if acts else None),
                              frame=w.get("frame") if type(w.get("frame")) is int else None))
    for r in stage.get("escalated") or []:
        frames = r.get("frames") if isinstance(r.get("frames"), list) else []
        questions.append(dict(kind="stage", what="repair", text=f"{r.get('action', '')} 第 {r.get('frames_text') or frames} 帧自动修了"
                              f" {r.get('attempts', '?')} 次还不理想，请你看一眼选哪个", unit=r.get("action"),
                              frame=frames[0] - 1 if frames and type(frames[0]) is int else None))
    for i in asked:
        reply = next((h.get("note", "") for h in reversed(i["history"]) if h["op"] == "need_info"), "")
        questions.append(dict(kind="need_info", issue=i["issue"], unit=i["unit"], asset=i["asset"],
                              frame=(i["marks"][0]["frame"] if i["marks"] else i["frames"][0] if i["frames"] else None),
                              text=f"第 {i['issue']} 号问题看过了，还没改，想先问你：{reply or '（没有文字）'} 请在聊天里或专业视图里说明一下。"))
    for i in fixed:
        questions.append(dict(kind="review", issue=i["issue"], unit=i["unit"], asset=i["asset"],
                              frame=(i["marks"][0]["frame"] if i["marks"] else i["frames"][0] if i["frames"] else None),
                              text=f"第 {i['issue']} 号问题已经改好，请你看一眼：" + (i.get("note") or "（没有文字）")))
    if exported:
        files = exported.get("files") if isinstance(exported.get("files"), dict) else {}
        exported = dict(current=bool(exported.get("current")), t=exported.get("t"), folder=files.get("folder") or exported.get("folder"),
                        npk=files.get("npk"), gif=files.get("gif"), preview=files.get("preview"), install=files.get("install"))
    return dict(design=ident, project=_project_id(ident), title=data.get("title", ident), stage=current, stage_guess=guess,
                exported=exported,
                stage_text=STAGE_TEXT[current], pilot=pilot, frames=dict(total=data.get("frames"), drawn=len(have)),
                issues=dict(open=len(open_), fixed=len(fixed), need_info=len(asked)),
                checks=dict(stage=stage, motion=motion_checks(ident, data), grip=grip_checks(ident, data)),
                questions=questions[:5], more_questions=max(0, len(questions) - 5),
                repairs=found, fixed_issues=[dict(issue=i["issue"], asset=i["asset"], unit=i["unit"], frames=i["frames"],
                                                  marks=i["marks"], note=i.get("note", ""), context=i.get("context"),
                                                  fixed_note=next((h.get("note", "") for h in reversed(i["history"])
                                                                   if h["op"] == "fixed"), ""),
                                                  repro=issues.repro(ident, i)) for i in fixed],
                decisions=dict(pending=[d for d in rows if d["status"] == "pending"][-10:], recent=rows[-5:]),
                buttons={k: dict(label=v["label"], stage=v["stage"]) for k, v in BUTTONS.items()})


# ---------------------------------------------------------------- command line


def as_text(rows):
    if not rows:
        return "工作台里没有等待 Agent 读取的玩家决定。"
    lines = []
    for d in rows:
        where = ""
        if d.get("unit"):
            where = f" {d['unit']}" + (f" 第 {d['frame'] + 1} 帧（文件序号 {d['frame']}）" if isinstance(d.get("frame"), int) else "")
        ctx = d.get("context") or {}
        if ctx.get("weapon_label") or ctx.get("weapon"):
            where += f" 装备 {ctx.get('weapon_label') or ctx.get('weapon')}"
        state = "等待 Agent 读取" if d["status"] == "pending" else f"已读 {d['ack'].get('t', '')}：{d['ack'].get('note', '')}"
        lines.append(f"决定 #{d['id']} [{state}] {d['t']} 玩家点了「{d['label']}」{where}"
                     + (f"，附言：{d['note']}" if d.get("note") else "")
                     + (f"，问题单 #{d['issue']}" if d.get("issue") else "") + (f"，返修 {d['repair']}" if d.get("repair") else ""))
        lines.append(f"    → {d.get('agent_hint', '')}")
    lines.append(ACK_HINT)
    return "\n".join(lines)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 2:
        raise SystemExit(__doc__)
    ident, cmd = args[0], args[1]
    if not (DESIGN / ident / "patch.json").exists():
        raise SystemExit(f"no project design/{ident}")
    if cmd == "decisions":
        rows = decisions(ident, include_done="--all" in sys.argv)
        print(json.dumps(rows, ensure_ascii=False, indent=1) if "--json" in sys.argv else as_text(rows))
        return
    if cmd == "ack":
        print(json.dumps(ack(ident, int(args[2]), args[3] if len(args) > 3 else ""), ensure_ascii=False))
        return
    if cmd == "overview":
        print(json.dumps(overview(ident), ensure_ascii=False, indent=1))
        return
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
