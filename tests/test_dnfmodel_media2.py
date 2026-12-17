"""dnfmodel audio/video, round P2: provider plumbing, player files, replace/undo, resource checks, the inbox, docs.

Every outside service is a local double on 127.0.0.1 (a fake ElevenLabs that can fail on purpose) or a stand-in
function; no real paid service, key or model is used. DNFMODEL_SECRET_STORE=off keeps the machine's credential store
out of every run, so a key saved there can never reach a test. The `media` command is run through a wrapper that adds it
to cli.COMMAND_MODULES when the main session has not registered it yet.
"""
from __future__ import annotations

import http.server
import json
import re
import shlex
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    from tests.test_dnfmodel import ROOT, _sine
    from tests.test_dnfmodel_media import FFMPEG, SYSTEM_PATH, MediaWorkspace, _clip, _serve, _still, _stop
except ImportError:  # run from inside tests/
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_dnfmodel import ROOT, _sine
    from test_dnfmodel_media import FFMPEG, SYSTEM_PATH, MediaWorkspace, _clip, _serve, _still, _stop

sys.path.insert(0, str(ROOT / "scripts"))

WRAPPER = ("import sys; sys.path.insert(0, sys.argv[1]); from dnfmodel import cli\n"
           "if 'media' not in cli.COMMAND_MODULES: cli.COMMAND_MODULES = tuple(cli.COMMAND_MODULES) + ('media',)\n"
           "raise SystemExit(cli.main(sys.argv[2:]))\n")
KEY = "sk_test_fake_DO_NOT_PRINT_0123456789"


class Eleven(http.server.BaseHTTPRequestHandler):
    """A fake ElevenLabs. plan: list of answers, one per request, the last repeated: ("audio",), ("status", code, body),
    ("json",), ("empty",), ("slow", seconds). hits counts requests."""
    plan = [("audio",)]
    hits: list = []

    def log_message(self, *a):
        pass

    def _answer(self):
        type(self).hits.append((self.command, self.path, self.headers.get("xi-api-key")))
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        step = type(self).plan[min(len(type(self).hits) - 1, len(type(self).plan) - 1)]
        if step[0] == "slow":
            time.sleep(step[1])
            step = ("audio",)
        if step[0] == "audio":
            import os
            import tempfile
            handle, name = tempfile.mkstemp(suffix=".wav")
            os.close(handle)
            _sine(name, 0.4, 44100)
            body, kind, code = Path(name).read_bytes(), "audio/wav", 200
            os.unlink(name)
        elif step[0] == "json":
            body, kind, code = b'{"detail": {"status": "ok", "message": "queued"}}', "application/json", 200
        elif step[0] == "empty":
            body, kind, code = b"", "audio/mpeg", 200
        else:
            body, kind, code = step[2].encode("utf-8"), "application/json", step[1]
        try:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            if code == 429:
                self.send_header("Retry-After", "0")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, OSError):
            pass

    do_POST = do_GET = _answer


