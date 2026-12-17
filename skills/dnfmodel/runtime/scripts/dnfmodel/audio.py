"""Voice lines and sound effects: what the class has in the client, new audio from any provider, processing and packing.

Verified facts this module relies on (2026-12, local client):
- Character sounds are Ogg Vorbis files, 44.1 kHz mono, inside SoundPacks/sounds_char_<folder>[_effect|_weapon].npk,
  the same NeoplePack_Bill container as image packs. Internal paths look like sounds/char/swordman_f/sw_1atk_01.ogg.
- <game>/audio.xml maps tags to files: VOICE for character voice, EFFECT for sound effects.

Not verified here: how the client orders a patch NPK against the official SoundPacks. A packed file is an offline result;
the player confirms it in game. Every manifest keeps "generated", "built" and "ingame_verified" apart.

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

import io
import json
import os
import re
import shlex
import shutil
import subprocess
import urllib.error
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
    ("voice", "death", "死亡", r"(^|_)die|death|dead"),
    ("voice", "awakening", "觉醒", r"awak|kakusei|ultimate|final|_3rd|2nd_|3rd_"),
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
    if pos < 0:
        return None
    channels = data[pos + 11]
    rate = int.from_bytes(data[pos + 12:pos + 16], "little")
    last = data.rfind(b"OggS")
    granule = int.from_bytes(data[last + 6:last + 14], "little", signed=True)
    seconds = granule / rate if rate and granule > 0 else None
    return dict(rate=rate, channels=channels, seconds=round(seconds, 3) if seconds else None)


def _xml_tags(game_root):
    path = game_root / "audio.xml"
    if not path.is_file():
        return {}
    tags = {}
    for event, elem in ET.iterparse(path, events=("end",)):
        if elem.tag in ("VOICE", "EFFECT", "UNINTERRUPTED_EFFECT") and elem.get("FILE"):
            file = elem.get("FILE").replace("\\", "/").lower()
            tags.setdefault(file, []).append(dict(tag=elem.get("ID"), kind=elem.tag))
        elem.clear()
    return tags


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


def catalog(class_id, with_duration=True):
    """Every sound file of a class in the local client with its tag, category and duration."""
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
    tags = _xml_tags(root)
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
    return dict(class_id=class_id, folder=folder, packs=[p.name for p in packs], audio_xml=(root / "audio.xml").is_file(), items=rows)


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
            from .brief import class_info
            info = class_info(b)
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
    path, hit, verified, problem = resolved
    data = load_manifest(design)
    group = (hit or {}).get("group") or category or ("voice" if "/effect/" not in path and "/weapon/" not in path else "sfx")
    items = [i for i in data["items"] if i["slot"] != path]
    item = dict(slot=path, category=group, label=(hit or {}).get("label"), provider=provider, source=env.rel(source_file),
                text=text, meta=meta, generated=now(), processed=None, built=None, ingame_verified=False,
                license=license_note or ("玩家提供，使用权由玩家确认" if provider == "local" else f"{provider} 生成，遵守服务条款"),
                mock=provider == "mock", path_verified=verified, custom_path=not verified)
    if problem:
        item["target_problem"] = problem
    items.append(item)
    data["items"] = sorted(items, key=lambda i: i["slot"])
    save_manifest(design, data)
    return item


def import_file(pid, file, slot, note=None, custom_path=False):
    row, design = _design(pid)
    file = Path(file)
    if not file.is_file():
        raise UserError(f"找不到音频文件 {file}")
    resolved = _slot(design, slot, custom_path)
    from .video import unique_path  # a new name per import: an earlier source with the same name is never overwritten
    with unique_path(env.DESIGN / design / "audio" / "sources", f"{Path(resolved[0]).stem}_{file.stem}", file.suffix.lower()) as dest:
        shutil.copy2(file, dest)  # a copy: the player's file is only read
        decode(dest)  # fail early on unsupported files
        return _register(design, resolved, dest, "local", dict(original_name=file.name), license_note=note)


# ---------------------------------------------------------------- providers


def providers_config():
    return read_json(env.STATE / "providers.json", {})


def save_provider(kind, **values):
    data = providers_config()
    data.setdefault(kind, {}).update({k: v for k, v in values.items() if v is not None})
    write_json(env.STATE / "providers.json", data)
    return data[kind]


class Provider:
    name = "base"
    paid = False

    def generate(self, mode, text, out, **opts):
        raise NotImplementedError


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


class ElevenLabsProvider(Provider):
    name = "elevenlabs"
    paid = True
    BASE = "https://api.elevenlabs.io"

    def __init__(self):
        self.key = secrets.get("elevenlabs")
        if not self.key:
            raise UserError("还没有配置 ElevenLabs 密钥。请玩家在自己的终端运行 dnfmodel secret set elevenlabs，"
                            "或设置环境变量 ELEVENLABS_API_KEY。不要把密钥发在聊天里。")
        self.base = os.environ.get("DNFMODEL_ELEVENLABS_BASE_URL", self.BASE).rstrip("/")

    def _post(self, path, body):
        request = urllib.request.Request(self.base + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                         headers={"xi-api-key": self.key, "Content-Type": "application/json", "Accept": "audio/mpeg"})
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return response.read(), response.headers
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode("utf-8", "replace")
            raise UserError(f"ElevenLabs 返回 {exc.code}：{detail}") from exc
        except urllib.error.URLError as exc:
            raise UserError(f"无法连接 ElevenLabs：{exc.reason}") from exc

    def voices(self):
        request = urllib.request.Request(self.base + "/v1/voices", headers={"xi-api-key": self.key})
        with urllib.request.urlopen(request, timeout=60) as response:
            rows = json.loads(response.read())["voices"]
        return [dict(voice_id=v["voice_id"], name=v.get("name"), category=v.get("category"), labels=v.get("labels")) for v in rows]

    def generate(self, mode, text, out, **opts):
        if mode == "sfx":
            body = {"text": text, "prompt_influence": float(opts.get("prompt_influence", 0.5))}
            if opts.get("seconds"):
                body["duration_seconds"] = float(opts["seconds"])
            data, headers = self._post("/v1/sound-generation", body)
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
            data, headers = self._post(f"/v1/text-to-speech/{voice}?output_format=mp3_44100_128", body)
        Path(out).write_bytes(data)
        return dict(characters=len(text or ""), request_id=headers.get("request-id"), mode=mode)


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
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        if result.returncode or not Path(out).is_file():
            raise UserError(f"音频命令失败（{result.returncode}）：{(result.stderr or result.stdout)[-400:]}")
        return dict(command=args[0])


PROVIDERS = {"mock": MockProvider, "elevenlabs": ElevenLabsProvider, "command": CommandProvider}
OUTPUT_SUFFIX = {"mock": ".wav", "elevenlabs": ".mp3", "command": ".wav"}


def provider_class(name):
    name = name or providers_config().get("audio", {}).get("provider") or "mock"
    if name not in PROVIDERS:
        raise UserError(f"未知的音频服务 {name}。可用：elevenlabs、command、mock，或用 dnfmodel audio import 导入文件。")
    return PROVIDERS[name]


def provider(name):
    return provider_class(name)()


def is_paid(name):
    """ElevenLabs always costs money; a command tool does when the player marked it with `audio provider --paid`."""
    cls = provider_class(name)
    return cls.paid or (cls.name != "mock" and bool(providers_config().get("audio", {}).get("paid")))


def generate(pid, slot, text, provider_name=None, mode="voice", confirm_paid=False, custom_path=False, estimate_usd=None,
             confirm_no_estimate=False, **opts):
    row, design = _design(pid)
    cls = provider_class(provider_name)
    resolved = _slot(design, slot, custom_path)  # an invalid target never costs a call
    paid = is_paid(cls.name)
    policy = None
    if paid:  # before the provider exists: no key lookup, request or subprocess when this refuses
        policy = secrets.require_paid_ok(design, row["id"], cls.name, confirm_paid, estimate_usd, f"约 {len(text or '')} 个字符",
                                         confirm_no_estimate=confirm_no_estimate)
    p = cls()
    from .video import unique_path
    with unique_path(env.DESIGN / design / "audio" / "sources", f"{Path(resolved[0]).stem}_{p.name}", OUTPUT_SUFFIX[p.name]) as out:
        meta = p.generate(mode, text, out, **opts)
        if not out.is_file():
            raise UserError(f"{p.name} 没有写出音频文件。")
    if paid:
        cost = dict(kind="audio", provider=p.name, slot=resolved[0], characters=len(text or ""), estimate_only=True, note="以服务商账单为准")
        if estimate_usd is not None:
            cost["estimate_usd"] = float(estimate_usd)
        append_jsonl(env.DESIGN / design / "costs.jsonl", cost)
        if policy and policy.get("note"):
            meta = dict(meta, budget_note=policy["note"])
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


def decode(source):
    """Mono float32 samples at 44.1 kHz from any file PyAV can read."""
    import av
    import numpy as np
    data = source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    try:
        container = av.open(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise UserError(f"无法读取音频：{exc}") from exc
    with container:
        if not container.streams.audio:
            raise UserError("文件里没有音轨。")
        resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
        chunks = []
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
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


def _ffmpeg_ogg(ffmpeg, samples, dest):
    tmp = Path(dest).with_suffix(".tmp.wav")
    _write_wav(tmp, samples, SAMPLE_RATE)
    try:
        result = subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(tmp), "-ac", "1", "-ar", str(SAMPLE_RATE),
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


def encode_ogg(samples, dest, enc=None):
    """Ogg Vorbis at 44.1 kHz like the client's files. Returns the encoder used."""
    enc = enc or require_encoder()
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if enc["path"]:
        _ffmpeg_ogg(enc["path"], samples, dest)
    else:
        _pyav_ogg(samples, dest)
    return enc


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
        reference = None
        if match_original:
            try:
                reference = decode(original_bytes(item["slot"]))
            except UserError:
                reference = None
        target = target_db if target_db is not None else (rms_db(trim(reference)) if reference is not None and len(reference) else -18.0)
        leveled, gain = level(samples, target)
        # keyed by the whole slot: effect/x.ogg and x.ogg of one class are different sounds
        dest = env.DESIGN / design / "audio" / "processed" / Path(*item["slot"].split("/")[1:])
        encode_ogg(leveled, dest, enc)
        check = decode(dest)
        item["processed"] = dict(file=env.rel(dest), seconds=round(len(check) / SAMPLE_RATE, 3), rms_db=round(rms_db(check), 1),
                                 peak_db=round(peak_db(check), 1), gain_db=round(gain, 1), target_rms_db=round(target, 1),
                                 encoder=enc["name"], channels=enc["channels"], t=now(),
                                 original_seconds=round(len(reference) / SAMPLE_RATE, 3) if reference is not None else None)
        if enc.get("note"):
            item["processed"]["note"] = enc["note"]
        item["built"] = None
        done.append(item)
    save_manifest(design, data)
    return done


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
    meta = patch_data(design) or {}
    out = out_dir(design, meta) if meta else env.OUTPUT / f"{design}_audio"
    stem = (meta.get("npk_stem") or f"A_{design}") + "_Sound"
    entries = []
    for item in ready:
        blob = (env.WORK / item["processed"]["file"]).read_bytes()
        if blob[:4] != b"OggS":
            raise UserError(f"{item['slot']} 不是 Ogg 文件。")
        entries.append((item["slot"], blob))
    package = out / "audio" / f"{stem}.npk"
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
                  install_hint="社区补丁通常放入游戏的 SoundPacks 目录。客户端如何排列补丁与原版音效未在本项目实机验证，请先备份、进游戏试听。")
    write_json(package.with_suffix(".validation.json"), report)
    for item in ready:
        item["built"] = dict(package=env.rel(package), t=report["built"])
    save_manifest(design, data)
    return report


def listing(pid):
    row, design = _design(pid)
    data = load_manifest(design)
    return dict(project=row["id"], design=design, encoder=encoder()["name"], items=data["items"])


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
