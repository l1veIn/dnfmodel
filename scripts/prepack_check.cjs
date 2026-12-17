// Runs before `npm pack` / `npm publish`: the skill bundle must match the sources, and the package must contain only the
// allowlisted skill folder. Fails closed.
"use strict";
const cp = require("child_process");
const path = require("path");

const root = path.resolve(__dirname, "..");
const python = process.env.DNFMODEL_BUILD_PYTHON || (process.platform === "win32" ? "py" : "python3");
const args = process.platform === "win32" && python === "py" ? ["-3", "-X", "utf8"] : ["-X", "utf8"];
const r = cp.spawnSync(python, [...args, path.join(root, "scripts", "build_dnfmodel_skill.py"), "--check"], { stdio: ["ignore", process.stderr, "inherit"] }); // stdout stays clean for npm pack --json
if (r.status !== 0) {
  console.error("prepack：skills/dnfmodel 与源码不一致或检查失败，已停止打包。");
  process.exit(1);
}
