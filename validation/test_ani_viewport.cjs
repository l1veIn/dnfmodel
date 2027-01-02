"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const A = require("../scripts/workbench/static/ani_player.js");
const P = require("../scripts/workbench/static/skill_player.js");
const V = require("../scripts/workbench/static/ani_viewport.js");
let checks = 0;
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-7, `${a} != ${b}`);
function test(name, job) { job(); checks++; console.log("PASS " + name); }
test("pointer world anchor stays fixed while zooming and both views share world center", () => {
  const c = V.fit([-150, -250, 100, 20], 360, 220), anchor = V.worldAt(c, 360, 220, 53, 47);
  const next = V.zoomAt(c, c.scale * 3.2, 360, 220, 53, 47), after = V.worldAt(next, 360, 220, 53, 47);
  close(anchor.x, after.x); close(anchor.y, after.y);
  const wide = V.view(next, 720, 220), narrow = V.view(next, 360, 220);
  close((360 - wide.x) / wide.scale, (180 - narrow.x) / narrow.scale);
  close(wide.scale, narrow.scale);
});
test("pan uses CSS pixel delta and one-to-one uses an absolute scale", () => {
  const c = V.camera({cx: 5, cy: -3, scale: 2});
  const moved = V.pan(c, 20, -8); assert.deepEqual(moved, {cx: -5, cy: 1, scale: 2, fit: false});
  const one = V.zoomAt(c, 1, 400, 300, 200, 150); assert.equal(one.scale, 1); close(one.cx, 5);
});
test("invalid inputs, empty bounds and extreme wheel deltas remain finite and bounded", () => {
  for (const c of [V.camera({cx: NaN, cy: Infinity, scale: 0}), V.fit([NaN, 2, 3, 4], 0, NaN), V.pan({}, Infinity, NaN)])
    for (const value of Object.values(c)) if (typeof value === "number") assert.ok(Number.isFinite(value));
  assert.equal(V.percent("bad", 2), 2); assert.equal(V.percent("", 2), 2);
  assert.equal(V.percent("0", 2), 2); assert.equal(V.percent("999999"), V.MAX_SCALE);
  assert.equal(V.wheelScale({scale: 64}, -1e9), V.MAX_SCALE);
  assert.equal(V.wheelScale({scale: .02}, 1e9), V.MIN_SCALE);
});
test("percentage fill without focus survives draw and Enter commits 200 percent", () => {
  const listeners = new Map(), input = {value: "59.5", addEventListener: (name, run) => listeners.set(name, run)};
  let current = .595, control;
  control = V.bindPercentInput(input, {readScale: () => current, onScale: value => { current = value; control?.sync(current); }});
  input.value = "200"; listeners.get("input")();
  assert.equal(current, 2); control.sync(current); assert.equal(input.value, "200");
  let prevented = false; listeners.get("keydown")({key: "Enter", preventDefault: () => { prevented = true; }});
  assert.equal(prevented, true); assert.equal(Number(input.value), 200); assert.equal(current, 2);
  control.sync(current); assert.equal(Number(input.value), 200);
});
test("percentage draft is not overwritten during empty intermediate input and blur/change normalize safely", () => {
  const listeners = new Map(), input = {value: "100", addEventListener: (name, run) => listeners.set(name, run)};
  let current = 1;
  const control = V.bindPercentInput(input, {readScale: () => current, onScale: value => { current = value; }});
  listeners.get("focus")(); input.value = ""; listeners.get("input")(); control.sync(current);
  assert.equal(input.value, ""); assert.equal(current, 1);
  listeners.get("blur")(); assert.equal(Number(input.value), 100);
  input.value = "999999"; listeners.get("input")(); listeners.get("change")();
  assert.equal(current, 64); assert.equal(Number(input.value), 6400);
});
const actor = A.normalizeAnimation({id: "actor", path: "actor.ani", sourceId: "pvf", frames: [
  {imagePath: "gg_body%04d.img", imageIndex: 9, delayMs: 40},
  {imagePath: "gg_body%04d.img", imageIndex: 9, delayMs: 0},
  {imagePath: "gg_body%04d.img", imageIndex: 12, delayMs: 60}]}), graph = new Map([["actor", actor]]);
