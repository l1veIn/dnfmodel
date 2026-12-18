"""DNF whole-figure character patch tool. Use the Python printed by the workbench launcher.

  patch.py survey <class> <equipment>                 what the game has for this class
  patch.py init <id> <class> <equipment> <prefix> [--weapon=kind] [--stem=NPK_STEM]
  patch.py <id> composites                            source frames and contact sheet, then write clips.json
  patch.py <id> review-plan [--json]                  review priorities from clips.json, without rendering
  patch.py <id> grip-check [--weapon=all|kind] [--frames=19,20|all]  compare completed frames with the workbench overlay;
                                                      --frames also draws those player frames for every equipment (look/)
  patch.py <id> measure | master-refs | master-draw <name> | master-edit <name> <from> | small <names...> | proportion <master>
  patch.py <id> sheet-refs <sheet> | sheet-draw <sheet> [--version=N] | sheet-cut <sheet> [--version=N]
  patch.py <id> sheets-draw [--budget=dollars] | sheets-cut | resize | cost
  patch.py <id> restyle-refs <sheet> | restyle-draw <sheet> [--version=N]   an old approved drawing in the current outfit (then sheet-cut)
  patch.py <id> rig-refs <name> | rig-draw <name> [--version=N] | rig-parts <name> [--version=N] | rig-vary <name> | rig-vary-cut <name> | rig-apply <name>   cutout arms bent onto the grips
  patch.py <id> handfix-refs <name> | handfix-draw <name> [--version=N] | handfix-apply <name> [--version=N]   move fists onto grips (after sheets-cut)
  patch.py <id> video-gen [clip ids] [--attempt=N] | video-pick <clip ids> [--attempt=N]
  patch.py <id> split <clip id> <ranges...> | unfreeze | match-sizes
  patch.py <id> check | final [clip ids] | fit-scales   fit-scales: per-sheet size from how far fists fall short of the grips
  patch.py <id> board <file.png> <frames> [cols] | hands <file.png> [frames] | grips <file.png> <frames> | anim <file.gif> <frames> | stats | sizes | repeats | moving <frames> | colors
  patch.py <id> issues [--all] | issue-fix <n> "what was done" | issue-note <n> "comment"   the workbench's issue log
  patch.py <id> review-page [--port=8798]             old single-patch page (review.json); use the workbench instead
  patch.py <id> build | build-over <last full NPK> | install   build-over keeps cut-ins and effects, swaps only the figure
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kit import _scripts  # noqa: E402  puts the shared scripts folder on sys.path
import dnfmodel_env  # noqa: E402
ROOT_DIR = dnfmodel_env.WORK
from dnf_paths import GAME as CLIENT_DIR, GamePathError, require_game  # noqa: E402


def survey(cls, equipment):
    from kit.config import PARTS
    from dnf_resources import read_npk

    GAME = require_game()
    pack = f"sprite_character_{cls}_{equipment}"
    skin = read_npk(GAME / f"{pack}_avatar_skin.NPK")
    counts = Counter(r["frame_count"] for r in skin)
    print("skin", len(skin), "rigs by frame count", dict(counts), "main rig", counts.most_common(1)[0][0], skin[0]["path"])
    for part in PARTS:
        rows = read_npk(GAME / f"{pack}_avatar_{part}.NPK")
        base = [r["path"].rsplit("/", 1)[1][:-4] for r in rows if re.search(r"0000[a-z]\d?\.img$", r["path"])]
        print(f"{part:<6} {len(rows):>5} {dict(Counter(r['frame_count'] for r in rows))} base layers {base[:9]}")
    for path in sorted(GAME.glob(f"{pack}_weapon_*.NPK")):
        rows = read_npk(path)
        print("weapon", path.name.split("weapon_")[1][:-4], len(rows), [r["path"].rsplit("/", 1)[1][:-4] for r in rows[:4]])
    print("growtype", [p.name.replace(pack + "_", "")[:-4] for p in sorted(GAME.glob(f"{pack}_growtype*.NPK"))])


def fslayer_preset():
    path = dnfmodel_env.KIT / "assets/fslayer_246.json"
    return json.loads(path.read_text("utf-8"))


def real_order(cls, equipment, layers):
    """Back-to-front order of the base layers from the resource library (kb/kb.sqlite, see kb/README.md), which has the game's z per layer.
    The contact-sheet guess put the female slayer's white tights (pants d, z 1150) under her skin. Returns the guess unchanged when a layer has no z."""
    import sqlite3
    from kit.config import ROOT

    db_path = ROOT / "kb/kb.sqlite"
    if (cls, equipment) == ("swordman", "atequipment"):
        order = fslayer_preset()["composite_order"]
        if sorted(order) == sorted(layers):
            layers = order
    if not db_path.exists():
        print("没有图层库：图层前后顺序用内置预设或估算，做小样时对照原版总图看一眼遮挡即可（动作分组另见 clips.json，不用自己切）。")
        return layers
    db = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    tables = {row[0] for row in db.execute("select name from sqlite_master where type='table'")}
    if not {"profession", "avatar_layer"}.issubset(tables):
        db.close()
        print("尚未导入图层数据，请核对原版动作总图。")
        return layers
    row = db.execute("select name from profession where cls=? and eq=?", (cls, equipment)).fetchone()
    if not row:
        db.close()
        print(f"no community layer data for {cls}/{equipment}: composite_order is a guess, check it on the contact sheet")
        return layers
    z = {}
    for layer in layers:
        part, name = layer.split("/")
        if part == "skin":
            z[layer] = 0
            continue
        letter = name[-1]
        try:  # Avatar Studio's catalog has the exact depth of this very IMG when it was imported (scripts/avatar_data.py)
            exact = db.execute("select z from as_layer where path=? group by z order by count(*) desc limit 1",
                               (f"sprite/character/{cls}/{equipment}/avatar/{layer}.img",)).fetchone()
        except sqlite3.OperationalError:
            exact = None
        if exact:
            z[layer] = exact[0]
            continue
        hit = db.execute("select z from avatar_layer where profession=? and part=? and code=0 and layer=?", (row[0], part, letter)).fetchone() \
            or db.execute("select z from avatar_layer where profession=? and part=? and layer=? group by z order by count(*) desc", (row[0], part, letter)).fetchone()
        if hit:
            z[layer] = hit[0]
    db.close()
    missing = [layer for layer in layers if layer not in z]
    if missing:
        print("no z for", missing, ": composite_order is a guess, check it on the contact sheet")
        return layers
    ordered = sorted(layers, key=lambda layer: z[layer])
    print("composite_order from kb (z):", ", ".join(f"{layer} {z[layer]}" for layer in ordered))
    return ordered


