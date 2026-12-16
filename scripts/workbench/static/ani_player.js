/* Pure ANI timing/geometry/color rules. Browser global + CommonJS for Node QA. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.AniPlayer = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  const number = (value, fallback = 0) => Number.isFinite(Number(value)) ? Number(value) : fallback;
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const BLENDS = {
    normal: "source-over", none: "source-over", alpha: "source-over", "source-over": "source-over",
    lineardodge: "lighter", add: "lighter", additive: "lighter", lighter: "lighter",
    multiply: "multiply", screen: "screen", overlay: "overlay", darken: "darken", lighten: "lighten",
    colordodge: "color-dodge", colorburn: "color-burn", difference: "difference", exclusion: "exclusion",
    hardlight: "hard-light", softlight: "soft-light"
  };

  function blendInfo(value) {
    const raw = String(value ?? "normal");
    const key = raw.toLowerCase().replace(/[\s_\-\[\]]/g, "");
    const operation = BLENDS[raw.toLowerCase()] || BLENDS[key];
    return {raw, operation: operation || "source-over", supported: Boolean(operation)};
  }

  function normalizeAnimation(input) {
    const issues = [...(input.issues || [])].map(issue => typeof issue === "string" ? issue : JSON.stringify(issue));
    const frames = (input.frames || []).map((frame, index) => {
      const rawDelay = frame.delayMs === null || frame.delayMs === "" ? NaN : Number(frame.delayMs);
      const delayMs = Number.isFinite(rawDelay) && rawDelay >= 0 ? rawDelay : 0;
      if (!Number.isFinite(rawDelay) || rawDelay < 0) issues.push(`帧 ${index}: DELAY 缺失或无效，保留为 0ms`);
      const rgba = Array.from({length: 4}, (_, channel) => clamp(number(frame.rgba?.[channel], 255), 0, 255));
      const rawRotation = number(frame.rotation);
      const rotationUnit = frame.rotationUnit || input.rotationUnit || "unknown";
      let rotationRad = 0;
      if (["degrees", "degree", "deg"].includes(rotationUnit)) rotationRad = rawRotation * Math.PI / 180;
      else if (["radians", "radian", "rad"].includes(rotationUnit)) rotationRad = rawRotation;
      else if (rawRotation) issues.push(`帧 ${index}: ROTATE 单位 ${rotationUnit} 未核实，旋转未应用`);
      const blend = blendInfo(frame.blend);
      if (!blend.supported) issues.push(`帧 ${index}: 未支持混合 ${blend.raw}，暂以普通透明显示`);
      return {...frame, index, delayMs, delayMissing: !Number.isFinite(rawDelay) || rawDelay < 0, rawDelayMs: frame.delayMs,
        x: number(frame.x), y: number(frame.y),
        scaleX: number(frame.scaleX, 1), scaleY: number(frame.scaleY, 1),
        flipX: Boolean(frame.flipX), flipY: Boolean(frame.flipY), rgba, rawRotation,
        rotationUnit, rotationRad, blendInfo: blend};
    });
    const markers = input.loopStart !== null && input.loopStart !== undefined || input.loopEnd !== null && input.loopEnd !== undefined
      ? {startFrame: input.loopStart ?? 0, endFrame: input.loopEnd ?? frames.length - 1} : null;
    const timeline = makeTimeline(frames, input.loopRange || markers || (typeof input.loop === "object" ? input.loop : null));
    return {...input, frames, timeline, issues: [...new Set(issues)], rotationUnit: input.rotationUnit || "unknown"};
  }

  function makeTimeline(frames, range) {
    let durationMs = 0;
    const starts = [], ends = [];
    for (const frame of frames) {
      starts.push(durationMs);
      durationMs += Math.max(0, number(frame.delayMs));
      ends.push(durationMs);
    }
    let startFrame = clamp(Math.trunc(number(range?.startFrame ?? range?.start, 0)), 0, Math.max(0, frames.length - 1));
    let endFrame = clamp(Math.trunc(number(range?.endFrame ?? range?.end, frames.length - 1)), startFrame, Math.max(0, frames.length - 1));
    const loopStartMs = starts[startFrame] || 0, loopEndMs = ends[endFrame] || 0;
    return {starts, ends, durationMs, frameCount: frames.length, startFrame, endFrame,
      loopStartMs, loopEndMs, loopDurationMs: loopEndMs - loopStartMs, playable: durationMs > 0};
  }

  function resolveTime(timeline, value, looping = false) {
    const raw = Math.max(0, number(value));
    if (!timeline.playable) return {timeMs: 0, ended: true, looped: false};
    const {loopStartMs: start, loopEndMs: end, loopDurationMs: period} = timeline;
    if (looping && period > 0 && raw >= end) {
      return {timeMs: start + ((raw - start) % period), ended: false, looped: true};
    }
    return {timeMs: Math.min(raw, timeline.durationMs), ended: raw >= timeline.durationMs, looped: false};
  }

  function frameAt(timeline, value, looping = false) {
    if (!timeline.frameCount) return {index: -1, timeMs: 0, elapsedMs: 0, ended: true};
    const resolved = resolveTime(timeline, value, looping);
    let index = 0;
    if (timeline.playable) {
      if (resolved.ended) index = timeline.frameCount - 1;
      else {
        // An instantaneous frame remains a manual timeline step, but occupies
        // no interval on the running clock. Never turn 0ms into invented time.
        let low = 0, high = timeline.frameCount;
        while (low < high) {
          const mid = (low + high) >>> 1;
          if (timeline.ends[mid] <= resolved.timeMs) low = mid + 1;
          else high = mid;
        }
        index = Math.min(low, timeline.frameCount - 1);
      }
    }
    return {...resolved, index, elapsedMs: Math.max(0, resolved.timeMs - timeline.starts[index])};
  }

  function seekFrame(timeline, index) {
    const selected = clamp(Math.trunc(number(index)), 0, Math.max(0, timeline.frameCount - 1));
    return {index: timeline.frameCount ? selected : -1, timeMs: timeline.starts[selected] || 0};
  }

  function stepFrame(timeline, index, delta, wrap = false) {
    const count = timeline.frameCount;
    if (!count) return seekFrame(timeline, 0);
    let selected = Math.trunc(number(index)) + Math.trunc(number(delta));
    selected = wrap ? ((selected % count) + count) % count : clamp(selected, 0, count - 1);
    return seekFrame(timeline, selected);
  }

  function sampleAnimation(animation, timeMs, looping = false, manualIndex = null) {
    const state = manualIndex === null ? frameAt(animation.timeline, timeMs, looping)
      : {...seekFrame(animation.timeline, manualIndex), elapsedMs: 0, ended: false};
    if (state.index < 0) return {...state, frame: null};
    const source = animation.frames[state.index];
    const interpolate = source.interpolation ?? animation.interpolation ?? animation.globalFields?.interpolation;
    if (manualIndex !== null || ![true, 1, "1", "linear"].includes(interpolate) || source.delayMs <= 0) return {...state, frame: source};
    let next = state.index + 1;
    if (looping && state.index === animation.timeline.endFrame) next = animation.timeline.startFrame;
    if (next >= animation.frames.length) return {...state, frame: source};
    const target = animation.frames[next], amount = clamp(state.elapsedMs / source.delayMs, 0, 1);
    const frame = {...source};
    for (const key of ["x", "y", "scaleX", "scaleY", "rotationRad"]) frame[key] = source[key] + (target[key] - source[key]) * amount;
    frame.rgba = source.rgba.map((value, i) => value + (target.rgba[i] - value) * amount);
    return {...state, frame, interpolated: true, nextIndex: next, interpolationAmount: amount};
  }

  function activeLayers(animation, timeMs, parentFrame = Infinity) {
    const active = new Map();
    const events = (animation.layerEvents || []).filter(event => event.supported !== false && event.frame >= 0 && event.frame < animation.frames.length).map((event, order) => ({...event, order,
      timeMs: event.timeMs === null || event.timeMs === undefined ? animation.timeline.starts[event.frame] : number(event.timeMs)}))
      .filter(event => Number.isFinite(event.timeMs)).sort((a, b) => a.timeMs - b.timeMs || a.frame - b.frame || a.order - b.order);
    for (const event of events) {
      if (event.timeMs > timeMs || (event.timeMs === timeMs && event.frame > parentFrame)) continue;
      if (event.type === "remove") active.delete(event.uniqueName);
      else if (event.type === "add") {
        const definition = (animation.layerAnimations || []).find(layer => layer.uniqueName === event.uniqueName);
        active.set(event.uniqueName, {...definition, ...event, startMs: event.timeMs,
          animationId: event.animationId || definition?.animationId, elapsedMs: timeMs - event.timeMs});
      }
    }
    return [...active.values()].sort((a, b) => number(a.layer) - number(b.layer) || a.order - b.order);
  }

  function point(frame, metadata, x, y, offset = {x: 0, y: 0}) {
    const sx = frame.scaleX * (frame.flipX ? -1 : 1), sy = frame.scaleY * (frame.flipY ? -1 : 1);
    const px = (frame.x + number(metadata.x) + x) * sx, py = (frame.y + number(metadata.y) + y) * sy;
    const cos = Math.cos(frame.rotationRad), sin = Math.sin(frame.rotationRad);
    return [number(offset.x) + px * cos - py * sin,
      number(offset.y) + px * sin + py * cos];
  }

  function frameBounds(frame, metadata, offset) {
    if (!metadata || metadata.ok === false || !metadata.width || !metadata.height) return null;
    const box = metadata.visibleBounds || metadata.contentBounds || [0, 0, metadata.width, metadata.height];
    const points = [[box[0], box[1]], [box[2], box[1]], [box[0], box[3]], [box[2], box[3]]]
      .map(([x, y]) => point(frame, metadata, x, y, offset));
    return [Math.min(...points.map(p => p[0])), Math.min(...points.map(p => p[1])),
      Math.max(...points.map(p => p[0])), Math.max(...points.map(p => p[1]))];
  }

  function interpolationBounds(frame, next, metadata) {
    if (!metadata || metadata.ok === false || !metadata.width || !metadata.height) return null;
    const box = metadata.visibleBounds || metadata.contentBounds || [0, 0, metadata.width, metadata.height];
    const xs = [frame.x, next.x].flatMap(x => [x + number(metadata.x) + box[0], x + number(metadata.x) + box[2]]);
    const ys = [frame.y, next.y].flatMap(y => [y + number(metadata.y) + box[1], y + number(metadata.y) + box[3]]);
    const sx = [frame.scaleX, next.scaleX].map(scale => scale * (frame.flipX ? -1 : 1));
    const sy = [frame.scaleY, next.scaleY].map(scale => scale * (frame.flipY ? -1 : 1));
    const px = xs.flatMap(x => sx.map(scale => x * scale)), py = ys.flatMap(y => sy.map(scale => y * scale));
    if (frame.rotationRad !== next.rotationRad) {
      // A stable conservative sweep includes every intermediate rotation,
      // including multiple turns, without fitting the current-frame bbox.
      const radius = Math.hypot(Math.max(...px.map(Math.abs)), Math.max(...py.map(Math.abs)));
      return [-radius, -radius, radius, radius];
    }
    const cos = Math.cos(frame.rotationRad), sin = Math.sin(frame.rotationRad);
    const points = px.flatMap(x => py.map(y => [x * cos - y * sin, x * sin + y * cos]));
    return [Math.min(...points.map(p => p[0])), Math.min(...points.map(p => p[1])),
      Math.max(...points.map(p => p[0])), Math.max(...points.map(p => p[1]))];
  }

  function unionBounds(boxes) {
    const valid = boxes.filter(box => box && box.every(Number.isFinite));
    if (!valid.length) return [-100, -100, 100, 100];
    return [Math.min(...valid.map(b => b[0])), Math.min(...valid.map(b => b[1])),
      Math.max(...valid.map(b => b[2])), Math.max(...valid.map(b => b[3]))];
  }

  function viewport(bounds, width, height, zoom = 1, padding = 28) {
    const bw = Math.max(1, bounds[2] - bounds[0]), bh = Math.max(1, bounds[3] - bounds[1]);
    const scale = Math.max(.001, Math.min((width - padding * 2) / bw, (height - padding * 2) / bh) * zoom);
    return {scale, x: width / 2 - (bounds[0] + bounds[2]) / 2 * scale,
      y: height / 2 - (bounds[1] + bounds[3]) / 2 * scale};
  }

  function tintPixels(data, rgba) {
    const result = new Uint8ClampedArray(data.length);
    for (let index = 0; index < data.length; index += 4) {
      for (let channel = 0; channel < 4; channel++) result[index + channel] = Math.round(data[index + channel] * rgba[channel] / 255);
    }
    return result;
  }

  function sceneForAnimation(scenes, selected, animationId) {
    if (selected?.mode === "layer-events" && selected.parentAnimationId !== animationId)
      return scenes.find(scene => scene.mode === "layer-events" && scene.parentAnimationId === animationId) || null;
    return selected;
  }

  function drawFrame(ctx, image, frame, metadata, view, opacity = 1, offset = {x: 0, y: 0}) {
    ctx.save();
    ctx.translate(view.x, view.y); ctx.scale(view.scale, view.scale);
    ctx.translate(number(offset.x), number(offset.y));
    ctx.rotate(frame.rotationRad);
    ctx.scale(frame.scaleX * (frame.flipX ? -1 : 1), frame.scaleY * (frame.flipY ? -1 : 1));
    ctx.globalAlpha = clamp(opacity, 0, 1);
    ctx.globalCompositeOperation = frame.blendInfo.operation;
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(image, frame.x + number(metadata.x), frame.y + number(metadata.y));
    ctx.restore();
  }

  class LruCache {
    constructor(limit = 96, maxWeight = 16 * 1024 * 1024, cacheOversized = true) {
      this.limit = limit; this.maxWeight = maxWeight; this.cacheOversized = cacheOversized; this.weight = 0; this.values = new Map();
    }
    has(key) { return this.values.has(key); }
    get(key) {
      const entry = this.values.get(key);
      if (!entry) return undefined;
      this.values.delete(key); this.values.set(key, entry);
      return entry.value;
    }
    set(key, value, weight = 1) {
      if (this.values.has(key)) { this.weight -= this.values.get(key).weight; this.values.delete(key); }
      if (!this.cacheOversized && weight > this.maxWeight) return value;
      this.values.set(key, {value, weight}); this.weight += weight;
      while (this.values.size > this.limit || (this.weight > this.maxWeight && this.values.size > 1)) {
        const first = this.values.keys().next().value, entry = this.values.get(first);
        this.weight -= entry.weight; this.values.delete(first);
      }
      return value;
    }
    clear() { this.values.clear(); this.weight = 0; }
  }

  return {normalizeAnimation, makeTimeline, resolveTime, frameAt, seekFrame, stepFrame, sampleAnimation, activeLayers,
    blendInfo, point, frameBounds, interpolationBounds, unionBounds, viewport, tintPixels, drawFrame, sceneForAnimation, LruCache, clamp};
});
