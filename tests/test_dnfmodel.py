"""dnfmodel product layer: interview, status, history, audio, video, secrets, bundle and launcher.

No installed game, network or paid service is needed. Everything runs in a temporary workspace whose path has Chinese
characters and spaces. Mock providers are used and every assertion about them checks they stay labelled as mock.
"""
from __future__ import annotations

import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "dnfmodel_cli.py"
LAUNCHER = ROOT / "skills" / "dnfmodel" / "bin" / "dnfmodel.cjs"
NODE = shutil.which("node")


def _sine(path, seconds=0.6, rate=22050):
    import numpy as np
    t = np.arange(int(rate * seconds)) / rate
    pad = np.zeros(int(rate * 0.2))
    data = np.concatenate([pad, np.sin(2 * np.pi * 330 * t) * 0.3, pad])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes((data * 32767).astype("<i2").tobytes())


class CliRobustnessTests(unittest.TestCase):
    def test_every_help_page_renders(self):
        """Agents are told to check --help; a stray % in a help string used to crash the most used one."""
        sys.path.insert(0, str(ROOT / "scripts"))
        from dnfmodel import cli
        import argparse

        def walk(p, path):
            yield path, p
            for action in p._actions:
                if isinstance(action, argparse._SubParsersAction):
                    for name, sub in action.choices.items():
                        yield from walk(sub, path + [name])
        pages = list(walk(cli.parser(), []))
        self.assertGreater(len(pages), 30)
        for path, p in pages:
            with self.subTest(command=" ".join(path)):
                self.assertTrue(p.format_help())

    def test_unwritable_workspace_is_explained(self):
        env = {k: v for k, v in os.environ.items() if k != "DNFMODEL_HOME"}
        with tempfile.TemporaryDirectory() as state:
            env.update(DNFMODEL_HOME=r"Q:\不存在的盘\工作区", DNFMODEL_STATE=state, PYTHONUTF8="1")
            r = subprocess.run([sys.executable, "-X", "utf8", str(CLI), "projects", "--json"], capture_output=True, text=True,
                               encoding="utf-8", env=env, timeout=120)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("不能写入", json.loads(r.stdout)["error"])


