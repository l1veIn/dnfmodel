"""Render an approved cue sheet without installing, uploading or editing originals.

Optional DSP dependencies are only needed for this batch subcommand. Files
and sample ranges are explicit, never guessed from a character name.
"""
import functools
import hashlib
import io
import json
import math
from pathlib import Path

from . import audio_events
from .common import UserError


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _db(value):
    return 20 * math.log10(max(float(value), 1e-8))


def _render_all(game, index, entries, folder):
    try:
        import numpy as np
        import soundfile as sf
        import soxr
        from scipy import ndimage, signal
    except ImportError as exc:
        raise UserError("按原声道渲染需要 numpy、scipy、soundfile 和 soxr。") from exc

    def rms(vector):
        return _db(np.sqrt(np.mean(vector * vector, dtype="float64")))

    @functools.lru_cache(16)
    def source(path):
        data = path.read_bytes()
        wave, rate = sf.read(io.BytesIO(data), dtype="float32")
        return _sha(data), wave, rate

    def encode(wave, rate):
        buf = io.BytesIO()
        channels = 1 if wave.ndim == 1 else wave.shape[1]
        with sf.SoundFile(buf, "w", samplerate=rate, channels=channels, format="OGG",
                          subtype="VORBIS", compression_level=.32) as stream:
            for part in range(0, len(wave), 8192):
                stream.write(wave[part:part + 8192])
        blob = buf.getvalue()
        decoded, actual_rate = sf.read(io.BytesIO(blob), dtype="float32")
        if actual_rate != rate or decoded.shape != wave.shape or not np.isfinite(decoded).all():
            raise ValueError("Ogg 编码回读不一致")
        return blob, decoded

    def render(entry, spec):
        # Inputs are whole lines or explicitly reviewed source-sample boundaries.
        path = (folder / entry["source"]).resolve()
        digest, data, sr = source(path)
        if entry.get("source_sha256", digest) != digest or entry.get("source_rate", sr) != sr:
            raise ValueError("输入录音或采样率已变化")
        first, last = entry.get("samples", [0, len(data)])
        if type(first) is not int or type(last) is not int or not 0 <= first < last <= len(data) or last - first < .04 * sr:
            raise ValueError("原始录音取样范围不正确")
        with (game / "SoundPacks" / spec["pack"]).open("rb") as stream:
            stream.seek(spec["offset"])
            original = stream.read(spec["bytes"])
        ref, rate = sf.read(io.BytesIO(original), dtype="float32")
        channels = 1 if ref.ndim == 1 else ref.shape[1]
        if (rate, channels) != (spec.get("rate"), spec.get("channels")) or channels not in (1, 2):
            raise ValueError("原声格式与索引不符或不支持其声道数")
        if not np.isfinite(ref).all() or np.max(abs(ref)) < .0001:
            raise ValueError("原轨静音或失效，先核对保留依据")
        env = abs(ref) if ref.ndim == 1 else abs(ref).max(axis=1)
        active = np.flatnonzero(env > env.max() * .023)
        start, stop = int(active[0]), int(active[-1]) + 1
        delay = float(entry.get("delay", min(max(0., len(ref)/rate - (last-first)/sr - .025),
                                              start/rate if start/rate > .085 else 0.)))
        if not 0 <= delay <= len(ref) / rate or delay + (last-first)/sr > len(ref)/rate + .30:
            raise ValueError("录音超出原动作窗口，请另选短句")
        y = data[first:last].astype("float64")
        if y.ndim > 1:
            y = y.mean(axis=1)
        if not np.isfinite(y).all() or np.max(abs(y)) < .0001:
            raise ValueError("录音无有效发声")
        if sr != rate:
            y = soxr.resample(y, sr, rate, quality="HQ")
        y = signal.sosfilt(signal.butter(2, 60, fs=rate, btype="highpass", output="sos"), y)
        short = entry.get("short", False)
        attack = int(rate * (.009 if short else .004))
        release = int(min(len(y) * .17, rate * (.07 if short else .021)))
        y[:attack] *= np.sin(np.linspace(0, math.pi / 2, attack)) ** 2
        y[-release:] *= np.cos(np.linspace(0, math.pi / 2, release)) ** 2
        y /= max(1e-7, np.max(abs(y)))
        target = float(np.clip(round(rms(ref[start:stop])/2)*2, -26, -14 if ref.ndim == 2 else -10))
        pan = tuple(round(rms(ch), 2) for ch in ref.T) if ref.ndim == 2 else ()
        key = (digest, first, last, rate, target, delay, pan, short)
        if key not in cache:
            amp = 10 ** (target / 20)
            if amp / np.sqrt(np.mean(y*y)) > .86:
                window = ndimage.maximum_filter1d(abs(y), size=int(rate * .029))
                envelope = ndimage.uniform_filter1d(window, size=int(rate * .012))
                y /= np.maximum(.15, envelope) ** .52
            y *= amp / np.sqrt(np.mean(y*y))
            if pan:
                levels = 10 ** ((np.array(pan) - np.max(pan)) / 20)
                y = y[:, None] * levels[None, :] / np.sqrt(np.mean(levels**2))
            for _ in range(4):
                z = abs(y)
                w = np.sign(y) * (np.minimum(z, .69) + .127*np.tanh(np.maximum(0., z-.69)/.127))
                if rms(w) > target - 1.25:
                    break
                y *= 1.105
            if delay:
                w = np.pad(w, [(round(delay*rate), 0)] + ([(0, 0)] if pan else []))
            for _ in range(4):
                blob, decoded = encode(w, rate)
                peak = _db(np.max(abs(decoded)))
                if peak <= -1.01:
                    break
                w *= 10 ** ((-1.25 - peak)/20)
            if not -53 < peak <= -1 or len(decoded) > len(ref) + rate * .301:
                raise ValueError("回读响度或长度异常")
            if len(pan) == 2 and abs(rms(decoded[:, 0])-rms(decoded[:, 1])-pan[0]+pan[1]) > 1.35:
                raise ValueError("左右声道电平偏差过大")
            cache[key] = blob, peak
        blob, peak = cache[key]
        return blob, dict(entry, samples=[first, last], source_rate=sr, source_sha256=digest,
                          original_sha256=_sha(original), sha256=_sha(blob), rate=rate,
                          channels=spec["channels"], target_db=target, peak_db=round(peak, 3), delay=delay)

    cache, output, details = {}, {}, []
    for item in entries:
        name = item["path"]
        try:
            output[name], record = render(item, index[name])
        except (ValueError, OSError, RuntimeError, TypeError, KeyError) as exc:
            raise UserError(f"{name} 无法处理。{exc}") from exc
        details.append(record)
    return output, details


