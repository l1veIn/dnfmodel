"""End-to-end offline checks using generated, non-verbal test signals only."""
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnf_resources import write_npk
from dnfmodel import audio_events, voice_batch
from dnfmodel.common import UserError


@unittest.skipUnless(all(importlib.util.find_spec(lib) for lib in ("soxr", "soundfile", "numpy", "scipy")),
                     "signal processing dependencies not installed")
class VoiceBatchTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        import soundfile as sf

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.game = self.root / "client"
        self.recipe = self.root / "input.json"
        packs = self.game / "SoundPacks"
        packs.mkdir(parents=True)
        self.names = ["sounds/char/wizard/wz_test_l.ogg", "sounds/char/wizard/wz_test_r.ogg"]
        tags = [f'<VOICE ID="v{i}" FILE="{name}"/>' for i, name in enumerate(self.names)]
        (self.game / "audio.xml").write_text(
            '<AudioTagDatabase>' + ''.join(tags)
            + '<RANDOM ID="r"><ITEM TAG="v0"/><ITEM TAG="v1"/></RANDOM></AudioTagDatabase>', "utf8")
        source = np.random.default_rng(123).normal(0, .04, 12000)
        sf.write(self.root / "source.wav", source, 48000)
        self.payloads = []
        for amp in ((1, .65), (.65, 1)):
            stream = io.BytesIO()
            sf.write(stream, np.column_stack([source, source]) * amp, 44100, format="OGG", subtype="VORBIS")
            self.payloads.append(stream.getvalue())
        (packs / "sounds_char_wizard.npk").write_bytes(write_npk(list(zip(self.names, self.payloads))))
        self.rows = [dict(path=name, source="source.wav", samples=[100, 11700]) for name in self.names]

    def make(self, rows, dest, **values):
        self.recipe.write_text(json.dumps(dict(classes=["mage"], lines=rows, **values)), "utf8")
        return voice_batch.build(self.game, self.recipe, self.root / dest)

    def test_stereo_roundtrip_and_output_boundaries(self):
        result = self.make(self.rows, "result")
        report = audio_events.check_packages(self.game, ["mage"], [result["package"]])
        self.assertEqual(report["invalid_audio"], [])
        self.assertTrue(report["complete"])
        self.assertEqual(report["full_groups"], {"RANDOM": 1})
        for dest in ("result", "client/forbidden"):
            with self.assertRaises(UserError):
                self.make(self.rows, dest)
        self.assertFalse((self.game / "forbidden").exists())

    def test_partial_and_duplicate_not_a_release(self):
        with self.assertRaises(UserError):
            self.make(self.rows[:1], "missing")
        with self.assertRaises(UserError):
            self.make(self.rows * 2, "duplicated")
        sample = self.make(self.rows[:1], "preview", sample=True)
        self.assertFalse(sample["complete"])
        self.assertTrue(sample["sample"])

    def test_bad_cues_or_headers_are_not_successful(self):
        for patch in (dict(source_sha256="0" * 64), dict(samples=[0, 12001]), dict(delay=1)):
            with self.assertRaises(UserError):
                self.make([dict(self.rows[0], **patch), self.rows[1]], "fail")
        bad = self.root / "bad.npk"
        bad.write_bytes(write_npk([(self.names[0], b"bad"), (self.names[1], self.payloads[1])]))
        report = audio_events.check_packages(self.game, ["mage"], [bad])
        self.assertFalse(report["complete"])
        self.assertEqual(report["invalid_audio"][0]["path"], self.names[0])
