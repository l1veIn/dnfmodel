"""Discover installed character rigs and matching untagged preview layers, read only."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import struct
import sys
import unicodedata

from dnf_paths import require_game
from dnf_resources import ImgArchive, read_npk


# The client determines which rigs, prefixes, counts and layers exist. These are
# player-facing names, aliases and preferred preview types only.
ROLES = {
    "swordman": ("男鬼剑士", "katana", "男鬼剑 男剑士 男剑 mslayer 剑魂 狂战士 红眼 阿修罗 鬼泣 剑影"),
    "swordman_at": ("女鬼剑士", "katana", "女鬼剑 女剑士 女剑 fslayer 剑宗 剑魔 剑帝 暗帝 刃影"),
    "fighter": ("女格斗家", "boxglove", "女格斗 女拳 ffighter 女气功 女散打 女街霸 女柔道"),
    "fighter_at": ("男格斗家", "boxglove", "男格斗 男拳 mfighter 男气功 男散打 男街霸 男柔道"),
    "gunner": ("男神枪手", "rev", "男枪手 男枪 mgunner 男漫游 男机械 男弹药 男大枪 合金战士"),
    "gunner_at": ("女神枪手", "rev", "女枪手 女枪 fgunner 女漫游 女机械 女弹药 女大枪"),
    "mage": ("女魔法师", "staff", "女法师 女法 萝莉 fmage 战法 战斗法师 召唤师 魔道 奶萝"),
    "mage_at": ("男魔法师", "staff", "男法师 男法 mmage 冰结师 逐风者 血法师 次元行者 魔皇"),
    "priest": ("男圣职者", "cross", "男圣职 男牧师 大叔 奶爸 蓝拳 mpriest"),
    "priest_at": ("女圣职者", "cross", "女圣职 女牧师 奶妈 巫女 团长 四姨 fpriest"),
    "thief": ("暗夜使者", "dagger", "暗夜 盗贼 刺客 影舞者 忍者 死灵术士"),
    "knight": ("守护者", "lswd", "女骑士 精灵骑士 混沌魔灵 帕拉丁 龙骑士"),
    "demoniclancer": ("魔枪士", "halberd", "魔枪 征战者 决战者 狩猎者 暗枪士"),
    "gunblader": ("枪剑士", "mswd", "枪剑 暗刃 特工 战线佣兵 源能专家"),
    "archer": ("弓箭手", "lbow", "弓手 缪斯 旅人 猎人 妖护使"),
    "imperialknight": ("帝国骑士", "anchor", "帝国骑"),
}
LABELS = {
    "katana": "太刀", "club": "钝器", "sswd": "短剑", "lswd": "巨剑", "beamswd": "光剑",
    "boneswd": "骨剑", "gemswd": "宝石剑", "lkatana": "长太刀", "lgswd": "长剑",
    "staff": "法杖", "rod": "魔杖", "broom": "扫把", "pole": "棍棒", "spear": "矛",
    "cross": "十字架", "axe": "战斧", "rosary": "念珠", "scythe": "镰刀", "totem": "图腾", "khakkhara": "锡杖",
    "boxglove": "拳套", "knuckle": "手套", "claw": "爪", "tonfa": "东方棍", "gauntlet": "臂铠",
    "boneclaw": "骨爪", "arm": "臂套", "glove": "手套（glove）",
    "rev": "左轮", "auto": "自动手枪", "hcan": "手炮", "bowgun": "手弩", "musket": "步枪",
    "dagger": "匕首", "twinswd": "双剑", "chakraweapon": "苦无", "wand": "手杖",
    "halberd": "战戟", "beamspear": "光枪", "pike": "长枪", "javelin": "暗矛",
    "mswd": "重剑", "sblade": "小太刀", "lblade": "长刀", "coreswd": "源力剑",
    "lbow": "玄机弓", "sbow": "神弦弓", "cbow": "强攻弩", "ebow": "妖影弓", "pbow": "嵌合弓",
    "anchor": "枪锚",
}
_ALIASES = {"左轮枪": "rev", "左轮手枪": "rev", "自动": "auto", "长弓": "lbow", "锚": "anchor"}
_PACK = re.compile(r"sprite_character_([a-z0-9_]+)_((?:at)?equipment)_(avatar_skin|weapon_([a-z]+))\.npk")
_BODY = re.compile(r"([a-z0-9]+)_body0000\.img")
_STEM = {"arm": "arms", "boneclaw": "bclaw", "boxglove": "bglove", "boneswd": "bswd"}
# Typical back-to-front order cross-checked against matching local layer names.
# This is an overlay preview hint; the NPK directory itself contains no depth.
_ORDER = {letter: i for i, letter in enumerate("gdbeac")}
_BAD_PACK = (OSError, ValueError, IndexError, NotImplementedError, struct.error)


def _key(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    text = re.sub(r"[\s_./()\-]", "", text)
    if text.endswith(("男", "女")):
        text = text[-1] + text[:-1]
    return text


def _inventory(game):
    folder = Path(game) if game is not None else require_game()
    packs = defaultdict(dict)
    for file in folder.iterdir():
        match = _PACK.fullmatch(file.name.casefold())
        if match and file.is_file():
            cls, eq, _, kind = match.groups()
            packs[cls, eq][kind or "skin"] = file
    for (cls, eq), files in sorted(packs.items()):
        if "skin" not in files:
            continue
        ident = cls + ("_at" if eq == "atequipment" else "")
        name, preferred, aliases = ROLES.get(ident, (ident, "", ""))
        info = dict(id=ident, name=name, aliases=aliases.split(), cls=cls, eq=eq)
        yield info, files, preferred


def _check_layer(stream, row, count):
    stream.seek(row["offset"])
    img = ImgArchive(stream.read(row["length"]))
    if img.count < count:
        raise ValueError(f"{row['path']} 帧位不足")
    # Resolve every reference, including links. Many layers are transparent for
    # part of the animation. All-empty placeholders are not useful for previews.
    visible = False
    for i in range(count):
        frame = img.resolve(i)
        visible |= max(frame["width"], frame["height"]) > 1
    return visible


def _body(file, folder):
    rows = read_npk(file)
    base = folder + "avatar/skin/"
    candidates = [r for r in rows if r["path"].startswith(base) and r["frame_count"]]
    counts = Counter(r["frame_count"] for r in candidates)
    with file.open("rb") as stream:
        for row in candidates:
            match = _BODY.fullmatch(row["path"][len(base):])
            if match and counts[row["frame_count"]] == max(counts.values()) and _check_layer(stream, row, row["frame_count"]):
                return match[1], row["frame_count"]
    raise ValueError(f"{file.name} 缺少与主骨架匹配的默认身体图层")


def _layers(file, folder, kind, prefix, frames):
    # Some older packs use unprefixed names. Do not strip '(tn)' or join an
    # unrelated layer (e.g. javelin in pike) into the selected set.
    names = {kind, _STEM.get(kind, kind)}
    pattern = re.compile(rf"((?:{prefix}_)?(?:{'|'.join(sorted(names))}))(\d{{4,5}})([a-wyz])(\d?)\.img")
    base = folder + f"weapon/{kind}/"
    groups = defaultdict(list)
    for row in read_npk(file):
        path = row["path"]
        if not path.startswith(base) or (row["frame_count"] or 0) < frames:
            continue
        match = pattern.fullmatch(path[len(base):])
        if match:
            stem, code, letter, suffix = match.groups()
            groups[int(code), not stem.startswith(prefix + "_"), stem, code].append((letter, suffix, row))
    with file.open("rb") as stream:
        for key in sorted(groups):
            selected = []
            for _, _, row in sorted(groups[key], key=lambda item: (_ORDER.get(item[0], len(_ORDER)), item[:2])):
                if _check_layer(stream, row, frames):
                    selected.append(row["path"][len(base):-4])
            if selected:
                return selected
    return []


def _describe(info, files, preferred, weapon=None):
    folder = f"sprite/character/{info['cls']}/{info['eq']}/"
    prefix, frames = _body(files["skin"], folder)
    choices = {}
    for kind, file in sorted(files.items()):
        if kind in ("skin", "shield"):
            continue
        try:
            layers = _layers(file, folder, kind, prefix, frames)
        except _BAD_PACK:
            continue
        if layers:
            choices[kind] = layers
    if not choices:
        raise ValueError(f"{info['name']} 找不到可覆盖 {frames} 帧的原版装备图层")
    selected = preferred if preferred in choices else next(iter(choices))
    if weapon:
        requested = _key(_ALIASES.get(weapon, weapon))
        selected = next((k for k in choices if requested in {_key(k), _key(LABELS.get(k, k))}), None)
        if not selected:
            raise ValueError(f"{info['name']} 没有可用的 {weapon}，可选 {'、'.join(choices)}")
    return dict(**info, prefix=prefix, body=f"skin/{prefix}_body0000", frames=frames, weapon=selected,
                weapon_label=LABELS.get(selected, selected), weapon_layers=choices[selected], weapons=list(choices),
                equipment_layers=choices)


def list_characters(game=None, *, errors=None):
    """Return usable installed rigs. Pass an empty list for skipped-pack diagnostics."""
    result = []
    for info, files, preferred in _inventory(game):
        try:
            result.append(_describe(info, files, preferred))
        except _BAD_PACK as exc:
            if errors is not None:
                errors.append(f"{info['name']} · {exc}")
    return result


def resolve_character(name, game=None, weapon=None):
    """Match a Chinese name, nickname, workbench ID or exact class/equipment pair."""
    names = []
    for info, files, preferred in _inventory(game):
        names.append(info["name"])
        options = [info["id"], info["name"], *info["aliases"], f"{info['cls']}/{info['eq']}"]
        if _key(name) in map(_key, options):
            return _describe(info, files, preferred, weapon)
    raise ValueError(f"未匹配到职业“{name}”。请明确男女职业，可识别的客户端骨架有 {'、'.join(names) or '无'}。")


def main():
    parser = argparse.ArgumentParser(description="从本机 DNF 只读识别职业、主骨架和可用装备图层")
    parser.add_argument("name", nargs="?", help="例如 女鬼剑 或 swordman_at")
    parser.add_argument("--weapon", help="指定预览装备，例如 katana")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    errors = []
    try:
        if args.weapon and not args.name:
            parser.error("指定装备时也需要职业名")
        rows = [resolve_character(args.name, weapon=args.weapon)] if args.name else list_characters(errors=errors)
    except _BAD_PACK as exc:
        print(exc, file=sys.stderr)
        return 2
    for error in errors:
        print(error, file=sys.stderr)
    if args.json:
        print(json.dumps(rows[0] if args.name else rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print("{name}  {id}  {prefix}  {frames} 帧  {weapon_label} ({weapon})".format(**row))
    return 0 if rows else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
