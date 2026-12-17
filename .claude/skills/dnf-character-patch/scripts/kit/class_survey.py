"""Class motion database: what this machine's game client says about one class skeleton, measured read-only.

For every class skeleton found in ImagePacks2 (scripts/character_catalog.py):

    class        id, Chinese name, aliases (advancements share this skeleton and its avatar layers), frame count, body,
                 growtype packs (advancement art lives there, not in the avatar layers).
    layers       the base costume's layers per part, the back-to-front order the projects use (kb z values when the resource
                 library is there, else the same guess as patch.py init) and how much of each layer later layers cover.
    equipment    weapon kinds with layers, the default one, and how hands are detected for it.
    clips        action groups: the checked preset of this skeleton (fslayer_246.json, character_motions.json) or, without one,
                 the same automatic split new_character.py gives a new project ("待辨认" groups). Player frame = slot + 1.
    timing       the real playback order and delays when they can be read. The client's Script.pvf is not parsed here; a
                 historical community ANI catalogue in the workspace (output/ani_workbench_v01) is used as a labelled
                 reference only. Without either, timing is "推断": slot order, 100 ms per frame as a preview value.
    frames       per frame tracks and body parts from kit/motion_tracks.py (layer_centre / contour_proxy / ... / unknown).
    groups       per action: which parts stay fixed or move a little or a lot, parts moving together or against each other,
                 support and airborne frames, the loop seam, repeated / near / locally changed frames (pixel statistics),
                 and wind-up / charge / strike / recovery / hold candidates from speed and pauses (inferred).

Nothing here draws, moves, writes a frame or touches the game folder. Results are cached in <workspace>/kb/classes/ per
skeleton, keyed by the client files, the action-group version and the analysis versions: a second project of the same class
reuses them; a changed client or new groups recompute. Thresholds marked TRIAL are suggestions, never gates.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from . import _scripts  # noqa: F401  puts the shared scripts folder on sys.path
from . import motion_tracks as tracks

VERSION = 4          # bump when the profile changes meaning (2: torso/neck consistency notes; 3: basic ANI names first;
                     # 4: unverified idle presets checked against the client, no attack phases for unnamed standing groups)
CANVAS = 500
PARTS = ("belt", "cap", "coat", "face", "hair", "neck", "pants", "shoes", "skin")
SMALL_PX = 3            # TRIAL: a part whose range stays within this is "small" motion (as dnfmodel motion --original)
SYNC_R = 0.7            # TRIAL: |correlation| from which two parts move together / against each other
NEAR_CHANGED = 0.015    # TRIAL: share of the figure's pixels that may change for two frames to count as near-identical
LOCAL_CHANGED = 0.10    # TRIAL: ... and for a change to count as local, with its box at most LOCAL_BOX of the figure box
LOCAL_BOX = 0.25
PIXEL_DIFF = 8          # a channel difference above this counts as a changed pixel
SHIFT = 3               # px: a frame that is another frame moved this far or less counts as "shifted" (same drawing)
HOLD_MS = 200           # a frame shown this long or longer is a pause (kit/motion.py hold_indices)
PREVIEW_MS = 100
BASIC_ANI = ("stay", "rest", "move", "walk", "dash", "run", "jump")   # the basic state animations: named first when several match
CORE_STANDING = {"ft": [0, 3], "gg": [14, 17], "mg": [10, 13]}   # new_character.py standing frames without a preset
# Standing loops and stances, measured on the outline (refine_core). Calibrated read-only on this machine's client: the relaxed
# idle of 女格斗家 (hand-written guide, frames 1-4) spans 0.35 of the figure height at the feet, its battle stance (5-9) 0.63;
# 女圣职者 1-9 0.19 / 10-13 0.79, 男圣职者, 男格斗家, 暗夜使者, 魔枪士 and 守护者 alike.
STAND_BOTTOM = 2        # TRIAL px: the lowest row of the figure moves at most this much in a standing group
STAND_TOP = 4           # TRIAL px: ... and its top row
STAND_IOU = 0.70        # TRIAL: neighbouring outlines overlap at least this much
WIDE_STANCE = 0.50      # TRIAL: feet span / figure height from which a standing loop reads as a battle stance
NARROW_STANCE = 0.45    # TRIAL: ... and below which it reads as a relaxed idle
CROUCH = 0.93           # TRIAL: a stance at least twice as wide and this much shorter also reads as a battle stance (男圣职者 5-8:
                        # 0.40 of 121 px against 0.11 of 133 px)


def _sha(data):
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _kit_root():
    return Path(__file__).resolve().parents[2]


def _env():
    import dnfmodel_env
    return dnfmodel_env


def _local(relative):
    """A local data file in the workspace, else in the tool folder (a development checkout keeps its own)."""
    env = _env()
    for base in (env.WORK, env.TOOL):
        path = Path(base) / relative
        if path.exists():
            return path
    return None


# ---------------------------------------------------------------- the skeleton


class Skeleton:
    """What motion_tracks and the analysis need of a class, like kit.config.Patch but without a project."""

    def __init__(self, **kw):
        self.canvas = CANVAS
        self.weapon = None
        self.hand_detect = "arm_end"
        self.__dict__.update(kw)

    @property
    def key(self):
        return tracks.skeleton_key(self)


def _layer_names(game, pack, part, prefix, frames):
    from dnf_resources import read_npk
    path = Path(game) / f"{pack}_avatar_{part}.NPK"
    if not path.is_file():
        return [], {}
    rows = read_npk(path)
    names, counts = [], {}
    for r in rows:
        name = r["path"].rsplit("/", 1)[1]
        m = re.fullmatch(rf"{prefix}_{part}0000([a-z])(\d?)\.img", name)
        if m:
            counts[name[:-4]] = r.get("frame_count") or 0
            if (r.get("frame_count") or 0) >= frames:
                names.append(name[:-4])
    return names, counts


def _init_layers(game, cls, eq, prefix, frames):
    """The base layers patch.py init picks (hair, coat, pants, shoes, face, cap), in its guessed order."""
    from dnf_resources import read_npk
    pack = f"sprite_character_{cls}_{eq}"
    layers = {}
    for part in ("hair", "coat", "pants", "shoes", "face", "cap"):
        rows = read_npk(Path(game) / f"{pack}_avatar_{part}.NPK")
        layers[part] = [r["path"].rsplit("/", 1)[1][:-4] for r in rows
                        if (r.get("frame_count") or 0) >= frames and
                        re.fullmatch(rf"{prefix}_{part}0000[a-z]\.img", r["path"].rsplit("/", 1)[1])]
        if prefix == "gg" and part == "face" and not layers[part]:
            layers[part] = ["gg_face10000b" for row in rows if row["path"].endswith("/gg_face10000b.img")
                            and (row.get("frame_count") or 0) >= frames]
    body = f"skin/{prefix}_body0000"

    def named(part, *letters):
        return [f"{part}/{n}" for n in layers[part] if n[-1] in letters]

    order = ([body] + named("face", "b") + named("hair", "d") + named("coat", "d") + named("hair", "b")
             + named("coat", "b") + named("pants", "d") + named("shoes", "b") + named("pants", "b")
             + named("shoes", "a") + named("pants", "a") + named("coat", "a") + named("face", "c")
             + named("hair", "a") + named("coat", "c"))
    if prefix == "gg":
        order += named("cap", "c")
    figure = [body] + named("pants", "a", "b") + named("shoes", "a", "b") + named("coat", "a", "b", "c")
    cover = named("coat", "a", "b", "c", "d") + named("pants", "a") + named("hair", "a")
    return body, order, figure, cover


def _real_order(cls, eq, layers):
    """patch.py real_order without printing: (order, source, {layer: z}). The workspace's resource library (kb/kb.sqlite)
    has the game's z per layer; the female slayer has a checked preset; otherwise the guess stays and says so."""
    import sqlite3
    source = "guess"
    if (cls, eq) == ("swordman", "atequipment"):
        preset = json.loads((_kit_root() / "assets" / "fslayer_246.json").read_text("utf-8"))["composite_order"]
        if sorted(preset) == sorted(layers):
            layers, source = list(preset), "preset"
    db_path = Path(_env().WORK) / "kb" / "kb.sqlite"   # the workspace's only, as patch.py init: projects get the same order
    if not db_path.is_file():
        return layers, source, {}
    db = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        tables = {row[0] for row in db.execute("select name from sqlite_master where type='table'")}
        if not {"profession", "avatar_layer"}.issubset(tables):
            return layers, source, {}
        row = db.execute("select name from profession where cls=? and eq=?", (cls, eq)).fetchone()
        if not row:
            return layers, source, {}
        z = {}
        for layer in layers:
            part, name = layer.split("/")
            if part == "skin":
                z[layer] = 0
                continue
            exact = None
            if "as_layer" in tables:
                exact = db.execute("select z from as_layer where path=? group by z order by count(*) desc limit 1",
                                   (f"sprite/character/{cls}/{eq}/avatar/{layer}.img",)).fetchone()
            if exact:
                z[layer] = exact[0]
                continue
            hit = db.execute("select z from avatar_layer where profession=? and part=? and code=0 and layer=?",
                             (row[0], part, name[-1])).fetchone() \
                or db.execute("select z from avatar_layer where profession=? and part=? and layer=? group by z order by count(*) desc",
                              (row[0], part, name[-1])).fetchone()
            if hit:
                z[layer] = hit[0]
    finally:
        db.close()
    if any(layer not in z for layer in layers):
        return layers, source, z
    return sorted(layers, key=lambda layer: z[layer]), "kb_z", z


