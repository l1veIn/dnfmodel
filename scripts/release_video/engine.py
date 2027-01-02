"""Offline renderer for the release video.

Ports the timing/layer rules of scripts/workbench/static/ani_player.js and
skill_player.js, and reads frames through the read-only workbench backend.
Nothing here writes game resources.
"""
from __future__ import annotations

import io
import math
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "workbench"))
sys.path.insert(0, str(ROOT / "scripts"))
import ani as WB  # noqa: E402

SOURCE = {"gunner_at": "claude", "swordman_at": "dragon", "mage": "whale"}
BODY = {"gunner_at": "character/gunner/atanimation/", "swordman_at": "character/swordman/atanimation/", "mage": "character/mage/animation/"}
ADD = {"lineardodge", "add", "additive", "lighter"}
SCREEN = {"screen"}


def _num(value, fallback=0.0):
    try:
        number = float(value)
        return number if math.isfinite(number) else fallback
    except (TypeError, ValueError):
        return fallback


def _finite(value):
    if value is None or value == "" or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


class Timeline:
    def __init__(self, delays, loop_range=None):
        self.starts, self.ends = [], []
        total = 0.0
        for delay in delays:
            self.starts.append(total)
            total += max(0.0, delay)
            self.ends.append(total)
        self.duration = total
        self.count = len(delays)
        start = loop_range.get("startFrame", loop_range.get("start", 0)) if loop_range else 0
        end = loop_range.get("endFrame", loop_range.get("end", self.count - 1)) if loop_range else self.count - 1
        self.start_frame = int(min(max(_num(start), 0), max(0, self.count - 1)))
        self.end_frame = int(min(max(_num(end, self.count - 1), self.start_frame), max(0, self.count - 1)))
        self.loop_start = self.starts[self.start_frame] if self.count else 0.0
        self.loop_end = self.ends[self.end_frame] if self.count else 0.0
        self.loop_duration = self.loop_end - self.loop_start
        self.playable = total > 0

    def resolve(self, value, looping=False):
        raw = max(0.0, _num(value))
        if not self.playable:
            return 0.0, True
        if looping and self.loop_duration > 0 and raw >= self.loop_end:
            return self.loop_start + ((raw - self.loop_start) % self.loop_duration), False
        return min(raw, self.duration), raw >= self.duration

    def frame_at(self, value, looping=False):
        if not self.count:
            return -1, 0.0, 0.0
        time, ended = self.resolve(value, looping)
        index = 0
        if self.playable:
            if ended:
                index = self.count - 1
            else:
                low, high = 0, self.count
                while low < high:
                    mid = (low + high) >> 1
                    if self.ends[mid] <= time:
                        low = mid + 1
                    else:
                        high = mid
                index = min(low, self.count - 1)
        return index, time, max(0.0, time - self.starts[index])


