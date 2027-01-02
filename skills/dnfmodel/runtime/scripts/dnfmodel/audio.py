"""Voice lines and sound effects: what the class has in the client, new audio from any provider, processing and packing.

Verified facts this module relies on (2026-12, local client):
- Character sounds are Ogg Vorbis at the individual slot's rate and channel count, inside SoundPacks/sounds_char_<folder>[_effect|_weapon].npk,
  the same NeoplePack_Bill container as image packs. Internal paths look like sounds/char/swordman_f/sw_1atk_01.ogg.
- <game>/audio.xml maps tags to files: VOICE for character voice, EFFECT for sound effects.

Confirmed in game by the player on 2026-12-23: a pack with its own file name in SoundPacks, holding the official internal
paths, overrides the original (female mage normal attacks wz_atk_01~03). Other classes and categories are untested, so a
packed file is still an offline result; every manifest keeps "generated", "built" and "ingame_verified" apart.

The CLI and the workbench's voice page edit the same manifest: every read-change-write of it holds `_lock(design)`.

Providers share one interface (generate -> a file on disk). ElevenLabs is optional; local files, a command template and a
mock for tests work without any account. Paid calls (ElevenLabs, or a command marked --paid) pass
secrets.require_paid_ok before the provider is even created, and are logged to design/<id>/costs.jsonl.

A sound path is checked against the local client's SoundPacks and against the project's class: a sounds/char/<folder>/
path must be in the class's own folder. A path the client does not have, or another class's path, is only accepted with
--custom-path, kept as path_verified=False (with target_problem) in the manifest, packing refuses it unless --custom-path is
given again, and it never counts toward the module being done.

Ogg Vorbis needs a working encoder: FFmpeg with libvorbis (DNFMODEL_FFMPEG, `audio provider --ffmpeg`, PATH or the WinGet
link folder), else PyAV's own vorbis encoder if a real 0.1 s encode works. `encoder()` probes by encoding, not by listing.
"""
from __future__ import annotations

import functools
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from . import secrets
from .common import UserError, append_jsonl, env, now, out_dir, patch_data, project, read_json, write_json

SAMPLE_RATE = 44100
FOLDERS = {"swordman": "swordman", "swordman_at": "swordman_f", "fighter": "fighter", "fighter_at": "fighter_m",
           "gunner": "gunner", "gunner_at": "gunner_f", "mage": "wizard", "mage_at": "wizard_m", "priest": "priest",
           "priest_at": "priest_f", "thief": "thief", "knight": "knight", "demoniclancer": "demonic_lancer",
           "gunblader": "gunblader", "archer": "archer", "imperialknight": "imperial_knight", "creator": "creator",
           "darkknight": "darkknight"}
CATEGORY_RULES = (
    ("voice", "normal_attack", "普通攻击", r"(^|_)\d?atk|attack|dashatk|jumpatk"),
    ("voice", "hit", "受击", r"(^|_)dmg|damage|hurt"),
    ("voice", "death", "死亡", r"(^|_)die(_|\.|$)|(^|_)(death|dead)(_\d+)?(\.|$)"),
    ("voice", "awakening", "觉醒", r"_(ac|aq[23])_|awak|kakusei|ultimate|final|_3rd|2nd_|3rd_"),
    ("voice", "buff", "Buff", r"buff"),
    ("voice", "skill", "技能语音", r"."),
)
SFX_RULES = (("sfx", "weapon", "武器挥动与命中", r"/weapon/"), ("sfx", "sfx_hit", "命中音效", r"hit"),
             ("sfx", "sfx_skill", "技能音效", r"."))
CATEGORY_LABEL = {"normal_attack": "普通攻击", "hit": "受击", "death": "死亡", "awakening": "觉醒", "buff": "Buff",
                  "skill": "技能语音", "weapon": "武器挥动与命中", "sfx_hit": "命中音效", "sfx_skill": "技能音效"}


# ---------------------------------------------------------------- the client's sounds


def _game_root():
    from dnf_paths import require_game
    return require_game().parent


def sound_folder(class_id):
    folder = FOLDERS.get(class_id)
    if not folder:
        raise UserError(f"还没有 {class_id} 的音效目录映射。")
    return folder


def ogg_info(data):
    """Duration and format of an Ogg Vorbis file from its headers and last page, without decoding."""
    if data[:4] != b"OggS":
        return None
    pos = data.find(b"\x01vorbis")
    if pos < 0 or pos + 16 > len(data):
        return None
    channels = data[pos + 11]
    rate = int.from_bytes(data[pos + 12:pos + 16], "little")
    last = data.rfind(b"OggS")
    if not rate or not channels or last + 14 > len(data):
        return None
    granule = int.from_bytes(data[last + 6:last + 14], "little", signed=True)
    seconds = granule / rate if rate and granule > 0 else None
    return dict(rate=rate, channels=channels, seconds=round(seconds, 3) if seconds else None)


def _audio_xml(game_root):
    """({file: [{tag, kind}]}, [(id, [file, ...])]): the tags of every sound file and the sets the game picks from at random."""
    path = game_root / "audio.xml"
    if not path.is_file():
        return {}, []
    tags, files, sets = {}, {}, []
    for event, elem in ET.iterparse(path, events=("end",)):
        if elem.tag == "ITEM":
            continue  # read by its parent RANDOM below, which clears it
        if elem.tag in ("VOICE", "EFFECT", "UNINTERRUPTED_EFFECT") and elem.get("FILE"):
            file = elem.get("FILE").replace("\\", "/").lower()
            tags.setdefault(file, []).append(dict(tag=elem.get("ID"), kind=elem.tag))
            files[elem.get("ID")] = file
        elif elem.tag == "RANDOM":
            sets.append((elem.get("ID") or "", [i.get("TAG") for i in elem.findall("ITEM")]))
        elem.clear()
    return tags, [(name, [files[t] for t in items if t in files]) for name, items in sets]


def classify(path, kind):
    name = path.rsplit("/", 1)[-1].lower()
    if kind == "VOICE":
        for group, cat, label, pattern in CATEGORY_RULES:
            if re.search(pattern, name):
                return group, cat
    for group, cat, label, pattern in SFX_RULES:
        if re.search(pattern, path.lower()):
            return group, cat
    return "sfx", "sfx_skill"


_CATALOGS = {}


def catalog(class_id, with_duration=True):
    """Every sound file of a class in the local client with its tag, category and duration, plus random_groups: the
    audio.xml RANDOM sets inside the class's folder. Kept in memory until a client file changes; treat rows as read only."""
    from dnf_paths import GamePathError
    folder = sound_folder(class_id)
    try:
        root = _game_root()
    except GamePathError as exc:
        raise _client_error(exc) from exc
    packs = sorted((root / "SoundPacks").glob(f"sounds_char_{folder}*.npk"))
    packs = [p for p in packs if re.fullmatch(rf"sounds_char_{re.escape(folder)}(_effect|_weapon)?\.npk", p.name, re.I)]
    if not packs:
        raise UserError(f"在 {root / 'SoundPacks'} 中没有找到 sounds_char_{folder}*.npk。")
    sources = [p for p in (root / "audio.xml", *packs) if p.is_file()]
    stamp = [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in sources]
    kept = _CATALOGS.get((class_id, with_duration))
    if kept and kept[0] == stamp:
        return dict(kept[1])
    tags, random_sets = _audio_xml(root)
    from dnf_resources import read_npk
    rows = []
    for pack in packs:
        with pack.open("rb") as stream:
            for entry in read_npk(pack):
                path = entry["path"].lower()
                if not path.endswith(".ogg"):
                    continue
                tagged = tags.get(path, [])
                kind = tagged[0]["kind"] if tagged else ("VOICE" if not pack.stem.endswith(("_effect", "_weapon")) else "EFFECT")
                group, cat = classify(path, kind)
                row = dict(path=entry["path"], pack=pack.name, tags=[t["tag"] for t in tagged][:4], group=group, category=cat,
                           label=CATEGORY_LABEL.get(cat, cat), bytes=entry["length"])
                if with_duration:
                    stream.seek(entry["offset"])
                    info = ogg_info(stream.read(entry["length"]))
                    if info:
                        row.update(info)
                rows.append(row)
    result = dict(class_id=class_id, folder=folder, packs=[p.name for p in packs], audio_xml=(root / "audio.xml").is_file(), items=rows,
                  random_groups=[[name, files] for name, files in random_sets
                                 if any(f.startswith(f"sounds/char/{folder}/") for f in files)])
    _CATALOGS[(class_id, with_duration)] = (stamp, result)
    return dict(result)