def skeleton(row, game):
    """A Skeleton for one character_catalog row (list_characters / resolve_character)."""
    cls, eq, prefix, frames = row["cls"], row["eq"], row["prefix"], row["frames"]
    body, order, figure, cover = _init_layers(game, cls, eq, prefix, frames)
    order, order_source, z = _real_order(cls, eq, order)
    preset = _preset(row["id"], prefix, frames)
    if (preset.get("core") or {}).get("待机"):
        standing = preset["core"]["待机"]
    elif row["id"] == "swordman_at" and preset.get("standing_frames"):
        standing = preset["standing_frames"]
    else:
        standing = CORE_STANDING.get(prefix, [0, 3])
    detect = "weapon_center" if cls == "fighter" else "visible_skin" if cls == "gunner" else "arm_end"
    return Skeleton(id=row["id"], name=row["name"], aliases=row.get("aliases", []), cls=cls, equipment=eq,
                    pack=f"sprite_character_{cls}_{eq}", prefix=f"sprite/character/{cls}/{eq}/avatar/", short=prefix,
                    frames=frames, body=body, order=tuple(order), figure=tuple(figure), cover=tuple(cover),
                    standing=standing, order_source=order_source, z=z,
                    weapon=dict(kind=row["weapon"], label=row.get("weapon_label"), layers=list(row["weapon_layers"])),
                    weapons={k: list(v) for k, v in row.get("equipment_layers", {}).items()}, hand_detect=detect)


# ---------------------------------------------------------------- client layers (read only)


class Layers:
    """layer_world / weapon_world like kit/source.py, for any skeleton, from the client's NPKs. Read only."""

    def __init__(self, skel, game):
        self.skel, self.game = skel, Path(game)
        self._archives = {}

    def _archive(self, pack, path):
        key = (pack, path)
        if key not in self._archives:
            from dnf_resources import ImgArchive
            row = _npk_rows(str(self.game / pack)).get(path)
            if row is None:
                raise KeyError(f"{pack} 里没有 {path}")
            with (self.game / pack).open("rb") as stream:
                stream.seek(row["offset"])
                self._archives[key] = ImgArchive(stream.read(row["length"]))
        return self._archives[key]

    def archive(self, layer):
        part = layer.split("/")[0]
        return self._archive(f"{self.skel.pack}_avatar_{part}.NPK", self.skel.prefix + layer + ".img")

    def weapon_archive(self, kind, layer):
        return self._archive(f"{self.skel.pack}_weapon_{kind}.NPK",
                             f"sprite/character/{self.skel.cls}/{self.skel.equipment}/weapon/{kind}/{layer}.img")

    @staticmethod
    def place(img, index):
        world = Image.new("RGBA", (CANVAS, CANVAS))
        if index >= img.count:
            return world
        frame = img.resolve(index)
        if frame["width"] > 1 and frame["height"] > 1:
            pic = img.image(index).convert("RGBA")
            x, y = frame["x"], frame["y"]
            if x < 0 or y < 0:  # kit/source.py would refuse; crop instead of failing
                pic = pic.crop((max(0, -x), max(0, -y), pic.width, pic.height))
                x, y = max(0, x), max(0, y)
            if x < CANVAS and y < CANVAS:
                world.alpha_composite(pic.crop((0, 0, min(pic.width, CANVAS - x), min(pic.height, CANVAS - y))), (x, y))
        return world

    def layer_world(self, layer, index):
        return self.place(self.archive(layer), index)

    def weapon_world(self, index, layer, kind=None):
        return self.place(self.weapon_archive(kind or self.skel.weapon["kind"], layer), index)

    def composite(self, index):
        world = Image.new("RGBA", (CANVAS, CANVAS))
        for layer in self.skel.order:
            world.alpha_composite(self.layer_world(layer, index))
        return world


@lru_cache(maxsize=64)
def _npk_rows(path):
    from dnf_resources import read_npk
    return {r["path"]: r for r in read_npk(Path(path))}


# ---------------------------------------------------------------- action groups and timing


def _preset(role_id, prefix, frames):
    assets = _kit_root() / "assets"
    if role_id == "swordman_at":
        preset = json.loads((assets / "fslayer_246.json").read_text("utf-8"))
    else:
        preset = json.loads((assets / "character_motions.json").read_text("utf-8")).get(prefix, {})
    return preset if preset.get("frames") == frames else {}