class Animation:
    def __init__(self, raw):
        self.raw = raw
        self.id = raw.get("id")
        self.path = raw.get("path", "")
        self.role = raw.get("role")
        self.loop = raw.get("loop")
        self.frames = []
        for index, frame in enumerate(raw.get("frames", [])):
            delay = frame.get("delayMs")
            delay = _num(delay, -1) if delay not in (None, "") else -1
            unit = frame.get("rotationUnit") or raw.get("rotationUnit") or "unknown"
            rotation = _num(frame.get("rotation"))
            if unit in ("degrees", "degree", "deg"):
                rad = rotation * math.pi / 180
            elif unit in ("radians", "radian", "rad"):
                rad = rotation
            else:
                rad = 0.0
            rgba = [min(255.0, max(0.0, _num((frame.get("rgba") or [255] * 4)[c] if c < len(frame.get("rgba") or []) else 255, 255))) for c in range(4)]
            blend = str(frame.get("blend") or "normal").lower().replace(" ", "").replace("_", "").replace("-", "")
            self.frames.append(dict(
                index=index, delay=delay if delay >= 0 else 0.0, path=frame.get("imagePath"), image_index=frame.get("imageIndex"),
                x=_num(frame.get("x")), y=_num(frame.get("y")), sx=_num(frame.get("scaleX"), 1), sy=_num(frame.get("scaleY"), 1),
                flip_x=bool(frame.get("flipX")), flip_y=bool(frame.get("flipY")), rgba=rgba, rot=rad, blend=blend,
                interpolation=frame.get("interpolation")))
        markers = None
        if raw.get("loopStart") is not None or raw.get("loopEnd") is not None:
            markers = dict(startFrame=raw.get("loopStart") or 0,
                           endFrame=raw.get("loopEnd") if raw.get("loopEnd") is not None else len(self.frames) - 1)
        loop_range = raw.get("loopRange") or markers or (raw.get("loop") if isinstance(raw.get("loop"), dict) else None)
        self.timeline = Timeline([f["delay"] for f in self.frames], loop_range)
        self.layer_events = raw.get("layerEvents") or []
        self.layer_animations = raw.get("layerAnimations") or []
        self.interpolation = raw.get("interpolation", (raw.get("globalFields") or {}).get("interpolation"))

    def sample(self, time, looping=False):
        index, resolved, elapsed = self.timeline.frame_at(time, looping)
        if index < 0:
            return None, index, resolved
        source = self.frames[index]
        interpolate = source["interpolation"] if source["interpolation"] is not None else self.interpolation
        if interpolate not in (True, 1, "1", "linear") or source["delay"] <= 0:
            return source, index, resolved
        nxt = index + 1
        if looping and index == self.timeline.end_frame:
            nxt = self.timeline.start_frame
        if nxt >= len(self.frames):
            return source, index, resolved
        target, amount = self.frames[nxt], min(1.0, max(0.0, elapsed / source["delay"]))
        frame = dict(source)
        for key in ("x", "y", "sx", "sy", "rot"):
            frame[key] = source[key] + (target[key] - source[key]) * amount
        frame["rgba"] = [a + (b - a) * amount for a, b in zip(source["rgba"], target["rgba"])]
        return frame, index, resolved

    def active_layers(self, time, parent_frame):
        active = {}
        events = []
        for order, event in enumerate(e for e in self.layer_events
                                      if e.get("supported") is not False and 0 <= int(_num(e.get("frame"), -1)) < len(self.frames)):
            at = event.get("timeMs")
            at = self.timeline.starts[int(event["frame"])] if at is None else _num(at)
            events.append((at, int(event["frame"]), order, event))
        events.sort(key=lambda item: item[:3])
        for at, frame, order, event in events:
            if at > time or (at == time and frame > parent_frame):
                continue
            name = event.get("uniqueName")
            if event.get("type") == "remove":
                active.pop(name, None)
            elif event.get("type") == "add":
                definition = next((l for l in self.layer_animations if l.get("uniqueName") == name), {}) or {}
                merged = {**definition, **event}
                merged["animationId"] = event.get("animationId") or definition.get("animationId")
                merged["elapsed"] = time - at
                merged["order"] = order
                active[name] = merged
        return sorted(active.values(), key=lambda e: (_num(e.get("layer")), e["order"]))


_animations = {}


def animation(id):
    if id not in _animations:
        _animations[id] = Animation(WB.animation(id))
    return _animations[id]


def load_graph(root, graph=None, depth=0):
    graph = {} if graph is None else graph
    if root.id in graph or depth > 8:
        return graph
    graph[root.id] = root
    for event in root.layer_events:
        if event.get("type") != "add" or event.get("supported") is False:
            continue
        child = event.get("animationId") or next((l.get("animationId") for l in root.layer_animations
                                                  if l.get("uniqueName") == event.get("uniqueName")), None)
        if child and child not in graph:
            try:
                load_graph(animation(child), graph, depth + 1)
            except ValueError:
                pass
    return graph


def collect(anim, graph, time, looping, offset, layer, chain=()):
    """Draw list for one animation and its ALS children: [(layer, anim, frame, offset)]."""
    if anim is None or anim.id in chain or len(chain) > 8:
        return []
    frame, index, resolved = anim.sample(time, looping)
    if frame is None:
        return []
    ordered = [(layer, 0, None, (anim, frame, offset))]
    clock = resolved if looping and anim.timeline.playable else max(0.0, time)
    for n, event in enumerate(anim.active_layers(clock, index)):
        child = graph.get(event.get("animationId"))
        if child is not None:
            ordered.append((layer + _num(event.get("layer")), n + 1, (child, event), None))
    ordered.sort(key=lambda item: item[0])
    result = []
    for item_layer, _, child, own in ordered:
        if child:
            result.extend(collect(child[0], graph, child[1]["elapsed"], child[0].loop is True, offset, item_layer, chain + (anim.id,)))
        else:
            result.append((item_layer, *own))
    return result


