/* Explicit skill presentations. No source code evaluation or inferred spawn times. */
(function (root, factory) {
  const api = factory(typeof module === "object" && module.exports ? require("./ani_player.js") : root.AniPlayer);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.SkillPlayer = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (A) {
  "use strict";
  const finite = value => value !== null && value !== "" && value !== undefined && Number.isFinite(Number(value));
  const maxDuration = 600000, maxSteps = 30000;

  function motionAt(motion, elapsed) {
    const first = motion[0], last = motion.at(-1);
    if (elapsed <= first.atMs) return first;
    if (elapsed >= last.atMs) return last;
    const next = motion.findIndex(point => point.atMs > elapsed);
    const a = motion[next - 1], b = motion[next], t = (elapsed - a.atMs) / (b.atMs - a.atMs);
    return {x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t};
  }

  function addLayerSteps(animation, graph, start, end, boundaries, chain = []) {
    if (chain.includes(animation.id) || chain.length > 8 || boundaries.size >= maxSteps) return;
    const events = (animation.layerEvents || [])
      .filter(event => event.supported !== false && event.frame >= 0 && event.frame < animation.frames.length)
      .map(event => ({...event, at: event.timeMs ?? animation.timeline.starts[event.frame]}))
      .filter(event => finite(event.at)).sort((a, b) => a.at - b.at || a.frame - b.frame);
    for (const [index, event] of events.entries()) {
      const born = start + Number(event.at);
      if (born >= end || boundaries.size >= maxSteps) break;
      if (event.type !== "add") continue;
      const definition = animation.layerAnimations?.find(layer => layer.uniqueName === event.uniqueName);
      const child = graph.get(event.animationId || definition?.animationId);
      if (!child) continue;
      const replacement = events.slice(index + 1).find(next => next.uniqueName === event.uniqueName);
      const stop = replacement ? Math.min(end, start + Number(replacement.at)) : end;
      for (const local of child.timeline.starts) if (born + local < stop) boundaries.add(born + local);
      if (child.loop && child.timeline.loopDurationMs > 0) {
        const timeline = child.timeline;
        for (let base = born + timeline.loopEndMs; base < stop && boundaries.size < maxSteps; base += timeline.loopDurationMs)
          for (const local of timeline.starts.slice(timeline.startFrame, timeline.endFrame + 1)) {
            if (base + local - timeline.loopStartMs < stop) boundaries.add(base + local - timeline.loopStartMs);
          }
      }
      addLayerSteps(child, graph, born, stop, boundaries, [...chain, animation.id]);
    }
  }

  function normalize(presentation, graph) {
    const issues = [...(presentation.issues || [])];
    const tracks = [];
    for (const [index, input] of (presentation.tracks || []).entries()) {
      const animation = graph.get(input.animationId);
      if (!animation) { issues.push(`组件缺少动画：${input.animationId || index}`); continue; }
      if (!finite(input.startMs) || Number(input.startMs) < 0) {
        issues.push(`组件 ${input.name || index + 1} 的触发时间未确定，未自动加入`); continue;
      }
      if (["x", "y", "z"].some(key => input[key] === null || input[key] !== undefined && !finite(input[key]))) {
        issues.push(`组件 ${input.name || index + 1} 的局部坐标未确定，未自动加入`); continue;
      }
      const startMs = Number(input.startMs);
      if (input.endMs === null && !finite(input.durationMs)) {
        issues.push(`组件 ${input.name || index + 1} 的结束时间未确定，未自动加入`); continue;
      }
      let durationMs = finite(input.endMs) ? Number(input.endMs) - startMs
        : finite(input.durationMs) ? Number(input.durationMs) : animation.timeline.durationMs;
      const repeat = finite(input.repeat) ? Math.max(1, Math.trunc(Number(input.repeat))) : 1;
      if (!finite(input.endMs) && !finite(input.durationMs) && repeat > 1) durationMs *= repeat;
      if (durationMs < 0 || startMs + durationMs > maxDuration) {
        issues.push(`组件 ${input.name || index + 1} 的时间范围无效或超过10分钟`); continue;
      }
      const offset = {x: Number(input.x || 0), y: Number(input.y || 0) - Number(input.z || 0)};
      const motion = input.motion || [];
      if (!Array.isArray(motion) || motion.some((point, i) => !point || ![point.atMs, point.x, point.y].every(Number.isFinite)
          || point.atMs < 0 || point.atMs > durationMs || i > 0 && point.atMs <= motion[i - 1].atMs)) {
        issues.push(`组件 ${input.name || index + 1} 的位移关键帧无效，未自动加入`); continue;
      }
      tracks.push({...input, id: input.id || `track-${index}`, order: index, animation, startMs,
        endMs: startMs + durationMs, durationMs, offset, motion, layer: finite(input.layer) ? Number(input.layer) : 0,
        looping: input.loop === true || repeat > 1, holdLast: input.holdLast === true});
    }
    let durationMs = Math.max(0, ...tracks.map(track => track.endMs));
    if (finite(presentation.durationMs) && Number(presentation.durationMs) >= durationMs
        && Number(presentation.durationMs) <= maxDuration) durationMs = Number(presentation.durationMs);
    else if (finite(presentation.durationMs) && Number(presentation.durationMs) < durationMs)
      issues.push("技能总时长小于已声明组件，保留组件完整时间范围");
    const boundaries = new Set([0, durationMs]);
    for (const marker of presentation.markers || []) if (finite(marker.timeMs)) boundaries.add(Number(marker.timeMs));
    for (const track of tracks) {
      boundaries.add(track.startMs); boundaries.add(track.endMs);
      for (const point of track.motion) boundaries.add(track.startMs + point.atMs);
      const timeline = track.animation.timeline;
      // Only expose declared frame boundaries, including bounded repeated loops.
      for (const local of timeline.starts) if (track.startMs + local < track.endMs) boundaries.add(track.startMs + local);
      if (presentation.comparisonSource === "doro" && !track.looping)
        addLayerSteps(track.animation, graph, track.startMs, track.endMs, boundaries);
      if (track.looping && timeline.loopDurationMs > 0) {
        for (let base = timeline.loopEndMs; base < track.durationMs && boundaries.size < maxSteps; base += timeline.loopDurationMs) {
          for (const local of timeline.starts.slice(timeline.startFrame, timeline.endFrame + 1)) {
            const time = track.startMs + base + local - timeline.loopStartMs;
            if (time < track.endMs) boundaries.add(time);
          }
        }
      }
    }
    let points = [...boundaries].filter(time => finite(time) && time >= 0 && time <= durationMs).sort((a, b) => a - b);
    if (points.length > maxSteps) {
      issues.push("技能时间步过多；时间轴仅保留组件边界，组件仍按自身ANI采样");
      points = [...new Set([0, durationMs, ...tracks.flatMap(track => [track.startMs, track.endMs])])].sort((a, b) => a - b);
    }
    const frames = points.slice(0, -1).map((time, index) => ({index, delayMs: points[index + 1] - time}));
    if (!frames.length && tracks.length) frames.push({index: 0, delayMs: 0});
    const timeline = A.makeTimeline(frames);
    return {...presentation, tracks, durationMs, timeline, frames, issues: [...new Set(issues)]};
  }

  function activeTracks(presentation, timeMs, looping = false) {
    const clock = A.resolveTime(presentation.timeline, timeMs, looping);
    // At the final stop show the last visible instant instead of a blank stage.
    const time = clock.ended && clock.timeMs > 0 ? Math.max(0, clock.timeMs - .000001) : clock.timeMs;
    return presentation.tracks.filter(track => time >= track.startMs &&
      (time < track.endMs || track.holdLast || track.durationMs === 0 && time === track.startMs))
      .map(track => {
        const elapsedMs = Math.max(0, track.holdLast && time >= track.endMs
          ? Math.max(0, track.durationMs - .000001) : time - track.startMs);
        if (!track.motion.length) return {...track, elapsedMs};
        const delta = motionAt(track.motion, elapsedMs);
        return {...track, elapsedMs, offset: {x: track.offset.x + delta.x, y: track.offset.y + delta.y}};
      })
      .sort((a, b) => a.layer - b.layer || a.order - b.order);
  }

  function collectAnimation(animation, graph, time, looping, offset, layer, instance, chain = [], manualIndex = null) {
    if (!animation || chain.includes(animation.id) || chain.length > 8) return [];
    const sample = A.sampleAnimation(animation, time, looping, manualIndex);
    if (!sample.frame) return [];
    const ordered = [{animation, sample, layer, offset, instance}];
    const eventClock = looping && animation.timeline.playable ? sample.timeMs : Math.max(0, time);
    for (const event of A.activeLayers(animation, eventClock, sample.index)) {
      const child = graph.get(event.animationId);
      if (child) ordered.push({child, event, layer: layer + Number(event.layer || 0)});
    }
    ordered.sort((a, b) => a.layer - b.layer);
    return ordered.flatMap(item => item.child ? collectAnimation(item.child, graph, item.event.elapsedMs,
      item.child.loop === true, offset, item.layer, `${instance}/${item.event.uniqueName}`, [...chain, animation.id]) : [item]);
  }

  function layers(presentation, graph, timeMs, looping = false) {
    return activeTracks(presentation, timeMs, looping).flatMap(track =>
      collectAnimation(track.animation, graph, track.elapsedMs, track.looping, track.offset, track.layer, track.id))
      .sort((a, b) => a.layer - b.layer);
  }

  function bounds(presentation, graph, metadata) {
    const boxes = [];
    function visit(animation, track, chain = []) {
      if (!animation || chain.includes(animation.id) || chain.length > 8) return;
      for (const frame of animation.frames) for (const item of metadata(frame)) {
        boxes.push(A.frameBounds(frame, item, track.offset));
        if ([true, 1, "1", "linear"].includes(frame.interpolation ?? animation.interpolation ?? animation.globalFields?.interpolation)) {
          const next = animation.frames[(frame.index + 1) % animation.frames.length];
          const box = A.interpolationBounds(frame, next, item);
          if (box) boxes.push([box[0] + track.offset.x, box[1] + track.offset.y, box[2] + track.offset.x, box[3] + track.offset.y]);
        }
      }
      for (const event of animation.layerEvents || []) if (event.type === "add" && event.supported !== false)
        visit(graph.get(event.animationId || animation.layerAnimations?.find(item => item.uniqueName === event.uniqueName)?.animationId), track, [...chain, animation.id]);
    }
    for (const track of presentation.tracks) {
      if (!track.motion.length) {
        visit(track.animation, track);
        continue;
      }
      const start = boxes.length;
      visit(track.animation, track);
      const x = track.motion.map(point => point.x), y = track.motion.map(point => point.y);
      const deltas = [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)];
      for (let i = start; i < boxes.length; i++) if (boxes[i]) boxes[i] = boxes[i].map((value, axis) => value + deltas[axis]);
    }
    return A.unionBounds(boxes);
  }

  function presentationForAction(options, summon, action) {
    const matches = options.filter(option => option?.tracks?.some(track => track.role === "summon" && track.animationId === action.animationId));
    const named = matches.find(option => option.scenarioDefaults?.objectAction === action.name &&
      (!summon.ownerPath || !option.sourceEvidence?.some(item => item.ownerPath) || option.sourceEvidence.some(item => item.ownerPath === summon.ownerPath)));
    return named || matches.find(option => !option.scenarioDefaults?.objectAction) || null;
  }

  return {normalize, activeTracks, layers, bounds, presentationForAction};
});
