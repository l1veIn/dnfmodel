"""Project history: snapshots, exact restore, backups and importing old workspaces.

Every test runs the real CLI in a new process, against a workspace whose path has Chinese characters and spaces. What a
player sees is checked through the workbench FrameEditor in yet another process, so a restore only passes when the
picture the workbench composites is the one saved in the snapshot.

The tests that read this repository's own legacy projects (rangiku, doro_snowman, fatfish) use them as read-only
import sources and are skipped when they are absent.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "dnfmodel_cli.py"
WORKBENCH = ROOT / "scripts" / "workbench"
sys.path.insert(0, str(WORKBENCH))
from frame_edit import FrameEditor  # noqa: E402

SIZE = 64
LAYER_KEYS = ("coat_d", "cap_b", "coat_a", "cap_a", "coat_c")

# Runs in its own process: what the workbench shows for every slot of a design.
RENDER = r'''
import hashlib, json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from PIL import Image
from frame_edit import FrameEditor
root, design = Path(sys.argv[2]), sys.argv[3]
data = json.loads((root / "design" / design / "patch.json").read_text("utf-8"))
size, count = data.get("canvas", 500), int(sys.argv[4]) if len(sys.argv) > 4 else data["frames"]
frames = root / "output" / data["out"] / "native_frames"
def frame(i):
    path = frames / f"{i:04d}.png"
    if not path.exists():
        return Image.new("RGBA", (size, size))
    with Image.open(path) as image:
        return image.convert("RGBA")
editor = FrameEditor(root, design, size, count, frame, frame)
renders, reads = {}, {}
for i in range(count):
    renders[i] = hashlib.sha256(editor.render(i).tobytes()).hexdigest()
    state = editor.read(i)
    reads[i] = hashlib.sha256(json.dumps([l["png"] for l in state["layers"]] + [state["offset"], state["pixels"]]).encode()).hexdigest()
print(json.dumps(dict(renders=renders, reads=reads, layers=[k for k, _ in editor.layer_specs],
                      frames=sorted(p.name for p in frames.glob("*.png")) if frames.is_dir() else None)))
'''


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _tree(folder):
    folder = Path(folder)
    return {p.relative_to(folder).as_posix(): _digest(p) for p in sorted(folder.rglob("*")) if p.is_file()} if folder.is_dir() else {}


class Workspace(unittest.TestCase):
    """A fresh workspace and state folder per test, outside the repository."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dnfmodel 历史 ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.work = self.base / "我的 补丁"
        self.state = self.base / "state"
        self.env = {k: v for k, v in os.environ.items() if k not in ("DNFMODEL_HOME", "PATCH_ID")}
        self.env.update(DNFMODEL_HOME=str(self.work), DNFMODEL_STATE=str(self.state), PYTHONUTF8="1",
                        DNF_IMAGEPACKS2=str(self.base / "没有游戏" / "ImagePacks2"))

    def run_cli(self, *args, ok=True, home=None):
        env = dict(self.env, DNFMODEL_HOME=str(home or self.work))
        result = subprocess.run([sys.executable, "-X", "utf8", str(CLI), *args], capture_output=True, text=True,
                                encoding="utf-8", env=env, cwd=self.base, timeout=900)
        if ok and result.returncode:
            self.fail(f"{args} -> {result.returncode}\n{result.stdout}\n{result.stderr}")
        return result

    def json_cli(self, *args, home=None):
        return json.loads(self.run_cli(*args, "--json", home=home).stdout)

    def render(self, design, home=None, count=None):
        """What the workbench shows, read in a new process."""
        args = [sys.executable, "-X", "utf8", "-c", RENDER, str(WORKBENCH), str(home or self.work), design]
        if count is not None:
            args.append(str(count))
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=600)
        if result.returncode:
            self.fail(result.stderr)
        return json.loads(result.stdout)

    def editor(self, design, frames, home=None):
        root = home or self.work
        out = root / "output" / f"{design}_v01" / "native_frames"

        def frame(i):
            path = out / f"{i:04d}.png"
            return Image.open(path).convert("RGBA") if path.exists() else Image.new("RGBA", (SIZE, SIZE))
        return FrameEditor(root, design, SIZE, frames, frame, frame)

    def edit_pixel(self, design, frames, slot, layer="picture", xy=(1, 1), color=(255, 70, 100, 255), offset=None):
        editor = self.editor(design, frames)
        state = editor.read(slot)
        state["pixels"] = {layer: [[*xy, *color]]}
        if offset:
            state["offset"] = list(offset)
        editor.save(slot, state)

    def make_project(self, pid="snowtest", frames=4, drawn=None, layered=False, root=None, register=True, designs=None):
        """A small project the way the kit leaves one: patch.json, clips, frames and, when layered, the frame editor's layers."""
        root = root or self.work
        if root == self.work:
            self.run_cli("workspace")
        else:
            for folder in ("design", "output", "materials", "backups"):
                (root / folder).mkdir(parents=True, exist_ok=True)
            if not (root / "design" / "projects.json").exists():
                (root / "design" / "projects.json").write_text('{"projects": []}', "utf-8")
        designs = designs or [pid]
        for design in designs:
            folder = root / "design" / design
            (folder / "workbench").mkdir(parents=True, exist_ok=True)
            (folder / "patch.json").write_text(json.dumps(dict(
                title=design, out=f"{design}_v01", frames=frames, canvas=SIZE, materials=f"{design}_source", npk_stem=f"A_{design}",
                version=1, equipment="equipment", body="skin/mg_body0000", composite_order=["skin/mg_body0000"],
                figure_layers=["skin/mg_body0000"], cover_layers=[], standing_frames=[0], **{"class": "mage"}),
                ensure_ascii=False), "utf-8")
            (folder / "clips.json").write_text(json.dumps(dict(clips=[dict(start=0, end=frames - 1, name="待机")])), "utf-8")
            (folder / "workbench" / "issues.jsonl").write_text('{"op":"open","n":1}\n', "utf-8")
            native = root / "output" / f"{design}_v01" / "native_frames"
            native.mkdir(parents=True, exist_ok=True)
            for k in (range(frames) if drawn is None else drawn):
                Image.new("RGBA", (SIZE, SIZE), (200, 50 + k * 10, 50, 255)).save(native / f"{k:04d}.png")
            if layered:
                (folder / "workbench" / "frame_edit.json").write_text(json.dumps(dict(layers=f"output/{design}_v01/layers")), "utf-8")
                for k in range(frames):
                    layer_dir = root / "output" / f"{design}_v01" / "layers" / f"{k:03d}"
                    layer_dir.mkdir(parents=True, exist_ok=True)
                    for n, key in enumerate(LAYER_KEYS):
                        image = Image.new("RGBA", (SIZE, SIZE))
                        for x in range(10 + n * 5, 20 + n * 5):
                            for y in range(20, 40):
                                image.putpixel((x, y), (40 * n, 20 * k, 200, 255))
                        image.save(layer_dir / f"{key}.png")
        if register:
            registry = root / "design" / "projects.json"
            data = json.loads(registry.read_text("utf-8"))
            data["projects"].insert(0, dict(id=pid, name="女法师改测试", character="测试", **{"class": "女法师"},
                                            designs=designs, current=designs[-1], npk=[f"A_{pid}"]))
            registry.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        return root / "output" / f"{designs[-1]}_v01" / "native_frames"