def build(game_root, recipe, destination):
    """Build one character's independent candidate from a human-reviewed cue sheet."""
    from dnf_resources import read_npk, write_npk

    game = Path(game_root).resolve()
    config, dest = Path(recipe).resolve(), Path(destination).resolve()
    if dest.exists() or dest.is_relative_to(game):
        raise UserError("请用游戏目录外的新输出目录。")
    spec = json.loads(config.read_text("utf-8-sig"))
    classes, rows = spec["classes"], spec["lines"]
    if not classes or not rows:
        raise UserError("请在选句表中提供 classes 和 lines。")
    idx = audio_events.scan(game, classes)
    accepted = {item["path"]: item for item in idx["items"] + idx["candidates"]}
    report = audio_events.audit(idx, [r["path"] for r in rows], preserved=spec.get("preserved"))
    if report["duplicates"] or report["unexpected"] or any(q["path"] not in accepted for q in rows):
        raise UserError("有重复、未核对或非规范内部路径。")
    # A partial sample may be useful to listen to, but must not silently become a release.
    report["source_review"] = [
        {"path": row["path"], "status": row.get("speaker_status", "unrecorded")}
        for row in rows if row.get("speaker_status") != "confirmed"]
    if not spec.get("sample") and any(row.get("speaker_status") in ("uncertain", "rejected") for row in rows):
        raise UserError("选句表有待核或错标声源，请换句、确认后重建或仅做 sample。")
    if not spec.get("sample") and (not report["complete"] or report["missing_candidates"]):
        raise UserError("选句表仍有缺口或未确认的同名候选。先核对覆盖，局部试听可用 sample。")
    sounds, trace = _render_all(game, accepted, rows, config.parent)
    label = "sample" if spec.get("sample") else "voice"
    dest.mkdir(parents=True, exist_ok=False)
    package = dest / ("A_" + label + "_Sound.npk")
    raw = write_npk(sorted(sounds.items()))
    package.write_bytes(raw)
    actual = package.read_bytes()
    unpacked = read_npk(package)
    if len(unpacked) != len(sounds) or any(actual[r["offset"]:r["offset"]+r["length"]] != sounds.get(r["path"])
                                          for r in unpacked):
        raise UserError("成品回读失败，不得发布。")
    # Existing local tools rely on trace hashes and sample offsets. Only the isolated
    # release handoff emits the public allowlist of labels, with no source details.
    for name, data in (("voice_labels", {"lines": trace}), ("coverage", report),
                       ("preserved", report["preserved"])):
        (dest / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    return dict(package=str(package), sha256=_sha(raw), entries=len(sounds),
                sample=bool(spec.get("sample")), complete=report["complete"],
                active_partial_groups=len(report["active_partial_groups"]),
                speaker_review=len(report["source_review"]), verified_ingame=False)
