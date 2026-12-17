"""The character's visual bible: one reusable description that every drawing session starts from.

It lives in design/<id>/visual_bible.md (for people and agents) and is mirrored into patch.json's character.identity,
which the sheet prompts already use, so the look stays the same across actions, batches and sessions.
"""
from __future__ import annotations

import re

from . import brief as briefs
from .common import UserError, env, now, patch_data, project, read_json, write_json

TEMPLATE = """# {name} · 视觉设定

来源：{work}。参考图：{refs}。
画风：{style}。{style_notes}

## 一句话身份（会写进每次出图的提示词）

{identity}

## 外观要点

- 发型与发色：
- 脸与眼睛：
- 服装结构（从上到下）：
- 主色和点缀色（写色值更稳，例如 #F2C14E）：
- 饰品：
- 鞋子：
- 武器或手持物：人物空手绘制，武器由工作台叠加原版装备。
- 身体比例（头身比、肩宽、腿长）：
- 一眼认出这个角色的标志：

## 不要画错

-
-

## 已确认的样张

用玩家确认过的小样帧作为后续批次的风格锚点，写工作台帧号：

-

更新：{t}
"""


def _label(key, value):
    """The option's words for a stored value: dnf_pixel -> 贴近 DNF 原版像素风."""
    if value is None:
        return None
    for q in briefs.interview()["questions"]:
        if q["key"] == key:
            return next((o["label"].replace("（推荐）", "") for o in q.get("options", []) if o["value"] == value), value)
    return value


def _row(pid):
    row = project(pid)
    return row, row.get("current") or row["designs"][0]


def path_of(design):
    return env.DESIGN / design / "visual_bible.md"


def init(pid):
    row, design = _row(pid)
    path = path_of(design)
    if path.exists():
        raise UserError(f"{env.rel(path)} 已存在，直接编辑它。")
    answers = {}
    try:
        data = briefs.load(design)
        answers = {k: v["value"] for k, v in data["answers"].items()}
    except UserError:
        pass
    patch = patch_data(design) or {}
    refs = [p.name for p in (env.DESIGN / design).glob("front.*")] + [f"refs/{p.name}" for p in (env.DESIGN / design / "refs").glob("*")]
    identity = (patch.get("character") or {}).get("identity") or ""
    if "TODO" in identity:
        identity = ""
    text = TEMPLATE.format(name=answers.get("character.name") or row.get("character") or row["name"],
                           work=answers.get("character.work") or "未填写", refs="、".join(refs) or "聊天附件（尚未存入工程）",
                           style=_label("style.preset", answers.get("style.preset")) or "待定",
                           style_notes="" if answers.get("style.notes") in (None, "", "none") else answers["style.notes"],
                           identity=identity or "（一段话写清发型、脸、服装和配色。）", t=now())
    path.write_text(text, "utf-8", newline="\n")
    return path


def _identity(text):
    match = re.search(r"## 一句话身份[^\n]*\n+(.+?)\n+## ", text, re.S)
    value = (match.group(1).strip() if match else "").strip()
    return "" if value.startswith("（") else value


def sync(pid):
    row, design = _row(pid)
    path = path_of(design)
    if not path.exists():
        raise UserError("还没有视觉设定。先运行 dnfmodel bible <工程> init。")
    identity = _identity(path.read_text("utf-8"))
    if len(identity) < 20:
        raise UserError("“一句话身份”还没写完整，至少写清发型、服装和配色。")
    target = env.DESIGN / design / "patch.json"
    if not target.exists():
        return dict(identity=identity, synced=False, note="职业工程建立后再同步。")
    data = read_json(target)
    data.setdefault("character", {})["identity"] = identity
    write_json(target, data)
    return dict(identity=identity, synced=True)


def show(pid):
    row, design = _row(pid)
    path = path_of(design)
    return dict(path=env.rel(path), exists=path.exists(), text=path.read_text("utf-8") if path.exists() else None)
