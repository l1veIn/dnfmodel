"""Offline skill recipes and CPU package integration with a tiny synthetic client."""
import hashlib
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from dnfmodel import extras, fx, fx_render, fx_atlas
from dnfmodel.common import UserError
from dnf_resources import read_npk, write_npk, write_v2


class Knowledge(unittest.TestCase):
    def test_offline_atlas_matches_knowledge(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(fx_atlas.env, "WORK", Path(folder)):
            r = fx_atlas.export_atlas()
            self.assertEqual((18, 71, 1398), (r["classes"], r["jobs"], r["entries"]))
            self.assertEqual(fx_atlas.export_atlas(), r)
            page = Path(r["atlas"]).read_text("utf-8")
            self.assertNotIn("https://", page)
            data = json.loads(page.split('id="data">')[1].split("</script>")[0])
            self.assertEqual(len(data["items"]), r["entries"] + r["supplements"])
            lightning, = [s for s in data["items"] if s["folder"] == "atexcalibur"]
            self.assertEqual(lightning["elements"]["光"], 3)
            self.assertEqual(lightning["elements"]["火"], 4)
            if shutil.which("node"):
                script = page.split("<script>")[1].split("</script>")[0]
                subprocess.run(["node", "--check"], input=script.encode(), check=True, timeout=20)

    def test_brief_preserves_total_and_risk(self):
        from dnfmodel.cli import main
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            self.assertEqual(0, main(["fx", "plan", "女枪手", "机械师", "RX-78", "--brief", "--json"]))
        p = json.loads(buf.getvalue())
        self.assertEqual((len(p["图层"]), p["其余候选层"], p["next"]), (8, 9, "resolve_scope"))

    def test_light_does_not_change_shared_finish(self):
        p = fx.plan("女鬼剑", "剑宗", "雷鸣千军破", element="光")
        self.assertEqual((46, 3, 37), (p["总层数"], p["候选层"], p["候选帧位"]))
        self.assertEqual(p["保留"], {"多属性共用": 1, "其他属性": 15, "未分属性": 27})
        end = next(r for r in p["图层"] if r["文件"] == "ex_slash_mulight_end.img")
        self.assertEqual(end["跳过"], "多属性共用")
        self.assertTrue(fx.plan("女鬼剑", "驭剑士", "雷鸣千军破", element="光", images=[end["文件"]])["暂停原因"])

    def test_history_and_unknowns(self):
        args = ("女枪手", "机械师")
        r = fx.plan(*args, "RX-78")
        self.assertTrue(r["暂停原因"])
        self.assertFalse(fx.plan(*args, "RX-78", shared=True)["暂停原因"])
        self.assertEqual(17, len(r["图层"]))
        self.assertTrue(all(row["IMG"].startswith("sprite/monster/gunner/") for row in r["图层"]))
        s, = extras.query(*extras.find(*args), skill="RX-78")["技能特效"]
        self.assertEqual(s["IMG数"], r["总层数"])
        self.assertIn("未核实", extras.as_text({"职业": args[0], "转职": args[1], "盘点日期": "", "技能特效": [s]}))
        p = fx.plan("女法师", "元素师", "湮灭黑洞")
        self.assertEqual(18, sum(bool(row.get("历史分工")) for row in p["图层"]))
        with self.assertRaises(UserError):
            fx.plan("女法师", "战斗法师", "炫纹爆")
        with self.assertRaises(UserError):
            fx.plan(*args, "RX-78", images=["*.img"])
        with self.assertRaises(UserError):
            fx.plan("女鬼剑", "驭剑士", "雷鸣千军破", element="风")

    def test_shared_across_roles(self):
        self.assertTrue(fx.plan("女法师", "小魔女", "elementalquake")["暂停原因"])


class CpuFx(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name) / "中文 work"
        self.client = Path(tmp.name) / "client" / "ImagePacks2"
        self.client.mkdir(parents=True)
        self.recipe = dict(cls="女鬼剑", sub="驭剑士", skill="雷鸣千军破", element="光")
        self.p = fx.plan(**self.recipe)
        meta = [dict(x=-5, y=33, canvas_width=500, canvas_height=600), dict(link=0)]
        entries = []
        for i, row in enumerate(row for row in self.p["图层"] if not row["跳过"]):
            color = (10, 66, 220, 175) if not i else (100, 100, 100, 125)
            data = write_v2([Image.new("RGBA", (9, 6), color), None], meta)
            row.update(版本="V2", 帧数=2, 指纹=hashlib.sha1(data).hexdigest()[:8])
            entries.append((row["IMG"], data))
        self.src = self.client / self.p["NPK"]
        self.raw = write_npk(entries)
        self.src.write_bytes(self.raw)
        self.name = entries[0][0]
        for m in (patch.object(fx_render.env, "WORK", self.work),
                  patch.object(fx_render, "require_game", return_value=self.client),
                  patch.object(fx_render, "plan", return_value=self.p)):
            m.start()
            self.addCleanup(m.stop)

    def test_review_separate_from_build_and_only_changes_packaged(self):
        r = fx_render.preview(self.p, self.recipe, "蓝>金")
        self.assertEqual(1, r["changed_layers"])
        self.assertFalse(list(self.work.rglob("*.NPK")))
        self.assertIn("data:image/png", Path(r["preview"]).read_text("utf-8"))
        b = fx_render.build(r["ticket"])
        self.assertEqual(b, fx_render.build(r["ticket"]))
        self.assertTrue(b["readback"])
        self.assertFalse(b["game_verified"])
        out = Path(b["package"])
        e, = read_npk(out)
        self.assertEqual((self.name, 2, 2), (e["path"], e["frame_count"], e["version"]))
        self.assertEqual(1, json.loads(Path(b["report"]).read_text("utf-8"))["checks"][0]["links"])
        self.assertEqual(self.src.read_bytes(), self.raw)
        self.assertEqual([self.src], list(self.client.iterdir()))

    def test_stop_on_drift_or_tampering(self):
        r = fx_render.preview(self.p, self.recipe, "全部>紫")
        self.src.write_bytes(self.raw[:-1] + bytes([self.raw[-1] ^ 1]))
        with self.assertRaisesRegex(UserError, "指纹"):
            fx_render.build(r["ticket"])
        Path(r["preview"]).with_name("recipe.json").write_text("{}", "utf-8")
        with self.assertRaisesRegex(UserError, "改动"):
            fx_render.build(r["ticket"])
        with self.assertRaises(UserError):
            fx_render.build("../malformed")
        self.assertFalse(list(self.work.rglob("*.NPK")))

    def test_refuse_client_and_no_change(self):
        with self.assertRaisesRegex(UserError, "没有可见"):
            fx_render.preview(self.p, self.recipe, "绿>红")
        with patch.object(fx_render.env, "WORK", self.client):
            with self.assertRaisesRegex(UserError, "游戏目录"):
                fx_render.preview(self.p, self.recipe, "全部>金")
        self.assertEqual([self.src], list(self.client.iterdir()))


if __name__ == "__main__":
    unittest.main()
