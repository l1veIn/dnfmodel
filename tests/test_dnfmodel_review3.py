"""Regression tests for the third independent review (output/night-2026-12-18/agents/review3.md): one class per finding,
each test written to fail before its fix.

Fixtures are synthetic (tests/test_dnfmodel_flow.Base: reference frames and "drawings" are figures, no game client, no
network, no paid service). A killed process is stood in for by what it leaves on disk, as the review's own scripts did.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
import test_dnfmodel_flow  # noqa: E402  (module import: its Sheet tests are not collected again here)
from test_dnfmodel_flow import Base  # noqa: E402

SCRIPTS = ROOT / "scripts"
PID = "flowchar"


def paint(path, colour=(0, 255, 0, 255), box=(240, 300, 260, 320)):
    im = Image.open(path).convert("RGBA")
    ImageDraw.Draw(im).rectangle(box, fill=colour)
    im.save(path)


class Review(Base):

    def py(self, code, ok=True):
        """Python in the test workspace (environment set before dnfmodel_env is imported); returns the last JSON line."""
        head = "import sys, json\nsys.path[:0] = [sys.argv[1], sys.argv[1] + '/workbench']\n"
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", head + textwrap.dedent(code), str(SCRIPTS)], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, cwd=self.base, timeout=600)
        if not ok:
            return r
        if r.returncode:
            self.fail(f"python -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        lines = [line for line in r.stdout.strip().splitlines() if line.strip()]
        return json.loads(lines[-1]) if lines else None

    def issue(self, number, slot, marks, note, unit="跑步"):
        path = self.work / "design" / PID / "workbench" / "issues.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        row = dict(t="2026-12-18 00:00:00", op="open", by="user", issue=number, frames=[slot], asset="character", unit=unit, note=note,
                   marks=[dict(frame=slot, x=x, y=y, r=5) for x, y in marks])
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- H1. 后手 on a frame with one grip point

class OneGripPoint(Review):
    """The synthetic project records one grip point per frame, (262, 330): which hand it is cannot be told."""

    SLOT = 9
    GRIP = (262, 330)

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=list(range(0, 12)))

    def prepare(self, *extra, ok=True):
        args = ("repair", "prepare", PID, "--frame", str(self.SLOT + 1), *extra)
        if ok:
            return self.json_cli(*args)
        r = self.run_cli(*args, ok=False)
        r.stderr = (r.stderr or "") + (r.stdout or "")
        return r

    def test_back_hand_without_its_own_point_is_refused_and_names_how_to_mark_it(self):
        r = self.prepare("--part", "后手", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("motion", r.stderr)
        self.assertIn("--points", r.stderr)
        self.assertIn(f"{self.SLOT}:back_hand=", r.stderr)          # file number, not the workbench frame number
        self.assertFalse((self.design / "repair").exists() and any((self.design / "repair").glob("r*")), "no job for a guess")

    def test_front_hand_with_a_single_unnamed_point_is_not_guessed_either(self):
        r = self.prepare("--part", "前手", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("front_hand", r.stderr)

    def test_back_hand_with_a_player_mark_uses_the_mark_and_never_the_grip_point(self):
        self.issue(1, self.SLOT, [(236, 330)], "后面那只手好像甩到前面去了")
        job = self.prepare("--part", "后手", "--issue", "1")
        prompt = (self.work / job["folder"] / "prompt.md").read_text("utf-8")
        saved = json.loads((self.work / job["folder"] / "job.json").read_text("utf-8"))
        self.assertIsNone(saved["hand"])
        self.assertNotIn("original grip point", prompt)
        self.assertNotIn("原版握点", prompt)
        self.assertTrue(any("没有用" in n or "分不出" in n for n in job["scope"]), job["scope"])

    def test_a_back_hand_the_agent_marked_is_used(self):
        self.run_cli("motion", PID, "--points", f"{self.SLOT}:back_hand=240,328")
        job = self.prepare("--part", "后手")
        saved = json.loads((self.work / job["folder"] / "job.json").read_text("utf-8"))
        self.assertEqual(saved["hand"], [240, 328])
        self.assertTrue(any("motion --points" in n for n in job["scope"]), job["scope"])

    def test_two_points_still_pick_by_side(self):
        data = json.loads((self.design / "patch.json").read_text("utf-8"))
        data["review_frames"][str(self.SLOT)]["grip"] = [[230, 330], [290, 300]]
        (self.design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        job = self.prepare("--part", "后手")
        saved = json.loads((self.work / job["folder"] / "job.json").read_text("utf-8"))
        self.assertEqual(saved["hand"], [230, 330])


# ---------------------------------------------------------------- H2. resume/status with a name two projects share

class SharedName(Review):

    def setUp(self):
        super().setUp()
        self.project("flowchar", drawn=range(20))
        self.project("flowtwo", drawn=range(8))

    def test_resume_by_a_shared_name_says_it_is_ambiguous(self):
        r = self.json_cli("resume", "流程角色")
        self.assertTrue(r["ambiguous"])
        self.assertEqual(sorted(c["id"] for c in r["picked"]["candidates"]), ["flowchar", "flowtwo"])
        self.assertEqual(r["picked"]["query"], "流程角色")
        text = self.run_cli("resume", "流程角色").stdout
        self.assertIn("注意", text.splitlines()[0])
        self.assertIn("flowchar", text.splitlines()[0])
        self.assertIn("flowtwo", text.splitlines()[0])
        self.assertIn("先问玩家", text)

    def test_status_by_a_shared_name_says_it_is_ambiguous(self):
        r = self.json_cli("status", "流程角色")
        self.assertTrue(r["ambiguous"])
        self.assertEqual(len(r["picked"]["candidates"]), 2)
        self.assertIn("注意", self.run_cli("status", "流程角色").stdout.splitlines()[0])

    def test_an_exact_id_is_not_ambiguous(self):
        r = self.json_cli("resume", "flowtwo")
        self.assertEqual(r["id"], "flowtwo")
        self.assertFalse(r.get("ambiguous"))
        self.assertNotIn("注意：有", self.run_cli("status", "flowtwo").stdout)


# ---------------------------------------------------------------- H3. estimated grip points are not "put the fist here"

MAGENTA = (255, 0, 255)


def magenta_pixels(path):
    import numpy as np
    a = np.asarray(Image.open(path).convert("RGB")).astype(int)
    return int(((a[..., 0] == 255) & (a[..., 1] == 0) & (a[..., 2] == 255)).sum())


class EstimatedGrips(Review):
    """A class without a guide: `dnfmodel new` writes the grip points it detected, marked as the tool's estimate."""

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=[])
        self.run_cli("pilot", PID, "set", "--clip", "待机", "--clip", "跑步")

    def mark(self, slots, how):
        data = json.loads((self.design / "patch.json").read_text("utf-8"))
        for s in slots:
            data["review_frames"][str(s)] = dict(grip=[262, 330], **how)
        (self.design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")

    def test_estimated_points_are_left_off_the_model_sheet_and_named_in_the_warnings(self):
        self.mark(range(20), dict(grip_source="detected", estimated=True))
        r = self.json_cli("sheet", "plan", PID)
        folder = self.work / r["folder"]
        self.assertEqual(magenta_pixels(folder / "pose_grip.png"), 0, "no estimated dot on the sheet the model sees")
        prompt = (folder / "prompt.md").read_text("utf-8")
        self.assertNotIn("A magenta dot marks", prompt)
        self.assertEqual(r["targets_estimated"], [1, 2, 3, 4, 9, 10, 11, 12])
        self.assertTrue(any("估计" in w and "sheet targets" in w for w in r["warnings"]), r["warnings"])
        self.assertTrue(any("估计" in line for line in prompt.splitlines() if line.startswith("> 注意")), prompt[:600])

    def test_checked_points_still_go_on_the_sheet(self):
        self.mark(range(20), dict(grip_source="reference"))
        r = self.json_cli("sheet", "plan", PID)
        folder = self.work / r["folder"]
        self.assertGreater(magenta_pixels(folder / "pose_grip.png"), 0)
        self.assertIn("A magenta dot marks", (folder / "prompt.md").read_text("utf-8"))
        self.assertEqual(r["targets_estimated"], [])

    def test_a_mixed_sheet_says_cells_without_a_dot_keep_the_sprite_hands(self):
        self.mark(range(20), dict(grip_source="reference"))
        self.mark([1, 2], dict(grip_source="detected", estimated=True))
        r = self.json_cli("sheet", "plan", PID)
        prompt = (self.work / r["folder"] / "prompt.md").read_text("utf-8")
        self.assertIn("A magenta dot marks", prompt)
        self.assertIn("without a dot", prompt)
        self.assertEqual(r["targets_estimated"], [2, 3])


# ---------------------------------------------------------------- M4. a package older than the frames

EXPORT = """
from dnfmodel import export, common
def fake(design, *args, check=True):
    if args and args[0] == "build":
        npk = common.out_dir(design, common.patch_data(design)) / "A_flowchar_v01.NPK"
        npk.write_bytes(b"package of the frames as they are now " + str(sorted(npk.parent.glob("native_frames/*.png"))[0].stat().st_mtime_ns).encode())
        (npk.parent / "validation.json").write_text(json.dumps(dict(sha256=common.sha256(npk))), "utf-8")
export.run_kit = fake
try:
    r = export.export("flowchar", skip_build={skip}, skip_grip=True, label={label!r}, allow_old={allow})
    print(json.dumps(dict(ok=True, notes=r["notes"], folder=r["folder"]), ensure_ascii=False))
except common.UserError as exc:
    print(json.dumps(dict(ok=False, error=str(exc)), ensure_ascii=False))
"""


class OldPackage(Review):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))

    def export(self, skip=False, label="", allow=False):
        return self.py(EXPORT.format(skip=skip, label=label, allow=allow))

    def folders(self):
        home = self.work / "exports" / PID
        return sorted(p.name for p in home.iterdir() if p.is_dir()) if home.exists() else []

    def npk_module(self):
        return next(m for m in self.json_cli("status", PID)["modules"] if m["id"] == "npk_export")

    def test_status_says_the_package_is_older_than_the_frames(self):
        self.assertTrue(self.export()["ok"])
        self.assertEqual(self.npk_module()["status"], "done")
        paint(self.native / "0005.png")
        m = self.npk_module()
        self.assertNotEqual(m["status"], "done", m)
        self.assertIn("和现在不一样", m["detail"])
        self.assertIn("第 6 帧", m["detail"])
        self.assertIn("NPK", self.run_cli("status", PID).stdout)

    def test_skip_build_with_changed_frames_is_refused_and_leaves_no_folder(self):
        self.assertTrue(self.export(label="第一版")["ok"])
        before = self.folders()
        paint(self.native / "0005.png")
        r = self.export(skip=True, label="改第6帧后")
        self.assertFalse(r["ok"], r)
        self.assertIn("--allow-old-package", r["error"])
        self.assertEqual(self.folders(), before)

    def test_skip_build_of_an_unknown_package_is_refused(self):
        npk = self.native.parent / "A_flowchar_v01.NPK"
        npk.write_bytes(b"built by patch.py build, outside export")
        r = self.py("""
            from dnfmodel import common
            npk = common.out_dir('flowchar', common.patch_data('flowchar')) / 'A_flowchar_v01.NPK'
            (npk.parent / 'validation.json').write_text(json.dumps(dict(sha256=common.sha256(npk))), 'utf-8')
            print(1)
        """)
        r = self.export(skip=True)
        self.assertFalse(r["ok"], r)
        self.assertIn("--allow-old-package", r["error"])

    def test_the_explicit_flag_exports_the_old_package_under_a_label_that_says_so(self):
        self.assertTrue(self.export()["ok"])
        paint(self.native / "0005.png")
        r = self.export(skip=True, label="改第6帧后", allow=True)
        self.assertTrue(r["ok"], r)
        self.assertIn("旧画面", Path(r["folder"]).name)
        self.assertTrue(any("改动之前" in n for n in r["notes"]))

    def test_export_list_marks_exports_that_are_not_the_frames_now(self):
        self.assertTrue(self.export(label="第一版")["ok"])
        rows = self.json_cli("export", PID, "--list")
        self.assertTrue(rows[0]["current"])
        paint(self.native / "0005.png")
        rows = self.json_cli("export", PID, "--list")
        self.assertFalse(rows[0]["current"])
        self.assertIn("不是现在的画面", self.run_cli("export", PID, "--list").stdout)