class Clip:
    """A playable unit: a single ANI or a skill presentation with several tracks."""

    def __init__(self, role, tracks, duration, graph, name="", loop=False):
        self.role, self.tracks, self.duration, self.graph, self.name, self.loop = role, tracks, duration, graph, name, loop

    @classmethod
    def from_animation(cls, role, anim_id, loop=None):
        anim = animation(anim_id)
        graph = load_graph(anim)
        looping = anim.loop is True if loop is None else loop
        track = dict(anim=anim, start=0.0, end=anim.timeline.duration, duration=anim.timeline.duration, offset=(0.0, 0.0),
                     layer=0.0, looping=looping, hold=True, order=0, role="actor")
        return cls(role, [track], anim.timeline.duration, graph, anim.path, looping)

    @classmethod
    def from_presentation(cls, role, presentation):
        graph, tracks = {}, []
        for index, item in enumerate(presentation.get("tracks") or []):
            try:
                anim = animation(item.get("animationId"))
            except ValueError:
                continue
            load_graph(anim, graph)
            if not _finite(item.get("startMs")) or float(item["startMs"]) < 0:
                continue
            if any(item.get(k) is None and k in item for k in ("x", "y", "z")):
                continue
            start = float(item["startMs"])
            if item.get("endMs") is None and "endMs" in item and not _finite(item.get("durationMs")):
                continue
            duration = (float(item["endMs"]) - start if _finite(item.get("endMs")) else
                        float(item["durationMs"]) if _finite(item.get("durationMs")) else anim.timeline.duration)
            repeat = max(1, int(float(item["repeat"]))) if _finite(item.get("repeat")) else 1
            if not _finite(item.get("endMs")) and not _finite(item.get("durationMs")) and repeat > 1:
                duration *= repeat
            if duration < 0:
                continue
            tracks.append(dict(anim=anim, start=start, end=start + duration, duration=duration,
                               offset=(_num(item.get("x")), _num(item.get("y")) - _num(item.get("z"))),
                               layer=_num(item.get("layer")), looping=item.get("loop") is True or repeat > 1,
                               hold=item.get("holdLast") is True, order=index, role=item.get("role"), name=item.get("name")))
        duration = max([0.0] + [t["end"] for t in tracks])
        if _finite(presentation.get("durationMs")) and float(presentation["durationMs"]) >= duration:
            duration = float(presentation["durationMs"])
        return cls(role, tracks, duration, graph, presentation.get("name", ""))

    def layers(self, time):
        if self.loop and self.duration > 0:
            pass  # single looping ANI resolves inside its own timeline
        else:
            time = min(max(0.0, time), max(0.0, self.duration - 1e-6)) if self.duration > 0 else 0.0
        result = []
        for track in self.tracks:
            if not (time >= track["start"] and (time < track["end"] or track["hold"] or track["looping"] and self.loop
                                                or track["duration"] == 0 and time == track["start"])):
                continue
            elapsed = max(0.0, track["duration"] - 1e-6) if track["hold"] and time >= track["end"] and not track["looping"] else time - track["start"]
            for layer, anim, frame, offset in collect(track["anim"], self.graph, elapsed, track["looping"], track["offset"], track["layer"]):
                result.append((layer, track["order"], anim, frame, offset))
        result.sort(key=lambda item: (item[0], item[1]))
        return result


_skills = {}


def skills(role):
    if role not in _skills:
        data = WB.catalog(role, limit=1, include_metadata=True)
        _skills[role] = {s["skillId"]: s for s in data["skills"]}
    return _skills[role]


