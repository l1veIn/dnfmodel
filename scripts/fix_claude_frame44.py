"""Stage or apply only user frame 44 (slot 43); never build/install an NPK.

The generated sprite is normalized uniformly against approved frame 43. Keep
its placement, frozen palette and native dimensions; preserve all other frames.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

from fix_claude_alignment import P, ROOT, render_hd

CONFIG = ROOT / "design/claude_gunner/frame44_repair.json"
CFG = json.loads(CONFIG.read_text("utf-8"))
WORK = ROOT / CFG["work_dir"]
STAGE = WORK / "staged"
CLIP = P.out / "clips" / CFG["clip"]
SLOT = CFG["slot"]
TARGETS = [P.out / "native_frames/0043.png", CLIP / "hd/0043.png",
           CLIP / "hdfit/0043.png", CLIP / "selection.json"]


def read(p):
    return json.loads(p.read_text("utf-8"))


def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")


def sha(p):
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory():
    paths = list((P.out / "native_frames").glob("*.png"))
    paths += [p for p in (P.out / "clips").rglob("*") if p.is_file()]
    paths += list((ROOT / "output").rglob("A_Claude_FGunner*.NPK"))
    paths += list(Path("C:/WeGameApps/地下城与勇士：创新世纪/ImagePacks2").glob("A_Claude_FGunner*.NPK"))
    return {str(p.resolve()): sha(p) for p in sorted(set(paths))}


def snapshot():
    path = WORK / "production_before.json"
    if path.exists():
        assert inventory() == read(path), "Production changed since snapshot"
        return
    assert len(list((P.out / "native_frames").glob("*.png"))) == 143
    write(path, inventory())
    for p in TARGETS:
        if p.exists():
            out = WORK / "before" / p.relative_to(P.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, out)


def solid_bbox(im):
    return Image.fromarray((np.asarray(im)[..., 3] > 128).astype("uint8") * 255).getbbox()


def frame_metrics(world):
    images = [Image.open(P.out / f"native_frames/{i:04d}.png").convert("RGBA") for i in (42, 44)]
    a = np.asarray(world)
    metrics = {}
    for label, im in zip(("frame43", "frame45"), images):
        b = np.asarray(im)
        am, bm = a[..., 3] > 128, b[..., 3] > 128
        metrics[label] = {"silhouette_iou": float((am & bm).sum() / (am | bm).sum()),
                          "different_rgba_pixels": int(np.any(a != b, axis=2).sum())}
    return metrics


def evidence(world):
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
    crop = (225, 210, 340, 340)
    board = Image.new("RGB", (1200, 810), (49, 56, 70))
    d = ImageDraw.Draw(board)
    originals = [Image.open(WORK / f"references/original_{i:04d}.png").convert("RGBA") for i in (42, 43, 44)]
    old = Image.open(WORK / "before/native_frames/0043.png").convert("RGBA")
    new43, new45 = [Image.open(P.out / f"native_frames/{i:04d}.png").convert("RGBA") for i in (42, 44)]
    for row, items in enumerate([
        [("原版 第43帧", originals[0]), ("原版 第44帧", originals[1]), ("原版 第45帧", originals[2])],
        [("补丁 第43帧", new43), ("重画 第44帧", world), ("补丁 第45帧", new45), ("修复前 第44帧", old)],
    ]):
        for col, (label, im) in enumerate(items):
            thumb = im.crop(crop).resize((299, 338), Image.Resampling.NEAREST)
            board.paste(thumb, (300 * col, row * 405 + 45), thumb)
            d.text((300 * col + 8, row * 405 + 12), label, font=font, fill="white")
    board.save(WORK / "comparison.png")
    gif = []
    for label, im in [("43", new43), ("44 REDRAW", world), ("45", new45)]:
        frame = Image.new("RGB", (460, 560), (49, 56, 70))
        thumb = im.crop(crop).resize((460, 520), Image.Resampling.NEAREST)
        frame.paste(thumb, (0, 40), thumb)
        ImageDraw.Draw(frame).text((12, 10), label, font=font, fill="white")
        gif.append(frame)
    gif[0].save(WORK / "frames43_44_45.gif", save_all=True, append_images=gif[1:], duration=320, loop=0, disposal=2)


def stage():
    snapshot()
    raw = Image.open(ROOT / CFG["raw"]).convert("RGBA")
    reference = Image.open(ROOT / CFG["reference_hd"]).convert("RGBA")
    box, target = solid_bbox(raw), solid_bbox(reference)
    scale = (target[3] - target[1]) / (box[3] - box[1])
    tx = (target[0] + target[2]) / 2 - scale * (box[0] + box[2]) / 2
    ty = target[1] - scale * box[1]
    hd = raw.transform(reference.size, Image.Transform.AFFINE,
                       (1 / scale, 0, -tx / scale, 0, 1 / scale, -ty / scale), Image.Resampling.BICUBIC)
    selection = read(WORK / "before/clips/clip_040_051/selection.json")
    placement = next(x for x in selection["frames"] if x["slot"] == CFG["reference_slot"])
    row = next(x for x in selection["frames"] if x["slot"] == SLOT)
    previous = copy.deepcopy(row)
    world = render_hd(hd, placement, selection, Image.open(ROOT / CFG["palette"]))
    row.update(scale=placement["scale"], offset=placement["offset"].copy(), track=placement["track"].copy(),
               offset_before_ground=placement["offset"].copy(), hands=[], score=None,
               video_frame="imagegen_frame44_v1", replaced_h3_source=previous,
               action_redraw_vframe44_v1={"native_is_authoritative": True, "config": str(CONFIG.relative_to(ROOT)),
                                        "source": CFG["raw"], "source_sha256": sha(ROOT / CFG["raw"])})
    selection["action_repair_source"] = {"native_is_authoritative": True, "slots": [43],
        "config": str(CONFIG.relative_to(ROOT)), "warning": CFG["warning"]}
    for folder, im in [("native_frames", world), ("clips/clip_040_051/hd", hd), ("clips/clip_040_051/hdfit", hd)]:
        path = STAGE / folder / "0043.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        im.save(path)
    write(STAGE / "clips/clip_040_051/selection.json", selection)
    evidence(world)
    report = {"slot": SLOT, "user_frame": 44, "bbox": world.getbbox(),
              "uniform_normalization": {"scale": scale, "translate": [tx, ty]},
              "metrics": frame_metrics(world), "mode": "builtin_image_gen",
              "inputs": {str(ROOT / CFG[key]): sha(ROOT / CFG[key]) for key in ("raw", "reference_hd", "palette", "prompt")},
              "artifacts": {str(p.resolve()): sha(STAGE / p.relative_to(P.out)) for p in TARGETS},
              "packaged": False, "installed": False}
    write(WORK / "stage_report.json", report)
    validate(False)


def validate(applied):
    report = read(WORK / "stage_report.json")
    for path, digest in report["inputs"].items():
        assert sha(Path(path)) == digest, "Generation input changed"
    before = read(WORK / "production_before.json")
    expected = {**before, **(report["artifacts"] if applied else {})}
    assert inventory() == expected, "Unexpected production edit"
    for p in TARGETS:
        assert sha(STAGE / p.relative_to(P.out)) == report["artifacts"][str(p.resolve())]
    world = Image.open(STAGE / "native_frames/0043.png").convert("RGBA")
    alpha = np.asarray(world)[..., 3]
    assert world.size == (500, 500) and set(np.unique(alpha)) <= {0, 255}
    assert world.getbbox() == (242, 219, 329, 332), "Head/sole/size alignment changed"
    labels, _ = ndimage.label(alpha > 128, np.ones((3, 3)))
    assert len(np.bincount(labels.ravel())[1:]) == 1, "Disconnected sprite/noise"
    metrics = frame_metrics(world)
    assert metrics["frame43"]["silhouette_iou"] > metrics["frame45"]["silhouette_iou"]
    assert metrics["frame43"]["different_rgba_pixels"] < metrics["frame45"]["different_rgba_pixels"]
    original_selection = read(WORK / "before/clips/clip_040_051/selection.json")
    updated = read(STAGE / "clips/clip_040_051/selection.json")
    assert [r for r in original_selection["frames"] if r["slot"] != SLOT] == [r for r in updated["frames"] if r["slot"] != SLOT]
    write(WORK / ("apply_validation.json" if applied else "stage_validation.json"),
          {"passed": True, "production_file_count": len(before), "unchanged_native_frames": 142,
           "only_changed_paths": list(report["artifacts"]) if applied else [], "metrics": metrics,
           "other_selection_rows_unchanged": 11, "all_NPKs_unchanged": True})


def apply():
    validate(False)
    for p in TARGETS:
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(STAGE / p.relative_to(P.out), p)
    validate(True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    apply() if args.apply else stage()
    print(json.dumps(read(WORK / ("apply_validation.json" if args.apply else "stage_validation.json")), indent=2))
