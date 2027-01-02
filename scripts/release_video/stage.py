"""Scenes, actors, camera and frame output for the release video.

World units are native DNF pixels. A scene is rendered on a low-resolution float canvas
(the camera view) and scaled to 1920x1080 so sprites stay crisp; overlays are drawn at 1080p.
"""
from __future__ import annotations

import bisect
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

import engine as E
import overlay as O

W, H = 1920, 1080
BASE_W, BASE_H = 960, 540  # camera view in world pixels at zoom 1


def lerp(a, b, t):
    return a + (b - a) * t


EASE = {"linear": lambda t: t, "out": O.ease_out, "inout": O.ease_in_out, "in": lambda t: t * t, "back": O.back_out}


class Keys:
    """Piecewise-eased scalar tuple over time."""

    def __init__(self, value):
        self.times, self.values, self.eases = [-1e9], [tuple(value)], ["linear"]

    def set(self, t, value, ease="linear"):
        index = bisect.bisect_right(self.times, t)
        self.times.insert(index, t)
        self.values.insert(index, tuple(value))
        self.eases.insert(index, ease)

    def at(self, t):
        index = bisect.bisect_right(self.times, t) - 1
        if index >= len(self.times) - 1:
            return self.values[-1]
        t0, t1 = self.times[index], self.times[index + 1]
        if t0 < -1e8:
            return self.values[index] if t < t1 else self.values[index + 1]
        amount = EASE[self.eases[index + 1]]((t - t0) / max(1e-9, t1 - t0))
        return tuple(lerp(a, b, amount) for a, b in zip(self.values[index], self.values[index + 1]))


class SpriteClip:
    """Prop animation from pre-rendered frames: same surface as engine.Clip for the stage."""

    def __init__(self, frames, loop=True, name=""):
        # frames: [(packed sprite, delay ms, blend)]; packed carries its own offset from the feet origin
        self.frames, self.loop, self.name = frames, loop, name
        self.starts, total = [], 0.0
        for _, delay, _ in frames:
            self.starts.append(total)
            total += max(1.0, delay)
        self.duration = total

    def draw(self, canvas, time, origin, facing=1, scale=1.0, opacity=1.0, tint=None):
        if not self.frames:
            return
        time = time % self.duration if self.loop else min(time, self.duration - 1e-3)
        packed, _, blend = self.frames[max(0, bisect.bisect_right(self.starts, time) - 1)]
        matrix = np.array([[facing * scale, 0, origin[0]], [0, scale, origin[1]]], dtype=np.float64)
        E.blit(canvas, packed, matrix, blend, tint or (255, 255, 255, 255), opacity)


class RoleClip:
    """engine.Clip with the stage draw surface."""

    def __init__(self, clip, speed=1.0, start=0.0, end=None):
        self.clip, self.speed, self.start = clip, speed, start
        self.loop, self.name = clip.loop, clip.name
        self.duration = ((end if end is not None else clip.duration) - start) / speed

    def draw(self, canvas, time, origin, facing=1, scale=1.0, opacity=1.0, tint=None):
        local = self.start + time * self.speed
        if self.loop and self.clip.duration > 0:
            local = local % self.clip.duration if not self.clip.tracks[0]["looping"] else local
        E.draw_clip(canvas, self.clip, local, origin, facing, scale, opacity, tint=tint)


class Stack:
    """Several clips on one origin drawn back to front (body plus the weapon layers behind / in front of it)."""

    def __init__(self, layers, loop=False, name="", duration=None):
        self.layers, self.loop, self.name = layers, loop, name
        self.duration = duration or max(layer.duration for layer in layers)

    def draw(self, canvas, time, origin, facing=1, scale=1.0, opacity=1.0, tint=None):
        for layer in self.layers:
            layer.draw(canvas, time, origin, facing, scale, opacity, tint)


_clip_cache = {}


def skill(role, skill_id, option=None, speed=1.0, start=0.0, end=None):
    key = (role, skill_id, option)
    if key not in _clip_cache:
        _clip_cache[key] = E.skill_clip(role, skill_id, option)
    return RoleClip(_clip_cache[key], speed, start, end)


