"""Review verdicts and issues of one patch project, as an append-only event log: design/<id>/workbench/issues.jsonl.

The current state is replayed from the events, so history is never lost. Frame numbers are tool numbers (from 0);
pages show them one higher, as the user counts.

    python scripts/workbench/issues.py <id> list [--all]          open, fixed-but-not-verified and reopened issues
    python scripts/workbench/issues.py <id> fixed <n> "what was done"
    python scripts/workbench/issues.py <id> note <n> "comment"
    python scripts/workbench/issues.py <id> import-review          one-time import of the old design/<id>/review.json
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dnfmodel_env import WORK as ROOT, TOOL  # noqa: E402  ROOT is the player workspace; code lives under TOOL
DESIGN = ROOT / "design"
LOCK = threading.RLock()  # re-entrant: the server holds it across numbering and appending a new issue
NOTE_LIMIT = 5000
MARK_LIMIT = 40
# The page records the user's verdicts. Assistants record fixes and notes.
USER_OPS = {"open", "reopen", "verify", "withdraw", "pass", "clear", "note"}
CLAUDE_OPS = {"fixed", "note", "need_info", "reopen"}
# need_info: the agent looked, changed nothing and asks the player to explain (dnfmodel issue-ask); the player's note or
# reopen sends it back to the agent.
STATUS_TEXT = {"open": "待修", "fixed": "已修待复核", "need_info": "看过没改，等玩家说明", "verified": "已复核", "withdrawn": "已撤回"}
# The scene the player was looking at when they opened an issue, so a later session can show exactly the same picture.
# Older issues have none of this and stay readable.
CONTEXT_TEXT = {"mode": 20, "weapon": 60, "weapon_label": 60, "weapon_kind": 60, "equipment": 120, "view": 20, "backdrop": 20,
                "stage": 20, "preview_signature": 40, "speed_text": 60, "hash": 600}
CONTEXT_NUMBER = {"frame": int, "k": int, "zoom": float, "fps": float, "weapon_layers_total": int}
CONTEXT_FLAG = ("grip_focus", "playing")
# weapon_layers: the preview composes up to 16 layers per weapon (character_preview.py, overlay_only); a longer list is cut
# to that many with the full count kept, never refused (the player could not report the problem at all).
CONTEXT_LIST = {"weapon_layers": 16}
VIEW_TEXT = {"side": "并排", "overlay": "叠加", "new": "只看新版"}


def clean_context(context):
    """Only known keys with plain values; anything else is dropped, a wrong type is refused."""
    if context in (None, {}):
        return {}
    if not isinstance(context, dict):
        raise ValueError("bad context")
    clean = {}
    for key, limit in CONTEXT_TEXT.items():
        value = context.get(key)
        if value is None or value == "":
            continue
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"bad context {key}")
        clean[key] = value
    for key, kind in CONTEXT_NUMBER.items():
        value = context.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not -1e6 < value < 1e6:
            raise ValueError(f"bad context {key}")
        clean[key] = int(value) if kind is int else round(float(value), 3)
    for key in CONTEXT_FLAG:
        if key in context:
            if not isinstance(context[key], bool):
                raise ValueError(f"bad context {key}")
            clean[key] = context[key]
    for key, limit in CONTEXT_LIST.items():
        value = context.get(key)
        if value is None:
            continue
        if not isinstance(value, list) or len(value) > 200 or not all(isinstance(v, str) and len(v) <= 60 for v in value):
            raise ValueError(f"bad context {key}")
        clean[key] = value[:limit]
        if len(value) > limit:
            clean[f"{key}_total"] = len(value)
    layers = context.get("layers")
    if layers is not None:
        if not isinstance(layers, dict) or len(layers) > 12:
            raise ValueError("bad context layers")
        clean["layers"] = {}
        for k, v in layers.items():
            if not isinstance(k, str) or len(k) > 30 or not isinstance(v, (bool, str)) or (isinstance(v, str) and len(v) > 60):
                raise ValueError("bad context layers")
            clean["layers"][k] = v
    return clean


def repro(ident, issue):
    """The review page address that reopens the issue as it was opened: project, action, frame, weapon, layers, view."""
    from urllib.parse import urlencode
    ctx = issue.get("context") or {}
    marks, frames = issue.get("marks") or [], issue.get("frames") or []
    frame = ctx.get("frame") if isinstance(ctx.get("frame"), int) else marks[0]["frame"] if marks else frames[0] if frames else None
    query = dict(p=ident, a=issue.get("asset", "character"), u=issue.get("unit", ""))
    if frame is not None:
        query["f"] = frame
    if ctx.get("weapon"):
        query["w"] = ctx["weapon"]
    layers = ctx.get("layers") or {}
    if "weapon" in layers:
        query["wo"] = int(bool(layers["weapon"]))
    if "front" in layers:
        query["ft"] = int(bool(layers["front"]))
    for key, short in (("view", "view"), ("fps", "fps"), ("backdrop", "bd")):
        if ctx.get(key) is not None:
            query[short] = ctx[key] if not isinstance(ctx[key], float) or not ctx[key].is_integer() else int(ctx[key])
    if ctx.get("grip_focus"):
        query["gf"] = 1
    query.update(issue=issue.get("issue"), mode="pro")
    return "/review#" + urlencode(query)


def context_text(issue):
    """One line of the scene for the agent: weapon, layers, view, version."""
    ctx = issue.get("context") or {}
    if not ctx:
        return ""
    parts = []
    if ctx.get("weapon_label") or ctx.get("weapon"):
        more = (ctx.get("weapon_layers_total") or 0) - len(ctx.get("weapon_layers") or [])
        parts.append(f"装备 {ctx.get('weapon_label') or ctx.get('weapon')}"
                     + (f"（{'、'.join(ctx['weapon_layers'])}" + (f"，另有 {more} 层未记录" if more > 0 else "") + "）"
                        if ctx.get("weapon_layers") else ""))
    layers = ctx.get("layers") or {}
    if layers:
        names = {"weapon": "装备层", "front": "前景试验"}
        parts.append("图层 " + "，".join(f"{names.get(k, k)}{'开' if v is True else '关' if v is False else v}" for k, v in layers.items()))
    if ctx.get("view"):
        parts.append(VIEW_TEXT.get(ctx["view"], ctx["view"]))
    if ctx.get("zoom"):
        parts.append(f"放大 {ctx['zoom']:g}×")
    if ctx.get("fps"):
        parts.append(f"速度 {ctx['fps']:g}")
    if ctx.get("grip_focus"):
        parts.append("握点特写")
    if ctx.get("mode"):
        parts.append({"simple": "简洁视图", "pro": "专业视图"}.get(ctx["mode"], ctx["mode"]))
    shas = issue.get("frames_sha") or {}
    if shas:
        parts.append("画面 " + " ".join(f"{int(s) + 1}:{v or '缺帧'}" for s, v in list(shas.items())[:4]))
    return "；".join(parts)


def log_path(ident):
    return DESIGN / ident / "workbench" / "issues.jsonl"


def read_events(ident):
    path = log_path(ident)
    if not path.exists():
        return []
    events = []
    for line in path.read_text("utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))
    return events


def append(ident, event):
    """One line per event, flushed and fsynced, under a lock so two writers cannot interleave."""
    path = log_path(ident)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), **event}
    line = json.dumps(event, ensure_ascii=False)
    with LOCK:
        with path.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    return event


def replay(ident):
    """State from the events: per unit the verdict, per issue its status and history."""
    units, issues = {}, {}
    for e in read_events(ident):
        op = e["op"]
        if op in ("pass", "clear"):
            key = f"{e['asset']}/{e['unit']}"
            units[key] = dict(verdict="pass" if op == "pass" else "", version=e.get("frames_version"), t=e["t"])
        elif op == "open":
            issues[e["issue"]] = dict(issue=e["issue"], asset=e["asset"], unit=e["unit"], frames=e.get("frames", []), marks=e.get("marks", []),
                                      note=e.get("note", ""), status="open", opened=e["t"], history=[e])
            for key in ("context", "frames_version", "frames_sha"):  # absent in issues opened before the scene was kept
                if e.get(key) is not None:
                    issues[e["issue"]][key] = e[key]
        elif e.get("issue") in issues:
            item = issues[e["issue"]]
            item["history"].append(e)
            if op == "fixed":
                item.update(status="fixed", fixed_version=e.get("frames_version"))
            elif op == "reopen":
                item["status"] = "open"
            elif op == "need_info":
                item["status"] = "need_info"
            elif op == "note" and e.get("by") == "user" and item["status"] == "need_info":
                item["status"] = "open"  # the player explained: back to the agent
            elif op == "verify":
                item["status"] = "verified"
            elif op == "withdraw":
                item["status"] = "withdrawn"
    return dict(units=units, issues=sorted(issues.values(), key=lambda i: i["issue"]))


def next_issue(ident):
    numbers = [e["issue"] for e in read_events(ident) if e["op"] == "open"]
    return max(numbers, default=0) + 1


def unit_summary(state, asset, unit, version=None):
    """What the list shows for a unit: needs-recheck beats pass, open issues beat everything."""
    mine = [i for i in state["issues"] if i["asset"] == asset and i["unit"] == unit]
    open_ = sum(1 for i in mine if i["status"] == "open")
    fixed = sum(1 for i in mine if i["status"] == "fixed")
    verdict = state["units"].get(f"{asset}/{unit}", {})
    status = ""
    if verdict.get("verdict") == "pass":
        status = "recheck" if version is not None and verdict.get("version") not in (None, version) else "pass"
    if fixed:
        status = "fixed"
    if open_:
        status = "open"
    return dict(status=status, open=open_, fixed=fixed, total=len(mine))


def validate(event, units, by="user"):
    """Check a page's event against the project's real units and frames, so a stray request cannot write anything odd. Returns the clean event."""
    op = event.get("op")
    if op not in (USER_OPS if by == "user" else CLAUDE_OPS):
        raise ValueError(f"op {op!r} not allowed")
    note = event.get("note", "")
    if not isinstance(note, str) or len(note) > NOTE_LIMIT:
        raise ValueError("bad note")
    clean = dict(op=op, by=by)
    if note:
        clean["note"] = note
    if op in ("open", "pass", "clear"):
        asset, unit = event.get("asset"), event.get("unit")
        found = units.get((asset, unit))
        if found is None:
            raise ValueError("unknown unit")
        clean.update(asset=asset, unit=unit, frames_version=found["version"])
        if op == "open":
            frames = event.get("frames", [])
            if not isinstance(frames, list) or not set(frames) <= set(found["frames"]):
                raise ValueError("frames outside the unit")
            marks = event.get("marks", [])
            if not isinstance(marks, list) or len(marks) > MARK_LIMIT:
                raise ValueError("bad marks")
            clean_marks = []
            for m in marks:
                if not isinstance(m, dict) or m.get("frame") not in found["frames"]:
                    raise ValueError("mark outside the unit")
                # r is the circle the player drew; w/h, when given, a rectangle around (x, y): the range of the problem
                clean_marks.append({k: int(m[k]) for k in ("frame", "x", "y", "r", "w", "h")
                                    if isinstance(m.get(k), (int, float)) and not isinstance(m.get(k), bool)})
            if not note.strip() and not frames and not clean_marks:
                raise ValueError("an issue needs a note, a frame or a mark")
            clean.update(frames=sorted(set(frames)), marks=clean_marks)
            context = clean_context(event.get("context"))
            if context:
                if "frame" in context and context["frame"] not in found["frames"]:
                    raise ValueError("context frame outside the unit")
                clean["context"] = context
    else:
        if not isinstance(event.get("issue"), int):
            raise ValueError("issue number required")
        clean["issue"] = event["issue"]
        if "frames_version" in event and isinstance(event["frames_version"], (int, float, str)):
            clean["frames_version"] = event["frames_version"]
    return clean


# ---------------------------------------------------------------- command line


WHO = {"user": "玩家", "codex": "Agent", "agent": "Agent", "tool": "工具"}
OP_TEXT = {'open': '提出', 'fixed': '已修', 'reopen': '退回', 'need_info': '要补充说明', 'note': '备注', 'verify': '复核通过', 'withdraw': '撤回', 'pass': '通过', 'clear': '清除'}


def cmd_list(ident, show_all=False):
    state = replay(ident)
    rows = [i for i in state["issues"] if show_all or i["status"] in ("open", "fixed", "need_info")]
    if not rows:
        print("没有待处理的问题。" if not show_all else "还没有问题单。")
    for i in rows:
        # Character frames are sprite slots, shown as the user counts them; other assets number frames inside one IMG.
        label = (lambda f: f"{f}(第{f + 1}帧)") if i["asset"] == "character" else (lambda f: f"#{f}")
        frames = ", ".join(label(f) for f in i["frames"])
        marks = "；".join(f"{label(m['frame'])} 坐标 ({m['x']},{m['y']}) 半径 {m.get('r', 0)}" for m in i["marks"])
        reopened = sum(1 for h in i["history"] if h["op"] == "reopen")
        print(f"#{i['issue']} [{STATUS_TEXT[i['status']]}{'，退回 ' + str(reopened) + ' 次' if reopened else ''}] {i['asset']}/{i['unit']}"
              + (f"  帧 {frames}" if frames else "") + (f"  标记 {marks}" if marks else ""))
        scene = context_text(i)
        if scene:
            print(f"    现场：{scene}")
        if i["status"] in ("open", "fixed"):
            # The link opens the professional view: only it can land on one frame and weapon. Say so when the player
            # used the plain view, so nobody thinks the link is the page the player saw (review3 L11).
            plain = (i.get("context") or {}).get("mode") == "simple"
            print(f"    复现：{repro(ident, i)}")
            if plain:
                print("    （玩家当时用的是简洁视图；这个链接打开专业视图里的同一帧、同一件装备）")
        for h in i["history"]:
            if h.get("note"):
                print(f"    {h['t']} {WHO.get(h['by'], h['by'])} {OP_TEXT.get(h['op'], h['op'])}：{h['note']}")
    # A historical pass is no longer effective when the unit has an open or
    # fixed-but-unverified issue. Match the review board's status precedence.
    verdicts = {k: v for k, v in state["units"].items()
                if unit_summary(state, *k.split("/", 1))["status"] == "pass"}
    print(f"玩家看过并通过的动作：{len(verdicts)} 个。")
    try:  # the player's workbench buttons that no agent has read yet (player.py may be missing in an old runtime)
        import player
        waiting = player.pending(ident)
    except Exception:  # noqa: BLE001
        waiting = []
    if waiting:
        print(player.as_text(waiting))


def _unit_version(ident, asset, unit):
    """Ask the running workbench for the unit's current frame version; without it the fix is recorded without one."""
    import urllib.parse
    import urllib.request
    try:
        from open_workbench import instance_id, ready
        hint = ROOT / ".local" / f"workbench-{instance_id()[:16]}.port"
        port = int(os.environ.get("WORKBENCH_PORT") or (hint.read_text("ascii") if hint.is_file() else 8800))
        if not 1 <= port <= 65535 or not ready(port):
            return None
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/p/{ident}/version?asset={urllib.parse.quote(asset)}&unit={urllib.parse.quote(unit)}", timeout=60) as r:
            return json.loads(r.read())["version"]
    except Exception:
        return None


