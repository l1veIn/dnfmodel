"use strict";
// Patch workbench page. All state lives on the server (design/<id>/workbench/issues.jsonl); this page only shows it and sends events.
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const STATUS = {"": "未审", pass: "通过", open: "待修", fixed: "待复核", recheck: "需复核"};
const ISSUE = {open: "待修", fixed: "已修，待你复核", need_info: "Agent 看过没改，请你说明", verified: "已复核", withdrawn: "已撤回"};
const OPS = {open: "提出", fixed: "已修", reopen: "退回", verify: "复核通过", withdraw: "撤回", note: "备注", need_info: "看过没改，请你说明"};
const S = {projects: [], pid: null, data: null, asset: null, unit: null, k: 0, playing: true, timer: null, images: new Map(), zoom: 1,
           gripFocus: false, motionScope: "all", draft: {frames: [], marks: []}, mode: "simple", wantStage: null};
// Players start in the plain view (simple.js); whoever switches to the professional view keeps it on this browser.
const MODE_KEY = "dnfmodel.reviewMode";
const VIEW_NAMES = {side: "并排", overlay: "叠加", new: "只看新版"};
function storedMode() { try { return localStorage.getItem(MODE_KEY); } catch { return null; } }
function rememberMode(mode) { try { localStorage.setItem(MODE_KEY, mode); } catch { /* private mode: not remembered */ } }
function wantedMode(hash) { return (hash.get("mode") || storedMode()) === "pro" ? "pro" : "simple"; }

async function api(path, options) {
  const r = await fetch(path, options);
  const body = await r.json().catch(() => ({error: `HTTP ${r.status}`}));
  if (!r.ok) throw new Error(body.error || `HTTP ${r.status}`);
  return body;
}

const asset = () => S.data?.assets.find(a => a.id === S.asset);
const unit = () => asset()?.units.find(u => u.id === S.unit);
const frameLabel = (u, value) => (asset().kind === "character" ? `第 ${value + 1} 帧` : `#${value}`);
const unitIssues = () => S.data.issues.filter(i => i.asset === S.asset && i.unit === S.unit);

// ---------------------------------------------------------------- loading

async function loadProjects() {
  S.projects = await api("/api/designs");
  if (!S.projects.length) {
    $("unitTitle").textContent = "还没有角色小样";
    $("unitSub").textContent = "在 Codex 里打开工作台文件夹，发一张角色图，告诉它职业和想先看的动作。";
    return;
  }
  $("project").replaceChildren(...S.projects.map(p => el("option", {value: p.id, textContent: `${p.title}（${p.id}）`})));
  const hash = new URLSearchParams(location.hash.slice(1));
  const wanted = hash.get("p") || (S.projects.find(p => p.events) || S.projects[0]).id;
  $("project").value = wanted;
  // A link that names a frame or an issue (an issue's reproduction link) opens the professional view on that scene.
  const scene = hash.has("f") || hash.has("issue");
  S.mode = scene ? "pro" : wantedMode(hash);
  S.wantStage = hash.get("stage");
  await openProject(wanted, hash.get("a"), hash.get("u"), true);
  if (scene && S.mode === "pro" && unit()) applyScene(hash);
}

async function openProject(pid, assetId, unitId, refresh = false) {
  window.SimpleView?.close();
  document.body.classList.remove("simple-mode");
  $("simple").hidden = true;
  $("sceneNote").hidden = true;
  if (S.pid !== pid) { S.gripFocus = false; S.motionScope = "all"; S.frontInitialized = false; $("frontTrial").checked = false; }
  S.pid = pid;
  $("editFrame").hidden = true;
  $("gripFocus").hidden = true;
  $("motionScopes").hidden = $("motionGuide").hidden = true;
  const owner = S.projects.find(p => p.id === pid)?.project;
  $("back").href = owner ? `/#/p/${encodeURIComponent(owner)}` : "/";
  $("back").textContent = owner ? "← 回到项目" : "← 项目总览";
  $("unitTitle").textContent = "读取中…（第一次打开要启动渲染进程，约几秒）";
  $("unitSub").textContent = "";
  try {
    S.data = await api(`/api/p/${encodeURIComponent(pid)}/state` + (refresh ? "?refresh=1" : ""));
  } catch (error) {
    $("unitTitle").textContent = "读取失败";
    $("unitSub").textContent = error.message;
    return;
  }
  // An optional part that could not be read comes as an empty asset with a plain-Chinese "error"; the rest stays reviewable.
  S.problems = S.data.assets.filter(a => a.error).map(a => a.error);
  S.data.assets = S.data.assets.filter(a => a.units.length);
  if (!S.data.assets.length) {
    $("unitTitle").textContent = "这个项目还没有可审核的内容";
    $("unitSub").textContent = S.problems.length ? S.problems.join(" ") : "先让 Codex 做完一组动作，再刷新。可以只看待机和跑步。";
    $("assets").replaceChildren(); $("list").replaceChildren();
    return;
  }
  S.asset = S.data.assets.some(a => a.id === assetId) ? assetId : S.data.assets[0].id;
  renderTabs(); summary();
  const target = asset().units.find(u => u.id === unitId) || firstTodo() || asset().units[0];
  selectUnit(target.id);
  if (S.mode === "simple") await enterSimple(S.wantStage);
  else enterPro();
}

// ---------------------------------------------------------------- plain view and professional view

const hasCharacter = () => !!S.data?.assets.some(a => a.kind === "character" && a.units.length);

