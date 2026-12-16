import json
from pathlib import Path
import sys
import unittest

from PIL import Image, ImageDraw

BASE = Path(__file__).resolve().parents[1] / ".claude/skills/dnf-character-patch"
sys.path.insert(0, str(BASE / "scripts"))
from kit.grip_check import anchors, compare, measure


def sample(body, line, points=((9, 10),)):
    base = Image.new("RGBA", (36, 24))
    ImageDraw.Draw(base).rectangle(body, fill="blue")
    view = base.copy()
    if line:
        ImageDraw.Draw(view).line(line, fill="yellow", width=1)
    return measure(base, view, points)


class GripReviewTests(unittest.TestCase):
    def test_single_row_and_gap(self):
        good = sample((2, 6, 9, 13), (10, 10, 21, 10))
        bad = sample((1, 7, 4, 13), (10, 10, 21, 10))
        self.assertEqual(12, good["visible"])
        self.assertTrue(good["touch"])
        self.assertEqual([], compare(good, good))
        self.assertEqual(["装备与人物分离", "握点1附近缺少人物像素"], compare(good, bad))
        self.assertIn("新版未见装备", compare(good, sample((2, 6, 9, 13), None)))

    def test_second_hand_far_even_when_first_overlaps(self):
        points = [(8, 10), (20, 10)]
        left = sample((4, 6, 22, 14), (8, 10, 24, 10), points)
        right = sample((4, 6, 11, 14), (8, 10, 12, 10), points)
        self.assertEqual(["握点2附近缺少人物像素", "握点2附近装备偏远"], compare(left, right))

    def test_explicit_slots_do_not_guess(self):
        hints = json.loads((BASE / "assets/fslayer_246.json").read_text("utf-8"))["review_frames"]
        origins = [anchors(hints[str(i)], lambda: self.fail("unexpected estimation"))[1] for i in range(246)]
        self.assertEqual(235, origins.count("reference"))
        self.assertEqual(11, origins.count("special"))
        self.assertEqual(([], "unknown"), anchors({}, lambda: []))
        self.assertEqual(([[13, 6]], "estimated"), anchors({}, lambda: [(12.9, 6.2, None)]))

    def test_invisible_rgb_is_not_equipment(self):
        src = Image.new("RGBA", (8, 8), (1, 2, 3, 0))
        dst = Image.new("RGBA", (8, 8), (120, 121, 122, 0))
        self.assertEqual(0, measure(src, dst, [])["visible"])
