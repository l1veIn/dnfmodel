"""What a project has and what it still lacks, read from its files. Nothing here writes.

Answers "这个补丁现在还缺哪些内容？" and "继续上次那个……" without relying on any conversation.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import brief as briefs
from .common import env, last_activity, out_dir, patch_data, read_json, read_jsonl

LABEL = {"done": "已完成", "in_progress": "进行中", "todo": "未开始", "skipped": "未选择", "blocked": "缺少条件", "check": "待检查",
         "waiting": "等小样确认"}
AFTER_PILOT = ("full_motion", "weapon_fit", "npk_export", "showcase", "custom_weapon", "buff", "skill_fx", "awakening_art",
               "awakening_video", "voice", "sfx")


def _frames(out):
    folder = out / "native_frames" if out else None
    if not folder or not folder.is_dir():
        return set()
    return {int(p.stem) for p in folder.glob("[0-9][0-9][0-9][0-9].png")}


def pilot_slots(design, data):
    """The pilot's frame numbers: as recorded in production.json, else the idle and run groups that are most complete."""
    from . import plan
    return plan.pilot(design, data)["slots"]


def _issues(design):
    try:
        import issues
        state = issues.replay(design)
        rows = state["issues"]
    except Exception:  # noqa: BLE001 - a broken log must not hide the rest of the status
        rows = []
    brief_rows = [dict(issue=i["issue"], unit=i.get("unit"), frames=i.get("frames", []), note=i.get("note", "")) for i in rows]
    return dict(open=[i["issue"] for i in rows if i["status"] == "open"],
                fixed=[i["issue"] for i in rows if i["status"] == "fixed"],
                verified=sum(1 for i in rows if i["status"] == "verified"),
                open_rows=[b for b, i in zip(brief_rows, rows) if i["status"] == "open"],
                fixed_rows=[b for b, i in zip(brief_rows, rows) if i["status"] == "fixed"])


def _grip(out):
    reports = []
    for path in sorted((out / "qa" / "grip").glob("*/report.json")) if out else []:
        try:
            r = read_json(path)
        except (OSError, ValueError):
            continue
        reports.append(dict(weapon=path.parent.name, frames=r.get("frames"), total=r.get("total"), flagged=r.get("flagged", []),
                            manual=r.get("manual", []), missing=r.get("missing", []), mtime=path.stat().st_mtime))
    return reports


def _builds(row):
    try:
        import progress
        return progress.versions(row)
    except Exception:  # noqa: BLE001
        return []


