"""Pack the approved V04 PNGs unchanged. No game directory writes or weapon overrides."""
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
os.environ["PATCH_ID"] = HERE.name
sys.path.insert(0, str(HERE.parents[1] / ".claude/skills/dnf-character-patch/scripts"))
from kit.config import GAME, P, PARTS
from kit.release import body_img, frame, sha, write_shared_npk
from dnf_resources import ImgArchive, read_npk, save_json, write_v2


def load_inputs():
    report = json.loads((P.out / "qa/report.json").read_text("utf-8"))
    assert not report["errors"] and len(report["actions"]) == 37
    indices = list(range(P.frames))
    assert [i for c in P.clips() for i in range(c["start"], c["end"] + 1)] == indices
    slots = [f for a in report["actions"] for f in a["frames"]]
    assert sorted(f["slot"] for f in slots) == indices
    for f in slots:
        name = P.out / f"native_frames/{f['slot']:04d}.png"
        assert sha(name) == f["sha256"], f"Stale QA report for {name}"
        with Image.open(name) as im:
            assert im.size == (P.canvas, P.canvas) and im.mode == "RGBA", name
    preview = json.loads((HERE / "workbench/character_preview.json").read_text("utf-8"))
    layer = preview["foreground_trial"]
    rects = {int(k): tuple(v) for k, v in layer["rects"].items()}
    assert layer["default_enabled"] and sorted(rects) == [9, 10, 11, 12]
    return rects


def overlay_img(count, rects):
    # Encode exactly the opaque pixels used by the workbench trial. The base skin
    # stays intact even when a costume suppresses its pants layer.
    images = [Image.new("RGBA", (1, 1))] * count
    meta = [dict(x=0, y=0, canvas_width=P.canvas, canvas_height=P.canvas)]
    meta += [dict(link=0) for _ in range(count - 1)]
    for i, box in rects.items():
        assert 0 < i < count
        images[i] = frame(i).crop(box)
        assert set(np.unique(np.asarray(images[i])[:, :, 3])) == {0, 255}
        meta[i] = dict(x=box[0], y=box[1], canvas_width=P.canvas, canvas_height=P.canvas)
    return write_v2(images, meta)


def front_paths(rows):
    # Prefer one non-mask surface per pants ID between rear and front weapon layers.
    choices = defaultdict(dict)
    for row in rows:
        if row["frame_count"] != P.frames:
            continue
        m = re.fullmatch(r"((?:\(tn\))?sg_pants\d+)([a-z]?)\.img", Path(row["path"]).name)
        if m:
            choices[m[1]][m[2]] = row["path"]
    carriers = {}
    for style, surfaces in choices.items():
        layer = next((k for k in "adh" if k in surfaces), None)
        assert layer is not None, (style, surfaces)
        carriers[surfaces[layer]] = layer
    assert P.prefix + "pants/sg_pants0000a.img" in carriers
    return carriers


def verify_frame(archive, i, box):
    info = archive.resolve(i)
    im = archive.image(i)
    if box is None:
        assert im.getchannel("A").getbbox() is None
        return
    assert (info["x"], info["y"]) == box[:2], i
    assert (info["canvas_width"], info["canvas_height"]) == (P.canvas, P.canvas)
    pixels = np.asarray(im)
    expected = np.asarray(frame(i).crop(box))
    assert np.array_equal(pixels, expected), i


def build():
    rects = load_inputs()
    body, unique = body_img()
    front = overlay_img(P.frames, rects)
    blanks, entries, sources = {}, {}, []
    counts, skipped = Counter(), Counter()

    def rows(path):
        sources.append(dict(path=str(path), sha256=sha(path)))
        return read_npk(path)

    def add(row, kind):
        name, count = row["path"], row["frame_count"]
        assert name not in entries and 0 < count <= P.frames, name
        if kind in ("skin", "pants_front"):
            assert count == P.frames
            data = body if kind == "skin" else front
        else:
            if count not in blanks:
                blanks[count] = overlay_img(count, {})
            data = blanks[count]
        entries[name] = (data, count)
        counts[kind] += 1

    for part in PARTS:
        items = rows(GAME / f"{P.pack}_avatar_{part}.NPK")
        if part == "pants":
            carriers = front_paths(items)
        for row in items:
            name, count = row["path"], row["frame_count"]
            assert name.startswith(P.prefix + part + "/")
            if count == 222 or name.endswith("/sm_cap1501a.img"):
                skipped[count] += 1
                continue
            assert count in (189, 245, P.frames), name
            if part == "skin":
                add(row, "skin")
            elif part == "pants" and name in carriers:
                add(row, "pants_front")
            else:
                add(row, "costume_blank")
    for source in sorted(GAME.glob(f"{P.pack}_growtype*.NPK")):
        for row in rows(source):
            assert row["path"].startswith(f"sprite/character/{P.cls}/{P.equipment}/growtype/")
            add(row, "growtype_blank")
    assert counts["growtype_blank"] and counts["skin"] and counts["pants_front"]
    assert not any("weapon" in name for name in entries)
    target = P.out / P.npk
    with TemporaryDirectory(dir=P.out) as tmp:
        stage = Path(tmp) / P.npk
        stage.write_bytes(write_shared_npk([(k, entries[k][0]) for k in sorted(entries)]))
        raw = stage.read_bytes()
        directory = read_npk(stage)
        end = 20 + 264 * len(entries)
        assert hashlib.sha256(raw[:end // 17 * 17]).digest() == raw[end:end+32]
        assert [row["path"] for row in directory] == sorted(entries)
        decoded = {}
        for row in directory:
            data, count = entries[row["path"]]
            assert row["frame_count"] == count
            offset = row["offset"]
            if offset not in decoded:
                chunk = raw[offset:offset + row["length"]]
                archive = ImgArchive(chunk)
                assert chunk == data and archive.count == count and archive.version == 2
                assert archive.consumed == len(chunk)
                for i in range(count):
                    box = frame(i).getbbox() if chunk == body else rects.get(i) if chunk == front else None
                    verify_frame(archive, i, box)
                decoded[offset] = data
            assert data is decoded[offset] and len(data) == row["length"]
        assert len(decoded) == 2 + len(blanks)
        stage.replace(target)
    other = GAME / "A_GPTDragon_FSlayer_v08.NPK"
    conflicts = {}
    if other.exists():
        conflicts[other.name] = len(set(entries).intersection(row["path"] for row in read_npk(other)))
    result = dict(package=str(target), sha256=sha(target), bytes=target.stat().st_size,
                  entries=len(entries), coverage=dict(counts), other_rig_paths_left_official=dict(skipped),
                  frames=P.frames, unique_frames=unique, decoded_frames_match_rendered_pngs=True,
                  foreground_slots=sorted(rects), foreground_pants_surfaces=dict(Counter(carriers.values())),
                  weapon_overrides=0, conflicts=conflicts, source_packages=sources,
                  installed_by_export=False, game_runtime_validated=False)
    save_json(P.out / "validation.json", result)
    (P.out / (P.npk + ".sha256")).write_text(result["sha256"] + "  " + P.npk + "\n", "ascii")
    print(json.dumps({k: v for k, v in result.items() if k != "source_packages"}))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions for build validation")
    build()
