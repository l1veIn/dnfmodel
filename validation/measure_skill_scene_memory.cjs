"use strict";
// Read-only scene sampling: production pure player + official/project IMG headers.
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const A = require("../scripts/workbench/static/ani_player.js");
const P = require("../scripts/workbench/static/skill_player.js");
const ROOT = path.resolve(__dirname, "..");
const BASE = process.env.ANI_QA_BASE || "http://127.0.0.1:8801";
const VERSION = process.env.ANI_QA_VERSION || "v02";
if (!["v02", "v03"].includes(VERSION)) throw new Error("Unsupported ANI QA data version");
const OUTPUT = path.join(ROOT, `output/validation/ani_workbench_${VERSION}/image_budget_review.json`);
const OVERLAY = path.join(ROOT, `output/ani_workbench_${VERSION}/skills.json`);
const PATCH = {gunner_at: "claude", swordman_at: "dragon", mage: "whale"};
const BUDGET = 16 * 1024 * 1024, TINT_BUDGET = 8 * 1024 * 1024;
const animationCache = new Map(), geometries = new Map(), errors = [];

function animation(id) {
  if (animationCache.has(id)) return animationCache.get(id);
  if (!/^ani_[0-9a-f]{24}$/.test(id)) throw new Error("Invalid animation id: " + id);
  const candidates = ["v01", VERSION].map(version => path.join(ROOT, `output/ani_workbench_${version}/animations/${id}.json`));
  const file = candidates.find(candidate => fs.existsSync(candidate));
  if (!file) throw new Error("Missing animation: " + id);
  const data = A.normalizeAnimation(JSON.parse(fs.readFileSync(file, "utf8")));
  animationCache.set(id, data); return data;
}

function loadGraph(spec) {
  const graph = new Map();
  function visit(id, chain = []) {
    if (chain.includes(id) || chain.length > 8 || graph.has(id)) return;
    const item = animation(id); graph.set(id, item);
    for (const event of item.layerEvents || []) {
      if (event.type !== "add" || event.supported === false || event.frame < 0 || event.frame >= item.frames.length) continue;
      const child = event.animationId || item.layerAnimations?.find(layer => layer.uniqueName === event.uniqueName)?.animationId;
      if (child) visit(child, [...chain, id]);
    }
  }
  for (const track of spec.tracks || []) visit(track.animationId);
  return graph;
}

function geometryKey(role, source, imagePath) { return JSON.stringify([role, source, imagePath]); }
function query(role, source, frame) {
  return new URLSearchParams({role, path: frame.imagePath, index: frame.imageIndex, source, weapon: "default"}).toString();
}
async function fetchGeometry(key) {
  const [role, source, imagePath] = JSON.parse(key);
  try {
    const response = await fetch(BASE + "/api/ani/geometry?" + new URLSearchParams({role, path: imagePath, source, weapon: "default"}),
      {signal: AbortSignal.timeout(60000)});
    const data = await response.json();
    if (!response.ok || data.ok === false) throw new Error(data.error || JSON.stringify(data.diagnostics) || `HTTP ${response.status}`);
    geometries.set(key, data);
  } catch (error) {
    geometries.set(key, null); errors.push({role, source, path: imagePath, error: error.message});
  }
}
async function pool(items, job, concurrency = 4) {
  let cursor = 0;
  await Promise.all(Array.from({length: Math.min(concurrency, items.length)}, async () => {
    while (cursor < items.length) await job(items[cursor++]);
  }));
}

function sampleTimes(presentation, graph) {
  const duration = presentation.durationMs, times = new Set([0, duration]);
  const add = time => {
    if (Number.isFinite(time) && time >= 0 && time <= duration) {
      times.add(time); if (time > 0) times.add(Math.max(0, time - 0.001));
      if (time < duration) times.add(Math.min(duration, time + 0.001));
    }
  };
  for (const time of presentation.timeline.starts) add(time);
  for (const track of presentation.tracks) {
    add(track.startMs); add(track.endMs);
    // Include nested ALS local frame/event boundaries under each track origin.
    function visit(item, origin, chain = []) {
      if (!item || chain.includes(item.id) || chain.length > 8) return;
      for (const time of item.timeline.starts) add(origin + time);
      for (const event of item.layerEvents || []) {
        if (event.type !== "add" || event.supported === false) continue;
        const local = event.timeMs ?? item.timeline.starts[event.frame];
        add(origin + local);
        const child = graph.get(event.animationId || item.layerAnimations?.find(layer => layer.uniqueName === event.uniqueName)?.animationId);
        visit(child, origin + local, [...chain, item.id]);
      }
    }
    visit(track.animation, track.startMs);
  }
  // The 10ms sweep also covers repeated child clocks and interpolation colors.
  // It is a sample, not proof for any sub-10ms-only state absent from boundaries.
  for (let time = 0; time < duration; time += 10) times.add(time);
  return [...times].sort((a, b) => a - b);
}

