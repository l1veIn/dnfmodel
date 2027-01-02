"""Map / prop reconstruction for the release video.

Reads map scripts from the community reference PVF (through pvf_read.cjs, text
cached under output/release_video_v01/pvf_cache) and sprites from the official
NPKs (read-only, through scripts/workbench/ani.py).  Nothing here writes game
resources.

  python maps.py map  <pvf .map path> <name> [exclude-regex] -> output/release_video_v01/maps/<name>/
  python maps.py prop <name> <label=pvf .ani path>... -> output/release_video_v01/props/<name>/
  python maps.py all                                -> every scene / prop used by the video

Coordinate convention (see scene.json "convention"):
  layer pixel X = map x
  layer pixel Y = map y - z + Y0          with Y0 = 120 + [background pos]
  tiles are drawn with their 480 px canvas top at pixel Y = [background pos]
  background anis are drawn at pixel Y = [background pos] + IMAGE POS y (+ img y)
"""
from __future__ import annotations

import json
import posixpath
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "workbench"))
sys.path.insert(0, str(ROOT / "scripts"))
import ani as WB  # noqa: E402

OUT = ROOT / "output/release_video_v01"
CACHE = OUT / "pvf_cache"
MISSING_FILE = CACHE / "_missing.txt"
READER = ROOT / "scripts/release_video/pvf_read.cjs"
TILE_W = 224
TILE_H = 480
EX_H = 120
Y_BASE = 120
ADD = {"lineardodge"}
ROTATE_SIGN = 1
# used only when an NPC's own [field animation] cannot be resolved with today's client
NPC_ANI_FALLBACK = {"npc/seria.npc": "npc/animation/origin_seria.ani"}

# ------------------------------------------------------------------ PVF text
_missing = set(MISSING_FILE.read_text("utf-8").split("\n")) if MISSING_FILE.is_file() else set()


def norm(path):
    return posixpath.normpath(path.replace("\\", "/")).lower().lstrip("/")


def rel(base_file, ref):
    return norm(posixpath.join(posixpath.dirname(base_file), ref.replace("\\", "/")))


