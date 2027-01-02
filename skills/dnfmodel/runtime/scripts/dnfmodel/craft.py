"""Which way to draw a new character: the video workflow (a separate toolkit on this computer) or frame by frame.

This module only finds the toolkit, asks it one read-only question and turns the answer into a recommendation. It never
installs, downloads or records anything, and a missing toolkit is an ordinary answer, not an error. The toolkit's place is
kept in ``<workspace>/.local/craft.json``; ``DNFMODEL_CRAFT_KIT`` overrides it for one run (``none`` = act as if absent).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import dnfmodel_env as env
from .common import UserError, emit, norm, projects, read_json, write_json

FOLDER = "DNF新工艺工具包"
ENTRY, JUDGE, LAUNCH = "新工艺.py", "引擎/judge.py", "新工艺.cmd"
UNPUBLISHED = "新工艺工具包尚未发布，暂时没有下载地址。"
NEW, OLD = "new", "old"


def config_path():
    return env.WORK / ".local" / "craft.json"


def is_kit(path):
    return (Path(path) / ENTRY).is_file()


def register(add):
    sp = add("craft", cmd_craft, "判断新角色走新工艺（先录动作再落成像素）还是旧工艺（逐帧画），只读")
    sp.add_argument("--role", help="目标职业，玩家怎么叫就怎么写")
    sp.add_argument("--name", help="角色名或工程 ID。已经做过的按原来的工艺接着做")
    sp.add_argument("--prefer", choices=[NEW, OLD], help="玩家点名要的工艺")
    place = sp.add_mutually_exclusive_group()
    place.add_argument("--set", metavar="文件夹", help="登记新工艺工具包的位置")
    place.add_argument("--forget", action="store_true", help="取消登记（不删工具包）")
    return sp


def locate():
    """(folder or None, how it was found, a problem to mention or None)"""
    forced = os.environ.get("DNFMODEL_CRAFT_KIT")
    if forced:
        if forced.lower() != "none" and is_kit(forced):
            return Path(forced), "env", None
        return None, "env", None
    try:
        saved = read_json(config_path(), {})
    except UserError:
        saved = {}
    saved = saved.get("toolkit") if isinstance(saved, dict) else None
    problem = None
    if isinstance(saved, str) and saved:
        if is_kit(saved):
            return Path(saved), "registered", None
        problem = f"登记的位置找不到工具包了：{saved}"
    home = Path.home()
    for base in dict.fromkeys([env.WORK.parent, Path(env.WORK.anchor), home, home / "Desktop", home / "Documents", home / "Downloads"]):
        if is_kit(base / FOLDER):
            return base / FOLDER, "found", problem
    return None, "none", problem


def ask(kit, role=None):
    """The toolkit's own verdict. Returns (answer, None) or (None, why)."""
    if not (kit / JUDGE).is_file():
        return None, "工具包版本太旧，不能自动判断"
    command = [sys.executable, "-X", "utf8", str(kit / ENTRY), "判断", *(["--职业", role] if role else []), "--json"]
    clean = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "XGY_ROLE")}
    try:
        r = subprocess.run(command, cwd=kit, env={**clean, "PYTHONUTF8": "1"}, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=90)
        answer = json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired):
        return None, "工具包没有响应"
    except (ValueError, IndexError):
        return None, "工具包自检没有通过：" + ((r.stderr or r.stdout).strip().splitlines() or ["没有输出"])[-1][:200]
    if not isinstance(answer, dict) or answer.get("schema") != 1 or "verdict" not in answer.get("gpu", {}):
        return None, "工具包的回答看不懂，可能版本不一致"
    return answer, None


def _existing(name):
    """(project ID, whether the ID itself was given). Project names read like “女魔法师改可莉”, so a part of the name counts."""
    key = norm(name)
    hits = []
    for row in projects():
        if norm(row["id"]) == key:
            return row["id"], True
        fields = [norm(v) for v in (row.get("name"), row.get("character"), *row.get("aliases", [])) if v]
        if key in fields or (len(key) > 1 and any(key in v for v in fields)):
            hits.append(row["id"])
    return "、".join(hits) or None, False