# What a player calls these sounds, and which catalog rows belong to each. Order matters: the first group that takes a
# row keeps it. "受击" is the character being hit (voice dmg/damage and hurt effects); hits landed on enemies are attacks.
PLAYER_GROUPS = (
    ("hurt", "受击音效", "角色挨打时的叫声和受击声",
     lambda r: r["category"] == "hit" or (r["group"] == "sfx" and re.search(r"(^|_)(dmg|damage|hurt)", _stem(r["path"])))),
    ("attack_sfx", "攻击音效", "武器挥动、普攻出手和打中敌人的声音",
     lambda r: r["group"] == "sfx" and (r["category"] in ("weapon", "sfx_hit") or re.search(r"(^|_)\d?atk|attack", _stem(r["path"])))),
    ("skill_sfx", "技能音效", "技能释放的特效声", lambda r: r["group"] == "sfx"),
    ("voice", "语音", "角色喊话：普攻、技能、觉醒、Buff、死亡", lambda r: True),
)


def _stem(path):
    return path.rsplit("/", 1)[-1].lower().removesuffix(".ogg")


def _event(path):
    """Variants of one game event share a name up to a trailing _NN (sw_1atk_01, sw_1atk_02)."""
    return re.sub(r"_\d{1,2}$", "", _stem(path))


def event_groups(paths, cat):
    """{path: (event key, random)}. A RANDOM set of audio.xml whose names differ only in their numbers is one event
    (random=True: the game picks one). Files outside such a set are grouped by name up to a trailing _NN and get
    random=False: numbered alike, but audio.xml does not call them random (they may be played one after another).
    Without an audio.xml random is None."""
    mine, by_name = set(paths), {}
    for path in paths:
        by_name.setdefault(_event(path), []).append(path)
    out, used = {}, set()

    def put(key, members, random):
        name, n = key, 2
        while name in used:
            name, n = f"{key}_{n}", n + 1
        used.add(name)
        out.update({m: (name, random) for m in members})

    sets = [(name, set(files) & mine) for name, files in cat.get("random_groups") or []]
    for name, files in sorted(sets, key=lambda s: (-len(s[1]), s[0])):
        if len(files) < 2 or files & set(out) or len({re.sub(r"_\d{1,2}(?=_|$)", "", _stem(f)) for f in files}) != 1:
            continue
        names = {_event(f) for f in files}
        put(names.pop() if len(names) == 1 else name.lower().removeprefix("r_"), files, True)
    for name, files in by_name.items():
        rest = [f for f in files if f not in out]
        if rest:
            put(_stem(rest[0]) if len(rest) == 1 and len(files) > 1 else name, rest, False if cat.get("audio_xml") else None)
    return out


def mapping(pid, group=None):
    """The class's sounds in four player groups (voice, attack, skill, hurt) from the local client, each event with its
    variants and what the project replaces. Project items outside the class's folder or not in the client are listed
    apart as unchecked. Needs the client; without one it says so instead of guessing."""
    row, design = _design(pid)
    cid = class_of(design)
    cat = catalog(cid, with_duration=False)
    items = {i["slot"]: i for i in load_manifest(design)["items"]}
    groups = {g[0]: dict(id=g[0], label=g[1], description=g[2], events={}) for g in PLAYER_GROUPS}
    official, members = set(), {g[0]: [] for g in PLAYER_GROUPS}
    for r in cat["items"]:
        official.add(r["path"].lower())
        members[next(g[0] for g in PLAYER_GROUPS if g[3](r))].append(r)
    keys = {gid: event_groups([r["path"].lower() for r in rows], cat) for gid, rows in members.items()}
    for gid, r in ((gid, r) for gid, rows in members.items() for r in rows):
        path = r["path"].lower()
        key, random = keys[gid][path]
        ev = groups[gid]["events"].setdefault(key, dict(event=key, category=r["label"], random=random, variants=[], replaced=[]))
        ev["variants"].append(path)
        if path in items:
            ev["replaced"].append(path)
    out = []
    for g in groups.values():
        if group and group not in (g["id"], g["label"]):
            continue
        events = sorted(g["events"].values(), key=lambda e: e["event"])
        for e in events:
            e["missing"] = [v for v in e["variants"] if v not in e["replaced"]] if e["replaced"] else []
        out.append(dict(id=g["id"], label=g["label"], description=g["description"], sounds=sum(len(e["variants"]) for e in events),
                        events=events, replaced=sum(len(e["replaced"]) for e in events),
                        partial=[e["event"] for e in events if e["replaced"] and e["missing"]]))
    unchecked = [dict(slot=s, problem=i.get("target_problem") or ("不在本机客户端的本职业音效里" if s not in official else None))
                 for s, i in sorted(items.items()) if s not in official or i.get("path_verified") is False]
    return dict(project=row["id"], class_id=cid, folder=cat["folder"], packs=cat["packs"], groups=out, unchecked=unchecked,
                note="分组按文件名和 audio.xml 标签推断，不是官方分类；游戏随机播的变体（random 为 true）要全部替换，否则还会播到原版。random 为 false 的只是编号相同，可能先后播放，先逐条听。")


def mapping_text(m):
    lines = [f"{m['class_id']} 的原版音效（sounds/char/{m['folder']}/）："]
    for g in m["groups"]:
        lines.append(f"- {g['label']}：{len(g['events'])} 个事件 {g['sounds']} 条，已替换 {g['replaced']} 条。{g['description']}")
        for e in g["events"]:
            if e["replaced"]:
                lines.append(f"    {e['event']}：替换 {len(e['replaced'])}/{len(e['variants'])}" +
                             (f"，还差 {'、'.join(v.rsplit('/', 1)[-1] for v in e['missing'])}" if e["missing"] else ""))
    if m["unchecked"]:
        lines.append("未核对（不算完成）：" + "；".join(f"{u['slot']}（{u['problem'] or '路径未核对'}）" for u in m["unchecked"]))
    lines.append(m["note"])
    return "\n".join(lines)


def _client_error(exc):
    return UserError(f"没有找到可用的游戏客户端，无法核对音效路径：{exc}")


def official_entry(path):
    """The SoundPacks entry for a full sound path, or None. Raises UserError when no client is available."""
    from dnf_resources import read_npk
    from dnf_paths import GamePathError
    try:
        root = _game_root() / "SoundPacks"
    except GamePathError as exc:
        raise _client_error(exc) from exc
    if not root.is_dir():
        raise UserError(f"客户端里没有 SoundPacks 目录（{root}），无法核对音效路径。")
    parts = path.lower().split("/")
    folder = parts[2] if len(parts) > 3 else ""
    for pack in sorted(root.glob(f"sounds_char_{folder}*.npk")):
        for entry in read_npk(pack):
            if entry["path"].lower() == path.lower():
                return entry
    return None


def original_bytes(path):
    """The official bytes of one sound path, read from SoundPacks."""
    entry = official_entry(path)
    if not entry:
        raise UserError(f"客户端里没有 {path}。")
    with (_game_root() / "SoundPacks" / entry["npk"]).open("rb") as stream:
        stream.seek(entry["offset"])
        return stream.read(entry["length"])


# ---------------------------------------------------------------- project audio


def _design(pid):
    row = project(pid)
    design = row.get("current") or row["designs"][0]
    return row, design


def manifest_path(design):
    return env.DESIGN / design / "audio" / "manifest.json"


def _lock(design):
    """One writer at a time for a project's manifest, across the server's threads and other dnfmodel processes."""
    try:
        from .plan import locked
    except ImportError:
        from contextlib import nullcontext
        return nullcontext()
    return locked(manifest_path(design))


def _exclusive(func):
    """Hold the project's manifest for the whole call (func's first argument is the project)."""
    @functools.wraps(func)
    def run(pid, *args, **kwargs):
        with _lock(_design(pid)[1]):
            return func(pid, *args, **kwargs)
    return run


def load_manifest(design):
    return read_json(manifest_path(design), {"schema": 1, "items": []})


def save_manifest(design, data):
    data["updated"] = now()
    write_json(manifest_path(design), data)


def class_of(design):
    data = patch_data(design) or {}
    cls, eq = data.get("class"), data.get("equipment")
    if not cls:
        b = read_json(env.DESIGN / design / "brief.json", {}).get("answers", {}).get("target.class", {}).get("value")
        if b:
            try:
                from .brief import class_info
            except ImportError:
                class_info = None
            info = class_info(b) if class_info else None
            if info:
                return info["id"]
        raise UserError("工程还没有确定职业，无法对应原版音效。")
    return cls + ("_at" if eq == "atequipment" else "")


CUSTOM_HINT = ("如果玩家确定要用客户端里没有的自定义路径或别的职业的路径，加 --custom-path：清单会标为“未核对”，不算这个模块完成，"
               "打包时也要再加 --custom-path，进游戏不一定会播放。")


def _class_problem(design, path):
    """Why a full sound path is not the project's class's own, or None. Only sounds/char/<folder>/ paths are per class."""
    parts = path.split("/")
    if len(parts) < 4 or parts[1] != "char":
        return None
    try:
        cid = class_of(design)
        mine = sound_folder(cid)
    except UserError as exc:
        return f"无法核对 {path} 是否属于本工程职业（{exc}）"
    if parts[2] == mine:
        return None
    from .video import _class_text
    owners = [k for k, v in FOLDERS.items() if v == parts[2]]
    whose = f"{parts[2]} 是 {'、'.join(owners)} 的音效目录" if owners else f"{parts[2]} 不是本职业的音效目录"
    return (f"{path} 不是本工程职业的音效（{whose}）。本工程是 {_class_text(design, cid)}，音效在 sounds/char/{mine}/ 下，"
            "替换别的职业的声音会改到那个职业")