async function enterSimple(stage) {
  if (!window.SimpleView || !hasCharacter()) {
    enterPro(hasCharacter() ? "简洁视图没加载上，先用专业视图。" : "");
    return;
  }
  setPlaying(false);
  document.body.classList.add("simple-mode");
  $("simple").hidden = false;
  $("modeSwitch").hidden = false;
  $("modeSwitch").textContent = "专业视图（全部动作）";
  try {
    await window.SimpleView.open({pid: S.pid, data: S.data, stage, onPro: () => switchMode("pro")});
    history.replaceState(null, "", `#${new URLSearchParams({p: S.pid, mode: "simple"})}`);
  } catch (error) {
    // An older workbench process that has no plain-view API yet: the professional view still works.
    enterPro(`简洁视图暂时打不开（${error.message}）。先用专业视图；重启工作台后再试。`);
  }
}

function enterPro(message) {
  window.SimpleView?.close();
  document.body.classList.remove("simple-mode");
  $("simple").hidden = true;
  $("modeSwitch").hidden = !hasCharacter();
  $("modeSwitch").textContent = "简洁视图";
  if (message) { $("sceneNote").hidden = false; $("sceneNote").textContent = message; $("sceneNote").classList.add("changed"); }
  if (unit()) {
    history.replaceState(null, "", `#${new URLSearchParams({p: S.pid, a: S.asset, u: S.unit})}`);
    layout(); strip(); draw(); info(); setPlaying(true);
  }
}

function switchMode(mode) {
  S.mode = mode;
  rememberMode(mode);
  if (mode === "simple") enterSimple(null);
  else enterPro();
}

// ---------------------------------------------------------------- the scene of an issue

// What the player sees right now, stored with a new issue so the next session can show the same picture.
function sceneContext() {
  const a = asset(), u = unit(), choice = (a.weapon_options || []).find(o => o.id === $("weaponSelect").value);
  const armed = a.kind === "character" && !!a.weapon && $("weapon").checked;
  const layers = a.kind === "character" && a.weapon ? {weapon: $("weapon").checked} : {};
  if (!$("frontField").hidden) layers.front = $("frontTrial").checked;
  return {mode: "pro", frame: u.frames[S.k], k: S.k,
          weapon: armed ? (choice ? choice.id : "default") : "", weapon_label: armed ? (choice?.label || a.weapon) : "",
          weapon_layers: armed && choice?.layers ? choice.layers : [], layers, view: $("view").value, zoom: Math.round(S.zoom * 1000) / 1000,
          fps: Number($("fps").value), speed_text: $("fpsText").textContent.slice(0, 60), backdrop: $("backdrop").value,
          grip_focus: S.gripFocus && !$("gripFocus").hidden, playing: S.playing, preview_signature: a.preview_signature || "",
          hash: location.hash.slice(0, 600)};
}

function sceneQuery(i) {
  const c = i.context || {}, h = new URLSearchParams({p: S.pid, a: i.asset, u: i.unit});
  const frame = Number.isInteger(c.frame) ? c.frame : i.marks[0]?.frame ?? i.frames[0];
  if (frame != null) h.set("f", frame);
  if (c.weapon && c.weapon !== "default") h.set("w", c.weapon);
  if (c.layers && "weapon" in c.layers) h.set("wo", c.layers.weapon ? 1 : 0);
  if (c.layers && "front" in c.layers) h.set("ft", c.layers.front ? 1 : 0);
  if (c.view) h.set("view", c.view);
  if (c.fps) h.set("fps", c.fps);
  if (c.backdrop) h.set("bd", c.backdrop);
  if (c.grip_focus) h.set("gf", 1);
  h.set("issue", i.issue);
  return h;
}

function sceneText(i) {
  const c = i.context;
  if (!c) return "";
  const parts = [];
  if (c.weapon_label || c.weapon) parts.push(`装备 ${c.weapon_label || c.weapon}`);
  else if (c.layers && c.layers.weapon === false) parts.push("不带装备");
  if (c.layers && "front" in c.layers) parts.push(`前景${c.layers.front ? "开" : "关"}`);
  if (c.view) parts.push(VIEW_NAMES[c.view] || c.view);
  if (c.zoom) parts.push(`放大 ${Math.round(c.zoom * 100) / 100}×`);
  if (c.grip_focus) parts.push("握点特写");
  if (c.mode === "simple") parts.push("简洁视图里提的");
  return parts.join(" · ");
}

// Apply #f= (frame), w= (weapon), wo= / ft= (layers), view, fps, bd (backdrop), gf (grip close-up) and issue=.
function applyScene(h) {
  const a = S.data.assets.find(x => x.id === h.get("a"));
  if (a && (a.id !== S.asset || h.get("u") !== S.unit) && a.units.some(u => u.id === h.get("u"))) { S.asset = a.id; renderTabs(); selectUnit(h.get("u")); }
  if (!unit()) return;
  const has = (select, value) => [...select.options].some(o => o.value === value);
  if (h.has("w") && has($("weaponSelect"), h.get("w"))) $("weaponSelect").value = h.get("w");
  if (h.has("wo")) $("weapon").checked = h.get("wo") !== "0";
  $("frontTrial").disabled = !$("weapon").checked;
  if (h.has("ft") && !$("frontField").hidden) $("frontTrial").checked = h.get("ft") === "1";
  if (h.has("view") && has($("view"), h.get("view"))) $("view").value = h.get("view");
  if (h.has("bd") && has($("backdrop"), h.get("bd"))) $("backdrop").value = h.get("bd");
  const fps = Number(h.get("fps"));
  if (fps >= 2 && fps <= 30) $("fps").value = fps;
  $("fpsText").textContent = fpsText();
  const k = h.has("f") ? unit().frames.indexOf(Number(h.get("f"))) : -1;
  setPlaying(false);
  if (k >= 0) S.k = k;
  S.gripFocus = h.get("gf") === "1" && !!unit().meta[S.k]?.grip;
  sheet("native"); sheet("new");
  layout(); strip(); go(S.k); draw(); info();
  const n = Number(h.get("issue")), item = S.data.issues.find(i => i.issue === n);
  if (item) {
    const same = item.frames_version == null || String(item.frames_version) === String(unit().version);
    $("sceneNote").hidden = false;
    $("sceneNote").classList.toggle("changed", !same);
    $("sceneNote").textContent = `按第 ${n} 号问题提单时的画面打开` + (sceneText(item) ? `：${sceneText(item)}` : "") + "。"
      + (item.frames_version == null ? "这张旧问题单没记版本，比较不了画面有没有改过。" : same ? "画面和提单时是同一版。" : "画面在提单之后改过，现在看到的是新版。");
  }
}