def _figure_mask(skel, source, i):
    from .source import solid
    mask = np.zeros((CANVAS, CANVAS), bool)
    for layer in skel.figure:
        mask |= np.asarray(source.layer_world(layer, i))[..., 3] > 0
    keep = np.zeros((CANVAS, CANVAS), bool)
    for layer in skel.order:
        if not layer.startswith("coat/"):
            keep |= np.asarray(source.layer_world(layer, i))[..., 3] > 0
    return solid(mask) | (mask & keep)


def auto_segments(skel, source):
    """kit/source.py draft_segments for any skeleton: cuts where the silhouette stops continuing."""
    from .source import CUT
    masks = [_figure_mask(skel, source, i) for i in range(skel.frames)]
    values = []
    for a, b in zip(masks, masks[1:]):
        best = 0.0
        for dx in range(-12, 13, 3):
            moved = np.roll(b, dx, 1)
            best = max(best, (a & moved).sum() / max((a | moved).sum(), 1))
        values.append(float(best))
    cuts = [0] + [i + 1 for i, v in enumerate(values) if v < CUT] + [skel.frames]
    return [(a, b - 1) for a, b in zip(cuts, cuts[1:])]


def stance(skel, source, slots):
    """Outline measures of a group of frames: n, height (median px), stance (feet span / height, median), bottom and top
    (row range, px), iou (lowest neighbour overlap) and standing (all within the TRIAL limits above)."""
    hs, ws, bots, tops, masks = [], [], [], [], []
    for i in slots:
        m = _figure_mask(skel, source, i)
        ys, xs = np.nonzero(m)
        if not len(ys):
            return dict(n=len(slots), standing=False, empty=True)
        top, bot = int(ys.min()), int(ys.max())
        h = bot - top + 1
        band = xs[ys >= bot - max(3, int(h * 0.06))]
        hs.append(h), ws.append((int(band.max()) - int(band.min()) + 1) / h), bots.append(bot), tops.append(top), masks.append(m)
    ious = [float((a & b).sum() / max((a | b).sum(), 1)) for a, b in zip(masks, masks[1:])]
    out = dict(n=len(slots), height=int(np.median(hs)), stance=round(float(np.median(ws)), 2), bottom=max(bots) - min(bots),
               top=max(tops) - min(tops), iou=round(min(ious), 2) if ious else 1.0)
    out["standing"] = len(slots) >= 3 and out["bottom"] <= STAND_BOTTOM and out["top"] <= STAND_TOP and out["iou"] >= STAND_IOU
    return out


def refine_core(skel, source, core, segments):
    """Check the shipped common groups of a class without a hand-written guide (character_motions.json "core", not verified
    frame by frame) against the client. The female priest's "待机" was her battle stance (wide lunge, fists up, frames 10-13)
    while the relaxed idle (frames 1-9) was left unnamed. Returns (core, notes, checks):

    - "待机" measured as a wide, lower standing loop and the frames before the first common group (cut where the outline stops
      continuing) measured as a narrow, taller standing loop: the first becomes "战斗待机", the second "待机" (inferred).
    - "待机" not a standing loop at all: the name is dropped, the frames go back to "待辨认" for the agent to name.
    - otherwise the preset stays, still marked as inferred by the caller.
    segments: [(start, end)] of the automatic split (slots). Nothing is written; the notes say what was measured."""
    core = {k: list(v) for k, v in (core or {}).items()}
    idle = core.get("待机")
    if not idle:
        return core, [], {}
    a, b = idle
    m = stance(skel, source, range(a, b + 1))
    checks = {"待机": m}
    notes = []
    first = min(v[0] for v in core.values())
    seg_end = next((e for s, e in segments or [] if s == 0), None)
    end = min(seg_end if seg_end is not None else first - 1, first - 1)
    rest = stance(skel, source, range(0, end + 1)) if end >= 2 else None
    if rest is not None:
        checks["before"] = rest
    if not m.get("standing"):
        core.pop("待机")
        notes.append(f"预设的“待机”（第 {a + 1}–{b + 1} 帧）测量下来不像站着的循环（脚底起伏 {m.get('bottom')} px、相邻轮廓重合 {m.get('iou')}），"
                     "改标“待辨认”，看总图后再命名。")
    elif (rest and rest.get("standing") and rest["stance"] < NARROW_STANCE and rest["height"] > m["height"] and "战斗待机" not in core
          and ((m["stance"] >= WIDE_STANCE and rest["stance"] < 0.75 * m["stance"])
               or (m["stance"] >= 2 * rest["stance"] and m["height"] <= CROUCH * rest["height"]))):
        core["战斗待机"] = [a, b]
        core["待机"] = [0, end]
        notes.append(f"推断：第 1–{end + 1} 帧是休闲待机（两脚距离/身高 {rest['stance']}，身高 {rest['height']} px，站着不动），"
                     f"第 {a + 1}–{b + 1} 帧是战斗站姿（{m['stance']}，{m['height']} px，脚分得开、人更矮），所以前者叫“待机”，后者叫“战斗待机”。"
                     "预设原来把后者叫“待机”；看总图确认。")
    else:
        notes.append(f"预设的“待机”（第 {a + 1}–{b + 1} 帧）测量像站着的循环（两脚距离/身高 {m['stance']}）。没有手写指南，仍要看总图确认。")
    return core, notes, checks


def class_clips(skel, source, clips=None):
    """(clips, info). The preset's clips when it has them; else new_character.py's split; or a project's own clips."""
    preset = _preset(skel.id, skel.short, skel.frames)
    if clips is not None:
        return clips, dict(source="project", version="project:" + _sha(clips), note="工程自己的 clips.json")
    if preset.get("clips"):
        name = "fslayer_246.json" if skel.id == "swordman_at" else f"character_motions.json[{skel.short}]"
        return [dict(c) for c in preset["clips"]], dict(source="preset", file=name, version="preset:" + _sha(preset["clips"]),
                                                       note="随工具发布的已核对分段")
    from new_character import plan_for, mark_inferred
    segments = auto_segments(skel, source)
    core, notes, checks = refine_core(skel, source, preset.get("core"), segments)
    out = mark_inferred(plan_for(dict(frames=skel.frames), dict(preset, core=core) if core else preset, segments), core)
    return out, dict(source="auto+core" if preset.get("core") else "auto", version="auto:" + _sha(dict(core=core, segments=segments)),
                     core=core, preset_core=preset.get("core"), core_notes=notes, core_checks=checks,
                     note="没有手写指南：常用段（待机/走路/跑步/跳跃）是随工具发布的预设加画面测量的推断，其余按画面连续性自动初分（“待辨认”），要看总图确认")


def groups_of(clips):
    groups = {}
    for clip in clips:
        groups.setdefault(clip.get("action") or clip["name"], []).extend(range(clip["start"], clip["end"] + 1))
    return groups


