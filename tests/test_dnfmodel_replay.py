"""Offline checks built from tiny synthetic streams. No client content or model needed."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnfmodel import control, rep_index, rep_report, rep_trace, replay
from dnfmodel.common import UserError


def u(n):
    return struct.pack("<I", n)


def packet(version, rid, frame, shadow=False):
    if version < 17:
        sprite = u(3)+u(39)+u(rid)+u(frame)+bytes(31)
        return sprite if shadow else bytes(12)+sprite+u(1)
    sprite = u(43)+u(rid)+u(frame)+bytes(56)
    return sprite if shadow else u(51)+bytes(2)+sprite+u(52)+bytes(2)


def make(version=16, scenes=None, bad=False, skin=None):
    names = [b"sprite/character/swordman/atequipment/avatar/skin/sg_body0011.img",
             b"sprite/character/swordman/effect/spark/a.img",
             b"sprite/character/swordman/effect/spark/unused.img",
             b"sprite/character/swordman/equipment/avatar/skin/sm_body0011.img"]
    if skin is not None:
        names[0] = skin
    mapping = {1: packet(version, 0, 12), 2: packet(version, 0, 108),
               3: packet(version, 1, 7), 4: packet(version, 2, 4),
               5: packet(version, 0, 12, True), 6: packet(version, 0, 9999),
               7: packet(version, 3, 30), 8: b"ignore"+packet(version, 0, 22)}
    def size(n):
        return n.to_bytes(2 if version >= 15 else 4, "little")
    table = u(len(mapping))
    prev = b""
    for key, raw in sorted(mapping.items(), key=lambda pair: len(pair[1])):
        data = bytes(a ^ b for a, b in zip(raw, prev)) if len(raw) == len(prev) else raw
        table += u(key)+size(len(raw))+data
        prev = raw
    table += u(len(names))
    for name in names:
        table += (b"\1" if version >= 15 else b"")+size(len(name))+name+b"\0"
    scenes = scenes if scenes is not None else [
        (0, [1, 8]), (20, [1, 3]), (80, [5, 2, 3, 7]), (120, [1]), (150, [1, 2]),
        (180, [1]), (200, [5]), (210, [6]), (220, [2]), (220, [1]), (230, [1, 201])]
    clock = b"".join(u(ms)+u(4*len(ids))+b"".join(map(u, ids))+u(0) for ms, ids in scenes)
    data = b"\1" + struct.pack("<f", version/10) + b"\0"
    for b in (b"metadata", zlib.compress(clock), zlib.compress(table)+(b"!" if bad else b"")):
        data += u(len(b))+b
    return u(zlib.crc32(data))+u(len(data))+data


class Replay(unittest.TestCase):
    def setUp(self):
        self.job = control.catalog()["女鬼剑"]

    def test_two_layouts_and_buckets(self):
        for version in range(10, 20):
            r = rep_trace.trace(make(version), self.job)
            self.assertEqual([p["frame"] for p in r["runs"]], [12, 108, 12, 12, 108, 12])
            self.assertEqual(r["runs"][0]["end_ms"], 80)
            self.assertEqual(r["runs"][-2]["end_ms"], 220)
            self.assertEqual(r["runs"][-1]["end_ms"], 230)
            self.assertNotEqual(r["runs"][2]["block"], r["runs"][3]["block"])
            self.assertEqual(r["skipped_records"], dict(multiple=1, unseen=1, outside_rig=1))
            self.assertEqual(r["missing_command_ids"], 1)
            self.assertEqual(len(r["effect_resources"]), 2)
            self.assertEqual(len(r["effect_observed"]), 1)
            self.assertEqual(r["effect_calls"][0]["intervals_ms"], [[20, 80]])
            self.assertEqual(r["effect_calls"][0]["frame"], 7)

    def test_no_guessing_or_fallback_on_malformed_input(self):
        for data in (b" ", make()[:-1], bytes(4)+make()[4:], make(scenes=[]),
                     make(scenes=[(50, [2]), (30, [1])]), make(bad=True), make(version=20)):
            with self.assertRaises(UserError):
                rep_trace.trace(data, self.job)
        self.assertEqual(rep_trace.trace(make(), control.catalog()["女法师"])["runs"], [])

    def test_index_and_coverage(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            jobs = root / "AtSwordman"
            jobs.mkdir()
            (jobs / "Test.rep").write_bytes(make())
            (jobs / "Test_VP1.rep").write_bytes(b" ")
            (jobs / "Test_VP2.rep").write_bytes(b"abc")
            (jobs / "Test_CN.rep").write_bytes(make(18))
            r = rep_index.index(root, ["女鬼剑"])
            item = r["roles"][0]
            self.assertEqual((item["readable"], item["placeholders"], len(item["errors"])), (1, 1, 1))
            self.assertEqual(item["observed"], [12, 108])
            self.assertEqual(item["automatic"][0]["path"], "AtSwordman/Test_CN.rep")
            slots = sum((p["new_frames"] for p in item["automatic"]), [])
            slots += sum((p["frames"] for p in item["fallback"]), [])+item["unassigned"]
            self.assertEqual(sorted(slots), list(range(self.job["帧数"])))
            item["errors"][0]["error"] = "</script><script>bad()"
            rep_report.write_report(root, r)
            self.assertNotIn("<script>bad()", (root/"index.html").read_text("utf8"))
            json.dumps(r)
            with self.assertRaises(UserError):
                rep_trace.read(jobs/"Test_VP1.rep", self.job)
            with patch.object(replay.env, "WORK", root), self.assertRaises(UserError):
                replay._export(root, root, ["女鬼剑"])
            self.assertFalse((root/"exports").exists())