function summary() {
  const all = S.data.issues;
  const n = s => all.filter(i => i.status === s).length;
  $("summary").textContent = `待修 ${n("open")} · 待复核 ${n("fixed")} · 已复核 ${n("verified")}` + ((S.problems || []).length ? ` · ⚠ ${S.problems.join(" ")}` : "");
}

// ---------------------------------------------------------------- unit list

function renderTabs() {
  $("assets").replaceChildren(...S.data.assets.map(a => {
    const open = a.units.filter(u => u.review.status === "open").length;
    const b = el("button", {type: "button", role: "tab", textContent: `${a.label} ${a.units.length}` + (open ? ` · ${open} 待修` : "")});
    b.setAttribute("aria-selected", String(a.id === S.asset));
    b.addEventListener("click", () => { S.asset = a.id; renderTabs(); selectUnit((firstTodo() || asset().units[0]).id); });
    return b;
  }));
}

const motionTiers = ["core", "standard", "fast"];
const inScope = u => asset().kind !== "character" || S.motionScope === "all" || u.motion?.tier === S.motionScope;

function renderScopes() {
  const panel = $("motionScopes"), a = asset();
  panel.hidden = a.kind !== "character" || !a.units.some(u => u.motion);
  if (panel.hidden) return;
  const buttons = [];
  for (const tier of ["all", ...motionTiers]) {
    const matches = a.units.filter(u => tier === "all" || u.motion?.tier === tier);
    if (!matches.length) continue;
    const title = tier === "all" ? "全部动作" : matches[0].motion.label;
    const b = el("button", {type: "button"}, title, el("span", {textContent: matches.length}));
    b.setAttribute("aria-pressed", String(S.motionScope === tier));
    b.addEventListener("click", () => {
      S.motionScope = tier;
      const visible = visibleUnits();
      // Filtering must not discard an unsubmitted issue or jump away from an in-scope pose.
      if (visible.length && !visible.includes(unit()) && !S.draft.frames.length && !S.draft.marks.length && !$("draftNote").value.trim()) {
        selectUnit((firstTodo(visible) || visible[0]).id);
      } else renderList();
    });
    buttons.push(b);
  }
  panel.replaceChildren(...buttons);
}

function visibleUnits() {
  const f = $("filter").value, q = $("search").value.trim().toLowerCase();
  return asset().units.filter(u => {
    if (!inScope(u)) return false;
    const st = u.review.status;
    if (f === "todo" && st) return false;
    if (f !== "all" && f !== "todo" && st !== f) return false;
    return !q || u.label.toLowerCase().includes(q) || (u.group || "").toLowerCase().includes(q);
  });
}

function firstTodo(units = asset().units.filter(inScope)) {
  if (asset().kind === "character") {
    const core = units.filter(u => u.motion?.tier === "core");
    const next = core.find(u => !u.review.status) || core.find(u => u.review.status === "fixed" || u.review.status === "recheck");
    if (next) return next;
  }
  return units.find(u => !u.review.status) || units.find(u => u.review.status === "fixed") || units.find(u => u.review.status === "recheck");
}

function renderList() {
  renderScopes();
  const units = asset().units.filter(inScope), done = units.filter(u => u.review.status === "pass").length;
  // The player's own per-group verdicts in this page, not the program checks, the agent's look or the export.
  $("progress").textContent = `你标通过 ${done} / ${units.length}`;
  $("bar").style.width = `${100 * done / Math.max(units.length, 1)}%`;
  const items = [];
  let group = null;
  for (const u of visibleUnits()) {
    if (u.group && u.group !== group) { group = u.group; items.push(el("li", {className: "group", textContent: group})); }
    const st = u.review.status;
    const tag = el("span", {className: `tag ${st}`, textContent: STATUS[st] + (u.review.open + u.review.fixed > 1 ? ` ${u.review.open + u.review.fixed}` : "")});
    const name = el("span", {className: "name"}, el("span", {textContent: u.label}));
    if (u.motion) name.dataset.tier = u.motion.tier;
    const b = el("button", {type: "button", title: u.motion ? u.id + " · " + u.motion.label : u.id}, name, tag);
    b.setAttribute("aria-current", String(u.id === S.unit));
    b.addEventListener("click", () => selectUnit(u.id));
    items.push(el("li", {}, b));
  }
  if (!items.length) items.push(el("li", {className: "group", textContent: "没有符合筛选的单元"}));
  $("list").replaceChildren(...items);
  $("list").querySelector('[aria-current="true"]')?.scrollIntoView({block: "nearest"});
}

// ---------------------------------------------------------------- player

