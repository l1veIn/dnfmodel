"""Scenario tests against the installed DNF client. Skipped when no client is configured.

They create real projects from the client's resources in a temporary workspace (Chinese path with spaces), but the
character frames are PLACEHOLDERS (tests/placeholder_frames.py): flat magenta silhouettes of the original. Passing
these tests proves the pipeline (resources, world coordinates, grip-check, workbench, issues, NPK build and readback,
export, legacy import). It says nothing about drawing quality and nothing about in-game behaviour.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "dnfmodel_cli.py"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

try:
    from dnf_paths import resolve_game
    GAME = resolve_game()
except Exception:  # noqa: BLE001 - any failure means "no usable client here"
    GAME = None

import placeholder_frames  # noqa: E402


@unittest.skipUnless(GAME, "no DNF client on this machine")
class GameScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="dnfmodel 场景 ")
        cls.base = Path(cls.temp.name)
        cls.work = cls.base / "玩家 工作区"
        cls.env = {k: v for k, v in os.environ.items() if k not in ("DNFMODEL_HOME", "PATCH_ID", "DNF_IMAGEPACKS2")}
        cls.env.update(DNFMODEL_HOME=str(cls.work), DNFMODEL_STATE=str(cls.base / "state"), PYTHONUTF8="1",
                       DNF_IMAGEPACKS2=str(GAME))
        cls.servers = []

    @classmethod
    def tearDownClass(cls):
        for proc in cls.servers:
            # The server starts one worker per project; take the whole tree down.
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            proc.wait(10)
        time.sleep(1)
        cls.temp.cleanup()

    def cli(self, *args, ok=True):
        r = subprocess.run([sys.executable, "-X", "utf8", str(CLI), *args], capture_output=True, text=True, encoding="utf-8",
                           env=self.env, cwd=self.base, timeout=1200)
        if ok and r.returncode:
            self.fail(f"{args} -> {r.returncode}\n{r.stdout[-2000:]}\n{r.stderr[-3000:]}")
        return r

    def js(self, *args):
        return json.loads(self.cli(*args, "--json").stdout)

    def serve(self):
        """Start the workbench server directly (no browser) and return its base URL."""
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "scripts/workbench/server.py"), f"--port={port}"],
                                env=self.env, cwd=self.work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.servers.append(proc)
        url = f"http://127.0.0.1:{port}"
        for _ in range(120):
            try:
                urllib.request.urlopen(url + "/api/health", timeout=2).read()
                return url
            except OSError:
                time.sleep(0.5)
        self.fail("workbench did not start")

    def test_1_two_skeletons_pilot_grip_and_status(self):
        for pid, role, name in (("t_fighter", "女格斗家", "测试格斗"), ("t_gunner", "女枪手", "测试枪手")):
            self.cli("brief", "start", pid, "--name", name)
            self.cli("new", pid, "--role", role, "--name", name)
            data = json.loads((self.work / "design" / pid / "patch.json").read_text("utf-8"))
            slots = placeholder_frames.write(self.work, pid, "pilot")
            self.assertTrue(slots)
            self.cli("patch", pid, "grip-check")
            report = json.loads((self.work / "output" / data["out"] / "qa" / "grip").glob("*/report.json").__next__().read_text("utf-8"))
            self.assertEqual(report["frames"], len(slots))
            self.assertEqual(report["flagged"], [], "placeholders keep the original outline, so no grip should be lost")
            status = self.js("status", pid)
            self.assertEqual(status["frames"]["total"], data["frames"])
            pilot = next(m for m in status["modules"] if m["id"] == "pilot")
            self.assertEqual(pilot["status"], "done")
        frames = {p: json.loads((self.work / "design" / p / "patch.json").read_text("utf-8"))["frames"] for p in ("t_fighter", "t_gunner")}
        self.assertNotEqual(frames["t_fighter"], frames["t_gunner"], "two different skeletons")

    def test_2_workbench_issue_then_resume_in_new_process(self):
        url = self.serve()
        state = json.loads(urllib.request.urlopen(f"{url}/api/p/t_fighter/state", timeout=60).read())
        unit = next(u for a in state["assets"] if a["id"] == "character" for u in a["units"] if u.get("frames"))
        frames = unit["frames"][:2]
        body = json.dumps(dict(op="open", asset="character", unit=unit["id"], frames=frames,
                               marks=[dict(frame=frames[0], x=250, y=300, r=12)], note="测试：后手往前摆")).encode("utf-8")
        request = urllib.request.Request(f"{url}/api/p/t_fighter/event", data=body, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(request, timeout=30).read()
        product = json.loads(urllib.request.urlopen(f"{url}/api/projects/t_fighter/product", timeout=60).read())
        self.assertEqual(product["status"]["id"], "t_fighter")
        # A new process, as after closing Codex: the issue is still there, with 1-based frames for the player.
        resume = self.js("resume", "测试格斗")
        issue = resume["open_issue_details"][0]
        self.assertEqual(issue["slots"], frames)
        self.assertEqual(issue["frames"], [f + 1 for f in frames])
        self.cli("snapshot", "t_fighter", "--label", "修手前")
        self.cli("issue-fix", "t_fighter", str(issue["issue"]), "测试：已重画远手")
        after = self.js("status", "t_fighter")
        self.assertEqual(len(after["issues"]["fixed"]), 1)

    def test_3_export_with_all_frames(self):
        placeholder_frames.write(self.work, "t_gunner", "all")
        r = self.js("export", "t_gunner", "--label", "占位测试")
        folder = Path(r["folder"])
        manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
        self.assertTrue(manifest["validation"]["decoded_frames_match"])
        self.assertFalse(manifest["ingame_verified"])
        self.assertEqual(set(manifest["issues"]), {"open", "fixed_awaiting_review"}, "unresolved review issues are written down")
        if manifest["issues"]["open"] or manifest["issues"]["fixed_awaiting_review"]:
            self.assertTrue(any("待玩家复核" in n for n in manifest["notes"]))
        self.assertEqual(manifest["grip"]["missing"], [])
        self.assertTrue((folder / r["npk"]).exists() and (folder / "hero_compare.gif").exists())
        self.assertTrue(self.js("export", "t_gunner", "--list"))
        # The export folder is what players share: no workspace, game folder or user name inside its text files.
        shared = json.loads((folder / "validation.json").read_text("utf-8"))
        text = json.dumps(shared, ensure_ascii=False) + (folder / "安装说明.txt").read_text("utf-8")
        for private in (str(self.work), str(self.base), os.path.expanduser("~")):
            self.assertNotIn(private, text)
            self.assertNotIn(private.replace("\\", "/"), text)
        self.assertTrue(shared["decoded_frames_match_rendered_pngs"], "scrubbing keeps the content")

    def test_4_legacy_project_import_review_and_build(self):
        legacy = ROOT / "design" / "rangiku_fslayer_v04" / "patch.json"
        if not legacy.exists():
            self.skipTest("Rangiku reference project not in this checkout")
        self.cli("import", str(ROOT), "--project", "rangiku", "--no-builds")
        status = self.js("status", "乱菊")
        self.assertEqual(status["frames"]["done"], status["frames"]["total"])
        self.cli("patch", status["design"], "grip-check", "--weapon=all")
        self.cli("patch", status["design"], "build")
        data = json.loads((self.work / "design" / status["design"] / "patch.json").read_text("utf-8"))
        validation = json.loads((self.work / "output" / data["out"] / "validation.json").read_text("utf-8"))
        self.assertTrue(validation["decoded_frames_match_rendered_pngs"])
        # The developer checkout is untouched.
        self.assertTrue(legacy.exists())


if __name__ == "__main__":
    unittest.main()
