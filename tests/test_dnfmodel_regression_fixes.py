"""Regressions for the multi-class end-to-end run on fb4d2ee (output/night-2026-12-18/agents/regression.md, section 3), each
written to fail before its fix.

Fixtures are synthetic (tests/test_dnfmodel_flow.Base: figures written where `dnfmodel new` puts the original reference
frames; "drawings" are recoloured figures). Where a threshold was chosen from the real client, the measurement is recorded
in output/night-2026-12-18/agents/fixer5.md, not asserted here.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel_flow import Base, figure  # noqa: E402

PID = "flowchar"


def world_figure(height, colour, lean=0, hat=0, arm=False, reach=0):
    """A figure standing on y=380 at x≈250 like the synthetic originals; hat: px of headwear above the head; arm: one arm
    raised to the chin (another pose); reach: one arm stretched up this far above the head."""
    world = Image.new("RGBA", (500, 500))
    fig = figure(height, 50, colour, lean=lean)
    world.alpha_composite(fig, (225, 380 - height))
    d = ImageDraw.Draw(world)
    top = 380 - height
    if hat:
        d.rectangle((238 + lean, top - hat, 262 + lean, top + 2), fill=colour)
    if reach:
        d.rectangle((268, top - reach, 276, top + 40), fill=colour)
    if arm:
        d.rectangle((262, top + 10, 300, top + 26), fill=colour)
        d.rectangle((285, top + 10, 300, top + 70), fill=colour)
    return world


class SheetScale(Base):
    """D-1: a character taller than the original (a hat) drawn at the sheet's own cell size must not be shrunk."""

    def compose(self, plan, hat):
        rec = json.loads((self.work / plan["folder"] / "batch.json").read_text("utf-8"))
        left, top, right, bottom = rec["world_window"]
        zoom = rec["zoom"]
        board = Image.new("RGBA", tuple(rec["board"]), (128, 128, 128, 255))
        for c in rec["cells"]:
            world = world_figure(120, (200, 60, 60, 255), lean=c["slot"] % 4, hat=hat, reach=36 if c["slot"] == 4 else 0)
            crop = world.crop((left, top, right, bottom)).resize(((right - left) * zoom, (bottom - top) * zoom), Image.Resampling.NEAREST)
            board.alpha_composite(crop, tuple(c["cell"][:2]))
        path = self.base / f"表 hat{hat}.png"
        board.convert("RGB").save(path)
        return path, rec

    def plan(self):
        self.project()
        # Frame 5 of the original reaches up with one arm, so the cells have room above the head for a hat.
        ref = self.work / "materials" / f"{PID}_source" / "reference_composite" / "frames"
        world_figure(120, (90, 90, 120, 255), lean=0, reach=36).save(ref / "0004.png")
        self.run_cli("pilot", PID, "set", "--clip", "叉腰待机", "--source", "agent")
        plan = self.json_cli("sheet", "plan", PID)
        rec = json.loads((self.work / plan["folder"] / "batch.json").read_text("utf-8"))
        self.assertLess(rec["world_window"][1], 380 - 120 - 24, "the hat fits in the cells")
        return plan

    def test_hat_drawn_at_cell_size_keeps_its_size(self):
        plan = self.plan()
        image, rec = self.compose(plan, hat=24)
        r = self.json_cli("sheet", "import", PID, str(image), "--batch", plan["batch"], "--dry-run")
        self.assertAlmostEqual(r["sheet_scale"], 1 / rec["zoom"], delta=0.02 / rec["zoom"], msg=r.get("scale_check"))
        for f in r["frames"]:  # the hat adds 24 px to 120, except on frame 5 where the raised arm is higher than the hat
            self.assertAlmostEqual(f["height_vs_original"], 1.0 if f["slot"] == 4 else 144 / 120, delta=0.04, msg=f)
            self.assertLessEqual(abs(f["foot_delta"]), 2, f)
        self.assertEqual(r["scale_check"]["chosen"], "cell")
        self.assertTrue(any("格子" in n and "高" in n for n in r["notes"]), r["notes"])

    def test_batch_smaller_than_the_drawings_already_there_is_flagged(self):
        """The model ignored the cell size (no layout to go by): the height scale shrinks the hat-wearer, and the frames already
        drawn (taller, with the hat) show it."""
        plan = self.plan()
        native = self.work / "output" / "flowchar_v01" / "native_frames"
        for k in list(range(0, 4)) + list(range(8, 20)):
            world_figure(120, (200, 60, 60, 255), lean=k % 4, hat=24).save(native / f"{k:04d}.png")
        image, rec = self.compose(plan, hat=24)
        padded = Image.new("RGB", (int(rec["board"][0] * 1.3), int(rec["board"][1] * 1.6)), (128, 128, 128))
        padded.paste(Image.open(image), (0, 0))
        padded.save(image)
        r = self.json_cli("sheet", "import", PID, str(image), "--batch", plan["batch"], "--dry-run")
        self.assertIsNone(r["scale_check"], "the picture lost the board's proportions")
        note = next((n for n in r["notes"] if "已有" in n), None)
        self.assertIsNotNone(note, r["notes"])
        self.assertIn("--scale", note)
        self.assertEqual(sorted(r["flagged"]), [5, 6, 7, 8])

    def test_plain_character_is_scaled_as_before(self):
        plan = self.plan()
        image, rec = self.compose(plan, hat=0)
        r = self.json_cli("sheet", "import", PID, str(image), "--batch", plan["batch"], "--dry-run")
        for f in r["frames"]:
            self.assertAlmostEqual(f["height_vs_original"], 1.0, delta=0.04, msg=f)
        self.assertEqual(r["scale_check"]["chosen"], "height")
        self.assertFalse(r["scale_check"]["fit"], "same scale both ways: nothing to compare")
        self.assertEqual(r["flagged"], [], r["frames"])