def _slot(design, slot, custom_path=False):
    """A full sound path from a file name, tag or path of the project's class, checked against the client.

    Returns (path, catalog row or None, verified, problem). An unknown full path or another class's path needs custom_path
    and comes back unverified with the reason.
    """
    if "/" in slot:
        path = slot.replace("\\", "/").lower().lstrip("/")
        if not path.startswith("sounds/") or not path.endswith(".ogg") or ".." in path.split("/"):
            raise UserError(f"{slot} 不是游戏音效路径。应类似 sounds/char/swordman_f/sw_1atk_01.ogg。")
        problems = []
        try:
            if not official_entry(path):
                problems.append(f"客户端里没有 {path}，替换它不会有效果。用 dnfmodel audio catalog 查看可替换的条目")
        except UserError as exc:
            problems.append(str(exc).rstrip("。"))
        cross = _class_problem(design, path)
        if cross:
            problems.append(cross)
        if not problems:
            return path, None, True, None
        if custom_path:
            return path, None, False, "；".join(problems)
        raise UserError("；".join(problems) + "。" + CUSTOM_HINT)
    cid = class_of(design)
    items = catalog(cid, with_duration=False)["items"]
    key = slot.lower().removesuffix(".ogg")
    hit = next((i for i in items if i["path"].lower().rsplit("/", 1)[-1].removesuffix(".ogg") == key
                or key in (t.lower() for t in i["tags"])), None)
    if not hit:
        raise UserError(f"职业 {cid} 没有音效 {slot}。用 dnfmodel audio catalog 查看可替换的条目。")
    return hit["path"].lower(), hit, True, None


def _register(design, resolved, source_file, provider, meta, category=None, text=None, license_note=None):
    """Make source_file the slot's current sound. The item it replaces is kept in the manifest's history (its files stay
    on disk), so `media undo` can bring it back."""
    path, hit, verified, problem = resolved
    with _lock(design):
        return _register_locked(design, path, hit, verified, problem, source_file, provider, meta, category, text, license_note)


def _register_locked(design, path, hit, verified, problem, source_file, provider, meta, category, text, license_note):
    data = load_manifest(design)
    group = (hit or {}).get("group") or category or ("voice" if "/effect/" not in path and "/weapon/" not in path else "sfx")
    before = next((i for i in data["items"] if i["slot"] == path), None)
    items = [i for i in data["items"] if i["slot"] != path]
    item = dict(slot=path, category=group, label=(hit or {}).get("label"), provider=provider, source=env.rel(source_file),
                text=text, meta=meta, generated=now(), processed=None, built=None, ingame_verified=False,
                license=license_note or ("玩家提供，使用权由玩家确认" if provider == "local" else f"{provider} 生成，遵守服务条款"),
                mock=provider == "mock", path_verified=verified, custom_path=not verified)
    if problem:
        item["target_problem"] = problem
    items.append(item)
    data["items"] = sorted(items, key=lambda i: i["slot"])
    data.setdefault("history", []).append(dict(op="replace" if before else "set", slot=path, before=before, after=item, t=now()))
    save_manifest(design, data)
    return item


# ---------------------------------------------------------------- player files: format check and import


SILENT_FIX = ("这个文件没有声音：从头到尾都是静音（或音量低于 -45 dB），导入后处理时会被拒绝。"
              "请玩家确认是不是拿错了文件，或者在录音软件里检查音量后重新导出。")


def _open_audio(blob):
    """Decode local bytes only. PyAV 19 removed the metadata_errors keyword."""
    import av
    try:
        return av.open(io.BytesIO(blob), metadata_errors="ignore")  # old Vorbis tags can be GBK
    except TypeError as exc:
        if "metadata_errors" not in str(exc):
            raise
        return av.open(io.BytesIO(blob))