def fetch(paths):
    """Make sure every PVF path is in the cache (one node call for all)."""
    want = sorted({norm(p) for p in paths if p} - _missing)
    want = [p for p in want if not (CACHE / (p + ".txt")).is_file()]
    if not want:
        return
    CACHE.mkdir(parents=True, exist_ok=True)
    listing = CACHE / "_want.txt"
    listing.write_text("\n".join(want), "utf-8")
    run = subprocess.run(["node", str(READER), "dump", str(CACHE), "@" + str(listing)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in run.stdout.splitlines():
        if line.startswith(("MISSING ", "UNREADABLE ")):
            _missing.add(line.split(" ", 1)[1].strip())
    MISSING_FILE.write_text("\n".join(sorted(_missing)), "utf-8")
    if run.returncode:
        raise RuntimeError(run.stderr[-2000:])


def text(path):
    path = norm(path)
    fetch([path])
    file = CACHE / (path + ".txt")
    return file.read_text("utf-8", errors="replace") if file.is_file() else None


TOKEN = re.compile(r"`([^`]*)`|(\S+)")


def sections(source):
    """-> list of (name, tokens); tokens are str (backtick) or numbers."""
    result, current = [], None
    for line in source.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for match in TOKEN.finditer(line):
            quoted, bare = match.group(1), match.group(2)
            if bare is not None and bare.startswith("[") or (bare is not None and current is None):
                # a multi-word tag such as [background pos]
                pass
            if bare is not None and bare.startswith("["):
                tag = line[match.start():]
                end = tag.find("]")
                name = tag[1:end].lower()
                current = (name, [])
                result.append(current)
                rest = tag[end + 1:]
                if rest.strip():
                    for m in TOKEN.finditer(rest):
                        current[1].append(_value(m))
                break
            if current is not None:
                current[1].append(_value(match))
    return result


def _value(match):
    if match.group(1) is not None:
        return match.group(1)
    raw = match.group(2)
    try:
        return int(raw)
    except ValueError:
        try:
            return float(raw)
        except ValueError:
            return raw


def first(secs, name, default=None):
    for key, values in secs:
        if key == name:
            return values
    return default


# ------------------------------------------------------------------ ANI
def parse_ani(path):
    source = text(path)
    if source is None:
        return None
    frames, loop, current = [], False, None
    for name, values in sections(source):
        if re.fullmatch(r"frame\d+", name):
            current = dict(img=None, index=0, pos=(0, 0), delay=0, rgba=(255, 255, 255, 255),
                           rate=(1.0, 1.0), effect="", rotate=0.0, interpolation=False)
            frames.append(current)
        elif current is None:
            if name == "loop":
                loop = bool(values and values[0])
        elif name == "image" and values:
            current["img"], current["index"] = values[0], int(values[1]) if len(values) > 1 else 0
        elif name == "image pos" and len(values) >= 2:
            current["pos"] = (values[0], values[1])
        elif name == "delay" and values:
            current["delay"] = values[0]
        elif name == "rgba" and len(values) >= 4:
            current["rgba"] = tuple(int(v) for v in values[:4])
        elif name == "image rate" and len(values) >= 2:
            current["rate"] = (float(values[0]), float(values[1]))
        elif name == "image rotate" and values:
            current["rotate"] = float(values[0])
        elif name == "graphic effect" and values:
            current["effect"] = str(values[0]).lower()
        elif name == "interpolation":
            current["interpolation"] = bool(values and values[0])
    return dict(path=norm(path), loop=loop, frames=frames)


class Sprites:
    """Decodes ANI frames to RGBA crops and remembers what could not be resolved."""

    def __init__(self, packages=()):
        """packages: project patch NPKs looked up before the official ones (read-only)."""
        self.token = WB._token(WB.KB)
        self.packages = list(packages)
        self.problems = []
        self.cache = {}
        self.patched = set()

    def problem(self, message):
        if message not in self.problems:
            self.problems.append(message)

    def image(self, img, index):
        key = (img, index)
        if key in self.cache:
            return self.cache[key]
        result = None
        if img:
            path = "sprite/" + norm(img)
            package = next((p for p in self.packages if path in WB._entries(WB._token(p))), None)
            if package is not None:
                self.patched.add(path)
            else:
                package = WB._official(path, self.token)
            if package is None:
                self.problem(f"IMG not in current client: {path}")
            else:
                try:
                    picture, meta = WB._decode(package, path, index)
                    result = (picture, meta["x"], meta["y"])
                except Exception as error:  # frame index beyond today's IMG, etc.
                    self.problem(f"IMG frame unavailable: {path}#{index} ({error})")
        self.cache[key] = result
        return result

    def frame(self, frame):
        """-> (RGBA image, ox, oy) relative to the ani origin, or None."""
        hit = self.image(frame["img"], frame["index"])
        if hit is None:
            return None
        picture, x, y = hit
        r, g, b, a = frame["rgba"]
        if (r, g, b, a) != (255, 255, 255, 255):
            data = np.asarray(picture, dtype=np.float32) * (np.array([r, g, b, a], np.float32) / 255.0)
            picture = Image.fromarray(data.clip(0, 255).astype(np.uint8), "RGBA")
        ox, oy = frame["pos"][0] + x, frame["pos"][1] + y
        sx, sy = frame["rate"]
        if (sx, sy) != (1.0, 1.0):
            size = (max(1, round(picture.width * abs(sx))), max(1, round(picture.height * abs(sy))))
            picture = picture.resize(size, Image.BILINEAR)
            ox, oy = round(ox * sx), round(oy * sy)
        if frame["rotate"]:
            # rotate about the ani origin (screen-clockwise for positive angles, y axis pointing down)
            corners = [(ox, oy), (ox + picture.width, oy), (ox, oy + picture.height), (ox + picture.width, oy + picture.height)]
            radius = int(max((cx * cx + cy * cy) ** 0.5 for cx, cy in corners)) + 2
            canvas = Image.new("RGBA", (2 * radius, 2 * radius), (0, 0, 0, 0))
            canvas.paste(picture, (radius + int(ox), radius + int(oy)))
            picture = canvas.rotate(-frame["rotate"] * ROTATE_SIGN, resample=Image.BILINEAR)
            ox = oy = -radius
        return picture, int(ox), int(oy)


def slug(path):
    return re.sub(r"[^a-z0-9]+", "_", norm(path).rsplit(".", 1)[0]).strip("_")


def export_ani(sprites, ani_path, folder, prefix, done):
    """Write per-frame PNGs once per ani; -> json-able animation dict or None."""
    key = norm(ani_path)
    if key in done:
        return done[key]
    ani = parse_ani(ani_path)
    if ani is None:
        sprites.problem("ANI missing in PVF: " + key)
        done[key] = None
        return None
    name = slug(posixpath.basename(key))
    used = {v["_name"] for v in done.values() if v}
    base, n = name, 2
    while name in used:
        name, n = f"{base}_{n}", n + 1
    frames, written = [], {}
    for i, frame in enumerate(ani["frames"]):
        entry = dict(file=None, ox=0, oy=0, w=0, h=0, delay=frame["delay"],
                     blend="add" if frame["effect"] in ADD else "normal")
        if frame["effect"] and frame["effect"] not in ADD and frame["effect"] != "none":
            entry["effect"] = frame["effect"]
        if frame["interpolation"]:
            entry["interpolate"] = True
        hit = sprites.frame(frame) if frame["img"] else None
        if hit is not None:
            picture, ox, oy = hit
            box = picture.getchannel("A").getbbox()
            if box:
                picture = picture.crop(box)
                ox, oy = ox + box[0], oy + box[1]
                sig = (frame["img"], frame["index"], frame["rgba"], frame["rate"], frame["rotate"])
                if sig not in written:
                    file = f"{prefix}/{name}/{len(written):03d}.png"
                    (folder / file).parent.mkdir(parents=True, exist_ok=True)
                    picture.save(folder / file)
                    written[sig] = file
                entry.update(file=written[sig], ox=ox, oy=oy, w=picture.width, h=picture.height)
        frames.append(entry)
    result = dict(_name=name, ani=key, loop=ani["loop"], frames=frames,
                  duration=sum(f["delay"] for f in frames))
    done[key] = result
    return result


def public(animation):
    return {k: v for k, v in animation.items() if not k.startswith("_")}


# ------------------------------------------------------------------ compositing
def paste(canvas, picture, x, y, blend="normal"):
    """canvas: float32 HxWx4 premultiplied-free RGBA (0..255)."""
    h, w = canvas.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(w, x + picture.width), min(h, y + picture.height)
    if x0 >= x1 or y0 >= y1:
        return
    src = np.asarray(picture, dtype=np.float32)[y0 - y:y1 - y, x0 - x:x1 - x]
    dst = canvas[y0:y1, x0:x1]
    sa = src[..., 3:4] / 255.0
    if blend == "add":
        dst[..., :3] = np.minimum(255.0, dst[..., :3] + src[..., :3] * sa)
        # additive light keeps the destination alpha but becomes visible on empty pixels
        dst[..., 3:4] = np.maximum(dst[..., 3:4], src[..., :3].max(axis=-1, keepdims=True) * sa)
    else:
        da = dst[..., 3:4] / 255.0
        oa = sa + da * (1 - sa)
        safe = np.where(oa > 0, oa, 1)
        dst[..., :3] = (src[..., :3] * sa + dst[..., :3] * da * (1 - sa)) / safe
        dst[..., 3:4] = oa * 255.0


def blank(width, height):
    return np.zeros((height, width, 4), np.float32)


def to_image(canvas):
    return Image.fromarray(canvas.clip(0, 255).astype(np.uint8), "RGBA")


def over(base, layer):
    paste(base, to_image(layer), 0, 0)


# ------------------------------------------------------------------ map parsing
BG_LAYERS = {"distantback": "far", "middleback": "middle"}
OBJECT_ORDER = ["distantback", "middleback", "bottom", "closeback", "normal", "close"]


def parse_map(map_path):
    source = text(map_path)
    if source is None:
        raise SystemExit("map not found in PVF: " + map_path)
    # some dumps repeat trailing sections; keep the first occurrence of each
    secs = sections(source)
    data = dict(path=norm(map_path))
    data["background_pos"] = (first(secs, "background pos", [0]) or [0])[0]
    data["tiles"] = [t for t in first(secs, "tile", []) if isinstance(t, str)]
    data["ex_tiles"] = [t for t in first(secs, "extended tile", []) if isinstance(t, str)]
    data["scroll"] = dict(far=(first(secs, "far sight scroll", [100]) or [100])[0],
                          middle=(first(secs, "middle sight scroll", [100]) or [100])[0],
                          near=(first(secs, "near sight scroll", [100]) or [100])[0])
    data["sound"] = [s for s in first(secs, "sound", []) if isinstance(s, str)]
    data["type"] = (first(secs, "type", [""]) or [""])[0]
    backgrounds, pending = [], None
    for name, values in secs:
        if name == "filename" and values:
            pending = dict(file=values[0], layer="")
            backgrounds.append(pending)
        elif name == "layer" and values and pending is not None:
            pending["layer"] = str(values[0]).strip("[]").lower()
        elif name == "/background animation":
            break
    data["backgrounds"] = backgrounds
    objects, values = [], first(secs, "animation", [])
    i = 0
    while i + 4 < len(values):
        if isinstance(values[i], str) and isinstance(values[i + 1], str):
            objects.append(dict(file=values[i], layer=values[i + 1].strip("[]").lower(),
                                x=values[i + 2], y=values[i + 3], z=values[i + 4]))
            i += 5
        else:
            i += 1
    data["objects"] = objects

    def numbers(name):
        return [v for v in first(secs, name, []) if isinstance(v, (int, float))]

    def groups(values, size):
        return [values[k:k + size] for k in range(0, len(values) - size + 1, size)]

    data["virtual_movable"] = groups(numbers("virtual movable area"), 4)
    data["town_movable"] = groups(numbers("town movable area"), 6)
    data["pathgate"] = groups(numbers("pathgate pos"), 2)
    data["passive"] = groups(numbers("passive object"), 4)
    npcs, values = [], first(secs, "npc", [])
    i = 0
    while i + 4 < len(values):
        if isinstance(values[i], int) and isinstance(values[i + 1], str):
            npcs.append(dict(id=values[i], dir=values[i + 1].strip("[]"), x=values[i + 2], y=values[i + 3], z=values[i + 4]))
            i += 5
        else:
            i += 1
    data["npcs"] = npcs
    monsters, values = [], first(secs, "monster", [])
    i = 0
    while i + 9 < len(values):
        chunk = values[i:i + 10]
        if all(isinstance(v, int) for v in chunk[:8]) and isinstance(chunk[8], str):
            monsters.append(dict(id=chunk[0], level=chunk[1], x=chunk[3], y=chunk[4], z=chunk[5],
                                 kind=str(chunk[9]).strip("[]")))
            i += 10
        else:
            i += 1
    data["monsters"] = monsters
    return data


_lists = {}


def lst(path):
    if path not in _lists:
        table, source = {}, text(path) or ""
        for match in re.finditer(r"(\d+)\s+`([^`]*)`", source):
            table[int(match.group(1))] = match.group(2)
        _lists[path] = table
    return _lists[path]


def script_ref(script_path, tag):
    source = text(script_path)
    if source is None:
        return None
    values = first(sections(source), tag, [])
    return next((rel(script_path, v) for v in values if isinstance(v, str) and v.lower().endswith(".ani")), None)


def script_name(script_path, tag="name"):
    source = text(script_path) or ""
    values = first(sections(source), tag, [])
    return next((v for v in values if isinstance(v, str) and not v.lower().endswith(".ani")), "")


# ------------------------------------------------------------------ map render
def render_map(map_path, name, exclude=None):
    """exclude: regex on resolved ani paths of placed objects / NPCs to leave out (event decorations)."""
    map_path = norm(map_path)
    out = OUT / "maps" / name
    out.mkdir(parents=True, exist_ok=True)
    data = parse_map(map_path)
    sprites = Sprites()
    bg = data["background_pos"]
    y0 = Y_BASE + bg
    width = TILE_W * len(data["tiles"])

    tile_paths = [rel(map_path, t) for t in data["tiles"]]
    ex_paths = [rel(map_path, t) for t in data["ex_tiles"]]
    bg_paths = [rel(map_path, b["file"]) for b in data["backgrounds"]]
    obj_paths = [rel(map_path, o["file"]) for o in data["objects"]]
    npc_list, obj_list, mob_list = lst("npc/npc.lst"), lst("passiveobject/passiveobject.lst"), lst("monster/monster.lst")
    npc_scripts = {n["id"]: norm("npc/" + npc_list[n["id"]]) for n in data["npcs"] if n["id"] in npc_list}
    passive_scripts = {p[0]: norm("passiveobject/" + obj_list[p[0]]) for p in data["passive"] if p[0] in obj_list}
    fetch(tile_paths + ex_paths + bg_paths + obj_paths + list(npc_scripts.values()) + list(passive_scripts.values()))
    npc_anis = {k: script_ref(v, "field animation") for k, v in npc_scripts.items()}
    passive_anis = {k: script_ref(v, "basic motion") for k, v in passive_scripts.items()}
    fetch([p for p in list(npc_anis.values()) + list(passive_anis.values()) if p])

    ex_rows = -(-len(ex_paths) // max(1, len(tile_paths))) if ex_paths else 0
    height = max(600, bg + TILE_H + ex_rows * EX_H)
    layers = []

    # floor ---------------------------------------------------------------
    floor, any_tile, pass_rows = blank(width, height), False, []

    def tile_image(path):
        source = text(path)
        if source is None:
            sprites.problem("TIL missing in PVF: " + path)
            return None
        secs = sections(source)
        values = first(secs, "image", [])
        grid = [v for v in first(secs, "pass type", []) if isinstance(v, int)]
        if not values or not values[0]:
            return None, grid
        return sprites.image(values[0], int(values[1]) if len(values) > 1 else 0), grid

    for i, path in enumerate(tile_paths):
        hit = tile_image(path)
        if not hit:
            continue
        picture, grid = hit
        if grid and len(grid) % 14 == 0 and "extended" not in (text(path) or ""):
            rows = [r for r in range(len(grid) // 14) if any(v == 0 for v in grid[r * 14:r * 14 + 14])]
            if rows:
                pass_rows.append((rows[0], rows[-1] + 1))
        if picture:
            paste(floor, picture[0], i * TILE_W + picture[1], bg + picture[2])
            any_tile = True
    for i, path in enumerate(ex_paths):
        hit = tile_image(path)
        if hit and hit[0]:
            picture = hit[0]
            column, row = i % len(tile_paths), i // len(tile_paths)
            paste(floor, picture[0], column * TILE_W + picture[1], bg + TILE_H + row * EX_H + picture[2])
            any_tile = True
    if any_tile:
        to_image(floor).save(out / "floor.png")
        layers.append(dict(id="floor", file="floor.png", x=0, y=0, scroll=1.0, order=2))

    # backgrounds ---------------------------------------------------------
    done = {}
    background_layers = []
    for info, path in zip(data["backgrounds"], bg_paths):
        kind = BG_LAYERS.get(info["layer"], info["layer"])
        animation = export_ani(sprites, path, out, "sprites", done)
        if not animation or not animation["frames"] or not animation["frames"][0]["file"]:
            sprites.problem(f"background {path} could not be rendered")
            continue
        frame = animation["frames"][0]
        picture = Image.open(out / frame["file"]).convert("RGBA")
        canvas = blank(width, height)
        period = picture.width
        x = frame["ox"] % period - period
        while x < width:
            paste(canvas, picture, x, bg + frame["oy"])
            x += period
        file = f"{kind}.png" if kind not in [b[0]["id"] for b in background_layers] else f"{kind}_{len(background_layers)}.png"
        to_image(canvas).save(out / file)
        scroll = data["scroll"].get(kind, 100) / 100.0
        entry = dict(id=kind if file == f"{kind}.png" else file[:-4], file=file, x=0, y=0, scroll=scroll,
                     order=0 if kind == "far" else 1, tile_period=period,
                     source=dict(public(animation), x=0, y=bg))
        if len(animation["frames"]) > 1:
            entry["animated"] = True
        background_layers.append((entry, canvas))
        layers.append(entry)

    # placed objects ------------------------------------------------------
    objects = []

    excluded = []

    def add_object(kind, ani_path, layer, x, y, z, extra=None, flip=False):
        if exclude and ani_path and re.search(exclude, ani_path):
            excluded.append(ani_path)
            return None
        animation = export_ani(sprites, ani_path, out, "sprites", done) if ani_path else None
        if not animation:
            if ani_path is None and extra:
                sprites.problem(f"{kind} {extra.get('script', extra)} has no animation")
            return None
        frames = [f for f in animation["frames"] if f["file"]]
        if not frames:
            sprites.problem(f"{kind} {ani_path}: no frame resolved")
            return None
        animated = len({(f["file"], f["ox"], f["oy"]) for f in animation["frames"]}) > 1
        additive = any(f["blend"] == "add" for f in frames)
        entry = dict(id=f"{kind}{len(objects):03d}_{animation['_name']}", kind=kind, layer=layer,
                     x=x, y=y, z=z, px=x, py=y - z + y0, sort_y=y, flip=flip,
                     animated=animated, additive=additive,
                     scroll=data["scroll"]["near"] / 100.0 if layer == "close" else 1.0,
                     **public(animation))
        if extra:
            entry.update(extra)
        objects.append(entry)
        return entry

    for info, path in zip(data["objects"], obj_paths):
        add_object("obj", path, info["layer"], info["x"], info["y"], info["z"])
    for p in data["passive"]:
        script = passive_scripts.get(p[0])
        if not script or "particlefactory" in script:
            continue
        layer = (first(sections(text(script) or ""), "layer", ["[normal]"]) or ["[normal]"])[0].strip("[]").lower()
        add_object("passive", passive_anis.get(p[0]), layer, p[1], p[2], p[3],
                   dict(passive_id=p[0], script=script, name=script_name(script)))
    for n in data["npcs"]:
        script = npc_scripts.get(n["id"])
        if not script:
            sprites.problem(f"NPC id {n['id']} not in npc.lst (x={n['x']} y={n['y']})")
            continue
        if (n["x"], n["y"]) == (0, 0):
            continue  # dungeon helper NPC parked at the origin
        extra = dict(npc_id=n["id"], script=script, name=script_name(script, "field name") or script_name(script), dir=n["dir"])
        made = add_object("npc", npc_anis.get(n["id"]), "normal", n["x"], n["y"], n["z"], extra)
        if made is None and script in NPC_ANI_FALLBACK:
            made = add_object("npc", NPC_ANI_FALLBACK[script], "normal", n["x"], n["y"], n["z"], extra)
            if made:
                made["substituted_for"] = npc_anis.get(n["id"])
                sprites.problem(f"NPC {script}: field animation {npc_anis.get(n['id'])} unresolved, substituted {NPC_ANI_FALLBACK[script]}")

    def draw(canvas, entry, time=0):
        frame = next((f for f in entry["frames"] if f["file"]), None)
        if frame is None:
            return
        picture = Image.open(out / frame["file"]).convert("RGBA")
        paste(canvas, picture, entry["px"] + frame["ox"], entry["py"] + frame["oy"], frame["blend"])

    def flatten(file, chosen, identifier, order, scroll=1.0):
        if not chosen:
            return
        canvas = blank(width, height)
        for entry in chosen:
            draw(canvas, entry)
            entry["flattened_into"] = file
        to_image(canvas).save(out / file)
        layers.append(dict(id=identifier, file=file, x=0, y=0, scroll=scroll, order=order))

    static = lambda e: not e["animated"] and not e["additive"]  # noqa: E731
    flatten("objects_distant.png", [e for e in objects if e["layer"] in ("distantback", "middleback") and static(e)], "objects_distant", 1.5)
    flatten("objects_back.png", [e for e in sorted(objects, key=lambda e: OBJECT_ORDER.index(e["layer"]) if e["layer"] in OBJECT_ORDER else 9)
                                  if e["layer"] in ("bottom", "closeback") and static(e)], "objects_back", 3)
    flatten("objects_front.png", [e for e in objects if e["layer"] == "close" and static(e)], "objects_front", 6,
            data["scroll"]["near"] / 100.0)

    # walkable ------------------------------------------------------------
    walk = dict(source="none", rects=[], y_min=None, y_max=None)
    if data["virtual_movable"]:
        rects = [dict(x=r[0], y=r[1], w=r[2], h=r[3]) for r in data["virtual_movable"]]
        main = max(rects, key=lambda r: r["w"] * r["h"])
        walk = dict(source="virtual movable area", rects=rects, y_min=main["y"], y_max=main["y"] + main["h"],
                    gates=[dict(x=g[0], y=g[1], w=g[2], h=g[3], town=g[4], area=g[5]) for g in data["town_movable"]])
    elif len(data["pathgate"]) >= 4:
        gates = data["pathgate"]
        walk = dict(source="pathgate pos (estimate: up-gate y .. down-gate y)", rects=[dict(x=0, y=gates[2][1], w=width, h=gates[3][1] - gates[2][1])],
                    y_min=gates[2][1], y_max=gates[3][1],
                    pathgates=dict(left=gates[0], right=gates[1], up=gates[2], down=gates[3]))
    if pass_rows:
        walk["tile_pass_rows"] = dict(first=min(r[0] for r in pass_rows), end=max(r[1] for r in pass_rows),
                                      note="tile [pass type] grid is 14 columns x 30 rows per tile; rows with a passable cell")

    # preview -------------------------------------------------------------
    preview = blank(width, height)
    preview[..., :3], preview[..., 3] = 16, 255
    for entry, canvas in sorted(background_layers, key=lambda b: b[0]["order"]):
        over(preview, canvas)
    for entry in objects:
        if entry["layer"] in ("distantback", "middleback"):
            draw(preview, entry)
    if any_tile:
        over(preview, floor)
    for layer in ("bottom", "closeback"):
        for entry in objects:
            if entry["layer"] == layer:
                draw(preview, entry)
    for entry in sorted((e for e in objects if e["layer"] not in ("distantback", "middleback", "bottom", "closeback", "close")),
                        key=lambda e: e["sort_y"]):
        draw(preview, entry)
    for entry in objects:
        if entry["layer"] == "close":
            draw(preview, entry)
    to_image(preview).convert("RGB").save(out / "preview.png")
    guide = to_image(preview).convert("RGB")
    from PIL import ImageDraw
    pen = ImageDraw.Draw(guide)
    for r in walk["rects"]:
        pen.rectangle([r["x"], r["y"] + y0, r["x"] + r["w"], r["y"] + r["h"] + y0], outline=(255, 0, 0))
    for m in data["monsters"]:
        pen.ellipse([m["x"] - 4, m["y"] + y0 - 4, m["x"] + 4, m["y"] + y0 + 4], outline=(255, 255, 0))
    guide.save(out / "preview_guides.png")

    scene = dict(
        name=name, map=map_path, type=data["type"].strip("[]"),
        width=width, height=height, tile_count=len(tile_paths), background_pos=bg, y0=y0,
        convention=dict(
            pixel_x="map x", pixel_y="map y - z + y0 (y0 = 120 + background_pos)",
            object_frame="draw frame PNG at (px + frame.ox, py + frame.oy); px/py already include y0",
            parallax="screen_x = layer.x + pixel_x - camera_x * layer.scroll; screen_y = pixel_y - camera_y",
            draw_order="far, middle, objects_distant, floor, bottom objects, closeback objects, [normal objects + characters sorted by sort_y ascending], close objects",
            blend="'add' = LINEARDODGE: dst.rgb += src.rgb * src.a"),
        scroll=dict(far=data["scroll"]["far"] / 100.0, middle=data["scroll"]["middle"] / 100.0, near=data["scroll"]["near"] / 100.0),
        layers=sorted(layers, key=lambda l: l["order"]),
        objects=objects,
        walkable=walk,
        monsters=[dict(m, script=mob_list.get(m["id"], "")) for m in data["monsters"]],
        sound=data["sound"],
        excluded=sorted(set(excluded)),
        problems=sprites.problems,
    )
    (out / "scene.json").write_text(json.dumps(scene, ensure_ascii=False, indent=1), "utf-8")
    print(f"[map] {name}: {width}x{height}, {len(objects)} objects, {len(sprites.problems)} problems")
    for problem in sprites.problems:
        print("   !", problem)
    return scene


# ------------------------------------------------------------------ props
def render_prop(name, entries, note="", packages=()):
    """entries: list of (label, pvf ani path)."""
    out = OUT / "props" / name
    out.mkdir(parents=True, exist_ok=True)
    sprites, done, animations = Sprites(packages), {}, {}
    fetch([p for _, p in entries])
    for label, path in entries:
        animation = export_ani(sprites, path, out, "frames", done)
        if animation and any(f["file"] for f in animation["frames"]):
            animations[label] = public(animation)
        elif animation:
            sprites.problem(f"animation '{label}' ({path}) dropped: no frame resolved")
    boxes = [(f["ox"], f["oy"], f["ox"] + f["w"], f["oy"] + f["h"]) for a in animations.values() for f in a["frames"] if f["file"]]
    if not boxes:
        print(f"[prop] {name}: nothing resolved", sprites.problems)
        return None
    bounds = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
    data = dict(name=name, note=note,
                convention="origin = feet/ground point; draw frame PNG at (X + ox, Y + oy) facing right; to face left mirror the PNG and use X - ox - w; delay in ms; blend 'add' = LINEARDODGE",
                bounds=dict(x0=bounds[0], y0=bounds[1], x1=bounds[2], y1=bounds[3]),
                animations=animations, problems=sprites.problems, patched=sorted(sprites.patched))
    (out / "prop.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    # contact sheet: one row per animation, every frame on a common origin
    from PIL import ImageDraw
    cw, ch = bounds[2] - bounds[0] + 8, bounds[3] - bounds[1] + 22
    columns = min(12, max(len(a["frames"]) for a in animations.values()))
    rows = sum(-(-len(a["frames"]) // columns) for a in animations.values())
    sheet = Image.new("RGBA", (columns * cw, rows * ch), (40, 44, 52, 255))
    pen = ImageDraw.Draw(sheet)
    row = 0
    for label, animation in animations.items():
        for i, frame in enumerate(animation["frames"]):
            cx, cy = (i % columns) * cw, (row + i // columns) * ch
            pen.line([cx, cy + 18 - bounds[1], cx + cw, cy + 18 - bounds[1]], fill=(70, 80, 95, 255))
            pen.text((cx + 2, cy + 2), f"{label} {i} {frame['delay']}ms", fill=(230, 230, 230, 255))
            if frame["file"]:
                canvas = np.asarray(sheet.crop((cx, cy, cx + cw, cy + ch)), dtype=np.float32).copy()
                paste(canvas, Image.open(out / frame["file"]).convert("RGBA"), 4 - bounds[0] + frame["ox"], 18 - bounds[1] + frame["oy"], frame["blend"])
                sheet.paste(to_image(canvas), (cx, cy))
        row += -(-len(animation["frames"]) // columns)
    sheet.convert("RGB").save(out / "contact_sheet.png")
    print(f"[prop] {name}: {len(animations)} animations, sheet {sheet.size}, {len(sprites.problems)} problems")
    for problem in sprites.problems:
        print("   !", problem)
    return data


def mob_entries(mob_path, tags):
    source = text(mob_path)
    if source is None:
        raise SystemExit("mob missing: " + mob_path)
    secs, result = sections(source), []
    for label, tag in tags:
        values = [v for v in first(secs, tag, []) if isinstance(v, str) and v.lower().endswith(".ani")]
        if values:
            result.append((label, rel(mob_path, values[0])))
    return result


MOB_TAGS = [("stay", "waiting motion"), ("move", "move motion"), ("damage1", "damage motion 1"), ("damage2", "damage motion 2"),
            ("down", "down motion"), ("overturn", "overturn motion"), ("sit", "sit motion"), ("attack", "attack motion")]

SCENES = [
    ("map/elvengard/elvengard.map", "elvenguard", None),
    # map/common/(r)gate_seria_elvengard.map references Seria_Room/*.ani that this PVF does not contain;
    # the origin/town copy of the same room resolves.
    ("map/origin/town/01_seria_room/gate_elvengard.map", "seria_room", None),
    ("map/lorien/4.map", "lorien_room", None),
    ("map/lorien/b1.map", "lorien_boss", None),
    # (r)hendon.map / hendon_city.map need hmwall03.img (gone from the 2026 client); (f)hendon.map uses wall00.
    # 15thex/ is a community-added anniversary concert stage.
    ("map/hendonmyre/(f)hendon.map", "hendonmyre", r"/15thex/"),
    ("map/hendonmyre/d_hendon.map", "hendon_gate", None),
]
PROP_MOBS = [("goblin", "monster/goblin/goblin.mob"), ("taumini", "monster/tau/taumini.mob"), ("lugaru", "monster/lugaru/lugaru.mob")]


def main(argv):
    if not argv or argv[0] == "all":
        for path, name, exclude in SCENES:
            render_map(path, name, exclude)
        for name, mob in PROP_MOBS:
            render_prop(name, mob_entries(mob, MOB_TAGS), note=f"{mob} ({script_name(mob)})")
        render_prop("seria", [("idle", "npc/animation/origin_seria.ani"), ("idle_classic", "npc/animation/npc_se1.ani"),
                              ("idle_pvf_field", script_ref("npc/seria.npc", "field animation"))],
                    note="Seria town NPC. npc/seria.npc in this PVF points at a summer skin (npc_se_xiari.ani -> map/npc/xiari.img) "
                         "that the client lacks; origin_seria.ani is the current standard sprite.")
    elif argv[0] == "map":
        render_map(argv[1], argv[2], argv[3] if len(argv) > 3 else None)
    elif argv[0] == "mob":
        render_prop(argv[1], mob_entries(argv[2], MOB_TAGS), note=argv[2])
    elif argv[0] == "prop":
        render_prop(argv[1], [tuple(a.split("=", 1)) for a in argv[2:]])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
