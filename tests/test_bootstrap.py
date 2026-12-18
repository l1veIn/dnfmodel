"""Standalone launcher regressions. No installed game, external network or browser required."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/workbench"))
import bootstrap
import open_workbench as launcher
import dnf_paths


class StartupTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="工作台 测试 ")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.enterContext(patch.dict(os.environ, DNF_WORKBENCH_OFFLINE="0"))
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_fresh_setup_installs_to_project_python(self):
        with patch.object(bootstrap, "usable", side_effect=[False, False, True]), \
                patch.object(subprocess, "run") as run:
            py = bootstrap.prepare(self.root)
        self.assertEqual(py, bootstrap.interpreter(self.root / ".venv"))
        create, install = [c.args[0] for c in run.call_args_list]
        self.assertEqual(create[-2:], ["venv", str(self.root / ".venv")])
        self.assertEqual(install[0], str(py))
        self.assertIn("--require-virtualenv", install)
        self.assertIn("--only-binary=:all:", install)

    def test_broken_preexisting_venv_is_not_modified(self):
        old = self.root / ".venv"
        old.mkdir()
        (old / "myfile").write_bytes(b"preserve")
        with patch.object(bootstrap, "usable", side_effect=[False, False, True]), \
                patch.object(subprocess, "run") as run:
            py = bootstrap.prepare(self.root)
        self.assertEqual(py, bootstrap.interpreter(self.root / ".local/workbench-venv"))
        self.assertEqual([f.name for f in old.iterdir()], ["myfile"])
        self.assertEqual(run.call_args_list[0].args[0][-1], str(self.root / ".local/workbench-venv"))

    def test_offline_uses_existing_environment_or_fails_without_changes(self):
        with patch.dict(os.environ, DNF_WORKBENCH_OFFLINE="1"), \
                patch.object(bootstrap, "usable", side_effect=[True, False, False]), \
                patch.object(subprocess, "run") as run:
            self.assertEqual(bootstrap.prepare(self.root), bootstrap.interpreter(self.root / ".venv"))
            with self.assertRaisesRegex(RuntimeError, "DNF_WORKBENCH_OFFLINE"):
                bootstrap.prepare(self.root)
            run.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_check_and_start_without_game(self):
        with patch.object(dnf_paths, "GAME", None), \
                patch.object(bootstrap, "prepare", return_value=sys.executable), \
                patch.object(subprocess, "call", return_value=0) as start:
            self.assertEqual(bootstrap.main(["--check"]), 2)
            start.assert_not_called()
            self.assertEqual(bootstrap.main(["--no-browser"]), 0)
            self.assertIn("--no-browser", start.call_args.args[0])

    def test_explicit_invalid_game_is_rejected_before_setup(self):
        with patch.object(bootstrap, "prepare") as prepare, patch.object(subprocess, "call") as start:
            self.assertEqual(bootstrap.main(["--game", str(self.root / "不存在")]), 2)
            prepare.assert_not_called()
            start.assert_not_called()

    def test_mismatched_server_is_not_reused_even_if_http_200(self):
        ident = launcher.instance_id()
        with patch.object(launcher, "ROOT", self.root):
            other = launcher.instance_id()
        with patch.object(dnf_paths, "GAME", self.root):
            self.assertNotEqual(launcher.instance_id(), ident)
        with patch.object(launcher, "HTTPConnection") as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = 200
            reply.read.side_effect = [
                b'<a id="navAni">',
                json.dumps(dict(app="dnf-workbench", instance=other, **launcher.identity())).encode(),
                # this workspace, but started before servers reported their version (install.md D1): not reused
                json.dumps(dict(app="dnf-workbench", instance=ident)).encode(),
                json.dumps(dict(app="dnf-workbench", instance=ident, version=launcher.identity()["version"], build="0" * 16)).encode(),
                json.dumps(dict(app="dnf-workbench", instance=ident, pid=1, **launcher.identity())).encode(),
            ]
            self.assertFalse(launcher.ready(8800))
            self.assertFalse(launcher.ready(8800))
            self.assertFalse(launcher.ready(8800))
            self.assertFalse(launcher.ready(8800))
            self.assertTrue(launcher.ready(8800))

    def test_port_conflict_and_persisted_hint(self):
        with socket.socket() as occupied:
            occupied.bind((launcher.HOST, 0))
            occupied.listen()
            port = occupied.getsockname()[1]
            with patch.object(launcher, "PORT", port), patch.object(launcher, "ROOT", self.root), \
                    patch.object(launcher, "ready", side_effect=[False, True]) as ready, \
                    patch.object(launcher, "start_server") as start:
                second = launcher.find_or_start()
                self.assertNotEqual(port, second)
                self.assertEqual(launcher.find_or_start(), second)
                start.assert_called_once_with(second)
                ready.assert_called_with(second)

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_offline_empty_path_and_corrupt_cached_uv(self):
        app = "打开补丁工作台.cmd"
        for rel in [app, "scripts/workbench/get_uv.ps1"]:
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, self.root / rel)
        env = dict(os.environ, PATH="", DNF_WORKBENCH_OFFLINE="1")
        # An explicit .\ path: with NoDefaultCurrentDirectoryInExePath set (as agent shells do), cmd.exe does not look in the
        # current folder, so a bare name with an empty PATH is "not recognized" before the launcher even runs.
        cmd = [os.environ["COMSPEC"], "/d", "/c", ".\\" + app, "--check"]
        fail = subprocess.run(cmd, cwd=self.root, env=env, timeout=15, capture_output=True)
        self.assertEqual(fail.returncode, 3)
        self.assertFalse((self.root / ".local").exists())
        bad = self.root / ".local/uv-0.12.0/uv.exe"
        bad.parent.mkdir(parents=True)
        bad.write_bytes(b"bad")
        fail = subprocess.run(cmd, cwd=self.root, env=env, timeout=15, capture_output=True)
        self.assertEqual(fail.returncode, 3)
        self.assertIn(b"SHA-256 mismatch", fail.stderr)
        self.assertEqual(bad.read_bytes(), b"bad")


if __name__ == "__main__":
    unittest.main()