def fix_refusal(item, note):
    """Why an issue must not be marked fixed now (a sentence for the agent), or "" when it may: only an issue that waits
    for a fix (open, or waiting for the player's explanation) can be, and the note says what was done."""
    n = item["issue"]
    if item["status"] == "verified":
        return f"#{n} 玩家已经复核通过，不用再标已修。玩家在工作台退回（或 dnfmodel issue-reopen）后才能再修。"
    if item["status"] == "withdrawn":
        return f"#{n} 玩家已经撤回，不用修。玩家重新提出（dnfmodel issue-reopen）后才能再修。"
    if item["status"] == "fixed":
        return f"#{n} 已经标为已修，正等玩家复核。要补充说明用 issue-note。"
    if not (note or "").strip():
        return "要写一句改了什么，例如 \"第 10 帧手重画，拳头包住武器握点\"，玩家复核时会看到。"
    return ""


def cmd_fixed(ident, number, note, by="agent"):
    state = replay(ident)
    item = next((i for i in state["issues"] if i["issue"] == number), None)
    if item is None:
        raise SystemExit(f"没有 #{number} 号问题。")
    why = fix_refusal(item, note)
    if why:
        raise SystemExit(why)
    event = dict(op="fixed", by=by, issue=number, note=note.strip())
    version = _unit_version(ident, item["asset"], item["unit"])
    if version is not None:
        event["frames_version"] = version
    print(append(ident, event))