def init(ident, cls, equipment, prefix, weapon=None, stem=None):
    """A first patch.json from the class's base layers. Check the contact sheet: layer order is a guess until then."""
    from kit.config import ROOT
    from dnf_resources import read_npk

    if not re.fullmatch(r"[A-Za-z0-9_-]+", ident):
        raise SystemExit("项目 ID 请使用英文字母、数字、下划线或短横线。")
    GAME = require_game()
    pack = f"sprite_character_{cls}_{equipment}"
    frames = Counter(r["frame_count"] for r in read_npk(GAME / f"{pack}_avatar_skin.NPK")).most_common(1)[0][0]
    layers = {}
    for part in ("hair", "coat", "pants", "shoes", "face", "cap"):
        rows = read_npk(GAME / f"{pack}_avatar_{part}.NPK")
        layers[part] = [r["path"].rsplit("/", 1)[1][:-4] for r in rows
                        if (r.get("frame_count") or 0) >= frames and
                        re.fullmatch(rf"{prefix}_{part}0000[a-z]\.img", r["path"].rsplit("/", 1)[1])]
        if prefix == "gg" and part == "face" and not layers[part]:
            layers[part] = ["gg_face10000b" for row in rows if row["path"].endswith("/gg_face10000b.img")
                            and (row.get("frame_count") or 0) >= frames]
    body = f"skin/{prefix}_body0000"

    def named(part, *letters):
        return [f"{part}/{n}" for n in layers[part] if n[-1] in letters]

    # No cap: a class's base cap can be anything (the female slayer's is a pumpkin head), and it would hide the head in every reference.
    order = ([body] + named("face", "b") + named("hair", "d") + named("coat", "d") + named("hair", "b")
             + named("coat", "b") + named("pants", "d") + named("shoes", "b") + named("pants", "b")
             + named("shoes", "a") + named("pants", "a") + named("coat", "a") + named("face", "c")
             + named("hair", "a") + named("coat", "c"))
    if prefix == "gg":
        order += named("cap", "c")
    order = real_order(cls, equipment, order)
    data = {
        "title": "TODO 职业 · 角色", "version": 1, "class": cls, "equipment": equipment, "frames": frames,
        "materials": f"{ident}_source", "out": f"{ident}_v01", "master": "master_a_0.png", "npk_stem": stem or f"A_{ident}",
        "body": body, "composite_order": order, "figure_layers": [body] + named("pants", "a", "b") + named("shoes", "a", "b") + named("coat", "a", "b", "c"),
        "cover_layers": named("coat", "a", "b", "c", "d") + named("pants", "a") + named("hair", "a"),
        "standing_frames": [0, 3], "height_ratio": 0.98, "graft_hands": True,
        "character": {"name": "TODO", "reference_image": "TODO path", "identity": "TODO one paragraph: hair, face, costume, colors. Used in every sheet and video prompt.",
                      "hands_rule": "Her hands are empty: no weapon of any kind."},
        "license_note": "TODO 形象来源和授权情况",
    }
    preset = fslayer_preset() if (cls, equipment, prefix, frames) == ("swordman", "atequipment", "sg", 246) else None
    if preset and sorted(order) == sorted(preset["composite_order"]):
        data.update(standing_frames=preset["standing_frames"], cover_layers=preset["cover_layers"])
    if weapon:
        rows = read_npk(GAME / f"{pack}_weapon_{weapon}.NPK")
        # Some layers are older and shorter than the body rig (the mage's rod a and b have 155 frames against 174), and would run out of frames.
        rows = [r for r in rows if r["frame_count"] >= frames] or rows
        names = [r["path"].rsplit("/", 1)[1][:-4] for r in rows]
        base = sorted({re.sub(r"[a-z]\d?$", "", n) for n in names})[0]
        # An "x" layer holds swing effects, not the weapon.
        data["weapon"] = {"kind": weapon, "label": weapon, "layers": [n for n in names if re.sub(r"[a-z]\d?$", "", n) == base and n[-1] != "x"]}
        if preset and weapon == "katana" and set(preset["weapon"]["layers"]) <= set(names):
            data["weapon"] = preset["weapon"]
        data["hand_detect"] = "visible_skin" if weapon in ("rev", "auto", "hcan") else "arm_end"
        if data["hand_detect"] == "arm_end":
            # Long weapons usually mean gloves: the skin shows no hand, and the sprite's hand pixels would paint someone else's color on her.
            data.update(grip_fallback=True, grip_gap=True, graft_hands=False)
    folder = ROOT / "design" / ident
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "patch.json"
    if target.exists():
        raise SystemExit(f"{target} exists; edit it instead")
    target.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    print(target)


