"""No game, network, image generation, or live project writes are required."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".claude/skills/dnf-character-patch/scripts"
sys.path.insert(0, str(KIT))
from kit import motion


class ReviewPlanTest(unittest.TestCase):
    def test_same_timing_different_priorities(self):
        for name in ("走路", "战斗跑", "奔跑", "叉腰待机", "跃起", "普通跳跃", "跳跃落地", "idle"):
            self.assertEqual(motion.review_for(name)["tier"], "core", name)
        for name in ("腾跃", "翻转", "空中攻击", "跳跃平A", "跳跃翻转", "跑步攻击", "jump_attack"):
            self.assertEqual(motion.review_for(name)["tier"], "fast", name)
        self.assertEqual(motion.review_for("举手摊手")["tier"], "standard")
        self.assertEqual(motion.hold_indices([{}, {"delay_ms": 100}, {"delay_ms": 200}, {"delay_ms": 610}]), [2, 3])

    def test_mixed_clips_override_and_noncontiguous_slots(self):
        clips = [dict(name="单独", start=2, end=2), dict(name="a", action="空翻", start=0, end=1),
                 dict(name="b", action="空翻", start=3, end=3)]
        opts = dict(actions={"单独": "core", "停用的名字": "fast"})
        p = SimpleNamespace(clips=lambda: clips, data=dict(motion_review=opts, review_frames={"3": dict(delay_ms=280)}))
        result = motion.plan(p)
        core, fast = result["actions"]
        self.assertTrue(core["override"])
        self.assertEqual(core["tier"], "core")
        self.assertEqual(fast["slots"], [0, 1, 3])
        self.assertEqual(fast["holds"], [3])
        self.assertEqual(result["unmatched_overrides"], ["停用的名字"])
        with self.assertRaises(ValueError):
            motion.review_for("跳跃", dict(actions={"跳跃": "unknown"}))

    def test_cli_without_rendering(self):
        design = ROOT / "design/rangiku_fslayer_v04"
        if not (design / "clips.json").exists():
            self.skipTest("V04 example absent")
        result = subprocess.check_output([sys.executable, "-B", str(KIT / "patch.py"), design.name, "review-plan", "--json"])
        actions = json.loads(result)["actions"]
        self.assertEqual(sorted(i for a in actions for i in a["slots"]), list(range(246)))
        self.assertEqual({a["name"] for a in actions if a["tier"] == "core"},
                         {"待机", "待机抬手", "叉腰待机", "战斗站姿", "走路", "跑步", "跃起"})


class FitTest(unittest.TestCase):
    """Run against temporary selection data, using the project's production Python."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.root = folder
        # Load process with a stub project so it has no dependency on user designs.
        from kit import config
        self.clips = [dict(id="move", start=0, end=6), dict(id="air", free_pose=True, start=7, end=7)]
        self.project = SimpleNamespace(data={}, ink=None, out=folder, run=folder, clips=lambda: self.clips)
        with patch.object(config, "P", self.project):
            from kit import process
        self.process = process
        for attr, value in (("P", self.project), ("CLIPS", folder), ("FRAMES_DIR", folder)):
            override = patch.object(process, attr, value)
            override.start()
            self.addCleanup(override.stop)

    def test_protected_slots_are_neither_sampled_nor_scaled(self):
        self.project.data["keep_frames"] = {"frames": [6]}
        (self.root / "hand_fixes.json").write_text('{"a":{"frames":[5]}}')
        (self.root / "pose_sheets.json").write_text('{"mixed":{"frames":[0,1,2,3,4,5,6,7]}}')
        (self.root / "frame_scales.json").write_text('{"5":1.02,"6":1.01,"7":1.06}')
        (self.root / "move").mkdir()
        frames = [dict(slot=i, hands=[dict(target=[0, 50], found=[0, 55])]) for i in range(7)]
        (self.root / "move/selection.json").write_text(json.dumps(dict(frames=frames)))
        fake = SimpleNamespace(getchannel=lambda _: [[255]] * 101)
        with patch.object(self.process.Image, "open", return_value=fake) as source:
            self.process.fit_scales()
        self.assertEqual(source.call_count, 5)
        scales = json.loads((self.root / "frame_scales.json").read_text())
        self.assertEqual([scales[str(i)] for i in range(8)], [1.111] * 5 + [1.02, 1.01, 1.06])

    def test_free_pose_skips_ground_and_size_fit_but_keeps_hands(self):
        self.clips.pop(0)
        row = dict(slot=7, offset=[0, 19], offset_before_ground=[0, 6])
        p = self.process
        with patch.object(p, "selection", return_value={"frames": [row]}) as selection, \
                patch.object(p, "store"), patch.object(p, "derive"), patch.object(p, "collect_palette"), \
                patch.object(p, "render_clip"), patch.object(p, "fit_clip", return_value=[]) as fit, \
                patch.object(p, "sole_shift") as ground, patch.object(p.holds, "apply"):
            p.match_sizes()
            selection.assert_not_called()
            p.final(["air"])
            ground.assert_not_called()
            fit.assert_called_once_with("air")
        self.assertEqual(row["offset"], [0, 6])

    def test_default_still_uses_sole_even_with_fast_name(self):
        self.clips[0]["action"] = "翻转"
        row = dict(slot=0, offset=[5, 20])
        p = self.process
        fake = SimpleNamespace(getchannel=lambda _: [[255]] * 20)
        with patch.object(p, "selection", return_value={"frames": [row]}), \
                patch.object(p, "store"), patch.object(p, "derive"), patch.object(p, "collect_palette"), \
                patch.object(p, "render_clip"), patch.object(p, "fit_clip", return_value=[]), \
                patch.object(p.Image, "open", return_value=fake), patch.object(p, "figure_mask"), \
                patch.object(p, "sole_shift", return_value=4) as ground, patch.object(p.holds, "apply"):
            p.final(["move"])
            p.final(["move"])
        self.assertEqual(ground.call_count, 2)
        self.assertEqual(row["offset"], [5, 24])

    def test_free_pose_and_head_anchor_conflict(self):
        from kit.config import Patch
        (self.root / "clips.json").write_text('{"clips":[{"start":0,"end":1,"anchor":"head","free_pose":true}]}')
        with self.assertRaisesRegex(ValueError, "free_pose"):
            Patch.clips(self.project)


if __name__ == "__main__":
    unittest.main()
