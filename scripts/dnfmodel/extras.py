"""What a subclass has besides the character's own body, where it is in the client and how many frames it needs.

    dnfmodel extras                                   the classes and subclasses covered
    dnfmodel extras 女鬼剑 驭剑士                       one subclass on one screen
    dnfmodel extras 女鬼剑 驭剑士 --type fx --skill 千军破   one skill with every IMG
    dnfmodel extras 女鬼剑 驭剑士 --check               compare the table with this computer's client (read only)

The tables (data/extras/<class id>.json) were surveyed from one client on the date they carry and hold facts only. They are
read without a client, a project or the video toolkit; only --check needs the game. scripts/build_extras_data.py makes them.
"""
from __future__ import annotations

import functools
import hashlib
import json
import re
from pathlib import Path

from .common import UserError, emit, norm

DATA = Path(__file__).with_name("data") / "extras"
CASES = DATA.parent / "fx_cases.json"
TYPES = {
    "buff": ("Buff 动画", ("buff动画",)), "still": ("一觉插画", ("一觉", "插画")), "second": ("二觉演出", ("二觉", "二觉横幅", "横幅")),
    "third": ("三觉特写", ("三觉", "特写")), "doll": ("变装小人", ("小人",)), "fx": ("技能特效", ("特效", "技能")),
    "voice": ("语音", ("配音",)),
}
# These two have no body or clothes of their own in the client's archives; class id -> whose they wear.
SHARED = {"demonicswordsman": "swordman", "creator": "mage"}
GREY = "原名和 (18) 文件是灰的，只有 (tn) 文件有颜色；只转色相的换色对灰图不起作用，游戏用哪份没有核实"


def kind_of(text):
    key = norm(text)
    for kind, (label, others) in TYPES.items():
        if key in (kind, norm(label), *map(norm, others)):
            return kind
    raise UserError(f"没有“{text}”这一类。可用：" + "、".join(f"{k}（{v[0]}）" for k, v in TYPES.items()))


def load(ident):
    return json.loads((DATA / f"{ident}.json").read_text("utf-8"))


def tables():
    return [load(p.stem) for p in sorted(DATA.glob("*.json"))]


def shared_look(ident):
    """What to tell the player when this class wears the same body files as another one, else None."""
    pair = next((p for p in SHARED.items() if ident in p), None)
    if not pair:
        return None
    guest, host = (load(i)["职业"] for i in pair)
    return (f"{guest}和{host}共用素体、时装和武器，给其中一个做的整身补丁会同时改掉另一个。技能特效、Buff、觉醒和语音各有各的文件。"
            "这是按客户端资源索引判断的，没有进游戏确认。")


def _named(rows, text):
    """Entries of [(names, value)] called text: an exact name or alias first, else the ones that contain it."""
    key = norm(text)
    exact = [v for names, v in rows if key in map(norm, names)]
    return exact or [v for names, v in rows if any(key in norm(n) for n in names)]


def find(cls, sub=None):
    """(class table, subclass name or None). A subclass name alone is enough when only one class has it."""
    every = tables()
    hits = _named([((t["id"], t["职业"], *t["别名"]), t) for t in every], cls)
    if not hits:
        subs = [(t, n) for t in every for n in _named([((n, *v["别名"]), n) for n, v in t["转职"].items()], cls)]
        if len(subs) == 1 and not sub:
            return subs[0]
        if subs:
            raise UserError(f"“{cls}”要连职业一起写：" + "、".join(f"{t['职业']} {n}" for t, n in subs))
        raise UserError(f"资料里没有“{cls}”。已有：" + "、".join(t["职业"] for t in every))
    if len(hits) > 1:
        raise UserError(f"“{cls}”对应几个职业，写全名：" + "、".join(t["职业"] for t in hits))
    table = hits[0]
    if not sub:
        return table, next(iter(table["转职"])) if len(table["转职"]) == 1 else None
    names = _named([((n, *v["别名"]), n) for n, v in table["转职"].items()], sub)
    if len(names) != 1:
        raise UserError(f"{table['职业']}里" + (f"“{sub}”对应几个转职：{'、'.join(names)}" if names else f"没有“{sub}”。已有：{'、'.join(table['转职'])}"))
    return table, names[0]


