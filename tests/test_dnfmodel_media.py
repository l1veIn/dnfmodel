"""dnfmodel audio and video: the real CLI from a workspace whose path has Chinese characters and spaces.

Covers the acceptance failures of 7c58f8c (output/accept-media-7c58/验收报告.md):
video import for every kind, one paid-service guard before any adapter, the saved "no paid services" decision,
a real Vorbis encode probe when FFmpeg is missing, the command provider's output extension, official sound paths
checked against the client, and module status based on files that exist. Also the acceptance findings of 2d67
(output/accept-media-2d67/report.md): unique stored names, targets of the project's own class, and a budget cap that
needs an estimate (StoredNameTests, TargetTests, BudgetEstimateTests).

Paid services are never called: refusals are checked with local doubles (a fake ComfyUI and ElevenLabs on 127.0.0.1,
command templates that count their own runs). The real client is used read-only when one is installed; tests that need
it are skipped otherwise. RAD Video Tools is used when found, else the "needs encoder" path is asserted.
"""
from __future__ import annotations

import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import unittest
from unittest import mock

try:
    from tests.test_dnfmodel import ROOT, Workspace, _sine
except ImportError:  # run from inside tests/
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_dnfmodel import ROOT, Workspace, _sine

sys.path.insert(0, str(ROOT / "scripts"))

SYSTEM_PATH = os.pathsep.join(str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / p) for p in ("System32", ""))
RAD = Path(os.environ.get("DNFMODEL_RADVIDEO") or ROOT / "tools/downloads/rad_video_tools_2026-10-28/bin/radvideo64.exe")
FFMPEG = shutil.which("ffmpeg")


def _real_game():
    """The installed client, read-only, or None."""
    try:
        import dnf_paths
        return dnf_paths.resolve_game()
    except Exception:  # noqa: BLE001
        return None


REAL_GAME = _real_game()


def _clip(path, seconds=1.5, size=(320, 240), fps=24):
    """A magenta-keyed clip with a moving figure, like a web video tool would return."""
    import av
    import numpy as np
    w, h = size
    with av.open(str(path), "w") as c:
        v = c.add_stream("libx264" if "libx264" in av.codecs_available else "mpeg4", rate=fps)
        v.width, v.height, v.pix_fmt = w, h, "yuv420p"
        yy, xx = np.mgrid[0:h, 0:w]
        for k in range(int(seconds * fps)):
            frame = np.zeros((h, w, 3), np.uint8)
            frame[...] = (255, 0, 255)
            cx = int(w * (0.3 + 0.4 * k / (seconds * fps)))
            frame[((xx - cx) / (w * 0.15)) ** 2 + ((yy - h * 0.55) / (h * 0.35)) ** 2 < 1] = (60, 120, 220)
            for packet in v.encode(av.VideoFrame.from_ndarray(frame, format="rgb24")):
                c.mux(packet)
        for packet in v.encode(None):
            c.mux(packet)
    return path


def _still(path):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (300, 240), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((60, 20, 240, 230), fill=(230, 180, 90, 255))
    im.save(path)
    return path


class Counting(http.server.BaseHTTPRequestHandler):
    """Records every request. Subclasses answer like a service would."""
    hits: list = []

    def log_message(self, *a):
        pass


def _serve(handler):
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _stop(server):
    server.shutdown()
    server.server_close()


