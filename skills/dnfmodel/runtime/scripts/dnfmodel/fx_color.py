"""CPU colour editing for an IMG, with no game, project, network or GPU dependency.

Adapted from DNF 新工艺工具包 (MIT, copyright 2026 l1veIn). Keep the IMG version,
frame records, links and packing. In particular, never decode DXT to a V2 replacement.
"""
from __future__ import annotations

import colorsys
import io
import struct
import zlib

import numpy as np
from PIL import Image

from .common import UserError
from dnf_img import V5
from dnf_resources import IMG_MAGIC, ImgArchive


HUES = dict(红=0, 橙=28, 金=42, 黄=50, 黄绿=80, 绿=120, 青绿=155, 青=180, 天蓝=205,
            蓝=230, 紫=275, 品红=305, 玫红=335)


def _hue(text):
    text = text.strip()
    v = HUES[text] if text in HUES else float(text)
    if not 0 <= v <= 360:
        raise ValueError
    return v


def parse_mapping(mapping: str):
    """Return ordered (source hue, half-width, target hue, saturation multiplier) rules."""
    if not isinstance(mapping, str):
        raise UserError("换色规则需要文本，例如 蓝>金。")
    rules = []
    for part in mapping.replace("，", ",").split(","):
        try:
            source, target = (s.strip() for s in part.split(">"))
            dst, sep, factor = target.partition("*")
            scale = float(factor) if sep else 1.0
            if not 0 <= scale <= 4:
                raise ValueError
            if source == "全部":
                center, width = 0, 180
            elif "-" in source:
                start, end = map(_hue, source.split("-"))
                width = 180 if end - start == 360 else ((end - start) % 360) / 2
                if not width:
                    raise ValueError
                center = (start + width) % 360
            else:
                center, width = _hue(source), 20
            rules.append((center, width, _hue(dst), scale))
        except ValueError as exc:
            raise UserError(f"换色规则「{part}」无效。请写 蓝>金,紫>红、全部>紫 或 260-320>45*0.8。"
                            f"可用色名为{'、'.join(HUES)}，色相 0–360，饱和倍率 0–4。") from exc
    return rules


def _tint(rgb, rules):
    """Feather the hue boundary, preserve luma, leave greys alone. Bound working RAM per chunk."""
    result = np.empty_like(rgb)
    for start in range(0, len(rgb), 65536):
        sl = slice(start, start + 65536)
        src = rgb[sl].astype(np.float32)
        high = src.max(axis=1)
        span = high - src.min(axis=1)
        sat = span / np.maximum(high, 1)
        r, g, b = src.T
        delta = np.maximum(span, 1)
        hue = np.where(high == r, ((g - b) / delta) % 6,
                       np.where(high == g, (b - r) / delta + 2, (r - g) / delta + 4)) * 60
        weight = np.zeros_like(span)
        dst = src.copy()
        for center, width, target, scale in rules:
            dist = np.abs((hue - center + 180) % 360 - 180)
            strength = np.clip(1 - (dist - width) / 12, 0, 1)
            mask = strength > weight
            unit = np.asarray(colorsys.hsv_to_rgb(target / 360, 1, 1), dtype=np.float32)
            chroma = high[mask] * np.minimum(sat[mask] * scale, 1)
            dst[mask] = high[mask, None] - chroma[:, None] * (1 - unit)
            weight[mask] = strength[mask]
        weight *= np.clip((sat - .04) / .12, 0, 1) * np.clip((span - 4) / 8, 0, 1)
        luma = np.array([.299, .587, .114], dtype=np.float32)
        before, after = src @ luma, dst @ luma
        dst *= np.minimum(1, before / np.maximum(after, .001))[:, None]
        dst += (255 - dst) * np.clip((before - after) / np.maximum(255 - after, .001), 0, 1)[:, None]
        result[sl] = np.rint((src + weight[:, None] * (dst - src)).clip(0, 255))
    return result


