"use strict";
// Read-only helper for the release video: list or dump text/ANI files from the
// community reference PVF. Never writes a PVF or touches game files.
//   node pvf_read.cjs list <regex>
//   node pvf_read.cjs dump <outDir> <path> [path...]     (paths or @listfile)
const fs = require("node:fs");
const path = require("node:path");
const ROOT = path.resolve(__dirname, "../..");
const FALLBACK = path.join(ROOT, "output/research/pvf_ai_agent_workbench/tools/pvf-bridge/fallback");
const api = require(path.join(FALLBACK, "pvf-readonly-backend.ts"));
const {inspectBinaryAni} = require(path.join(FALLBACK, "ani.ts"));
const PVF = path.join(ROOT, "output/research/pvf_samples/beenee_86_fantasy_2026-11-11/Script.pvf");

(async () => {
  const [mode, ...rest] = process.argv.slice(2);
  const session = await api.openSession(PVF, "Tw");
  try {
    const entries = await api.listFiles(session.sessionId);
    const names = entries.map(e => (e.path || e.fileName || e.name || String(e)).toLowerCase());
    if (mode === "list") {
      const re = new RegExp(rest[0], "i");
      for (const name of names) if (re.test(name)) console.log(name);
      return;
    }
    const out = rest.shift();
    let wanted = rest.flatMap(p => p.startsWith("@") ? fs.readFileSync(p.slice(1), "utf8").split(/\r?\n/).filter(Boolean) : [p]);
    const known = new Set(names);
    for (const raw of wanted) {
      const p = raw.replace(/\\/g, "/").toLowerCase();
      if (!known.has(p)) { console.log("MISSING " + p); continue; }
      const target = path.join(out, p);
      fs.mkdirSync(path.dirname(target), {recursive: true});
      let text = null;
      if (p.endsWith(".ani")) {
        const r = await api.readFile(session.sessionId, p, {rawContent: true});
        const bytes = Buffer.from(r.base64Content, "base64");
        try { const info = inspectBinaryAni(bytes); if (info && info.fullyConsumed) text = info.text; } catch (e) {}
        if (text === null && r.isScriptFile === false) text = bytes.toString("utf8");
      }
      if (text === null) {
        const r = await api.readFile(session.sessionId, p, {pvfEncoding: "Tw", autoConvertStringLink: true});
        text = r.textContent;
      }
      if (typeof text !== "string") { console.log("UNREADABLE " + p); continue; }
      fs.writeFileSync(target + ".txt", text);
      console.log("OK " + p);
    }
  } finally { await api.closeSession(session.sessionId); }
})().catch(e => { console.error(e); process.exit(1); });