# ---------------------------------------------------------------- M3. one story after an interrupted import

class InterruptedImport(Review):
    """What a killed `sheet import` leaves: the journal says writing, five of eight frames are whole PNGs."""

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=[0, 1, 2, 3, 8, *range(12, 20)])
        self.sheet = self.base / "动作表 小样.png"
        Image.new("RGBA", (40, 40), (128, 128, 128, 255)).save(self.sheet)
        (self.design / "sheet_import.json").write_text(json.dumps(dict(
            state="writing", batch="pilot", slots=[0, 1, 2, 3, 8, 9, 10, 11], image=str(self.sheet),
            snapshot="20261218-065010_导入前_pilot", t="2026-12-18 06:50:10"), ensure_ascii=False), "utf-8")

    def test_status_names_the_frames_the_picture_and_the_command(self):
        s = self.json_cli("status", PID)
        self.assertIn("1–4、9–12", s["interrupted"])
        self.assertNotIn("1–12", s["interrupted"])
        self.assertIn(str(self.sheet), s["interrupted"])
        self.assertIn("sheet import flowchar", s["interrupted"])
        self.assertIn("不用重新出图", s["interrupted"])

    def test_next_step_says_the_same_as_the_warning(self):
        for s in (self.json_cli("status", PID), self.json_cli("stage", PID)):
            self.assertIn("sheet import flowchar", s["next"])
            self.assertNotIn("sheet plan", s["next"])
            self.assertNotIn("画小样", s["next"])

    def test_sheet_check_does_not_call_whole_files_unreadable(self):
        r = self.json_cli("sheet", "check", PID)
        note = r["unreadable_note"]
        self.assertNotIn("读不出画面", note)
        self.assertIn("没做完", note)
        self.assertIn("sheet import flowchar", note)
        self.assertNotIn("restore", note)

    def test_a_cut_file_outside_the_import_is_still_called_unreadable(self):
        (self.native / "0014.png").write_bytes(b"")
        note = self.json_cli("sheet", "check", PID)["unreadable_note"]
        self.assertIn("0014.png", note)
        self.assertIn("读不出画面", note)