test("repeated IMG and zero-delay ANI steps stay separate with global track times", () => {
  const p = P.normalize({tracks: [{id: "first", role: "actor", animationId: "actor", startMs: 30, endMs: 130},
    {id: "second", role: "actor", animationId: "actor", startMs: 130, endMs: 230}]}, graph);
  const trace = V.buildActorTrace(p, graph, actor).entries;
  assert.equal(trace.length, 6); assert.equal(new Set(trace.map(e => e.key)).size, 6);
  assert.deepEqual(trace.slice(0, 3).map(e => [e.globalTimeMs, e.aniFrameIndex0, e.imgIndex0, e.imgIndex1]), [[30, 0, 9, 10], [70, 1, 9, 10], [70, 2, 12, 13]]);
  assert.equal(V.stepTrace(trace, trace[0].key, 1).aniFrameIndex0, 1);
  assert.equal(V.stepTrace(trace, trace[2].key, 1).trackId, "first");
});
test("explicit selection displays a zero-delay actor step rather than skipping it", () => {
  const p = P.normalize({tracks: [{id: "actor-track", role: "actor", animationId: "actor", startMs: 0, endMs: 100}]}, graph);
  const entry = V.buildActorTrace(p, graph, actor).entries[1];
  assert.equal(P.layers(p, graph, 40)[0].sample.index, 2);
  assert.equal(V.selectedLayers(p, graph, 40, entry)[0].sample.index, 1);
});
test("loop occurrences have distinct keys while nonactor tracks never enter actor trace", () => {
  const p = P.normalize({tracks: [{id: "actor-track", role: "actor", animationId: "actor", startMs: 0, endMs: 300, loop: true},
    {id: "effect", role: "effect", animationId: "actor", startMs: 0, endMs: 100}]}, graph);
  const trace = V.buildActorTrace(p, graph, actor).entries;
  assert.equal(trace.length, 9); assert.equal(trace.filter(e => e.cycle === 2).length, 3);
  assert.ok(trace.every(e => e.trackId === "actor-track"));
  assert.equal(V.currentActors(p, P.layers(p, graph, 20)).length, 1);
});
test("nonzero loop markers repeat only the declared loop range with exact global origins", () => {
  const loop = A.normalizeAnimation({id: "loop", loopStart: 1, loopEnd: 2, frames: [20, 30, 40, 50].map((delayMs, imageIndex) => ({delayMs, imageIndex, imagePath: "gg_body0000.img"}))});
  const g = new Map([[loop.id, loop]]), p = P.normalize({tracks: [{id: "loop-actor", role: "actor", animationId: "loop", startMs: 10, endMs: 240, loop: true}]}, g);
  const trace = V.buildActorTrace(p, g, loop).entries;
  assert.deepEqual(trace.map(e => [e.globalTimeMs, e.aniFrameIndex0, e.cycle]),
    [[10, 0, 0], [30, 1, 0], [60, 2, 0], [100, 1, 1], [130, 2, 1], [170, 1, 2], [200, 2, 2]]);
});
test("zero-delay manual selection gates ALS events by the selected parent step", () => {
  const child = A.normalizeAnimation({id: "child", frames: [{delayMs: 100, imagePath: "effect.img", imageIndex: 0}]});
  const parent = A.normalizeAnimation({id: "parent", frames: [{delayMs: 0, imagePath: "gg_body.img", imageIndex: 1}, {delayMs: 100, imagePath: "gg_body.img", imageIndex: 2}],
    layerEvents: [{type: "add", frame: 1, timeMs: 0, animationId: "child", uniqueName: "light", layer: 1}]});
  const g = new Map([[parent.id, parent], [child.id, child]]), p = P.normalize({tracks: [{id: "actor", role: "actor", animationId: "parent", startMs: 0, endMs: 100}]}, g);
  const first = V.buildActorTrace(p, g, parent).entries[0];
  assert.equal(P.layers(p, g, 0).length, 2);
  const selected = V.selectedLayers(p, g, 0, first);
  assert.equal(selected.length, 1); assert.equal(selected[0].sample.index, 0);
  assert.equal(V.selectedLayers(p, g, 0, V.stepTrace(V.buildActorTrace(p, g, parent).entries, first.key, 1)).length, 2);
});
test("instantaneous actor tracks retain each zero-delay step and loop-end zero steps stay traceable", () => {
  const instant = A.normalizeAnimation({id: "instant", frames: [0, 0].map((delayMs, imageIndex) => ({delayMs, imageIndex, imagePath: "gg_body.img"}))});
  const loop = A.normalizeAnimation({id: "zero-loop-end", loopStart: 0, loopEnd: 1,
    frames: [50, 0, 40].map((delayMs, imageIndex) => ({delayMs, imageIndex, imagePath: "gg_body.img"}))});
  const g = new Map([[instant.id, instant], [loop.id, loop]]);
  const p = P.normalize({tracks: [{id: "instant-track", role: "actor", animationId: instant.id, startMs: 10, endMs: 10},
    {id: "loop-track", role: "actor", animationId: loop.id, startMs: 0, endMs: 150, loop: true}]}, g);
  const trace = V.buildActorTrace(p, g, instant).entries;
  assert.deepEqual(trace.filter(entry => entry.trackId === "instant-track").map(entry => entry.aniFrameIndex0), [0, 1]);
  assert.equal(trace.filter(entry => entry.trackId === "loop-track" && entry.aniFrameIndex0 === 1).length, 2);
  assert.equal(V.selectedLayers(p, g, 10, trace.find(entry => entry.trackId === "instant-track" && entry.aniFrameIndex0 === 1)).find(item => item.instance === "instant-track").sample.index, 1);
});
test("current actor markers include all actor tracks and exclude their effects", () => {
  const p = P.normalize({tracks: [{id: "first", role: "actor", animationId: "actor", startMs: 0, endMs: 100},
    {id: "second", role: "actor", animationId: "actor", startMs: 0, endMs: 100},
    {id: "effect", role: "effect", animationId: "actor", startMs: 0, endMs: 100}]}, graph);
  assert.deepEqual(V.currentActors(p, P.layers(p, graph, 10)).map(item => item.instance), ["first", "second"]);
});
test("ALS skin layers under actor instances get live-only markers without inventing trace occurrences", () => {
  const body = A.normalizeAnimation({id: "shadow", frames: [{delayMs: 100, imagePath: "Character/Swordman/Equipment/Avatar/Skin/sm_body%04d.img", imageIndex: 43}]});
  const spark = A.normalizeAnimation({id: "spark", frames: [{delayMs: 100, imagePath: "Character/Swordman/Effect/Spark.img", imageIndex: 8}]});
  const parent = A.normalizeAnimation({id: "actor-root", frames: [{delayMs: 100, imagePath: "gg_body.img", imageIndex: 1}], layerEvents: [
    {type: "add", frame: 0, timeMs: 0, animationId: "shadow", uniqueName: "afterimage", layer: 1},
    {type: "add", frame: 0, timeMs: 0, animationId: "spark", uniqueName: "spark", layer: 2}]});
  const g = new Map([[parent.id, parent], [body.id, body], [spark.id, spark]]);
  const p = P.normalize({tracks: [{id: "actor", role: "actor", animationId: parent.id, startMs: 0, endMs: 100},
    {id: "unrelated-object", role: "effect", animationId: parent.id, startMs: 0, endMs: 100}]}, g);
  const markers = V.currentActors(p, P.layers(p, g, 30));
  assert.deepEqual(markers.map(item => [item.instance, item.actorLayerKind]), [["actor", "track"], ["actor/afterimage", "als"]]);
  assert.equal(markers[1].sample.frame.imageIndex, 43); assert.equal(markers[1].sample.index, 0);
  assert.equal(markers[1].actorParentTrackId, "actor");
  const trace = V.buildActorTrace(p, g, parent).entries;
  assert.equal(trace.length, 1); assert.ok(trace.every(entry => entry.animationId === parent.id));
  assert.equal(V.currentActors(null, [{animation: spark, instance: "parent", sample: {frame: spark.frames[0]}},
    {animation: body, instance: "parent/skin", sample: {frame: body.frames[0]}}]).length, 0);
});
test("shared object candidates stay material navigation while native MOB and matched presentations stay bound", () => {
  const action = {animationId: "object-ani", name: "waiting motion"}, shared = {kind: "passive-object", ownerPath: "shared.obj"};
  assert.equal(V.actionNavigation([], {tracks: []}, shared, action).kind, "material");
  assert.equal(V.actionNavigation([], null, {kind: "monster", ownerPath: "goblinhodor.mob"}, action).kind, "summon");
  assert.equal(V.actionNavigation([], {tracks: [{role: "effect", animationId: "object-ani", startMs: 300}]}, shared, action).kind, "bound");
  const option = {id: "matched", tracks: [{role: "summon", animationId: "object-ani"}], scenarioDefaults: {objectAction: action.name}};
  const matched = V.actionNavigation([option], {tracks: []}, shared, action);
  assert.equal(matched.kind, "bound"); assert.equal(matched.presentation, option);
});
test("page loads the viewport module before use and every static control id exists", () => {
  const base = path.join(__dirname, "../scripts/workbench/static"), html = fs.readFileSync(path.join(base, "ani.html"), "utf8"), js = fs.readFileSync(path.join(base, "ani.js"), "utf8");
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]);
  assert.equal(ids.length, new Set(ids).size);
  for (const match of js.matchAll(/\$\("([^"]+)"\)/g)) assert.ok(ids.includes(match[1]), "Missing HTML control: " + match[1]);
  assert.ok(html.indexOf('src="/static/ani_viewport.js"') < html.indexOf('src="/static/ani.js"'));
});
function uiHarness() {
  const elements = new Map(), requests = [], revisions = ["B", "C", "C"];
  class Element {
    constructor() { this.value = ""; this.checked = false; this.hidden = false; this.open = false; this.children = []; this.listeners = new Map(); this.classList = {add() {}, remove() {}, toggle() {}}; }
    addEventListener(name, run) { this.listeners.set(name, run); }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    setAttribute(name, value) { this[name] = value; }
    querySelectorAll() { return []; }
    getBoundingClientRect() { return {width: 320, height: 200, left: 0, top: 0}; }
    getContext() { return new Proxy({}, {get: (_, key) => () => {}}); }
  }
  const element = id => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id); };
  element("weapon").checked = true; element("background").value = "dark"; element("overlayOpacity").value = "0.5";
  element("showActorFrames").checked = true; element("deepLink").href = "/ani?role=gunner_at&skill=kept&presentation=branch";
  const document = {visibilityState: "visible", getElementById: element, createElement: () => new Element(), addEventListener() {}};
  const sandbox = {console, document, URL, URLSearchParams, AbortController, DOMException, queueMicrotask,
    performance: {now: () => 100}, setTimeout: () => 1, clearTimeout() {}, setInterval() {}, requestAnimationFrame() {},
    ResizeObserver: class {observe() {}}, Image: class {}, navigator: {},
    history: {replaceState() {}}, location: {href: "http://localhost/ani", search: ""},
    fetch: async input => {
      const url = new URL(input, "http://localhost"); requests.push(url);
      if (url.pathname === "/api/ani/revision") return {ok: true, json: async () => ({role: "gunner_at", source: "claude", revision: revisions.shift() || "C", officialRevision: "official", workspace: {available: true}})};
      if (url.pathname === "/api/ani/catalog") return {ok: true, json: async () => ({ready: true, role: "gunner_at", items: [], total: 0, skills: [], scenes: []})};
      if (url.pathname === "/api/ani/geometry") return {ok: true, json: async () => ({ok: true, count: 50, patched: url.searchParams.get("source") !== "official", frames: Array.from({length: 50}, () => ({x: 0, y: 0, width: 4, height: 5, canvasWidth: 500, canvasHeight: 500, contentBounds: [0, 0, 4, 5]}))})};
      throw new Error("Unexpected request " + url);
    }};
  sandbox.window = {AniPlayer: A, SkillPlayer: P, AniViewport: V, AniBrowser: {init() {}, setData() {}, setSelection() {}}, addEventListener() {}};
  const source = fs.readFileSync(path.join(__dirname, "../scripts/workbench/static/ani.js"), "utf8")
    .replace(/  init\(\);\s*\}\)\(\);\s*$/, "  globalThis.__qa = {S, checkRevision, refreshVisuals};\n})();");
  vm.runInNewContext(source, sandbox);
  const state = sandbox.__qa.S, body = A.normalizeAnimation({id: "kept-actor", path: "actor.ani", frames: [
    {imagePath: "gg_body%04d.img", imageIndex: 43, delayMs: 500}, {imagePath: "gg_body%04d.img", imageIndex: 44, delayMs: 500}]}),
    graph = new Map([[body.id, body]]), composition = P.normalize({id: "kept-branch", tracks: [{id: "actor", role: "actor", animationId: body.id, startMs: 0, endMs: 1000, x: 0, y: 0, z: 0}]}, graph);
  Object.assign(state, {root: {...body, frames: composition.frames, timeline: composition.timeline}, graph, composition,
    compositionSpec: {id: "kept-branch"}, skill: {id: "kept-skill"}, currentId: body.id, prepared: true,
    time: 500, manualIndex: null, playing: true, camera: V.camera({cx: 12, cy: -9, scale: 2}),
    revisionInfo: {role: "gunner_at", source: "claude", revision: "A", officialRevision: "official"}});
  state.trace = V.buildActorTrace(composition, graph, state.root).entries; state.traceSelection = state.trace[1];
  return {state, qa: sandbox.__qa, document, elements, requests, revisions};
}

