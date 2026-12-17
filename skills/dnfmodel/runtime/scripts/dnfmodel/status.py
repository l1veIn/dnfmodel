"""What a project has and what it still lacks, read from its files. Nothing here writes.

Answers "这个补丁现在还缺哪些内容？" and "继续上次那个……" without relying on any conversation.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import brief as briefs
from .common import env, last_activity, out_dir, patch_data, read_json, read_jsonl

LABEL = {"done": "已完成", "in_progress": "进行中", "todo": "未开始", "skipped": "未选择", "blocked": "缺少条件", "check": "待检查"}


def _frames(out):
    folder = out / "native_frames" if out else None
    if not folder or not folder.is_dir():
        return set()
    return {int(p.stem) for p in folder.glob("[0-9][0-9][0-9][0-9].png")}


def pilot_slots(design, data):
    """Idle and run slots from the project's reference index, else its standing frames."""
    index = env.MATERIALS / (data.get("materials") or f"{design}_source") / "pilot" / "index.json"
    slots = []
    try:
        parts = read_json(index)
        idle = next((p for p in parts if "待机" in p["action"]), None)
        run = next((p for p in parts if re.search("跑|奔", p["action"])), None)
        for part in (idle, run):
            if part:
                slots += part["slots"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not slots and data.get("class") == "swordman" and data.get("frames") == 246:
        slots = list(range(9, 13)) + list(range(151, 159))
    if not slots:
        standing = data.get("standing_frames")
        if isinstance(standing, list) and len(standing) == 2:
            slots = list(range(standing[0], standing[1] + 1))
    return sorted(set(slots))


def _issues(design):
    try:
        import issues
        state = issues.replay(design)
        rows = state["issues"]
    except Exception:  # noqa: BLE001 - a broken log must not hide the rest of the status
        rows = []
    return dict(open=[i["issue"] for i in rows if i["status"] == "open"],
                fixed=[i["issue"] for i in rows if i["status"] == "fixed"],
                verified=sum(1 for i in rows if i["status"] == "verified"))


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
    pilot = pilot_slots(design, data) if data else []
    grip = _grip(out)
    builds = _builds(row)
    issues = _issues(design) if data else dict(open=[], fixed=[], verified=0)
    mods = {}

    def put(module, status, detail):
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
        if not pilot and total and len(have) >= total:
            put("pilot", "done", "动作已全部完成。")
        else:
          put("pilot", "done" if pilot and len(got) == len(pilot) else "in_progress" if got else "todo",
              f"小样 {len(got)}/{len(pilot)} 帧。")
    if total:
        put("full_motion", "done" if len(have) >= total else "in_progress" if len(have) > len(pilot) else "todo",
            f"已画 {len(have)}/{total} 帧。")
    else:
        put("full_motion", "todo", "")
    if grip:
        latest = max(grip, key=lambda r: r["mtime"])
        clean = not latest["flagged"] and not latest["missing"]
        all_weapons = any(r["weapon"] == "all" for r in grip)
        status = "done" if clean and all_weapons and total and len(have) >= total else "check"
        put("weapon_fit", status, f"最近一次握点检查（{latest['weapon']}）：待看 {len(latest['flagged'])} 帧，特殊帧 {len(latest['manual'])}，缺帧 {len(latest['missing'])}。")
    else:
        put("weapon_fit", "todo" if not have else "check", "还没做握点检查。" if have else "")
    if builds:
        put("npk_export", "done", f"已打包 {len(builds)} 个版本，最新 {builds[0]['name']}。")
    else:
        put("npk_export", "todo", "动作补齐后打包。" if total and len(have) < total else "可以打包。" if total else "")
    gif = out / "preview" / "hero_compare.gif" if out else None
    put("showcase", "done" if gif and gif.exists() else "todo", "对比 GIF 已生成。" if gif and gif.exists() else "")
    audio = read_json(env.DESIGN / design / "audio" / "manifest.json", {"items": []}).get("items", [])
    for module, kinds in (("voice", ("voice",)), ("sfx", ("sfx",))):
        mine = [a for a in audio if a.get("category") in kinds]
        ready = [a for a in mine if a.get("processed")]
        put(module, "done" if mine and len(ready) == len(mine) and any(a.get("built") for a in mine) else "in_progress" if mine else "todo",
            f"已有 {len(mine)} 条，处理好 {len(ready)} 条。" if mine else "")
    video = read_json(env.DESIGN / design / "video" / "manifest.json", {"items": []}).get("items", [])
    buff_reg = read_json(env.DESIGN / design / "workbench" / "buff.json", {"assets": []}).get("assets", [])
    for module, kinds in (("buff", ("buff",)), ("awakening_video", ("awakening", "cutin")), ("awakening_art", ("awakening_art",))):
        mine = [v for v in video if v.get("kind") in kinds]
        extra = len(buff_reg) if module == "buff" else 0
        state = "done" if any(v.get("built") for v in mine) or extra else "in_progress" if mine else "todo"
        put(module, state, f"{len(mine) + extra} 项素材。" if mine or extra else "")
    for module in ("custom_weapon", "skill_fx"):
        put(module, "todo", "")
    catalog = {m["id"]: m for m in briefs.module_catalog()}
    ordered = [dict(id=m, label=catalog[m]["label"], support=catalog[m]["support"], **mods[m],
                    status_text=LABEL[mods[m]["status"]]) for m in catalog if m in mods]
    return dict(id=row["id"], name=row.get("name"), character=row.get("character"), cls=row.get("class"), design=design,
                stage={"interview": "访谈中"}.get(row.get("stage"), row.get("stage")) or ("制作中" if data else "访谈中" if brief else "仅登记"), frames=dict(done=len(have), total=total, pilot=len(pilot)),
                issues=issues, grip=grip, builds=[dict(name=b["name"], built=b["built"], installed=b["installed"]) for b in builds[:5]],
                modules=ordered, brief_pending=pending, last_activity=last_activity(row), next=next_step(ordered, issues, pending, data))


def next_step(mods, issues, pending, data):
    by = {m["id"]: m for m in mods}
    if not data:
        return "继续需求访谈：dnfmodel brief next" if pending else "建立职业工程：dnfmodel new"
    if issues["open"]:
        return f"处理工作台里的 {len(issues['open'])} 个待修问题：dnfmodel issues"
    for module in ("base_design", "pilot"):
        if by.get(module, {}).get("status") in ("todo", "in_progress"):
            return f"完成{by[module]['label']}，再请玩家在工作台看小样。" + ("（其余需求可以在用到时再问。）" if pending else "")
    if issues["fixed"]:
        return f"{len(issues['fixed'])} 个已修问题等玩家复核。"
    for m in mods:
        if m["status"] in ("todo", "in_progress", "check") and m["id"] not in ("custom_weapon", "skill_fx"):
            return f"下一步：{m['label']}。{m['detail']}"
    if pending:
        return "继续需求访谈：dnfmodel brief next"
    return "需要的内容都已完成。可以导出或追加新模块。"


def as_text(s):
    lines = [f"{s['name']}（{s['id']}）  {s['stage']}"]
    f = s["frames"]
    if f["total"]:
        lines.append(f"动作帧 {f['done']}/{f['total']}，小样 {f['pilot']} 帧。")
    if s["issues"]["open"] or s["issues"]["fixed"]:
        lines.append(f"问题单：待修 {len(s['issues']['open'])}，已修待复核 {len(s['issues']['fixed'])}。")
    for m in s["modules"]:
        if m["status"] == "skipped":
            continue
        lines.append(f"- {m['label']}：{m['status_text']}{('。' + m['detail']) if m['detail'] else ''}")
    lines.append(f"下一步：{s['next']}")
    return "\n".join(lines)