class MediaWorkspace(Workspace):
    def setUp(self):
        super().setUp()
        self.env["DNFMODEL_SECRET_STORE"] = "off"  # a key saved in this machine's credential store never reaches a test

    def fake_game(self, sounds=("sounds/char/fighter/ft_1punch.ogg", "sounds/char/fighter/effect/ft_hit.ogg")):
        """A minimal client: one readable skin NPK (so it counts as a game folder) and a fighter sound pack."""
        from dnf_resources import write_npk
        root = self.base / "假 客户端"
        packs = root / "ImagePacks2"
        packs.mkdir(parents=True)
        (packs / "sprite_character_fighter_equipment_avatar_skin.NPK").write_bytes(
            write_npk([("sprite/character/fighter/equipment/avatar/skin/ft_body0000.img", b"\0" * 64)]))
        (root / "SoundPacks").mkdir()
        (root / "SoundPacks" / "sounds_char_fighter.npk").write_bytes(write_npk([(p, b"OggS-not-real") for p in sounds]))
        self.env["DNF_IMAGEPACKS2"] = str(packs)
        return root

    def fake_media_client(self):
        """fake_game plus the official lists video and audio targets are checked against: a fighter cut-in pack (one
        female-side and one male-side IMG), the awakening stills of two classes, Buff videos of two classes and a second
        class's sound pack. Everything is written under the test folder; the real client is never read."""
        from PIL import Image
        from dnf_resources import write_npk, write_v2
        root = self.fake_game(sounds=("sounds/char/fighter/ft_1punch.ogg", "sounds/char/fighter/ft_hit.ogg",
                                      "sounds/char/fighter/effect/ft_hit.ogg"))

        def img(count):
            frames = [Image.new("RGBA", (4, 4), (k * 40, 0, 0, 255)) for k in range(count)]
            return write_v2(frames, [dict(x=0, y=0, canvas_width=4, canvas_height=4) for _ in frames], preserve_links=False)

        packs = root / "ImagePacks2"
        (packs / "sprite_character_fighter_effect_cutin.NPK").write_bytes(write_npk([
            ("sprite/character/fighter/effect/cutin/fighter_test_neo.img", img(3)),
            ("sprite/character/fighter/effect/cutin/atfighter_test_neo.img", img(3))]))
        (packs / "sprite_interface_skillcutscene.NPK").write_bytes(write_npk([
            ("sprite/interface/skillcutscene/fighter_grap.img", img(1)),
            ("sprite/interface/skillcutscene/ghostf_blade.img", img(1))]))
        buf = root / "Video" / "Character" / "Cutscene_buf"
        buf.mkdir(parents=True)
        for name in ("04_fighter_F_buf_test.bk2", "06_gunner_F_buf_meca.bk2"):
            (buf / name).write_bytes(b"BIK-not-real")
        (root / "SoundPacks" / "sounds_char_swordman_f.npk").write_bytes(
            write_npk([("sounds/char/swordman_f/sw_1atk_01.ogg", b"OggS-not-real")]))
        return root

    def counter_command(self, name, make):
        """A command template whose runs are counted in a file. make(out) is Python that writes the output."""
        helper = self.base / "工具 脚本" / f"{name}.py"
        helper.parent.mkdir(exist_ok=True)
        counter = self.base / f"{name}-runs.txt"
        helper.write_text("import sys, pathlib\n"
                          f"pathlib.Path(r'{counter}').open('a', encoding='utf-8').write(sys.argv[1] + '\\n')\n"
                          "out = sys.argv[1]\n" + make + "\n", "utf-8")
        return f'"{sys.executable}" "{helper}" {{out}}', counter

    def runs(self, counter):
        return counter.read_text("utf-8").splitlines() if counter.exists() else []

    def brief(self, pid="testchar", **answers):
        path = self.work / "design" / pid / "brief.json"
        data = json.loads(path.read_text("utf-8")) if path.exists() else {"schema": 1, "id": pid, "answers": {}, "module_overrides": {}, "notes": []}
        for key, value in answers.items():
            data["answers"][key.replace("_", ".", 1)] = dict(value=value, source="user", t="2026-12-17T00:00:00+08:00")
        path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")

    def in_process(self):
        """Point the in-process dnfmodel modules at this test's workspace."""
        import dnfmodel_env as envmod
        from dnfmodel import common  # noqa: F401  (adds the kit paths)
        values = dict(WORK=self.work, DESIGN=self.work / "design", OUTPUT=self.work / "output", MATERIALS=self.work / "materials",
                      EXPORTS=self.work / "exports", BACKUPS=self.work / "backups", LOCAL=self.work / ".local",
                      REGISTRY=self.work / "design" / "projects.json", STATE=self.state, CONFIG=self.state / "config.json")
        for key, value in values.items():
            patcher = mock.patch.object(envmod, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # the game folder the CLI would see (a fake client or a missing folder), never the module's cached real client
        import dnf_paths
        patcher = mock.patch.object(dnf_paths, "require_game", lambda: dnf_paths.resolve_game(Path(self.env["DNF_IMAGEPACKS2"])))
        patcher.start()
        self.addCleanup(patcher.stop)


# ---------------------------------------------------------------- video import from the CLI


class VideoImportCliTests(MediaWorkspace):
    def test_import_every_kind_with_chinese_file_name(self):
        self.fake_project()
        clip = _clip(self.base / "演出 样品.mp4")
        still = _still(self.base / "插图 样品.png")
        for kind, source in (("buff", clip), ("cutin", clip), ("still", still)):
            r = self.json_cli("video", "import", "testchar", str(source), "--kind", kind)
            self.assertEqual(r["kind"], kind)
            self.assertEqual(r["meta"]["original_name"], source.name)
            self.assertTrue((self.work / r["source"]).is_file())
        listing = self.json_cli("video", "list", "testchar")
        self.assertEqual([i["id"] for i in listing["items"]], ["buff_01", "cutin_01", "still_01"])
        missing = self.run_cli("video", "import", "testchar", "--kind", "buff", ok=False)
        self.assertIn("文件", missing.stdout + missing.stderr)
        self.assertNotIn("Traceback", missing.stderr)

    def test_provider_command_template_does_not_break_other_commands(self):
        """--command used to overwrite the subcommand name."""
        self.fake_project()
        self.run_cli("video", "provider", "--set", "command", "--command", "tool {out}")
        self.assertEqual(self.json_cli("video", "provider")["command"], "tool {out}")
        self.run_cli("audio", "provider", "--set", "command", "--command", "tool2 {out}")
        self.assertEqual(self.json_cli("audio", "provider")["command"], "tool2 {out}")
        r = self.json_cli("video", "import", "testchar", str(_clip(self.base / "演出 样品.mp4", 0.5)), "--kind", "buff")
        self.assertEqual(r["id"], "buff_01")

    def test_buff_import_process_build(self):
        self.fake_project()
        self.fake_media_client()  # 04_fighter_F_buf_test.bk2 is in the fake client's fighter Buff list
        clip = _clip(self.base / "演出 样品.mp4")
        self.json_cli("video", "import", "testchar", str(clip), "--kind", "buff")
        p = self.json_cli("video", "process", "testchar", "buff_01")["processed"]
        self.assertEqual((p["frames"], tuple(p["size"])), (19, (470, 668)))
        env = dict(DNFMODEL_RADVIDEO=str(RAD if RAD.is_file() else self.base / "没有 RAD.exe"))
        built = json.loads(self.run_cli("video", "build", "testchar", "buff_01", "--buff-name", "04_fighter_F_buf_test.bk2",
                                        "--json", env=env).stdout)
        self.assertTrue(built["target_verified"])
        if RAD.is_file():
            self.assertEqual(built["status"], "encoded")
            self.assertTrue((self.work / built["file"]).is_file())
            self.assertTrue(built["encode"]["verified"])
        else:
            self.assertEqual(built["status"], "needs_encoder")
            self.assertIn("RAD Video Tools", built["note"])

    @unittest.skipUnless(REAL_GAME, "需要本机客户端（只读）")
    def test_cutin_and_still_build_against_the_client(self):
        self.fake_project()
        self.env["DNF_IMAGEPACKS2"] = str(REAL_GAME)
        clip = _clip(self.base / "演出 样品.mp4")
        still = _still(self.base / "插图 样品.png")
        self.json_cli("video", "import", "testchar", str(clip), "--kind", "cutin")
        self.json_cli("video", "import", "testchar", str(still), "--kind", "still")
        # the project is a female fighter: her own cut-in and still (another class's targets are refused, see TargetTests)
        cut_path = "sprite/character/fighter/effect/cutin/grappler_neo.img"
        first = self.json_cli("video", "process", "testchar", "cutin_01")["processed"]
        self.assertNotEqual(first["frames"], 11)
        mismatch = self.run_cli("video", "build", "testchar", "cutin_01", "--img-path", cut_path, ok=False)
        self.assertIn("--frames 11", mismatch.stdout + mismatch.stderr, "the official frame count is enforced")
        self.json_cli("video", "process", "testchar", "cutin_01", "--frames", "11")
        cut = self.json_cli("video", "build", "testchar", "cutin_01", "--img-path", cut_path)
        self.assertTrue(cut["readback_pixels_identical"])
        self.assertEqual(cut["frames"], cut["official"]["frame_count"])
        self.assertTrue((self.work / cut["package"]).is_file())
        self.json_cli("video", "process", "testchar", "still_01")
        art = self.json_cli("video", "build", "testchar", "still_01", "--img-path", "sprite/interface/skillcutscene/fighter_grap.img")
        self.assertTrue(cut["target_verified"] and art["target_verified"])
        self.assertEqual(art["frames"], 1)
        self.assertTrue(art["readback_pixels_identical"])
        self.in_process()
        from dnfmodel import video
        state = video.module_status("testchar")
        self.assertEqual(state["awakening_video"][0], "done")
        self.assertEqual(state["awakening_art"][0], "done")


# ---------------------------------------------------------------- one paid guard


class ComfyUI(Counting):
    clip = b""

    def do_GET(self):
        type(self).hits.append(("GET", self.path))
        if self.path.startswith("/history/"):
            body = json.dumps({"p1": {"outputs": {"9": {"videos": [{"filename": "clip.mp4", "subfolder": "", "type": "output"}]}}}}).encode()
        elif self.path.startswith("/view"):
            body = type(self).clip
        else:
            body = b"{}"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        type(self).hits.append(("POST", self.path))
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.dumps({"prompt_id": "p1"}).encode()
        if getattr(type(self), "fail", None):
            body = b'{"error": "missing node"}'
            self.send_response(type(self).fail)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ElevenLabs(Counting):
    def do_POST(self):
        type(self).hits.append(("POST", self.path))
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        import tempfile
        handle, name = tempfile.mkstemp(suffix=".wav")
        os.close(handle)
        _sine(name, 0.4, 44100)
        body = Path(name).read_bytes()
        os.unlink(name)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST


class PaidGuardTests(MediaWorkspace):
    def comfy(self):
        handler = type("Comfy", (ComfyUI,), dict(hits=[], clip=_clip(self.base / "comfy.mp4", 0.5).read_bytes()))
        server = _serve(handler)
        self.addCleanup(_stop, server)
        workflow = self.base / "工作流 api.json"
        workflow.write_text(json.dumps({"1": {"inputs": {"text": "{{prompt}}"}}}), "utf-8")
        self.run_cli("video", "provider", "--set", "comfyui", "--paid", "--comfyui-url", f"http://127.0.0.1:{server.server_port}",
                     "--workflow", str(workflow))
        return handler

    def video_command(self, paid=True):
        template, counter = self.counter_command("video", f"import shutil; shutil.copy(r'{_clip(self.base / 'cmd.mp4', 0.5)}', out)")
        self.run_cli("video", "provider", "--set", "command", "--command", template, *(["--paid"] if paid else []))
        return counter

    def test_comfyui_marked_paid_needs_confirmation_before_any_request(self):
        self.fake_project()
        handler = self.comfy()
        refused = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--prompt", "x", ok=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("--confirm-paid", refused.stdout + refused.stderr)
        self.assertEqual(handler.hits, [], "no request before the player agrees")
        self.assertFalse((self.work / "design" / "testchar" / "costs.jsonl").exists())
        r = self.json_cli("video", "generate", "testchar", "--kind", "buff", "--prompt", "x", "--confirm-paid")
        self.assertEqual(r["provider"], "comfyui")
        self.assertEqual([h for h in handler.hits if h[0] == "POST"], [("POST", "/prompt")], "only the selected task runs")
        costs = (self.work / "design" / "testchar" / "costs.jsonl").read_text("utf-8").splitlines()
        self.assertEqual(len(costs), 1)

    def test_comfyui_error_is_a_message_not_a_traceback(self):
        self.fake_project()
        handler = self.comfy()
        handler.fail = 500
        r = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--prompt", "x", "--confirm-paid", ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ComfyUI", r.stderr)
        self.assertIn("500", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_command_marked_paid_needs_confirmation_before_any_subprocess(self):
        self.fake_project()
        counter = self.video_command()
        refused = self.run_cli("video", "generate", "testchar", "--kind", "cutin", "--prompt", "x", ok=False)
        self.assertIn("--confirm-paid", refused.stdout + refused.stderr)
        self.assertEqual(self.runs(counter), [])
        r = self.json_cli("video", "generate", "testchar", "--kind", "cutin", "--prompt", "x", "--confirm-paid")
        self.assertEqual(r["provider"], "command")
        self.assertEqual(len(self.runs(counter)), 1)

    def test_free_after_paid_and_local_command_runs_without_confirmation(self):
        self.fake_project()
        counter = self.video_command()
        self.run_cli("video", "provider", "--free")
        self.json_cli("video", "generate", "testchar", "--kind", "cutin", "--prompt", "x")
        self.assertEqual(len(self.runs(counter)), 1)

    def test_saved_no_paid_decision_wins_over_confirm_paid(self):
        self.fake_project()
        self.brief(budget_paid="none")
        handler = self.comfy()
        r = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--prompt", "x", "--confirm-paid", ok=False)
        self.assertIn("budget.paid=ask", r.stdout + r.stderr)
        self.assertEqual(handler.hits, [])
        counter = self.video_command()
        r = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--prompt", "x", "--confirm-paid", ok=False)
        self.assertIn("budget.paid=ask", r.stdout + r.stderr)
        self.assertEqual(self.runs(counter), [])
        eleven = type("Eleven", (ElevenLabs,), dict(hits=[]))
        server = _serve(eleven)
        self.addCleanup(_stop, server)
        env = dict(ELEVENLABS_API_KEY="sk_test_fake_0123456789", DNFMODEL_ELEVENLABS_BASE_URL=f"http://127.0.0.1:{server.server_port}")
        args = ("audio", "generate", "testchar", "--slot", "sounds/char/fighter/ft_1punch.ogg", "--text", "我来了", "--custom-path",
                "--provider", "elevenlabs", "--voice", "v1", "--confirm-paid")
        r = self.run_cli(*args, ok=False, env=env)
        self.assertIn("budget.paid=ask", r.stdout + r.stderr)
        self.assertEqual(eleven.hits, [])
        # the player changes the decision; confirmation then lets exactly one call through
        self.run_cli("brief", "set", "testchar", "budget.paid=ask")
        self.run_cli(*args, "--json", env=env)
        self.assertEqual(len(eleven.hits), 1)
        self.json_cli("video", "generate", "testchar", "--kind", "buff", "--prompt", "x", "--confirm-paid")
        self.assertEqual(len(self.runs(counter)), 1)

    def test_budget_cap_checks_logged_estimates(self):
        self.fake_project()
        self.brief(budget_paid="cap", budget_cap_usd=1.0)
        counter = self.video_command()
        over = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--confirm-paid", "--estimate-usd", "1.5", ok=False)
        self.assertIn("上限", over.stdout + over.stderr)
        self.assertEqual(self.runs(counter), [])
        self.json_cli("video", "generate", "testchar", "--kind", "buff", "--confirm-paid", "--estimate-usd", "0.6")
        self.assertEqual(len(self.runs(counter)), 1)
        again = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--confirm-paid", "--estimate-usd", "0.6", ok=False)
        self.assertIn("上限", again.stdout + again.stderr)
        self.assertEqual(len(self.runs(counter)), 1)

    def test_audio_command_marked_paid_needs_confirmation(self):
        self.fake_project()
        template, counter = self.counter_command("audio", f"import shutil; shutil.copy(r'{self.base / 'a.wav'}', out)")
        _sine(self.base / "a.wav")
        self.run_cli("audio", "provider", "--set", "command", "--command", template, "--paid")
        args = ("audio", "generate", "testchar", "--slot", "sounds/char/fighter/ft_1punch.ogg", "--text", "x", "--custom-path")
        r = self.run_cli(*args, ok=False)
        self.assertIn("--confirm-paid", r.stdout + r.stderr)
        self.assertEqual(self.runs(counter), [])
        self.json_cli(*args, "--confirm-paid")
        self.assertEqual(len(self.runs(counter)), 1)

    def test_in_process_guard_runs_before_every_adapter(self):
        """No adapter, subprocess, HTTP request or key lookup happens when the guard refuses."""
        self.fake_project()
        self.in_process()
        from dnfmodel import audio, secrets, video
        from dnfmodel.common import UserError
        calls = []
        patches = [mock.patch.object(video, "_run_command", lambda *a, **k: calls.append("command")),
                   mock.patch.object(video, "_run_comfyui", lambda *a, **k: calls.append("comfyui")),
                   mock.patch("subprocess.run", lambda *a, **k: calls.append("subprocess")),
                   mock.patch("subprocess.Popen", lambda *a, **k: calls.append("popen")),
                   mock.patch("urllib.request.urlopen", lambda *a, **k: calls.append("http")),
                   mock.patch.object(secrets, "get", lambda *a, **k: calls.append("key"))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for name in ("command", "comfyui"):
            audio.save_provider("video", provider=name, paid=True)
            with self.assertRaises(UserError):
                video.generate("testchar", "buff", prompt="x")
        audio.save_provider("audio", provider="command", command="tool {out}", paid=True)
        for name in ("elevenlabs", "command"):
            with self.assertRaises(UserError):
                audio.generate("testchar", "sounds/char/fighter/ft_1punch.ogg", "x", name, custom_path=True)
        self.assertEqual(calls, [])
        self.brief(budget_paid="none")
        with self.assertRaises(UserError):
            video.generate("testchar", "buff", prompt="x", confirm_paid=True)
        with self.assertRaises(UserError):
            audio.generate("testchar", "sounds/char/fighter/ft_1punch.ogg", "x", "elevenlabs", confirm_paid=True, custom_path=True)
        self.assertEqual(calls, [])


# ---------------------------------------------------------------- audio encoder, output extension and sound paths


class AudioEncoderTests(MediaWorkspace):
    def no_ffmpeg(self):
        return dict(PATH=SYSTEM_PATH, LOCALAPPDATA=str(self.base / "没有 本地"), DNFMODEL_FFMPEG="")

    def test_focused_doctor_fails_when_the_asked_capability_is_missing(self):
        """With a game found, `doctor --for audio` without an encoder exits 4; plain doctor still exits 0."""
        game = self.base / "游戏" / "ImagePacks2"
        game.mkdir(parents=True)
        code = (
            "import json, sys; from pathlib import Path; from unittest import mock; sys.path.insert(0, sys.argv[1])\n"
            "import dnf_paths\nfrom dnfmodel import audio, doctor\n"
            "broken = dict(ok=False, tried=['测试：没有编码器'], fix='装 FFmpeg', channels=0, name='')\n"
            "with mock.patch.object(dnf_paths, 'resolve_game', return_value=Path(sys.argv[2])), "
            "mock.patch.object(audio, 'encoder', return_value=broken):\n"
            "    print(json.dumps([doctor.run()['exit_code'], doctor.run(focus=['audio'])['exit_code'], "
            "doctor.run(focus=['all'])['exit_code'], doctor.run(focus=['audio'])['summary']], ensure_ascii=False))\n")
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ROOT / "scripts"), str(game)], capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        plain, audio_only, everything, summary = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((plain, audio_only, everything), (0, 4, 4))
        self.assertIn("音频编码", summary)

    def test_without_ffmpeg_doctor_and_process_say_how_to_fix(self):
        self.fake_project()
        env = self.no_ffmpeg()
        base = self.run_cli("doctor", "--json", ok=False, env=env)
        r = self.run_cli("doctor", "--for", "audio", "--json", ok=False, env=env)
        report = json.loads(r.stdout)
        check = next(c for c in report["checks"] if c["name"] == "音频编码")
        import av
        probe_ok = self._pyav_vorbis_works()
        self.assertEqual(check["ok"], probe_ok, check)
        if probe_ok or base.returncode:
            self.assertEqual(r.returncode, base.returncode, "basic character work never depends on FFmpeg")
        else:
            self.assertEqual(r.returncode, 4, "asked about audio, audio is not ready: not a success")
        if probe_ok:
            self.skipTest(f"PyAV {av.__version__} 的 Vorbis 编码可用，无需 FFmpeg")
        self.assertIn("winget install Gyan.FFmpeg", check["fix"])
        self.assertIn("DNFMODEL_FFMPEG", check["fix"])
        self.assertIn("音频", report["summary"])
        source = self.base / "台词 一.wav"
        _sine(source)
        self.run_cli("audio", "import", "testchar", str(source), "--slot", "sounds/char/fighter/ft_1punch.ogg", "--custom-path", env=env)
        failed = self.run_cli("audio", "process", "testchar", "--no-match", ok=False, env=env)
        self.assertEqual(failed.returncode, 1)
        self.assertNotIn("Traceback", failed.stderr)
        self.assertIn("libvorbis", failed.stderr)
        self.assertIn("winget install Gyan.FFmpeg", failed.stderr)

    def _pyav_vorbis_works(self):
        code = ("import sys; sys.path.insert(0, r'%s'); from dnfmodel import audio; print(audio._probe_pyav()[0])" % (ROOT / "scripts"))
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True,
                             env=dict(self.env, **self.no_ffmpeg()), timeout=120)
        return out.stdout.strip().endswith("True")

    @unittest.skipUnless(FFMPEG, "需要带 libvorbis 的 FFmpeg")
    def test_configured_ffmpeg_path_is_probed_and_used(self):
        self.fake_project()
        env = dict(self.no_ffmpeg(), DNFMODEL_FFMPEG=FFMPEG)
        report = json.loads(self.run_cli("doctor", "--for", "audio", "--json", ok=False, env=env).stdout)
        check = next(c for c in report["checks"] if c["name"] == "音频编码")
        self.assertTrue(check["ok"])
        self.assertIn("ffmpeg-libvorbis", check["detail"])
        source = self.base / "台词 一.wav"
        _sine(source)
        self.run_cli("audio", "import", "testchar", str(source), "--slot", "sounds/char/fighter/ft_1punch.ogg", "--custom-path", env=env)
        rows = json.loads(self.run_cli("audio", "process", "testchar", "--no-match", "--json", env=env).stdout)
        self.assertEqual((rows[0]["processed"]["encoder"], rows[0]["processed"]["channels"]), ("ffmpeg-libvorbis", 1))
        # the same through the saved setting instead of the environment variable
        bad = self.run_cli("audio", "provider", "--ffmpeg", str(self.base / "没有.exe"), ok=False)
        self.assertIn("找不到", bad.stdout + bad.stderr)
        self.run_cli("audio", "provider", "--ffmpeg", FFMPEG)
        env = self.no_ffmpeg()
        rows = json.loads(self.run_cli("audio", "process", "testchar", "--no-match", "--json", env=env).stdout)
        self.assertEqual(rows[0]["processed"]["encoder"], "ffmpeg-libvorbis")