// A unit's frames come as one atlas per side (a grid of equal cells); full-screen cut-ins are scaled down in it,
// so a paused cut-in also loads its one frame at full size.
function load(url, onload) {
  if (!S.images.has(url)) {
    const img = new Image();
    img.decoding = "async";
    img.onload = onload;
    img.src = url;
    S.images.set(url, img);
  }
  return S.images.get(url);
}

function weaponFlag(side) {
  if (asset().kind !== "character" || !$("weapon").checked) return 0;
  if (!asset().weapon_options?.length) return 1;
  const split = side === "new" && !$("frontField").hidden && $("frontTrial").checked;
  return $("weaponSelect").value + (split ? ":split" : "");
}

function sheet(side) {
  const u = unit();
  const version = side === "native" ? u.reference_version ?? u.version : u.version;
  const query = new URLSearchParams({asset: S.asset, unit: u.id, side, weapon: weaponFlag(side), v: version, box: u.box.join(",")});
  if (asset().preview_signature) query.set("pv", asset().preview_signature);
  return load(`/api/p/${encodeURIComponent(S.pid)}/atlas?` + query,
    () => { if (unit() === u) { draw(); strip(); } });
}

function cell(side, k, atlasOnly = false) {
  const u = unit(), g = u.atlas, img = sheet(side);
  const src = {img, sx: (k % g.cols) * g.cw, sy: Math.floor(k / g.cols) * g.ch, sw: g.cw, sh: g.ch};
  if (u.player === "screen" && !S.playing && !atlasOnly) {
    const full = load(`/api/p/${encodeURIComponent(S.pid)}/frame?` + new URLSearchParams({asset: S.asset, unit: u.id, side, k, weapon: 0, v: u.version, box: u.box.join(",")}), () => { if (unit() === u) draw(); });
    if (full.complete && full.naturalWidth) return {img: full, sx: 0, sy: 0, sw: full.naturalWidth, sh: full.naturalHeight};
  }
  return src;
}

// Why the original side is empty. The server looks the IMG up in the client's own NPKs (render.official_status), so "absent"
// means the client really has no such IMG, not that a resource library is missing.
function officialMiss(note) {
  const state = note?.state;
  if (state === "found") return `，官方包 ${note.npk}（刷新后显示原版）`;
  if (state === "no_client") return "，还没设置游戏目录，读不到原版";
  if (state === "absent") return "，客户端没有这一项原版";
  if (state === "unreadable") return "，客户端的包读取失败，无法确认有没有原版" + (note.errors?.length ? `（${note.errors[0]}）` : "");
  return "，没找到官方原图";
}

function selectUnit(id) {
  S.unit = id; S.k = 0; S.draft = {frames: [], marks: []};
  const u = unit(), a = asset();
  if (!inScope(u)) S.motionScope = "all";
  history.replaceState(null, "", `#${new URLSearchParams({p: S.pid, a: S.asset, u: id})}`);
  $("unitTitle").textContent = (u.group ? `${u.group} · ` : "") + u.label;
  $("unitSub").textContent = `${u.frames.length} 帧` + (a.kind === "character" ? `，第 ${u.frames[0] + 1}–${u.frames[u.frames.length - 1] + 1} 帧` : `，${u.id}`) + (u.npk ? `，官方包 ${u.npk}` : a.kind === "img" ? officialMiss(u.official_note) : "");
  $("editFrame").hidden = a.kind !== "character";
  $("weaponField").hidden = !(a.kind === "character" && a.weapon);
  const choices = a.weapon_options || [], previousWeapon = $("weaponSelect").value;
  $("weaponSelectField").hidden = !(a.kind === "character" && choices.length);
  const trial = u.meta.find(m => m?.foreground_trial);
  const front = trial?.foreground_trial;
  if (trial && !S.frontInitialized) {
    $("frontTrial").checked = !!trial.foreground_default;
    S.frontInitialized = true;
  }
  $("frontField").hidden = !front;
  $("frontLabel").textContent = front || "";
  $("frontTrial").disabled = !$("weapon").checked;
  $("weaponSelect").replaceChildren(...choices.map(choice => el("option", {value: choice.id, textContent: choice.label})));
  if (choices.length) $("weaponSelect").value = choices.some(choice => choice.id === previousWeapon) ? previousWeapon : a.weapon_default || choices[0].id;
  $("weaponLabel").textContent = a.weapon ? (choices.length ? "叠加原版武器" : `带${a.weapon}（武器总画在最上面，遮挡顺序不对）`) : "";
  $("weaponField").title = a.weapon_note || "";
  $("weaponSelectField").title = a.weapon_note || "";
  $("weaponNote").textContent = a.weapon_note || "";
  $("weaponNote").hidden = !a.weapon_note;
  $("fps").value = u.player === "screen" ? 8 : 10;
  $("fpsText").textContent = fpsText();
  sheet("native"); sheet("new");
  layout(); strip(); renderList(); renderReview(); draw(); info(); setPlaying(true);
}

function fpsText() {
  const fps = Number($("fps").value), screen = unit()?.player === "screen";
  if (unit()?.meta.some(m => m?.delay_ms)) return `参考节奏 ×${fps / 10}`;
  return `${fps} 帧/秒（${Math.round(1000 / fps)}ms）${screen || asset()?.kind === "img" ? "，游戏节奏读不到，是估计值" : ""}`;
}

// Both sides share the same world coordinates. The atlas and thumbnails stay full size.
function viewBox() {
  const u = unit(), m = u.meta[S.k], ps = S.gripFocus && (m?.grips || (m?.grip ? [m.grip] : null));
  if (!ps) return u.box;
  // Every grip in view: with two fists, both hands are checked, not only the first.
  const xs = ps.map(p => p[0]), ys = ps.map(p => p[1]);
  return [Math.min(...xs) - 22, Math.min(...ys) - 22, Math.max(...xs) + 23, Math.max(...ys) + 23];
}