def project_status(row):
    design = row.get("current") or (row.get("designs") or [row["id"]])[0]
    data = patch_data(design) or {}
    out = out_dir(design, data) if data else None
    try:
        brief = briefs.load(design)
        enabled = briefs.modules(brief)
        pending = [q["key"] for q in briefs.pending(brief) if q.get("required")]
    except Exception:  # noqa: BLE001 - legacy projects have no brief: treat the core modules as wanted
        brief, pending = None, []
        enabled = ["base_design", "pilot", "full_motion", "weapon_fit", "npk_export", "showcase"]
    have = _frames(out)
    total = data.get("frames")
    from . import plan as plans
    pilot_info = plans.pilot(design, data) if data else dict(actions=[], slots=[], source="", recorded=False, approved=None)
    pilot = pilot_info["slots"]
    after = (brief and briefs.answer(brief, "scope.after_pilot")) or None
    # Who decided what follows the pilot: only the player's own words count as consent; a recommended default is a plan to
    # confirm, and an old project without a brief has no decision at all.
    after_item = ((brief or {}).get("answers") or {}).get("scope.after_pilot") or {}
    after_by = {"user": "player"}.get(after_item.get("source"), "recommended" if after_item else "unknown")
    grip = _grip(out)
    builds = _builds(row)
    issues = _issues(design) if data else dict(open=[], fixed=[], verified=0, open_rows=[], fixed_rows=[])
    mods = {}

    def put(module, status, detail):
        if module in enabled and module in AFTER_PILOT and status == "todo" and data and not pilot_info["approved"] and pilot:
            status, detail = "waiting", "玩家确认小样后开始。" + (detail or "")
        mods[module] = dict(status=status if module in enabled else ("skipped" if status != "done" else "done"), detail=detail)

    identity = (data.get("character") or {}).get("identity", "")
    refs = [p.name for p in (env.DESIGN / design).glob("front.*")] + [p.name for p in (env.DESIGN / design / "refs").glob("*")]
    bible = (env.DESIGN / design / "visual_bible.md").exists()
    if identity and "TODO" not in identity:
        put("base_design", "done", "视觉设定已建立。" if bible else "角色设定已写入工程（可用 dnfmodel bible init 整理成完整设定）。")
    elif brief or data:
        put("base_design", "in_progress", "缺视觉设定" + ("" if refs else "和参考图") + "。")
    else:
        put("base_design", "todo", "")
    if not data:
        put("pilot", "todo", "还没建立职业工程。")
    else:
        got = [s for s in pilot if s in have]
        names = "、".join(pilot_info["actions"])
        if not pilot and total and len(have) >= total:
            put("pilot", "done", "动作已全部完成。")
        elif pilot and len(got) == len(pilot):
            put("pilot", "done", f"小样 {len(got)}/{len(pilot)} 帧" + (f"（{names}）" if names else "") + "，" +
                ("玩家已确认。" if pilot_info["approved"] else
                 (pilot_info["approval_note"] + "。") if pilot_info.get("approval_note") else "等玩家在工作台确认。"))
        else:
            put("pilot", "in_progress" if got else "todo", f"小样 {len(got)}/{len(pilot)} 帧" + (f"（{names}）" if names else "") + "。"
                + (pilot_info["approval_note"] + "。" if pilot_info.get("approval_note") else ""))
    if total:
        put("full_motion", "done" if len(have) >= total else "in_progress" if len(have) > len(pilot) else "todo",
            f"已画 {len(have)}/{total} 帧。")
    else:
        put("full_motion", "todo", "")
    unverified = plans.unverified_grips(design, data) if data else []
    hold = (f"握点没核对 {len(unverified)} 帧（第 {'、'.join(str(s + 1) for s in unverified[:8])}{' 等' if len(unverified) > 8 else ''} 帧，"
            "导入时没给拳头位置，看检查图后用 --anchors 重导或 sheet check --grip-ok 记录）。") if unverified else ""
    if grip:
        latest = max(grip, key=lambda r: r["mtime"])
        clean = not latest["flagged"] and not latest["missing"] and not unverified
        all_weapons = any(r["weapon"] == "all" for r in grip)
        status = "done" if clean and all_weapons and total and len(have) >= total else "check"
        put("weapon_fit", status, f"最近一次握点检查（{latest['weapon']}）：待看 {len(latest['flagged'])} 帧，特殊帧 {len(latest['manual'])}，"
                                  f"缺帧 {len(latest['missing'])}。" + hold)
    else:
        put("weapon_fit", "todo" if not have else "check", ("还没做握点检查。" + hold) if have else "")
    if builds:
        put("npk_export", "done", f"已打包 {len(builds)} 个版本，最新 {builds[0]['name']}。")
    else:
        put("npk_export", "todo", "动作补齐后打包。" if total and len(have) < total else "可以打包。" if total else "")
    gif = out / "preview" / "hero_compare.gif" if out else None
    put("showcase", "done" if gif and gif.exists() else "todo", "对比 GIF 已生成。" if gif and gif.exists() else "")
    for module, (state, detail) in _media(design).items():
        put(module, state, detail)
    for module in ("custom_weapon", "skill_fx"):
        put(module, "todo", "")
    catalog = {m["id"]: m for m in briefs.module_catalog()}
    ordered = [dict(id=m, label=catalog[m]["label"], support=catalog[m]["support"], **mods[m],
                    status_text=LABEL[mods[m]["status"]]) for m in catalog if m in mods]
    complete = plans.groups_complete(design, data) if data else []
    motion_view = _motion(design, data, complete) if data else {}
    pilot_view = dict(actions=pilot_info["actions"], slots=pilot, drawn=len([s for s in pilot if s in have]),
                      recorded=pilot_info["recorded"], source=pilot_info["source"], approved=pilot_info["approved"],
                      after=after or "ask", after_by=after_by, approval_note=pilot_info.get("approval_note", ""),
                      full_done=bool(total and len(have) >= total), built=bool(builds),
                      grip_unverified=[s for s in unverified if s in pilot])
    references = [x for x in [(data.get("character") or {}).get("reference_image")] if x]
    for path in [*(env.DESIGN / design).glob("front.*"), *(env.DESIGN / design / "refs").glob("*")]:
        if env.rel(path) not in references:
            references.append(env.rel(path))
    return dict(id=row["id"], name=row.get("name"), character=row.get("character"), cls=row.get("class"), design=design,
                stage={"interview": "访谈中"}.get(row.get("stage"), row.get("stage")) or ("制作中" if data else "访谈中" if brief else "仅登记"),
                frames=dict(done=len(have), total=total, pilot=len(pilot), pilot_drawn=pilot_view["drawn"], actions_complete=len(complete),
                            actions_total=len(plans.clips(design)) if data else 0),
                pilot=pilot_view, issues=issues, grip=grip, motion=motion_view, grip_unverified=[s + 1 for s in unverified], references=references,
                builds=[dict(name=b["name"], built=b["built"], installed=b["installed"]) for b in builds[:5]],
                modules=ordered, brief_pending=pending, last_activity=last_activity(row),
                next=next_step(ordered, issues, pending, data, pilot_view, design))


