"""Regression tests for the second independent review (output/night-2026-12-18/agents/review2-test.md): one class per
finding, each test written to fail before its fix.

Fixtures are synthetic (tests/test_dnfmodel_flow.Base: reference frames and "drawings" are figures, no game client, no
network, no paid service). A killed process is stood in for by what it leaves on disk (a cut NPK, a half-moved restore,
frames written without the end of an import), as the review's own scripts did with os._exit.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest
import zipfile

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_flow import Base, Sheet, figure  # noqa: E402

SCRIPTS = ROOT / "scripts"
PID = "flowchar"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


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

    def stage(self):
        return self.json_cli("stage", PID)

    def production(self):
        path = self.work / "design" / PID / "production.json"
        return json.loads(path.read_text("utf-8")) if path.exists() else {}


# ---------------------------------------------------------------- 1. export --skip-build and the package on disk

EXPORT = """
from dnfmodel import export, common
built = []
def fake(design, *args, check=True):
    built.append(list(args))
    if args and args[0] == "build":
        npk = common.out_dir(design, common.patch_data(design)) / "A_flowchar_v01.NPK"
        npk.write_bytes(b"package of the frames as they are now " + str(len(built)).encode())
        (npk.parent / "validation.json").write_text(json.dumps(dict(sha256=common.sha256(npk))), "utf-8")
export.run_kit = fake
try:
    r = export.export("flowchar", skip_build={skip}, skip_grip=True, label={label!r}, allow_old={allow})
    print(json.dumps(dict(ok=True, notes=r["notes"], player=r["player_notes"], folder=r["folder"], built=built), ensure_ascii=False))
except common.UserError as exc:
    print(json.dumps(dict(ok=False, error=str(exc), built=built), ensure_ascii=False))
"""


class ExportPackage(Review):

    def export(self, skip=True, label="", allow=False):
        return self.py(EXPORT.format(skip=skip, label=label, allow=allow))

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))
        self.npk = self.native.parent / "A_flowchar_v01.NPK"

    def test_a_cut_package_is_refused(self):
        self.assertTrue(self.export(skip=False)["ok"])
        self.npk.write_bytes(self.npk.read_bytes()[:10])         # a build killed while writing the package
        r = self.export(skip=True)
        self.assertFalse(r["ok"])
        self.assertIn("validation.json", r["error"])
        self.assertIn("--skip-build", r["error"])

    def test_a_package_without_its_validation_is_refused(self):
        self.npk.write_bytes(b"left by someone")
        self.assertFalse(self.export(skip=True)["ok"])

    def test_skip_build_after_a_change_says_the_package_is_old_and_is_not_the_latest_export(self):
        self.assertTrue(self.export(skip=False)["ok"])
        paint(self.native / "0000.png")
        self.assertFalse(self.export(skip=True)["ok"], "review3 M4: refused unless --allow-old-package")
        r = self.export(skip=True, allow=True)
        self.assertTrue(r["ok"], r)
        self.assertTrue(any("改动之前" in n for n in r["notes"]), r["notes"])
        self.assertTrue(any("改动之前" in n for n in r["player"]), r["player"])
        out = self.py("""
            from dnfmodel import stage, common
            data = common.patch_data("flowchar")
            print(json.dumps(stage._exported_since("flowchar", data, list(range(20)))))
        """)
        self.assertFalse(out, "the old package is not 'exported as it is now'")

    def test_skip_build_of_the_current_package_is_the_latest_export(self):
        self.assertTrue(self.export(skip=False)["ok"])
        r = self.export(skip=True)
        self.assertEqual([n for n in r["notes"] if "skip-build" in n], [])
        out = self.py("""
            from dnfmodel import stage, common
            data = common.patch_data("flowchar")
            print(json.dumps(stage._exported_since("flowchar", data, list(range(20)))))
        """)
        self.assertTrue(out)

    def test_release_writes_the_package_atomically(self):
        source = (ROOT / ".claude/skills/dnf-character-patch/scripts/kit/release.py").read_text("utf-8")
        self.assertNotIn("target.write_bytes(", source)
        self.assertIn("os.replace(tmp, target)", source)


# ---------------------------------------------------------------- 2 and 3. restore: one at a time, and a killed one is found


def colour_all(native, rgba, slots=range(20)):
    for s in slots:
        w = Image.new("RGBA", (500, 500))
        w.alpha_composite(figure(118, 46, rgba), (227, 262))
        w.save(native / f"{s:04d}.png")


def colours(native, slots=range(20)):
    return [tuple(np.asarray(Image.open(native / f"{s:04d}.png").convert("RGBA"))[300, 250][:3]) if (native / f"{s:04d}.png").exists()
            else None for s in slots]


SLOW_RESTORE = """
import os, time
from dnfmodel import history
real = history._replace
calls = [0]
def slow(a, b):
    calls[0] += 1
    if calls[0] == 1:
        open(sys.argv[2], "w").close()       # the restore is moving files now
    time.sleep(0.06)
    return real(a, b)