@functools.lru_cache(maxsize=1)
def _owners():
    """({picture IMG: (class id, frame that shows this subclass or None)}, {Buff file name: class id}), all lower case.

    Pictures are the full-canvas ones `video build` can write: the first awakening still and the cut-ins. The pixel dolls
    are placed frame by frame on the character, so they are left out on purpose.
    """
    pictures, buffs = {}, {}
    for t in tables():
        for v in t["转职"].values():
            for e in (v["一觉插画"], v["二觉演出"], v["三觉特写"], *v["其他切入图"].values()):
                if not e:
                    continue
                slot = re.search(r"本转职看第 (\d+) 帧", e["依据"]) if e is v["一觉插画"] and e["帧数"] > 1 else None
                for path in (e["IMG"], *(a["IMG"] for a in e.get("别名", []))):
                    pictures[path.lower()] = (t["id"], int(slot[1]) if slot else None)
            for b in (v["Buff"], *v["Buff"]["另一套"]):
                buffs[b["文件"].rsplit("/", 1)[-1].lower()] = t["id"]
    return pictures, buffs


def picture_owner(path):
    """Class id of a surveyed still or cut-in, None when the survey does not have it."""
    return _owners()[0].get(path.lower(), (None, None))[0]


def picture_slot(path):
    """Which frame of a still that holds several subclasses' pictures is this one's, or None."""
    return _owners()[0].get(path.lower(), (None, None))[1]


def buff_owner(name):
    return _owners()[1].get(name.lower())


def _skill_row(table, s, full):
    out = {k: v for k, v in s.items() if k != "IMG"}
    out.setdefault("NPK", f"sprite_character_{table['目录']}_effect_{s['目录']}.NPK")
    out["IMG数"] = len(s["IMG"])
    if full:
        out["IMG"] = images(table, s)
        if s.get("属性"):
            used = {n for names in s["属性"].values() for n in names}
            out["不分属性"] = [r.split("|")[0] for r in s["IMG"] if r.split("|")[0] not in used]
    return out


def mechanic_cases(table, name):
    """Inspected targets outside the usual female effect packs. Never infer in-game bindings from them."""
    if table.get("id") not in ("gunner", "gunner_at") or name != "机械师":
        return []
    result = []
    for case in json.loads(CASES.read_text("utf-8"))["mechanic"]:
        rows = [{"IMG": p, "版本": f"V{v}", "帧数": n, "指纹": sha, "历史分工": task}
                for p, v, n, sha, task in case["记录"]]
        result.append({k: v for k, v in case.items() if k != "记录"} |
                      {"IMG": rows, "IMG数": len(rows), "帧数": sum(r["帧数"] for r in rows),
                       "男女可能共用": True, "补充": "机械师 v08 历史层，当前技能绑定未核实"})
    return result


def images(table, s):
    base = f"sprite/character/{table['目录']}/effect/{s['目录']}/"
    rows = []
    for text in s["IMG"]:
        name, version, frames, canvas, digest = text.split("|")
        rows.append({"IMG": name if name.startswith("sprite/") else base + name, "版本": version, "帧数": int(frames), "画布": canvas, "指纹": digest})
    return rows