class AudioCommandAndPathTests(MediaWorkspace):
    def test_command_provider_out_has_wav_extension(self):
        self.fake_project()
        self.fake_game()
        make = ("import wave\n"
                "if not out.lower().endswith('.wav'): sys.exit('cannot choose a format for ' + out)\n"
                "w = wave.open(out, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)\n"
                "w.writeframes(b'\\x00\\x10' * 22050); w.close()")
        template, counter = self.counter_command("tts", make)
        self.run_cli("audio", "provider", "--set", "command", "--command", template)
        r = self.json_cli("audio", "generate", "testchar", "--slot", "ft_1punch", "--text", "测试")
        self.assertTrue(r["source"].endswith(".wav"), r["source"])
        self.assertEqual(len(self.runs(counter)), 1)
        self.assertTrue(self.runs(counter)[0].endswith(".wav"))

    @unittest.skipUnless(FFMPEG, "需要 FFmpeg")
    def test_acceptance_ffmpeg_command_template(self):
        self.fake_project()
        self.fake_game()
        self.run_cli("audio", "provider", "--set", "command", "--command",
                     "ffmpeg -loglevel error -f lavfi -i sine=frequency=880:duration=1 {out}")
        r = self.json_cli("audio", "generate", "testchar", "--slot", "ft_1punch", "--text", "x")
        self.assertTrue((self.work / r["source"]).is_file())

    def test_sound_paths_are_checked_against_the_client(self):
        self.fake_project()
        self.fake_game()
        source = self.base / "台词 一.wav"
        _sine(source)
        bad = self.run_cli("audio", "import", "testchar", str(source), "--slot", "sounds/char/fighter/no_such_sound.ogg", ok=False)
        self.assertIn("--custom-path", bad.stdout + bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"], [])
        good = self.json_cli("audio", "import", "testchar", str(source), "--slot", "sounds/char/fighter/ft_1punch.ogg")
        self.assertTrue(good["path_verified"])
        custom = self.json_cli("audio", "import", "testchar", str(source), "--slot", "sounds/char/fighter/my_extra.ogg", "--custom-path")
        self.assertFalse(custom["path_verified"])
        self.assertTrue(custom["custom_path"])
        if not FFMPEG:
            self.skipTest("打包前需要可用的 Vorbis 编码")
        self.json_cli("audio", "process", "testchar", "--no-match")
        refused = self.run_cli("audio", "build", "testchar", ok=False)
        self.assertIn("my_extra.ogg", refused.stdout + refused.stderr)
        self.assertIn("--custom-path", refused.stdout + refused.stderr)
        built = self.json_cli("audio", "build", "testchar", "--custom-path")
        self.assertEqual(built["entries"], 2)
        self.assertEqual(built["unverified_paths"], ["sounds/char/fighter/my_extra.ogg"])

    def test_without_a_client_full_paths_need_the_custom_flag(self):
        self.fake_project()
        source = self.base / "台词 一.wav"
        _sine(source)
        bad = self.run_cli("audio", "import", "testchar", str(source), "--slot", "sounds/char/fighter/ft_1punch.ogg", ok=False)
        self.assertIn("--custom-path", bad.stdout + bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)
        r = self.json_cli("audio", "import", "testchar", str(source), "--slot", "sounds/char/fighter/ft_1punch.ogg", "--custom-path")
        self.assertFalse(r["path_verified"])


# ---------------------------------------------------------------- module status from files on disk


class ModuleStatusTests(MediaWorkspace):
    def write_manifest(self, kind_dir, items):
        path = self.work / "design" / "testchar" / kind_dir / "manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schema": 1, "items": items}, ensure_ascii=False), "utf-8")

    def test_video_status_uses_real_outputs(self):
        self.fake_project()
        self.in_process()
        from dnfmodel import video
        self.assertEqual({k: v[0] for k, v in video.module_status("testchar").items()},
                         {"buff": "todo", "awakening_video": "todo", "awakening_art": "todo"})
        package = self.work / "output" / "testchar_v01" / "video" / "still_01" / "A_testchar_still_01.NPK"
        package.parent.mkdir(parents=True)
        package.write_bytes(b"NPK")
        self.write_manifest("video", [
            dict(id="buff_01", kind="buff", processed=dict(frames=19), built=dict(kind="buff", status="needs_encoder", staged="x")),
            dict(id="cutin_01", kind="cutin", processed=dict(frames=11), built=None),
            dict(id="still_01", kind="still", processed=dict(frames=1), built=dict(kind="still", package="output/testchar_v01/video/still_01/A_testchar_still_01.NPK",
                                                                            target_verified=True)),
        ])
        state = video.module_status("testchar")
        self.assertEqual(state["buff"][0], "blocked", state["buff"])
        self.assertIn("RAD", state["buff"][1])
        self.assertEqual(state["awakening_video"][0], "in_progress")
        self.assertEqual(state["awakening_art"][0], "done")
        package.unlink()
        self.assertEqual(video.module_status("testchar")["awakening_art"][0], "in_progress", "a deleted package is not done")
        movie = self.work / "output" / "testchar_v01" / "video" / "buff_01" / "04_fighter_F_buf_test.bk2"
        movie.parent.mkdir(parents=True, exist_ok=True)
        movie.write_bytes(b"BIK")
        self.write_manifest("video", [dict(id="buff_01", kind="buff", processed=dict(frames=19),
                                           built=dict(kind="buff", status="encoded", file="output/testchar_v01/video/buff_01/04_fighter_F_buf_test.bk2",
                                                      target_verified=True))])
        self.assertEqual(video.module_status("testchar")["buff"][0], "done")

    def test_workbench_buff_registrations_count(self):
        self.fake_project()
        self.in_process()
        from dnfmodel import video
        report = self.work / "output" / "buff_v01" / "preview" / "encoding_report.json"
        report.parent.mkdir(parents=True)
        report.write_text("{}", "utf-8")
        wb = self.work / "design" / "testchar" / "workbench" / "buff.json"
        wb.parent.mkdir(parents=True, exist_ok=True)
        wb.write_text(json.dumps({"assets": [dict(id="portrait", encoding_report="output/buff_v01/preview/encoding_report.json")]}), "utf-8")
        self.assertEqual(video.module_status("testchar")["buff"][0], "done")

    def test_audio_status_needs_a_built_package(self):
        self.fake_project()
        self.in_process()
        from dnfmodel import audio
        self.assertEqual({k: v[0] for k, v in audio.module_status("testchar").items()}, {"voice": "todo", "sfx": "todo"})
        package = self.work / "output" / "testchar_v01" / "audio" / "A_testchar_Sound.npk"
        built = dict(package="output/testchar_v01/audio/A_testchar_Sound.npk", t="x")
        self.write_manifest("audio", [
            dict(slot="sounds/char/fighter/ft_1punch.ogg", category="voice", processed=dict(file="x.ogg"), built=built),
            dict(slot="sounds/char/fighter/effect/ft_hit.ogg", category="sfx", processed=None, built=None),
        ])
        state = audio.module_status("testchar")
        self.assertEqual(state["voice"][0], "in_progress", "package missing on disk")
        self.assertEqual(state["sfx"][0], "in_progress")
        package.parent.mkdir(parents=True)
        package.write_bytes(b"NPK")
        self.assertEqual(audio.module_status("testchar")["voice"][0], "done")


