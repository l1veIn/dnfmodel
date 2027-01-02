"""Stage a two-frame slide with one fixed body; publish only with --apply.

Fill design/claude_gunner/slide_repair.json after reviewing the new transparent
sheet. Default stages a versioned candidate, --snapshot captures the baseline,
--validate checks that candidate, and --apply publishes the reviewed files.
Native frames are authoritative: a later global final would discard the mask
recipe. This tool never builds an NPK, installs a patch, or starts the game.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from fix_claude_alignment import P, ROOT, art, render_hd

CONFIG = ROOT / "design/claude_gunner/slide_repair.json"
SLOTS = (82, 83)
CLIP = P.out / "clips/clip_082_083"
PALETTE = ROOT / "output/validation/claude_idle_feet_fix/palette_original.png"
GAME = Path("C:/WeGameApps/地下城与勇士：创新世纪/ImagePacks2")
SOURCE = ROOT / "materials/female_gunner/reference_composite/frames"
SIDE = 500


def read(path):
    return json.loads(Path(path).read_text("utf-8"))


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", "utf-8")


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def rgba(path):
    with Image.open(path) as image:
        return image.convert("RGBA")


def settings():
    cfg = read(CONFIG)
    work = (ROOT / cfg["work_dir"]).resolve()
    validation = (ROOT / "output/validation").resolve()
    if not work.is_relative_to(validation) or work == validation:
        raise ValueError("work_dir must be a version folder inside output/validation")
    if P.canvas != SIDE or P.frames != 143 or P.out != ROOT / "output/Claude_Gunner_v02":
        raise ValueError("Unexpected Claude character configuration; review the target first")
    if not cfg.get("version") or not cfg["version"].replace("_", "").isalnum():
        raise ValueError("Supply a version consisting of letters, digits and underscores")
    return cfg, work


def targets():
    return [P.out / f"native_frames/{slot:04d}.png" for slot in SLOTS] + [
        CLIP / f"hd/{slot:04d}.png" for slot in SLOTS] + [CLIP / "selection.json"]


def inventory():
    native = sorted((P.out / "native_frames").glob("*.png"))
    if {p.name for p in native} != {f"{i:04d}.png" for i in range(143)}:
        raise ValueError("Expected exactly the existing 143 native frames")
    clips = sorted(p for p in (P.out / "clips").rglob("*") if p.is_file())
    packages = sorted((ROOT / "output").rglob("A_Claude_FGunner*.NPK"))
    if GAME.exists():
        packages += sorted(GAME.glob("A_Claude_FGunner*.NPK"))
    definitions = [P.run / "patch.json", P.run / "clips.json", P.run / "pose_sheets.json"]
    paths = native + clips + packages + definitions
    return {str(p.resolve()): sha(p) for p in paths}


def scope_check(work, changed=None):
    baseline = read(work / "scope_before.json")["files"]
    expected = {**baseline, **(changed or {})}
    current = inventory()
    differences = [p for p in sorted(set(expected) | set(current)) if expected.get(p) != current.get(p)]
    if differences:
        raise ValueError("Scope/input changed; stop and review: " + ", ".join(differences[:8]))
    return len(current)


def snapshot(work):
    work.mkdir(parents=True, exist_ok=True)
    if (work / "scope_before.json").exists():
        scope_check(work)
        return
    files = inventory()
    for path in targets():
        destination = work / "before" / path.relative_to(P.out)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    (work / "original").mkdir(exist_ok=True)
    for slot in SLOTS:
        shutil.copy2(SOURCE / f"{slot:04d}.png", work / f"original/{slot:04d}.png")
    if inventory() != files:
        raise ValueError("Inputs changed while taking snapshot; use a fresh version folder")
    write(work / "scope_before.json", {"files": files, "slots": list(SLOTS),
                                      "note": "All 143 natives, all clip files, Claude NPKs and definitions"})


def region_mask(regions):
    image = Image.new("1", (SIDE, SIDE))
    draw = ImageDraw.Draw(image)
    for region in regions:
        if "box" in region:
            x0, y0, x1, y1 = region["box"]
            if not (0 <= x0 < x1 <= SIDE and 0 <= y0 < y1 <= SIDE):
                raise ValueError("Mask boxes use native [x0,y0,x1,y1), within 500x500")
            draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=1)
        elif "polygon" in region:
            points = region["polygon"]
            if len(points) < 3 or any(not (0 <= x < SIDE and 0 <= y < SIDE) for x, y in points):
                raise ValueError("Mask polygons need at least three native points within 500x500")
            draw.polygon([tuple(point) for point in points], fill=1)
        else:
            raise ValueError("Each mask region needs a box or polygon")
    return np.asarray(image, dtype=bool)


def mask_recipe(cfg, base, candidate, palette):
    allowed_regions, protected_regions = cfg["allowed_regions"], cfg["protected_regions"]
    if not allowed_regions or any(r.get("name") not in {"hair_ends", "sleeve_cloth", "hem"} for r in allowed_regions):
        raise ValueError("Only named hair_ends, sleeve_cloth and hem regions may vary")
    if not {"face", "hair_roots", "torso", "hands", "boots"} <= {r.get("name") for r in protected_regions}:
        raise ValueError("Explicit face, hair_roots, torso, hands and boots protection is required")
    allowed, protected = region_mask(allowed_regions), region_mask(protected_regions)
    if np.any(allowed & protected):
        raise ValueError("Allowed motion intersects an explicitly protected region")
    radius = cfg.get("boundary_guard_px", 1)
    if not isinstance(radius, int) or radius < 1:
        raise ValueError("boundary_guard_px must be at least one native pixel")
    collar = ndimage.binary_dilation(allowed, iterations=radius) ^ ndimage.binary_erosion(allowed, iterations=radius)
    a, b = np.asarray(base), np.asarray(candidate)
    visible = collar & ((a[..., 3] > 0) | (b[..., 3] > 0))
    # The two drawings need not match at a join. Report the seam for visual QA;
    # the fixed body is enforced separately by the strict outside-mask guard.
    bad = visible & ((a[..., 3] != 255) | (b[..., 3] != 255) | np.any(a != b, axis=2))
    feather = cfg.get("feather_px", 2)
    if not isinstance(feather, (int, float)) or not 0 <= feather <= 4:
        raise ValueError("feather_px must be between 0 and 4 native pixels")
    weight = np.clip(ndimage.distance_transform_edt(allowed) / feather, 0, 1) if feather else allowed.astype(float)
    alpha_a, alpha_b = a[..., 3:] / 255.0, b[..., 3:] / 255.0
    w = weight[..., None]
    alpha = alpha_a * (1 - w) + alpha_b * w
    color = (a[..., :3] * alpha_a * (1 - w) + b[..., :3] * alpha_b * w) / np.maximum(alpha, 1e-8)
    quantized = Image.fromarray(np.clip(color, 0, 255).astype(np.uint8)).quantize(palette=palette, dither=Image.Dither.NONE).convert("RGB")
    result = a.copy()
    mixed = np.dstack((np.asarray(quantized), (alpha[..., 0] >= .5).astype(np.uint8) * 255))
    mixed[mixed[..., 3] == 0] = 0
    result[allowed] = mixed[allowed]
    changed = np.any(result != a, axis=2)
    if not np.any(changed):
        raise ValueError("The two frames are identical; supply real allowed cloth/hair movement")
    metrics = {"changed_pixels": int(changed.sum()), "outside_allowed_changed_pixels": int((changed & ~allowed).sum()),
               "protected_changed_pixels": int((changed & protected).sum()), "protected_max_rgba_difference": 0,
               "fixed_body_changed_pixels": int((changed & ~allowed).sum()), "visible_seam_pixels": int(visible.sum()),
               "seam_difference_pixels": int(bad.sum()), "allowed_pixels": int(allowed.sum()),
               "seam_max_rgba_difference": int(np.abs(a.astype(np.int16) - b.astype(np.int16))[visible].max()) if visible.any() else 0,
               "feather_px_inside_allowed_only": feather,
               "regions": {name: int((changed & region_mask([r for r in allowed_regions if r["name"] == name])).sum())
                           for name in {r["name"] for r in allowed_regions}}}
    return Image.fromarray(result), allowed, protected, changed, metrics


def anchor_checks(cfg, cells, origin, native_size):
    anchors = cfg["anchors"]
    if len(anchors) < 2:
        raise ValueError("Supply at least head and leading-boot anchors against the original pose")
    results = []
    for anchor in anchors:
        slot = anchor.get("source_slot", 82)
        if slot not in SLOTS:
            raise ValueError("Anchor source_slot must be 82 or 83")
        point, goal = np.asarray(anchor["cell_point"], float), np.asarray(anchor["source_point"], float)
        found = np.asarray(origin) + point * np.asarray(native_size) / cells[0].width
        error = float(np.linalg.norm(found - goal))
        if error > anchor.get("max_error_px", 2):
            raise ValueError(f"{anchor['name']} misses original pose anchor by {error:.2f}px; recalibrate artwork")
        results.append({**anchor, "found": found.tolist(), "error_px": error})
    return results


def evidence(cfg, work, worlds, allowed, protected, changed):
    crop, zoom = tuple(cfg.get("preview_crop", [100, 180, 400, 350])), cfg.get("preview_zoom", 3)
    width, height = (crop[2] - crop[0]) * zoom, (crop[3] - crop[1]) * zoom
    board = Image.new("RGB", (width * 2, (height + 25) * 3), (58, 65, 80))
    draw = ImageDraw.Draw(board)
    animations = []
    for col, slot in enumerate(SLOTS):
        for row, (label, image) in enumerate((("original", rgba(work / f"original/{slot:04d}.png")),
                                             ("before", rgba(work / f"before/native_frames/{slot:04d}.png")),
                                             ("staged", worlds[col]))):
            part = image.crop(crop).resize((width, height), Image.Resampling.NEAREST)
            xy = (col * width, row * (height + 25) + 25)
            board.paste(part, xy, part)
            draw.text((xy[0] + 5, xy[1] - 20), f"{slot + 1} {label}", fill="white")
        animation = Image.new("RGBA", worlds[col].size, (58, 65, 80, 255))
        animation.alpha_composite(worlds[col])
        animations.append(animation.crop(crop).resize((width, height), Image.Resampling.NEAREST).convert("RGB"))
    board.save(work / "comparison.png")
    animations[0].save(work / "staged.gif", save_all=True, append_images=animations[1:],
                       duration=cfg.get("gif_duration_ms", 120), loop=0)
    overlay = np.zeros((SIDE, SIDE, 4), np.uint8)
    overlay[allowed] = (40, 220, 80, 100)
    overlay[protected] = (240, 70, 60, 100)
    Image.alpha_composite(worlds[0], Image.fromarray(overlay)).save(work / "mask_overlay.png")
    delta = np.zeros((SIDE, SIDE, 4), np.uint8)
    delta[changed] = (255, 200, 20, 255)
    Image.fromarray(delta).save(work / "frame_difference.png")


def input_hashes(cfg):
    paths = [CONFIG, Path(__file__).resolve(), ROOT / cfg["raw"], PALETTE]
    paths += [SOURCE / f"{slot:04d}.png" for slot in SLOTS]
    return {str(path.resolve()): sha(path) for path in paths}


def stage(cfg, work):
    if not cfg.get("raw") or not cfg.get("cell_boxes") or not cfg.get("native_size") or not cfg.get("origin"):
        raise ValueError("Fill raw, two cell_boxes, native_size and origin after reviewing generated artwork")
    raw = rgba(ROOT / cfg["raw"])
    if cfg.get("raw_size") and list(raw.size) != cfg["raw_size"]:
        raise ValueError("Generated sheet dimensions changed; review crop coordinates")
    if np.asarray(raw)[..., 3].min() != 0:
        raise ValueError("Expected a transparent sheet; no automatic matting is performed")
    pixels = np.asarray(raw).copy()
    alpha_floor = cfg.get("alpha_floor", 0)
    if not isinstance(alpha_floor, int) or not 0 <= alpha_floor < 128:
        raise ValueError("alpha_floor must be an integer between 0 and 127")
    noise = (pixels[..., 3] > 0) & (pixels[..., 3] <= alpha_floor)
    pixels[pixels[..., 3] <= alpha_floor] = 0
    raw = Image.fromarray(pixels)
    if len(cfg["cell_boxes"]) != 2:
        raise ValueError("Exactly two square cell_boxes are required")
    cells = [raw.crop(tuple(box)) for box in cfg["cell_boxes"]]
    if cells[0].size != cells[1].size or cells[0].width != cells[0].height or cells[0].width <= 0:
        raise ValueError("Crop cells must have the same square canvas; padding may be included")
    size, origin = cfg["native_size"], cfg["origin"]
    size = [size, size] if isinstance(size, int) else size
    if len(size) != 2 or any(not isinstance(v, int) or v <= 0 for v in size) or len(origin) != 2 or any(not isinstance(v, int) for v in origin):
        raise ValueError("native_size [width,height] and origin must use integer native pixels")
    anchors = anchor_checks(cfg, cells, origin, size)
    snapshot(work)
    inputs = input_hashes(cfg)
    selection = read(work / "before/clips/clip_082_083/selection.json")
    if {row["slot"] for row in selection["frames"]} != set(SLOTS):
        raise ValueError("Slide selection must contain only slots 82 and 83")
    palette = Image.open(PALETTE).copy()
    scale = size[1] / selection["window"][2]
    anchor = art.placement(selection["window"], scale)
    rows = []
    for slot in SLOTS:
        row = copy.deepcopy(next(r for r in selection["frames"] if r["slot"] == slot))
        row.update(scale=scale, offset=[origin[0] - anchor[0], origin[1] - anchor[1]], track=[0, 0], hands=[])
        row["offset_before_ground"] = row["offset"].copy()
        rows.append(row)
    rendered = []
    for cell in cells:
        color, alpha = art.downscale(cell, tuple(size))
        sprite = art.finish(art.sharpen(art.grade(color)), alpha, palette)
        world = Image.new("RGBA", (SIDE, SIDE))
        world.paste(sprite, tuple(origin))
        rendered.append(world)
    second, allowed, protected, changed, metrics = mask_recipe(cfg, *rendered, palette)
    worlds = [rendered[0], second]
    staged = work / "staged"
    for sub in ("native_frames", "clips/clip_082_083/hd"):
        (staged / sub).mkdir(parents=True, exist_ok=True)
    artifacts = {}
    for n, slot in enumerate(SLOTS):
        native = staged / f"native_frames/{slot:04d}.png"
        hd = staged / f"clips/clip_082_083/hd/{slot:04d}.png"
        worlds[n].save(native)
        cells[n].save(hd)
        artifacts[str((P.out / f"native_frames/{slot:04d}.png").resolve())] = sha(native)
        artifacts[str((CLIP / f"hd/{slot:04d}.png").resolve())] = sha(hd)
        rows[n].update(video_frame=f"imagegen_slide_{cfg['version']}:{n}",
                       native_size=size, origin=origin,
                       render_pipeline="rectangular downscale -> grade -> sharpen -> finish frozen palette; native mask composite is authoritative; scale is height-only legacy metadata",
                       **{f"action_redraw_v{cfg['version']}": {"native_is_authoritative": True, "base_cell": 0,
                           "motion_cell": n, "allowed_regions": cfg["allowed_regions"] if n else []}})
    selection["frames"] = rows
    selection["sheet"] = f"imagegen_slide_{cfg['version']}"
    selection["base_scale"] = scale
    selection["native_size"] = size
    selection["origin"] = origin
    selection["action_repair_source"] = {"native_is_authoritative": True, "config": str(CONFIG.relative_to(ROOT)),
        "recipe": "Frame 82 is the calibrated base; frame 83 copies only allowed regions from cell 1 over that same base",
        "frozen_palette": str(PALETTE.relative_to(ROOT)), "warning": "Do not rerun final; HD cells retain original generated provenance"}
    selection_path = staged / "clips/clip_082_083/selection.json"
    write(selection_path, selection)
    artifacts[str((CLIP / "selection.json").resolve())] = sha(selection_path)
    evidence(cfg, work, worlds, allowed, protected, changed)
    frame_metrics = [{"slot": slot, "source_bbox": rgba(work / f"original/{slot:04d}.png").getbbox(),
                      "new_bbox": world.getbbox()} for slot, world in zip(SLOTS, worlds)]
    scope_check(work)
    if input_hashes(cfg) != inputs:
        raise ValueError("Stage inputs changed while rendering; stage again before review")
    write(work / "stage_report.json", {"version": cfg["version"], "inputs": inputs, "artifacts": artifacts,
          "anchors": anchors, "frames": frame_metrics, "locked_region_difference": metrics,
          "alpha_floor": alpha_floor, "low_alpha_noise_pixels_removed": int(noise.sum()),
          "packaged": False, "installed": False})
    return validate(cfg, work)


def validate(cfg, work, applied=False):
    report = read(work / "stage_report.json")
    if input_hashes(cfg) != report["inputs"]:
        raise ValueError("Staged input hashes changed; restage and review")
    if set(report["artifacts"]) != {str(p.resolve()) for p in targets()}:
        raise ValueError("Staged publication scope must be exactly two natives, two HDs and one selection")
    for path, digest in report["artifacts"].items():
        staged = work / "staged" / Path(path).relative_to(P.out)
        if sha(staged) != digest:
            raise ValueError(f"Reviewed staged artifact changed: {staged}")
    worlds = [rgba(work / f"staged/native_frames/{slot:04d}.png") for slot in SLOTS]
    if any(world.size != (SIDE, SIDE) or not set(np.unique(np.asarray(world)[..., 3])) <= {0, 255} for world in worlds):
        raise ValueError("Native frames must be 500x500 with hard alpha")
    allowed, protected = region_mask(cfg["allowed_regions"]), region_mask(cfg["protected_regions"])
    difference = np.any(np.asarray(worlds[0]) != np.asarray(worlds[1]), axis=2)
    if not difference.any() or np.any(difference & (~allowed | protected)):
        raise ValueError("Fixed body changed or permitted animation is absent")
    count = scope_check(work, report["artifacts"] if applied else None)
    return {"passed": True, "applied": applied, "slots": list(SLOTS), "protected_files_checked": count,
            "fixed_body_changed_pixels": 0, "protected_changed_pixels": 0,
            "animated_pixels": int(difference.sum()), "packaged": False, "installed": False}


def apply(cfg, work):
    if (work / "apply_report.json").exists():
        return validate(cfg, work, applied=True)
    validate(cfg, work)
    baseline = read(work / "scope_before.json")["files"]
    replaced = []
    try:
        for target in targets():
            if sha(target) != baseline[str(target.resolve())]:
                raise ValueError(f"Publication target changed concurrently: {target}")
            source = work / "staged" / target.relative_to(P.out)
            temporary = target.with_suffix(target.suffix + ".slide.tmp")
            shutil.copyfile(source, temporary)
            temporary.replace(target)
            replaced.append(target)
        result = validate(cfg, work, applied=True)
    except Exception:
        for target in replaced:
            shutil.copy2(work / "before" / target.relative_to(P.out), target)
        raise
    write(work / "apply_report.json", result)
    return result


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--snapshot", action="store_true")
    modes.add_argument("--validate", action="store_true")
    modes.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    config, folder = settings()
    if args.snapshot:
        snapshot(folder)
        result = {"snapshot": str(folder), "scope_unchanged": True}
    elif args.apply:
        result = apply(config, folder)
    elif args.validate:
        result = validate(config, folder, applied=(folder / "apply_report.json").exists())
    else:
        result = stage(config, folder)
    print(json.dumps(result, ensure_ascii=False, indent=2))
