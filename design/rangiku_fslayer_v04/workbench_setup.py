"""Reproduce the v04 review inputs. Only `register` publishes the checked project.

python -B design/rangiku_fslayer_v04/workbench_setup.py prepare
python -B design/rangiku_fslayer_v04/workbench_setup.py check
python -B design/rangiku_fslayer_v04/workbench_setup.py register
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from itertools import groupby

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = HERE.parent / "rangiku_fslayer_pilot_v03"
RIG = HERE.parent / "gpt_dragon_slayer_v03"
OUT = ROOT / "output" / HERE.name
ANI = ROOT / "output/ani_workbench_v01"
WB = HERE / "workbench"
LOCKED = list(range(151, 159))
PREVIOUS_HINTS = [*range(9, 13), *LOCKED]
SLOTS = range(246)

# Each span must occur in this order in an actual timeline. The review board
# can visit each slot only once, so it cannot reproduce a whole game state.
# Avoid long holds that are terminated by a gameplay event, e.g. jump / down.
SPANS = [
    (0, 8, "rest"), (9, 12, "stay"), (13, 22, "move"),
    (31, 35, "excalibur1"), (42, 47, "jumpattack"),
    (48, 52, "attack1"), (53, 57, "attack2"), (58, 63, "attack5"),
    (64, 72, "siryun"), (73, 77, "gorecross"), (78, 80, "liftslash"),
    (81, 83, "changeswordice"), (84, 87, "weaponcomboheavy2_body"),
    (88, 90, "excalibur3"), (91, 96, "blooddancefinish"),
    (97, 102, "pikesword"), (103, 108, "starfall"),
    (114, 117, "hiddenblade_attak2"), (118, 120, "guard"),
    (121, 124, "gigabladecast"), (125, 131, "scaffold"), (132, 138, "buff"),
    (146, 149, "wildflowerstart_body"), (151, 158, "dash"),
    (159, 162, "innerbladeattack1"), (165, 167, "chainslash02_body"),
    (168, 173, "gigabladeslash"), (174, 176, "flash2"), (177, 184, "groupdance"),
    (185, 187, "frenzy"), (189, 193, "nearblowpierce"),
    (196, 199, "nearblowpiercebackslash"), (200, 204, "gorecross"),
    (205, 209, "dualweapon_blunt02_body"), (210, 215, "dualweapon_blunt03_body"),
    (217, 221, "cometblade02atka_body"), (222, 224, "wildflowerend_body"),
    (227, 231, "bladeattack03_body"), (232, 235, "blade2ndeffect_body"),
    (237, 240, "lastordercast_body"), (241, 244, "lastorderattack_body"),
]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    if not path.exists() or path.read_bytes() != raw:
        path.write_bytes(raw)


def timing():
    catalog = read(ANI / "catalog.json")
    entries = [e for e in catalog["entries"]
               if e["role"] == "swordman_at" and e["category"] == "character"]
    delays, spans = {}, []
    for first, last, name in SPANS:
        path = "character/swordman/atanimation/" + name + ".ani"
        options = sorted((e for e in entries if e["name"] == name),
                         key=lambda e: (e["path"] != path, e["path"]))
        wanted = list(range(first, last + 1))
        for e in options:
            data = read(ANI / "animations" / (e["id"] + ".json"))
            fs = data["frames"]
            if not all((f.get("imagePath") or "").lower().endswith("/sg_body%04d.img") for f in fs):
                continue
            groups = [(i, list(g)) for i, g in groupby(fs, key=lambda f: f["imageIndex"])]
            sequence = [i for i, _ in groups]
            start = next((j for j in range(len(groups)) if sequence[j:j + len(wanted)] == wanted), None)
            if start is None:
                continue
            window = groups[start:start + len(wanted)]
            for i, group in window:
                delay = sum(f["delayMs"] for f in group)
                if not 0 < delay <= 1500 or i in delays:
                    raise ValueError(f"Unusable or ambiguous delay for {i}")
                delays[i] = delay
            spans.append(dict(slots=[first, last], id=e["id"], path=e["path"],
                              steps=[window[0][1][0]["index"], window[-1][1][-1]["index"]],
                              total_steps=len(fs), delay_ms=[delays[i] for i in wanted]))
            break
        else:
            raise ValueError(f"Missing sg_body timeline {name} {first}-{last}")
    return delays, dict(source=catalog["sources"][0]["id"],
                        local_directory="output/ani_workbench_v01/animations",
                        note="历史社区 ANI 的局部参考。slots 与 steps 均从 0 起算，区间含首尾。相邻重复槽合并时长。工作台逐槽复核，省略回环、事件与位置变化。未匹配的帧用工作台默认速度。",
                        default_speed_slots=sorted(set(SLOTS) - set(delays)), spans=spans)


def prepare():
    os.environ["PATCH_ID"] = BASE.name
    sys.path.insert(0, str(ROOT / ".claude/skills/dnf-character-patch/scripts"))
    from kit.config import P
    from kit.hands import sprite_hands
    from kit.source import archive, native_world, weapon_archive

    if archive(P.body).count != len(SLOTS):
        raise ValueError("The local baseline changed. Check frame indices before regenerating.")
    patch = read(BASE / "patch.json")
    patch.update(title="女鬼剑 · 松本乱菊 v04", version=4, out=HERE.name,
                 license_note="用户提供松本乱菊正面图，授权范围未核实，仅供本地动作试作。",
                 keep_frames={"from": "output/rangiku_approved/run_v02", "frames": LOCKED})
    preview = read(BASE / "workbench/character_preview.json")
    preview.update(native_weapon_x_after_layer="shoes/sg_shoes0000b", keep_thin_weapon_layers=True,
                   note="仅对叉腰待机 9–12 启用宽袴遮挡预览。握点依原版太刀估算。时长来自历史 ANI 的局部片段，未匹配时按工作台默认速度逐槽显示。")
    for w in preview["weapons"]:
        w["middle_layer"] = w["layers"][0][:-1] + "x"
        for layer in [*w["layers"], w["middle_layer"]]:
            if weapon_archive(w["kind"], layer).count != len(SLOTS):
                raise ValueError(f"Unexpected frame count in {layer}")
    clips = read(RIG / "clips.json")
    clips["note"] = "按女鬼剑主骨架从 0 起算，每个槽位只展示一次。动作名用于看图定位。可对应的历史 ANI 时长及出处见 workbench/ani_reference.json。"
    previous = {c["start"]: c for c in read(BASE / "clips.json")["clips"]}
    clips["clips"] = [previous.get(c["start"], c) for c in clips["clips"]]
    slots = [i for c in clips["clips"] for i in range(c["start"], c["end"] + 1)]
    if slots != list(SLOTS):
        raise ValueError("Missing, repeated or unordered frame slots")
    delays, refs = timing()
    corrections = read(RIG / "hand_overrides.json")
    # 69 touches only the tip of the raised fist. In 82/83 the automatic
    # centroid lands between two hands. In 86 it includes the crossing leg.
    fixed = {int(i): p for i, p in corrections["grip"].items()}
    fixed.update({69: [299, 316], 82: [218, 297], 83: [217, 293], 86: [290, 368]})
    # The automatic contact at slot 128 fell on the thigh. Use the visible glove.
    fixed.update({65: [225, 349], 101: [373, 298], 128: [223, 327],
                  139: [215, 317], 181: [225, 343]})
    ignore = {int(i) for i, indices in corrections["ignore"].items() if 0 in indices}
    refs.update(grip_note="500 × 500 原版坐标。候选由默认太刀与人物图层相交估算，按同骨架旧工程排除背刀非持握等误点，保留已校对的待机和跑步。",
                preserved_hints=PREVIOUS_HINTS, adjusted=fixed, ignored=sorted(ignore))
    hints = patch["review_frames"]
    for i in SLOTS:
        frame = native_world(i)
        if frame.size != (500, 500) or not frame.getbbox():
            raise ValueError(f"Empty reference frame {i}")
        if i in PREVIOUS_HINTS:
            if hints[str(i)]["delay_ms"] != delays[i]:
                raise ValueError(f"Previously checked delay changed for frame {i}")
            continue
        hint = {}
        if i in delays:
            hint["delay_ms"] = delays[i]
        if i in fixed:
            hint["grip"] = fixed[i]
        elif i not in ignore:
            points = sprite_hands(i)
            if len(points) == 1:
                hint["grip"] = [round(k) for k in points[0][:2]]
        hints[str(i)] = hint
    # The broad native glove and a bare fist have different silhouettes.
    # Keep the original points separately, then center the cel in each opening.
    write(OUT / "guide-patch.json", patch)
    offsets = read(HERE / "contact_shift.json")
    refs["contact_adjustment"] = offsets
    for slot, delta in offsets.items():
        hints[slot]["grip"] = [a+b for a,b in zip(hints[slot]["grip"], delta)]
    patch["review_frames"] = {str(i): hints[str(i)] for i in SLOTS}
    write(HERE / "patch.json", patch)
    write(HERE / "clips.json", clips)
    write(WB / "character_preview.json", preview)
    write(WB / "ani_reference.json", refs)
    print(f"{len(slots)} slots, {len(delays)} matched delays, {sum('grip' in h for h in hints.values())} grip hints")


def check():
    from PIL import Image
    patch = read(HERE / "patch.json")
    clips = read(HERE / "clips.json")["clips"]
    if [i for c in clips for i in range(c["start"], c["end"] + 1)] != list(SLOTS):
        raise ValueError("Check the clip partition")
    for i in SLOTS:
        name = f"{i:04d}.png"
        with Image.open(OUT / "native_frames" / name) as image:
            if image.size != (500, 500) or image.mode != "RGBA" or not image.getbbox():
                raise ValueError(f"Unusable sprite: {name}")
            if i in LOCKED:
                with Image.open(ROOT / patch["keep_frames"]["from"] / name) as old:
                    if image.tobytes() != old.convert("RGBA").tobytes():
                        raise ValueError(f"Unexpected change to preserved frame {name}")
    print(f"Checked {len(SLOTS)} sprites in {len(set(c['action'] for c in clips))} review groups.")


def register():
    path = HERE.parent / "projects.json"
    original = path.read_bytes()
    text = original.decode("utf-8")
    data = json.loads(text)
    project, = [p for p in data["projects"] if p["id"] == "rangiku"]
    if project["current"] not in (BASE.name, HERE.name):
        raise ValueError("A different version is now current. Check before replacing it.")
    # Keep the formatting and contents of unrelated projects unchanged.
    start = text.index("{", text.index('"projects"'))
    decoder = json.JSONDecoder()
    while True:
        obj, end = decoder.raw_decode(text, start)
        if obj == project:
            break
        start = text.index("{", end)
    if HERE.name not in project["designs"]:
        project["designs"].append(HERE.name)
    project.update(current=HERE.name,
                   summary="v04 收录女鬼剑 246 个主骨架帧槽，使用 v02 站姿重做待机微动，保留 v02 跑步。支持默认装对照、四种武器及叉腰待机宽袴分层预览。")
    new = text[:start] + json.dumps(project, ensure_ascii=False, indent=2).replace("\n", "\n    ") + text[end:]
    if json.loads(new) != data or path.read_bytes() != original:
        raise ValueError("Registry changed during setup")
    if new != text:
        tmp = path.with_suffix(".rangiku-v04.tmp")
        with tmp.open("xb") as f:
            f.write(new.encode("utf-8"))
        os.replace(tmp, path)
    print(f"Current project: {HERE.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "check", "register"))
    args = parser.parse_args()
    if args.command == "prepare":
        prepare()
    else:
        check()
        if args.command == "register":
            register()
