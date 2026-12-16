"""Exercise the standalone packager without a vendor checkout or local project data."""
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import package_starter as package


class StarterTests(unittest.TestCase):
    @unittest.skipUnless((ROOT / ".git").exists() and shutil.which("git"), "Git checkout only")
    def test_no_dependency_on_ignored_files(self):
        sources = [*package.SOURCES, "scripts/package_starter.py"]
        files = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *sources],
            # Windows can drop empty GIT_CONFIG_VALUE_* entries after a mocked
            # environment is restored. Pass Python's complete mapping to Git.
            cwd=ROOT, env=os.environ.copy(),
        ).decode("utf-8").split("\0")
        self.assertEqual(set(sources).difference(files), set())

    def test_build_after_copying_only_public_sources(self):
        with tempfile.TemporaryDirectory(prefix="空白 工作台 ") as tmp:
            root = Path(tmp)
            for name in [*package.SOURCES, "scripts/package_starter.py"]:
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                # Simulate a download using LF line endings.
                dest.write_bytes((ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
            self.assertFalse((root / "tools").exists())
            (root / "scripts/workbench/local_only.py").write_text("private = True", "utf-8")
            script = root / "scripts/package_starter.py"
            command = [sys.executable, "-B", "-I", "-X", "utf8", str(script)]
            subprocess.run(command, cwd=root, check=True, capture_output=True)
            target = root / "output/DNF-Workbench-Starter.zip"
            with zipfile.ZipFile(target) as bundle:
                def read(name):
                    return bundle.read(package.BASE + name)

                self.assertIsNone(bundle.testzip())
                self.assertFalse(any("local_only" in n for n in bundle.namelist()))
                self.assertEqual(json.loads(read("design/projects.json")), {"projects": []})
                self.assertNotIn(b"\n", read("打开补丁工作台.cmd").replace(b"\r\n", b""))
                self.assertTrue(read("scripts/workbench/get_uv.ps1").startswith(b"\xef\xbb\xbf"))
                self.assertEqual(read("新手先看.txt"), b"\xef\xbb\xbf" + read("README.md"))
                # MIT notice in d-mod/ExtractorSharp, commit 433a8fddd85dea669623a1de905c2dec536b9ec5.
                notice = read("tools/vendor/ExtractorSharp/LICENSE").replace(b"\r\n", b"\n")
                self.assertEqual(hashlib.sha256(notice).hexdigest(),
                                 "72f91a1f9814b16d4f5c3bb9c9164a678e65408756a29c661eb1081daf809ba9")
            # An incomplete download must not overwrite the last good release.
            previous = target.read_bytes()
            (root / package.LICENSE_SOURCE).unlink()
            failure = subprocess.run(command, cwd=root, capture_output=True)
            self.assertNotEqual(failure.returncode, 0)
            self.assertIn(package.LICENSE_SOURCE.encode(), failure.stderr)
            self.assertEqual(previous, target.read_bytes())


if __name__ == "__main__":
    unittest.main()