class Workspace(unittest.TestCase):
    """A fresh workspace and state folder per test, outside the repository."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dnfmodel 测试 ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.work = self.base / "我的 补丁"
        self.state = self.base / "state"
        self.env = {k: v for k, v in os.environ.items() if k not in ("DNFMODEL_HOME", "PATCH_ID", "ELEVENLABS_API_KEY",
                                                                       "DNFMODEL_VIDEO_API_KEY", "DNFMODEL_IMAGE_API_KEY")}
        self.env.update(DNFMODEL_HOME=str(self.work), DNFMODEL_STATE=str(self.state), PYTHONUTF8="1",
                        DNF_IMAGEPACKS2=str(self.base / "没有游戏" / "ImagePacks2"))

    def run_cli(self, *args, ok=True, env=None):
        result = subprocess.run([sys.executable, "-X", "utf8", str(CLI), *args], capture_output=True, text=True,
                                encoding="utf-8", env=dict(self.env, **(env or {})), cwd=self.base, timeout=600)
        if ok and result.returncode:
            self.fail(f"{args} -> {result.returncode}\n{result.stdout}\n{result.stderr}")
        return result

    def json_cli(self, *args):
        return json.loads(self.run_cli(*args, "--json").stdout)

    def fake_project(self, pid="testchar", frames=4):
        """A minimal registered project with transparent frames, the way new_character.py leaves one after drawing."""
        from PIL import Image
        self.run_cli("workspace")
        design = self.work / "design" / pid
        design.mkdir(parents=True, exist_ok=True)
        (design / "patch.json").write_text(json.dumps(dict(
            out=f"{pid}_v01", frames=frames, materials=f"{pid}_source", npk_stem=f"A_{pid}", version=1, **{"class": "fighter"},
            equipment="equipment", character=dict(name="测试角色", identity="TODO one paragraph")), ensure_ascii=False), "utf-8")
        native = self.work / "output" / f"{pid}_v01" / "native_frames"
        native.mkdir(parents=True)
        for k in range(frames):
            Image.new("RGBA", (500, 500), (200, 50, 50, 255 if k % 2 else 128)).save(native / f"{k:04d}.png")
        registry = self.work / "design" / "projects.json"
        data = json.loads(registry.read_text("utf-8"))
        data["projects"].insert(0, dict(id=pid, name="女格斗家改测试角色", character="测试角色", **{"class": "女格斗家"},
                                        designs=[pid], current=pid, npk=[f"A_{pid}"]))
        registry.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        return native


class InterviewTests(Workspace):
    def test_brief_flow_defaults_and_estimate(self):
        out = self.run_cli("brief", "start", "tsunade", "--name", "纲手", "--work", "火影忍者").stdout
        self.assertIn("target.class", out)
        nxt = self.json_cli("brief", "next", "tsunade")
        keys = [q["key"] for q in nxt["questions"]]
        self.assertNotIn("character.name", keys, "known answers must not be asked again")
        self.assertLessEqual(len(keys), 2, "a few questions at a time")
        self.run_cli("brief", "set", "tsunade", "target.class=女格斗家")
        self.run_cli("brief", "defaults", "tsunade")
        shown = self.json_cli("brief", "show", "tsunade")
        self.assertEqual(shown["answers"]["scope.preset"]["raw"], "quick")
        self.assertEqual(shown["answers"]["scope.preset"]["source"], "default")
        self.assertNotIn("audio.provider", shown["answers"], "audio questions only when audio was chosen")
        self.assertNotIn("voice", [m["id"] for m in shown["modules"]])
        self.run_cli("brief", "modules", "tsunade", "--on", "voice")
        after = self.json_cli("brief", "next", "tsunade")
        self.assertIn("audio.provider", [q["key"] for q in after["questions"]] + after.get("later", []))
        est = self.json_cli("estimate", "tsunade")
        self.assertGreater(est["rig"]["frames"], 0)
        self.assertTrue(any(s["module"] == "voice" for s in est["paid_services"]), "paid services listed apart")
        self.assertEqual(est["paid_policy"], "none")
        status = self.json_cli("status", "tsunade")
        self.assertEqual(status["stage"], "访谈中")

    def test_recommend_class_explains_shared_skeleton(self):
        rows = self.json_cli("recommend-class", "--text", "怪力 拳头 体术", "--gender", "female")
        self.assertEqual(rows[0]["id"], "fighter")
        self.assertIn("共用", rows[0]["shared"])
        rows = self.json_cli("recommend-class", "--text", "双枪 机械", "--gender", "female")
        self.assertEqual(rows[0]["id"], "gunner_at")


class HistoryTests(Workspace):
    def test_snapshot_restore_fork_backup_import(self):
        native = self.fake_project()
        before = (native / "0001.png").read_bytes()
        snap = self.json_cli("snapshot", "testchar", "--label", "满意的版本")
        self.assertEqual(snap["frames"], 4)
        from PIL import Image
        Image.new("RGBA", (500, 500), (0, 0, 255, 255)).save(native / "0001.png")
        (self.work / "design" / "testchar" / "workbench").mkdir(exist_ok=True)
        (self.work / "design" / "testchar" / "workbench" / "issues.jsonl").write_text('{"op":"open"}\n', "utf-8")
        restored = self.json_cli("restore", "testchar", snap["name"])
        self.assertEqual((native / "0001.png").read_bytes(), before)
        self.assertTrue((self.work / "design" / "testchar" / "workbench" / "issues.jsonl").exists(), "review log is kept")
        names = [s["name"] for s in self.json_cli("snapshots", "testchar")]
        self.assertTrue(any("before_restore" in n for n in names), restored)
        forked = self.json_cli("fork", "testchar", "testchar2", "--name", "测试角色二号")
        self.assertTrue((self.work / "output" / "testchar2_v01" / "native_frames" / "0001.png").exists(), forked)
        self.assertEqual(len(self.json_cli("projects")), 2)
        zipped = self.json_cli("backup", "testchar")
        other = self.base / "另一台电脑"
        r = self.run_cli("--home", str(other), "import", zipped["path"], "--json")
        self.assertEqual(json.loads(r.stdout)[0]["id"], "testchar")
        again = self.run_cli("--home", str(other), "import", zipped["path"], ok=False)
        self.assertNotEqual(again.returncode, 0, "import never overwrites an existing project")

    def test_resume_and_find_by_character_name(self):
        self.fake_project()
        found = self.json_cli("find", "测试")
        self.assertEqual(found[0]["id"], "testchar")
        resume = self.json_cli("resume")
        self.assertEqual(resume["id"], "testchar")
        self.assertEqual(resume["frames"]["done"], 4)
        self.assertIn("open_issue_details", resume)

    def test_migrate_keeps_legacy_projects(self):
        self.fake_project()
        dry = self.json_cli("migrate")
        self.assertEqual(dry["legacy"], 1)
        self.assertFalse((self.work / "design" / "testchar" / "brief.json").exists(), "dry run writes nothing")
        self.run_cli("migrate", "--write-briefs")
        self.assertTrue((self.work / "design" / "testchar" / "brief.json").exists())
        self.assertTrue((self.work / "design" / "testchar" / "patch.json").exists())

    def test_bible_init_and_sync(self):
        self.fake_project()
        self.run_cli("bible", "testchar", "init")
        bible = self.work / "design" / "testchar" / "visual_bible.md"
        text = bible.read_text("utf-8").replace("（一段话写清发型、脸、服装和配色。）",
                                                "金色双马尾，额头菱形印记，绿色外套配灰色和服式上衣，深蓝长裤，高跟凉鞋。")
        bible.write_text(text, "utf-8")
        self.run_cli("bible", "testchar", "sync")
        patch = json.loads((self.work / "design" / "testchar" / "patch.json").read_text("utf-8"))
        self.assertIn("双马尾", patch["character"]["identity"])


class AudioTests(Workspace):
    def vorbis_encoder(self):
        """The Ogg Vorbis encoder the CLI would pick in this environment, found the same way (a real 0.1 s test encode)."""
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from dnfmodel import audio; "
                "print(json.dumps(audio.encoder(), ensure_ascii=False))")
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ROOT / "scripts")], capture_output=True, text=True,
                           encoding="utf-8", env=self.env, cwd=self.base, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)  # the probe itself must never crash
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_import_process_build_with_local_file(self):
        enc = self.vorbis_encoder()
        if not enc["ok"]:
            self.skipTest("no Ogg Vorbis encoder here (FFmpeg with libvorbis or a working PyAV vorbis); dependency missing, "
                          "not a failure: " + "; ".join(enc.get("tried", [])))
        self.fake_project()
        source = self.base / "台词.wav"
        _sine(source)
        slot = "sounds/char/fighter/ft_1punch.ogg"
        self.run_cli("audio", "import", "testchar", str(source), "--slot", slot, "--custom-path")  # no client in this test
        rows = self.json_cli("audio", "process", "testchar", "--no-match")
        processed = rows[0]["processed"]
        self.assertLess(processed["seconds"], 0.75, "leading and trailing silence trimmed")
        ogg = self.work / processed["file"]
        self.assertEqual(ogg.read_bytes()[:4], b"OggS")
        sys.path.insert(0, str(ROOT / "scripts"))
        import av
        with av.open(str(ogg)) as container:
            stream = container.streams.audio[0]
            self.assertEqual(stream.codec_context.name, "vorbis")
            self.assertEqual(stream.codec_context.sample_rate, 44100)
        built = self.json_cli("audio", "build", "testchar", "--custom-path")
        self.assertTrue(built["readback_identical"])
        self.assertFalse(built["ingame_verified"])
        from dnf_resources import read_npk
        self.assertEqual([e["path"] for e in read_npk(self.work / built["package"])], [slot])

    def test_paid_provider_needs_confirmation_and_key_never_leaks(self):
        self.fake_project()
        key = "sk_test_DO_NOT_PRINT_0123456789abcdef"
        seen = {}

        class Fake(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen["key"] = self.headers.get("xi-api-key")
                seen["path"] = self.path
                seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                handle, name = tempfile.mkstemp(suffix=".wav")
                os.close(handle)
                _sine(name, 0.4, 44100)
                data = Path(name).read_bytes()
                os.unlink(name)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        env = dict(ELEVENLABS_API_KEY=key, DNFMODEL_ELEVENLABS_BASE_URL=f"http://127.0.0.1:{server.server_port}")
        args = ("audio", "generate", "testchar", "--slot", "sounds/char/fighter/ft_1punch.ogg", "--custom-path", "--text", "我来了",
                "--provider", "elevenlabs", "--voice", "licensed-voice-id")
        refused = self.run_cli(*args, ok=False, env=env)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("--confirm-paid", refused.stdout + refused.stderr)
        self.assertNotIn("key", seen, "no request before the player agrees")
        done = self.run_cli(*args, "--confirm-paid", "--json", env=env)
        self.assertEqual(seen["key"], key)
        self.assertTrue(seen["path"].startswith("/v1/text-to-speech/licensed-voice-id"))
        status = self.run_cli("secret", "status", env=env)
        for text in (done.stdout, done.stderr, status.stdout, status.stderr):
            self.assertNotIn(key, text)
        for path in list(self.work.rglob("*")) + list(self.state.rglob("*")):
            if path.is_file() and path.suffix in (".json", ".jsonl", ".md", ".txt", ".log"):
                self.assertNotIn(key, path.read_text("utf-8", "ignore"), path)

    def test_missing_key_gives_terminal_instructions(self):
        self.fake_project()
        r = self.run_cli("audio", "generate", "testchar", "--slot", "sounds/char/fighter/ft_1punch.ogg", "--custom-path", "--text", "x",
                         "--provider", "elevenlabs", "--confirm-paid", ok=False,
                         env=dict(DNFMODEL_ELEVENLABS_BASE_URL="http://127.0.0.1:9"))  # never the real service, even with a stored key
        self.assertIn("dnfmodel secret set elevenlabs", r.stdout + r.stderr)

    def test_mock_is_labelled(self):
        self.fake_project()
        r = self.json_cli("audio", "generate", "testchar", "--slot", "sounds/char/fighter/ft_1punch.ogg", "--custom-path", "--text", "测试",
                           "--provider", "mock")
        self.assertTrue(r["mock"])
        listing = self.json_cli("audio", "list", "testchar")
        self.assertTrue(all(i["mock"] for i in listing["items"]))


class VideoTests(Workspace):
    def test_plan_without_any_video_model(self):
        self.fake_project()
        plan = self.json_cli("video", "plan", "testchar", "--kind", "buff")
        self.assertIn("470x668", plan["prompt"])
        self.assertNotIn("TODO", plan["prompt"])
        self.assertTrue((self.work / plan["markdown"]).exists())

    def test_mock_clip_keyed_and_fitted_to_buff_spec(self):
        self.fake_project()
        self.json_cli("video", "generate", "testchar", "--kind", "buff", "--provider", "mock")
        r = self.json_cli("video", "process", "testchar", "buff_01")
        p = r["processed"]
        self.assertEqual((p["frames"], tuple(p["size"]), p["fps"]), (19, (470, 668), 15))
        from PIL import Image
        first = Image.open(sorted((self.work / p["folder"]).glob("frame_*.png"))[0])
        self.assertEqual(first.mode, "RGBA")
        self.assertEqual(first.getpixel((0, 0))[3], 0, "background keyed out")
        env = dict(DNFMODEL_RADVIDEO=str(self.base / "none.exe"))
        # No game client here: the Buff name cannot be checked against the class list, so it is built only on purpose
        # (--custom-path) and recorded as unverified, never counted as a finished replacement.
        built = json.loads(self.run_cli("video", "build", "testchar", "buff_01", "--buff-name", "04_fighter_F_buf_test.bk2",
                                        "--custom-path", "--json", env=env).stdout)
        self.assertFalse(built["target_verified"])
        self.assertEqual(built["status"], "needs_encoder")
        self.assertTrue(self.json_cli("video", "list", "testchar")["items"][0]["mock"])

    def test_comfyui_only_on_localhost(self):
        self.fake_project()
        self.run_cli("video", "provider", "--set", "comfyui", "--comfyui-url", "http://example.com:8188")
        r = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--prompt", "x", ok=False)
        self.assertIn("本机", r.stdout + r.stderr)


class DoctorTests(Workspace):
    def test_optional_capabilities_only_when_chosen(self):
        r = self.run_cli("doctor", "--json", ok=False)
        report = json.loads(r.stdout)
        names = " ".join(c["name"] for c in report["checks"])
        self.assertNotIn("ElevenLabs", names)
        self.assertNotIn("Bink", names)
        self.assertEqual(r.returncode, 2, "game path pending, everything else ready")
        audio = json.loads(self.run_cli("doctor", "--for", "audio", "--json", ok=False).stdout)
        self.assertIn("ElevenLabs", " ".join(c["name"] for c in audio["checks"]))

    def test_workspace_layout(self):
        self.run_cli("workspace")
        marker = json.loads((self.work / "dnfmodel-workspace.json").read_text("utf-8"))
        self.assertEqual(marker["app"], "dnfmodel")
        for name in ("design", "materials", "output", "exports", "backups"):
            self.assertTrue((self.work / name).is_dir(), name)


class BundleTests(unittest.TestCase):
    def test_bundle_matches_sources(self):
        r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "build_dnfmodel_skill.py"), "--check"],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_skill_metadata(self):
        text = (ROOT / "skills" / "dnfmodel" / "SKILL.md").read_text("utf-8")
        self.assertTrue(text.startswith("---\nname: dnfmodel\ndescription: "))
        self.assertLess(len(text.split("\n---\n", 1)[0]), 1100)
        for link in __import__("re").findall(r"\]\((references/[^)#]+)", text):
            self.assertTrue((ROOT / "skills" / "dnfmodel" / link).exists(), link)
        refs = ROOT / "skills" / "dnfmodel" / "references"
        for doc in refs.glob("*.md"):
            for link in __import__("re").findall(r"\]\(([^)#:]+\.md)", doc.read_text("utf-8")):
                self.assertTrue((doc.parent / link).exists(), f"{doc.name} -> {link}")

    def test_no_private_files_in_bundle(self):
        skill = ROOT / "skills" / "dnfmodel"
        names = [p.relative_to(skill).as_posix() for p in skill.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        for bad in (".npk", ".img", ".bk2", ".ogg", "/dnf.json", "/providers.json", ".env", "design/projects.json", "issues.jsonl"):
            self.assertFalse([n for n in names if n.lower().endswith(bad)], bad)
        self.assertFalse([n for n in names if n.startswith(("design/", "output/", "materials/", "kb/"))])


@unittest.skipUnless(NODE, "Node.js not installed")
class LauncherTests(unittest.TestCase):
    """Install, upgrade, rollback and uninstall into a fake home. The real user folders are never touched."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dnfmodel 安装 ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "用户"
        self.home.mkdir()
        self.env = dict(os.environ, USERPROFILE=str(self.home), HOME=str(self.home), DNFMODEL_STATE=str(Path(temp.name) / "state"),
                        DNFMODEL_HOME=str(Path(temp.name) / "补丁 工作区"), DNFMODEL_PYTHON=sys.executable, PYTHONUTF8="1")
        self.env.pop("CLAUDE_CONFIG_DIR", None)
        self.work = Path(self.env["DNFMODEL_HOME"])

    def node(self, *args, ok=True, launcher=LAUNCHER):
        r = subprocess.run([NODE, str(launcher), *args], capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=600)
        if ok and r.returncode:
            self.fail(f"{args}: {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def test_install_upgrade_rollback_uninstall_keep_projects(self):
        self.node("setup", "--agent", "all", "--no-python")
        codex = self.home / ".agents" / "skills" / "dnfmodel"
        claude = self.home / ".claude" / "skills" / "dnfmodel"
        self.assertTrue((codex / "SKILL.md").exists() and (claude / "SKILL.md").exists())
        self.assertTrue((codex / "runtime" / "scripts" / "dnfmodel_cli.py").exists())
        # The installed copy runs on its own, from anywhere.
        r = self.node("brief", "start", "demo", "--name", "演示", launcher=codex / "bin" / "dnfmodel.cjs")
        self.assertTrue((self.work / "design" / "demo" / "brief.json").exists(), r.stdout)
        # Pretend the installed copy is an older release, then upgrade.
        (codex / "runtime" / "VERSION").write_text("0.0.9\n", "utf-8")
        up = self.node("setup", "--agent", "codex", "--no-python")
        self.assertIn("0.0.9", up.stderr)
        self.assertNotEqual((codex / "runtime" / "VERSION").read_text("utf-8").strip(), "0.0.9")
        self.node("rollback", "--agent", "codex")
        self.assertEqual((codex / "runtime" / "VERSION").read_text("utf-8").strip(), "0.0.9")
        self.node("uninstall", "--agent", "all")
        self.assertFalse(codex.exists() or claude.exists())
        self.assertTrue((self.work / "design" / "demo" / "brief.json").exists(), "uninstall keeps projects")

    def test_refuses_to_overwrite_a_foreign_skill(self):
        foreign = self.home / ".agents" / "skills" / "dnfmodel"
        foreign.mkdir(parents=True)
        (foreign / "SKILL.md").write_text("---\nname: something-else\n---\n", "utf-8")
        r = self.node("setup", "--agent", "codex", "--no-python", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("something-else", (foreign / "SKILL.md").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
