"""Independently compare accepted cape repair v14 against frozen v13.

Reads packages and staged/native PNGs; writes only the v14 QA report.
Does not import a builder or write to the game installation.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from dnf_resources import ImgArchive, read_npk

BASE = ROOT / "output/claude_gunner_v13/A_Claude_FGunner_v13.NPK"
PACKAGE = ROOT / "output/claude_gunner_v14/A_Claude_FGunner_v14.NPK"
REPORT = PACKAGE.parent / "independent_validation.json"
BASE_SHA = "cc0526fe9a1fee533d095893de41a305ea4bcb9708cbab626f6b09976d8442bd"
NATIVE = ROOT / "output/Claude_Gunner_v02/native_frames"
REPAIR = ROOT / "output/validation/claude_flykick_cape_repair_2026-11-11"
SKIN = "sprite/character/gunner/atequipment/avatar/skin/"
SLOTS = {103}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def payload(raw, row):
    return raw[row["offset"]:row["offset"] + row["length"]]


def compressed(img, index):
    frame = img.frames[index]
    return img.data[frame["data_offset"]:frame["data_offset"] + frame["data_length"]]


def geometry(frame):
    return {key: value for key, value in frame.items() if key not in {"data_offset", "data_length"}}


def native_hashes():
    files = list(NATIVE.glob("*.png"))
    check({p.name for p in files} == {f"{i:04d}.png" for i in range(143)}, "Native frame inventory changed")
    return {p.name: sha(p) for p in files}


def validate():
    check(sha(BASE) == BASE_SHA, "Frozen v13 baseline changed")
    stage_path = REPAIR / "stage_report.json"
    stage_sha = sha(stage_path)
    stage = json.loads(stage_path.read_text("utf-8"))
    independent_path = REPAIR / "independent_validation.json"
    independent_sha = sha(independent_path)
    independent = json.loads(independent_path.read_text("utf-8"))
    check(independent.get("passed") is True, "Repair independent QA did not pass")
    check(independent.get("published_matches_staged") is True, "Repair independent QA did not verify publication")
    accepted = {}
    for slot in sorted(SLOTS):
        native = NATIVE / f"{slot:04d}.png"
        staged = REPAIR / f"staged/native_frames/{slot:04d}.png"
        expected = stage["artifacts"][str(native.resolve())]
        check(sha(native) == sha(staged) == expected, f"Accepted native/staged frame {slot} differs from stage report")
        check(independent["native_sha256"][str(slot)] == expected, f"Repair independent native SHA differs for {slot}")
        accepted[slot] = expected
    before_native = native_hashes()
    old_rows, new_rows = read_npk(BASE), read_npk(PACKAGE)
    old_raw, new_raw = BASE.read_bytes(), PACKAGE.read_bytes()
    package_sha = sha(PACKAGE)
    old_paths, new_paths = [r["path"] for r in old_rows], [r["path"] for r in new_rows]
    check(len(new_rows) == len(old_rows) == 7766, "NPK path count changed")
    check(len(set(new_paths)) == 7766 and old_paths == new_paths, "NPK paths/order changed")
    old_skin = [r for r in old_rows if r["path"].startswith(SKIN)]
    new_skin = [r for r in new_rows if r["path"].startswith(SKIN)]
    check(len(old_skin) == len(new_skin) == 37, "Skin alias count changed")
    check(len({(r["offset"], r["length"]) for r in old_skin}) == 1, "Baseline skin sharing unexpected")
    check(len({(r["offset"], r["length"]) for r in new_skin}) == 1, "New skin sharing lost")
    preserved = 0
    for old, new in zip(old_rows, new_rows, strict=True):
        if not old["path"].startswith(SKIN):
            check(payload(old_raw, old) == payload(new_raw, new), "Unrelated IMG differs: " + old["path"])
            preserved += 1
    check(preserved == 7729, "Unexpected non-skin payload count")
    a_data, b_data = payload(old_raw, old_skin[0]), payload(new_raw, new_skin[0])
    a, b = ImgArchive(a_data), ImgArchive(b_data)
    check(a.version == b.version == 2 and a.count == b.count == 143, "Skin count/version changed")
    check(a.index_length == b.index_length == 143 * 36, "Unexpected skin index records")
    check(a.consumed == len(a_data) and b.consumed == len(b_data), "Skin trailing bytes or truncation")
    check(all("link" not in f for f in a.frames + b.frames), "Unexpected skin frame links")
    unchanged, targets = [], []
    for index in range(143):
        ah = a_data[32 + index * 36:32 + (index + 1) * 36]
        bh = b_data[32 + index * 36:32 + (index + 1) * 36]
        if index not in SLOTS:
            check(ah == bh, f"Non-target frame {index} header changed")
            check(compressed(a, index) == compressed(b, index), f"Non-target frame {index} compressed bytes changed")
            check(geometry(a.frames[index]) == geometry(b.frames[index]), f"Non-target frame {index} geometry changed")
            check(np.array_equal(np.asarray(a.image(index)), np.asarray(b.image(index))), f"Non-target frame {index} decoded RGBA changed")
            unchanged.append({"slot": index, "header_sha256": digest(bh), "compressed_sha256": digest(compressed(b, index))})
            continue
        check(ah != bh or compressed(a, index) != compressed(b, index), f"Target frame {index} was not replaced")
        frame = b.resolve(index)
        check(frame["canvas_width"] == frame["canvas_height"] == 500, f"Target {index} canvas changed")
        world = Image.new("RGBA", (500, 500))
        world.paste(b.image(index), (frame["x"], frame["y"]))
        with Image.open(NATIVE / f"{index:04d}.png") as native:
            approved = native.convert("RGBA")
            expected = np.asarray(approved)
            expected_bbox = approved.getbbox()
        actual = np.asarray(world)
        check(expected.shape == actual.shape == (500, 500, 4), f"Target {index} world dimensions differ")
        check(np.array_equal(actual[..., 3], expected[..., 3]), f"Target {index} alpha differs from accepted native")
        visible = expected[..., 3] > 0
        check(visible.any(), f"Target {index} is empty")
        check(np.array_equal(actual[visible], expected[visible]), f"Target {index} visible RGBA differs from accepted native")
        check(set(np.unique(actual[..., 3])) == {0, 255}, f"Target {index} alpha is not hard")
        check(world.getbbox() == expected_bbox, f"Target {index} frame alignment changed")
        targets.append({"slot": index, "user_frame": index + 1, "accepted_native_sha256": accepted[index],
                        "canvas": [500, 500], "bbox": list(expected_bbox),
                        "target_visible_rgba_and_alpha_match": True, "target_hard_alpha": True})
    check(native_hashes() == before_native, "Native files changed during QA")
    check(sha(BASE) == BASE_SHA and sha(PACKAGE) == package_sha, "Package changed during QA")
    check(sha(stage_path) == stage_sha, "Stage report changed during QA")
    check(sha(independent_path) == independent_sha, "Repair independent report changed during QA")
    for slot, expected in accepted.items():
        check(sha(REPAIR / f"staged/native_frames/{slot:04d}.png") == expected, "Staged target changed during QA")
    result = {
        "passed": True,
        "validator": str(Path(__file__).relative_to(ROOT)),
        "validator_sha256": sha(__file__),
        "checked_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "sha256": package_sha,
        "package_sha256": package_sha,
        "base_sha256": BASE_SHA,
        "stage_report_sha256": stage_sha,
        "repair_independent_report_sha256": independent_sha,
        "source_independent_native_hashes_match": True,
        "entries": 7766,
        "all_paths_and_order_preserved": True,
        "skin_paths_updated": 37,
        "shared_skin_payloads": 1,
        "unchanged_non_skin_payloads": preserved,
        "non_skin_payloads_byte_identical": True,
        "changed_slots": sorted(SLOTS),
        "changed_user_frames": [i + 1 for i in sorted(SLOTS)],
        "unchanged_skin_frames": len(unchanged),
        "other_headers_compressed_geometry_rgba_identical": True,
        "slot104_frame105_preserved": True,
        "non_target_frame_records": unchanged,
        "targets": targets,
        "native_files_unchanged": True,
        "game_files_written": False,
        "ingame_verified": False,
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(json.dumps({key: result[key] for key in ("passed", "sha256", "entries", "skin_paths_updated", "unchanged_non_skin_payloads", "changed_slots", "unchanged_skin_frames")}, indent=2))


if __name__ == "__main__":
    validate()