def _media(design):
    """Audio and video module states from their own modules, which know which files are finished outputs."""
    out = {}
    for name in ("audio", "video"):
        try:
            from importlib import import_module
            module = import_module(f".{name}", __package__)
            fn = getattr(module, "module_status", None)
            if fn:
                out.update(fn(design))
        except Exception as exc:  # noqa: BLE001 - a broken media manifest must not hide the character's status
            out.setdefault("voice" if name == "audio" else "buff", ("blocked", f"读取{name}记录失败：{exc}"))
    return out


def _issue_where(i):
    frames = "、".join(str(f + 1) for f in i.get("frames", [])[:6])
    return f"#{i['issue']} {i.get('unit', '')}" + (f" 第 {frames} 帧" if frames else "")


def plans_again(design):
    if not design:
        return []
    from . import plan as plans
    return plans.awaiting_reapproval(design, patch_data(design) or {})


def next_step(mods, issues, pending, data, pilot=None, design=None):
    by = {m["id"]: m for m in mods}
    pilot = pilot or {}
    if not data:
        return "继续需求访谈：dnfmodel brief next" if pending else "建立职业工程：dnfmodel new"
    if issues["open"]:
        where = "；".join(_issue_where(i) for i in issues.get("open_rows", [])[:3])
        return f"处理工作台里的 {len(issues['open'])} 个待修问题（{where or 'dnfmodel issues'}），只改相关动作。"
    if issues["fixed"]:
        where = "；".join(_issue_where(i) for i in issues.get("fixed_rows", [])[:3])
        return f"{len(issues['fixed'])} 个问题已修，请玩家在工作台复核（{where or 'dnfmodel issues'}）。不要重画其他动作。"
    again = plans_again(design)
    if again:
        names = "、".join(again)
        return (f"玩家确认过的{names}已按要求重画，请玩家在工作台再看一遍；满意后运行 "
                + " ".join(f"dnfmodel pilot <工程> approve-action --clip {n}" for n in again) + "。")
    if by.get("base_design", {}).get("status") in ("todo", "in_progress"):
        return "完成角色设定（dnfmodel bible），再画小样。" + ("（其余需求可以在用到时再问。）" if pending else "")
    if by.get("pilot", {}).get("status") in ("todo", "in_progress"):
        names = "、".join(pilot.get("actions") or []) or "待机和跑步"
        return (f"画小样：{names}，已画 {pilot.get('drawn', 0)}/{len(pilot.get('slots') or [])} 帧。"
                "用 dnfmodel sheet plan 准备动作表，画好后 sheet import 放进工程，再请玩家在工作台看。")
    finished = pilot.get("full_done") or pilot.get("built")  # an old project already past the pilot: never send it back there
    if pilot.get("grip_unverified") and not pilot.get("approved") and not finished:
        frames = "、".join(str(s + 1) for s in pilot["grip_unverified"])
        return (f"小样第 {frames} 帧的握持还没人核对（导入时没给拳头位置，握点检查看不出围巾或袖子挡住刀柄）。"
                "先看 sheet check 的检查图：拳头不在握把上就按图里拳头位置用 --anchors 重新导入；"
                "看过没问题用 sheet check <工程> --slots <文件序号> --grip-ok --note \"看到了什么\" 记下，再请玩家确认小样。")
    if pilot.get("slots") and not pilot.get("approved") and not finished:
        after, by_player = pilot.get("after"), pilot.get("after_by") == "player"
        if after == "full":
            follow = ("确认后直接接着做全部动作（玩家说过满意就继续）。" if by_player else
                      "访谈里推荐的是确认后接着做全套，这不是玩家亲口说的：确认小样时顺便问一句要不要继续。")
        else:
            follow = {"stop": "玩家只要小样，确认后即可导出小样或结束。"}.get(after, "确认后问玩家要不要做全套。")
        again = (pilot.get("approval_note") + "。") if pilot.get("approval_note") else ""
        return f"{again}小样已画完，请玩家在工作台看待机和跑步并确认（确认后运行 dnfmodel pilot <工程> approve）。{follow}"
    if pilot.get("approved") and pilot.get("after") == "stop" and data.get("frames") and \
            by.get("full_motion", {}).get("status") not in ("done",):
        return ("玩家只要小样，已经确认。小样随时可以在工作台看、存快照；导出 NPK 装进游戏需要画完全部 "
                f"{data['frames']} 帧，现在导出会被拒绝。玩家想继续时运行 dnfmodel brief set <工程> scope.after_pilot=full。")
    for m in mods:
        if m["status"] in ("todo", "in_progress", "check", "waiting") and m["id"] not in ("custom_weapon", "skill_fx"):
            return f"{m['label']}。{m['detail']}"
    if pilot.get("approved") and pilot.get("after") == "ask" and by.get("full_motion", {}).get("status") == "skipped":
        return "小样已确认。问玩家要不要继续做全部动作（dnfmodel brief set <工程> scope.after_pilot=full）。"
    if pending:
        return "继续需求访谈：dnfmodel brief next"
    return "需要的内容都已完成。可以导出或追加新模块。"


