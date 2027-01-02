"use strict";
// Run: node validation/test_ani_player.cjs
const assert = require("node:assert/strict");
const A = require("../scripts/workbench/static/ani_player.js");
let checks = 0;
function check(name, run) { run(); checks++; console.log(`PASS ${name}`); }
const normalized = (frames, extra = {}) => A.normalizeAnimation({id: "test", frames, rotationUnit: "radians", ...extra});
const frame = (delayMs, extra = {}) => ({imagePath: "sprite/test.img", imageIndex: 7, delayMs, ...extra});

check("variable DELAY uses exact half-open boundaries", () => {
  const t = normalized([frame(30), frame(120), frame(50)]).timeline;
  assert.equal(t.durationMs, 200);
  for (const [time, index] of [[0, 0], [29.999, 0], [30, 1], [149.999, 1], [150, 2], [200, 2]])
    assert.equal(A.frameAt(t, time).index, index);
  assert.equal(A.frameAt(t, 200).ended, true);
});

check("repeated IMG indices retain independent ANI steps", () => {
  const animation = normalized([frame(10), frame(20), frame(30)]);
  assert.equal(A.frameAt(animation.timeline, 15).index, 1);
  assert.equal(A.seekFrame(animation.timeline, 2).timeMs, 30);
  assert.equal(A.stepFrame(animation.timeline, 1, 1).index, 2);
  assert.equal(animation.frames[0].imageIndex, animation.frames[2].imageIndex);
});

check("zero DELAY stays instantaneous but manually selectable", () => {
  const t = normalized([frame(0), frame(20), frame(0), frame(40), frame(0)]).timeline;
  assert.equal(t.durationMs, 60);
  assert.equal(A.frameAt(t, 0).index, 1);
  assert.equal(A.frameAt(t, 20).index, 3);
  assert.equal(A.frameAt(t, 60).index, 4);
  assert.deepEqual(A.seekFrame(t, 2), {index: 2, timeMs: 20});
});

check("all-zero ANI cannot auto-play and can be stepped", () => {
  const t = normalized([frame(0), frame(0), frame(0)]).timeline;
  assert.equal(t.playable, false);
  assert.equal(A.frameAt(t, 10000, true).index, 0);
  assert.equal(A.stepFrame(t, 0, 1).index, 1);
  assert.equal(A.stepFrame(t, 2, 1).index, 2);
});

check("loop range repeats only the declared inclusive frame interval", () => {
  const t = normalized([frame(10), frame(20), frame(30), frame(40)], {loopRange: {startFrame: 1, endFrame: 2}}).timeline;
  assert.equal(A.frameAt(t, 5, true).index, 0);
  assert.equal(A.frameAt(t, 60, true).index, 1);
  assert.equal(A.frameAt(t, 80, true).index, 2);
  assert.equal(A.frameAt(t, 110, true).index, 1);
  assert.equal(A.frameAt(t, 100, false).index, 3);
  assert.equal(A.frameAt(t, 100, false).ended, true);
});

check("catalog loopStart/loopEnd markers are used without treating repeat raw as an index", () => {
  const t = normalized([frame(10), frame(20), frame(30), frame(40)], {loopStart: 1, loopEnd: 2, loopRepeatRaw: 999}).timeline;
  assert.equal(t.startFrame, 1); assert.equal(t.endFrame, 2);
  assert.equal(A.frameAt(t, 60, true).index, 1);
});

check("invalid or absent DELAY never invents 100ms", () => {
  const animation = normalized([frame(undefined), frame(-4), frame(null), frame(0)]);
  assert.equal(animation.timeline.durationMs, 0);
  assert.equal(animation.issues.length, 3);
  assert.equal(animation.frames[2].delayMissing, true);
  assert.equal(animation.frames[2].rawDelayMs, null);
  assert.equal(animation.frames[3].delayMissing, false);
});

check("RGBA multiplies each color channel and alpha", () => {
  assert.deepEqual([...A.tintPixels(new Uint8ClampedArray([200, 100, 60, 240, 255, 0, 40, 128]), [128, 255, 0, 128])],
    [100, 100, 0, 120, 128, 0, 0, 64]);
});

check("known additive and other blends map explicitly, unknown remains warned", () => {
  assert.equal(A.blendInfo("LINEARDODGE").operation, "lighter");
  assert.equal(A.blendInfo("MULTIPLY").operation, "multiply");
  assert.equal(A.blendInfo("color-dodge").operation, "color-dodge");
  assert.equal(A.blendInfo("future-effect").supported, false);
  assert.ok(normalized([frame(20, {blend: "future-effect"})]).issues.some(s => s.includes("future-effect")));
});