def probe_file(file):
    """What an audio file is and what it needs before it can go into the game. Reads the file only."""
    file = Path(file)
    if not file.is_file():
        raise UserError(f"找不到音频文件 {file}")
    data = file.read_bytes()
    info = dict(file=file.name, bytes=len(data), container=audio_kind(data), readable=False)
    try:
        with _open_audio(data) as c:
            if c.streams.audio:
                st = c.streams.audio[0].codec_context
                info.update(codec=st.name, rate=st.sample_rate, channels=st.channels)
            else:
                info["reason"] = "文件里没有音轨"
        if info.get("codec"):
            samples = decode(data)  # opening is not enough: some codecs open but cannot be decoded
            info.update(readable=bool(len(samples)), seconds=round(len(samples) / SAMPLE_RATE, 3))
            if not len(samples):
                info["reason"] = "解码后没有声音数据"
            elif not len(trim(samples)):
                info["silent"] = True  # process would refuse it later ("全是静音"): say so before the import
    except UserError as exc:
        info["reason"] = str(exc)
    except Exception as exc:  # noqa: BLE001  anything PyAV cannot open is reported, not raised
        info["reason"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    ogg = ogg_info(data) if info["container"] == "ogg" else None
    # The probe knows no slot yet. Slot compatibility is checked again at encoding and packing.
    info["game_format"] = bool(ogg and ogg["seconds"] and ogg["channels"] in (1, 2) and info.get("codec") == "vorbis")
    enc = encoder()
    info["encoder"] = enc["name"] if enc["ok"] else None
    ffmpeg = ffmpeg_candidates()
    steps = ["去掉首尾静音，按原版响度调整"]
    steps.append("按目标原声的采样率和声道数编码 Ogg Vorbis")
    info["steps"] = steps
    fixes = []
    if not info["readable"]:
        fixes.append("这个文件读不出声音。" + ("导入时会先用 FFmpeg 转成 WAV 再试。" if ffmpeg else
                     "请在做这段声音的软件里另存为 WAV 或 MP3，或者安装 FFmpeg（PowerShell 运行 winget install Gyan.FFmpeg）后再导入。"))
    if info.get("silent"):
        fixes.append(SILENT_FIX)
    if not enc["ok"]:
        fixes.append(ENCODER_FIX)
    info["ok"] = info["readable"] and enc["ok"] and not info.get("silent")
    info["fix"] = " ".join(fixes) or None
    return info


def _convert_with_ffmpeg(source, folder, stem):
    """A WAV copy of a file PyAV cannot read, made by FFmpeg. Returns the new path or raises UserError with guidance."""
    tools = ffmpeg_candidates()
    if not tools:
        raise UserError("这个音频格式读不出来，转换需要 FFmpeg，这台电脑上没有找到。请玩家二选一："
                        "在做这段声音的软件里另存为 WAV 或 MP3 再导入；或在 PowerShell 运行 winget install Gyan.FFmpeg，"
                        "装好后重新打开终端再导入（也可以用 dnfmodel audio provider --ffmpeg <ffmpeg.exe 路径> 指定）。")
    from .video import unique_path
    with unique_path(folder, f"{stem}_converted", ".wav") as dest:
        try:
            result = subprocess.run([str(tools[0]), "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-vn",
                                     "-ac", "1", "-ar", str(SAMPLE_RATE), str(dest)], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=300)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise UserError(f"用 FFmpeg 转换失败（{exc}）。请在原软件里另存为 WAV 或 MP3 再导入。") from exc
        if result.returncode or not dest.is_file() or not dest.stat().st_size:
            raise UserError(f"FFmpeg 也读不了这个文件：{(result.stderr or '')[-200:].strip()}。请在原软件里另存为 WAV 或 MP3 再导入。")
        decode(dest)
        return dest


def import_file(pid, file, slot, note=None, custom_path=False):
    """Copy a player's audio file into the project for slot. The player's file is only read; a file PyAV cannot read is
    converted to WAV with FFmpeg when available (both copies kept), else refused with what to do."""
    row, design = _design(pid)
    file = Path(file)
    if not file.is_file():
        raise UserError(f"找不到音频文件 {file}")
    resolved = _slot(design, slot, custom_path)
    from .video import unique_path  # a new name per import: an earlier source with the same name is never overwritten
    folder = env.DESIGN / design / "audio" / "sources"
    stem = f"{Path(resolved[0]).stem}_{file.stem}"
    meta = dict(original_name=file.name, format=audio_kind(file.read_bytes()[:16]))
    with unique_path(folder, stem, file.suffix.lower()) as dest:
        shutil.copy2(file, dest)  # a copy: the player's file is only read
        try:
            samples = decode(dest)
            source = dest
        except UserError as exc:
            source = _convert_with_ffmpeg(dest, folder, stem)
            samples = decode(source)
            meta.update(converted_from=env.rel(dest), converted_by="ffmpeg", decode_error=str(exc)[:200])
        if not len(trim(samples)):
            raise UserError(f"{file.name}：{SILENT_FIX}没有导入。")  # the copy is removed with the failed reservation
        return _register(design, resolved, source, "local", meta, license_note=note)


def import_group(pid, file, slots, note=None, custom_path=False):
    """The same file for several sounds, e.g. every random variant of one event. All targets are checked before the first
    import; each slot keeps its own copy and its own history, so one of them can be changed or undone alone."""
    row, design = _design(pid)
    for slot in slots:
        _slot(design, slot, custom_path)
    with _lock(design):
        return [import_file(pid, file, slot, note, custom_path) for slot in slots]


# ---------------------------------------------------------------- replace and undo


def _match_slot(data, slot):
    """The full sound path for a path, file name or stem among the manifest's current and past items."""
    key = slot.replace("\\", "/").lower().strip().lstrip("/")
    known = {i["slot"] for i in data["items"]} | {h["slot"] for h in data.get("history") or []}
    if key in known:
        return key
    stem = key.rsplit("/", 1)[-1].removesuffix(".ogg")
    hits = sorted({k for k in known if k.rsplit("/", 1)[-1].removesuffix(".ogg") == stem})
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise UserError(f"{slot} 对应多条：{'、'.join(hits)}。请写完整路径。")
    raise UserError(f"工程里没有 {slot} 的音频记录。用 dnfmodel audio list 查看。")


def package_path(design):
    """Where the project's sound package is built."""
    meta = patch_data(design) or {}
    out = (out_dir(design, meta) if meta else env.OUTPUT / f"{design}_audio") / "audio"
    return out / f"{meta.get('npk_stem') or f'A_{design}'}_Sound.npk"


def _retire_package(design, data):
    """Move a built sound package aside (never deleted) after the sounds changed, so an export never ships a stale one.
    Returns (old package relative path or None, whether custom paths had been allowed for it)."""
    allowed = any(i.get("built") and i.get("path_verified") is False for i in data["items"])
    for i in data["items"]:
        i["built"] = None
    package = package_path(design)
    out, stem = package.parent, package.stem
    if not package.is_file():
        return None, allowed
    from .video import unique_path
    with unique_path(out / "old", stem, ".npk") as dest:
        shutil.move(str(package), dest)
        report = package.with_suffix(".validation.json")
        if report.is_file():
            shutil.move(str(report), dest.with_suffix(".validation.json"))
    return env.rel(dest), allowed


def _after_change(pid, design, data):
    """Save, set the old package aside and rebuild when every remaining sound is ready. Returns what happened, in words."""
    old, allowed = _retire_package(design, data)
    save_manifest(design, data)
    notes = [f"旧的音效包已移到 {old}（没有删除）。"] if old else []
    ready = [i for i in data["items"] if i.get("processed") and (env.WORK / i["processed"]["file"]).is_file()]
    if old and data["items"] and len(ready) == len(data["items"]):
        try:
            report = build(pid, allow_custom=allowed)
            notes.append(f"已按现在的音频重新打包 {report['package']}（{report['entries']} 条）。")
        except UserError as exc:
            notes.append(f"还没有重新打包：{exc}")
    elif old and data["items"]:
        notes.append(f"还有音频没处理，先运行 dnfmodel audio process {pid}，再 dnfmodel audio build {pid}。")
    elif old:
        notes.append("工程里已经没有替换的音频，不再需要音效包。")
    return notes


@_exclusive
def undo(pid, slot=None):
    """Undo the latest replacement (of one slot, or of any). The slot gets back what it had before: an earlier sound
    (its source and processed files are still there) or the game's original. Nothing is deleted; undo is recorded too."""
    row, design = _design(pid)
    data = load_manifest(design)
    history = data.setdefault("history", [])
    key = _match_slot(data, slot) if slot else None
    index = next((k for k in range(len(history) - 1, -1, -1) if history[k].get("op") != "undo" and not history[k].get("undone")
                  and (key is None or history[k]["slot"] == key)), None)
    if index is None:
        raise UserError("没有可以撤销的音频替换。" if key is None else f"{key} 没有可以撤销的替换。")
    op = history[index]
    current = next((i for i in data["items"] if i["slot"] == op["slot"]), None)
    restore = dict(op["before"]) if op.get("before") else None
    data["items"] = [i for i in data["items"] if i["slot"] != op["slot"]]
    if restore:
        done = restore.get("processed") or {}
        # processed files are named after their source; an older manifest shared one file per slot, which a later
        # version may have overwritten, so such an item is processed again rather than trusted
        if done and (not (env.WORK / done["file"]).is_file() or Path(done["file"]).stem != Path(restore["source"]).stem):
            restore["processed"] = None
        restore["built"] = None
        data["items"] = sorted(data["items"] + [restore], key=lambda i: i["slot"])
    op["undone"] = now()
    history.append(dict(op="undo", slot=op["slot"], undid=index, before=current, after=restore, t=now()))
    notes = _after_change(row["id"], design, data)
    back = f"换回之前的 {Path(restore['source']).name}" if restore else "恢复成游戏原版声音（不再打包这一条）"
    return dict(slot=op["slot"], restored=restore, removed=current, notes=notes,
                text=f"{op['slot']}：已撤销，{back}。被撤下的文件仍保留在工程里。" + "".join(notes))


@_exclusive
def revert(pid, slot):
    """Take one slot back to the game's original sound. Its files stay; `media undo` brings the replacement back."""
    row, design = _design(pid)
    data = load_manifest(design)
    key = _match_slot(data, slot)
    current = next((i for i in data["items"] if i["slot"] == key), None)
    if not current:
        raise UserError(f"{key} 现在就是原版声音。")
    data["items"] = [i for i in data["items"] if i["slot"] != key]
    data.setdefault("history", []).append(dict(op="revert", slot=key, before=current, after=None, t=now()))
    notes = _after_change(row["id"], design, data)
    return dict(slot=key, removed=current, notes=notes,
                text=f"{key}：已恢复原版声音，替换文件仍保留（可以用 media undo 换回）。" + "".join(notes))


def history(pid):
    row, design = _design(pid)
    rows = []
    for k, h in enumerate(load_manifest(design).get("history") or []):
        rows.append(dict(index=k, op=h.get("op"), slot=h.get("slot"), t=h.get("t"), undone=h.get("undone"),
                         before=(h.get("before") or {}).get("source"), after=(h.get("after") or {}).get("source")))
    return rows


# ---------------------------------------------------------------- providers


def providers_config():
    return read_json(env.STATE / "providers.json", {})


def save_provider(kind, **values):
    data = providers_config()
    data.setdefault(kind, {}).update({k: v for k, v in values.items() if v is not None})
    write_json(env.STATE / "providers.json", data)
    return data[kind]


class Provider:
    """One way to make a sound file. Subclass, set name/paid/suffix, implement generate(), then register_provider(cls).

    generate(mode, text, out, **opts) writes ``out`` (its suffix is ``suffix``) and returns a dict of metadata; failures
    raise UserError (or secrets.ServiceError for a service, which says whether a retry may help). units() says what a
    call is billed by, for the saved-price estimate. paid providers pass secrets.require_paid_ok before __init__ runs.
    """
    name = "base"
    paid = False
    suffix = ".wav"

    def generate(self, mode, text, out, **opts):
        raise NotImplementedError

    @staticmethod
    def units(mode, text, opts):
        return dict(chars=len(text or ""), seconds=float(opts.get("seconds") or 0), calls=1)


class MockProvider(Provider):
    """Synthetic tones for tests and dry runs. Clearly marked as mock everywhere it appears."""
    name = "mock"

    def generate(self, mode, text, out, **opts):
        import numpy as np
        seconds = float(opts.get("seconds") or min(2.5, 0.25 + 0.08 * len(text or "x")))
        t = np.arange(int(SAMPLE_RATE * seconds)) / SAMPLE_RATE
        base = 220 + (sum(map(ord, text or "x")) % 200)
        wave = np.sin(2 * np.pi * base * t) * np.exp(-t * (6 if mode == "sfx" else 1.5)) * 0.4
        lead = np.zeros(int(SAMPLE_RATE * 0.12))
        _write_wav(out, np.concatenate([lead, wave, lead]).astype("float32"), SAMPLE_RATE)
        return dict(mock=True, seconds=seconds, note="模拟音频，仅用于测试流程，不是真实配音")


def audio_kind(data):
    """The container of an audio file from its first bytes: mp3, wav, ogg, flac, m4a, webm, or None."""
    head = bytes(data[:16])
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "mp3"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"OggS":
        return "ogg"
    if head[:4] == b"fLaC":
        return "flac"
    if head[4:8] == b"ftyp":
        return "m4a"
    if head[:4] == b"\x1aE\xdf\xa3":
        return "webm"
    return None


_HTTP_HINTS = {
    400: (False, "请求内容不被接受，检查台词、音色 voice_id 和参数"),
    401: (False, "密钥无效或已过期：请玩家在自己的终端重新运行 dnfmodel secret set elevenlabs"),
    402: (False, "账户额度或余额不足：请玩家在服务商网站查看额度"),
    403: (False, "没有权限（音色未授权给这个账户，或套餐不支持）"),
    404: (False, "找不到这个音色或接口：用 dnfmodel audio voices 查看可用音色"),
    408: (True, "服务等待超时"),
    409: (True, "服务忙"),
    422: (False, "参数不被接受，检查台词长度、音色和语言代码"),
    429: (True, "请求太频繁或并发超限"),
}


def _service_error(exc, service, key=None):
    """A secrets.ServiceError from an HTTPError: a plain-language reason, whether to retry, and Retry-After."""
    try:
        detail = exc.read()[:300].decode("utf-8", "replace")
    except Exception:  # noqa: BLE001  a body that cannot be read only loses detail
        detail = ""
    detail = secrets.redact(detail, key)
    retryable, hint = _HTTP_HINTS.get(exc.code, (exc.code >= 500, "服务暂时出错" if exc.code >= 500 else "请求被拒绝"))
    if exc.code == 401 and "quota" in detail.lower():
        retryable, hint = False, _HTTP_HINTS[402][1]
    retry_after = None
    try:
        retry_after = float(exc.headers.get("Retry-After")) if exc.headers and exc.headers.get("Retry-After") else None
    except (TypeError, ValueError):
        retry_after = None
    return secrets.ServiceError(f"{service} 返回 {exc.code}，{hint}" + (f"（{detail.strip()}）" if detail.strip() else ""),
                                retryable=retryable, retry_after=retry_after, status=exc.code)


class ElevenLabsProvider(Provider):
    """ElevenLabs text-to-speech and sound effects. Only voices the player's own account is licensed for.

    Every request goes through secrets.with_retries: a per-attempt timeout, a bounded number of retries for timeouts,
    429 and 5xx, none for 4xx; a reply that is not audio is an error, never a file. Tested only against a local double.
    """
    name = "elevenlabs"
    paid = True
    suffix = ".mp3"
    BASE = "https://api.elevenlabs.io"

    def __init__(self, sleep=None):
        self.key = secrets.get("elevenlabs")
        if not self.key:
            raise UserError("还没有配置 ElevenLabs 密钥，没有发出任何请求，也没有花钱。请玩家在自己的终端运行 dnfmodel secret set elevenlabs，"
                            "或设置环境变量 ELEVENLABS_API_KEY。不要把密钥发在聊天里。不用付费服务也能继续：dnfmodel audio import 导入玩家自己的音频。")
        self.base = os.environ.get("DNFMODEL_ELEVENLABS_BASE_URL", self.BASE).rstrip("/")
        self.sleep = sleep
        self.attempts = 0

    def _request(self, path, body=None, check=None):
        import http.client
        import socket

        def call(timeout):
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"xi-api-key": self.key, "Accept": "audio/mpeg" if body is not None else "application/json"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            request = urllib.request.Request(self.base + path, data=data, method="POST" if body is not None else "GET", headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    blob, head = response.read(), response.headers
            except urllib.error.HTTPError as exc:
                raise _service_error(exc, "ElevenLabs", self.key) from exc
            except (socket.timeout, TimeoutError) as exc:
                raise secrets.ServiceError(f"等了 {timeout:g} 秒没有回应", retryable=True) from exc
            except urllib.error.URLError as exc:
                timed = isinstance(exc.reason, (socket.timeout, TimeoutError))
                raise secrets.ServiceError(f"等了 {timeout:g} 秒没有回应" if timed else f"连不上服务（{exc.reason}）",
                                           retryable=True) from exc
            except (http.client.HTTPException, ConnectionError) as exc:
                raise secrets.ServiceError(f"连接中断（{type(exc).__name__}）", retryable=True) from exc
            if check:
                check(blob, head)
            return blob, head

        (blob, head), self.attempts = secrets.with_retries(call, "ElevenLabs", secrets.net_policy("audio"), self.sleep)
        return blob, head

    @staticmethod
    def _audio_only(blob, head):
        kind = (head.get("Content-Type") or "").lower() if head else ""
        if not blob:
            raise secrets.ServiceError("返回了空内容", retryable=True)
        if "json" in kind or "text" in kind or blob[:1] in (b"{", b"[", b"<") or not audio_kind(blob):
            snippet = blob[:160].decode("utf-8", "replace").strip()
            raise secrets.ServiceError(f"返回的不是音频（{kind or '未知类型'}：{snippet}）", retryable=False)

    def voices(self):
        def is_json(blob, head):
            try:
                json.loads(blob)
            except ValueError as exc:
                raise secrets.ServiceError("音色列表不是有效的 JSON", retryable=True) from exc
        blob, _ = self._request("/v1/voices", check=is_json)
        rows = json.loads(blob).get("voices") or []
        return [dict(voice_id=v.get("voice_id"), name=v.get("name"), category=v.get("category"), labels=v.get("labels")) for v in rows]

    def generate(self, mode, text, out, **opts):
        if mode == "sfx":
            body = {"text": text, "prompt_influence": float(opts.get("prompt_influence", 0.5))}
            if opts.get("seconds"):
                body["duration_seconds"] = float(opts["seconds"])
            data, headers = self._request("/v1/sound-generation", body, self._audio_only)
        else:
            voice = opts.get("voice") or providers_config().get("audio", {}).get("voice_id")
            if not voice:
                raise UserError("需要音色 voice_id。用 dnfmodel audio voices 查看你账户可用的授权音色。")
            settings = {k: float(opts[k]) for k in ("stability", "similarity_boost", "style", "speed") if opts.get(k) is not None}
            body = {"text": text, "model_id": opts.get("model") or "eleven_multilingual_v2"}
            if settings:
                body["voice_settings"] = settings
            if opts.get("language"):
                body["language_code"] = opts["language"]
            data, headers = self._request(f"/v1/text-to-speech/{urllib.parse.quote(voice, safe='')}?output_format=mp3_44100_128",
                                          body, self._audio_only)
        Path(out).write_bytes(data)
        return dict(characters=len(text or ""), request_id=headers.get("request-id"), mode=mode, attempts=self.attempts,
                    received=audio_kind(data))


class CommandProvider(Provider):
    """Any local tool: a command template with {text}, {out}, {voice}, {seconds} placeholders.

    {out} always ends in .wav, so tools like ffmpeg can pick the format from the name. Marked paid with --paid.
    """
    name = "command"

    def __init__(self, template=None):
        self.template = template or providers_config().get("audio", {}).get("command")
        if not self.template:
            raise UserError("还没有配置音频命令。用 dnfmodel audio provider --command \"你的工具 --text {text} --out {out}\" 设置。")

    def generate(self, mode, text, out, **opts):
        values = dict(text=text or "", out=str(out), voice=opts.get("voice") or "", seconds=opts.get("seconds") or "", mode=mode)
        args = [part.format(**values) for part in shlex.split(self.template, posix=os.name != "nt")]
        args = [a.strip('"') for a in args]
        return run_tool(args, out, "音频命令", float(opts.get("timeout") or 900))


def run_tool(args, out, label, timeout):
    """Run a local tool once (never retried: it may have side effects) and turn every failure into a plain message."""
    try:
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError as exc:
        raise UserError(f"{label}找不到程序 {args[0]}。检查命令模板里的程序路径（带空格的路径要加引号）。没有生成文件。") from exc
    except subprocess.TimeoutExpired as exc:
        Path(out).unlink(missing_ok=True)
        raise UserError(f"{label}运行超过 {exc.timeout:g} 秒没有结束，已停止。没有生成文件，工程没有改动。") from exc
    if result.returncode or not Path(out).is_file() or not Path(out).stat().st_size:
        Path(out).unlink(missing_ok=True)
        raise UserError(f"{label}失败（退出码 {result.returncode}{'，没有写出文件' if not result.returncode else ''}）："
                        f"{(result.stderr or result.stdout)[-400:].strip()}")
    return dict(command=Path(args[0]).name)


PROVIDERS = {"mock": MockProvider, "elevenlabs": ElevenLabsProvider, "command": CommandProvider}


def register_provider(cls):
    """Add a Provider subclass (see Provider). Its name becomes usable with --provider only where the CLI allows it;
    in-process callers (other skills, tests) can use it at once."""
    if not (isinstance(cls, type) and issubclass(cls, Provider)) or not cls.name or cls.name == "base":
        raise ValueError("register_provider needs a Provider subclass with its own name")
    PROVIDERS[cls.name] = cls
    return cls


def provider_class(name):
    name = name or providers_config().get("audio", {}).get("provider") or "mock"
    if name not in PROVIDERS:
        raise UserError(f"未知的音频服务 {name}。可用：{'、'.join(PROVIDERS)}，或用 dnfmodel audio import 导入玩家自己的文件。")
    return PROVIDERS[name]


def provider(name):
    return provider_class(name)()


def is_paid(name):
    """ElevenLabs always costs money; a command tool does when the player marked it with `audio provider --paid`."""
    cls = provider_class(name)
    return cls.paid or (cls.name != "mock" and bool(providers_config().get("audio", {}).get("paid")))


def generate(pid, slot, text, provider_name=None, mode="voice", confirm_paid=False, custom_path=False, estimate_usd=None,
             confirm_no_estimate=False, sleep=None, **opts):
    """Make one sound with a provider and register it for slot. Order: target check, paid guard (with the saved-price
    estimate when the caller gave none), then the provider. A paid call is logged to costs.jsonl whether it worked or not."""
    row, design = _design(pid)
    cls = provider_class(provider_name)
    resolved = _slot(design, slot, custom_path)  # an invalid target never costs a call
    paid = is_paid(cls.name)
    policy, how = None, None
    if paid:  # before the provider exists: no key lookup, request or subprocess when this refuses
        if estimate_usd is None:
            estimate_usd, how = secrets.estimate("audio", cls.name, **cls.units(mode, text, opts))
            how = how if estimate_usd is not None else None
        elif estimate_usd < 0:
            raise UserError("--estimate-usd 不能是负数。")
        else:
            how = "调用方给出的估算"
        what = f"约 {len(text or '')} 个字符" + (f"，{how}" if how else "")
        policy = secrets.require_paid_ok(design, row["id"], cls.name, confirm_paid, estimate_usd, what,
                                         confirm_no_estimate=confirm_no_estimate)
    p = cls(sleep=sleep) if cls is ElevenLabsProvider else cls()
    from .video import unique_path
    try:
        with unique_path(env.DESIGN / design / "audio" / "sources", f"{Path(resolved[0]).stem}_{p.name}", cls.suffix) as out:
            meta = p.generate(mode, text, out, **opts)
            if not out.is_file() or not out.stat().st_size:
                raise UserError(f"{p.name} 没有写出音频文件。")
            try:
                decode(out)
            except UserError as exc:
                raise UserError(f"{p.name} 写出的文件不是能读的音频（{exc}）。没有登记到工程。") from exc
    except UserError as exc:
        if paid:
            secrets.record_cost(design, "audio", p.name, False, estimate_usd, how, getattr(exc, "attempts", 1),
                                slot=resolved[0], characters=len(text or ""), error=str(exc)[:300])
        raise
    if paid:
        secrets.record_cost(design, "audio", p.name, True, estimate_usd, how, meta.get("attempts", 1), slot=resolved[0],
                            characters=len(text or ""), request_id=meta.get("request_id"), budget_note=(policy or {}).get("note"))
        if policy and policy.get("note"):
            meta = dict(meta, budget_note=policy["note"])
    if paid and estimate_usd is not None:
        meta = dict(meta, estimate_usd=float(estimate_usd), estimate_how=how)
    return _register(design, resolved, out, p.name, meta, category="sfx" if mode == "sfx" else "voice", text=text)


# ---------------------------------------------------------------- processing


def _write_wav(path, samples, rate):
    import wave
    import numpy as np
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def open_tagged(source):
    """av.open for reading, whatever encoding the file's tags are in: some official files carry GBK ones."""
    import av
    try:
        return av.open(source, metadata_errors="ignore")  # PyAV up to 18 stops at such a tag unless told otherwise
    except TypeError:  # PyAV 19 dropped the option and never stops there
        return av.open(source)


def decode(source):
    """Mono float32 samples at 44.1 kHz from any file PyAV can read."""
    import av
    import numpy as np
    data = source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    try:
        container = _open_audio(data)
    except Exception as exc:  # noqa: BLE001
        raise UserError(f"无法读取音频：{exc}") from exc
    with container:
        if not container.streams.audio:
            raise UserError("文件里没有音轨。")
        resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
        chunks = []
        try:
            for frame in container.decode(audio=0):
                for out in resampler.resample(frame):
                    chunks.append(out.to_ndarray().reshape(-1))
            for out in resampler.resample(None):
                chunks.append(out.to_ndarray().reshape(-1))
        except Exception as exc:  # noqa: BLE001  a codec PyAV cannot decode: a message, never a traceback
            raise UserError(f"无法解码音频（{type(exc).__name__}: {str(exc)[:160]}）") from exc
    return np.concatenate(chunks).astype("float32") if chunks else np.zeros(0, "float32")


def trim(samples, threshold_db=-45.0, pad=0.012):
    import numpy as np
    if not len(samples):
        return samples
    level = 10 ** (threshold_db / 20)
    loud = np.flatnonzero(np.abs(samples) > level)
    if not len(loud):
        return samples[:0]
    margin = int(pad * SAMPLE_RATE)
    return samples[max(0, loud[0] - margin):min(len(samples), loud[-1] + margin)]


def rms_db(samples):
    import numpy as np
    if not len(samples):
        return -120.0
    value = float(np.sqrt(np.mean(np.square(samples, dtype="float64"))))
    return 20 * np.log10(max(value, 1e-9))


def peak_db(samples):
    import numpy as np
    return 20 * np.log10(max(float(np.max(np.abs(samples))) if len(samples) else 0.0, 1e-9))


def level(samples, target_rms_db, ceiling_db=-1.0):
    """Match a loudness (RMS, an approximation of perceived level) without letting peaks pass the ceiling."""
    gain = 10 ** ((target_rms_db - rms_db(samples)) / 20)
    peak = 10 ** (peak_db(samples) / 20) * gain
    ceiling = 10 ** (ceiling_db / 20)
    if peak > ceiling:
        gain *= ceiling / peak
    return samples * gain, 20 * __import__("math").log10(gain) if gain > 0 else -120.0


ENCODER_FIX = ("没有能用的 Ogg Vorbis 编码器，配音和音效还不能转成游戏格式（角色制作不受影响）。"
               "请安装带 libvorbis 的 FFmpeg：在 PowerShell 运行 winget install Gyan.FFmpeg，装好后重新打开终端；"
               "或从 gyan.dev 下载 FFmpeg 的 essentials/full 版解压，然后运行 dnfmodel audio provider --ffmpeg <ffmpeg.exe 的完整路径>，"
               "也可以设置环境变量 DNFMODEL_FFMPEG 指向 ffmpeg.exe。装好后运行 dnfmodel doctor --for audio 确认。")
_PROBES = {}


def ffmpeg_candidates():
    """Where FFmpeg may be, in order: DNFMODEL_FFMPEG, the saved setting, PATH, the WinGet link folder."""
    seen = []
    links = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Microsoft" / "WinGet" / "Links"
    for value in (os.environ.get("DNFMODEL_FFMPEG"), providers_config().get("audio", {}).get("ffmpeg"), shutil.which("ffmpeg"),
                  links / "ffmpeg.exe" if os.name == "nt" else None):
        if not value or not str(value).strip():
            continue
        path = Path(str(value).strip().strip('"'))
        if path.is_dir():
            path = next((c for c in (path / "ffmpeg.exe", path / "bin" / "ffmpeg.exe", path / "ffmpeg") if c.is_file()), path)
        if path.is_file() and path not in seen:
            seen.append(path)
    return seen


def _probe_samples():
    import numpy as np
    t = np.arange(int(SAMPLE_RATE * 0.1)) / SAMPLE_RATE
    return (np.sin(2 * np.pi * 440 * t) * 0.3).astype("float32")


def _ffmpeg_ogg(ffmpeg, samples, dest, rate=SAMPLE_RATE, channels=1, pan=None):
    tmp = Path(dest).with_suffix(".tmp.wav")
    _write_wav(tmp, samples, SAMPLE_RATE)
    try:
        mix = ["-af", f"pan=stereo|c0={pan[0]:.9f}*c0|c1={pan[1]:.9f}*c0"] if pan else []
        result = subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(tmp), *mix,
                                 "-ac", str(channels), "-ar", str(rate),
                                 "-c:a", "libvorbis", "-q:a", "4", "-f", "ogg", str(dest)],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    finally:
        tmp.unlink(missing_ok=True)
    if result.returncode:
        raise UserError(f"ffmpeg 编码失败：{(result.stderr or result.stdout)[-300:]}")


def _pyav_ogg(samples, dest):
    """PyAV's built-in vorbis encoder: stereo only, and refused as experimental by recent FFmpeg builds."""
    import av
    import numpy as np
    with av.open(str(dest), "w", format="ogg") as out:
        stream = out.add_stream("vorbis", rate=SAMPLE_RATE, layout="stereo")
        stream.codec_context.bit_rate = 96000
        stereo = np.vstack([samples, samples]).astype("float32")
        step = 4096
        for start in range(0, stereo.shape[1], step):
            frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(stereo[:, start:start + step]), format="fltp", layout="stereo")
            frame.sample_rate = SAMPLE_RATE
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)


