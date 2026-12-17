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

    def issue(self, number, slot, marks, note):
        path = self.work / "design" / PID / "workbench" / "issues.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        row = dict(t="2026-12-18 00:00:00", op="open", by="user", issue=number, frames=[slot], asset="character", note=note,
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
        self.assertIn("改动之前", m["detail"])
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


if __name__ == "__main__":
    unittest.main()