history._replace = slow
r = history.restore("flowchar", sys.argv[3])
print(json.dumps(dict(ok=True, restored=r["restored"])))
"""

KILLED_RESTORE = """
import os
from dnfmodel import history
real = history._replace
calls = [0]
def kill(a, b):
    calls[0] += 1
    real(a, b)
    if calls[0] == 5:
        os._exit(137)                        # the terminal was closed half way through
history._replace = kill
history.restore("flowchar", sys.argv[2])
"""


class RestoreSafety(Review):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))
        colour_all(self.native, (220, 30, 30, 255))
        self.a = self.json_cli("snapshot", PID, "--label", "红")["name"]
        colour_all(self.native, (30, 200, 30, 255))
        self.b = self.json_cli("snapshot", PID, "--label", "绿")["name"]
        colour_all(self.native, (30, 30, 220, 255))

    def run_py(self, code, *args):
        head = "import sys, json\nsys.path[:0] = [sys.argv[1], sys.argv[1] + '/workbench']\n"
        return [sys.executable, "-X", "utf8", "-c", head + textwrap.dedent(code), str(SCRIPTS), *map(str, args)]

    def test_two_restores_do_not_mix_frames(self):
        flag = self.base / "moving.flag"
        first = subprocess.Popen(self.run_py(SLOW_RESTORE, flag, self.a), env=self.env, cwd=self.base,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        import time
        deadline = time.monotonic() + 60
        while not flag.exists() and time.monotonic() < deadline and first.poll() is None:
            time.sleep(0.02)
        second = self.run_cli("restore", PID, self.b, "--json", ok=False)
        out, err = first.communicate(timeout=300)
        self.assertEqual(first.returncode, 0, out + err)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        seen = set(colours(self.native))
        self.assertEqual(seen, {(30, 200, 30)}, "the second restore waited and then put B back whole")

    def test_a_killed_restore_is_reported_and_put_back(self):
        before = {s: sha(self.native / f"{s:04d}.png") for s in range(20)}
        r = subprocess.run(self.run_py(KILLED_RESTORE, self.a), env=self.env, cwd=self.base, capture_output=True, text=True,
                           encoding="utf-8")
        self.assertEqual(r.returncode, 137, r.stdout + r.stderr)
        self.assertLess(len(list(self.native.glob("*.png"))), 20, "a frame is out of place, as the review found")
        status = self.run_cli("status", PID).stdout
        self.assertIn("没做完", status)
        self.assertIn("restore flowchar --recover", status)
        self.assertIn("没做完", self.run_cli("stage", PID).stdout)
        self.assertIn("没做完", self.run_cli("resume", PID).stdout)
        rec = self.json_cli("restore", PID, "--recover")
        self.assertEqual(rec["recovered"], 1)
        self.assertEqual({s: sha(self.native / f"{s:04d}.png") for s in range(20)}, before, "back as before the restore")
        self.assertNotIn("没做完", self.run_cli("status", PID).stdout)
        self.assertEqual(self.json_cli("restore", PID, "--recover")["recovered"], 0)

    def test_the_next_restore_finishes_a_killed_one_first(self):
        subprocess.run(self.run_py(KILLED_RESTORE, self.a), env=self.env, cwd=self.base, capture_output=True)
        r = self.json_cli("restore", PID, self.b)
        self.assertEqual(r["recovered"]["recovered"], 1)
        self.assertEqual(set(colours(self.native)), {(30, 200, 30)})
        self.assertEqual(list((self.work / "backups" / PID).glob(".restore-*")), [])


# ---------------------------------------------------------------- 4, 5 and 15. approvals and grip looks follow the pixels


GRIPS = """
from dnfmodel import plan as plans, common
data = common.patch_data("flowchar")
print(json.dumps(dict(unverified=plans.unverified_grips("flowchar", data),
                      state={s: (plans.grip_state("flowchar", data, s) or {}).get("state") for s in (8, 9, 10, 11)})))
