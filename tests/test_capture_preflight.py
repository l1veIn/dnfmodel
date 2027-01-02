"""Offline checks. No toolkit installation, service, game or GPU required."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnfmodel import capture_bridge as bridge, capture_preflight as preflight  # noqa: E402
from dnfmodel.common import UserError  # noqa: E402


def task():
    return dict(name="14转身", role="actor", w=128, h=160, z=4, rz=3, T=5, pic2=1,
                spans=[[1, 0, 2], [106, 2, 4], [107, 4, 5]], first=1, n=2,
                loop=False, org={str(n): [20, 20] for n in (1, 106, 107)},
                A="14_A.png", back="14_back.png", motion="14_motion.mp4")


class Preflight(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)

    def test_only_record_requires_comfy_python(self):
        (self.tmp / "新工艺.py").touch()
        kit = self.tmp / "引擎"
        kit.mkdir()
        (kit / "paths.py").write_text('def comfy_python(): raise RuntimeError("NO_MODEL_ENV")', "utf-8")
        (kit / "ctx.py").write_text(
            'from pathlib import Path\nRD=OUT=Path(__file__).parent\nNAME="demo"\nJOB={}\n'
            'def hook(name): pass\ndef seg(no): raise ValueError("CHECKED_ON_CPU")', "utf-8")
        for name in ("control.py", "record.py"):
            (kit / name).touch()
        (kit / "描述.json").write_text("{}", "utf-8")
        req = dict(project="demo", stages=["01"], group=False)
        for cmd in ("check", "prepare"):
            r = preflight._kit(self.tmp, dict(req, cmd=cmd))
            self.assertEqual(r["rows"][0]["error"], "CHECKED_ON_CPU")
        r = preflight._kit(self.tmp, dict(req, cmd="record"))
        self.assertIn("NO_MODEL_ENV", r["error"])

    def test_separate_sides_alone_are_not_enough(self):
        for height, expected in ((117, False), (115, True)):
            sides = [dict(tall=h, hard=[]) for h in (height, 114)]
            with patch("dnfmodel.style.check", side_effect=sides) as check:
                out = preflight.pair("front", "back", cell=11, tall=115)
                self.assertEqual(out["ok"], expected)
                self.assertEqual(out["grid_range"], [9.9, 12.32])
                self.assertEqual(check.call_args.args[-1], "back")

    def test_select_a_group(self):
        self.assertEqual(preflight._views(["01", "14"], ["01=-", "14=106,107"]), {"01": [], "14": [106, 107]})
        for values in (["02=-"], ["01=4,4"], ["01=0", "01=3"]):
            with self.assertRaises(UserError):
                preflight._views(["01"], values)

    def test_correct_segment_and_slot_order(self):
        spec = {"帧": [106, 107]}
        bridge.validate_task(task(), "actor", "14转身", spec, [106])
        for bad in (dict(pic2=0), dict(role="other"), dict(T=6), dict(name="14同号"),
                    dict(A="../alien.png"), dict(spans=[[1, 0, 2], [106, 3, 4], [107, 4, 5]])):
            with self.assertRaises(ValueError):
                bridge.validate_task(dict(task(), **bad), "actor", "14转身", spec, [106])

    def test_back_image_requires_wired_graph_and_matching_input(self):
        m = task()
        g = {k: dict(inputs={}) for k in ("5", "6", "7", "8", "9")}
        for key, index in (("A", "5"), ("back", "9"), ("motion", "7")):
            name = "cur_" + m[key]
            (self.tmp / name).write_text(key)
            g[index]["inputs"]["file" if key == "motion" else "image"] = name
        g["8"]["inputs"]["video"] = ["7", 0]
        enc = g["6"]["inputs"]
        enc.update({"ref_images.ref_image_0": ["5", 0], "ref_videos.ref_video_0": ["8", 0],
                    "width": 512, "height": 640, "length": 5})
        with self.assertRaisesRegex(ValueError, "背面"):
            bridge.graph_inputs(g, m, self.tmp)
        enc["ref_images.ref_image_1"] = ["9", 0]
        old = bridge.graph_inputs(g, m, self.tmp)
        (self.tmp / "cur_14_back.png").write_text("changed")
        self.assertNotEqual(old, bridge.graph_inputs(g, m, self.tmp))

    def test_profession_costume_and_pose_overrides(self):
        spec = {"帧": [106, 107], "绿衣摆": 1}
        job = {"衣摆描述": "brown split coat tails", "描述要改的词": ["coat"],
               "动作描述": {"14转身": "He lifts his coat."}}
        ctx = SimpleNamespace(SEGS={"分段": {"14转身": spec}}, JOB=job)
        bridge.configure(ctx, "14转身", {}, [106])
        self.assertNotIn("brown", job["衣摆描述"])
        self.assertTrue(spec["背面图"])
        desc = {"动作": {"14转身": "Turn."}, "禁用词": ["amber lining"]}
        for d, text in (({}, "He lifts his coat."), (desc, "Turn. brown split coat tails"),
                        (desc, "Turn. Amber lining."), (desc, "Other.")):
            with self.assertRaises(ValueError):
                bridge.validate_text("14转身", spec, d, job, text)
        control = SimpleNamespace(text=lambda k, s: "Turn. Hold.")
        with bridge.action_note(control, "14转身", desc, job, "Head low."):
            self.assertEqual(control.text("14转身", spec), "Turn. Head low. Hold.")
        self.assertEqual(control.text("14转身", spec), "Turn. Hold.")
        with self.assertRaises(ValueError):
            bridge.configure(ctx, "14转身", desc, [110])

    def test_new_inputs_invalidate_only_their_own_cache(self):
        base = dict(prompt="turn", workflow="v1", control="clip", back="view", front="face")
        c1, l1 = bridge.cache_paths(self.tmp, bridge.digest(base), 1)
        c2, l2 = bridge.cache_paths(self.tmp, bridge.digest(base), 2)
        self.assertEqual(c1, c2)
        self.assertNotEqual(l1, l2)
        for key in base:
            new = bridge.digest({**base, key: "revision"})
            self.assertNotEqual(c1, bridge.cache_paths(self.tmp, new, 1)[0])

    def test_atomic_ownership(self):
        path = bridge.allocation(self.tmp, "角色", "14")
        def attempt(n):
            return bridge.claim(path, {"ticket": n})
        with ThreadPoolExecutor(8) as pool:
            result = list(pool.map(attempt, range(32)))
        self.assertEqual(sum(result), 1)
        self.assertTrue(result[json.loads(path.read_text())["ticket"]])
        with self.assertRaises(ValueError):
            with bridge.preparing(self.tmp, "角色", "14"):
                self.fail("busy segment cannot be prepared")
        with bridge.preparing(self.tmp, "角色", "15"):
            self.assertFalse(bridge.claim(bridge.allocation(self.tmp, "角色", "15"), {}))

    def test_shared_lock_nonblocking(self):
        with bridge.exclusive(self.tmp / "busy.lock"):
            with self.assertRaises(ValueError):
                with bridge.exclusive(self.tmp / "busy.lock"):
                    self.fail("second recorder was allowed")

    def test_reprepare_quarantines_previous_inputs_and_rejects_time_change(self):
        name = "角色"
        key = "14转身"
        ctx = SimpleNamespace(NAME=name, OUT=self.tmp/name, SEGS={"分段": {key: {"帧": [106, 107]}}},
                              JOB={"动作描述": {key: "turn"}})
        record = SimpleNamespace(queue_file=lambda: self.tmp/"queue", running=lambda: None)
        spec = dict(task(), role=name, coat=0)
        req = dict(revise=False, pool=self.tmp, views={"14": [106]})
        control = SimpleNamespace(text=lambda k, s: "turn", doll=lambda *a: np.ones((2, 2, 4)),
                                  cut=lambda array, *a: array, OUT=ctx.OUT)
        def fake_make(k):
            folder = control.OUT/"任务"
            folder.mkdir()
            bridge.save(folder/(k+".json"), spec)
            (folder/(k+".txt")).write_text("new" if req["revise"] else "old")
            return dict(spec, spans=[tuple(s) for s in spec["spans"]])
        control.make = fake_make
        with patch.object(bridge, "validate_views"):
            bridge.prepare(ctx, control, record, key, req, {})
            req["revise"] = True
            bridge.prepare(ctx, control, record, key, req, {})
            self.assertEqual(next((ctx.OUT/"备料历史").rglob("*.txt")).read_text(), "old")
            self.assertEqual((ctx.OUT/"任务"/(key+".txt")).read_text(), "new")
            spec["org"]["106"][1] += 2
            with self.assertRaisesRegex(ValueError, "落格坐标"):
                bridge.prepare(ctx, control, record, key, req, {})
        self.assertEqual(control.OUT, ctx.OUT)
        self.assertFalse(bridge.allocation(self.tmp, name, "14").exists())

    def test_existing_cloud_receipt_skip(self):
        ticket = bridge.allocation(self.tmp, "角色", "14")
        bridge.claim(ticket, dict(owner="cloud"))
        ctx = SimpleNamespace(NAME="角色", WORK=self.tmp, OUT=self.tmp / "角色")
        req = dict(seed=1, pool=self.tmp, ticket="123", review="ok")
        row = dict(stage="14", task="/task", task_sha="old", control_sha="x", input_sha256="123")
        self.assertTrue(bridge.record_one(ctx, None, None, req, row)["skipped"])
        self.assertEqual(bridge.load(ticket), {"owner": "cloud"})

    def test_local_redo_requires_archived_fault_new_seed_and_original(self):
        path = bridge.allocation(self.tmp, "角色", "14")
        with self.assertRaisesRegex(ValueError, "已有录像"):
            bridge.previous_takes(path, "角色", "14", {"1"}, 3)
        original = self.tmp / "old.mp4"
        original.write_bytes(b"original")
        d = self.tmp / ".picks/faults" / path.stem
        d.mkdir(parents=True)
        fault = dict(project="角色", stage="14", source=bridge.sha(original), reason="姿势错误",
                     previous=dict(owner="local", seed=1, project="角色", stage="14",
                                   video=str(original), video_sha256=bridge.sha(original)))
        bridge.save(d / "id.json", fault)
        with self.assertRaisesRegex(ValueError, "新种子"):
            bridge.previous_takes(path, "角色", "14", {"1"}, 1)
        self.assertEqual(bridge.previous_takes(path, "角色", "14", {"1"}, 2), {"1"})
        original.write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "归档"):
            bridge.previous_takes(path, "角色", "14", {"1"}, 2)

    def test_offline_worker_resume_and_corruption(self):
        role = "角色"
        ctx = SimpleNamespace(NAME=role, OUT=self.tmp / role)
        request = dict(pool=self.tmp, seed=2, ticket="a"*64)
        path = bridge.allocation(self.tmp, role, "03")
        bridge.claim(path, dict(owner="local", status="running", seed=2, ticket=request["ticket"]))
        (self.tmp / "prompt").write_text("test", "utf8")
        row = dict(stage="03", prompt=str(self.tmp / "prompt"))
        observed = []
        class Files:
            def __init__(self, *args):
                pass
        def run():
            def simulate(no, seed):
                files = record.Files(no, seed)
                observed.append((files.C.exists(), files.L.exists()))
                for f, step in ((files.C, "E"), (files.L, "S")):
                    f.write_text("ok", "ascii")
                    record.note(步骤=step)
            record = SimpleNamespace(one=simulate, Files=Files, graph=None, note=lambda **e: None)
            with patch.object(sys, "argv", ["bridge", "_跑", "03", "2"]):
                bridge.guarded_worker(ctx, record, request, row)
        run()
        run()
        cond, latent = bridge.cache_paths(ctx.OUT / "录像", request["ticket"], 2)
        cond.write_bytes(b"bad")
        latent.write_bytes(b"bad")
        run()
        self.assertEqual(observed, [(False, False), (True, True), (False, False)])


if __name__ == "__main__":
    unittest.main()
