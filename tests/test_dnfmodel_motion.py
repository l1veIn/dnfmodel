"""Motion review against the class's original (round 3, 赤燕 female fighter).

Synthetic tracks stand for measurements: feet that drift where the original stands still, an upper body locked where the
original breathes, a heel lift the original has too (no finding), a jump that leaves the ground (no finding) and one whose
feet stay on the ground line, a single-frame head jump, a loop seam, a hidden face (no data, never "pass"), a whole group moved
off the original. The end-to-end cases run the command on a synthetic project: the report, frames bound by their pixels,
the agent's review, a one-frame import judged with its neighbours, and the rules switching per class.

No game client: the originals are measured from the reference composites (lower confidence, as the report says).
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT, Workspace  # noqa: E402,F401
from test_dnfmodel_flow import Base, figure  # noqa: E402

KIT = ROOT / ".claude" / "skills" / "dnf-character-patch" / "scripts"
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(ROOT / "scripts"))
from kit import motion as kmotion, motion_tracks  # noqa: E402

FIGHTER = {"class": "fighter", "equipment": "equipment", "frames": 136}


def rows(feet=None, head=None, torso=None, bottom=None, box_x=None, n=None):
    """Measurement rows like image_track gives: feet as [[left bottom, right bottom], ...] or None, head/torso offsets."""
    n = n or len(feet or head or bottom or box_x)
    out = []
    for k in range(n):
        f = feet[k] if feet else None
        row = dict(feet=[dict(x=232, bottom=f[0]), dict(x=258, bottom=f[1])] if f else [],
                   head=None if head is None else head[k], torso=None if torso is None else torso[k],
                   bottom=(bottom[k] if bottom else (max(f) if f else 385)),
                   box=[(box_x[k] if box_x else 230) - 30, 260, (box_x[k] if box_x else 230) + 30, 386], source={})
        if row["feet"] == [] and bottom:
            row["feet"] = [dict(x=245, bottom=bottom[k])]
        out.append(row)
    return out


def check(name, orig, new, rule_data=FIGHTER, slots=None):
    from dnfmodel import motion
    slots = slots or list(range(len(orig)))
    rule = kmotion.rules_for(name, rule_data)
    return motion.check_group(name, slots, orig, new, rule, [slots[0] + 1, slots[-1] + 1])


IDLE_HEAD = [[0, 0], [0, 0], [0, 1], [0, 1]]
BATTLE_HEAD = [[0, 0], [1, 0], [2, 1], [1, 2], [0, 1]]
RUN_HEAD = [[0, 0], [1, -1], [2, -3], [1, -2]] * 2


class Checks(unittest.TestCase):

    def test_feet_that_drift_where_the_original_stands_still(self):
        """赤燕 frames 1-4: the original's feet stay at 385/380, the drawing's go [386,385,386,387]/[385,384,385,386]."""
        orig = rows(feet=[[385, 380]] * 4, head=IDLE_HEAD, torso=IDLE_HEAD)
        new = rows(feet=[[386, 385], [385, 384], [386, 385], [387, 386]], head=IDLE_HEAD, torso=IDLE_HEAD)
        found, states = check("休闲待机", orig, new)
        self.assertEqual(states["feet_planted"], "flag")
        feet = [f for f in found if f["check"] == "feet_planted"]
        self.assertEqual(len(feet), 2, "each screen-side foot is judged on its own")
        self.assertIn("画面左侧脚", feet[0]["expected"])
        self.assertIn("两脚同向", feet[0]["actual"], "both feet moving together is named: the whole frame bobs, no foot lifts")
        self.assertEqual(feet[0]["frames"], [1, 4])

    def test_the_originals_own_heel_lift_is_no_finding(self):
        """Mage specific idle: a heel may rise. The drawing doing what the original does is not drift."""
        lift = [[385, 380], [385, 378], [385, 376], [385, 378]]
        found, states = check("休闲待机", rows(feet=lift, head=IDLE_HEAD), rows(feet=lift, head=IDLE_HEAD))
        self.assertEqual(states["feet_planted"], "pass")
        self.assertFalse([f for f in found if f["check"] == "feet_planted"])

    def test_one_pixel_of_noise_is_no_finding(self):
        """No false alarms on a faithful drawing: one pixel of measuring noise on feet, head and torso."""
        orig = rows(feet=[[384, 384]] * 5, head=BATTLE_HEAD, torso=BATTLE_HEAD)
        noisy = [[x + (k % 2), y] for k, (x, y) in enumerate(BATTLE_HEAD)]
        new = rows(feet=[[384, 384], [385, 384], [384, 385], [384, 384], [385, 384]], head=noisy, torso=BATTLE_HEAD)
        found, states = check("战斗待机", orig, new)
        self.assertEqual(found, [], found)
        self.assertTrue(all(v == "pass" for v in states.values()), states)

    def test_an_upper_body_locked_where_the_original_breathes(self):
        walk = [[0, 0], [0, -1], [0, -2], [0, -1]] * 2
        found, states = check("走路", rows(bottom=[385] * 8, head=walk, torso=walk), rows(bottom=[385] * 8, head=[[0, 0]] * 8,
                                                                                         torso=[[0, 0]] * 8))
        self.assertEqual(states["head_rhythm"], "flag")
        self.assertIn("锁死", next(f for f in found if f["check"] == "head_rhythm")["suggestion"])

    def test_a_single_frame_head_jump_names_the_two_frames(self):
        jumped = [list(p) for p in BATTLE_HEAD]
        jumped[2] = [2, 7]
        found, states = check("战斗待机", rows(feet=[[384, 384]] * 5, head=BATTLE_HEAD), rows(feet=[[384, 384]] * 5, head=jumped),
                              slots=[4, 5, 6, 7, 8])
        jumps = [f for f in found if f["check"] == "jumps"]
        self.assertEqual(states["jumps"], "flag")
        self.assertIn([6, 7], [f["frames"] for f in jumps], "player frame numbers of the two frames around the jump")

    def test_a_loop_seam_between_last_and_first(self):
        last = [list(p) for p in RUN_HEAD]
        last[-1] = [1, 6]
        found, _ = check("奔跑", rows(bottom=[378, 381, 386, 387, 376, 380, 385, 385], head=RUN_HEAD),
                         rows(bottom=[378, 381, 386, 387, 376, 380, 385, 385], head=last), slots=list(range(17, 25)))
        seam = [f for f in found if f["check"] == "seam"]
        self.assertTrue(seam, found)
        self.assertEqual(seam[0]["frames"], [25, 18], "the seam is the last frame back to the first")
        # A jump is played once: the same step between last and first is no seam.
        found, _ = check("跳跃", rows(bottom=[385] * 8, head=RUN_HEAD), rows(bottom=[385] * 8, head=last))
        self.assertFalse([f for f in found if f["check"] == "seam"])

    def test_a_hidden_face_is_no_data_not_a_pass(self):
        """Occlusion: the face cannot be followed in one frame. The check says no_data; it never reads as passed."""
        hidden = [list(p) for p in BATTLE_HEAD]
        hidden[3] = None
        found, states = check("战斗待机", rows(feet=[[384, 384]] * 5, head=BATTLE_HEAD), rows(feet=[[384, 384]] * 5, head=hidden))
        self.assertEqual(states["head_rhythm"], "no_data")
        self.assertEqual(states["jumps"], "no_data")

    def test_a_normal_jump_leaves_the_ground_and_landing_comes_back(self):
        air = [385, 372, 340, 330, 345, 372, 385]
        found, states = check("跳跃", rows(bottom=air, head=[[0, 0]] * 7), rows(bottom=[a + (1 if k % 2 else 0) for k, a in enumerate(air)],
                                                                             head=[[0, 0]] * 7))
        self.assertEqual(states["jump_phases"], "pass", found)
        # Feet locked on the ground line in the air: the jump prompt of 赤燕 said "steady feet".
        found, states = check("跳跃", rows(bottom=air, head=[[0, 0]] * 7), rows(bottom=[385] * 7, head=[[0, 0]] * 7),
                              slots=list(range(42, 49)))
        self.assertEqual(states["jump_phases"], "flag")
        self.assertEqual(next(f for f in found if f["check"] == "jump_phases")["frames"], [44, 45, 46, 47, 48])
        self.assertNotIn("feet_planted", kmotion.rules_for("跳跃", FIGHTER)["checks"], "a jump never checks planted feet")

    def test_running_needs_its_airborne_frames(self):
        run = [378, 381, 386, 387, 376, 380, 385, 385]
        found, states = check("奔跑", rows(bottom=run, head=RUN_HEAD), rows(bottom=[386] * 8, head=RUN_HEAD), slots=list(range(17, 25)))
        self.assertEqual(states["support"], "flag")
        self.assertIn(18, next(f for f in found if f["check"] == "support")["frames"])
        found, states = check("奔跑", rows(bottom=run, head=RUN_HEAD), rows(bottom=run, head=RUN_HEAD))
        self.assertEqual((states["support"], states["half_cycles"]), ("pass", "pass"))

    def test_a_whole_group_moved_off_the_original_is_not_hidden(self):
        """Relative motion can match while the whole group stands 12 px aside: the absolute check still says so."""
        found, states = check("战斗待机", rows(feet=[[384, 384]] * 5, head=BATTLE_HEAD), rows(feet=[[384, 384]] * 5, head=BATTLE_HEAD,
                                                                                           box_x=[242] * 5))
        self.assertEqual(states["absolute"], "flag")


class Tracks(unittest.TestCase):

    def test_two_feet_are_read_per_screen_side(self):
        world = Image.new("RGBA", (500, 500))
        world.alpha_composite(figure(120, 50, (200, 60, 60, 255)), (220, 266))
        row = motion_tracks.image_track([world])[0]
        self.assertEqual(len(row["feet"]), 2)
        self.assertLess(row["feet"][0]["x"], row["feet"][1]["x"])
        self.assertEqual(row["feet"][0]["bottom"], 385)

    def test_the_head_is_followed_from_the_originals_face(self):
        """With the original's face per frame as a prior, the new figure's head offset follows it, not the hair outline."""
        frames = []
        for dy in (0, -2, -4, -2):
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(120, 50, (200, 60, 60, 255)), (220, 266 + dy))
            frames.append(world)
        face = [[245, 275], [245, 273], [245, 271], [245, 273]]
        track = motion_tracks.image_track(frames, priors=dict(head=face))
        self.assertEqual([r["head"][1] for r in track], [0, -2, -4, -2])
        self.assertEqual(track[0]["source"]["head"], "prior")


class Rules(unittest.TestCase):

    def test_one_rule_per_action_for_prompt_check_and_review(self):
        jump = kmotion.rules_for("跳跃", FIGHTER)
        text = " ".join(jump["prompt"]).lower()
        self.assertNotIn("steady", text, "a jump prompt never asks for steady feet")
        self.assertIn("no walking arm swing", text, "and says the arms do not swing like a walk")
        self.assertIn("jump_phases", jump["checks"])
        self.assertFalse(jump["loop"])
        idle = kmotion.rules_for("休闲待机", FIGHTER)
        self.assertIn("feet_planted", idle["checks"])
        self.assertTrue(idle["known"], "the female fighter's idle has measured facts")

    def test_rules_switch_per_class_and_degrade_without_a_guide(self):
        mage = kmotion.rules_for("待机站立", {"class": "mage", "equipment": "equipment", "frames": 174})
        self.assertEqual(mage["class_label"], "女魔法师")
        self.assertNotEqual(mage["known"], kmotion.rules_for("休闲待机", FIGHTER)["known"])
        self.assertTrue(any("脚跟" in t for t in mage["known"] + mage["inferred"]), mage)
        priest = kmotion.rules_for("待机", {"class": "priest", "equipment": "equipment", "frames": 209})
        self.assertIsNone(priest["guide"])
        self.assertEqual((priest["known"], priest["class_frames"]), ([], None), "never another class's frame numbers")
        self.assertIn("没有手写的动作指南", priest["gap"])
        other = kmotion.rules_for("休闲待机", dict(FIGHTER, frames=140))
        self.assertIn("职业帧号不适用", other["gap"])

    def test_a_project_overrides_one_action(self):
        data = dict(FIGHTER, motion_rules={"蹲下与拾取": {"family": "idle", "loop": False, "notes": ["拾取时脚不动"]}})
        r = kmotion.rules_for("蹲下与拾取", data)
        self.assertEqual((r["family"], r["loop"], r["source"], r["notes"]), ("idle", False, "project", ["拾取时脚不动"]))


class Report(Base):

    def drawn_idle(self, bob=(0, 0, 0, 0)):
        design, native = self.project(drawn=())
        for k in range(4):
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(120, 50, (200, 60, 60, 255), lean=k % 4), (225, 260 + bob[k]))
            world.save(native / f"{k:04d}.png")
        return design, native

    def run_py(self, code):
        return subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ROOT / "scripts")], capture_output=True, text=True,
                              encoding="utf-8", env=self.env, check=True).stdout

    def motion(self, *args, ok=True):
        return json.loads(self.run_cli("motion", "flowchar", *args, "--json", ok=ok).stdout)

    def test_report_marks_undrawn_and_finds_a_bobbing_idle(self):
        design, native = self.drawn_idle(bob=(0, 1, 0, -1))
        r = self.motion()
        groups = {g["action"]: g for g in r["groups"]}
        self.assertEqual(r["original"]["source"], "composite", "no client: measured on the composites, and said so")
        self.assertEqual(groups["跑步"]["state"], "not_drawn")
        self.assertTrue(all(v == "no_data" for v in groups["跑步"]["checks"].values()), "undrawn is never a pass")
        self.assertEqual(groups["待机"]["state"], "flag")
        f = groups["待机"]["findings"][0]
        for key in ("expected", "actual", "confidence", "suggestion", "evidence", "id", "status", "frames"):
            self.assertIn(key, f)
        self.assertTrue((self.work / f["evidence"]).is_file())
        self.assertTrue((design / "motion" / "report.md").is_file())
        self.assertIn("ANI", groups["待机"]["sequence"]["order"], "the play order is marked as inferred")

    def test_a_faithful_drawing_passes_and_a_changed_frame_is_stale(self):
        design, native = self.drawn_idle()
        r = self.motion()
        self.assertEqual({g["action"]: g["state"] for g in r["groups"]}["待机"], "pass", r["groups"][0])
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); from dnfmodel import motion; "
                "print(json.dumps(motion.current_state('flowchar')))")
        state = json.loads(self.run_py(code))
        self.assertEqual(state["待机"], "pass")
        self.assertEqual(state["跑步"], "unchecked")
        world = Image.new("RGBA", (500, 500))
        world.alpha_composite(figure(120, 50, (60, 60, 200, 255)), (225, 260))
        world.save(native / "0002.png")
        self.assertEqual(json.loads(self.run_py(code))["待机"], "stale", "a redrawn frame makes its group unchecked again")

    def test_the_agents_review_is_bound_to_the_frames(self):
        design, native = self.drawn_idle(bob=(0, 1, 0, -1))
        ids = [f["id"] for f in next(g for g in self.motion()["groups"] if g["action"] == "待机")["findings"]]
        for fid in ids:
            self.run_cli("motion", "flowchar", "--review", fid, "--verdict", "ok", "--note", "看过证据图：脚跟抬起，原版也有")
        again = next(g for g in self.motion()["groups"] if g["action"] == "待机")
        self.assertEqual(again["findings"][0]["status"], "agent_ok")
        self.assertEqual(again["state"], "pass", "every finding looked at and accepted: the group passes")
        world = Image.new("RGBA", (500, 500))
        world.alpha_composite(figure(120, 50, (200, 60, 60, 255)), (225, 262))
        world.save(native / "0001.png")
        third = next(g for g in self.motion()["groups"] if g["action"] == "待机")
        self.assertTrue(all(f["status"] == "open" for f in third["findings"]), "a redraw voids the earlier look")
        out = self.run_cli("motion", "flowchar", "--review", fid, "--verdict", "ok", ok=False)
        self.assertIn("--note", out.stdout + out.stderr)

    def test_one_redrawn_frame_is_judged_with_its_neighbours(self):
        """Cross-batch: importing only frame 2 checks the whole idle group, frames 1-4, and lists groups still waiting."""
        design, native = self.drawn_idle()
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); from dnfmodel import sheet, plan; "
                "from dnfmodel.common import patch_data; "
                "print(json.dumps(sheet.motion_after('flowchar', 'flowchar', patch_data('flowchar'), [1, 9])))")
        r = json.loads(self.run_py(code))
        self.assertEqual(r["checked"], ["待机"])
        self.assertEqual(r["waiting"], ["跑步"])
        report = json.loads((design / "motion" / "report.json").read_text("utf-8"))
        idle = next(g for g in report["groups"] if g["action"] == "待机")
        self.assertEqual(idle["frames"], [1, 2, 3, 4])

    def test_original_summary_reads_without_any_drawing(self):
        self.project(drawn=())
        r = json.loads(self.run_cli("motion", "flowchar", "--original", "--json").stdout)
        self.assertEqual(len(r["groups"]), 4)
        self.assertIn("画面左", r["coords"] + "画面左")
        self.assertTrue((self.work / "design" / "flowchar" / "motion" / "原版动作.md").is_file())


if __name__ == "__main__":
    unittest.main()
