"""Independently read v10/v11 packages; write only the v11 QA report.

Uses resource readers, never builder validation functions. No game writes.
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

BASE = ROOT / "output/claude_gunner_v10/A_Claude_FGunner_v10.NPK"
PACKAGE = ROOT / "output/claude_gunner_v11/A_Claude_FGunner_v11.NPK"
REPORT = PACKAGE.parent / "independent_validation.json"
BASE_SHA = "6301df336a8e6fc61fec3deb20184dc331f567016caa5789700677338c68da1e"
APPROVED_SHA = "36a679e1aa5ce4c185a3a90a21fe504b5c472e1ff8508d178a4d6786aa853dbd"
NATIVE = ROOT / "output/Claude_Gunner_v02/native_frames/0043.png"
STAGED = ROOT / "output/validation/claude_frame44_repair_2026-11-11/staged/native_frames/0043.png"
SKIN = "sprite/character/gunner/atequipment/avatar/skin/"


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


def compressed(img, i):
    frame = img.frames[i]
    return img.data[frame["data_offset"]:frame["data_offset"] + frame["data_length"]]


def geometry(frame):
    return {key: value for key, value in frame.items() if key not in {"data_offset", "data_length"}}


def validate():
    check(sha(BASE) == BASE_SHA, "Baseline v10 hash changed")
    check(sha(NATIVE) == sha(STAGED) == APPROVED_SHA, "Accepted frame differs from staged/native source")
    before_native = {p.name: sha(p) for p in NATIVE.parent.glob("*.png")}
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
    unchanged = []
    for i in range(143):
        ah, bh = a_data[32 + i * 36:32 + (i + 1) * 36], b_data[32 + i * 36:32 + (i + 1) * 36]
        if i == 43:
            check(ah != bh and compressed(a, i) != compressed(b, i), "Target frame was not replaced")
            continue
        check(ah == bh, f"Non-target frame {i} header changed")
        check(compressed(a, i) == compressed(b, i), f"Non-target frame {i} compressed bytes changed")
        check(geometry(a.frames[i]) == geometry(b.frames[i]), f"Non-target frame {i} geometry changed")
        check(np.array_equal(np.asarray(a.image(i)), np.asarray(b.image(i))), f"Non-target frame {i} decoded RGBA changed")
        unchanged.append({"slot": i, "header_sha256": digest(bh), "compressed_sha256": digest(compressed(b, i))})
    target = b.resolve(43)
    check(target["canvas_width"] == target["canvas_height"] == 500, "Target canvas changed")
    world = Image.new("RGBA", (500, 500))
    world.paste(b.image(43), (target["x"], target["y"]))
    with Image.open(NATIVE) as native:
        expected = np.asarray(native.convert("RGBA"))
    actual = np.asarray(world)
    check(expected.shape == actual.shape == (500, 500, 4), "World dimensions differ")
    check(np.array_equal(actual[..., 3], expected[..., 3]), "Target alpha differs from accepted native")
    visible = expected[..., 3] > 0
    check(np.array_equal(actual[visible], expected[visible]), "Target visible RGBA differs from accepted native")
    check(set(np.unique(actual[..., 3])) == {0, 255}, "Target alpha is not hard")
    check(world.getbbox() == (242, 219, 329, 332), "Target frame alignment changed")
    check({p.name: sha(p) for p in NATIVE.parent.glob("*.png")} == before_native, "Native files changed during QA")
    check(sha(BASE) == BASE_SHA and sha(PACKAGE) == package_sha, "Package changed during QA")
    result = {
        "passed": True,
        "validator": str(Path(__file__).relative_to(ROOT)),
        "validator_sha256": sha(__file__),
        "checked_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "sha256": package_sha,
        "package_sha256": package_sha,
        "base_sha256": BASE_SHA,
        "entries": 7766,
        "all_paths_and_order_preserved": True,
        "skin_paths_updated": 37,
        "shared_skin_payloads": 1,
        "unchanged_non_skin_payloads": preserved,
        "non_skin_payloads_byte_identical": True,
        "changed_slots": [43],
        "changed_user_frames": [44],
        "unchanged_skin_frames": len(unchanged),
        "other_headers_compressed_geometry_rgba_identical": True,
        "non_target_frame_records": unchanged,
        "accepted_native_sha256": APPROVED_SHA,
        "target_canvas": [500, 500],
        "target_bbox": list(world.getbbox()),
        "target_visible_rgba_and_alpha_match": True,
        "target_hard_alpha": True,
        "native_files_unchanged": True,
        "game_files_written": False,
        "ingame_verified": False,
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(json.dumps({key: result[key] for key in ("passed", "sha256", "entries", "skin_paths_updated", "unchanged_non_skin_payloads", "changed_slots", "unchanged_skin_frames")}, indent=2))


if __name__ == "__main__":
    validate()
