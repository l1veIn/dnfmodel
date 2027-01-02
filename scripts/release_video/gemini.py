"""Gemini (female fighter patch) for the release-video stage, read from the PVF anis with the
project NPK layered over the official sprites (all read-only).
  gemini.py body            -> props/gemini/      every body action, patched figure + default knuckle
  gemini.py pick <name> <pvf prefix> <regex>  -> props/gm_<name>/ from any PVF folder
  gemini.py fx <group>...   -> props/gm_<group>/  character/fighter/effect/animation/<group>/ (or passiveobject path)
"""
import subprocess
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import maps as M

NPK = M.ROOT / "output/gemini_fighter_v05/A_Gemini_FFighter_v05.NPK"
BODY = "character/fighter/animation/"
AVATAR = "character/fighter/equipment/avatar/skin/ft_body0000.img"
WEAPON_BACK = []
WEAPON_FRONT = []
EFFECT = "character/fighter/effect/animation/"


class Figure(M.Sprites):
    """Body anis name a template IMG (ft_body%04d); the patch keeps the whole figure in the default skin layer."""

    def image(self, img, index):
        if img and "%04d" in img:
            key = ("figure", index)
            if key not in self.cache:
                layers = [super().image(path, index) for path in WEAPON_BACK + [AVATAR] + WEAPON_FRONT]
                layers = [hit for hit in layers if hit is not None and hit[0].width > 1]
                if not layers:
                    self.cache[key] = None
                else:
                    x0, y0 = min(h[1] for h in layers), min(h[2] for h in layers)
                    x1, y1 = max(h[1] + h[0].width for h in layers), max(h[2] + h[0].height for h in layers)
                    canvas = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
                    for picture, x, y in layers:
                        canvas.alpha_composite(picture.convert("RGBA"), (x - x0, y - y0))
                    self.cache[key] = (canvas, x0, y0)
            return self.cache[key]
        return super().image(img, index)


def listing():
    return subprocess.run(["node", str(M.READER), "list", r"\.ani$"], capture_output=True, text=True, encoding="utf-8").stdout.split("\n")


def export(name, entries, sprites, note):
    original = M.Sprites
    M.Sprites = lambda packages=(): sprites  # render_prop builds its own; hand it ours
    try:
        return M.render_prop(name, entries, note=note, packages=[NPK])
    finally:
        M.Sprites = original


def main(argv):
    paths = listing()
    if argv[0] == "body":
        found = sorted(p for p in paths if p.startswith(BODY) and "/" not in p[len(BODY):] and "[pvp]" not in p)
        export("gemini", [(p[len(BODY):-4], p) for p in found], Figure([NPK]), BODY)
    elif argv[0] == "pick":  # pick <prop name> <pvf prefix> <regex on the rest>
        import re
        prefix, rule = argv[2], re.compile(argv[3])
        found = sorted(p for p in paths if p.startswith(prefix) and rule.search(p[len(prefix):]) and "[pvp]" not in p)
        export("gm_" + argv[1], [(p[len(prefix):-4].replace("/", "_"), p) for p in found], M.Sprites([NPK]), prefix)
    else:
        for group in argv[1:]:
            prefix = group if "/" in group else EFFECT + group + "/"
            found = sorted(p for p in paths if p.startswith(prefix))
            if not found:
                print(group, "no anis under", prefix)
                continue
            data = export("gm_" + group.strip("/").rsplit("/", 1)[-1], [(p[len(prefix):-4].replace("/", "_"), p) for p in found], M.Sprites([NPK]), prefix)
            if data:
                print("   patched IMGs:", [p.rsplit("/", 1)[-1] for p in data["patched"]][:12])


if __name__ == "__main__":
    main(sys.argv[1:])