class Base(MediaWorkspace):
    def setUp(self):
        super().setUp()
        self.env["DNFMODEL_SECRET_STORE"] = "off"
        self.env.pop("DNFMODEL_FFMPEG", None)

    def media(self, *args, ok=True, env=None):
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", WRAPPER, str(ROOT / "scripts"), "media", *args], capture_output=True,
                           text=True, encoding="utf-8", env=dict(self.env, **(env or {})), cwd=self.base, timeout=600)
        if ok and r.returncode:
            self.fail(f"media {args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def media_json(self, *args, env=None):
        return json.loads(self.media(*args, "--json", env=env).stdout)

    def eleven(self, *plan):
        handler = type("E", (Eleven,), dict(plan=list(plan) or [("audio",)], hits=[]))
        server = _serve(handler)
        self.addCleanup(_stop, server)
        return handler, dict(ELEVENLABS_API_KEY=KEY, DNFMODEL_ELEVENLABS_BASE_URL=f"http://127.0.0.1:{server.server_port}")

    def costs(self, pid="testchar"):
        path = self.work / "design" / pid / "costs.jsonl"
        return [json.loads(x) for x in path.read_text("utf-8").splitlines()] if path.exists() else []

    def say(self, *args, env=None):
        """audio generate with ElevenLabs for the fighter's own punch sound (fake client)."""
        return ("audio", "generate", "testchar", "--slot", "ft_1punch", "--text", "看招", "--provider", "elevenlabs",
                "--voice", "licensed-voice", *args)


# ---------------------------------------------------------------- 1. paid service: consent, budget, estimate, retries


class PaidServiceTests(Base):
    def setUp(self):
        super().setUp()
        self.fake_project()
        self.fake_media_client()
        self.media("net", "audio", "--retries", "2", "--backoff", "0", "--timeout", "1")

    def test_consent_refused_before_any_request(self):
        handler, env = self.eleven()
        r = self.run_cli(*self.say(), ok=False, env=env)
        self.assertIn("--confirm-paid", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(handler.hits, [])
        self.brief(budget_paid="none")
        r = self.run_cli(*self.say("--confirm-paid", "--estimate-usd", "0.01"), ok=False, env=env)
        self.assertIn("不用付费服务", r.stderr)
        self.assertEqual(handler.hits, [], "the saved 'no paid services' decision wins over --confirm-paid")
        self.assertEqual(self.costs(), [])

    def test_saved_price_estimates_and_cap_refuses_over_budget(self):
        handler, env = self.eleven()
        self.brief(budget_paid="cap", budget_cap_usd=0.002)
        self.media("price", "audio", "elevenlabs", "--usd-per-1k-chars", "1.0")  # 2 characters: 0.002 USD per call
        first = json.loads(self.run_cli(*self.say("--confirm-paid", "--json"), env=env).stdout)
        self.assertEqual(first["meta"]["estimate_usd"], 0.002)
        self.assertIn("单价", first["meta"]["estimate_how"])
        self.assertEqual(len(handler.hits), 1)
        over = self.run_cli(*self.say("--confirm-paid"), ok=False, env=env)
        self.assertIn("上限", over.stderr)
        self.assertIn("budget.cap_usd", over.stderr)
        self.assertEqual(len(handler.hits), 1, "over the cap: refused before the request")
        rows = self.costs()
        self.assertEqual([(r["status"], r["estimate_usd"]) for r in rows], [("ok", 0.002)])
        summary = self.media_json("costs", "testchar")
        self.assertEqual((summary["calls"], summary["estimated_usd"], summary["failed"]), (1, 0.002, 0))

    def test_cap_without_any_estimate_needs_explicit_consent(self):
        handler, env = self.eleven()
        self.brief(budget_paid="cap", budget_cap_usd=1.0)
        r = self.run_cli(*self.say("--confirm-paid"), ok=False, env=env)
        self.assertIn("--confirm-no-estimate", r.stderr)
        self.assertEqual(handler.hits, [])
        ok = json.loads(self.run_cli(*self.say("--confirm-paid", "--confirm-no-estimate", "--json"), env=env).stdout)
        self.assertIn("未核对上限", ok["meta"]["budget_note"])
        self.assertEqual(len(handler.hits), 1)
        self.assertEqual(self.media_json("costs", "testchar")["unestimated"], 1)

    def test_server_errors_are_retried_a_bounded_number_of_times_then_explained(self):
        handler, env = self.eleven(("status", 503, f'{{"detail": "overloaded, key {KEY}"}}'))
        r = self.run_cli(*self.say("--confirm-paid", "--estimate-usd", "0.01"), ok=False, env=env)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(len(handler.hits), 3, "1 try + 2 retries, then stop")
        for words in ("共尝试 3 次", "503", "没有生成文件", "账单"):
            self.assertIn(words, r.stderr)
        self.assertNotIn(KEY, r.stderr, "a key echoed by the service is never shown")
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"], [], "nothing registered")
        rows = self.costs()
        self.assertEqual([(x["status"], x["attempts"]) for x in rows], [("failed", 3)])
        self.assertNotIn("estimate_usd", rows[0], "a failure is not counted as spending")
        self.assertEqual(rows[0]["estimate_usd_if_charged"], 0.01)
        for path in self.work.rglob("*.json*"):
            self.assertNotIn(KEY, path.read_text("utf-8", "ignore"), path)

    def test_client_errors_are_not_retried(self):
        handler, env = self.eleven(("status", 401, '{"detail": "invalid api key"}'))
        r = self.run_cli(*self.say("--confirm-paid", "--estimate-usd", "0.01"), ok=False, env=env)
        self.assertEqual(len(handler.hits), 1)
        self.assertIn("密钥无效", r.stderr)
        self.assertIn("dnfmodel secret set elevenlabs", r.stderr)
        handler, env = self.eleven(("status", 401, '{"detail": {"status": "quota_exceeded"}}'))
        r = self.run_cli(*self.say("--confirm-paid", "--estimate-usd", "0.01"), ok=False, env=env)
        self.assertEqual(len(handler.hits), 1)
        self.assertIn("额度", r.stderr)

    def test_rate_limit_then_success(self):
        handler, env = self.eleven(("status", 429, '{"detail": "too many concurrent requests"}'), ("audio",))
        r = json.loads(self.run_cli(*self.say("--confirm-paid", "--estimate-usd", "0.01", "--json"), env=env).stdout)
        self.assertEqual(len(handler.hits), 2)
        self.assertEqual(r["meta"]["attempts"], 2)
        self.assertEqual([(x["status"], x["attempts"]) for x in self.costs()], [("ok", 2)])

    def test_a_reply_that_is_not_audio_is_an_error_not_a_file(self):
        for plan, words in ((("json",), "不是音频"), (("empty",), "空内容")):
            handler, env = self.eleven(plan)
            r = self.run_cli(*self.say("--confirm-paid", "--estimate-usd", "0.01"), ok=False, env=env)
            self.assertIn(words, r.stderr)
            self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"], [])
        sources = self.work / "design" / "testchar" / "audio" / "sources"
        self.assertEqual([p.name for p in sources.glob("*")] if sources.exists() else [], [], "no half-written file left")

    def test_timeout_per_attempt(self):
        handler, env = self.eleven(("slow", 3))
        self.media("net", "audio", "--retries", "1", "--timeout", "1", "--backoff", "0")
        started = time.monotonic()
        r = self.run_cli(*self.say("--confirm-paid", "--estimate-usd", "0.01"), ok=False, env=env)
        self.assertLess(time.monotonic() - started, 60)
        self.assertIn("等了 1 秒没有回应", r.stderr)
        self.assertIn("共尝试 2 次", r.stderr)

    def test_retry_limits_are_clamped(self):
        net = self.media_json("net", "audio", "--retries", "50", "--timeout", "0")
        self.assertEqual((net["retries"], net["timeout"]), (5, 1.0))

    def test_in_process_retry_policy(self):
        """with_retries: retryable errors retried, others not, Retry-After honoured; sleep is injectable."""
        self.in_process()
        from dnfmodel import secrets
        # A paid call allowed by an earlier in-process test (test_dnfmodel_media) but never made leaves its attempt budget
        # behind; it belongs to that call, not to this one.
        secrets._ATTEMPT_BUDGET["left"] = None
        waits, calls = [], []

        def flaky(timeout):
            calls.append(timeout)
            if len(calls) < 3:
                raise secrets.ServiceError("忙", retryable=True, retry_after=0.5 if len(calls) == 1 else None)
            return "ok"

        result, attempts = secrets.with_retries(flaky, "测试服务", dict(retries=2, timeout=7.0, backoff=1.0), waits.append)
        self.assertEqual((result, attempts, calls, waits), ("ok", 3, [7.0, 7.0, 7.0], [0.5, 2.0]))
        calls.clear()

        def broken(timeout):
            calls.append(timeout)
            raise secrets.ServiceError("参数错误", retryable=False, status=422)

        with self.assertRaises(secrets.ServiceError) as caught:
            secrets.with_retries(broken, "测试服务", dict(retries=4, timeout=1.0, backoff=0.0), waits.append)
        self.assertEqual((len(calls), caught.exception.attempts), (1, 1))
        self.assertIn("没有重试", str(caught.exception))


# ---------------------------------------------------------------- 1b. no key: the basic character work is untouched


class NoKeyTests(Base):
    def test_without_any_key_the_basic_flow_is_unaffected(self):
        self.fake_project()
        baseline = self.run_cli("doctor", "--json", ok=False)
        self.run_cli("audio", "provider", "--set", "elevenlabs", "--voice", "v1")
        after = self.run_cli("doctor", "--json", ok=False)
        self.assertEqual(after.returncode, baseline.returncode, "a chosen paid voice service without a key never fails doctor")
        self.assertIn("未配置", self.run_cli("secret", "status").stdout)
        status = self.json_cli("status", "testchar")
        self.assertIsInstance(status, dict)
        self.json_cli("video", "plan", "testchar", "--kind", "buff")
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"], [])
        r = self.run_cli("audio", "generate", "testchar", "--slot", "sounds/char/fighter/ft_1punch.ogg", "--custom-path",
                         "--text", "x", "--confirm-paid", ok=False, env=dict(DNFMODEL_ELEVENLABS_BASE_URL="http://127.0.0.1:9"))
        self.assertIn("dnfmodel secret set elevenlabs", r.stderr)
        self.assertIn("没有发出任何请求", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(self.costs(), [], "no call, no cost line")
        self.assertEqual(self.json_cli("status", "testchar").get("stage"), status.get("stage"))

    def test_secret_store_can_be_switched_off(self):
        self.in_process()
        from dnfmodel import secrets
        with mock.patch.dict("os.environ", {"DNFMODEL_SECRET_STORE": "off"}, clear=False), \
                mock.patch.object(secrets, "_store_get", side_effect=AssertionError("store read")):
            import os
            os.environ.pop("ELEVENLABS_API_KEY", None)
            self.assertIsNone(secrets.get("elevenlabs"))
            self.assertFalse(secrets.status("elevenlabs")["configured"])


# ---------------------------------------------------------------- 2. player audio files


class PlayerAudioTests(Base):
    def setUp(self):
        super().setUp()
        self.fake_project()
        self.fake_media_client()

    def test_probe_tells_what_a_file_needs(self):
        wav = self.base / "台词 一.wav"
        _sine(wav)
        r = self.media_json("probe", str(wav))
        self.assertEqual((r["type"], r["container"], r["readable"], r["game_format"]), ("audio", "wav", True, False))
        self.assertIn("Ogg Vorbis", "".join(r["steps"]))
        junk = self.base / "录音.amr"
        junk.write_bytes(b"#!AMR\n" + bytes(range(200)))
        r = self.media_json("probe", str(junk))
        self.assertFalse(r["readable"])
        self.assertIn("WAV", r["fix"])
        clip = _clip(self.base / "演出.mp4", 0.5)
        r = self.media_json("probe", str(clip))
        self.assertEqual(r["type"], "video")
        self.assertIn("洋红", r["background"])

    def test_without_ffmpeg_unreadable_audio_and_encoding_say_what_to_do(self):
        env = dict(PATH=SYSTEM_PATH, LOCALAPPDATA=str(self.base / "没有 本地"), DNFMODEL_FFMPEG="")
        junk = self.base / "录音.amr"
        junk.write_bytes(b"#!AMR\n" + bytes(range(200)))
        r = self.run_cli("audio", "import", "testchar", str(junk), "--slot", "ft_1punch", ok=False, env=env)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        for words in ("FFmpeg", "winget install Gyan.FFmpeg", "WAV"):
            self.assertIn(words, r.stderr)
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"], [])
        wav = self.base / "台词 一.wav"
        _sine(wav)
        probe = self.media_json("probe", str(wav), env=env)
        if probe["encoder"] is None:  # the usual case: PyAV refuses its experimental vorbis encoder
            self.assertIn("winget install Gyan.FFmpeg", probe["fix"])
            self.assertFalse(probe["ok"])

    @unittest.skipUnless(FFMPEG, "需要 FFmpeg")
    def test_a_file_pyav_cannot_read_is_converted_with_ffmpeg(self):
        self.in_process()
        from dnfmodel import audio
        from dnfmodel.common import UserError
        wav = self.base / "台词.wav"
        _sine(wav)
        real = audio.decode

        def picky(source):  # PyAV "cannot read" the player's copy; FFmpeg's WAV is fine
            if not isinstance(source, (bytes, bytearray)) and "_converted" not in Path(source).name:
                raise UserError("unsupported codec")
            return real(source)

        with mock.patch.object(audio, "decode", picky), mock.patch.dict("os.environ", {"DNFMODEL_FFMPEG": FFMPEG}):
            item = audio.import_file("testchar", wav, "ft_1punch")
        self.assertIn("_converted", item["source"])
        self.assertEqual(item["meta"]["converted_by"], "ffmpeg")
        self.assertTrue((self.work / item["meta"]["converted_from"]).is_file(), "the copy of the player's file is kept")

    def test_same_second_imports_to_one_slot_keep_every_file(self):
        self.in_process()
        from dnfmodel import audio
        with mock.patch("time.strftime", lambda *a, **k: "20261218-010101"):
            wav = self.base / "台词.wav"
            _sine(wav)
            rows = [audio.import_file("testchar", wav, "ft_1punch") for _ in range(3)]
        sources = [r["source"] for r in rows]
        self.assertEqual(len(set(sources)), 3, sources)
        self.assertTrue(all((self.work / s).is_file() for s in sources))
        history = audio.history("testchar")
        self.assertEqual([h["op"] for h in history], ["set", "replace", "replace"])

    def test_sound_map_groups_and_cross_class_items(self):
        from dnf_resources import write_npk
        pack = self.base / "假 客户端" / "SoundPacks" / "sounds_char_fighter.npk"
        pack.write_bytes(write_npk([(p, b"OggS-not-real") for p in (
            "sounds/char/fighter/ft_1atk_01.ogg", "sounds/char/fighter/ft_1atk_02.ogg", "sounds/char/fighter/ft_dmg_01.ogg",
            "sounds/char/fighter/ft_skill_tiger.ogg")]))
        (pack.parent / "sounds_char_fighter_effect.npk").write_bytes(write_npk([(p, b"OggS-not-real") for p in (
            "sounds/char/fighter/effect/ft_punch_hit.ogg", "sounds/char/fighter/effect/ft_tiger_boom.ogg",
            "sounds/char/fighter/effect/ft_damage.ogg")]))
        wav = self.base / "台词.wav"
        _sine(wav)
        self.json_cli("audio", "import", "testchar", str(wav), "--slot", "ft_1atk_01")
        self.json_cli("audio", "import", "testchar", str(wav), "--slot", "sounds/char/swordman_f/sw_1atk_01.ogg", "--custom-path")
        m = self.media_json("map", "testchar")
        groups = {g["id"]: g for g in m["groups"]}
        self.assertEqual(set(groups), {"voice", "attack_sfx", "skill_sfx", "hurt"})
        flat = {g: [v for e in groups[g]["events"] for v in e["variants"]] for g in groups}
        self.assertIn("sounds/char/fighter/ft_dmg_01.ogg", flat["hurt"])
        self.assertIn("sounds/char/fighter/effect/ft_damage.ogg", flat["hurt"])
        self.assertIn("sounds/char/fighter/effect/ft_punch_hit.ogg", flat["attack_sfx"])
        self.assertIn("sounds/char/fighter/effect/ft_tiger_boom.ogg", flat["skill_sfx"])
        self.assertIn("sounds/char/fighter/ft_skill_tiger.ogg", flat["voice"])
        self.assertEqual(groups["voice"]["partial"], ["ft_1atk"], "one of two variants replaced")
        self.assertEqual([u["slot"] for u in m["unchecked"]], ["sounds/char/swordman_f/sw_1atk_01.ogg"])
        self.assertIn("swordman_f", m["unchecked"][0]["problem"])
        text = self.media("map", "testchar").stdout
        self.assertIn("还差 ft_1atk_02.ogg", text)
        self.assertIn("未核对", text)
        only = self.media_json("map", "testchar", "--group", "受击音效")
        self.assertEqual([g["id"] for g in only["groups"]], ["hurt"])

    def test_sound_map_without_a_client_says_so(self):
        self.env["DNF_IMAGEPACKS2"] = str(self.base / "没有游戏" / "ImagePacks2")
        r = self.media("map", "testchar", ok=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("客户端", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


# ---------------------------------------------------------------- 2b. replace and undo for audio


class AudioUndoTests(Base):
    def setUp(self):
        super().setUp()
        self.fake_project()
        self.fake_media_client()
        self.first, self.second = self.base / "第一版.wav", self.base / "第二版.wav"
        _sine(self.first, 0.3)
        _sine(self.second, 0.8)

    def test_undo_replace_revert_without_packages(self):
        a = self.json_cli("audio", "import", "testchar", str(self.first), "--slot", "ft_1punch")
        b = self.json_cli("audio", "import", "testchar", str(self.second), "--slot", "ft_1punch")
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"][0]["source"], b["source"])
        r = self.media_json("undo", "testchar", "ft_1punch")
        self.assertEqual(r["kind"], "audio")
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"][0]["source"], a["source"])
        self.assertTrue((self.work / b["source"]).is_file(), "the undone file stays")
        self.media("revert", "testchar", "ft_1punch")
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"], [], "back to the game's own sound")
        self.media("undo", "testchar")  # undo the revert
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"][0]["source"], a["source"])
        self.media("undo", "testchar", "--audio")  # undo the first import: original again
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"], [])
        none = self.media("undo", "testchar", "--audio", ok=False)
        self.assertIn("没有可以撤销", none.stderr)
        ops = [(h["op"], bool(h["undone"])) for h in self.media_json("history", "testchar")]
        self.assertEqual(ops, [("set", True), ("replace", True), ("undo", False), ("revert", True), ("undo", False), ("undo", False)])

    @unittest.skipUnless(FFMPEG, "打包前需要可用的 Vorbis 编码（FFmpeg）")
    def test_undo_after_build_sets_the_old_package_aside_and_rebuilds(self):
        env = dict(DNFMODEL_FFMPEG=FFMPEG)
        self.json_cli("audio", "import", "testchar", str(self.first), "--slot", "ft_1punch")
        self.run_cli("audio", "process", "testchar", "--no-match", env=env)
        first = self.json_cli("audio", "build", "testchar")
        self.json_cli("audio", "import", "testchar", str(self.second), "--slot", "ft_1punch")
        self.run_cli("audio", "process", "testchar", "--no-match", env=env)
        second = json.loads(self.run_cli("audio", "build", "testchar", "--json", env=env).stdout)
        self.assertNotEqual(first["sha256"], second["sha256"])
        r = self.media_json("undo", "testchar", "ft_1punch", env=env)
        self.assertTrue(any("old" in n for n in r["notes"]), r["notes"])
        self.assertTrue(any("重新打包" in n for n in r["notes"]), r["notes"])
        out = self.work / "output" / "testchar_v01" / "audio"
        self.assertEqual(len(list((out / "old").glob("*.npk"))), 1, "the replaced package is kept, not deleted")
        from dnf_resources import read_npk
        package = out / "A_testchar_Sound.npk"
        entry = read_npk(package)[0]
        with package.open("rb") as stream:
            stream.seek(entry["offset"])
            blob = stream.read(entry["length"])
        item = self.json_cli("audio", "list", "testchar")["items"][0]
        self.assertEqual(blob, (self.work / item["processed"]["file"]).read_bytes(), "the rebuilt package holds the first version")
        self.in_process()
        from dnfmodel import audio
        self.assertEqual(audio.module_status("testchar")["voice"][0], "done")
        self.media("revert", "testchar", "ft_1punch", env=env)
        self.assertFalse(package.exists(), "nothing replaced: no package left where export looks")
        self.assertEqual(audio.module_status("testchar")["voice"][0], "todo")


# ---------------------------------------------------------------- 3. video: Buff still, checks, replace and undo, inbox


class VideoCheckTests(Base):
    def setUp(self):
        super().setUp()
        self.fake_project()

    def test_buff_from_a_still_picture(self):
        """A Buff illustration from one PNG: 19 identical frames on the verified canvas, transparency kept."""
        self.json_cli("video", "import", "testchar", str(_still(self.base / "Buff 立绘.png")), "--kind", "buff")
        p = self.json_cli("video", "process", "testchar", "buff_01")
        self.assertEqual((p["processed"]["frames"], tuple(p["processed"]["size"])), (19, (470, 668)))
        self.assertEqual(len(set(p["processed"]["frame_sha256"])), 1)
        rows = {r["name"]: r for r in self.media_json("check", "testchar", "buff_01")[0]["rows"]}
        self.assertEqual(rows["透明背景"]["status"], "ok")
        self.assertEqual(rows["画布尺寸"]["status"], "ok")
        self.assertEqual(rows["帧率"]["status"], "ok")
        self.assertEqual(rows["Bink 编码器"]["status"], "missing", "no encoder is 'missing data', never a pass")

    def test_opaque_and_empty_frames_are_reported(self):
        self.json_cli("video", "import", "testchar", str(_clip(self.base / "演出.mp4", 0.5)), "--kind", "cutin")
        self.json_cli("video", "process", "testchar", "cutin_01", "--key", "none", "--frames", "3")
        rows = {r["name"]: r for r in self.media_json("check", "testchar", "cutin_01")[0]["rows"]}
        self.assertEqual(rows["透明背景"]["status"], "warn")
        self.assertIn("方形背景", rows["透明背景"]["detail"])
        self.assertEqual(rows["帧数"]["status"], "missing", "the official frame count is only known at build time")
        r = self.run_cli("video", "process", "testchar", "cutin_01", "--key", "white", "--tolerance", "0", "--softness", "1",
                         "--frames", "3", ok=False)
        self.assertNotIn("Traceback", r.stderr)
        text = self.media("check", "testchar").stdout
        self.assertIn("觉醒切入动画", text)

    def test_long_source_and_small_source_warn(self):
        self.json_cli("video", "import", "testchar", str(_clip(self.base / "长.mp4", 5, size=(160, 120))), "--kind", "buff")
        self.json_cli("video", "process", "testchar", "buff_01")
        rows = {r["name"]: r for r in self.json_cli("video", "list", "testchar")["items"][0]["checks"]["rows"]}
        self.assertEqual(rows["时长"]["status"], "warn")
        self.assertEqual(rows["清晰度"]["status"], "warn")


class VideoUndoTests(Base):
    def setUp(self):
        super().setUp()
        self.fake_project()
        self.fake_media_client()
        self.target = "sprite/interface/skillcutscene/fighter_grap.img"

    def exported_reports(self):
        return sorted(p.parent.name for p in (self.work / "output" / "testchar_v01" / "video").glob("*/build_report.json"))

    def still(self, name, color):
        from PIL import Image, ImageDraw
        im = Image.new("RGBA", (300, 240), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((60, 20, 240, 230), fill=color)
        im.save(self.base / name)
        return self.json_cli("video", "import", "testchar", str(self.base / name), "--kind", "still")["id"]

    def test_one_current_replacement_per_target_and_undo(self):
        first = self.still("一版.png", (230, 180, 90, 255))
        self.json_cli("video", "process", "testchar", first)
        a = self.json_cli("video", "build", "testchar", first, "--img-path", self.target)
        second = self.still("二版.png", (90, 180, 230, 255))
        self.json_cli("video", "process", "testchar", second)
        b = self.json_cli("video", "build", "testchar", second, "--img-path", self.target)
        self.assertEqual(b["replaced_items"], [first])
        self.assertEqual(self.exported_reports(), [second], "export only sees the current replacement")
        self.assertTrue(list((self.work / "output" / "testchar_v01" / "video" / first / "old").rglob("*.NPK")), "kept, not deleted")
        r = self.media_json("undo", "testchar", self.target)
        self.assertEqual(r["kind"], "video")
        self.assertEqual(self.exported_reports(), [first])
        self.assertTrue((self.work / a["package"]).is_file())
        items = {i["id"]: i for i in self.json_cli("video", "list", "testchar")["items"]}
        self.assertIsNotNone(items[first]["built"])
        self.assertIsNone(items[second]["built"])
        self.in_process()
        from dnfmodel import video
        self.assertEqual(video.module_status("testchar")["awakening_art"][0], "done")
        self.media("undo", "testchar", first)  # the first build itself: back to the game's own picture
        self.assertEqual(self.exported_reports(), [])
        self.assertEqual(video.module_status("testchar")["awakening_art"][0], "in_progress")

    def test_rebuild_and_reprocess_keep_the_previous_build(self):
        first = self.still("一版.png", (230, 180, 90, 255))
        self.json_cli("video", "process", "testchar", first)
        one = self.json_cli("video", "build", "testchar", first, "--img-path", self.target)
        self.json_cli("video", "process", "testchar", first, "--size", "400x300")
        self.in_process()
        from dnfmodel import video
        state = video.module_status("testchar")["awakening_art"]
        self.assertEqual(state[0], "in_progress", "reprocessed after the build: not done until rebuilt")
        self.assertIn("重新打包", state[1])
        two = self.json_cli("video", "build", "testchar", first, "--img-path", self.target)
        self.assertNotEqual(one["sha256"], two["sha256"])
        self.media("undo", "testchar", first)
        from dnfmodel.common import sha256
        self.assertEqual(sha256(self.work / one["package"]), one["sha256"], "the first build is back")

    def test_remove_and_undo_an_import_ids_are_never_reused(self):
        first = self.still("一版.png", (230, 180, 90, 255))
        self.json_cli("video", "process", "testchar", first)
        self.json_cli("video", "build", "testchar", first, "--img-path", self.target)
        self.media("remove", "testchar", first)
        self.assertEqual(self.json_cli("video", "list", "testchar")["items"], [])
        self.assertEqual(self.exported_reports(), [])
        second = self.still("二版.png", (90, 180, 230, 255))
        self.assertNotEqual(second, first)
        self.media("undo", "testchar", first)
        ids = [i["id"] for i in self.json_cli("video", "list", "testchar")["items"]]
        self.assertEqual(sorted(ids), sorted([first, second]))
        self.assertEqual(self.exported_reports(), [first])

    def test_projects_are_isolated(self):
        self.fake_project("other")
        first = self.still("一版.png", (230, 180, 90, 255))
        self.json_cli("video", "process", "testchar", first)
        self.json_cli("video", "build", "testchar", first, "--img-path", self.target)
        r = self.media("undo", "other", ok=False)
        self.assertIn("没有可以撤销", r.stderr)
        self.assertEqual(self.exported_reports(), [first])
        self.assertEqual(self.json_cli("video", "list", "other")["items"], [])


class InboxTests(Base):
    def test_files_made_elsewhere_are_imported_once(self):
        self.fake_project()
        first = self.media_json("inbox", "testchar")
        self.assertEqual(first["imported"], [])
        box = self.work / first["folder"]
        self.assertTrue((box / "buff" / "说明.txt").is_file())
        self.assertIn("470×668", (box / "buff" / "说明.txt").read_text("utf-8"))
        _clip(box / "buff" / "网页 生成.mp4", 0.5)
        _still(box / "still" / "插图.png")
        (box / "cutin" / "说明书.pdf").write_bytes(b"%PDF")
        (box / "cutin" / "坏的.mp4").write_bytes(b"not a video")
        r = self.media_json("inbox", "testchar")
        self.assertEqual(sorted(i["kind"] for i in r["imported"]), ["buff", "still"])
        reasons = {x["file"]: x["reason"] for x in r["skipped"]}
        self.assertIn("不是视频或图片", reasons["说明书.pdf"])
        self.assertIn("坏的.mp4", reasons)
        again = self.media_json("inbox", "testchar")
        self.assertEqual(again["imported"], [], "each file once")
        self.assertTrue((box / "buff" / "网页 生成.mp4").is_file(), "the player's file stays where it was")
        self.assertEqual(len(self.json_cli("video", "list", "testchar")["items"]), 2)


# ---------------------------------------------------------------- provider interfaces


class ProviderInterfaceTests(Base):
    def test_registered_paid_video_adapter_passes_the_guard_and_the_log(self):
        self.fake_project()
        self.in_process()
        from dnfmodel import audio, video
        from dnfmodel.common import UserError
        reached = []

        def fake_cloud(cfg, prompt, image, out, seconds, s):
            reached.append(prompt)
            Path(out).write_bytes(_clip(self.base / "云.mp4", 0.3).read_bytes())
            return dict(job="j1", attempts=1)

        video.register_adapter("cloudtest", fake_cloud, paid=True)
        self.addCleanup(lambda: (video.ADAPTERS.pop("cloudtest", None), video.INHERENTLY_PAID.discard("cloudtest")))
        with self.assertRaises(UserError):
            video.generate("testchar", "buff", prompt="x", provider_name="cloudtest")
        self.assertEqual(reached, [])
        audio.save_provider("video", prices={"cloudtest": {"usd_per_second": 0.25}})
        item = video.generate("testchar", "buff", prompt="x", provider_name="cloudtest", seconds=2, confirm_paid=True)
        self.assertEqual((reached, item["meta"]["estimate_usd"]), (["x"], 0.5))
        self.assertEqual([(r["kind"], r["provider"], r["estimate_usd"]) for r in self.costs()], [("video", "cloudtest", 0.5)])

        def failing(cfg, prompt, image, out, seconds, s):
            from dnfmodel import secrets
            raise secrets.ServiceError("云服务 500", retryable=True, attempts=3)

        video.register_adapter("cloudtest", failing, paid=True)
        with self.assertRaises(UserError):
            video.generate("testchar", "buff", prompt="x", provider_name="cloudtest", seconds=2, confirm_paid=True)
        self.assertEqual(self.costs()[-1]["status"], "failed")
        self.assertEqual(self.costs()[-1]["attempts"], 3)
        self.assertEqual(len(self.json_cli("video", "list", "testchar")["items"]), 1)

    def test_registered_audio_provider(self):
        self.fake_project()
        self.fake_media_client()
        self.in_process()
        from dnfmodel import audio

        class Local(audio.Provider):
            name = "localtts"

            def generate(self, mode, text, out, **opts):
                _sine(out, 0.3)
                return dict(engine="test")

        audio.register_provider(Local)
        self.addCleanup(audio.PROVIDERS.pop, "localtts", None)
        item = audio.generate("testchar", "ft_1punch", "你好", "localtts")
        self.assertEqual((item["provider"], item["meta"]["engine"]), ("localtts", "test"))
        self.assertEqual(self.costs(), [], "a free provider logs no cost")
        with self.assertRaises(ValueError):
            audio.register_provider(object)

    def test_local_tool_failures_are_messages(self):
        self.fake_project()
        self.fake_media_client()
        self.run_cli("audio", "provider", "--set", "command", "--command", f'"{self.base / "没有这个工具.exe"}" {{out}}')
        r = self.run_cli("audio", "generate", "testchar", "--slot", "ft_1punch", "--text", "x", ok=False)
        self.assertIn("找不到程序", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        template, counter = self.counter_command("bad", "open(out, 'wb').write(b'not audio')")
        self.run_cli("audio", "provider", "--set", "command", "--command", template)
        r = self.run_cli("audio", "generate", "testchar", "--slot", "ft_1punch", "--text", "x", ok=False)
        self.assertIn("不是能读的音频", r.stderr)
        self.assertEqual(self.json_cli("audio", "list", "testchar")["items"], [])


# ---------------------------------------------------------------- 4. the docs' commands are real


class DocsCommandTests(unittest.TestCase):
    PLACEHOLDER = re.compile(r"<[^>]+>")

    def commands(self, doc):
        text = (ROOT / "skills" / "dnfmodel" / "references" / doc).read_text("utf-8")
        found = []
        for block in re.findall(r"```[^\n]*\n(.*?)```", text, re.S):
            for line in block.splitlines():
                line = line.strip()
                if line.startswith("dnfmodel "):
                    found.append(re.split(r"\s{2,}", line)[0])
        found += [m for m in re.findall(r"`(dnfmodel [^`]+)`", text)]
        return found

    def test_every_documented_command_parses(self):
        from dnfmodel import cli
        with mock.patch.object(cli, "COMMAND_MODULES", tuple(cli.COMMAND_MODULES) + (() if "media" in cli.COMMAND_MODULES else ("media",))):
            parser = cli.parser()
        checked = 0
        for doc in ("audio.md", "video.md"):
            for command in self.commands(doc):
                line = re.sub(r"\[[^\]]*\]", "", command)  # optional parts are shown in brackets
                line = self.PLACEHOLDER.sub("1", line).replace("|", " ")  # "1" fits text and number options
                tokens = shlex.split(line, posix=True)[1:]
                tokens = [t for t in tokens if t not in ("...", "…")]
                with self.subTest(doc=doc, command=command):
                    try:
                        with mock.patch("sys.stderr"):
                            parser.parse_args(tokens)
                    except SystemExit:
                        self.fail(f"{doc}: {command} -> {tokens}")
                checked += 1
        self.assertGreater(checked, 20)


if __name__ == "__main__":
    unittest.main()