check("IMAGE POS plus IMG offset transforms around one world anchor", () => {
  const f = normalized([frame(20, {x: 100, y: 200, scaleX: 2, scaleY: 3, flipX: true, rotation: Math.PI / 2})]).frames[0];
  const p = A.point(f, {x: 10, y: 20}, 5, 7);
  assert.ok(Math.abs(p[0] + 681) < 1e-9);
  assert.ok(Math.abs(p[1] + 230) < 1e-9);
  const b = A.frameBounds(f, {x: 10, y: 20, width: 5, height: 7});
  assert.ok(Math.abs(b[0] + 681) < 1e-9);
  assert.ok(Math.abs(b[3] + 220) < 1e-9);
});

check("centered effect stays centered through RATE and ROTATE golden transform", () => {
  for (const scale of [.5, 1, 1.5]) for (const rotation of [0, .1, Math.PI / 2, 1.3]) {
    const f = normalized([frame(20, {x: -64, y: -64, scaleX: scale, scaleY: scale, rotation})]).frames[0];
    const center = A.point(f, {x: 0, y: 0}, 64, 64);
    assert.ok(Math.abs(center[0]) < 1e-10 && Math.abs(center[1]) < 1e-10);
  }
  const f = normalized([frame(20, {x: -215, y: -327, scaleX: 2, scaleY: 2, rotation: Math.PI / 2})]).frames[0];
  assert.deepEqual(A.point(f, {x: 0, y: 0}, 215, 327), [0, 0]);
});

check("unverified rotation remains visible in metadata, not guessed", () => {
  const a = normalized([frame(20, {rotation: 90, rotationUnit: "raw-ani"})]);
  assert.equal(a.frames[0].rawRotation, 90);
  assert.equal(a.frames[0].rotationRad, 0);
  assert.ok(a.issues.some(s => s.includes("ROTATE")));
});

check("stable viewport fits the union of both sources and all frames", () => {
  const f = normalized([frame(20)]).frames[0];
  const b = A.unionBounds([A.frameBounds(f, {x: 10, y: 20, width: 500, height: 500, contentBounds: [100, 200, 140, 250]}),
    A.frameBounds({...f, x: 20}, {x: 10, y: 20, width: 500, height: 500, contentBounds: [100, 200, 160, 260]})]);
  assert.deepEqual(b, [110, 220, 190, 280]);
  const v1 = A.viewport(b, 720, 440), v2 = A.viewport(b, 720, 440);
  assert.deepEqual(v1, v2);
});

check("interpolated rotation sweep has fixed bounds containing intermediate corners", () => {
  const a = normalized([frame(100, {x: -64, y: -64, rotation: 0, interpolation: 1}),
    frame(100, {x: -64, y: -64, rotation: Math.PI / 2})]);
  const metadata = {x: 0, y: 0, width: 128, height: 128};
  const bounds = A.interpolationBounds(a.frames[0], a.frames[1], metadata);
  const middle = A.frameBounds(A.sampleAnimation(a, 50).frame, metadata);
  assert.ok(bounds[0] <= middle[0] && bounds[1] <= middle[1] && bounds[2] >= middle[2] && bounds[3] >= middle[3]);
});

check("linear interpolation preserves the current image and samples numeric effects", () => {
  const a = normalized([frame(100, {x: 0, scaleX: 1, rotation: 0, rgba: [0, 100, 255, 0], interpolation: 1}),
    frame(100, {imageIndex: 9, x: 20, scaleX: 3, rotation: 2, rgba: [200, 200, 55, 255]})]);
  const sample = A.sampleAnimation(a, 50);
  assert.equal(sample.frame.imageIndex, 7);
  assert.equal(sample.frame.x, 10);
  assert.equal(sample.frame.scaleX, 2);
  assert.equal(sample.frame.rotationRad, 1);
  assert.deepEqual(sample.frame.rgba, [100, 150, 155, 127.5]);
  assert.equal(A.sampleAnimation(a, 50, false, 0).frame.x, 0);
});

check("interpolated last frame only joins the declared loop when looping", () => {
  const a = normalized([frame(100, {x: 0, interpolation: 1}), frame(100, {x: 20, interpolation: 1})]);
  assert.equal(A.sampleAnimation(a, 150, false).frame.x, 20);
  assert.equal(A.sampleAnimation(a, 150, true).frame.x, 10);
});