function measure(role, layers) {
  const images = new Map(), tinted = new Map(), unavailable = new Set();
  for (const item of layers) for (const source of ["official", PATCH[role]]) {
    const frame = item.sample.frame;
    if (!frame?.imagePath || frame.imageIndex === null || frame.imageIndex === undefined) continue;
    const key = geometryKey(role, source, frame.imagePath), geometry = geometries.get(key);
    const metadata = geometry?.frames?.[Number(frame.imageIndex)];
    if (!metadata) { unavailable.add(`${key}#${frame.imageIndex}`); continue; }
    const width = Number(metadata.width), height = Number(metadata.height), pixels = width * height;
    if (!(pixels > 0)) continue;
    const url = "/api/ani/image?" + query(role, source, frame);
    images.set(url, {url, path: frame.imagePath, index: frame.imageIndex, source, width, height, pixels});
    const color = frame.rgba.map(value => Math.round(value));
    if (!color.every(value => value === 255)) tinted.set(url + "|" + color.join(","), pixels);
  }
  return {pixels: [...images.values()].reduce((sum, value) => sum + value.pixels, 0), count: images.size,
    tintPixels: [...tinted.values()].reduce((sum, value) => sum + value, 0), tintCount: tinted.size,
    unavailable: [...unavailable], layers: layers.length, images: [...images.values()]};
}

function simulateResidency(images) {
  const lru = new A.LruCache(96, BUDGET), passes = [];
  for (let pass = 0; pass < 4; pass++) {
    let misses = 0;
    for (const image of images) if (!lru.get(image.url)) { misses++; lru.set(image.url, image, image.pixels); }
    const resident = images.filter(image => lru.has(image.url)).length;
    passes.push({pass, misses, resident, required: images.length, weight: lru.weight});
  }
  return passes;
}