def ani_timing(skel, clips):
    """Playback sequences and delays from the workspace's historical ANI catalogue, labelled as a reference."""
    catalogue = _local("output/ani_workbench_v01/catalog.json")
    preset = _preset(skel.id, skel.short, skel.frames)
    per_slot = {}
    if preset.get("review_frames"):
        for slot, meta in preset["review_frames"].items():
            if isinstance(meta, dict) and isinstance(meta.get("delay_ms"), int):
                per_slot[int(slot)] = dict(delay_ms=meta["delay_ms"], source="preset")
    out = dict(client="本机 Script.pvf 未解析（加密格式），当前客户端的真实播放序列和时长读不到。", animations=[],
               source="preset" if per_slot else "none")
    if catalogue is None:
        out["reference"] = None
    else:
        st = catalogue.stat()
        out["reference"] = dict(path=str(catalogue), size=st.st_size, mtime_ns=st.st_mtime_ns)
        anims = _ani_entries(str(catalogue), st.st_size, st.st_mtime_ns, skel.id, skel.short, skel.cls, skel.equipment)
        if anims:
            out["source"] = "ani_history"
            out["reference"].update(label=anims[0]["label"], notice=anims[0]["notice"])
        slot_group = {}
        for name, slots in groups_of(clips).items():
            for s in slots:
                slot_group[s] = name
        delays = defaultdict(Counter)
        for a in anims:
            seq = a["sequence"]
            valid = all(0 <= s < skel.frames for s in seq)
            groups = []
            for s in seq:
                g = slot_group.get(s)
                if g and g not in groups:
                    groups.append(g)
            out["animations"].append(dict(name=a["name"], path=a["path"], sequence=seq, frames=[s + 1 for s in seq],
                                          delays_ms=a["delays"], loop=a["loop"], valid=valid, groups=groups))
            if valid:
                for s, d in zip(seq, a["delays"]):
                    if isinstance(d, int):
                        delays[s][d] += 1
        for s, c in delays.items():
            if s not in per_slot:
                per_slot[s] = dict(delay_ms=c.most_common(1)[0][0], source="ani_history", variants=sorted(c))
    out["per_slot"] = {str(k): v for k, v in sorted(per_slot.items())}
    out["note"] = {"ani_history": "社区 PVF 的历史 ANI 记录：可参考播放顺序和停顿，但不代表当前国服的时序或像素，没对上的段按资源槽顺序推断。",
                   "preset": "随工具发布的预设表里的每帧时长（历史资料），播放顺序按资源槽推断。",
                   "none": "推断：没有可读的 ANI，按资源槽顺序播放，预览每帧 100 毫秒。"}[out["source"]]
    return out


@lru_cache(maxsize=4)
def _ani_entries(path, size, mtime, role, short, cls, eq):
    data = json.loads(Path(path).read_text("utf-8"))
    sources = {s.get("id"): s for s in data.get("sources", []) if isinstance(s, dict)}
    body = re.compile(rf"(?i)character/{cls}/{eq}/avatar/skin/{short}_body%04d\.img$")
    folder = Path(path).parent / "animations"
    out = []
    for row in data.get("entries", []):
        if row.get("role") != role or row.get("category") != "character":
            continue
        if not any(body.search(str(img)) for img in row.get("images", [])):
            continue
        file = folder / f"{row['id']}.json"
        if not file.is_file():
            continue
        try:
            ani = json.loads(file.read_text("utf-8"))
        except ValueError:
            continue
        frames = [f for f in ani.get("frames", []) if body.search(str(f.get("imagePath", "")))]
        if not frames:
            continue
        src = sources.get(row.get("sourceId"), {})
        out.append(dict(name=row.get("name"), path=row.get("path"), sequence=[int(f["imageIndex"]) for f in frames],
                        delays=[f.get("delayMs") for f in frames], loop=bool(ani.get("loop")),
                        label=src.get("label") or row.get("sourceId"), notice=src.get("notice")))
    out.sort(key=lambda a: (min(a["sequence"]), a["name"] or ""))
    return out


# ---------------------------------------------------------------- per-group analysis


def _value(frame, name):
    p = (frame.get("parts") or {}).get(name) or {}
    return p.get("value") if p.get("visible") else None


def _xy(frame, name):
    v = _value(frame, name)
    if name == "weapon" and v:
        v = v["centre"]
    return v


def _feet_sides(rows):
    """Bottom/x per screen side when every frame has exactly two shoe pieces; else the lowest point; None if any frame has no
    shoe layer."""
    if all(len(r.get("feet") or []) == 2 for r in rows):
        return [dict(bottom=[r["feet"][k]["bottom"] for r in rows], x=[r["feet"][k]["x"] for r in rows]) for k in (0, 1)], True
    if all(r.get("feet") for r in rows):
        return [dict(bottom=[max(f["bottom"] for f in r["feet"]) for r in rows],
                     x=[float(np.mean([f["x"] for f in r["feet"]])) for r in rows])], False
    return None, False


def movement(values):
    """fixed / small / large / unknown for a list of [x, y] (or numbers); unknown when any frame has no value."""
    if not values or any(v is None for v in values):
        seen = sum(v is not None for v in values or [])
        return dict(kind="遮挡不可判", code="unknown", visible=seen, frames=len(values or []))
    arr = np.asarray(values, float)
    if arr.ndim == 1:
        arr = arr[:, None]
    rng = (arr.max(0) - arr.min(0)).tolist()
    r = max(rng)
    code = "fixed" if r == 0 else "small" if r <= SMALL_PX else "large"
    rel = (arr - arr[0]).round(1).tolist()
    out = dict(kind={"fixed": "固定", "small": "按相位小幅移动", "large": "大幅移动"}[code], code=code, range=[round(v, 1) for v in rng])
    if arr.shape[1] == 2:
        out.update(x=[v[0] for v in rel], y=[v[1] for v in rel])
    else:
        out.update(values=[v[0] for v in rel])
    return out