"""


class PixelBoundRecords(Review):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))

    def player_state(self, action):
        return next(g for g in self.stage()["groups"] if g["action"] == action)["player"]["state"]

    def test_an_approval_without_frames_is_not_approved_forever(self):
        prod = self.design / "production.json"
        prod.write_text(json.dumps(dict(approved_actions={"待机": dict(t="2026-12-18 00:31:00", source="user", note="小样确认")}),
                                   ensure_ascii=False), "utf-8")
        self.assertEqual(self.player_state("待机"), "unrecorded")
        text = self.run_cli("stage", PID).stdout
        self.assertIn("确认待机时没有记下当时的画面", text)
        self.json_cli("pilot", PID, "set", "--clip", "待机")
        self.assertFalse(self.json_cli("pilot", PID)["approved"])
        self.run_cli("pilot", PID, "approve", "--note", "玩家又看了一遍")
        self.assertEqual(self.player_state("待机"), "approved")

    def test_rolling_back_a_redraw_brings_the_approval_back(self):
        self.json_cli("pilot", PID, "set", "--clip", "跑步")
        self.run_cli("pilot", PID, "approve", "--note", "好")
        snap = self.json_cli("snapshot", PID, "--label", "确认时")["name"]
        self.py("""
            from dnfmodel import plan as plans
            plans.needs_reapproval("flowchar", ["跑步"])
        """)
        paint(self.native / "0008.png")
        self.assertEqual(self.player_state("跑步"), "asked_again")
        self.json_cli("restore", PID, snap)
        self.assertEqual(self.player_state("跑步"), "approved")
        self.assertNotIn("跑步画面变了", self.run_cli("stage", PID).stdout)
        self.assertIn("跑步", self.json_cli("pilot", PID)["approved_actions"])
        paint(self.native / "0009.png", (0, 0, 255, 255))
        r = self.py("""
            from dnfmodel import plan as plans
            print(json.dumps(plans.protected_slots("flowchar")))
        """)
        self.assertNotIn("9", r, "changed pixels are not protected")
        self.assertIn("8", r, "the approved, unchanged frames are protected again")

    def test_rolling_back_a_redraw_brings_the_grip_look_back(self):
        self.run_cli("sheet", "check", PID, "--slots", "8", "--grip-ok", "--hand", "both", "--note", "看过")
        snap = self.json_cli("snapshot", PID, "--label", "看过")["name"]
        paint(self.native / "0008.png")
        self.assertIn(8, self.py(GRIPS)["unverified"])
        self.run_cli("sheet", "check", PID, "--slots", "8", "--grip-ok", "--hand", "both", "--note", "重画后又看过")
        self.json_cli("snapshot", PID, "--label", "又看过")
        self.json_cli("restore", PID, snap)
        r = self.py(GRIPS)
        self.assertNotIn(8, r["unverified"])
        self.assertEqual(r["state"]["8"], "looked")

    def test_reimporting_the_same_pixels_keeps_the_look(self):
        self.run_cli("sheet", "check", PID, "--slots", "8", "--grip-ok", "--hand", "both", "--note", "看过")
        self.py("""
            from dnfmodel import plan as plans
            plans.mark_grips("flowchar", {8: ("unverified", "导入时没给拳头位置"), 9: ("unverified", "导入时没给拳头位置")})
        """)
        r = self.py(GRIPS)
        self.assertEqual(r["state"]["8"], "looked")
        self.assertEqual(r["state"]["9"], "unverified")
        self.py("""
            from dnfmodel import plan as plans
            plans.mark_grips("flowchar", {8: (["unverified"], "同一张表再导入（每只手一个状态）")})
        """)
        self.assertEqual(self.py(GRIPS)["state"]["8"], "looked", "per-hand marks from an import keep the look too")
        paint(self.native / "0008.png")
        self.py("""
            from dnfmodel import plan as plans
            plans.mark_grips("flowchar", {8: ("unverified", "重画")})
        """)
        self.assertEqual(self.py(GRIPS)["state"]["8"], "unverified", "new pixels are not looked at")


# ---------------------------------------------------------------- 6 and 9. sheet check --grip-ok records what stage asks about


REPORT = """
from dnfmodel import plan as plans, common
data = common.patch_data("flowchar")
out = common.out_dir("flowchar", data) / "qa" / "grip" / "all"
out.mkdir(parents=True, exist_ok=True)
rows = [dict(slot=s, frame=s + 1, origin="estimated", points=[[262, 330]], frame_sha=plans.frame_sha("flowchar", data, s),
             equipment={"lance": dict(notes=["装备与人物分离"])} if s in range(4, 9) else {"lance": dict(notes=[])})
        for s in range(20)]
(out / "report.json").write_text(json.dumps(dict(rows=rows, flagged=[s + 1 for s in range(4, 9)], manual=[], missing=[], frames=20,
                                                 total=20)), "utf-8")
