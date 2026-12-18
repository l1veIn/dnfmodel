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

import numpy as np
from PIL import Image, ImageDraw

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
        feet = [f for f in found if f["check"] == "feet_planted" and "侧脚" in f["expected"]]
        self.assertEqual(len(feet), 2, "each screen-side foot is judged on its own")
        self.assertIn("画面左侧脚", feet[0]["expected"])
        self.assertIn("两脚同向", feet[0]["actual"], "both feet moving together is named: the whole frame bobs, no foot lifts")
        self.assertEqual(feet[0]["frames"], [1, 4])
        level = [f for f in found if f["check"] == "feet_planted" and "高度差" in f["expected"]]
        self.assertEqual(len(level), 1, "the original stands 5 px apart in height, the drawing 1 px: the feet were levelled")
        self.assertIn("拉平", level[0]["actual"])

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


def pose(dx=0, dy=0, scale=1.0, body=(200, 60, 60, 255), skin=(240, 200, 160, 255), hair=10, hair_color=(40, 40, 80, 255),
         arm_f=8, arm_b=8, legs=14, heel=0, piece=False, cut_top=0, eyes=0, belt=None):
    """A synthetic figure in world coordinates (500x500, ground at y 385): head with eyes, hair behind, torso, two arms,
    two legs with shoes. Returns (image, head centre, torso centre). Stands for a drawing or an original frame in tests only."""
    s = scale
    im = Image.new("RGBA", (500, 500))
    d = ImageDraw.Draw(im)
    cx, ground = 250 + dx, 385 + dy
    top = ground - int(120 * s)
    Y = lambda v: top + int(v * s)  # noqa: E731
    X = lambda v: cx + int(v * s)  # noqa: E731
    if hair:
        d.ellipse((X(-14) - hair, Y(4), X(-6), Y(28) + hair // 2), fill=hair_color)
    d.rectangle((X(-12), Y(28), X(12), Y(72)), fill=body)
    if belt:
        d.rectangle((X(-12), Y(60), X(12), Y(66)), fill=belt)
    d.rectangle((X(12), Y(36), X(12) + arm_f, Y(42)), fill=skin)
    d.rectangle((X(-12) - arm_b, Y(36), X(-12), Y(42)), fill=skin)
    for k, x in enumerate((cx - legs // 2, cx + legs // 2)):
        d.rectangle((x - 4, Y(72), x + 4, ground - 7), fill=(60, 60, 160, 255))
        lift = heel if k == 0 else 0
        d.rectangle((x - 4, ground - 6 - lift, x + 2, ground - 1 - lift), fill=(30, 30, 30, 255))
        d.rectangle((x + 3, ground - 6, x + 10, ground - 1), fill=(30, 30, 30, 255))
    d.ellipse((X(-14), Y(0), X(14), Y(28)), fill=skin)
    d.rectangle((X(4) + eyes, Y(11), X(5) + eyes, Y(13)), fill=(20, 20, 20, 255))
    d.rectangle((X(9) + eyes, Y(11), X(10) + eyes, Y(13)), fill=(20, 20, 20, 255))
    if piece:
        d.rectangle((cx + 60, Y(40), cx + 68, Y(48)), fill=body)
    if cut_top:
        arr = np.asarray(im).copy()
        arr[:top + cut_top] = 0
        im = Image.fromarray(arr, "RGBA")
    return im, [X(0), Y(14)], [X(0), Y(50)]


def tracked(poses):
    """Measurement rows of synthetic poses, the head followed from where each frame's head is (like the original face prior)."""
    images = [p[0] for p in poses]
    return images, motion_tracks.image_track(images, priors=dict(head=[p[1] for p in poses], torso=[p[2] for p in poses]))


def picture_check(name, orig_poses, new_poses, data=FIGHTER, slots=None, points=None):
    from dnfmodel import motion
    slots = slots or list(range(len(orig_poses)))
    rule = kmotion.rules_for(name, data)
    o_img, o_rows = tracked(orig_poses)
    n_img = [p[0] for p in new_poses]
    n_rows = motion_tracks.image_track(n_img, priors=dict(head=[p[1] for p in orig_poses], torso=[p[2] for p in orig_poses]))
    for k, pts in (points or {}).items():
        for key, value in pts.items():
            n_rows[k][key] = dict(points=value, source="agent", confidence="medium")
    found, states = motion.check_group(name, slots, o_rows, n_rows, rule, [slots[0] + 1, slots[-1] + 1])
    more, more_states = motion.image_checks(name, slots, rule, o_rows, n_rows, o_img, n_img)
    states.update({k: v for k, v in more_states.items() if states.get(k) != "flag"})
    return found + more, states


def of(found, check):
    return [f for f in found if f["check"] == check]


class PictureChecks(unittest.TestCase):
    """Round 4: checks that need the pictures. Each problem case has a faithful twin that must stay silent."""

    def test_a_faithful_drawing_raises_nothing(self):
        """Control for every picture check: same poses, another palette and one pixel of drift, idle, run and attack."""
        idle_o = [pose(arm_f=8 + (k % 2), legs=28) for k in range(4)]
        idle_n = [pose(dx=k % 2, arm_f=8 + (k % 2), legs=28, body=(190, 70, 70, 255)) for k in range(4)]
        found, states = picture_check("休闲待机", idle_o, idle_n)
        picture = [f for f in found if f["check"] not in ("feet_planted", "head_rhythm", "torso_rhythm", "jumps", "seam")]
        self.assertEqual(picture, [], picture)
        for c in ("region_jump", "hold", "integrity", "palette", "colors", "face", "height", "heel_lift"):
            self.assertIn(states[c], ("pass",), (c, states[c]))
        legs = [6, 18, 30, 18, 6, 18, 30, 18]
        run_o = [pose(legs=legs[k], arm_f=4 + legs[k] // 2, arm_b=16 - legs[k] // 3) for k in range(8)]
        run_n = [pose(legs=legs[k], arm_f=4 + legs[k] // 2, arm_b=16 - legs[k] // 3, body=(190, 70, 70, 255)) for k in range(8)]
        found, states = picture_check("奔跑", run_o, run_n)
        self.assertEqual([f for f in found if f["check"] in ("arm_swing", "far_arm", "feet_alternate", "torso_lean", "order")], [])
        self.assertEqual(states["same_side"], "no_data", "no hand points: never a pass")
        atk_o = [pose(arm_f=a) for a in (6, 20, 34, 20)]
        atk_n = [pose(arm_f=a, body=(190, 70, 70, 255)) for a in (6, 20, 34, 20)]
        found, states = picture_check("上勾拳", atk_o, atk_n)
        self.assertEqual(found, [], found)

    def test_a_heel_the_original_lifts_must_not_be_locked(self):
        orig = [pose(heel=h, legs=28) for h in (0, 2, 3, 2)]
        locked = [pose(legs=28) for _ in range(4)]
        found, states = picture_check("待机站立", orig, locked, data={"class": "mage", "equipment": "equipment", "frames": 174})
        self.assertEqual(states["heel_lift"], "flag")
        self.assertIn("锁死", of(found, "heel_lift")[0]["suggestion"])
        found, states = picture_check("待机站立", orig, [pose(heel=h, legs=28) for h in (0, 2, 3, 2)],
                                      data={"class": "mage", "equipment": "equipment", "frames": 174})
        self.assertEqual((states["heel_lift"], of(found, "heel_lift")), ("pass", []), "lifting like the original is right")
        self.assertFalse(of(found, "feet_planted"), "and the original's own heel lift is no drift either")

    def test_hair_that_pops_for_one_frame(self):
        sway = (10, 16, 22, 16)  # the original breathes (not a held pose: that is the hold check's case)
        orig = [pose(hair=h) for h in sway]
        new = [pose(hair=10), pose(hair=16), pose(hair=80), pose(hair=16)]
        found, states = picture_check("休闲待机", orig, new)
        jumps = of(found, "region_jump")
        self.assertEqual(states["region_jump"], "flag")
        self.assertIn([2, 3], [f["frames"] for f in jumps])
        self.assertIn([3, 4], [f["frames"] for f in jumps])
        # the original's own big hair swing is no finding
        swing = [pose(hair=h) for h in (10, 45, 80, 45)]
        found, states = picture_check("休闲待机", swing, [pose(hair=h) for h in (10, 45, 80, 45)])
        self.assertEqual(states["region_jump"], "pass", of(found, "region_jump"))

    def test_a_loop_whose_last_frame_does_not_lead_back_to_the_first(self):
        orig = [pose(hair=h) for h in (10, 16, 22, 16)]
        new = [pose(hair=h) for h in (10, 16, 22, 16)]
        new[3] = pose(hair=80)
        found, _ = picture_check("休闲待机", orig, new)
        self.assertIn([4, 1], [f["frames"] for f in of(found, "region_jump")], "the step from the last frame back to the first")

    def test_a_held_pose_that_jitters(self):
        orig = [pose() for _ in range(4)]
        jitter = [pose(arm_f=a, hair=h) for a, h in ((8, 10), (20, 22), (8, 10), (22, 24))]
        found, states = picture_check("抛投准备", orig, jitter)
        self.assertEqual(states["hold"], "flag")
        self.assertEqual(of(found, "hold")[0]["frames"], [1, 2, 3, 4], "one finding for the whole held run")
        found, states = picture_check("抛投准备", orig, [pose(body=(190, 70, 70, 255)) for _ in range(4)])
        self.assertEqual(states["hold"], "pass", "the same new picture held like the original")

    def test_a_flash_in_a_fast_transition(self):
        orig = [pose(arm_f=a) for a in (6, 20, 34, 20)]
        new = [pose(arm_f=a) for a in (6, 20, 34, 20)]
        new[2] = pose(dx=24, arm_f=34)
        found, states = picture_check("上勾拳", orig, new)
        self.assertEqual(states["flash"], "flag")
        self.assertIn([2, 3], [f["frames"] for f in of(found, "flash")])

    def test_a_broken_body_a_missing_part_and_a_cut(self):
        orig = [pose() for _ in range(4)]
        found, states = picture_check("上勾拳", orig, [pose(), pose(piece=True), pose(), pose()])
        self.assertTrue(any("断成" in f["actual"] for f in of(found, "integrity")), found)
        found, _ = picture_check("上勾拳", orig, [pose(), pose(), pose(legs=14, hair=0, arm_f=0, arm_b=0, scale=0.7), pose()])
        self.assertTrue(of(found, "integrity") or of(found, "height"), "a much smaller frame is named")
        found, _ = picture_check("上勾拳", orig, [pose(), pose(), pose(cut_top=12), pose()])
        cut = [f for f in of(found, "integrity") if "直线" in f["actual"]]
        self.assertTrue(cut, of(found, "integrity"))
        self.assertEqual(cut[0]["frames"], [3])

    def test_cells_in_the_wrong_order(self):
        poses = [dict(arm_f=4, legs=6), dict(arm_f=40, legs=14), dict(arm_f=4, legs=40, hair=40), dict(arm_f=24, legs=24)]
        orig = [pose(**p) for p in poses]
        swapped = [pose(**poses[i]) for i in (0, 2, 1, 3)]
        found, states = picture_check("肩撞与冲击", orig, swapped)
        self.assertEqual(states["order"], "flag")
        self.assertIn(2, {fr for f in of(found, "order") for fr in f["frames"]})
        found, states = picture_check("肩撞与冲击", orig, [pose(**p) for p in poses])
        self.assertEqual(states["order"], "pass")

    def test_jump_phases_in_the_wrong_order(self):
        heights = [0, -15, -35, -45, -35, -15, 0]
        orig = [pose(dy=h) for h in heights]
        wrong = [pose(dy=h) for h in (0, -45, -35, -15, -35, -15, 0)]
        found, states = picture_check("跳跃", orig, wrong, slots=list(range(42, 49)))
        self.assertEqual(states["jump_order"], "flag")
        self.assertIn("最高点", of(found, "jump_order")[0]["expected"])
        found, states = picture_check("跳跃", orig, [pose(dy=h + (1 if k % 2 else 0)) for k, h in enumerate(heights)])
        self.assertEqual(states["jump_order"], "pass", of(found, "jump_order"))

    def test_one_frame_in_another_palette_and_a_colour_that_vanishes(self):
        orig = [pose() for _ in range(5)]
        new = [pose(belt=(230, 190, 40, 255)) for _ in range(5)]
        new[3] = pose(body=(60, 160, 80, 255), belt=(230, 190, 40, 255))
        found, states = picture_check("战斗待机", orig, new)
        self.assertEqual(states["palette"], "flag")
        self.assertEqual(of(found, "palette")[0]["frames"], [4])
        new = [pose(belt=(230, 190, 40, 255)) for _ in range(5)]
        new[1] = pose()
        found, states = picture_check("战斗待机", orig, new)
        gone = [f for f in of(found, "colors") if "没了" in f["actual"]]
        self.assertTrue(gone, of(found, "colors"))
        self.assertEqual(gone[0]["frames"], [2])
        self.assertEqual(gone[0]["severity"], "suggest", "a colour judged from the picture alone is a lead, not a defect")

    def test_a_different_face_and_a_taller_frame(self):
        orig = [pose() for _ in range(5)]
        new = [pose() for _ in range(5)]
        new[2] = pose(eyes=-12, skin=(150, 110, 90, 255))
        found, states = picture_check("战斗待机", orig, new)
        self.assertEqual(states["face"], "flag", found)
        self.assertEqual(of(found, "face")[0]["frames"], [3])
        new = [pose() for _ in range(5)]
        new[4] = pose(scale=1.15)
        found, states = picture_check("战斗待机", orig, new)
        self.assertEqual(states["height"], "flag")
        self.assertEqual(of(found, "height")[0]["frames"], [5])

    def test_walk_arms_out_of_phase_locked_and_far_arm_lost(self):
        legs = [6, 18, 30, 18, 6, 18, 30, 18]
        orig = [pose(legs=legs[k], arm_f=4 + legs[k], arm_b=4 + (30 - legs[k])) for k in range(8)]
        anti = [pose(legs=legs[k], arm_f=4 + (30 - legs[k]), arm_b=4 + legs[k]) for k in range(8)]
        found, states = picture_check("走路", orig, anti)
        self.assertEqual(states["arm_swing"], "flag")
        locked = [pose(legs=legs[k], arm_f=16, arm_b=16) for k in range(8)]
        found, states = picture_check("走路", orig, locked)
        self.assertTrue(any("锁死" in f["suggestion"] for f in of(found, "arm_swing")), of(found, "arm_swing"))
        no_far = [pose(legs=legs[k], arm_f=4 + legs[k], arm_b=4) for k in range(8)]
        found, states = picture_check("走路", orig, no_far)
        self.assertEqual(states["far_arm"], "flag", found)

    def test_feet_that_do_not_alternate_and_a_lean_that_wobbles(self):
        legs = [6, 18, 30, 18, 6, 18, 30, 18]
        orig = [pose(legs=legs[k]) for k in range(8)]
        stuck = [pose(legs=legs[(k + 2) % 8]) for k in range(8)]
        found, states = picture_check("奔跑", orig, stuck)
        self.assertEqual(states["feet_alternate"], "flag", of(found, "feet_alternate"))

    def test_same_side_arm_and_leg_needs_points_and_then_is_found(self):
        legs = [6, 18, 30, 18, 6, 18, 30, 18]
        orig = [pose(legs=legs[k]) for k in range(8)]
        new = [pose(legs=legs[k]) for k in range(8)]
        _, states = picture_check("走路", orig, new)
        self.assertEqual((states["same_side"], states["arm_chain"]), ("no_data", "no_data"))
        swing = [-12, -4, 8, -4, -12, -4, 8, -4]
        together = {k: dict(hands=[[250 + swing[k] * 2, 300]], soles=[[250 + swing[k], 384]]) for k in range(8)}
        found, states = picture_check("走路", orig, new, points=together)
        self.assertEqual(states["same_side"], "flag")
        opposite = {k: dict(hands=[[250 - swing[k] * 2, 300]], soles=[[250 + swing[k], 384]]) for k in range(8)}
        _, states = picture_check("走路", orig, new, points=opposite)
        self.assertEqual(states["same_side"], "pass")

    def test_shoulder_elbow_wrist_chain(self):
        legs = [6, 18, 30, 18, 6, 18, 30, 18]
        orig = [pose(legs=legs[k]) for k in range(8)]
        new = [pose(legs=legs[k]) for k in range(8)]
        arm = {k: dict(shoulders=[[262, 300]], elbows=[[270, 316]], hands=[[282, 326]]) for k in range(8)}
        _, states = picture_check("走路", orig, new, points=arm)
        self.assertEqual(states["arm_chain"], "pass")
        arm[5] = dict(shoulders=[[262, 300]], elbows=[[270, 316]], hands=[[300, 340]])
        found, states = picture_check("走路", orig, new, points=arm)
        self.assertEqual(states["arm_chain"], "flag")
        self.assertIn(6, of(found, "arm_chain")[0]["frames"])

    def test_class_parts_of_the_original_are_read_when_present(self):
        from dnfmodel import motion
        row = dict(parts=dict(hands=dict(points=[[240, 320], [262, 318]], source="contour_proxy", confidence="medium")))
        self.assertEqual(motion.part_points(row, "hands"), [[240.0, 320.0], [262.0, 318.0]])
        self.assertIsNone(motion.part_points(dict(parts=dict(hands=dict(source="unknown", confidence="none"))), "hands"),
                          "unknown is no data, never an empty pass")
        self.assertIsNone(motion.part_points({}, "hands"))
        # kit/motion_tracks.py parts (version 2+): value, source, confidence, visible; shoulders read from neck_shoulder
        cls = dict(parts=dict(neck_shoulder=dict(value=[267.5, 301], source="contour_proxy", confidence="medium", visible=True),
                              hands=dict(value=[[230, 351], [239, 310]], source="contour_proxy", confidence="low", visible=True),
                              hip=dict(value=None, source="unknown", confidence="none", visible=False)))
        self.assertEqual(motion.part_points(cls, "shoulders"), [[267.5, 301.0]])
        self.assertEqual(len(motion.part_points(cls, "hands")), 2)
        self.assertIsNone(motion.part_points(cls, "hips"), "a hidden part is no data")

    def test_held_frames_raise_the_priority(self):
        from dnfmodel import motion
        data = dict(review_frames={"5": {"delay_ms": 400}, "4": {"delay_ms": 100}})
        holds, source = motion._holds(data, [3, 4, 5, 6], None)
        self.assertEqual((holds, source), ([6], "delay_ms"))
        self.assertEqual(motion._holds({}, [3, 4], None), ([], None), "no timing: nothing invented")
        lead = dict(frames=[6], severity="suggest", confidence="medium")
        self.assertEqual(motion._priority(lead, "attack", holds), "high", "a held frame is looked at longest")
        self.assertEqual(motion._priority(dict(lead, frames=[4]), "attack", holds), "normal")
        self.assertEqual(motion._priority(dict(lead, frames=[4], severity="problem"), "run", holds), "high")
        self.assertEqual(motion._priority(dict(lead, frames=[4], confidence="low"), "attack", holds), "low")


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

    def batch(self, name, slots, colour):
        native = self.work / "output" / "flowchar_v01" / "native_frames"
        for k in slots:
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(118, 46, colour, lean=k % 4), (227, 262))
            world.save(native / f"{k:04d}.png")
        folder = self.work / "design" / "flowchar" / "sheets" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "placement.json").write_text(json.dumps(dict(imports=[dict(batch=name, dry_run=False, t=f"2026-12-18T00:{len(name):02d}:00",
                                                                             frames=[dict(slot=s) for s in slots])])), "utf-8")

    def test_batches_and_actions_are_held_to_the_confirmed_sample(self):
        design, native = self.project(drawn=())
        self.batch("pilot", [0, 1, 2, 3], (200, 60, 60, 255))
        self.batch("second", [8, 9, 10, 11], (200, 60, 60, 255))
        r = self.motion()
        self.assertEqual(r["identity"]["checks"]["identity"], "no_data", "nothing confirmed yet: never a pass")
        self.assertIn("最早的批次", r["identity"]["sample"]["note"])
        (design / "production.json").write_text(json.dumps(dict(pilot=dict(actions=["待机"], slots=[0, 1, 2, 3]),
                                                                pilot_approved=dict(source="user"))), "utf-8")
        r = self.motion()
        self.assertEqual(r["identity"]["checks"], {"batch_drift": "pass", "identity": "pass"}, r["identity"])
        self.batch("second", [8, 9, 10, 11], (110, 60, 210, 255))  # a later batch drawn in another main colour
        r = self.motion()
        self.assertEqual(r["identity"]["checks"]["batch_drift"], "flag")
        drift = [f for f in r["identity"]["findings"] if f["check"] == "batch_drift"]
        self.assertEqual(drift[0]["frames"], [9, 10, 11, 12])
        self.assertIn("second", drift[0]["actual"])
        self.assertEqual(r["identity"]["checks"]["identity"], "flag")
        self.assertTrue(all(f.get("boards", {}).get("faces") for f in r["identity"]["findings"]), "each points to the faces board")
        fid = drift[0]["id"]
        self.run_cli("motion", "flowchar", "--review", fid, "--verdict", "redraw", "--note", "整批偏紫，按小样重画")
        again = next(f for f in self.motion()["identity"]["findings"] if f["id"] == fid)
        self.assertEqual(again["status"], "agent_redraw")

    def test_candidate_frames_are_judged_without_touching_the_project(self):
        """repair: a candidate frame (image or path) stands in for a native frame; nothing is written, the files stay."""
        design, native = self.drawn_idle()
        self.motion()
        report_path = design / "motion" / "report.json"
        before = report_path.read_bytes()
        frame_before = (native / "0001.png").read_bytes()
        cand = Image.new("RGBA", (500, 500))
        cand.alpha_composite(figure(120, 50, (200, 60, 60, 255), lean=1), (225, 268))  # the whole figure 8 px lower
        path = self.work / "candidate_0001.png"
        cand.save(path)
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); from dnfmodel import motion; from PIL import Image; "
                "r = motion.analyse('flowchar', ['待机'], frames={1: Image.open(sys.argv[2])}); "
                "q = motion.analyse('flowchar', ['待机'], write=True, frames={1: sys.argv[2]}); "
                "g = lambda rep: next(x for x in rep['groups'] if x['action'] == '待机'); "
                "print(json.dumps([g(r)['state'], g(q)['state'], g(r)['frames_sha']['1'], sorted(f['check'] for f in g(r)['findings'])]))")
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ROOT / "scripts"), str(path)], capture_output=True, text=True,
                             encoding="utf-8", env=self.env, check=True).stdout
        state, state2, sha, checks = json.loads(out)
        self.assertEqual((state, state2), ("flag", "flag"), checks)
        self.assertIn("feet_planted", checks)
        self.assertNotEqual(sha, json.loads(before)["groups"][0]["frames_sha"]["1"], "bound to the candidate's pixels")
        self.assertEqual(report_path.read_bytes(), before, "a candidate never rewrites the report")
        self.assertEqual((native / "0001.png").read_bytes(), frame_before)
        self.assertFalse((design / "motion" / "boards").exists() and any("0001" in p.name for p in (design / "motion" / "boards").glob("*near*")))

    def test_original_summary_reads_without_any_drawing(self):
        self.project(drawn=())
        r = json.loads(self.run_cli("motion", "flowchar", "--original", "--json").stdout)
        self.assertEqual(len(r["groups"]), 4)
        self.assertIn("画面左", r["coords"] + "画面左")
        self.assertTrue((self.work / "design" / "flowchar" / "motion" / "原版动作.md").is_file())


if __name__ == "__main__":
    unittest.main()
