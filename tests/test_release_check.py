"""Offline regression fixtures, including deduplication and odd-length animations."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnf_resources import write_npk
from dnfmodel import audio, audio_events, release_check as rc
from dnfmodel.common import UserError
from dnfmodel.release_check_preview import _timeline


def headers(rate=22050):
    # Deliberately header-only. The actual transcoder is exercised separately.
    vorbis = b"\x01vorbis" + bytes(4) + bytes([1]) + rate.to_bytes(4, "little")
    return b"OggS" + bytes(24) + vorbis + b"OggS" + bytes(2) + (11025).to_bytes(8, "little") + bytes(16)


class OfflineHandoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = self.root / "plan.json"
        self.a = "sounds/char/wizard/a.ogg"
        self.b = "sounds/char/wizard/b.ogg"
        self.ogg = headers()
        self.h = hashlib.sha256(self.ogg).hexdigest()
        self.package = self.root / "voice.npk"
        self.package.write_bytes(write_npk([(self.a, self.ogg), (self.b, self.ogg)]))
        self.actor = dict(id="test1", package="voice.npk")
        self.labels = [dict(path=t, label=label, transcript="短喊", sha256=self.h, rate=22050, channels=1,
                            source="C:/private/not-for-public.wav")
                       for t, label in zip((self.a, self.b), ("起手", "收刀"))]
        self.write("逐条回读.json", self.labels)

    def write(self, f, data):
        (self.root / f).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8-sig")

    def runplan(self, **doc):
        self.write("plan.json", doc)
        with patch.object(rc.env, "WORK", self.root), patch.object(rc.env, "LOCAL", self.root / ".local"):
            return rc.check(self.plan)

    def test_chinese_labels_dedup_roundtrip_no_private_metadata(self):
        clips = [dict(targets=[r["path"]], sha256=self.h, transcript=r["transcript"]) for r in self.labels]
        self.write("试听索引.json", dict(sha256=rc._hash(self.package), clips=clips))
        replica = self.root / "bundle.npk"
        replica.write_bytes(write_npk([(self.b, self.ogg), (self.a, self.ogg)]))
        self.assertNotEqual(replica.read_bytes(), self.package.read_bytes())
        actor = dict(self.actor, bundle=replica.name)
        result = self.runplan(voices=[actor], batch="trial")
        self.assertFalse(result["verified_ingame"] or result["published"])
        row = result["voices"][0]
        self.assertEqual((row["targets"], row["clips"], row["linked"]), (2, 1, 1))
        staged = Path(result["output"]) / "input" / actor["id"] / "voice_labels.json"
        self.assertNotIn("private", staged.read_text("utf8"))
        self.assertIn("联动 2 处", staged.read_text("utf8"))
        with self.assertRaises(UserError):
            self.runplan(voices=[actor], batch="trial")
        replica.write_bytes(write_npk([(self.b, self.ogg), (self.a, headers(44100))]))
        with self.assertRaisesRegex(UserError, "复装"):
            self.runplan(voices=[actor])

    def test_source_identity_and_caption_revisions(self):
        self.labels[0]["speaker_status"] = "rejected"
        self.write("逐条回读.json", self.labels)
        with self.assertRaisesRegex(UserError, "错标"):
            self.runplan(voices=[self.actor])
        self.labels[0].update(speaker_status="uncertain", transcript="发力")
        self.write("逐条回读.json", self.labels)
        with self.assertRaisesRegex(UserError, "复听"):
            self.runplan(voices=[self.actor])
        self.actor["captions"] = {self.h: {"from": ["发力", "短喊"], "to": "短喊", "reason": "同段连听确认"}}
        row = self.runplan(voices=[self.actor])["voices"][0]
        self.assertEqual(row["speaker_review"][0]["status"], "uncertain")
        self.assertEqual(row["captions"], 1)

    def test_active_group_and_original_rate(self):
        packs = self.root / "SoundPacks"
        packs.mkdir()
        (packs / "sounds_char_wizard.npk").write_bytes(self.package.read_bytes())
        (self.root / "audio.xml").write_text(
            f'<root><VOICE ID="A" FILE="{self.a} "/><VOICE ID="B" FILE="{self.b}"/>'
            '<GROUP ID="start"><ITEM TAG="A"/><ITEM TAG="B" DELAY=".2"/></GROUP></root>', "utf8")
        actor = dict(self.actor, classes=["mage"], game=".")
        self.assertTrue(self.runplan(voices=[actor])["voices"][0]["complete"])
        self.package.write_bytes(write_npk([(self.a, headers(44100)), (self.b, self.ogg)]))
        self.assertEqual(audio_events.check_packages(self.root, ["mage"], [self.package])["invalid_audio"][0]
                         ["expected"]["rate"], 22050)
        self.package.write_bytes(write_npk([(self.a, self.ogg)]))
        self.write("逐条回读.json", self.labels[:1])
        with self.assertRaisesRegex(UserError, "多段"):
            self.runplan(voices=[actor])

    def test_catalog_order_scope_flags_drift(self):
        old = [{"id": "first", "share_code": "123456"}, {"id": "second", "share_code": "123457"}]
        add = dict(id="new", share_code="123459", verified_ingame=False)
        before, after = "before.json", "candidate.json"
        self.write(before, dict(skins=old))
        self.write(after, dict(skins=[add, *old]))
        watch = {before: rc._hash(self.root / before)}
        rule = dict(before=before, after=after, add=["new"])
        self.assertEqual(self.runplan(catalog=rule, watch=watch)["catalog"]["existing"], 2)
        for changed in ([dict(add, verified_ingame=True), *old], [add, *reversed(old)],
                        [dict(add, share_code="123457"), *old], [add, dict(old[0], likes=3), old[1]]):
            self.write(after, dict(skins=changed))
            with self.assertRaises(UserError):
                self.runplan(catalog=rule, watch=watch)
        self.write(after, dict(skins=[dict(old[0], voice_pack={"entry_count": 1}), old[1]]))
        rule = dict(before=before, after=after, voice_only=["first"])
        self.assertEqual(self.runplan(catalog=rule)["catalog"]["voice_only"], ["first"])
        self.write(before, dict(skins=old, schema_version=2))
        with self.assertRaisesRegex(UserError, "基线"):
            self.runplan(catalog=rule, watch=watch)

    def test_existing_labels_need_fresh_manifest_even_for_same_audio(self):
        self.write("before", dict(skins=[dict(id="old", voice_pack=dict(manifest_url="v1.json", catalog_hash="same"))]))
        rule = dict(before="before", after="after", voice_only=["old"])
        self.write("after", rc._json(self.root / "before"))
        with self.assertRaisesRegex(UserError, "缓存"):
            self.runplan(catalog=rule)
        self.write("after", dict(skins=[dict(id="old", voice_pack=dict(manifest_url="v2.json", catalog_hash="same"))]))
        self.assertEqual(self.runplan(catalog=rule)["catalog"]["voice_only"], ["old"])

    def test_real_duration_sum_odd_end_never_drop_keyframe(self):
        # Synthetic flat colors are test markers, not game frames.
        from PIL import Image
        def synthetic(indices, durations):
            buf = io.BytesIO()
            frames = [Image.new("RGB", (8, 8), (x * 40, 0, 0)) for x in indices]
            frames[0].save(buf, format="WEBP", save_all=True, append_images=frames[1:],
                           duration=durations, lossless=True, loop=0)
            return buf.getvalue()
        (self.root / "original.webp").write_bytes(synthetic(range(5), [67, 66, 67, 66, 300]))
        compressed = synthetic([0, 2, 4], [134, 134, 600])
        (self.root / "trial.webp").write_bytes(compressed)
        row = dict(id="jump", source="original.webp", preview="trial.webp", indices=[0, 2, 4])
        with self.assertRaisesRegex(UserError, "时长"):
            self.runplan(previews=[row])
        with self.assertRaisesRegex(UserError, "关键"):
            self.runplan(previews=[dict(row, keyframes=[3])])
        out = self.runplan(batch="new", previews=[dict(row, keyframes=[2], fix_timing=True)])
        fixed = (Path(out["output"]) / "web/jump.webp").read_bytes()
        self.assertEqual(_timeline(fixed), (_timeline(compressed)[0], [133, 133, 300]))
        self.assertEqual((self.root / "trial.webp").read_bytes(), compressed)

    @unittest.skipUnless(shutil.which("ffmpeg"), "Requires the local FFmpeg encoder")
    def test_single_slot_transcode_at_native_rate_and_pan(self):
        enc = {"path": shutil.which("ffmpeg"), "channels": 1, "name": "ffmpeg-libvorbis"}
        for rate, channels, pan in ((22050, 1, None), (44100, 2, (1.0, .4))):
            dest = self.root / f"{rate}.ogg"
            audio.encode_ogg(audio._probe_samples(), dest, enc, rate=rate, channels=channels, pan=pan)
            blob = dest.read_bytes()
            info = audio.ogg_info(blob)
            self.assertEqual((info["rate"], info["channels"]), (rate, channels))
            if pan:
                self.assertAlmostEqual(audio._stereo_pan(blob)[1], pan[1], delta=.06)
            self.assertGreater(len(audio.decode(blob)), 0)


if __name__ == "__main__":
    unittest.main()