def query(table, name, kinds=(), skill=None):
    """The part of one subclass that was asked for."""
    v = table["转职"][name]
    kinds = list(kinds) or (["fx"] if skill else list(TYPES))
    out = {"职业": table["职业"], "转职": name, "盘点日期": table["盘点日期"]}
    if shared_look(table.get("id")):
        out["共用外观"] = shared_look(table.get("id"))
    for kind in kinds:
        if kind == "buff":
            out["Buff 动画"] = {**v["Buff"], "觉醒视频": v["觉醒视频"]}
        elif kind == "fx":
            rows = v["技能特效"]
            supplemental = mechanic_cases(table, name)
            if skill:
                rows = _named([((s["技能名"], s["目录"]), s) for s in rows], skill)
                if not rows:
                    hits = _named([((s["技能名"], s["目录"], *s["别名"]), s) for s in supplemental], skill)
                    if hits:
                        out["技能特效"] = hits
                        continue
                    raise UserError(f"{table['职业']} {name} 没有叫“{skill}”的技能特效。先看全部：dnfmodel extras {table['职业']} {name} --type fx")
            out["技能特效"] = [_skill_row(table, s, bool(skill)) for s in rows]
            if not skill and len(kinds) == 1:
                out["不归本转职的特效"] = table["通用特效"]
                if supplemental:
                    out["历史召唤物"] = [s["技能名"] for s in supplemental]
        elif kind == "voice":
            out["语音"] = {"NPK": table["语音包"]["NPK"], "目录": table["语音包"]["目录"], **v["语音"]}
        else:
            label = TYPES[kind][0]
            out[label] = v[label]
            if kind in ("second", "third") and v["其他切入图"]:
                out["其他切入图"] = v["其他切入图"]
    return out


def _img_line(e):
    if not e:
        return "客户端插画包里没有"
    extra = [f"别名 {a['IMG'].rsplit('/', 1)[-1]}（{'同图' if a['同图'] else '画面不同'}）" for a in e.get("别名", [])]
    return "，".join([f"{e['IMG']}  {e['版本']} {e['帧数']} 帧 画布 {e['画布']}", *extra])


def as_text(r):
    lines = [f"{r['职业']} {r['转职']}（{r['盘点日期']} 盘点）"]
    if "共用外观" in r:
        lines.append(f"注意：{r['共用外观']}")
    if "Buff 动画" in r:
        b = r["Buff 动画"]
        lines += [f"Buff 动画  {x['文件']}" for x in [b, *b["另一套"]]]
    for label in ("一觉插画", "二觉演出", "三觉特写"):
        if label in r:
            lines.append(f"{label}  {_img_line(r[label])}")
            if r[label] and "人物和武器相符" not in r[label]["依据"]:
                lines.append(f"  注意：{r[label]['依据']}")
    lines += [f"其他切入图  {k}：{_img_line(e)}" for k, e in (r.get("其他切入图") or {}).items()]
    lines += [f"变装小人  [{g['图层']}] {_img_line(g)}" for g in r.get("变装小人", [])]
    for s in r.get("技能特效", []):
        if s.get("补充"):
            lines.append(f"  {s['技能名']}  {s['NPK']}  {s['IMG数']} 层，{s['帧数']} 帧位。{s['补充']}，男女可能共用。")
            lines.extend(f"    {e['IMG']}  {e['帧数']} 帧  {e['历史分工']}" for e in s["IMG"])
            continue
        lines.append(f"{'★' if s.get('推荐') else ' '} {s['技能名']}（{s['目录']}）{s['IMG数']} 个 IMG {s['帧数']} 帧 {s['MB']}MB {'、'.join(s['主色'])}"
                     + (f"  共用：{'、'.join(s['共用'])}" if s.get("共用") else "") + ("  男女可能共用" if s.get("男女可能共用") else "")
                     + ("  归属是推测" if s.get("归属推测") else "") + ("  按属性分色：" + "、".join(s["属性"]) if s.get("属性") else ""))
        if s.get("原名灰图"):
            lines.append(f"    注意：{GREY}")
        if "IMG" in s:
            owner = {}
            for element, names in s.get("属性", {}).items():
                for n in names:
                    owner.setdefault(n, []).append(element)
            for e in s["IMG"]:
                short = e["IMG"].split(f"/{s['目录']}/", 1)[-1]
                mark = ("  " + "、".join(owner[short]) if short in owner else "  不分属性") if owner else ""
                lines.append(f"    {e['IMG']}  {e['版本']} {e['帧数']} 帧 {e['画布']}{mark}")
    if r.get("历史召唤物"):
        lines.append("历史召唤物另查 --skill，可能男女共用，当前绑定未核实。"+"、".join(r["历史召唤物"]))
    if r.get("不归本转职的特效"):
        for common, title in ((True, "全职业通用（改了所有转职都变）"), (False, "没查到归哪个转职")):
            rows = [g for g in r["不归本转职的特效"] if g["全职业通用"] is common]
            if rows:
                lines.append(f"{title}：" + "、".join(f"{g['技能名']}（{g['目录']}）" for g in rows))
    if "语音" in r:
        v = r["语音"]
        lines.append(f"语音  SoundPacks/{v['NPK']} {v['目录']}/，按文件名归到本转职 {v['条数']} 条")
        lines += [f"  {k}：{'、'.join(v[k])}" for k in ("觉醒", "其他") if v[k]]
    return "\n".join(lines)


