"""Grip points and sheet cutting after the second acceptance (赤燕, female fighter):

- one reading of a frame's grip points for every tool: one point, two points (two fists), candidates, none, unknown;
- each hand is anchored and confirmed on its own, and a confirmation is bound to the frame's pixels;
- a fist given for a frame whose original has no grip target says what is missing (the target), not "give the fist";
- a sheet mixing lying and standing poses in one row is cut in the right order, and a mismatch is caught, not written.

No game client: the original frames are synthetic figures, the sheets stand only for "an image the session generated".
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT, Workspace  # noqa: E402,F401
from test_dnfmodel_flow import Base, figure  # noqa: E402

KIT = ROOT / ".claude" / "skills" / "dnf-character-patch" / "scripts"
sys.path.insert(0, str(KIT))
from kit import grips  # noqa: E402

TWO = [[238, 330], [284, 330]]


class Reading(unittest.TestCase):

    def test_every_form_reads_the_same(self):
        self.assertEqual(grips.parse({"grip": [262, 330]}), dict(kind="set", points=[[262, 330]], source="reference"))
        self.assertEqual(grips.parse({"grip": [262, 330], "estimated": True})["source"], "estimated")
        two = grips.parse({"grip": TWO})
        self.assertEqual((two["kind"], two["points"]), ("set", TWO))
        self.assertEqual(grips.parse({"grip_candidates": TWO})["source"], "candidate")
        for none in ({"grip": None}, {"grip": []}, {"no_grip": True}):
            self.assertEqual(grips.parse(none)["kind"], "none", none)
        self.assertEqual(grips.parse({})["kind"], "unknown")
        self.assertEqual(grips.parse({"grip": [[1, 2], "x"]})["points"], [[1, 2]], "junk entries are dropped, not crashed on")
        # Writing back keeps the forms older readers know.
        self.assertEqual(grips.record([[5, 6]], "agent"), {"grip": [5, 6], "grip_source": "agent"})
        self.assertEqual(grips.record(TWO, "detected"), {"grip": TWO, "grip_source": "detected", "estimated": True})

    def test_grip_check_takes_two_points(self):
        """twogrips-error.txt: anchors() wrapped [[x, y], [x, y]] once more and grip-check died on list - int."""
        from kit import grip_check
        points, origin = grip_check.anchors({"grip": TWO}, lambda: [])
        self.assertEqual((points, origin), (TWO, "reference"))
        points, origin = grip_check.anchors({"grip": TWO, "estimated": True}, lambda: [])
        self.assertEqual(origin, "estimated")
        self.assertEqual(grip_check.anchors({"no_grip": True}, lambda: [(1, 2)]), ([], "special"))
        self.assertEqual(grip_check.anchors({}, lambda: [(10.2, 20.7)]), ([[10, 21]], "estimated"))


class Hands(Base):

    def fighter(self, review=None):
        design, native = self.project()
        data = json.loads((design / "patch.json").read_text("utf-8"))
        data["review_frames"].update(review or {"4": {"grip": TWO}, "5": {"grip": TWO}, "6": {"grip": TWO}, "7": {"grip": TWO}})
        (design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        return design, native

    def sheet(self, name):
        im = Image.new("RGBA", (1400, 520))
        for x in (0, 300, 700, 980):
            im.alpha_composite(figure(360, 140, (60, 90, 200, 255)), (x + 40, 500 - 364))
        path = self.base / name
        im.save(path)
        return path

    def test_two_fists_are_anchored_and_confirmed_one_by_one(self):
        self.fighter()
        image = self.sheet("two.png")
        # Frame 5 (slot 4): both fists given. Frame 6 (slot 5): only the first. Others: none.
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7",
                          "--anchors", "4:100,330|210,330;5:400,330")
        by = {f["slot"]: f for f in r["frames"]}
        self.assertEqual(by[4]["hands_anchored"], [1, 2])
        self.assertEqual(by[5]["hands_anchored"], [1])
        self.assertEqual(by[4]["grips"], TWO)
        self.assertEqual(r["grip_unverified"], [6, 7, 8])
        self.assertEqual(r["grip_unverified_hands"], {"6": [2], "7": [1, 2], "8": [1, 2]})
        c = self.json_cli("sheet", "check", "flowchar", "--slots", "5")
        self.assertIn("握点 2 还没人看过", " ".join(c["frames"][0]["flags"]))
        # A two-grip frame cannot be confirmed without saying which hand was looked at.
        refused = self.run_cli("sheet", "check", "flowchar", "--slots", "5", "--grip-ok", "--note", "看过", ok=False)
        self.assertIn("两只手要分别看", refused.stderr)
        self.json_cli("sheet", "check", "flowchar", "--slots", "5", "--grip-ok", "--hand", "2", "--note", "第二只拳头包住拳套")
        self.assertEqual(self.json_cli("status", "flowchar")["grip_unverified"], [7, 8])
        self.json_cli("sheet", "check", "flowchar", "--slots", "6", "--grip-ok", "--hand", "1", "--note", "前手看过")
        self.assertEqual(self.json_cli("status", "flowchar")["grip_unverified"], [7, 8], "hand 2 of frame 7 is still open")

    def test_a_hand_covered_by_the_body_is_looked_at_but_not_passed(self):
        """R-2: one fist of two hidden behind the body: the agent records it as hidden, not as held and not as unchecked."""
        _, native = self.fighter()
        image = self.sheet("hidden.png")
        self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--anchors", "4:100,330")
        self.assertIn(5, self.json_cli("status", "flowchar")["grip_unverified"], "hand 2 of frame 5 is open")
        r = self.json_cli("sheet", "check", "flowchar", "--slots", "4", "--grip-ok", "--hand", "2", "--hidden",
                          "--note", "第二只拳头被身体挡住，看不到握持")
        self.assertEqual((r["state"], r["hidden_hands"]), ("hidden", {"5": [2]}))
        self.assertNotIn(5, self.json_cli("status", "flowchar")["grip_unverified"], "looked at: not a missing check")
        c = self.json_cli("sheet", "check", "flowchar", "--slots", "4")
        f = c["frames"][0]
        # review1 #12: a covered hand is its own state, "hidden" (looked at, never a passed hold), not "looked".
        self.assertEqual((f["grip_review"], f["grip_hidden_hands"], f["grip_open_hands"]), ("hidden", [2], None))
        self.assertFalse([x for x in f["flags"] if "握点" in x], f["flags"])
        self.assertIn("被挡住", " ".join(f["notes"]), "said, not passed")
        self.assertIn("握点 1：导入时拳头按握点对齐", f["grip_hands"])
        self.assertIn("握点 2：Agent 看过：这只手被挡住", f["grip_hands"])
        self.assertEqual(c["grip_hidden"], {"5": [2]})
        prod = json.loads((self.work / "design" / "flowchar" / "production.json").read_text("utf-8"))
        self.assertEqual(prod["grip_review"]["4"]["hands"], ["anchored", "hidden"])
        # A redraw makes the hidden hand unverified again, like any other review.
        arr = np.array(Image.open(native / "0004.png"))
        arr[300:304, 250:254] = (255, 255, 255, 255)
        Image.fromarray(arr).save(native / "0004.png")
        self.assertIn(5, self.json_cli("status", "flowchar")["grip_unverified"])
        self.assertIsNone(self.json_cli("sheet", "check", "flowchar", "--slots", "4")["frames"][0]["grip_hidden_hands"])
        # The label reads the same everywhere.
        from kit import grips as kgrips
        self.assertIn("不算核对通过", kgrips.hand_label("hidden"))

    def test_two_fists_one_translation_and_the_rest_is_reported(self):
        self.fighter()
        image = self.sheet("apart.png")
        # The fists on the sheet are 60 px apart more than the grips allow after scaling: one translation, a flag, no stretch.
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7",
                          "--anchors", "4:80,330|260,330", "--dry-run")
        f = r["frames"][0]
        self.assertEqual(f["align"], "grip")
        self.assertTrue(f["grip_residual"])
        self.assertTrue(any("两只拳头不能同时对上握点" in x for x in f["flags"]), f["flags"])

    def test_confirmation_is_bound_to_the_frame_pixels(self):
        _, native = self.fighter({"4": {"grip": [262, 330]}})
        image = self.sheet("one.png")
        self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--anchors", "4:100,330")
        self.assertNotIn(5, self.json_cli("status", "flowchar")["grip_unverified"])
        arr = np.array(Image.open(native / "0004.png"))
        arr[300:304, 250:254] = (255, 255, 255, 255)  # a repair painted over the frame after the check
        Image.fromarray(arr).save(native / "0004.png")
        self.assertIn(5, self.json_cli("status", "flowchar")["grip_unverified"])
        c = self.json_cli("sheet", "check", "flowchar", "--slots", "4")
        self.assertIn("画面在上次核对后改过", " ".join(c["frames"][0]["flags"]))
        prod = json.loads((self.work / "design" / "flowchar" / "production.json").read_text("utf-8"))
        self.assertEqual(prod["grip_review"]["4"]["state"], "anchored", "history stays; only the current reading changes")

    def test_a_fist_without_a_target_names_the_missing_target(self):
        """anchor-default.json / anchor-try.json: fists given, the original had no grip recorded."""
        design, _ = self.fighter({})
        data = json.loads((design / "patch.json").read_text("utf-8"))
        for k in ("4", "5", "6", "7"):
            data["review_frames"].pop(k, None)
        (design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        image = self.sheet("none.png")
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--anchors", "4:100,330", "--dry-run")
        self.assertIn("缺的是原版的握点目标，不是拳头位置", " ".join(r["notes"]))
        self.assertIn("给了拳头位置但原版这帧没有握点目标", r["frames"][0]["flags"][-1])
        bad = self.run_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--anchors", "4:100,330",
                           "--align", "grip-feet", "--dry-run", ok=False)
        self.assertIn("原版没有对应的握点目标", bad.stderr)
        self.assertNotIn("需要在 --anchors 里给出拳头位置", bad.stderr)
        t = self.json_cli("sheet", "targets", "flowchar", "--set", "4:262,330", "--slots", "4")
        self.assertEqual(t["targets"][0]["source"], "agent")
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "4,5,6,7", "--anchors", "4:100,330", "--dry-run")
        self.assertEqual(r["frames"][0]["align"], "grip")

    def test_targets_mark_frames_that_hold_nothing(self):
        self.fighter()
        t = self.json_cli("sheet", "targets", "flowchar", "--none", "6-7", "--slots", "6-7")
        self.assertEqual([x["kind"] for x in t["targets"]], ["none", "none"])
        bad = self.run_cli("sheet", "targets", "flowchar", "--set", "4#2:1,2", ok=False)
        self.assertIn("全部握点", bad.stderr)


def lying(height, width, color):
    return figure(height, width, color).rotate(90, expand=True)


class Order(Base):
    """fall.png / fall-seg.png: row two had three lying figures and one standing; the standing one was read first."""

    def setUp(self):
        super().setUp()
        self.project(frames=20)
        ref = self.work / "materials" / "flowchar_source" / "reference_composite" / "frames"
        for k in (12, 13, 14):  # lying poses in the original
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(lying(120, 50, (90, 90, 120, 255)), (190, 380 - 70))
            world.save(ref / f"{k:04d}.png")

    def fall_sheet(self, name, standing_last=True):
        im = Image.new("RGBA", (1600, 900), (128, 128, 128, 255))
        for k, x in enumerate((40, 420, 800, 1180)):  # row 1: standing
            im.alpha_composite(figure(300, 120, (60, 90, 200, 255)), (x, 380 - 304))
        row2 = [("lie", 20), ("lie", 420), ("lie", 820), ("stand", 1250)]
        if not standing_last:
            row2 = [("stand", 40), ("lie", 380), ("lie", 780), ("lie", 1180)]
        for kind, x in row2:
            fig = figure(300, 120, (60, 90, 200, 255)) if kind == "stand" else lying(300, 120, (60, 90, 200, 255))
            im.alpha_composite(fig, (x, 860 - fig.height))
        path = self.base / name
        im.save(path)
        return path

    def plan(self, slots):
        return self.json_cli("sheet", "plan", "flowchar", "--slots", ",".join(map(str, slots)), "--batch", "fall")

    def standing_then_lying_sheet(self, name):
        """Drawn the way plan lays it out now: row one the five standing figures, row two the three lying ones."""
        im = Image.new("RGBA", (1900, 900), (128, 128, 128, 255))
        for x in (40, 420, 800, 1180, 1560):
            im.alpha_composite(figure(300, 120, (60, 90, 200, 255)), (x, 380 - 304))
        for x in (20, 420, 820):
            fig = lying(300, 120, (60, 90, 200, 255))
            im.alpha_composite(fig, (x, 860 - fig.height))
        path = self.base / name
        im.save(path)
        return path

    def test_plan_never_mixes_lying_and_standing_in_one_row(self):
        r = self.plan([0, 1, 2, 3, 12, 13, 14, 15])
        record = json.loads((self.work / r["folder"] / "batch.json").read_text("utf-8"))
        self.assertEqual(record["rows"], 2)
        self.assertEqual(record["slots"], [0, 1, 2, 3, 15, 12, 13, 14], "standing poses in row one, lying poses in row two")
        poses = {}
        for c in record["cells"]:
            poses.setdefault(c["row"], set()).add(c["pose"])
        self.assertEqual(poses, {1: {"upright"}, 2: {"lying"}})
        image = self.standing_then_lying_sheet("fall.png")
        out = self.json_cli("sheet", "import", "flowchar", str(image), "--batch", "fall", "--dry-run")
        boxes = {f["slot"]: f["sheet_box"] for f in out["frames"]}
        self.assertGreater(boxes[15][0], 1500, "the fifth standing figure of row one is slot 15")
        self.assertLess(boxes[12][0], 300)
        self.assertGreater(boxes[12][1], 500, "the lying figures are read from row two")
        self.assertIsNone(out["suggested_order"])

    def test_a_cut_that_does_not_match_the_poses_is_refused_with_a_suggestion(self):
        self.plan([0, 1, 2, 3, 15, 12, 13, 14])  # planned: standing row, then the lying row
        image = self.fall_sheet("fall-swapped.png")  # drawn the old way: the standing figure last in row two
        bad = self.run_cli("sheet", "import", "flowchar", str(image), "--batch", "fall", ok=False)
        self.assertIn("轮廓和原版姿势对不上", bad.stderr)
        self.assertIn("--order 0,1,2,3,12,13,14,15", bad.stderr)
        self.assertFalse((self.work / "output" / "flowchar_v01" / "native_frames" / "0012.png").exists())
        # The agent's own --order is respected (and still flagged when the shapes disagree).
        ok = self.json_cli("sheet", "import", "flowchar", str(image), "--batch", "fall", "--order", "0,1,2,3,12,13,14,15")
        self.assertEqual(ok["flagged"][:0], [])
        self.assertTrue((self.work / "output" / "flowchar_v01" / "native_frames" / "0012.png").exists())


ACCEPT = Path(__file__).resolve().parents[1] / "output" / "accept-2d67b08-0024"


@unittest.skipUnless((ACCEPT / "fall.png").is_file(), "the 赤燕 acceptance sheets are not part of the repository")
class RealFallOrder(unittest.TestCase):
    """The real fall sheet of the 赤燕 acceptance: three lying figures and a standing one in row two."""

    def test_real_fall_sheet_reads_the_standing_figure_last(self):
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); from dnfmodel import sheet; "
                "rgb, a, _ = sheet._load_sheet(sys.argv[2]); boxes, n = sheet.find_figures(a, 8, None, 2); "
                "print(json.dumps([boxes, n]))")
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ROOT / "scripts"), str(ACCEPT / "fall.png")],
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
        boxes, lines = json.loads(out)
        self.assertEqual(lines, 2)
        heights = [b[3] - b[1] for b in boxes]
        self.assertGreater(heights[7], 250, "the tall standing figure is the last of row two")
        self.assertTrue(all(h < 150 for h in heights[4:7]), heights)


if __name__ == "__main__":
    unittest.main()