def _motion(design, data, complete):
    """Motion review of the complete actions: passed, with findings, without data, never checked or checked on older frames."""
    try:
        from . import motion
        state = motion.current_state(design, data)
        report = read_json(motion.folder(design) / "report.json", {}) or {}
    except Exception:  # noqa: BLE001 - status must show even if the motion review cannot load
        return {}
    done = {n: state.get(n, "unchecked") for n in complete}
    problems = {g["action"]: sum(f["severity"] == "problem" and f["status"] == "open" for f in g.get("findings", []))
                for g in report.get("groups", []) if done.get(g["action"]) == "flag"}
    return dict(passed=[n for n, v in done.items() if v == "pass"], flagged=[n for n, v in done.items() if v == "flag"],
                no_data=[n for n, v in done.items() if v == "no_data"], unchecked=[n for n, v in done.items() if v == "unchecked"],
                stale=[n for n, v in done.items() if v == "stale"], problems=problems)


def as_text(s):
    lines = [f"{s['name']}（{s['id']}）  {s['stage']}"]
    f = s["frames"]
    if f["total"]:
        p = s.get("pilot") or {}
        lines.append(f"动作帧 {f['done']}/{f['total']}，完整动作 {f.get('actions_complete', 0)}/{f.get('actions_total', 0)} 组。"
                     f"小样 {f.get('pilot_drawn', 0)}/{f['pilot']} 帧" + (f"（{'、'.join(p.get('actions') or [])}）" if p.get("actions") else "")
                     + ("，玩家已确认。" if p.get("approved") else "。"))
    if s["issues"]["open"] or s["issues"]["fixed"]:
        lines.append(f"问题单：待修 {len(s['issues']['open'])}，已修待复核 {len(s['issues']['fixed'])}。")
    if s.get("grip_unverified"):
        frames = s["grip_unverified"]
        lines.append(f"握持没人核对：{len(frames)} 帧（第 {'、'.join(map(str, frames[:12]))}{' 等' if len(frames) > 12 else ''} 帧），"
                     "看检查图后用 --anchors 重导，或 sheet check --grip-ok --note 记下看到的。")
    mv = s.get("motion") or {}
    if any(mv.get(k) for k in ("passed", "flagged", "no_data", "unchecked", "stale")):
        parts = [f"通过 {len(mv['passed'])} 组"]
        if mv["flagged"]:
            parts.append(f"有发现 {len(mv['flagged'])} 组（{'、'.join(mv['flagged'][:6])}）")
        if mv["no_data"]:
            parts.append(f"缺数据 {len(mv['no_data'])} 组")
        if mv["unchecked"] or mv["stale"]:
            parts.append(f"没查或画面改过要重查 {len(mv['unchecked']) + len(mv['stale'])} 组")
        lines.append("动作检查：" + "，".join(parts) + "。")
    for m in s["modules"]:
        if m["status"] == "skipped":
            continue
        lines.append(f"- {m['label']}：{m['status_text']}{('。' + m['detail']) if m['detail'] else ''}")
    lines.append(f"下一步：{s['next']}")
    return "\n".join(lines)
