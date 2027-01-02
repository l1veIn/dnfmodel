"""Merge only the accepted user frame 44 into the installed v10 baseline.

Preserves all other skin headers/streams and all non-skin payloads verbatim.
Writes only output/claude_gunner_v11; never renders or installs game files.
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
BASE = ROOT / "output/claude_gunner_v10/A_Claude_FGunner_v10.NPK"
BASE_SHA = "6301df336a8e6fc61fec3deb20184dc331f567016caa5789700677338c68da1e"
OUT = ROOT / "output/claude_gunner_v11"
PACKAGE = OUT / "A_Claude_FGunner_v11.NPK"
REPAIR = ROOT / "output/validation/claude_frame44_repair_2026-11-11"
ACCEPTED_SHA = "36a679e1aa5ce4c185a3a90a21fe504b5c472e1ff8508d178a4d6786aa853dbd"
SLOTS = {43}
SKIN = archive.SKIN
require, sha, read, save = archive.require, archive.sha, archive.read, archive.save


def accepted_input():
    stage = read(REPAIR / "stage_report.json")
    applied = read(REPAIR / "apply_validation.json")
    independent = read(REPAIR / "independent_validation.json")
    current = archive.NATIVE / "0043.png"
    require(stage["slot"] == 43 and stage["user_frame"] == 44, "Unexpected repair slot")
    require(applied.get("passed") and independent.get("passed") and independent.get("published_matches_staged"),
            "Approved repair application/independent verification is missing")
    expected = stage["artifacts"][str(current.resolve())]
    require(expected == ACCEPTED_SHA == sha(current) == sha(REPAIR / "staged/native_frames/0043.png"),
            "User-approved frame 44 changed")
    return {"43": expected}


def build():
    require(not PACKAGE.exists(), "Published v11 exists; do not overwrite it")
    temporary = PACKAGE.with_suffix(".NPK.building")
    require(not temporary.exists(), "An unfinished build exists; inspect it first")
    require(sha(BASE) == BASE_SHA, "Installed v10 baseline changed")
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
    require(accepted_input() == accepted, "Approved frame changed while building")
    package_sha = sha(temporary)
    report = {
        "passed": True, "version": 11, "package": str(PACKAGE), "sha256": package_sha,
        "bytes": temporary.stat().st_size, "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "entries": len(written), "base_npk": str(BASE), "base_sha256": BASE_SHA,
        "all_paths_and_order_preserved": True, "changed_frames": [43], "changed_user_frames": [44],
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
        "Claude 大小姐 v11 · 第44帧重画\n\n"
        "以已安装v10为底，仅替换工具43（用户第44帧）。保持第43帧的上身角度、头高与低位手势。\n"
        "其余142帧原始索引头/压缩数据/坐标/RGBA、7729条非皮肤IMG payload逐字节保留。\n"
        "37个皮肤路径共用更新的身体；滑铲、机械技能、一觉、武器、切入图均继承v10。\n"
        "安装前退出游戏。专用安装器先备份v10，再替换为v11；勿与旧人物包同时安装。\n"
        "回退：退出游戏，使用本次install_backup会话的恢复到v10.cmd。\n"
        "卸载：退出游戏后移出A_Claude_FGunner_v11.NPK。共享界面及buff独立保持。\n"
        "本次仅打包既有已通过原画，没有新增生图/API调用费用。未启动游戏，尚未实机验证。\n"
        "Claude娘为民间二创，非Anthropic官方形象，作者及授权未核实，仅自用。\n\n"
        "SHA256：" + package_sha + "\n", "utf-8")
    preview = OUT / "preview"
    preview.mkdir(exist_ok=True)
    shutil.copy2(REPAIR / "frames43_44_45.gif", preview / "frames43_44_45.gif")
    shutil.copy2(REPAIR / "comparison.png", preview / "comparison.png")
    temporary.replace(PACKAGE)
    require(sha(PACKAGE) == package_sha and archive.native_hashes() == native_before, "Publication differs")
    print(__import__("json").dumps({k: report[k] for k in ("passed", "version", "package", "sha256", "bytes",
        "entries", "changed_frames", "unchanged_skin_frames", "unchanged_other_payloads", "installed")},
        ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    build()