KILLED = """
import os, sys
from dnfmodel import cli, sheet
real, n = os.replace, [0]
def replace(a, b):
    real(a, b)
    if str(b).endswith(".png") and "native_frames" in str(b):
        n[0] += 1
        if n[0] == 2 and sys.argv[3] == "frames":
            os._exit(137)     # killed after the second frame of the sheet
os.replace = replace
real_check = sheet.check
def check(*a, **k):
    if sys.argv[3] == "check" and not k.get("frames_dir"):
        os._exit(137)         # killed after the import was recorded as done, before its check board
    return real_check(*a, **k)
sheet.check = check
cli.main(["sheet", "import", "flowchar", sys.argv[2], "--order", "4,5,6,7", "--batch", "killed"])
"""


class KilledImportLeftovers(Review):
    """L7 and L8: an import killed at the end, and the snapshot taken by the import that finishes a killed one."""

    sheet = test_dnfmodel_flow.Sheet.sheet

    def kill(self, where):
        image = self.sheet(self.base / "表.png")
        head = "import sys, json\nsys.path[:0] = [sys.argv[1], sys.argv[1] + '/workbench']\n"
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", head + KILLED, str(SCRIPTS), str(image), where], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, cwd=self.base, timeout=600)
        self.assertEqual(r.returncode, 137, r.stderr)
        return image

    def test_l8_finishing_a_killed_import_keeps_the_snapshot_from_before_it(self):
        self.project(drawn=[s for s in range(20) if s not in (4, 5, 6, 7)])
        image = self.kill("frames")
        first = json.loads((self.work / "design" / PID / "sheet_import.json").read_text("utf-8"))["snapshot"]
        r = self.json_cli("sheet", "import", PID, str(image), "--order", "4,5,6,7", "--batch", "killed")
        self.assertEqual(r["snapshot_before"], first, "the 'before' snapshot is the one without half-imported frames")

    def test_l7_an_import_killed_before_its_check_is_reported(self):
        self.project(drawn=[s for s in range(20) if s not in (4, 5, 6, 7)])
        self.kill("check")
        s = self.json_cli("status", PID)
        self.assertEqual(s["frames"]["done"], 20, "the frames themselves were finished")
        self.assertIn("sheet check flowchar", s["interrupted"])
        self.assertIn("5–8", s["interrupted"])
        self.json_cli("sheet", "check", PID, "--frames", "5,6,7,8")   # the command the message gives
        self.assertFalse(self.json_cli("status", PID).get("interrupted"))


