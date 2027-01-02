"""Official female fighter frames (default outfit) composed for the teaser silhouette.
Reads the game packs only. Usage: fighter_shadow.py sheet | frames <index ...>"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import maps as M

OUT = M.ROOT / "output/release_video_v01/props/teaser_fighter"
BASE = "character/fighter/equipment/avatar/"
LAYERS = ["skin/ft_body0000", "face/ft_face0000b", "hair/ft_hair0000d", "coat/ft_coat0000d", "hair/ft_hair0000b", "belt/ft_belt0000d",
          "pants/ft_pants0000d", "shoes/ft_shoes0000b", "shoes/ft_shoes0000a", "coat/ft_coat0000a", "belt/ft_belt0000c", "hair/ft_hair0000a"]
SIZE, ORIGIN = (520, 460), (0, 0)


def compose(sprites, index):
    canvas = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    for layer in LAYERS:
        hit = sprites.image(BASE + layer + ".img", index)
        if hit is None or hit[0].width < 2:
            continue
        picture, x, y = hit
        canvas.alpha_composite(picture.convert("RGBA"), (ORIGIN[0] + x, ORIGIN[1] + y))
    return canvas


def main(argv):
    sprites = M.Sprites()
    OUT.mkdir(parents=True, exist_ok=True)
    if argv[0] == "sheet":
        cols, cell = 17, (150, 170)
        sheet = Image.new("RGB", (cols * cell[0], 8 * cell[1]), (40, 44, 60))
        for index in range(136):
            frame = compose(sprites, index)
            box = frame.getbbox()
            if box:
                sheet.paste(frame.crop((160, 230, 310, 400)), ((index % cols) * cell[0], (index // cols) * cell[1]), frame.crop((160, 230, 310, 400)))
                print(index, box)
        sheet.save(OUT / "sheet.png")
    else:
        for index in map(int, argv[1:]):
            compose(sprites, index).save(OUT / f"f{index:03d}.png")
    print("\n".join(sprites.problems[:8]))


if __name__ == "__main__":
    main(sys.argv[1:])