def _rgb(words, bits):
    shifts = (sum(bits[1:]), bits[2], 0)
    rgb = np.empty((len(words), 3), np.uint8)
    for i, (size, shift) in enumerate(zip(bits, shifts)):
        channel = (words >> shift) & ((1 << size) - 1)
        rgb[:, i] = (channel << (8 - size)) | (channel >> (2 * size - 8))
    return rgb


def _pack(rgb, bits):
    levels = ((1 << np.array(bits)) - 1).astype(np.float32)
    r, g, b = np.rint(rgb * levels / 255).astype(np.uint16).T
    return (r << sum(bits[1:])) | (g << bits[2]) | b


def _edit_dds(raw, rules):
    codec = raw[84:88]
    if raw[:4] != b"DDS " or codec not in (b"DXT1", b"DXT3", b"DXT5"):
        raise UserError("仅支持 DDS 的 DXT1、DXT3、DXT5 色块。")
    size = 8 if codec == b"DXT1" else 16
    h, w = struct.unpack_from("<II", raw, 12)
    if len(raw) != 128 + ((w + 3) // 4) * ((h + 3) // 4) * size:
        raise UserError("DDS 色块长度异常或带有额外纹理层。")
    # DXT3/5 store alpha separately in the first eight bytes of each block.
    output = bytearray(raw)
    blocks = np.frombuffer(output, np.uint8, offset=128).reshape(-1, size)[:, -8:]
    ends = blocks[:, :4].view("<u2")
    for start in range(0, len(blocks), 32768):
        sl = slice(start, start + 32768)
        old = ends[sl]
        next_rgb = _tint(_rgb(old.flatten(), (5, 6, 5)), rules)
        new = _pack(next_rgb, (5, 6, 5)).reshape(-1, 2)
        if codec == b"DXT1":
            # Preserve the original transparent / opaque mode and the interpolated colours.
            four = old[:, 0] > old[:, 1]
            swap = np.where(four, new[:, 0] < new[:, 1], new[:, 0] > new[:, 1])
            new[swap] = new[swap, ::-1]
            ix = blocks[sl, 4:].view("<u4")[:, 0]
            lo = np.uint32(0x55555555)
            ix[swap & four] ^= lo  # 0 <-> 1 and 2 <-> 3
            three = swap & ~four
            ix[three] ^= lo & ~(ix[three] >> 1)  # keep 2 and transparent 3
            ix[four & (new[:, 0] == new[:, 1])] = 0  # collapsed endpoints, all opaque
        old[:] = new
    return bytes(output)


def _inflate(data, expected):
    """Never replace a different compression scheme with zlib."""
    if data.startswith((b"\x8c\x0c", b"\xcc\x0c")):
        raise UserError("此图层使用 Oodle 压缩，暂不支持保留原压缩方式换色。")
    stream = zlib.decompressobj()
    raw = stream.decompress(data, expected + 1)
    if not stream.eof or stream.unused_data or len(raw) != expected:
        raise UserError("IMG 解压长度与原始尺寸不符。")
    return raw


def _inline(raw, kind):
    if kind == 16:
        return np.frombuffer(raw, np.uint8).reshape(-1, 4)[:, [2, 1, 0, 3]]
    words = np.frombuffer(raw, "<u2")
    rgb = _rgb(words, (5, 5, 5) if kind == 14 else (4, 4, 4))
    alpha = (words >> 15) * 255 if kind == 14 else (words >> 12) * 17
    return np.column_stack((rgb, alpha.astype(np.uint8)))


def _paint(rgba, rules, kind=None):
    pixels = rgba.copy()
    visible = pixels[:, 3] > 0
    pixels[visible, :3] = _tint(pixels[visible, :3], rules)
    if kind in (14, 15):
        alpha = pixels[:, 3].astype(np.uint16)
        if kind == 14:
            forms = _pack(pixels[:, :3], (5, 5, 5)) | ((alpha >> 7) << 15)
        else:
            forms = _pack(pixels[:, :3], (4, 4, 4)) | ((alpha >> 4) << 12)
        return forms.astype("<u2").tobytes()
    return (pixels[:, [2, 1, 0, 3]] if kind == 16 else pixels).tobytes()


def _frame_bytes(data, f, palette):
    kind, comp = f["kind"], f["comp"]
    if kind not in (14, 15, 16) or comp not in (5, 6):
        raise UserError(f"不支持此内联帧的像素或压缩格式（{kind}/{comp}）。")
    indexed = bool(palette and kind == 14 and comp == 6)
    expected = f["w"] * f["h"] * (1 if indexed else 4 if kind == 16 else 2)
    raw = data[f["offset"]:f["offset"] + f["length"]]
    if comp == 6:
        raw = _inflate(raw, expected)
    if len(raw) != expected or (indexed and max(raw, default=0) >= palette):
        raise UserError("内联像素数量或调色板索引异常。")
    return raw, indexed


class _Plain(ImgArchive):
    """Share the inline decoder with V5 to avoid per-pixel Python loops on palette frames."""

    def __init__(self, data):
        super().__init__(data)
        for f in self.frames:
            if "link" not in f:
                f.update(w=f["width"], h=f["height"], kind=f["color"], comp=f["compression"],
                         offset=f["data_offset"], length=f["data_length"])

    def image(self, index, palette=0):
        frame = self.resolve(index)
        w, h = frame["w"], frame["h"]
        if max(w, h) <= 1:
            return super().image(index)
        table = self.palettes[palette] if self.palettes else []
        raw, indexed = _frame_bytes(self.data, frame, len(table))
        pixels = np.asarray(table, np.uint8)[np.frombuffer(raw, np.uint8)] if indexed else _inline(raw, frame["kind"])
        return Image.fromarray(pixels.reshape(h, w, 4))


class _Atlas(V5):
    """Use the workbench reader, also supporting 16-bit and indexed V5 inline frames."""
    version = 5

    def dds(self, t):
        if t["kind"] == 16:
            raise UserError("此 V5 图层使用非 DXT 贴图，暂不支持原格式换色。")
        payload = self.data[t["offset"]:t["offset"] + t["length"]]
        if payload.startswith(b"DDS ") and len(payload) == t["full"]:
            raw = payload
        else:
            raw = _inflate(payload, t["full"])
        if raw[:4] != b"DDS " or struct.unpack_from("<II", raw, 12) != (t["h"], t["w"]):
            raise UserError("DDS 贴图尺寸与 IMG 记录不符。")
        return raw

    def _atlas(self, index):
        if index not in self._cache:
            if len(self._cache) >= 2:
                self._cache.clear()
            self._cache[index] = Image.open(io.BytesIO(self.dds(self.textures[index]))).convert("RGBA")
        return self._cache[index]

    def image(self, index):
        frame = self.resolve(index)
        w, h = frame["w"], frame["h"]
        if not frame.get("inline") or max(w, h) <= 1:
            return super().image(index)
        raw, indexed = _frame_bytes(self.data, frame, self.palette)
        if indexed:
            table = np.frombuffer(self.data, np.uint8, 4 * self.palette, 44).reshape(-1, 4)
            pixels = table[np.frombuffer(raw, np.uint8)]
        else:
            pixels = _inline(raw, frame["kind"])
        return Image.fromarray(pixels.reshape(h, w, 4))


def read_img(data: bytes):
    """Validate the header and frame table, exposing .frames, .resolve(i) and .image(i)."""
    if data[:16] != IMG_MAGIC or len(data) < 32:
        raise UserError("缺少完整的 IMG 文件头。")
    index_bytes, version, count = struct.unpack_from("<QII", data, 16)
    if version not in (2, 4, 5, 6) or not 0 < count <= 10000:
        raise UserError(f"不支持 IMG V{version} 或帧数异常（{count}）。")
    try:
        if version == 5:
            n, size, palette = struct.unpack_from("<iii", data, 32)
            if not 0 <= palette <= 256 or not 0 <= n <= 10000 or size not in (0, len(data)):
                raise UserError("V5 贴图数、调色板或文件长度异常。")
            img = _Atlas(data)
            img.palette = palette
            total = 44 + palette * 4 + n * 28 + index_bytes
            if index_bytes != sum(8 if "link" in f else 36 if f.get("inline") else 64 for f in img.frames):
                raise UserError("V5 帧表长度异常。")
            for t in img.textures:
                if (t["length"] <= 0 or not 128 < t["full"] <= 67108864
                        or min(t["w"], t["h"]) <= 0 or t["w"] * t["h"] > 16777216):
                    raise UserError("V5 贴图数据长度异常。")
                total += t["length"]
            total += sum(f["length"] for f in img.frames if f.get("inline"))
        else:
            img = _Plain(data)
            total = img.consumed
        if total != len(data):
            raise UserError("IMG 记录的长度与文件不符。")
        for f in img.frames:
            if "link" in f:
                if not 0 <= f["link"] < count:
                    raise UserError("IMG 链接帧越界。")
                img.resolve(f["index"])
                continue
            if min(f["w"], f["h"], f["length"]) < 0 or f["w"] * f["h"] > 16777216:
                raise UserError("IMG 帧尺寸或长度异常。")
            if "tex" in f:
                if not 0 <= f["tex"] < n:
                    raise UserError("V5 贴图编号越界。")
                t = img.textures[f["tex"]]
                x0, y0, x1, y1 = f["rect"]
                if not (0 <= x0 <= x1 <= t["w"] and 0 <= y0 <= y1 <= t["h"]):
                    raise UserError("V5 裁切范围越界。")
        return img
    except (struct.error, ValueError, IndexError) as exc:
        raise UserError("IMG 帧表不完整或有循环链接。") from exc


def recolor(data: bytes, mapping: str) -> bytes:
    rules = parse_mapping(mapping)
    img = read_img(data)
    v5 = img.version == 5
    palettes = [img.palette] if v5 else [len(p) for p in img.palettes]
    cursor = 40 if v5 else 36 if img.version == 6 else 32
    palette_offsets = []
    for size in palettes:
        palette_offsets.append((cursor + 4, size))
        cursor += 4 + size * 4
    end = cursor + (len(img.textures) * 28 if v5 else 0)
    header = bytearray(data[:end + struct.unpack_from("<Q", data, 16)[0]])
    parts = []
    used = False

    def replace(entry, pos, raw, updated, compressed):
        offset, size = entry["offset"], entry["length"]
        if raw == updated:
            parts.append(memoryview(data)[offset:offset + size])
        else:
            chunk = zlib.compress(updated) if compressed else updated
            if len(chunk) != size:  # uncompressed frames can store a zero in this field
                struct.pack_into("<i", header, pos, len(chunk))
            parts.append(chunk)

    try:
        for t in img.textures if v5 else ():
            dds = img.dds(t)
            replace(t, cursor + 12, dds, _edit_dds(dds, rules), data[t["offset"]:t["offset"] + 4] != b"DDS ")
            cursor += 28
        for f in img.frames:
            if "link" in f or "tex" in f:
                cursor += 8 if "link" in f else 64
                continue
            if max(f["w"], f["h"]) <= 1:
                parts.append(data[f["offset"]:f["offset"] + f["length"]])
            else:
                raw, indexed = _frame_bytes(data, f, min(palettes, default=0))
                used |= indexed
                updated = raw
                if not indexed:
                    # Large BGRA frames need only one chunk of temporary RGB arrays at a time.
                    updated = b"".join(_paint(_inline(raw[i:i + 262144], f["kind"]), rules, f["kind"])
                                       for i in range(0, len(raw), 262144))
                replace(f, cursor + 16, raw, updated, f["comp"] == 6)
            cursor += 36
    except (struct.error, ValueError, IndexError, zlib.error) as exc:
        raise UserError("无法无损读取此 IMG 的贴图或内联帧。") from exc
    if used:
        for offset, size in palette_offsets:
            table = np.frombuffer(data, np.uint8, 4 * size, offset).reshape(-1, 4)
            header[offset:offset + 4 * size] = _paint(table, rules)
    if v5 and struct.unpack_from("<i", data, 36)[0]:
        struct.pack_into("<i", header, 36, len(header) + sum(map(len, parts)))
    return b"".join([header, *parts])
