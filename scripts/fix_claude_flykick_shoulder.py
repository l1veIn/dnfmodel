"""Stage/apply a generated shoulder/sleeve patch to user frame 104 only.

Keeps the existing pose calibration and locks every native pixel outside an
explicit raw-coordinate edit polygon. Frame 105 and all NPKs remain unchanged.
No generation, general final, packaging, installation, or game process control.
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

from fix_claude_flykick import (
    P, ROOT, GAME, DEFAULT_PALETTE, SIDE, UPSAMPLE, ORIGINALS,
    art, require, read, write, sha, project_path, world_hd, inventory,
)

CONFIG = ROOT / "design/claude_gunner/flykick_shoulder_repair.json"
SLOT = 103
FIXED_SCALE = 0.07627701979391338
FIXED_TRANSLATION = np.array([131.4943556474094, 261.5608706009297], dtype=np.float64)


def settings():
    cfg = read(CONFIG)
    require(cfg.get("slot", SLOT) == SLOT, "Only tool slot103/user frame104 may change")
    require(cfg.get("clip", "clip_103_107") == "clip_103_107", "Unexpected clip")
    work = project_path(cfg.get("work_dir", "output/validation/claude_flykick_shoulder_repair_2026-11-11"))
    require(work.is_relative_to((ROOT / "output/validation").resolve()), "Evidence must stay in output/validation")
    cfg["palette"] = cfg.get("palette", DEFAULT_PALETTE)
    calibration = cfg.get("calibration", {})
    require(abs(calibration.get("uniform_scale", FIXED_SCALE) - FIXED_SCALE) < 1e-12, "Changing body scale is not permitted")
    require(np.allclose(calibration.get("translation_world", FIXED_TRANSLATION), FIXED_TRANSLATION, rtol=0, atol=1e-8),
            "Changing body placement is not permitted")
    require(P.out == ROOT / "output/Claude_Gunner_v02" and P.frames == 143 and P.canvas == SIDE,
            "Unexpected Claude production configuration")
    return cfg, work, P.out / "clips/clip_103_107"


def targets(clip):
    return [P.out / "native_frames/0103.png", clip / "hd/0103.png", clip / "hdfit/0103.png", clip / "selection.json"]


def scope_check(work, artifacts=None):
    before = read(work / "production_before.json")
    packages = [p for p in before if Path(p).suffix.casefold() == ".npk"]
    current = inventory(packages)
    expected = {**before, **(artifacts or {})}
    differences = [p for p in sorted(set(current) | set(expected)) if current.get(p) != expected.get(p)]
    require(not differences, "Unexpected production changes: " + ", ".join(differences[:8]))
    return len(before)


def snapshot(cfg, work, clip):
    work.mkdir(parents=True, exist_ok=True)
    if (work / "production_before.json").exists():
        scope_check(work)
        return
    packages = sorted((ROOT / "output").rglob("A_Claude_FGunner*.NPK")) + sorted(GAME.glob("A_Claude_FGunner*.NPK"))
    before = inventory([str(p.resolve()) for p in packages])
    if cfg.get("base_native"):
        require(sha(project_path(cfg["base_native"])) == sha(P.out / "native_frames/0103.png"),
                "Configured base_native is not the current reviewed frame")
    for path in targets(clip):
        require(path.exists(), "Expected reviewed target is missing: " + str(path))
        backup = work / "before" / path.relative_to(P.out)
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
    write(work / "production_before.json", before)


def inputs(cfg, work):
    paths = {CONFIG.resolve(), project_path(cfg["raw"]), project_path(cfg["base_raw"]),
             project_path(cfg["palette"]), work / "before/native_frames/0103.png"}
    for key in ("prompt", "prompts"):
        value = cfg.get(key, [])
        for item in ([value] if isinstance(value, str) else value):
            paths.add(project_path(item))
    return {str(p.resolve()): sha(p) for p in sorted(paths)}


def polygon_mask(size, polygon):
    points = np.asarray(polygon, np.float64)
    require(points.ndim == 2 and points.shape[1] == 2 and len(points) >= 3 and np.isfinite(points).all(),
            "region must be a raw-coordinate polygon with at least three [x,y] points")
    require((points >= 0).all() and (points[:, 0] < size[0]).all() and (points[:, 1] < size[1]).all(),
            "Edit polygon lies outside base_raw")
    result = Image.new("L", size)
    ImageDraw.Draw(result).polygon([tuple(p) for p in points], fill=255)
    mask = np.asarray(result) > 0
    require(mask.any() and int(mask.sum()) < size[0] * size[1] / 4,
            "The shoulder edit region must be nonempty and smaller than one quarter of the source canvas")
    return result


def region_union(size, regions):
    """Rasterize named polygon or half-open box protection definitions."""
    result = Image.new("L", size)
    draw = ImageDraw.Draw(result)
    for region in regions or []:
        if isinstance(region, dict) and "box" in region:
            box = np.asarray(region["box"], np.float64)
            require(box.shape == (4,) and np.isfinite(box).all(), "Invalid protected box")
            require(0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1],
                    "Protected box lies outside its coordinate canvas")
            # Boxes are [x0,y0,x1,y1), matching image crop conventions.
            draw.rectangle((int(np.floor(box[0])), int(np.floor(box[1])),
                            int(np.ceil(box[2])) - 1, int(np.ceil(box[3])) - 1), fill=255)
        else:
            points = np.asarray(region.get("polygon") if isinstance(region, dict) else region, np.float64)
            require(points.ndim == 2 and points.shape[1] == 2 and len(points) >= 3 and np.isfinite(points).all(),
                    "Protected region must be a box or polygon")
            require((points >= 0).all() and (points[:, 0] < size[0]).all() and (points[:, 1] < size[1]).all(),
                    "Protected polygon lies outside its coordinate canvas")
            draw.polygon([tuple(p) for p in points], fill=255)
    return result


def edit_masks(cfg, raw_size):
    broad = polygon_mask(raw_size, cfg["region"])
    protected_raw = region_union(raw_size, cfg.get("protected_regions"))
    raw_allowed = (np.asarray(broad) > 0) & ~(np.asarray(protected_raw) > 0)
    require(raw_allowed.any(), "Raw protection removes the entire edit region")
    allowed_image = Image.fromarray(raw_allowed.astype(np.uint8) * 255)
    protected_native = region_union((SIDE, SIDE),
        cfg.get("native_protected_regions", cfg.get("protected_native_regions", [])))
    native_allowed = native_mask(allowed_image)
    native_protected = native_mask(protected_raw) | (np.asarray(protected_native) > 0)
    native_allowed &= ~native_protected
    require(native_allowed.any(), "Native protection removes the entire edit region")
    return allowed_image, native_allowed, protected_raw, native_protected


def premultiplied_transform(image, size, matrix):
    source = np.asarray(image.convert("RGBA"), np.float32) / 255
    source[..., :3] *= source[..., 3:]
    channels = [np.asarray(Image.fromarray(source[..., c], "F").transform(size, Image.Transform.AFFINE,
                matrix, Image.Resampling.BICUBIC, fillcolor=0), np.float32) for c in range(4)]
    result = np.clip(np.stack(channels, axis=2), 0, 1)
    result[..., :3] = np.clip(result[..., :3] / np.maximum(result[..., 3:], 1e-6), 0, 1)
    result[result[..., 3] <= 1e-6] = 0
    return Image.fromarray(np.rint(result * 255).astype(np.uint8), "RGBA")


def aligned_raw(cfg, new, base):
    anchors = cfg.get("align_anchors") or []
    if not anchors:
        require(new.size == base.size, "Raw canvases differ; supply at least three align_anchors")
        return new.copy(), {"uniform_scale": 1.0, "translation_raw": [0, 0], "rotation_degrees": 0,
                            "max_anchor_error_raw_px": 0.0, "anchors": []}
    require(len(anchors) >= 3, "At least three alignment anchors are required")
    raw = np.asarray([a["raw"] for a in anchors], np.float64)
    target = np.asarray([a["base"] for a in anchors], np.float64)
    require(raw.shape == target.shape == (len(anchors), 2) and np.isfinite(raw).all() and np.isfinite(target).all(),
            "Invalid alignment anchor coordinates")
    centered = raw - raw.mean(axis=0)
    denominator = float(np.sum(centered ** 2))
    require(denominator > 0, "Alignment anchors are degenerate")
    scale = float(np.sum(centered * (target - target.mean(axis=0))) / denominator)
    require(scale > 0, "Alignment scale must be positive")
    translation = target.mean(axis=0) - scale * raw.mean(axis=0)
    mapped = scale * raw + translation
    errors = np.linalg.norm(mapped - target, axis=1)
    require(float(errors.max()) <= float(cfg.get("max_alignment_error_raw_px", 12)), "New edit drift exceeds alignment tolerance")
    inverse = (1 / scale, 0, -translation[0] / scale, 0, 1 / scale, -translation[1] / scale)
    return premultiplied_transform(new, base.size, inverse), {
        "uniform_scale": scale, "translation_raw": translation.tolist(), "rotation_degrees": 0,
        "max_anchor_error_raw_px": float(errors.max()),
        "anchors": [{"raw": a["raw"], "base": a["base"], "mapped": mapped[i].tolist(), "error_raw_px": float(errors[i])}
                    for i, a in enumerate(anchors)],
    }


def native_mask(raw_mask):
    # Map exactly the same old source-coordinate region to the unchanged world
    # transform. Include every native sample touched by its resampling footprint.
    if raw_mask.getbbox() is None:
        return np.zeros((SIDE, SIDE), dtype=bool)
    mask_rgba = Image.new("RGBA", raw_mask.size, (255, 255, 255, 0))
    mask_rgba.putalpha(raw_mask)
    fitted = world_hd(mask_rgba, FIXED_SCALE, FIXED_TRANSLATION)
    return np.asarray(fitted.getchannel("A").resize((SIDE, SIDE), Image.Resampling.BOX)) > 0


def composite_raw(cfg, base, edited, mask):
    source, replacement = np.asarray(base).copy(), np.asarray(edited)
    allowed = np.asarray(mask) > 0
    feather = float(cfg.get("feather_raw_px", 0))
    require(0 <= feather <= 40, "feather_raw_px must be between 0 and 40")
    if feather:
        weight = np.minimum(ndimage.distance_transform_edt(allowed) / feather, 1.0)[..., None]
        a = source.astype(np.float32) / 255
        b = replacement.astype(np.float32) / 255
        a[..., :3] *= a[..., 3:]
        b[..., :3] *= b[..., 3:]
        result = a * (1 - weight) + b * weight
        result[..., :3] /= np.maximum(result[..., 3:], 1e-6)
        result = np.clip(np.rint(result * 255), 0, 255).astype(np.uint8)
        result[~allowed] = source[~allowed]
    else:
        result = np.where(allowed[..., None], replacement, source).astype(np.uint8)
    require(np.array_equal(result[~allowed], source[~allowed]), "Raw pixels outside edit polygon changed")
    return Image.fromarray(result, "RGBA")


def evidence(work, before, after, allowed, base_raw, new_raw, mask, protected_raw, protected_native):
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
    crop = (125, 250, 265, 345)
    originals = Image.open(ORIGINALS / "original_0103.png").convert("RGBA")
    board = Image.new("RGB", (560 * 3, 430), (49, 56, 70))
    d = ImageDraw.Draw(board)
    for col, (label, image) in enumerate((("原版姿势", originals), ("肩袖修正前", before), ("肩袖局部修正", after))):
        thumb = image.crop(crop).resize((560, 380), Image.Resampling.NEAREST)
        board.paste(thumb, (col * 560, 45), thumb)
        d.text((col * 560 + 10, 12), label, font=font, fill="white")
    board.save(work / "comparison.png")
    box = Image.fromarray(allowed.astype(np.uint8) * 255).getbbox()
    close_box = (box[0] - 6, box[1] - 6, box[2] + 6, box[3] + 6)
    panel_size = ((close_box[2] - close_box[0]) * 12, (close_box[3] - close_box[1]) * 12)
    close = Image.new("RGB", (panel_size[0] * 2, panel_size[1] + 42), (49, 56, 70))
    for col, image in enumerate((before, after)):
        thumb = image.crop(close_box).resize(panel_size, Image.Resampling.NEAREST)
        close.paste(thumb, (col * panel_size[0], 42), thumb)
        ImageDraw.Draw(close).text((col * panel_size[0] + 8, 10), "Before" if col == 0 else "After", font=font, fill="white")
    close.save(work / "shoulder_closeup.png")
    diff = np.any(np.asarray(before) != np.asarray(after), axis=2)
    Image.fromarray(allowed.astype(np.uint8) * 255).save(work / "allowed_native_mask.png")
    Image.fromarray(diff.astype(np.uint8) * 255).save(work / "difference_mask.png")
    overlay = np.asarray(after).copy()
    overlay[diff] = [255, 60, 80, 255]
    Image.fromarray(overlay).save(work / "difference_overlay.png")
    mask.save(work / "allowed_raw_mask.png")
    protected_raw.save(work / "protected_raw_mask.png")
    Image.fromarray(protected_native.astype(np.uint8) * 255).save(work / "protected_native_mask.png")
    raw_box = mask.getbbox()
    raw_crop = (max(0, raw_box[0] - 25), max(0, raw_box[1] - 25), min(base_raw.width, raw_box[2] + 25), min(base_raw.height, raw_box[3] + 25))
    raw_panels = []
    for image in (base_raw, new_raw):
        piece = image.crop(raw_crop)
        piece.thumbnail((650, 600), Image.Resampling.LANCZOS)
        raw_panels.append(piece)
    raw_board = Image.new("RGB", (1300, 650), (49, 56, 70))
    for col, image in enumerate(raw_panels):
        raw_board.paste(image, (col * 650, 40), image)
        ImageDraw.Draw(raw_board).text((col * 650 + 10, 10), "Base raw" if col == 0 else "Local composite raw", font=font, fill="white")
    raw_board.save(work / "raw_closeup.png")


def stage(cfg, work, clip):
    snapshot(cfg, work, clip)
    frozen_inputs = inputs(cfg, work)
    base_raw = Image.open(project_path(cfg["base_raw"])).convert("RGBA")
    generated = Image.open(project_path(cfg["raw"])).convert("RGBA")
    aligned, alignment = aligned_raw(cfg, generated, base_raw)
    region, allowed, protected_raw, protected_native = edit_masks(cfg, base_raw.size)
    raw = composite_raw(cfg, base_raw, aligned, region)
    fitted = world_hd(raw, FIXED_SCALE, FIXED_TRANSLATION)
    color, alpha = art.downscale(fitted, (SIDE, SIDE))
    rendered = art.finish(art.sharpen(art.grade(color)), alpha, Image.open(project_path(cfg["palette"])))
    before = Image.open(work / "before/native_frames/0103.png").convert("RGBA")
    require(allowed.any(), "Mapped native edit region is empty")
    before_pixels = np.asarray(before)
    result = np.where(allowed[..., None], np.asarray(rendered), before_pixels).astype(np.uint8)
    require(np.array_equal(result[~allowed], before_pixels[~allowed]), "Locked native pixels changed")
    after = Image.fromarray(result, "RGBA")
    staged = work / "staged"
    for path, image in ((targets(clip)[0], after), (targets(clip)[1], raw), (targets(clip)[2], fitted)):
        destination = staged / path.relative_to(P.out)
        destination.parent.mkdir(parents=True, exist_ok=True)
        image.save(destination)
    selection = read(work / "before" / clip.relative_to(P.out) / "selection.json")
    row = next(r for r in selection["frames"] if r["slot"] == SLOT)
    previous = copy.deepcopy(row)
    revision = {"native_is_authoritative": True, "config": str(CONFIG.relative_to(ROOT)),
                "source": cfg["raw"], "base_source": cfg["base_raw"], "region_raw": cfg["region"],
                "protected_regions_raw": cfg.get("protected_regions", []),
                "protected_regions_native": cfg.get("native_protected_regions", cfg.get("protected_native_regions", [])),
                "raw_alignment": alignment, "calibration": {"uniform_scale": FIXED_SCALE,
                    "translation_world": FIXED_TRANSLATION.tolist(), "rotation_degrees": 0},
                "raw_outside_region_locked": True, "native_outside_region_locked": True,
                "previous_source": previous.get("video_frame"), "previous_native_sha256": sha(work / "before/native_frames/0103.png")}
    row.update(video_frame="imagegen_flykick_shoulder:" + str(cfg.get("version", "v1")) + ":103",
               hands=[], score=None, native_is_authoritative=True, action_redraw_v12_shoulder=revision)
    selection.setdefault("action_repair_source", {})["native_is_authoritative"] = True
    selection["action_repair_source"]["shoulder_local_revision"] = revision
    write(staged / clip.relative_to(P.out) / "selection.json", selection)
    evidence(work, before, after, allowed, base_raw, raw, region, protected_raw, protected_native)
    require(inputs(cfg, work) == frozen_inputs, "Inputs changed while rendering")
    scope_check(work)
    report = {"passed": True, "slot": SLOT, "user_frame": 104, "mode": "builtin_image_gen_local_edit",
              "inputs": frozen_inputs, "region_raw": cfg["region"], "raw_size": base_raw.size,
              "protected_regions_raw": cfg.get("protected_regions", []),
              "protected_regions_native": cfg.get("native_protected_regions", cfg.get("protected_native_regions", [])),
              "raw_alignment": alignment, "calibration": revision["calibration"],
              "artifacts": {str(p.resolve()): sha(staged / p.relative_to(P.out)) for p in targets(clip)},
              "native_sha256": {"103": sha(staged / "native_frames/0103.png")},
              "native_allowed_pixels": int(allowed.sum()), "native_bbox": after.getbbox(),
              "native_changed_pixels": int(np.any(result != before_pixels, axis=2).sum()),
              "native_outside_region_changed_pixels": 0, "packaged": False, "installed": False}
    write(work / "stage_report.json", report)
    return validate(cfg, work, clip, False)


def validate(cfg, work, clip, applied):
    report = read(work / "stage_report.json")
    require(report["inputs"] == inputs(cfg, work), "Staged edit inputs changed")
    require(set(report["artifacts"]) == {str(p.resolve()) for p in targets(clip)}, "Unexpected publication targets")
    for path, digest in report["artifacts"].items():
        require(sha(work / "staged" / Path(path).relative_to(P.out)) == digest, "Staged artifact changed")
    count = scope_check(work, report["artifacts"] if applied else None)
    before = np.asarray(Image.open(work / "before/native_frames/0103.png").convert("RGBA"))
    after = np.asarray(Image.open(work / "staged/native_frames/0103.png").convert("RGBA"))
    allowed = np.asarray(Image.open(work / "allowed_native_mask.png")) > 0
    raw_allowed_image, expected_allowed, protected_raw, protected_native = edit_masks(cfg, tuple(report["raw_size"]))
    require(np.array_equal(allowed, expected_allowed), "Allowed-region evidence changed")
    differences = np.any(before != after, axis=2)
    outside = int((differences & ~allowed).sum())
    require(outside == 0, "Protected native pixels changed outside the shoulder polygon")
    require(not differences[protected_native].any(), "Explicit protected native pixels changed")
    require(int(differences.sum()) > 0, "The edited shoulder produced no native change")
    require(after.shape == (SIDE, SIDE, 4) and set(np.unique(after[..., 3])) <= {0, 255}, "Invalid native dimensions/alpha")
    labels, components = ndimage.label(after[..., 3] > 128, np.ones((3, 3)))
    require(components == 1, "Edited native has disconnected pieces/noise: " + str(np.bincount(labels.ravel())[1:].tolist()))
    base_raw = np.asarray(Image.open(project_path(cfg["base_raw"])).convert("RGBA"))
    composed_raw = np.asarray(Image.open(work / "staged" / clip.relative_to(P.out) / "hd/0103.png").convert("RGBA"))
    raw_allowed = np.asarray(raw_allowed_image) > 0
    require(np.array_equal(base_raw[~raw_allowed], composed_raw[~raw_allowed]), "Raw outside edit region is not locked")
    old = read(work / "before" / clip.relative_to(P.out) / "selection.json")
    new = read(work / "staged" / clip.relative_to(P.out) / "selection.json")
    require(len(old["frames"]) == len(new["frames"]) == 5, "Clip frame inventory changed")
    require([r for r in old["frames"] if r["slot"] != SLOT] == [r for r in new["frames"] if r["slot"] != SLOT],
            "A protected selection row changed")
    result = {"passed": True, "applied": applied, "slot": SLOT, "user_frame": 104,
              "production_baseline_file_count": count, "unchanged_other_native_frames": 142,
              "frame105_unchanged": True, "other_selection_rows_unchanged": 4,
              "all_frozen_NPKs_unchanged": True, "native_changed_pixels": int(differences.sum()),
              "native_outside_region_changed_pixels": outside, "raw_outside_region_changed_pixels": 0,
              "explicit_protected_native_changed_pixels": int(differences[protected_native].sum()),
              "hard_alpha": True, "connected_components": int(components),
              "native_sha256": report["native_sha256"], "only_changed_paths": list(report["artifacts"]) if applied else [],
              "packaged": False, "installed": False}
    write(work / ("apply_validation.json" if applied else "stage_validation.json"), result)
    return result


def apply(cfg, work, clip):
    validate(cfg, work, clip, False)
    for path in targets(clip):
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
