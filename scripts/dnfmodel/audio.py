"""Voice lines and sound effects: what the class has in the client, new audio from any provider, processing and packing.

Verified facts this module relies on (2026-12, local client):
- Character sounds are Ogg Vorbis files, 44.1 kHz mono, inside SoundPacks/sounds_char_<folder>[_effect|_weapon].npk,
  the same NeoplePack_Bill container as image packs. Internal paths look like sounds/char/swordman_f/sw_1atk_01.ogg.
- <game>/audio.xml maps tags to files: VOICE for character voice, EFFECT for sound effects.

Not verified here: how the client orders a patch NPK against the official SoundPacks. A packed file is an offline result;
the player confirms it in game. Every manifest keeps "generated", "built" and "ingame_verified" apart.

Providers share one interface (generate -> a file on disk). ElevenLabs is optional; local files, a command template and a
mock for tests work without any account. Paid calls need --confirm-paid and are logged to design/<id>/costs.jsonl.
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
    folder = sound_folder(class_id)
    root = _game_root()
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


def original_bytes(path):
    """The official bytes of one sound path, read from SoundPacks."""
    from dnf_resources import read_npk
    root = _game_root() / "SoundPacks"
    parts = path.lower().split("/")
    folder = parts[2] if len(parts) > 3 else ""
    for pack in sorted(root.glob(f"sounds_char_{folder}*.npk")):
        for entry in read_npk(pack):
            if entry["path"].lower() == path.lower():
                with pack.open("rb") as stream:
                    stream.seek(entry["offset"])
                    return stream.read(entry["length"])
    raise UserError(f"客户端里没有 {path}。")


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


def _slot(design, slot):
    """A full sound path from a file name, tag or path of the project's class."""
    cid = class_of(design)
    if "/" in slot:
        return slot.replace("\\", "/").lower(), None
    items = catalog(cid, with_duration=False)["items"]
    key = slot.lower().removesuffix(".ogg")
    hit = next((i for i in items if i["path"].lower().rsplit("/", 1)[-1].removesuffix(".ogg") == key
                or key in (t.lower() for t in i["tags"])), None)
    if not hit:
        raise UserError(f"职业 {cid} 没有音效 {slot}。用 dnfmodel audio catalog 查看可替换的条目。")
    return hit["path"].lower(), hit


def _register(design, slot, source_file, provider, meta, category=None, text=None, license_note=None):
    path, hit = _slot(design, slot)
    data = load_manifest(design)
    group = (hit or {}).get("group") or category or ("voice" if "/effect/" not in path and "/weapon/" not in path else "sfx")
    items = [i for i in data["items"] if i["slot"] != path]
    item = dict(slot=path, category=group, label=(hit or {}).get("label"), provider=provider, source=env.rel(source_file),
                text=text, meta=meta, generated=now(), processed=None, built=None, ingame_verified=False,
                license=license_note or ("玩家提供，使用权由玩家确认" if provider == "local" else f"{provider} 生成，遵守服务条款"),
                mock=provider == "mock")
    items.append(item)
    data["items"] = sorted(items, key=lambda i: i["slot"])
    save_manifest(design, data)
    return item


def import_file(pid, file, slot, note=None):
    row, design = _design(pid)
    file = Path(file)
    if not file.is_file():
        raise UserError(f"找不到音频文件 {file}")
    dest = env.DESIGN / design / "audio" / "sources" / f"{Path(slot).stem}_{file.name}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(file, dest)
    decode(dest)  # fail early on unsupported files
    return _register(design, slot, dest, "local", dict(original_name=file.name), license_note=note)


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
    """Any local tool: a command template with {text}, {out}, {voice}, {seconds} placeholders."""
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


def provider(name):
    name = name or providers_config().get("audio", {}).get("provider") or "mock"
    if name == "mock":
        return MockProvider()
    if name == "elevenlabs":
        return ElevenLabsProvider()
    if name == "command":
        return CommandProvider()
    raise UserError(f"未知的音频服务 {name}。可用：elevenlabs、command、mock，或用 dnfmodel audio import 导入文件。")


def generate(pid, slot, text, provider_name=None, mode="voice", confirm_paid=False, **opts):
    row, design = _design(pid)
    p = provider(provider_name)
    if p.paid and not confirm_paid:
        raise UserError(f"{p.name} 是付费服务。本次约 {len(text or '')} 个字符。玩家同意后加 --confirm-paid 再运行。")
    folder = env.DESIGN / design / "audio" / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    suffix = ".wav" if p.name == "mock" else ".mp3" if p.name == "elevenlabs" else Path(opts.get("ext") or ".wav").suffix
    out = folder / f"{Path(slot).stem}_{p.name}_{now()[:19].replace(':', '').replace('-', '')}{suffix}"
    meta = p.generate(mode, text, out, **opts)
    if p.paid:
        append_jsonl(env.DESIGN / design / "costs.jsonl", dict(kind="audio", provider=p.name, slot=slot, characters=len(text or ""),
                                                              estimate_only=True, note="以服务商账单为准"))
    return _register(design, slot, out, p.name, meta, category="sfx" if mode == "sfx" else "voice", text=text)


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


def encoder():
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        listing = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, errors="replace").stdout
        if "libvorbis" in listing:
            return dict(name="ffmpeg-libvorbis", path=ffmpeg, channels=1)
    return dict(name="pyav-vorbis", path=None, channels=2,
                note="FFmpeg 自带的 vorbis 编码器只支持双声道，输出为两路相同的立体声。装有带 libvorbis 的 ffmpeg 时改为单声道。")


def encode_ogg(samples, dest):
    """Ogg Vorbis at 44.1 kHz like the client's files. Returns the encoder used."""
    import numpy as np
    enc = encoder()
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if enc["path"]:
        tmp = dest.with_suffix(".tmp.wav")
        _write_wav(tmp, samples, SAMPLE_RATE)
        result = subprocess.run([enc["path"], "-hide_banner", "-loglevel", "error", "-y", "-i", str(tmp), "-ac", "1", "-ar", str(SAMPLE_RATE),
                                 "-c:a", "libvorbis", "-q:a", "4", str(dest)], capture_output=True, text=True, errors="replace")
        tmp.unlink(missing_ok=True)
        if result.returncode:
            raise UserError(f"ffmpeg 编码失败：{result.stderr[-300:]}")
        return enc
    import av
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
    return enc


def process(pid, slots=None, match_original=True, target_db=None):
    """Trim silence, match the original's loudness, convert to the client's format. Keeps the source untouched."""
    row, design = _design(pid)
    data = load_manifest(design)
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
        dest = env.DESIGN / design / "audio" / "processed" / item["slot"].rsplit("/", 1)[-1]
        enc = encode_ogg(leveled, dest)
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


def build(pid):
    """Pack processed sounds into one NPK under their official paths, then read it back."""
    from dnf_resources import read_npk, write_npk
    row, design = _design(pid)
    data = load_manifest(design)
    ready = [i for i in data["items"] if i.get("processed")]
    if not ready:
        raise UserError("还没有处理好的音频。先运行 dnfmodel audio process。")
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