# ---------------------------------------------------------------- acceptance of 2d67 (output/accept-media-2d67/report.md)


def _sha(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class StoredNameTests(MediaWorkspace):
    """Finding 1: two imports in the same second used to share one stored file; the second overwrote the first."""

    def frozen_clock(self, *modules):
        for module in modules:
            for name, value in (("time.strftime", lambda *a, **k: "20261218-002732"), ("now", lambda: "2026-12-18T00:27:32+08:00")):
                target = f"{module.__name__}.{name}"
                try:
                    patcher = mock.patch(target, value)
                    patcher.start()
                except AttributeError:
                    continue
                self.addCleanup(patcher.stop)

    def test_two_still_imports_in_the_same_second_keep_both_files(self):
        """The CLI twice in a row, like the acceptance run, then the same with the clock frozen to one second."""
        from PIL import Image
        self.fake_project()
        first, second = self.base / "单张 测试卡.png", self.base / "单张 第二张.png"
        Image.new("RGB", (320, 480), (200, 40, 40)).save(first)
        Image.new("RGB", (240, 120), (40, 40, 200)).save(second)
        before = (_sha(first), _sha(second))
        rows = [self.json_cli("video", "import", "testchar", str(f), "--kind", "still") for f in (first, second)]
        self.in_process()
        from dnfmodel import video
        self.frozen_clock(video)
        rows += [video.import_file("testchar", f, "still") for f in (first, second)]
        sources = [r["source"] for r in rows]
        self.assertEqual(len(set(sources)), 4, sources)
        for row, original in zip(rows, (first, second, first, second)):
            self.assertEqual(_sha(self.work / row["source"]), _sha(original), row["id"])
        self.assertEqual((rows[2]["probe"]["width"], rows[3]["probe"]["width"]), (320, 240))
        self.assertEqual((_sha(first), _sha(second)), before, "the player's files are never changed")

    def test_generated_and_audio_sources_never_overwrite(self):
        self.fake_project()
        self.fake_media_client()
        self.in_process()
        from dnfmodel import audio, video
        self.frozen_clock(video, audio)
        clips = [video.generate("testchar", "buff", prompt="x", seconds=0.3) for _ in range(2)]
        self.assertNotEqual(clips[0]["source"], clips[1]["source"])
        self.assertTrue(all((self.work / c["source"]).stat().st_size for c in clips))
        # same original file name for two slots with the same stem: both stored copies survive
        folder_a, folder_b = self.base / "甲", self.base / "乙"
        folder_a.mkdir()
        folder_b.mkdir()
        _sine(folder_a / "台词.wav", 0.3)
        _sine(folder_b / "台词.wav", 0.7)
        a = audio.import_file("testchar", folder_a / "台词.wav", "sounds/char/fighter/ft_hit.ogg")
        b = audio.import_file("testchar", folder_b / "台词.wav", "sounds/char/fighter/effect/ft_hit.ogg")
        self.assertNotEqual(a["source"], b["source"])
        self.assertEqual(_sha(self.work / a["source"]), _sha(folder_a / "台词.wav"))
        self.assertEqual(_sha(self.work / b["source"]), _sha(folder_b / "台词.wav"))
        made = [audio.generate("testchar", "ft_1punch", "测试", "mock") for _ in range(2)]
        listing = {i["slot"]: i for i in audio.listing("testchar")["items"]}
        self.assertEqual(listing["sounds/char/fighter/ft_hit.ogg"]["source"], a["source"])
        self.assertTrue((self.work / made[0]["source"]).is_file() and (self.work / made[1]["source"]).is_file())
        self.assertNotEqual(made[0]["source"], made[1]["source"])


class TargetTests(MediaWorkspace):
    """Finding 2: a missing or another class's target used to be built and reported as done."""

    def setUp(self):
        super().setUp()
        self.fake_project()  # a female fighter (女格斗家, fighter)
        self.fake_media_client()
        self.no_rad = dict(DNFMODEL_RADVIDEO=str(self.base / "没有 RAD.exe"))

    def refused(self, *args, says=()):
        r = self.run_cli(*args, ok=False, env=self.no_rad)
        text = r.stdout + r.stderr
        self.assertEqual(r.returncode, 1, text)
        self.assertNotIn("Traceback", r.stderr)
        for part in ("--custom-path",) + tuple(says):
            self.assertIn(part, text)
        return text

    def build(self, *args):
        return json.loads(self.run_cli("video", "build", "testchar", *args, "--json", env=self.no_rad).stdout)

    def test_buff_name_must_be_in_the_class_list(self):
        self.json_cli("video", "import", "testchar", str(_clip(self.base / "演出 样品.mp4", 0.5)), "--kind", "buff")
        self.json_cli("video", "process", "testchar", "buff_01")
        self.refused("video", "build", "testchar", "buff_01", "--buff-name", "invalid_no_such_file_2d67.bk2", says=("没有",))
        text = self.refused("video", "build", "testchar", "buff_01", "--buff-name", "06_gunner_F_buf_meca.bk2", says=("女格斗家",))
        self.assertIn("gunner_at", text)
        self.assertIsNone(self.json_cli("video", "list", "testchar")["items"][0]["built"], "nothing recorded when refused")
        for bad in ("../逃出.bk2", "子目录/x.bk2", "x.mp4"):
            r = self.run_cli("video", "build", "testchar", "buff_01", "--buff-name", bad, "--custom-path", ok=False, env=self.no_rad)
            self.assertEqual(r.returncode, 1, bad)
        custom = self.build("buff_01", "--buff-name", "06_gunner_F_buf_meca.bk2", "--custom-path")
        self.assertFalse(custom["target_verified"])
        self.assertTrue(custom["target_problems"])
        own = self.build("buff_01", "--buff-name", "04_fighter_f_buf_test.bk2")
        self.assertTrue(own["target_verified"])
        self.assertEqual(own["target"], "04_fighter_F_buf_test.bk2", "the client's spelling is used")

    def test_image_targets_must_be_the_class_own(self):
        self.json_cli("video", "import", "testchar", str(_still(self.base / "插图 样品.png")), "--kind", "still")
        self.json_cli("video", "process", "testchar", "still_01")
        self.refused("video", "build", "testchar", "still_01", "--img-path", "sprite/interface/skillcutscene/ghostf_blade.img",
                     says=("女格斗家",))
        self.refused("video", "build", "testchar", "still_01", "--img-path", "sprite/interface/skillcutscene/fighter_nosuch.img",
                     says=("没有",))
        custom = self.build("still_01", "--img-path", "sprite/interface/skillcutscene/ghostf_blade.img", "--custom-path")
        self.assertFalse(custom["target_verified"])
        self.in_process()
        from dnfmodel import video
        self.assertEqual(video.module_status("testchar")["awakening_art"][0], "in_progress", "an unverified target is not done")
        self.assertIn("未核对", video.module_status("testchar")["awakening_art"][1])
        own = self.build("still_01", "--img-path", "sprite/interface/skillcutscene/fighter_grap.img")
        self.assertTrue(own["target_verified"] and own["readback_pixels_identical"])
        self.assertEqual(video.module_status("testchar")["awakening_art"][0], "done")
        self.json_cli("video", "import", "testchar", str(_clip(self.base / "切入 样品.mp4", 0.5)), "--kind", "cutin")
        self.json_cli("video", "process", "testchar", "cutin_01", "--frames", "3")
        self.refused("video", "build", "testchar", "cutin_01", "--img-path", "sprite/character/fighter/effect/cutin/atfighter_test_neo.img",
                     says=("女格斗家",))
        self.refused("video", "build", "testchar", "cutin_01", "--img-path", "sprite/character/swordman/effect/cutin/atsword_blade_neo.img")
        cut = self.build("cutin_01", "--img-path", "sprite/character/fighter/effect/cutin/fighter_test_neo.img")
        self.assertTrue(cut["target_verified"])
        self.assertEqual(cut["official"]["frame_count"], 3)

    def test_audio_path_of_another_class_needs_the_custom_flag(self):
        source = self.base / "台词 一.wav"
        _sine(source)
        text = self.refused("audio", "import", "testchar", str(source), "--slot", "sounds/char/swordman_f/sw_1atk_01.ogg",
                            says=("女格斗家", "swordman_f"))
        self.assertIn("fighter", text)
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"], [])
        custom = self.json_cli("audio", "import", "testchar", str(source), "--slot", "sounds/char/swordman_f/sw_1atk_01.ogg", "--custom-path")
        self.assertFalse(custom["path_verified"])
        self.assertIn("swordman_f", custom["target_problem"])
        own = self.json_cli("audio", "import", "testchar", str(source), "--slot", "sounds/char/fighter/ft_1punch.ogg")
        self.assertTrue(own["path_verified"])

    def test_unverified_targets_do_not_count_as_done(self):
        self.in_process()
        from dnfmodel import audio, video
        out = self.work / "output" / "testchar_v01" / "video"
        files = {}
        for item, name in (("buff_01", "06_gunner_F_buf_meca.bk2"), ("still_01", "A_testchar_still_01.NPK")):
            files[item] = out / item / name
            files[item].parent.mkdir(parents=True, exist_ok=True)
            files[item].write_bytes(b"x")
        rel = lambda p: p.relative_to(self.work).as_posix()  # noqa: E731
        buff = dict(kind="buff", status="encoded", file=rel(files["buff_01"]), target="06_gunner_F_buf_meca.bk2")
        still = dict(kind="still", package=rel(files["still_01"]), img_path="sprite/interface/skillcutscene/ghostf_blade.img")
        manifest = self.work / "design" / "testchar" / "video" / "manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)

        def write(flag):
            extra = {} if flag is None else dict(target_verified=flag)
            items = [dict(id="buff_01", kind="buff", processed=dict(frames=19), built=dict(buff, **extra)),
                     dict(id="still_01", kind="still", processed=dict(frames=1), built=dict(still, **extra))]
            manifest.write_text(json.dumps({"schema": 1, "items": items}), "utf-8")
            return video.module_status("testchar")

        state = write(False)
        self.assertEqual((state["buff"][0], state["awakening_art"][0]), ("in_progress", "in_progress"), state)
        state = write(None)  # built before targets were checked: judged by the class now
        self.assertEqual((state["buff"][0], state["awakening_art"][0]), ("in_progress", "in_progress"), state)
        self.assertEqual({k: write(True)[k][0] for k in ("buff", "awakening_art")}, {"buff": "done", "awakening_art": "done"})
        package = self.work / "output" / "testchar_v01" / "audio" / "A_testchar_Sound.npk"
        package.parent.mkdir(parents=True)
        package.write_bytes(b"NPK")
        built = dict(package=rel(package), t="x")
        (self.work / "design" / "testchar" / "audio").mkdir(parents=True)
        audio_manifest = self.work / "design" / "testchar" / "audio" / "manifest.json"
        audio_manifest.write_text(json.dumps({"schema": 1, "items": [
            dict(slot="sounds/char/swordman_f/sw_1atk_01.ogg", category="voice", processed=dict(file="x"), built=built, path_verified=False)]}), "utf-8")
        self.assertEqual(audio.module_status("testchar")["voice"][0], "in_progress", "only unverified paths: not done")
        self.assertIn("不计入", audio.module_status("testchar")["voice"][1])


class BudgetEstimateTests(MediaWorkspace):
    """Finding 3: with a money cap, a paid call without an estimate used to go through."""

    def test_cap_without_estimate_is_refused_before_any_adapter(self):
        self.fake_project()
        self.brief(budget_paid="cap", budget_cap_usd=1.0)
        template, counter = self.counter_command("video", f"import shutil; shutil.copy(r'{_clip(self.base / 'cmd.mp4', 0.5)}', out)")
        self.run_cli("video", "provider", "--set", "command", "--command", template, "--paid")
        r = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--confirm-paid", ok=False)
        self.assertIn("--estimate-usd", r.stdout + r.stderr)
        self.assertIn("--confirm-no-estimate", r.stdout + r.stderr)
        self.assertEqual(self.runs(counter), [], "refused before the stand-in runs")
        self.assertFalse((self.work / "design" / "testchar" / "costs.jsonl").exists())
        unconfirmed = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--confirm-no-estimate", ok=False)
        self.assertIn("--confirm-paid", unconfirmed.stdout + unconfirmed.stderr, "the exception never replaces --confirm-paid")
        r = self.json_cli("video", "generate", "testchar", "--kind", "buff", "--confirm-paid", "--confirm-no-estimate")
        self.assertIn("上限", r["meta"]["budget_note"])
        self.assertEqual(len(self.runs(counter)), 1)
        self.json_cli("video", "generate", "testchar", "--kind", "buff", "--confirm-paid", "--estimate-usd", "0.5")
        self.assertEqual(len(self.runs(counter)), 2)
        self.brief(budget_paid="none")
        r = self.run_cli("video", "generate", "testchar", "--kind", "buff", "--confirm-paid", "--confirm-no-estimate", ok=False)
        self.assertIn("budget.paid=ask", r.stdout + r.stderr)
        self.assertEqual(len(self.runs(counter)), 2)

    def test_in_process_cap_guard_for_audio_providers(self):
        """The acceptance guard.py pattern: adapters replaced by stand-ins that only record that they were reached."""
        self.fake_project()
        self.in_process()
        self.brief(budget_paid="cap", budget_cap_usd=1.0)
        from dnfmodel import audio, secrets, video
        from dnfmodel.common import UserError
        reached = []

        class Reached(Exception):
            pass

        def stand_in(name):
            def run(*a, **k):
                reached.append(name)
                raise Reached()
            return run

        for p in (mock.patch.dict(video.ADAPTERS, {"command": stand_in("video command"), "comfyui": stand_in("comfyui")}),
                  mock.patch.object(audio.CommandProvider, "__init__", stand_in("audio command")),
                  mock.patch.object(audio.ElevenLabsProvider, "__init__", stand_in("elevenlabs")),
                  mock.patch.object(secrets, "get", stand_in("key")), mock.patch("urllib.request.urlopen", stand_in("http"))):
            p.start()
            self.addCleanup(p.stop)
        audio.save_provider("audio", provider="command", command="tool {out}", paid=True)
        audio.save_provider("video", provider="command", paid=True)
        slot = "sounds/char/fighter/ft_1punch.ogg"
        calls = [lambda **k: audio.generate("testchar", slot, "x", "elevenlabs", custom_path=True, **k),
                 lambda **k: audio.generate("testchar", slot, "x", "command", custom_path=True, **k),
                 lambda **k: video.generate("testchar", "buff", prompt="x", provider_name="comfyui", **k),
                 lambda **k: video.generate("testchar", "buff", prompt="x", provider_name="command", **k)]
        for call in calls:
            with self.assertRaises(UserError) as caught:
                call(confirm_paid=True)
            self.assertIn("--estimate-usd", str(caught.exception))
        self.assertEqual(reached, [])
        for call in calls:
            with self.assertRaises(Reached):
                call(confirm_paid=True, confirm_no_estimate=True)
        for call in calls:
            with self.assertRaises(Reached):
                call(confirm_paid=True, estimate_usd=0.5)
        self.assertEqual(len(reached), 8)
        self.assertNotIn("key", reached)
        self.assertNotIn("http", reached)


if __name__ == "__main__":
    unittest.main()
