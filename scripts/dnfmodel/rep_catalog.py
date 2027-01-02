"""Read the client's SkillReplay catalogue, keeping skill ownership separate from shared rigs."""
from __future__ import annotations

import re
from pathlib import Path

from .common import UserError

# Observed first-level client directories. DSSwordman and CreatorMage have their own recordings.
FOLDERS = {
    "女鬼剑": "AtSwordman", "男鬼剑": "Swordman", "黑暗武士": "DSSwordman",
    "女格斗家": "Fighter", "男格斗家": "ATFighter",
    "女枪手": "ATGunner", "男神枪手": "Gunner",
    "女法师": "Mage", "男法师": "ATMage", "缔造者": "CreatorMage",
    "女圣职者": "ATPriest", "男圣职者": "Priest",
    "暗夜使者": "Thief", "守护者": "Knight", "魔枪士": "DemonicLancer",
    "枪剑士": "GunBlader", "弓箭手": "Archer", "帝国骑士": "ImperialKnight",
}

# Only names checked against our own fx atlas and the corresponding REP resource lists.
# A similarly named effect folder alone is insufficient to identify a recording.
_TITLES = {
    ("女鬼剑", "excalibur"): "雷鸣千军破",
    ("女法师", "blackhole"): "湮灭黑洞",
    ("女枪手", "sparrowfactory"): "拦截机工厂",
    ("男神枪手", "sparrowfactory"): "拦截机工厂",
}
_NAME = re.compile(r"(.+?)(?:_(vp[12]))?(_cn)?", re.IGNORECASE)


def entries(root, role):
    """One entry per exact stem and variant. A CN placeholder remains visible as such."""
    if role not in FOLDERS:
        raise UserError(f"未识别录像职业“{role}”。已有 " + "、".join(FOLDERS))
    root = Path(root)
    if not root.is_dir():
        raise UserError("找不到客户端 Replay/SkillReplay 目录，请确认游戏路径和录像资源。")
    try:
        folders = [p for p in root.iterdir() if p.name.casefold() == FOLDERS[role].casefold() and p.is_dir()]
        if len(folders) != 1 or folders[0].resolve() != root.resolve() / folders[0].name:
            raise UserError(f"无法唯一定位{role}的录像目录 {FOLDERS[role]}，请检查客户端。")
        folder = folders[0]
        choices = {}
        for path in folder.iterdir():
            if path.suffix.casefold() != ".rep" or path.is_symlink() or not path.is_file():
                continue
            match = _NAME.fullmatch(path.stem)
            if not match:
                continue
            stem, variant, localized = match.groups()
            key = stem.casefold(), (variant or "base").casefold()
            cn = bool(localized)
            versions = choices.setdefault(key, {})
            if cn in versions:
                raise UserError(f"{role}的录像文件名重复，请核对 {path.name}。")
            row = dict(role=role, stem=stem, variant=key[1], cn=cn, path=path.relative_to(root).as_posix(),
                       placeholder=path.stat().st_size <= 1)
            if title := _TITLES.get((role, key[0])):
                row["title"] = title
            versions[cn] = row
    except OSError as exc:
        raise UserError(f"无法读取{role}的录像目录。{exc}") from exc
    return [versions.get(True) or versions[False] for _, versions in sorted(choices.items())]


def resolve(root, role, stem, variant="base"):
    """Exact scoped name lookup only. Never construct a client path from user input."""
    variant = variant.casefold()
    if variant not in ("base", "vp1", "vp2"):
        raise UserError("录像版本可选 base、vp1、vp2。")
    key = stem.strip().casefold()
    if not key:
        raise UserError("请指定完整的技能录像名。")
    rows = entries(root, role)
    matches = [r for r in rows if r["variant"] == variant and
               key in (r["stem"].casefold(), r.get("title", "").casefold(), Path(r["path"]).name.casefold())]
    if len(matches) != 1:
        raise UserError(f"无法唯一匹配{role}的“{stem}” {variant}，请核对该职业的录像名和版本。")
    return matches[0]