def _check_probe(dest, channels):
    data = Path(dest).read_bytes()
    info = ogg_info(data)
    if not info or info["rate"] != SAMPLE_RATE or info["channels"] != channels:
        raise UserError(f"试编码的结果不是 {SAMPLE_RATE} Hz {channels} 声道 Ogg Vorbis：{info}")


def _probe(kind, ffmpeg=None):
    """Encode 0.1 s of mono 44.1 kHz audio for real. Returns (ok, reason)."""
    import tempfile
    try:
        with tempfile.TemporaryDirectory(prefix="dnfmodel-vorbis-") as folder:
            dest = Path(folder) / "probe.ogg"
            if kind == "ffmpeg":
                _ffmpeg_ogg(ffmpeg, _probe_samples(), dest)
                _check_probe(dest, 1)
            else:
                _pyav_ogg(_probe_samples(), dest)
                _check_probe(dest, 2)
        return True, None
    except Exception as exc:  # noqa: BLE001  any failure means "cannot encode here"
        return False, f"{type(exc).__name__}: {str(exc)[-200:]}"


def _probe_ffmpeg(ffmpeg):
    key = ("ffmpeg", str(ffmpeg))
    if key not in _PROBES:
        _PROBES[key] = _probe("ffmpeg", ffmpeg)
    return _PROBES[key]