# ---------------------------------------------------------------- M1. new --reference with a path relative to where it is run

class RelativeReference(Review):

    def test_a_relative_reference_is_read_from_the_current_folder(self):
        self.run_cli("workspace")
        Image.new("RGBA", (64, 128), (200, 40, 40, 255)).save(self.base / "player_front.png")
        r = self.run_cli("new", "relref", "--role", "女格斗家", "--name", "相对", "--reference", "player_front.png", ok=False)
        out = r.stdout + r.stderr
        self.assertNotIn("Errno 2", out)
        self.assertNotIn("No such file", out)

    def test_a_missing_reference_is_named_in_plain_words(self):
        self.run_cli("workspace")
        r = self.run_cli("new", "relref", "--role", "女格斗家", "--name", "相对", "--reference", "没有这张图.png", ok=False)
        self.assertNotEqual(r.returncode, 0)
        out = r.stdout + r.stderr
        self.assertNotIn("Traceback", out)
        self.assertIn(str(self.base / "没有这张图.png"), out)


# ---------------------------------------------------------------- M2. adjacent pieces of one action are not "duplicate names"

class AdjacentPieces(Review):

    def clips(self, rows):
        (self.work / "design" / PID / "clips.json").write_text(json.dumps(dict(clips=[
            dict(name=n, action=n, start=a, end=b) for n, a, b in rows]), ensure_ascii=False), "utf-8")

    def test_the_female_fighter_preset_has_no_gaps_for_its_split_actions(self):
        self.project(frames=136, drawn=[])
        preset = json.loads((ROOT / ".claude/skills/dnf-character-patch/assets/character_motions.json").read_text("utf-8"))["ft"]
        (self.work / "design" / PID / "clips.json").write_text(json.dumps(dict(clips=preset["clips"]), ensure_ascii=False), "utf-8")
        gaps = self.json_cli("stage", PID)["gaps"]
        self.assertEqual([g for g in gaps if "重名" in g], [])
        self.assertEqual(self.json_cli("stage", PID)["groups"][0]["action"], "休闲待机")
        jump = next(g for g in self.json_cli("stage", PID)["groups"] if g["action"] == "跳跃")
        self.assertEqual(jump["slots"], list(range(42, 49)))

    def test_a_name_used_again_further_on_is_still_asked_about(self):
        self.project(drawn=[])
        self.clips([("待机", 0, 3), ("跑步", 4, 7), ("待机", 8, 11), ("走路", 12, 19)])
        gaps = self.json_cli("stage", PID)["gaps"]
        self.assertTrue([g for g in gaps if "重名" in g], gaps)


