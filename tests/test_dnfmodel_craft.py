"""craft: which way to draw, and where the new way keeps its data. A stand-in program answers with fixed verdicts; no GPU,
model, game or download is needed."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import ROOT, Workspace  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from dnfmodel import craft  # noqa: E402
from dnfmodel.common import UserError  # noqa: E402

STUB = '''import json, os, sys
a = sys.argv[1:]
print("一行无关输出")
if os.environ.get("STUB_BROKEN"): sys.exit("自检坏了")
role = a[a.index("--职业") + 1] if "--职业" in a else None
status, gpu = os.environ.get("STUB_JOB", "ready"), os.environ.get("STUB_GPU", "ok")
text = dict(ok="你的显卡是 甲，可以录动作。", untested="你的显卡是 甲，达到要求，但这种配置还没实测过。先录一段试，成功再继续，不成功也可以改用【布丁云】云端渲染。",
            insufficient="你的显卡是 甲。录动作至少要 12GB 显存的 NVIDIA 显卡和 32GB 内存。推荐使用【布丁云】云端 H3 渲染，请先查询布丁点余额与预估点数，确认后再开始。")[gpu]
print(json.dumps(dict(ok=True, schema=1, gpu=dict(verdict=gpu, text=text), fixes=json.loads(os.environ.get("STUB_FIXES", "[]")),
    job=dict(asked=role, name=role, status=status, missing=[], text="资料缺握点") if role else None, jobs={}, home=os.environ["XGY_HOME"],
    setup=dict(ready=not os.environ.get("STUB_MISSING"), download_gb=35.1, minutes_100m=47, consented=bool(os.environ.get("STUB_YES")),
               install=dict(status=os.environ["STUB_INSTALL"], text="正在装：第 2 步，共 4 步。") if "STUB_INSTALL" in os.environ else None),
    roles=[dict(name="旧友", job="女法师")] if os.environ.get("STUB_ROLES", "1") == "1" else []), ensure_ascii=False))
'''


@unittest.skipUnless(os.name == "nt", "the new way runs on Windows only")
class Craft(Workspace):
    def setUp(self):
        super().setUp()
        self.kit = self.toolkit("工具 包", "99")
        self.config = self.work / ".local" / "craft.json"
        self.free = {k: v for k, v in self.env.items() if k not in ("DNFMODEL_CRAFT_KIT", "XGY_HOME")}

    def toolkit(self, name, version, code=STUB):
        """A folder with its own program, the way the toolkit was before it came with the skill."""
        kit = self.base / name
        (kit / "引擎").mkdir(parents=True)
        (kit / "新工艺.py").write_text(code, "utf-8")
        if version:
            (kit / "引擎" / "版本.txt").write_text(version, "utf-8")
        return kit

    def craft(self, *args, ok=True, **env):
        env.setdefault("DNFMODEL_CRAFT_KIT", str(self.kit))
        return json.loads(self.run_cli("craft", *args, "--json", env={**self.env, **env}, ok=ok).stdout)

    def plain(self, *args, ok=True, **env):
        """Without DNFMODEL_CRAFT_KIT: the registration decides."""
        self.env = self.free
        return self.run_cli("craft", *args, env=env, ok=ok)

    def test_ready_computer_and_job_use_the_new_way(self):
        r = self.craft("--role", "女法师", "--name", "新角色")
        self.assertEqual((r["route"], r["trial"], r["needs_consent"], r["cloud_available"], r["requires_cloud_consent"], r["warnings"], r["fixes"]),
                         ("h3_local", False, False, True, False, [], []))
        self.assertEqual((r["command"], r["next"], r["next_action"]), ("dnfmodel h3", "dnfmodel h3 新建 新角色 --职业 女法师 --英文 英文名", "h3_local_new"))
        self.assertEqual(r["home"], dict(path=str(self.kit), exists=True, source="env"))
        self.assertEqual(r["program"], dict(path=str(self.kit), version="99"))
        self.assertIn("可以录动作", r["reason"])
        self.assertIn("布丁云", r["reason"])

    def test_untested_computer_records_one_take_first(self):
        r = self.craft("--role", "女法师", STUB_GPU="untested")
        self.assertEqual((r["route"], r["trial"]), ("h3_local", True))
        self.assertIn("先录一段试", r["reason"])

    def test_weak_computer_routes_to_pudding_cloud_not_old_craft(self):
        r = self.craft("--role", "女枪手", STUB_GPU="insufficient", STUB_MISSING="1")
        self.assertEqual((r["route"], r["tell_player"], r["needs_consent"], r["cloud_available"], r["requires_cloud_consent"], r["next_action"]),
                         ("h3_cloud", True, False, True, True, "quote_pudding_cloud"))
        self.assertEqual(r["next"], 'pudding_cloud(action="quote")')
        for word in ("你的显卡是", "至少要", "布丁云"):
            self.assertIn(word, r["reason"])
        self.assertNotIn("改用逐帧画", r["reason"])
        asked = self.craft("--role", "女枪手", "--prefer", "new", STUB_GPU="insufficient")
        self.assertEqual(asked["route"], "h3_cloud", "weak GPU must route to h3_cloud, never old craft")
        self.assertTrue(asked["requires_cloud_consent"])

    def test_unfinished_job_warns_without_silent_old_fallback(self):
        for status in ("partial", "none", "unknown"):
            with self.subTest(status):
                r = self.craft("--role", "女枪手", STUB_JOB=status)
                self.assertEqual(r["route"], "h3_local")
                self.assertTrue(r["warnings"])
        r = self.craft("--role", "女法师", "--prefer", "h3_cloud")
        self.assertEqual((r["route"], r["requires_cloud_consent"], r["next_action"]), ("h3_cloud", True, "quote_pudding_cloud"))
        self.assertEqual(self.craft("--role", "女法师", "--prefer", "old")["route"], "old")

    def test_the_download_waits_for_the_player_once(self):
        r = self.craft("--role", "女法师", STUB_MISSING="1")
        self.assertEqual((r["needs_consent"], r["next"]), (True, "dnfmodel h3 安装"))
        self.assertIn("35.1GB（100M 宽带约 47 分钟），你同意以后才开始", r["reason"])
        r = self.craft("--role", "女法师", STUB_MISSING="1", STUB_YES="1")
        self.assertEqual((r["needs_consent"], r["next"]), (False, "dnfmodel h3 安装 --同意 --后台"))
        r = self.craft("--role", "女法师", STUB_MISSING="1", STUB_INSTALL="running")
        self.assertEqual((r["needs_consent"], r["next"]), (False, "dnfmodel h3 安装 --进度"))
        self.assertIn("第 2 步", r["reason"])

    def test_problems_that_can_be_fixed_are_passed_on(self):
        fix = dict(problem="显卡驱动太旧", fix="更新显卡驱动", blocking=True)
        r = self.craft("--role", "女法师", STUB_FIXES=json.dumps([fix]))
        self.assertEqual((r["route"], r["fixes"]), ("h3_local", [fix]))
        text = self.run_cli("craft", "--role", "女法师", env=dict(DNFMODEL_CRAFT_KIT=str(self.kit), STUB_FIXES=json.dumps([fix]))).stdout
        self.assertIn("要先处理：显卡驱动太旧。更新显卡驱动。", text)

    def test_switched_off_or_broken_routes_to_cloud(self):
        r = self.craft("--role", "女法师", DNFMODEL_CRAFT_KIT="none")
        self.assertEqual((r["ok"], r["route"], r["program"], r["requires_cloud_consent"]), (True, "h3_cloud", None, True))
        r = self.craft("--role", "女法师", STUB_BROKEN="1")
        self.assertEqual((r["route"], r["requires_cloud_consent"]), ("h3_cloud", True))
        self.assertIn("自检坏了", r["reason"])

    def test_existing_projects_keep_their_own_way(self):
        self.run_cli("workspace")
        registry = self.work / "design" / "projects.json"
        rows = json.loads(registry.read_text("utf-8-sig"))
        rows["projects"].append(dict(id="red", name="女法师改小红", current="red", designs=["red"]))
        registry.write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
        for name in ("red", "小红"):
            r = self.craft("--role", "女法师", "--name", name)
            self.assertEqual((r["route"], r["project"]), ("resume_legacy", "red"))
        rows["projects"].append(dict(id="pal", name="女法师改旧友", current="pal", designs=["pal"]))
        registry.write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
        both = self.craft("--name", "旧友")
        self.assertEqual((both["ambiguous"], both["project"], both["tell_player"]), (True, "pal", True))
        self.assertFalse(self.craft("--name", "pal")["ambiguous"])
        self.assertEqual(self.craft("--name", "旧友", "--prefer", "new")["project"], "旧友")
        rows["projects"].pop()
        registry.write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
        r = self.craft("--name", "小红", "--prefer", "new")
        self.assertEqual(r["route"], "h3_local")
        self.assertIn("旧工程不动", r["warnings"][0])
        r = self.craft("--name", "旧友", STUB_GPU="insufficient")
        self.assertEqual((r["route"], r["project"], r["next"], r["requires_cloud_consent"]), ("h3_cloud", "旧友", "dnfmodel h3 进度 旧友", True))
        self.assertIn("跑不动本地视频模型", r["warnings"][0])

    # ------------------------------------------------------------ the data folder

    def test_set_makes_the_folder_and_keeps_it(self):
        home = self.base / "另一个 盘" / "新工艺数据"
        r = json.loads(self.plain("--set", str(home), "--json").stdout)
        self.assertEqual(r["home"], dict(path=str(home), exists=True, source="registered"))
        self.assertEqual(json.loads(self.config.read_text("utf-8")), dict(schema=2, home=str(home)))
        settings = json.loads((home / "配置.json").read_text("utf-8"))
        self.assertEqual((settings["ComfyUI"], settings["游戏ImagePacks2"]), ("自动", "自动"), "no game known here")
        self.assertEqual([p.name for p in home.iterdir()], ["配置.json"], "nothing else is written")
        (home / "工作区" / "角色配置").mkdir(parents=True)
        other = json.loads(self.plain("--set", str(self.base / "第二处"), "--json").stdout)
        self.assertIn("没有动", other["note"])
        self.assertTrue((home / "工作区").is_dir())
        self.plain("--forget")
        self.assertFalse(self.config.exists())
        self.assertTrue((self.base / "第二处" / "配置.json").is_file(), "forgetting deletes nothing")

    def test_set_puts_its_own_folder_into_one_that_is_in_use(self):
        games = self.base / "下载"
        games.mkdir()
        (games / "别的东西.txt").write_text("x", "utf-8")
        r = json.loads(self.plain("--set", str(games), "--json").stdout)
        self.assertEqual(r["home"]["path"], str(games / craft.FOLDER))
        again = json.loads(self.plain("--set", str(games / craft.FOLDER), "--json").stdout)
        self.assertEqual(again["home"]["path"], str(games / craft.FOLDER), "our own folder is taken as it is")

    def test_set_refuses_places_that_cannot_work(self):
        before = self.plain("--set", str(self.base / "好的")).returncode, self.config.read_bytes()
        (self.base / "文件").write_text("", "utf-8")
        for place, word in (("相对/路径", "完整的路径"), (str(self.base / "文件"), "是一个文件"), (str(ROOT / "skills/dnfmodel/h3/数据"), "安装目录"),
                            (str(self.base / ("很长" * 80)), "太长"), ("Q:\\没有这个盘\\数据", "写不进去")):
            with self.subTest(place[-20:]):
                bad = self.plain("--set", place, "--json", ok=False)
                self.assertEqual(bad.returncode, 1)
                self.assertIn(word, json.loads(bad.stdout)["error"])
        self.assertEqual(self.config.read_bytes(), before[1])

    def test_an_old_registration_still_works_and_the_newer_program_runs(self):
        for version, runs in (("", "bundled"), ("0.0.9", "bundled"), ("99.1", "its own")):
            kit = self.toolkit(f"旧工具包_{version}", version)
            self.config.parent.mkdir(parents=True, exist_ok=True)
            self.config.write_text(json.dumps(dict(schema=1, toolkit=str(kit))), "utf-8")
            r = json.loads(self.plain("--role", "女法师", "--json").stdout)
            with self.subTest(version):
                self.assertEqual((r["home"]["path"], r["home"]["source"]), (str(kit), "registered"))
                self.assertEqual(r["program"]["path"], str(kit if runs == "its own" else craft.bundled()))
                self.assertEqual(json.loads(self.config.read_text("utf-8")), dict(schema=1, toolkit=str(kit)), "read, not rewritten")

    def test_a_registered_folder_that_is_gone_is_not_replaced_by_a_new_download(self):
        home = self.base / "移动硬盘"
        self.plain("--set", str(home))
        shutil.rmtree(home)
        r = json.loads(self.plain("--role", "女法师", "--json").stdout)
        self.assertEqual((r["home"]["exists"], r["setup"], r["needs_consent"], r["next"]), (False, None, False, None))
        self.assertTrue(r["fixes"][0]["blocking"])
        self.assertIn(str(home), r["fixes"][0]["problem"])
        self.assertIn("现在找不到", self.plain("--role", "女法师").stdout)
        for command in ("安装", "进度"):
            refused = self.run_cli("h3", command, ok=False)
            self.assertEqual(refused.returncode, 1)
            self.assertIn("接好硬盘", refused.stderr)
        self.assertEqual(self.run_cli("h3", "帮助").returncode, 0)
        self.assertFalse(home.exists())


class Places(unittest.TestCase):
    """The choice of a disk, without looking at the real ones."""

    def test_ssd_with_enough_room_comes_before_a_bigger_hard_disk(self):
        gb = 10**9
        for rows, best in (
                ([("C:\\", 90 * gb, True, False), ("D:\\", 300 * gb, True, False)], "D:\\"),
                ([("C:\\", 90 * gb, True, False), ("D:\\", 2000 * gb, False, False)], "C:\\"),
                ([("C:\\", 30 * gb, True, False), ("D:\\", 2000 * gb, False, False)], "D:\\"),
                ([("C:\\", 90 * gb, False, False), ("E:\\", 900 * gb, True, True)], "C:\\"),
                ([("C:\\", 30 * gb, True, False), ("E:\\", 900 * gb, True, True)], "E:\\"),
                ([("C:\\", 30 * gb, True, False), ("D:\\", 40 * gb, False, False)], "D:\\"),
                ([("C:\\", 90 * gb, None, False), ("D:\\", 100 * gb, None, False)], "D:\\")):
            with self.subTest(rows=rows):
                self.assertEqual(craft.suggest(rows), Path(best) / craft.FOLDER)
        self.assertEqual(craft.suggest([]).name, craft.FOLDER)

    def test_real_disks_answer(self):
        rows = craft.drives()
        self.assertTrue(all(len(r) == 4 and r[1] >= 0 and r[2] in (True, False, None) for r in rows), rows)

    def test_a_whole_drive_is_never_taken(self):
        with mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "write_text"), mock.patch.object(Path, "unlink"):
            root = Path(Path.cwd().anchor)
            self.assertEqual(craft.choose(str(root)), root / craft.FOLDER)

    def test_the_game_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(craft, "game_path", return_value=Path(temp).resolve() / "游戏" / "ImagePacks2"):
            with self.assertRaisesRegex(UserError, "游戏目录"):
                craft.choose(str(Path(temp) / "游戏" / "数据"))

    def test_a_folder_that_was_only_found_is_data_and_its_program_is_not_run(self):
        with tempfile.TemporaryDirectory() as temp:
            found = Path(temp) / craft.FOLDER
            (found / "引擎").mkdir(parents=True)
            (found / "新工艺.py").write_text("", "utf-8")
            (found / "引擎" / "版本.txt").write_text("99", "utf-8")
            fakes = dict(registered=mock.Mock(return_value=None), drives=mock.Mock(return_value=[(temp, 9e10, True, False)]))
            with mock.patch.multiple(craft, **fakes), mock.patch.dict(os.environ), mock.patch.object(craft.env, "WORK", Path(temp) / "工作区"), \
                    mock.patch.object(Path, "home", return_value=Path(temp) / "没有"):
                os.environ.pop("DNFMODEL_CRAFT_KIT", None)
                place = craft.locate()
                self.assertEqual((place.path, place.source), (found, "found"))
                self.assertEqual(craft.program(place), craft.bundled())
                shutil.rmtree(found)
                self.assertEqual(craft.locate().source, "suggested")
                self.assertFalse(found.exists(), "a suggestion creates nothing")


class Docs(unittest.TestCase):
    def test_skill_routes_and_keeps_consent_with_the_player(self):
        skill = (ROOT / "skills/dnfmodel/SKILL.md").read_text("utf-8")
        self.assertIn("references/video-craft.md", skill)
        self.assertIn("必须由玩家本人同意", skill)
        doc = (ROOT / "skills/dnfmodel/references/video-craft.md").read_text("utf-8")
        for word in ("同意下载", "挑定妆", "看试录", "验收成品"):
            self.assertIn(word, doc)


if __name__ == "__main__":
    unittest.main()
