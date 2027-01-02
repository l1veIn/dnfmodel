"""Stage/apply a cape-motion correction to user frame104 (tool103) only.

The decorated cape may lift with the raised arm. Protect only regions named by
the cape config; never inherit the superseded shoulder edit's flower protection.
The prior body calibration and every unmasked native pixel remain fixed.
"""
from __future__ import annotations

import argparse
import copy
from pathlib import Path
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

import fix_claude_flykick_shoulder as shared

P, ROOT, GAME, SIDE, ORIGINALS = shared.P, shared.ROOT, shared.GAME, shared.SIDE, shared.ORIGINALS
require, read, write, sha, project_path = shared.require, shared.read, shared.write, shared.sha, shared.project_path
CONFIG = ROOT / "design/claude_gunner/flykick_cape_repair.json"
WORK_DEFAULT = "output/validation/claude_flykick_cape_repair_2026-11-11"
SLOT = 103
# Low-level helpers do not read the shared module's config. This entry point
# owns its config, provenance, stage and validation without altering old state.


def settings():
    cfg = read(CONFIG)
    require(cfg.get("slot", SLOT) == SLOT, "Only user frame104/tool103 may change")
    require(cfg.get("clip", "clip_103_107") == "clip_103_107", "Unexpected action clip")
    work = project_path(cfg.get("work_dir", WORK_DEFAULT))
    require(work.is_relative_to((ROOT / "output/validation").resolve()), "Cape evidence must stay in output/validation")
    cfg["palette"] = cfg.get("palette", shared.DEFAULT_PALETTE)
    calibration = cfg.get("calibration", {})
    require(abs(calibration.get("uniform_scale", shared.FIXED_SCALE) - shared.FIXED_SCALE) < 1e-12,
            "Cape correction cannot change body scale")
    require(np.allclose(calibration.get("translation_world", shared.FIXED_TRANSLATION),
                        shared.FIXED_TRANSLATION, rtol=0, atol=1e-8), "Cape correction cannot move the body")
    require(P.out == ROOT / "output/Claude_Gunner_v02" and P.frames == 143 and P.canvas == SIDE,
            "Unexpected Claude production configuration")
    return cfg, work, P.out / "clips/clip_103_107"


def frozen_base(work):
    return work / "before/base_raw.png"


def snapshot(cfg, work, clip):
    shared.snapshot(cfg, work, clip)
    destination = frozen_base(work)
    record_path = work / "base_raw_source.json"
    if destination.exists():
        record = read(record_path)
        require(sha(destination) == record["frozen_sha256"], "Frozen cape baseline changed")
        require(record["configured_source"] == str(project_path(cfg["base_raw"])),
                "The configured cape baseline changed; use a new evidence directory")
        return
    source = project_path(cfg["base_raw"])
    # The source can be a standalone v13 copy or the production HD itself.
    # Freeze it before any apply, and compare pixels with the reviewed HD backup.
    baseline_hd = work / "before" / clip.relative_to(P.out) / "hd/0103.png"
    with Image.open(source) as raw, Image.open(baseline_hd) as hd:
        require(raw.size == hd.size and np.array_equal(np.asarray(raw.convert("RGBA")), np.asarray(hd.convert("RGBA"))),
                "Cape base_raw is not the current reviewed v13 HD")
    shutil.copy2(source, destination)
    write(record_path, {"configured_source": str(source), "source_sha256_at_snapshot": sha(source),
                       "frozen_path": str(destination), "frozen_sha256": sha(destination),
                       "matches_reviewed_hd_rgba": True})


def input_hashes(cfg, work):
    paths = {CONFIG.resolve(), Path(__file__).resolve(), Path(shared.__file__).resolve(),
             project_path(cfg["raw"]), project_path(cfg["palette"]), frozen_base(work),
             work / "base_raw_source.json", work / "before/native_frames/0103.png"}
    for key in ("prompt", "prompts"):
        value = cfg.get(key, [])
        for item in ([value] if isinstance(value, str) else value):
            paths.add(project_path(item))
    return {str(p.resolve()): sha(p) for p in sorted(paths)}


def evidence(work, before, after, allowed, base_raw, composed, raw_mask, protected_raw, protected_native):
    shared.evidence(work, before, after, allowed, base_raw, composed, raw_mask, protected_raw, protected_native)
    (work / "shoulder_closeup.png").replace(work / "cape_closeup.png")
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
    crop = (125, 250, 265, 345)
    original = Image.open(ORIGINALS / "original_0103.png").convert("RGBA")
    board = Image.new("RGB", (560 * 3, 430), (49, 56, 70))
    draw = ImageDraw.Draw(board)
    for column, (label, image) in enumerate((("原版姿势", original), ("v13 披肩修正前", before), ("披肩随上臂扬起", after))):
        thumb = image.crop(crop).resize((560, 380), Image.Resampling.NEAREST)
        board.paste(thumb, (column * 560, 45), thumb)
        draw.text((column * 560 + 10, 12), label, font=font, fill="white")
    board.save(work / "comparison.png")


