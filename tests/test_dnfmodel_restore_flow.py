"""After a restore the project must go on (accept-persist-2d67/report.md, three cases):

1. the pilot was approved, then a snapshot from before any drawing was restored: "0/12, approved" and the empty frames locked;
2. a snapshot from the interview (before `new`) was restored: resume said "run new", and new said "ID exists";
3. old finished projects without any recorded decision were sent back to the pilot "with the player's consent".

Approvals and grip checks stay in production.json as history; what counts now is decided from the frames as they are.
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
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_flow import Base, figure  # noqa: E402


class AfterRestore(Base):

    def sheet(self, name, height=360):
        im = Image.new("RGBA", (1400, 520))
        for x in (0, 300, 700, 980):
            im.alpha_composite(figure(height, 140, (60, 90, 200, 255)), (x + 40, 500 - height - 4))
        path = self.base / name
        im.save(path)
        return path

    def test_restore_to_an_empty_project_keeps_history_and_unlocks_the_missing_frames(self):
        self.project()
        empty = self.json_cli("snapshot", "flowchar", "--label", "空项目")["name"]
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--source", "agent")
        self.json_cli("sheet", "import", "flowchar", str(self.sheet("v1.png")), "--order", "4,5,6,7")
        self.run_cli("pilot", "flowchar", "approve", "--note", "小样可以")
        self.run_cli("restore", "flowchar", empty)
        s = self.json_cli("status", "flowchar")
        self.assertFalse(s["pilot"]["approved"], "an approval of frames that are not there does not count")
        self.assertIn("缺 4/4 帧", s["pilot"]["approval_note"])
        self.assertNotIn("玩家已确认", self.run_cli("status", "flowchar").stdout)
        prod = json.loads((self.work / "design" / "flowchar" / "production.json").read_text("utf-8"))
        self.assertIn("叉腰待机", prod["approved_actions"], "the record of what the player said stays")
        # The missing frames can be drawn again without --replace-approved: nothing approved is there to protect.
        r = self.json_cli("sheet", "import", "flowchar", str(self.sheet("again.png")), "--order", "4,5,6,7")
        self.assertEqual([f["slot"] for f in r["frames"]], [4, 5, 6, 7])
        self.assertNotIn("reapproval_needed", r)

    def test_restore_to_another_drawing_asks_the_player_again(self):
        _, native = self.project()
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--source", "agent")
        self.json_cli("sheet", "import", "flowchar", str(self.sheet("v1.png")), "--order", "4,5,6,7")
        first = self.json_cli("snapshot", "flowchar", "--label", "第一版")["name"]
        self.json_cli("sheet", "import", "flowchar", str(self.sheet("v2.png", 330)), "--order", "4,5,6,7")
        self.run_cli("pilot", "flowchar", "approve")  # the player approved the second drawing
        self.run_cli("restore", "flowchar", first)  # back to the first drawing, which the player never approved
        s = self.json_cli("status", "flowchar")
        self.assertFalse(s["pilot"]["approved"])
        self.assertIn("再看一遍", s["next"])
        # Not the approved pixels: no lock on them, and nothing says the player approved this drawing.
        r = self.json_cli("sheet", "import", "flowchar", str(self.sheet("v3.png")), "--order", "4,5,6,7", "--dry-run")
        self.assertEqual(len(r["frames"]), 4)
        self.run_cli("restore", "flowchar", self.json_cli("snapshots", "flowchar")[0]["name"])  # forward again: approved again
        self.assertTrue(self.json_cli("status", "flowchar")["pilot"]["approved"])
        self.assertTrue((native / "0004.png").is_file())

    def test_interview_snapshot_then_new_with_the_same_id(self):
        self.run_cli("workspace")
        self.run_cli("brief", "start", "flowchar", "--name", "流程角色", "--class", "女格斗家")
        self.run_cli("brief", "defaults", "flowchar", "--all")
        interview = self.json_cli("snapshot", "flowchar", "--label", "访谈完成")["name"]
        self.project(drawn=list(range(4, 8)))  # what `new` and drawing leave behind
        r = self.json_cli("restore", "flowchar", interview)
        self.assertIn("dnfmodel new", r["note"])
        self.assertFalse((self.work / "design" / "flowchar" / "patch.json").exists())
        self.assertEqual(len(list((self.work / "output" / "flowchar_v01" / "native_frames").glob("*.png"))), 4, "frames kept")
        s = self.json_cli("status", "flowchar")
        self.assertEqual(s["stage"], "访谈中")
        self.assertIn("dnfmodel new", s["next"])
        new = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "new_character.py"), "flowchar",
                              "--role", "女格斗家", "--name", "流程角色"], capture_output=True, text=True, encoding="utf-8",
                             env=self.env, cwd=self.base)
        self.assertNotIn("已存在", new.stdout + new.stderr, "the same ID builds again; only the missing game client stops it here")
        self.assertIn("接着用这个项目已有的原版资料和已画的帧", new.stdout)
        # A different project with this ID still clashes.
        clash = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "new_character.py"), "otherid",
                                "--role", "女格斗家", "--name", "别的"], capture_output=True, text=True, encoding="utf-8",
                               env=self.env, cwd=self.base)
        self.assertNotIn("接着用", clash.stdout)

    def test_old_finished_project_without_decisions_is_not_sent_back_to_the_pilot(self):
        """dragon.json: 246/246 frames and an NPK, no brief: resume said "pilot ... (玩家已同意)"."""
        self.project(frames=20, drawn=list(range(20)))
        s = self.json_cli("status", "flowchar")
        self.assertNotIn("玩家已同意", s["next"])
        self.assertNotIn("小样已画完", s["next"])
        self.assertEqual(s["pilot"]["after_by"], "unknown")

    def test_recommended_full_set_is_not_the_players_consent(self):
        self.run_cli("workspace")
        self.run_cli("brief", "start", "flowchar", "--name", "流程角色", "--class", "女格斗家")
        self.project(drawn=list(range(4, 12)))
        self.run_cli("pilot", "flowchar", "set", "--clip", "叉腰待机", "--clip", "跑步")
        self.run_cli("brief", "set", "flowchar", "scope.after_pilot=full", "--source", "default")
        s = self.json_cli("status", "flowchar")
        self.assertEqual(s["pilot"]["after_by"], "recommended")
        self.assertIn("不是玩家亲口说的", s["next"])
        self.run_cli("brief", "set", "flowchar", "scope.after_pilot=full")
        s = self.json_cli("status", "flowchar")
        self.assertEqual(s["pilot"]["after_by"], "player")
        self.assertIn("玩家说过满意就继续", s["next"])


if __name__ == "__main__":
    unittest.main()
