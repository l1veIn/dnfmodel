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

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_flow import Base, figure  # noqa: E402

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
    r = export.export("flowchar", skip_build={skip}, skip_grip=True, label={label!r})
    print(json.dumps(dict(ok=True, notes=r["notes"], player=r["player_notes"], folder=r["folder"], built=built), ensure_ascii=False))
except common.UserError as exc:
    print(json.dumps(dict(ok=False, error=str(exc), built=built), ensure_ascii=False))
"""


class ExportPackage(Review):

    def export(self, skip=True, label=""):
        return self.py(EXPORT.format(skip=skip, label=label))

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
        r = self.export(skip=True)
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


if __name__ == "__main__":
    unittest.main()
