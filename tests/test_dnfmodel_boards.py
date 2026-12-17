"""Review boards (dnfmodel boards): one picture per question for the agent's look at a whole action.

A synthetic project (tests/test_dnfmodel_flow.Base: no game client, synthetic reference composites and drawings) is drawn
and the boards are rendered through the command: every kind is written, each holds the action's frames (header columns,
sizes that grow with the frame count), the checklist says what to look at and which command records the judgement, a
before/after board needs a snapshot, and the motion report links each finding to its boards. The pictures stand only for
"frames of an action"; nothing here judges art.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402,F401
from test_dnfmodel_flow import Base, figure  # noqa: E402


class Boards(Base):

    def drawn(self, bob=(0, 0, 0, 0), extra=()):
        design, native = self.project(drawn=())
        for k in range(4):
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(120, 50, (200, 60, 60, 255), lean=k % 4), (225, 260 + bob[k]))
            world.save(native / f"{k:04d}.png")
        for k in extra:
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(120, 50, (200, 60, 60, 255), lean=k % 4), (225, 260))
            world.save(native / f"{k:04d}.png")
        return design, native

    def boards(self, *args, ok=True):
        out = self.run_cli("boards", "flowchar", *args, "--json", ok=ok)
        return json.loads(out.stdout) if ok else out

    def test_every_kind_holds_the_actions_frames(self):
        design, _ = self.drawn()
        r = self.boards("--clip", "待机", "--kind", "faces,feet,hands,tracks,seam,near")
        made = {b["kind"]: b for b in r["boards"]}
        self.assertEqual(set(made), {"faces", "feet", "hands", "tracks", "seam", "near"})
        for kind, b in made.items():
            self.assertTrue(b["path"], (kind, b))
            path = self.work / b["path"]
            self.assertTrue(path.is_file(), path)
            with Image.open(path) as im:
                self.assertEqual(list(im.size), b["size"])
        for kind in ("faces", "feet", "hands", "tracks"):
            self.assertEqual(made[kind]["frames"], [1, 2, 3, 4], kind)
        self.assertEqual(made["seam"]["frames"], [3, 4, 1, 2], "the last two frames lead back into the first two")
        # one column per frame: a longer action makes a wider faces board
        self.drawn_walk()
        walk = self.boards("--clip", "走路", "--kind", "faces")["boards"][0]
        self.assertEqual(walk["frames"], list(range(13, 21)))
        self.assertGreater(walk["size"][0], made["faces"]["size"][0])

    def drawn_walk(self):
        native = self.work / "output" / "flowchar_v01" / "native_frames"
        for k in range(12, 20):
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(118, 46, (200, 60, 60, 255), lean=k % 4), (227, 262))
            world.save(native / f"{k:04d}.png")

    def test_near_shows_the_frame_with_its_neighbours(self):
        self.drawn()
        b = self.boards("--clip", "待机", "--kind", "near", "--frames", "2")["boards"][0]
        self.assertEqual(b["frames"], [1, 2, 3])
        b = self.boards("--clip", "待机", "--kind", "near", "--frames", "4")["boards"][0]
        self.assertEqual(b["frames"], [3, 4, 1], "a loop: the last frame's neighbour is the first")

    def test_the_checklist_says_what_to_look_at_and_how_to_record_it(self):
        self.drawn(bob=(0, 1, 0, -1))
        self.run_cli("motion", "flowchar")
        r = self.boards("--clip", "待机")
        text = r["checklist"]
        for word in ("看什么", "怎么判断", "--review", "--verdict ok", "--verdict redraw", "--points", "--grip-ok"):
            self.assertIn(word, text)
        self.assertTrue(r["findings"], "the action's findings are listed with their ids")
        self.assertIn(r["findings"][0]["id"], text)
        kinds = {b["kind"] for b in r["boards"]}
        self.assertNotIn("diff", kinds, "no snapshot yet: no before/after board is claimed")

    def test_before_and_after_needs_a_snapshot(self):
        design, native = self.drawn()
        out = self.boards("--clip", "待机", "--kind", "diff")
        self.assertIsNone(out["boards"][0]["path"])
        self.assertIn("快照", out["boards"][0]["why"])
        self.run_cli("snapshot", "flowchar")
        world = Image.new("RGBA", (500, 500))
        world.alpha_composite(figure(120, 50, (60, 60, 200, 255)), (225, 260))
        world.save(native / "0001.png")
        b = self.boards("--clip", "待机", "--kind", "diff")["boards"][0]
        self.assertTrue(b["path"], b)
        self.assertEqual(b["frames"], [1, 2, 3, 4])
        with Image.open(self.work / b["path"]) as im:
            px = im.convert("RGB")
            w, h = px.size
            colours = {px.getpixel((x, y)) for x in range(0, w, 2) for y in range(h * 2 // 3, h, 2)}
        self.assertIn((240, 200, 60), colours, "the redrawn frame's recoloured pixels are marked")

    def test_an_undrawn_action_has_no_boards(self):
        self.drawn()
        out = self.run_cli("boards", "flowchar", "--clip", "跑步", ok=False)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("没画齐", out.stdout + out.stderr)

    def test_motion_findings_carry_their_boards(self):
        self.drawn(bob=(0, 1, 0, -1))
        r = json.loads(self.run_cli("motion", "flowchar", "--json").stdout)
        idle = next(g for g in r["groups"] if g["action"] == "待机")
        self.assertTrue(idle["findings"])
        for f in idle["findings"]:
            self.assertTrue(f.get("boards"), f)
            for path in f["boards"].values():
                self.assertTrue((self.work / path).is_file(), path)
            self.assertIn(f["priority"], ("high", "normal", "low"))
        self.assertIn("feet", {k for f in idle["findings"] for k in f["boards"]}, "a feet finding points to the feet board")


if __name__ == "__main__":
    unittest.main()