def _probe_pyav():
    if ("pyav",) not in _PROBES:
        _PROBES[("pyav",)] = _probe("pyav")
    return _PROBES[("pyav",)]


def encoder():
    """The first Vorbis encoder that really works here, found by encoding a 0.1 s test tone."""
    tried = []
    for ffmpeg in ffmpeg_candidates():
        ok, reason = _probe_ffmpeg(ffmpeg)
        if ok:
            return dict(name="ffmpeg-libvorbis", path=str(ffmpeg), channels=1, ok=True)
        tried.append(f"{ffmpeg}：{reason}")
    ok, reason = _probe_pyav()
    if ok:
        return dict(name="pyav-vorbis", path=None, channels=2, ok=True, tried=tried,
                    note="FFmpeg 自带的 vorbis 编码器只支持双声道，输出为两路相同的立体声。装有带 libvorbis 的 ffmpeg 时改为单声道。")
    try:
        import av
        version = av.__version__
    except Exception:  # noqa: BLE001
        version = "?"
    tried.append(f"PyAV {version} 内置 vorbis：{reason}")
    return dict(name="none", path=None, channels=0, ok=False, tried=tried, fix=ENCODER_FIX)


def require_encoder():
    enc = encoder()
    if not enc["ok"]:
        raise UserError(ENCODER_FIX + " 已尝试：" + "；".join(enc["tried"]))
    return enc