def stage(cfg, work, clip):
    snapshot(cfg, work, clip)
    inputs = input_hashes(cfg, work)
    base = Image.open(frozen_base(work)).convert("RGBA")
    generated = Image.open(project_path(cfg["raw"])).convert("RGBA")
    aligned, alignment = shared.aligned_raw(cfg, generated, base)
    mask, allowed, protected_raw, protected_native = shared.edit_masks(cfg, base.size)
    if cfg.get("cape_emblem_probe"):
        x, y = np.rint(cfg["cape_emblem_probe"]).astype(int)
        require(0 <= x < base.width and 0 <= y < base.height and np.asarray(mask)[y, x] > 0,
                "Cape-emblem edit probe is protected or outside the allowed cape polygon")
    composed = shared.composite_raw(cfg, base, aligned, mask)
    fitted = shared.world_hd(composed, shared.FIXED_SCALE, shared.FIXED_TRANSLATION)
    color, alpha = shared.art.downscale(fitted, (SIDE, SIDE))
    rendered = shared.art.finish(shared.art.sharpen(shared.art.grade(color)), alpha,
                                 Image.open(project_path(cfg["palette"])))
    before_image = Image.open(work / "before/native_frames/0103.png").convert("RGBA")
    before = np.asarray(before_image)
    after = np.where(allowed[..., None], np.asarray(rendered), before).astype(np.uint8)
    require(np.array_equal(after[~allowed], before[~allowed]), "Cape edit changed unmasked native pixels")
    after_image = Image.fromarray(after, "RGBA")
    staged = work / "staged"
    targets = shared.targets(clip)
    for path, image in ((targets[0], after_image), (targets[1], composed), (targets[2], fitted)):
        output = staged / path.relative_to(P.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        image.save(output)
    selection = read(work / "before" / clip.relative_to(P.out) / "selection.json")
    row = next(item for item in selection["frames"] if item["slot"] == SLOT)
    previous = copy.deepcopy(row)
    revision = {"edit_subject": "cape_motion", "native_is_authoritative": True,
        "config": str(CONFIG.relative_to(ROOT)), "source": cfg["raw"],
        "configured_base_source": cfg["base_raw"], "frozen_base_source": str(frozen_base(work)),
        "region_raw": cfg["region"], "protected_regions_raw": cfg.get("protected_regions", []),
        "protected_regions_native": cfg.get("native_protected_regions", cfg.get("protected_native_regions", [])),
        "raw_alignment": alignment, "calibration": {"uniform_scale": shared.FIXED_SCALE,
            "translation_world": shared.FIXED_TRANSLATION.tolist(), "rotation_degrees": 0},
        "cape_emblem_identity_requirement": "Keep the flower emblem recognizable while allowing its cloth position and perspective to change",
        "cape_emblem_position_is_allowed_to_change": True,
        "raw_outside_region_locked": True, "native_outside_region_locked": True,
        "previous_source": previous.get("video_frame"),
        "previous_native_sha256": sha(work / "before/native_frames/0103.png")}
    row.update(video_frame="imagegen_flykick_cape:" + str(cfg.get("version", "14_cape01")) + ":103",
               hands=[], score=None, native_is_authoritative=True, action_redraw_v14_cape=revision)
    selection.setdefault("action_repair_source", {})["native_is_authoritative"] = True
    selection["action_repair_source"]["cape_local_revision"] = revision
    write(staged / clip.relative_to(P.out) / "selection.json", selection)
    evidence(work, before_image, after_image, allowed, base, composed, mask, protected_raw, protected_native)
    require(input_hashes(cfg, work) == inputs, "Cape-edit inputs changed during rendering")
    shared.scope_check(work)
    report = {"passed": True, "slot": SLOT, "user_frame": 104, "edit_subject": "cape_motion",
        "mode": "builtin_image_gen_local_cape_edit", "version": cfg.get("version", "14_cape01"),
        "inputs": inputs, "region_raw": cfg["region"], "raw_size": base.size,
        "protected_regions_raw": cfg.get("protected_regions", []),
        "protected_regions_native": cfg.get("native_protected_regions", cfg.get("protected_native_regions", [])),
        "raw_alignment": alignment, "calibration": revision["calibration"],
        "artifacts": {str(p.resolve()): sha(staged / p.relative_to(P.out)) for p in targets},
        "native_sha256": {"103": sha(staged / "native_frames/0103.png")},
        "native_allowed_pixels": int(allowed.sum()), "native_bbox": after_image.getbbox(),
        "native_changed_pixels": int(np.any(after != before, axis=2).sum()),
        "native_outside_region_changed_pixels": 0, "packaged": False, "installed": False}
    write(work / "stage_report.json", report)
    return validate(cfg, work, clip, False)


def validate(cfg, work, clip, applied):
    report = read(work / "stage_report.json")
    require(report["edit_subject"] == "cape_motion", "Expected a cape-motion stage")
    require(report["inputs"] == input_hashes(cfg, work), "Cape-edit inputs changed after staging")
    require(set(report["artifacts"]) == {str(p.resolve()) for p in shared.targets(clip)}, "Unexpected cape publication scope")
    for path, digest in report["artifacts"].items():
        require(sha(work / "staged" / Path(path).relative_to(P.out)) == digest, "Cape staged artifact changed")
    count = shared.scope_check(work, report["artifacts"] if applied else None)
    before = np.asarray(Image.open(work / "before/native_frames/0103.png").convert("RGBA"))
    after = np.asarray(Image.open(work / "staged/native_frames/0103.png").convert("RGBA"))
    raw_mask, allowed, _, protected_native = shared.edit_masks(cfg, tuple(report["raw_size"]))
    require(np.array_equal(allowed, np.asarray(Image.open(work / "allowed_native_mask.png")) > 0),
            "Cape allowed-region evidence changed")
    changed = np.any(before != after, axis=2)
    require(not (changed & ~allowed).any(), "Unmasked native pixels changed outside the cape edit")
    require(not changed[protected_native].any(), "A protected face/hand/boot/body pixel changed")
    require(changed.any(), "Cape correction made no native change")
    require(after.shape == (SIDE, SIDE, 4) and set(np.unique(after[..., 3])) <= {0, 255}, "Invalid cape native canvas/alpha")
    labels, components = ndimage.label(after[..., 3] > 128, np.ones((3, 3)))
    require(components == 1, "Cape edit has disconnected native components: " + str(np.bincount(labels.ravel())[1:].tolist()))
    base = np.asarray(Image.open(frozen_base(work)).convert("RGBA"))
    composed = np.asarray(Image.open(work / "staged" / clip.relative_to(P.out) / "hd/0103.png").convert("RGBA"))
    allowed_raw = np.asarray(raw_mask) > 0
    require(np.array_equal(base[~allowed_raw], composed[~allowed_raw]), "Raw pixels changed outside the cape polygon")
    old = read(work / "before" / clip.relative_to(P.out) / "selection.json")
    new = read(work / "staged" / clip.relative_to(P.out) / "selection.json")
    require(len(old["frames"]) == len(new["frames"]) == 5, "Action frame inventory changed")
    require([r for r in old["frames"] if r["slot"] != SLOT] == [r for r in new["frames"] if r["slot"] != SLOT],
            "A protected selection row changed")
    current = next(r for r in new["frames"] if r["slot"] == SLOT)
    require("action_redraw_v14_cape" in current and current["video_frame"].startswith("imagegen_flykick_cape:"),
            "Cape provenance metadata is missing")
    result = {"passed": True, "applied": applied, "slot": SLOT, "user_frame": 104,
        "edit_subject": "cape_motion", "version": cfg.get("version", "14_cape01"),
        "production_baseline_file_count": count, "unchanged_other_native_frames": 142,
        "frame105_unchanged": True, "other_selection_rows_unchanged": 4, "all_frozen_NPKs_unchanged": True,
        "native_changed_pixels": int(changed.sum()), "native_outside_region_changed_pixels": 0,
        "raw_outside_region_changed_pixels": 0, "explicit_protected_native_changed_pixels": 0,
        "hard_alpha": True, "connected_components": int(components), "native_sha256": report["native_sha256"],
        "only_changed_paths": list(report["artifacts"]) if applied else [], "packaged": False, "installed": False}
    write(work / ("apply_validation.json" if applied else "stage_validation.json"), result)
    return result


def apply(cfg, work, clip):
    validate(cfg, work, clip, False)
    for path in shared.targets(clip):
        shutil.copy2(work / "staged" / path.relative_to(P.out), path)
    return validate(cfg, work, clip, True)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true")
    group.add_argument("--validate", action="store_true")
    group.add_argument("--validate-applied", action="store_true")
    args = parser.parse_args()
    cfg, work, clip = settings()
    result = (apply(cfg, work, clip) if args.apply else validate(cfg, work, clip, args.validate_applied)
              if args.validate or args.validate_applied else stage(cfg, work, clip))
    print(__import__("json").dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
