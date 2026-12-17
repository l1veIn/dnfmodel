"""Production cost helpers (dnfmodel efficiency): repeated original frames, sheet estimates, the content store, what still
has to be generated.

All fixtures are synthetic: figures drawn by the test stand in for original frames and drawings, no game client is used.
They test measurements and bookkeeping, never art quality.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT  # noqa: E402
from test_dnfmodel_flow import Base, figure  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))


def textured(height=140, width=60):
    """A figure with inner detail, so a local change is a real change of pixels, on a 500x500 world."""
    world = Image.new("RGBA", (500, 500))
    body = figure(height, width, (90, 90, 120, 255))
    draw = ImageDraw.Draw(body)
    for y in range(10, height - 10, 12):
        draw.line((4, y, width - 4, y), fill=(200, 180, 60, 255), width=2)
    world.alpha_composite(body, (220, 380 - height))
    return np.asarray(world).copy()


def tree(root):
    """Every file under root with size and modification time: proves a command wrote nothing."""
    return sorted((p.relative_to(root).as_posix(), p.stat().st_size, p.stat().st_mtime_ns) for p in Path(root).rglob("*")
                  if p.is_file())


class Dupes(unittest.TestCase):
    """Repeated / shifted / near / locally changed / different frames, from synthetic frames."""

    def frames(self):
        base = textured()
        same = base.copy()
        shifted = np.roll(base, 2, axis=1)                      # the same drawing moved 2 px
        near = base.copy()
        ys, xs = np.nonzero(near[..., 3])
        pick = slice(0, len(ys), 97)                            # about 1% of the figure's pixels slightly recoloured
        near[ys[pick], xs[pick], :3] = 255
        local = base.copy()
        local[300:320, 225:255, :3] = [250, 30, 30]            # one small region (a hand) redrawn
        lying = np.zeros_like(base)
        lying[340:380, 150:330] = [60, 160, 60, 255]           # a different pose (lying, wider than tall)
        return {0: base, 1: same, 2: shifted, 3: near, 4: local, 5: lying}

    def test_kinds_clusters_and_local_bases(self):
        from dnfmodel import efficiency
        images = self.frames()
        r = efficiency.analyse(images, {"站立": [0, 1, 2], "动作": [3, 4, 5]})
        kinds = {(p["a"], p["b"]): p["kind"] for p in r["pairs"]}
        self.assertEqual(kinds[(1, 2)], "identical")
        self.assertEqual(kinds[(1, 3)], "shifted")
        self.assertEqual(kinds[(1, 4)], "near")
        self.assertEqual(kinds[(1, 5)], "local")
        self.assertFalse(any(6 in k for k in kinds), "a different pose is never suggested")
        self.assertEqual(r["identical"], [[1, 2]])
        cluster = r["clusters"][0]
        self.assertEqual((cluster["base"], cluster["frames"]), (1, [1, 2, 3, 4]))
        self.assertIn("不会自动跳过", cluster["advice"])
        local = [p for p in r["local"] if p["frame"] == 5]
        self.assertEqual(len(local), 1)
        self.assertIn(local[0]["base"], (1, 2, 4))  # identical frames tie: any copy of the same drawing is a valid base
        self.assertLess(local[0]["box_ratio"], 0.25)
        self.assertGreater(local[0]["changed_ratio"], 0.0)
        # every suggestion carries the numbers it is based on
        for p in r["pairs"]:
            for key in ("iou", "changed_ratio", "box_ratio", "kind"):
                self.assertIn(key, p)
        s = r["summary"]
        self.assertEqual((s["identical_extra"], s["share_clusters"], s["share_frames"], s["local_frames"]), (1, 1, 3, 1))
        self.assertTrue(r["thresholds"]["trial"])

    def test_cross_action_repeats_and_weapon_difference(self):
        from dnfmodel import efficiency
        images = self.frames()
        empty = np.zeros_like(images[0])
        blade = empty.copy()
        blade[250:260, 200:300] = [200, 200, 200, 255]
        moved = np.roll(blade, 40, axis=0)
        r = efficiency.analyse({0: images[0], 1: images[1]}, {"转身刺": [0], "回身斩": [1]}, weapons={0: blade, 1: moved})
        pair = r["pairs"][0]
        self.assertFalse(pair["same_action"])
        self.assertEqual(pair["weapon"], "different")
        self.assertIn("武器位置不同", r["clusters"][0]["advice"])

    def test_nothing_alike(self):
        from dnfmodel import efficiency
        a = textured()
        b = np.zeros_like(a)
        b[100:200, 100:400] = [10, 200, 10, 255]
        r = efficiency.analyse({0: a, 1: b})
        self.assertEqual((r["pairs"], r["clusters"], r["local"]), ([], [], []))


class Pack(unittest.TestCase):
    def test_sheets_keep_actions_whole_and_are_stable(self):
        from dnfmodel import efficiency
        sizes = [4, 8, 8, 2, 5, 6, 8, 7]
        self.assertEqual(efficiency.pack(sizes, 12, keep_order=False), efficiency.pack(list(sizes), 12, keep_order=False))
        self.assertLessEqual(efficiency.pack(sizes, 12, keep_order=False), efficiency.pack(sizes, 12, keep_order=True))
        self.assertGreaterEqual(efficiency.pack(sizes, 12, keep_order=False), -(-sum(sizes) // 12))
        self.assertEqual(efficiency.pack([30], 12), 3)          # one long action: split only because it does not fit
        self.assertEqual(efficiency.pack([], 12), 0)


class Store(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dnfmodel 内容库 ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def test_put_once_get_back_verify(self):
        from dnfmodel import efficiency
        from dnfmodel.common import UserError
        raw = self.work / "design" / "a" / "sheets" / "b" / "sources" / "sheet.png"
        raw.parent.mkdir(parents=True)
        payload = os.urandom(300_000)
        raw.write_bytes(payload)
        copy = self.work / "design" / "a" / "sheets" / "b" / "sources" / "again.png"
        copy.write_bytes(payload)
        first = efficiency.put(raw, self.work)
        second = efficiency.put(copy, self.work)
        self.assertTrue(first["new"])
        self.assertFalse(second["new"], "the same content is stored once")
        self.assertEqual(first["sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(efficiency.verify(self.work)["objects"], 1)
        # a second writer that finds the object stored meanwhile keeps it (no error, no second object)
        obj = efficiency.store_path(first["sha256"], self.work)
        size = obj.stat().st_size
        os.chmod(obj, 0o666)
        obj.write_bytes(payload[:10])  # pretend it is not there yet (size differs) ...
        os.chmod(obj, 0o444)
        with self.assertRaises(PermissionError):  # ... a damaged read-only object is never silently kept
            efficiency.put(copy, self.work)
        os.chmod(obj, 0o666)
        obj.write_bytes(payload)
        os.chmod(obj, 0o444)
        self.assertEqual(obj.stat().st_size, size)
        ref = efficiency.ref_of(raw, self.work)
        out = efficiency.get(ref, self.work / "restored" / "x.png", self.work, mtime_ns=1_700_000_000_000_000_000)
        self.assertEqual(Path(out["path"]).read_bytes(), payload)
        self.assertFalse(out["linked"], "a copy by default: editing it can never change the stored object")
        self.assertEqual(Path(out["path"]).stat().st_mtime_ns, 1_700_000_000_000_000_000)
        Path(out["path"]).write_bytes(b"edited by the player")  # the copy is writable
        self.assertEqual(efficiency.verify(self.work)["bad"], [])
        self.assertEqual(efficiency.verify(self.work)["bad"], [])
        # a damaged object is reported and never handed out
        obj = efficiency.store_path(first["sha256"], self.work)
        with self.assertRaises(PermissionError):
            obj.write_bytes(b"broken")  # stored objects are read-only
        os.chmod(obj, 0o666)
        obj.write_bytes(b"broken")
        self.assertEqual(len(efficiency.verify(self.work)["bad"]), 1)
        with self.assertRaises(UserError):
            efficiency.get(ref, self.work / "restored" / "y.png", self.work)
        self.assertEqual(raw.read_bytes(), payload, "user files are never touched")

    def test_audit_reports_without_touching(self):
        from dnfmodel import efficiency
        payload = os.urandom(400_000)
        paths = [self.work / "design" / "a" / "sheets" / "fall" / "sources" / f"{k}_fall.png" for k in range(3)]
        paths.append(self.work / "backups" / "a" / "snap1" / "design" / "sheets" / "fall" / "sources" / "0_fall.png")
        for p in paths:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(payload)
        other = self.work / "output" / "a_v01" / "parts" / "raw" / "x.png"
        other.parent.mkdir(parents=True)
        other.write_bytes(os.urandom(400_000))
        same_size = self.work / "output" / "a_v01" / "parts" / "raw" / "y.png"
        same_size.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))  # same size, differs in the last byte
        before = tree(self.work)
        r = efficiency.audit(min_bytes=256 * 1024, work=self.work)
        self.assertEqual(tree(self.work), before)
        self.assertEqual(r["duplicate_groups"], 1)
        self.assertEqual(r["groups"][0]["copies"], 4)
        self.assertEqual(r["wasted"], 3 * len(payload))
        self.assertEqual(r["wasted_by_category"], {"工程里的原始动作表": 2 * len(payload), "快照里的原始动作表": len(payload)})

    def test_backup_zip_redundancy_from_its_table(self):
        from dnfmodel import efficiency
        a, b = os.urandom(50_000), os.urandom(20_000)
        rows = {"design/x/front.png": a, "backups/x/s1/design/front.png": a, "backups/x/s2/design/front.png": a,
                "backups/x/s2/output/native_frames/0000.png": b, "output/x_v01/native_frames/0000.png": b}
        path = self.work / "x.dnfmodel.zip"
        meta = dict(kind="full", snapshots=2, files=[dict(path=k, sha256=hashlib.sha256(v).hexdigest(), bytes=len(v))
                                                     for k, v in rows.items()])
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("dnfmodel-project.json", json.dumps(meta))
            for k, v in rows.items():
                z.writestr(k, v)
        r = efficiency.audit_zip(path)
        self.assertEqual((r["raw_bytes"], r["unique_bytes"], r["unique_files"]), (3 * len(a) + 2 * len(b), len(a) + len(b), 2))
        self.assertAlmostEqual(r["redundancy"], 1 - (len(a) + len(b)) / (3 * len(a) + 2 * len(b)), places=3)
        self.assertEqual(len(r["per_snapshot"]), 2)


class Estimate(Base):
    def test_estimate_is_stable_and_agrees_with_dnfmodel_estimate(self):
        self.run_cli("workspace")
        self.run_cli("brief", "start", "flowchar", "--name", "流程角色", "--class", "女格斗家")
        self.run_cli("brief", "set", "flowchar", "scope.preset=full")
        _, native = self.project(drawn=())
        one = self.json_cli("efficiency", "estimate", "flowchar")
        two = self.json_cli("efficiency", "estimate", "flowchar")
        self.assertEqual(one, two, "the same project gives the same estimate")
        self.assertEqual(one["total"]["frames"], 20)
        self.assertEqual(sum(p["frames"] for p in one["phases"]), 20)
        lo, hi = one["total"]["sheets"]
        self.assertGreaterEqual(lo, 2)  # 20 frames at most 12 per sheet
        self.assertLessEqual(lo, hi)
        self.assertLessEqual(one["total"]["images"][0], one["total"]["images"][1])
        self.assertFalse(one["align"]["comparable"], "dnfmodel estimate counts the class's 136 frames, this fixture has 20")
        # Drawing frames lowers what is left, never the from-scratch numbers.
        for k in range(4, 12):
            world = Image.new("RGBA", (500, 500))
            world.alpha_composite(figure(118, 46, (200, 60, 60, 255)), (227, 262))
            world.save(native / f"{k:04d}.png")
        three = self.json_cli("efficiency", "estimate", "flowchar")
        self.assertEqual(three["total"]["sheets"], one["total"]["sheets"])
        self.assertEqual(three["total"]["todo"], 12)
        self.assertLessEqual(three["total"]["todo_sheets"][1], one["total"]["todo_sheets"][1])


    def test_full_fighter_overlaps_dnfmodel_estimate(self):
        """136 frames in the shipped female fighter groups: the sheet count and dnfmodel estimate must not contradict."""
        preset = json.loads((ROOT / ".claude/skills/dnf-character-patch/assets/character_motions.json").read_text("utf-8"))["ft"]
        self.run_cli("workspace")
        self.run_cli("brief", "start", "ftchar", "--name", "测试", "--class", "女格斗家")
        self.run_cli("brief", "set", "ftchar", "scope.preset=full")
        design, _ = self.project("ftchar", frames=136)
        (design / "clips.json").write_text(json.dumps(dict(clips=preset["clips"]), ensure_ascii=False), "utf-8")
        r = self.json_cli("efficiency", "estimate", "ftchar")
        coarse = self.json_cli("estimate", "ftchar")
        self.assertTrue(r["align"]["comparable"])
        self.assertEqual(r["align"]["estimate_images"], coarse["model_calls"]["images"])
        self.assertTrue(r["align"]["overlap"], r["align"])
        self.assertEqual(r["total"]["frames"], 136)
        # 136 frames at 8-12 per sheet, whole actions: at least 12 sheets
        self.assertGreaterEqual(r["total"]["sheets"][0], 12)


class Todo(Base):
    def test_changed_frames_are_not_done_and_nothing_is_written(self):
        design, native = self.project(drawn=list(range(4, 12)))
        self.run_cli("pilot", "flowchar", "approve")  # records the sha of every pilot frame
        # The agent redraws frame 6 after the approval: its pixels change.
        world = Image.new("RGBA", (500, 500))
        world.alpha_composite(figure(110, 46, (40, 160, 200, 255)), (227, 270))
        world.save(native / "0006.png")
        before = tree(self.work)
        r = self.json_cli("efficiency", "todo", "flowchar")
        self.assertEqual(tree(self.work), before, "todo only reads")
        self.assertEqual(r["by_state"]["changed"]["frames"], [7])      # player frame 7 = file 0006
        self.assertIn(6, r["by_state"]["verified"]["frames"], "unchanged approved frames count as done")
        self.assertEqual(r["counts"]["verified"], 7)
        self.assertNotIn(6, r["generate"]["slots"], "a changed frame needs a look, not a new image")
        self.assertEqual(sorted(r["generate"]["slots"]), [0, 1, 2, 3] + list(range(12, 20)))
        covered = sorted(s for b in r["batches"] for s in b["slots"])
        self.assertEqual(covered, sorted(r["generate"]["slots"]), "every frame to generate is in exactly one batch")

    def test_import_records_bind_frames_to_pixels(self):
        """placement.json frames with the written sha (the sheet.py proposal) count as done until the frame changes."""
        import hashlib
        design, native = self.project(drawn=list(range(12, 20)))
        sha = lambda s: hashlib.sha1((native / f"{s:04d}.png").read_bytes()).hexdigest()[:16]
        batch = design / "sheets" / "walk"
        batch.mkdir(parents=True)
        (batch / "batch.json").write_text(json.dumps(dict(schema=2, batch="walk", slots=list(range(12, 20)))), "utf-8")
        (batch / "placement.json").write_text(json.dumps(dict(imports=[dict(batch="walk", frames=[
            dict(slot=s, frame=s + 1, sha=sha(s)) for s in range(12, 20)])])), "utf-8")
        Image.new("RGBA", (500, 500), (1, 2, 3, 255)).save(native / "0015.png")  # a later hand edit of one frame
        r = self.json_cli("efficiency", "todo", "flowchar")
        self.assertEqual(r["by_state"]["changed"]["frames"], [16])
        self.assertEqual(r["by_state"]["imported"]["frames"], [13, 14, 15, 17, 18, 19, 20])
        self.assertNotIn("verified", r["by_state"], "an import is not a review")
        self.assertNotIn(15, r["generate"]["slots"])

    def test_generated_sheet_is_reused_before_generating_again(self):
        design, native = self.project(drawn=list(range(4, 12)))
        batch = design / "sheets" / "walk"
        (batch / "sources").mkdir(parents=True)
        (batch / "batch.json").write_text(json.dumps(dict(schema=2, batch="walk", slots=list(range(12, 20)))), "utf-8")
        Image.new("RGB", (64, 64), (128, 128, 128)).save(batch / "sources" / "20261218-000000_walk.png")
        planned = design / "sheets" / "idle"
        planned.mkdir(parents=True)
        (planned / "batch.json").write_text(json.dumps(dict(schema=2, batch="idle", slots=[0, 1, 2, 3])), "utf-8")
        (planned / "prompt.md").write_text("# prompt", "utf-8")
        r = self.json_cli("efficiency", "todo", "flowchar")
        reuse = {p["batch"]: p for p in r["reuse"]}
        self.assertEqual(reuse["walk"]["state"], "generated")
        self.assertEqual(reuse["walk"]["slots"], list(range(12, 20)))
        self.assertEqual(reuse["idle"]["state"], "planned")
        self.assertEqual(sorted(r["generate"]["slots"]), [0, 1, 2, 3], "frames of an already generated sheet are not generated again")


if __name__ == "__main__":
    unittest.main()
