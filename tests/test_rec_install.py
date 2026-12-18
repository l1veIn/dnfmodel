"""Install and first launch as the recording shows them (output/录制-女格斗-df03b8c/agents/install.md).

- The candidate version is 0.3.2, and an install over a different build with the same version number replaces it.
- "Skill installed" and "game resources ready" are separate outcomes: without a client the last words never say
  环境就绪 / 可以开始了, they say what the agent has to ask the player; several clients are listed.

No game, network or paid service is needed: client discovery runs on fake drive roots in a temporary folder.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "dnfmodel"
NODE = shutil.which("node")
HEADER = b"NeoplePack_Bill\0" + (1).to_bytes(4, "little") + bytes(264)

# dnfmodel setup with the drive enumeration replaced by FAKE_ROOTS; everything else is the shipped code.
DRIVER = textwrap.dedent("""
    import os, sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import dnf_paths
    dnf_paths._drive_roots = lambda: iter([Path(p) for p in os.environ["FAKE_ROOTS"].split(";") if p])
    from dnfmodel.cli import main
    raise SystemExit(main(sys.argv[2:]))
""")


class VersionTests(unittest.TestCase):
    def test_candidate_version(self):
        self.assertEqual(json.loads((ROOT / "package.json").read_text("utf-8"))["version"], "0.3.2")


class SetupOutcomeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dnfmodel 安装 ", ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.drives = self.base / "假盘"
        self.drives.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in ("DNF_IMAGEPACKS2", "PATCH_ID", "PYTHONPATH")}
        self.env.update(DNFMODEL_HOME=str(self.base / "玩家 工作区"), DNFMODEL_STATE=str(self.base / "state"), PYTHONUTF8="1",
                        FAKE_ROOTS=str(self.drives), DNFMODEL_INSTALLED_AGENTS="codex")

    def client(self, name):
        folder = self.drives / "WeGameApps" / name / "ImagePacks2"
        folder.mkdir(parents=True)
        (folder / "sprite_character_fighter_atequipment_avatar_skin.NPK").write_bytes(HEADER)
        return folder

    def setup_cmd(self, *args):
        return subprocess.run([sys.executable, "-X", "utf8", "-c", DRIVER, str(ROOT / "scripts"), "setup", *args],
                              capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=self.base, timeout=300)

    def last_line(self, r):
        return [line for line in r.stdout.splitlines() if line.strip()][-1]

    def test_no_client_is_not_ready(self):
        r = self.setup_cmd()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("环境就绪", r.stdout)
        self.assertNotIn("可以开始了", r.stdout)
        last = self.last_line(r)
        self.assertIn("Skill 已装好", last)
        self.assertIn("游戏安装目录", last)  # the sentence the agent relays to the player

    def test_several_clients_are_listed(self):
        a, b = self.client("地下城与勇士 甲"), self.client("地下城与勇士 乙")
        r = self.setup_cmd()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("可以开始了", r.stdout)
        tail = r.stdout[r.stdout.rindex("Skill 已装好"):]
        self.assertIn(str(a.resolve()), tail)
        self.assertIn(str(b.resolve()), tail)

    def test_one_client_is_ready(self):
        self.client("地下城与勇士：创新世纪")
        r = self.setup_cmd()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        last = self.last_line(r)
        self.assertIn("可以开始了", last)
        self.assertIn("$dnfmodel", last)

    def test_json_keeps_the_two_outcomes_apart(self):
        r = self.setup_cmd("--json")
        data = json.loads(r.stdout)
        self.assertTrue(data["skill_installed"])
        self.assertFalse(data["ready"])
        self.assertEqual(data["next"]["kind"], "ask_game_dir")


@unittest.skipUnless(NODE, "node not installed")
class SameVersionTests(unittest.TestCase):
    """Two builds that carry the same version number: the newer one must not be skipped as "already installed"."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dnfmodel 同版本 ", ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "玩家 乙"
        self.home.mkdir()
        self.state = self.base / "state"
        self.env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "PYTHONPATH", "PATCH_ID")}
        self.env.update(USERPROFILE=str(self.home), HOME=str(self.home), DNFMODEL_STATE=str(self.state),
                        DNFMODEL_HOME=str(self.base / "工作区"), DNFMODEL_PYTHON=sys.executable, PYTHONUTF8="1")
        self.installed = self.home / ".agents" / "skills" / "dnfmodel"

    def build(self, name, note):
        copy = self.base / name
        shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (copy / "runtime" / "VERSION").write_text("0.3.1\n", "utf-8")
        with (copy / "SKILL.md").open("a", encoding="utf-8") as f:
            f.write(f"\n<!-- build {note} -->\n")
        return copy

    def setup_from(self, copy):
        r = subprocess.run([NODE, str(copy / "bin" / "dnfmodel.cjs"), "setup", "--agent", "codex", "--no-python"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=self.base, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_different_build_same_version_is_replaced_and_backed_up(self):
        old, new = self.build("构建 旧", "old"), self.build("构建 新", "new")
        self.setup_from(old)
        self.assertIn("build old", (self.installed / "SKILL.md").read_text("utf-8"))
        r = self.setup_from(new)
        self.assertIn("build new", (self.installed / "SKILL.md").read_text("utf-8"), r.stderr)
        self.assertNotIn("已是", r.stderr)
        backups = list((self.state / "skill-backups").iterdir())
        self.assertTrue(any("build old" in (b / "SKILL.md").read_text("utf-8") for b in backups), backups)
        # The same build again is a no-op.
        again = self.setup_from(new)
        self.assertIn("已是 0.3.1", again.stderr)

    def test_rebuilds_of_one_version_do_not_push_out_older_versions(self):
        older = self.build("构建 早", "early")
        (older / "runtime" / "VERSION").write_text("0.3.0\n", "utf-8")
        self.setup_from(older)
        for i in range(4):
            self.setup_from(self.build(f"构建 {i}", f"rebuild {i}"))
        versions = [b.name.split("-")[1] for b in (self.state / "skill-backups").iterdir()]
        self.assertIn("0.3.0", versions)
        self.assertLessEqual(versions.count("0.3.1"), 2, versions)

    def test_rollback_reaches_the_other_build_of_the_same_version(self):
        old, new = self.build("构建 旧", "old"), self.build("构建 新", "new")
        self.setup_from(old)
        self.setup_from(new)
        r = subprocess.run([NODE, str(new / "bin" / "dnfmodel.cjs"), "rollback", "--agent", "codex"],
                           capture_output=True, text=True, encoding="utf-8", env=self.env, cwd=self.base, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("build old", (self.installed / "SKILL.md").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