class GripCount(Base):
    """D-2: frames placed straight into native_frames whose grip comes from the reference sheet were not counted as
    "nobody checked the hold"."""

    def test_directly_placed_frames_count_as_unchecked(self):
        self.project(drawn=list(range(20)))  # grips from the reference (review_frames grip, not estimated), no record
        s = self.json_cli("status", PID)
        self.assertEqual(s["grip_unverified"], list(range(1, 21)))


class BatchHeight(Base):
    """D-3: the pilot batch 12 % shorter than the rest passed batch_drift (colours only)."""

    def batch(self, name, slots, height):
        native = self.work / "output" / "flowchar_v01" / "native_frames"
        for k in slots:
            world_figure(height, (200, 60, 60, 255), lean=k % 4).save(native / f"{k:04d}.png")
        if name:
            folder = self.work / "design" / PID / "sheets" / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "placement.json").write_text(json.dumps(dict(imports=[dict(batch=name, dry_run=False, t="2026-12-18T00:01:00",
                                                                                 frames=[dict(slot=s) for s in slots])])), "utf-8")

    def test_height_difference_between_batches_is_flagged(self):
        self.project(drawn=())
        self.batch("pilot", [4, 5, 6, 7, 8, 9, 10, 11], 104)   # imported, 0.87 of the original
        self.batch(None, [0, 1, 2, 3, 12, 13, 14, 15], 120)   # placed directly ("未知批次"), 1.0
        r = self.json_cli("motion", PID)
        self.assertEqual(r["identity"]["checks"]["batch_drift"], "flag", r["identity"])
        drift = [f for f in r["identity"]["findings"] if f["check"] == "batch_drift"]
        self.assertTrue(any("身高" in f["actual"] for f in drift), drift)

    def test_same_height_batches_pass(self):
        self.project(drawn=())
        self.batch("pilot", [4, 5, 6, 7, 8, 9, 10, 11], 118)
        self.batch(None, [0, 1, 2, 3, 12, 13, 14, 15], 120)
        r = self.json_cli("motion", PID)
        self.assertEqual(r["identity"]["checks"]["batch_drift"], "pass", r["identity"])


