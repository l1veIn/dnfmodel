"use strict";
// Plain view of the review page for players: pilot, full set and repairs, each with a few buttons. Every button only
// records a decision (design/<id>/workbench/decisions.jsonl) for the agent to read; nothing here starts drawing.
// The professional view (app.js) stays one click away. app.js opens this view with the state it already loaded.
(() => {
  const byId = id => document.getElementById(id);
  const make = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
  const BACKDROP = "#56617a";
  const STAGES = [["pilot", "小样"], ["full", "全套"], ["repair", "返修"]];
  const V = {pid: null, data: null, info: null, onPro: null, stage: null, weapon: null, rows: [], timer: null, mark: null,
             seq: null, repairAt: 0, images: new Map(), busy: false};

  async function call(path, options) {
    const r = await fetch(path, options);
    const body = await r.json().catch(() => ({error: `HTTP ${r.status}`}));
    if (!r.ok) throw new Error(body.error || `HTTP ${r.status}`);
    return body;
  }

  const character = () => V.data?.assets.find(a => a.kind === "character");
  const unitById = id => character()?.units.find(u => u.id === id);
  const weaponOptions = () => character()?.weapon_options || [];
  const weaponLabel = () => weaponOptions().find(o => o.id === V.weapon)?.label || character()?.weapon || "";
  const frameText = slot => `第 ${slot + 1} 帧`;

  // ---------------------------------------------------------------- pictures

  function weaponParam(u, side) {
    const a = character();
    if (!a.weapon || V.weapon === "0") return "0";
    if (!weaponOptions().length) return "1";
    const trial = u.meta.find(m => m?.foreground_trial);
    return V.weapon + (side === "new" && trial?.foreground_default ? ":split" : "");
  }

  function atlas(u, side, redraw) {
    const a = character();
    const version = side === "native" ? u.reference_version ?? u.version : u.version;
    const query = new URLSearchParams({asset: a.id, unit: u.id, side, weapon: weaponParam(u, side), v: version, box: u.box.join(",")});
    if (a.preview_signature) query.set("pv", a.preview_signature);
    const url = `/api/p/${encodeURIComponent(V.pid)}/atlas?` + query;
    if (!V.images.has(url)) {
      const img = new Image();
      img.decoding = "async";
      img.src = url;
      V.images.set(url, img);
    }
    const img = V.images.get(url);
    if (redraw && !img.complete) img.addEventListener("load", redraw, {once: true});
    return img;
  }

  function fit(u, maxW, maxH, region) {
    const [x0, y0, x1, y1] = region || u.box, w = x1 - x0, h = y1 - y0;
    const z = Math.min(maxW / w, maxH / h);
    return z >= 1 ? Math.max(1, Math.floor(z)) : z;
  }

  // Draw frame k of unit u on the canvas, optionally only a region [x0, y0, x1, y1] in world coordinates.
  function paint(canvas, u, side, k, region, after) {
    const img = atlas(u, side, () => paint(canvas, u, side, k, region, after)), g = u.atlas, box = u.box, ctx = canvas.getContext("2d");
    const view = region || box, z = canvas.width / (view[2] - view[0]);
    ctx.imageSmoothingEnabled = z < 1;
    ctx.fillStyle = BACKDROP;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    if (!img.complete || !img.naturalWidth) return;
    const sx = (k % g.cols) * g.cw, sy = Math.floor(k / g.cols) * g.ch;
    ctx.drawImage(img, sx, sy, g.cw, g.ch, (box[0] - view[0]) * z, (box[1] - view[1]) * z, (box[2] - box[0]) * z, (box[3] - box[1]) * z);
    after?.();
  }

  function ring(canvas, m, view, color, dashed) {
    const ctx = canvas.getContext("2d"), z = canvas.width / (view[2] - view[0]);
    ctx.save();
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.setLineDash(dashed ? [5, 3] : []);
    ctx.beginPath(); ctx.arc((m.x - view[0] + 0.5) * z, (m.y - view[1] + 0.5) * z, Math.max(7, m.r * z), 0, Math.PI * 2); ctx.stroke();
    ctx.restore();
  }

  // A player row: original and new side by side, playing at the reference pace. Rows of one page tick together.
  function makeRow(u, {maxH = 300, maxW = 360, label = true, frames = null} = {}) {
    const z = fit(u, maxW, maxH), w = Math.round((u.box[2] - u.box[0]) * z), h = Math.round((u.box[3] - u.box[1]) * z);
    const row = {u, k: 0, playing: true, next: 0, frames: frames || u.frames.map((_, k) => k), at: 0, z,
                 native: make("canvas", {width: w, height: h}), fresh: make("canvas", {width: w, height: h, className: "new"})};
    row.fresh.addEventListener("click", event => markAt(row, event));
    row.info = make("span", {className: "muted small"});
    row.play = make("button", {type: "button", textContent: "暂停"});
    row.play.addEventListener("click", () => { row.playing = !row.playing; row.play.textContent = row.playing ? "暂停" : "播放"; drawRow(row); });
    const step = d => () => { row.playing = false; row.play.textContent = "播放"; row.at = (row.at + d + row.frames.length) % row.frames.length; row.k = row.frames[row.at]; drawRow(row); };
    const prev = make("button", {type: "button", textContent: "◀", title: "上一帧"}), next = make("button", {type: "button", textContent: "▶", title: "下一帧"});
    prev.addEventListener("click", step(-1)); next.addEventListener("click", step(1));
    row.title = make("h3", {textContent: u.label});
    row.el = make("div", {className: "srow"},
      ...(label ? [row.title] : []),
      make("div", {className: "pair"},
        make("figure", {}, make("figcaption", {textContent: "原版"}), row.native),
        make("figure", {}, make("figcaption", {textContent: "新角色"}), row.fresh)),
      make("div", {className: "row"}, prev, row.play, next, row.info));
    row.k = row.frames[0];
    drawRow(row);
    return row;
  }

  function drawRow(row) {
    const u = row.u, slot = u.frames[row.k];
    paint(row.native, u, "native", row.k);
    paint(row.fresh, u, "new", row.k, null, () => {
      if (V.mark && V.mark.unit === u.id) for (const m of V.mark.marks) if (m.frame === slot) ring(row.fresh, m, u.box, "#7fb0ff", true);
    });
    row.info.textContent = `${frameText(slot)}（${row.at + 1}/${row.frames.length}）` + (weaponLabel() && V.weapon !== "0" ? ` · ${weaponLabel()}` : "");
  }

  function tick() {
    const now = performance.now();
    for (const row of V.rows) {
      if (!row.playing || now < row.next) continue;
      row.at = (row.at + 1) % row.frames.length;
      row.k = row.frames[row.at];
      if (row.at === 0 && row.onLoop) row.onLoop(row);
      row.next = now + (row.u.meta[row.k]?.delay_ms ?? 100);
      drawRow(row);
    }
  }

  function stopAll() { for (const row of V.rows) { row.playing = false; row.play.textContent = "播放"; } }

  // ---------------------------------------------------------------- marking "这里需要修改"

  function markAt(row, event) {
    if (!V.mark) return;
    const c = row.fresh, rect = c.getBoundingClientRect(), u = row.u;
    const x = Math.round(u.box[0] + (event.clientX - rect.left) / rect.width * (u.box[2] - u.box[0]));
    const y = Math.round(u.box[1] + (event.clientY - rect.top) / rect.height * (u.box[3] - u.box[1]));
    const slot = u.frames[row.k];
    stopAll();
    if (V.mark.unit !== u.id) V.mark = {...V.mark, unit: u.id, marks: [], row};
    const near = V.mark.marks.findIndex(m => m.frame === slot && Math.hypot(m.x - x, m.y - y) <= Math.max(m.r, 8));
    if (near >= 0) V.mark.marks.splice(near, 1);
    else V.mark.marks.push({frame: slot, x, y, r: 10});
    V.mark.row = row;
    for (const r of V.rows) drawRow(r);
    markText();
  }

  function markText() {
    const m = V.mark, u = m && unitById(m.unit);
    byId("sMarkWhere").textContent = !m ? "" : m.marks.length ? `${u.label} · ${m.marks.map(x => `${frameText(x.frame)} (${x.x}, ${x.y})`).join("、")}` +
      "（再点一下圆圈可以去掉）" : "还没有标位置。点右边新角色身上不对的地方；不标也行，会记下当前这一帧。";
  }

  function openMark(button) {
    stopAll();
    V.mark = {button, unit: null, marks: [], row: V.rows[0] || null};
    byId("sMark").hidden = false;
    byId("sMarkNote").value = "";
    markText();
    byId("sMarkNote").focus();
  }

  function closeMark() {
    V.mark = null;
    byId("sMark").hidden = true;
    for (const r of V.rows) drawRow(r);
  }

  function scene(row, extra = {}) {
    const u = row.u, slot = u.frames[row.k], opt = weaponOptions().find(o => o.id === V.weapon);
    const trial = u.meta.find(m => m?.foreground_trial);
    const layers = {weapon: !!character().weapon && V.weapon !== "0"};
    if (trial) layers.front = layers.weapon && !!trial.foreground_default;
    return {mode: "simple", stage: V.stage, frame: slot, k: row.k, weapon: character().weapon ? (V.weapon === "0" ? "" : V.weapon) : "",
            weapon_label: V.weapon === "0" ? "" : weaponLabel(), weapon_layers: opt?.layers || [], layers, view: "side",
            zoom: row.z, fps: 10, speed_text: "参考节奏", backdrop: BACKDROP, playing: false, hash: location.hash.slice(0, 600), ...extra};
  }

  async function submitMark() {
    const m = V.mark;
    if (!m) return;
    const row = (m.unit && V.rows.find(r => r.u.id === m.unit)) || m.row || V.rows[0];
    if (!row) { say("这一页还没有可以标的画面。", true); return; }
    const u = row.u, slot = u.frames[row.k], note = byId("sMarkNote").value.trim();
    const frames = [...new Set([slot, ...m.marks.map(x => x.frame)])];
    await decide(m.button, {asset: character().id, unit: u.id, frame: slot, note,
                            issue_draft: {asset: character().id, unit: u.id, frames, marks: m.marks, note},
                            context: scene(row)});
    closeMark();
  }

  // ---------------------------------------------------------------- decisions

  function say(text, bad = false) {
    const box = byId("sDecided");
    box.hidden = false;
    box.classList.toggle("bad", bad);
    box.replaceChildren(make("b", {textContent: text}));
  }

  async function decide(button, payload = {}) {
    if (V.busy) return;
    V.busy = true;
    for (const b of document.querySelectorAll("#simple .actions button")) b.disabled = true;
    try {
      const r = await call(`/api/p/${encodeURIComponent(V.pid)}/decision`, {method: "POST", headers: {"Content-Type": "application/json"},
                                                                          body: JSON.stringify({button, ...payload})});
      if (r.state) { V.data = r.state; window.SimpleView.onState?.(r.state); }
      V.info = await call(`/api/p/${encodeURIComponent(V.pid)}/player`);
      showDecisions(r.decision);
    } catch (error) {
      say(`没记录上：${error.message}。可以直接在对话里告诉 Agent。`, true);
    } finally {
      V.busy = false;
      for (const b of document.querySelectorAll("#simple .actions button")) b.disabled = false;
    }
  }

  function showDecisions(latest) {
    const box = byId("sDecided"), pending = V.info?.decisions?.pending || [];
    box.classList.remove("bad");
    const items = [];
    if (latest) {
      items.push(make("b", {textContent: `已记录你的决定：「${latest.label}」（${latest.t.slice(11)}）` + (latest.issue ? `，问题单第 ${latest.issue} 号` : "") + "。"}),
                 make("p", {textContent: "等待 Agent 读取。回到对话里说一声“我在工作台点好了”，Agent 才会开始处理；这个页面不会自己开始画或导出。"}));
    } else if (pending.length) {
      items.push(make("b", {textContent: `你点过的 ${pending.length} 个决定还在等 Agent 读取。`}));
    }
    const read = (V.info?.decisions?.recent || []).filter(d => d.status === "read").slice(-2);
    if (pending.length) items.push(make("ul", {}, ...pending.slice(-4).map(d => make("li", {textContent: `${d.t.slice(5, 16)} 「${d.label}」` + (d.unit ? ` · ${d.unit}` : "") + (d.note ? ` · ${d.note}` : "") + " — 等待 Agent 读取"}))));
    if (read.length) items.push(make("ul", {className: "muted"}, ...read.map(d => make("li", {textContent: `${d.t.slice(5, 16)} 「${d.label}」— Agent 已读取` + (d.ack?.note ? `：${d.ack.note}` : "")}))));
    box.hidden = !items.length;
    box.replaceChildren(...items);
  }

  // ---------------------------------------------------------------- stages

  function weaponPicker() {
    const a = character(), opts = weaponOptions();
    if (!a.weapon) return make("span");
    const select = make("select");
    select.setAttribute("aria-label", "装备");
    const choices = opts.length ? opts.map(o => [o.id, o.label]) : [["1", a.weapon]];
    select.append(...choices.map(([id, label]) => make("option", {value: id, textContent: label})), make("option", {value: "0", textContent: "不带装备"}));
    select.value = V.weapon;
    // Redraw in place while marking (keeps the marks); otherwise rebuild so the sentence names the new equipment.
    select.addEventListener("change", () => { V.weapon = select.value; if (V.mark || V.stage === "repair") { for (const r of V.rows) drawRow(r); } else show(V.stage); });
    return make("label", {className: "field"}, "装备 ", select);
  }

  function actions(...buttons) {
    return make("div", {className: "row actions"}, ...buttons.map(([text, run, primary]) => {
      const b = make("button", {type: "button", textContent: text, className: primary ? "primary big" : "big"});
      b.addEventListener("click", run);
      return b;
    }));
  }

  function pilotUnits() {
    const p = V.info.pilot, slots = new Set(p.slots || []), units = character().units;
    const named = (p.actions || []).map(unitById).filter(Boolean);
    if (named.length) return named;
    return units.filter(u => slots.size && u.frames.every(f => slots.has(f)));
  }

  function renderPilot(root) {
    const p = V.info.pilot, units = pilotUnits();
    const lead = units.length ? `这是小样：左边原版，右边新角色${weaponLabel() && V.weapon !== "0" ? `，都带着${weaponLabel()}` : ""}。看看${units.map(u => u.label).join("和")}像不像、手和装备对不对。`
      : `小样还没画好（${p.drawn || 0}/${(p.slots || []).length} 帧）。Agent 画好后点右上角“刷新”。`;
    root.append(make("p", {className: "lead", textContent: lead}));
    if (p.look_again?.length) root.append(make("p", {className: "note", textContent: `你确认过的${p.look_again.join("、")}后来又改过，请再看一遍。`}));
    else if (p.approved) root.append(make("p", {className: "note ok", textContent: "这版小样你已经确认过。"}));
    else if (p.note) root.append(make("p", {className: "note", textContent: p.note}));
    const fixedHere = (V.info.issues || {}).fixed || 0;
    if (fixedHere || repairItems().length) {
      const look = make("button", {type: "button", textContent: "看修改前后"});
      look.addEventListener("click", () => { V.repairAt = 0; show("repair"); });
      root.append(make("p", {className: "note"}, fixedHere ? `你提的 ${fixedHere} 个问题 Agent 说改好了，` : "Agent 改过几处，", "可以先看看修改前后，再决定小样行不行。 ", look));
    }
    if (!units.length) return;
    root.append(make("div", {className: "row"}, weaponPicker()));
    const grid = make("div", {className: "rows"});
    for (const u of units) { const row = makeRow(u, {maxH: 280, maxW: 300}); V.rows.push(row); grid.append(row.el); }
    root.append(grid,
      actions(["满意，继续全套", () => decide("pilot_continue", {context: scene(V.rows[0])}), true],
              ["这里需要修改", () => openMark("pilot_change")],
              ["换一种风格", () => openRestyle()]));
  }

  function openRestyle() {
    stopAll();
    V.mark = null;
    const box = byId("sMark");
    box.hidden = false;
    byId("sMarkTitle").textContent = "想换成什么风格？";
    byId("sMarkWhere").textContent = "写一句感觉就行，比如“更像原图的水彩感”“线条再粗一点”。不写也可以。";
    byId("sMarkNote").value = "";
    byId("sMarkSubmit").onclick = async () => { await decide("pilot_restyle", {note: byId("sMarkNote").value.trim(), context: V.rows[0] ? scene(V.rows[0]) : undefined}); closeMark(); };
  }

  function coreUnits() {
    const units = character().units, core = units.filter(u => u.motion?.tier === "core");
    return core.length ? core : units.slice(0, 6);
  }

  function playSequence(units, at = 0, k = null) {
    const holder = byId("sSeq");
    if (!holder || !units.length) return;
    V.rows = V.rows.filter(r => r !== V.seq);
    const u = units[at];
    const row = makeRow(u, {maxH: 340, maxW: 400, label: false});
    let loops = 0;
    row.onLoop = () => { loops += 1; if (loops >= 2 && units.length > 1) playSequence(units, (at + 1) % units.length); };
    if (k !== null && k >= 0) { row.playing = false; row.play.textContent = "播放"; row.at = k; row.k = k; drawRow(row); }
    V.seq = row; V.rows.push(row);
    const prev = make("button", {type: "button", textContent: "上一个动作"}), next = make("button", {type: "button", textContent: "下一个动作"});
    prev.addEventListener("click", () => playSequence(units, (at - 1 + units.length) % units.length));
    next.addEventListener("click", () => playSequence(units, (at + 1) % units.length));
    holder.replaceChildren(make("div", {className: "row"}, make("h3", {textContent: `常用动作 ${at + 1}/${units.length}：${u.label}`}), make("span", {className: "spacer"}), prev, next), row.el);
  }

  function checkLines() {
    const c = V.info.checks, out = [];
    const st = c.stage;
    if (!st.available) out.push(["muted", `${st.message}。`]);
    else {
      const n = st.counts || {};
      const ex = V.info.exported;
      if (ex && ex.current) out.push(["", "已导出最新画面（下面的数字是制作记录：没看完的不挡导出）。"]);
      else if (ex) out.push(["warn", "导出之后画面又改过，成品文件夹里还是旧画面。"]);
      out.push(["", `${st.stage || "阶段未注明"}` + (n.groups ? `：${n.groups} 组动作，画完 ${n.drawn ?? "?"} 组，程序查过 ${n.machine ?? "?"} 组，Agent 看过 ${n.agent ?? "?"} 组，你确认过 ${n.player ?? "?"} 组。` : "。")]);
      // The stage text is written for the agent; drop command names in brackets for the player.
      if (st.next) out.push(["muted small", `Agent 下一步：${st.next.replace(/（[^）]*[A-Za-z][^）]*）/g, "")}`]);
    }
    const m = c.motion;
    if (m.state !== "ok") out.push(["muted", m.text]);
    else {
      out.push(["", `动作测量（程序只量头、躯干、脚的位置和节奏）：查了 ${m.checked} 组，${m.passed.length} 组没量出问题` + (m.flagged.length ? `，${m.flagged.length} 组有疑点（${m.flagged.slice(0, 4).join("、")}${m.flagged.length > 4 ? "…" : ""}）` : "")
        + (m.no_data.length ? `，${m.no_data.length} 组缺数据（不算通过）` : "") + "。"]);
      if (m.stale.length) out.push(["warn", `${m.stale.length} 组在测量后画面又改过，要重新测：${m.stale.slice(0, 4).join("、")}${m.stale.length > 4 ? "…" : ""}。`]);
    }
    const g = c.grip;
    if (g.state !== "ok") out.push(["muted", g.text]);
    else {
      for (const r of g.reports.slice(0, 4)) {
        if (r.broken) { out.push(["warn", `握点（${r.weapon}）：报告读不出来。`]); continue; }
        out.push([r.flagged || r.missing ? "warn" : "", `握点（${r.weapon === "all" ? "全部装备" : weaponOptions().find(o => o.id === r.weapon)?.label || r.weapon}）：查了 ${r.frames ?? "?"} 帧，${r.flagged} 处告警` + (r.missing ? `，${r.missing} 帧缺图` : "")
          + (r.manual ? `，${r.manual} 帧要看图确认` : "") + (r.stale ? "（之后画面又改过，要重查）" : "") + "。"]);
      }
      out.push(["muted small", g.note]);
    }
    return out;
  }

  function finishedCard() {
    // After an export: where the files are, in one place. Paths are shown as text to copy; nothing here installs anything.
    const ex = V.info.exported;
    if (!ex || !ex.current) return null;
    const n = (V.info.checks.stage || {}).counts || {};
    const rows = [["补丁 NPK", ex.npk], ["对比 GIF（左原版右新版）", ex.gif], ["预览页", ex.preview], ["安装说明", ex.install], ["文件夹", ex.folder]]
      .filter(([, path]) => path);
    return make("section", {className: "card"}, make("h3", {textContent: "成品已经导出"}),
      make("p", {textContent: `已导出 ${V.info.frames.drawn} 帧` + (n.groups ? `，${n.groups} 组动作里你确认过 ${n.player ?? 0} 组、Agent 看过 ${n.agent ?? 0} 组` : "")
        + "。离线校验通过，进游戏看一眼才算最终确认。"}),
      make("ul", {className: "checks"}, ...rows.map(([label, path]) => make("li", {textContent: `${label}：${path}`}))));
  }

  function renderFull(root) {
    const units = coreUnits();
    const done = finishedCard();
    if (done) root.append(done);
    root.append(make("p", {className: "lead", textContent: units.length ? "全套动作：常用动作会一个接一个自动播放，左边原版，右边新角色。" : "还没有画好的动作。"}));
    if (!units.length) return;
    root.append(make("div", {className: "row"}, weaponPicker()));
    const seq = make("div", {id: "sSeq"});
    const checks = make("section", {className: "card"}, make("h3", {textContent: "Agent 已经做过的检查"}),
      make("ul", {className: "checks"}, ...checkLines().map(([cls, text]) => make("li", {className: cls, textContent: text}))));
    const qs = V.info.questions || [];
    const ask = make("section", {className: "card"}, make("h3", {textContent: "需要你看一眼的"}));
    if (!qs.length) ask.append(make("p", {className: "muted", textContent: "现在没有要你判断的事项。"}));
    else ask.append(make("ul", {className: "checks"}, ...qs.map(q => {
      const li = make("li", {textContent: q.text + " "});
      const go = make("button", {type: "button", textContent: "去看看"});
      go.addEventListener("click", () => {
        if (q.kind === "review") { V.repairAt = Math.max(0, repairItems().findIndex(r => r.issue === q.issue)); show("repair"); return; }
        const at = units.findIndex(u => u.id === q.unit);
        const u = unitById(q.unit);
        if (u && at >= 0) playSequence(units, at, q.frame != null ? u.frames.indexOf(q.frame) : null);
        else if (u) playSequence([u], 0, q.frame != null ? u.frames.indexOf(q.frame) : null);
      });
      if (q.unit || q.kind === "review") li.append(go);
      return li;
    })));
    if (V.info.more_questions) ask.append(make("p", {className: "muted small", textContent: `还有 ${V.info.more_questions} 项，在专业视图里看。`}));
    root.append(make("div", {className: "full"}, seq, make("div", {className: "side"}, ask, checks)),
      actions(["满意，导出补丁", () => decide("full_export", {context: V.seq ? scene(V.seq) : undefined}), true],
              ["这里需要修改", () => openMark("full_change")],
              ["查看全部动作", () => V.onPro?.()]));
    playSequence(units);
  }

  function repairItems() {
    const byIssue = new Map((V.info.repairs || []).filter(r => r.issue != null).map(r => [r.issue, r]));
    const items = (V.info.fixed_issues || []).map(i => ({...i, repair: byIssue.get(i.issue) || null}));
    for (const r of V.info.repairs || []) {
      if (!items.some(i => i.issue === r.issue && r.issue != null)) {
        const slots = r.manifest.slots || r.manifest.frames || [];
        items.push({issue: r.issue, unit: r.manifest.unit || r.manifest.action, frames: slots, marks: [], note: r.manifest.note || "", repair: r, candidateOnly: true});
      }
    }
    return items;
  }

  function figure(title, child) { return make("figure", {className: "rfig"}, make("figcaption", {textContent: title}), child); }

  function renderRepair(root) {
    const items = repairItems();
    if (!items.length) { root.append(make("p", {className: "lead", textContent: "没有等你复核的修改。"})); return; }
    V.repairAt = Math.min(V.repairAt, items.length - 1);
    const it = items[V.repairAt], u = unitById(it.unit);
    const nav = make("div", {className: "row"});
    if (items.length > 1) {
      for (const [text, d] of [["上一处", -1], ["下一处", 1]]) {
        const b = make("button", {type: "button", textContent: text});
        b.addEventListener("click", () => { V.repairAt = (V.repairAt + d + items.length) % items.length; show("repair"); });
        nav.append(b);
      }
    }
    nav.append(make("span", {className: "muted", textContent: `第 ${V.repairAt + 1}/${items.length} 处` + (it.issue != null ? ` · 问题单第 ${it.issue} 号` : "")}));
    root.append(make("p", {className: "lead", textContent: `${u ? u.label : it.unit || "这一处"}：看看这次改得怎么样。` + (it.note ? `你当时说：“${it.note}”` : "")}), nav);
    if (it.fixed_note) root.append(make("p", {className: "note", textContent: `Agent 说：${it.fixed_note}`}));
    const slot = it.marks?.[0]?.frame ?? it.frames?.[0];
    const k = u && slot != null ? Math.max(0, u.frames.indexOf(slot)) : 0;
    if (it.context?.weapon && weaponOptions().some(o => o.id === it.context.weapon)) V.weapon = it.context.weapon;
    const figs = [], files = it.repair?.files || {};
    const img = rel => make("img", {src: `/api/p/${encodeURIComponent(V.pid)}/repair-file?` + new URLSearchParams({path: rel}), alt: rel, loading: "lazy"});
    if (files.before?.length) figs.push(figure("修改前", make("div", {className: "imgs"}, ...files.before.slice(0, 3).map(img))));
    if (files.after?.length) figs.push(figure("修改后（候选）", make("div", {className: "imgs"}, ...files.after.slice(0, 3).map(img))));
    else if (u && !it.candidateOnly) {
      const z = fit(u, 280, 300), c = make("canvas", {width: Math.round((u.box[2] - u.box[0]) * z), height: Math.round((u.box[3] - u.box[1]) * z)});
      paint(c, u, "new", k, null, () => { for (const m of it.marks || []) if (m.frame === slot) ring(c, m, u.box, "#f2c46d", false); });
      figs.push(figure(`修改后（现在的${frameText(slot)}）`, c));
    }
    if (u) {
      const around = [-2, -1, 0, 1, 2].map(d => (k + d + u.frames.length) % u.frames.length).filter((v, i, all) => all.indexOf(v) === i);
      const row = makeRow(u, {maxH: 260, maxW: 260, label: false, frames: around});
      V.rows.push(row);
      figs.push(figure("相邻动作循环", row.el));
    } else if (files.loop?.length) figs.push(figure("相邻动作循环", img(files.loop[0])));
    const region = it.repair?.manifest?.region || it.repair?.manifest?.box;
    const marks = (it.marks || []).filter(m => m.frame === slot);
    if (files.region?.length) figs.push(figure("修改区域", make("div", {className: "imgs"}, ...files.region.slice(0, 2).map(img))));
    else if (u && (marks.length || (Array.isArray(region) && region.length === 4))) {
      const r = Array.isArray(region) && region.length === 4 ? region
        : [Math.min(...marks.map(m => m.x)) - 28, Math.min(...marks.map(m => m.y)) - 28, Math.max(...marks.map(m => m.x)) + 28, Math.max(...marks.map(m => m.y)) + 28];
      const z = fit(u, 240, 240, r), c = make("canvas", {width: Math.round((r[2] - r[0]) * z), height: Math.round((r[3] - r[1]) * z)});
      paint(c, u, "new", k, r, () => { for (const m of marks) ring(c, m, r, "#f2c46d", false); });
      figs.push(figure("修改区域（放大）", c));
    }
    root.append(make("div", {className: "rgrid"}, ...figs));
    const base = {issue: it.issue ?? undefined, repair: it.repair?.id, asset: u ? character().id : undefined, unit: u ? u.id : undefined,
                  frame: u && slot != null && u.frames.includes(slot) ? slot : undefined,
                  context: u ? scene({u, k, z: 1}, {frame: slot ?? u.frames[0]}) : undefined};
    root.append(actions(["这次可以了", () => decide("repair_accept", base), true],
                        ["还是上一个好", () => decide("repair_previous", base)],
                        ["继续调整", () => openMore(base)]));
  }

  function openMore(base) {
    stopAll();
    V.mark = null;
    byId("sMark").hidden = false;
    byId("sMarkTitle").textContent = "还要怎么调？";
    byId("sMarkWhere").textContent = "写一句就行，比如“手再往下一点”。不写也可以。";
    byId("sMarkNote").value = "";
    byId("sMarkSubmit").onclick = async () => { await decide("repair_more", {...base, note: byId("sMarkNote").value.trim()}); closeMark(); };
  }

  function show(stage) {
    V.stage = stage;
    V.rows = []; V.seq = null; V.mark = null;
    byId("sMark").hidden = true;
    byId("sMarkTitle").textContent = "哪里不对？";
    byId("sMarkSubmit").onclick = submitMark;
    const tabs = byId("sStages");
    tabs.replaceChildren(...STAGES.map(([id, text]) => {
      const b = make("button", {type: "button", role: "tab", textContent: text + (id === V.info.stage ? " · 当前" : "")});
      b.setAttribute("aria-selected", String(id === stage));
      b.addEventListener("click", () => show(id));
      return b;
    }));
    const root = byId("sBody");
    root.replaceChildren();
    if (stage === "pilot") renderPilot(root);
    else if (stage === "full") renderFull(root);
    else renderRepair(root);
  }

  async function open({pid, data, onPro, stage}) {
    V.pid = pid; V.data = data; V.onPro = onPro; V.images.clear();
    if (!character()) throw new Error("这个项目没有人物动作");
    V.info = await call(`/api/p/${encodeURIComponent(pid)}/player`);
    if (V.weapon === null || ![...weaponOptions().map(o => o.id), "0", "1"].includes(V.weapon)) {
      V.weapon = character().weapon ? (character().weapon_default || weaponOptions()[0]?.id || "1") : "0";
    }
    byId("sTitle").textContent = V.info.title;
    byId("sLead").textContent = `现在是${V.info.stage_text}阶段` + (V.info.frames.total ? `，已画 ${V.info.frames.drawn}/${V.info.frames.total} 帧` : "") +
      (V.info.issues.open ? `，${V.info.issues.open} 个问题等 Agent 修` : "") + "。";
    showDecisions(null);
    show(STAGES.some(([id]) => id === stage) ? stage : V.info.stage);
    clearInterval(V.timer);
    V.timer = setInterval(tick, 20);
  }

  function close() { clearInterval(V.timer); V.timer = null; V.rows = []; }

  byId("sMarkCancel").addEventListener("click", closeMark);
  byId("sMarkSubmit").onclick = submitMark;
  window.SimpleView = {open, close, get stage() { return V.stage; }};
})();