function layout() {
  const u = unit(), [x0, y0, x1, y1] = viewBox(), w = x1 - x0, h = y1 - y0, view = $("view").value;
  $("gripFocus").hidden = !u.meta[S.k]?.grip;
  $("gripFocus").setAttribute("aria-pressed", String(S.gripFocus));
  const labels = view === "overlay" ? ["原版（实色）叠新版（半透明）"] : view === "new" ? ["新版"] : ["原版", "新版"];
  const room = Math.max(200, $("stage").clientWidth || 600), tall = Math.max(200, window.innerHeight - 330);
  const fit = Math.min((room - 12 * (labels.length - 1)) / labels.length / w, tall / h);
  S.zoom = fit >= 1 ? Math.min(S.gripFocus && !$("gripFocus").hidden ? 16 : 8, Math.floor(fit)) : fit;
  $("stage").replaceChildren(...labels.map((label, n) => {
    const c = el("canvas", {width: Math.round(w * S.zoom), height: Math.round(h * S.zoom)});
    if (n === labels.length - 1 || view === "overlay") { c.className = "new"; c.addEventListener("click", markAt); c.title = "点一下落标记"; }
    return el("figure", {}, el("figcaption", {textContent: label}), c);
  }));
}

function paint(canvas, layers) {
  const g = canvas.getContext("2d");
  g.imageSmoothingEnabled = S.zoom < 1;
  g.globalAlpha = 1;
  g.fillStyle = $("backdrop").value;
  g.fillRect(0, 0, canvas.width, canvas.height);
  const box = unit().box, focus = viewBox();
  // Shift just this cell and let the canvas clip it. No adjacent cell can bleed in near an edge.
  const dest = box === focus ? [0, 0, canvas.width, canvas.height] :
    [(box[0] - focus[0]) * S.zoom, (box[1] - focus[1]) * S.zoom, (box[2] - box[0]) * S.zoom, (box[3] - box[1]) * S.zoom];
  for (const [c, alpha] of layers) {
    if (c.img.complete && c.img.naturalWidth) { g.globalAlpha = alpha; g.drawImage(c.img, c.sx, c.sy, c.sw, c.sh, ...dest); }
  }
  g.globalAlpha = 1;
}

function ring(canvas, m, color, dashed) {
  const [x0, y0] = viewBox(), g = canvas.getContext("2d");
  g.save();
  g.strokeStyle = color; g.lineWidth = 2; g.setLineDash(dashed ? [5, 3] : []);
  g.beginPath(); g.arc((m.x - x0 + 0.5) * S.zoom, (m.y - y0 + 0.5) * S.zoom, Math.max(6, m.r * S.zoom), 0, Math.PI * 2); g.stroke();
  g.restore();
}

function draw() {
  if (!unit()) return;
  const k = S.k, value = unit().frames[k], view = $("view").value, canvases = [...$("stage").querySelectorAll("canvas")];
  if (view === "overlay") paint(canvases[0], [[cell("native", k), 1], [cell("new", k), 0.6]]);
  else if (view === "new") paint(canvases[0], [[cell("new", k), 1]]);
  else { paint(canvases[0], [[cell("native", k), 1]]); paint(canvases[1], [[cell("new", k), 1]]); }
  const target = canvases[canvases.length - 1];
  for (const i of unitIssues()) {
    if (i.status !== "open" && i.status !== "fixed") continue;
    for (const m of i.marks) if (m.frame === value) ring(target, m, i.status === "open" ? "#ff8a7a" : "#f2c46d", false);
  }
  for (const m of S.draft.marks) if (m.frame === value) ring(target, m, "#7fb0ff", true);
}

function markAt(event) {
  const c = event.currentTarget, rect = c.getBoundingClientRect(), box = viewBox();
  const pixel = unit().meta[S.k]?.grip ? Math.floor : Math.round;
  const x = pixel(box[0] + (event.clientX - rect.left) / rect.width * c.width / S.zoom);
  const y = pixel(box[1] + (event.clientY - rect.top) / rect.height * c.height / S.zoom);
  const value = unit().frames[S.k];
  setPlaying(false);
  const near = S.draft.marks.findIndex(m => m.frame === value && Math.hypot(m.x - x, m.y - y) <= Math.max(m.r, 6 / S.zoom));
  if (near >= 0) S.draft.marks.splice(near, 1);
  else {
    S.draft.marks.push({frame: value, x, y, r: Math.max(4, Math.round(10 / Math.max(S.zoom, 0.25)))});
    if (!S.draft.frames.includes(value)) S.draft.frames.push(value);
  }
  renderDraft(); draw(); markStrip();
}

function strip() {
  const u = unit(), [x0, y0, x1, y1] = u.box;
  const tall = 64, wide = Math.max(8, Math.round((x1 - x0) * tall / (y1 - y0)));
  $("strip").replaceChildren(...u.frames.map((value, k) => {
    const c = el("canvas", {width: wide, height: tall});
    const hold = u.motion?.tier === "fast" && u.motion.holds.includes(k);
    const title = frameLabel(u, value) + (hold ? " · 停留 " + u.meta[k].delay_ms + " ms" : "");
    const b = el("button", {type: "button", title, className: hold ? "hold" : ""}, c, el("span", {textContent: asset().kind === "character" ? value + 1 : value}));
    b.addEventListener("click", () => { setPlaying(false); go(k); });
    const src = cell("new", k, true), g = c.getContext("2d");
    g.fillStyle = $("backdrop").value; g.fillRect(0, 0, wide, tall);
    if (src.img.complete && src.img.naturalWidth) g.drawImage(src.img, src.sx, src.sy, src.sw, src.sh, 0, 0, wide, tall);
    return b;
  }));
  markStrip();
}