def main():
    argv = sys.argv[1:]
    if not argv:
        raise SystemExit(__doc__)
    flags = {a[2:].split("=")[0]: a.split("=", 1)[1] if "=" in a else True for a in argv if a.startswith("--")}
    args = [a for a in argv if not a.startswith("--")]
    if not args or flags.get("help") or (len(args) < 2 and args[0] not in ("survey", "init")):
        raise SystemExit(__doc__)  # `patch.py --help` or `dnfmodel patch <id>` without a command: usage, not an IndexError
    if args[0] == "survey":
        return survey(args[1], args[2])
    if args[0] == "init":
        return init(*args[1:5], weapon=flags.get("weapon"), stem=flags.get("stem"))
    os.environ["PATCH_ID"] = args[0]
    action, rest = args[1], args[2:]
    if action == "grip-check":
        from kit.config import P
        from kit.grip_check import run
        return run(P, flags.get("weapon"), flags.get("frames"))
    if action == "review-plan":
        from kit.config import P
        from kit.motion import print_plan
        return print_plan(P, as_json=bool(flags.get("json")))
    version, attempt = int(flags.get("version", 1)), int(flags.get("attempt", 1))
    if action in ("composites", "measure"):
        from kit import source
        if action == "measure":
            return source.measure()
        source.export_composites()
        return source.draft_segments()
    if action in ("master-refs", "master-draw", "master-edit", "small", "sheet-refs", "sheet-draw", "sheet-cut", "sheets-draw", "sheets-cut", "resize", "cost"):
        from kit import sheets
        if action == "sheets-draw":
            return sheets.draw_all(float(flags["budget"]) if "budget" in flags else None)
        if action in ("sheets-cut", "resize", "cost"):
            return {"sheets-cut": sheets.cut_all, "resize": sheets.resize, "cost": sheets.cost}[action]()
        return {"master-refs": lambda: sheets.master_refs(), "master-draw": lambda: sheets.master_draw(rest[0]), "master-edit": lambda: sheets.master_edit(rest[0], rest[1]), "small": lambda: sheets.small(rest),
                "sheet-refs": lambda: sheets.refs(rest[0]), "sheet-draw": lambda: sheets.draw(rest[0], version), "sheet-cut": lambda: sheets.cut(rest[0], version)}[action]()
    if action in ("restyle-refs", "restyle-draw"):
        # An approved earlier drawing redrawn in the current outfit, cut as a repair sheet (pose_sheets.json "seed").
        from kit import sheets
        return {"restyle-refs": lambda: sheets.restyle_refs(rest[0]), "restyle-draw": lambda: sheets.restyle_draw(rest[0], version)}[action]()
    if action in ("rig-vary", "rig-vary-cut"):
        from kit import rig
        return {"rig-vary": lambda: rig.vary_draw(rest[0], version), "rig-vary-cut": lambda: rig.vary_cut(rest[0], version)}[action]()
    if action in ("rig-refs", "rig-draw", "rig-parts", "rig-apply"):
        # Cutout arms: one body, arms bent by IK onto the grips (kit/rig.py, design/<id>/rigs.json).
        from kit import rig
        return {"rig-refs": lambda: rig.refs(rest[0]), "rig-draw": lambda: rig.draw(rest[0], version),
                "rig-parts": lambda: rig.parts(rest[0], version), "rig-apply": lambda: rig.apply(rest[0])}[action]()
    if action in ("handfix-refs", "handfix-draw", "handfix-apply"):
        # Fists moved onto the grips on her own finished drawings (kit/handfix.py, design/<id>/hand_fixes.json).
        from kit import handfix
        return {"handfix-refs": lambda: handfix.refs(rest[0]), "handfix-draw": lambda: handfix.draw(rest[0], version),
                "handfix-apply": lambda: handfix.apply(rest[0], version)}[action]()
    if action == "video-gen":
        from kit import video
        return video.generate(rest, attempt)
    if action in ("video-pick", "split", "unfreeze", "match-sizes", "final", "fit-scales"):
        from kit import process
        if action == "fit-scales":
            return process.fit_scales()
        if action == "video-pick":
            for name in rest:
                process.process_clip(name, attempt)
            return None
        return {"split": lambda: process.split(rest[0], *rest[1:]), "unfreeze": process.unfreeze, "match-sizes": process.match_sizes, "final": lambda: process.final(rest)}[action]()
    if action in ("board", "hands", "grips", "anim", "stats", "sizes", "repeats", "moving", "check", "colors", "proportion"):
        from kit import review
        if action == "proportion":
            return review.proportion(rest[0])
        if action == "sizes":
            return review.sizes()
        if action == "repeats":
            return review.repeats()
        if action == "moving":
            return review.moving(rest[0])
        if action == "grips":
            return review.grips(rest[0], rest[1])
        if action == "anim":
            return review.anim(rest[0], rest[1])
        if action == "colors":
            return review.colors()
        if action == "board":
            return review.board(rest[0], rest[1], int(rest[2]) if len(rest) > 2 else 8)
        if action == "hands":
            return review.hands_board(rest[0], rest[1] if len(rest) > 1 else None)
        return review.stats() if action == "stats" else review.check()
    if action in ("issues", "issue-fix", "issue-note"):
        # The workbench's issue log (design/<id>/workbench/issues.jsonl); the page is scripts/workbench/server.py.
        sys.path.insert(0, str(dnfmodel_env.HERE / "workbench"))
        import issues
        if action == "issues":
            return issues.cmd_list(args[0], "all" in flags)
        if action == "issue-fix":
            return issues.cmd_fixed(args[0], int(rest[0]), rest[1])
        return issues.cmd_note(args[0], int(rest[0]), rest[1])
    if action == "review-page":
        from kit import review_page
        return review_page.serve(int(flags.get("port", 8798)))
    if action in ("build", "build-over", "install"):
        from kit import release
        if action == "install":
            return release.install()
        if action == "build-over":
            release.build_over(rest[0])
            release.preview()
            return release.release()
        release.build()
        release.preview()
        return release.release()
    raise SystemExit(__doc__)


if __name__ == "__main__":
    try:
        main()
    except GamePathError as exc:
        print(exc)
        raise SystemExit(2)
    except (FileNotFoundError, PermissionError) as exc:
        path = Path(exc.filename) if exc.filename else None
        if not path or path.parent != CLIENT_DIR or not path.match("sprite_*.NPK"):
            raise
        print(f"已找到 ImagePacks2，但无法读取 {path.name}。请先核对职业和装备参数，再检查客户端是否下载完整及文件读取权限。")
        raise SystemExit(2)