def check(table, name=None, kinds=(), skill=None):
    """Compare the recorded files with the local client. Reads only; returns what is gone or changed."""
    from dnf_paths import GamePathError, require_game
    from dnf_resources import read_npk
    try:
        packs = require_game()
    except GamePathError as exc:
        raise UserError(f"没有可用的游戏客户端，无法核对（{exc}）。资料本身照样能查。") from exc
    index, changed, seen = {}, [], set()

    def pack(folder, npk):
        path = packs.parent / folder / npk
        if path not in index:
            index[path] = {e["path"].lower(): e for e in read_npk(path)} if path.is_file() else {}
        return path, index[path]

    def one(where, npk, img, frames, digest):
        if img in seen:
            return
        seen.add(img)
        path, entries = pack("ImagePacks2", npk)
        e = entries.get(img.lower())
        if not e:
            return changed.append(dict(转职=where, 文件=img, 变化="客户端里没有了"))
        with path.open("rb") as stream:
            stream.seek(e["offset"])
            now = hashlib.sha1(stream.read(e["length"])).hexdigest()
        if not now.startswith(digest):
            same = e["frame_count"] == frames
            changed.append(dict(转职=where, 文件=img, 变化="内容变了，帧数没变" if same else f"帧数 {frames} → {e['frame_count']}，以前的成品不能直接用"))

    def clip(where, v):
        if v["文件"] in seen:
            return
        seen.add(v["文件"])
        path = packs.parent / v["文件"]
        if not path.is_file():
            return changed.append(dict(转职=where, 文件=v["文件"], 变化="客户端里没有了"))
        data = path.read_bytes()
        if not hashlib.sha1(data).hexdigest().startswith(v["指纹"]):
            changed.append(dict(转职=where, 文件=v["文件"], 变化="内容变了" + ("" if data[:6] == b"Neople" else "，现在不是官方文件（可能装了补丁）")))

    kinds = set(kinds) or ({"fx"} if skill else set(TYPES))
    for sub in [name] if name else table["转职"]:
        v = table["转职"][sub]
        if "buff" in kinds:
            for row in (v["Buff"], *v["Buff"]["另一套"], v["觉醒视频"]):
                clip(sub, row)
        stills = [v[TYPES[k][0]] for k in ("still", "second", "third") if k in kinds]
        stills += list(v["其他切入图"].values()) if kinds & {"second", "third"} else []
        for e in stills + (v["变装小人"] if "doll" in kinds else []):
            if e:
                one(sub, e["NPK"], e["IMG"], e["帧数"], e["指纹"])
                for a in e.get("别名", []):
                    one(sub, e["NPK"], a["IMG"], a["帧数"], a["指纹"])
        if "fx" in kinds:
            for s in query(table, sub, ("fx",), skill)["技能特效"] if skill else v["技能特效"]:
                npk = s.get("NPK") or f"sprite_character_{table['目录']}_effect_{s['目录']}.NPK"
                for e in images(table, s) if isinstance(s["IMG"][0], str) else s["IMG"]:
                    one(sub, npk, e["IMG"], e["帧数"], e["指纹"])
        if "voice" in kinds:
            _, sounds = pack("SoundPacks", table["语音包"]["NPK"])
            for stem in (*v["语音"]["觉醒"], *v["语音"]["其他"]):
                file = f"{table['语音包']['目录']}/{stem}.ogg"
                seen.add(file)
                if file.lower() not in sounds:
                    changed.append(dict(转职=sub, 文件=file, 变化="客户端里没有了"))
    return {"职业": table["职业"], "转职": name, "盘点日期": table["盘点日期"], "核对": len(seen), "一致": not changed, "变化": changed}


