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
import urllib.error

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


# ---------------------------------------------------------------- 2. action groups of a class without a hand-written guide


class StaleGroups(Blind):
    """The agent regrouped clips.json after `dnfmodel new`; the pilot must follow clips.json, not the reference index."""

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=[])
        index = self.work / "materials" / f"{PID}_source" / "pilot" / "index.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        # The day `new` ran, the preset called the battle stance (4-7 here) 待机.
        index.write_text(json.dumps([dict(part=1, action="待机", slots=[4, 5, 6, 7]), dict(part=2, action="跑步", slots=[8, 9, 10, 11])],
                                    ensure_ascii=False), "utf-8")
        clips = [dict(name="待机", start=0, end=3), dict(name="战斗待机", start=4, end=7), dict(name="跑步", start=8, end=11),
                 dict(name="走路", start=12, end=19)]
        (self.design / "clips.json").write_text(json.dumps(dict(clips=clips), ensure_ascii=False), "utf-8")

    def test_pilot_set_reads_the_current_clips(self):
        r = self.json_cli("pilot", PID, "set", "--clip", "待机", "--clip", "跑步")
        self.assertEqual(r["slots"], [0, 1, 2, 3, 8, 9, 10, 11])
        plan = self.json_cli("sheet", "plan", PID, "--clip", "待机", "--clip", "跑步")
        self.assertEqual(plan["slots"], [0, 1, 2, 3, 8, 9, 10, 11])
        self.assertTrue(any("旧分段" in w for w in plan["warnings"]), plan["warnings"])

    def test_inferred_groups_are_flagged_in_the_plan(self):
        data = json.loads((self.design / "clips.json").read_text("utf-8"))
        for c in data["clips"]:
            if c["name"] in ("待机", "跑步"):
                c["inferred"] = True
        (self.design / "clips.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        plan = self.json_cli("sheet", "plan", PID, "--clip", "待机", "--clip", "跑步")
        self.assertTrue(any("没有手写指南" in w for w in plan["warnings"]), plan["warnings"])
        prompt = (self.work / plan["prompt"]).read_text("utf-8")
        self.assertIn("没有手写指南", prompt)


KIT = ROOT / ".claude" / "skills" / "dnf-character-patch" / "scripts"


class PriestLayers:
    """The female priest's first 13 frames as the client draws them (measured read-only 2026-12-18, shapes simplified):
    0-8 relaxed idle, feet together, 116 px tall; 9-12 battle stance, feet wide apart, 103 px tall."""

    def layer_world(self, layer, i):
        w = Image.new("RGBA", (500, 500))
        if not layer.startswith("skin"):
            return w
        d = ImageDraw.Draw(w)
        breath = i % 2
        if i <= 8:
            d.rectangle((240, 270 + breath, 262, 385), fill=(200, 180, 170, 255))      # body, feet together (span 22)
            d.ellipse((242, 254 + breath, 260, 272 + breath), fill=(200, 180, 170, 255))
        else:
            d.rectangle((236, 290 + breath, 264, 345), fill=(200, 180, 170, 255))       # lower torso
            d.ellipse((242, 283 + breath, 260, 301 + breath), fill=(200, 180, 170, 255))
            d.polygon([(240, 345), (250, 345), (212, 385), (200, 385)], fill=(200, 180, 170, 255))   # legs apart (span ~90)
            d.polygon([(250, 345), (260, 345), (292, 385), (280, 385)], fill=(200, 180, 170, 255))
        return w

    def composite(self, i):
        return self.layer_world("skin/x", i)


class IdleInference(unittest.TestCase):

    def setUp(self):
        sys.path[:0] = [str(KIT), str(ROOT / "scripts")]
        from kit import class_survey
        self.cs = class_survey
        self.skel = class_survey.Skeleton(id="priest_at", name="女圣职者", short="pg", frames=13, figure=("skin/x",), order=("skin/x",))

    def test_battle_stance_preset_is_renamed_and_the_relaxed_idle_found(self):
        core, notes, checks = self.cs.refine_core(self.skel, PriestLayers(), {"待机": [9, 12]}, [(0, 8), (9, 12)])
        self.assertEqual(core, {"待机": [0, 8], "战斗待机": [9, 12]})
        self.assertTrue(checks["待机"]["standing"] and checks["before"]["standing"])
        self.assertIn("推断", notes[0])

    def test_a_relaxed_preset_idle_is_kept(self):
        core, notes, _ = self.cs.refine_core(self.skel, PriestLayers(), {"待机": [0, 3]}, [(0, 8), (9, 12)])
        self.assertEqual(core, {"待机": [0, 3]})
        self.assertIn("确认", notes[0])

    def test_a_moving_group_is_not_called_idle(self):
        class Moving(PriestLayers):
            def layer_world(self, layer, i):
                w = super().layer_world(layer, i)
                return w.transform(w.size, Image.Transform.AFFINE, (1, 0, -12 * (i % 4), 0, 1, -9 * (i % 3)))
        core, notes, _ = self.cs.refine_core(self.skel, Moving(), {"待机": [9, 12]}, [(0, 8), (9, 12)])
        self.assertNotIn("待机", core)
        self.assertIn("待辨认", notes[0])

    def test_mark_inferred_and_plan_for_keep_every_frame_once(self):
        from new_character import mark_inferred, plan_for
        clips = mark_inferred(plan_for(dict(frames=13), dict(core={"待机": [0, 8], "战斗待机": [9, 12]}), [(0, 8), (9, 12)]),
                              {"待机": [0, 8], "战斗待机": [9, 12]})
        self.assertEqual([(c["name"], c["start"], c["end"], c.get("inferred")) for c in clips],
                         [("待机", 0, 8, True), ("战斗待机", 9, 12, True)])

    def test_unnamed_standing_group_gets_no_attack_phases(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_dnfmodel_classdb import FakeLayers, skeleton, NO_TIMING
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp) / "game"
            game.mkdir()
            prof = self.cs.survey(None, game, Path(tmp) / "work", clips=[dict(name="待辨认 1–4", start=0, end=3),
                                                                          dict(name="攻击", start=4, end=7)],
                                  skel=skeleton(), source=FakeLayers(), timing=NO_TIMING)
        g = next(g for g in prof["groups"] if g["action"].startswith("待辨认"))
        self.assertEqual(g["phases"]["candidates"], [], g["phases"])
        attack = next(g for g in prof["groups"] if g["action"] == "攻击")
        self.assertTrue(attack["phases"]["candidates"])


# ---------------------------------------------------------------- 4. a cell that shows another pose


class PoseMismatch(Blind):

    def cross(self, h):
        """A pose that is nothing like the standing original: two thin diagonals spanning a wide box, the same height."""
        im = Image.new("RGBA", (360, h + 4))
        d = ImageDraw.Draw(im)
        d.line((0, 0, 359, h - 1), fill=(60, 90, 200, 255), width=14)
        d.line((359, 0, 0, h - 1), fill=(60, 90, 200, 255), width=14)
        return im

    def sheet(self, path, odd=(2,)):
        im = Image.new("RGBA", (1600, 520))
        for k, x in enumerate((0, 400, 800, 1200)):
            fig = self.cross(360) if k in odd else figure(360, 140, (60, 90, 200, 255))
            im.alpha_composite(fig, (x + 20, 500 - fig.height))
        im.save(path)
        return path

    def test_cell_unlike_the_original_pose_is_flagged(self):
        self.project()
        r = self.json_cli("sheet", "import", PID, str(self.sheet(self.base / "s.png")), "--order", "4,5,6,7", "--dry-run")
        by = {f["frame"]: f for f in r["frames"]}
        self.assertTrue(any("姿势和原版第 7 帧不像" in x for x in by[7]["flags"]), by[7])
        for frame in (5, 6, 8):
            self.assertFalse(any("不像" in x for x in by[frame]["flags"]), by[frame])
            self.assertGreater(by[frame]["pose_overlap"], 0.5)
        self.assertLess(by[7]["pose_overlap"], 0.3)
        self.assertIn(7, r["flagged"])
        text = self.run_cli("sheet", "import", PID, str(self.base / "s.png"), "--order", "4,5,6,7", "--dry-run").stdout
        self.assertIn("第 7 帧", text)
        self.assertIn("不像", text)

    def test_whole_sheet_for_another_pose_gets_a_batch_note(self):
        self.project()
        r = self.json_cli("sheet", "import", PID, str(self.sheet(self.base / "all.png", odd=(0, 1, 2, 3))), "--order", "4,5,6,7",
                          "--dry-run")
        self.assertTrue(any("整批的轮廓和原版重合偏低" in n for n in r["notes"]), r["notes"])


# ---------------------------------------------------------------- 5 and 6. grip pictures: numbering, every equipment, boards --weapon

FAKE_OVERLAY = """
from PIL import ImageDraw
class FakeOverlay:
    # Two equipments drawn as coloured bars at the right hand (x 262-272, y 318-328 of the synthetic figure).
    default = "lance"
    weapons = {"lance": dict(label="长枪", layers=["x"]), "club": dict(label="棍棒", layers=["y"])}
    options = [dict(id="lance", label="长枪", layers=["x"]), dict(id="club", label="棍棒", layers=["y"])]
    foreground, trial = set(), {}
    colour = {"lance": (250, 220, 40, 255), "club": (40, 220, 250, 255)}
    def compose(self, image, slot, side, kind=None):
        kind = (kind or self.default).split(":")[0]
        out = image.copy()
        ImageDraw.Draw(out).rectangle((262, 318, 300, 326), fill=self.colour[kind])
        return out
"""


class GripPictures(Blind):

    def run_grip(self, frames=None):
        """kit/grip_check.run on the synthetic project with the fake overlay; returns the report."""
        path = self.design / "patch.json"
        data = json.loads(path.read_text("utf-8"))
        data.update(title="流程角色", body="skin/x", composite_order=["skin/x"], figure_layers=["skin/x"], cover_layers=[],
                    standing_frames=[0, 3])
        path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        code = FAKE_OVERLAY + f"""
import os
os.environ["PATCH_ID"] = "{PID}"
import dnfmodel_env as env
env.add_paths()
sys.path.insert(0, str(env.KIT_SCRIPTS))
import workbench.character_preview as cp
cp.load = lambda *a, **k: FakeOverlay()
from kit import hands
hands.sprite_hands = lambda i: [(267.0, 322.0, None, "contact")]
from kit.config import P
from kit import grip_check
grip_check.run(P, "all", {frames!r})
"""
        r = self.py(code, ok=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        report = self.native.parent / "qa" / "grip" / "all" / "report.json"
        return json.loads(report.read_text("utf-8")), r.stdout

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=[0, 1, 2, 3, 17, 18, 19])

    def test_pictures_are_named_by_player_frame_and_file(self):
        sys.path.insert(0, str(ROOT / ".claude" / "skills" / "dnf-character-patch" / "scripts"))
        from kit.grip_check import image_name
        self.assertEqual(image_name(18, "lance"), "f018_file0017_lance.png")
        report, out = self.run_grip()
        self.assertIn("native_frames/0017.png", report["numbering"])
        self.assertIn("第 18 帧", out)

    def test_frames_option_draws_every_equipment_even_without_a_warning(self):
        report, out = self.run_grip("18-19")
        look = self.native.parent / "qa" / "grip" / "all" / "look"
        names = sorted(p.name for p in look.glob("*.png"))
        self.assertEqual(names, ["f018_file0017_club.png", "f018_file0017_lance.png", "f019_file0018_club.png", "f019_file0018_lance.png"])
        self.assertEqual(report["look"], [18, 19])
        self.assertEqual(report["frames"], 7, "the report still covers every drawn frame")
        row = next(r for r in report["rows"] if r["frame"] == 18)
        self.assertEqual(row["equipment"]["club"]["look"], "look/f018_file0017_club.png")
        with Image.open(look / "f018_file0017_club.png") as im:
            arr = np.asarray(im.convert("RGB"))
        self.assertTrue(((arr[..., 0] < 80) & (arr[..., 1] > 200) & (arr[..., 2] > 230)).any(), "the club is drawn")

    def test_boards_weapon_draws_each_equipment_over_every_frame(self):
        code = FAKE_OVERLAY + f"""
from dnfmodel import boards
r = boards.make("{PID}", "待机", "hands", weapon="all", overlay=FakeOverlay())
print(json.dumps(r, ensure_ascii=False))
"""
        r = self.py(code)
        made = [b for b in r["boards"] if b["kind"] == "hands"]
        self.assertEqual(sorted(b["weapon"] for b in made), ["club", "lance"])
        for b in made:
            self.assertIn(b["weapon"], b["path"])
            self.assertEqual(b["frames"], [1, 2, 3, 4])
        self.assertIn("装备 lance", r["checklist"])
        one = self.py(code.replace('weapon="all"', 'weapon="棍棒"'))
        self.assertEqual([b["weapon"] for b in one["boards"]], ["club"])

    def test_boards_weapon_without_a_client_says_so(self):
        r = self.run_cli("boards", PID, "--clip", "待机", "--weapon", "all", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("客户端", r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)


# ---------------------------------------------------------------- 7. 先看我.txt is for the player


class PlayerReadme(Blind):

    def test_readme_has_plain_words_and_the_agent_notes_stay_in_the_manifest(self):
        design, native = self.project(drawn=range(20))
        self.open_issue(design, "跑步", 18)
        n = self.open_issue(design, "待机", 2)
        self.run_cli("issue-fix", PID, str(n), "改了手")
        out = self.py("""
            from dnfmodel import export, common
            export.run_kit = lambda design, *args, check=True: None
            data = common.patch_data('flowchar')
            npk = common.out_dir('flowchar', data) / f"{data['npk_stem']}_v01.NPK"
            npk.write_bytes(b'not a real npk')
            (npk.parent / 'validation.json').write_text(json.dumps(dict(sha256=common.sha256(npk))), 'utf-8')  # as a build leaves it
            r = export.export('flowchar', skip_build=True, skip_grip=True, allow_old=True)  # a package not built by export (review3 M4)
            print(json.dumps(r, ensure_ascii=False))
        """)
        folder = Path(out["folder"])
        text = (folder / "先看我.txt").read_text("utf-8")
        for word in ("Agent", "design/", "report.md", "告诉玩家", "导出不阻止", "dnfmodel", "工作台帧号", ".json"):
            self.assertNotIn(word, text)
        self.assertIn("跑步第 19 帧", text)
        self.assertIn("等你复核：待机第 3 帧", text)
        manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
        self.assertTrue(any("告诉玩家" in n for n in manifest["notes"]), manifest["notes"])
        self.assertEqual(manifest["player_notes"], out["player_notes"])
        self.assertTrue(any("告诉玩家" in n for n in out["notes"]))


# ---------------------------------------------------------------- 8. a second project: preferences, same class, gender, failed new


class SecondProject(Blind):

    def test_new_brief_carries_what_the_player_said_in_another(self):
        self.run_cli("brief", "start", "chiyan", "--name", "赤燕", "--class", "女格斗家")
        self.run_cli("brief", "set", "chiyan", "budget.paid=none", "scope.after_pilot=stop")
        self.run_cli("brief", "note", "chiyan", "先看看效果，不想额外花钱")
        r = self.json_cli("brief", "start", "chiyan_pr", "--name", "赤燕", "--class", "女圣职者")
        self.assertEqual(r["carried"]["project"], "chiyan")
        self.assertEqual(r["carried"]["answers"], {"budget.paid": "none", "scope.after_pilot": "stop"})
        data = json.loads((self.work / "design" / "chiyan_pr" / "brief.json").read_text("utf-8"))
        self.assertEqual(data["answers"]["budget.paid"]["source"], "default")
        self.assertEqual(data["answers"]["budget.paid"]["from"], "chiyan")
        text = self.run_cli("brief", "start", "chiyan_mg", "--name", "赤燕", "--class", "女法师").stdout
        self.assertIn("沿用了玩家在工程", text)
        self.assertIn("先看看效果", text)
        pending = self.json_cli("brief", "next", "chiyan_pr", "--count", "30")
        asked = [q["key"] for q in pending["questions"]]
        self.assertNotIn("budget.paid", asked)
        # the player changes their mind here: their words win
        self.run_cli("brief", "set", "chiyan_pr", "budget.paid=ask")
        data = json.loads((self.work / "design" / "chiyan_pr" / "brief.json").read_text("utf-8"))
        self.assertEqual((data["answers"]["budget.paid"]["value"], data["answers"]["budget.paid"]["source"]), ("ask", "user"))

    def test_gender_follows_the_class(self):
        self.run_cli("brief", "start", "chiyan", "--name", "赤燕", "--class", "女格斗家")
        data = json.loads((self.work / "design" / "chiyan" / "brief.json").read_text("utf-8"))
        self.assertEqual(data["answers"]["character.gender"]["value"], "female")
        self.assertEqual(data["answers"]["character.gender"]["source"], "default")
        self.run_cli("brief", "set", "chiyan", "target.class=男格斗家")
        data = json.loads((self.work / "design" / "chiyan" / "brief.json").read_text("utf-8"))
        self.assertEqual(data["answers"]["character.gender"]["value"], "male")
        self.run_cli("brief", "set", "chiyan", "character.gender=other")
        self.run_cli("brief", "set", "chiyan", "target.class=女格斗家")
        data = json.loads((self.work / "design" / "chiyan" / "brief.json").read_text("utf-8"))
        self.assertEqual(data["answers"]["character.gender"]["value"], "other", "what the player said stays")
        self.run_cli("brief", "start", "solo", "--name", "某人")
        self.run_cli("brief", "set", "solo", "target.class=女法师", "--source", "agent")
        self.assertNotIn("character.gender", [q["key"] for q in self.json_cli("brief", "next", "solo", "--count", "30")["questions"]])

    def test_new_names_projects_of_the_same_class(self):
        self.project()                                  # 女格斗家改流程角色
        r = self.run_cli("new", "second", "--role", "女格斗家", "--name", "第二个", "--reference", str(self.base / "没有这张图.png"), ok=False)
        self.assertIn("同职业的工程", r.stdout)
        self.assertIn("flowchar", r.stdout)
        self.assertIn("同一时间只能装一个", r.stdout)

    def test_failed_new_explains_the_interview_entry_and_it_can_be_dropped(self):
        self.run_cli("brief", "start", "chiyan_pr", "--name", "赤燕", "--class", "女圣职者")
        r = self.run_cli("new", "chiyan_pr", "--role", "女圣职者", "--name", "赤燕", "--reference", str(self.base / "没有这张图.png"), ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("brief drop chiyan_pr", r.stderr)
        self.run_cli("brief", "drop", "chiyan_pr")
        ids = [p["id"] for p in json.loads((self.work / "design" / "projects.json").read_text("utf-8"))["projects"]]
        self.assertNotIn("chiyan_pr", ids)
        self.assertTrue((self.work / "design" / "chiyan_pr" / "brief.json").is_file(), "the answers stay")
        self.project()
        r = self.run_cli("brief", "drop", "flowchar", ok=False)
        self.assertNotEqual(r.returncode, 0)


# ---------------------------------------------------------------- small items: silent audio, doctor, workbench --stop


def write_wav(path, seconds=1.0, tone=0.0):
    import wave
    n = int(44100 * seconds)
    samples = (np.sin(np.arange(n) * 2 * np.pi * 440 / 44100) * tone * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(samples.tobytes())
    return path


class SmallItems(Blind):

    def test_all_silent_audio_is_named_at_probe_and_refused_at_import(self):
        quiet = write_wav(self.base / "静音.wav")
        r = self.json_cli("media", "probe", str(quiet))
        self.assertTrue(r["silent"])
        self.assertFalse(r["ok"])
        self.assertIn("没有声音", r["fix"])
        self.assertIn("没有声音", self.run_cli("media", "probe", str(quiet), ok=False).stdout)
        loud = self.json_cli("media", "probe", str(write_wav(self.base / "响.wav", 0.5, 0.5)))
        self.assertFalse(loud.get("silent"))
        self.project()
        r = self.run_cli("audio", "import", PID, str(quiet), "--slot", "sounds/char/fighter/ft_atk_01.ogg", "--custom-path", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("没有声音", r.stdout + r.stderr)
        sources = self.work / "design" / PID / "audio" / "sources"
        self.assertEqual(list(sources.glob("*.wav")) if sources.exists() else [], [], "no copy is kept")

    def test_doctor_does_not_push_a_key_the_player_does_not_want(self):
        self.run_cli("brief", "start", "chiyan", "--name", "赤燕", "--class", "女格斗家")
        self.run_cli("brief", "set", "chiyan", "budget.paid=none")
        r = json.loads(self.run_cli("doctor", "--for", "audio", "--json", ok=False).stdout)
        eleven = next(c for c in r["checks"] if c["name"] == "ElevenLabs")
        self.assertIsNone(eleven["ok"])
        self.assertFalse(eleven.get("fix"))
        self.assertIn("不需要", eleven["detail"])
        self.assertNotIn("ElevenLabs", r["summary"])
        self.assertNotIn("secret set", self.run_cli("doctor", "--for", "audio", ok=False).stdout)
        # the player chose ElevenLabs after all: the usual advice comes back
        self.run_cli("brief", "set", "chiyan", "audio.provider=elevenlabs")
        r = json.loads(self.run_cli("doctor", "--for", "audio", "--json", ok=False).stdout)
        self.assertIs(next(c for c in r["checks"] if c["name"] == "ElevenLabs")["ok"], False)

    def test_workbench_stop(self):
        started = self.json_cli("workbench", "--no-browser")
        self.addCleanup(lambda: self.run_cli("workbench", "--stop", ok=False))
        port = int(started["url"].rstrip("/").rsplit(":", 1)[1])
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=10) as r:
            self.assertEqual(r.status, 200)
        # a request without the token from the workspace's .local folder does not stop it
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/shutdown", data=b'{"token": "guess"}',
                                     headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(req, timeout=10)
        r = self.json_cli("workbench", "--stop")
        self.assertTrue(r["stopped"], r)
        with self.assertRaises(OSError):
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3)
        again = self.run_cli("workbench", "--stop")
        self.assertIn("没有在运行", again.stdout)


# ---------------------------------------------------------------- 10. the skill's documents point only inside the package


class SkillLinks(unittest.TestCase):
    SKILL = ROOT / "skills" / "dnfmodel"

    def documents(self):
        return [self.SKILL / "SKILL.md", *sorted((self.SKILL / "references").rglob("*.md"))]

    def test_every_relative_link_resolves_inside_the_package(self):
        bad = []
        root = self.SKILL.resolve()
        for doc in self.documents():
            text = doc.read_text("utf-8")
            for target in re.findall(r"\]\(([^)\s]+)\)", text):
                if re.match(r"[a-z]+:|#", target):
                    continue
                path = (doc.parent / target.split("#")[0]).resolve()
                inside = path == root or root in path.parents
                if not inside or not path.exists():
                    bad.append(f"{doc.relative_to(self.SKILL)} -> {target}")
        self.assertEqual(bad, [])

    def test_no_repository_paths_the_package_does_not_carry(self):
        bad = []
        for doc in self.documents():
            for n, line in enumerate(doc.read_text("utf-8").splitlines(), 1):
                for path in re.findall(r"`((?:docs|design|output|materials|tests)/[^`]*)`", line):
                    # design/<ID>/brief.json and a bare `materials/` are the player's workspace, not files of this repository
                    if "<" not in path and "/" in path.rstrip("/"):
                        bad.append(f"{doc.relative_to(self.SKILL)}:{n} {path}")
                for path in re.findall(r"`(?:runtime/)?scripts/([^`]+)`", line):
                    if not (self.SKILL / "runtime" / "scripts" / path).exists() and "<" not in path:
                        bad.append(f"{doc.relative_to(self.SKILL)}:{n} scripts/{path}")
        self.assertEqual(bad, [], f"{len(bad)} mentions")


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