(async () => {
  const sourceBytes = fs.readFileSync(OVERLAY), overlay = JSON.parse(sourceBytes);
  const skills = overlay.skills.filter(skill => skill.composition);
  const scenes = [], geometryKeys = new Set();
  for (const skill of skills) {
    try {
      const graph = loadGraph(skill.composition), normalized = P.normalize(skill.composition, graph);
      scenes.push({skill, graph, normalized});
      for (const item of graph.values()) for (const frame of item.frames) if (frame.imagePath)
        for (const source of ["official", PATCH[skill.role]]) geometryKeys.add(geometryKey(skill.role, source, frame.imagePath));
    } catch (error) { errors.push({skill: skill.id, error: error.message}); }
  }
  console.log(`Sampling ${scenes.length}/${skills.length} compositions; fetching ${geometryKeys.size} unique geometry headers.`);
  await pool([...geometryKeys], fetchGeometry);
  console.log(`Geometry fetched; ${errors.length} unavailable declarations.`);
  const results = [], plasma = [];
  for (const {skill, graph, normalized} of scenes) {
    let peak = {pixels: 0, count: 0, images: []}, countPeak = 0, tintPeak = 0, tintCountPeak = 0;
    let overBudget = 0, overCount = 0; const unavailable = new Set(), times = sampleTimes(normalized, graph);
    for (const timeMs of times) {
      const measured = measure(skill.role, P.layers(normalized, graph, timeMs));
      if (measured.pixels > peak.pixels) peak = {...measured, timeMs};
      countPeak = Math.max(countPeak, measured.count); tintPeak = Math.max(tintPeak, measured.tintPixels); tintCountPeak = Math.max(tintCountPeak, measured.tintCount);
      if (measured.pixels > BUDGET && measured.count > 1) overBudget++;
      if (measured.count > 96) overCount++;
      measured.unavailable.forEach(value => unavailable.add(value));
      if (skill.skillId === 232 && skill.role === "gunner_at" && [0, 299.999, 300, 399.999, 400, 999.999, 1000, 1559.999, 1560].some(time => Math.abs(time - timeMs) < .00001))
        plasma.push({timeMs, ...measured});
    }
    results.push({id: skill.id, name: skill.name, role: skill.role, rawDurationMs: skill.composition.durationMs,
      durationMs: normalized.durationMs, trackCount: normalized.tracks.length, graphAnimations: graph.size, samples: times.length,
      maximumPixels: peak.pixels, maximumRgbaMiB: peak.pixels * 4 / 1024 ** 2, maximumImageCount: countPeak,
      maximumTintPixels: tintPeak, maximumTintRgbaMiB: tintPeak * 4 / 1024 ** 2, maximumTintCount: tintCountPeak,
      overBudgetSamples: overBudget, overCountSamples: overCount, peak, unavailable: [...unavailable],
      normalizationIssues: normalized.issues, peakResidencyPasses: simulateResidency(peak.images)});
  }
  results.sort((a, b) => b.maximumPixels - a.maximumPixels);
  const report = {createdAt: new Date().toISOString(), baseUrl: BASE, readOnly: true, pngDecoded: false,
    overlaySha256: crypto.createHash("sha256").update(sourceBytes).digest("hex"),
    method: "Production SkillPlayer.layers over normalized default composition: all presentation frame/track boundaries, recursively translated ALS boundaries +/-0.001ms, plus 10ms sweep. Both official and role project, weapon=default. Geometry width*height counts actual PNG canvas area; URL identity matches ani.js. Missing headers excluded and reported, not estimated as zero-success.",
    limitation: "Sampling is not an exhaustive proof for sub-10ms repeated child states absent from enumerated boundaries; unavailable official assets are explicit lower-bound gaps. RGBA estimate excludes browser/PNG/DOM overhead.",
    cache: {imageLimit: 96, imageBudgetPixels: BUDGET, imageBudgetRgbaBytes: BUDGET * 4,
      imageBudgetRgbaMiB: BUDGET * 4 / 1024 ** 2, tintLimit: 96, tintBudgetPixels: TINT_BUDGET, tintBudgetRgbaMiB: TINT_BUDGET * 4 / 1024 ** 2},
    counts: {defaultCompositions: skills.length, sampledCompositions: results.length, geometryRequests: geometryKeys.size,
      geometryFailures: errors.length, sampledTimes: results.reduce((sum, value) => sum + value.samples, 0),
      compositionsWithNoNormalizedTracks: results.filter(scene => !scene.trackCount).length,
      maximumImageCount: Math.max(0, ...results.map(scene => scene.maximumImageCount)),
      maximumTintPixels: Math.max(0, ...results.map(scene => scene.maximumTintPixels)),
      maximumTintCount: Math.max(0, ...results.map(scene => scene.maximumTintCount)),
      overImagePixelBudgetScenes: results.filter(scene => scene.overBudgetSamples).length,
      overImageCountScenes: results.filter(scene => scene.overCountSamples).length},
    sourceHashes: Object.fromEntries(["ani.js", "ani_player.js", "skill_player.js"].map(name => [name,
      crypto.createHash("sha256").update(fs.readFileSync(path.join(ROOT, "scripts/workbench/static", name))).digest("hex")])),
    syntheticCapacityChecks: {
      twoNineMpxImages: simulateResidency([0, 1].map(index => ({url: `synthetic-${index}`, pixels: 9 * 1024 * 1024}))),
      ninetySevenTinyImages: simulateResidency(Array.from({length: 97}, (_, index) => ({url: `synthetic-${index}`, pixels: 1})))
    },
    recommendations: [
      "Current sampled defaults do not exceed either image-cache capacity. Keep this as measured sampling, not a guarantee for arbitrary catalog scenes.",
      "Image/tint weights are pixel counts: 16*1024^2 pixels is 64 MiB RGBA and 8*1024^2 pixels is 32 MiB RGBA, before browser overhead. Rename the budget units or multiply width*height by four when defining bytes, with explicit desired byte limits.",
      "Pin the current frame's required image URL set separately from the warm LRU, releasing pins on frame/selection changes. Gate readiness on that set. Prefetch and history may use the bounded LRU; they must not evict required images during readiness.",
      "If a current set exceeds an intentional hard pixel or image-count limit, expose a diagnostic or explicit budget policy rather than indefinitely retrying. The pure production LRU reproduces permanent incomplete residency for two 9 Mpx images and for 97 tiny images.",
      "Tint cache eviction does not directly gate the clock, but per-frame interpolated tint variants can churn. Consider current-frame tint pinning and retain bounded history."
    ],
    maximum: results[0], plasmaKeyBoundaries: plasma.sort((a, b) => a.timeMs - b.timeMs), scenes: results, errors};
  fs.mkdirSync(path.dirname(OUTPUT), {recursive: true}); fs.writeFileSync(OUTPUT, JSON.stringify(report, null, 2));
  console.log(JSON.stringify({report: OUTPUT, counts: report.counts, maximum: report.maximum && {
    name: report.maximum.name, role: report.maximum.role, pixels: report.maximum.maximumPixels,
    rgbaMiB: report.maximum.maximumRgbaMiB, imageCount: report.maximum.maximumImageCount, timeMs: report.maximum.peak.timeMs},
    overBudget: results.filter(scene => scene.overBudgetSamples || scene.overCountSamples).map(scene => ({id: scene.id, name: scene.name,
      pixels: scene.maximumPixels, count: scene.maximumImageCount}))}, null, 2));
})().catch(error => { console.error(error); process.exitCode = 1; });
