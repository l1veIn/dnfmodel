"""extras: the survey tables, the query command and the read-only check. The client is a small fake one."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT, Workspace  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from dnfmodel import extras  # noqa: E402
from dnfmodel.common import UserError  # noqa: E402


class Tables(unittest.TestCase):
    def test_every_subclass_has_the_same_fields_and_one_body_layer(self):
        tables = extras.tables()
        self.assertEqual((len(tables), sum(len(t["转职"]) for t in tables)), (18, 71))
        shapes = set()
        for t in tables:
            for name, v in t["转职"].items():
                shapes.add(tuple(v))
                self.assertEqual(sum(g["图层"] == "人物层" for g in v["变装小人"]), 1, (t["职业"], name))
                self.assertTrue(any(s.get("推荐") for s in v["技能特效"]), (t["职业"], name))
                self.assertTrue(v["语音"]["条数"] and v["二觉演出"] and v["三觉特写"])
        self.assertEqual(len(shapes), 1)
        none = {t["职业"] for t in tables for v in t["转职"].values() if v["一觉插画"] is None}
        self.assertEqual(none, {"黑暗武士", "缔造者"})

    def test_facts_only(self):
        for path in extras.DATA.glob("*.json"):
            self.assertIsNone(re.search(r"[A-Za-z]:[\\/]|Users|WeGame|@|原神", path.read_text("utf-8")), path.name)

    def test_names_and_aliases(self):
        for cls, sub, want in (("女鬼剑士", "剑宗", ("swordman_at", "驭剑士")), ("gunner_at", "协战", ("gunner_at", "协战师")),
                               ("狂战士", None, ("swordman", "狂战士")), ("奶妈", None, ("priest_at", "圣骑士")), ("缔造者", None, ("creator", "缔造者"))):
            table, name = extras.find(cls, sub)
            self.assertEqual((table["id"], name), want)
        for args, word in ((("圣骑士",), "女圣职者 圣骑士"), (("没有这个",), "已有"), (("女鬼剑", "狂战士"), "驭剑士")):
            with self.assertRaises(UserError) as e:
                extras.find(*args)
            self.assertIn(word, str(e.exception))

    def test_elements_of_a_skill(self):
        table, name = extras.find("女鬼剑", "驭剑士")
        s, = extras.query(table, name, skill="雷鸣千军破")["技能特效"]
        self.assertEqual({k: len(v) for k, v in s["属性"].items()}, {"火": 4, "冰": 4, "光": 4, "暗": 4, "无": 4})
        self.assertEqual(len(set(s["属性"]["光"]) | set(s["属性"]["无"])), 7)
        self.assertEqual((len(s["IMG"]), len(s["不分属性"])), (46, 27))


class Command(Workspace):
    def test_query_needs_no_client_and_returns_only_what_was_asked(self):
        r = json.loads(self.run_cli("extras", "女鬼剑", "驭剑士", "--type", "三觉,doll", "--json").stdout)
        self.assertEqual(set(r), {"职业", "转职", "盘点日期", "三觉特写", "变装小人"})
        whole = self.run_cli("extras", "女鬼剑", "驭剑士").stdout
        self.assertLess(len(whole), 6000)
        self.assertIn("★ 雷鸣千军破", whole)
        self.assertIn("只有 (tn) 文件有颜色", self.run_cli("extras", "狂战士", "--type", "fx").stdout)
        for guest, host in (("黑暗武士", "男鬼剑"), ("缔造者", "女法师")):
            for name in (guest, host):
                r = json.loads(self.run_cli("extras", name, "--json").stdout)
                self.assertIn(f"{guest}和{host}共用", r["共用外观"])
                self.assertIn("没有进游戏确认", r["共用外观"])
        self.assertIn("注意：黑暗武士和男鬼剑共用", self.run_cli("extras", "男鬼剑", "鬼泣", "--type", "still").stdout)
        self.assertIn("没有“动作”这一类", self.run_cli("extras", "女鬼剑", "驭剑士", "--type", "动作", ok=False).stderr)


class Check(unittest.TestCase):
    """--check against a two-file client."""

    def setUp(self):
        import tempfile
        from PIL import Image
        from dnf_resources import write_npk, write_v2
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.packs = Path(temp.name) / "ImagePacks2"
        self.packs.mkdir()
        self.img = "sprite/character/swordman/effect/x/a.img"

        def make(frames):
            return write_v2([Image.new("RGBA", (4, 4), (255, 0, 0, 255))] * frames, [dict(x=0, y=0, canvas_width=9, canvas_height=9)] * frames, False)
        self.write = lambda frames, path=self.img: (self.packs / "sprite_character_swordman_effect_x.NPK").write_bytes(write_npk([(path, make(frames))]))
        digest = hashlib.sha1(make(2)).hexdigest()[:8]
        self.table = {"职业": "测试", "目录": "swordman", "盘点日期": "2026-12-24", "转职": {"甲": {"技能特效": [
            {"技能名": "斩", "目录": "x", "IMG": [f"a.img|V2|2|9x9|{digest}"]}]}}}
        patch = mock.patch("dnf_paths.require_game", return_value=self.packs)
        patch.start()
        self.addCleanup(patch.stop)

    def test_same_changed_and_missing(self):
        self.write(2)
        before = {p: p.stat().st_mtime_ns for p in self.packs.rglob("*")}
        r = extras.check(self.table, "甲", ["fx"])
        self.assertEqual((r["一致"], r["核对"]), (True, 1))
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.packs.rglob("*")})
        self.write(3)
        self.assertIn("帧数 2 → 3", extras.check(self.table, "甲", ["fx"])["变化"][0]["变化"])
        self.write(2, self.img.replace("a.img", "b.img"))
        self.assertIn("没有了", extras.check(self.table, "甲", ["fx"], "斩")["变化"][0]["变化"])

    def test_without_a_client_it_says_so(self):
        from dnf_paths import GamePathError
        with mock.patch("dnf_paths.require_game", side_effect=GamePathError("没找到")):
            with self.assertRaisesRegex(UserError, "没有可用的游戏客户端"):
                extras.check(self.table, "甲", ["fx"])


class GbkTags(unittest.TestCase):
    def test_audio_with_gbk_comments_is_readable(self):
        import av
        import numpy as np
        from dnfmodel import audio
        buffer = io.BytesIO()
        with av.open(buffer, "w", format="ogg") as c:
            c.metadata["title"] = "ABCD"
            stream = c.add_stream("flac", rate=44100, layout="mono")
            frame = av.AudioFrame.from_ndarray((np.sin(np.arange(4410) / 10) * 9000).astype("<i2").reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate = 44100
            for packet in [*stream.encode(frame), *stream.encode(None)]:
                c.mux(packet)
        tag = b"=" + "斩击".encode("gbk")
        data = self.retag(buffer.getvalue(), b"=ABCD", tag)
        # PyAV 19 can open these tags directly. Verify the fixture's bytes independently of
        # the installed decoder's default error policy, then exercise the real decode below.
        self.assertEqual(data.count(tag), 1)
        with self.assertRaises(UnicodeDecodeError):
            tag.decode("utf-8")
        self.assertGreater(len(audio.decode(data)), 4000)

    @staticmethod
    def retag(data, old, new):
        """Swap equal-length tag bytes and repair the checksum of the Ogg page that holds them."""
        assert len(old) == len(new) and data.count(old) == 1
        data = bytearray(data.replace(old, new))
        start = data.rfind(b"OggS", 0, data.index(new))
        count = data[start + 26]
        end = start + 27 + count + sum(data[start + 27:start + 27 + count])
        data[start + 22:start + 26] = bytes(4)
        crc = 0
        for byte in data[start:end]:
            crc ^= byte << 24
            for _ in range(8):
                crc = ((crc << 1) ^ 0x04C11DB7 if crc & 0x80000000 else crc << 1) & 0xFFFFFFFF
        data[start + 22:start + 26] = crc.to_bytes(4, "little")
        return bytes(data)


if __name__ == "__main__":
    unittest.main()