print(json.dumps(True))
"""


class GripConfirm(Review):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))

    def pending(self, action):
        g = next(g for g in self.stage()["groups"] if g["action"] == action)
        return " ".join(g["agent"].get("pending", []))

    def test_grip_ok_records_frames_whose_grip_is_only_in_the_report(self):
        data = json.loads((self.design / "patch.json").read_text("utf-8"))
        for s in range(4, 9):
            data["review_frames"].pop(str(s))
        (self.design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        self.py(REPORT)
        self.assertIn("握持没人看过", self.pending("叉腰待机"))
        r = self.json_cli("sheet", "check", PID, "--frames", "5-8", "--grip-ok", "--hand", "both", "--note", "看过带装备的图")
        self.assertEqual(r["confirmed"], [5, 6, 7, 8])
        self.assertEqual(r["from_report"], [5, 6, 7, 8])
        self.assertNotIn("握持没人看过", self.pending("叉腰待机"))
        text = self.run_cli("sheet", "check", PID, "--frames", "9", "--grip-ok", "--hand", "both", "--note", "看过").stdout
        self.assertNotIn("第  帧", text)
        self.assertIn("第 9 帧", text)

    def test_grip_ok_with_nothing_to_record_says_so(self):
        data = json.loads((self.design / "patch.json").read_text("utf-8"))
        data["review_frames"].pop("4")
        (self.design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        r = self.run_cli("sheet", "check", PID, "--slots", "4", "--grip-ok", "--note", "看过", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("没有记录任何确认", r.stdout + r.stderr)

    def test_stage_frame_numbers_can_be_copied_and_clip_is_checked(self):
        self.py(REPORT)
        pending = self.pending("叉腰待机")
        self.assertIn("--frames 5-8", pending, pending)   # 叉腰待机 is file 4-7, frames 5-8
        r = self.run_cli("sheet", "check", PID, "--clip", "跑步", "--frames", "12-13", "--grip-ok", "--note", "看过", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("第 13 帧", r.stdout + r.stderr)
        self.assertIn("不属于跑步", r.stdout + r.stderr)
        r = self.json_cli("sheet", "check", PID, "--clip", "跑步", "--frames", "9-12", "--grip-ok", "--note", "看过")
        self.assertEqual(r["confirmed"], [9, 10, 11, 12])
        r = self.run_cli("sheet", "check", PID, "--frames", "12-9", "--grip-ok", "--note", "看过", ok=False)
        self.assertIn("写反了", r.stdout + r.stderr)
        r = self.run_cli("sheet", "check", PID, "--slots", "-1", ok=False)
        self.assertNotIn("Traceback", r.stderr)


# ---------------------------------------------------------------- 7. export --label stays a name


class ExportLabel(Review):

    export = ExportPackage.export

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))

    def test_a_label_cannot_leave_the_exports_folder(self):
        for label in ("../../escaped", "..\\..\\escaped", "a/b"):
            r = self.export(skip=False, label=label)
            self.assertFalse(r["ok"], label)
            self.assertIn("不能含路径", r["error"])
            self.assertEqual(r["built"], [], "refused before any work")
        self.assertFalse((self.work / "escaped").exists())
        self.assertFalse(any(self.work.rglob("*escaped*")))

    def test_characters_windows_cannot_use_are_named(self):
        for label, char in (("v1:final", ":"), ("好了吗?", "?")):
            r = self.export(skip=False, label=label)
            self.assertFalse(r["ok"], label)
            self.assertIn("不能用的字符：" + char, r["error"])

    def test_a_plain_chinese_label_is_used(self):
        r = self.export(skip=False, label="第二版_改手")
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["folder"].replace("\\", "/").split("/")[-1].endswith("_第二版_改手"), r["folder"])


# ---------------------------------------------------------------- 8 and S-5. what counts as drawn


KILLED_IMPORT = """
import os, sys
from dnfmodel import cli
real, n = os.replace, [0]
def replace(a, b):
    real(a, b)
    if str(b).endswith(".png") and "native_frames" in str(b):
        n[0] += 1
        if n[0] == 2:
            os._exit(137)     # killed after the second frame of the sheet