class InferredPoses(Base):
    """D-15: an inferred idle group holding two poses (standing, then a hand on the chin) was prompted as one held pose."""

    def setUp(self):
        super().setUp()
        design, _ = self.project()
        ref = self.work / "materials" / f"{PID}_source" / "reference_composite" / "frames"
        for k in range(4):  # 待机 frames 3-4 (files 2, 3): the hand goes up to the chin
            world_figure(120, (90, 90, 120, 255), lean=0, arm=k >= 2).save(ref / f"{k:04d}.png")
        clips = json.loads((design / "clips.json").read_text("utf-8"))
        clips["clips"][0]["inferred"] = True
        (design / "clips.json").write_text(json.dumps(clips, ensure_ascii=False), "utf-8")

    def prompt(self):
        plan = self.json_cli("sheet", "plan", PID, "--clip", "待机")
        return (self.work / plan["prompt"]).read_text("utf-8"), plan

    def test_prompt_does_not_claim_one_pose(self):
        text, plan = self.prompt()
        self.assertNotIn("keep the same pose in every cell", text)
        self.assertIn("Cells 1 and 2: one held pose", text)
        self.assertIn("Cells 3 and 4: one held pose", text)
        self.assertTrue(any("换了姿势" in w and "第 1、2 帧" in w and "第 3、4 帧" in w for w in plan["warnings"]), plan["warnings"])

    def test_known_or_steady_group_keeps_the_family_prompt(self):
        design = self.work / "design" / PID
        clips = json.loads((design / "clips.json").read_text("utf-8"))
        clips["clips"][0]["inferred"] = False
        (design / "clips.json").write_text(json.dumps(clips, ensure_ascii=False), "utf-8")
        text, _ = self.prompt()
        self.assertIn("keep the same pose in every cell", text)

    def test_inferred_group_that_holds_its_pose_keeps_the_family_prompt(self):
        ref = self.work / "materials" / f"{PID}_source" / "reference_composite" / "frames"
        for k in range(4):  # breathing only: the outline moves a pixel or two
            world_figure(120 + (k % 2), (90, 90, 120, 255), lean=0).save(ref / f"{k:04d}.png")
        text, plan = self.prompt()
        self.assertIn("keep the same pose in every cell", text)
        self.assertFalse(any("换了姿势" in w for w in plan["warnings"]), plan["warnings"])


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class Small(Base):
    """Low-priority items of the regression: issue-fix --json, 参考图 placeholder, "帧 帧", readme on approvals and 待辨认."""

    def py(self, code):
        import subprocess
        import textwrap
        head = "import sys, json\nsys.path[:0] = [sys.argv[1], sys.argv[1] + '/workbench']\n"
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", head + textwrap.dedent(code), str(SCRIPTS)], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, cwd=self.base, timeout=600)
        if r.returncode:
            self.fail(r.stderr)
        return json.loads([x for x in r.stdout.splitlines() if x.strip()][-1])

    def test_issue_fix_answers_json(self):
        design, _ = self.project(drawn=range(20))
        log = design / "workbench" / "issues.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps(dict(t="2026-12-18 03:00:00", op="open", by="user", asset="character", unit="跑步", frames=[9],
                                       marks=[dict(frame=9, x=262, y=330, r=5)], note="手不对", issue=1), ensure_ascii=False) + "\n", "utf-8")
        r = self.json_cli("issue-fix", PID, "1", "改了手")
        self.assertEqual((r["issue"], r["status"], r["frames"], r["note"]), (1, "fixed", [10], "改了手"))
        self.assertEqual(self.json_cli("issues", PID)["issues"][0]["status"], "fixed")

    def test_placeholder_reference_reads_as_not_given(self):
        design, _ = self.project()
        data = json.loads((design / "patch.json").read_text("utf-8"))
        data["character"]["reference_image"] = "TODO path"
        (design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        self.assertNotIn("TODO path", self.json_cli("status", PID)["references"])
        text = self.run_cli("resume", PID).stdout
        self.assertNotIn("TODO", text.split("参考图")[-1].splitlines()[0] if "参考图" in text else "")
        self.assertIn("参考图：未提供", text)

    def test_frame_lists_say_frame_once(self):
        r = self.py("""
            from dnfmodel import export, cli
            print(json.dumps([export._frames(range(1, 33)), export._frames([3, 4]), "第 " + cli._frames_text(list(range(1, 33))) + " 帧"],
                             ensure_ascii=False))
        """)
        for text in r:
            self.assertNotIn("帧 帧", text)
            self.assertNotIn("帧帧", text)
        self.assertEqual(r[1], "第 3、4 帧")
        self.assertTrue(r[0].startswith("第 1、2") and r[0].endswith("等 32 帧"), r[0])

    def manifest(self):
        return self.py("""
            from dnfmodel import export, common
            print(json.dumps(export.stage_manifest('flowchar', common.patch_data('flowchar')), ensure_ascii=False))
        """)

    def test_readme_says_an_old_approval_needs_another_look(self):
        """D-7: the approval of an older version (no pixels recorded) does not count; the export readme must say so."""
        design, _ = self.project(drawn=range(20))
        (design / "production.json").write_text(json.dumps(dict(approved_actions={"待机": dict(t="2026-12-18 00:31:00", source="user",
                                                                                              note="小样确认")}), ensure_ascii=False), "utf-8")
        m = self.manifest()
        self.assertIn("待机", m["reapprove"])
        self.assertTrue(any("待机" in p and "再看一眼" in p for p in m["player_notes"]), m["player_notes"])

    def test_readme_names_the_unnamed_groups(self):
        """D-11: groups still called 待辨认 are mentioned to the player."""
        design, _ = self.project(drawn=range(20))
        clips = json.loads((design / "clips.json").read_text("utf-8"))
        clips["clips"].append(dict(name="待辨认 1", action="待辨认 1", start=16, end=19, inferred=True))
        clips["clips"][3]["end"] = 15
        (design / "clips.json").write_text(json.dumps(clips, ensure_ascii=False), "utf-8")
        m = self.manifest()
        self.assertEqual(m["unnamed"], ["待辨认 1"])
        self.assertTrue(any("自动分的段" in p for p in m["player_notes"]), m["player_notes"])
        self.assertTrue(any("待辨认 1" in n for n in m["notes"]), m["notes"])

    def test_nothing_to_say_when_approvals_hold_and_groups_are_named(self):
        self.project(drawn=range(20))
        m = self.manifest()
        self.assertEqual((m["reapprove"], m["unnamed"], m["player_notes"]), ([], [], []))


class AniCatalogueAbsent(unittest.TestCase):
    """An installed package has no output/ani_workbench_v01: timing degrades to the shipped preset or an inference."""

    def test_no_catalogue_anywhere(self):
        import tempfile
        import types
        from unittest import mock
        kit = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "dnf-character-patch" / "scripts"
        sys.path.insert(0, str(kit))
        from kit import class_survey
        with tempfile.TemporaryDirectory() as empty:
            fake_env = types.SimpleNamespace(WORK=empty, TOOL=empty)
            with mock.patch.object(class_survey, "_env", return_value=fake_env):
                self.assertIsNone(class_survey._local("output/ani_workbench_v01/catalog.json"))
                skel = types.SimpleNamespace(id="nobody_at", short="nobody", frames=12, cls="nobody", equipment="equipment")
                clips = [dict(name="待机", action="待机", start=0, end=3)]
                timing = class_survey.ani_timing(skel, clips)
        self.assertEqual(timing["source"], "none")
        self.assertIsNone(timing["reference"])
        self.assertEqual(timing["animations"], [])
        self.assertTrue(timing["note"].startswith("推断"), timing["note"])
        self.assertEqual(timing["per_slot"], {})


if __name__ == "__main__":
    unittest.main()