def skill_clip(role, skill_id, option=None):
    """Default (or the option whose name/id contains `option`) presentation of a registered skill."""
    skill = skills(role)[skill_id]
    presentation = skill.get("composition")
    if option is not None:
        choices = skill.get("presentationOptions") or []
        presentation = choices[option] if isinstance(option, int) else next(
            p for p in choices if option in (p.get("id") or "") or option in (p.get("name") or ""))
    clip = Clip.from_presentation(role, presentation)
    clip.name = skill.get("displayName") or skill.get("name")
    return clip


_actions = {}


def action_clip(role, name, loop=None):
    """A character action ANI by file stem, e.g. 'stay', 'move', 'dash'."""
    if role not in _actions:
        table, offset = {}, 0
        while True:
            data = WB.catalog(role, category="character", offset=offset, limit=120, include_metadata=False)
            for entry in data["items"]:
                stem = entry["path"].rsplit("/", 1)[-1][:-4].lower()
                if entry["path"].lower().startswith(BODY[role]) and "/" not in entry["path"][len(BODY[role]):]:
                    table[stem] = entry["id"]
                else:
                    table.setdefault("~" + entry["path"].lower()[:-4], entry["id"])
            offset += len(data["items"])
            if not data["items"] or offset >= data["total"]:
                break
        _actions[role] = table
    table = _actions[role]
    return Clip.from_animation(role, table.get(name.lower()) or table["~" + name.lower()], loop)


# ---------------------------------------------------------------- sprites

from collections import OrderedDict  # noqa: E402

_sprites = OrderedDict()
_sprite_bytes = 0
SPRITE_BUDGET = 900 * 1024 * 1024


def sprite(role, path, index, source=None, weapon="default"):
    """Premultiplied float RGBA cropped to its visible box, plus its top-left offset."""
    global _sprite_bytes
    key = (role, path, index, source, weapon)
    if key in _sprites:
        _sprites.move_to_end(key)
        return _sprites[key]
    meta, png = WB._render(path, index, source or SOURCE[role], role, weapon)
    if not meta.get("ok") or png is None:
        value = None
    else:
        pixels = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))
        value = _pack(pixels, _num(meta.get("x")), _num(meta.get("y")))
    _sprites[key] = value
    _sprite_bytes += value[0].nbytes if value else 0
    while _sprite_bytes > SPRITE_BUDGET and len(_sprites) > 1:
        _, old = _sprites.popitem(last=False)
        _sprite_bytes -= old[0].nbytes if old else 0
    return value


def _pack(pixels, x=0.0, y=0.0):
    alpha = pixels[..., 3]
    rows, cols = np.nonzero(alpha.any(axis=1))[0], np.nonzero(alpha.any(axis=0))[0]
    if not len(rows):
        return None
    top, left = rows[0], cols[0]
    crop = pixels[top:rows[-1] + 1, left:cols[-1] + 1].astype(np.float32)
    crop[..., :3] *= crop[..., 3:4] / 255.0
    return crop, x + left, y + top


def pack_image(image, x=0.0, y=0.0):
    return _pack(np.asarray(image.convert("RGBA")), x, y)


