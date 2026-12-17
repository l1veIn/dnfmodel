"""Package: full costume-cover NPK with read-back checks, four-column comparison page, hero GIF, zip, install.

Skin paths share the new body. Every other costume path gets a transparent IMG with the same frame count, so no paid costume or
class add-on shows through. Paths with a frame count of another skeleton in the same class stay out of the package, so that skeleton
keeps its official look instead of turning invisible.
"""
from __future__ import annotations

import base64
import hashlib
from html import escape
import json
import os
import re
import shutil
import struct
import subprocess
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from dnf_paths import require_game
from dnf_resources import NAME_KEY, NPK_MAGIC, ImgArchive, read_npk, save_json, write_v2

from .config import PARTS, ROOT, P
from .source import armed, native_world

COLS = 15
PAGE = Path(__file__).resolve().parents[2] / "assets/preview.html"


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_shared_npk(entries):
    unique = {}
    payloads = []
    offset = 52 + 264 * len(entries)
    header = bytearray(NPK_MAGIC + struct.pack("<I", len(entries)))
    for name, payload in entries:
        if payload not in unique:
            unique[payload] = offset
            payloads.append(payload)
            offset += len(payload)
        encoded = name.encode("utf-8")
        assert len(encoded) < 256
        header.extend(struct.pack("<II", unique[payload], len(payload)))
        header.extend(bytes(a ^ b for a, b in zip(encoded.ljust(256, b"\0"), NAME_KEY)))
    checksum = hashlib.sha256(header[:len(header) // 17 * 17]).digest()
    return bytes(header) + checksum + b"".join(payloads)


def _raw_frame(i):
    return Image.open(P.out / f"native_frames/{i:04d}.png").convert("RGBA")


frame = _raw_frame
if P is not None and P.data.get("partial_review"):
    from workbench.frame_edit import FrameEditor
    frame = FrameEditor(ROOT, P.id, P.canvas, P.frames, native_world, _raw_frame).render


def body_img():
    images, meta, seen = [], [], {}
    for index in range(P.frames):
        path = P.out / f"native_frames/{index:04d}.png"
        if not path.is_file():
            raise SystemExit(f"动作还没补齐，第 {index+1} 帧缺少 {path.name}，未打包。小样请在工作台审核。")
        world = frame(index)
        box = world.getbbox()
        if not box or world.size != (P.canvas, P.canvas):
            raise SystemExit(f"第 {index+1} 帧为空或画布不符，应为 {P.canvas} × {P.canvas}。")
        if P.data.get("partial_review") and world.getchannel("A").getextrema()[0] == 255:
            raise SystemExit(f"第 {index+1} 帧没有透明背景，请核对 {path.name}。")
        crop = world.crop(box)
        key = (box, hashlib.sha256(crop.tobytes()).hexdigest())
        images.append(crop)
        if key in seen:
            meta.append({"link": seen[key]})
        else:
            seen[key] = index
            meta.append({"x": box[0], "y": box[1], "canvas_width": P.canvas, "canvas_height": P.canvas})
    return write_v2(images, meta), len(seen)


def build():
    GAME = require_game()
    body, unique = body_img()
    assert ImgArchive(body).count == P.frames
    blanks = {}

    def blank(count):
        if count not in blanks:
            assert 0 < count <= 10000
            meta = [{"x": 0, "y": 0, "canvas_width": P.canvas, "canvas_height": P.canvas}] + [{"link": 0} for _ in range(count - 1)]
            blanks[count] = write_v2([Image.new("RGBA", (1, 1))] * count, meta)
        return blanks[count]

    skin_counts = Counter(r["frame_count"] for r in read_npk(GAME / f"{P.pack}_avatar_skin.NPK"))
    other_rigs = {count for count in skin_counts if count != P.frames}
    entries, kinds, skipped, sources = [], Counter(), Counter(), []
    for part in PARTS:
        path = GAME / f"{P.pack}_avatar_{part}.NPK"
        sources.append(dict(path=str(path), sha256=sha(path)))
        for row in read_npk(path):
            assert row["path"].startswith(P.prefix + part + "/") and row["frame_count"], row["path"]
            if row["frame_count"] in other_rigs:
                skipped[row["frame_count"]] += 1
                continue
            entries.append((row["path"], body if part == "skin" else blank(row["frame_count"])))
            kinds["skin" if part == "skin" else "costume"] += 1
    for path in sorted(GAME.glob(f"{P.pack}_growtype*.NPK")):
        sources.append(dict(path=str(path), sha256=sha(path)))
        for row in read_npk(path):
            assert row["path"].startswith(f"sprite/character/{P.cls}/{P.equipment}/growtype/") and row["frame_count"], row["path"]
            if P.data.get("partial_review") and row["frame_count"] in other_rigs:
                skipped[row["frame_count"]] += 1
                continue
            entries.append((row["path"], blank(row["frame_count"])))
            kinds["growtype"] += 1
    assert len({name for name, _ in entries}) == len(entries)
    entries.sort(key=lambda item: item[0])
    target = P.out / P.npk
    _write_atomic(target, write_shared_npk(entries))

    raw = target.read_bytes()
    written = read_npk(target)
    assert [r["path"] for r in written] == [name for name, _ in entries]
    for row, (_, payload) in zip(written, entries, strict=True):
        assert raw[row["offset"]:row["offset"] + row["length"]] == payload
    for payload in blanks.values():
        archive = ImgArchive(payload)
        assert all(archive.image(i).getchannel("A").getbbox() is None for i in range(archive.count))
    skin = next(r for r in written if r["path"].endswith(P.body.split("/")[1] + ".img"))
    check = ImgArchive(raw[skin["offset"]:skin["offset"] + skin["length"]])
    for index in range(P.frames):
        info = check.resolve(index)
        world = Image.new("RGBA", (P.canvas, P.canvas))
        world.paste(check.image(index), (info["x"], info["y"]))
        decoded, expected = np.array(world), np.array(frame(index))
        assert np.array_equal(decoded[..., 3], expected[..., 3]), index
        visible = expected[..., 3] > 0
        assert np.array_equal(decoded[visible], expected[visible]), index
    report = dict(package=str(target), sha256=sha(target), bytes=target.stat().st_size, entries=len(entries), coverage=dict(kinds), other_rig_paths_left_official={str(k): v for k, v in skipped.items()},
                  frames=P.frames, unique_frames=unique, decoded_frames_match_rendered_pngs=True, source_packages=sources, game_runtime_validated=False)
    save_json(P.out / "validation.json", report)
    (P.out / (P.npk + ".sha256")).write_text(report["sha256"] + "  " + P.npk + "\n", "ascii")
    print(json.dumps({k: report[k] for k in ("sha256", "bytes", "entries", "coverage", "other_rig_paths_left_official", "unique_frames")}, ensure_ascii=False))


def _box():
    if P.preview_box:
        return tuple(P.preview_box)
    # Her costume and hair reach past the sprite and the weapon past both, so measure everything, or the page would crop them.
    boxes = [armed(image, i).getbbox() for i in range(P.frames) for image in (native_world(i), frame(i))]
    return (min(b[0] for b in boxes) - 10, min(b[1] for b in boxes) - 10, max(b[2] for b in boxes) + 10, max(b[3] for b in boxes) + 10)


def preview():
    folder = P.out / "preview"
    folder.mkdir(parents=True, exist_ok=True)
    direct = bool(P.data.get("partial_review"))
    overlay = None
    if direct:
        from workbench.character_preview import load
        from . import source
        overlay = load(P.id, ROOT, P, source)

    def with_gear(i, side):
        original = native_world(i) if side == "native" else frame(i)
        if overlay:
            return overlay.compose(original, i, side, overlay.default)
        return armed(original, i)

    box = overlay.box(range(P.frames), native_world, frame, padding=10) if overlay else _box()
    cell = (box[2] - box[0], box[3] - box[1])
    rows = (P.frames + COLS - 1) // COLS

    def atlas(load, name):
        board = Image.new("RGBA", (COLS * cell[0], rows * cell[1]))
        for i in range(P.frames):
            board.paste(load(i).crop(box), ((i % COLS) * cell[0], (i // COLS) * cell[1]))
        board.save(folder / name, optimize=True)
        return "data:image/png;base64," + base64.b64encode((folder / name).read_bytes()).decode("ascii")

    weapon = P.weapon["label"] if P.weapon else "武器"
    columns = [("原版默认装（已去拖影）", atlas(native_world, "atlas_native.png")), (f"{P.character.get('name', '新角色')}（本次）", atlas(frame, "atlas_new.png"))]
    if P.weapon:
        columns += [(f"{P.character.get('name', '新角色')} + {weapon}（工程模拟，遮挡顺序未核实）", atlas(lambda i: with_gear(i, "new"), "atlas_armed.png")),
                    (f"原版 + {weapon}（工程模拟）", atlas(lambda i: with_gear(i, "native"), "atlas_native_armed.png"))]
    html = "\n".join(f'<figure><figcaption>{escape(label)}</figcaption><div class="view"><canvas data-src="{src}"></canvas></div></figure>' for label, src in columns)
    data = [dict(name=c["name"], start=c["start"], end=c["end"]) for c in P.clips()]
    method = "动作表逐帧" + (" + H3" if any("sheet" not in c for c in P.clips()) else "")
    if direct:
        method = "原版动作逐帧对照"
    page = PAGE.read_text("utf-8").replace("__TITLE__", f"{escape(P.title)} v{P.version:02d}").replace("__COLUMNS__", html).replace("__METHOD__", method)
    page = page.replace("__CLIPS__", json.dumps(data, ensure_ascii=False)).replace("__CELL__", json.dumps(cell)).replace("__COLS__", str(COLS))
    (folder / "index.html").write_text(page, "utf-8")

    picks = [c for c in P.clips() if c["end"] - c["start"] >= 3][:10]
    order = [i for c in picks for i in range(c["start"], c["end"] + 1)]
    if direct or not order:
        order = list(range(P.frames))
    w, h = cell
    frames = []
    delays = []
    for i in order:
        board = Image.new("RGBA", (w * 2, h + (24 if direct else 0)), (86, 97, 122, 255))
        if direct:
            board.paste((42, 49, 67, 255), (0, h, 2*w, h+24))
            draw = ImageDraw.Draw(board)
            draw.text((w//2, h+12), "DNF   /   ORIGINAL", anchor="mm", fill="white")
            draw.text((3*w//2, h+12), f"PATCH   /   {i+1:03} of {P.frames}", anchor="mm", fill="white")
        board.alpha_composite((with_gear(i, "native") if direct else native_world(i)).crop(box), (0, 0))
        board.alpha_composite((with_gear(i, "new") if direct else frame(i)).crop(box), (w, 0))
        frames.append(board.resize((w * 3, board.height * 3 // 2), Image.Resampling.NEAREST).convert("RGB").convert("P", palette=Image.Palette.ADAPTIVE, colors=192))
        delays.append((P.data.get("review_frames", {}).get(str(i), {}).get("delay_ms") or 100) if direct else 100)
    frames[0].save(folder / "hero_compare.gif", save_all=True, append_images=frames[1:], duration=delays, loop=0, disposal=2)


def _write_atomic(target, data):
    """The package is written next to its place and moved in with os.replace: a build killed while writing leaves the old
    package (or none), never a cut one. The old validation.json is removed first, so a package without its own record of
    this build is never taken for checked (dnfmodel export compares the two sha256)."""
    (target.parent / "validation.json").unlink(missing_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)


def build_over(base):
    """A finished patch carries more than the figure: cut-ins, skill effects, awakening bodies, shared buff art. When a new version
    only redraws the figure, take the last full package as the base and swap only its main-rig skin entries for the new body:
    every other payload and the entry order stay byte for byte (Gemini fighter v04 over v03). `build` would drop the extras."""
    base = Path(base) if Path(base).is_absolute() else ROOT / base
    body, unique = body_img()
    raw, rows = base.read_bytes(), read_npk(base)
    skin = P.prefix + "skin/"
    entries, swapped = [], 0
    for row in rows:
        if row["path"].startswith(skin) and row["frame_count"] == P.frames:
            entries.append((row["path"], body))
            swapped += 1
        else:
            entries.append((row["path"], raw[row["offset"]:row["offset"] + row["length"]]))
    assert swapped, "the base package has no main-rig skin entries"
    target = P.out / P.npk
    _write_atomic(target, write_shared_npk(entries))
    written, out = read_npk(target), target.read_bytes()
    assert [r["path"] for r in written] == [r["path"] for r in rows]
    for row, (_, payload) in zip(written, entries, strict=True):
        assert out[row["offset"]:row["offset"] + row["length"]] == payload, row["path"]
    first = next(r for r in written if r["path"].startswith(skin) and r["frame_count"] == P.frames)
    check = ImgArchive(out[first["offset"]:first["offset"] + first["length"]])
    for index in range(P.frames):
        info = check.resolve(index)
        world = Image.new("RGBA", (P.canvas, P.canvas))
        world.paste(check.image(index), (info["x"], info["y"]))
        decoded, expected = np.array(world), np.array(frame(index))
        assert np.array_equal(decoded[..., 3], expected[..., 3]), index
        visible = expected[..., 3] > 0
        assert np.array_equal(decoded[visible], expected[visible]), index
    report = dict(package=str(target), sha256=sha(target), bytes=target.stat().st_size, base_package=str(base), base_sha256=sha(base),
                  entries=len(entries), skin_entries_swapped=swapped, other_payloads_byte_identical=len(entries) - swapped,
                  frames=P.frames, unique_frames=unique, decoded_frames_match_rendered_pngs=True, game_runtime_validated=False)
    save_json(P.out / "validation.json", report)
    (P.out / (P.npk + ".sha256")).write_text(f"{report['sha256']}  {P.npk}\n", "ascii")
    print(json.dumps({k: report[k] for k in ("sha256", "bytes", "entries", "skin_entries_swapped", "other_payloads_byte_identical", "unique_frames")}, ensure_ascii=False))


def release():
    package = P.out / P.npk
    notes = P.out / "安装说明.txt"
    heading = P.title if re.search(rf"\bv0*{P.version}\b", P.title, re.I) else f"{P.title} v{P.version:02d}"
    notes.write_text(f"""{heading}

把 {P.npk} 放进游戏 ImagePacks2 目录（需先退出游戏）。卸载：退出游戏，移走这一个文件。

覆盖：这个职业的全部时装部位，转职附加外观隐藏。武器和技能特效保持原样。
离线校验通过，尚未在游戏内验证。
{P.notes}

SHA256：{sha(package)}
""", "utf-8")
    stem = P.out.name
    archive = P.out.parent / f"{stem}.zip"
    doc = ROOT / "docs" / f"{stem}.md"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in (package, notes, P.out / "validation.json", P.out / "preview/index.html", P.out / "preview/hero_compare.gif", P.master, doc):
            if path.name == "validation.json" and path.exists():
                public = json.loads(path.read_text("utf-8"))
                public["package"] = package.name
                if "base_package" in public:
                    public["base_package"] = Path(public["base_package"]).name
                for source in public.get("source_packages", []):
                    source["path"] = Path(source["path"]).name
                bundle.writestr(stem + "/" + path.name, json.dumps(public, ensure_ascii=False, indent=2))
            elif path.exists():
                bundle.write(path, stem + "/" + path.name)
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None
    print(archive, archive.stat().st_size, sha(package))


def install():
    GAME = require_game()
    running = subprocess.run(["tasklist"], capture_output=True, text=True, errors="replace").stdout.lower()
    # dnf_asura.exe (about 48 MB, protected path) stays after the game is closed; it is not the client, so only DNF.exe counts.
    if "dnf.exe" in running.split():
        raise SystemExit("Game is running; exit it first")
    archive = P.out.parent / f"{P.id}_retired_npks"
    for old in P.old_npks:
        # Two versions in the game folder would fight over the same paths; keep the old one with this project's output.
        if (GAME / old).exists():
            archive.mkdir(exist_ok=True)
            shutil.move(str(GAME / old), str(archive / old))
            print("moved out", old, "->", archive)
    target = GAME / P.npk
    shutil.copy2(P.out / P.npk, target)
    assert sha(target) == sha(P.out / P.npk)
    print("installed", target, sha(target))