def act(role, name, loop=None, speed=1.0, start=0.0, end=None):
    key = (role, name, loop)
    if key not in _clip_cache:
        _clip_cache[key] = E.action_clip(role, name, loop)
    return RoleClip(_clip_cache[key], speed, start, end)


class Actor:
    def __init__(self, idle, x=0.0, y=0.0, facing=1, z=0.0, shadow=True, scale=1.0, name=""):
        self.idle, self.name = idle, name
        self.segments = [(-1e9, idle, None)]  # (start s, clip, then)
        self.pos = Keys((x, y, z))
        self.facing_keys = [(-1e9, facing)]
        self.visible_keys = [(-1e9, True)]
        self.fx = Keys((1.0, scale))  # opacity, scale
        self.shadow = shadow
        self.flash_times = []

    # ---- scripting
    def play(self, t, clip, then="idle"):
        """Play `clip` from t (seconds). When a non-looping clip ends: 'idle', None (hold last frame) or another clip."""
        bisect.insort(self.segments, (t, clip, then), key=lambda s: s[0])
        return t + clip.duration / 1000.0

    def chain(self, t, clips, then="idle"):
        for n, clip in enumerate(clips):
            t = self.play(t, clip, then if n == len(clips) - 1 else None)
        return t

    def move(self, t0, t1, x=None, y=None, z=None, ease="linear"):
        sx, sy, sz = self.pos.at(t0)
        self.pos.set(t0, (sx, sy, sz))
        self.pos.set(t1, (sx if x is None else x, sy if y is None else y, sz if z is None else z), ease)

    def hop(self, t0, duration, height, dx=0.0, steps=8):
        x0, y0, z0 = self.pos.at(t0)
        self.pos.set(t0, (x0, y0, z0))
        for n in range(1, steps + 1):
            p = n / steps
            self.pos.set(t0 + duration * p, (x0 + dx * p, y0, z0 + height * 4 * p * (1 - p)))

    def walk(self, t0, t1, x, y=None, clip=None, face=True):
        x0, y0, _ = self.pos.at(t0)
        if face and x != x0:
            self.face(t0, 1 if x > x0 else -1)
        self.play(t0, clip or self.walk_clip)
        self.move(t0, t1, x=x, y=y)
        self.play(t1, self.idle)

    def face(self, t, direction):
        bisect.insort(self.facing_keys, (t, direction), key=lambda s: s[0])

    def show(self, t, visible=True):
        bisect.insort(self.visible_keys, (t, visible), key=lambda s: s[0])

    def fade(self, t0, t1, a0, a1):
        _, scale = self.fx.at(t0)
        self.fx.set(t0, (a0, scale))
        self.fx.set(t1, (a1, scale))

    def flash(self, t):
        self.flash_times.append(t)

    # ---- sampling
    def _step(self, keys, t):
        return keys[max(0, bisect.bisect_right(keys, t, key=lambda s: s[0]) - 1)][1]

    def state(self, t):
        index = max(0, bisect.bisect_right(self.segments, t, key=lambda s: s[0]) - 1)
        start, clip, then = self.segments[index]
        local = (t - start) * 1000.0 if start > -1e8 else t * 1000.0
        if not clip.loop and local >= clip.duration and then is not None:
            follow = self.idle if then == "idle" else then
            return follow, local - clip.duration
        return clip, local

    def draw(self, canvas, t, view):
        if not self._step(self.visible_keys, t):
            return
        x, y, z = self.pos.at(t)
        opacity, scale = self.fx.at(t)
        facing = self._step(self.facing_keys, t)
        sx, sy = view.project(x, y, 0)
        if self.shadow and opacity > 0.2:
            draw_shadow(canvas, sx, sy, 26 * scale * view.scale * max(0.45, 1 - z / 400.0), view.scale)
        clip, local = self.state(t)
        tint = None
        if any(0 <= t - f < 0.07 for f in self.flash_times):
            tint = (255, 150, 150, 255)
        clip.draw(canvas, local, view.project(x, y, z), facing, scale * view.scale, opacity, tint)

    def depth(self, t):
        return self.pos.at(t)[1]