def _corr(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3 or np.ptp(a) < 2 or np.ptp(b) < 2:
        return None
    r = float(np.corrcoef(a, b)[0, 1])
    return None if np.isnan(r) else round(r, 2)


def pair_stats(a, b):
    """Pixel comparison of two RGBA frames: identical, near-identical, locally changed or different, with the numbers."""
    a, b = np.asarray(a), np.asarray(b)
    if np.array_equal(a, b):
        return dict(kind="identical", iou=1.0, changed=0, changed_ratio=0.0, changed_box=None, box_ratio=0.0)
    ma, mb = a[..., 3] > 0, b[..., 3] > 0
    union = ma | mb
    fig = int(union.sum())
    iou = float((ma & mb).sum() / fig) if fig else 1.0
    diff = (np.abs(a.astype(np.int16) - b.astype(np.int16)).max(2) > PIXEL_DIFF) & union
    changed = int(diff.sum())
    ratio = changed / fig if fig else 0.0
    cb, fb = tracks.box(diff, 1), tracks.box(union, 1)
    box_ratio = ((cb[2] - cb[0]) * (cb[3] - cb[1]) / max(1, (fb[2] - fb[0]) * (fb[3] - fb[1]))) if cb and fb else 0.0
    kind = "near" if ratio <= NEAR_CHANGED else "local" if ratio <= LOCAL_CHANGED and box_ratio <= LOCAL_BOX else "different"
    out = dict(kind=kind, iou=round(iou, 4), changed=changed, changed_ratio=round(ratio, 4), changed_box=cb,
               box_ratio=round(box_ratio, 3))
    if kind != "near" and fb:
        shift, best = _best_shift(a, b, fb)
        if shift and best <= NEAR_CHANGED:
            out.update(kind="shifted", shift=[-shift[0], -shift[1]], shifted_ratio=round(best, 4))  # b = a moved by shift
    return out


def _best_shift(a, b, fb, reach=SHIFT):
    """The whole-picture move of b (within reach px) that makes it closest to a, and the changed share after it: the same
    drawing moved a pixel or two (idle bobbing done by moving one picture) shows up here, not as a new pose."""
    x0, y0, x1, y1 = max(0, fb[0] - reach), max(0, fb[1] - reach), min(a.shape[1], fb[2] + reach), min(a.shape[0], fb[3] + reach)
    ca = a[y0:y1, x0:x1].astype(np.int16)
    best, where = None, None
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            if not dx and not dy:
                continue
            sy0, sx0 = y0 - dy, x0 - dx
            if sy0 < 0 or sx0 < 0 or sy0 + (y1 - y0) > b.shape[0] or sx0 + (x1 - x0) > b.shape[1]:
                continue
            cb = b[sy0:sy0 + (y1 - y0), sx0:sx0 + (x1 - x0)].astype(np.int16)
            union = (ca[..., 3] > 0) | (cb[..., 3] > 0)
            n = int(union.sum())
            if not n:
                continue
            ratio = float(((np.abs(ca - cb).max(2) > PIXEL_DIFF) & union).sum() / n)
            if best is None or ratio < best:
                best, where = ratio, (dx, dy)
    return where, best if best is not None else 1.0


def _phases(slots, steps, delays):
    """Wind-up / charge / strike / recovery / hold candidates of a one-shot action from its speed and pauses. Inferred."""
    n = len(slots)
    if n < 3 or not steps:
        return dict(note="帧数太少，不分阶段", candidates=[])
    speed = np.asarray(steps, float)
    top = float(speed.max())
    if top <= 0:
        return dict(note="整组几乎不动（定格类）", candidates=[dict(phase="定格", frames=[slots[0] + 1, slots[-1] + 1])])
    calm = speed <= max(0.25 * top, 1.0)
    hold = {k for k in range(n) if ((k == 0 or calm[k - 1]) and (k == n - 1 or calm[k])) or (delays[k] or 0) >= HOLD_MS}
    peak = int(np.argmax(speed))
    rise = next((k for k in range(len(speed)) if speed[k] > 0.5 * top), peak)
    tail = n                     # the trailing still frames: the hold at the end
    while tail - 1 > peak + 1 and tail - 1 in hold:
        tail -= 1
    labels = []
    for k in range(n):
        if rise <= k <= peak + 1:
            labels.append("挥击")
        elif k >= tail:
            labels.append("定格")
        elif k < rise:
            labels.append("蓄力" if k in hold and k > 0 else "起手")
        else:
            labels.append("收招")
    out = []
    for k, label in enumerate(labels):
        if out and out[-1]["phase"] == label:
            out[-1]["frames"].append(slots[k] + 1)
        else:
            out.append(dict(phase=label, frames=[slots[k] + 1]))
    for item in out:
        item["frames"] = [item["frames"][0], item["frames"][-1]] if len(item["frames"]) > 1 else item["frames"]
    return dict(note="推断：按相邻帧的轮廓变化和躯干/武器位移找最快的一步（挥击）和停顿（蓄力、定格），时长有 ANI 资料时停留 ≥200ms 也算停顿",
                speed=[round(v, 1) for v in speed], candidates=out)


STAND_PART_PX = 6   # TRIAL px: head and torso of an unnamed standing group move at most this much


def _standing_like(parts, support):
    """Feet on the ground in every frame, the torso (and the head where it is seen) within STAND_PART_PX, the figure height
    within 8 px. A face hidden in some frame is no evidence either way."""
    if not support or any(s.get("state") != "ground" for s in support):
        return False
    for key in ("torso", "head"):
        p = parts.get(key) or {}
        if p.get("code") == "unknown":
            if key == "torso":
                return False
            continue
        if max(p.get("range") or [99]) > STAND_PART_PX:
            return False
    h = parts.get("height") or {}
    return h.get("code") != "unknown" and max(h.get("range") or [99]) <= 8


def _timing_label(sources):
    have = {s for s in sources if s}
    if not have:
        return "推断：资源槽顺序，每帧 100ms 预览"
    words = dict(preset="预设表（历史资料）", ani_history="ANI 历史参考")
    text = "、".join(words.get(s, s) for s in sorted(have))
    return text + ("" if None not in sources else "；部分帧没有时长资料，按 100ms 预览")


def analyse_group(name, slots, frames, images, rule, ground, timing):
    """Motion patterns of one action from its per-frame tracks (frames: {slot: measurement}) and composites (images)."""
    rows = [frames[s] for s in slots]
    parts = {}
    for key, label in (("head", "脸层中心（头部代理）"), ("torso", "上衣层中心（躯干代理）"),
                       ("neck_shoulder", "上衣上沿（颈肩轮廓代理）"), ("hip", "下装上沿（腰髋轮廓代理）"),
                       ("weapon", "武器层中心"), ("lean", "身体倾斜（度，轮廓代理）")):
        vals = [_xy(r, key) for r in rows]
        m = movement(vals)
        m["label"] = label
        m["source"] = sorted({((r.get("parts") or {}).get(key) or {}).get("source", "unknown") for r in rows})
        parts[key] = m
    notes = []
    t, n = parts["torso"], parts["neck_shoulder"]
    if t["code"] != "unknown" and n["code"] != "unknown" and max(t["range"]) > 3 * max(n["range"]) + 2:
        notes.append("上衣层中心起伏远大于上衣上沿：多半是衣摆或袖子伸缩，不是身体在动；看躯干节奏以颈肩和头为准。")
    height = [((r.get("parts") or {}).get("size") or {}).get("value") for r in rows]
    parts["height"] = dict(movement([h["height"] if h else None for h in height]), label="人物外框高度")
    sides, two = _feet_sides(rows)
    feet = []
    if sides is None:
        feet.append(dict(side="脚", kind="遮挡不可判", code="unknown", note="有的帧没有鞋层"))
    else:
        for k, s in enumerate(sides):
            m = movement([[x, b] for x, b in zip(s["x"], s["bottom"])])
            m.update(side=("画面左" if k == 0 else "画面右") if two else "最低点", bottom=[int(v) for v in s["bottom"]])
            feet.append(m)
    # Parts moving together or against each other (y, and x of the feet).
    series = {k: [v[1] for v in [_xy(r, k) for r in rows]] for k in ("head", "torso", "hip", "weapon")
              if all(_xy(r, k) is not None for r in rows)}
    if sides is not None and two:
        series["画面左脚"], series["画面右脚"] = sides[0]["bottom"], sides[1]["bottom"]
        xs = dict(画面左脚=sides[0]["x"], 画面右脚=sides[1]["x"])
    else:
        xs = {}
    names = dict(head="头", torso="躯干", hip="腰髋", weapon="武器")
    relations = []
    keys = list(series)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            r = _corr(series[a], series[b])
            if r is not None and abs(r) >= SYNC_R:
                relations.append(dict(a=names.get(a, a), b=names.get(b, b), axis="y", r=r, relation="同步" if r > 0 else "反向"))
    if len(xs) == 2:
        r = _corr(xs["画面左脚"], xs["画面右脚"])
        if r is not None and abs(r) >= SYNC_R:
            relations.append(dict(a="画面左脚", b="画面右脚", axis="x", r=r, relation="同步" if r > 0 else "反向"))
    # Support and airborne frames against the class's standing ground line.
    support = []
    air_px = rule["thresholds"]["airborne_px"]
    for s, r in zip(slots, rows):
        fs = r.get("feet") or []
        if not fs or ground is None:
            support.append(dict(frame=s + 1, state="unknown"))
            continue
        low = max(f["bottom"] for f in fs)
        on = [("画面左" if k == 0 else "画面右") if len(fs) == 2 else f"第{k + 1}块" for k, f in enumerate(fs)
              if f["bottom"] >= ground - 2]
        support.append(dict(frame=s + 1, state="airborne" if low < ground - air_px else "ground", lift=int(ground - low), on=on))
    runs = []
    for item in support:
        if runs and runs[-1]["state"] == item["state"]:
            runs[-1]["frames"][1] = item["frame"]
        else:
            runs.append(dict(state=item["state"], frames=[item["frame"], item["frame"]]))
    # Pixel similarity: neighbours, the loop seam, repeats anywhere in the group.
    steps = [pair_stats(images[k], images[k + 1]) for k in range(len(slots) - 1)]
    for k, st in enumerate(steps):
        st["frames"] = [slots[k] + 1, slots[k + 1] + 1]
    by_sha = defaultdict(list)
    for s, r in zip(slots, rows):
        by_sha[r.get("sha")].append(s + 1)
    repeats = [v for k, v in by_sha.items() if k and len(v) > 1]
    loop = bool(rule["loop"])
    loop_source = rule["loop_source"]
    cover = []
    for a in timing.get("animations", []):
        common = set(a["sequence"]) & set(slots)
        if not a["valid"] or not common:
            continue
        how = "same" if set(a["sequence"]) == set(slots) else "inside" if set(a["sequence"]) < set(slots) else \
            "covers" if set(slots) < set(a["sequence"]) else "overlaps"
        cover.append(dict(name=a["name"], how=how, loop=a["loop"], frames=a["frames"], delays_ms=a["delays_ms"]))
    ani = sorted((a for a in timing.get("animations", []) if a["valid"] and set(a["sequence"]) == set(slots)),
                 key=lambda a: (str(a["name"]).split(".")[0] not in BASIC_ANI, str(a["name"])))
    cover.sort(key=lambda a: (("same", "covers", "inside", "overlaps").index(a["how"]), str(a["name"]).split(".")[0] not in BASIC_ANI))
    if ani:
        loop, loop_source = ani[0]["loop"], f"ANI 历史参考 {ani[0]['name']}"
    seam = None
    if loop and len(slots) > 2:
        seam = pair_stats(images[-1], images[0])
        seam["frames"] = [slots[-1] + 1, slots[0] + 1]
        worst = max((st["changed_ratio"] for st in steps), default=0.0)
        head = [_xy(r, "head") for r in rows]
        seam["head_step"] = None if head[0] is None or head[-1] is None else \
            [round(head[0][0] - head[-1][0], 1), round(head[0][1] - head[-1][1], 1)]
        seam["smooth"] = seam["changed_ratio"] <= worst * 1.2 + 0.01
        seam["note"] = "接缝的轮廓变化不大于组内相邻帧（测量，阈值试验）" if seam["smooth"] else "接缝变化比组内任何相邻两帧都大：首尾可能不是一个循环，或原版循环本身有跳变，看图确认"
    delays = [(timing.get("per_slot") or {}).get(str(s), {}).get("delay_ms") for s in slots]
    speed = []
    for k in range(len(slots) - 1):
        v = steps[k]["changed_ratio"] * 100
        for key in ("torso", "weapon"):
            a, b = _xy(rows[k], key), _xy(rows[k + 1], key)
            if a is not None and b is not None:
                v += float(np.hypot(b[0] - a[0], b[1] - a[1]))
        speed.append(v)
    phases = None if loop else _phases(slots, speed, delays)
    if phases and str(name).startswith("待辨认") and _standing_like(parts, support):
        # An unnamed group that stands and barely moves (an idle or a gesture) is not an attack: no wind-up/strike labels.
        phases = dict(note="整组站着、只有小幅动作（像待机类循环或站姿小动作，推断），不按攻击分起手/挥击/收招", candidates=[])
    half = None
    if rule["family"] in ("walk", "run") and len(slots) >= 4 and len(slots) % 2 == 0:
        h = len(slots) // 2
        head = [_xy(r, "head") for r in rows]
        if all(v is not None for v in head):
            half = dict(head_y_diff=max(abs(head[k][1] - head[k + h][1]) for k in range(h)),
                        pixels=[pair_stats(images[k], images[k + h])["kind"] for k in range(h)])
    counts = Counter(st["kind"] for st in steps)
    return dict(action=name, slots=slots, frames=[s + 1 for s in slots], family=rule["family"], family_label=rule["family_label"],
                loop=loop, loop_source=loop_source, named=not str(name).startswith("待辨认"), airborne_px=air_px, ground_y=ground,
                parts=parts, feet=feet, relations=relations, support=support, support_runs=runs,
                similarity=dict(steps=steps, counts=dict(counts), repeats=repeats, seam=seam,
                                thresholds=dict(near=NEAR_CHANGED, local=LOCAL_CHANGED, local_box=LOCAL_BOX, pixel=PIXEL_DIFF, trial=True)),
                half_cycles=half, phases=phases, delays_ms=delays, ani=cover[:8], notes=notes,
                timing=_timing_label([(timing.get("per_slot") or {}).get(str(s), {}).get("source") for s in slots]))


# ---------------------------------------------------------------- the whole skeleton


def _layer_table(skel, frames):
    """Per layer: draw index, z, how many frames draw it, and the share of its pixels later layers cover (sampled)."""
    total = defaultdict(int)
    drawn = defaultdict(int)
    for r in frames.values():
        for layer, n in (r.get("areas") or {}).items():
            total[layer] += n
            drawn[layer] += n > 0
    out = []
    for k, layer in enumerate(skel.order):
        part, name = layer.split("/")
        out.append(dict(layer=layer, part=part, letter=name[-1] if part != "skin" else None, draw_index=k, z=skel.z.get(layer),
                        frames_drawn=drawn.get(layer, 0), pixels=total.get(layer, 0)))
    return out


def _occlusion(skel, source, sample):
    """Share of each layer's pixels covered by layers drawn after it, over a few standing frames."""
    cover = defaultdict(list)
    for i in sample:
        alphas = [np.asarray(source.layer_world(layer, i))[..., 3] > 0 for layer in skel.order]
        above = np.zeros((CANVAS, CANVAS), bool)
        for layer, a in zip(reversed(skel.order), reversed(alphas)):
            n = int(a.sum())
            if n:
                cover[layer].append(float((a & above).sum() / n))
            above |= a
    return {layer: round(float(np.mean(v)), 3) for layer, v in cover.items()}


def _other_layers(skel, game):
    """Base-costume layers of every part, including those the projects leave out (belt, neck, cap, effects)."""
    out = {}
    for part in PARTS:
        if part == "skin":
            continue
        try:
            names, counts = _layer_names(game, skel.pack, part, skel.short, 0)
        except (OSError, ValueError, IndexError) as exc:
            out[part] = [dict(error=f"读不了 {skel.pack}_avatar_{part}.NPK：{exc}")]
            continue
        out[part] = [dict(name=n, frames=counts[n], in_order=f"{part}/{n}" in skel.order) for n in sorted(counts)]
    return out


def compute(skel, source, game, clips=None, log=None, motion_cache=None, timing=None):
    """The class profile (not cached here). source: a Layers-like reader. game: the client folder (fingerprints only).
    timing: playback data to use instead of looking it up (tests)."""
    from . import motion as kmotion
    t0 = time.time()
    rules = kmotion.load_rules()
    clip_list, clip_info = class_clips(skel, source, clips)
    groups = groups_of(clip_list)
    timing = timing if timing is not None else ani_timing(skel, clip_list)
    cache_dir = Path(motion_cache) if motion_cache else Path(_env().WORK) / "kb" / "motion"
    frames, info = tracks.original_tracks(skel, source, game, cache_dir, log=log)
    standing = list(range(skel.standing[0], skel.standing[1] + 1))
    ground_values = [frames[i]["shoe_bottom"] for i in standing if frames[i].get("shoe_bottom") is not None]
    ground = int(np.median(ground_values)) if ground_values else None
    data = {"class": skel.cls, "equipment": skel.equipment, "frames": skel.frames}
    results = []
    for name, slots in groups.items():
        rule = kmotion.rules_for(name, data, rules)
        images = [np.asarray(source.composite(s)) for s in slots]
        g = analyse_group(name, slots, frames, images, rule, ground, timing)
        g["tier"] = kmotion.review_for(name)["tier"]
        results.append(g)
    by_sha = defaultdict(list)
    for s, r in frames.items():
        by_sha[r.get("sha")].append(s + 1)
    repeats = sorted((v for k, v in by_sha.items() if k and len(v) > 1), key=lambda v: v[0])
    seen = defaultdict(int)
    for r in frames.values():
        for key, p in (r.get("parts") or {}).items():
            seen[key] += bool(p.get("visible"))
    sample = standing[:2]
    layers = _layer_table(skel, frames)
    occ = _occlusion(skel, source, sample)
    for row in layers:
        row["covered_by_later"] = occ.get(row["layer"])
    preset = _preset(skel.id, skel.short, skel.frames)
    grips = {}
    for slot, meta in (preset.get("review_frames") or {}).items():
        if isinstance(meta, dict) and "grip" in meta:
            grips[slot] = dict(value=meta["grip"], source="template", confidence="high",
                               method=f"预设表人工核对的握点（{(preset.get('weapon') or {}).get('kind')}）")
    named = [g for g in results if g["named"]]
    return dict(
        schema=1, version=VERSION, tracks_version=tracks.VERSION, rules_version=rules["version"],
        skeleton=skel.key,
        class_info=dict(id=skel.id, name=skel.name, aliases=skel.aliases, cls=skel.cls, equipment=skel.equipment, prefix=skel.short,
                        frames=skel.frames, body=skel.body, standing=skel.standing, ground_y=ground,
                        shared=f"{skel.name}的各个转职（{'、'.join(skel.aliases) or '无别名'}）共用这一套人物骨架、动作帧和时装图层；"
                               "转职差别在技能特效和 growtype 包里，换外观会影响所有转职。",
                        growtype=sorted(p.name for p in Path(game).glob(f"{skel.pack}_growtype*.NPK")) if game else []),
        equipment=dict(default=skel.weapon, kinds=[dict(kind=k, layers=v) for k, v in skel.weapons.items()],
                       hand_detect=skel.hand_detect),
        layers=dict(order=list(skel.order), order_source=skel.order_source, items=layers, base=_other_layers(skel, game),
                    note={"kb_z": "绘制顺序来自资源库里的游戏 z 值", "preset": "绘制顺序来自已核对的预设",
                          "guess": "绘制顺序是 patch.py init 的通用猜测（没有资源库 z 值），看总图核对"}[skel.order_source]
                    + "；covered_by_later 是该层像素被后画图层盖住的比例（站立帧抽样）。武器层的前后由游戏按字母层插入，这里不推断。"),
        clips=dict(info=clip_info, list=clip_list, groups=len(groups), named=len(named), unnamed=len(groups) - len(named),
                   mapping="玩家/工作台帧号 = 资源槽 + 1；资源槽顺序不等于播放顺序（见 timing）"),
        timing=timing,
        grips_template=grips,
        visibility={k: round(v / max(1, len(frames)), 3) for k, v in sorted(seen.items())},
        repeated_frames=repeats,
        groups=results,
        frames={str(k): v for k, v in sorted(frames.items())},
        motion_cache=info,
        separation="这里只有职业共性（原版测量）；角色个性、Agent 标注和审核结论在各工程的 design/<id>/motion/ 里，不写进职业资料。",
        seconds=round(time.time() - t0, 1))


# ---------------------------------------------------------------- cache


def fingerprint(skel, game, clips_version):
    """What the profile depends on: survey, track and rules versions, the client files, the groups, the ANI reference."""
    from . import motion as kmotion
    ref = _local("output/ani_workbench_v01/catalog.json")
    st = ref.stat() if ref else None
    kb = Path(_env().WORK) / "kb" / "kb.sqlite"
    return _sha(dict(version=VERSION, tracks=tracks.VERSION, client=tracks.fingerprint(skel, game), clips=clips_version,
                     rules=kmotion.load_rules()["version"], ani=[st.st_size, st.st_mtime_ns] if st else None,
                     order=list(skel.order), order_source=skel.order_source, kb=kb.is_file()))


def class_version(skel):
    """The action-group version of the class itself: the shipped preset's hash, or "auto" (the split then depends on the
    client, which the fingerprint covers)."""
    preset = _preset(skel.id, skel.short, skel.frames)
    if preset.get("clips"):
        return "preset:" + _sha(preset["clips"])
    return "auto:" + _sha(dict(core=preset.get("core"), cut="client"))


def _norm_clips(clips):
    return [dict(name=c.get("name"), action=c.get("action") or c.get("name"), start=int(c["start"]), end=int(c["end"])) for c in clips]


def _same_clips(a, b):
    return _norm_clips(a) == _norm_clips(b)


def cache_path(work, skel, clips_version):
    tag = "" if not clips_version.startswith("project:") else "__" + clips_version.split(":", 1)[1][:8]
    return Path(work) / "kb" / "classes" / f"{skel.key}{tag}.json"


def read_cache(path, fp):
    path = Path(path)
    if not path.is_file():
        return None, "missing"
    try:
        data = json.loads(path.read_text("utf-8"))
    except ValueError:
        return None, "broken"
    if data.get("fingerprint") != fp:
        return data, "stale"
    return data, "hit"


def write_cache(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    tmp.replace(path)
    return path


def survey(row, game, work=None, clips=None, refresh=False, log=None, skel=None, source=None, timing=None):
    """The profile of one class (a character_catalog row), from the cache when still valid. Adds cache= hit | computed.
    skel/source/timing replace the client lookups (tests with synthetic layers)."""
    work = Path(work or _env().WORK)
    skel = skel or skeleton(row, game)
    source = source or Layers(skel, game)
    version = class_version(skel)
    if clips is not None:
        # A project that kept the class's own groups (most do) shares the class profile.
        fp = fingerprint(skel, game, version)
        data, state = read_cache(cache_path(work, skel, version), fp)
        if state == "hit" and not refresh and _same_clips(data["clips"]["list"], clips):
            data["cache"] = dict(state="hit", path=str(cache_path(work, skel, version)), shared="class")
            return data
        version = "project:" + _sha(_norm_clips(clips))
    fp = fingerprint(skel, game, version)
    path = cache_path(work, skel, version)
    data, state = read_cache(path, fp)
    if state == "hit" and not refresh:
        data["cache"] = dict(state="hit", path=str(path))
        return data
    t0 = time.time()
    data = compute(skel, source, game, clips=clips, log=log, motion_cache=work / "kb" / "motion", timing=timing)
    data.update(fingerprint=fp, clips_version=version)
    write_cache(path, data)
    data["cache"] = dict(state="computed" if state == "missing" else f"recomputed ({state})", path=str(path),
                         seconds=round(time.time() - t0, 1))
    return data


# ---------------------------------------------------------------- readable summary


def _fmt(v):
    return "[" + ",".join(str(int(x)) if float(x).is_integer() else str(x) for x in v) + "]"


def group_text(g):
    lines = [f"{g['action']}（第 {g['frames'][0]}–{g['frames'][-1]} 帧，{len(g['slots'])} 帧，{g['family_label']}，"
             f"{'循环' if g['loop'] else '单次'}{'，循环与否按动作名推断' if 'family' in g['loop_source'] else '' if g['loop_source'] in ('class', 'project') else '，' + g['loop_source']}）"]
    for key in ("head", "torso", "neck_shoulder", "hip", "weapon"):
        p = g["parts"][key]
        if p["code"] == "unknown":
            if key == "weapon" and not p.get("visible"):
                continue
            lines.append(f"  {p['label']}：遮挡不可判（{p.get('visible', 0)}/{p.get('frames', 0)} 帧可见）")
        else:
            lines.append(f"  {p['label']}：{p['kind']}" + (f"，x {_fmt(p['x'])} y {_fmt(p['y'])}" if "x" in p else ""))
    for note in g.get("notes") or []:
        lines.append("  注意：" + note)
    lean = g["parts"]["lean"]
    if lean["code"] != "unknown":
        lines.append(f"  身体倾斜：{lean['kind']}，相对首帧 {_fmt(lean['values'])} 度")
    for f in g["feet"]:
        if f.get("code") == "unknown":
            lines.append(f"  脚：遮挡不可判（{f.get('note', '')}）")
        else:
            dx = f["range"][0]
            lines.append(f"  {f['side']}脚底 y {_fmt(f['bottom'])}（{f['kind']}" + (f"，x 变化 {dx:g}px" if dx else "") + "）")
    if g["relations"]:
        lines.append("  联动：" + "；".join(f"{r['a']}与{r['b']} {r['axis']} {r['relation']}（r={r['r']}）" for r in g["relations"]))
    air = [r for r in g["support_runs"] if r["state"] == "airborne"]
    if air:
        lines.append("  腾空候选（最低的脚底高于站立地面线 " + str(g.get("airborne_px", 4)) + "px 以上）：" + "、".join(f"第 {a}–{b} 帧" if a != b else f"第 {a} 帧" for a, b in (r["frames"] for r in air)))
    elif all(r["state"] == "ground" for r in g["support_runs"]):
        lines.append("  支撑：全程着地")
    sim = g["similarity"]
    c = sim["counts"]
    lines.append(f"  相邻帧：完全相同 {c.get('identical', 0)}、近似 {c.get('near', 0)}、同一画面整体平移 {c.get('shifted', 0)}、"
                 f"仅局部变化 {c.get('local', 0)}、明显不同 {c.get('different', 0)}"
                 + (f"；同一画面重复出现 {sim['repeats']}" if sim["repeats"] else ""))
    if sim["seam"]:
        s = sim["seam"]
        lines.append(f"  循环接缝（第 {s['frames'][0]}→{s['frames'][1]} 帧）：{s['kind']}，变化 {s['changed_ratio']:.1%}，"
                     + ("平滑" if s["smooth"] else "比相邻帧都大，看图"))
    if g["half_cycles"]:
        lines.append(f"  两个半周期：头部高度最大差 {g['half_cycles']['head_y_diff']}px，像素对比 {g['half_cycles']['pixels']}")
    if g["phases"] and g["phases"].get("candidates"):
        lines.append("  阶段候选（推断）：" + "；".join(f"{p['phase']} {p['frames'][0]}" + (f"–{p['frames'][-1]}" if len(p['frames']) > 1 else "")
                                                for p in g["phases"]["candidates"]))
    if g.get("ani"):
        words = dict(same="正好是这一组", inside="在这一组里", covers="包含这一组", overlaps="和这一组部分重叠")
        lines.append("  ANI 历史参考：" + "；".join(f"{a['name']}（{words[a['how']]}，{'循环' if a['loop'] else '单次'}，播放 {_fmt(a['frames'])}）"
                                                for a in g["ani"][:4]))
    lines.append(f"  时序：{g['timing']}" + (f"，每帧 {_fmt([d if d is not None else 0 for d in g['delays_ms']])} ms"
                                           if any(d is not None for d in g["delays_ms"]) else ""))
    return "\n".join(lines)


def summary_text(profile, groups=None):
    ci = profile["class_info"]
    head = [f"{ci['name']}（{ci['id']}，{ci['prefix']}，{ci['frames']} 帧）原版动作摘要",
            f"坐标：500×500 世界坐标，x 向右 y 向下；脚和手按画面左右，不代表角色左右。站立地面线 y={ci['ground_y']}。",
            f"分段：{profile['clips']['info']['note']}（{profile['clips']['named']} 组已命名，{profile['clips']['unnamed']} 组待辨认）",
            f"时序：{profile['timing']['note']}",
            f"图层：{profile['layers']['note']}",
            "部位来源：脸层/上衣层/武器层中心 = layer_centre；颈肩、腰髋、脚底、手、倾斜 = contour_proxy；没有真实关节。"]
    body = [group_text(g) for g in profile["groups"] if groups is None or g["action"] in groups]
    return "\n".join(head) + "\n\n" + "\n\n".join(body)
