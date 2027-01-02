"""front-check: weapon squares the original body hides and the new one shows. The overlay is a small fake one."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_blind import PID, Blind  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from dnfmodel import occlusion  # noqa: E402

FAKE = '''
from PIL import Image, ImageDraw
class Fake:
    """One bar drawn between the original's body and its sleeve; over the whole new body."""
    weapons = {"bar": dict(label="长棍", layers=["bar0000b"])}
    foreground, trial = {}, None
    sleeve = (250, 240, 262, 262)
    def weapon_layer(self, kind, name, frame):
        im = Image.new("RGBA", (500, 500))
        ImageDraw.Draw(im).rectangle((240, 250, 290, 253), fill=(20, 200, 30, 255))
        return im
    def compose(self, image, frame, side, kind):
        out = image.copy()
        out.alpha_composite(self.weapon_layer("bar", "bar0000b", frame))
        rect = self.sleeve if side == "native" else self.foreground.get(frame) if kind.endswith(":split") else None
        if rect:
            out.alpha_composite(image.crop(rect), rect[:2])
        return out
'''
exec(FAKE)


def body(box=(245, 200, 275, 300), alpha=255):
    im = Image.new("RGBA", (500, 500))
    ImageDraw.Draw(im).rectangle(box, fill=(20, 200, 30, alpha))    # the weapon's own colour: colour must not matter
    return im


class Measure(unittest.TestCase):
    def test_only_what_the_original_hides_counts(self):
        mask = occlusion.exposed(Fake(), body(), body(), 0, "bar")  # noqa: F821
        ys, xs = np.nonzero(mask)
        self.assertEqual((int(mask.sum()), xs.min(), xs.max(), ys.min(), ys.max()), (48, 250, 261, 250, 253))

    def test_bare_background_and_a_foreground_piece_do_not_count(self):
        fake = Fake()  # noqa: F821
        self.assertEqual(occlusion.exposed(fake, body(), body((300, 200, 320, 300)), 0, "bar").sum(), 0)
        fake.foreground, fake.trial = {0: (250, 240, 262, 262)}, {"default_enabled": True}
        self.assertEqual(occlusion.exposed(fake, body(), body(), 0, "bar").sum(), 0)
        self.assertEqual(occlusion.exposed(fake, body(), body(), 1, "bar").sum(), 48)


class Command(Blind):
    def check(self, extra=""):
        return self.py(FAKE + f'''
from dnfmodel import occlusion
def native(s):
    im = Image.new("RGBA", (500, 500)); ImageDraw.Draw(im).rectangle((0, 0, 499, 499), fill=(90, 90, 90, 255)); return im
{extra}
r = occlusion.run("{PID}", overlay=Fake(), native_of=native)
print(json.dumps(dict(r, text=occlusion.as_text(r)), ensure_ascii=False))
''')

    def test_found_then_excused_until_redrawn(self):
        design, native = self.project(drawn=[0, 1, 2, 3])
        for s in range(4):      # one drawn frame has cloth where the original hides the bar
            im = body() if s == 1 else body((300, 200, 320, 300))
            im.save(native / f"{s:04d}.png")
        r = self.check()
        self.assertEqual([(x["frame"], x["weapons"]) for x in r["found"]], [(2, {"长棍": 48})])
        self.assertIn("第 2 帧（文件 0001）", r["text"])
        self.assertTrue((self.work / r["boards"][0]).is_file(), r["boards"])
        self.assertNotEqual(self.run_cli("front-check", PID, "--ok", "2", ok=False).returncode, 0, "a note is required")
        self.json_cli("front-check", PID, "--ok", "2", "--note", "原版也露一截")
        r = self.check()
        self.assertEqual((r["found"], [x["frame"] for x in r["excused"]], r["boards"]), ([], [2], []))
        im = body()
        im.putpixel((250, 210), (1, 2, 3, 255))
        im.save(native / "0001.png")
        self.assertEqual([x["frame"] for x in self.check()["found"]], [2])

    def test_without_a_client_it_says_so(self):
        self.project(drawn=[0, 1, 2, 3])
        r = self.run_cli("front-check", PID, ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("客户端", r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)


del Blind       # imported for its helpers; its own tests run in test_dnfmodel_blind

if __name__ == "__main__":
    unittest.main()