def blit(canvas, packed, matrix, blend="normal", rgba=(255, 255, 255, 255), opacity=1.0):
    """Composite a packed sprite onto an HxWx3 float canvas. `matrix` is 2x3: sprite pixel -> screen."""
    if packed is None:
        return
    pixels, px, py = packed
    m = np.asarray(matrix, dtype=np.float64)
    m = m @ np.array([[1, 0, px], [0, 1, py], [0, 0, 1]], dtype=np.float64)
    h, w = pixels.shape[:2]
    a, b, c, d = m[0, 0], m[0, 1], m[1, 0], m[1, 1]
    height, width = canvas.shape[:2]
    if abs(b) < 1e-9 and abs(c) < 1e-9 and abs(abs(a) - 1) < 1e-9 and abs(abs(d) - 1) < 1e-9:
        if a < 0:
            pixels = pixels[:, ::-1]
        if d < 0:
            pixels = pixels[::-1]
        x0 = int(round(m[0, 2] - (w if a < 0 else 0)))
        y0 = int(round(m[1, 2] - (h if d < 0 else 0)))
    else:
        corners = np.array([[0, 0, 1], [w, 0, 1], [0, h, 1], [w, h, 1]], dtype=np.float64) @ m.T
        x0, y0 = int(math.floor(corners[:, 0].min())), int(math.floor(corners[:, 1].min()))
        x1, y1 = int(math.ceil(corners[:, 0].max())), int(math.ceil(corners[:, 1].max()))
        x0c, y0c, x1c, y1c = max(x0, 0), max(y0, 0), min(x1, width), min(y1, height)
        if x1c <= x0c or y1c <= y0c:
            return
        local = m.copy()
        local[0, 2] -= x0c
        local[1, 2] -= y0c
        scale = math.sqrt(abs(a * d - b * c))
        pixels = cv2.warpAffine(pixels, local, (x1c - x0c, y1c - y0c),
                                flags=cv2.INTER_NEAREST if scale >= 1 and abs(b) < 1e-9 else cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
        x0, y0 = x0c, y0c
        h, w = pixels.shape[:2]
    sx0, sy0 = max(0, -x0), max(0, -y0)
    sx1, sy1 = min(w, width - x0), min(h, height - y0)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    src = pixels[sy0:sy1, sx0:sx1]
    dst = canvas[y0 + sy0:y0 + sy1, x0 + sx0:x0 + sx1]
    tint = np.array(rgba, dtype=np.float32) / 255.0
    strength = float(tint[3]) * opacity
    rgb = src[..., :3] * (tint[:3] * strength) if (tint != 1).any() or opacity != 1 else src[..., :3]
    alpha = src[..., 3:4] * (strength / 255.0)
    if blend in ADD:
        np.add(dst, rgb, out=dst)
        np.minimum(dst, 255.0, out=dst)
    elif blend in SCREEN:
        dst += rgb * (1.0 - dst / 255.0)
    else:
        dst *= 1.0 - alpha
        dst += rgb


def frame_matrix(frame, offset, origin=(0.0, 0.0), facing=1, scale=1.0):
    """Sprite-pixel -> screen matrix for an ANI frame placed with its world origin at `origin`."""
    cos, sin = math.cos(frame["rot"]), math.sin(frame["rot"])
    sx = frame["sx"] * (-1 if frame["flip_x"] else 1)
    sy = frame["sy"] * (-1 if frame["flip_y"] else 1)
    local = np.array([[cos * sx, -sin * sy, 0], [sin * sx, cos * sy, 0], [0, 0, 1]], dtype=np.float64)
    local = local @ np.array([[1, 0, frame["x"]], [0, 1, frame["y"]], [0, 0, 1]], dtype=np.float64)
    place = np.array([[facing * scale, 0, origin[0] + facing * scale * offset[0]],
                      [0, scale, origin[1] + scale * offset[1]], [0, 0, 1]], dtype=np.float64)
    return (place @ local)[:2]


def draw_clip(canvas, clip, time, origin, facing=1, scale=1.0, opacity=1.0, source=None, weapon="default", tint=None):
    for _, _, anim, frame, offset in clip.layers(time):
        if not frame["path"] or frame["image_index"] is None:
            continue
        packed = sprite(clip.role, frame["path"], int(frame["image_index"]), source, weapon)
        rgba = frame["rgba"] if tint is None else [a * b / 255.0 for a, b in zip(frame["rgba"], tint)]
        blit(canvas, packed, frame_matrix(frame, offset, origin, facing, scale), frame["blend"], rgba, opacity)


def clip_bounds(clip, step=40.0):
    """Union of visible boxes over time, in clip-local world units."""
    boxes, time = [], 0.0
    while time <= max(clip.duration, 1.0):
        for _, _, anim, frame, offset in clip.layers(time):
            if not frame["path"] or frame["image_index"] is None:
                continue
            packed = sprite(clip.role, frame["path"], int(frame["image_index"]))
            if packed is None:
                continue
            m = frame_matrix(frame, offset)
            h, w = packed[0].shape[:2]
            pts = np.array([[packed[1], packed[2], 1], [packed[1] + w, packed[2] + h, 1]]) @ m.T
            boxes.append([pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()])
        time += step
    if not boxes:
        return [-50, -150, 50, 0]
    boxes = np.array(boxes)
    return [boxes[:, 0].min(), boxes[:, 1].min(), boxes[:, 2].max(), boxes[:, 3].max()]
