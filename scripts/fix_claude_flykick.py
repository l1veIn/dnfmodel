"""Stage/apply only user frames 104/105 using measured source-pose anchors.

Generated pixels are fitted by one uniform scale and translation, never by
stretching a skirt bounding box. Native frames are authoritative. This script
does not generate art, build NPKs, install patches, or launch the game.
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
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

from fix_claude_alignment import P, ROOT, art

CONFIG = ROOT / "design/claude_gunner/flykick_repair.json"
SLOTS = (103, 104)
SIDE = 500
UPSAMPLE = 4
DEFAULT_PALETTE = "output/validation/claude_idle_feet_fix/palette_original.png"
ORIGINALS = ROOT / "output/validation/claude_frames104_105_audit_2026-11-11/references"
GAME = Path("C:/WeGameApps/地下城与勇士：创新世纪/ImagePacks2")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text("utf-8"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", "utf-8")


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def project_path(value):
    path = Path(value)
    return path.resolve() if path.is_absolute() else (ROOT / path).resolve()


def settings():
    cfg = read(CONFIG)
    require(cfg.get("clip", "clip_103_107") == "clip_103_107", "Unexpected action clip")
    require(tuple(cfg.get("slots", SLOTS)) == SLOTS, "Only slots 103/104 may be repaired")
    require({frame["slot"] for frame in cfg["frames"]} == set(SLOTS) and len(cfg["frames"]) == 2,
            "Supply exactly two distinct frame definitions: 103 and 104")
    work = project_path(cfg.get("work_dir", "output/validation/claude_flykick_repair_2026-11-11"))
    require(work.is_relative_to((ROOT / "output/validation").resolve()), "Repair evidence must stay in output/validation")
    require(P.out == ROOT / "output/Claude_Gunner_v02" and P.frames == 143 and P.canvas == SIDE,
            "Unexpected Claude production configuration")
    cfg["palette"] = cfg.get("palette", DEFAULT_PALETTE)
    return cfg, work, P.out / "clips/clip_103_107"


def targets(clip):
    return ([P.out / f"native_frames/{slot:04d}.png" for slot in SLOTS]
            + [clip / sub / f"{slot:04d}.png" for sub in ("hd", "hdfit") for slot in SLOTS]
            + [clip / "selection.json"])


def inventory(package_paths):
    native = sorted((P.out / "native_frames").glob("*.png"))
    require({p.name for p in native} == {f"{i:04d}.png" for i in range(143)}, "Native frame inventory changed")
    paths = native + [p for p in (P.out / "clips").rglob("*") if p.is_file()]
    paths += [Path(p) for p in package_paths]
    return {str(p.resolve()): sha(p) for p in sorted(set(paths))}


def frozen_packages(before):
    return [p for p in before if Path(p).suffix.casefold() == ".npk"]


def scope_check(work, artifacts=None):
    before = read(work / "production_before.json")
    expected = {**before, **(artifacts or {})}
    current = inventory(frozen_packages(before))
    differences = [p for p in sorted(set(current) | set(expected)) if current.get(p) != expected.get(p)]
    require(not differences, "Unexpected production changes: " + ", ".join(differences[:8]))
    return len(before)


def snapshot(work, clip):
    work.mkdir(parents=True, exist_ok=True)
    if (work / "production_before.json").exists():
        scope_check(work)
        return
    packages = sorted((ROOT / "output").rglob("A_Claude_FGunner*.NPK"))
    packages += sorted(GAME.glob("A_Claude_FGunner*.NPK"))
    # Freeze this explicit list. A later v12 output is outside this repair's
    # production mutation scope and must not invalidate an applied repair.
    require(any(p.name == "A_Claude_FGunner_v11.NPK" for p in packages), "Expected the existing v11 baseline")
    before = inventory([str(p.resolve()) for p in packages])
    for path in targets(clip):
        if path.exists():
            saved = work / "before" / path.relative_to(P.out)
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, saved)
    write(work / "production_before.json", before)


def input_hashes(cfg):
    paths = {CONFIG.resolve(), project_path(cfg["palette"])}
    for frame in cfg["frames"]:
        paths.add(project_path(frame["raw"]))
        if frame.get("prompt"):
            paths.add(project_path(frame["prompt"]))
    for key in ("prompt", "prompts"):
        value = cfg.get(key, [])
        for path in ([value] if isinstance(value, str) else value):
            paths.add(project_path(path))
    for slot in SLOTS:
        paths.add(ORIGINALS / f"original_{slot:04d}.png")
    return {str(path.resolve()): sha(path) for path in sorted(paths)}


def fit(frame):
    require(not frame.get("allow_rotation", False), "This repair deliberately permits no pose rotation")
    anchors = frame["anchors"]
    require(len(anchors) >= 3 and len({a["name"] for a in anchors}) == len(anchors),
            "Supply at least three uniquely named anatomical anchors")
    raw = np.asarray([a["raw"] for a in anchors], dtype=np.float64)
    world = np.asarray([a["world"] for a in anchors], dtype=np.float64)
    require(raw.shape == world.shape == (len(anchors), 2) and np.isfinite(raw).all() and np.isfinite(world).all(),
            "Anchors must contain finite [x,y] coordinate pairs")
    centered_raw = raw - raw.mean(axis=0)
    centered_world = world - world.mean(axis=0)
    denominator = float(np.sum(centered_raw ** 2))
    require(denominator > 0, "Raw anchors are degenerate")
    scale = float(np.sum(centered_raw * centered_world) / denominator)
    require(scale > 0, "Fitted scale must be positive")
    translation = world.mean(axis=0) - scale * raw.mean(axis=0)
    mapped = raw * scale + translation
    errors = np.linalg.norm(mapped - world, axis=1)
    maximum = float(frame.get("max_anchor_error_px", 4))
    require(0 < maximum <= 8, "Anchor tolerance must be explicit and no larger than eight native pixels")
    require(float(errors.max()) <= maximum,
            f"Frame {frame['slot']} needs a pose redraw: uniform fit residual {errors.max():.3f}px > {maximum}px")
    return scale, translation, {
        "uniform_scale": scale, "translation_world": translation.tolist(), "rotation_degrees": 0,
        "max_anchor_error_px": float(errors.max()), "allowed_anchor_error_px": maximum,
        "anchors": [{"name": a["name"], "raw": a["raw"], "world_target": a["world"],
                     "world_fitted": mapped[i].tolist(), "error_px": float(errors[i])}
                    for i, a in enumerate(anchors)],
    }


def world_hd(raw, scale, translation):
    """Resample premultiplied channels into a 4x world without alpha fringes."""
    pixels = np.asarray(raw.convert("RGBA"), dtype=np.float32) / 255
    require(float(pixels[..., 3].min()) == 0 and float(pixels[..., 3].max()) > 0.5,
            "Generated art must have a genuinely transparent background")
    pixels[..., :3] *= pixels[..., 3:]
    matrix = (1 / (scale * UPSAMPLE), 0, -float(translation[0]) / scale,
              0, 1 / (scale * UPSAMPLE), -float(translation[1]) / scale)
    transformed = []
    for channel in range(4):
        plane = Image.fromarray(pixels[..., channel], "F")
        transformed.append(np.asarray(plane.transform((SIDE * UPSAMPLE, SIDE * UPSAMPLE),
            Image.Transform.AFFINE, matrix, Image.Resampling.BICUBIC, fillcolor=0), dtype=np.float32))
    result = np.clip(np.stack(transformed, axis=2), 0, 1)
    result[..., :3] = np.clip(result[..., :3] / np.maximum(result[..., 3:], 1e-6), 0, 1)
    result[result[..., 3] <= 1e-6] = 0
    return Image.fromarray(np.rint(result * 255).astype(np.uint8), "RGBA")


def evidence(work, worlds):
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 19)
    # Every cell uses this same source-world crop and nearest-neighbor scale.
    crop = (110, 225, 305, 355)
    cw, ch, zoom = 585, 435, 3
    board = Image.new("RGB", (cw * 2, ch * 3), (49, 56, 70))
    draw = ImageDraw.Draw(board)
    originals = {slot: Image.open(ORIGINALS / f"original_{slot:04d}.png").convert("RGBA") for slot in SLOTS}
    old = {slot: Image.open(work / f"before/native_frames/{slot:04d}.png").convert("RGBA") for slot in SLOTS}
    for row, (label, images) in enumerate((("官方原版", originals), ("重画", worlds), ("修复前", old))):
        for col, slot in enumerate(SLOTS):
            image = images[slot].crop(crop).resize((cw, 390), Image.Resampling.NEAREST)
            board.paste(image, (cw * col, ch * row + 42), image)
            draw.text((cw * col + 10, ch * row + 12), f"{label} 第{slot + 1}帧 · 同坐标{zoom}倍", font=font, fill="white")
    board.save(work / "comparison.png")
    animation = []
    for slot in SLOTS:
        frame = Image.new("RGB", (cw * 2, ch), (49, 56, 70))
        d = ImageDraw.Draw(frame)
        for col, (label, image) in enumerate((("官方原版", originals[slot]), ("重画", worlds[slot]))):
            thumb = image.crop(crop).resize((cw, 390), Image.Resampling.NEAREST)
            frame.paste(thumb, (cw * col, 42), thumb)
            d.text((cw * col + 10, 12), f"{label} 第{slot + 1}帧", font=font, fill="white")
        animation.append(frame)
    animation[0].save(work / "frames104_105.gif", save_all=True, append_images=animation[1:],
                      duration=350, loop=0, disposal=2)


def stage(cfg, work, clip):
    snapshot(work, clip)
    inputs = input_hashes(cfg)
    selection = read(work / "before" / clip.relative_to(P.out) / "selection.json")
    palette = Image.open(project_path(cfg["palette"]))
    staged = work / "staged"
    worlds, metrics = {}, []
    for frame in sorted(cfg["frames"], key=lambda f: f["slot"]):
        slot = frame["slot"]
        raw = Image.open(project_path(frame["raw"])).convert("RGBA")
        scale, translation, calibration = fit(frame)
        hd = world_hd(raw, scale, translation)
        color, alpha = art.downscale(hd, (SIDE, SIDE))
        world = art.finish(art.sharpen(art.grade(color)), alpha, palette)
        worlds[slot] = world
        for sub, image in (("native_frames", world), (f"clips/{clip.name}/hd", raw), (f"clips/{clip.name}/hdfit", hd)):
            path = staged / sub / f"{slot:04d}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            image.save(path)
        row = next(r for r in selection["frames"] if r["slot"] == slot)
        previous = copy.deepcopy(row)
        row.update(video_frame=f"imagegen_flykick_v12:{slot}", hands=[], score=None,
                   replaced_h3_source=previous,
                   action_redraw_v12={"native_is_authoritative": True, "source": frame["raw"],
                       "source_sha256": sha(project_path(frame["raw"])), "calibration": calibration,
                       "hd_role": "new generated original pixels", "hdfit_role": "2000x2000 calibrated world HD",
                       "native_world_canvas": [SIDE, SIDE], "config": str(CONFIG.relative_to(ROOT))})
        # These explicit fields supersede the retained H3 fit metadata above.
        row["native_is_authoritative"] = True
        row["native_placement_method"] = "uniform anatomical-anchor fit; no bbox fit, rotation, or anisotropic stretch"
        metrics.append({"slot": slot, "user_frame": slot + 1, "bbox": world.getbbox(),
                        "calibration": calibration, "native_sha256": sha(staged / f"native_frames/{slot:04d}.png")})
    selection["action_repair_source"] = {"native_is_authoritative": True, "slots": list(SLOTS),
        "config": str(CONFIG.relative_to(ROOT)), "recipe": "Two newly generated poses fitted to measured original anatomical anchors",
        "frozen_palette": cfg["palette"],
        "warning": "Do not run global final. Native is authoritative; hdfit is a full 4x world, not a legacy H3 window."}
    write(staged / clip.relative_to(P.out) / "selection.json", selection)
    evidence(work, worlds)
    require(input_hashes(cfg) == inputs, "Stage inputs changed during rendering")
    scope_check(work)
    write(work / "stage_report.json", {"passed": True, "slots": list(SLOTS), "user_frames": [104, 105],
        "mode": "builtin_image_gen", "inputs": inputs, "frames": metrics,
        "artifacts": {str(p.resolve()): sha(staged / p.relative_to(P.out)) for p in targets(clip)},
        "native_sha256": {str(m["slot"]): m["native_sha256"] for m in metrics},
        "packaged": False, "installed": False})
    return validate(cfg, work, clip, applied=False)


def validate(cfg, work, clip, applied=False):
    report = read(work / "stage_report.json")
    require(report["inputs"] == input_hashes(cfg), "Stage inputs changed; restage and review")
    require(set(report["artifacts"]) == {str(p.resolve()) for p in targets(clip)}, "Unexpected publication scope")
    staged = work / "staged"
    for path, digest in report["artifacts"].items():
        require(sha(staged / Path(path).relative_to(P.out)) == digest, "Staged artifact changed: " + path)
    count = scope_check(work, report["artifacts"] if applied else None)
    frames = []
    specs = {f["slot"]: f for f in cfg["frames"]}
    for metric in report["frames"]:
        slot = metric["slot"]
        world = Image.open(staged / f"native_frames/{slot:04d}.png").convert("RGBA")
        pixels = np.asarray(world)
        mask = pixels[..., 3] > 128
        require(world.size == (SIDE, SIDE) and set(np.unique(pixels[..., 3])) <= {0, 255}, "Invalid native dimensions/alpha")
        require(mask.any() and not (mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any()),
                "Native is empty or clipped by the world boundary")
        labels, components = ndimage.label(mask, np.ones((3, 3)))
        sizes = np.bincount(labels.ravel())[1:]
        require(components == 1, f"Frame {slot} has disconnected pieces/noise: component areas {sizes.tolist()}")
        for anchor in metric["calibration"]["anchors"]:
            x, y = np.rint(anchor["world_fitted"]).astype(int)
            require(2 <= x < SIDE - 2 and 2 <= y < SIDE - 2, "Anchor outside native world")
            require(mask[y-2:y+3, x-2:x+3].any(), f"Frame {slot} anchor {anchor['name']} has no visible native pixels nearby")
        _, _, recalculated = fit(specs[slot])
        require(recalculated == metric["calibration"], "Calibration record changed")
        frames.append({"slot": slot, "bbox": world.getbbox(), "visible_pixels": int(mask.sum()),
                       "connected_components": int(components), "hard_alpha": True,
                       "max_anchor_error_px": recalculated["max_anchor_error_px"],
                       "native_sha256": sha(staged / f"native_frames/{slot:04d}.png")})
    old_selection = read(work / "before" / clip.relative_to(P.out) / "selection.json")
    new_selection = read(staged / clip.relative_to(P.out) / "selection.json")
    require([r for r in old_selection["frames"] if r["slot"] not in SLOTS]
            == [r for r in new_selection["frames"] if r["slot"] not in SLOTS], "Unowned selection rows changed")
    require(len(new_selection["frames"]) == len(old_selection["frames"]) == 5, "Action frame inventory changed")
    result = {"passed": True, "applied": applied, "slots": list(SLOTS), "production_baseline_file_count": count,
              "unchanged_native_frames": 141, "other_selection_rows_unchanged": 3,
              "all_frozen_NPKs_unchanged": True, "frames": frames,
              "native_sha256": {str(f["slot"]): f["native_sha256"] for f in frames},
              "only_changed_paths": list(report["artifacts"]) if applied else [],
              "packaged": False, "installed": False}
    write(work / ("apply_validation.json" if applied else "stage_validation.json"), result)
    return result


def apply(cfg, work, clip):
    validate(cfg, work, clip, applied=False)
    for path in targets(clip):
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(work / "staged" / path.relative_to(P.out), path)
    return validate(cfg, work, clip, applied=True)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true")
    group.add_argument("--validate", action="store_true")
    group.add_argument("--validate-applied", action="store_true")
    args = parser.parse_args()
    cfg, work, clip = settings()
    if args.apply:
        result = apply(cfg, work, clip)
    elif args.validate or args.validate_applied:
        result = validate(cfg, work, clip, applied=args.validate_applied)
    else:
        result = stage(cfg, work, clip)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
