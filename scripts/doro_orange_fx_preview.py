"""Make a native-coordinate three-skill comparison from the verified NPK."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from doro_orange_fx_build import DESIGN, GAME, ROOT
from workbench import render

FONT_DIR = Path("C:/Windows/Fonts")
HEADER = (255, 226, 184)
WHITE = (247, 237, 226)
MUTED = (165, 152, 171)
PANEL = (39, 34, 49)
PANEL_ALT = (43, 37, 54)
LEFT, RIGHT = 176, 523
CELL_W = 340


def font(size, bold=False):
    name = "msyhbd.ttc" if bold else "msyh.ttc"
    return ImageFont.truetype(str(FONT_DIR / name), size)


def lookup(report, folder, stem):
    end = f"/{folder}/{stem}.img" if folder else f"/effect/{stem}.img"
    matches = [row for row in report["images"] if row["path"].lower().endswith(end)]
    if len(matches) != 1:
        raise ValueError(f"Expected one comparison asset for {end}, found {len(matches)}")
    return matches[0]


def stripe(domain, position, width, height):
    left, top = position
    draw = ImageDraw.Draw(domain)
    unit = 16
    for y in range(0, height, unit):
        for x in range(0, width, unit):
            shade = PANEL_ALT if (x // unit + y // unit) % 2 else PANEL
            draw.rectangle((left + x, top + y, left + min(x + unit, width) - 1,
                            top + min(y + unit, height) - 1), fill=shade)


def scale_for(width, height, max_width, max_height):
    fit = min(max_width / width, max_height / height)
    return max(1, min(4, int(fit))) if fit >= 1 else fit


def pair(canvas, sources, layers, position, width, height, enlarged):
    official, patched = sources
    patch_entries = render.npk_entries(patched)
    boxes = [render.geometry(render.load_img(official, path))[slot][:4] for path, slot, _ in layers]
    left, top = min(x for x, _, _, _ in boxes), min(y for _, y, _, _ in boxes)
    box = (left, top, max(x + w for x, _, w, _ in boxes), max(y + h for _, y, _, h in boxes))
    w, h = box[2] - left, box[3] - top
    fit = scale_for(w, h, width - 12, height - 12)
    scale = fit if enlarged else min(fit, 1)
    for source, at in zip(sources, position, strict=True):
        for path, slot, additive in layers:
            layer_source = source if path in patch_entries else official
            picture = render.frame(layer_source, path, slot, box)
            if scale != 1:
                picture = picture.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.NEAREST)
            a, b = at
            px, py = a + (width - picture.width) // 2, b + (height - picture.height) // 2
            if additive:
                background = canvas.crop((px, py, px + picture.width, py + picture.height)).convert("RGB")
                light = Image.new("RGB", picture.size)
                light.paste(picture, mask=picture.getchannel("A"))
                canvas.paste(ImageChops.add(background, light), (px, py))
            else:
                canvas.alpha_composite(picture, (px, py))


def paint_single(canvas, draw, destination, row, title, detail, slot, top, height, enlarged, additive=False):
    draw.text((22, top + 8), title, font=font(21, True), fill=HEADER)
    draw.text((22, top + 39), detail, font=font(15), fill=MUTED)
    draw.text((22, top + 63), f"IMG 槽 {slot:02d}", font=font(13), fill=MUTED)
    positions = [(LEFT, top), (RIGHT, top)]
    for at in positions:
        stripe(canvas, at, CELL_W, height)
    sources = (str(GAME / row["source_package"]), str(destination))
    pair(canvas, sources, [(row["path"], slot, additive)], positions, CELL_W, height, enlarged)


def paint_rain(canvas, draw, destination, row, top, height):
    draw.text((22, top + 8), "陨星幻灭", font=font(21, True), fill=HEADER)
    draw.text((22, top + 39), "四属性落体", font=font(15), fill=MUTED)
    for at in (LEFT, RIGHT):
        stripe(canvas, (at, top), CELL_W, height)
    themes = (("fire", "火"), ("ice", "冰"), ("light", "光"), ("dark", "暗"))
    cell = CELL_W // len(themes)
    sources = (str(GAME / row["source_package"]), str(destination))
    folder = row["path"].rsplit("/", 1)[0]
    for index, (theme, label) in enumerate(themes):
        positions = [(at + index * cell, top) for at in (LEFT, RIGHT)]
        layers = [(f"{folder}/{theme}-a-normal.img", 0 if theme == "light" else 1, False),
                  (f"{folder}/{theme}-a-dodge.img", 1, True)]
        pair(canvas, sources, layers, positions, cell, height - 20, enlarged=True)
        for at in (LEFT, RIGHT):
            draw.text((at + index * cell + cell // 2, top + height - 19), label,
                      font=font(13), fill=WHITE, anchor="mt")


def main(output=None):
    if output is None:
        config = json.loads((DESIGN / "patch.json").read_text("utf-8"))
        output = ROOT / "output" / config["out"]
    report = json.loads((output / "validation.json").read_text("utf-8"))
    destination = output / report["package"]
    star = lookup(report, "", "magicmissile")
    rain = lookup(report, "elementalshower", "fire-a-normal")
    candy = lookup(report, "lollipopcrush", "candy_body")
    impact = lookup(report, "lollipopcrush", "c_hit")

    canvas = Image.new("RGBA", (885, 850), (25, 22, 33))
    draw = ImageDraw.Draw(canvas)
    draw.text((22, 17), "Doro 橘子技能特效", font=font(23, True), fill=HEADER)
    for at, label in ((LEFT, "原版"), (RIGHT, "橘子版")):
        draw.text((at + CELL_W // 2, 53), label, font=font(17, True), fill=WHITE, anchor="mt")
    paint_single(canvas, draw, destination, star, "魔法星弹", "小弹体 · 像素放大", 2, 78, 124, True)
    paint_rain(canvas, draw, destination, rain, 209, 133)
    paint_single(canvas, draw, destination, candy, "大糖拍", "挥击拍面", 1, 349, 257, False)
    paint_single(canvas, draw, destination, impact, "大糖拍", "命中果汁", 1, 613, 208, False, additive=True)
    draw.text((22, 829), "左右采用相同缩放。工作台可查看每个图层的原版和橘子版。", font=font(13), fill=MUTED)
    canvas.convert("RGB").save(output / "preview.png", optimize=True)


if __name__ == "__main__":
    main()
