// Runs before `npm pack` / `npm publish`. Fails closed:
// 1. skills/dnfmodel must match the sources and hold no file that is neither generated nor a known hand-written file, and no
//    game data (*.npk, *.img, *.bk2), local settings or credential-like names (scripts/build_dnfmodel_skill.py --check);
// 2. the file list npm will actually pack (`npm pack --dry-run --json --ignore-scripts`) must equal the expected list
//    (build_dnfmodel_skill.py --package-files): nothing extra, nothing missing.
"use strict";
const cp = require("child_process");
const path = require("path");

const root = path.resolve(__dirname, "..");
const builder = path.join(root, "scripts", "build_dnfmodel_skill.py");

function fail(text) {
  console.error(`prepack：${text}，已停止打包。`);
  process.exit(1);
}

// Any Python 3 runs the builder (standard library only). DNFMODEL_BUILD_PYTHON wins; otherwise the first of py -3 / python
// (Windows) or python3 / python that answers. A missing interpreter is reported as such, never as "the skill differs".
function findPython() {
  const pinned = process.env.DNFMODEL_BUILD_PYTHON;
  const candidates = pinned ? [[pinned, []]]
    : process.platform === "win32" ? [["py", ["-3"]], ["python", []]] : [["python3", []], ["python", []]];
  for (const [exe, pre] of candidates) {
    const r = cp.spawnSync(exe, [...pre, "-c", "import sys; sys.exit(sys.version_info[0] != 3)"], { stdio: "ignore", timeout: 60000 });
    if (!r.error && r.status === 0) return [exe, pre];
  }
  fail(pinned ? `DNFMODEL_BUILD_PYTHON=${pinned} 不是能运行的 Python 3`
    : `找不到 Python 3（试过 ${candidates.map(c => [c[0], ...c[1]].join(" ")).join("、")}）。请安装 Python 3，或设置 DNFMODEL_BUILD_PYTHON 指向 python.exe`);
}
const [python, pre] = findPython();
const pyArgs = [...pre, "-X", "utf8"];

// stdout stays clean for `npm pack --json`: everything we print goes to stderr.
const check = cp.spawnSync(python, [...pyArgs, builder, "--check"], { cwd: root, stdio: ["ignore", process.stderr, "inherit"] });
if (check.error) fail(`无法运行 ${python}：${check.error.message}`);
if (check.status !== 0) fail("skills/dnfmodel 与源码不一致、缺依赖模块或含不该发行的文件");

const expected = cp.spawnSync(python, [...pyArgs, builder, "--package-files"], { cwd: root, encoding: "utf8", stdio: ["ignore", "pipe", "inherit"] });
if (expected.status !== 0) fail("无法列出预期的发行文件");
const want = new Set(JSON.parse(expected.stdout));

// The real list, computed by npm itself from package.json "files". --ignore-scripts keeps this from running prepack again.
const npmCli = process.env.npm_execpath;
const env = { ...process.env };
for (const key of Object.keys(env)) if (/^npm_config_(dry_run|json|pack_destination)$/i.test(key)) delete env[key];
const npmArgs = ["pack", "--dry-run", "--json", "--ignore-scripts"];
const r = npmCli && /\.c?js$/i.test(npmCli)
  ? cp.spawnSync(process.execPath, [npmCli, ...npmArgs], { cwd: root, encoding: "utf8", env, maxBuffer: 64 << 20 })
  : cp.spawnSync(process.platform === "win32" ? "npm.cmd" : "npm", npmArgs, { cwd: root, encoding: "utf8", env, shell: process.platform === "win32", maxBuffer: 64 << 20 });
if (r.status !== 0) fail(`npm pack --dry-run 失败：${(r.stderr || "").slice(-400)}`);
let packed;
try {
  const data = JSON.parse(r.stdout);
  // npm <= 10 prints [ {files} ], npm 11+ prints { "<name>": {files} }.
  const entry = Array.isArray(data) ? data[0] : data.files ? data : Object.values(data)[0];
  packed = new Set(entry.files.map(f => f.path.replace(/\\/g, "/")));
} catch (error) {
  fail(`读不懂 npm pack --dry-run 的输出（${error.message}）`);
}
const extra = [...packed].filter(n => !want.has(n)).sort();
const missing = [...want].filter(n => !packed.has(n)).sort();
if (extra.length || missing.length) {
  for (const n of extra.slice(0, 20)) console.error(`  多出：${n}`);
  for (const n of missing.slice(0, 20)) console.error(`  缺少：${n}`);
  fail(`npm 实际打包清单与预期不一致（多 ${extra.length}，缺 ${missing.length}）`);
}
console.error(`prepack：发行清单核对通过，共 ${packed.size} 个文件。`);
