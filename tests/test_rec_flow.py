"""Recording happy path (female fighter): production-flow blockers found in the 2026-12-18 acceptance.

Synthetic fixtures only (tests/test_dnfmodel_stage.py's Stage): no game client, grip reports written in kit/grip_check.py's
format by the test. They test bookkeeping, never art quality.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dnfmodel_flow as flow  # noqa: E402  (module imports: their tests are not run again here)
import test_dnfmodel_review2 as review2  # noqa: E402
import test_dnfmodel_stage as base  # noqa: E402


class NoGrip(base.Stage):
    """A group whose original holds nothing: explicit "none" makes the hold not applicable; the group still needs a look."""

    def grip_report(self, kinds):
        """kinds: {slot: "set" | "none" | "throw" | "unknown"}; other drawn frames get one checked grip point."""
        out = self.work / "output" / f"{self.pid}_v01"
        rows = []
        for p in sorted((out / "native_frames").glob("*.png")):
            s = int(p.stem)
            kind = kinds.get(s, "set")
            origin = dict(set="reference", none="special", throw="special", unknown="unknown")[kind]
            points = [[262, 330]] if kind == "set" else []
            visible = 400 if kind in ("set", "throw") else 0  # the original's weapon layer: in the air for a throw
            rows.append(dict(frame=s + 1, slot=s, origin=origin, points=points,
                             equipment=dict(fist=dict(original=dict(visible=visible, touch=kind == "set"),
                                                      new=dict(visible=visible, touch=kind == "set"), notes=[]))))
        folder = out / "qa" / "grip" / "fist"
        folder.mkdir(parents=True, exist_ok=True)
        report = folder / "report.json"
        report.write_text(json.dumps(dict(rows=rows, flagged=[], missing=[]), ensure_ascii=False), "utf-8")
        later = time.time() + 2
        os.utime(report, (later, later))

    def walk(self, kinds):
        self.to_phase1b()
        walk = self.slots("走路")
        self.draw(self.slots("战斗待机", "走路", "跳跃"))
        self.run_cli("motion", self.pid, "--json")
        none = [s for s in walk if kinds(s) in ("none", "throw")]
        if none:
            self.run_cli("sheet", "targets", self.pid, "--none", ",".join(map(str, none)))
        unknown = [s for s in walk if kinds(s) == "unknown"]
        if unknown:  # nobody recorded what the original holds (the fixture gives every frame a point)
            path = self.design_dir / "patch.json"
            data = json.loads(path.read_text("utf-8"))
            for s in unknown:
                data["review_frames"].pop(str(s), None)
            path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        self.grip_report({s: kinds(s) for s in walk})
        self.review_findings("走路")
        return walk

    def group_look(self):
        self.run_cli("stage", self.pid, "--agent-ok", "走路", "--note", "开关装备看了整组，空手走路，手脚和循环都对")

    def test_a_whole_group_without_a_weapon_needs_only_the_group_look(self):
        self.walk(lambda s: "none")
        g = self.groups()["走路"]
        self.assertNotEqual(g["machine"]["state"], "todo", g["machine"])
        self.assertEqual(g["agent"]["grip_todo"], [], "nothing to hold: no per-frame grip look is asked for")
        self.assertFalse(g["done"], "explicit none is not a tick: the agent still looks at the group")
        self.group_look()
        g = self.groups()["走路"]
        self.assertTrue(g["done"], g["agent"])
        self.assertEqual(g["machine"]["grip"], "n/a")

    def test_a_mixed_group_asks_only_about_the_frames_that_hold_something(self):
        walk = self.walk(lambda s: "none" if s < 13 else "set")
        self.group_look()
        g = self.groups()["走路"]
        self.assertFalse(g["done"])
        self.assertEqual(g["agent"]["grip_todo"], [s + 1 for s in walk if s >= 13])
        self.run_cli("sheet", "check", self.pid, "--slots", "13,14,15,16", "--grip-ok", "--note", "检查图里拳头包住握点")
        self.assertTrue(self.groups()["走路"]["done"])

    def test_a_throw_is_looked_at_frame_by_frame_and_can_be_confirmed(self):
        self.walk(lambda s: "throw" if s in (11, 12) else "none")
        self.group_look()
        g = self.groups()["走路"]
        self.assertEqual(g["agent"]["grip_todo"], [12, 13], "the weapon is in the air: someone looks at those frames")
        r = self.run_cli("sheet", "check", self.pid, "--frames", "12-13", "--grip-ok", "--note", "武器离手飞出，手是空的，和原版一致")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.groups()["走路"]["done"])

    def test_missing_grip_data_still_blocks_with_a_next_step_that_works(self):
        self.walk(lambda s: "unknown")
        self.group_look()
        g = self.groups()["走路"]
        self.assertFalse(g["done"], "unknown is not none: nobody said the original holds nothing")
        text = " ".join(g["agent"]["pending"])
        self.assertIn("sheet targets", text)
        self.assertIn("--none", text)
        r = self.run_cli("sheet", "check", self.pid, "--frames", "10-17", "--grip-ok", "--note", "看过", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--none", r.stdout + r.stderr)


class PilotKept(flow.Sheet):
    """After the pilot is approved, a later sheet that also covers pilot frames writes the others and keeps the pilot."""

    def test_a_later_sheet_skips_the_approved_pilot_frames_and_says_so(self):
        self.project(drawn=list(range(4, 12)))
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--clip", "跑步")
        self.run_cli("pilot", "flowchar", "approve")
        native = self.work / "output" / "flowchar_v01" / "native_frames"
        before = {s: (native / f"{s:04d}.png").read_bytes() for s in (4, 5)}
        image = self.sheet(self.base / "later.png")
        r = self.json_cli("sheet", "import", "flowchar", str(image), "--order", "2,3,4,5", "--batch", "later")
        self.assertEqual([f["slot"] for f in r["frames"]], [2, 3])
        self.assertEqual(r["kept_approved"], [5, 6])
        self.assertTrue(any("没有覆盖" in n for n in r["notes"]), r["notes"])
        self.assertEqual(before, {s: (native / f"{s:04d}.png").read_bytes() for s in (4, 5)})
        self.assertTrue((native / "0002.png").is_file() and (native / "0003.png").is_file())
        self.assertNotIn("reapproval_needed", r)


class RetryCap(base.Stage):
    """One place is repaired automatically at most twice; then the stage hands it to the player in one plain phrase."""

    def test_after_two_tries_the_stage_says_hand_it_to_the_player(self):
        self.make()
        self.draw(self.slots("休闲待机", "奔跑", "走路"))
        self.stage("--attempt", "走路", "--frames", "12", "--check", "support", "--score", "0.6")
        second = self.run_cli("stage", self.pid, "--attempt", "走路", "--frames", "12", "--check", "support", "--score", "0.5")
        self.assertIn("已试 2 次，交给玩家判断", second.stdout)
        third = self.run_cli("stage", self.pid, "--attempt", "走路", "--frames", "12", "--check", "support", "--score", "0.9", ok=False)
        self.assertIn("已试 2 次，交给玩家判断", third.stderr)
        waiting = [w for w in self.stage()["waiting"] if w["kind"] == "repairs"]
        self.assertTrue(waiting and not waiting[0]["blocking"])
        self.assertIn("已试 2 次，交给玩家判断", waiting[0]["text"])


FINISHED = """
from dnfmodel import export, common, stage
def fake(design, *args, check=True):
    if args and args[0] == "build":
        out = common.out_dir(design, common.patch_data(design))
        npk = out / "A_flowchar_v01.NPK"
        npk.write_bytes(b"package")
        (out / "validation.json").write_text(json.dumps(dict(sha256=common.sha256(npk))), "utf-8")
        (out / "preview").mkdir(exist_ok=True)
        (out / "preview" / "hero_compare.gif").write_bytes(b"GIF89a")
        (out / "preview" / "index.html").write_text("<html></html>", "utf-8")
        (out / "安装说明.txt").write_text("放进 ImagePacks2", "utf-8")