_shadow_cache = {}


def draw_shadow(canvas, x, y, radius, scale):
    key = int(radius)
    if key < 2:
        return
    if key not in _shadow_cache:
        w, h = key * 2, max(2, int(key * 0.52))
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        d = ((xs - w / 2 + 0.5) / (w / 2)) ** 2 + ((ys - h / 2 + 0.5) / (h / 2)) ** 2
        alpha = np.clip(1 - d, 0, 1) ** 0.6 * 105
        pixels = np.zeros((h, w, 4), np.float32)
        pixels[..., 3] = alpha
        _shadow_cache[key] = (pixels, -w / 2, -h / 2)
    E.blit(canvas, _shadow_cache[key], np.array([[1, 0, x], [0, 1, y]], dtype=np.float64))


class View:
    """Camera: world (x, y, z) -> canvas pixels. `ground` is the canvas-space mapping of map y."""

    def __init__(self, cx, cy, zoom, shake=(0.0, 0.0), pixel=1):
        self.zoom = zoom
        self.width, self.height = int(math.ceil(BASE_W / zoom / 2)) * 2, int(math.ceil(BASE_H / zoom / 2)) * 2
        self.left, self.top = cx - self.width / 2 + shake[0], cy - self.height / 2 + shake[1]
        self.scale = 1.0

    def project(self, x, y, z=0.0):
        return x - self.left, y - z - self.top


class Scene:
    """A stretch of the video on one background. Times inside a scene are scene-local seconds."""

    def __init__(self, background=None, color=(40, 44, 58)):
        self.background, self.color = background, color
        self.actors = []
        self.camera = Keys((BASE_W / 2, BASE_H / 2, 1.0))
        self.shakes = []  # (t, duration, strength)
        self.overlays = []  # (t0, t1, fn(frame, t_local))
        self.world_fx = []  # (t0, t1, fn(canvas, t_local, view)) drawn above actors
        self.back_fx = []  # same, drawn below actors

    def add(self, actor):
        self.actors.append(actor)
        return actor

    def cam(self, t, x=None, y=None, zoom=None, ease="inout"):
        cx, cy, cz = self.camera.at(t)
        self.camera.set(t, (cx if x is None else x, cy if y is None else y, cz if zoom is None else zoom), ease)

    def shake(self, t, duration=0.25, strength=6.0):
        self.shakes.append((t, duration, strength))

    def over(self, t0, t1, fn):
        self.overlays.append((t0, t1, fn))

    def view(self, t):
        cx, cy, zoom = self.camera.at(t)
        dx = dy = 0.0
        for start, duration, strength in self.shakes:
            if start <= t < start + duration:
                fall = 1 - (t - start) / duration
                dx += math.sin(t * 173.0) * strength * fall
                dy += math.cos(t * 131.0) * strength * fall * 0.7
        view = View(cx, cy, zoom, (dx, dy))
        if self.background is not None:
            self.background.clamp(view)
        return view

    def render(self, t):
        view = self.view(t)
        canvas = np.empty((view.height, view.width, 3), np.float32)
        canvas[:] = self.color
        if self.background is not None:
            self.background.draw_back(canvas, view, t)
        for t0, t1, fn in self.back_fx:
            if t0 <= t < t1:
                fn(canvas, t - t0, view)
        items = [(actor.depth(t), n, actor) for n, actor in enumerate(self.actors)]
        if self.background is not None:
            items += [(depth, 1000 + n, thing) for n, (depth, thing) in enumerate(self.background.sorted_objects(view, t))]
        for _, _, thing in sorted(items, key=lambda item: item[:2]):
            thing.draw(canvas, t, view)
        for t0, t1, fn in self.world_fx:
            if t0 <= t < t1:
                fn(canvas, t - t0, view)
        if self.background is not None:
            self.background.draw_front(canvas, view, t)
        frame = np.clip(canvas, 0, 255).astype(np.uint8)
        integer = abs(W / view.width - round(W / view.width)) < 1e-6
        frame = cv2.resize(frame, (W, H), interpolation=cv2.INTER_NEAREST if integer else cv2.INTER_LINEAR)
        for t0, t1, fn in self.overlays:
            if t0 <= t < t1:
                fn(frame, t - t0)
        return frame

    # ---- overlay helpers bound to this scene
    def anchor(self, actor, t, dz=118):
        """1080p pixel position above an actor's head."""
        view = self.view(t)
        x, y, z = actor.pos.at(t)
        px, py = view.project(x, y, z + dz * actor.fx.at(t)[1])
        return px * W / view.width, py * H / view.height

    def say(self, actor, t0, text, hold=1.6, kind="say", size=40, dz=118, side=None):
        """Speech bubble that pops above an actor and follows them."""
        def fn(frame, local, actor=actor):
            px, py = self.anchor(actor, t0 + local, dz)
            tail = side or ("left" if px < W * 0.62 else "right")
            image, tip = O.bubble(text, size, kind, tail, tuple(getattr(actor, "color", (40, 40, 60))))
            grow = O.back_out(local / 0.16) if local < 0.16 else 1.0
            fade = min(1.0, (hold - local) / 0.12)
            if kind == "shout":
                px += math.sin(local * 60) * 3 * max(0.0, 1 - local / 0.4)
            image2 = O.scaled(image, max(0.05, grow))
            x = px - tip[0] * grow
            y = py - tip[1] * grow
            x = min(max(12, x), W - image2.shape[1] - 12)
            y = max(12, y)
            O.paste(frame, image2, x, y, fade)
        self.over(t0, t0 + hold, fn)
        return t0 + hold


