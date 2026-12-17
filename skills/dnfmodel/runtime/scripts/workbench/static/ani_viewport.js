/* View-only world camera and actor provenance. No ANI coordinates are rewritten. */
(function (root, factory) {
  const api = factory(typeof module === "object" && module.exports ? require("./ani_player.js") : root.AniPlayer,
    typeof module === "object" && module.exports ? require("./skill_player.js") : root.SkillPlayer);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.AniViewport = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (A, P) {
  "use strict";
  const MIN_SCALE = .02, MAX_SCALE = 64, MAX_TRACE = 30000;
  const finite = (value, fallback = 0) => value !== null && value !== "" && Number.isFinite(Number(value)) ? Number(value) : fallback;
  const scale = value => Math.min(MAX_SCALE, Math.max(MIN_SCALE, finite(value, 1)));
  const coordinate = value => Math.min(1e9, Math.max(-1e9, finite(value)));
  function dimensions(width, height) { return [Math.max(1, finite(width, 1)), Math.max(1, finite(height, 1))]; }
  function camera(input = {}) { return {cx: coordinate(input.cx), cy: coordinate(input.cy), scale: scale(input.scale), fit: input.fit === true}; }
  function fit(bounds, width, height, padding = 24) {
    const valid = Array.isArray(bounds) && bounds.length === 4 && bounds.every(Number.isFinite) && bounds[2] >= bounds[0] && bounds[3] >= bounds[1];
    const box = valid ? bounds : [-100, -100, 100, 100], [w, h] = dimensions(width, height);
    const pad = Math.max(0, Math.min(finite(padding, 24), Math.min(w, h) / 3));
    return camera({cx: (box[0] + box[2]) / 2, cy: (box[1] + box[3]) / 2,
      scale: Math.min((w - pad * 2) / Math.max(1, box[2] - box[0]), (h - pad * 2) / Math.max(1, box[3] - box[1])), fit: true});
  }
  function view(state, width, height) {
    const c = camera(state), [w, h] = dimensions(width, height);
    return {scale: c.scale, x: w / 2 - c.cx * c.scale, y: h / 2 - c.cy * c.scale};
  }
  function worldAt(state, width, height, x, y) {
    const v = view(state, width, height);
    return {x: (finite(x) - v.x) / v.scale, y: (finite(y) - v.y) / v.scale};
  }
  function zoomAt(state, nextScale, width, height, x, y) {
    const [w, h] = dimensions(width, height), px = finite(x, w / 2), py = finite(y, h / 2);
    const anchor = worldAt(state, w, h, px, py), s = scale(nextScale);
    return camera({cx: anchor.x - (px - w / 2) / s, cy: anchor.y - (py - h / 2) / s, scale: s});
  }
  function pan(state, dx, dy) {
    const c = camera(state);
    return camera({...c, cx: c.cx - finite(dx) / c.scale, cy: c.cy - finite(dy) / c.scale, fit: false});
  }
  function wheelScale(state, deltaY, deltaMode = 0, pageHeight = 400) {
    const pixels = finite(deltaY) * (deltaMode === 1 ? 16 : deltaMode === 2 ? Math.max(1, finite(pageHeight, 400)) : 1);
    return scale(camera(state).scale * Math.exp(-Math.max(-600, Math.min(600, pixels)) * .0015));
  }
  function percent(value, fallback = 1) {
    const n = typeof value === "string" && !value.trim() ? NaN : Number(value);
    return Number.isFinite(n) && n > 0 ? scale(n / 100) : scale(fallback);
  }
  function bindPercentInput(input, {readScale, onScale}) {
    let editing = false, dirty = false, original = scale(readScale());
    const format = value => Math.round(scale(value) * 1000) / 10;
    function sync(value = readScale()) { if (!editing) input.value = format(value); }
    function begin() { if (!editing) original = scale(readScale()); editing = true; }
    function commit() {
      const next = percent(input.value, readScale());
      editing = false; dirty = false; onScale(next); sync();
    }
    input.addEventListener("focus", begin);
    input.addEventListener("input", () => {
      begin(); dirty = true;
      const value = input.value.trim(), number = Number(value);
      if (value && Number.isFinite(number) && number > 0) onScale(percent(value, readScale()));
    });
    input.addEventListener("change", commit);
    input.addEventListener("blur", () => { if (dirty) commit(); else { editing = false; sync(); } });
    input.addEventListener("keydown", event => {
      if (event.key === "Enter") { event.preventDefault(); commit(); }
      else if (event.key === "Escape") { event.preventDefault(); editing = false; dirty = false; onScale(original); sync(); }
    });
    sync();
    return {sync, commit};
  }
  function actorImage(path) { return typeof path === "string" && /(?:avatar[\\/]skin[\\/]|(?:gg|sm|mg)_body|avatar[\\/].*body)/i.test(path); }

  function buildActorTrace(presentation, graph, root, resourceActor = false) {
    const tracks = presentation ? presentation.tracks.filter(track => track.role === "actor") :
      root && (resourceActor || root.frames.some(frame => actorImage(frame.imagePath))) ?
        [{id: "parent", animationId: root.id, animation: root, startMs: 0, endMs: root.timeline.durationMs, durationMs: root.timeline.durationMs, looping: false}] : [];
    const entries = [], issues = [];
    function add(track, animation, index, local, cycle) {
      if (entries.length >= MAX_TRACE) return;
      const frame = animation.frames[index];
      entries.push({key: [track.id, animation.id, cycle, index, track.startMs + local].join("|"),
        trackId: track.id, animationId: animation.id, aniPath: animation.path, aniFrameIndex0: index,
        imgPath: frame.imagePath ?? null, imgIndex0: frame.imageIndex ?? null,
        imgIndex1: frame.imageIndex === null || frame.imageIndex === undefined ? null : Number(frame.imageIndex) + 1,
        localTimeMs: local, frameStartMs: animation.timeline.starts[index], globalTimeMs: track.startMs + local,
        delayMs: frame.delayMs, rawDelayMs: frame.rawDelayMs ?? (frame.delayMissing ? null : frame.delayMs), delayMissing: frame.delayMissing === true, cycle,
        sourceId: animation.sourceId, sourceEvidence: track.sourceEvidence || [], ordinal: entries.length});
    }
    for (const track of tracks) {
      const animation = track.animation || graph.get(track.animationId);
      if (!animation) continue;
      const t = animation.timeline, duration = Math.max(0, track.durationMs ?? track.endMs - track.startMs);
      for (let index = 0; index < animation.frames.length && entries.length < MAX_TRACE; index++) {
        const local = t.starts[index];
        if (presentation && ((duration === 0 ? local !== 0 : local >= duration)
            || track.looping && t.loopDurationMs > 0 && index > t.endFrame)) continue;
        add(track, animation, index, local, 0);
      }
      if (track.looping && t.loopDurationMs > 0) {
        for (let base = t.loopEndMs, cycle = 1; base < duration && entries.length < MAX_TRACE; base += t.loopDurationMs, cycle++)
          for (let index = t.startFrame; index <= t.endFrame && entries.length < MAX_TRACE; index++) {
            const local = base + t.starts[index] - t.loopStartMs;
            if (local < duration) add(track, animation, index, local, cycle);
          }
      }
    }
    if (entries.length >= MAX_TRACE) issues.push("人物时间步清单达到 30000 项上限，后续未展开。");
    entries.sort((a, b) => a.globalTimeMs - b.globalTimeMs || a.ordinal - b.ordinal);
    return {entries, issues};
  }
  function stepTrace(entries, key, delta) {
    const selected = entries.find(entry => entry.key === key);
    if (!selected) return null;
    const track = entries.filter(entry => entry.trackId === selected.trackId), index = track.findIndex(entry => entry.key === key);
    return track[Math.min(track.length - 1, Math.max(0, index + Math.sign(finite(delta))))] || null;
  }
  function currentActors(presentation, layers, resourceActor = false) {
    const ids = presentation ? presentation.tracks.filter(track => track.role === "actor").map(track => track.id) :
      layers.some(item => item.instance === "parent" && (resourceActor || actorImage(item.sample.frame?.imagePath))) ? ["parent"] : [];
    const parents = [...ids].sort((a, b) => b.length - a.length), result = [];
    for (const item of layers) {
      if (ids.includes(item.instance)) result.push({...item, actorLayerKind: "track", actorParentTrackId: item.instance});
      else if (actorImage(item.sample.frame?.imagePath)) {
        const parent = parents.find(id => item.instance.startsWith(id + "/"));
        if (parent) result.push({...item, actorLayerKind: "als", actorParentTrackId: parent});
      }
    }
    return result;
  }
  function actionNavigation(options, currentPresentation, summon, action) {
    const presentation = P.presentationForAction(options, summon, action);
    const track = currentPresentation?.tracks?.find(item => item.animationId === action.animationId) || null;
    const nativeMonster = summon.kind === "monster" && /\.mob$/i.test(summon.ownerPath || "");
    return {kind: nativeMonster ? "summon" : presentation || track ? "bound" : "material", presentation, track};
  }
  function sameRevision(a, b) {
    return Boolean(a && b && a.role === b.role && a.source === b.source && a.revision === b.revision
      && (a.officialRevision || "official") === (b.officialRevision || "official"));
  }
  async function stableVisualRevision(initial, prepare, recheck, isCurrent = () => true, attempts = 3) {
    const guard = () => { if (!isCurrent()) { const error = new Error("Visual selection changed"); error.name = "AbortError"; throw error; } };
    let info = initial;
    for (let attempt = 0; attempt < attempts; attempt++) {
      guard(); const snapshot = await prepare(info); guard();
      const latest = await recheck(info); guard();
      if (sameRevision(info, latest)) return {snapshot, revisionInfo: latest};
      info = latest;
    }
    throw new Error("工作区仍在保存，将在下次检查时重试。");
  }
  function selectedLayers(presentation, graph, time, selected) {
    const normal = P.layers(presentation, graph, time);
    const track = selected && P.activeTracks(presentation, time).find(track => track.id === selected.trackId && track.animationId === selected.animationId);
    if (!track) return normal;
    function collect(animation, elapsed, looping, layer, instance, chain = [], manual = null) {
      if (!animation || chain.includes(animation.id) || chain.length > 8) return [];
      const sample = A.sampleAnimation(animation, elapsed, looping, manual);
      if (!sample.frame) return [];
      const result = [{animation, sample, layer, instance, offset: track.offset}];
      const eventClock = looping && animation.timeline.playable ? sample.timeMs : Math.max(0, elapsed);
      for (const event of A.activeLayers(animation, eventClock, sample.index))
        result.push(...collect(graph.get(event.animationId), event.elapsedMs, graph.get(event.animationId)?.loop === true,
          layer + Number(event.layer || 0), `${instance}/${event.uniqueName}`, [...chain, animation.id]));
      return result;
    }
    return normal.filter(item => item.instance !== track.id && !item.instance.startsWith(track.id + "/"))
      .concat(collect(track.animation, selected.localTimeMs, track.looping, track.layer, track.id, [], selected.aniFrameIndex0))
      .sort((a, b) => a.layer - b.layer);
  }
  return {MIN_SCALE, MAX_SCALE, camera, fit, view, worldAt, zoomAt, pan, wheelScale, percent, bindPercentInput,
    actorImage, buildActorTrace, stepTrace, currentActors, actionNavigation, sameRevision, stableVisualRevision, selectedLayers};
});
