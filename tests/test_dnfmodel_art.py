"""Art direction for Buff, awakening still and cut-in (skills/dnfmodel/references/art-direction.md).

- `video plan` writes the art direction into the prompt: a Buff fills the height of the narrow canvas and makes an entrance;
  awakening stills and cut-ins look like a manga panel with hand-drawn outlines; every prompt asks for five fingers.
- `video process` puts a Buff on the bottom edge and scales it to the full height; the resource check reports
  "顶满高度" and does not call the intended bottom contact a cut.
- "看图确认" (fingers, face, limbs, costume, text, composition) stays missing until `video review` records a look at the
  current frames; reprocessing makes it stale. Only test images drawn here are used: no model, no client, no paid service.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

try:
    from tests.test_dnfmodel_media import MediaWorkspace
except ImportError:  # run from inside tests/
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_dnfmodel_media import MediaWorkspace


def _figure(path, size, box):
    """A transparent PNG with one opaque ellipse: a stand-in for a keyed character."""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse(box, fill=(60, 120, 220, 255))
    im.save(path)
    return path


class ArtTests(MediaWorkspace):
    def setUp(self):
        super().setUp()
        self.fake_project()

    def rows(self, item):
        listing = self.json_cli("video", "list", "testchar")
        found = next(i for i in listing["items"] if i["id"] == item)
        return {r["name"]: r for r in found["checks"]["rows"]}

    def test_plan_prompts_carry_the_art_direction(self):
        buff = self.json_cli("video", "plan", "testchar", "--kind", "buff")
        for words in ("竖长窄画面", "顶到上边", "帅气出场", "登场", "亮相", "五根手指", "洋红"):
            self.assertIn(words, buff["prompt"])
        for kind in ("still", "cutin"):
            prompt = self.json_cli("video", "plan", "testchar", "--kind", kind)["prompt"]
            for words in ("手绘描边", "漫画分格框", "网点", "五根手指", "无文字"):
                self.assertIn(words, prompt, kind)
        doc = json.loads((self.work / "design" / "testchar" / "video" / "buff_plan.json").read_text("utf-8"))
        self.assertTrue(any(t.startswith("手：") and "五根手指" in t for t in doc["look"]))
        self.assertTrue(any(t.startswith("构图：") for t in doc["look"]), "a Buff also checks its composition")
        md = (self.work / "design" / "testchar" / "video" / "buff_plan.md").read_text("utf-8")
        self.assertIn("给玩家看之前逐帧看", md)
        self.assertIn("video review testchar", md)

    def test_tall_buff_fills_the_height_from_the_bottom_edge(self):
        import numpy as np
        from PIL import Image
        source = _figure(self.base / "竖 人物.png", (300, 600), (100, 20, 200, 580))
        self.json_cli("video", "import", "testchar", str(source), "--kind", "buff")
        p = self.json_cli("video", "process", "testchar", "buff_01")["processed"]
        frame = np.asarray(Image.open(sorted((self.work / p["folder"]).glob("frame_*.png"))[0]))
        ys = np.nonzero(frame[..., 3] > 24)[0]
        self.assertEqual(ys.max(), 667, "a Buff stands on the bottom edge")
        self.assertLessEqual(ys.min(), round(668 * 0.03), "and reaches up to just under the top")
        rows = self.rows("buff_01")
        self.assertEqual(rows["顶满高度"]["status"], "ok", rows["顶满高度"])
        self.assertNotIn("画布边缘", rows, "touching the bottom edge is intended, not a cut")

    def test_wide_pose_cannot_fill_the_narrow_canvas(self):
        source = _figure(self.base / "横 人物.png", (600, 200), (10, 20, 590, 180))
        self.json_cli("video", "import", "testchar", str(source), "--kind", "buff")
        self.json_cli("video", "process", "testchar", "buff_01")
        row = self.rows("buff_01")["顶满高度"]
        self.assertEqual(row["status"], "warn")
        self.assertIn("横向", row["detail"])

    def test_look_is_missing_until_reviewed_and_stale_after_reprocessing(self):
        source = _figure(self.base / "竖 人物.png", (300, 600), (100, 20, 200, 580))
        self.json_cli("video", "import", "testchar", str(source), "--kind", "still")
        early = self.run_cli("video", "review", "testchar", "still_01", "--ok", "--note", "看过", ok=False)
        self.assertIn("还没有处理成游戏帧", early.stdout + early.stderr)
        self.json_cli("video", "process", "testchar", "still_01")
        row = self.rows("still_01")["看图确认"]
        self.assertEqual(row["status"], "missing")
        self.assertIn("手", row["detail"])
        for args, words in ((("--note", "看过"), "--ok"), (("--ok",), "--note")):
            r = self.run_cli("video", "review", "testchar", "still_01", *args, ok=False)
            self.assertIn(words, r.stdout + r.stderr)
            self.assertNotIn("Traceback", r.stderr)
        self.run_cli("video", "review", "testchar", "still_01", "--problem", "--note", "左手六根手指")
        row = self.rows("still_01")["看图确认"]
        self.assertEqual(row["status"], "fail")
        self.assertIn("左手六根手指", row["detail"])
        r = self.json_cli("video", "review", "testchar", "still_01", "--ok", "--note", "两只手各五指，没有文字")
        self.assertTrue(r["ok"])
        self.assertEqual(self.rows("still_01")["看图确认"]["status"], "ok")
        self.json_cli("video", "process", "testchar", "still_01", "--size", "400x330")
        row = self.rows("still_01")["看图确认"]
        self.assertEqual(row["status"], "missing")
        self.assertIn("重新看", row["detail"])


if __name__ == "__main__":
    unittest.main()
