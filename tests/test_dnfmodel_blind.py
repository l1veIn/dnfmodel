"""Regression tests for the blind run of the 0.3.0 package (output/night-2026-12-18/agents/blind.md): one test (or a few)
per finding, each written to fail before its fix.

Fixtures are synthetic (tests/test_dnfmodel_flow.Base: figures written where `dnfmodel new` puts the original reference
frames, "drawings" that are recoloured figures) with no game client, network or paid service. Where a finding is about the
real client (the female priest's action groups), the measurement code is fed synthetic layers that reproduce the measured
shapes; the real-client run is recorded in the delivery note, not asserted here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import textwrap
import unittest

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_flow import Base, figure  # noqa: E402

SCRIPTS = ROOT / "scripts"
PID = "flowchar"


def sha(path):
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


class Blind(Base):

    def py(self, code, ok=True):
        """Run Python in the test workspace (environment set before dnfmodel_env is imported); returns the last JSON line."""
        head = "import sys, json\nsys.path[:0] = [sys.argv[1], sys.argv[1] + '/workbench']\n"
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", head + textwrap.dedent(code), str(SCRIPTS)], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, cwd=self.base, timeout=600)
        if not ok:
            return r
        if r.returncode:
            self.fail(f"python -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        lines = [line for line in r.stdout.strip().splitlines() if line.strip()]
        return json.loads(lines[-1]) if lines else None

    def open_issue(self, design, unit, slot, x=262, y=330, note="手不对"):
        log = design / "workbench" / "issues.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        rows = [json.loads(line) for line in log.read_text("utf-8").splitlines() if line.strip()] if log.exists() else []
        number = 1 + max((r["issue"] for r in rows if r.get("op") == "open"), default=0)
        event = dict(t="2026-12-18 03:00:00", op="open", by="user", asset="character", unit=unit, frames=[slot],
                     marks=[dict(frame=slot, x=x, y=y, r=5)], note=note, issue=number)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
        return number

    def issue(self, number):
        state = self.json_cli("issues", PID)
        return next(i for i in state["issues"] if i["issue"] == number)

    def moved(self, frame, name, dx=0, dy=3):
        arr = np.asarray(Image.open(frame).convert("RGBA"))
        path = self.base / name
        Image.fromarray(np.roll(np.roll(arr, dy, 0), dx, 1), "RGBA").save(path)
        return path


# ---------------------------------------------------------------- 1. undo brings the issue back to 待修


class UndoReopens(Blind):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=list(range(0, 12)))
        self.slot = 9
        self.frame = self.native / f"{self.slot:04d}.png"

    def adopt_fix(self, number):
        job = self.json_cli("repair", "prepare", PID, "--frame", str(self.slot + 1), "--issue", str(number))
        cand = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.moved(self.frame, f"c{number}.png")))
        self.json_cli("repair", "adopt", PID, job["job"], cand["candidate"], "--accept-warnings", "测试替身")
        self.run_cli("issue-fix", PID, str(number), "第10帧手重画（替身）")
        self.assertEqual(self.issue(number)["status"], "fixed")
        return job["job"]

    def test_repair_undo_reopens_the_fixed_issue_with_a_reason(self):
        n = self.open_issue(self.design, "跑步", self.slot)
        job = self.adopt_fix(n)
        r = self.json_cli("repair", "undo", PID, job)
        self.assertTrue(r["same_as_before"])
        self.assertEqual(r["reopened_issues"], [n])
        item = self.issue(n)
        self.assertEqual(item["status"], "open")
        last = item["history"][-1]
        self.assertEqual((last["op"], last["by"]), ("reopen", "agent"))
        self.assertIn("撤销返修", last["note"])
        self.assertIn("待修", self.run_cli("resume", PID).stdout)

    def test_rollback_reopens_too(self):
        n = self.open_issue(self.design, "跑步", self.slot)
        job = self.adopt_fix(n)
        r = self.json_cli("repair", "rollback", PID, job)
        self.assertEqual(r["reopened_issues"], [n])
        self.assertEqual(self.issue(n)["status"], "open")

    def test_restore_reopens_a_fix_it_took_back(self):
        n = self.open_issue(self.design, "跑步", self.slot)
        snap = self.json_cli("snapshot", PID, "--label", "修之前")["name"]
        self.adopt_fix(n)
        r = self.json_cli("restore", PID, snap)
        self.assertIn(n, r["reopened_issues"])
        self.assertEqual(self.issue(n)["status"], "open")

    def test_undo_of_an_unrelated_frame_keeps_the_fix(self):
        n = self.open_issue(self.design, "跑步", self.slot)
        self.adopt_fix(n)
        other = self.native / "0002.png"
        job = self.json_cli("repair", "prepare", PID, "--frame", "3", "--part", "手")
        cand = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.moved(other, "o.png")))
        self.json_cli("repair", "adopt", PID, job["job"], cand["candidate"], "--accept-warnings", "测试替身")
        r = self.json_cli("repair", "undo", PID, job["job"])
        self.assertEqual(r["reopened_issues"], [])
        self.assertEqual(self.issue(n)["status"], "fixed")

    def test_issue_reopen_command(self):
        n = self.open_issue(self.design, "跑步", self.slot)
        self.adopt_fix(n)
        self.assertNotEqual(self.run_cli("issue-reopen", PID, str(n), "", ok=False).returncode, 0, "a reason is required")
        self.run_cli("issue-reopen", PID, str(n), "玩家说还不如上一版，已恢复")
        item = self.issue(n)
        self.assertEqual(item["status"], "open")
        self.assertEqual(item["history"][-1]["note"], "玩家说还不如上一版，已恢复")


# ---------------------------------------------------------------- 9. looked at it, changed nothing; marks off the figure


class NeedInfo(Blind):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=list(range(0, 12)))

    def test_issue_ask_waits_on_the_player_and_is_not_the_next_step(self):
        n = self.open_issue(self.design, "待机", 2, note="第3帧蝴蝶结不见了")
        self.assertIn("待修", self.json_cli("status", PID)["next"])
        self.run_cli("issue-ask", PID, str(n), "蝴蝶结还在马尾根上，只是很小。要更大还是更亮？")
        item = self.issue(n)
        self.assertEqual(item["status"], "need_info")
        s = self.json_cli("status", PID)
        self.assertEqual(s["issues"]["open"], [])
        self.assertEqual(s["issues"]["need_info"], [n])
        self.assertNotIn("待修问题", s["next"])
        r = self.json_cli("resume", PID)
        self.assertEqual([i["issue"] for i in r["need_info_issue_details"]], [n])
        self.assertIn("更大还是更亮", r["need_info_issue_details"][0]["asked"])
        self.assertIn("等玩家说明", self.run_cli("resume", PID).stdout)
        # The player answers with a note in the workbench: back to the agent.
        out = self.py("""
            import issues
            issues.append('flowchar', dict(op='note', by='user', issue=%d, note='要更大一点'))
            print(json.dumps([i['status'] for i in issues.replay('flowchar')['issues']]))
        """ % n)
        self.assertEqual(out, ["open"])

    def test_player_view_shows_the_agent_reply(self):
        n = self.open_issue(self.design, "待机", 2)
        self.run_cli("issue-ask", PID, str(n), "看过了，没改：蝴蝶结还在。")
        out = self.py("""
            import player
            o = player.overview('flowchar')
            print(json.dumps(dict(issues=o['issues'], q=[q for q in o['questions'] if q['kind'] == 'need_info']), ensure_ascii=False))
        """)
        self.assertEqual(out["issues"]["need_info"], 1)
        self.assertIn("蝴蝶结还在", out["q"][0]["text"])

    def test_mark_off_the_figure_is_reported_by_prepare(self):
        n = self.open_issue(self.design, "待机", 2, x=40, y=60, note="蝴蝶结不见了")
        r = self.json_cli("repair", "prepare", PID, "--issue", str(n), "--part", "发饰")
        self.assertTrue(any("不在人物身上" in w for w in r["warnings"]), r["warnings"])
        text = self.run_cli("repair", "prepare", PID, "--issue", str(n), "--part", "发饰").stdout
        self.assertIn("不在人物身上", text)
        self.assertIn("issue-ask", text)
        on = self.open_issue(self.design, "跑步", 9, x=262, y=330)
        r2 = self.json_cli("repair", "prepare", PID, "--issue", str(on), "--part", "手")
        self.assertFalse(any("不在人物身上" in w for w in r2["warnings"]), r2["warnings"])


# ---------------------------------------------------------------- 3. resume without a name, two look-alike projects


class ResumeTwins(Blind):

    def test_resume_without_a_name_lists_look_alike_projects(self):
        self.project("fullset", frames=20, drawn=range(20))
        self.project(PID, frames=20, drawn=[0, 1, 2, 3])       # newer: the pilot of a second try, same name and class
        r = self.json_cli("resume")
        self.assertEqual(r["id"], PID)
        self.assertTrue(r["ambiguous"])
        self.assertEqual(r["picked"]["by"], "最近修改")
        self.assertEqual(sorted(c["id"] for c in r["picked"]["candidates"]), ["flowchar", "fullset"])
        full = next(c for c in r["picked"]["candidates"] if c["id"] == "fullset")
        self.assertEqual((full["frames_done"], full["frames_total"]), (20, 20))
        text = self.run_cli("resume").stdout
        self.assertIn("fullset", text.splitlines()[0])
        self.assertIn("先问玩家", text)

    def test_resume_with_one_project_is_not_ambiguous(self):
        self.project(PID, frames=20, drawn=[0, 1])
        r = self.json_cli("resume")
        self.assertFalse(r["ambiguous"])
        self.assertNotIn("先问玩家", self.run_cli("resume").stdout)
        self.assertNotIn("ambiguous", self.json_cli("resume", PID))


# ---------------------------------------------------------------- small: the plain view before the pilot is approved


class PlayerStage(Blind):

    def test_agent_repairs_before_approval_keep_the_pilot_in_front(self):
        design, native = self.project(drawn=[0, 1, 2, 3, 8, 9, 10, 11])
        self.run_cli("pilot", PID, "set", "--clip", "待机", "--clip", "跑步")
        job = self.json_cli("repair", "prepare", PID, "--frame", "10", "--part", "手")
        cand = self.json_cli("repair", "apply", PID, job["job"], "--candidate", str(self.moved(native / "0009.png", "c.png")))
        self.json_cli("repair", "adopt", PID, job["job"], cand["candidate"], "--accept-warnings", "测试替身")
        stage = lambda: self.py("""
            import player
            o = player.overview('flowchar')
            print(json.dumps(dict(stage=o['stage'], guess=o['stage_guess'], approved=bool(o['pilot']['approved']))))
        """)
        before = stage()
        self.assertFalse(before["approved"])
        self.assertEqual(before["stage"], "pilot", before)
        self.assertNotEqual(before["guess"], "repair")
        self.run_cli("pilot", PID, "approve")
        self.assertEqual(stage()["stage"], "repair")


if __name__ == "__main__":
    unittest.main()
