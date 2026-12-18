"""Production stages (dnfmodel stage): pilot -> common actions -> the rest, four independent levels per action group.

Everything here is a synthetic fixture: the "original" reference frames are simple figures written where `dnfmodel new`
puts the real ones, the "drawings" are those figures recoloured (a faithful drawing) or recoloured differently (a redraw),
and the grip check reports are written by the test in the format of kit/grip_check.py because no game client is used.
They test the bookkeeping (phases, levels, invalidation, restore, repair limits), never art quality.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_flow import Base, figure  # noqa: E402

FIGHTER = [("休闲待机", 0, 3), ("战斗待机", 4, 8), ("走路", 9, 16), ("奔跑", 17, 24), ("跳跃", 25, 30), ("倒地", 31, 34),
           ("上勾拳起手", 35, 36), ("连段", 37, 39)]
MAGE = [("默认走路", 0, 9), ("待机站立", 10, 13), ("战斗待机", 14, 17), ("战斗跑", 18, 21), ("跳跃", 22, 27), ("召唤", 28, 31),
        ("前冲摔倒", 32, 35)]
JUMP = [0, -20, -40, -40, -20, 0]


class Stage(Base):

    # ------------------------------------------------------------ fixture

    def make(self, pid="stagechar", clips=FIGHTER, cls="fighter", after="full", brief=True, drawn=()):
        if brief:
            self.run_cli("workspace")
            self.run_cli("brief", "start", pid, "--name", "阶段角色", "--class", "女格斗家")
        frames = max(e for _, _, e in clips) + 1
        design, native = self.project(pid, frames=frames)
        data = json.loads((design / "patch.json").read_text("utf-8"))
        data["class"] = cls
        (design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        (design / "clips.json").write_text(json.dumps(dict(clips=[dict(name=n, action=n, start=s, end=e) for n, s, e in clips]),
                                                      ensure_ascii=False), "utf-8")
        ref = self.work / "materials" / f"{pid}_source" / "reference_composite" / "frames"
        slot_of = {s: (n, s - a) for n, a, b in clips for s in range(a, b + 1)}
        for k in range(frames):
            name, i = slot_of[k]
            world = Image.new("RGBA", (500, 500))
            body = figure(120, 50, (90, 90, 120, 255), lean=k % 4)
            if name == "倒地":  # lying on the ground: wider than tall
                body = body.rotate(90, expand=True)
                world.alpha_composite(body, (200, 380 - body.height))
            elif name == "跳跃" and i in (2, 3):  # tucked in the air: much shorter than standing
                world.alpha_composite(figure(80, 50, (90, 90, 120, 255), lean=k % 4), (225, 300 + JUMP[i]))
            else:
                world.alpha_composite(body, (225, 260 + (JUMP[i] if name == "跳跃" else 0)))
            world.save(ref / f"{k:04d}.png")
        if brief and after:
            self.run_cli("brief", "set", pid, "scope.preset=quick", f"scope.after_pilot={after}")
        self.pid, self.design_dir, self.native, self.clips = pid, design, native, clips
        if drawn:
            self.draw(drawn)
        return design, native

    def slots(self, *names):
        return [s for n, a, b in self.clips if n in names for s in range(a, b + 1)]

    def draw(self, slots, color=(200, 60, 60)):
        """A faithful drawing: the original's silhouette in another colour. Another colour = other pixels, same pose."""
        ref = self.work / "materials" / f"{self.pid}_source" / "reference_composite" / "frames"
        for s in slots:
            alpha = Image.open(ref / f"{s:04d}.png").getchannel("A")
            im = Image.new("RGBA", (500, 500), color + (255,))
            im.putalpha(alpha)
            im.save(self.native / f"{s:04d}.png")

    def checks(self, flagged=()):
        """The program checks: the real motion review, and a grip report in kit/grip_check.py's format (synthetic)."""
        self.run_cli("motion", self.pid, "--json")
        self.flagged = set(flagged)
        out = self.work / "output" / f"{self.pid}_v01"
        rows = []
        for p in sorted((out / "native_frames").glob("*.png")):
            s = int(p.stem)
            notes = ["握点1附近缺少人物像素"] if s in flagged else []
            rows.append(dict(frame=s + 1, slot=s, origin="reference", points=[[262, 330]],
                             equipment=dict(fist=dict(notes=notes))))
        folder = out / "qa" / "grip" / "all"
        folder.mkdir(parents=True, exist_ok=True)
        report = folder / "report.json"
        report.write_text(json.dumps(dict(rows=rows, flagged=[s + 1 for s in flagged], manual=[], missing=[]),
                                     ensure_ascii=False), "utf-8")
        later = time.time() + 2  # strictly newer than the frames it read
        os.utime(report, (later, later))

    def review_findings(self, *names, note="看过证据图：空中蜷身本来就矮，原版也一样"):
        """The agent looked at every open motion finding of these groups (motion --review ok)."""
        report = json.loads((self.design_dir / "motion" / "report.json").read_text("utf-8"))
        ids = [f["id"] for g in report["groups"] if g["action"] in names for f in g.get("findings", []) if f["status"] == "open"]
        for fid in ids:
            self.run_cli("motion", self.pid, "--review", fid, "--verdict", "ok", "--note", note)
        return ids

    def stage(self, *args):
        return json.loads(self.run_cli("stage", self.pid, *args, "--json").stdout)

    def groups(self, s=None):
        s = s or self.stage()
        return {g["action"]: g for g in s["groups"]}

    def agent_ok(self, *names):
        """The agent looked at these groups: each hold it could see in the check images (sheet check --grip-ok; frames the
        grip check flagged need their own look, as the stage asks), then the whole group (stage --agent-ok). Frames placed
        straight into native_frames count as "hold not checked" until then (regression D-2)."""
        slots = [s for s in self.slots(*names) if s not in getattr(self, "flagged", ()) and (self.native / f"{s:04d}.png").is_file()]
        if slots:
            self.run_cli("sheet", "check", self.pid, "--slots", ",".join(map(str, slots)), "--grip-ok", "--note", "检查图里拳头包住握点")
        args = [x for n in names for x in ("--agent-ok", n)]
        self.run_cli("stage", self.pid, *args, "--note", "开关装备看了整组，手脚、循环和握持都对")

    def to_phase1b(self):
        self.make(drawn=())
        self.draw(self.slots("休闲待机", "奔跑"))
        self.run_cli("pilot", self.pid, "set", "--clip", "休闲待机", "--clip", "奔跑")
        self.checks()
        self.agent_ok("休闲待机", "奔跑")
        self.run_cli("pilot", self.pid, "approve", "--note", "小样可以")

    def to_phase2(self):
        self.to_phase1b()
        self.draw(self.slots("战斗待机", "走路", "跳跃"))
        self.checks()
        self.review_findings("战斗待机", "走路", "跳跃")
        self.agent_ok("战斗待机", "走路", "跳跃")

    # ------------------------------------------------------------ phases

    def test_pilot_approval_moves_on_to_the_common_actions(self):
        self.make()
        s = self.stage()
        self.assertEqual(s["phase"], "phase1a")
        self.assertEqual(s["next_batches"][0]["actions"], ["休闲待机", "奔跑"])
        self.assertEqual(s["next_batches"][0]["slots"], self.slots("休闲待机", "奔跑"))
        self.draw(self.slots("休闲待机", "奔跑"))
        s = self.stage()
        g = self.groups(s)
        self.assertEqual((g["休闲待机"]["drawn"]["state"], g["休闲待机"]["machine"]["state"]), ("complete", "todo"))
        self.assertEqual(g["休闲待机"]["agent"]["state"], "waiting", "no look before the program checks ran")
        self.assertEqual(s["next_batches"], [])
        status = self.json_cli("status", self.pid)
        self.assertIn("先自查", status["next"], "checks before the player looks")
        self.assertIn("确认", status["next"])
        self.checks()
        g = self.groups()
        # The checks ran on these pixels; a check the synthetic figure gives no data for stays no_data, never "pass".
        self.assertIn(g["奔跑"]["machine"]["state"], ("pass", "no_data"), g["奔跑"]["machine"])
        self.assertEqual(g["奔跑"]["agent"]["state"], "todo")
        self.agent_ok("休闲待机", "奔跑")
        s = self.stage()
        self.assertTrue(s["phases"]["phase1a"]["done"])
        approve = next(w for w in s["waiting"] if w["kind"] == "approve_pilot")
        self.assertTrue(approve["blocking"] and approve["ready"])
        self.assertEqual(s["phase"], "phase1a", "the player approves the pilot, not the agent")
        self.run_cli("pilot", self.pid, "approve", "--note", "小样可以")
        s = self.stage()
        self.assertEqual(s["phase"], "phase1b")
        self.assertEqual(s["phases"]["phase1b"]["actions"], ["战斗待机", "走路", "跳跃"])
        self.assertEqual(s["next_batches"][0]["actions"], ["战斗待机", "走路", "跳跃"])
        self.assertEqual(sorted(s["next_batches"][0]["slots"]), self.slots("战斗待机", "走路", "跳跃"))
        self.assertEqual(self.groups(s)["休闲待机"]["player"]["state"], "approved")
        status = self.json_cli("status", self.pid)
        self.assertIn("全部角色动作", status["next"])
        self.assertIn("战斗待机、走路、跳跃", status["next"])
        self.assertEqual(status["production"]["phase"], "phase1b")
        self.assertIn("制作阶段：第二步", self.run_cli("resume", self.pid).stdout)

    def test_common_actions_then_the_rest_in_batches_by_pose_and_phase(self):
        self.to_phase2()
        s = self.stage("--batches", "10")
        self.assertEqual(s["phase"], "phase2", s["groups"])
        review = next(w for w in s["waiting"] if w["kind"] == "review_batch")
        self.assertFalse(review["blocking"], "the player looks once at the common actions; no approval per action")
        self.assertEqual(review["actions"], ["战斗待机", "走路", "跳跃"])
        batches = s["next_batches"]
        self.assertEqual([b["actions"] for b in batches], [["上勾拳起手"], ["倒地"], ["连段"]],
                         "wind-up first, a lying pose never shares a batch with standing ones, fast combos last")
        self.assertEqual(batches[1]["poses"], ["lying"])
        self.assertEqual(sorted(s for b in batches for s in b["slots"]), self.slots("倒地", "上勾拳起手", "连段"),
                         "advice only: every frame that still has to be drawn is in a batch")
        jump = self.groups(s)["跳跃"]
        self.assertEqual(jump["pose"], "mixed")  # take-off standing, tucked in the air
        self.assertTrue(all(len({r["pose"]}) == 1 for b in batches for r in b["rows"]))

    def test_pilot_only_stops_and_can_go_on_later(self):
        self.make(after="stop")
        self.draw(self.slots("休闲待机", "奔跑"))
        self.run_cli("pilot", self.pid, "approve")
        s = self.stage()
        self.assertEqual(s["phase"], "stopped")
        self.assertEqual(s["next_batches"], [])
        self.assertIn("只要小样", self.json_cli("status", self.pid)["next"])
        self.run_cli("brief", "set", self.pid, "scope.after_pilot=full")
        s = self.stage()
        self.assertEqual(s["phase"], "phase1b")
        self.assertEqual(s["next_batches"][0]["actions"], ["战斗待机", "走路", "跳跃"])

    def test_without_the_players_word_the_full_set_waits_for_one_question(self):
        self.make(after=None)
        self.draw(self.slots("休闲待机", "奔跑"))
        self.run_cli("pilot", self.pid, "approve")
        s = self.stage()
        self.assertEqual(s["phase"], "await_scope")
        self.assertEqual(s["next_batches"], [])
        self.assertIn("要不要继续", self.json_cli("status", self.pid)["next"])

    def test_workbench_decisions_come_first_in_status_and_resume(self):
        self.make()
        self.draw(self.slots("休闲待机", "奔跑"))
        log = self.design_dir / "workbench" / "decisions.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps(dict(op="decide", id=1, button="pilot_continue", label="满意，继续全套", stage="pilot", by="user",
                                       note="挺好", t="2026-12-18 10:00:00"), ensure_ascii=False) + "\n", "utf-8")
        s = self.json_cli("status", self.pid)
        self.assertEqual([d["id"] for d in s["workbench_decisions"]], [1])
        self.assertIn("工作台里玩家点了", s["next"])
        self.assertIn("满意，继续全套", s["next"])
        self.assertIn("等待 Agent 读取", self.run_cli("resume", self.pid).stdout)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(op="ack", id=1, by="agent", note="已记录小样确认")) + "\n")
        s = self.json_cli("status", self.pid)
        self.assertEqual(s["workbench_decisions"], [])
        self.assertNotIn("工作台里玩家点了", s["next"])

    # ------------------------------------------------------------ invalidation

    def test_a_redrawn_frame_voids_only_its_own_group(self):
        self.to_phase2()
        self.run_cli("pilot", self.pid, "approve-action", "--clip", "走路", "--clip", "战斗待机")
        before = self.groups()
        self.assertTrue(all(before[n]["done"] for n in ("战斗待机", "走路", "跳跃")))
        self.draw([12], color=(60, 160, 60))  # redraw one walking frame
        s = self.stage()
        g = self.groups(s)
        self.assertEqual(g["走路"]["machine"]["state"], "todo")
        self.assertIn(g["走路"]["agent"]["state"], ("waiting",))
        self.assertEqual(g["走路"]["player"]["state"], "changed")
        for name in ("休闲待机", "奔跑", "战斗待机", "跳跃"):
            self.assertTrue(g[name]["done"], name)
            self.assertNotEqual(g[name]["machine"]["state"], "todo", name)  # findings the agent accepted stay as they were
        self.assertEqual(g["战斗待机"]["player"]["state"], "approved")
        self.assertEqual(s["phase"], "phase1b", "the walk has to be checked again before the rest")
        self.checks()
        g = self.groups()
        self.assertEqual(g["走路"]["agent"]["state"], "todo", "a new look is needed for the new pixels")
        self.review_findings("走路", note="看过证据图：第 13 帧换了颜色是这次返修要的")
        self.agent_ok("走路")
        self.assertTrue(self.groups()["走路"]["done"])

    def test_a_flagged_grip_needs_the_agents_look_at_that_frame(self):
        self.to_phase1b()
        self.draw(self.slots("战斗待机"))
        self.checks(flagged=[6])
        g = self.groups()["战斗待机"]
        self.assertEqual((g["machine"]["state"], g["machine"]["grip"]), ("flag", "flag"))
        self.assertEqual(g["machine"]["grip_frames"]["flagged"], [7])
        self.agent_ok("战斗待机")
        g = self.groups()["战斗待机"]
        self.assertEqual(g["agent"]["state"], "todo", "a group look does not replace looking at the flagged hold")
        self.assertIn("第 7 帧", g["agent"]["pending"][0])
        self.run_cli("sheet", "check", self.pid, "--slots", "6", "--grip-ok", "--note", "检查图里拳头包住握点，是袖口挡住")
        self.assertTrue(self.groups()["战斗待机"]["done"])

    def test_restore_voids_only_what_changed_and_work_goes_on(self):
        self.to_phase1b()
        pilot_snap = self.json_cli("snapshot", self.pid, "--label", "小样确认")["name"]
        self.draw(self.slots("战斗待机", "走路", "跳跃"))
        self.checks()
        self.review_findings("战斗待机", "走路", "跳跃")
        self.agent_ok("战斗待机", "走路", "跳跃")
        self.run_cli("stage", self.pid, "--attempt", "走路", "--frames", "12", "--check", "support", "--score", "0.5")
        r = self.json_cli("restore", self.pid, pilot_snap)
        self.assertEqual(sorted(r["stage"]["missing"]), ["战斗待机", "走路", "跳跃"])
        self.assertIn("其他动作的检查和确认照旧有效", r["note"])
        s = self.stage()
        g = self.groups(s)
        self.assertEqual(s["phase"], "phase1b")
        for name in ("休闲待机", "奔跑"):
            self.assertTrue(g[name]["done"], name)
            self.assertEqual(g[name]["player"]["state"], "approved")
        self.assertEqual({g[n]["drawn"]["state"] for n in ("战斗待机", "走路", "跳跃")}, {"none"})
        self.assertEqual(s["next_batches"][0]["actions"], ["战斗待机", "走路", "跳跃"], "go on from where the snapshot was")
        self.assertEqual(len(s["repairs"]["open"]), 1, "the repair count survives the restore (stage.json is a kept log)")
        self.assertEqual(sorted(s["last_restore"]["missing"]), ["战斗待机", "走路", "跳跃"])
        # The same drawings again (e.g. restored forward, or redrawn identically): the old looks are recognised by pixels.
        self.draw(self.slots("战斗待机", "走路", "跳跃"))
        self.checks()
        g = self.groups()
        self.assertTrue(all(g[n]["done"] for n in ("战斗待机", "走路", "跳跃")), {n: g[n]["agent"] for n in ("跳跃",)})

    # ------------------------------------------------------------ automatic repairs

    def test_two_automatic_repairs_then_the_player_looks_at_the_best(self):
        self.make()
        self.draw(self.slots("休闲待机", "奔跑", "走路"))
        a, b = self.base / "候选 一.png", self.base / "候选 二.png"
        Image.new("RGBA", (500, 500), (1, 2, 3, 255)).save(a)
        Image.new("RGBA", (500, 500), (4, 5, 6, 255)).save(b)
        r1 = self.stage("--attempt", "走路", "--frames", "12,13", "--check", "support", "--score", "0.7", "--candidate", str(a))
        self.assertEqual((r1["attempts"], r1["status"]), (1, "open"))
        r2 = self.stage("--attempt", "走路", "--frames", "13,12", "--check", "support", "--score", "0.4", "--candidate", str(b))
        self.assertEqual((r2["attempts"], r2["status"], r2["best"]["n"]), (2, "escalated", 1))
        third = self.run_cli("stage", self.pid, "--attempt", "走路", "--frames", "12,13", "--check", "support", "--score", "0.9",
                             ok=False)
        self.assertNotEqual(third.returncode, 0)
        self.assertIn("不再自动重试", third.stderr)
        s = self.stage()
        esc = s["repairs"]["escalated"]
        self.assertEqual(len(esc), 1)
        self.assertEqual((esc[0]["attempts"], esc[0]["best"]["score"]), (2, 0.7), "the third try was not recorded")
        kept = self.work / esc[0]["best"]["candidate"]
        self.assertTrue(kept.is_file())
        self.assertEqual(Image.open(kept).getpixel((0, 0))[:3], (1, 2, 3), "the best candidate is kept, not the last one")
        repairs = next(w for w in s["waiting"] if w["kind"] == "repairs")
        self.assertFalse(repairs["blocking"])
        self.assertIn("走路", repairs["text"])
        # Another place has its own count; the player may allow more tries, recorded with their words.
        other = self.stage("--attempt", "走路", "--frames", "12", "--check", "看图", "--score", "0.5")
        self.assertEqual(other["attempts"], 1)
        more = self.stage("--more-tries", esc[0]["key"], "--note", "玩家说再试一次")
        self.assertEqual((more["limit"], more["status"]), (4, "open"))
        fixed = self.stage("--attempt", "走路", "--frames", "12,13", "--check", "support", "--score", "0.95", "--fixed")
        self.assertEqual((fixed["status"], fixed["best"]["n"]), ("resolved", 3))
        # Paid services, authorisation and a larger scope are separate questions for the player.
        q = self.stage("--ask", "paid", "--note", "跳跃要用收费模型重画")
        self.assertIn("request_paid", [w["kind"] for w in self.stage()["waiting"]])
        self.stage("--answer", str(q["id"]), "--note", "玩家不要")
        self.assertNotIn("request_paid", [w["kind"] for w in self.stage()["waiting"]])

    # ------------------------------------------------------------ persistence and compatibility

    def test_a_new_process_reads_the_records_back(self):
        self.make()
        self.draw(self.slots("休闲待机", "奔跑"))
        self.checks()
        self.run_cli("sheet", "check", self.pid, "--slots", ",".join(map(str, self.slots("奔跑"))), "--grip-ok", "--note", "拳头包住握点")
        py = lambda code: subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ROOT / "scripts")], capture_output=True,  # noqa: E731
                                         text=True, encoding="utf-8", env=self.env, check=True).stdout
        py("import sys; sys.path.insert(0, sys.argv[1]); from dnfmodel import stage; "
           "stage.mark_agent('stagechar', ['奔跑'], 'ok', '看过整组')")
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); from dnfmodel import stage; "
                "s = stage.summary('stagechar'); print(json.dumps(dict(phase=s['phase'], run=[g['agent']['state'] for g in s['groups'] "
                "if g['action'] == '奔跑'][0], batches=stage.next_batches('stagechar'))))")
        out = json.loads(py(code))
        self.assertEqual((out["phase"], out["run"], out["batches"]), ("phase1a", "ok", []))
        self.assertTrue((self.design_dir / "stage.json").is_file())

    def test_an_old_project_without_stage_or_brief(self):
        self.project(frames=20, drawn=list(range(20)))  # the flow fixture: 待机, 叉腰待机, 跑步, 走路; no brief, no stage.json
        self.pid = "flowchar"
        s = self.stage()
        self.assertTrue(s["legacy"])
        self.assertNotEqual(s["phase"], "phase1a", "an old finished project is never sent back to the pilot")
        self.assertEqual(len(s["groups"]), 4)
        self.assertEqual(self.groups(s)["走路"]["machine"]["state"], "todo")
        self.assertEqual(self.groups(s)["走路"]["agent"]["state"], "waiting")
        self.assertTrue(any("战斗待机" in gap for gap in s["gaps"]), "a missing battle idle is a gap, not a guess")
        status = self.json_cli("status", "flowchar")
        self.assertNotIn("小样已画完", status["next"])
        self.assertIn("制作阶段", self.run_cli("status", "flowchar").stdout)

    def test_an_old_project_with_only_the_pilot_drawn_is_still_in_the_pilot(self):
        self.project(frames=20, drawn=list(range(4, 12)))
        self.pid = "flowchar"
        s = self.stage()
        self.assertEqual(s["phase"], "phase1a")
        self.assertFalse(s["legacy"])

    def test_another_class_is_staged_by_its_own_action_names(self):
        self.make(clips=MAGE, cls="mage")
        s = self.stage()
        self.assertEqual(s["phases"]["phase1a"]["actions"], ["待机站立", "战斗跑"])
        self.assertEqual(s["phases"]["phase1b"]["actions"], ["战斗待机", "默认走路", "跳跃"])
        fam = {g["action"]: g["family"] for g in s["groups"]}
        self.assertEqual((fam["战斗待机"], fam["默认走路"], fam["跳跃"], fam["召唤"]), ("battle_idle", "walk", "jump", "cast"))
        self.assertFalse(any("没找到" in gap for gap in s["gaps"]), s["gaps"])
        self.assertTrue(any("174" in gap for gap in s["gaps"]), "the class guide's frame numbers do not apply and it says so")

    def test_a_missing_family_is_named_as_a_gap(self):
        self.make(clips=[("默认走路", 0, 9), ("待机站立", 10, 13), ("战斗跑", 14, 17), ("跳跃", 18, 23), ("召唤", 24, 27)], cls="mage")
        s = self.stage()
        self.assertTrue(any("没找到战斗待机" in gap for gap in s["gaps"]), s["gaps"])
        self.assertEqual(s["phases"]["phase1b"]["actions"], ["默认走路", "跳跃"])


if __name__ == "__main__":
    unittest.main()
