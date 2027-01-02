"""The workbench's voice page over HTTP, on a fake client in a temporary workspace: the whole class listed, one line or a whole
random group replaced, undone, processed and packed, on the same manifest the command line edits. The game folder stays as it was."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

try:
    from tests.test_dnfmodel import ROOT, _sine
    from tests.test_dnfmodel_media import FFMPEG
    from tests.test_dnfmodel_media2 import Base
except ImportError:  # run from inside tests/
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_dnfmodel import ROOT, _sine
    from test_dnfmodel_media import FFMPEG
    from test_dnfmodel_media2 import Base

V = "sounds/char/fighter/"
SERVE = ("import sys; sys.path.insert(0, sys.argv[1]); import server; "
         "httpd=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler); print(httpd.server_address[1],flush=True); httpd.serve_forever()")
XML = """<AudioTagDatabase>
{voices}
<RANDOM ID="R_FT_ATK"><ITEM TAG="FT_ATK_01" PROB="50" /><ITEM TAG="FT_ATK_02" PROB="50" /></RANDOM>
<RANDOM ID="R_FT_SPIN"><ITEM TAG="FT_SPIN_01_A" PROB="50" /><ITEM TAG="FT_SPIN_02_A" PROB="50" /></RANDOM>
<RANDOM ID="R_MIXED"><ITEM TAG="FT_ATK_01" PROB="50" /><ITEM TAG="FT_JUMP" PROB="50" /></RANDOM>
</AudioTagDatabase>"""
NAMES = ("ft_atk_01", "ft_atk_02", "ft_dmg_01", "ft_die", "ft_death_powder", "ft_jump", "ft_spin_01_a", "ft_spin_02_a",
         "ft_leap_buff", "ft_ac_striker_01", "ft_ac_striker_02", "ft_aq2_vo_nenmaster", "ft_aq3_vo_grappler", "ft_tiger_atk_01")


class VoicePageTests(Base):
    def setUp(self):
        super().setUp()
        self.fake_project()
        self.game = self.fake_media_client()
        from dnf_resources import write_npk
        packs = self.game / "SoundPacks"
        (packs / "sounds_char_fighter.npk").write_bytes(write_npk([(f"{V}{n}.ogg", b"OggS-" + n.encode()) for n in NAMES]))
        (packs / "sounds_char_fighter_effect.npk").write_bytes(write_npk([(f"{V}effect/ft_hit.ogg", b"OggS-hit")]))
        (self.game / "audio.xml").write_text(XML.format(voices="\n".join(
            f'<VOICE ID="{n.upper()}" FILE="sounds\\char\\fighter\\{n}.ogg" />' for n in NAMES)), "utf-8")
        self.before = self.snapshot()
        if FFMPEG:
            self.env["DNFMODEL_FFMPEG"] = FFMPEG
        self.proc = subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", SERVE, str(ROOT / "scripts/workbench")], cwd=self.base,
                                     env=self.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        self.addCleanup(self.proc.stdout.close)
        self.addCleanup(self.proc.wait, 10)
        self.addCleanup(self.proc.kill)
        self.port = int(self.proc.stdout.readline())
        self.wav = self.base / "看招.wav"
        _sine(self.wav, 0.3)

    def snapshot(self):
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.game.rglob("*") if p.is_file()}

    def call(self, what, body=None, headers=None, pid="testchar"):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/projects/{pid}/{what}", data=body, headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=120) as r:
                raw, code = r.read(), r.status
        except urllib.error.HTTPError as error:
            with error:
                raw, code = error.read(), error.code
        try:
            return code, json.loads(raw)
        except ValueError:
            return code, raw

    def board(self):
        code, data = self.call("voices")
        self.assertEqual(code, 200, data)
        return data

    def act(self, what, **payload):
        return self.call(what, json.dumps(payload).encode(), {"Content-Type": "application/json"})

    def upload(self, *names, file=None, data=None, headers=None):
        query = urlencode([("name", file or self.wav.name), *(("slot", n if "/" in n else f"{V}{n}.ogg") for n in names)])
        return self.call(f"voice-import?{query}", self.wav.read_bytes() if data is None else data,
                         {"Content-Type": "application/octet-stream", **(headers or {})})

    def event(self, board, key):
        return next(e for e in board["events"] if e["event"] == key)

    def items(self):
        return self.json_cli("audio", "list", "testchar")["items"]

    def test_lists_the_class_with_groups_scope_and_subclass(self):
        b = self.board()
        self.assertEqual(b["total"], len(NAMES), "voice lines only, not the effect pack")
        atk = self.event(b, "ft_atk")
        self.assertEqual((len(atk["lines"]), atk["random"], atk["scope"], atk["category"]), (2, True, "class", "normal_attack"))
        self.assertEqual(len(self.event(b, "ft_spin")["lines"]), 2, "a random set whose number is inside the name is one event")
        ac = self.event(b, "ft_ac_striker")
        self.assertEqual((ac["category"], ac["subclass"], ac["tier"], ac["random"]), ("awakening", "散打", "一次觉醒", False))
        self.assertEqual(self.event(b, "ft_aq2_vo_nenmaster")["subclass"], "气功师")
        self.assertEqual(self.event(b, "ft_aq3_vo_grappler")["tier"], "三次觉醒")
        self.assertEqual(self.event(b, "ft_leap_buff")["category"], "buff")
        self.assertEqual(self.event(b, "ft_die")["category"], "death")
        self.assertEqual(self.event(b, "ft_death_powder")["category"], "skill", "a potion's name, not the character dying")
        self.assertEqual(self.event(b, "ft_tiger_atk")["scope"], "skill", "one form's attack, not every subclass's")
        self.assertEqual({c["id"]: c["count"] for c in b["categories"]}["hit"], 1)

    def test_replace_listen_undo_revert_share_the_manifest_with_the_command_line(self):
        code, b = self.upload("ft_atk_01")
        self.assertEqual(code, 200, b)
        line = self.event(b, "ft_atk")["lines"][0]
        self.assertEqual((line["new"]["file"], line["new"]["processed"], self.event(b, "ft_atk")["replaced"]), ("看招.wav", False, 1))
        self.assertEqual(self.call("media?" + urlencode(dict(path=line["new"]["play"])))[1], self.wav.read_bytes(), "the new sound plays")
        self.assertEqual(self.call("sound?" + urlencode(dict(path=line["slot"])))[1], b"OggS-ft_atk_01", "so does the original")
        self.assertEqual([i["slot"] for i in self.items()], [f"{V}ft_atk_01.ogg"], "the Agent sees the page's change")
        self.json_cli("audio", "import", "testchar", str(self.wav), "--slot", "ft_die")
        self.assertEqual(self.event(self.board(), "ft_die")["replaced"], 1, "the page sees the Agent's change")
        code, b = self.act("voice-revert", slots=[f"{V}ft_die.ogg"])
        self.assertIsNone(self.event(b, "ft_die")["lines"][0]["new"])
        code, b = self.act("voice-undo", slots=[f"{V}ft_die.ogg"])
        self.assertIsNotNone(self.event(b, "ft_die")["lines"][0]["new"], "undo brings the replacement back")
        code, b = self.act("voice-undo", slots=[f"{V}ft_dmg_01.ogg"])
        self.assertEqual(code, 400)
        folder = self.work / "design" / "testchar" / "audio"
        self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith(".upload")], [], "no leftovers")

    def test_one_file_for_a_whole_group(self):
        code, b = self.upload("ft_atk_01", "ft_atk_02")
        self.assertEqual((code, self.event(b, "ft_atk")["replaced"]), (200, 2))
        self.assertEqual(len({i["source"] for i in self.items()}), 2, "each line keeps its own copy")
        code, b = self.act("voice-undo", slots=[f"{V}ft_atk_02.ogg"])
        self.assertEqual(self.event(b, "ft_atk")["replaced"], 1, "one of them can be undone alone")
        rows = self.json_cli("audio", "import", "testchar", str(self.wav), "--slot", "ft_spin_01_a", "--slot", "ft_spin_02_a")
        self.assertEqual(len(rows), 2, "the command line does the same with several --slot")

    def test_refuses_what_is_not_this_project_s(self):
        for slot in ("sounds/char/swordman_f/sw_1atk_01.ogg", f"{V}../swordman_f/sw_1atk_01.ogg", f"{V}effect/ft_hit.ogg",
                     f"{V}no_such.ogg", "C:/Windows/x.ogg"):
            code, r = self.upload(slot)
            self.assertEqual(code, 400, slot)
        self.assertEqual(self.upload("ft_die", "no_such")[0], 400, "one bad target: nothing is imported")
        self.assertEqual(self.upload()[0], 400)
        self.assertEqual(self.upload("ft_die", file="x.exe")[0], 400)
        self.assertEqual(self.upload("ft_die", data=b"")[0], 400)
        self.assertEqual(self.upload("ft_die", data=b"not a sound")[0], 400)
        self.assertEqual(self.upload("ft_die", headers={"Origin": "https://example.com"})[0], 403)
        self.assertEqual(self.call("voices", pid="nobody")[0], 404)
        self.assertEqual(self.act("voice-process", slots=[f"{V}ft_die.ogg"])[0], 400, "nothing to process")
        self.assertEqual(self.act("voice-process", slots=[])[0], 400)
        self.assertEqual(self.items(), [])
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        self.addCleanup(connection.close)
        connection.putrequest("POST", "/api/projects/testchar/voice-import?name=a.wav")
        connection.putheader("Content-Length", str((20 << 20) + 1))
        connection.endheaders()
        self.assertEqual(connection.getresponse().status, 413)
        code, r = self.upload("ft_die", file="..\\..\\..\\evil:名字.wav")
        self.assertEqual(code, 200, r)
        source = (self.work / self.items()[0]["source"]).resolve()
        self.assertEqual(source.parent, (self.work / "design" / "testchar" / "audio" / "sources").resolve())
        self.assertFalse(list(self.base.glob("evil*")) + list(self.work.glob("evil*")))
        self.assertEqual(self.snapshot(), self.before, "the game folder is untouched")

    def test_a_song_is_too_long(self):
        song = self.base / "整首歌.wav"
        _sine(song, 121, 8000)
        code, r = self.upload("ft_die", file=song.name, data=song.read_bytes())
        self.assertEqual(code, 400)
        self.assertIn("太长", r["error"])

    def test_two_writers_at_once_lose_nothing(self):
        slots = [n for n in NAMES if n != "ft_die"]
        codes = []
        threads = [threading.Thread(target=lambda n=n: codes.append(self.upload(n)[0])) for n in slots]
        for t in threads:
            t.start()
        self.json_cli("audio", "import", "testchar", str(self.wav), "--slot", "ft_die")
        for t in threads:
            t.join()
        self.assertEqual(set(codes), {200})
        self.assertEqual(len(self.items()), len(NAMES))

    @unittest.skipUnless(FFMPEG, "打包前需要可用的 Vorbis 编码（FFmpeg）")
    def test_process_and_pack(self):
        _, b = self.upload("ft_atk_01", "ft_atk_02")
        self.assertEqual((b["package"]["state"], len(b["pending"])), ("missing", 2))
        self.assertEqual(self.act("voice-build")[0], 400, "nothing is processed yet")
        code, b = self.act("voice-process", slots=b["pending"])
        self.assertEqual((code, b["pending"]), (200, []))
        code, b = self.act("voice-build")
        self.assertEqual((code, b["package"]["state"]), (200, "ready"), b)
        package = Path(b["package"]["path"])
        self.assertTrue(package.is_file() and package.resolve().is_relative_to((self.work / "output").resolve()))
        self.assertEqual(Path(b["package"]["soundpacks"]), self.game / "SoundPacks")
        from dnf_resources import read_npk
        self.assertEqual([e["path"] for e in read_npk(package)], [f"{V}ft_atk_01.ogg", f"{V}ft_atk_02.ogg"])
        _, b = self.upload("ft_atk_02")
        self.assertEqual(b["package"]["state"], "stale", "a new replacement is not in the old package")
        self.assertEqual(self.snapshot(), self.before, "the game folder is untouched")


class ProcessRaceTests(Base):
    @unittest.skipUnless(FFMPEG, "需要可用的 Vorbis 编码（FFmpeg）")
    def test_an_import_during_processing_is_kept(self):
        self.fake_project()
        self.fake_media_client()
        self.env["DNFMODEL_STATE"] = str(self.state)
        self.in_process()
        from unittest import mock
        from dnfmodel import audio
        wav = self.base / "a.wav"
        _sine(wav, 0.3)
        audio.import_file("testchar", wav, "ft_1punch")
        real = audio.encode_ogg

        def encode(*args, **kwargs):
            audio.import_file("testchar", wav, "sounds/char/fighter/ft_hit.ogg")
            return real(*args, **kwargs)
        with mock.patch.dict(os.environ, DNFMODEL_FFMPEG=FFMPEG), mock.patch.object(audio, "encode_ogg", encode):
            audio.process("testchar", ["ft_1punch"])
        items = {Path(i["slot"]).stem: bool(i["processed"]) for i in audio.load_manifest("testchar")["items"]}
        self.assertEqual(items, {"ft_1punch": True, "ft_hit": False})


if __name__ == "__main__":
    unittest.main()