check("ALS children have independent clocks and unique instances; remove stops one", () => {
  const a = normalized([frame(50), frame(50), frame(100)], {
    layerAnimations: [{uniqueName: "first", animationId: "child"}, {uniqueName: "second", animationId: "child"}],
    layerEvents: [{type: "add", frame: 0, timeMs: 0, uniqueName: "first", layer: -1},
      {type: "add", frame: 1, timeMs: 50, uniqueName: "second", layer: 1, noneEffect: true, inheritEffects: false},
      {type: "remove", frame: 2, timeMs: 100, uniqueName: "first"}]
  });
  const before = A.activeLayers(a, 75);
  assert.deepEqual(before.map(x => [x.uniqueName, x.elapsedMs, x.layer]), [["first", 75, -1], ["second", 25, 1]]);
  assert.equal(before[1].inheritEffects, false);
  assert.deepEqual(A.activeLayers(a, 125).map(x => x.uniqueName), ["second"]);
});

check("ALS instantaneous parent steps respect manual frame selection", () => {
  const a = normalized([frame(0), frame(0), frame(10)], {layerEvents: [
    {type: "add", frame: 1, timeMs: 0, uniqueName: "late", animationId: "child", layer: 1}]});
  assert.equal(A.activeLayers(a, 0, 0).length, 0);
  assert.equal(A.activeLayers(a, 0, 1).length, 1);
});

check("unverified or out-of-range ALS events never start at accidental time zero", () => {
  const a = normalized([frame(10)], {layerEvents: [
    {type: "add", frame: -1, timeMs: null, uniqueName: "negative", animationId: "child"},
    {type: "add", frame: 0, timeMs: null, supported: false, uniqueName: "unsupported", animationId: "child"},
    {type: "add", frame: 100, timeMs: 0, uniqueName: "outside", animationId: "child"}]});
  assert.equal(A.activeLayers(a, 10).length, 0);
});

check("renderer uses canonical transform and blend without multiplying alpha twice", () => {
  const operations = [], ctx = {};
  for (const name of ["save", "restore", "translate", "scale", "rotate", "drawImage"]) ctx[name] = (...args) => operations.push([name, ...args]);
  const f = normalized([frame(10, {x: 7, y: 8, scaleX: 2, flipY: true, blend: "LINEARDODGE"})]).frames[0];
  A.drawFrame(ctx, "tinted", f, {x: 3, y: 4}, {x: 10, y: 11, scale: 2}, .5);
  assert.equal(ctx.globalAlpha, .5);
  assert.equal(ctx.globalCompositeOperation, "lighter");
  assert.deepEqual(operations.at(-2), ["drawImage", "tinted", 10, 12]);
  assert.ok(operations.some(op => op[0] === "scale" && op[1] === 2 && op[2] === -1));
});

check("tint/image LRU remains bounded by entries and pixel weight", () => {
  const cache = new A.LruCache(2, 10); cache.set("a", 1, 5); cache.set("b", 2, 5);
  assert.equal(cache.get("a"), 1); cache.set("c", 3, 5);
  assert.equal(cache.get("b"), undefined); cache.set("d", 4, 9);
  assert.equal(cache.values.size, 1); assert.equal(cache.weight, 9);
});

check("long browsing cache obeys both bounds and skips oversized animation objects", () => {
  const cache = new A.LruCache(64, 1600, false);
  for (let index = 0; index < 10000; index++) {
    cache.set(index, {id: index}, 30);
    assert.ok(cache.values.size <= 64 && cache.weight <= 1600);
  }
  const current = {id: "large-current", frames: new Array(2000).fill(1)};
  assert.equal(cache.set("large", current, 9999), current);
  assert.equal(cache.has("large"), false);
  assert.equal(current.frames.length, 2000);
  cache.set("replace", "small", 1); cache.set("replace", current, 9999);
  assert.equal(cache.has("replace"), false);
  const errors = new A.LruCache(128, 128);
  for (let index = 0; index < 10000; index++) errors.set(index, "missing PNG");
  assert.equal(errors.values.size, 128);
});

check("phase changes and mismatched deep links select their own ALS context", () => {
  const start = {id: "start-als", mode: "layer-events", parentAnimationId: "start"};
  const loop = {id: "loop-als", mode: "layer-events", parentAnimationId: "loop"};
  assert.equal(A.sceneForAnimation([start, loop], start, "loop"), loop);
  assert.equal(A.sceneForAnimation([start, loop], start, "end"), null);
  assert.equal(A.sceneForAnimation([start, loop], start, "start"), start);
  for (const mode of ["action-list", "phase-set"]) {
    const group = {mode}; assert.equal(A.sceneForAnimation([start, loop], group, "loop"), group);
  }
});
console.log(`${checks} ANI playback checks passed.`);
