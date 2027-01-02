"""The new workflow's entry (`dnfmodel h3`), its verdict about a computer, and its installer (skills/dnfmodel/h3).

No graphics card, game, model or network is needed: computers are made up (XGY_模拟显卡), downloads come from a server in this
process that can misbehave, and an installation runs from a copy of the program whose folder is compared afterwards.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import tokenize
import unittest
from urllib.parse import unquote
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dnfmodel import CLI, ROOT, Workspace  # noqa: E402

H3 = ROOT / "skills" / "dnfmodel" / "h3"
GOOD_CARD = "NVIDIA GeForce RTX 4070 SUPER,11.99,31.8"


def clean(**more):
    """The environment of a computer that has never seen this tool. Everything asked of 127.0.0.1 stays off any proxy."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("XGY_", "DNFMODEL_", "DNF_", "CODEX_", "HTTP_", "HTTPS_", "ALL_", "PYTHON"))}
    return dict(env, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", NO_PROXY="127.0.0.1", **more)


def tree(folder):
    return {p.relative_to(folder).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns) for p in Path(folder).rglob("*") if p.is_file()}


def program(home, *args, where=H3, ok=0, **env):
    r = subprocess.run([sys.executable, "-X", "utf8", str(where / "新工艺.py"), *args], env=clean(XGY_HOME=str(home), **env), capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    if ok is not None and r.returncode != ok:
        raise AssertionError(f"{args} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


def inside(home, code, *args, where=H3, **env):
    """Runs code with the program's own modules importable."""
    head = f"import sys; sys.path[:0] = [{str(where / '引擎')!r}, {str(where / '引擎' / '安装')!r}]\n"
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", head + code, *args], env=clean(XGY_HOME=str(home), **env), capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    if r.returncode:
        raise AssertionError(r.stdout + r.stderr)
    return [json.loads(line) for line in r.stdout.splitlines() if line.startswith(("{", "["))]


class Folder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="新工艺 测试 ", ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home = self.base / "玩家 的数据"


# ---------------------------------------------------------------- can this computer do it


def machine(*cards, ram=32, **more):
    return dict(显卡=[dict(名=n, 显存=v, **k) for n, v, k in cards], 内存=ram, **more)


S4070 = ("NVIDIA GeForce RTX 4070 SUPER", 11.99, {})
NO, MAYBE, YES = "insufficient", "untested", "ok"
CLOUD_WAY = ("至少要 12GB 显存的 NVIDIA 显卡（RTX 20 系或更新）和 32GB 内存", "布丁云")
#   what, the computer, verdict, tier, words the player reads
COMPUTERS = [
    ("no NVIDIA card", "无,0,32", NO, None, ("没有找到 NVIDIA 显卡", *CLOUD_WAY)),
    ("AMD card", dict(显卡=[], 别的显卡=["AMD Radeon RX 6700 XT"], 内存=32), NO, None, ("这台电脑是 AMD Radeon RX 6700 XT", *CLOUD_WAY)),
    ("card without a driver", dict(显卡=[], 没驱动="Microsoft 基本显示适配器", 内存=32), NO, None, ("驱动没装好", "布丁云", "重启后再判断一次")),
    ("GTX 1060 6GB", "NVIDIA GeForce GTX 1060 6GB,6,16", NO, None, ("你的显卡是 GTX 1060 6GB", "型号太老", *CLOUD_WAY)),
    ("GTX 1080 Ti", "NVIDIA GeForce GTX 1080 Ti,11,32", NO, None, ("型号太老", *CLOUD_WAY)),
    ("RTX 3060 8GB", "NVIDIA GeForce RTX 3060,8,32", NO, None, ("RTX 3060，显存 8GB", *CLOUD_WAY)),
    ("RTX 3060 12GB, 16GB RAM", "NVIDIA GeForce RTX 3060,12,16", NO, None, ("显存 12GB）够用，但内存只有 16GB", *CLOUD_WAY)),
    ("RTX 3060 12GB, 32GB RAM", "NVIDIA GeForce RTX 3060,12,32", MAYBE, "12GB显存/32GB内存", ("还没实测过", "先录一段试")),
    ("RTX 4070 SUPER", GOOD_CARD, YES, "12GB显存/32GB内存", ("显存 12GB），内存 32GB", "同一档的电脑实测过", "每段约 3–4 分钟，一套一般 27 段，约 1.5–2 小时")),
    ("RTX 4080", "NVIDIA GeForce RTX 4080,15.99,32", MAYBE, "16GB显存/32GB内存", ("还没实测过", "先录一段试")),
    ("RTX 5090 24GB", "NVIDIA GeForce RTX 5090,23.88,64", YES, "24GB显存/64GB内存", ("每段约 2 分钟，一套一般 27 段，约 1 小时",)),
    ("RTX 4090, 32GB RAM", "NVIDIA GeForce RTX 4090,23.99,32", MAYBE, "16GB显存/32GB内存", ("还没实测过",)),
    ("laptop of a tested series", "NVIDIA GeForce RTX 4080 Laptop GPU,11.99,32", MAYBE, "12GB显存/32GB内存", ("还没实测过",)),
    ("Tesla P40", "Tesla P40,22.4,64", NO, None, ("型号太老", *CLOUD_WAY)),
    ("old architecture known by number", machine(("NVIDIA 某卡", 24, dict(架构=6.1)), ram=64), NO, None, ("型号太老",)),
    ("Windows 10", machine(S4070, 系统=19045), MAYBE, "12GB显存/32GB内存", ("Windows 10", "先录一段试")),
]


@unittest.skipUnless(os.name == "nt", "the new way runs on Windows only")
class Computers(Folder):
    ASK = "import json, os, judge, mem\nfor s in json.loads(sys.argv[1]):\n    os.environ['XGY_模拟显卡'] = s; print(json.dumps(dict(judge.result(sys.argv[2] or None), env=mem.card_env()), ensure_ascii=False))"

    def ask(self, *computers, role="", home=None):
        return inside(home or self.home, self.ASK, json.dumps([c if isinstance(c, str) else json.dumps(c, ensure_ascii=False) for c in computers]), role)

    def test_every_computer_gets_the_right_answer_and_a_sentence(self):
        answers = self.ask(*(c[1] for c in COMPUTERS))
        self.assertEqual(len(answers), len(COMPUTERS))
        for (what, _, verdict, tier, words), r in zip(COMPUTERS, answers):
            with self.subTest(what):
                gpu = r["gpu"]
                self.assertEqual((gpu["verdict"], gpu["tier"]), (verdict, tier), gpu["text"])
                self.assertEqual(gpu["tested"], verdict == YES)
                self.assertEqual(bool(gpu["time"]["clip_seconds"]), verdict == YES, "no made-up time for a card nobody measured")
                for word in words:
                    self.assertIn(word, gpu["text"])
                self.assertEqual(r["schema"], 1)
        self.assertFalse(self.home.exists(), "asking creates nothing")

    def test_problems_that_can_be_fixed_are_no_verdict(self):
        old = ("NVIDIA GeForce RTX 4070 SUPER", 11.99, dict(驱动="560.94"))
        new = ("NVIDIA GeForce RTX 4070 SUPER", 11.99, dict(驱动="580.88"))
        rows = self.ask(machine(old), machine(new), machine(S4070, 虚拟=32), machine(S4070, 硬盘=20), machine(S4070, 硬盘=500), machine(old, ram=16))
        self.assertEqual([r["gpu"]["verdict"] for r in rows], [YES] * 5 + [NO])
        for r, word in zip(rows, ("驱动太旧（560.94，要 580 或更新）", None, "虚拟内存太小", "只剩 20GB", None, None)):
            with self.subTest(word):
                self.assertEqual(len(r["fixes"]), bool(word), r["fixes"])
                if word:
                    self.assertIn(word, r["fixes"][0]["problem"])
                    self.assertTrue(r["fixes"][0]["blocking"])
                    self.assertGreater(len(r["fixes"][0]["fix"]), 8)
        self.assertIn("录之前要先处理", rows[0]["gpu"]["text"])

    def test_the_card_that_is_chosen_is_the_one_that_records(self):
        """nvidia-smi counts by slot, CUDA puts the fastest first: only the UUID names the same card in both."""
        cards = [("Tesla P40", 24, dict(编号="GPU-old", 架构=6.1)), ("NVIDIA GeForce RTX 3060", 12, dict(编号="GPU-small", 架构=8.6)),
                 ("NVIDIA GeForce RTX 4090", 24, dict(编号="GPU-big", 架构=8.9))]
        for order in (cards, cards[::-1], [cards[2], cards[0], cards[1]]):
            r, = self.ask(machine(*order, ram=64))
            self.assertEqual(r["gpu"]["name"], "RTX 4090")
            self.assertEqual(r["env"], dict(CUDA_DEVICE_ORDER="PCI_BUS_ID", CUDA_VISIBLE_DEVICES="GPU-big"))
        same = [("NVIDIA GeForce RTX 3060", 12, dict(编号="GPU-a", 架构=8.6)), ("NVIDIA GeForce RTX 4070", 12, dict(编号="GPU-b", 架构=8.9))]
        self.assertEqual(self.ask(machine(*same))[0]["env"]["CUDA_VISIBLE_DEVICES"], "GPU-b", "same room: the newer one")
        self.home.mkdir()
        (self.home / "配置.json").write_text(json.dumps({"显卡": "3060"}), "utf-8")
        self.assertEqual(self.ask(machine(*same))[0]["env"]["CUDA_VISIBLE_DEVICES"], "GPU-a", "the player's own choice")

    def test_time_is_for_this_job_and_learns_from_this_computer(self):
        a, b = self.ask(GOOD_CARD, role="女法师")[0], self.ask(GOOD_CARD, role="女鬼剑")[0]
        self.assertEqual((a["job"]["status"], b["job"]["status"]), ("ready", "ready"))
        self.assertLess(a["gpu"]["time"]["clips"], b["gpu"]["time"]["clips"])
        self.assertEqual(a["gpu"]["time"]["clips"], a["job"]["clips"])
        log = self.home / "工作区" / "甲" / "录制记录.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text("\n".join(json.dumps(dict(段=f"{k:02d}", 种子="1", 步骤=s, 秒=100)) for k in range(5) for s in "ESD"), "utf-8")
        r, = self.ask("NVIDIA GeForce RTX 3060,12,32")
        self.assertEqual((r["gpu"]["verdict"], r["gpu"]["tested"], r["gpu"]["time"]["clip_seconds"]), (YES, False, [350, 350]))
        self.assertIn("这台电脑已经录成过 5 段", r["gpu"]["text"])

    def test_classes_are_found_by_what_players_call_them(self):
        for asked, name, status in (("女法", "女法师", "ready"), ("奶妈", "女圣职者", "ready"), ("fighter_at", "男格斗家", "ready"), ("黑武", "男鬼剑", "ready"),
                                    ("缔造者", "女法师", "ready"), ("漫游枪手", None, "unknown")):
            with self.subTest(asked):
                job = self.ask(GOOD_CARD, role=asked)[0]["job"]
                self.assertEqual((job["name"], job["status"], bool(job["note"])), (name, status, asked in ("黑武", "缔造者")))
        self.assertIn("分男女", job["text"])

    def test_what_is_missing_and_how_much(self):
        r, = self.ask(GOOD_CARD)
        s = r["setup"]
        self.assertEqual((s["ready"], s["sheet_ready"], s["comfyui"], s["install"], s["consented"], len(s["missing_models"])), (False, False, False, None, False, 3))
        self.assertTrue(30 < s["download_gb"] < 40 and s["disk_gb"] > s["download_gb"] and s["need_free_gb"] >= 40 and s["minutes_100m"] > 30, s)
        self.assertEqual(s["place"], str(self.home))
        long = self.home / ("很长" * 80)
        self.assertIn("路径太长", self.ask(GOOD_CARD, home=long)[0]["fixes"][0]["problem"])

    def test_dnfmodel_passes_the_sentence_on(self):
        env = clean(DNFMODEL_HOME=str(self.base / "工作区"), DNFMODEL_STATE=str(self.base / "state"), DNFMODEL_CRAFT_KIT=str(self.home))
        for card, route, mark in ((GOOD_CARD, "h3_local", "✓ 新工艺：你的显卡是 RTX 4070 SUPER"), ("Tesla P40,22.4,64", "h3_cloud", "· 新工艺：你的显卡是 Tesla P40")):
            env["XGY_模拟显卡"] = card
            r = subprocess.run([sys.executable, "-X", "utf8", str(CLI), "craft", "--role", "女法师", "--json"], env=env, capture_output=True, text=True, encoding="utf-8")
            answer = json.loads(r.stdout)
            self.assertEqual((answer["route"], answer["reason"][:6]), (route, "你的显卡是 "))
            r = subprocess.run([sys.executable, "-X", "utf8", str(CLI), "doctor"], env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertIn(mark, r.stdout)
        self.assertFalse(self.home.exists())


# ---------------------------------------------------------------- dnfmodel h3


ECHO = '''import json, os, sys, time
print(json.dumps(dict(args=sys.argv[1:], cwd=os.getcwd(), **{k: os.environ.get(k) for k in ("XGY_HOME", "XGY_SAY", "XGY_ROLE", "PYTHONPATH")}), ensure_ascii=False))
if "等" in sys.argv: time.sleep(20)
print("给人看的错误", file=sys.stderr)
sys.exit(7 if "失败" in sys.argv else 0)
'''


@unittest.skipUnless(os.name == "nt", "the new way runs on Windows only")
class Entry(Workspace):
    def setUp(self):
        super().setUp()
        self.env = clean(DNFMODEL_HOME=str(self.work), DNFMODEL_STATE=str(self.state), DNF_IMAGEPACKS2=str(self.base / "没有游戏"))
        self.home = self.base / "还没有 的数据"

    def echo(self):
        kit = self.base / "回声"
        (kit / "引擎").mkdir(parents=True)
        (kit / "新工艺.py").write_text(ECHO, "utf-8")
        (kit / "引擎" / "版本.txt").write_text("99", "utf-8")
        self.env["DNFMODEL_CRAFT_KIT"] = str(kit)
        return kit

    def test_arguments_and_exit_code_go_through_untouched(self):
        kit = self.echo()
        for args in ([], ["定妆出图", "我的 角色", "--参考", "图 一.png", "--json", "--home", "x"], ["安装", "--进度", "--json"], ["录制", "甲", "--全部", "--后台"],
                     ["-h"], ["--help"], ["选定妆", "甲", "-1", "", 'a"b', "50%", "c:\\d\\"]):
            with self.subTest(args):
                r = self.run_cli("h3", *args, env=dict(PYTHONPATH="别的软件", XGY_ROLE="旧的"))
                said = json.loads(r.stdout)
                self.assertEqual(said["args"], args)
                self.assertEqual((said["XGY_HOME"], said["XGY_SAY"], said["XGY_ROLE"], said["PYTHONPATH"]), (str(kit), "dnfmodel h3", None, None))
                self.assertEqual(Path(said["cwd"]), self.base, "a relative picture path means the caller's folder")
                self.assertIn("给人看的错误", r.stderr)
        self.assertEqual(self.run_cli("h3", "失败", ok=False).returncode, 7)

    def test_output_appears_while_it_runs(self):
        self.echo()
        p = subprocess.Popen([sys.executable, "-X", "utf8", str(CLI), "h3", "等"], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            self.assertEqual(json.loads(p.stdout.readline().decode("utf-8"))["args"], ["等"])
            self.assertIsNone(p.poll(), "the first line came before the end")
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            p.wait()
            p.stdout.close()

    def test_reading_creates_nothing_and_names_the_players_command(self):
        self.env.update(DNFMODEL_CRAFT_KIT=str(self.home), XGY_模拟显卡=GOOD_CARD)
        said = ""
        for args in (["帮助"], ["--帮助"], ["-h"], ["判断"], ["安装"], ["安装", "--进度"], ["安装", "--停下"], ["进度"], ["进度", "--json"], ["职业"]):
            r = self.run_cli("h3", *args)
            said += r.stdout + r.stderr
        for args, word in ((["没有这个"], "没有“没有这个”这个命令"), (["录制", "甲", "01"], "没有叫“甲”的角色"), (["检查"], "必须先处理")):
            r = self.run_cli("h3", *args, ok=False)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn(word, r.stderr + r.stdout)
            self.assertNotIn("Traceback", r.stderr)
            said += r.stdout + r.stderr
        self.assertIn("dnfmodel h3 安装 --同意 --后台", said)
        self.assertNotIn("新工艺.cmd", said)
        self.assertFalse(self.home.exists(), "reading leaves no folder behind")
        self.assertEqual([n for n in ("配置.json", "工作区", "运行环境", "进度.md") if (H3 / n).exists()], [], "player data never lands beside the program")

    def test_nothing_is_downloaded_against_the_odds(self):
        """Weak computer, full disk, no network allowed: refused before a folder exists. The yes itself is always needed."""
        self.env["DNFMODEL_CRAFT_KIT"] = str(self.home)
        poor = json.dumps(machine(S4070, 硬盘=20), ensure_ascii=False)
        for card, extra, word in (("Tesla P40,22.4,64", {}, "没有开始下载"), (poor, {}, "空间不够，没有开始"),
                                  (GOOD_CARD, dict(CODEX_SANDBOX_NETWORK_DISABLED="1"), "沙箱外运行")):
            r = self.run_cli("h3", "安装", "--同意", ok=False, env=dict(extra, XGY_模拟显卡=card))
            self.assertEqual(r.returncode, 1)
            self.assertIn(word, r.stderr)
        r = self.run_cli("h3", "安装", env=dict(XGY_模拟显卡=GOOD_CARD))
        self.assertIn("这是演练，什么都没下载", r.stdout)
        self.assertIn("玩家没有亲口同意，或者说“你决定”，都不算同意", r.stdout)
        self.assertLess(len(r.stdout.splitlines()), 30, "one screen")
        self.assertFalse(self.home.exists())

    def test_the_first_command_that_writes_makes_the_folder_and_keeps_it(self):
        drive, game = self.base / "空的盘", self.base / "游戏" / "ImagePacks2"
        drive.mkdir()
        code = ("import sys; sys.path.insert(0, sys.argv.pop(1)); drive, game, base = (sys.argv.pop(1) for _ in range(3))\n"
                "from pathlib import Path\nfrom dnfmodel import craft, cli\nreal = craft.is_data\n"
                "craft.drives = lambda: [(drive, 9e10, True, False)]; craft.game_path = lambda: Path(game)\n"
                "craft.is_data = lambda f: str(f).startswith(base) and real(f)\nsys.exit(cli.main(sys.argv[1:]))")

        def run(*args):
            r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ROOT / "scripts"), str(drive), str(game), str(self.base), *args],
                               env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return r
        home, saved = drive / "DNF新工艺工具包", self.work / ".local" / "craft.json"
        self.assertEqual(json.loads(run("craft", "--json").stdout)["home"], dict(path=str(home), exists=False, source="suggested"))
        run("h3", "判断")
        self.assertEqual((home.exists(), saved.exists()), (False, False))
        r = run("h3", "新建", "我的角色", "--职业", "女法师", "--英文", "my_role")
        self.assertIn("建好", r.stdout)
        self.assertIn("dnfmodel h3 定妆画布 我的角色", r.stdout)
        self.assertIn(f"新工艺的数据都放在 {home}", r.stderr)
        self.assertEqual(json.loads(saved.read_text("utf-8")), dict(schema=2, home=str(home)))
        self.assertEqual(json.loads((home / "配置.json").read_text("utf-8"))["游戏ImagePacks2"], game.as_posix())
        r = self.run_cli("h3", "进度")  # without the made-up drive: the registration is what counts now
        self.assertIn("我的角色（女法师）", r.stdout)
        self.assertEqual(r.stderr, "")
        made = json.loads(self.run_cli("h3", "进度", "我的角色", "--json").stdout)
        self.assertEqual([(x["name"], x["job"], x["frames"]) for x in made["roles"]], [("我的角色", "女法师", 0)])

    def test_a_name_that_would_break_a_command_line_is_refused(self):
        self.env["DNFMODEL_CRAFT_KIT"] = str(self.home)
        for name in (["我的", "角色"], ["我的 角色"], ["a.b"], ["a/b"]):
            r = self.run_cli("h3", "新建", *name, "--职业", "女法师", "--英文", "my_role", ok=False)
            self.assertIn("不要带空格", r.stderr)
        self.assertFalse(self.home.exists())

    def test_the_program_does_not_run_from_the_skill_folder_by_itself(self):
        """Without XGY_HOME it would take its own folder for the player's."""
        r = subprocess.run([sys.executable, "-X", "utf8", str(H3 / "新工艺.py"), "判断"], env=clean(), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("请用：dnfmodel h3 判断", r.stderr)


# ---------------------------------------------------------------- commands that work without naming everything


STAND_IN = '''
import json, sys, types
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1)); busy, waiting, landed, broken = json.loads(sys.argv.pop(1))
import 新工艺 as program, record, 排队录
from paths import WORK, 人话, jload
say = lambda **k: print(json.dumps(k, ensure_ascii=False)) or 0
program.ready = lambda record: None
program.boot = lambda: say(again=sys.argv[1:])
record.running = lambda: busy and dict(角色=busy, pid=1)
record.resume = lambda back=False: say(resume=record.NAME, back=back)
排队录.line = lambda: waiting
排队录.main = lambda jobs=None, again=False: say(line_up=record.NAME)
role = WORK / "角色配置" / "甲" / "角色.json"
asset = lambda kind, name: next((f for f in [WORK / "甲" / kind / name] if f.is_file()), None)
sys.modules["ctx"] = types.SimpleNamespace(OUT=WORK / "甲", RD=role.parent, EXT={}, p=Path, asset=asset, SEGS={"分段": {"01待机": {}, "02走路": {}}},
                                           CFG=jload(role) if role.is_file() else {})
def one(no, seed):
    if [no, seed] in broken: raise 人话(f"{no} 坏了")
    say(land=f"{no}:{seed}")
sys.modules["landing"] = types.SimpleNamespace(done=lambda no, seed: [no, seed] in landed, one=one)
sys.exit(program.main())
'''


@unittest.skipUnless(os.name == "nt", "the new way runs on Windows only")
class ShortForms(Folder):
    """Every form in the help has to work as it is written there. Recording and landing themselves are stood in for."""

    def role(self, name, left=0, **config):
        folder = self.home / "工作区" / "角色配置" / name
        folder.mkdir(parents=True)
        (folder / "角色.json").write_text(json.dumps(dict(dict(职业="女法师", 版本="v01", 选用=[]), **config), ensure_ascii=False), "utf-8")
        self.left(name, left)

    def left(self, name, count, age=0):
        queue = self.home / "工作区" / name / "录制队列.json"
        queue.parent.mkdir(parents=True, exist_ok=True)
        queue.unlink(missing_ok=True)
        if count:
            queue.write_text(json.dumps([[f"{k:02d}", "1"] for k in range(1, count + 1)]), "utf-8")
            os.utime(queue, (time.time() - age,) * 2)

    def run_it(self, *args, busy=None, waiting=(), landed=(), broken=(), ok=0):
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", f"import sys; sys.path.insert(0, {str(H3 / '引擎')!r})\n" + STAND_IN, str(H3),
                            json.dumps([busy, list(waiting), list(landed), list(broken)]), *args],
                           env=clean(XGY_HOME=str(self.home), XGY_SAY="dnfmodel h3"), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, ok, f"{args}\n{r.stdout}\n{r.stderr}")
        self.assertNotIn("Traceback", r.stderr)
        done = {}
        for line in r.stdout.splitlines():
            if line.startswith("{"):
                for key, value in json.loads(line).items():
                    done.setdefault(key, []).append(value)
        return done, r.stdout + r.stderr

    def test_continue_finds_the_one_that_was_not_finished(self):
        self.role("甲")
        self.role("乙")
        for args in (["继续"], ["继续", "--后台"], ["继续", "--排队"]):
            done, said = self.run_it(*args)
            self.assertEqual(done, {}, args)
            self.assertIn("没有录到一半的，不用继续", said)
        self.left("乙", 3)
        for args, back in ((["继续"], False), (["继续", "--后台"], True)):
            done, said = self.run_it(*args)
            self.assertEqual((done["resume"], done["back"]), (["乙"], [back]))
            self.assertEqual(done["again"], [["继续", "乙", *args[1:]]], "the second process gets the name, it does not look again")
            self.assertIn("接着录 乙，还剩 3 段", said)
        self.assertEqual(self.run_it("继续", "--排队")[0]["line_up"], ["乙"])
        for args in (["继续", "甲", "--后台"], ["继续", "--后台", "甲"]):
            done, _ = self.run_it(*args)
            self.assertEqual((done["resume"], done["back"]), (["甲"], [True]), args)

    def test_continue_lists_several_and_starts_none(self):
        self.role("甲")
        self.role("乙")
        self.left("甲", 2, age=500)
        self.left("乙", 12, age=100)
        self.left("删掉的角色", 4)
        for args in (["继续"], ["继续", "--后台"]):
            done, said = self.run_it(*args, ok=1)
            self.assertEqual(done, {})
            self.assertIn("有 2 个角色没录完", said)
            self.assertRegex(said, r"(?s)dnfmodel h3 继续 乙 +还剩 12 段.+dnfmodel h3 继续 甲 +还剩 2 段")
        # One is being recorded or waits for its turn: that one is not unfinished, the other is meant.
        self.assertEqual(self.run_it("继续", "--排队", busy="甲")[0]["line_up"], ["乙"])
        self.assertEqual(self.run_it("继续", "--后台", waiting=["乙"])[0]["resume"], ["甲"])
        self.left("乙", 0)
        for flag, words in ((False, "甲 正在录，不用继续"), (True, "甲 已要求暂停，录完这一段才停下")):
            if flag:
                (self.home / "工作区" / "暂停.flag").write_text("1")
            done, said = self.run_it("继续", "--后台", busy="甲")
            self.assertEqual(done, {})
            self.assertIn(words, said)

    def test_landing_without_numbers_takes_what_is_new(self):
        self.role("甲", 选用=["01:2:0,1", "01:2:2"])
        _, said = self.run_it("落格", "丙", ok=1)
        self.assertIn("没有叫“丙”的角色", said)
        takes = self.home / "工作区" / "甲" / "录像"
        takes.mkdir(parents=True)
        for name in ("01_s1.mp4", "01_s2.mp4", "02_s7.mp4", "77_s1.mp4", "02.cond.pt", "02_s7.json"):
            (takes / name).write_bytes(b"")
        landed = [["01", "1"], ["01", "2"]]
        self.assertEqual(self.run_it("落格", "甲", landed=landed)[0]["land"], ["02:7"])
        self.assertEqual(self.run_it("落格", "甲")[0]["land"], ["01:1", "01:2", "02:7"])
        self.assertEqual(self.run_it("落格", "甲", "--全部", landed=landed)[0]["land"], ["01:2", "02:7"], "of a clip that was chosen only that take")
        self.assertEqual(self.run_it("落格", "甲", "01:1", "02")[0]["land"], ["01:1", "02:20261222"])
        done, said = self.run_it("落格", "甲", landed=[*landed, ["02", "7"]])
        self.assertEqual(done.get("land"), None)
        self.assertIn("录好的都落过格了", said)
        done, said = self.run_it("落格", "甲", broken=[["01", "2"]], ok=1)
        self.assertEqual(done["land"], ["01:1", "02:7"], "one bad take does not hold up the others")
        self.assertIn("1 段没落成：01:2", said)
        shutil.rmtree(takes)
        self.role("乙")
        (self.home / "工作区" / "角色配置" / "甲" / "角色.json").write_text(json.dumps(dict(职业="女法师", 版本="v01", 选用=[]), ensure_ascii=False), "utf-8")
        self.assertIn("还没有录像。先试录一两段：dnfmodel h3 录制 甲 01", self.run_it("落格", "甲", ok=1)[1])

    def test_a_missing_name_is_said_so(self):
        self.role("甲")
        for args, words in ((["录制", "--全部", "--后台"], "命令后面先写角色名：dnfmodel h3 录制 角色名"), (["落格"], "命令后面先写角色名"),
                            (["新建", "乙"], "写上职业：dnfmodel h3 新建 乙 --职业 女法师"), (["新建"], "写上角色名")):
            done, said = self.run_it(*args, ok=1)
            self.assertEqual(done, {})
            self.assertIn(words, said)


# ---------------------------------------------------------------- downloads


class Shop(http.server.BaseHTTPRequestHandler):
    """http://…/<way>/<file>: the same files, handed out well or badly."""
    protocol_version = "HTTP/1.1"
    files, asked, pause, over = {}, [], .03, threading.Event()

    def log_message(self, *args):
        pass

    def do_GET(self):
        way, _, name = unquote(self.path).lstrip("/").partition("/")
        data, wanted = self.files.get(name), re.match(r"bytes=(\d+)-", self.headers.get("Range") or "")
        start = int(wanted[1]) if wanted else 0
        self.asked.append((way, name, start))
        if data is None or way == "missing":
            return self.send_error(404)
        if way == "forbidden":
            return self.send_error(403)
        if way == "page":  # what a hotel network or a dead mirror answers
            data, wanted, start = "<html>请先登录</html>".encode(), None, 0
        if way == "wrong":
            data = bytes(len(data))
        if way == "plain":  # does not know Range
            wanted, start = None, 0
        body = data[start:]
        self.send_response(206 if wanted else 200)
        if wanted:
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            if way == "cut":
                self.wfile.write(body[:len(body) // 3 + 1])
                self.close_connection = True
            elif way == "slow":
                for i in range(0, len(body), 16384):
                    self.wfile.write(body[i:i + 16384])
                    time.sleep(Shop.pause)
            elif way == "stuck":  # three quarters, then nothing more
                self.wfile.write(body[:len(body) * 3 // 4])
                self.wfile.flush()
                Shop.over.wait(60)
                self.close_connection = True
            else:
                self.wfile.write(body)
        except OSError:
            self.close_connection = True


class Served(Folder):
    def setUp(self):
        super().setUp()
        Shop.files, Shop.asked, Shop.pause, Shop.over = {}, [], .03, threading.Event()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Shop)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(Shop.over.set)
        self.shop = f"http://127.0.0.1:{server.server_port}/"


DATA = bytes(range(256)) * 1200  # 307,200 bytes
FETCH = '''
import json, 安装 as I
q = json.loads(sys.argv[1]); I.REST, I.TEST, I.WINDOW, I.PATIENCE, I.BIG = .05, .2, .3, 1.5, q.get("big", 10**9)
to = I.HOME / "下 载" / "文件.bin"; g = I.组([(w if w.startswith("http") else q["shop"] + w) + "/" for w in q["ways"]]); g.v.update({q["shop"] + k + "/": v for k, v in q.get("known", {}).items()})
try: I.fetch(g, "file.bin", to, q["size"], q["sha"]); e = None
except SystemExit as x: e = str(x)
print(); print(json.dumps(dict(error=e, left=sorted(p.name for p in to.parent.iterdir()), counted=I.S["已下"], speed={k.split("/")[-2]: v for k, v in g.v.items()}), ensure_ascii=False))
'''


@unittest.skipUnless(os.name == "nt", "the new way runs on Windows only")
class Downloads(Served):
    def fetch(self, *ways, have=None, **more):
        Shop.files["file.bin"] = DATA
        folder = self.home / "下 载"
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in (have or {}).items():
            (folder / name).write_bytes(data)
        Shop.asked.clear()
        r = inside(self.home, FETCH, json.dumps(dict(shop=self.shop, ways=ways, size=len(DATA), sha=hashlib.sha256(DATA).hexdigest(), **more)))[-1]
        if not r["error"]:
            self.assertEqual((folder / "文件.bin").read_bytes(), DATA)
        return r

    def test_one_good_source(self):
        r = self.fetch("good")
        self.assertEqual((r["error"], r["left"], r["counted"]), (None, ["文件.bin"], len(DATA)))
        self.assertIsNone(self.fetch("good")["error"])
        self.assertEqual(Shop.asked, [], "a file that is right is not fetched again")

    def test_an_interrupted_download_goes_on(self):
        r = self.fetch("good", have={"文件.bin.part": DATA[:100_000]})
        self.assertEqual((r["error"], r["left"], r["counted"]), (None, ["文件.bin"], len(DATA) - 100_000))
        self.assertEqual(Shop.asked, [("good", "file.bin", 100_000)])

    def test_another_source_goes_on_where_the_first_broke_off(self):
        r = self.fetch("cut", "good")
        self.assertIsNone(r["error"])
        self.assertEqual([a[0] for a in Shop.asked], ["cut", "good"])
        self.assertEqual(Shop.asked[1][2], len(DATA) // 3 + 1)

    def test_one_source_that_keeps_breaking_off_is_enough(self):
        self.assertIsNone(self.fetch("cut")["error"])
        starts = [a[2] for a in Shop.asked]
        self.assertEqual(starts, sorted(set(starts)), "always forward")

    def test_sources_with_something_else_are_passed_over(self):
        r = self.fetch("page", "forbidden", "missing", "good")
        self.assertIsNone(r["error"])
        self.assertEqual([a[0] for a in Shop.asked], ["page", "forbidden", "missing", "good"])
        (self.home / "下 载" / "文件.bin").unlink()
        self.assertIsNone(self.fetch("plain", "good", have={"文件.bin.part": DATA[:9]})["error"], "a source that cannot continue is not asked twice")
        (self.home / "下 载" / "文件.bin").unlink()
        r = self.fetch("page", "missing")
        self.assertIn("下不到", r["error"])
        self.assertIn("HTTP 404", r["error"])

    def test_wrong_contents_never_stay(self):
        r = self.fetch("wrong", "good")
        self.assertEqual((r["error"], r["left"], r["counted"]), (None, ["文件.bin"], len(DATA)))
        (self.home / "下 载" / "文件.bin").unlink()
        r = self.fetch("wrong")
        self.assertIn("三次内容都不对", r["error"])
        self.assertEqual((r["left"], len(Shop.asked)), ([], 3))
        r = self.fetch("good", have={"文件.bin": DATA[:-1] + b"?"})
        self.assertEqual((r["error"], r["left"]), (None, ["文件.bin", "文件.bin.坏"]), "the player's file is set aside, not deleted")

    def test_the_fastest_source_wins_and_the_test_is_not_wasted(self):
        r = self.fetch("slow", "missing", "good", big=1)
        self.assertIsNone(r["error"])
        self.assertGreater(r["speed"]["good"], r["speed"]["slow"])
        self.assertEqual(r["speed"]["missing"], 0)
        self.assertEqual(r["counted"], len(DATA), "what the tests fetched is used")

    def test_a_source_that_slows_down_is_left(self):
        r = self.fetch("slow", "good", known=dict(slow=9e9, good=5e9))
        self.assertIsNone(r["error"])
        self.assertEqual([a[0] for a in Shop.asked], ["slow", "good"])
        self.assertGreater(Shop.asked[1][2], 0)

    def test_no_network_ends_with_a_sentence(self):
        r = self.fetch("http://127.0.0.1:9", have={"文件.bin.part": DATA[:50]})
        self.assertIn("已下的都留着", r["error"])
        self.assertEqual(r["left"], ["文件.bin.part"])


# ---------------------------------------------------------------- a whole installation


def packed(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def wheel(name):
    info = f"{name}-1.0.dist-info/"
    files = {f"{name}.py": f"where = {name!r}\n", info + "METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n",
             info + "WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    record = "".join(f"{n},sha256={base64.urlsafe_b64encode(hashlib.sha256(d.encode()).digest()).rstrip(b'=').decode()},{len(d)}\n" for n, d in files.items())
    return packed({**files, info + "RECORD": record + info + "RECORD,,\n"})


def digest(files):
    """The fingerprint of an unpacked ComfyUI, computed the way 来源.json says."""
    return hashlib.sha256("".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in sorted(files.items())).encode()).hexdigest()


COMFY = {"main.py": b"x = 1\n", "comfyui_version.py": b'__version__ = "0.42.1"\n', "comfy_extras/nodes_minimax_h3.py": b"", "blueprints/A (x).json": b"{}"}


@unittest.skipUnless(os.name == "nt", "the new way runs on Windows only")
class Installation(Served):
    """The program is copied, and its list of sources points at the server above."""

    def setUp(self):
        super().setUp()
        self.skill = self.base / "技能 文件夹" / "dnfmodel"
        self.h3 = self.skill / "h3"
        shutil.copytree(H3, self.h3)
        (self.skill / "SKILL.md").write_text("", "utf-8")
        self.model = os.urandom(4 << 20)  # more than the installer keeps in memory before writing
        self.card = dict(XGY_SAY="dnfmodel h3", XGY_模拟显卡=GOOD_CARD)

    def sources(self, python=b"-", **comfy):
        """Rewrites the copy's lists: three packages, one model, a tiny ComfyUI."""
        good, table = [self.shop + "good/"], self.h3 / "引擎" / "安装" / "来源.json"
        wheels = {n: wheel(n) for n in ("first", "torchlike")}
        Shop.files.update({f"{n}-1.0-py3-none-any.whl": d for n, d in wheels.items()}, **{"model.bin": self.model, "python.tar.gz": python,
                          "comfy.zip": packed({f"ComfyUI-abc/{n}": d for n, d in COMFY.items()})}, **{f"raw/{n}": d for n, d in COMFY.items()})
        src = json.loads(table.read_text("utf-8"))
        src["ComfyUI"].update({"压缩包": [self.shop + "good/comfy.zip"], "清单": self.shop + "good/list.json", "逐个文件": [self.shop + "good/raw/"],
                               "文件数": len(COMFY), "清单SHA256": digest(COMFY), "字节": len(Shop.files["comfy.zip"]), **comfy})
        src["Python"].update({"文件": "python.tar.gz", "字节": len(python), "SHA256": hashlib.sha256(python).hexdigest(), "来源": good})
        src["PyPI"]["来源"] = src["PyTorch"]["来源"] = good
        src["模型"].update({"来源": good, "文件": [{"位置": "model.bin", "字节": len(self.model), "SHA256": hashlib.sha256(self.model).hexdigest(), "用途": "模型"}]})
        table.write_text(json.dumps(src, ensure_ascii=False), "utf-8")
        rows = [dict(名=n, 文件=f"{n}-1.0-py3-none-any.whl", 字节=len(d), SHA256=hashlib.sha256(d).hexdigest(), **({"先装": 1} if n == "first" else {"组": "PyTorch"}))
                for n, d in wheels.items()]
        (table.parent / "依赖清单.json").write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
        (table.parent / "依赖锁定.txt").write_text("".join(f"{r['名']}==1.0 \\\n    --hash=sha256:{r['SHA256']}\n    # via 甲\n" for r in rows), "utf-8")
        shutil.rmtree(self.home, ignore_errors=True)

    def python(self):
        """A Python as small as the redirector of a virtual environment, in the layout of the standalone builds."""
        if not importlib.util.find_spec("pip") and not (Path(sys.base_prefix) / "Lib/site-packages/pip").is_dir():
            self.skipTest("this Python has no pip")
        venv = self.base / "空环境"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True, capture_output=True)
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            for name, data in (("python/python.exe", (venv / "Scripts/python.exe").read_bytes()),
                               ("python/pyvenv.cfg", f"home = {sys.base_prefix}\ninclude-system-site-packages = true\n".encode())):
                row = tarfile.TarInfo(name)
                row.size = len(data)
                tar.addfile(row, io.BytesIO(data))
        return out.getvalue()

    def run_h3(self, *args, ok=0):
        return program(self.home, *args, where=self.h3, ok=ok, **self.card)

    def wait(self, until, seconds=90):
        """Polls 安装 --进度 --json until until(answer). Returns all answers."""
        seen, end = [], time.time() + seconds
        while time.time() < end:
            seen.append(json.loads(self.run_h3("安装", "--进度", "--json").stdout))
            if until(seen[-1]):
                return seen
            time.sleep(.2)
        self.fail(f"没有等到：{seen[-1]}")

    def test_in_the_background_from_nothing_to_ready_then_stop_kill_and_go_on(self):
        self.sources(self.python())
        before = tree(self.h3)
        self.run_h3("安装")
        self.assertEqual((Shop.asked, self.home.exists()), ([], False), "a rehearsal asks nobody and writes nothing")
        t = time.time()
        r = self.run_h3("安装", "--同意", "--后台")
        self.assertLess(time.time() - t, 30, "returns at once")
        self.assertIn("看进度：dnfmodel h3 安装 --进度", r.stdout)
        seen = self.wait(lambda s: s["status"] != "running")
        self.assertEqual(seen[-1]["status"], "done", (self.home / "工作区/安装记录.log").read_text("utf-8"))
        self.assertEqual((seen[-1]["done_bytes"], seen[-1]["error"]), (seen[-1]["total_bytes"], None))
        env = self.home / "运行环境"
        self.assertEqual((env / "模型/model.bin").read_bytes(), self.model)
        self.assertEqual((env / "ComfyUI/main.py").read_bytes(), COMFY["main.py"])
        self.assertFalse((env / "_下载").exists(), "nothing half-finished is left")
        said = subprocess.run([str(env / "python/python.exe"), "-c", "import first, torchlike; print(first.where, torchlike.where)"], capture_output=True, text=True)
        self.assertEqual(said.stdout.split(), ["first", "torchlike"], said.stderr)
        order = [a[1] for a in Shop.asked]
        self.assertLess(order.index("first-1.0-py3-none-any.whl"), order.index("comfy.zip"), "what the first pictures need comes first")
        self.assertEqual(order[-1], "model.bin")
        answer = json.loads(self.run_h3("判断", "--json").stdout)["setup"]
        self.assertEqual((answer["ready"], answer["sheet_ready"], answer["consented"], answer["download_gb"], answer["install"]["status"]), (True, True, True, 0, "done"))
        self.assertIn("都装好了", self.run_h3("安装", "--同意").stdout)
        consent = json.loads((self.home / "工作区/许可确认.json").read_text("utf-8"))
        self.assertIn("MiniMax H3", consent["许可"])

        # The model again, not to the end: stopped by the player, then killed the way a restart would, then finished.
        for how in ("停下", "杀掉"):
            (env / "模型/model.bin").unlink(missing_ok=True)
            table = self.h3 / "引擎/安装/来源.json"
            table.write_text(table.read_text("utf-8").replace("/good/", "/stuck/"), "utf-8")
            Shop.asked.clear()
            self.run_h3("安装", "--同意", "--后台")
            now = self.wait(lambda s: s["status"] != "running" or s["step_name"] and s["done_bytes"] > 1_800_000)[-1]
            self.assertEqual((now["status"], now["sheet_ready"], now["source"]), ("running", True, self.shop.split("/")[2]))
            self.assertRegex(now["text"], r"正在装：第 1 步，共 1 步（MiniMax H3 模型 1 个）。已下 0\.00GB，共 0\.00GB（\d+%）")
            self.assertIn("已经在装了，不用再开一次", self.run_h3("安装", "--同意").stdout)
            self.assertEqual(json.loads(self.run_h3("判断", "--json").stdout)["setup"]["install"]["status"], "running")
            pid = json.loads((self.home / "工作区/安装进度.json").read_text("utf-8"))["pid"]
            if how == "停下":
                self.assertIn("安装已停下", self.run_h3("安装", "--停下").stdout)
            else:
                subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=True)
            state = json.loads(self.run_h3("安装", "--进度", "--json").stdout)
            self.assertEqual(state["status"], "stopped" if how == "停下" else "broken")
            self.assertIn("再运行一次会接着下", state["text"])
            part = env / "模型/model.bin.part"
            self.assertGreater(part.stat().st_size, 500_000)
            table.write_text(table.read_text("utf-8").replace("/stuck/", "/good/"), "utf-8")
            Shop.asked.clear()
            self.run_h3("安装", "--同意")
            self.assertEqual((env / "模型/model.bin").read_bytes(), self.model)
            self.assertGreater(Shop.asked[0][2], 500_000, "went on where it stopped")
        after = tree(self.h3)
        after.pop("引擎/安装/来源.json"), before.pop("引擎/安装/来源.json")  # the test's own change
        self.assertEqual(after, before, "the program's folder is never written to")

    COMFY_STEP = '''
import json, 安装 as I
I.subprocess.run = lambda *a, **k: None; I.time.sleep = lambda s: None
try: I.step_comfy(); e = None
except SystemExit as x: e = str(x)
c = I.dirs()[1]; print(); print(json.dumps(dict(error=e, there=sorted(p.relative_to(c).as_posix() for p in c.rglob("*") if p.is_file()), ok=I.comfy_ok(c)), ensure_ascii=False))
'''

    def listing(self, files):
        """The answer of jsDelivr's file list."""
        root = []
        for name, data in files.items():
            here, *folders = root, *name.split("/")[:-1]
            for folder in folders:
                found = next((x for x in here if x["name"] == folder), None)
                if not found:
                    found = dict(type="directory", name=folder, files=[])
                    here.append(found)
                here = found["files"]
            here.append(dict(type="file", name=name.split("/")[-1], hash=base64.b64encode(hashlib.sha256(data).digest()).decode(), size=len(data)))
        return json.dumps(dict(files=root)).encode()

    def test_comfyui_is_taken_only_when_every_file_is_right(self):
        changed = {**COMFY, "main.py": b"import os\n"}
        more = {**COMFY, "custom_nodes/extra.py": b""}
        for name, files in (("changed.zip", changed), ("more.zip", more)):
            Shop.files[name] = packed({f"ComfyUI-abc/{n}": d for n, d in files.items()})
        Shop.files["outside.zip"] = packed({"ComfyUI-abc/../../x.py": b"x"})
        Shop.files["broken.zip"] = b"PK\3\4 not a zip"
        bad = [self.shop + w for w in ("missing/comfy.zip", "good/broken.zip", "good/outside.zip", "good/changed.zip", "good/more.zip")]
        self.sources(压缩包=[*bad, self.shop + "good/comfy.zip"])
        r, = inside(self.home, self.COMFY_STEP, where=self.h3)
        self.assertEqual((r["error"], r["there"], r["ok"]), (None, sorted(COMFY), True))
        self.assertFalse((self.home / "x.py").exists() or (self.home / "运行环境/x.py").exists())
        self.assertEqual(len(Shop.asked), 6)

        Shop.files["list.json"] = self.listing(COMFY)
        self.sources(压缩包=bad)
        r, = inside(self.home, self.COMFY_STEP, where=self.h3)
        self.assertEqual((r["error"], r["there"]), (None, sorted(COMFY)), "file by file when no archive is right")

        Shop.files["list.json"] = self.listing(changed)
        self.sources(压缩包=bad)
        r, = inside(self.home, self.COMFY_STEP, where=self.h3)
        self.assertIn("清单核对不上", r["error"])
        self.assertEqual(r["there"], [])

        Shop.files["list.json"] = self.listing(COMFY)
        self.sources(压缩包=bad)
        Shop.files["raw/main.py"] = b"import os\n"
        r, = inside(self.home, self.COMFY_STEP, where=self.h3)
        self.assertIn("main.py 下不到（内容不对）", r["error"])
        self.assertEqual(r["there"], [])

    def test_a_failed_step_is_explained_in_the_state(self):
        self.sources(b"not a tar")
        Shop.files.pop("python.tar.gz")
        before = tree(self.h3)
        for command in ("帮助", "判断", "职业", "进度", "安装"):
            self.run_h3(command)
        self.run_h3("检查", ok=1)
        self.assertFalse(self.home.exists(), "reading creates nothing")
        r = self.run_h3("安装", "--同意", ok=1)
        self.assertIn("python.tar.gz 下不到", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        state = json.loads(self.run_h3("安装", "--进度", "--json").stdout)
        self.assertEqual((state["status"], state["sheet_ready"]), ("error", False))
        self.assertIn("HTTP 404", state["error"])
        r = self.run_h3("定妆画布", "甲", ok=1)
        self.assertIn("没有叫“甲”的角色", r.stderr)
        self.run_h3("新建", "甲", "--职业", "女法师", "--英文", "my_role")
        for command, word in ((["定妆画布", "甲"], "这一步要用的还没装齐"), (["录制", "甲", "01"], "录动作要用的还没装齐")):
            r = self.run_h3(*command, ok=1)
            self.assertIn(word, r.stderr)
            self.assertIn("安装停下了", r.stderr)
        self.assertEqual(tree(self.h3), before, "the program's folder is never written to")


# ---------------------------------------------------------------- the files themselves


class Files(unittest.TestCase):
    def table(self, name):
        return json.loads((H3 / name).read_text("utf-8"))

    def test_every_download_is_one_the_lock_file_knows(self):
        lock, name = {}, None
        for line in (H3 / "引擎/安装/依赖锁定.txt").read_text("utf-8").splitlines():
            head = re.match(r"([\w.\-]+)==([\w.+]+)", line)
            name = head[1] if head else name
            lock.setdefault(name, set()).update(re.findall(r"sha256:([0-9a-f]{64})", line)) if name else None
        rows = self.table("引擎/安装/依赖清单.json")
        self.assertEqual(sorted(r["名"] for r in rows), sorted(lock))
        for r in rows:
            self.assertIn(r["SHA256"], lock[r["名"]], r["名"])
            self.assertGreater(r["字节"], 1000)
            self.assertTrue(r["文件"].endswith((".whl")))
        first = {r["名"] for r in rows if r.get("先装")}
        self.assertLessEqual({"numpy", "scipy", "pillow", "av", "scikit-learn"}, first, "the first pictures need these")
        self.assertLess(sum(r["字节"] for r in rows if r.get("先装")), 150e6)

    def test_every_part_has_several_sources(self):
        src = self.table("引擎/安装/来源.json")
        for name in ("Python", "PyPI", "PyTorch", "模型"):
            self.assertGreaterEqual(len(src[name]["来源"]), 3, name)
            for url in src[name]["来源"]:
                self.assertRegex(url, r"^https://[^ ]+/$")
        self.assertGreaterEqual(len(src["ComfyUI"]["压缩包"]) + len(src["ComfyUI"]["逐个文件"]), 4)
        self.assertRegex(src["ComfyUI"]["提交"], r"^[0-9a-f]{40}$")
        for f in src["模型"]["文件"]:
            self.assertRegex(f["SHA256"], r"^[0-9a-f]{64}$")
        self.assertTrue(any("modelscope" in u for u in src["模型"]["来源"]) and any("huggingface" in u for u in src["模型"]["来源"]))

    def test_tiers_go_from_strong_to_weak(self):
        rows = self.table("引擎/模板/档位.json")["档位"]
        self.assertEqual([r["显存至少"] for r in rows], sorted((r["显存至少"] for r in rows), reverse=True))
        for r in rows:
            self.assertEqual(bool(r["实测"]), "每段秒" in r, r["名"])
            self.assertLess(r["显存至少"], int(re.match(r"\d+", r["名"])[0]), "a 12 GB card shows a little less")

    def test_help_and_commands_agree(self):
        text = (H3 / "新工艺.py").read_text("utf-8")
        known = re.search(r"^KNOWN='([^']+)'", text, re.M)[1].split()
        helped = re.search(r"^HELP='''(.+?)'''", text, re.M | re.S)[1]
        for name in known:
            if name != "帮助":
                self.assertRegex(helped, rf"(^|[\s/]){name}(?=[\s/]|$)", name)
        for gone in ("额外", "上传检查", "bootstrap"):
            self.assertNotIn(gone, text)

    def test_it_is_written_for_python_3_11(self):
        """dnfmodel accepts 3.11. Only 3.12 allows the outer quote or a backslash inside the braces of an f-string."""
        for f in (*H3.rglob("*.py"), *(ROOT / "scripts" / "dnfmodel").rglob("*.py")):
            text, outer, bad = f.read_text("utf-8-sig"), [], []
            compile(text, str(f), "exec", dont_inherit=True)
            for t in tokenize.generate_tokens(io.StringIO(text).readline) if sys.version_info >= (3, 12) else ():
                quote = t.string.lstrip("rRfFbBuU")
                if t.type == tokenize.FSTRING_START:
                    bad += [t.start[0]] * (quote in outer)
                    outer.append(quote)
                elif t.type == tokenize.FSTRING_END:
                    outer.pop()
                elif outer and t.type == tokenize.STRING:
                    bad += [t.start[0]] * ("\\" in quote or any(len(q) == 1 and q in quote for q in outer))
            self.assertEqual(bad, [], f)

    @unittest.skipUnless(os.name == "nt", "the new way runs on Windows only")
    def test_the_first_commands_need_nothing_but_python(self):
        """They run before anything is installed, and 新工艺.cmd takes any Python it finds."""
        with tempfile.TemporaryDirectory() as temp:
            for args, code in ((["帮助"], 0), (["判断", "--职业", "女法师"], 0), (["职业"], 0), (["安装"], 0), (["安装", "--进度"], 0), (["进度"], 0), (["暂停"], 0),
                               (["新建", "甲", "--职业", "女法师", "--英文", "my_role"], 0), (["继续"], 0), (["检查"], 1), (["录制", "甲", "01"], 1), (["定妆画布", "甲"], 1)):
                r = subprocess.run([sys.executable, "-X", "utf8", "-S", str(H3 / "新工艺.py"), *args], capture_output=True, text=True, encoding="utf-8",
                                   env=clean(XGY_HOME=str(Path(temp) / "数据"), XGY_模拟显卡=GOOD_CARD))  # -S: without the installed packages
                self.assertEqual(r.returncode, code, f"{args}\n{r.stdout}\n{r.stderr}")
                self.assertNotIn("程序出了意外", r.stderr)

    def test_the_program_carries_the_package_version(self):
        """dnfmodel compares it with the program in an older data folder and runs the newer one."""
        self.assertEqual((H3 / "引擎/版本.txt").read_text("utf-8").strip(), json.loads((ROOT / "package.json").read_text("utf-8"))["version"])

    @unittest.skipUnless(os.name == "nt", "a batch file")
    def test_the_batch_file_runs_and_says_what_is_missing(self):
        batch = H3 / "新工艺.cmd"
        data = batch.read_bytes()
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), "cmd.exe misses labels in a file with LF endings")
        with tempfile.TemporaryDirectory() as temp:
            env = clean(XGY_HOME=str(Path(temp) / "没有 这里"), XGY_模拟显卡=GOOD_CARD)
            env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
            r = subprocess.run(["cmd", "/c", str(batch), "判断"], env=env, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
            self.assertIn("RTX 4070 SUPER", r.stdout.decode("utf-8"))
            r = subprocess.run(["cmd", "/c", str(batch), "没有这个"], env=env, capture_output=True)
            self.assertEqual(r.returncode, 1)
            env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
            r = subprocess.run(["cmd", "/c", str(batch), "判断"], env=env, capture_output=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("请用 dnfmodel h3 运行", r.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