async function revisionChecks() {
  const initial = {role: "gunner_at", source: "claude", revision: "A", officialRevision: "official"}, prepared = [];
  let reads = 0;
  const result = await V.stableVisualRevision(initial, async info => { prepared.push(info.revision); return new Map([["revision", info.revision]]); },
    async () => ({...initial, revision: ++reads === 1 ? "B" : "B"}));
  assert.deepEqual(prepared, ["A", "B"]); assert.equal(result.snapshot.get("revision"), "B");
  checks++; console.log("PASS changing revisions discard the staged snapshot and prepare the newest version");
  let current = true;
  await assert.rejects(V.stableVisualRevision(initial, async () => { current = false; return "obsolete"; }, async () => initial, () => current), {name: "AbortError"});
  checks++; console.log("PASS obsolete visual generations cannot commit after the selection changes");

  const ui = uiHarness(), s = ui.state, saved = {graph: s.graph, root: s.root, skill: s.skill, composition: s.composition,
    trace: s.trace, traceSelection: s.traceSelection, time: s.time, playing: s.playing, camera: JSON.stringify(s.camera)};
  const first = ui.qa.checkRevision(), second = ui.qa.checkRevision(); assert.equal(first, second);
  await first;
  assert.equal(s.revisionInfo.revision, "C");
  for (const key of ["graph", "root", "skill", "composition", "trace", "traceSelection", "time", "playing"]) assert.equal(s[key], saved[key], key + " changed during visual update");
  assert.equal(JSON.stringify(s.camera), saved.camera);
  const pngs = [...s.metadata.values()].filter(meta => meta.imageUrl).map(meta => new URL(meta.imageUrl, "http://localhost"));
  assert.ok(pngs.length); assert.ok(pngs.every(url => url.searchParams.get("rev") === (url.searchParams.get("source") === "official" ? "official" : "C")));
  assert.ok(ui.requests.filter(url => url.pathname.endsWith("geometry") && url.searchParams.get("source") === "claude").some(url => url.searchParams.get("rev") === "B"));
  assert.equal(s.visualRefreshing, false); assert.match(ui.elements.get("previewSource").textContent, /工作区最新/);
  checks++; console.log("PASS full UI visual refresh is single-flight, commits only stable revision URLs and preserves playback/trace/camera");
  const before = ui.requests.length; ui.document.visibilityState = "hidden"; await ui.qa.checkRevision(); assert.equal(ui.requests.length, before);
  ui.document.visibilityState = "visible";
  await ui.elements.get("reload").listeners.get("click")();
  assert.equal(s.composition, saved.composition); assert.equal(s.skill, saved.skill); assert.equal(s.time, 500); assert.equal(s.traceSelection, saved.traceSelection);
  checks++; console.log("PASS hidden pages do not poll and directory refresh does not reopen the default branch");
}
revisionChecks().then(() => console.log(`${checks} viewport/provenance checks passed.`)).catch(error => { console.error(error); process.exitCode = 1; });
