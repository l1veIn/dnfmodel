"""Regressions for the final smoke run from the installed package (output/night-2026-12-18/agents/final-smoke.md).

L4: the exported validation.json kept absolute paths (workspace with the Windows user name, game folder) although export
    scrubs shared text files: the scrub matched JSON-escaped paths only in their ASCII-escaped form (\\uXXXX), while
    validation.json is written with real UTF-8 characters, so any folder with Chinese in its name stayed in the file.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

PROBE = r"""
import json, sys
from pathlib import Path
from dnfmodel import export
work = Path(sys.argv[1])
game = Path(sys.argv[2])
import dnf_paths
dnf_paths.resolve_game = lambda *a, **k: game / "ImagePacks2"
text = json.dumps(dict(package=str(work / "output" / "x_v01" / "A.NPK"),
                       source_packages=[dict(path=str(game / "ImagePacks2" / "a.NPK"))]), ensure_ascii=False, indent=2)
print(json.dumps(export._scrub(text), ensure_ascii=True))
"""


class ScrubKeepsNoLocalFolders(unittest.TestCase):
    def test_validation_json_with_chinese_folders_is_scrubbed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "玩家 小终" / "DNFModel"
            work.mkdir(parents=True)
            game = Path(tmp) / "地下城与勇士：创新世纪"
            (game / "ImagePacks2").mkdir(parents=True)
            run_env = dict(os.environ, DNFMODEL_HOME=str(work), DNFMODEL_STATE=str(Path(tmp) / "state"),
                           PYTHONPATH=os.pathsep.join([str(ROOT / "scripts"), str(ROOT / ".claude/skills/dnf-character-patch/scripts")]),
                           PYTHONIOENCODING="utf-8")
            out = subprocess.run([sys.executable, "-X", "utf8", "-c", PROBE, str(work), str(game)], env=run_env,
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stderr)
            scrubbed = json.loads(out.stdout.strip().splitlines()[-1])
            self.assertNotIn("玩家 小终", scrubbed)
            self.assertNotIn("地下城与勇士", scrubbed)
            self.assertIn("<工作区>", scrubbed)
            self.assertIn("<游戏目录>", scrubbed)
            json.loads(scrubbed)  # still valid JSON


if __name__ == "__main__":
    unittest.main()


# L1: repair prepare handed patch.json's "TODO one paragraph…" placeholder straight to the image model, without a word.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel_flow import Base  # noqa: E402


class RepairPromptWithoutIdentity(Base):
    def test_todo_identity_is_not_sent_to_the_model_and_is_flagged(self):
        design, _ = self.project(drawn=list(range(0, 12)))
        patch_path = self.work / "design" / design / "patch.json"
        data = json.loads(patch_path.read_text("utf-8"))
        data.setdefault("character", {})["identity"] = "TODO one paragraph: hair, face, costume, colors."
        patch_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        job = self.json_cli("repair", "prepare", "flowchar", "--frame", "10", "--part", "手")
        prompt = (self.work / job["folder"] / "prompt.md").read_text("utf-8")
        self.assertNotIn("TODO", prompt)
        self.assertTrue(any("角色外观" in w for w in job["warnings"]), job["warnings"])