# ---------------------------------------------------------------- M5. an old finished project imported into this version

class OldFinishedProject(Review):
    """The whole set drawn, the pilot approved by an older tool that kept no picture of what was approved."""

    def setUp(self):
        super().setUp()
        self.run_cli("workspace")
        self.run_cli("brief", "start", PID, "--name", "流程角色", "--class", "女格斗家")
        self.design, self.native = self.project(drawn=range(20))
        self.run_cli("brief", "set", PID, "scope.preset=quick", "scope.after_pilot=full", "--source", "user")
        old = dict(t="2026-12-01 10:00:00", source="user", note="小样可以")
        (self.design / "production.json").write_text(json.dumps(dict(
            pilot=dict(actions=["待机", "跑步"], slots=[0, 1, 2, 3, 8, 9, 10, 11], source="agent"),
            pilot_approved=old, approved_actions={"待机": old, "跑步": old}), ensure_ascii=False), "utf-8")

    def test_it_is_not_sent_back_to_the_pilot(self):
        st = self.json_cli("stage", PID)
        self.assertNotEqual(st["phase"], "phase1a", st["phase_text"])
        self.assertTrue(any(w["kind"] == "reapprove" for w in st["waiting"]), st["waiting"])
        self.assertFalse(any(w["kind"] == "approve_pilot" for w in st["waiting"]), st["waiting"])
        s = self.json_cli("status", PID)
        npk = next(m for m in s["modules"] if m["id"] == "npk_export")
        self.assertNotEqual(npk["status"], "waiting", npk)
        self.assertNotIn("第一步", self.run_cli("resume", PID).stdout)

    def test_resume_and_stage_name_the_same_next_step(self):
        self.issue(1, 18, [(250, 300)], "跑步手不对")
        self.run_cli("issue-fix", PID, "1", "改了手")
        nxt = [self.json_cli("status", PID)["next"], self.json_cli("stage", PID)["next"], self.json_cli("resume", PID)["next"]]
        self.assertEqual(len(set(nxt)), 1, nxt)
        self.assertIn("复核", nxt[0])


# ---------------------------------------------------------------- M6. vague feedback has a way in the Skill

