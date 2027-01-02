"""Bootstrap a character reference project for Codex. Never generate art or write to DNF."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from dnf_paths import require_game
from character_catalog import resolve_character, LABELS
from dnf_resources import read_npk

from dnfmodel_env import WORK as ROOT, KIT, TOOL, ensure_workspace, replace_file
DESIGN = ROOT / "design"


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
    replace_file(tmp.name, path)


def compatible_weapons(game, preset):
    """Only offer layers actually present in this installation."""
    for item in preset["preview"]["weapons"]:
        kind = item["kind"]
        path = game / f"sprite_character_swordman_atequipment_weapon_{kind}.NPK"
        if not path.exists():
            continue
        layers = {row["path"] for row in read_npk(path) if (row.get("frame_count") or 0) >= preset["frames"]}
        folder = f"sprite/character/swordman/atequipment/weapon/{kind}/"
        if all(folder + layer + ".img" in layers for layer in item["layers"]):
            row = item.copy()
            if folder + row["middle_layer"] + ".img" not in layers:
                row.pop("middle_layer")
            yield row


def plan_for(role, plan, segments):
    """Keep the original slot numbering even for automatically split action candidates."""
    if plan.get("clips"):
        clips = plan["clips"]
    else:
        core = {a: (b, name) for name, (a, b) in plan.get("core", {}).items()}
        clips = []
        cuts = {a for a, b in segments}
        i = 0
        while i < role["frames"]:
            if i in core:
                end, name = core[i]
            else:
                limit = min(i + 8, min((a for a in core if a > i), default=role["frames"]))
                cut = max((c for c in cuts if i+3 <= c <= limit), default=limit)
                end = cut - 1
                name = f"待辨认 {i+1}–{end+1}"
            clips.append(dict(name=name, start=i, end=end))
            i = end + 1
    slots = [i for c in clips for i in range(c["start"], c["end"]+1)]
    if sorted(slots) != list(range(role["frames"])):
        raise ValueError("分段必须恰好覆盖全部帧位，不能重复或跳帧。")
    return clips


def mark_inferred(clips, core):
    """Groups named from a class's shipped common groups without a hand-written guide carry "inferred": the names are the
    tool's reading of the client (character_motions.json core, checked by class_survey.refine_core), not checked frame by
    frame. sheet plan warns when the pilot is built from them."""
    names = set(core or {})
    for clip in clips:
        if clip["name"] in names:
            clip["inferred"] = True
    return clips


def preview_for(role, plan, game):
    layers = role["equipment_layers"]
    label = role["weapon"]
    if "preview" in plan:
        options = list(compatible_weapons(game, plan))
        if any(w["kind"] == label for w in options):
            return dict(plan["preview"], default_weapon=label, weapons=options)
    options = [dict(kind=k, label=LABELS.get(k, k), layers=ls) for k, ls in layers.items()]
    return dict(schema=1, label="原版装备", default_weapon=label, weapons=options,
                native_weapon_b_after_layer=None, overlay_only=True,
                note="按原版位置叠加装备，仅供比对。前后遮挡、手位和动作分段需看图确认，节奏为预览值。")


def reference_sheets(key, data, clips):
    """Small reference sets for the first review, not finished or generated artwork."""
    from PIL import Image, ImageDraw
    os.environ["PATCH_ID"] = key
    sys.path.insert(0, str(KIT / "scripts"))
    sys.path.insert(0, str(TOOL / "scripts"))
    from kit import source, motion, grips
    from kit.config import P
    from kit.hands import sprite_hands
    from workbench.character_preview import load
    overlay = load(key, ROOT, P, source)
    out = P.materials / "pilot"
    out.mkdir(parents=True, exist_ok=True)
    groups = {}
    for clip in clips:
        name = clip.get("action", clip["name"])
        if motion.review_for(name)["tier"] == "core":
            groups.setdefault(name, []).extend(range(clip["start"], clip["end"] + 1))
    index = []
    for seq, (action, slots) in enumerate(groups.items(), 1):
        poses, armed, hints = [], [], []
        for i in slots:
            img = source.native_world(i)
            poses.append(img)
            armed.append(overlay.compose(img, i, "native", overlay.default))
            parsed = grips.of(data, i)
            if parsed["kind"] == "unknown":
                # Every detected point is kept, one or two (two fists of a fighter, two pistols): sheet plan, import, check,
                # status and grip-check all read the same record, marked as the tool's estimate until someone checks it.
                points = [[round(x), round(y)] for x, y, *_ in sprite_hands(i)]
                if points:
                    data["review_frames"].setdefault(str(i), {}).update(grips.record(points, "detected"))
            else:
                points = parsed["points"]
            hints.append(points)
        boxes = [im.getbbox() for im in poses + armed if im.getbbox()]
        if not boxes:
            raise ValueError(f"原版动作 {action} 为空，检查客户端图层。")
        left, top = min(b[0] for b in boxes)-12, min(b[1] for b in boxes)-12
        width = max(b[2] for b in boxes)+12-left
        height = max(b[3] for b in boxes)+12-top
        cols = min(4, len(slots))
        rows = (len(slots)+cols-1)//cols
        for tag, sources in (("clean", poses), ("gear", armed), ("guide", poses)):
            board = Image.new("RGBA", (cols*width, rows*height), (74, 87, 109, 255))
            draw = ImageDraw.Draw(board)
            for k, image in enumerate(sources):
                x, y = k%cols*width, k//cols*height
                board.alpha_composite(image.crop((left, top, left+width, top+height)), (x,y))
                if tag == "guide":
                    for px, py in hints[k]:
                        cx, cy = x+px-left, y+py-top
                        draw.ellipse((cx-3,cy-3,cx+3,cy+3), fill="#ff8d25", outline="#fff2cd")
            board.save(out / f"{seq:02d}_{tag}.png")
        index.append(dict(part=seq, action=action, slots=slots, grip_candidates=hints,
                          columns=cols, rows=rows, crop=[left, top, width, height]))
    write(out / "index.json", index)
    print(f"常用动作参考 {out}，clean 为原版，gear 带装备，guide 的候选握点须看图确认。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", help="New project ID")
    parser.add_argument("--role", required=True, help="职业，例如女鬼剑、男格斗家")
    parser.add_argument("--weapon", help="可选，装备类型")
    parser.add_argument("--name", required=True, help="角色名")
    parser.add_argument("--reference", type=Path, help="聊天附件的实际图片路径")
    args = parser.parse_args()
    key, name = args.id, args.name.strip()
    if not name or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,59}", key) or re.fullmatch(r"(?i)(init|survey|con|prn|aux|nul|com\d|lpt\d)", key):
        parser.error("请给出角色名和一个未使用的英文项目 ID。")
    if args.reference:
        from PIL import Image
        with Image.open(args.reference) as image:
            if image.format not in {"PNG", "WEBP", "JPEG"}:
                parser.error("请提供 PNG、JPG 或 WebP 人物参考图。")
            ext = image.format.lower()
            image.verify()
    index = DESIGN / "projects.json"
    registry = read(index) if index.exists() else {"projects": []}
    ensure_workspace()
    root = DESIGN / key

    def taken(rows):
        # An entry left by the interview (dnfmodel brief start) for this same ID is ours to fill in, not a clash.
        return any(key.casefold() in {i.casefold() for i in [p["id"], *p["designs"]]} for p in rows
                   if not (p.get("stage") == "interview" and p["id"] == key))

    leftovers = [p for p in (ROOT / "materials" / (key + "_source"), ROOT / "output" / (key + "_v01")) if p.exists()]
    mine = next((p for p in registry["projects"] if p["id"] == key), None)
    # Back at a snapshot from before `new` (the interview): patch.json is gone, but the registry entry is this project's own
    # and the original materials and drawn frames outside that snapshot are still there. Building the class project again
    # fills patch.json back in and keeps every drawn frame; anything else with this ID is a different project.
    reentry = (not (root / "patch.json").exists() and mine is not None and mine.get("designs", [key]) == [key]
               and (leftovers or mine.get("stage") == "interview"))
    if not reentry and ((root / "patch.json").exists() or leftovers or taken(registry["projects"])):
        raise SystemExit("这个项目 ID 已存在，未写入。继续原项目或使用不同的 ID。")
    if reentry and leftovers:
        print("接着用这个项目已有的原版资料和已画的帧，重新建立职业工程（不删除任何已画的帧）。")
    game = require_game()  # after the ID check: a clash is reported the same with or without a client
    role = resolve_character(args.role, game, args.weapon)
    preset = (read(KIT / "assets/fslayer_246.json") if role["id"] == "swordman_at" else
              read(KIT / "assets/character_motions.json").get(role["prefix"], {}))
    if preset.get("frames") != role["frames"]:
        print("与已核对的帧数不同，改用自动候选分段，需人工核对动作。")
        preset = {}
    for part in ("belt", "cap", "coat", "face", "hair", "neck", "pants", "shoes", "skin"):
        pack = game / f"sprite_character_{role['cls']}_{role['eq']}_avatar_{part}.NPK"
        if not pack.is_file():
            raise SystemExit(f"找到了游戏目录，缺少 {pack.name}。请检查客户端完整性。")
    preview = preview_for(role, preset, game)
    cmd = [sys.executable, str(KIT / "scripts/patch.py")]
    env = dict(os.environ, DNF_IMAGEPACKS2=str(game))
    env.pop("PATCH_ID", None)
    subprocess.run(cmd + ["init", key, role["cls"], role["eq"], role["prefix"]], cwd=ROOT, env=env, check=True)
    data = read(root / "patch.json")
    if data["frames"] != role["frames"] or data["body"] != role["body"]:
        raise SystemExit("当前角色资源与选用的骨架不一致，未继续合成。")
    if "preview" in preset and sorted(data["composite_order"]) != sorted(preset["composite_order"]):
        raise SystemExit("原版衣物图层与预设不同，请核对后再分段。")
    detect = "weapon_center" if role["cls"] == "fighter" else "visible_skin" if role["cls"] == "gunner" else "arm_end"
    data.update(title=f"{role['name']} · {name}", partial_review=True, pilot_policy="four", review_frames=preset.get("review_frames", {}),
                weapon={"kind":role["weapon"], "label":role["weapon_label"], "layers":role["weapon_layers"]},
                hand_detect=detect, grips_per_frame=2 if detect=="weapon_center" else 1,
                grip_fallback=detect=="arm_end", grip_gap=detect=="arm_end", graft_hands=False,
                license_note="参考来源及使用范围由本项目记录，分享前核实。")
    if preset.get("core"):
        data["standing_frames"] = preset["core"]["待机"]
    elif role["prefix"] in ("ft", "gg", "mg"):
        data["standing_frames"] = {"ft":[0,3],"gg":[14,17],"mg":[10,13]}[role["prefix"]]
    data["character"]["name"] = name
    if args.reference:
        target = root / ("front." + ext)
        shutil.copyfile(args.reference, target)
        data["character"]["reference_image"] = target.relative_to(ROOT).as_posix()
    write(root / "patch.json", data)
    write(root / "workbench/character_preview.json", preview)
    subprocess.run(cmd + [key, "composites"], cwd=ROOT, env=env, check=True)
    segments = read(root/"segments_auto.json")["clips"]
    core_notes = []
    if preset.get("core") and not preset.get("clips"):
        # No hand-written guide for this class: check the shipped common groups against the client before naming them.
        os.environ["PATCH_ID"] = key  # kit.config reads it once, on first import (reference_sheets below needs this project)
        sys.path.insert(0, str(KIT / "scripts"))
        from kit import class_survey
        skel = class_survey.skeleton(role, game)
        core, core_notes, _ = class_survey.refine_core(skel, class_survey.Layers(skel, game), preset["core"], segments)
        preset = dict(preset, core=core)
        if core.get("待机"):
            data["standing_frames"] = core["待机"]
    clips = plan_for(role, preset, segments)
    note = "结合原版动作总图核对各组，待辨认段只按画面连续性初分。"
    if preset.get("core") and not preset.get("clips"):
        mark_inferred(clips, preset["core"])
        note = ("这个职业没有手写指南：标了 inferred 的常用段（待机、走路、跑步、跳跃等）是工具按随工具发布的预设和画面测量推断的，"
                "没有逐帧核实；画小样前先看原版总图确认。" + note)
    write(root / "clips.json", {"clips": clips, "note": note, **({"core_notes": core_notes} if core_notes else {})})
    for line in core_notes:
        print("动作分段：" + line)
    reference_sheets(key, data, clips)
    write(root / "patch.json", data)
    if index.exists():
        registry = read(index)
    if taken(registry["projects"]) and not reentry:
        raise SystemExit("准备素材时该项目 ID 已登记，保留现有登记。")
    entry = {"id": key, "name": role["name"] + "改" + name, "character": name, "class": role["name"],
             "profession": role["id"], "designs": [key], "current": key, "npk": [data["npk_stem"]], "exact_stem": True}
    old = next((p for p in registry["projects"] if p["id"] == key), None)
    if old is not None:
        old.pop("stage", None)
        old.update(entry)
    else:
        registry["projects"].insert(0, entry)
    write(index, registry)
    print("原版已准备，尚未绘制。补全 patch.json 的角色特征、参考图与来源，再做小样。")
    print(f"改版透明帧写入 output/{data['out']}/native_frames/，按原始编号保存，如 0009.png。")
    print(f"首批动作完成后在启动器给出的网址打开 /review#p={key} 查看。")


def cli():
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"未完成建项。{error}") from error


if __name__ == "__main__":
    cli()

