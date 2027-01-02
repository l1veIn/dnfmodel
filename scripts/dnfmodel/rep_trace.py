"""Read a bounded subset of SkillReplay files using Python's standard library.

This is a pose and sprite-use observer, not a scene renderer. We require a complete
known packet shape. We never hunt for resource IDs in untyped payloads. The ordinary
avatar pass is the pose witness; outlines, shadows and effect passes are not votes.
"""
from __future__ import annotations

import hashlib
import re
import struct
import zlib
from collections import Counter

from .common import UserError

_LIMIT = 32 << 20
_VERSIONS = {struct.pack("<f", n / 10): n for n in range(10, 20)}


class _Stream:
    def __init__(self, buf):
        self.buf = buf
        self.pos = 0

    def read(self, n):
        start = self.pos
        self.pos += n
        if self.pos > len(self.buf):
            raise UserError("录像数据截断。")
        return self.buf[start:self.pos]

    def u32(self):
        return int.from_bytes(self.read(4), "little")

    def finish(self):
        if self.pos != len(self.buf):
            raise UserError("录像块有多余字节，可能是不同格式。")


def _inflate(data):
    engine = zlib.decompressobj()
    try:
        plain = engine.decompress(data, _LIMIT + 1)
    except zlib.error as exc:
        raise UserError("录像压缩块损坏。") from exc
    if len(plain) > _LIMIT or not engine.eof or engine.unused_data:
        raise UserError("录像压缩块过大、截断或包含额外数据。")
    return plain


def _parts(data):
    if len(data) > _LIMIT:
        raise UserError("单个录像超过分析限制。")
    r = _Stream(data)
    check, size = r.u32(), r.u32()
    if len(data)-8 != size or zlib.crc32(data[8:]) != check:
        raise UserError("录像长度或 CRC32 校验失败。")
    tag, version, flag = r.read(1), _VERSIONS.get(r.read(4)), r.read(1)
    if not version or tag != b"\x01" or flag != b"\x00":
        raise UserError("暂不识别这个 REP 版本。")
    r.read(r.u32())  # opaque recording metadata
    scenes, dictionary = (_inflate(r.read(r.u32())) for _ in range(2))
    r.finish()
    return version, scenes, dictionary


def _sprites(packet, version):
    """Return (resource, frame, ordinary) tuples for known drawing envelopes only."""
    size = len(packet)
    if size > 4096:
        return ()
    if version < 17:
        # Old groups have a 12-byte state, then one or more typed 39-byte
        # sprite payloads and a group terminator. Some have a second state.
        if size >= 63 and packet[:4] == bytes(4) and packet[-4:] == b"\x01\0\0\0":
            start, end = 12, size-4
            if packet[12:20] == b"\0\0\0\0\x05\0\0\0" and packet[-8:-4] == b"\x01\0\0\0":
                start, end = 24, size-8
            if (end-start) % 47:
                return ()
            result = []
            for pos in range(start, end, 47):
                op, length, key, frame = struct.unpack_from("<IIII", packet, pos)
                if op not in (3, 4) or length != 39:
                    return ()
                result.append((key, frame, start == 12 and op == 3))
            return result
        if size == 47 and packet[:8] in (b"\x03\0\0\0\x27\0\0\0", b"\x04\0\0\0\x27\0\0\0"):
            return [(*struct.unpack_from("<II", packet, 8), False)]
    elif size >= 80 and packet[:4] == b"\x33\0\0\0" and packet[-6:] == b"\x34\0\0\0\0\0":
        start, end = 6, size-6
        if packet[6:10] == b"\x35\0\0\0" and packet[-16:-12] == b"\x35\0\0\0":
            start, end = 16, size-16
        if (end-start) % 68:
            return ()
        result = []
        for pos in range(start, end, 68):
            op, key, frame = struct.unpack_from("<III", packet, pos)
            if op not in (43, 44):
                return ()
            result.append((key, frame, start == 6 and op == 43))
        return result
    elif version >= 17 and size == 68 and packet[:4] in (b"\x2b\0\0\0", b"\x2c\0\0\0"):
        return [(*struct.unpack_from("<II", packet, 4), False)]
    return ()