class Timeline:
    """Scenes laid end to end on the global clock, with optional global overlays and transitions."""

    def __init__(self, fps=60):
        self.fps = fps
        self.entries = []  # (start, end, scene, scene_t0)
        self.overlays = []  # (t0, t1, fn(frame, local))

    def add(self, scene, start, end, scene_t0=0.0):
        self.entries.append((start, end, scene, scene_t0))

    def over(self, t0, t1, fn):
        self.overlays.append((t0, t1, fn))

    @property
    def duration(self):
        return max(end for _, end, _, _ in self.entries)

    def frame(self, t):
        frame = None
        for start, end, scene, scene_t0 in self.entries:
            if start <= t < end:
                frame = scene.render(t - start + scene_t0)
                break
        if frame is None:
            frame = np.zeros((H, W, 3), np.uint8)
        for t0, t1, fn in self.overlays:
            if t0 <= t < t1:
                fn(frame, t - t0)
        return frame

    def render(self, path, start=0.0, end=None, audio=None, crf=17, preset="medium", every=1):
        import subprocess
        end = self.duration if end is None else end
        fps = self.fps / every
        command = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
        if audio:
            command += ["-ss", f"{start:.4f}", "-i", str(audio)]
        command += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p"]
        if audio:
            command += ["-c:a", "aac", "-b:a", "256k", "-shortest"]
        command += [str(path)]
        process = subprocess.Popen(command, stdin=subprocess.PIPE)
        first, last = int(round(start * self.fps)), int(round(end * self.fps))
        for n in range(first, last, every):
            process.stdin.write(self.frame(n / self.fps).tobytes())
        process.stdin.close()
        process.wait()

    def still(self, t, path, scale=0.5):
        frame = self.frame(t)
        image = Image.fromarray(frame)
        if scale != 1:
            image = image.resize((int(W * scale), int(H * scale)), Image.BILINEAR)
        image.save(path)


# ---------------------------------------------------------------- maps and props

MAPS = E.ROOT / "output/release_video_v01/maps"
PROPS = E.ROOT / "output/release_video_v01/props"


def _load(path):
    return E.pack_image(Image.open(path))


