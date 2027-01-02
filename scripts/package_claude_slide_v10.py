"""Package the accepted slide over v09 without re-encoding any other frame.

Only writes output/claude_gunner_v10. The 141 other skin frame headers and
compressed streams, and all 7,729 non-skin IMG payloads, remain byte-identical.
No final render, image generation, installation, or game process mutation.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys
import zlib

import numpy as np
from PIL import Image

from dnf_resources import ImgArchive, read_npk
from gunner_props_build import write_shared_npk

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "output/claude_gunner_v09/A_Claude_FGunner_v09.NPK"
BASE_SHA = "52eac85c41442d47fd1dffbd241dab6ab0fb12953f8a5e942e15e598c15b5b4f"
OUT = ROOT / "output/claude_gunner_v10"
PACKAGE = OUT / "A_Claude_FGunner_v10.NPK"
NATIVE = ROOT / "output/Claude_Gunner_v02/native_frames"
REPAIR = ROOT / "output/validation/claude_slide_repair_2026-11-10"
SKIN = "sprite/character/gunner/atequipment/avatar/skin/"
SLOTS = {82, 83}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(Path(path).read_text("utf-8"))


def save(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")


def native_hashes():
    files = sorted(NATIVE.glob("*.png"))
    require({p.name for p in files} == {f"{i:04d}.png" for i in range(143)}, "Expected exactly 143 native PNGs")
    return {p.name: sha(p) for p in files}


def geometry(frame):
    return {key: value for key, value in frame.items() if key not in {"data_offset", "data_length"}}


def frame_header(data, index):
    # Frozen v09 has exactly 143 real V2 frames: every index record is 36 bytes.
    return data[32 + index * 36:32 + (index + 1) * 36]


def frame_bytes(img, index):
    frame = img.frames[index]
    return img.data[frame["data_offset"]:frame["data_offset"] + frame["data_length"]]


def signed_inputs():
    stage, applied = read(REPAIR / "stage_report.json"), read(REPAIR / "apply_report.json")
    require(applied.get("passed") and applied.get("applied") and set(applied["slots"]) == SLOTS,
            "Slide must have a successful applied repair report")
    require(applied.get("fixed_body_changed_pixels") == 0 and applied.get("protected_changed_pixels") == 0,
            "Applied slide body/protection checks failed")
    checks = {}
    for slot in sorted(SLOTS):
        current = NATIVE / f"{slot:04d}.png"
        approved = REPAIR / f"staged/native_frames/{slot:04d}.png"
        expected = stage["artifacts"][str(current.resolve())]
        require(sha(current) == sha(approved) == expected, f"Approved native frame {slot} changed")
        checks[str(slot)] = expected
    return checks


def edit_skin(data):
    original = ImgArchive(data)
    require(original.version == 2 and original.count == 143 and original.index_length == 143 * 36,
            "Unexpected frozen v09 skin format")
    require(all("link" not in frame for frame in original.frames), "Unexpected alias: review all link consumers first")
    require(original.consumed == len(data), "Unexpected trailing skin payload")
    headers, streams = [], []
    for index, frame in enumerate(original.frames):
        if index not in SLOTS:
            headers.append(frame_header(data, index))
            streams.append(frame_bytes(original, index))
            continue
        with Image.open(NATIVE / f"{index:04d}.png") as source:
            world = source.convert("RGBA")
        require(world.size == (500, 500), "Slide native canvas must remain 500x500")
        box = world.getchannel("A").getbbox()
        require(box is not None, "Slide native cannot be empty")
        image = world.crop(box)
        stream = zlib.compress(image.tobytes("raw", "BGRA"))
        headers.append(struct.pack("<9i", 16, 6, image.width, image.height, len(stream), box[0], box[1], 500, 500))
        streams.append(stream)
    result = data[:32] + b"".join(headers) + b"".join(streams)
    return result


def verify_skin(old_data, new_data):
    old, new = ImgArchive(old_data), ImgArchive(new_data)
    require(new.version == old.version == 2 and new.count == old.count == 143,
            "Skin count/version changed")
    require(new.index_length == old.index_length and new.consumed == len(new_data), "Invalid skin frame index/payload")
    unchanged, targets = [], []
    for index in range(143):
        if index not in SLOTS:
            require(frame_header(old_data, index) == frame_header(new_data, index), f"Non-target frame {index} header changed")
            require(frame_bytes(old, index) == frame_bytes(new, index), f"Non-target frame {index} compressed stream changed")
            require(geometry(old.frames[index]) == geometry(new.frames[index]), f"Non-target frame {index} geometry changed")
            require(np.array_equal(np.asarray(old.image(index)), np.asarray(new.image(index))), f"Non-target frame {index} pixels changed")
            unchanged.append({"frame": index, "header_sha256": digest(frame_header(new_data, index)),
                              "compressed_sha256": digest(frame_bytes(new, index))})
            continue
        frame = new.resolve(index)
        world = Image.new("RGBA", (500, 500))
        world.paste(new.image(index), (frame["x"], frame["y"]))
        with Image.open(NATIVE / f"{index:04d}.png") as png:
            expected = np.asarray(png.convert("RGBA"))
        actual = np.asarray(world)
        require(np.array_equal(actual[..., 3], expected[..., 3]), f"Slide frame {index} alpha differs")
        visible = expected[..., 3] > 0
        require(np.array_equal(actual[visible], expected[visible]), f"Slide frame {index} visible RGBA differs")
        require(frame_header(old_data, index) != frame_header(new_data, index), "Slide header unexpectedly unchanged")
        targets.append({"frame": index, "user_frame": index + 1, "bbox": list(world.getbbox()),
                        "native_sha256": sha(NATIVE / f"{index:04d}.png"),
                        "header_sha256": digest(frame_header(new_data, index)),
                        "compressed_sha256": digest(frame_bytes(new, index)),
                        "alpha_and_visible_rgba_match": True})
    return unchanged, targets


def build():
    require(not PACKAGE.exists(), "Published v10 already exists; use a new version instead of overwriting")
    temporary = PACKAGE.with_suffix(".NPK.building")
    require(not temporary.exists(), "Unfinished build exists; inspect before retrying")
    require(sha(BASE) == BASE_SHA, "Frozen v09 baseline changed")
    accepted = signed_inputs()
    before = native_hashes()
    raw = BASE.read_bytes()
    rows = read_npk(BASE)
    require(len(rows) == 7766 and len({r["path"] for r in rows}) == 7766, "Unexpected baseline path inventory")
    skins = [row for row in rows if row["path"].startswith(SKIN)]
    require(len(skins) == 37 and len({(r["offset"], r["length"]) for r in skins}) == 1,
            "Expected 37 skin aliases sharing one payload")
    first = skins[0]
    old_skin = raw[first["offset"]:first["offset"] + first["length"]]
    new_skin = edit_skin(old_skin)
    unchanged_frames, target_frames = verify_skin(old_skin, new_skin)
    entries = [(row["path"], new_skin if row["path"].startswith(SKIN) else raw[row["offset"]:row["offset"] + row["length"]]) for row in rows]
    OUT.mkdir(parents=True, exist_ok=True)
    temporary.write_bytes(write_shared_npk(entries))
    packed, written = temporary.read_bytes(), read_npk(temporary)
    require([r["path"] for r in written] == [r["path"] for r in rows], "Packaged path order changed")
    preserved = 0
    for original, result in zip(rows, written, strict=True):
        payload = packed[result["offset"]:result["offset"] + result["length"]]
        if result["path"].startswith(SKIN):
            require(payload == new_skin, "A skin alias differs from the signed body")
        else:
            require(payload == raw[original["offset"]:original["offset"] + original["length"]],
                    f"Unrelated payload changed: {original['path']}")
            preserved += 1
    require(preserved == 7729, "Unexpected preserved payload count")
    new_skins = [r for r in written if r["path"].startswith(SKIN)]
    require(len({(r["offset"], r["length"]) for r in new_skins}) == 1, "Skin sharing lost")
    first = new_skins[0]
    # Validate actual bytes read out of the completed archive, independently of entries.
    verify_skin(old_skin, packed[first["offset"]:first["offset"] + first["length"]])
    require(native_hashes() == before and sha(BASE) == BASE_SHA, "Native inputs or baseline changed while building")
    require(signed_inputs() == accepted, "Accepted repair changed while building")
    package_sha = sha(temporary)
    report = {"version": 10, "package": str(PACKAGE), "sha256": package_sha, "bytes": temporary.stat().st_size,
              "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
              "entries": len(written), "base_npk": str(BASE), "base_sha256": BASE_SHA,
              "base_entries": len(rows), "all_paths_and_order_preserved": True,
              "changed_frames": sorted(SLOTS), "changed_user_frames": [83, 84],
              "skin_paths_updated": len(skins), "shared_skin_payloads": 1,
              "skin_paths": [r["path"] for r in skins], "skin_sha256": digest(new_skin),
              "unchanged_other_payloads": preserved, "unchanged_other_payloads_byte_identical": True,
              "unchanged_skin_frames": len(unchanged_frames), "unchanged_frame_headers_byte_identical": True,
              "unchanged_frame_compressed_payloads_byte_identical": True,
              "unchanged_frame_geometry_and_rgba_identical": True,
              "non_target_frame_records": unchanged_frames, "target_frames": target_frames,
              "decoded_frames_match_rendered_pngs": True, "alpha_and_visible_rgba_match": True,
              "native_files_unchanged": True, "native_sha256": before, "accepted_slide_sha256": accepted,
              "stage_report_sha256": sha(REPAIR / "stage_report.json"),
              "apply_report_sha256": sha(REPAIR / "apply_report.json"),
              "builder_sha256": sha(__file__), "installed": False, "ingame_verified": False,
              "game_runtime_validated": False, "video_directory_changed": False}
    save(OUT / "validation.json", report)
    (OUT / (PACKAGE.name + ".sha256")).write_text(package_sha + "  " + PACKAGE.name + "\n", "ascii")
    (OUT / "安装说明.txt").write_text(
        "Claude 大小姐 v10 · 滑铲两帧修复\n\n"
        "仅更新工具帧82/83（审核台第83/84帧），身体固定、发梢与裙边微动，并恢复原版高度。\n"
        "以v09为底：141帧原始header及压缩数据、其余7729条IMG payload逐字节保留。\n"
        "37个皮肤路径共享新身体；机械技能、一觉、武器、切入图保持v09。\n"
        "安装前退出游戏，由专用安装器备份并移出A_Claude_FGunner_v09.NPK，再放入v10，勿与旧版同装。\n"
        "回退：退出游戏，使用本次安装session的restore_previous.cmd恢复已备份v09。\n"
        "共享界面和所有buff独立保持；本脚本不安装、不启动游戏。\n"
        "尚未验证新滑铲在游戏中的实际配时；角色为民间二创，仅自用。\n\nSHA256：" + package_sha + "\n", "utf-8")
    preview = OUT / "preview"
    preview.mkdir(exist_ok=True)
    shutil.copy2(REPAIR / "staged.gif", preview / "slide.gif")
    compact = REPAIR / "independent_qa/final/comparison_4x.png"
    shutil.copy2(compact if compact.exists() else REPAIR / "comparison.png", preview / "comparison.png")
    temporary.replace(PACKAGE)
    require(sha(PACKAGE) == package_sha and native_hashes() == before, "Final publication hash mismatch")
    summary = {key: report[key] for key in ("version", "package", "sha256", "bytes", "entries", "changed_frames",
               "skin_paths_updated", "unchanged_other_payloads", "unchanged_skin_frames", "native_files_unchanged", "installed")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    build()