def cmd_note(ident, number, note, by="agent"):
    if not any(i["issue"] == number for i in replay(ident)["issues"]):
        raise SystemExit(f"没有 #{number} 号问题。")
    if not (note or "").strip():
        raise SystemExit("备注不能是空的。")
    print(append(ident, dict(op="note", by=by, issue=number, note=note.strip())))


def import_review(ident):
    """The old page kept one verdict per action in review.json. Each becomes events here; the file itself is left alone."""
    source = DESIGN / ident / "review.json"
    if not source.exists():
        raise SystemExit(f"{source} not found")
    if any(e["op"] == "import" for e in read_events(ident)):
        raise SystemExit("already imported")
    reviews = json.loads(source.read_text("utf-8"))
    number = next_issue(ident)
    count = 0
    for action, r in reviews.items():
        base = dict(asset="character", unit=action, by="user", t=r.get("updated", ""), imported=True)
        if r.get("status") == "pass":
            append(ident, dict(base, op="pass", frames_version=None))
        elif r.get("note") or r.get("frames"):
            append(ident, dict(base, op="open", issue=number, frames=r.get("frames", []), marks=[], note=r.get("note", "")))
            number += 1
            count += 1
    append(ident, dict(op="import", by="claude", source=str(source.relative_to(ROOT)), actions=len(reviews)))
    print(f"imported {len(reviews)} actions, {count} issues")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 2:
        raise SystemExit(__doc__)
    ident, cmd = args[0], args[1]
    if not (DESIGN / ident / "patch.json").exists():
        raise SystemExit(f"no project design/{ident}")
    if cmd == "list":
        return cmd_list(ident, "--all" in sys.argv)
    if cmd == "fixed":
        return cmd_fixed(ident, int(args[2]), args[3])
    if cmd == "note":
        return cmd_note(ident, int(args[2]), args[3])
    if cmd == "import-review":
        return import_review(ident)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