export.run_kit = fake
r = export.export("flowchar", skip_build=False, skip_grip=True)
repair = common.env.DESIGN / "flowchar" / "repair" / "auto1"     # an agent's own repair from before the export
repair.mkdir(parents=True)
(repair / "manifest.json").write_text(json.dumps(dict(unit="走路", slots=[12])), "utf-8")
import player
view = player.overview("flowchar")
print(json.dumps(dict(deliver=r.get("deliver"), text=r.get("deliver_text"), exported=stage.summary("flowchar").get("exported"),
                      view_stage=view["stage"], view_exported=view.get("exported")), ensure_ascii=False))
"""


class Finished(review2.Review):
    """After a successful export every view says so and names the files, whatever else is still open."""

    def test_after_export_the_files_are_named_once_and_the_plain_view_shows_the_result(self):
        self.project(drawn=range(20))
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--clip", "跑步")
        self.run_cli("pilot", "flowchar", "approve")
        r = self.py(FINISHED)
        d = r["deliver"]
        self.assertEqual(sorted(d), ["folder", "gif", "install", "npk", "preview"])
        for key in d:
            self.assertTrue(Path(d[key]).exists(), (key, d[key]))
            self.assertIn(d[key], r["text"])
        self.assertTrue(r["exported"]["current"], r["exported"])
        self.assertEqual(r["view_stage"], "full", "an agent's own old repair does not put the finished project back in 返修")
        self.assertEqual(r["view_exported"]["npk"], d["npk"])
        status = self.json_cli("status", "flowchar")
        self.assertIn("已导出最新画面", status["next"], "status says the same as the workbench")


def load_tests(loader, tests, pattern):
    """Only the tests written here: the fixture class's own tests run in test_dnfmodel_stage."""
    suite = unittest.TestSuite()
    for cls in (NoGrip, PilotKept, RetryCap, Finished):
        suite.addTests(cls(name) for name in sorted(vars(cls)) if name.startswith("test_"))
    return suite


if __name__ == "__main__":
    unittest.main()
