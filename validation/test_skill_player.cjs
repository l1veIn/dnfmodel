"use strict";
const assert = require("node:assert/strict");
const A = require("../scripts/workbench/static/ani_player.js");
const P = require("../scripts/workbench/static/skill_player.js");
let checks = 0;
function test(name, run) { run(); checks++; console.log(`PASS ${name}`); }
const ani = (id, delays, extras = {}) => A.normalizeAnimation({id, rotationUnit: "radians", frames: delays.map((delayMs, i) => ({delayMs, imagePath: id + ".img", imageIndex: i})), ...extras});
const actor = ani("actor", [40, 60]), effect = ani("effect", [20, 30]);
const graph = new Map([[actor.id, actor], [effect.id, effect]]);
test("actor and delayed effect use one global clock and independent ANI clocks", () => {
  const p = P.normalize({tracks: [{animationId: "actor", startMs: 0, x: 0, y: 0, z: 0}, {animationId: "effect", startMs: 30, x: 50, y: 5, z: 10}]}, graph);
  assert.equal(p.durationMs, 100);
  assert.deepEqual(P.layers(p, graph, 20).map(x => x.animation.id), ["actor"]);
  const layers = P.layers(p, graph, 55);
  assert.deepEqual(layers.map(x => [x.animation.id, x.sample.index]), [["actor", 1], ["effect", 1]]);
  assert.deepEqual(layers[1].offset, {x: 50, y: -5});
  assert.deepEqual(P.layers(p, graph, 90).map(x => x.animation.id), ["actor"]);
});
test("unknown event time or coordinates never become zero", () => {
  const p = P.normalize({tracks: [{animationId: "effect", startMs: null, x: 0, y: 0, z: 0}, {animationId: "effect", startMs: 0, x: null, y: 0, z: 0}, {animationId: "effect", startMs: 0, endMs: null}]}, graph);
  assert.equal(p.tracks.length, 0); assert.equal(p.issues.length, 3);
});
test("ordered phases join at half-open boundaries and final view retains last instant", () => {
  const p = P.normalize({tracks: [{animationId: "actor", startMs: 0}, {animationId: "effect", startMs: 100}]}, graph);
  assert.deepEqual(P.layers(p, graph, 99).map(x => x.animation.id), ["actor"]);
  assert.deepEqual(P.layers(p, graph, 100).map(x => x.animation.id), ["effect"]);
  assert.deepEqual(P.layers(p, graph, 150).map(x => x.animation.id), ["effect"]);
  assert.deepEqual(P.layers(p, graph, 151, true).map(x => x.animation.id), ["actor"]);
});
test("a bounded repeat keeps its own loop and leaves the next phase on schedule", () => {
  const p = P.normalize({tracks: [{animationId: "effect", startMs: 0, repeat: 3}, {animationId: "actor", startMs: 150}]}, graph);
  assert.equal(p.durationMs, 250);
  assert.equal(P.layers(p, graph, 122)[0].sample.index, 1);
  assert.equal(P.layers(p, graph, 150)[0].animation.id, "actor");
});
test("each presentation track creates distinct ALS instances at its local origin", () => {
  const parent = ani("parent", [50, 50], {layerAnimations: [{uniqueName: "glow", animationId: "effect"}], layerEvents: [{type: "add", frame: 0, timeMs: 0, uniqueName: "glow", layer: -1}]});
  const g = new Map([...graph, [parent.id, parent]]);
  const p = P.normalize({tracks: [{id: "first", animationId: "parent", startMs: 0, x: 10}, {id: "second", animationId: "parent", startMs: 20, x: 90}]}, g);
  const layers = P.layers(p, g, 30);
  assert.deepEqual(layers.map(x => x.instance), ["first/glow", "second/glow", "first", "second"]);
  assert.equal(layers[0].sample.timeMs, 30); assert.equal(layers[1].sample.timeMs, 10);
  assert.deepEqual(layers.map(x => x.offset.x), [10, 90, 10, 90]);
});
test("common bounds include both variants at each translated spawn origin", () => {
  const p = P.normalize({tracks: [{animationId: "actor", startMs: 0, x: -100}, {animationId: "effect", startMs: 0, x: 200, z: 20}]}, graph);
  const b = P.bounds(p, graph, () => [{x: 0, y: 0, width: 10, height: 10}, {x: 0, y: 0, width: 20, height: 15}]);
  assert.deepEqual(b, [-100, -20, 220, 15]);
});
test("invalid and unbounded time ranges remain diagnostic", () => {
  const p = P.normalize({tracks: [{animationId: "actor", startMs: 5, endMs: 4}, {animationId: "effect", startMs: 0, endMs: 900000}]}, graph);
  assert.equal(p.tracks.length, 0); assert.equal(p.issues.length, 2);
});
test("ALS layers are ordered across concurrently drawn presentation tracks", () => {
  const parent = ani("parent", [100], {layerAnimations: [{uniqueName: "front", animationId: "effect"}],
    layerEvents: [{type: "add", frame: 0, timeMs: 0, uniqueName: "front", layer: 10000}]});
  const g = new Map([...graph, [parent.id, parent]]);
  const p = P.normalize({tracks: [{animationId: "parent", startMs: 0}, {animationId: "actor", startMs: 0, layer: 1}]}, g);
  assert.deepEqual(P.layers(p, g, 20).map(x => x.layer), [0, 1, 10000]);
});
test("a held track freezes at its declared end instead of continuing its own ANI", () => {
  const long = ani("long", [100, 100, 100]);
  const g = new Map([...graph, [long.id, long]]);
  const p = P.normalize({durationMs: 350, tracks: [{animationId: "long", startMs: 0, endMs: 150, holdLast: true}]}, g);
  assert.equal(P.layers(p, g, 250)[0].sample.index, 1);
  assert.ok(P.layers(p, g, 250)[0].sample.timeMs < 150);
});
test("a static parent image does not freeze its independent ALS child clock", () => {
  const parent = ani("static-parent", [0], {layerAnimations: [{uniqueName: "child", animationId: "effect"}],
    layerEvents: [{type: "add", frame: 0, timeMs: 0, uniqueName: "child", layer: 1}]});
  const g = new Map([...graph, [parent.id, parent]]);
  const p = P.normalize({tracks: [{animationId: "static-parent", startMs: 0, endMs: 100}]}, g);
  assert.equal(P.layers(p, g, 30).find(layer => layer.animation.id === "effect").sample.index, 1);
});
test("moving tracks interpolate from local time and keep both movement endpoints in view", () => {
  const p = P.normalize({tracks: [{animationId: "effect", startMs: 20, x: 30, z: 5,
    motion: [{atMs: 0, x: -20, y: -60}, {atMs: 40, x: 0, y: 0}]}]}, graph);
  assert.deepEqual(P.layers(p, graph, 40)[0].offset, {x: 20, y: -35});
  assert.deepEqual(P.layers(p, graph, 60)[0].offset, {x: 30, y: -5});
  assert.deepEqual(P.bounds(p, graph, () => [{x: 0, y: 0, width: 10, height: 10}]), [10, -65, 40, 5]);
});
test("Doro stepping includes child-only impact frames and stops at layer removal", () => {
  const parent = ani("hit-parent", [70, 50], {layerEvents: [
    {type: "add", frame: 0, timeMs: 30, uniqueName: "splash", animationId: "effect"},
    {type: "remove", frame: 1, timeMs: 70, uniqueName: "splash"}]});
  const g = new Map([...graph, [parent.id, parent]]);
  const p = P.normalize({comparisonSource: "doro", markers: [{timeMs: 60}],
    tracks: [{animationId: "hit-parent", startMs: 0}]}, g);
  assert.deepEqual(p.timeline.starts, [0, 30, 50, 60, 70]);
  assert.equal(P.layers(p, g, 50).find(layer => layer.animation.id === "effect").sample.index, 1);
  assert.equal(P.layers(p, g, 70).some(layer => layer.animation.id === "effect"), false);
});
test("distinct owner actions keep their own presentation even when sharing an ANI", () => {
  const summon = {ownerPath: "monster/hodor.mob"};
  const first = {id: "throw-a", scenarioDefaults: {objectAction: "attack motion 1"}, sourceEvidence: [{ownerPath: summon.ownerPath}], tracks: [{role: "summon", animationId: "throw"}]};
  const second = {...first, id: "throw-b", scenarioDefaults: {objectAction: "attack motion 6"}};
  assert.equal(P.presentationForAction([first, second], summon, {animationId: "throw", name: "attack motion 6"}), second);
  assert.equal(P.presentationForAction([first, second], summon, {animationId: "throw", name: "unknown action"}), null);
});
console.log(`${checks} skill presentation checks passed.`);