def encode_ogg(samples, dest, enc=None, *, rate=SAMPLE_RATE, channels=None, pan=None):
    """Resample the common mono analysis signal to this specific slot."""
    enc = enc or require_encoder()
    channels = channels or enc["channels"]
    if channels not in (1, 2) or (not enc["path"] and (rate != SAMPLE_RATE or channels != 2 or pan)):
        raise UserError("本机编码器不能保留该原声格式，请用 FFmpeg libvorbis 或 audio batch。")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if enc["path"]:
        _ffmpeg_ogg(enc["path"], samples, dest, rate, channels, pan)
    else:
        _pyav_ogg(samples, dest)
    meta = ogg_info(dest.read_bytes())
    if not meta or not meta["seconds"] or (meta["rate"], meta["channels"]) != (rate, channels):
        raise UserError(f"编码回读与目标不符，要求 {rate} Hz、{channels} 声道。")
    return dict(enc, rate=rate, channels=channels)


def _stereo_pan(blob):
    """Preserve a left/right stage's relative levels without overriding its trigger timing."""
    import numpy as np
    power = np.zeros(2)
    with _open_audio(blob) as sound:
        for frame in sound.decode(audio=0):
            pcm = frame.to_ndarray().astype("float64")
            data = pcm if frame.format.is_planar else pcm.reshape(-1, 2).T
            power += (data ** 2).sum(axis=1)
    if not np.isfinite(power).all() or not power.max():
        raise UserError("原声双声道为空或失效，请核对是否应保留原件。")
    return tuple(np.sqrt(power / power.max()))


def process(pid, slots=None, match_original=True, target_db=None):
    """Trim silence, match the original's loudness, convert to the client's format. Keeps the source untouched."""
    row, design = _design(pid)
    data = load_manifest(design)
    enc = require_encoder()  # before touching anything: a missing encoder is an install step, not a crash
    done = []
    for item in data["items"]:
        if slots and item["slot"] not in slots and Path(item["slot"]).stem not in slots:
            continue
        samples = trim(decode(env.WORK / item["source"]))
        if not len(samples):
            raise UserError(f"{item['slot']} 的音频全是静音。")
        reference, blob = None, None
        try:
            blob = original_bytes(item["slot"])
        except UserError:
            if item.get("path_verified"):
                raise
        spec = ogg_info(blob) if blob else None
        rate, channels = (spec["rate"], spec["channels"]) if spec else (SAMPLE_RATE, enc["channels"])
        if match_original:
            try:
                reference = decode(blob) if spec else None
            except UserError:
                reference = None
        target = target_db if target_db is not None else (rms_db(trim(reference)) if reference is not None and len(reference) else -18.0)
        leveled, gain = level(samples, target)
        # keyed by the whole slot (effect/x.ogg and x.ogg of one class are different sounds) and by the source, so an
        # earlier version's processed file survives a replacement and `media undo` can bring it back without reprocessing
        slot_dir = Path(*item["slot"].removesuffix(".ogg").split("/")[1:])
        dest = env.DESIGN / design / "audio" / "processed" / slot_dir / f"{Path(item['source']).stem}.ogg"
        pan = _stereo_pan(blob) if spec and channels == 2 else None
        encode_ogg(leveled, dest, enc, rate=rate, channels=channels, pan=pan)
        check = decode(dest)
        item["processed"] = dict(file=env.rel(dest), seconds=round(len(check) / SAMPLE_RATE, 3), rms_db=round(rms_db(check), 1),
                                 peak_db=round(peak_db(check), 1), gain_db=round(gain, 1), target_rms_db=round(target, 1),
                                 encoder=enc["name"], rate=rate, channels=channels, target_format_verified=bool(spec), t=now(),
                                 original_seconds=round(len(reference) / SAMPLE_RATE, 3) if reference is not None else None)
        if enc.get("note"):
            item["processed"]["note"] = enc["note"]
        item["built"] = None
        done.append(item)
    with _lock(design):  # encoding took a while: keep what was imported or undone meanwhile
        data = load_manifest(design)
        now_there = {(i["slot"], i["source"]): i for i in data["items"]}
        for item in done:
            if (item["slot"], item["source"]) in now_there:
                now_there[(item["slot"], item["source"])].update(processed=item["processed"], built=None)
        save_manifest(design, data)
    return done


@_exclusive
def build(pid, allow_custom=False):
    """Pack processed sounds into one NPK under their official paths, then read it back.

    Paths that were not found in the client (custom_path) are refused unless allow_custom; older manifests without
    path_verified are checked against the client now.
    """
    from dnf_resources import read_npk, write_npk
    row, design = _design(pid)
    data = load_manifest(design)
    ready = [i for i in data["items"] if i.get("processed")]
    if not ready:
        raise UserError("还没有处理好的音频。先运行 dnfmodel audio process。")
    for item in ready:
        if "path_verified" not in item:  # recorded before paths were checked
            try:
                item["path_verified"] = bool(official_entry(item["slot"]))
            except UserError:
                item["path_verified"] = False
            item["custom_path"] = not item["path_verified"]
    unverified = sorted(i["slot"] for i in ready if not i.get("path_verified"))
    if unverified and not allow_custom:
        raise UserError("这些路径没有核对通过（本机客户端里没有，或不是本工程职业的音效），打包后游戏不一定会用，或会改到别的职业："
                        + "、".join(unverified) + "。确认是有意的自定义路径再加 --custom-path 打包，否则用 dnfmodel audio catalog 换成本职业的原版条目。")
    entries = []
    for item in ready:
        blob = (env.WORK / item["processed"]["file"]).read_bytes()
        fmt = ogg_info(blob)
        if not fmt or not fmt["seconds"]:
            raise UserError(f"{item['slot']} 不是有效的 Ogg Vorbis 文件。")
        if item.get("path_verified"):
            original = ogg_info(original_bytes(item["slot"]))
            if original and any(original[x] != fmt[x] for x in ("rate", "channels")):
                raise UserError(f"{item['slot']} 与原版格式不符，请重新执行 audio process。")
        entries.append((item["slot"], blob))
    package = package_path(design)
    package.parent.mkdir(parents=True, exist_ok=True)
    package.write_bytes(write_npk(sorted(entries)))
    back = {e["path"]: e for e in read_npk(package)}
    with package.open("rb") as stream:
        for path, blob in entries:
            e = back[path]
            stream.seek(e["offset"])
            if stream.read(e["length"]) != blob:
                raise UserError(f"回读不一致：{path}")
    from .common import sha256
    report = dict(package=env.rel(package), sha256=sha256(package), entries=len(entries), built=now(),
                  readback_identical=True, ingame_verified=False, mock_items=[i["slot"] for i in ready if i.get("mock")],
                  unverified_paths=unverified,
                  install_hint="退出游戏后把这个文件放进游戏的 SoundPacks 文件夹（不用改名、不覆盖原文件，拿走就恢复原版）。"
                               "独立文件名、内部路径与原版相同的包放进 SoundPacks 能盖过原版：2026-12-23 玩家实机确认了女法师普攻 wz_atk_01~03；其他职业和类别未测。")
    write_json(package.with_suffix(".validation.json"), report)
    for item in ready:
        item["built"] = dict(package=env.rel(package), t=report["built"])
    save_manifest(design, data)
    return report


