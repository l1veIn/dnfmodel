"use strict";
// The voice page of a project: every voice line of its class, replaced one by one or a whole random group at once.
// The server answers every change with the page's whole state; only the cards that changed are redrawn. Uses dash.js helpers.
const VOICE_LIMIT = 20 << 20;
const VOICE_TYPES = ".wav,.mp3,.ogg,.flac,.m4a,.aac,.opus,.wma";
const voiceLink = pid => `#/p/${enc(pid)}/voice`;
const V = {pid: null, data: null, cards: new Map(), filter: {cat: "", sub: "", q: "", only: false}, busy: false, player: null, playing: null};

function voiceStop() {
  if (V.player) { V.player.pause(); V.player.removeAttribute("src"); }
  if (V.playing) { V.playing.textContent = V.playing.dataset.label; V.playing.setAttribute("aria-pressed", "false"); }
  V.playing = null;
}

function voicePlay(b, url) {
  const again = V.playing === b;
  voiceStop();
  if (again) return;
  if (!V.player) {
    V.player = new Audio();
    V.player.addEventListener("ended", voiceStop);
  }
  V.playing = b;
  b.textContent = "■ 停止";
  b.setAttribute("aria-pressed", "true");
  V.player.src = url;
  V.player.play().catch(error => {
    if (V.playing !== b || error.name === "AbortError") return;
    voiceStop();
    toast("浏览器放不了这个文件。打包处理后会转成游戏格式，那时可以试听。");
  });
}

function voicePlayButton(label, url, title) {
  const b = button(label, () => voicePlay(b, url));
  b.dataset.label = label;
  b.title = title;
  return b;
}

const voiceSeconds = n => n ? `${n.toFixed(1)} 秒` : "";
const voiceUrl = what => `/api/projects/${enc(V.pid)}/${what}`;

// ---------------------------------------------------------------- changes

async function voiceChange(work) {
  if (V.busy) { toast("上一步还没做完，稍等。"); return false; }
  const pid = V.pid;
  V.busy = true;
  voiceBar();
  document.body.classList.add("voiceBusy");
  try {
    const done = await work();
    if (V.pid === pid) voiceUpdate(done);
    return true;
  } catch (error) { toast(error.message); return false; }
  finally { V.busy = false; document.body.classList.remove("voiceBusy"); voiceBar(); }
}

