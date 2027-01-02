"""Turn the toolkit's per-class survey (职业库/<职业>/额外内容.json) into the compact tables the skill ships.

    python scripts/build_extras_data.py <职业库 folder>

Writes scripts/dnfmodel/data/extras/<class id>.json, read by `dnfmodel extras`. Facts only: paths inside the client, frame
counts, canvas sizes, colours and the first 8 hex digits of each file's SHA-1. Per-frame coordinates, sizes of single frames
and the per-line voice table are left out (`dnfmodel audio catalog` reads voices from the client itself).
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "scripts" / "dnfmodel" / "data" / "extras"
# survey name -> (class id, class folder under sprite/character)
CLASSES = {
    "女鬼剑": ("swordman_at", "swordman"), "男鬼剑": ("swordman", "swordman"), "女格斗家": ("fighter", "fighter"),
    "男格斗家": ("fighter_at", "fighter"), "女枪手": ("gunner_at", "gunner"), "男神枪手": ("gunner", "gunner"),
    "女法师": ("mage", "mage"), "男法师": ("mage_at", "mage"), "女圣职者": ("priest_at", "priest"), "男圣职者": ("priest", "priest"),
    "暗夜使者": ("thief", "thief"), "守护者": ("knight", "knight"), "魔枪士": ("demoniclancer", "demoniclancer"),
    "枪剑士": ("gunblader", "gunblader"), "弓箭手": ("archer", "archer"), "帝国骑士": ("imperialknight", "imperialknight"),
    "黑暗武士": ("demonicswordsman", "demonicswordsman"), "缔造者": ("creator", "mage"),
}
ALIASES = {"女鬼剑": ["女鬼剑士"], "男鬼剑": ["男鬼剑士"], "女枪手": ["女神枪手"], "男神枪手": ["男枪手"], "女法师": ["女魔法师"],
           "男法师": ["男魔法师"], "男圣职者": ["男光职者"], "女圣职者": ["女光职者"], "暗夜使者": ["暗夜"], "魔枪士": ["魔枪"], "黑暗武士": ["黑武"]}
PRIVATE = re.compile(r"[A-Za-z]:[\\/]|Users|WeGame|@")
# Berserker effects whose plain and (18) files are grey while the (tn) files carry the colour, measured 2026-12-24.
GREY_TN = {("男鬼剑", "狂战士")}


def short(fp):
    return fp[:8]


def img(e):
    row = {"IMG": e["IMG"], "NPK": e["NPK"], "版本": e["版本"], "帧数": e["帧数"], "空帧": e["空帧"], "画布": e["画布"],
           "指纹": short(e["指纹"])}
    if e.get("别名"):
        row["别名"] = [{"IMG": a["IMG"], "帧数": a["帧数"], "同图": a["与主图内容相同"], "指纹": short(a["指纹"])} for a in e["别名"]]
    return row


def video(v):
    return {"文件": v["文件"], "字节": v["字节"], "指纹": short(v["指纹"])}


def skill(s, folder, grey):
    base = f"sprite/character/{folder}/effect/{s['目录']}/"

    def name(path):
        return path[len(base):] if path.startswith(base) else path
    out = {"技能名": s["技能名"], "目录": s["目录"]}
    if s["NPK"].lower() != f"sprite_character_{folder}_effect_{s['目录']}.npk":
        out["NPK"] = s["NPK"]
    out.update({"帧数": s["帧数"], "MB": s["大小MB"], "主色": s["主色"]})
    if s["共用"]:
        out["共用"] = s["共用"]
    elif "未核实" in s["共用说明"]:
        out["男女可能共用"] = True
    if s["推荐定制"]:
        out["推荐"] = True
    if "推测的" in s["依据"]:
        out["归属推测"] = True
    if grey and any("/(tn)" in r["IMG"] for r in s["IMG表"]):
        out["原名灰图"] = True
    groups = {k: [name(p) for p in v] for k, v in s["属性分组"].items() if k not in ("共用", "依据")}
    if groups:
        out["属性"] = groups
        out["属性依据"] = s["属性分组"]["依据"].split("；")[0]
    # one string per IMG: name|version|frames|canvas|fingerprint
    out["IMG"] = ["|".join([name(r["IMG"]), r["版本"], str(r["帧数"]), r["画布"] or "-", short(r["指纹"])]) for r in s["IMG表"]]
    return out


def subclass(job, name, v, folder):
    def note(e):
        return {**img(e), "依据": e["转职依据"]} if e else None
    second = note(v["二觉演出"])
    second["形式"] = v["二觉演出"]["形式"]
    stem = lambda p: p.rsplit("/", 1)[-1].removesuffix(".ogg")  # noqa: E731
    return {
        "别名": v["别名"],
        "Buff": {**video(v["Buff动画"]["原版"]), "另一套": [video(x) if isinstance(x, dict) else x for x in v["Buff动画"]["另一套"]]},
        "觉醒视频": video(v["觉醒视频"]),
        "一觉插画": note(v["一觉插画"]), "二觉演出": second, "三觉特写": note(v["三觉特写"]),
        "其他切入图": {k: img(e) for k, e in v["其他切入图"].items()},
        "变装小人": [{"图层": g["图层"], **img(g)} for g in v["变装小人"]["图层"]],
        "技能特效": [skill(s, folder, (job, name) in GREY_TN) for s in v["技能特效"]],
        "语音": {"条数": v["语音"]["本转职条数"], "觉醒": [stem(p) for p in v["语音"]["觉醒"]], "其他": [stem(p) for p in v["语音"]["其他"]]},
    }


def convert(job, o):
    ident, folder = CLASSES[job]
    pack = o["语音包"]
    voice_dir = pack["条目"][0]["文件"].rsplit("/", 1)[0]
    data = {"格式版本": 1, "id": ident, "职业": job, "别名": ALIASES.get(job, []), "目录": folder, "盘点日期": o["盘点日期"],
            "语音包": {"NPK": pack["NPK"], "目录": voice_dir, "条数": pack["条数"], "分类统计": pack["分类统计"]},
            "通用特效": [{"目录": g["目录"], "技能名": g["技能名"], "NPK": g["NPK"], "全职业通用": g["说明"].startswith("全职业")} for g in o["通用特效"]]}
    dump = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    # one subclass per line: small, and a survey of one subclass shows up as one changed line
    subs = ",\n".join(f"{dump(k)}:{dump(subclass(job, k, v, folder))}" for k, v in o["转职"].items())
    text = dump(data)[:-1] + ',"转职":{\n' + subs + "\n}}\n"
    assert json.loads(text)["转职"].keys() == o["转职"].keys()
    if PRIVATE.search(text):
        raise SystemExit(f"{job}：资料里有本机路径或个人信息，没有写出：{PRIVATE.search(text).group(0)}")
    return ident, text


def main(source):
    missing = [j for j in CLASSES if not (source / j / "额外内容.json").is_file()]
    if missing:
        raise SystemExit("缺少：" + "、".join(missing))
    rows = [convert(j, json.loads((source / j / "额外内容.json").read_text("utf-8"))) for j in CLASSES]
    OUT.mkdir(parents=True, exist_ok=True)
    for ident, text in rows:
        (OUT / f"{ident}.json").write_bytes(text.encode("utf-8"))
    print(f"{len(rows)} 个职业，{sum(len(t.encode('utf-8')) for _, t in rows) / 1e6:.2f} MB")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]))
