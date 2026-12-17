"""Isolated tests of the portable game directory selector, with tiny synthetic NPKs."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dnf_paths as paths


SKIN = "sprite_character_swordman_atequipment_avatar_skin.NPK"
HEADER = b"NeoplePack_Bill\0" + (1).to_bytes(4, "little") + bytes(264)


def client(directory):
    folder = directory / "ImagePacks2"
    folder.mkdir(parents=True)
    (folder / SKIN).write_bytes(HEADER)
    return folder


class PathTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="路径 test "))).resolve()
        self.first, self.second = self.root / "C", self.root / "D"
        self.config = self.root / "工作台/.local/dnf.json"
        self.enterContext(patch.dict(os.environ))
        os.environ.pop(paths.ENV, None)
        self.enterContext(patch.object(paths, "CONFIG", self.config))
        self.enterContext(patch.object(paths, "_drive_roots", return_value=(self.first, self.second)))

    def test_unique_default_no_writes(self):
        folder = client(self.second / "WeGameApps/地下城与勇士：创新世纪")
        self.assertEqual(paths.discover_games(), [folder])
        self.assertEqual(paths.resolve_game(), folder)
        self.assertEqual(paths.resolve_game(folder.parent.parent), folder)
        self.assertFalse(self.config.exists())
        self.assertEqual(list(folder.iterdir()), [folder / SKIN])

    def test_bad_override_names_the_saved_and_found_clients(self):
        saved = client(self.root / "自选位置/地下城与勇士")
        found = client(self.second / "WeGameApps/地下城与勇士：创新世纪")
        paths.configure_game(saved.parent)
        os.environ[paths.ENV] = str(self.root / "不存在" / "ImagePacks2")
        with self.assertRaises(paths.GamePathError) as caught:
            paths.resolve_game()  # an invalid override still never redirects silently
        text = str(caught.exception)
        self.assertIn(str(saved), text)
        self.assertIn(str(found), text)
        self.assertIn("不用让玩家重新发路径", text)
        self.assertEqual(set(map(Path, caught.exception.candidates)), {saved, found})
        os.environ.pop(paths.ENV)
        self.assertEqual(paths.resolve_game(), saved)

    def test_custom_wegame_name_and_executable(self):
        folder = client(self.second / "WeGame/WeGameApps/自定义名称")
        (folder.parent / "DNF.exe").touch()
        (folder.parent / "wrong.txt").touch()
        self.assertEqual(paths.resolve_game(), folder)
        self.assertEqual(paths.resolve_game(folder.parent / "DNF.exe"), folder)
        with self.assertRaises(paths.GamePathError):
            paths.resolve_game(folder.parent / "wrong.txt")
        with self.assertRaises(paths.GamePathError):
            paths.configure_game(None)
        self.assertFalse(self.config.exists())

    def test_custom_root_and_manual_reset(self):
        folder = client(self.first / "自定义目录/游戏安装/My game")
        with self.assertRaisesRegex(paths.GamePathError, "ImagePacks2"):
            paths.resolve_game()
        self.assertEqual(paths.configure_game(f'"{folder.parent}"'), folder)
        self.assertEqual(paths.resolve_game(), folder)
        self.assertEqual(paths.resolve_game(folder), folder)
        self.assertEqual(json.loads(self.config.read_text("utf-8")), {"imagepacks2": str(folder)})
        paths.clear_game_config()
        paths.clear_game_config()
        self.assertFalse(self.config.exists())
        self.assertTrue((folder / SKIN).exists())

    def test_two_clients_require_choice(self):
        a = client(self.first / "DNF")
        b = client(self.second / "WeGameApps/地下城与勇士")
        with self.assertRaises(paths.GamePathError) as error:
            paths.resolve_game()
        self.assertEqual(error.exception.candidates, (a, b))
        self.assertFalse(self.config.exists())
        paths.configure_game(b)
        self.assertEqual(paths.resolve_game(), b)
        os.environ[paths.ENV] = str(a.parent)
        self.assertEqual(paths.resolve_game(), a)
        self.assertEqual(paths.resolve_game(b), b)

    def test_explicit_error_never_silently_falls_back(self):
        a = client(self.first / "DNF")
        b = client(self.second / "非默认安装")
        paths.configure_game(b)
        with self.assertRaises(paths.GamePathError):
            paths.configure_game(self.second / "没有此目录")
        self.assertEqual(paths.resolve_game(), b)
        for invalid in ["", "  ", str(b / "错误文件夹")]:
            os.environ[paths.ENV] = invalid
            with self.assertRaisesRegex(paths.GamePathError, paths.ENV):
                paths.resolve_game()
        os.environ.pop(paths.ENV)
        (b / SKIN).unlink()
        with self.assertRaisesRegex(paths.GamePathError, "已保存"):
            paths.resolve_game()
        self.assertEqual(paths.discover_games(), [a])

    def test_broken_config_can_be_replaced(self):
        folder = client(self.first / "DNF")
        self.config.parent.mkdir(parents=True)
        for broken in ["{", "null", "{}", '{"imagepacks2": false}']:
            self.config.write_text(broken, "utf-8")
            with self.assertRaises(paths.GamePathError):
                paths.resolve_game()
        self.assertEqual(paths.configure_game(folder), folder)
        self.assertEqual(paths.resolve_game(), folder)

    def test_reject_partial_or_patch_only(self):
        folder = self.first / "DNF/ImagePacks2"
        folder.mkdir(parents=True)
        (folder / "A_Patch.NPK").write_bytes(HEADER)
        for invalid in [b"", b"not an archive", HEADER[:20], b"\0" * len(HEADER)]:
            (folder / SKIN).write_bytes(invalid)
            self.assertFalse(paths.is_game_dir(folder))
            self.assertEqual(paths.discover_games(), [])
        (folder / "sprite_character_mage_equipment_avatar_skin.NPK").write_bytes(HEADER)
        self.assertTrue(paths.is_game_dir(folder))

    def test_cli_is_standalone_and_persists_only_in_workspace(self):
        script = self.config.parents[1] / "scripts/dnf_paths.py"
        script.parent.mkdir(parents=True)
        shutil.copyfile(paths.__file__, script)
        folder = client(self.second / "随意目录 空格")

        def invoke(*args, code=0):
            result = subprocess.run([sys.executable, "-I", "-S", str(script), *map(str, args), "--json"],
                                    cwd=self.root, capture_output=True, encoding="utf-8", timeout=10)
            self.assertEqual(result.returncode, code, result.stderr)
            return json.loads(result.stdout)

        self.assertEqual(invoke("--set", folder.parent)["path"], str(folder))
        self.assertTrue(self.config.exists())
        self.assertFalse(invoke("--set", self.first / "错误", code=2)["ok"])
        self.assertEqual(invoke("--check")["path"], str(folder))
        self.assertTrue(invoke("--clear")["ok"])
        self.assertFalse(self.config.exists())


if __name__ == "__main__":
    unittest.main()
