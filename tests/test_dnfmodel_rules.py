"""One set of motion rules for the sheet prompt, the motion checks and the agent's review (part B, 赤燕 regressions).

The three prompt and layout defects of the 赤燕 acceptance are reproduced on a synthetic female fighter project laid out like
the client's 136-slot skeleton (only the frames a test needs have reference pictures):

- the ordinary jump prompt asked for steady feet and a walking arm swing (it got the "core" hint of a walk);
- a repair of frames 19 and 25 was written as "frames 19-25";
- frame 49 (the last frame of the jump group) was put into the fall sheet, mixing standing and lying figures in one row.

Also: the same action name gives different prompts per class, a class without a hand-written guide falls back to the generic
rules and says what is missing (never another class's frame numbers), and a project's own override wins.

The reference pictures are synthetic figures; nothing here judges art. Class facts are read from assets/motion_rules.json.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_flow import Base, figure  # noqa: E402

KIT = ROOT / ".claude" / "skills" / "dnf-character-patch" / "scripts"
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(ROOT / "scripts"))
from kit import motion as kmotion  # noqa: E402

SKILL = ROOT / "skills" / "dnfmodel"
FIGHTER = {"class": "fighter", "equipment": "equipment", "frames": 136}
SWORD = {"class": "swordman", "equipment": "atequipment", "frames": 246}
GUNNER = {"class": "gunner", "equipment": "atequipment", "frames": 143}
MAGE = {"class": "mage", "equipment": "equipment", "frames": 174}
PRIEST = {"class": "priest", "equipment": "equipment", "frames": 209}

# The female fighter's clips as the client preset names them (tool numbers from 0), first 52 slots.
FT_CLIPS = [("休闲待机", 0, 3), ("战斗待机", 4, 8), ("走路", 9, 16), ("奔跑", 17, 24), ("受击", 25, 26), ("倒地", 27, 31),
            ("蹲下与拾取", 32, 33), ("肩撞与冲击", 34, 39), ("肩撞与冲击", 40, 41), ("跳跃", 42, 47), ("跳跃", 48, 48),
            ("空中攻击", 49, 51)]
LYING = range(27, 32)          # 倒地: frames 28-32 lie on the ground in the original
TUCKED = (44, 45, 46)           # 跳跃: frames 45-47 tuck the legs up

# Words that pin the feet or swing the arms like a walk: never in a jump or airborne prompt.
FORBIDDEN_IN_AIR = re.compile(r"steady|planted|same spots|stay put|stand still|feet stay|arm swings|swings opposite|free arm",
                              re.IGNORECASE)


def lying(height, width, color):
    return figure(height, width, color).rotate(90, expand=True)


def motion_block(prompt):
    """The per-action lines of the model prompt (between the hems line and 'Draw the whole figure')."""
    start = prompt.index("never lead.")
    return prompt[start:prompt.index("Draw the whole figure")]


class Fighter(Base):
    """A female fighter project with the 136-slot frame count and the client's clip names."""

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(frames=52)
        data = json.loads((self.design / "patch.json").read_text("utf-8"))
        data["frames"] = 136
        (self.design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        (self.design / "clips.json").write_text(json.dumps(dict(clips=[dict(name=n, action=n, start=s, end=e) for n, s, e in FT_CLIPS]),
                                                           ensure_ascii=False), "utf-8")
        ref = self.work / "materials" / "flowchar_source" / "reference_composite" / "frames"
        for k in LYING:
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(lying(120, 50, (90, 90, 120, 255)), (190, 380 - 70))
            world.save(ref / f"{k:04d}.png")
        for k in TUCKED:
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(70, 50, (90, 90, 120, 255)), (225, 370 - 70))
            world.save(ref / f"{k:04d}.png")

    def patch(self, **changes):
        data = json.loads((self.design / "patch.json").read_text("utf-8"))
        data.update(changes)
        (self.design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")

    def plan(self, *args):
        r = self.json_cli("sheet", "plan", "flowchar", *args)
        r["prompt_text"] = (self.work / r["prompt"]).read_text("utf-8")
        r["record"] = json.loads((self.work / r["folder"] / "batch.json").read_text("utf-8"))
        return r


class JumpPrompt(Fighter):

    def test_jump_prompt_never_pins_the_feet_or_swings_the_arms_like_a_walk(self):
        """赤燕: the jump sheet said 'steady shoulders and feet ... the free arm swings against the leg'."""
        r = self.plan("--clip", "跳跃", "--clip", "空中攻击", "--batch", "jump")
        block = motion_block(r["prompt_text"])
        self.assertIn("跳跃", block)
        self.assertIsNone(FORBIDDEN_IN_AIR.search(block), block)
        self.assertIn("no walking arm swing", block.lower())
        self.assertNotIn("tier", block)
        # Rules are spatial and phase relations in words: the numeric tracks stay with the checks and the agent.
        self.assertIsNone(re.search(r"\d+\s*px|\[\s*0\s*,", block), block)

    def test_idle_keeps_its_planted_feet(self):
        r = self.plan("--clip", "休闲待机", "--batch", "idle")
        block = motion_block(r["prompt_text"])
        self.assertIn("planted", block, "an idle still asks for planted feet")
        self.assertIn("different heights", block, "and the female fighter's own idle keeps the two foot heights")


class FrameNumbers(Fighter):

    def test_sparse_repair_frames_are_written_one_by_one(self):
        """赤燕: frames 19 and 25 of the run were redrawn on their own and the prompt said 'frames 19-25'."""
        for k in range(17, 25):
            Image.open(self.work / "materials" / "flowchar_source" / "reference_composite" / "frames" / "0000.png").save(
                self.native / f"{k:04d}.png")
        r = self.plan("--slots", "18,24", "--batch", "sprintfix")
        text = r["prompt_text"]
        self.assertNotRegex(text, r"19\s*[-–~]\s*25")
        self.assertIn("19、25", text, "the agent's index names each frame")
        self.assertRegex(text, r"frames 19 and 25")
        cells = r["record"]["cells"]
        self.assertEqual([(c["index"], c["frame"], c["slot"], c["action"]) for c in cells], [(1, 19, 18, "奔跑"), (2, 25, 24, "奔跑")])
        self.assertEqual(r["warnings"], [], "a repair inside a drawn group is not a split")
        self.assertTrue(any("局部返修" in n and "18–25" in n for n in r["notes"]), r["notes"])

    def test_frames_text(self):
        from dnfmodel import sheet
        self.assertEqual(sheet.frames_text([19, 25]), "19、25")
        self.assertEqual(sheet.frames_text([43, 44, 45, 46, 49]), "43–46、49")
        self.assertEqual(sheet.frames_text([5, 6]), "5、6")
        self.assertEqual(sheet.frames_text([7]), "7")
        self.assertEqual(sheet.frames_text([1, 2, 3], en=True), "1-3")
        self.assertEqual(sheet.frames_text([19, 25], en=True), "19 and 25")


class Batches(Fighter):

    def test_frame_49_stays_with_the_jump(self):
        """赤燕: frame 49 (the last frame of the jump group) was put into the fall sheet."""
        fall = self.plan("--clip", "受击", "--clip", "倒地", "--batch", "fall")
        self.assertNotIn(48, fall["slots"])
        self.assertEqual(sorted(fall["slots"]), list(range(25, 32)))
        jump = self.plan("--clip", "跳跃", "--batch", "jump")
        self.assertIn(48, jump["slots"], "frame 49 belongs to the jump group")
        self.assertEqual(jump["warnings"], [])

    def test_a_frame_stuffed_into_another_sheet_is_warned_and_rows_never_mix_poses(self):
        r = self.plan("--slots", "25-31,48", "--batch", "fall2")
        self.assertTrue(any("跳跃" in w and "49" in w and "43–48" in w for w in r["warnings"]), r["warnings"])
        self.assertIn("注意", r["prompt_text"])
        record = r["record"]
        rows = {}
        for c in record["cells"]:
            rows.setdefault(c["row"], set()).add(c["pose"])
        self.assertTrue(all(len(kinds) == 1 for kinds in rows.values()), rows)
        self.assertEqual(record["rows"], 2)
        lying_cells = [c["slot"] for c in record["cells"] if c["pose"] == "lying"]
        self.assertEqual(lying_cells, list(LYING))
        # The reading order of the cells is the order import cuts them in.
        self.assertEqual(record["slots"], [c["slot"] for c in sorted(record["cells"], key=lambda c: c["index"])])
        self.assertEqual(record["slots"], [25, 26, 48, 27, 28, 29, 30, 31])
        # Every cell knows its frame, action and place.
        c = next(c for c in record["cells"] if c["slot"] == 48)
        self.assertEqual((c["frame"], c["action"], c["row"], c["col"]), (49, "跳跃", 1, 3))
        self.assertIn("第 49 帧", r["prompt_text"])

    def test_a_drawn_frame_riding_along_in_another_actions_sheet_is_filler(self):
        """Even when the jump is drawn, redrawing frame 49 inside the fall sheet is filler, not a repair."""
        for k in range(42, 49):
            Image.open(self.work / "materials" / "flowchar_source" / "reference_composite" / "frames" / "0000.png").save(
                self.native / f"{k:04d}.png")
        mixed = self.plan("--slots", "25-31,48", "--batch", "mixed")
        self.assertTrue(any("跳跃" in w and "凑数" in w and "--slots 48" in w for w in mixed["warnings"]), mixed["warnings"])
        alone = self.plan("--slots", "48", "--batch", "alone")
        self.assertEqual(alone["warnings"], [])
        self.assertTrue(any("局部返修" in n for n in alone["notes"]))

    def test_one_pose_kind_keeps_the_plain_grid(self):
        r = self.plan("--clip", "走路", "--batch", "walk")
        self.assertEqual(r["record"]["slots"], list(range(9, 17)))
        self.assertEqual((r["record"]["cols"], r["record"]["rows"]), (4, 2))


class Classes(Fighter):

    def test_same_action_name_gets_each_class_its_own_prompt(self):
        fighter = self.plan("--clip", "战斗待机", "--batch", "a")
        self.assertIn("bounce", motion_block(fighter["prompt_text"]))
        self.patch(**{"class": "mage", "frames": 174})
        clips = [("默认走路", 0, 9), ("待机站立", 10, 13), ("战斗待机", 14, 17), ("战斗跑", 18, 21)]  # the mage's own segments
        (self.design / "clips.json").write_text(json.dumps(dict(clips=[dict(name=n, action=n, start=s, end=e) for n, s, e in clips]),
                                                           ensure_ascii=False), "utf-8")
        mage = self.plan("--clip", "战斗待机", "--batch", "b")
        block = motion_block(mage["prompt_text"])
        self.assertNotIn("bounce", block, "the mage's battle stance does not bob: the class rule replaces the family's")
        self.assertIn("identical in every cell", block)
        self.assertIn("女魔法师", mage["prompt_text"])
        self.assertIn("references/professions/mage.md", mage["prompt_text"])

    def test_rules_switch_per_class(self):
        sword = kmotion.rules_for("叉腰待机", SWORD)
        self.assertEqual((sword["class_label"], sword["source"]), ("女鬼剑士", "class"))
        self.assertTrue(any("face" in p and "identical" in p for p in sword["prompt"]), sword["prompt"])
        self.assertEqual(sword["class_frames"], [10, 13])
        self.assertEqual(kmotion.rules_for("叉腰待机", FIGHTER)["source"], "family", "the fighter has no such action")
        slide = kmotion.rules_for("滑铲", GUNNER)
        self.assertTrue(any("裙" in t and "靴" in t for t in slide["known"]), slide["known"])
        self.assertEqual(slide["class_frames"], [83, 84])
        mage = kmotion.rules_for("待机站立", MAGE)
        self.assertTrue(any("heel" in p for p in mage["prompt"]))
        self.assertFalse(any("do not lift" in p for p in mage["prompt"]), "the family's 'do not lift' is replaced for the mage")
        # An action found by its frames when the project named it differently.
        hip = kmotion.rules_for("叉腰站", SWORD, slots=range(9, 13))
        self.assertEqual((hip["source"], hip["class_frames"]), ("class", [10, 13]))

    def test_every_class_fact_names_its_source_and_guesses_say_so(self):
        rules = kmotion.load_rules()
        self.assertGreaterEqual(rules["version"], 2)
        for role, entry in rules["classes"].items():
            self.assertTrue((SKILL / entry["guide"]).is_file(), entry["guide"])
            facts = list(entry.get("notes", []))
            for name, action in entry["actions"].items():
                for kind in ("known", "inferred"):
                    facts += [dict(item, kind=kind) for item in action.get(kind, [])]
                if "frames" in action:
                    lo, hi = action["frames"]
                    self.assertTrue(1 <= lo <= hi <= entry["frames"], (role, name))
            for f in facts:
                self.assertTrue(f.get("source"), (role, f))
                self.assertIn(f["kind"], ("known", "inferred"))
                if f["kind"] == "inferred":
                    self.assertIn("待验证", f["text"], (role, f))
        self.assertTrue((SKILL / rules["generic_guide"]).is_file())
        r = kmotion.rules_for("跳跃", FIGHTER)
        self.assertTrue(all(f["source"] for f in r["facts"]))
        self.assertEqual({f["kind"] for f in r["facts"]} - {"known", "inferred"}, set())

    def test_a_class_without_a_guide_degrades_and_says_what_is_missing(self):
        priest = kmotion.rules_for("跳跃", PRIEST)
        self.assertEqual((priest["guide"], priest["class_frames"], priest["known"]), (None, None, []))
        self.assertEqual(priest["fallback_guide"], "references/professions/generic.md")
        self.assertIn("没有手写的动作指南", priest["gap"])
        self.patch(**{"class": "priest", "frames": 209})
        r = self.plan("--clip", "跳跃", "--batch", "priest")
        text = r["prompt_text"]
        self.assertIn("没有手写的动作指南", text)
        self.assertIn("references/professions/generic.md", text)
        for fact in kmotion.rules_for("跳跃", FIGHTER)["known"] + kmotion.rules_for("跳跃", FIGHTER)["inferred"]:
            self.assertNotIn(fact, text, "never another class's facts or frame numbers")
        generic = (SKILL / "references" / "professions" / "generic.md").read_text("utf-8")
        self.assertIn("不借用", generic)


class ProjectOverride(Fighter):

    def test_the_projects_own_rule_wins(self):
        self.patch(motion_rules={"跳跃": {"prompt": ["Her cape opens like wings at the top of the jump."],
                                        "known": ["玩家要求起跳时披风张开"]},
                                 "蹲下与拾取": {"family": "idle", "loop": False}})
        r = self.plan("--clip", "跳跃", "--clip", "蹲下与拾取", "--batch", "own")
        block = motion_block(r["prompt_text"])
        self.assertIn("cape opens like wings", block)
        jump = kmotion.rules_for("跳跃", json.loads((self.design / "patch.json").read_text("utf-8")))
        self.assertEqual(jump["source"], "project")
        self.assertIn("玩家要求起跳时披风张开", jump["known"])
        self.assertTrue(any(f["source"] == "project" for f in jump["facts"]))
        crouch = kmotion.rules_for("蹲下与拾取", json.loads((self.design / "patch.json").read_text("utf-8")))
        self.assertEqual((crouch["family"], crouch["loop"]), ("idle", False))
        replaced = kmotion.rules_for("跳跃", dict(FIGHTER, motion_rules={"跳跃": {"prompt": ["Only this."], "prompt_replace": True}}))
        self.assertEqual(replaced["prompt"], ["Only this."])


if __name__ == "__main__":
    unittest.main()