os.replace = replace
cli.main(["sheet", "import", "flowchar", sys.argv[2], "--order", "4,5,6,7", "--batch", "killed"])
"""


class Drawn(Review):

    sheet = Sheet.sheet

    def counts(self):
        s = self.json_cli("status", PID)
        return s["frames"]["done"], s

    def test_a_killed_import_is_reported_and_its_frames_are_not_drawn(self):
        self.project(drawn=[s for s in range(20) if s not in (4, 5, 6, 7)])
        image = self.sheet(self.base / "表.png")
        head = "import sys, json\nsys.path[:0] = [sys.argv[1], sys.argv[1] + '/workbench']\n"
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", head + KILLED_IMPORT, str(SCRIPTS), str(image)], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, cwd=self.base, timeout=600)
        self.assertEqual(r.returncode, 137, r.stderr)
        drawn, s = self.counts()
        self.assertEqual(drawn, 16, "the two frames written before the kill do not count")
        self.assertIn("上次导入动作表", s.get("interrupted", ""))
        self.assertIn("上次导入动作表", self.run_cli("status", PID).stdout)
        text = self.run_cli("stage", PID).stdout
        self.assertIn("重新运行同一条 sheet import", text)
        g = next(g for g in self.stage()["groups"] if g["action"] == "叉腰待机")
        self.assertNotEqual(g["drawn"]["state"], "complete")
        self.json_cli("sheet", "import", PID, str(image), "--order", "4,5,6,7", "--batch", "killed")
        drawn, s = self.counts()
        self.assertEqual(drawn, 20)
        self.assertFalse(s.get("interrupted"))

    def test_importing_the_same_sheet_again_keeps_the_grip_look(self):
        self.project(drawn=[s for s in range(20) if s not in (4, 5, 6, 7)])
        image = self.sheet(self.base / "表.png")
        self.json_cli("sheet", "import", PID, str(image), "--order", "4,5,6,7", "--batch", "b1")
        self.run_cli("sheet", "check", PID, "--frames", "5-8", "--grip-ok", "--hand", "both", "--note", "看过带装备的图")
        self.json_cli("sheet", "import", PID, str(image), "--order", "4,5,6,7", "--batch", "b1")
        r = self.py(GRIPS.replace("(8, 9, 10, 11)", "(4, 5, 6, 7)"))
        self.assertEqual(set(r["state"].values()), {"looked"}, r)

    def test_a_fully_transparent_frame_is_not_drawn(self):
        _, native = self.project(drawn=range(20))
        Image.new("RGBA", (500, 500)).save(native / "0000.png")
        drawn, _ = self.counts()
        self.assertEqual(drawn, 19)
        g = next(g for g in self.stage()["groups"] if g["action"] == "待机")
        self.assertEqual(g["drawn"]["missing"], [1])

    def test_a_cut_or_empty_png_is_not_drawn_and_nothing_crashes(self):
        _, native = self.project(drawn=range(20))
        data = (native / "0009.png").read_bytes()
        (native / "0009.png").write_bytes(data[:len(data) // 2])
        (native / "0010.png").write_bytes(b"")
        drawn, _ = self.counts()
        self.assertEqual(drawn, 18)
        g = next(g for g in self.stage()["groups"] if g["action"] == "跑步")
        self.assertEqual(g["drawn"]["missing"], [10, 11])
        for args in (("motion", PID), ("sheet", "check", PID)):
            r = self.run_cli(*args, ok=False)
            self.assertNotIn("Traceback", r.stderr, args)
            self.assertNotIn("读写文件失败", r.stdout + r.stderr, args)

    def test_a_patch_without_out_finds_the_v01_folder(self):
        design, _ = self.project(drawn=range(20))
        data = json.loads((design / "patch.json").read_text("utf-8"))
        data.pop("out")
        (design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        self.assertEqual(self.counts()[0], 20)

    def test_an_empty_frame_matching_an_empty_original_is_drawn(self):
        _, native = self.project(drawn=range(20))
        Image.new("RGBA", (500, 500)).save(native / "0000.png")
        Image.new("RGBA", (500, 500)).save(self.work / "materials" / f"{PID}_source" / "reference_composite" / "frames" / "0000.png")
        self.assertEqual(self.counts()[0], 20)


# ---------------------------------------------------------------- 10. issue-fix only on issues waiting for a fix


class IssueFix(Review):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))

    def event(self, **e):
        log = self.design / "workbench" / "issues.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(t="2026-12-18 03:00:00", **e), ensure_ascii=False) + "\n")

    def open(self, n):
        self.event(op="open", by="user", asset="character", unit="跑步", frames=[9], marks=[dict(frame=9, x=262, y=330, r=5)],
                   note="手不对", issue=n)

    def status_of(self, n):
        return next(i for i in self.json_cli("issues", PID)["issues"] if i["issue"] == n)["status"]

    def test_verified_and_withdrawn_issues_are_not_fixed_again(self):
        self.open(1)
        self.open(2)
        self.run_cli("issue-fix", PID, "1", "改了手")
        self.event(op="verify", by="user", issue=1, note="好了")
        self.event(op="withdraw", by="user", issue=2, note="不用改了")
        for n, word in ((1, "已经复核通过"), (2, "撤回")):
            r = self.run_cli("issue-fix", PID, str(n), "又改了一次", ok=False)
            self.assertNotEqual(r.returncode, 0, n)
            self.assertIn(word, r.stdout + r.stderr)
        self.assertEqual(self.status_of(1), "verified")
        self.assertEqual(self.status_of(2), "withdrawn")
        r = self.run_cli("patch", PID, "issue-fix", "2", "又改了一次", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.status_of(2), "withdrawn")

    def test_a_fix_needs_a_note_and_is_not_marked_twice(self):
        self.open(1)
        r = self.run_cli("issue-fix", PID, "1", "  ", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("写一句", r.stdout + r.stderr)
        self.assertEqual(self.status_of(1), "open")
        self.run_cli("issue-fix", PID, "1", "改了手")
        r = self.run_cli("issue-fix", PID, "1", "改了手", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("已经标为已修", r.stdout + r.stderr)

    def test_issues_speak_chinese(self):
        text = self.run_cli("patch", PID, "issues").stdout
        self.assertNotIn("no open issues", text)
        self.assertNotIn("units passed", text)


# ---------------------------------------------------------------- 11. one broken project does not hide the others


class BrokenProject(Review):

    def test_projects_and_resume_skip_a_project_they_cannot_read(self):
        self.project(pid="okchar", drawn=range(4))
        design, _ = self.project(drawn=range(4))
        text = (design / "patch.json").read_text("utf-8")
        (design / "patch.json").write_text(text[:len(text) // 2], "utf-8")
        r = self.run_cli("projects")
        self.assertIn("okchar", r.stdout)
        self.assertIn("无法读取", r.stdout)
        r = self.run_cli("resume", "okchar")
        self.assertIn("okchar", r.stdout)
        r = self.run_cli("resume", ok=False)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("okchar", r.stdout + r.stderr)


# ---------------------------------------------------------------- 12. clips.json is checked when it is read


class ClipsChecked(Review):

    def write_clips(self, rows):
        (self.design / "clips.json").write_text(json.dumps(dict(clips=[dict(name=n, action=n, start=s, end=e) for n, s, e in rows]),
                                                          ensure_ascii=False), "utf-8")

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))

    def test_bad_ranges_are_named_and_nothing_crashes(self):
        self.write_clips([("待机", 0, 3), ("叉腰待机", 7, 4), ("跑步", -2, 2), ("走路", 12, 25), ("待机", 12, 13)])
        s = self.stage()
        gaps = " ".join(s["gaps"])
        self.assertIn("叉腰待机", gaps)
        self.assertIn("写反", gaps)
        self.assertIn("超出", gaps)
        self.assertIn("重名", gaps)
        self.assertIn("重复", gaps)                # 跑步 -2..2 shares frames 1-3 with 待机; 待机 12-13 with 走路
        texts = " ".join(g["frames_text"] for g in s["groups"])
        self.assertNotIn("-", texts.replace("–", ""))
        walk = next(g for g in s["groups"] if g["action"] == "走路")
        self.assertEqual(walk["drawn"]["state"], "complete", "frames past the end are not waited for")
        r = self.run_cli("motion", PID, ok=False)
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("IndexError", r.stdout + r.stderr)


# ---------------------------------------------------------------- 13. a missing original frame is missing data, by name


class MissingOriginal(Review):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))
        for k in (1, 8):
            (self.work / "materials" / f"{PID}_source" / "reference_composite" / "frames" / f"{k:04d}.png").unlink()

    def test_motion_counts_it_as_missing_data_and_names_the_frame(self):
        r = self.run_cli("motion", PID, ok=False)
        text = r.stdout + r.stderr
        self.assertNotIn("缺数据 0 组", text)
        self.assertIn("0001.png", text)
        self.assertIn("0008.png", text)
        self.assertIn("composites", text)
        g = next(g for g in self.stage()["groups"] if g["action"] == "跑步")
        self.assertEqual(g["machine"]["motion"], "no_data", g["machine"])
        self.assertIn("0008.png", g["machine"]["text"])

    def test_sheet_check_of_a_clip_names_a_frame_of_that_clip(self):
        r = self.run_cli("sheet", "check", PID, "--clip", "跑步", ok=False)
        text = r.stdout + r.stderr
        self.assertNotIn("0001.png", text, "frame 0001 is not in 跑步")


EXPORT_MOTION_FAILS = """
from dnfmodel import export, common, motion
def fake(design, *args, check=True):
    if args and args[0] == "build":
        npk = common.out_dir(design, common.patch_data(design)) / "A_flowchar_v01.NPK"
        npk.write_bytes(b"package")
        (npk.parent / "validation.json").write_text(json.dumps(dict(sha256=common.sha256(npk))), "utf-8")
