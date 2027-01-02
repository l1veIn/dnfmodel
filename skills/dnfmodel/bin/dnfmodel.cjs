#!/usr/bin/env node
// dnfmodel launcher. Installs the skill for Codex / Claude Code / dsh, prepares Python outside the skill folder, and forwards
// every other command to the Python tool in ../runtime. Standard library only.
"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const cp = require("child_process");
const crypto = require("crypto");
const https = require("https");
const zlib = require("zlib");

const SKILL_DIR = path.resolve(__dirname, "..");
const RUNTIME = path.join(SKILL_DIR, "runtime");
const WIN = process.platform === "win32";
const OFFLINE = process.env.DNFMODEL_OFFLINE === "1";
const VERSION = readText(path.join(RUNTIME, "VERSION")).trim() || "dev";
const STATE = process.env.DNFMODEL_STATE || (WIN
  ? path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local"), "dnfmodel")
  : path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share"), "dnfmodel"));
const REQUIREMENTS = path.join(RUNTIME, "requirements-workbench.txt");
const MARKER = ".dnfmodel-install.json";
// Same pinned uv build and hashes as the original workbench launcher (scripts/workbench/get_uv.ps1).
const UV = {
  version: "0.12.0",
  url: "https://files.pythonhosted.org/packages/cb/27/c3da5b9136925ea2bc9209f7cabbfae12fd191f778456ead0f2d6de446a7/uv-0.12.0-py3-none-win_amd64.whl",
  wheelSha256: "ffdfed09a23e67ef6facf1d4db978a3cd73a886674644131a11a933fd746904a",
  exeSha256: "268cd62b99395eb53825795518e067e4b27ec4b445175df343824689f307c807",
  member: "uv-0.12.0.data/scripts/uv.exe",
};
const PROBE = "import sys; assert sys.version_info >= (3, 11) and sys.maxsize > 2**32";
const DEPS_PROBE = "import PIL, numpy, scipy, av";

function readText(file) { try { return fs.readFileSync(file, "utf8"); } catch { return ""; } }
function say(text) { process.stderr.write(text + "\n"); }
function sha256File(file) { return crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex"); }

// ---------------------------------------------------------------- skill install

function agentDirs() {
  const home = os.homedir();
  // Match dsh-home-paths, including a blank override, "~" and relative paths.
  const setting = process.env.DSH_HOME;
  const dsh = setting && setting.trim() ? setting : "~/.dsh";
  const dshHome = dsh === "~" ? home : /^~[\\/]/.test(dsh) ? path.join(home, dsh.slice(2)) : path.resolve(dsh);
  return {
    codex: path.join(home, ".agents", "skills", "dnfmodel"),
    claude: path.join(process.env.CLAUDE_CONFIG_DIR || path.join(home, ".claude"), "skills", "dnfmodel"),
    dsh: path.join(dshHome, "skills", "dnfmodel"),
  };
}

function detectAgents() {
  const home = os.homedir();
  const found = [];
  if (fs.existsSync(path.join(home, ".codex")) || fs.existsSync(path.join(home, ".agents")) || which("codex")) found.push("codex");
  if (fs.existsSync(process.env.CLAUDE_CONFIG_DIR || path.join(home, ".claude")) || which("claude")) found.push("claude");
  return found.length ? found : ["codex"];
}

function which(name) {
  const exts = WIN ? (process.env.PATHEXT || ".EXE;.CMD;.BAT").split(";") : [""];
  for (const dir of (process.env.PATH || "").split(path.delimiter)) {
    if (!dir) continue;
    for (const ext of exts) {
      const file = path.join(dir, name + ext.toLowerCase());
      const upper = path.join(dir, name + ext);
      for (const f of [file, upper]) { try { if (fs.statSync(f).isFile()) return f; } catch { /* next */ } }
    }
  }
  return null;
}

function isOurSkill(dir) {
  const text = readText(path.join(dir, "SKILL.md"));
  return /^name:\s*dnfmodel\s*$/m.test(text);
}

// h3/ is the program of the new workflow. Used without a data folder of its own (XGY_HOME) it keeps the player's settings,
// characters and downloads (tens of GB) next to itself. So whatever is not the program's own at the top of h3/ is the
// player's: never hashed, copied into a backup, replaced or deleted.
const H3_PROGRAM = new Set(["引擎", "手册", "职业库", "LICENSE", "新工艺.cmd", "新工艺.py", "第三方清单.md", "说明.md", "配置.示例.json"]);
function isPlayers(rel) { return /^h3\/[^/]+$/.test(rel) && !H3_PROGRAM.has(rel.slice(3)); }
function listDir(dir) { try { return fs.readdirSync(dir); } catch { return []; } }
function playerFiles(dir) { return listDir(path.join(dir, "h3")).filter(n => n !== "__pycache__" && !H3_PROGRAM.has(n)); }
// What uninstall leaves behind: a folder with nothing in it but the player's files.
function onlyPlayerFiles(dir) {
  return listDir(dir).every(n => n === "h3") && listDir(path.join(dir, "h3")).length === playerFiles(dir).length;
}

function copyTree(src, dst, rel = "") {
  fs.mkdirSync(dst, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const name = rel ? rel + "/" + entry.name : entry.name;
    if (entry.name === "__pycache__" || entry.name === MARKER || entry.name === "node_modules" || isPlayers(name)) continue;
    const s = path.join(src, entry.name), d = path.join(dst, entry.name);
    if (entry.isDirectory()) copyTree(s, d, name);
    else if (entry.isFile()) fs.copyFileSync(s, d);
  }
}

// Windows refuses to rename a folder for a moment while a scanner reads a file just written in it, and for as long as a program
// has a file of it open or stands in it.
function rename(from, to) {
  for (let wait = 50; ; wait *= 2) {
    try { fs.renameSync(from, to); return; } catch (error) {
      if (!["EPERM", "EACCES", "EBUSY"].includes(error.code) || wait > 1600) throw error;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, wait);
    }
  }
}

// Removes an installed copy (or the link to one). The player's files in h3/ stay where they are; returns their paths. The
// folder is renamed first: while a program stands in it that fails with nothing lost, where a delete would stop half-way.
function removeSkill(dir) {
  if (fs.lstatSync(dir).isSymbolicLink()) { fs.unlinkSync(dir); return []; }
  const old = dir + ".removing";
  if (playerFiles(old).length) throw new Error(`上一次没做完，你的文件还在 ${path.join(old, "h3")}。请先把它们移到别处，再试一次。`);
  fs.rmSync(old, { recursive: true, force: true });
  if ((process.cwd() + path.sep).toLowerCase().startsWith((dir + path.sep).toLowerCase())) process.chdir(path.dirname(dir));  // that is us
  try { rename(dir, old); } catch {
    throw new Error(`${dir} 正被别的程序用着（例如有命令窗口停在里面），什么都没改。关掉它再试一次。`);
  }
  const kept = playerFiles(old);
  if (kept.length) fs.mkdirSync(path.join(dir, "h3"), { recursive: true });
  for (const n of kept) rename(path.join(old, "h3", n), path.join(dir, "h3", n));
  fs.rmSync(old, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
  return kept.map(n => path.join(dir, "h3", n));
}

// Puts a complete new copy in place, beside player files that are still there.
function moveIn(tmp, dir) {
  if (!fs.existsSync(dir)) { rename(tmp, dir); return; }
  fs.mkdirSync(path.join(dir, "h3"), { recursive: true });
  for (const n of listDir(tmp)) if (n !== "h3") rename(path.join(tmp, n), path.join(dir, n));
  for (const n of listDir(path.join(tmp, "h3"))) rename(path.join(tmp, "h3", n), path.join(dir, "h3", n));
  fs.rmSync(tmp, { recursive: true, force: true });
}

// What a build is: the version number alone is not enough (two candidate builds can share one), so installs and backups
// also compare a hash of the skill's files (relative path + bytes, without the install marker, Python caches and the
// player's files in h3/).
function treeHash(dir) {
  const h = crypto.createHash("sha256");
  const walk = (folder, rel) => {
    let entries;
    try { entries = fs.readdirSync(folder, { withFileTypes: true }); } catch { return; }
    entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const entry of entries) {
      if (entry.name === "__pycache__" || entry.name === MARKER || entry.name === "node_modules" || entry.name.endsWith(".pyc")) continue;
      const full = path.join(folder, entry.name), name = rel ? rel + "/" + entry.name : entry.name;
      if (isPlayers(name)) continue;
      if (entry.isDirectory()) walk(full, name);
      else if (entry.isFile()) h.update(name + "\0").update(fs.readFileSync(full)).update("\0");
    }
  };
  walk(dir, "");
  return h.digest("hex").slice(0, 12);
}
let ownHash = null;
function buildHash() { return ownHash || (ownHash = treeHash(SKILL_DIR)); }

function sameDir(a, b) {
  try { return fs.realpathSync(a).toLowerCase() === fs.realpathSync(b).toLowerCase(); } catch { return false; }
}

// Backups live in STATE/skill-backups/<agent>-<version>-<time>-<content>, one per agent and build (version + content hash; the
// newest copy wins), at most KEEP_BUILDS builds of a version and KEEP_BACKUPS versions per agent. Both install routes get them: `npx dnfmodel setup` backs up before it replaces a version, and every
// run of the launcher snapshots an installed version it has not seen yet, which covers `npx skills add` (it overwrites the
// folder without a backup). So rollback can go back to any version that ran on this machine at least once.
const KEEP_BACKUPS = 3;  // versions
const KEEP_BUILDS = 2;   // builds of one version (same number, other files)
function backupsOf(agent) {
  const folder = path.join(STATE, "skill-backups");
  if (!fs.existsSync(folder)) return [];
  return fs.readdirSync(folder).filter(n => n.startsWith(agent + "-")).map(name => {
    const dir = path.join(folder, name);
    const marker = JSON.parse(readText(path.join(dir, MARKER)) || "{}");
    const version = readText(path.join(dir, "runtime", "VERSION")).trim() || marker.version || "unknown";
    let time = Date.parse(marker.backed_up || "");
    if (Number.isNaN(time)) { try { time = fs.statSync(dir).mtimeMs; } catch { time = 0; } }
    return { name, dir, version, time, content: marker.content || treeHash(dir) };
  }).sort((a, b) => a.time - b.time || a.name.localeCompare(b.name));
}

function backupInstalled(agent, dir, reason = "replaced") {
  const old = JSON.parse(readText(path.join(dir, MARKER)) || "{}");
  const version = readText(path.join(dir, "runtime", "VERSION")).trim() || old.version || "unknown";
  const content = treeHash(dir);
  const now = new Date();
  const stamp = now.toISOString().replace(/[-:]/g, "").replace(/\..+/, "");
  const folder = path.join(STATE, "skill-backups");
  const target = path.join(folder, `${agent}-${version}-${stamp}-${content.slice(0, 8)}`);
  const tmp = path.join(folder, `.partial-${agent}-${process.pid}`);  // not "<agent>-…", so backupsOf never lists it
  fs.rmSync(tmp, { recursive: true, force: true });
  copyTree(dir, tmp);
  fs.writeFileSync(path.join(tmp, MARKER), JSON.stringify({ ...old, version, content, agent, backed_up: now.toISOString(), reason, from: dir }, null, 2));
  for (const row of backupsOf(agent)) {
    if (row.version === version && row.content === content && row.dir !== target) fs.rmSync(row.dir, { recursive: true, force: true });
  }
  fs.rmSync(target, { recursive: true, force: true });
  rename(tmp, target);
  // Keep the newest KEEP_BUILDS builds of each version and the newest KEEP_BACKUPS versions, so re-issued builds of one
  // version never push the previous version out of reach of rollback.
  const kept = new Map();
  for (const row of backupsOf(agent).reverse()) {
    const builds = kept.get(row.version) || [];
    if (builds.length >= KEEP_BUILDS || (!kept.has(row.version) && kept.size >= KEEP_BACKUPS)) fs.rmSync(row.dir, { recursive: true, force: true });
    else { builds.push(row); kept.set(row.version, builds); }
  }
  return { version, content, path: target };
}

// First run of an installed version (whatever put it there): keep a copy so a later overwrite can be rolled back.
function snapshotInstalled() {
  try {
    for (const [agent, dir] of Object.entries(agentDirs())) {
      if (!fs.existsSync(path.join(dir, "SKILL.md")) || !isOurSkill(dir)) continue;
      const version = readText(path.join(dir, "runtime", "VERSION")).trim();
      if (!version) continue;
      const content = treeHash(dir);
      if (backupsOf(agent).some(row => row.version === version && row.content === content)) continue;
      backupInstalled(agent, dir, "first-run");
    }
  } catch (error) {
    if (process.env.DNFMODEL_DEBUG) say(`dnfmodel：没能保存当前版本的备份（${error.message}），不影响本次命令。`);
  }
}

function installSkill(agents, force) {
  const dirs = agentDirs();
  const done = [];
  for (const agent of agents) {
    const dir = dirs[agent];
    if (sameDir(dir, SKILL_DIR)) { done.push({ agent, dir, status: "already-here" }); continue; }
    let backup = null;
    const replace = fs.existsSync(dir) && !onlyPlayerFiles(dir);
    if (replace) {
      if (!isOurSkill(dir)) throw new Error(`${dir} 已有一个不是 dnfmodel 的 Skill，未覆盖。`);
      const current = readText(path.join(dir, "runtime", "VERSION")).trim();
      // Same version and same files: nothing to do. Same version, other files (another build of a candidate, a hand-edited
      // copy): replace it, with a backup, like an upgrade.
      if (current === VERSION && treeHash(dir) === buildHash() && !force) { done.push({ agent, dir, status: "up-to-date", version: VERSION }); continue; }
      backup = backupInstalled(agent, dir);
    }
    const tmp = dir + ".installing";
    fs.rmSync(tmp, { recursive: true, force: true });
    copyTree(SKILL_DIR, tmp);
    fs.writeFileSync(path.join(tmp, MARKER), JSON.stringify({ version: VERSION, content: buildHash(), agent, installed: new Date().toISOString(), source: SKILL_DIR }, null, 2));
    try { if (replace) removeSkill(dir); } catch (error) { fs.rmSync(tmp, { recursive: true, force: true }); throw error; }
    moveIn(tmp, dir);
    const status = !backup ? "installed" : backup.version === VERSION ? "rebuilt" : "upgraded";
    done.push({ agent, dir, status, version: VERSION, previous: backup && backup.version, backup: backup && backup.path });
  }
  return done;
}

function uninstall(agents, purge) {
  const dirs = agentDirs();
  const done = [];
  for (const agent of agents) {
    const dir = dirs[agent];
    if (!fs.existsSync(dir) || onlyPlayerFiles(dir)) { done.push({ agent, dir, status: "not-installed" }); continue; }
    if (!isOurSkill(dir)) { done.push({ agent, dir, status: "not-dnfmodel, kept" }); continue; }
    if (sameDir(dir, SKILL_DIR)) { /* removing ourselves is fine: Node has the file loaded */ }
    backupInstalled(agent, dir);
    done.push({ agent, dir, status: "removed", kept: removeSkill(dir) });
  }
  if (purge) {
    for (const name of fs.existsSync(STATE) ? fs.readdirSync(STATE) : []) {
      if (name.startsWith("venv-") || name === "python" || name.startsWith("uv-") || name === "cache") {
        fs.rmSync(path.join(STATE, name), { recursive: true, force: true });
      }
    }
  }
  return done;
}

function rollback(agent) {
  const dir = agentDirs()[agent];
  if (!dir) throw new Error(`未知的 Agent：${agent}（可选 codex、claude、dsh）`);
  const current = fs.existsSync(dir) ? readText(path.join(dir, "runtime", "VERSION")).trim() : "";
  const content = fs.existsSync(dir) ? treeHash(dir) : "";
  // The newest backup of a different build: the installed build's own snapshot is not a step back. Prefer another version;
  // another build of the same version (a re-issued candidate) is the fallback.
  const others = backupsOf(agent).filter(row => row.content !== content);
  const rows = others.some(row => row.version !== current) ? others.filter(row => row.version !== current) : others;
  if (!rows.length) {
    throw new Error(`没有 ${agent} 的其他版本备份${current ? `（当前 ${current}）` : ""}。只有在这台电脑上运行过的版本才有备份；`
      + "也可以用 npx -y dnfmodel@<版本号> setup 安装指定版本。");
  }
  const source = rows[rows.length - 1].dir;
  const mine = playerFiles(dir);
  if (mine.length && !fs.existsSync(path.join(source, "h3"))) {  // a launcher from before h3 would back up and delete them
    throw new Error(`${rows[rows.length - 1].version} 还没有新工艺，会把 ${path.join(dir, "h3")} 里你的文件（${mine.join("、")}）当成自己的。请先把它们移到别处，再回退。`);
  }
  if (fs.existsSync(dir) && !onlyPlayerFiles(dir)) {
    if (!isOurSkill(dir)) throw new Error(`${dir} 不是 dnfmodel，未覆盖。`);
    backupInstalled(agent, dir);
    removeSkill(dir);
  }
  copyTree(source, dir);
  const marker = JSON.parse(readText(path.join(source, MARKER)) || "{}");
  fs.writeFileSync(path.join(dir, MARKER), JSON.stringify({ ...marker, restored: new Date().toISOString() }, null, 2));
  return { agent, dir, version: readText(path.join(dir, "runtime", "VERSION")).trim(), from: source };
}

// ---------------------------------------------------------------- Python

function run(cmd, args, opts = {}) {
  return cp.spawnSync(cmd, args, { encoding: "utf8", windowsHide: true, ...opts });
}

function pythonOk(exe, args = [], withDeps = false) {
  if (!exe) return false;
  if (WIN && /\\WindowsApps\\/i.test(exe)) return false;
  const r = run(exe, [...args, "-I", "-c", withDeps ? PROBE + "\n" + DEPS_PROBE : PROBE], { timeout: 30000 });
  return r.status === 0;
}

function requirementsHash() {
  return crypto.createHash("sha256").update(readText(REQUIREMENTS)).digest("hex").slice(0, 10);
}

function venvPython(dir) { return WIN ? path.join(dir, "Scripts", "python.exe") : path.join(dir, "bin", "python"); }

function findBasePython(withDeps = false) {
  if (process.env.DNFMODEL_BASE_PYTHON && pythonOk(process.env.DNFMODEL_BASE_PYTHON, [], withDeps)) return { exe: process.env.DNFMODEL_BASE_PYTHON, args: [] };
  const candidates = [];
  // DNFMODEL_MANAGED_PYTHON=1 ignores Pythons already on the machine and uses one installed by uv into STATE.
  const systemOk = process.env.DNFMODEL_MANAGED_PYTHON !== "1";
  // A Windows py launcher can auto-install a requested version. Probe actual interpreters offline.
  if (WIN && systemOk && !OFFLINE) {
    const py = which("py");
    if (py) for (const v of ["-3.12", "-3.13", "-3.11", "-3"]) candidates.push({ exe: py, args: [v] });
  }
  for (const name of !systemOk ? [] : WIN ? ["python", "python3"] : ["python3", "python"]) {
    const exe = which(name);
    if (exe) candidates.push({ exe, args: [] });
  }
  const managed = path.join(STATE, "python");
  if (fs.existsSync(managed)) {
    for (const entry of fs.readdirSync(managed)) {
      const exe = WIN ? path.join(managed, entry, "python.exe") : path.join(managed, entry, "bin", "python3");
      if (fs.existsSync(exe)) candidates.push({ exe, args: [] });
    }
  }
  for (const c of candidates) {
    if (pythonOk(c.exe, c.args, withDeps)) {
      // -X utf8: the path is printed as UTF-8 even when the user folder has Chinese characters.
      const r = run(c.exe, [...c.args, "-I", "-X", "utf8", "-c", "import sys; print(sys.executable)"]);
      return { exe: r.stdout.trim() || c.exe, args: [] };
    }
  }
  return null;
}

function download(url, dest, redirects = 5) {
  return new Promise((resolve, reject) => {
    const file = fs.createWriteStream(dest);
    https.get(url, { timeout: 150000 }, res => {
      if ([301, 302, 303, 307, 308].includes(res.statusCode) && res.headers.location && redirects > 0) {
        file.close(); fs.rmSync(dest, { force: true });
        return download(new URL(res.headers.location, url).toString(), dest, redirects - 1).then(resolve, reject);
      }
      if (res.statusCode !== 200) { file.close(); return reject(new Error(`下载失败 HTTP ${res.statusCode}`)); }
      res.pipe(file);
      file.on("finish", () => file.close(resolve));
    }).on("error", err => { file.close(); reject(err); });
  });
}

function unzipMember(zipFile, member) {
  const buf = fs.readFileSync(zipFile);
  let eocd = buf.length - 22;
  while (eocd >= 0 && buf.readUInt32LE(eocd) !== 0x06054b50) eocd--;
  if (eocd < 0) throw new Error("uv 压缩包损坏");
  const count = buf.readUInt16LE(eocd + 10);
  let p = buf.readUInt32LE(eocd + 16);
  for (let i = 0; i < count; i++) {
    const method = buf.readUInt16LE(p + 10), csize = buf.readUInt32LE(p + 20);
    const nlen = buf.readUInt16LE(p + 28), xlen = buf.readUInt16LE(p + 30), clen = buf.readUInt16LE(p + 32);
    const local = buf.readUInt32LE(p + 42);
    const name = buf.toString("utf8", p + 46, p + 46 + nlen);
    if (name === member) {
      const lnlen = buf.readUInt16LE(local + 26), lxlen = buf.readUInt16LE(local + 28);
      const data = buf.subarray(local + 30 + lnlen + lxlen, local + 30 + lnlen + lxlen + csize);
      return method === 8 ? zlib.inflateRawSync(data) : Buffer.from(data);
    }
    p += 46 + nlen + xlen + clen;
  }
  throw new Error(`uv 压缩包里没有 ${member}`);
}

async function ensureUv() {
  const onPath = process.env.DNFMODEL_MANAGED_PYTHON === "1" ? null : which("uv");
  if (onPath) return onPath;
  if (!WIN || os.arch() !== "x64") throw new Error("没有找到 Python 3.11 以上。请安装 64 位 Python 3.12 后重试：https://www.python.org/downloads/");
  const dir = path.join(STATE, `uv-${UV.version}`);
  const exe = path.join(dir, "uv.exe");
  if (fs.existsSync(exe)) {
    if (sha256File(exe) !== UV.exeSha256) throw new Error(`${exe} 校验失败，请删除后重试。`);
    return exe;
  }
  fs.mkdirSync(dir, { recursive: true });
  say(`没有找到可用的 Python。正在从 PyPI 下载 uv ${UV.version}（约 20 MB），校验后在 ${STATE} 中准备 Python。`);
  const wheel = path.join(dir, `uv-${process.pid}.whl`);
  try {
    await download(UV.url, wheel);
    if (sha256File(wheel) !== UV.wheelSha256) throw new Error("uv 下载文件校验失败。");
    const data = unzipMember(wheel, UV.member);
    if (crypto.createHash("sha256").update(data).digest("hex") !== UV.exeSha256) throw new Error("uv.exe 校验失败。");
    fs.writeFileSync(exe + ".tmp", data);
    fs.renameSync(exe + ".tmp", exe);
  } finally { fs.rmSync(wheel, { force: true }); }
  return exe;
}

// Setup tools (uv, venv, pip) print progress; it goes to stderr so stdout carries only the forwarded command's output
// (`dnfmodel projects --json` must parse as JSON even on the very first run).
const SETUP_STDIO = ["ignore", 2, 2];

async function ensurePython(catalogOnly = false) {
  const explicit = process.env.DNFMODEL_PYTHON;
  if (explicit && !OFFLINE) return explicit;
  const env = path.join(STATE, `venv-${requirementsHash()}`);
  const py = venvPython(env);
  const marker = path.join(env, ".dnfmodel-env.json");
  // No installer may run below this branch in offline mode, even with uv or a bare Python on PATH.
  if (OFFLINE) {
    const candidate = explicit || py;
    if ((explicit || fs.existsSync(py)) && pythonOk(candidate, [], !catalogOnly)) return candidate;
    const existing = !explicit && findBasePython(!catalogOnly);
    if (existing) return existing.exe;
    const needs = catalogOnly ? "" : "，并且已装好 Pillow、NumPy、SciPy 和 PyAV";
    throw new Error("离线模式只使用已有环境。请将 DNFMODEL_PYTHON 指向可用的 64 位 Python 3.11 或更高版本" + needs + "。未下载或安装依赖。");
  }
  if (fs.existsSync(py) && fs.existsSync(marker)) return py;
  if (!catalogOnly) say("首次准备 dnfmodel 运行环境（Python 依赖约 90 MB，之后可离线使用）…");
  let base = findBasePython();
  if (!base) {
    const uv = await ensureUv();
    const uvEnv = { ...process.env, UV_PYTHON_INSTALL_DIR: path.join(STATE, "python"), UV_CACHE_DIR: path.join(STATE, "cache"), UV_NO_CONFIG: "1" };
    const r = run(uv, ["python", "install", "3.12", "--no-bin"], { env: uvEnv, stdio: SETUP_STDIO });
    if (r.status !== 0) throw new Error("uv 安装 Python 3.12 失败。请检查网络，或手动安装 64 位 Python 3.12。");
    base = findBasePython();
    if (!base) throw new Error("Python 安装后仍不可用。");
  }
  if (catalogOnly) return base.exe;
  fs.mkdirSync(STATE, { recursive: true });
  if (!fs.existsSync(py)) {
    const r = run(base.exe, [...base.args, "-I", "-m", "venv", env], { stdio: SETUP_STDIO });
    if (r.status !== 0) throw new Error(`创建 Python 虚拟环境失败（${base.exe}：${r.error ? r.error.message : "退出码 " + r.status}）。`);
  }
  // --isolated keeps the player's pip config out; a mirror is opted into explicitly with DNFMODEL_PIP_INDEX_URL.
  const index = process.env.DNFMODEL_PIP_INDEX_URL ? ["--index-url", process.env.DNFMODEL_PIP_INDEX_URL] : [];
  const pip = run(py, ["-I", "-X", "utf8", "-m", "pip", "--isolated", "--disable-pip-version-check", "--no-input", "install",
    "--only-binary=:all:", "--timeout", "60", "--retries", "2", ...index, "-r", REQUIREMENTS], { stdio: SETUP_STDIO });
  if (pip.status !== 0) throw new Error("安装 Python 依赖失败。请检查网络和 PyPI 访问，然后重试。");
  const check = run(py, ["-I", "-c", DEPS_PROBE]);
  if (check.status !== 0) throw new Error("依赖安装后仍无法导入：" + (check.stderr || "").slice(-400));
  fs.writeFileSync(marker, JSON.stringify({ version: VERSION, requirements: requirementsHash(), base: base.exe, created: new Date().toISOString() }, null, 2));
  return py;
}

function forward(py, args, extra = {}) {
  const env = { ...process.env, PYTHONUTF8: "1", PYTHONIOENCODING: "utf-8", DNFMODEL_STATE: STATE, ...extra };
  delete env.PYTHONHOME; delete env.PYTHONPATH; delete env.PATCH_ID;
  const r = cp.spawnSync(py, ["-X", "utf8", path.join(RUNTIME, "scripts", "dnfmodel_cli.py"), ...args], { stdio: "inherit", env, windowsHide: true });
  if (r.error) throw r.error;
  return r.status === null ? 1 : r.status;
}

// ---------------------------------------------------------------- commands

function flag(args, name) { const i = args.indexOf(name); if (i < 0) return null; const v = args[i + 1]; args.splice(i, v && !v.startsWith("--") ? 2 : 1); return v && !v.startsWith("--") ? v : true; }
function agentsFrom(args, fallback) {
  const index = args.findIndex(a => a === "--agent" || a.startsWith("--agent="));
  const value = index < 0 ? fallback : args[index] === "--agent" ? flag(args, "--agent") : args.splice(index, 1)[0].slice(8);
  if (value === undefined) return detectAgents();
  if (value === true || !value.trim()) throw new Error("--agent 后需要指定 codex、claude 或 dsh。");
  // dsh already discovers the shared .agents copy by default. Its private root is always opt-in.
  if (value === "all") return ["codex", "claude"];
  if (value === "none") return [];
  const selected = String(value).split(",").map(s => s.trim()).filter(Boolean).map(s => s === "claude-code" ? "claude" : s);
  for (const agent of selected) {
    if (!Object.hasOwn(agentDirs(), agent)) throw new Error("未知的 Agent：" + agent + "（可选 codex、claude、dsh）");
  }
  return selected;
}

// Mirror dnfmodel_cli._take_home. argparse accepts unambiguous abbreviations such as --ch for --check.
function catalogOnly(args) {
  const start = args[0] === "--home" ? 2 : args[0]?.startsWith("--home=") ? 1 : 0;
  const [cmd, ...rest] = args.slice(start);
  if (cmd === "fx") return ["plan", "atlas", "--help", "-h"].includes(rest[0]);
  const flag = (cmd === "control" || cmd === "replay") ? "--render" : cmd === "extras" ? "--check" : null;
  return flag !== null && !rest.some(arg => arg.startsWith("--") && flag.startsWith(arg));
}

const HELP = `dnfmodel ${VERSION}
  npx -y dnfmodel                 安装 Skill、准备运行环境并检查（同 setup）
  dnfmodel setup [--agent codex|claude|dsh|all|none] [--no-python] [--force]
                                  all 保持原范围（Codex 和 Claude Code）。dsh 默认能读共享的 .agents。
                                  --agent dsh 单独装到 DSH_HOME/skills，默认 ~/.dsh/skills。
                                  退出码：0 Skill 已装好且找到游戏；2 Skill 已装好，还要问玩家游戏目录
                                  （或从多个客户端里选一个）；3 运行环境有问题
  dnfmodel uninstall [--agent ...] [--purge-runtime]   移除 Skill，不删除补丁工程
  dnfmodel rollback [--agent codex|claude|dsh]         回到上一个安装的版本
  dnfmodel fx plan 女鬼剑 驭剑士 雷鸣千军破 --json      只查技能，无需显卡或游戏
  dnfmodel replay plan 女鬼剑 雷鸣千军破 --json         读取本机录像并按姿势切段
  dnfmodel where                                       显示各目录
  dnfmodel <命令> ...                                   其余命令交给制作工具，见 dnfmodel help`;

async function main() {
  const args = process.argv.slice(2);
  const command = args[0] || "setup";
  if (command === "--version" || command === "-v") { console.log(VERSION); return 0; }
  if (command === "--help" || command === "-h") { console.log(HELP); return 0; }
  snapshotInstalled();
  if (command === "setup") {
    args.shift();
    const agents = agentsFrom(args);
    const force = !!flag(args, "--force");
    const noPython = !!flag(args, "--no-python");
    const installed = installSkill(agents, force);
    for (const row of installed) {
      const text = { "already-here": "就是当前目录", "up-to-date": `已是 ${row.version}`, installed: `已安装 ${row.version}`,
        upgraded: `已从 ${row.previous} 升级到 ${row.version}（旧版备份在 ${row.backup}）`,
        rebuilt: `已换成新的 ${row.version} 构建（原来那份同版本号、内容不同，备份在 ${row.backup}）` }[row.status];
      say(`[${row.agent}] ${row.dir}：${text}`);
    }
    if (noPython) return 0;
    const py = await ensurePython();
    // The Python side ends with the outcome (ready / ask for the game folder / fix the runtime) and its exit code
    // (0 / 2 / 3, see setup_outcome in scripts/dnfmodel/cli.py); it is told which agents the skill went to.
    return forward(py, ["setup", ...args], { DNFMODEL_INSTALLED_AGENTS: installed.map(r => r.agent).join(",") });
  }
  if (command === "install-skill") {
    args.shift();
    for (const row of installSkill(agentsFrom(args), !!flag(args, "--force"))) say(`[${row.agent}] ${row.dir}：${row.status}`);
    return 0;
  }
  if (command === "uninstall") {
    args.shift();
    const agents = agentsFrom(args, "all");
    const words = { "removed": "已卸载（本机留有备份，可用 rollback 装回）", "not-installed": "没有安装", "not-dnfmodel, kept": "不是 dnfmodel，保留未动" };
    for (const row of uninstall(agents, !!flag(args, "--purge-runtime"))) {
      say(`[${row.agent}] ${row.dir}：${words[row.status] || row.status}`);
      if (row.kept && row.kept.length) say(`  新工艺里你自己的文件没有删，还在：${row.kept.join("、")}`);
    }
    say("补丁工程、导出文件，和新工艺的数据（角色、下载的模型）都保留着，没有删除。用 npx -y dnfmodel workspace 和 npx -y dnfmodel craft 可以查看位置。");
    return 0;
  }
  if (command === "rollback") {
    args.shift();
    const agent = agentsFrom(args, "codex")[0];
    const r = rollback(agent);
    say(`[${r.agent}] 已回到 ${r.version}（${r.dir}）`);
    return 0;
  }
  if (command === "where") {
    console.log(JSON.stringify({ version: VERSION, skill: SKILL_DIR, runtime: RUNTIME, state: STATE, agents: agentDirs() }, null, 2));
    return 0;
  }
  if (command === "help") { console.log(HELP); args[0] = "--help"; }
  const py = await ensurePython(catalogOnly(args));
  return forward(py, args);
}

main().then(code => process.exit(code), err => { say(`dnfmodel：${err.message}`); process.exit(3); });
