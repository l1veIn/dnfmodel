"""Isolated dsh skill discovery and offline catalog checks. No model, service, game or user config."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "skills/dnfmodel/bin/dnfmodel.cjs"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "requires Node")
class DshInstall(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dnfmodel dsh 中文 ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.dsh = self.home / "专用目录"
        self.skill = self.dsh / "skills/dnfmodel"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("DNF", "DSH_", "CODEX_", "CLAUDE_"))}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), DSH_HOME=str(self.dsh),
                        DNFMODEL_HOME=str(self.home / "工作区"), DNFMODEL_STATE=str(self.home / "state"),
                        DNFMODEL_BASE_PYTHON=sys.executable, DNFMODEL_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1",
                        DNFMODEL_PIP_INDEX_URL=(self.home / "no-index").as_uri())

    def command(self, *args, code=0):
        r = subprocess.run(args, cwd=self.home, env=self.env, text=True, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, code, r.stderr)
        self.stderr = r.stderr
        return r.stdout

    def test_explicit_target(self):
        self.command(NODE, LAUNCHER, "setup", "--agent", "all", "--no-python")
        self.assertFalse(self.skill.exists())
        self.command(NODE, LAUNCHER, "setup", "--agent", "dsh", "--no-python")
        self.assertTrue((self.skill / "SKILL.md").is_file())
        self.command(NODE, LAUNCHER, "uninstall", "--agent", "all")
        self.assertTrue(self.skill.exists())
        inspect = ("import sys,json; sys.path.insert(0,sys.argv[1]); from dnfmodel.doctor import skill_installs;"
                   "print(json.dumps(skill_installs()))")
        rows = json.loads(self.command(sys.executable, "-S", "-c", inspect, ROOT / "scripts"))
        self.assertEqual([(r["agent"], Path(r["path"])) for r in rows], [("dsh", self.skill)])
        self.command(NODE, LAUNCHER, "uninstall", "--agent", "dsh")
        self.assertFalse(self.skill.exists())
        self.command(NODE, LAUNCHER, "rollback", "--agent", "dsh")
        self.assertTrue((self.skill / "SKILL.md").exists())

    def test_home_overrides(self):
        for setting, expected in [("  ", ".dsh"), ("~/测试", "测试"), ("配置", "配置")]:
            self.env["DSH_HOME"] = setting
            where = json.loads(self.command(NODE, LAUNCHER, "where"))
            self.assertEqual(Path(where["agents"]["dsh"]), self.home / expected / "skills/dnfmodel")

    def test_offline_queries(self):
        self.command(NODE, LAUNCHER, "setup", "--agent", "dsh", "--no-python")
        installed = self.skill / "bin/dnfmodel.cjs"
        for query in [("extras", "女鬼剑", "驭剑士", "--skill", "雷鸣千军破"),
                      ("control", "弓箭手", "02"), ("fx", "plan", "女鬼剑", "驭剑士", "雷鸣千军破")]:
            with self.subTest(query=query):
                bare = self.command(sys.executable, "-S", "-X", "utf8", ROOT / "scripts/dnfmodel_cli.py", *query, "--json")
                self.assertTrue(json.loads(bare))
                for home in [("--home", self.home / "工作区"), ("--home=工作区",)]:
                    self.assertEqual(json.loads(self.command(NODE, installed, *home, *query, "--json")), json.loads(bare))
        self.assertIn("--check", self.command(NODE, installed, "extras", "--help"))
        error = json.loads(self.command(NODE, installed, "extras", "无此职业", "--json", code=1))
        self.assertFalse(error["ok"])
        self.assertFalse(list((self.home / "state").glob("venv-*")))

    def test_offline_commands_never_install(self):
        # Intercept installers before execution so this regression test itself cannot fetch anything.
        guard = self.home / "no-install.cjs"
        guard.write_text("""
          const cp = require('child_process');
          const spawn = cp.spawnSync;
          require('https').get = () => { throw Error('unexpected download') };
          cp.spawnSync = (exe, args, opts) => {
            if (args.includes('-m') || args.includes('install')) throw Error('unexpected installer');
            return spawn(exe, args, opts);
          };
        """, encoding="utf-8")
        launch = (NODE, "--require", guard, LAUNCHER)
        self.env.update(DNFMODEL_MANAGED_PYTHON="1", DNF_IMAGEPACKS2=str(self.home / "未安装"))
        commands = [("extras", "女鬼剑", "驭剑士", "--check"),
                    ("fx", "preview", "女鬼剑", "驭剑士", "雷鸣千军破", "--map", "橙>金"),
                    ("control", "弓箭手", "02", "--render")]
        # A usable base Python reaches the missing-game check without a managed venv.
        for query in commands:
            reply = json.loads(self.command(*launch, *query, "--json", code=1))
            self.assertIn("客户端", reply["error"])
        # Bare interpreters can still plan. Rendering must fail clearly before uv, venv or pip.
        bare = self.home / "仅标准库"
        venv.EnvBuilder(with_pip=False).create(bare)
        self.env["DNFMODEL_BASE_PYTHON"] = str(bare / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
        self.assertTrue(json.loads(self.command(*launch, "control", "--json")))
        for query in commands:
            self.command(*launch, *query, "--json", code=3)
            self.assertIn("DNFMODEL_PYTHON", self.stderr)
            self.assertIn("Pillow", self.stderr)
        self.env.pop("DNFMODEL_BASE_PYTHON")
        self.command(*launch, "extras", "--json", code=3)
        self.assertIn("离线模式", self.stderr)
        self.assertNotIn("Pillow", self.stderr)
        self.env["DNFMODEL_PYTHON"] = sys.executable
        self.assertIn("--map", self.command(*launch, "fx", "preview", "--help"))
        self.assertFalse(list((self.home / "state").glob("venv-*")))

    def test_real_provider_if_available(self):
        dsh = shutil.which("dsh")
        if not dsh:
            self.skipTest("optional local dsh provider")
        provider = Path(dsh).parent / "node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai/dsh-skill-filesystem/lib/index.js"
        if not provider.is_file():
            self.skipTest("optional dsh-skill-filesystem package not present next to npm launcher")
        self.command(NODE, LAUNCHER, "setup", "--agent", "dsh", "--no-python")
        script = """
          const {FileSystemSkillProvider} = await import(process.argv[1]);
          const ctx = {get: () => undefined, logger: console};
          const control = {signal: new AbortController().signal, invalidate() {}};
          const p = new FileSystemSkillProvider(ctx, control, {watch: false});
          try {
            const options = {cwd: process.cwd(), signal: control.signal};
            const list = await p.list(options);
            const entry = (list.candidates ?? list).find(x => x.name === "dnfmodel");
            const doc = await p.get(entry, options);
            console.log(JSON.stringify([doc.source, doc.invocation.modelInvocable, doc.resourceBase.path, !!doc.content]));
          } finally { await p.dispose(); }
        """
        result = self.command(NODE, "--input-type=module", "-e", script, provider.as_uri())
        self.assertEqual(json.loads(result), ["user-dsh", True, str(self.skill), True])
