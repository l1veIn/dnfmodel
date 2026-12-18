"""Class motion database (dnfmodel classdb, kit/class_survey.py, kit/motion_tracks.py body parts).

Synthetic layers stand for a class skeleton: a body, a coat, trousers, two shoes, a face and a fist weapon drawn as
rectangles, eight frames in two groups. They test what needs no client: body parts with their sources (hidden face is
"unknown", never fixed or passing), repeated / shifted / changed frames counted from pixels, the cache (hit, then stale
when a client file changes), the check against shipped values, and the message without a client. Tests that read the real
game client are skipped when there is none.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT, Workspace  # noqa: E402

KIT = ROOT / ".claude" / "skills" / "dnf-character-patch" / "scripts"
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(ROOT / "scripts"))
from kit import class_survey as cs, motion_tracks as mt  # noqa: E402

ORDER = ("skin/zz_body0000", "coat/zz_coat0000a", "pants/zz_pants0000a", "shoes/zz_shoes0000a", "face/zz_face0000b")
NO_TIMING = dict(source="none", animations=[], per_slot={}, note="推断")


def rect(world, x0, y0, x1, y1, color):
    a = np.asarray(world).copy()
    a[y0:y1, x0:x1] = color
    return Image.fromarray(a, "RGBA")


class FakeLayers:
    """Eight frames: 0 base, 1 = 0 (repeat), 2 = 0 moved 1px down (same drawing), 3 = 2 without its face (hidden),
    4-7 an attack: the upper body moves 0, 2, 16, 17 px to the right."""

    def __init__(self):
        self.calls = 0

    def _shift(self, i):
        return {2: (0, 1), 3: (0, 1)}.get(i, ({4: 0, 5: 2, 6: 16, 7: 17}.get(i, 0), 0))

    def layer_world(self, layer, i):
        self.calls += 1
        dx, dy = self._shift(i)
        up = dx  # the attack moves the upper body only
        w = Image.new("RGBA", (500, 500))
        part = layer.split("/")[0]
        if part == "skin":
            w = rect(w, 232, 250 + dy, 264, 386 + dy, (230, 190, 170, 255))
            w = rect(w, 220 + up, 285 + dy, 224 + up, 322 + dy, (230, 190, 170, 255))
            w = rect(w, 270 + up, 285 + dy, 274 + up, 322 + dy, (230, 190, 170, 255))
        elif part == "coat":
            w = rect(w, 228 + up, 280 + dy, 268 + up, 330 + dy, (60, 80, 160, 255))
        elif part == "pants":
            w = rect(w, 232, 330 + dy, 264, 378 + dy, (40, 40, 40, 255))
        elif part == "shoes":
            w = rect(w, 230, 378 + dy, 241, 386 + dy, (120, 60, 20, 255))
            w = rect(w, 255, 378 + dy, 266, 381 + dy, (120, 60, 20, 255))
        elif part == "face" and i != 3:
            w = rect(w, 240 + up, 255 + dy, 256 + up, 275 + dy, (250, 210, 190, 255))
        return w

    def weapon_world(self, i, layer):
        dx, dy = self._shift(i)
        return rect(Image.new("RGBA", (500, 500)), 216 + dx, 318 + dy, 226 + dx, 328 + dy, (200, 30, 30, 255))

    def composite(self, i):
        w = Image.new("RGBA", (500, 500))
        for layer in ORDER:
            w.alpha_composite(self.layer_world(layer, i))
        return w


def skeleton():
    return cs.Skeleton(id="zz_test", name="测试骨架", aliases=[], cls="zztest", equipment="equipment",
                       pack="sprite_character_zztest_equipment", prefix="sprite/character/zztest/equipment/avatar/", short="zz",
                       frames=8, body=ORDER[0], order=ORDER, figure=ORDER[:4], cover=ORDER[1:3], standing=[0, 3],
                       order_source="guess", z={}, weapon=dict(kind="boxglove", label="拳套", layers=["zz0000b"]),
                       weapons={"boxglove": ["zz0000b"]}, hand_detect="weapon_center")


CLIPS = [dict(name="待机", start=0, end=3), dict(name="攻击", start=4, end=7)]


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="classdb ")
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.game = self.dir / "game"
        self.game.mkdir()
        self.work = self.dir / "work"

    def survey(self, source=None, **kw):
        return cs.survey(None, self.game, self.work, clips=CLIPS, skel=skeleton(), source=source or FakeLayers(),
                         timing=NO_TIMING, **kw)


class Parts(Base):
    def test_every_part_says_where_it_came_from_and_none_is_a_joint(self):
        p = self.survey()
        f0 = p["frames"]["0"]["parts"]
        for name, part in f0.items():
            self.assertIn(part["source"], mt.SOURCES, name)
            self.assertFalse(part["joint"], name)
        self.assertEqual(f0["head"]["source"], "layer_centre")
        self.assertEqual(f0["head"]["value"], [248.0, 265.0])
        self.assertEqual(f0["neck_shoulder"]["source"], "contour_proxy")
        self.assertEqual(f0["neck_shoulder"]["value"][1], 280)
        self.assertEqual(f0["hip"]["value"][1], 330)
        soles = f0["feet"]["value"]
        self.assertEqual([s["bottom"] for s in soles], [385, 380])     # screen sides, each foot its own height
        self.assertEqual(soles[0]["sole"], [230, 240])
        self.assertEqual(f0["grips"]["source"], "contour_proxy")
        self.assertEqual(f0["grips"]["value"], [[220.5, 322.5]])        # the fist weapon's own centre
        self.assertEqual(len(f0["hands"]["value"]), 2)                 # two arm ends, candidates only
        self.assertEqual(f0["hands"]["confidence"], "low")

    def test_a_hidden_face_is_unknown_never_fixed(self):
        p = self.survey()
        head = p["frames"]["3"]["parts"]["head"]
        self.assertEqual((head["source"], head["visible"], head["value"]), ("unknown", False, None))
        idle = next(g for g in p["groups"] if g["action"] == "待机")
        self.assertEqual(idle["parts"]["head"]["code"], "unknown")
        self.assertEqual(idle["parts"]["head"]["kind"], "遮挡不可判")
        self.assertEqual(idle["parts"]["head"]["visible"], 3)
        self.assertNotIn("固定", cs.group_text(idle).split("脸层中心（头部代理）：")[1].split("\n")[0])
        self.assertEqual(p["visibility"]["head"], 0.875)

    def test_movement_kinds_and_unknown(self):
        self.assertEqual(cs.movement([[1, 1], [1, 1]])["code"], "fixed")
        self.assertEqual(cs.movement([[1, 1], [1, 3]])["code"], "small")
        self.assertEqual(cs.movement([[1, 1], [9, 1]])["code"], "large")
        self.assertEqual(cs.movement([[1, 1], None])["code"], "unknown")
        self.assertEqual(cs.movement([])["code"], "unknown")


class Similarity(Base):
    def test_repeated_shifted_and_changed_frames_are_counted(self):
        p = self.survey()
        idle = next(g for g in p["groups"] if g["action"] == "待机")
        steps = idle["similarity"]["steps"]
        self.assertEqual(steps[0]["kind"], "identical")                 # frame 2 repeats frame 1
        self.assertEqual(steps[0]["frames"], [1, 2])
        self.assertEqual(steps[1]["kind"], "shifted")                   # frame 3 is frame 2 moved 1px down
        self.assertEqual(steps[1]["shift"], [0, 1])
        self.assertEqual(steps[2]["kind"], "local")                     # frame 4 only lost its face
        self.assertLess(steps[2]["box_ratio"], 0.25)
        self.assertEqual(idle["similarity"]["repeats"], [[1, 2]])
        self.assertIn([1, 2, 5], p["repeated_frames"])                  # frame 5 (the attack's first) is the idle pose too
        self.assertEqual(idle["similarity"]["counts"], dict(identical=1, shifted=1, local=1))
        self.assertTrue(idle["similarity"]["thresholds"]["trial"])

    def test_pair_stats_counts_pixels(self):
        a = np.zeros((20, 20, 4), np.uint8)
        a[5:15, 5:15] = 255
        b = a.copy()
        b[5:7, 5:15, :3] = 0
        st = cs.pair_stats(a, b)
        self.assertEqual(st["changed"], 20)
        self.assertEqual(st["changed_ratio"], 0.2)
        self.assertEqual(st["kind"], "different")

    def test_attack_phases_are_inferred_and_say_so(self):
        p = self.survey()
        attack = next(g for g in p["groups"] if g["action"] == "攻击")
        self.assertFalse(attack["loop"])
        self.assertIn("推断", attack["phases"]["note"])
        phases = {c["phase"]: c["frames"] for c in attack["phases"]["candidates"]}
        self.assertEqual(phases["挥击"][0], 6)                          # the 14px step is between frames 6 and 7
        self.assertIn("起手", phases)
        self.assertEqual(attack["parts"]["torso"]["code"], "large")
        self.assertEqual(attack["parts"]["hip"]["code"], "fixed")       # trousers stay: only the upper body moves


class Cache(Base):
    def test_second_survey_reuses_and_a_changed_client_recomputes(self):
        first = self.survey()
        self.assertEqual(first["cache"]["state"], "computed")
        reader = FakeLayers()
        again = self.survey(source=reader)
        self.assertEqual(again["cache"]["state"], "hit")
        self.assertEqual(reader.calls, 0)                               # nothing decoded again
        self.assertEqual(again["groups"][0]["parts"]["head"], first["groups"][0]["parts"]["head"])
        (self.game / "sprite_character_zztest_equipment_avatar_face.NPK").write_bytes(b"new client")
        third = self.survey()
        self.assertEqual(third["cache"]["state"], "recomputed (stale)")
        self.assertNotEqual(third["fingerprint"], first["fingerprint"])

    def test_other_action_groups_are_cached_apart(self):
        self.survey()
        other = cs.survey(None, self.game, self.work, clips=[dict(name="待机", start=0, end=7)], skel=skeleton(),
                          source=FakeLayers(), timing=NO_TIMING)
        self.assertEqual(other["cache"]["state"], "computed")
        self.assertEqual(len(list((self.work / "kb" / "classes").glob("*.json"))), 2)
        # The per-frame tracks are shared: only the group analysis is new.
        self.assertEqual(other["motion_cache"]["computed"], 0)

    def test_a_project_with_the_class_groups_shares_the_class_profile(self):
        whole = cs.survey(None, self.game, self.work, skel=skeleton(), source=FakeLayers(), timing=NO_TIMING)
        self.assertTrue(all(g["action"].startswith("待辨认") for g in whole["groups"]))   # no preset: automatic split only
        self.assertEqual(whole["clips"]["info"]["source"], "auto")
        project = cs.survey(None, self.game, self.work, clips=whole["clips"]["list"], skel=skeleton(), source=FakeLayers(),
                            timing=NO_TIMING)
        self.assertEqual((project["cache"]["state"], project["cache"].get("shared")), ("hit", "class"))

    def test_a_broken_cache_is_recomputed(self):
        p = self.survey()
        Path(p["cache"]["path"]).write_text("{", "utf-8")
        self.assertEqual(self.survey()["cache"]["state"], "recomputed (broken)")


class Verify(unittest.TestCase):
    def profile(self, face, frames=136, unnamed=0):
        return dict(class_info=dict(id="fighter", frames=frames), clips=dict(unnamed=unnamed),
                    frames={"0": dict(face=face, torso=[1, 2], shoe_bottom=385, feet=[dict(bottom=385), dict(bottom=380)])})

    def test_checks_compare_and_count_differences(self):
        from dnfmodel import classdb
        checks = {"fighter": dict(frames=136, source="t", rows=[dict(slot=0, face=[250.5, 283.0], torso=[1, 2], shoe_bottom=385,
                                                                       sides=[385, 380])])}
        ok = classdb.verify(self.profile([250.5, 283.0]), checks)
        self.assertEqual((ok["compared"], ok["differences"]), (4, 0))
        self.assertEqual(classdb.level(self.profile(None), ok), "verified")
        bad = classdb.verify(self.profile([251.5, 283.0]), checks)
        self.assertEqual(bad["differences"], 1)
        self.assertEqual(classdb.level(self.profile(None), bad), "auto")
        self.assertIsNone(classdb.verify(self.profile([250.5, 283.0], frames=143), checks))   # another skeleton: no check
        self.assertEqual(classdb.level(self.profile(None, unnamed=3), ok), "basic")


class NoClient(Workspace):
    def test_without_a_client_it_says_what_to_do(self):
        r = self.run_cli("classdb", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("没有找到游戏客户端", r.stderr + r.stdout)
        data = json.loads(self.run_cli("classdb", "--class", "女格斗家", "--json", ok=False).stdout)
        self.assertEqual((data["ok"], data["reason"]), (False, "no_client"))

    def test_an_old_measurement_is_shown_but_not_as_current(self):
        folder = self.work / "kb" / "classes"
        folder.mkdir(parents=True)
        (folder / "fighter_equipment_ft_136.json").write_text(json.dumps(dict(class_info=dict(id="fighter", name="女格斗家", frames=136))), "utf-8")
        r = self.run_cli("classdb", ok=False)
        self.assertIn("无法确认", r.stdout)
        self.assertIn("女格斗家", r.stdout)


def _client():
    try:
        from dnf_paths import require_game
        return require_game()
    except Exception:  # noqa: BLE001
        return None


GAME = _client()


@unittest.skipUnless(GAME, "没有游戏客户端")
class RealClient(Workspace):
    def setUp(self):
        super().setUp()
        self.env["DNF_IMAGEPACKS2"] = str(GAME)

    def test_female_fighter_matches_the_acceptance_evidence_and_is_reused(self):
        data = self.json_cli("classdb", "--class", "女格斗家")
        self.assertEqual(data["matrix"]["level"], "verified")
        self.assertEqual(data["check"]["differences"], 0)
        self.assertGreater(data["check"]["compared"], 50)
        groups = {g["action"]: g for g in data["groups"]}
        self.assertEqual(groups["战斗待机"]["parts"]["head"]["x"], [0, 1, 2, 1, 0])
        self.assertEqual(groups["战斗待机"]["parts"]["head"]["y"], [0, 0, 1, 2, 1])
        self.assertEqual(groups["走路"]["parts"]["head"]["y"], [0, -1, -2, -1, 0, -1, -2, -1])
        again = self.json_cli("classdb", "--class", "fighter")
        self.assertEqual(again["matrix"]["cache"], "hit")
        self.assertTrue((self.work / "kb" / "classes" / "fighter_equipment_ft_136.json").is_file())
        # No game image is written: only JSON in kb/.
        written = [p for p in self.work.rglob("*") if p.is_file() and p.suffix.lower() in (".png", ".img", ".npk", ".webp")]
        self.assertEqual(written, [])

    def test_a_class_without_a_base_face_still_has_a_head(self):
        data = self.json_cli("classdb", "--class", "弓箭手", "--frames")
        self.assertGreater(data["visibility"]["head"], 0.5)
        part = data["frames"]["0"]["parts"]["head"]
        self.assertEqual(part["confidence"], "medium")
        self.assertIn("编号最小", part["method"])
        self.assertEqual(data["matrix"]["level"], "basic")
        self.assertGreater(data["clips"]["unnamed"], 0)


if __name__ == "__main__":
    unittest.main()