function markStrip() {
  const u = unit(), flagged = new Set(unitIssues().filter(i => i.status === "open" || i.status === "fixed").flatMap(i => [...i.frames, ...i.marks.map(m => m.frame)]));
  [...$("strip").children].forEach((b, k) => {
    b.setAttribute("aria-current", String(k === S.k));
    b.classList.toggle("draft", S.draft.frames.includes(u.frames[k]));
    b.classList.toggle("issue", flagged.has(u.frames[k]));
    if (k === S.k && !S.playing) b.scrollIntoView({block: "nearest", inline: "nearest"});
  });
}

function info() {
  const u = unit(), value = u.frames[S.k], meta = u.meta[S.k] || {}, parts = [frameLabel(u, value)];
  if (asset().kind === "character") parts.push(`工具编号 ${value}`);
  if (meta.delay_ms) parts.push(`参考时长 ${meta.delay_ms} ms`);
  if (meta.grip) parts.push(`${meta.grip_estimated ? "候选握点" : "握点"} ${(meta.grips || [meta.grip]).map((p, n, all) => (all.length > 1 ? `${n + 1}:` : "") + `(${p.join(", ")})`).join(" ")}`);
  if (meta.ratio != null && (u.motion?.tier !== "fast" || !S.playing)) parts.push(`轮廓高度比 ${meta.ratio.toFixed(2)}`);
  if (meta.hand) parts.push(`手：${meta.hand}${meta.gap != null ? `，移动 ${meta.gap}px` : ""}`);
  if (meta.source) parts.push(`来源 ${meta.source}`);
  $("info").textContent = parts.join(" · ");
}

function go(k) {
  const n = unit().frames.length, hadGrip = !!unit().meta[S.k]?.grip;
  S.k = (k + n) % n;
  if (hadGrip !== !!unit().meta[S.k]?.grip) layout();
  draw(); markStrip(); info();
}

function setPlaying(on) {
  S.playing = on; clearTimeout(S.timer);
  $("play").textContent = on ? "暂停" : "播放";
  if (on) tick();
  if (unit()?.motion?.tier === "fast") info();
  markStrip();
}

function tick() {
  const ms = unit().meta[S.k]?.delay_ms ?? 100;
  S.timer = setTimeout(() => { if (!S.playing) return; go(S.k + 1); tick(); }, ms * 10 / Number($("fps").value));
}

function editFrame() {
  const selected = unit();
  if (!selected || asset().kind !== "character") return;
  const pid = S.pid, aid = S.asset, uid = selected.id;
  const stillSelected = () => S.pid === pid && S.asset === aid && S.unit === uid;
  setPlaying(false);
  window.FrameEdit.open({
    pid, slot: selected.frames[S.k], groupLabel: selected.label,
    getAdjacent(slot, delta) {
      if (!stillSelected()) return null;
      const at = unit().frames.indexOf(slot);
      const next = at + delta;
      if (at < 0 || next < 0 || next >= unit().frames.length) return null;
      go(next);
      return unit().frames[next];
    },
    async onSaved() {
      const data = await api(`/api/p/${encodeURIComponent(pid)}/state`);
      if (!stillSelected()) return;
      S.data = data;
      S.images.clear();
      renderTabs(); summary(); layout(); strip(); renderList(); renderReview(); draw(); info();
      $("saved").textContent = "帧编辑已保存";
    },
  });
}

// ---------------------------------------------------------------- review

async function send(event) {
  $("saved").textContent = "保存中…";
  try {
    const r = await api(`/api/p/${encodeURIComponent(S.pid)}/event`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(event)});
    S.data = r.state;
    $("saved").textContent = `已保存 ${r.event.t.slice(11)}`;
    renderTabs(); renderList(); renderReview(); summary(); draw(); markStrip();
    return r.event;
  } catch (error) {
    $("saved").textContent = `没保存上：${error.message}`;
    throw error;
  }
}

function renderMotionGuide(u) {
  const guide = $("motionGuide"), m = u.motion;
  guide.hidden = !m || asset().kind !== "character";
  if (guide.hidden) return;
  guide.dataset.tier = m.tier;
  $("motionTitle").textContent = m.label;
  $("motionTitle").title = m.override ? "由项目指定" : "根据动作名称建议";
  $("motionHint").textContent = m.hint;
  $("compareMotion").textContent = asset().weapon ? "带武器并排复看" : "并排复看";
  const holds = $("motionHolds");
  holds.hidden = m.tier !== "fast" || !m.holds.length;
  holds.replaceChildren();
  if (holds.hidden) return;
  holds.append("停留帧");
  for (const k of m.holds) {
    const b = el("button", {type: "button", textContent: frameLabel(u, u.frames[k]) + " · " + u.meta[k].delay_ms + " ms"});
    b.addEventListener("click", () => { setPlaying(false); go(k); });
    holds.append(b);
  }
}

function renderReview() {
  const u = unit(), r = u.review;
  renderMotionGuide(u);
  $("pass").setAttribute("aria-pressed", String(r.status === "pass" || r.status === "recheck"));
  const verdict = S.data.units[`${S.asset}/${u.id}`];
  $("verdictText").textContent = r.status === "recheck" ? `通过于 ${verdict.t}，之后帧又改过，需要再看一遍` : verdict?.verdict === "pass" ? `通过于 ${verdict.t}` : r.open ? `还有 ${r.open} 个待修的问题` : "";
  renderDraft();
  renderIssues();
}