def check_text(r):
    head = f"{r['职业']}{' ' + r['转职'] if r['转职'] else ''}：核对 {r['核对']} 个文件（{r['盘点日期']} 盘点），"
    if r["一致"]:
        return head + "和这台电脑的客户端一致。"
    rows = [f"  {c['转职']} {c['文件']}：{c['变化']}" for c in r["变化"][:40]]
    more = [f"  另有 {len(r['变化']) - 40} 个，用 --json 看全部"] if len(r["变化"]) > 40 else []
    return "\n".join([head + f"{len(r['变化'])} 个有变化，做之前以客户端为准：", *rows, *more])


def cmd_extras(a):
    kinds = [kind_of(x) for part in a.type or () for x in part.replace("，", ",").split(",") if x]
    if a.skill and any(k != "fx" for k in kinds):
        raise UserError("--skill 只用来查技能特效，和 --type fx 一起用，或不写 --type。")
    if not a.cls:
        if a.check or kinds or a.skill:
            raise UserError("先写职业，例如：dnfmodel extras 女鬼剑 驭剑士 --check")
        rows = [{"id": t["id"], "职业": t["职业"], "转职": list(t["转职"]), "盘点日期": t["盘点日期"]} for t in tables()]
        return emit(rows, a.json, "\n".join(f"{r['职业']}：{'、'.join(r['转职'])}" for r in rows))
    table, name = find(a.cls, a.sub)
    if a.check:
        r = check(table, name, kinds, a.skill)
        emit(r, a.json, check_text(r))
        return 0 if r["一致"] else 1
    if name:
        r = query(table, name, kinds, a.skill)
        return emit(r, a.json, as_text(r))
    if kinds or a.skill:
        raise UserError(f"再写上转职：{'、'.join(table['转职'])}")
    rows = [{"转职": n, "别名": v["别名"], "二觉帧数": v["二觉演出"]["帧数"], "三觉帧数": v["三觉特写"]["帧数"],
             "小人帧数": next(g["帧数"] for g in v["变装小人"] if g["图层"] == "人物层"), "技能特效": len(v["技能特效"]),
             "推荐先做": [s["技能名"] for s in v["技能特效"] if s.get("推荐")], "语音条数": v["语音"]["条数"]} for n, v in table["转职"].items()]
    note = shared_look(table.get("id"))
    emit({"职业": table["职业"], "盘点日期": table["盘点日期"], **({"共用外观": note} if note else {}), "转职": rows}, a.json, "\n".join(
        ([f"注意：{note}"] if note else []) + [f"{r['转职']}：二觉 {r['二觉帧数']} 帧，三觉特写 {r['三觉帧数']} 帧，小人 {r['小人帧数']} 帧，技能特效 {r['技能特效']} 组"
        f"（推荐先做 {'、'.join(r['推荐先做'])}），语音 {r['语音条数']} 条" for r in rows]))


def register(add):
    sp = add("extras", cmd_extras, "查一个转职的额外内容（特效、Buff、二觉、三觉、插画、语音）在哪、多少帧；只读，不需要工程")
    sp.add_argument("cls", nargs="?", metavar="职业")
    sp.add_argument("sub", nargs="?", metavar="转职")
    sp.add_argument("--type", action="append", metavar="类型", help="只看一类，可用逗号写几类：" + "、".join(f"{k}（{v[0]}）" for k, v in TYPES.items()))
    sp.add_argument("--skill", metavar="技能", help="技能名或目录名，列出它的全部 IMG")
    sp.add_argument("--check", action="store_true", help="和本机客户端核对，只读；有变化时退出码 1")
    return sp