const voicePost = (what, payload, pid = V.pid) => api(`/api/projects/${enc(pid)}/${what}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});

async function voiceUpload(slots, files) {
  if (!files.length) return;
  if (files.length > 1) { toast("一次放一个文件。"); return; }
  const file = files[0];
  if (!VOICE_TYPES.split(",").some(t => file.name.toLowerCase().endsWith(t))) { toast("这不是能用的音频。可以用 WAV、MP3、OGG、FLAC、M4A、AAC、OPUS、WMA。"); return; }
  if (file.size > VOICE_LIMIT) { toast("文件超过 20 MB。先剪成要用的那一句。"); return; }
  const query = new URLSearchParams({name: file.name});
  for (const s of slots) query.append("slot", s);
  if (await voiceChange(() => api(`${voiceUrl("voice-import")}?${query}`, {method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: file})))
    toast(slots.length > 1 ? `${file.name} 已用到这一组的 ${slots.length} 条` : `已换成 ${file.name}`);
}

function voicePick(slots) {
  const input = el("input", {type: "file", accept: `audio/*,${VOICE_TYPES}`});
  input.addEventListener("change", () => voiceUpload(slots, [...input.files]));
  input.click();
}

function voiceDrop(target, slots) {
  target.addEventListener("dragover", e => { e.preventDefault(); e.stopPropagation(); target.classList.add("drop"); });
  target.addEventListener("dragleave", e => { if (!target.contains(e.relatedTarget)) target.classList.remove("drop"); });
  target.addEventListener("drop", e => { e.preventDefault(); e.stopPropagation(); target.classList.remove("drop"); voiceUpload(slots, [...e.dataTransfer.files]); });
}
// A file dropped beside a row must not make the browser leave the page.
for (const type of ["dragover", "drop"]) window.addEventListener(type, e => {
  if (V.pid && e.dataTransfer?.types.includes("Files")) { e.preventDefault(); if (type === "drop") toast("请放到某一条语音上，或放到一组的标题上。"); }
});

async function voicePack() {
  const pid = V.pid; // it finishes for this project even when the player opens another page meanwhile
  const say = text => { if (V.pid === pid && $("voiceState")) $("voiceState").textContent = text; };
  await voiceChange(async () => {
    let state = V.data;
    const todo = [...state.pending], total = todo.length;
    while (todo.length) {
      say(`正在处理 ${total - todo.length + 1} / ${total}…`);
      state = await voicePost("voice-process", {slots: todo.splice(0, 5)}, pid);
    }
    say("正在打包…");
    state = await voicePost("voice-build", {}, pid);
    toast("已打包。把它放进 SoundPacks 就能在游戏里听。");
    return state;
  });
}

// ---------------------------------------------------------------- one event

function voiceLine(line) {
  const n = line.new;
  const state = !n ? el("span", {className: "muted", textContent: "原版"}) : el("span", {title: n.text ? `台词：${n.text}` : ""},
    el("b", {textContent: n.file}), ` ${voiceSeconds(n.seconds)} `,
    el("span", {className: `badge ${n.built ? "ok" : "info"}`, textContent: n.built ? "已打包" : n.processed ? "已处理，待打包" : "待处理"}),
    n.mock ? el("span", {className: "badge bad", textContent: "模拟音频，仅测试"}) : null);
  const ops = el("span", {className: "voiceOps"},
    voicePlayButton("▶ 原版", voiceUrl("sound") + "?" + new URLSearchParams({path: line.slot}), "听游戏原版"),
    n ? voicePlayButton("▶ 新版", voiceUrl("media") + "?" + new URLSearchParams({path: n.play}), n.processed ? "听处理后的新版，和游戏里一致" : "听你放进来的原文件，音量和格式还没处理") : null,
    button(n ? "换一个…" : "替换…", () => voicePick([line.slot])),
    n ? button("还原原版", () => voiceChange(() => voicePost("voice-revert", {slots: [line.slot]}))) : null,
    line.can_undo ? button("撤销", () => voiceChange(() => voicePost("voice-undo", {slots: [line.slot]}))) : null);
  ops.lastChild.title = line.can_undo ? "撤销这一条最近一次的替换或还原" : "";
  const row = el("li", {className: n ? "changed" : ""},
    el("span", {className: "voiceName"}, line.name, el("span", {className: "muted small", textContent: ` ${voiceSeconds(line.seconds)}`})), state, ops);
  row.dataset.slot = line.slot;
  voiceDrop(row, [line.slot]);
  return row;
}

function voiceCard(e) {
  const n = e.lines.length, left = n - e.replaced, slots = e.lines.map(l => l.slot);
  const badges = [];
  if (n > 1) badges.push(e.random === false
    ? el("span", {className: "badge", title: "编号相同，但游戏的 audio.xml 没有把它们列为随机组，可能是先后播放的几句", textContent: `${n} 条，不是随机`})
    : el("span", {className: "badge info", title: e.random ? "游戏每次从这几条里随机播一条" : "按文件名归在一起；没有 audio.xml，无法确认是否随机", textContent: e.random ? `随机 ${n} 选 1` : `${n} 条变体`}));
  if (e.scope === "subclass") badges.push(el("span", {className: "badge info", textContent: `只有${e.subclass}`}));
  if (e.scope === "class") badges.push(el("span", {className: "badge", title: "这个职业的所有转职都会一起变", textContent: "所有转职一起变"}));
  if (e.tier) badges.push(el("span", {className: "badge", textContent: e.tier}));
  if (e.replaced && left) badges.push(el("span", {className: "badge warn", title: e.random ? "没换的几条仍会随机播到原版" : "", textContent: `还差 ${left} 条没换`}));
  if (e.replaced && !left && n > 1) badges.push(el("span", {className: "badge ok", textContent: "整组已换"}));
  const head = el("div", {className: "voiceHead"}, el("h3", {textContent: e.event}), ...badges, el("span", {className: "spacer"}));
  if (n > 1) {
    const all = button("一个文件用到整组…", () => voicePick(slots));
    if (e.random === false) all.title = "这几条可能是先后播放的，用同一个文件会重复。先逐条听一遍原版。";
    head.append(all);
    if (e.replaced > 1) head.append(button("整组还原", () => voiceChange(() => voicePost("voice-revert", {slots: e.lines.filter(l => l.new).map(l => l.slot)}))));
    voiceDrop(head, slots);
  }
  return el("article", {className: "voiceCard"}, head, el("ul", {className: "plain"}, ...e.lines.map(voiceLine)));
}

// ---------------------------------------------------------------- page

const VOICE_NOTES = {
  normal_attack: "标着“所有转职一起变”的是通用普攻，换了以后这个职业的每个转职都会变。其余属于某个技能或形态。",
  hit: "标着“所有转职一起变”的是通用受伤声，换了以后这个职业的每个转职都会变。",
  death: "标着“所有转职一起变”的是通用死亡声，换了以后这个职业的每个转职都会变。",
  awakening: "转职和觉醒阶段按文件名推断。有的长达十几秒，还没有在游戏里核对过什么时候播。觉醒技能出手时喊的话，也可能在“技能语音”里。",
  buff: "按文件名里的 buff 推断。",
  skill: "跟着技能走：会用这个技能的转职才会变，文件名看不出是哪个转职。走路、跳跃、冷却提示等标着“所有转职一起变”。",
};

const voiceSection = e => e.category === "awakening" ? `awakening/${e.subclass || (e.tier ? "" : "?")}` : e.category;

function voiceBar() {
  const d = V.data;
  if (!d || !$("voiceState")) return;
  const pk = d.package, lines = [];
  const text = {none: "还没有替换任何语音。", missing: "有替换，还没打包。", stale: "替换有变化，包里还是旧内容，需要重新打包。", ready: "包和现在的替换一致。"}[pk.state];
  $("voiceState").textContent = `已替换 ${d.replaced} / ${d.total} 条。${text}`;
  $("voicePack").disabled = V.busy || pk.state === "none" || pk.state === "ready" || !d.encoder.ok;
  if (!d.encoder.ok) lines.push(el("p", {className: "warnline", textContent: d.encoder.fix}));
  if (d.others.length) lines.push(el("p", {className: "small muted", textContent: `清单里还有 ${d.others.length} 条不在这一页（音效或自定义路径），会一起打包：${d.others.map(s => s.split("/").pop()).join("、")}`}));
  if (pk.path) lines.push(el("div", {className: "voicePackage"},
    el("div", {}, el("b", {textContent: pk.state === "ready" ? "包的位置：" : "旧包的位置："}), el("code", {textContent: pk.path}), ` ${mb(pk.bytes)} `,
      button("在文件夹中显示", async () => { try { toast(`已在资源管理器中打开：${(await voicePost("voice-reveal", {})).opened}`); } catch (e) { toast(`打不开：${e.message}`); } })),
    el("div", {}, "退出游戏后，自己把这个文件复制到 ", el("code", {textContent: pk.soundpacks}), "。不用改名，不覆盖原文件；拿走就恢复原版。本程序不会写游戏目录。"),
    el("div", {className: "small muted", textContent: "已在游戏里确认可用的只有女法师普攻（wz_atk_01~03，2026-12-23）。其他职业和类别请进游戏听一遍。"})));
  $("voiceInfo").replaceChildren(...lines);
}

function voiceFilter() {
  const f = V.filter, q = f.q.trim().toLowerCase();
  let shown = 0, groups = 0;
  const seen = new Set();
  for (const e of V.data.events) {
    const ok = (!f.cat || e.category === f.cat) && (!f.sub || e.subclass === f.sub) && (!f.only || e.replaced)
      && (!q || e.event.includes(q) || e.lines.some(l => l.name.includes(q)));
    V.cards.get(e.event).node.hidden = !ok;
    if (ok) { shown += e.lines.length; groups++; seen.add(voiceSection(e)); }
  }
  for (const s of document.querySelectorAll(".voiceSection")) s.hidden = !seen.has(s.dataset.key);
  for (const b of document.querySelectorAll("#voiceCats button")) b.setAttribute("aria-pressed", String(b.dataset.cat === f.cat));
  $("voiceShown").textContent = shown ? `显示 ${groups} 组 ${shown} 条` : "没有符合条件的语音";
}

function voiceUpdate(d) {
  V.data = d;
  for (const e of d.events) {
    const key = JSON.stringify(e), old = V.cards.get(e.event);
    if (old?.key === key) continue;
    if (!old) { voiceDraw(d); return; } // the client's files changed: draw everything again
    if (V.playing && old.node.contains(V.playing)) voiceStop();
    const focus = old.node.contains(document.activeElement);
    const node = voiceCard(e);
    old.node.replaceWith(node);
    V.cards.set(e.event, {key, node});
    if (focus) node.querySelector("button").focus({preventScroll: true});
  }
  voiceBar();
  voiceFilter();
}

function voiceDraw(d) {
  V.data = d;
  V.cards = new Map(d.events.map(e => [e.event, {key: JSON.stringify(e), node: voiceCard(e)}]));
  const f = V.filter;
  const cats = el("div", {id: "voiceCats", className: "row", role: "group", ariaLabel: "分类"});
  for (const c of [{id: "", label: "全部", count: d.total}, ...d.categories]) {
    const b = button(`${c.label} ${c.count}`, () => { f.cat = c.id; if (c.id && c.id !== "awakening") { f.sub = ""; $("voiceSub").value = ""; } voiceFilter(); });
    b.dataset.cat = c.id;
    b.disabled = !c.count;
    if (!c.count) b.title = "这个职业的文件名里没有标明这一类，可能归在“技能语音”里";
    cats.append(b);
  }
  const subs = [...new Set(d.events.map(e => e.subclass).filter(Boolean))];
  if (!subs.includes(f.sub)) f.sub = "";
  const sub = el("select", {id: "voiceSub", ariaLabel: "转职", hidden: !subs.length}, el("option", {value: "", textContent: "所有转职"}), ...subs.map(s => el("option", {value: s, textContent: `只看${s}专属`})));
  sub.value = f.sub;
  sub.addEventListener("change", () => { f.sub = sub.value; if (f.sub && f.cat !== "awakening") f.cat = ""; voiceFilter(); });
  const search = el("input", {type: "search", placeholder: "搜文件名，如 atk", ariaLabel: "搜文件名", value: f.q});
  search.addEventListener("input", () => { f.q = search.value; voiceFilter(); });
  const only = el("input", {type: "checkbox", checked: f.only});
  only.addEventListener("change", () => { f.only = only.checked; voiceFilter(); });
  const pack = button("一键处理并打包", voicePack);
  pack.id = "voicePack"; pack.className = "primary";

  const sections = [];
  for (const c of d.categories) {
    const mine = d.events.filter(e => e.category === c.id), keys = [...new Set(mine.map(voiceSection))].sort((a, b) => a.endsWith("?") - b.endsWith("?"));
    keys.forEach((key, i) => {
      const events = mine.filter(e => voiceSection(e) === key).sort((a, b) => (b.scope === "class") - (a.scope === "class"));
      const name = c.id === "awakening" ? `觉醒 · ${key.endsWith("?") ? "看不出转职" : events[0].subclass || "本职业"}` : c.label;
      const s = el("section", {className: "voiceSection"}, el("h2", {textContent: `${name}（${events.reduce((n, e) => n + e.lines.length, 0)} 条）`}),
        i === 0 ? el("p", {className: "small muted", textContent: VOICE_NOTES[c.id] || ""}) : null, ...events.map(e => V.cards.get(e.event).node));
      s.dataset.key = key;
      sections.push(s);
    });
  }
  $("page").replaceChildren(
    el("a", {href: `#/p/${enc(V.pid)}`, textContent: "← 回到工程"}),
    el("h1", {textContent: "语音"}),
    el("p", {className: "lead", textContent: "把音频文件拖到某一条上，或点“替换”选文件。拖到一组的标题上，整组都用这个文件。分类按文件名推断，不是官方分类。"}),
    el("div", {className: "voiceBar"}, el("div", {className: "row"}, pack, el("span", {id: "voiceState", role: "status"})), el("div", {id: "voiceInfo"})),
    el("div", {className: "voiceTools"}, cats, el("div", {className: "row"}, search, sub, el("label", {className: "field"}, only, "只看已替换的组"), el("span", {id: "voiceShown", className: "small muted"}))),
    ...sections);
  voiceBar();
  voiceFilter();
}

async function voicePage(pid, generation) {
  const first = V.pid !== pid;
  if (first) { V.filter = {cat: "", sub: "", q: "", only: false}; $("page").replaceChildren(el("p", {className: "muted", textContent: "正在读取本机客户端里的语音…"})); }
  const [p, d] = await Promise.all([api(`/api/projects/${enc(pid)}`), api(`/api/projects/${enc(pid)}/voices`)]);
  if (generation !== dashboardRoute) return;
  V.pid = pid;
  $("crumb").textContent = `/ ${p.name} / 语音`;
  document.title = `语音 · ${p.name} · 补丁工作台`;
  voiceDraw(d);
}

// The Agent may have changed the same list meanwhile: read it again when the player comes back to this window.
window.addEventListener("focus", async () => {
  if (!V.pid || V.busy || location.hash !== voiceLink(V.pid)) return;
  const pid = V.pid;
  try { const d = await api(`/api/projects/${enc(pid)}/voices`); if (V.pid === pid && !V.busy && location.hash === voiceLink(pid)) voiceUpdate(d); } catch { /* the next action reports it */ }
});
window.addEventListener("hashchange", () => { if (V.pid && location.hash !== voiceLink(V.pid)) V.pid = null; });