function renderDraft() {
  const u = unit();
  $("draftFrames").replaceChildren(...S.draft.frames.sort((a, b) => a - b).map(value => {
    const b = el("button", {type: "button", textContent: `${frameLabel(u, value)} ×`, title: "去掉这一帧"});
    b.addEventListener("click", () => { S.draft.frames = S.draft.frames.filter(f => f !== value); S.draft.marks = S.draft.marks.filter(m => m.frame !== value); renderDraft(); draw(); markStrip(); });
    return b;
  }));
  $("draftMarks").replaceChildren(...S.draft.marks.map((m, n) => {
    const b = el("button", {type: "button", textContent: `标记 ${n + 1}：${frameLabel(u, m.frame)} (${m.x},${m.y}) ×`});
    b.addEventListener("click", () => { S.draft.marks.splice(n, 1); renderDraft(); draw(); });
    return b;
  }));
}

function jump(i) {
  if (i.asset !== S.asset || i.unit !== S.unit) { S.asset = i.asset; renderTabs(); selectUnit(i.unit); }
  const target = i.marks[0]?.frame ?? i.frames[0];
  const k = unit().frames.indexOf(target);
  if (k >= 0) { setPlaying(false); go(k); }
}

function issueCard(i, withPlace) {
  const u = S.data.assets.find(a => a.id === i.asset)?.units.find(x => x.id === i.unit);
  const label = v => (i.asset === "character" ? `第 ${v + 1} 帧` : `#${v}`);
  const head = el("div", {className: "head"}, el("b", {textContent: `#${i.issue}`}), el("span", {className: "st", textContent: ISSUE[i.status]}));
  if (withPlace) {
    const where = el("button", {type: "button", className: "where", textContent: `${S.data.assets.find(a => a.id === i.asset)?.label || i.asset} · ${u?.group ? u.group + " · " : ""}${u?.label || i.unit}`});
    where.addEventListener("click", () => { $("overlay").hidden = true; jump(i); });
    head.append(where);
  }
  const frames = [...new Set([...i.frames, ...i.marks.map(m => m.frame)])].sort((a, b) => a - b);
  if (frames.length) {
    const f = el("button", {type: "button", className: "where", textContent: frames.map(label).join("、")});
    f.addEventListener("click", () => { $("overlay").hidden = true; jump(i); });
    head.append(f);
  }
  const li = el("li", {className: `issue ${i.status}`}, head, el("div", {className: "note", textContent: i.note || "（没有文字）"}));
  if (i.context) {
    const again = el("button", {type: "button", className: "where", textContent: "按提单时的画面打开", title: "恢复提单时的帧、装备、图层和显示方式"});
    again.addEventListener("click", () => { $("overlay").hidden = true; applyScene(sceneQuery(i)); });
    li.append(el("div", {className: "hist"}, `现场：${sceneText(i) || "已记录"} `, again));
  }
  for (const h of i.history.slice(1)) {
    const author = h.by === "claude" ? "Claude" : h.by === "codex" ? "Codex" : h.by === "agent" ? "Agent" : "你";
    li.append(el("div", {className: "hist"}, el("b", {textContent: `${author} ${OPS[h.op] || h.op}`}), ` ${h.t.slice(5, 16)}${h.note ? "：" + h.note : ""}`));
  }
  if (!withPlace) {
    const reply = el("textarea", {placeholder: "补充说明（退回时写原因）"});
    const row = el("div", {className: "row"});
    const add = (text, op, primary) => {
      const b = el("button", {type: "button", textContent: text, className: primary ? "primary" : ""});
      b.addEventListener("click", () => send({op, issue: i.issue, note: reply.value.trim()}));
      row.append(b);
    };
    if (i.status === "fixed") { add("复核通过", "verify", true); add("退回", "reopen"); }
    if (i.status === "verified") add("退回", "reopen");
    if (i.status === "open") add("撤回", "withdraw");
    if (i.status === "need_info") { add("回复并交回 Agent", "note", true); add("撤回", "withdraw"); }
    else add("只加备注", "note");
    li.append(reply, row);
  }
  return li;
}

function renderIssues() {
  const live = s => s === "open" || s === "fixed" || s === "need_info";
  const list = unitIssues().sort((a, b) => (live(a.status) ? 0 : 1) - (live(b.status) ? 0 : 1) || b.issue - a.issue);
  $("issuesTitle").textContent = `问题（${list.length}）`;
  $("issues").replaceChildren(...(list.length ? list.map(i => issueCard(i, false)) : [el("li", {className: "muted small", textContent: "这个单元没有问题记录"})]));
}

function toggleDraftFrame() {
  const value = unit().frames[S.k];
  setPlaying(false);
  if (S.draft.frames.includes(value)) { S.draft.frames = S.draft.frames.filter(f => f !== value); S.draft.marks = S.draft.marks.filter(m => m.frame !== value); }
  else S.draft.frames.push(value);
  renderDraft(); draw(); markStrip();
}

async function submitDraft() {
  const note = $("draftNote").value.trim();
  if (!note && !S.draft.frames.length) { $("saved").textContent = "写一句哪里不对，或者先选帧、点标记"; return; }
  await send({op: "open", asset: S.asset, unit: S.unit, frames: S.draft.frames, marks: S.draft.marks, note, context: sceneContext()});
  S.draft = {frames: [], marks: []}; $("draftNote").value = "";
  renderDraft(); draw(); markStrip();
}