export.run_kit = fake
def broken(pid):
    raise IndexError("list index out of range")
motion.analyse = broken
r = export.export("flowchar", skip_grip=True)
print(json.dumps(dict(notes=r["notes"], player=r["player_notes"]), ensure_ascii=False))
"""


class ExportSaysWhatWasNotChecked(Review):

    def test_a_failed_motion_review_and_a_skipped_grip_check_are_in_the_notes(self):
        self.project(drawn=range(20))
        r = self.py(EXPORT_MOTION_FAILS)
        self.assertTrue(any("动作检查没跑成" in n and "IndexError" in n for n in r["notes"]), r["notes"])
        self.assertTrue(any("动作自查" in n for n in r["player"]), r["player"])
        self.assertTrue(any("没有握点检查报告" in n for n in r["notes"]), r["notes"])


# ---------------------------------------------------------------- 14. the original's source and the client's files


class MotionOriginal(Review):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))

    def test_a_cache_that_is_null_is_computed_again(self):
        r = self.py("""
            from dnfmodel import motion
            _, tracks = motion._kit()
            import pathlib, tempfile
            d = pathlib.Path(tempfile.mkdtemp(prefix="cache probe "))
            out = {}
            for name, text in (("null", "null"), ("list", "[]"), ("frames", '{"frames": []}'), ("cut", '{"fra')):
                (d / name).write_text(text, "utf-8")
                out[name] = tracks.read_cache(d / name)
            print(json.dumps(out))
        """)
        self.assertEqual(r, dict(null={}, list={}, frames={}, cut={}))

    def test_a_client_error_is_not_no_client(self):
        r = self.py("""
            from dnfmodel import motion, common
            _, tracks = motion._kit()
            motion._client = lambda design: ("P", "source", "game")
            def broken(*a, **k):
                raise AttributeError("'NoneType' object has no attribute 'get'")
            tracks.original_tracks = broken
            tracks.skeleton_key = lambda P: "probe"
            rows, info = motion.original("flowchar", common.patch_data("flowchar"))
            print(json.dumps(info, ensure_ascii=False))
        """)
        self.assertEqual(r["source"], "composite")
        self.assertTrue(r["error"])
        self.assertIn("AttributeError", r["reason"])

    def test_a_client_update_makes_results_stale(self):
        self.run_cli("motion", PID, ok=False)
        r = self.py("""
            from dnfmodel import motion, common
            data = common.patch_data("flowchar")
            before = motion.current_state("flowchar", data)
            motion.client_fingerprint = lambda design: "client-is-here-now"
            after = motion.current_state("flowchar", data)
            print(json.dumps(dict(before=before, after=after), ensure_ascii=False))
        """)
        self.assertNotIn("stale", r["before"].values())
        measured = [k for k, v in r["before"].items() if v in ("pass", "flag", "no_data")]
        self.assertTrue(measured)
        for name in measured:
            self.assertEqual(r["after"][name], "stale", name)


# ---------------------------------------------------------------- coordinator (b): the coarse estimate and 赤燕's 16 sheets


class CoarseEstimate(Review):

    def test_the_female_fighter_estimate_covers_what_chiyan_used(self):
        self.run_cli("workspace")
        self.run_cli("brief", "start", "ftchar", "--name", "测试", "--class", "女格斗家")
        self.run_cli("brief", "set", "ftchar", "scope.preset=full")
        r = self.json_cli("estimate", "ftchar")
        self.assertEqual(r["rig"]["frames"], 136, r["rig"])
        lo, hi = r["model_calls"]["sheets"]
        self.assertLessEqual(lo, 16, "赤燕 (136 frames) took 16 sheets in all")
        self.assertGreaterEqual(hi, 16)
        ilo, ihi = r["model_calls"]["images"]
        self.assertLessEqual(ilo, 16 + 1, "16 sheets and one character sheet")
        self.assertGreaterEqual(ihi, 16)
        self.assertIn("每张", r["model_calls"]["note"])


# ---------------------------------------------------------------- 18-28: smaller findings


class SmallerFindings(Review):

    def setUp(self):
        super().setUp()
        self.design, self.native = self.project(drawn=range(20))

    def test_18_a_backup_missing_a_member_is_refused(self):
        full = self.json_cli("backup", PID)
        cut = self.base / "缺一帧.dnfmodel.zip"
        with zipfile.ZipFile(full["path"]) as src, zipfile.ZipFile(cut, "w") as dst:
            for info in src.infolist():
                if not info.filename.endswith("native_frames/0005.png"):
                    dst.writestr(info, src.read(info))
        other = self.base / "另一台"
        r = self.run_cli("import", str(cut), ok=False, env=dict(DNFMODEL_HOME=str(other)))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("少了 1 个文件", r.stdout + r.stderr)
        self.assertIn("0005.png", r.stdout + r.stderr)

    def test_19_old_repair_keys_keep_their_attempts(self):
        stage = self.design / "stage.json"
        stage.write_text(json.dumps(dict(schema=1, repairs={"跑步|10|握持": dict(
            key="跑步|10|握持", action="跑步", frames=[10], frames_text="10", check="握持", status="open", extra=0,
            attempts=[dict(n=1, t="2026-12-18 01:00:00", score=0.2), dict(n=2, t="2026-12-18 01:10:00", score=0.3)])}),
            ensure_ascii=False), "utf-8")
        r = self.run_cli("stage", PID, "--attempt", "跑步", "--frames", "10", "--check", "握持", "--score", "0.4", ok=False)
        self.assertIn("不再自动重试", r.stdout + r.stderr)
        repairs = json.loads(stage.read_text("utf-8"))["repairs"]
        self.assertEqual(list(repairs), ["跑步|10|grip"])

    def test_20_a_killed_export_leaves_no_finished_looking_folder(self):
        r = self.py("""
            from dnfmodel import export, common
            def fake(design, *args, check=True):
                if args and args[0] == "build":
                    npk = common.out_dir(design, common.patch_data(design)) / "A_flowchar_v01.NPK"
                    npk.write_bytes(b"package")
                    (npk.parent / "validation.json").write_text(json.dumps(dict(sha256=common.sha256(npk))), "utf-8")
            export.run_kit = fake
            real = export.write_json
            def killed(path, data):
                if str(path).endswith("manifest.json"):
                    raise KeyboardInterrupt
                return real(path, data)
            export.write_json = killed
            try:
                export.export("flowchar", skip_grip=True, label="半截")
            except KeyboardInterrupt:
                pass
            print(json.dumps(True))
        """)
        folders = [p.name for p in (self.work / "exports" / PID).iterdir() if not p.name.startswith(".")]
        self.assertEqual(folders, [], "nothing that looks like an export")

    def test_23_agent_ok_says_what_is_still_missing(self):
        text = self.run_cli("stage", PID, "--agent-ok", "跑步", "--note", "看过").stdout
        self.assertIn("还不算看完", text)

    def test_24_frames_written_as_text_and_frames_missing(self):
        data = json.loads((self.design / "patch.json").read_text("utf-8"))
        data["frames"] = "20"
        (self.design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        for args in (("status", PID), ("stage", PID), ("resume", PID)):
            r = self.run_cli(*args, ok=False)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
        data.pop("frames")
        (self.design / "patch.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        r = self.py("""
            from dnfmodel import export, common
            try:
                export.export("flowchar", skip_grip=True)
            except common.UserError as exc:
                print(json.dumps(str(exc), ensure_ascii=False))
        """)
        self.assertIn("frames", r)

    def test_27_a_decision_is_acknowledged_once(self):
        log = self.design / "workbench" / "decisions.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps(dict(op="decide", id=1, button="pilot_continue", t="2026-12-18 03:00:00"), ensure_ascii=False)
                       + "\n", "utf-8")
        first = self.run_cli("decisions", PID, "--ack", "1", "--note", "开始画全套").stdout
        self.assertIn("小样确认还没记下", first)
        again = self.run_cli("decisions", PID, "--ack", "1", "--note", "又记一次", ok=False)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("已经记过处理", again.stdout + again.stderr)

    def test_28_a_workspace_named_with_percent_signs_is_that_folder(self):
        odd = self.base / "ws %PATH% 测试"
        odd.mkdir(exist_ok=True)
        r = self.run_cli("workspace", "--json", env=dict(DNFMODEL_HOME=str(odd)))
        self.assertIn("%PATH%", r.stdout)


# ---------------------------------------------------------------- coordinator (c): Chinese sent by curl in the console's encoding


from test_workbench_player import DESIGN_ID, ServerCase  # noqa: E402


class BodyEncoding(ServerCase):

    def raw(self, path, body):
        import urllib.error
        import urllib.request
        request = urllib.request.Request(self.url + path, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def test_a_body_in_the_chinese_windows_encoding_is_read(self):
        body = json.dumps(dict(button="pilot_change", asset="character", unit="奔跑", frame=5, note="后面那只手甩得太靠前"),
                          ensure_ascii=False).encode("gbk")
        status, r = self.raw(f"/api/p/{DESIGN_ID}/decision", body)
        self.assertEqual(status, 200, r)
        self.assertEqual(r["decision"]["note"], "后面那只手甩得太靠前")

    def test_bytes_that_are_no_text_get_a_chinese_answer(self):
        status, r = self.raw(f"/api/p/{DESIGN_ID}/decision", b'{"note": "' + bytes([0xff, 0xfe, 0x80]) + b'"}')
        self.assertEqual(status, 400, r)
        self.assertIn("UTF-8", r["error"])
        self.assertIn("--data-binary", r["error"])


if __name__ == "__main__":
    unittest.main()