def judge(role=None, name=None, prefer=None):
    kit, source, problem = locate()
    out = dict(ok=True, route=OLD, trial=False, reason="", tell_player=True, warnings=[], needs_consent=False,
               toolkit=dict(found=bool(kit), path=str(kit) if kit else None, source=source, launcher=str(kit / LAUNCH) if kit else None),
               gpu=None, job=None, setup=None, project=None, prefer=prefer, ambiguous=False)
    if problem:
        out["warnings"].append(problem)

    def done(route, reason, **more):
        out["cpu"] = {"offline": ["extras", "fx atlas", "fx plan", "control"],
                      "with_client": ["fx preview", "fx build", "control --render"],
                      "generates_character_art": False, "needs_external_toolkit": False}
        out.update(route=route, reason=reason, **more)
        return out

    old, exact = _existing(name) if name else (None, False)
    if old and prefer is None and not exact and kit:
        answer, _ = ask(kit, role)
        if any(norm(r["name"]) == norm(name) for r in (answer or {}).get("roles", [])):
            return done(OLD, f"“{name}”有两份：旧工艺的工程 {old}，和新工艺里的“{name}”。你想接着做哪一份？", project=old, ambiguous=True)
    if old and prefer != NEW:
        return done(OLD, f"“{name}”已有工程 {old}，按原来的工艺接着做。", project=old, tell_player=False)
    if old:
        out["warnings"].append(f"“{name}”已有旧工艺工程 {old}。新工艺会另起一份重做，旧工程不动，先跟玩家说清楚。")
    if prefer == OLD:
        return done(OLD, "按你点名的旧工艺做。", tell_player=False)
    if not kit:
        out["toolkit"]["note"] = UNPUBLISHED
        return done(OLD, ("你点名要新工艺，但" if prefer else "") + "这台电脑上没有新工艺工具包，这次用旧工艺逐帧画。", tell_player=bool(prefer))
    answer, why = ask(kit, role)
    if not answer:
        return done(OLD, f"新工艺现在用不了（{why}），这次用旧工艺逐帧画。")
    gpu, job, setup = answer["gpu"], answer.get("job"), answer.get("setup") or {}
    out.update(gpu=gpu, job=job, setup=setup)
    mine = next((r for r in answer.get("roles", []) if name and norm(r["name"]) == norm(name)), None)
    if mine:
        out["warnings"] = [problem] if problem else []
        return done(NEW, f"“{name}”就是用新工艺做的，接着做。", project=mine["name"], tell_player=False)
    blocked = []
    if gpu["verdict"] == "insufficient":
        blocked.append("这台电脑跑不动本地视频模型")
    if job and job["status"] != "ready":
        blocked.append(f"没认出职业“{role}”" if job["status"] == "unknown" else f"{job['name']}的新工艺资料还没整理完")
    if blocked and prefer != NEW:
        return done(OLD, "，".join(blocked) + "，这次用旧工艺逐帧画。")
    out["warnings"] += blocked
    out["trial"] = gpu["verdict"] != "ok"
    out["needs_consent"] = not setup.get("ready", False)
    reason = "按你点名的新工艺做。" if prefer else "这台电脑可以用新工艺。"
    if out["trial"]:
        reason += "这个配置没有实测过，先录一段看看，成功再继续。"
    if out["needs_consent"]:
        reason += f"还要下载约 {setup.get('download_gb', '?')}GB，需要你同意。" if setup.get("download_gb") else "还要先装好运行环境，需要你同意。"
    if not job:
        out["warnings"].append("没有给职业，资料是否齐全还没判断。")
    return done(NEW, reason)


def cmd_craft(a):
    if a.set:
        kit = Path(a.set).expanduser().resolve()
        if not is_kit(kit):
            raise UserError(f"{kit} 不是新工艺工具包（里面没有 {ENTRY}）。没有改动登记。")
        write_json(config_path(), dict(schema=1, toolkit=str(kit)))
    elif a.forget:
        config_path().unlink(missing_ok=True)
    out = judge(a.role, a.name, a.prefer)
    lines = [("新工艺：" if out["route"] == NEW else "旧工艺：") + out["reason"], *("注意：" + w for w in out["warnings"])]
    lines.append("无独显也能查动作和技能。有客户端可用 control --render 制作动作参考、用 fx 预览并打包换色。生成新角色画面另需素材或生成能力。")
    if out["toolkit"]["path"]:
        lines.append("工具包：" + out["toolkit"]["path"] + ("" if out["toolkit"]["source"] == "registered" else "（还没登记，可用 craft --set 登记）"))
    elif out["toolkit"].get("note"):
        lines.append(out["toolkit"]["note"])
    emit(out, a.json, "\n".join(lines))