function renderOverlay() {
  const active = $("overlayFilter").value === "active";
  const list = S.data.issues.filter(i => !active || i.status === "open" || i.status === "fixed" || i.status === "need_info").sort((a, b) => b.issue - a.issue);
  $("overlayList").replaceChildren(...(list.length ? list.map(i => issueCard(i, true)) : [el("li", {className: "muted", textContent: "没有问题"})]));
}

// ---------------------------------------------------------------- wiring

$("project").addEventListener("change", async () => {
  const next = $("project").value;
  const owner = id => S.projects.find(p => p.id === id)?.project;
  // Keep the same physical slot when comparing two versions of this character.
  if (!owner(next) || owner(next) !== owner(S.pid) || asset()?.kind !== "character" || !unit()?.meta[S.k]?.grip) {
    return openProject(next);
  }
  const previous = {asset: S.asset, unit: S.unit, slot: unit().frames[S.k],
                    playing: S.playing, focus: S.gripFocus, speed: $("fps").value};
  setPlaying(false);
  await openProject(next, previous.asset, previous.unit);
  if (S.pid !== next || S.asset !== previous.asset || S.unit !== previous.unit || !unit()) return;
  const k = unit().frames.indexOf(previous.slot);
  if (k < 0) return;
  S.gripFocus = previous.focus && !!unit().meta[k]?.grip;
  $("fps").value = previous.speed;
  $("fpsText").textContent = fpsText();
  go(k); layout(); draw(); setPlaying(previous.playing);
});
$("reload").addEventListener("click", () => { S.images.clear(); S.wantStage = window.SimpleView?.stage || null; openProject(S.pid, S.asset, S.unit, true); });
$("modeSwitch").addEventListener("click", () => switchMode(S.mode === "simple" ? "pro" : "simple"));
if (window.SimpleView) {
  // The plain view posts issues too: keep the professional view's lists in step.
  window.SimpleView.onState = state => { S.data = state; S.data.assets = S.data.assets.filter(a => a.units.length); renderTabs(); summary(); };
}
$("filter").addEventListener("change", renderList);
$("search").addEventListener("input", renderList);
$("play").addEventListener("click", () => setPlaying(!S.playing));
$("prev").addEventListener("click", () => { setPlaying(false); go(S.k - 1); });
$("next").addEventListener("click", () => { setPlaying(false); go(S.k + 1); });
$("compareMotion").addEventListener("click", () => {
  if (!unit()?.motion || asset().kind !== "character") return;
  S.gripFocus = false;
  $("view").value = "side";
  $("fps").value = 10;
  $("fpsText").textContent = fpsText();
  if (asset().weapon) {
    $("weapon").checked = true;
    $("frontTrial").disabled = false;
    const trial = unit().meta.find(m => m.foreground_trial);
    if (trial) $("frontTrial").checked = !!trial.foreground_default;
  }
  S.k = 0;
  layout(); strip(); draw(); setPlaying(true); info();
});
$("gripFocus").addEventListener("click", () => { S.gripFocus = !S.gripFocus; layout(); draw(); });
$("editFrame").addEventListener("click", editFrame);
$("fps").addEventListener("input", () => { $("fpsText").textContent = fpsText(); setPlaying(S.playing); });
$("view").addEventListener("change", () => { layout(); draw(); });
$("backdrop").addEventListener("change", () => { strip(); draw(); });
$("weapon").addEventListener("change", () => { $("frontTrial").disabled = !$("weapon").checked; sheet("native"); sheet("new"); strip(); draw(); });
$("frontTrial").addEventListener("change", () => { sheet("new"); strip(); draw(); });
$("weaponSelect").addEventListener("change", () => { sheet("native"); sheet("new"); strip(); draw(); });
$("pass").addEventListener("click", () => send({op: "pass", asset: S.asset, unit: S.unit}).then(() => { const next = firstTodo(visibleUnits()); if (next && next.id !== S.unit) selectUnit(next.id); }));
$("clear").addEventListener("click", () => send({op: "clear", asset: S.asset, unit: S.unit}));
$("submit").addEventListener("click", submitDraft);
$("discard").addEventListener("click", () => { S.draft = {frames: [], marks: []}; $("draftNote").value = ""; renderDraft(); draw(); markStrip(); });
$("allIssues").addEventListener("click", () => { renderOverlay(); $("overlay").hidden = false; });
$("overlayClose").addEventListener("click", () => { $("overlay").hidden = true; });
$("overlayFilter").addEventListener("change", renderOverlay);
$("overlay").addEventListener("click", e => { if (e.target === $("overlay")) $("overlay").hidden = true; });
window.addEventListener("resize", () => { if (unit()) { layout(); draw(); } });
document.addEventListener("keydown", event => {
  if (document.body.classList.contains("simple-mode") || window.FrameEdit?.isOpen() || !unit() || event.target.matches("textarea, input, select") || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.key === "Escape") { $("overlay").hidden = true; return; }
  const list = visibleUnits(), at = list.findIndex(u => u.id === S.unit);
  const keys = {
    " ": () => setPlaying(!S.playing),
    ArrowLeft: () => { setPlaying(false); go(S.k - 1); },
    ArrowRight: () => { setPlaying(false); go(S.k + 1); },
    ArrowUp: () => list.length && selectUnit(list[(at - 1 + list.length) % list.length].id),
    ArrowDown: () => list.length && selectUnit(list[(at + 1) % list.length].id),
    1: () => $("pass").click(),
    f: toggleDraftFrame, F: toggleDraftFrame,
  };
  if (keys[event.key]) { event.preventDefault(); keys[event.key](); }
});

loadProjects().catch(error => { $("unitTitle").textContent = "读取失败"; $("unitSub").textContent = error.message; });