def _decode(table, version):
    d = _Stream(table)
    width = 2 if version >= 15 else 4
    num = d.u32()
    if num > 250_000:
        raise UserError("录像指令字典过大。")
    commands, prior = {}, b""
    for _ in range(num):
        ident = d.u32()
        n = int.from_bytes(d.read(width), "little")
        if n > 1 << 20 or n < len(prior) or ident in commands:
            raise UserError("录像指令分组长度异常或编号重复。")
        raw = d.read(n)
        # Equal-size records are stored as byte deltas within a length bucket.
        if n == len(prior):
            delta = int.from_bytes(raw, "little") ^ int.from_bytes(prior, "little")
            raw = delta.to_bytes(n, "little")
        prior = raw
        commands[ident] = _sprites(raw, version)
    count = d.u32()
    if count > 250_000:
        raise UserError("录像资源表过大。")
    resources = []
    for _ in range(count):
        if width == 2 and d.read(1) == b"\0":
            resources.append("")
            continue
        n = int.from_bytes(d.read(width), "little")
        name = d.read(n)
        if d.read(1) != b"\0":
            raise UserError("录像资源名未正常结束。")
        # Only ASCII path components are needed for skin matching. These labels
        # never become file system paths; assets come from the local rig table.
        resources.append(name.decode("gbk", "replace").replace("\\", "/").lower())
    d.finish()
    return commands, resources


def _scenes(buf):
    r = _Stream(buf)
    last = -1
    while r.pos < len(buf):
        ms, n = r.u32(), r.u32()
        if ms < last or ms > 3_600_000 or n % 4 or n > (1 << 20):
            raise UserError("录像时间戳或指令列表异常。")
        last = ms
        ids = struct.unpack(f"<{n//4}I", r.read(n))
        r.read(r.u32())  # scene-local parameters are not needed for the pose index
        yield ms, ids


def trace(data, job, *, layers=True):
    version, scenes, table = _parts(data)
    cmds, paths = _decode(table, version)
    prefix = f"sprite/character/{job['class']}/{job['equipment']}/avatar/" + job["素体"][:-4]
    pattern = re.compile(re.escape(prefix) + r"[0-9]+\.img")
    skins = {k for k, p in enumerate(paths) if pattern.fullmatch(p)}
    effects = {k for k, p in enumerate(paths) if p.endswith(".img") and "/effect/" in p}
    active, missing, used = {}, set(), set()
    for key, packets in cmds.items():
        pose = {(rid, frame) for rid, frame, normal in packets if normal and rid in skins}
        fx = {(rid, frame) for rid, frame, _ in packets if rid in effects} if layers else set()
        if pose or fx:
            active[key] = pose, fx
    runs, gaps, seen_fx = [], [], {}
    counts = Counter()
    block, last, previous, count = 0, None, None, 0
    expanded = 0
    first = None
    for ms, ids in _scenes(scenes):
        count += 1
        if count > 100_000:
            raise UserError("单条技能录像的场景数量超限。")
        if first is None:
            first = ms
        actors, drawn = set(), set()
        for key in ids:
            item = active.get(key)
            if item:
                actors.update(item[0])
                drawn.update(item[1])
            elif key not in cmds:
                missing.add(key)
        used.update(rid for rid, _ in drawn)
        expanded += len(drawn)
        if expanded > 2_000_000:
            raise UserError("录像特效绘制记录过多，已停止分析。")
        for rid, frame in sorted(drawn) if layers is True else ():
            index = rid, frame
            spans = seen_fx.setdefault(index, [])
            if spans and spans[-1][2] == count-1:
                spans[-1][1:] = [ms, count]
            else:
                spans.append([ms, ms, count])
        if last is not None:
            previous["end_ms"] = ms
        last = ms
        if len(actors) == 1:
            rid, frame = next(iter(actors))
            reason = "outside_rig" if frame >= job["帧数"] else ""
        else:
            reason = "multiple" if actors else "unseen"
        if reason:
            counts[reason] += 1
            if not previous or previous.get("reason") != reason:
                block += 1
                previous = dict(start_ms=ms, end_ms=ms, reason=reason)
                gaps.append(previous)
            continue
        if previous and previous.get("frame") == frame and previous.get("skin") == rid:
            previous["samples"] += 1
            continue
        if previous and "skin" in previous and previous["skin"] != rid:
            block += 1
        previous = dict(frame=frame, start_ms=ms, end_ms=ms, block=block, skin=rid, samples=1)
        runs.append(previous)
    if not count:
        raise UserError("录像没有时间记录。")
    # Never extrapolate past the final recorded timestamp.
    return dict(sha256=hashlib.sha256(data).hexdigest(), version=f"1.{version-10}", records=count,
                start_ms=first, end_ms=last, skins={str(k): paths[k] for k in sorted(skins)},
                runs=runs, gaps=gaps, skipped_records=dict(counts), missing_command_ids=len(missing),
                effect_resources=sorted({paths[k] for k in effects}),
                effect_observed=sorted({paths[k] for k in used}),
                effect_calls=[dict(img=paths[rid], frame=frame, intervals_ms=[s[:2] for s in spans])
                              for (rid, frame), spans in sorted(seen_fx.items())])


def read(path, job, *, layers=True):
    if path.stat().st_size <= 1:
        raise UserError("这条录像只有占位符，没有可用的动作记录。")
    with path.open("rb") as stream:
        return trace(stream.read(_LIMIT + 1), job, layers=layers)
