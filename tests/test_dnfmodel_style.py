"""style: the form, the face table, the board, the prompt and the check. Every picture is made of plain blocks here."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT, Workspace  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from dnfmodel import pixelart, style  # noqa: E402
from dnfmodel.common import UserError  # noqa: E402

SKIN, LINE, WHITE, SHADE, DARK, RIM = ((247, 191, 167), (39, 47, 39), (255, 255, 255), (199, 183, 199), (39, 31, 39), (127, 119, 151))


def doll(tall=96, rim=RIM):
    """A pale figure of broad flat areas: hair, a face with one eye, a white robe with a dark lining, dark shoes."""
    a = np.zeros((tall, 36, 4), np.uint8)

    def box(y0, y1, x0, x1, colour):
        a[y0:y1, x0:x1] = (*colour, 255)

    box(0, 24, 6, 30, rim)
    box(1, 24, 7, 29, SHADE)
    box(1, 9, 14, 29, WHITE)
    box(9, 23, 15, 28, SKIN)
    box(13, 14, 18, 21, LINE)
    box(14, 15, 19, 20, WHITE)
    box(14, 15, 20, 21, (63, 127, 71))
    box(24, tall - 8, 2, 34, rim)
    box(25, tall - 9, 3, 33, WHITE)
    box(25, tall - 9, 3, 10, SHADE)
    box(60, tall - 9, 14, 22, DARK)
    box(tall - 8, tall, 8, 28, DARK)
    return a


def save(a, path):
    Image.fromarray(a).save(path)
    return str(path)


class Data(unittest.TestCase):
    def test_sixteen_faces_with_the_eye_inside_the_head(self):
        rows = style.table()["脸"]
        self.assertEqual(len(rows), 16)
        for ident, r in rows.items():
            self.assertEqual(style.face_of(ident)[0], ident)
            self.assertEqual(len(r["瞳"]), r["行数"], ident)
            self.assertTrue(14 <= r["头高"] <= 16 and 0 < r["眼高比"] < 1 and (r["瞳距"] in (4, 5) if r["远眼"] else r["瞳距"] is None), ident)
            self.assertNotIn("None", style.face_text(ident, r) + style.face_prompt(r))
            self.assertEqual(r["瞳"][0][0], r["白"][0] + 1, ident)
        for name, ident in (("女法师", "mage"), ("剑宗", "swordman_at"), ("女鬼剑士", "swordman_at"), ("帝国骑士", "imperialknight")):
            self.assertEqual(style.face_of(name)[0], ident)
        with self.assertRaisesRegex(UserError, "没有量过"):
            style.face_of("黑暗武士")

    def test_numbers_only(self):
        text = (ROOT / "scripts" / "dnfmodel" / "data" / "style.json").read_text("utf-8")
        self.assertIsNone(re.search(r"[A-Za-z]:[\\/]|\.NPK|\.img|原神|屏右", text, re.I))

    def test_prompt_follows_the_class(self):
        two, one = style.face_of("女法师")[1], style.face_of("女鬼剑")[1]
        self.assertIn("the upper iris square light, the lower one deep", style.face_prompt(two, "light / deep"))
        self.assertIn("the upper iris square deep, the lower one light", style.face_prompt(style.face_of("弓箭手")[1], "light / deep"))
        self.assertIn("one row high, iris light", style.face_prompt(one, "light / deep"))
        self.assertIn("touching 1 square of iris", style.face_prompt(one))
        self.assertIn("1 to 2 squares of iris", style.face_prompt(one, big=True))


class Measures(unittest.TestCase):
    def test_a_grid_drawing_comes_back_unchanged(self):
        a = pixelart.crop(doll())
        z = 12
        cells = np.full((120, 80, 3), 128, np.uint8)
        cells[12:12 + a.shape[0], 20:20 + a.shape[1]][a[..., 3] > 0] = a[a[..., 3] > 0][:, :3]
        b = pixelart.land(cells.repeat(z, 0).repeat(z, 1), z)
        self.assertEqual(b.shape, a.shape)
        self.assertTrue((b[..., 3] == a[..., 3]).all())
        self.assertGreater((np.abs(b.astype(int) - a).max(-1) <= 8).mean(), .97)

    def test_clean_figure_passes_and_noise_does_not(self):
        r = style.judge(doll(), face=True)
        self.assertEqual((r["kind"], r["hard"]), ("浅", []))
        self.assertNotIn("眼睛", [n["name"] for n in r["notes"]])
        noisy = doll()
        rng = np.random.default_rng(1)
        spots = (rng.random(noisy.shape[:2]) < .4) & (noisy[..., 3] > 0)
        noisy[spots, :3] = rng.integers(0, 255, (int(spots.sum()), 3))
        self.assertTrue({"孤点", "零散单格"} <= {x["name"] for x in style.judge(noisy)["hard"]})

    def test_black_outline_beside_white_becomes_grey_violet(self):
        a = pixelart.soft_edges(doll(rim=(15, 15, 15)))
        self.assertEqual(tuple(a[50, 33, :3]), RIM)
        self.assertEqual(tuple(a[-1, 15, :3]), DARK, "a dark shoe keeps its dark outline")


class Commands(Workspace):
    def fail(self, *args):
        r = self.run_cli(*args, ok=False)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        return r.stdout + r.stderr

    def test_board_then_check(self):
        sprite = save(doll(), self.base / "小人.png")
        r = self.json_cli("style", "board", sprite)
        self.assertEqual((r["cell"], r["tall"], Image.open(r["board"]).size), (12, 96, (1024, 1536)))
        self.assertIn("不覆盖", self.fail("style", "board", sprite))
        row, = json.loads(self.run_cli("style", "check", r["board"], "--cell", "12", "--out", str(self.base / "落格.png"), "--json").stdout)
        self.assertTrue(row["ok"] and row["grid"]["合格"], row)
        self.assertEqual(Image.open(self.base / "落格.png").size, (32, 96))
        self.assertIn("--cell 12", self.fail("style", "check", r["board"]))
        self.assertIn("按格画", self.fail("style", "check", r["board"], "--cell", "8"))
        self.assertIn("不是 1 倍大小", self.fail("style", "board", r["board"], "--out", str(self.base / "x.png")))

    def test_form_then_prompt(self):
        self.fake_project()
        path = self.work / "design" / "testchar" / "style_form.json"
        r = self.json_cli("style", "form", "testchar")
        self.assertTrue(r["created"] and not r["ok"])
        self.assertIn("还没填好", self.fail("style", "prompt", "testchar", "--tall", "96"))
        form = json.loads(path.read_text("utf-8"))
        form.update({"类型": "深", "材质": ["黑", "金饰"], "一句话": "a tall knight", "识别点": ["long coat"], "镶边": "gold on the coat hem", "留空": "the coat",
                     "深色放哪": "coat and boots", "头发": "short black hair", "瞳色": "blue / navy", "背面": "a plain coat back"})
        del form["左右"]
        form["方向"]["2"] = "most quiet space"
        path.write_text(json.dumps(form, ensure_ascii=False), "utf-8")
        self.assertTrue(self.json_cli("style", "form", "testchar")["ok"])
        r = self.json_cli("style", "prompt", "testchar", "--tall", "140")
        self.assertEqual((r["cell"], r["direction"]), (9, "2"))
        self.assertTrue(r["prompt"].startswith("HARD RULES"))
        for part in ("gold trim: 255,239,135", "DARK CHARACTER", "most quiet space", "the upper iris square navy"):
            self.assertIn(part, r["prompt"])
        self.assertNotIn("【", r["prompt"])
        back = self.json_cli("style", "prompt", "testchar", "--tall", "140", "--view", "back")["prompt"]
        self.assertIn("a plain coat back", back)
        self.assertNotIn("Near eye", back)
        self.assertIn("hidden from behind", back)
        self.assertNotIn("ONE-SIDED", back)     # a form from before the field existed still works
        form["左右"] = "glove on his own left arm"
        path.write_text(json.dumps(form, ensure_ascii=False), "utf-8")
        for view, side in (("front", "left"), ("back", "right")):
            text = self.json_cli("style", "prompt", "testchar", "--tall", "140", "--view", view)["prompt"]
            self.assertIn(f"own right side is at the {side} of the picture", text)
        form.update({"识别点": list("abcdef"), "材质": ["木头"]})
        path.write_text(json.dumps(form, ensure_ascii=False), "utf-8")
        problems = "".join(self.json_cli("style", "form", "testchar")["problems"])
        self.assertIn("1–5 条", problems)
        self.assertIn("木头", problems)


if __name__ == "__main__":
    unittest.main()