class StoreSnapshotTests(Workspace):
    """Schema 3: snapshot contents live once in store/sha256; schema 2 snapshots (full copies) still restore."""

    def test_unchanged_files_are_stored_once_and_old_snapshots_still_restore(self):
        import hashlib
        native = self.make_project(drawn=[0, 1, 2])
        design = self.work / "design" / "snowtest"
        sheet = design / "sheets" / "walk" / "sources" / "sheet.png"
        sheet.parent.mkdir(parents=True)
        sheet.write_bytes(os.urandom(300_000))
        first = self.json_cli("snapshot", "snowtest", "--label", "一")
        second = self.json_cli("snapshot", "snowtest", "--label", "二")
        store = self.work / "store" / "sha256"
        objects = [p for p in store.rglob("*") if p.is_file()]
        self.assertEqual(sum(p.stat().st_size == 300_000 for p in objects), 1, "the raw sheet is stored once for two snapshots")
        snap = self.work / "backups" / "snowtest" / second["name"]
        self.assertFalse((snap / "design").exists(), "design files are not copied into the snapshot folder")
        self.assertTrue((snap / "output" / "native_frames" / "0000.png").is_file(), "finished frames stay readable in place")
        # Change things, restore the store-based snapshot: exact files back, writable, with their old file times.
        patch = design / "patch.json"
        old_patch, old_mtime = patch.read_bytes(), patch.stat().st_mtime_ns
        patch.write_text("{}", "utf-8")
        (design / "later.txt").write_text("后来的", "utf-8")
        self.json_cli("restore", "snowtest", "一")
        self.assertEqual(patch.read_bytes(), old_patch)
        self.assertEqual(patch.stat().st_mtime_ns, old_mtime)
        self.assertTrue(os.access(patch, os.W_OK))
        self.assertFalse((design / "later.txt").exists())
        # A schema 2 snapshot made by an earlier version: files copied into the folder, no store key.
        legacy = self.work / "backups" / "snowtest" / "20200101-000000_旧版"
        files = []
        for rel, data in (("design/patch.json", old_patch), ("output/native_frames/0000.png", (native / "0000.png").read_bytes())):
            (legacy / rel).parent.mkdir(parents=True, exist_ok=True)
            (legacy / rel).write_bytes(data)
            files.append(dict(path=rel, sha256=hashlib.sha256(data).hexdigest(), bytes=len(data)))
        (legacy / "manifest.json").write_text(json.dumps(dict(schema=2, project="snowtest", design="snowtest", label="旧版",
                                                              created="2020-01-01T00:00:00+08:00", out="snowtest_v01",
                                                              files=files)), "utf-8")
        self.json_cli("restore", "snowtest", "旧版")
        self.assertEqual(patch.read_bytes(), old_patch)
        self.assertEqual(sorted(p.name for p in native.glob("*.png")), ["0000.png"])
        # A store object that went missing is reported, nothing is changed.
        entry = next(f for f in json.loads((self.work / "backups" / "snowtest" / first["name"] / "manifest.json")
                                          .read_text("utf-8"))["files"] if f["path"] == "design/clips.json")
        obj = store / entry["sha256"][:2] / entry["sha256"]
        os.chmod(obj, 0o666)
        obj.unlink()
        r = self.run_cli("restore", "snowtest", "一", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("内容库", r.stdout + r.stderr)


class RestoreTests(Workspace):
    def test_restore_removes_later_frame_edits_and_frames(self):
        native = self.make_project(drawn=[0, 1, 2])
        design = self.work / "design" / "snowtest"
        shown = self.render("snowtest")
        snap = self.json_cli("snapshot", "snowtest", "--label", "满意版")
        self.assertEqual(snap["frames"], 3)
        # After the snapshot: a manual pixel edit, a redrawn frame, a newly drawn frame and a new review entry.
        self.edit_pixel("snowtest", 4, 1)
        self.assertTrue((design / "workbench" / "frame_edits" / "0001.json").exists())
        Image.new("RGBA", (SIZE, SIZE), (0, 0, 255, 255)).save(native / "0000.png")
        Image.new("RGBA", (SIZE, SIZE), (0, 255, 0, 255)).save(native / "0003.png")
        (design / "prompt_later.txt").write_text("后来写的提示词", "utf-8")
        with (design / "workbench" / "issues.jsonl").open("a", encoding="utf-8") as log:
            log.write('{"op":"fixed","n":1}\n')
        issues = (design / "workbench" / "issues.jsonl").read_bytes()
        unrelated = self.work / "output" / "snowtest_v01" / "qa" / "报告.png"
        unrelated.parent.mkdir(parents=True)
        unrelated.write_bytes(b"qa")
        (self.work / "随手笔记.txt").write_text("不要动", "utf-8")
        self.assertNotEqual(self.render("snowtest")["renders"], shown["renders"])

        result = self.json_cli("restore", "snowtest", "满意版")
        self.assertEqual(result["restored"], snap["name"])
        after = self.render("snowtest")
        self.assertEqual(after["renders"], shown["renders"], "the workbench shows exactly the snapshot")
        self.assertEqual(after["frames"], ["0000.png", "0001.png", "0002.png"])
        self.assertFalse((design / "workbench" / "frame_edits" / "0001.json").exists())
        self.assertFalse((design / "prompt_later.txt").exists())
        self.assertEqual((design / "workbench" / "issues.jsonl").read_bytes(), issues, "review log is never rolled back")
        self.assertEqual(unrelated.read_bytes(), b"qa")
        self.assertEqual((self.work / "随手笔记.txt").read_text("utf-8"), "不要动")
        # What was undone is kept in the automatic snapshot and can be brought back.
        before = self.work / "backups" / "snowtest" / result["before"]
        kept = {f["path"]: f for f in json.loads((before / "manifest.json").read_text("utf-8"))["files"]}
        edit = kept["design/workbench/frame_edits/0001.json"]  # in the content store since schema 3, by its hash
        self.assertTrue((self.work / "store" / "sha256" / edit["sha256"][:2] / edit["sha256"]).is_file())
        self.assertTrue((before / "output" / "native_frames" / "0003.png").exists())
        self.json_cli("restore", "snowtest", result["before"])
        self.assertTrue((design / "workbench" / "frame_edits" / "0001.json").exists())
        self.assertTrue((native / "0003.png").exists())

    def test_restore_layered_project(self):
        self.make_project(layered=True)
        shown = self.render("snowtest")
        self.assertEqual(shown["layers"], list(LAYER_KEYS))
        snap = self.json_cli("snapshot", "snowtest", "--label", "分层满意")
        layers = self.work / "output" / "snowtest_v01" / "layers"
        image = Image.open(layers / "001" / "coat_a.png").convert("RGBA")
        image.putpixel((3, 3), (1, 2, 3, 255))
        image.save(layers / "001" / "coat_a.png")
        (layers / "000" / "extra.png").write_bytes(b"x")
        self.edit_pixel("snowtest", 4, 2, layer="cap_a", xy=(5, 5), offset=(2, 1))
        self.assertNotEqual(self.render("snowtest")["reads"], shown["reads"])
        self.json_cli("restore", "snowtest", "分层满意")
        after = self.render("snowtest")
        self.assertEqual(after["renders"], shown["renders"])
        self.assertEqual(after["reads"], shown["reads"], "every layer is back")
        self.assertFalse((layers / "000" / "extra.png").exists())
        self.assertIn(snap["name"], [s["name"] for s in self.json_cli("snapshots", "snowtest")])

    def test_zero_frame_snapshot_removes_frames_drawn_later(self):
        native = self.make_project(drawn=[])
        shutil.rmtree(native)
        snap = self.json_cli("snapshot", "snowtest", "--label", "空白小样")
        self.assertEqual(snap["frames"], 0)
        native.mkdir()
        for k in range(4):
            Image.new("RGBA", (SIZE, SIZE), (9, 9, 9, 255)).save(native / f"{k:04d}.png")
        self.edit_pixel("snowtest", 4, 0)
        self.json_cli("restore", "snowtest", "空白小样")
        self.assertFalse(native.exists() and any(native.iterdir()), "frames drawn after a blank snapshot are gone")
        self.assertFalse((self.work / "design" / "snowtest" / "workbench" / "frame_edits").exists())
        self.assertEqual(len(list((self.work / "backups" / "snowtest").glob("*before_restore*/output/native_frames/*.png"))), 4)

    def test_frames_only_restores_the_picture_and_keeps_settings(self):
        native = self.make_project(layered=True)
        shown = self.render("snowtest")
        self.json_cli("snapshot", "snowtest", "--label", "画面")
        design = self.work / "design" / "snowtest"
        (design / "prompt_later.txt").write_text("留着", "utf-8")
        self.edit_pixel("snowtest", 4, 0, layer="coat_d")
        Image.new("RGBA", (SIZE, SIZE), (0, 0, 255, 255)).save(native / "0002.png")
        self.json_cli("restore", "snowtest", "画面", "--frames-only")
        self.assertEqual(self.render("snowtest")["renders"], shown["renders"])
        self.assertEqual((design / "prompt_later.txt").read_text("utf-8"), "留着")

    def test_fork_of_a_layered_project_edits_its_own_layers(self):
        self.make_project(layered=True)
        self.json_cli("fork", "snowtest", "snowcopy", "--name", "副本")
        config = json.loads((self.work / "design" / "snowcopy" / "workbench" / "frame_edit.json").read_text("utf-8"))
        self.assertEqual(config["layers"], "output/snowcopy_v01/layers")
        self.assertEqual(self.render("snowcopy")["reads"], self.render("snowtest")["reads"])

    def _state(self):
        return {**_tree(self.work / "design" / "snowtest"), **{f"out/{k}": v for k, v in _tree(self.work / "output").items()}}

    def test_failed_restore_rolls_back(self):
        """A failure in the middle of swapping files puts every file back as it was before the restore."""
        native = self.make_project()
        self.json_cli("snapshot", "snowtest", "--label", "好")
        for k in range(4):
            Image.new("RGBA", (SIZE, SIZE), (k, 0, 0, 255)).save(native / f"{k:04d}.png")
        self.edit_pixel("snowtest", 4, 1)
        before = self._state()
        script = (
            "import sys; sys.path.insert(0, sys.argv[1]);"
            "from dnfmodel import history; calls = [0]; real = history._replace\n"
            "def flaky(a, b):\n"
            "    calls[0] += 1\n"
            "    if calls[0] == 4: raise OSError('模拟磁盘错误')\n"
            "    return real(a, b)\n"
            "history._replace = flaky\n"
            "from dnfmodel.common import UserError\n"
            "try:\n    history.restore('snowtest', '好')\nexcept UserError as e:\n    print('USER', e); raise SystemExit(5)\n")
        result = subprocess.run([sys.executable, "-X", "utf8", "-c", script, str(ROOT / "scripts")], capture_output=True,
                                text=True, encoding="utf-8", env=self.env, cwd=self.base)
        self.assertEqual(result.returncode, 5, result.stdout + result.stderr)
        self.assertIn("恢复前", result.stdout)
        after = self._state()
        after.pop("history.jsonl", None), before.pop("history.jsonl", None)
        self.assertEqual(after, before, "nothing changed")
        self.assertEqual([p.name for p in (self.work / "backups" / "snowtest").iterdir() if p.name.startswith(".")], [])

    @unittest.skipUnless(os.name == "nt", "Windows keeps open files from being moved")
    def test_restore_with_a_locked_frame_rolls_back(self):
        native = self.make_project()
        self.json_cli("snapshot", "snowtest", "--label", "好")
        for k in range(4):
            Image.new("RGBA", (SIZE, SIZE), (k, 0, 0, 255)).save(native / f"{k:04d}.png")
        before = self._state()
        with (native / "0003.png").open("rb"):
            result = self.run_cli("restore", "snowtest", "好", ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("恢复前", result.stdout + result.stderr)
        after = self._state()
        after.pop("history.jsonl", None), before.pop("history.jsonl", None)
        self.assertEqual(after, before)

    def test_same_second_snapshots_and_label(self):
        native = self.make_project()
        script = (
            "import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from PIL import Image\n"
            "from dnfmodel import history\n"
            "native = Path(sys.argv[2])\n"
            "names = []\n"
            "for n, (label, colour) in enumerate([('跑步', 10), ('跑步', 20), ('待机', 30)]):\n"
            "    Image.new('RGBA', (64, 64), (colour, 0, 0, 255)).save(native / '0000.png')\n"
            "    names.append(history.snapshot('snowtest', label, quiet=True)['name'])\n"
            "print('\\n'.join(names))\n")
        result = subprocess.run([sys.executable, "-X", "utf8", "-c", script, str(ROOT / "scripts"), str(native)],
                                capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=self.base)
        self.assertEqual(result.returncode, 0, result.stderr)
        names = result.stdout.split()
        self.assertEqual(len(set(names)), 3, names)
        listed = [s["name"] for s in self.json_cli("snapshots", "snowtest")]
        self.assertEqual(listed[:3], names[::-1], "newest first, even within one second")
        self.json_cli("restore", "snowtest", "跑步")
        self.assertEqual(Image.open(native / "0000.png").getpixel((0, 0))[0], 20, "the newest snapshot with that label")
        self.json_cli("restore", "snowtest", names[0])
        self.assertEqual(Image.open(native / "0000.png").getpixel((0, 0))[0], 10)


class ImportTests(Workspace):
    def old_workspace(self):
        old = self.base / "旧 仓库"
        self.make_project("snow", layered=True, root=old, designs=["snow_v01", "snow_v02"])
        # An archived early trial: registered, has a folder of experiments, but no designs.
        (old / "design" / "fish").mkdir()
        (old / "design" / "fish" / "README.md").write_text("试验", "utf-8")
        data = json.loads((old / "design" / "projects.json").read_text("utf-8"))
        data["projects"].append(dict(id="fish", name="早期试验", designs=[], current=None, archived=True))
        data["projects"].append(dict(id="ghost", name="丢失的工程", designs=["ghost_v01"], current="ghost_v01"))
        (old / "design" / "projects.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        return old

    def test_batch_import_skips_registry_only_and_retries(self):
        old = self.old_workspace()
        self.run_cli("workspace")
        # A copy left behind by an earlier failed attempt is identical to the source and is completed, not refused.
        shutil.copytree(old / "design" / "snow_v01", self.work / "design" / "snow_v01")
        (self.work / "design" / "snow_v02").mkdir(parents=True)
        shutil.copy2(old / "design" / "snow_v02" / "patch.json", self.work / "design" / "snow_v02" / "patch.json")
        rows = {r["id"]: r for r in self.json_cli("import", str(old))}
        self.assertNotIn("skipped", rows["snow"], rows)
        self.assertIn("skipped", rows["fish"])
        self.assertIn("登记", rows["fish"]["skipped"])
        self.assertIn("skipped", rows["ghost"])
        self.assertEqual([p["id"] for p in self.json_cli("projects")], ["snow"])
        again = {r["id"]: r for r in self.json_cli("import", str(old))}
        self.assertIn("skipped", again["snow"], "retry is harmless")
        alone = self.json_cli("import", str(old), "--project", "fish")
        self.assertIn("skipped", alone[0])
        shown = self.render("snow_v02")
        self.assertEqual(shown["layers"], list(LAYER_KEYS))
        self.assertEqual(shown["renders"], self.render("snow_v02", home=old)["renders"])

    def test_import_never_overwrites_different_work(self):
        old = self.old_workspace()
        self.run_cli("workspace")
        mine = self.work / "design" / "snow_v02"
        mine.mkdir(parents=True)
        (mine / "patch.json").write_text('{"mine": true}', "utf-8")
        rows = {r["id"]: r for r in self.json_cli("import", str(old), "--project", "snow")}
        self.assertIn("skipped", rows["snow"])
        self.assertEqual((mine / "patch.json").read_text("utf-8"), '{"mine": true}')
        self.assertFalse((self.work / "design" / "snow_v01").exists(), "nothing is written when a project cannot be imported")
        self.assertEqual(self.json_cli("projects"), [])

    def test_backup_full_and_light_on_another_computer(self):
        self.make_project(layered=True)
        shown = self.render("snowtest")
        self.json_cli("snapshot", "snowtest", "--label", "满意版")
        self.edit_pixel("snowtest", 4, 1, layer="coat_a")
        edited = self.render("snowtest")
        full = self.json_cli("backup", "snowtest")
        light = self.json_cli("backup", "snowtest", "--light")
        self.json_cli("backup", "snowtest", "--raw")
        with zipfile.ZipFile(full["path"]) as z:
            self.assertTrue(any(n.startswith("backups/snowtest/") for n in z.namelist()))
            self.assertTrue(any("/layers/000/coat_a.png" in n for n in z.namelist()))
        with zipfile.ZipFile(light["path"]) as z:
            self.assertFalse(any(n.startswith("backups/") for n in z.namelist()))
            self.assertTrue(any("/layers/000/coat_a.png" in n for n in z.namelist()))
        other = self.base / "另一台 电脑"
        # An earlier attempt was interrupted after one file: the retry completes it.
        with zipfile.ZipFile(full["path"]) as z:
            z.extract("design/snowtest/patch.json", other)
        rows = self.json_cli("import", full["path"], home=other)
        self.assertEqual(rows[0]["id"], "snowtest")
        missing = rows[0]["materials"]
        self.assertTrue(missing and missing[0]["state"] == "missing", rows)
        self.assertIn("composites", missing[0]["message"])
        self.assertEqual(self.render("snowtest", home=other)["renders"], edited["renders"])
        self.assertIn("满意版", [s["label"] for s in self.json_cli("snapshots", "snowtest", home=other)])
        self.json_cli("restore", "snowtest", "满意版", home=other)
        self.assertEqual(self.render("snowtest", home=other)["renders"], shown["renders"])
        again = self.run_cli("import", full["path"], ok=False, home=other)
        self.assertNotEqual(again.returncode, 0, "import never overwrites an existing project")
        third = self.base / "第三台"
        self.json_cli("import", light["path"], home=third)
        self.assertEqual(self.json_cli("snapshots", "snowtest", home=third), [])
        self.assertEqual(self.render("snowtest", home=third)["renders"], edited["renders"])


LEGACY = ROOT / "design" / "projects.json"


def _legacy(pid):
    try:
        return any(p["id"] == pid for p in json.loads(LEGACY.read_text("utf-8"))["projects"])
    except (OSError, ValueError, KeyError):
        return False


class LegacyImportTests(Workspace):
    """This repository's own old projects, imported read-only."""

    def setUp(self):
        super().setUp()
        self.registry_stamp = LEGACY.stat().st_mtime_ns if LEGACY.exists() else None

    def tearDown(self):
        if self.registry_stamp is not None:
            self.assertEqual(LEGACY.stat().st_mtime_ns, self.registry_stamp, "the source workspace is never written")

    @unittest.skipUnless(_legacy("fatfish"), "no archived fatfish entry here")
    def test_archived_project_without_designs(self):
        rows = self.json_cli("import", str(ROOT), "--project", "fatfish")
        self.assertIn("skipped", rows[0])
        self.assertFalse((self.work / "design" / "fatfish").exists())

    @unittest.skipUnless(_legacy("doro_snowman") and (ROOT / "design" / "doro_snowman_three_tone" / "workbench" / "frame_edit.json").exists(),
                         "no layered doro_snowman here")
    def test_layered_project_opens_in_frame_editor(self):
        rows = self.json_cli("import", str(ROOT), "--project", "doro_snowman")
        self.assertNotIn("skipped", rows[0], rows)
        for design in rows[0]["designs"]:
            config = self.work / "design" / design / "workbench" / "frame_edit.json"
            if not config.exists():
                continue
            frames = json.loads((self.work / "design" / design / "patch.json").read_text("utf-8"))["frames"]
            shown = self.render(design, count=1)
            self.assertEqual(sorted(shown["layers"]), sorted(LAYER_KEYS), design)
            self.assertEqual(shown["reads"], self.render(design, home=ROOT, count=1)["reads"], design)
            layers = json.loads(config.read_text("utf-8"))["layers"]
            self.assertEqual(len(list((self.work / layers).glob("*/coat_a.png"))), frames, design)

    @unittest.skipUnless(_legacy("rangiku") and (ROOT / "design" / "rangiku_fslayer_v04").is_dir(), "no rangiku here")
    def test_rangiku_backup_moves_with_snapshots(self):
        rows = self.json_cli("import", str(ROOT), "--project", "rangiku", "--no-builds")
        self.assertNotIn("skipped", rows[0], rows)
        snap = self.json_cli("snapshot", "rangiku", "--label", "满意版")
        self.assertEqual(snap["frames"], 246)
        shown = self.render("rangiku_fslayer_v04", count=12)
        full = self.json_cli("backup", "rangiku")
        other = self.base / "换机"
        moved = self.json_cli("import", full["path"], home=other)
        self.assertEqual(moved[0]["id"], "rangiku")
        self.assertIn("满意版", [s["label"] for s in self.json_cli("snapshots", "rangiku", home=other)])
        self.json_cli("restore", "rangiku", "满意版", home=other)
        self.assertEqual(self.render("rangiku_fslayer_v04", home=other, count=12)["renders"], shown["renders"])
        self.assertEqual(_digest(other / "design" / "rangiku_fslayer_v04" / "clips.json"),
                         _digest(ROOT / "design" / "rangiku_fslayer_v04" / "clips.json"))


if __name__ == "__main__":
    unittest.main()
