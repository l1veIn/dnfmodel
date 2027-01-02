"""Pack the Doro orange skill overlays from native frame PNGs and verify the result.

Each art folder supplies a manifest with the original package and internal IMG path,
the display name of the skill, and a map of physical IMG slots to relative RGBA PNGs.
The build only reads the original client and never publishes or installs anything.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from PIL import Image

from dnf_resources import read_npk, save_json, write_v2
from gunner_props_build import write_shared_npk
from survey_gunner_effects import GAME, ROOT, reader
from workbench.render import geometry

DESIGN = ROOT / "design/doro_orange_effects"
STAGING = ROOT / "output/doro_orange_fx_work"
SOURCE_PREFIX = "sprite_character_mage_effect"
PATH_PREFIX = "sprite/character/mage/effect/"
GROUPS = ("element", "witch", "small")


def payload_at(package, entry):
    with package.open("rb") as stream:
        stream.seek(entry["offset"])
        return stream.read(entry["length"])


def frame_image(archive, slot, size):
    pic = archive.image(slot)
    if pic is None:
        if max(size) > 1:
            raise ValueError(f"Cannot decode source frame {slot} with dimensions {size}")
        return Image.new("RGBA", size)
    if pic.size != size or pic.mode != "RGBA":
        raise ValueError(f"Source frame {slot} is {pic.size} {pic.mode}, expected {size} RGBA")
    return pic


def author_frames(root, specified, archive, shape):
    result = {}
    for slot_text, name in specified.items():
        slot = int(slot_text)
        if not 0 <= slot < len(shape) or str(slot) != slot_text or slot in result:
            raise ValueError(f"Invalid PNG frame key {slot_text!r}")
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root) or path.suffix.lower() != ".png":
            raise ValueError(f"Expected a PNG inside the staging folder: {path}")
        owner = archive.resolve(slot)["index"]
        size = shape[owner][2:4]
        with Image.open(path) as pic:
            if pic.mode != "RGBA" or pic.size != size or pic.format != "PNG":
                raise ValueError(f"{path} is {pic.format} {pic.mode} {pic.size}, expected PNG RGBA {size}")
            image = pic.copy()
        if owner in result and result[owner].tobytes() != image.tobytes():
            raise ValueError(f"Linked frame {slot} conflicts with source slot {owner}")
        result[owner] = image
    return result


def build_img(package, entry, root, specified):
    source = reader(payload_at(package, entry), entry["version"])
    shape = geometry(source)
    overrides = author_frames(root, specified, source, shape)
    if not overrides or any(w < 1 or h < 1 for _, _, w, h, _, _ in shape):
        raise ValueError("Expected changed frames with positive source dimensions")
    images, metadata, changed = [], [], []
    for slot, (x, y, width, height, canvas_w, canvas_h) in enumerate(shape):
        frame = source.frames[slot]
        if "link" in frame:
            images.append(None)
            metadata.append({"link": frame["link"]})
            continue
        original = frame_image(source, slot, (width, height))
        image = overrides.get(slot, original)
        if slot in overrides and image.tobytes() != original.tobytes():
            if (image.getchannel("A").getbbox() is None) != (original.getchannel("A").getbbox() is None):
                raise ValueError(f"Frame {slot} changes original empty/visible semantics")
            changed.append(slot)
        images.append(image)
        metadata.append(dict(x=x, y=y, canvas_width=canvas_w, canvas_height=canvas_h))
    if not changed:
        raise ValueError("All staged pixels equal the original")
    modified_slots = [slot for slot in range(len(shape)) if source.resolve(slot)["index"] in changed]
    return write_v2(images, metadata), shape, images, [f.get("link") for f in source.frames], modified_slots


def manifest_rows(groups):
    paths = set()
    indexes = {}
    for group in groups:
        root = (STAGING / group).resolve()
        rows = json.loads((root / "manifest.json").read_text("utf-8-sig"))
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"Empty or invalid manifest for {group}")
        for row in rows:
            pack_name, path = row["package"], row["path"]
            if (Path(pack_name).name != pack_name or not pack_name.lower().startswith(SOURCE_PREFIX)
                    or not pack_name.lower().endswith(".npk")):
                raise ValueError(f"Unexpected official source NPK: {pack_name}")
            if not path.startswith(PATH_PREFIX) or not path.lower().endswith(".img") or path.lower() in paths:
                raise ValueError(f"Unexpected or duplicate output IMG: {path}")
            paths.add(path.lower())
            package = GAME / pack_name
            if package not in indexes:
                indexes[package] = {e["path"].lower(): e for e in read_npk(package)}
            entry = indexes[package][path.lower()]
            yield row, package, entry, root


def verify_package(path, expected):
    index = read_npk(path)
    if [entry["path"] for entry in index] != list(expected):
        raise ValueError("Output paths differ from the manifest")
    for entry in index:
        payload, shape, images, links, _ = expected[entry["path"]]
        encoded = payload_at(path, entry)
        if encoded != payload or entry["version"] != 2 or entry["frame_count"] != len(shape):
            raise ValueError(f"Invalid packaged IMG: {entry['path']}")
        archive = reader(encoded, entry["version"])
        if archive.consumed != len(encoded) or geometry(archive) != shape or [f.get("link") for f in archive.frames] != links:
            raise ValueError(f"Packaged frame geometry or links changed: {entry['path']}")
        for slot, frame in enumerate(archive.frames):
            owner = archive.resolve(slot)["index"]
            if archive.image(slot).tobytes() != images[owner].tobytes():
                raise ValueError(f"Packaged pixels differ at {entry['path']} #{slot}")
    return len({(entry["offset"], entry["length"]) for entry in index})


def build(groups, output, name, assets_path=None):
    expected = {}
    rows = []
    for row, package, entry, root in manifest_rows(groups):
        path = entry["path"]
        try:
            record = build_img(package, entry, root, row["pngs"])
        except (KeyError, ValueError) as error:
            raise ValueError(f"{package.name} {path}: {error}") from error
        expected[path] = record
        _, shape, _, links, changed = record
        rows.append(dict(skill=row["skill"], source_package=package.name, path=path,
                         source_version=entry["version"], slots=len(shape), links=sum(link is not None for link in links),
                         changed_slots=changed, source_bytes=entry["length"], patched_bytes=len(record[0]),
                         canvas_sizes=sorted({(cw, ch) for _, _, _, _, cw, ch in shape})))
    payload = write_shared_npk([(path, record[0]) for path, record in expected.items()])
    output.mkdir(parents=True, exist_ok=True)
    destination = output / name
    temporary = destination.with_suffix(".npk.tmp")
    try:
        temporary.write_bytes(payload)
        unique = verify_package(temporary, expected)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)

    summary = dict(package=name, bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest(),
                   verification="Decoded and checked all RGBA pixels, frame counts, offsets, original canvas geometry and link targets after NPK readback.",
                   runtime_verified=False, entries=len(rows), unique_payloads=unique,
                   frames=sum(row["slots"] for row in rows), links=sum(row["links"] for row in rows),
                   changed_frames=sum(len(row["changed_slots"]) for row in rows),
                   skills=dict(Counter(row["skill"] for row in rows)), images=rows)
    save_json(output / "validation.json", summary)
    if assets_path:
        groups = []
        for index, skill in enumerate(summary["skills"], 1):
            matches = [r["path"].removeprefix("sprite/").removesuffix(".img") for r in rows if r["skill"] == skill]
            groups.append(dict(id=f"skill-{index:02d}", label=skill, match=matches))
        save_json(assets_path, {"assets": [{"id": "effect", "groups": groups}]})
    return destination, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", action="store_true", help="Build a scratch NPK without exposing it in the review board")
    parser.add_argument("--groups", nargs="+", choices=GROUPS, default=GROUPS)
    args = parser.parse_args()
    if not args.trial and tuple(args.groups) != GROUPS:
        parser.error("building a subset requires --trial")
    config = json.loads((DESIGN / "patch.json").read_text("utf-8"))
    if args.trial:
        output, name, assets = STAGING / "trial", "Doro_OrangeFX_Trial.NPK", None
    else:
        output = ROOT / "output" / config["out"]
        name = f"{config['npk_stem']}_v{config['version']:02d}.NPK"
        assets = DESIGN / "workbench/assets.json"
    path, report = build(args.groups, output, name, assets)
    print(path)
    print(json.dumps({k: v for k, v in report.items() if k not in ("verification", "images")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
