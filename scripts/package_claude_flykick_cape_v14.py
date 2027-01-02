"""Build v14 from v13 with only user frame 104's accepted lifted logo-cape panel.

Preserves all other skin headers/streams and all non-skin payloads verbatim.
Writes only output/claude_gunner_v14; never renders or installs game files.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import sys

import package_claude_slide_v10 as archive
from dnf_resources import read_npk
from gunner_props_build import write_shared_npk

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "output/claude_gunner_v13/A_Claude_FGunner_v13.NPK"
BASE_SHA = "cc0526fe9a1fee533d095893de41a305ea4bcb9708cbab626f6b09976d8442bd"
OUT = ROOT / "output/claude_gunner_v14"
PACKAGE = OUT / "A_Claude_FGunner_v14.NPK"
REPAIR = ROOT / "output/validation/claude_flykick_cape_repair_2026-11-11"
SLOTS = {103}
SKIN = archive.SKIN
require, sha, read, save = archive.require, archive.sha, archive.read, archive.save


def accepted_input():
    """Bind production and staged inputs to the independent reviewer hashes."""
    stage = read(REPAIR / "stage_report.json")
    applied = read(REPAIR / "apply_validation.json")
    independent = read(REPAIR / "independent_validation.json")
    require(applied.get("passed") is True and independent.get("passed") is True
            and independent.get("published_matches_staged") is True,
            "Applied lifted-cape repair and independent verification must pass")
    artifacts = stage.get("artifacts")
    independent_hashes = independent.get("native_sha256")
    require(isinstance(artifacts, dict) and isinstance(independent_hashes, dict),
            "Stage artifacts and independent native SHA records are required")
    require(set(independent_hashes) == {str(slot) for slot in SLOTS},
            "Independent report must identify exactly slot 103")
    production = archive.NATIVE.parent.resolve()
    expected_artifacts = {
        str((production / "native_frames/0103.png").resolve()),
        str((production / "clips/clip_103_107/hd/0103.png").resolve()),
        str((production / "clips/clip_103_107/hdfit/0103.png").resolve()),
        str((production / "clips/clip_103_107/selection.json").resolve()),
    }
    artifact_hashes = {}
    for path, expected in artifacts.items():
        current = Path(path)
        current = (current if current.is_absolute() else ROOT / current).resolve()
        require(current.is_relative_to(production), "Stage artifact outside Claude character output")
        staged = REPAIR / "staged" / current.relative_to(production)
        require(current.is_file() and staged.is_file() and sha(current) == sha(staged) == expected,
                "Published/staged repair artifact differs: " + str(current))
        artifact_hashes[str(current)] = expected
    require(set(artifact_hashes) == expected_artifacts,
            "Cape repair must publish exactly native103, HD103, hdfit103 and this clip selection")
    accepted = {}
    for slot in sorted(SLOTS):
        current = (archive.NATIVE / f"{slot:04d}.png").resolve()
        expected = artifact_hashes.get(str(current))
        require(isinstance(expected, str) and independent_hashes[str(slot)] == expected,
                f"Independent native SHA does not match staged slot {slot}")
        accepted[str(slot)] = expected
    return accepted


def build():
    require(not PACKAGE.exists(), "Published v14 exists; do not overwrite it")
    temporary = PACKAGE.with_suffix(".NPK.building")
    require(not temporary.exists(), "An unfinished build exists; inspect it first")
    require(sha(BASE) == BASE_SHA, "Frozen v13 baseline changed")
    accepted = accepted_input()
    native_before = archive.native_hashes()
    archive.SLOTS = SLOTS
    raw = BASE.read_bytes()
    rows = read_npk(BASE)
    require(len(rows) == 7766 and len({r["path"] for r in rows}) == 7766, "Unexpected baseline paths")
    skins = [r for r in rows if r["path"].startswith(SKIN)]
    require(len(skins) == 37 and len({(r["offset"], r["length"]) for r in skins}) == 1,
            "Expected 37 skin paths sharing a payload")
    first = skins[0]
    old_skin = raw[first["offset"]:first["offset"] + first["length"]]
    new_skin = archive.edit_skin(old_skin)
    unchanged, targets = archive.verify_skin(old_skin, new_skin)
    entries = [(r["path"], new_skin if r["path"].startswith(SKIN)
                else raw[r["offset"]:r["offset"] + r["length"]]) for r in rows]
    OUT.mkdir(parents=True, exist_ok=True)
    temporary.write_bytes(write_shared_npk(entries))
    packed, written = temporary.read_bytes(), read_npk(temporary)
    require([r["path"] for r in written] == [r["path"] for r in rows], "Path order changed")
    preserved = 0
    for old, new in zip(rows, written, strict=True):
        payload = packed[new["offset"]:new["offset"] + new["length"]]
        if new["path"].startswith(SKIN):
            require(payload == new_skin, "A skin alias differs")
        else:
            require(payload == raw[old["offset"]:old["offset"] + old["length"]],
                    "Unrelated payload changed: " + old["path"])
            preserved += 1
    require(preserved == 7729 and len(unchanged) == 142, "Unexpected preservation scope")
    final_skins = [r for r in written if r["path"].startswith(SKIN)]
    require(len({(r["offset"], r["length"]) for r in final_skins}) == 1, "Skin sharing changed")
    first = final_skins[0]
    archive.verify_skin(old_skin, packed[first["offset"]:first["offset"] + first["length"]])
    require(archive.native_hashes() == native_before and sha(BASE) == BASE_SHA, "Build inputs changed")
    require(accepted_input() == accepted, "Approved frames changed while building")
    package_sha = sha(temporary)
    report = {
        "passed": True, "version": 14, "package": str(PACKAGE), "sha256": package_sha,
        "bytes": temporary.stat().st_size, "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "entries": len(written), "base_npk": str(BASE), "base_sha256": BASE_SHA,
        "all_paths_and_order_preserved": True, "changed_frames": sorted(SLOTS), "changed_user_frames": [slot + 1 for slot in sorted(SLOTS)],
        "repair_scope": "user frame 104 logo-cape panel lifts and folds with the raised arm",
        "cape_emblem_motion": "emblem rotates with the lifted fabric surface",
        "parent_release_version": 13, "preserved_flykick_user_frames": [105],
        "skin_paths_updated": 37, "shared_skin_payloads": 1,
        "unchanged_other_payloads": preserved, "unchanged_other_payloads_byte_identical": True,
        "unchanged_skin_frames": 142, "unchanged_frame_headers_byte_identical": True,
        "unchanged_frame_compressed_payloads_byte_identical": True,
        "unchanged_frame_geometry_and_rgba_identical": True,
        "non_target_frame_records": unchanged, "target_frames": targets,
        "decoded_frames_match_rendered_pngs": True, "alpha_and_visible_rgba_match": True,
        "native_files_unchanged": True, "native_sha256": native_before, "accepted_frame_sha256": accepted,
        "stage_report_sha256": sha(REPAIR / "stage_report.json"),
        "apply_report_sha256": sha(REPAIR / "apply_validation.json"),
        "repair_independent_report_sha256": sha(REPAIR / "independent_validation.json"),
        "builder_sha256": sha(__file__), "archive_helpers_sha256": sha(Path(archive.__file__)),
        "installed": False, "ingame_verified": False, "game_started_or_stopped": False,
        "video_directory_changed": False,
    }
    save(OUT / "validation.json", report)
    (OUT / (PACKAGE.name + ".sha256")).write_text(package_sha + "  " + PACKAGE.name + "\n", "ascii")
    (OUT / "安装说明.txt").write_text(
        "Claude 大小姐 v14 · 第104帧花徽披肩扬起修复\n\n"
        "以v13为底，仅替换工具103（用户第104帧）的花徽披肩局部修复成品。\n"
        "带Claude花徽的披肩布面随抬臂扬起和翻折，花徽随布面转动。\n"
        "v13第105帧飞踢原样保留；其余142帧原始索引头/压缩数据/坐标/RGBA保持。\n"
        "7729条非皮肤IMG payload逐字节保留；7766条路径和37个皮肤路径共享关系不变。\n"
        "第44帧、滑铲、机械技能、一觉、武器、切入图及其他原画均继承v13。\n"
        "本脚本只打包，不安装。安装前退出游戏，备份并移出旧人物包后放入v14，勿同时安装多个版本。\n"
        "回退：退出游戏，移出v14并恢复此前备份的人物包；勿同时放入两个版本。\n"
        "卸载：退出游戏后移出A_Claude_FGunner_v14.NPK。共享界面及buff独立保持。\n"
        "打包阶段没有生图或API调用；本脚本未启动游戏，尚未实机验证。\n"
        "Claude娘为民间二创，非Anthropic官方形象，作者及授权未核实，仅自用。\n\n"
        "SHA256：" + package_sha + "\n", "utf-8")
    preview = OUT / "preview"
    preview.mkdir(exist_ok=True)
    for name in ("cape_closeup.png", "raw_closeup.png"):
        source = REPAIR / name
        if source.is_file():
            shutil.copy2(source, preview / name)
    shutil.copy2(REPAIR / "comparison.png", preview / "comparison.png")
    temporary.replace(PACKAGE)
    require(sha(PACKAGE) == package_sha and archive.native_hashes() == native_before, "Publication differs")
    print(__import__("json").dumps({k: report[k] for k in ("passed", "version", "package", "sha256", "bytes",
        "entries", "changed_frames", "unchanged_skin_frames", "unchanged_other_payloads", "installed")},
        ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    build()
