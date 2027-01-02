"""Offline regression cases for recursive XML and NPK coverage, without an installed game."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnf_resources import write_npk
from dnfmodel import audio_events as events


def path(stem, folder="wizard"):
    return f"sounds/char/{folder}/{stem}.ogg"


def ogg(channels=1):
    # Only the information read by audio.ogg_info. No audio is rendered.
    ident = b"\x01vorbis" + bytes(4) + bytes([channels]) + (44100).to_bytes(4, "little")
    return b"OggS" + bytes(24) + ident + b"OggS" + bytes(2) + (22050).to_bytes(8, "little") + bytes(16)


class VoiceGraphTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name)
        (self.game / "SoundPacks").mkdir()

    def pack(self, folder, *names):
        pack = self.game / "SoundPacks" / f"sounds_char_{folder}.npk"
        pack.write_bytes(write_npk([(path(n, folder), ogg(2 if n.endswith("_l") else 1)) for n in names]))

    def scan(self, text, classes="mage"):
        xml = self.game / "audio.xml"
        data = f"<AudioTagDatabase>{text}</AudioTagDatabase>".encode("utf8")
        xml.write_bytes(data)
        index = events.scan(self.game, classes)
        self.assertEqual(xml.read_bytes(), data)
        return json.loads(json.dumps(index))

    def test_linked_random_stages_include_both_channels_and_silent_branches(self):
        self.pack("wizard", "first", "mid_l", "mid_r", "last", "spark")
        graph = self.scan(r"""
          <RANDOMGROUP>
            <GROUP><ITEM ID="A" PROB="60"/><ITEM ID="B" PROB="40"/></GROUP>
            <PLAYTAG ID="START"><ITEM TAG="A1" GROUP="A"/><ITEM GROUP="B"/></PLAYTAG>
            <PLAYTAG ID="MIDDLE"><ITEM TAG="MULTI" GROUP="A"/><ITEM TAG="R" GROUP="B"/></PLAYTAG>
            <PLAYTAG ID="END"><ITEM TAG="FINAL" GROUP="A"/></PLAYTAG>
          </RANDOMGROUP>
          <GROUP ID="LAG"><ITEM DELAY="0.5" TAG="MIDDLE"/></GROUP>
          <RANDOM ID="MULTI" SEQUENTIAL_MODE="1"><ITEM TAG="SELECT"/><ITEM TAG="SPARK"/></RANDOM>
          <RANDOM ID="SELECT"><ITEM TAG="L " PROB="90"/><ITEM PROB="10"/></RANDOM>
          <VOICE ID="A1" FILE="Sounds\CHAR\Wizard\first.ogg"/>
          <VOICE ID="L" FILE="sounds/char/wizard/mid_l.ogg"/>
          <VOICE ID="R" FILE="sounds/char/wizard/mid_r.ogg"/>
          <VOICE ID="FINAL" FILE="sounds/char/wizard/last.ogg"/>
          <EFFECT ID="SPARK" FILE="sounds/char/wizard/spark.ogg"/>
        """)
        event, lag, multi, select = graph["groups"]
        self.assertEqual(event["kind"], "RANDOMGROUP")
        self.assertEqual(event["choices"][1], dict(ID="B", PROB="40"))
        self.assertEqual([v["id"] for v in event["branches"]], ["START", "MIDDLE", "END"])
        self.assertTrue(event["branches"][0]["items"][1]["silent"])
        self.assertEqual(lag["branches"][0]["DELAY"], "0.5")
        self.assertEqual(lag["paths"], [path("mid_l"), path("mid_r")])
        self.assertEqual(multi["attributes"]["SEQUENTIAL_MODE"], "1")
        self.assertEqual(select["branches"][1]["PROB"], "10")
        self.assertEqual(next(x for x in graph["items"] if x["path"] == path("mid_l"))["channels"], 2)
        result = events.audit(graph, [path("first"), path("last")])
        self.assertEqual(result["partial_groups"][0]["missing"], lag["paths"])
        self.assertEqual(len(result["untouched_groups"]), 3)
        self.assertFalse(result["complete"])
        self.assertEqual(events.audit(graph, event["paths"])["full_groups"],
                         dict(RANDOMGROUP=1, GROUP=1, RANDOM=2))
        self.assertEqual(events.audit(graph, [path("spark")])["unexpected"], [path("spark")])

    def test_unresolved_stem_is_review_only_and_missing_file_never_invented(self):
        self.pack("wizard", "a", "lost", "extra")
        graph = self.scan("""
          <VOICE ID="A" FILE="sounds/char/wizard/a.ogg"/>
          <VOICE ID="BROKEN" FILE="sounds/char/wizard/broken.ogg"/>
          <RANDOMGROUP><GROUP><ITEM ID="X" PROB="100"/></GROUP>
            <PLAYTAG ID="P1"><ITEM TAG="A" GROUP="X"/></PLAYTAG>
            <PLAYTAG ID="P2"><ITEM TAG="LOST" GROUP="X"/></PLAYTAG>
            <PLAYTAG ID="P3"><ITEM TAG="BROKEN" GROUP="X"/></PLAYTAG>
          </RANDOMGROUP>
        """)
        self.assertEqual(graph["unmapped"][0]["path"], path("extra"))
        self.assertEqual(graph["candidates"][0]["path"], path("lost"))
        report = events.audit(graph, [path("a"), path("lost")])
        self.assertEqual(report["covered"], 1)
        self.assertEqual(report["candidate_used"], [path("lost")])
        self.assertEqual(report["review"]["groups"][0]["unresolved"], ["LOST"])
        self.assertEqual(report["review"]["missing_files"], [path("broken")])
        self.assertFalse(events.audit(graph, [path("lost")])["complete"])

    def test_aliases_cycles_and_preserved_slots(self):
        self.pack("wizard", "a", "b")
        graph = self.scan("""
          <VOICE ID="A" FILE="sounds/char/wizard/a.ogg"/>
          <VOICE ID="ANOTHER" FILE="sounds/char/wizard/a.ogg"/>
          <EFFECT ID="ALIAS" FILE="sounds/char/wizard/a.ogg"/>
          <VOICE ID="B" FILE="sounds/char/wizard/b.ogg"/>
          <RANDOM ID="R1"><ITEM TAG="ALIAS"/><ITEM TAG="R2"/></RANDOM>
          <RANDOM ID="R2"><ITEM TAG="B"/><ITEM TAG="R1"/></RANDOM>
        """)
        self.assertEqual(graph["items"][0]["tags"], ["A", "ANOTHER"])
        self.assertEqual(graph["items"][0]["effect_aliases"], ["ALIAS"])
        self.assertEqual(graph["groups"][0]["cycles"], ["R1 -> R2 -> R1"])
        self.assertEqual(graph["groups"][0]["paths"], [path("a"), path("b")])
        first = path("a").upper().replace("/", "\\")
        report = events.audit(graph, first, preserved={path("b"): "原片静音"})
        self.assertTrue(report["complete"])
        self.assertFalse(report["fully_replaced"])
        self.assertEqual(report["raw_missing"], [path("b")])
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["covered"], 1)
        self.assertEqual(report["full_groups"], {})
        self.assertEqual(report["accounted_groups"], {"RANDOM": 2})
        for invalid in ([path("b")], {path("b"): " "}, {path("c"): "缺文件"}, {first: "已换"}):
            with self.assertRaises(ValueError):
                events.audit(graph, first, preserved=invalid)
        self.assertFalse(events.audit(graph, [first, path("a"), path("b")])["complete"])

    def test_shared_appearances_are_distinct_voices(self):
        self.pack("wizard", "a")
        self.pack("creator", "a")
        graph = self.scan("""
          <VOICE ID="A1" FILE="sounds/char/wizard/a.ogg"/>
          <VOICE ID="A2" FILE="sounds/char/creator/a.ogg"/>
          <VOICE ID="NPC" FILE="sounds/char/npc/a.ogg"/>
        """, ["mage", "creator"])
        self.assertFalse(events.audit(graph, path("a"))["complete"])
        self.assertTrue(events.audit(graph, path("a"), "mage")["complete"])
        self.assertTrue(events.audit(graph, [path("a"), path("a", "creator")])["complete"])
        self.assertFalse(events.audit(graph, path("a"), "creator")["complete"])
        with self.assertRaises(ValueError):
            events.audit(graph, path("a"), "knight")
        self.assertEqual(graph["missing_files"], [])


if __name__ == "__main__":
    unittest.main()