class MapObject:
    def __init__(self, folder, spec):
        self.spec, self.scroll = spec, spec.get("scroll", 1.0) or 1.0
        self.frames, self.starts, total = [], [], 0.0
        for frame in spec["frames"]:
            packed = _load(folder / frame["file"]) if frame.get("file") else None
            self.frames.append((packed, frame["ox"], frame["oy"], frame.get("blend", "normal")))
            self.starts.append(total)
            total += max(1.0, min(frame.get("delay") or 100, 2000))
        self.duration, self.loop = total, spec.get("loop", True)
        self.px, self.py, self.sort_y = spec["px"], spec["py"], spec.get("sort_y", spec["py"])
        self.hidden = False

    def draw(self, canvas, t, view):
        if self.hidden or not self.frames:
            return
        time = (t * 1000.0) % self.duration if self.loop or len(self.frames) > 1 else 0.0
        packed, ox, oy, blend = self.frames[max(0, bisect.bisect_right(self.starts, time) - 1)]
        if packed is None:
            return
        x, y = self.px + ox - view.left * self.scroll, self.py + oy - view.top
        E.blit(canvas, packed, np.array([[1, 0, x], [0, 1, y]], dtype=np.float64), "add" if blend == "add" else "normal")


class Background:
    """A reconstructed DNF map (see maps.py). Actor coordinates are layer pixels: y = map y + y0."""

    def __init__(self, name, bottom=None, hide=(), freeze=()):
        folder = MAPS / name
        self.spec = spec = json.loads((folder / "scene.json").read_text("utf-8"))
        self.width, self.height, self.y0 = spec["width"], spec["height"], spec["y0"]
        self.bottom = bottom or self.height
        self.layers = {layer["id"]: (_load(folder / layer["file"]), layer) for layer in spec["layers"] if layer["id"] not in hide}
        self.back, self.sorted, self.front = [], [], []
        for item in spec["objects"]:
            if item.get("flattened_into") or any(key in (item.get("ani") or "") + (item.get("name") or "") + "|" + item.get("kind", "") for key in hide):
                continue
            thing = MapObject(folder, item)
            if any(key in (item.get("ani") or "") for key in freeze):
                thing.frames, thing.starts, thing.duration = thing.frames[:1], [0.0], 1.0
            if item["layer"] == "normal":
                self.sorted.append(thing)
            elif item["layer"] == "close":
                self.front.append(thing)
            else:
                self.back.append(thing)

    def y(self, map_y):
        return map_y + self.y0

    def clamp(self, view):
        view.left = min(max(0.0, view.left), max(0.0, self.width - view.width))
        view.top = min(max(0.0, view.top), max(0.0, self.bottom - view.height))

    def _layer(self, canvas, view, name):
        if name not in self.layers:
            return
        packed, layer = self.layers[name]
        if packed is None:
            return
        x = layer.get("x", 0) - view.left * layer.get("scroll", 1.0)
        y = layer.get("y", 0) - view.top
        E.blit(canvas, packed, np.array([[1, 0, x], [0, 1, y]], dtype=np.float64))

    def draw_back(self, canvas, view, t):
        for name in ("far", "middle", "floor", "objects_distant", "objects_back"):
            self._layer(canvas, view, name)
        for thing in self.back:
            thing.draw(canvas, t, view)

    def sorted_objects(self, view, t):
        return [(thing.sort_y, thing) for thing in self.sorted]

    def draw_front(self, canvas, view, t):
        self._layer(canvas, view, "objects_front")
        for thing in self.front:
            thing.draw(canvas, t, view)


_prop_cache = {}


def prop(name, animation, loop=None, delay=None, first=0, last=None):
    """SpriteClip of a prop animation (goblin/taumini/lugaru/seria)."""
    key = (name, animation, loop, delay, first, last)
    if key not in _prop_cache:
        spec = json.loads((PROPS / name / "prop.json").read_text("utf-8"))["animations"][animation]
        frames = []
        for frame in spec["frames"][first:last]:
            packed = _load(PROPS / name / frame["file"]) if frame.get("file") else None
            if packed is not None:
                packed = (packed[0], packed[1] + frame["ox"], packed[2] + frame["oy"])
            frames.append((packed, delay or min(frame.get("delay") or 100, 400), "add" if frame.get("blend") == "add" else "normal"))
        _prop_cache[key] = SpriteClip(frames, spec.get("loop", True) if loop is None else loop, f"{name}:{animation}")
    return _prop_cache[key]
