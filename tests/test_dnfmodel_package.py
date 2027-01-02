"""dnfmodel as players get it: the generated runtime, the npm file list, the node launcher and the installed copy.

Fast tests need no game, network or paid service. The end-to-end test (PackagedProject) needs the installed DNF client
and PyPI (or a warm pip cache); it skips without a client. Everything runs in temporary folders whose paths have Chinese
characters and spaces, with a fake user profile; the real ~/.agents, ~/.claude, %LOCALAPPDATA%\\dnfmodel and the game folder
are never written. Servers started here are killed with their workers (taskkill /T /F).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "dnfmodel"
BUILDER = ROOT / "scripts" / "build_dnfmodel_skill.py"
NODE = shutil.which("node")
NPM_CLI = Path(NODE).parent / "node_modules" / "npm" / "bin" / "npm-cli.js" if NODE else None
HAS_NPM = bool(NPM_CLI and NPM_CLI.exists())
GIT = shutil.which("git")
# prepack runs the builder with this interpreter, so packing never depends on the py launcher being installed.
PACK_ENV = dict(os.environ, DNFMODEL_BUILD_PYTHON=sys.executable)
sys.path.insert(0, str(ROOT / "scripts"))
import build_dnfmodel_skill as builder  # noqa: E402

try:
    from dnf_paths import resolve_game
    GAME = resolve_game()
except Exception:  # noqa: BLE001 - any failure means "no usable client here"
    GAME = None


def npm(*args, cwd, env=None, timeout=900):
    return subprocess.run([NODE, str(NPM_CLI), *args], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


def pack_listing(stdout):
    data = json.loads(stdout)
    entry = data[0] if isinstance(data, list) else data if "files" in data else next(iter(data.values()))
    return sorted(f["path"].replace("\\", "/") for f in entry["files"])


def listening_pid(port):
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace").stdout
    for line in out.splitlines():
        cols = line.split()
        if len(cols) >= 5 and cols[1].endswith(f":{port}") and cols[3].upper() == "LISTENING":
            return int(cols[4])
    return None


def kill_server(port):
    """Stop a workbench server and the per-project workers it started."""
    pid = listening_pid(port)
    if pid:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
        for _ in range(50):
            if listening_pid(port) is None:
                break
            time.sleep(0.2)
    return pid


def runtime_copy(base):
    """A copy of the generated runtime only, the way the installed skill holds it."""
    target = base / "装好的 runtime"
    shutil.copytree(SKILL / "runtime", target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return target


# ---------------------------------------------------------------- generated runtime


class RuntimeClosureTests(unittest.TestCase):
    def test_bundle_has_no_missing_repository_imports(self):
        files = builder.planned()  # raises SystemExit with the list when anything is missing
        self.assertEqual(builder.import_problems(files), [])
        self.assertIn("runtime/scripts/dnf_img.py", files)
        self.assertIn("runtime/scripts/dnfmodel/h3.py", files)
        self.assertNotIn("runtime/patchkit/scripts/patch.py", files)
        self.assertNotIn("runtime/scripts/workbench/server.py", files)

    def test_checker_flags_unbundled_and_unguarded_dev_imports(self):
        local = {"helper", "devtool", "kit"}
        files = {
            "runtime/scripts/a.py": b"def f():\n    from helper import thing\n",
            "runtime/scripts/b.py": b"import os\nimport numpy\n",
            "runtime/patchkit/scripts/kit/__init__.py": b"def _scripts():\n    pass\n",
            "runtime/patchkit/scripts/kit/c.py": b"from . import _scripts\nfrom .missing import x\n",
            "runtime/patchkit/scripts/kit/d.py": b"def g():\n    import devtool\n",
            "runtime/patchkit/scripts/kit/e.py": (b"def h():\n    try:\n        import devtool\n    except ModuleNotFoundError:\n"
                                                  b"        raise SystemExit('need repo')\n"),
        }
        dev = {"runtime/patchkit/scripts/kit/d.py": {"devtool"}, "runtime/patchkit/scripts/kit/e.py": {"devtool"}}
        problems = "\n".join(builder.import_problems(files, local=local, dev_only=dev))
        self.assertIn("a.py:2", problems)                 # repository module not bundled
        self.assertNotIn("b.py", problems)                # standard library and pip packages are not ours
        self.assertIn("c.py:2", problems)                 # relative import of a missing module
        self.assertNotIn("c.py:1", problems)              # a name the package __init__ defines
        self.assertIn("d.py:2", problems)                 # dev-only but not guarded
        self.assertNotIn("e.py", problems)                # dev-only and guarded

    def test_dev_only_video_step_explains_in_chinese(self):
        source = (ROOT / ".claude/skills/dnf-character-patch/scripts/kit/video.py").read_text("utf-8")
        self.assertIn("安装版 dnfmodel 不带这些工具", source)
        self.assertIn("runtime/scripts/dnfmodel/cli.py", builder.DEV_ONLY)

    def test_legacy_scripts_keep_their_import(self):
        code = ("import survey_gunner_effects as s, dnf_img\n"
                "assert s.V5 is dnf_img.V5 and s.reader is dnf_img.reader\n"
                "from survey_gunner_effects import GAME, ROOT, OUT, read_npk, reader\n")
        with tempfile.TemporaryDirectory(prefix="dnfmodel 旧脚本 ") as temp:
            env = dict(os.environ, DNFMODEL_HOME=str(Path(temp) / "work"), PYTHONPATH=str(ROOT / "scripts"))
            r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, env=env, cwd=temp)
        self.assertEqual(r.returncode, 0, r.stderr)


WORKER_PROBE = r'''
import json, sys, threading, urllib.request, urllib.error
from pathlib import Path
from http.server import ThreadingHTTPServer
from PIL import Image
runtime = Path(sys.argv[1])
sys.path[:0] = [str(runtime / "scripts"), str(runtime / "scripts" / "workbench")]
from dnf_resources import write_v2, write_npk, IMG_MAGIC
import struct, worker

work = Path(sys.argv[2]); work.mkdir(parents=True, exist_ok=True)
good = write_v2([Image.new("RGBA", (12, 20), (200, 40, 40, 255))], [dict(x=240, y=300, canvas_width=500, canvas_height=500)])
broken = IMG_MAGIC + struct.pack("<QII", 64, 5, 3) + b"\x07" * 40   # claims V5, then garbage
npk = work / "补丁 输出.NPK"
npk.write_bytes(write_npk([("sprite/character/swordman/atequipment/growtype/ok_a0000.img", good),
                           ("sprite/character/swordman/atequipment/growtype/bad_a0001.img", broken)]))
out = {}
asset = worker.ImgAsset("growtype", npk, list(worker.render.npk_entries(str(npk))), {})
units = asset.units()
out["units"] = [u["label"] for u in units]
out["error"] = asset.error
out["atlas"] = len(asset.atlas(units[0]["id"], "new", False)) if units else 0

class Character:
    id, label, kind = "character", "人物动作", "character"
    def units(self):
        return [dict(id="待机", frames=[0], version=1)]

class Exploding:
    id, label, kind = "skin", "皮肤", "img"
    def units(self):
        raise OSError("磁盘读错")

project = worker.Project.__new__(worker.Project)
project.id, project.assets, project.problems, project._listing = "demo", {"character": Character(), "growtype": asset, "skin": Exploding()}, [], None
listing = project.listing()
out["listing"] = [(a["id"], len(a["units"]), a.get("error")) for a in listing]

class Broken:
    def listing(self):
        raise RuntimeError("整个读取都坏了")
    assets = {}
for name, proj in (("ok", project), ("broken", Broken())):
    server = ThreadingHTTPServer(("127.0.0.1", 0), worker.make_handler(proj))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/units", timeout=30) as r:
            out[name] = [r.status, json.loads(r.read())]
    except urllib.error.HTTPError as e:
        out[name] = [e.code, json.loads(e.read())]
    server.shutdown()
print(json.dumps(out, ensure_ascii=False))
'''


class WorkerDegradationTests(unittest.TestCase):
    """An exported NPK with an unreadable add-on IMG: the character review keeps working and the API explains in Chinese."""

    def test_unreadable_addon_keeps_character_review(self):
        with tempfile.TemporaryDirectory(prefix="dnfmodel 附加外观 ") as temp:
            base = Path(temp)
            runtime = runtime_copy(base)  # the packaged copy: proves dnf_img ships and render.load_img can use it
            env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PATCH_ID", "DNFMODEL_HOME")}
            env.update(DNFMODEL_HOME=str(base / "工作 区"), DNFMODEL_STATE=str(base / "state"), PYTHONUTF8="1",
                       DNF_IMAGEPACKS2=str(base / "没有游戏" / "ImagePacks2"))
            probe = base / "probe.py"
            probe.write_text(WORKER_PROBE, "utf-8")
            r = subprocess.run([sys.executable, "-X", "utf8", "-I", str(probe), str(runtime), str(base / "工作 区")],
                               capture_output=True, text=True, encoding="utf-8", env=env, cwd=base, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("ModuleNotFoundError", r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["units"], ["ok_a0000"], "the readable IMG is still reviewable")
        self.assertGreater(out["atlas"], 50)
        self.assertIn("没能读出来", out["error"])
        self.assertIn("人物动作不受影响", out["error"])
        listing = {row[0]: row for row in out["listing"]}
        self.assertEqual(listing["character"][1], 1)
        self.assertIsNone(listing["character"][2])
        self.assertEqual(listing["skin"][1], 0)
        self.assertIn("皮肤没能读出来", listing["skin"][2])
        self.assertEqual(out["ok"][0], 200)
        self.assertEqual([a["id"] for a in out["ok"][1]], ["character", "growtype", "skin"])
        # Even a total failure is an answer in words, not a dropped connection (RemoteDisconnected).
        self.assertEqual(out["broken"][0], 500)
        self.assertIn("没能读出来", out["broken"][1]["error"])


class VerifyTests(unittest.TestCase):
    """workbench --verify separates 'the service answers' from 'there is something to show the player'."""

    def test_empty_project_is_reachable_but_not_ready(self):
        from PIL import Image  # noqa: F401 - the CLI needs Pillow anyway
        temp = tempfile.TemporaryDirectory(prefix="dnfmodel 空工程 ", ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        work = base / "我的 补丁"
        env = {k: v for k, v in os.environ.items() if k not in ("DNFMODEL_HOME", "PATCH_ID")}
        env.update(DNFMODEL_HOME=str(work), DNFMODEL_STATE=str(base / "state"), PYTHONUTF8="1",
                   DNF_IMAGEPACKS2=str(base / "没有游戏" / "ImagePacks2"))
        cli = [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "dnfmodel_cli.py")]
        subprocess.run([*cli, "workspace"], env=env, cwd=base, capture_output=True, timeout=120)
        design = work / "design" / "kong"
        design.mkdir(parents=True, exist_ok=True)
        (design / "patch.json").write_text(json.dumps(dict(out="kong_v01", frames=4, materials="kong_source", npk_stem="A_kong",
                                                           version=1, **{"class": "fighter"}, equipment="equipment",
                                                           character=dict(name="空工程", identity="TODO")), ensure_ascii=False), "utf-8")
        registry = work / "design" / "projects.json"
        data = json.loads(registry.read_text("utf-8"))
        data["projects"].insert(0, dict(id="kong", name="空工程", character="空工程", **{"class": "女格斗家"}, designs=["kong"],
                                        current="kong", npk=["A_kong"]))
        registry.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        r = subprocess.run([*cli, "workbench", "kong", "--no-browser", "--verify", "--json"], env=env, cwd=base,
                           capture_output=True, text=True, encoding="utf-8", timeout=600)
        port = None
        try:
            result = json.loads(r.stdout)
            port = urllib.parse.urlparse(result["url"]).port
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
            v = result["verify"]
            self.assertTrue(v["reachable"])
            self.assertFalse(v["ready"])
            self.assertTrue(v["reason"])
            self.assertEqual(v["units"], 0)
            self.assertFalse(v["armed_frame_ok"])
            text = subprocess.run([*cli, "workbench", "kong", "--no-browser", "--verify"], env=env, cwd=base,
                                  capture_output=True, text=True, encoding="utf-8", timeout=600)
            self.assertEqual(text.returncode, 4)
            self.assertIn("工作台已启动，但还没有可看的动作", text.stdout)
            self.assertNotIn("已核对", text.stdout)
        finally:
            if port:
                kill_server(port)


# ---------------------------------------------------------------- launcher


@unittest.skipUnless(NODE, "Node.js not installed")
class LauncherPackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dnfmodel 启动器 ", ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "玩家 甲"
        self.home.mkdir()
        self.state = self.base / "state 状态"
        self.env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "DNFMODEL_PYTHON", "PYTHONPATH", "PATCH_ID")}
        self.env.update(USERPROFILE=str(self.home), HOME=str(self.home), DNFMODEL_STATE=str(self.state),
                        DNFMODEL_HOME=str(self.base / "补丁 工作区"), PYTHONUTF8="1")

    def node(self, launcher, *args, ok=True, env=None):
        r = subprocess.run([NODE, str(launcher), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env or self.env, cwd=self.base, timeout=900)
        if ok and r.returncode:
            self.fail(f"{args}: {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def test_first_run_json_stdout_is_clean(self):
        """Fresh STATE: pip runs inside the launcher. Its progress must go to stderr, so projects --json parses."""
        skill = self.base / "skill copy"
        shutil.copytree(SKILL, skill, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        launcher = skill / "bin" / "dnfmodel.cjs"
        # Pre-create the venv the launcher would make, without its marker, and let it see this interpreter's packages:
        # the launcher still runs the real pip (which prints "Requirement already satisfied" lines) but needs no network.
        req = (skill / "runtime" / "requirements-workbench.txt").read_bytes()
        import hashlib
        venv = self.state / f"venv-{hashlib.sha256(req).hexdigest()[:10]}"
        subprocess.run([sys._base_executable, "-m", "venv", str(venv)], check=True, capture_output=True, timeout=600)
        import sysconfig
        site = venv / "Lib" / "site-packages"
        (site / "zz_dev_packages.pth").write_text(sysconfig.get_paths()["purelib"] + "\n", "utf-8")
        r = self.node(launcher, "projects", "--json")
        self.assertEqual(json.loads(r.stdout), [], r.stdout)
        self.assertIn("首次准备", r.stderr)
        self.assertRegex(r.stderr, r"(Requirement already satisfied|Successfully installed)", "pip output moved to stderr")
        self.assertTrue((venv / ".dnfmodel-env.json").exists())
        # Second run: nothing to prepare, still JSON.
        self.assertEqual(json.loads(self.node(launcher, "projects", "--json").stdout), [])

    def _skills_add(self, version):
        """What `npx skills add` does: copy the skill folder over the old one, no marker and no backup."""
        target = self.home / ".agents" / "skills" / "dnfmodel"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(SKILL, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (target / "runtime" / "VERSION").write_text(version + "\n", "utf-8")
        return target

    def test_rollback_after_skills_add_upgrade(self):
        env = dict(self.env, DNFMODEL_PYTHON=sys.executable)
        installed = self._skills_add("0.0.9")
        self.node(installed / "bin" / "dnfmodel.cjs", "where", env=env)  # the old version runs once
        installed = self._skills_add("0.1.0")                             # skills add overwrites it
        self.node(installed / "bin" / "dnfmodel.cjs", "where", env=env)
        backups = sorted(p.name for p in (self.state / "skill-backups").iterdir())
        self.assertEqual(len(backups), 2, backups)
        r = self.node(SKILL / "bin" / "dnfmodel.cjs", "rollback", "--agent", "codex", env=env)
        self.assertIn("0.0.9", r.stderr)
        self.assertEqual((installed / "runtime" / "VERSION").read_text("utf-8").strip(), "0.0.9")
        # Rolling back again goes forward to the other version, not to the copy of the one now installed.
        self.node(SKILL / "bin" / "dnfmodel.cjs", "rollback", "--agent", "codex", env=env)
        self.assertEqual((installed / "runtime" / "VERSION").read_text("utf-8").strip(), "0.1.0")

    def test_backups_are_bounded_and_one_per_version(self):
        env = dict(self.env, DNFMODEL_PYTHON=sys.executable)
        for version in ("0.0.1", "0.0.2", "0.0.3", "0.0.4", "0.0.5"):
            installed = self._skills_add(version)
            self.node(installed / "bin" / "dnfmodel.cjs", "where", env=env)
            self.node(installed / "bin" / "dnfmodel.cjs", "where", env=env)  # second run of the same version: no new copy
        names = sorted(p.name for p in (self.state / "skill-backups").iterdir())
        self.assertEqual(len(names), 3, names)
        self.assertEqual(sorted(n.split("-")[1] for n in names), ["0.0.3", "0.0.4", "0.0.5"])

    def test_rollback_without_other_version_says_so(self):
        env = dict(self.env, DNFMODEL_PYTHON=sys.executable)
        installed = self._skills_add("0.1.0")
        self.node(installed / "bin" / "dnfmodel.cjs", "where", env=env)
        r = self.node(SKILL / "bin" / "dnfmodel.cjs", "rollback", "--agent", "codex", ok=False, env=env)
        self.assertEqual(r.returncode, 3)
        self.assertIn("只有在这台电脑上运行过的版本才有备份", r.stderr)


# ---------------------------------------------------------------- npm package


@unittest.skipUnless(HAS_NPM, "npm not installed")
class PackageListTests(unittest.TestCase):
    @unittest.skipUnless(GIT, "Git not installed (dependency missing, not a failure)")
    def test_hand_written_list_matches_git(self):
        inside = subprocess.run([GIT, "rev-parse", "--is-inside-work-tree"], env=os.environ.copy(), cwd=ROOT, capture_output=True, text=True)
        if inside.returncode or inside.stdout.strip() != "true":
            self.skipTest("not a git checkout")
        r = subprocess.run([GIT, "ls-files", "-z", "skills/dnfmodel"], env=os.environ.copy(), cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        generated = set(builder.planned())
        tracked = [p[len("skills/dnfmodel/"):] for p in r.stdout.split("\0") if p]
        for rel in tracked:
            self.assertTrue(rel in generated or builder.hand_written(rel), f"{rel} is tracked but not expected in the package")
        expected = {n.removeprefix("skills/dnfmodel/") for n in builder.package_files() if n.startswith("skills/dnfmodel/")}
        self.assertEqual(sorted(expected - set(tracked)), [], "in the package, but not in git: npx skills add would not have it")
        self.assertEqual(sorted(set(tracked) - expected), [], "in git, but not in the package")

    def test_clean_tree_packs_exactly_the_expected_files(self):
        r = npm("pack", "--dry-run", "--json", cwd=ROOT, env=PACK_ENV)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        self.assertIn("发行清单核对通过", r.stderr)
        self.assertEqual(pack_listing(r.stdout), builder.package_files())

    def _source_copy(self, base):
        """package.json, README, the builder and exactly the sources it reads, regenerated in the copy (others may be editing)."""
        repo = base / "源码 副本"
        for rel in ("package.json", "README.md", "LICENSE", "scripts/prepack_check.cjs", "scripts/build_dnfmodel_skill.py",
                    "requirements-workbench.txt", "licenses/ExtractorSharp-LICENSE.txt"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, repo / rel)
        for name in builder.SCRIPTS:
            (repo / "scripts" / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "scripts" / name, repo / "scripts" / name)
        kit = ROOT / builder.KIT
        for name in [*builder.KIT_FILES, *(f"references/{n}.md" for n in builder.KIT_DOCS)]:
            (repo / builder.KIT / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(kit / name, repo / builder.KIT / name)
        for rel in ("SKILL.md", "agents/openai.yaml", "bin/dnfmodel.cjs"):
            (repo / "skills/dnfmodel" / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SKILL / rel, repo / "skills/dnfmodel" / rel)
        (repo / "skills/dnfmodel/references").mkdir(parents=True, exist_ok=True)
        for doc in (SKILL / "references").glob("*.md"):
            shutil.copy2(doc, repo / "skills/dnfmodel/references" / doc.name)
        shutil.copytree(SKILL / "h3", repo / "skills/dnfmodel/h3", ignore=shutil.ignore_patterns("__pycache__", *builder.H3_PLAYER))
        r = subprocess.run([sys.executable, "-X", "utf8", str(repo / "scripts/build_dnfmodel_skill.py")], capture_output=True,
                           text=True, encoding="utf-8", timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return repo

    def test_missing_build_python_is_named(self):
        env = dict(os.environ, DNFMODEL_BUILD_PYTHON=str(ROOT / "没有这个 python.exe"))
        r = npm("pack", "--dry-run", "--json", cwd=ROOT, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("不是能运行的 Python 3", r.stderr)
        self.assertNotIn("与源码不一致", r.stderr, "a missing interpreter is not a content mismatch")

    def test_crlf_checkout_passes_check_but_content_changes_do_not(self):
        """core.autocrlf=true leaves CRLF on disk: text compares with LF line endings, a changed byte still fails."""
        with tempfile.TemporaryDirectory(prefix="dnfmodel 换行 ") as temp:
            repo = self._source_copy(Path(temp))
            check = [sys.executable, "-X", "utf8", str(repo / "scripts/build_dnfmodel_skill.py"), "--check"]
            runtime = repo / "skills/dnfmodel/runtime"
            texts = [p for p in runtime.rglob("*") if p.is_file() and builder.is_text(p.name)]
            self.assertTrue(texts)
            for path in texts:
                path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
            r = subprocess.run(check, capture_output=True, text=True, encoding="utf-8", timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            target = runtime / "scripts" / "dnfmodel_cli.py"
            target.write_bytes(target.read_bytes() + b"# changed\r\n")
            r = subprocess.run(check, capture_output=True, text=True, encoding="utf-8", timeout=300)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("runtime/scripts/dnfmodel_cli.py", r.stdout)

    def test_canary_files_are_refused(self):
        with tempfile.TemporaryDirectory(prefix="dnfmodel 探针 ") as temp:
            base = Path(temp)
            repo = self._source_copy(base)
            env = dict(os.environ, DNFMODEL_BUILD_PYTHON=sys.executable)
            clean = npm("pack", "--dry-run", "--json", cwd=repo, env=env)
            self.assertEqual(clean.returncode, 0, clean.stderr[-3000:])
            skill = repo / "skills" / "dnfmodel"
            canaries = {
                "qa-local-settings.json": '{"game": "C:/fake"}',
                "qa-not-for-release.npk": "NeoplePack_Bill fake",
                "references/notes.npk": "fake",
                "runtime/scripts/dnf.json": '{"path": "fake"}',
                "runtime/extra_helper.py": "print('not generated')\n",
                "h3/配置.json": "{}",
                "h3/引擎/额外/视频.py": "",
                "h3/引擎/模型.safetensors.part": "",
                "h3/手册/99_笔记.md": "放在 E:/games/dnf 里\n",
                "references/note.md": "问 someone@example.com\n",
            }
            out = base / "out"
            out.mkdir()
            for rel, text in canaries.items():
                (skill / rel).parent.mkdir(exist_ok=True)
                (skill / rel).write_text(text, "utf-8")
            r = npm("pack", "--json", "--pack-destination", str(out), cwd=repo, env=env)
            self.assertNotEqual(r.returncode, 0, r.stdout[-2000:])
            for rel in canaries:
                self.assertIn(rel, r.stderr, "each one is refused, and named")
            self.assertFalse(list(out.glob("*.tgz")))
            for rel in canaries:
                (skill / rel).unlink()
            # Without prepack, the tightened "files" list alone keeps stray files at the skill root out of the package.
            for rel in ("qa-local-settings.json", "qa-not-for-release.npk"):
                (skill / rel).write_text(canaries[rel], "utf-8")
            r = npm("pack", "--dry-run", "--json", "--ignore-scripts", cwd=repo, env=env)
            listed = pack_listing(r.stdout)
            self.assertFalse([n for n in listed if "qa-" in n], listed)


# ---------------------------------------------------------------- installed copy, end to end


@unittest.skipUnless(GAME and NODE and HAS_NPM, "needs the DNF client, Node.js and npm")
class PackagedProject(unittest.TestCase):
    """npm pack → install into a fake profile → from the installed copy only: import the finished Rangiku project, export,
    stop the server, cold-start the review, switch weapons, post an issue, export again."""

    @classmethod
    def setUpClass(cls):
        if not (ROOT / "design" / "rangiku_fslayer_v04" / "patch.json").exists():
            raise unittest.SkipTest("Rangiku reference project not in this checkout")
        cls.temp = tempfile.TemporaryDirectory(prefix="dnfmodel 安装包 验收 ", ignore_cleanup_errors=True)
        cls.base = Path(cls.temp.name)
        cls.ports = set()
        home = cls.base / "玩家 甲"
        for sub in ("AppData/Roaming", "AppData/Local", "Desktop/我的 补丁"):
            (home / sub).mkdir(parents=True, exist_ok=True)
        cls.home = home
        cls.desk = home / "Desktop" / "我的 补丁"
        keep = ("SYSTEMROOT", "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
                "OS", "SYSTEMDRIVE", "PROGRAMDATA", "ProgramFiles", "ProgramFiles(x86)", "CommonProgramFiles", "HTTP_PROXY", "HTTPS_PROXY",
                "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
        cls.env = {k: v for k, v in os.environ.items() if k in keep}
        # Node and the system folders only: no developer Python, Git or uv on PATH. The launcher gets a bare base Python.
        cls.env.update(PATH=os.pathsep.join([str(Path(NODE).parent), os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32")]),
                       USERPROFILE=str(home), HOME=str(home), APPDATA=str(home / "AppData/Roaming"),
                       LOCALAPPDATA=str(home / "AppData/Local"), DNFMODEL_HOME=str(cls.base / "玩家 工作区"),
                       DNF_IMAGEPACKS2=str(GAME), DNFMODEL_BASE_PYTHON=sys._base_executable, PYTHONUTF8="1",
                       npm_config_cache=str(cls.base / "npm cache"), npm_config_update_notifier="false")

    @classmethod
    def tearDownClass(cls):
        for port in cls.ports:
            kill_server(port)
        time.sleep(1)
        cls.temp.cleanup()

    def installed(self, *args, ok=True, timeout=3600):
        launcher = self.home / ".agents" / "skills" / "dnfmodel" / "bin" / "dnfmodel.cjs"
        r = subprocess.run([NODE, str(launcher), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=self.env, cwd=self.desk, timeout=timeout)
        if ok and r.returncode:
            self.fail(f"{args} -> {r.returncode}\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
        return r

    def js(self, *args):
        return json.loads(self.installed(*args, "--json").stdout)

    def api(self, url, payload=None):
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
        with urllib.request.urlopen(request, timeout=900) as r:
            return r.status, r.read(), r.headers.get("Content-Type", "")

    def test_packaged_review_survives_export_and_restart(self):
        # 1. The real tarball, through prepack.
        dist = self.base / "dist"
        dist.mkdir()
        r = npm("pack", "--json", "--pack-destination", str(dist), cwd=ROOT, env=PACK_ENV)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        tgz = next(dist.glob("dnfmodel-*.tgz"))
        self.__class__.tgz = tgz
        unpacked = self.base / "npx 缓存"
        with tarfile.open(tgz) as archive:
            archive.extractall(unpacked, filter="data")
        r = subprocess.run([NODE, str(unpacked / "package/skills/dnfmodel/bin/dnfmodel.cjs"), "setup", "--agent", "codex", "--no-python"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=self.desk, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr)
        shutil.rmtree(unpacked)  # from here on only the installed copy exists
        installed = self.home / ".agents" / "skills" / "dnfmodel"
        self.assertTrue((installed / "runtime" / "scripts" / "dnf_img.py").exists())

        # 2. Cold start: Python and dependencies are prepared now; stdout is still pure JSON.
        first = self.installed("projects", "--json")
        self.assertEqual(json.loads(first.stdout), [], first.stdout[-2000:])

        # 3. The finished Rangiku project, read only from the developer checkout, then a full export with growtype entries.
        self.installed("import", str(ROOT), "--project", "rangiku", "--no-builds")
        status = self.js("status", "乱菊")
        design = status["design"]
        export = self.js("export", "rangiku", "--label", "安装包验收")
        npk = Path(export["folder"]) / export["npk"]
        self.assertTrue(npk.exists())
        sys.path.insert(0, str(installed / "runtime" / "scripts"))
        from dnf_resources import read_npk
        paths = [e["path"] for e in read_npk(npk)]
        self.assertTrue(any("/growtype/" in p for p in paths), "the export carries growtype entries")

        # 4. Review after export, stop everything, cold start again.
        v1 = self.js("workbench", "rangiku", "--no-browser", "--verify")
        port = urllib.parse.urlparse(v1["url"]).port
        self.ports.add(port)
        self.assertTrue(v1["verify"]["ready"], v1)
        self.assertTrue(kill_server(port))
        self.assertIsNone(listening_pid(port))
        cold = self.installed("workbench", "rangiku", "--no-browser", "--verify", "--json")
        v2 = json.loads(cold.stdout)
        port = urllib.parse.urlparse(v2["url"]).port
        self.ports.add(port)
        self.assertEqual(cold.returncode, 0, cold.stdout)
        self.assertTrue(v2["verify"]["reachable"] and v2["verify"]["ready"], v2)
        self.assertEqual(v2["verify"]["problems"], [])
        worker_log = self.env["DNFMODEL_HOME"] + f"/design/{design}/workbench/worker.log"
        self.assertNotIn("ModuleNotFoundError", Path(worker_log).read_text("utf-8", errors="replace"))

        # 5. The page's own calls: state with the character and the growtype add-ons, weapon switch, an issue.
        base = v2["url"].rstrip("/")
        _, body, _ = self.api(f"{base}/api/p/{design}/state")
        state = json.loads(body)
        assets = {a["id"]: a for a in state["assets"]}
        self.assertIn("character", assets)
        self.assertIn("growtype", assets)
        self.assertTrue(assets["growtype"]["units"])
        self.assertFalse([a["error"] for a in state["assets"] if a.get("error")])
        character = assets["character"]
        unit = character["units"][0]
        options = [o["id"] for o in character.get("weapon_options") or []] or ["1"]
        self.assertGreaterEqual(len(options), 2, "the review offers more than one weapon")
        frames = set()
        for weapon in options[:3]:
            query = urllib.parse.urlencode(dict(asset="character", unit=unit["id"], side="new", k=0, weapon=weapon, v=unit["version"]))
            status_code, frame, kind = self.api(f"{base}/api/p/{design}/frame?{query}")
            self.assertEqual((status_code, kind), (200, "image/webp"))
            frames.add(frame)
        self.assertGreater(len(frames), 1, "switching the weapon changes the picture")
        growtype = assets["growtype"]["units"][0]
        query = urllib.parse.urlencode(dict(asset="growtype", unit=growtype["id"], side="new", k=0, weapon="0", v=growtype["version"]))
        self.assertEqual(self.api(f"{base}/api/p/{design}/frame?{query}")[0], 200)
        event = dict(op="open", asset="character", unit=unit["id"], frames=unit["frames"][:1],
                     marks=[dict(frame=unit["frames"][0], x=250, y=300, r=12)], note="安装包验收：刀柄位置")
        _, body, _ = self.api(f"{base}/api/p/{design}/event", event)
        issue = json.loads(body)["event"]["issue"]
        listed = self.js("issues", "rangiku")
        self.assertIn(issue, [i["issue"] for i in (listed if isinstance(listed, list) else listed.get("issues", []))])

        # 6. The dev-only video step explains itself instead of a traceback.
        video = self.installed("patch", design, "video-gen", ok=False)
        self.assertNotEqual(video.returncode, 0)
        self.assertIn("安装版 dnfmodel 不带这些工具", video.stderr)
        self.assertNotIn("Traceback", video.stderr)

        # 7. Export again with the server running.
        again = self.js("export", "rangiku", "--label", "安装包验收 第二次")
        self.assertTrue((Path(again["folder"]) / again["npk"]).exists())
        self.assertNotEqual(again["folder"], export["folder"])
        print(json.dumps(dict(tgz=tgz.name, entries=len(paths), growtype_entries=sum("/growtype/" in p for p in paths),
                              first_verify=v1["verify"], cold_verify=v2["verify"], assets={k: len(a["units"]) for k, a in assets.items()},
                              weapons=options[:3], issue=issue, exports=[export["folder"], again["folder"]]), ensure_ascii=False),
              file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