def listing(pid):
    row, design = _design(pid)
    data = load_manifest(design)
    return dict(project=row["id"], design=design, encoder=encoder()["name"], items=data["items"])


# ---------------------------------------------------------------- every voice line of the class, for the workbench page

SUBCLASS = {
    "weaponmaster": "剑魂", "soulbringer": "鬼泣", "berserker": "狂战士", "asura": "阿修罗", "ghostblade": "剑影",
    "swordmaster": "剑宗", "demonslayer": "剑魔", "vagabond": "剑帝", "darktemplar": "暗帝", "blade": "刃影",
    "nenmaster": "气功师", "striker": "散打", "streetfighter": "街霸", "grappler": "柔道家",
    "ranger": "漫游枪手", "launcher": "枪炮师", "mechanic": "机械师", "spitfire": "弹药专家", "assault": "合金战士", "paramedic": "协战师",
    "elementalmaster": "元素师", "summoner": "召唤师", "battlemage": "战斗法师", "witch": "魔道学者", "enchantress": "小魔女",
    "elementalbomber": "魔皇", "glacialmaster": "冰结师", "bloodmage": "血法师", "swiftmaster": "逐风者", "dimensionwalker": "次元行者",
    "crusader": "圣骑士", "infighter": "蓝拳圣使", "exorcist": "驱魔师", "avenger": "复仇者",
    "inquisitor": "异端审判者", "shaman": "巫女", "mistress": "诱魔者",
    "rogue": "刺客", "necromancer": "死灵术士", "kunoichi": "忍者", "shadowdancer": "影舞者",
    "elvenknight": "精灵骑士", "chaos": "混沌魔灵", "paladin": "帕拉丁", "dragonknight": "龙骑士",
    "vanguard": "征战者", "duelist": "决战者", "dragonianlancer": "狩猎者", "darklancer": "暗枪士",
    "hitman": "暗刃", "agent": "特工", "troubleshooter": "战线佣兵", "specialist": "源能专家",
    "muse": "缪斯", "traveler": "旅人", "hunter": "猎人", "vigilante": "妖护使", "chimera": "奇美拉",
}
TIERS = {"ac": "一次觉醒", "aq2": "二次觉醒", "aq3": "三次觉醒"}
# Actions every subclass has, with nothing but numbers after the action: wz_atk_01, sw_1atk_02, wz_dmg_03. A longer name
# (wz_teana_atk_01, wz_die_en) belongs to one form, skill or subclass.
COMMON = re.compile(r"^[a-z]+_(\d?atk|dash_?atk|jump_?atk|dash_(hit|fall)|dmg|damage|hurt|die|death|jump|walk|wait|backstep|nomana|"
                    r"cooltime)(_\d+)*$")


def _subclass_name(word, class_id):
    # the female priest has "infighter" files too, but no confirmed Chinese name for them: 蓝拳圣使 is the male priest's
    return word if (class_id, word) == ("priest_at", "infighter") else SUBCLASS.get(word, word)


def voice_scope(path, class_id=None):
    """Who hears a voice line, from its file name: dict(scope="subclass"|"class"|"skill", subclass, tier). "skill" means the
    name does not say: whoever has that skill or form."""
    stem = _stem(path)
    awake = re.match(r"^[a-z]+_(ac|aq[23])(?:_|$)(?:vo(?:_|$))?([a-z]+)?", stem)
    if awake:
        tier, sub = TIERS[awake.group(1)], awake.group(2)
        return dict(scope="subclass" if sub else "class", subclass=_subclass_name(sub, class_id), tier=tier)
    named = re.match(r"^([a-z]+)_[fm]_vo_", stem) or re.match(r"^[a-z]+_([a-z]+)_meet$", stem)
    if named and named.group(1) in SUBCLASS:
        return dict(scope="subclass", subclass=_subclass_name(named.group(1), class_id), tier=None)
    return dict(scope="class" if COMMON.match(stem) else "skill", subclass=None, tier=None)


def needs_processing(item):
    return not item.get("processed") or not (env.WORK / item["processed"]["file"]).is_file()


def voices(pid):
    """Every voice line of the project's class with what the project does to it: the workbench page's whole state."""
    row, design = _design(pid)
    cid = class_of(design)
    cat = catalog(cid)
    with _lock(design):
        data = load_manifest(design)
    items = {i["slot"]: i for i in data["items"]}
    undoable = {h["slot"] for h in data.get("history") or [] if h.get("op") != "undo" and not h.get("undone")}
    rows = [r for r in cat["items"] if r["group"] == "voice"]
    keys = event_groups([r["path"].lower() for r in rows], cat)
    events = {}
    for r in sorted(rows, key=lambda r: r["path"].lower()):
        path = r["path"].lower()
        key, random = keys[path]
        ev = events.setdefault(key, dict(event=key, category=r["category"], label=r["label"], random=random,
                                         **voice_scope(path, cid), lines=[]))
        item = items.get(path)
        line = dict(slot=path, name=path.rsplit("/", 1)[-1], seconds=r.get("seconds"), can_undo=path in undoable, new=None)
        if item:
            ready = not needs_processing(item)
            line["new"] = dict(play=item["processed"]["file"] if ready else item["source"], processed=ready,
                               built=bool(ready and item.get("built")), seconds=item["processed"]["seconds"] if ready else None,
                               file=(item.get("meta") or {}).get("original_name") or Path(item["source"]).name,
                               provider=item["provider"], mock=bool(item.get("mock")), text=item.get("text"),
                               ingame_verified=bool(item.get("ingame_verified")))
        ev["lines"].append(line)
    for ev in events.values():
        ev["replaced"] = sum(1 for line in ev["lines"] if line["new"])
    official = {r["path"].lower() for r in rows}
    package = package_path(design)
    pending = [i["slot"] for i in data["items"] if needs_processing(i)]
    there = package.is_file()
    state = ("none" if not data["items"] else "missing" if not there else
             "ready" if not pending and all(i.get("built") for i in data["items"]) else "stale")
    categories = [c for g, c, _, _ in CATEGORY_RULES if g == "voice"]
    enc = encoder()
    return dict(project=row["id"], design=design, class_id=cid, folder=cat["folder"], total=len(rows), audio_xml=cat["audio_xml"],
                categories=[dict(id=c, label=CATEGORY_LABEL[c], count=sum(1 for r in rows if r["category"] == c)) for c in categories],
                replaced=sum(e["replaced"] for e in events.values()), events=list(events.values()), pending=pending,
                others=sorted(s for s in items if s not in official), encoder=dict(ok=enc["ok"], fix=enc.get("fix")),
                package=dict(state=state, path=str(package) if there else None, bytes=package.stat().st_size if there else None,
                             soundpacks=str(_game_root() / "SoundPacks")))


def module_status(design):
    """{"voice": (status, detail), "sfx": (...)} from the manifest and the packed NPK on disk.

    done: every verified item of the group (an official path of this class) is processed and inside a built package that
    still exists. Unverified custom paths (--custom-path) are listed but neither count toward done nor hold it back.
    """
    items = load_manifest(design).get("items") or []
    result = {}
    for module in ("voice", "sfx"):
        mine = [i for i in items if i.get("category") == module]
        ready = [i for i in mine if i.get("processed")]
        packed = [i for i in ready if (i.get("built") or {}).get("package") and (env.WORK / i["built"]["package"]).is_file()]
        unverified = [i for i in mine if i.get("path_verified") is False]
        counted = [i for i in mine if i.get("path_verified") is not False]
        if not mine:
            result[module] = ("todo", "")
            continue
        detail = f"已有 {len(mine)} 条，处理好 {len(ready)} 条，已打包 {len(packed)} 条。"
        if unverified:
            detail += f"{len(unverified)} 条是未核对的自定义路径（客户端里没有或不是本职业），不计入完成。"
        done = bool(counted) and all(i in packed for i in counted)
        result[module] = ("done" if done else "in_progress", detail)
    return result
