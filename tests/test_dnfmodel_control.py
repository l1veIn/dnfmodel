"""Self-contained checks. No local toolkit, real client, model, GPU or network required."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/dnfmodel_cli.py"
sys.path.insert(0, str(ROOT / "scripts"))
from dnfmodel import control  # noqa: E402
from dnfmodel.common import UserError  # noqa: E402
from dnf_resources import write_npk, write_v2  # noqa: E402


class Catalog(unittest.TestCase):
    def test_self_contained(self):
        self.assertIsNone(re.search(r"[A-Za-z]:[\\/]|WeGame|@|原神|描述|角色配置|\.pkl|\.png|工作区",
                                    control.CATALOG.read_text("utf-8")))
        r = control.query()
        self.assertEqual((r["roles"], r["bodies"], r["segments"], r["reference_only"], r["loops"]), (18, 16, 443, 3, 36))
        self.assertEqual(control.query("缔造者", "走路")["body"], "女法师")
        self.assertEqual(control.query("黑武", "04")["body"], "男鬼剑")
        self.assertEqual(control.query("狂战士")["shared_with"], ["黑暗武士"])
        self.assertTrue(control.query("女法师", "16")["reference_only"])
        with self.assertRaises(UserError):
            control.query("弓箭手", "03../")
        with self.assertRaises(UserError):
            control.timeline(0, list(range(11)), True)

    def test_all_windows(self):
        blue = green = 0
        for job in control.catalog().values():
            keys = job["分段"]
            self.assertEqual(len(keys), len({k[:2] for k in keys}))
            for key in keys:
                s = control.segment(job, key)
                ids = s["frames"]
                self.assertTrue(all(0 <= i < job["帧数"] for i in ids))
                self.assertTrue(all(x > 0 and x % 8 == 0 for x in s["window"]))
                blue += len(ids) if s["tint"] else 0
                green += int(s["coat"])
                t = control.timeline(job["待机帧"], ids, s["loop"])
                spans = t["spans"]
                self.assertEqual([i for i, _, _ in spans[2:2+t["n"]]], ids)
                self.assertEqual(spans[:2], [[job["待机帧"], 0, 9], [ids[-1] if s["loop"] else ids[0], 9, 18]])
                self.assertEqual((t["T"], spans[-1][2]), (124, 124))
                self.assertTrue(all(a < b for _, a, b in spans))
                self.assertTrue(all(x[2] == y[1] for x, y in zip(spans, spans[1:])))
        self.assertEqual((blue, green), (281, 15))


class Offline(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.work = self.base / "隔离工作区"
        self.env = dict(os.environ, DNFMODEL_HOME=str(self.work), DNFMODEL_STATE=str(self.base / "state"),
                        DNF_IMAGEPACKS2=str(self.base / "无客户端"), DNFMODEL_CRAFT_KIT="none")

    def run_cli(self, *args, env=None, ok=True):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(CLI), *args], cwd=self.base,
                                env=self.env | (env or {}), capture_output=True, encoding="utf8", timeout=60)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result

    def test_no_site_packages_or_client(self):
        proc = subprocess.run([sys.executable, "-B", "-S", "-X", "utf8", str(CLI), "control", "弓箭手", "02", "--json"],
                              cwd=self.base, env=self.env, capture_output=True, encoding="utf8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["frames"], list(range(4, 12)))
        self.assertFalse(self.work.exists())
        for args in [("弓箭手",), ("弓箭手", "02")]:
            error = self.run_cli("control", *args, "--render", "--json", ok=False)
            self.assertNotEqual(error.returncode, 0)
            self.assertFalse(json.loads(error.stdout)["ok"])
        self.assertFalse((self.work / "exports").exists())

    def client(self, delta=0):
        folder = self.base / "模拟客户端" / "ImagePacks2"
        folder.mkdir(parents=True)
        j = control.catalog()["弓箭手"]
        packs = {}
        n = j["帧数"] + delta
        meta = [dict(x=215, y=220, canvas_width=500, canvas_height=500)] + [dict(link=0)] * (n - 1)
        for name in j["叠层顺序"]:
            p = folder / ("sprite_character_archer_equipment_avatar_" + name.split("/")[0] + ".NPK")
            path = "sprite/character/archer/equipment/avatar/" + name + ".img"
            image = Image.new("RGBA", (72, 110), "orange") if name == j["素体"] else Image.new("RGBA", (1, 1))
            packs.setdefault(p, []).append((path, write_v2([image]*n, meta)))
        for p, content in packs.items():
            p.write_bytes(write_npk(content))
        self.env.update(DNF_IMAGEPACKS2=str(folder), DNFMODEL_CRAFT_KIT="none")
        return folder

    def test_render_and_replay(self):
        import av
        folder = self.client()
        before = {p: p.read_bytes() for p in folder.iterdir()}
        r = json.loads(self.run_cli("control", "弓箭手", "02", "--render", "--json").stdout)
        self.assertEqual({p: p.read_bytes() for p in folder.iterdir()}, before)
        self.assertTrue(Path(r["folder"]).is_relative_to(self.work / "exports"))
        with av.open(r["video"]) as clip:
            self.assertEqual(clip.streams.video[0].average_rate, 24)
            self.assertEqual(sum(1 for _ in clip.decode(video=0)), 124)
        with Image.open(r["preview"]) as board:
            self.assertEqual(board.size, (r["n"]*r["w"]*3, r["h"]*6))
        self.assertTrue(all(r["marks"][str(i)]["blue"] > 0 for i in r["frames"]))
        meta = json.loads(Path(r["metadata"]).read_text("utf8"))
        for name, digest in meta["sha256"].items():
            self.assertEqual(hashlib.sha256((Path(r["folder"]) / name).read_bytes()).hexdigest(), digest)
        # Pass the saved timing/coordinate contract to the actual CPU picker using a synthetic lane.
        import numpy as np
        from dnfmodel import control_pose, pick_frames
        fake = self.base / "mock.mp4"
        lane = np.full((meta["h"]*4, meta["w"]*4, 3), 128, np.uint8)
        lane[100:500, 160:360] = [255, 180, 30]
        control_pose._video(fake, dict(meta, rz=4), {int(i): lane for i in meta["org"]})
        task = Path(r["metadata"])
        proposal = pick_frames.propose(task, fake, self.base, task_sha=pick_frames.digest(task),
                                       lane_sha=pick_frames.digest(fake), control_sha=meta["sha256"][r["motion"]])
        self.assertEqual([item["slot"] for item in proposal["rows"]], r["frames"])

    def test_replay_repeated_pose_and_sha_guard(self):
        sys.path.insert(0, str(Path(__file__).parent))
        try:
            from test_dnfmodel_replay import make
        finally:
            sys.path.pop(0)
        folder = self.client()
        parent = folder.parent / "Replay" / "SkillReplay" / "Archer"
        parent.mkdir(parents=True)
        record = make(18, scenes=[(0,[1,3]),(50,[2]),(180,[1]),(300,[1])],
                      skin=b"sprite/character/archer/equipment/avatar/skin/ac_body0001.img")
        (parent / "test.rep").write_bytes(record)
        args = ("replay", "plan", "弓箭手", "test", "--segment", "1", "--render", "--json")
        error = self.run_cli(*args, "--expect", "stale", ok=False)
        self.assertIn("指纹", json.loads(error.stdout)["error"])
        self.assertFalse((self.work/"exports").exists())
        m = json.loads(self.run_cli(*args, "--expect", hashlib.sha256(record).hexdigest()).stdout)
        self.assertEqual(m["frames"], [12,108,12])
        self.assertEqual(len(set(map(tuple, m["org"].values()))), 1)
        self.assertEqual(m["effect_calls"][0]["frame"], 7)
        self.assertTrue(Path(m["page"]).is_file())
        with Image.open(m["preview"]) as board:
            w = board.width//3
            self.assertEqual(board.crop((0,0,w,board.height)).tobytes(),
                             board.crop((w*2,0,w*3,board.height)).tobytes())
        self.assertEqual((parent/"test.rep").read_bytes(), record)

    def test_no_client_writes_and_no_partial_jobs(self):
        folder = self.client(delta=1)
        for home in (folder, self.work):
            err = self.run_cli("control", "弓箭手", "02", "--render", "--json", ok=False, env={"DNFMODEL_HOME": str(home)})
            self.assertFalse(json.loads(err.stdout)["ok"])
        self.assertFalse((folder / "exports").exists())
        self.assertFalse(list((self.work / "exports/control").glob("*")))
