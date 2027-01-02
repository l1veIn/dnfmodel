"""The offline player uses only the generated PNG, MP4 and numeric timeline."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnfmodel.common import UserError
from dnfmodel.rep_preview import write_preview


class Preview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.stage = Path(temp.name)
        self.meta = dict(
            board="03_control.png", motion="03_motion.mp4", role="女鬼剑", name="03录像动作",
            replay=dict(path="AtSwordman/Excalibur_VP2.rep", stem="Excalibur", variant="vp2",
                        title="雷鸣千军破", cn=False),
            w=96, h=120, rz=3, T=124, fps=24, frames=[11, 15, 11],
            spans=[[0, 0, 9], [11, 9, 18], [11, 18, 70], [15, 70, 109], [11, 109, 124]],
            runs=[dict(frame=11, start_ms=700, end_ms=770, block=1),
                  dict(frame=15, start_ms=770, end_ms=827, block=1),
                  dict(frame=11, start_ms=827, end_ms=827, block=1)],
        )

    def test_repeated_and_instant_poses(self):
        page = write_preview(self.stage, self.meta).read_text("utf-8")
        cfg = json.loads(re.search(r"const \{rows,fps,w,h\}=(.*);", page)[1])
        self.assertEqual([r["tile"] for r in cfg["rows"]], [0, 1, 0])
        self.assertEqual(cfg["rows"][-1], dict(start=109, end=124, frame=11, tile=0, t0=827, t1=827))
        for text in ("127 ms", "5.17 s", "开头 18 帧", "女鬼剑 · 雷鸣千军破 · VP2"):
            self.assertIn(text, page)
        self.assertEqual(re.findall('src="([^"]+)"', page), ["03_motion.mp4", "03_control.png"])
        for row in self.meta["runs"]:
            row["start_ms"] = row["end_ms"] = 0
        self.assertIn(">0 ms<", write_preview(self.stage, self.meta).read_text("utf-8"))

    def test_escape_metadata_and_reject_invalid_pair(self):
        dangerous = '</script><script>alert("bad")</script>'
        self.meta["replay"]["title"] = dangerous
        page = write_preview(self.stage, dict(self.meta, flags=[dangerous])).read_text("utf-8")
        self.assertNotIn(dangerous, page)
        self.assertIn("&lt;/script&gt;", page)
        for change in (dict(motion="//outside/clip.mp4"), dict(board="../other.png"),
                       dict(frames=[4, 15, 11]), dict(spans=self.meta["spans"][:-1])):
            with self.assertRaises(UserError):
                write_preview(self.stage, self.meta | change)