class VagueFeedbackDocs(unittest.TestCase):

    def test_the_skill_says_what_to_do_with_hands_look_odd(self):
        skill = (ROOT / "skills/dnfmodel/SKILL.md").read_text("utf-8")
        review = (ROOT / "skills/dnfmodel/references/review.md").read_text("utf-8")
        self.assertIn("手看着怪怪的", skill)
        self.assertIn("### 说不清哪里的反馈", review)
        section = review.split("### 说不清哪里的反馈", 1)[1].split("###", 1)[0]
        for words in ("--kind hands --weapon all", "grip-check", "motion", "不要让玩家报帧号"):
            self.assertIn(words, section)


# ---------------------------------------------------------------- low findings

class LowFindings(Review):

    def test_l2_stage_names_the_dnfmodel_command_not_the_kit_script(self):
        self.project(drawn=[0, 1, 2, 3, 8, 9, 10, 11])
        self.run_cli("pilot", PID, "set", "--clip", "待机", "--clip", "跑步")
        st = self.json_cli("stage", PID)
        self.assertIn("grip-check", st["next"])
        self.assertNotIn("patch.py", st["next"])
        self.assertIn("dnfmodel patch flowchar grip-check", st["next"])

    def test_l4_the_workbench_speaks_to_the_player(self):
        self.project(drawn=[0, 1, 2, 3, 8, 9, 10, 11])
        self.run_cli("pilot", PID, "set", "--clip", "待机", "--clip", "跑步")
        view = self.py("""
            import player
            print(json.dumps(player.overview('flowchar')['questions'], ensure_ascii=False))
        """)
        self.assertTrue(view, "the pilot is drawn: something waits for the player")
        for q in view:
            self.assertNotIn("Agent", q["text"], q)
            self.assertNotIn("请玩家", q["text"], q)

    def test_l5_resume_shows_what_the_player_added(self):
        self.project(drawn=range(20))
        self.issue(2, 2, [(330, 200)], "这里颜色不对", unit="待机")
        log = self.work / "design" / PID / "workbench" / "issues.jsonl"
        with log.open("a", encoding="utf-8") as f:
            for e in (dict(op="need_info", by="agent", issue=2, note="你是想说哪一块的颜色？"),
                      dict(op="note", by="user", issue=2, note="我是说夹克的红色太暗了")):
                f.write(json.dumps(dict(t="2026-12-18 01:00:00", **e), ensure_ascii=False) + "\n")
        r = self.json_cli("resume", PID)
        item = next(i for i in r["open_issue_details"] if i["issue"] == 2)
        self.assertEqual(item["player_added"], ["我是说夹克的红色太暗了"])
        self.assertIn("夹克的红色太暗了", self.run_cli("resume", PID).stdout)

    def test_l6_the_last_restore_line_goes_once_its_groups_were_looked_at_again(self):
        self.project(drawn=range(20))
        (self.work / "design" / PID / "stage.json").write_text(json.dumps(dict(schema=1, events=[dict(
            op="restore", t="2026-12-18 06:49:37", snapshot="20261218-064937_修前", changed=["待机"], missing=[])]),
            ensure_ascii=False), "utf-8")
        self.assertIn("上次恢复快照", self.run_cli("stage", PID).stdout)
        self.run_cli("stage", PID, "--agent-ok", "待机", "--note", "恢复后重看了待机整组")
        self.assertNotIn("上次恢复快照", self.run_cli("stage", PID).stdout)

    def test_l1_a_mark_off_the_figure_does_not_send_the_job_to_the_image_tool(self):
        _, native = self.project(drawn=range(20))
        self.issue(2, 2, [(330, 120)], "这里颜色不对", unit="待机")
        job = self.json_cli("repair", "prepare", PID, "--frame", "3", "--part", "上衣", "--issue", "2")
        self.assertTrue(job["warnings"])
        self.assertNotIn("出图工具", job["next"])
        self.assertIn("issue-ask", job["next"])
        self.assertIn("repair drop", job["next"])
        r = self.json_cli("repair", "drop", PID, job["job"], "--reason", "标记不在人物身上，先问玩家")
        self.assertEqual(r["status"], "dropped")
        listed = self.json_cli("repair", "list", PID)["jobs"]
        self.assertEqual(next(j for j in listed if j["job"] == job["job"])["status"], "dropped")
        self.assertIn("作废", self.run_cli("repair", "list", PID).stdout)
        again = self.run_cli("repair", "apply", PID, job["job"], "--candidate", str(native / "0002.png"), ok=False)
        self.assertNotEqual(again.returncode, 0)

    def test_l9_the_readme_says_when_a_list_was_cut(self):
        design, _ = self.project(drawn=range(20))
        (design / "clips.json").write_text(json.dumps(dict(clips=[dict(name=f"动作{k}", action=f"动作{k}", start=2 * k, end=2 * k + 1)
                                                                  for k in range(10)]), ensure_ascii=False), "utf-8")
        r = self.py(EXPORT.format(skip=False, label="", allow=False).replace('notes=r["notes"]', 'notes=r["player_notes"]'))
        self.assertTrue(r["ok"], r)
        line = next(n for n in r["notes"] if "逐帧看过" in n)
        self.assertIn("10 组", line)
        self.assertIn("还有 2 组没列出", line)

    def test_l10_estimate_and_brief_read_like_the_player_gave_a_picture(self):
        self.run_cli("workspace")
        self.run_cli("brief", "start", "brf", "--name", "赤燕", "--class", "女格斗家")
        self.run_cli("brief", "set", "brf", "refs.kind=upload", "scope.preset=quick", "scope.after_pilot=full", "budget.paid=none",
                     "--source", "user")
        self.run_cli("brief", "defaults", "brf")
        base = next(p for p in self.json_cli("estimate", "brf")["phases"] if p["module"] == "base_design")
        self.assertNotIn("出一张设定图", base["work"])
        shown = self.run_cli("brief", "show", "brf").stdout
        self.assertNotIn("auto（推荐值）", shown)
        self.assertNotIn("none（推荐值）", shown)
        self.assertNotRegex(shown, r"还有 \d+ 项没问")       # only optional questions are left

    def test_l12_no_paid_service_puts_the_free_ways_first(self):
        self.run_cli("workspace")
        self.run_cli("brief", "start", "brf", "--name", "赤燕", "--class", "女格斗家")
        self.run_cli("brief", "set", "brf", "budget.paid=none", "--source", "user")
        self.run_cli("brief", "modules", "brf", "--on", "voice")
        q = self._provider_question()
        values = [o["value"] for o in q["options"]]
        self.assertEqual(values[-1], "elevenlabs")
        self.assertNotEqual(q["recommend"], "later", "the player just asked for a voice")
        self.assertIn("付费", next(o for o in q["options"] if o["value"] == "elevenlabs")["detail"])
        audio = (ROOT / "skills/dnfmodel/references/audio.md").read_text("utf-8")
        self.assertIn("自己录", audio)

    def _provider_question(self):
        for _ in range(12):
            nxt = self.json_cli("brief", "next", "brf")
            q = next((q for q in nxt["questions"] if q["key"] == "audio.provider"), None)
            if q:
                return q
            for item in nxt["questions"]:      # answer whatever comes before it with its recommendation
                value = item.get("recommend") or (item.get("options") or [{"value": "x"}])[0]["value"]
                value = item["options"][0]["value"] if value == "first" else value
                self.run_cli("brief", "set", "brf", f"{item['key']}={value}")
        self.fail("audio.provider was never asked")

    def test_l11_the_reproduction_link_says_which_view_the_player_used(self):
        self.project(drawn=range(20))
        log = self.work / "design" / PID / "workbench" / "issues.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps(dict(t="2026-12-18 00:00:00", op="open", by="user", issue=1, asset="character", unit="跑步",
                                       frames=[9], marks=[dict(frame=9, x=262, y=330, r=5)], note="手不对",
                                       context=dict(mode="simple", frame=9, weapon="tonfa")), ensure_ascii=False) + "\n", "utf-8")
        out = self.run_cli("patch", PID, "issues").stdout
        lines = out.splitlines()
        at = next(n for n, l in enumerate(lines) if "复现：/review#" in l)   # the link stays alone after 复现：
        self.assertIn("简洁视图", lines[at + 1])

    def test_l3_grip_wording_does_not_assume_a_sword(self):
        for name in ("scripts/dnfmodel/cli.py", "scripts/dnfmodel/status.py", "scripts/dnfmodel/sheet.py", "scripts/workbench/issues.py"):
            self.assertFalse("刀柄" in (ROOT / name).read_text("utf-8"), name)


if __name__ == "__main__":
    unittest.main()
