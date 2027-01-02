"""Preserve each selected pose's true presentation interval in a web-only copy."""
import hashlib
import io

from .common import UserError


def _timeline(data):
    from PIL import Image
    frames, durs = [], []
    with Image.open(io.BytesIO(data)) as im:
        if im.format != "WEBP" or not im.is_animated:
            raise UserError("需要动态 WebP 的原片和试压片。")
        for i in range(im.n_frames):
            im.seek(i)
            im.load()
            frames.append(hashlib.sha256(im.convert("RGBA").tobytes()).digest())
            durs.append(im.info["duration"])
        if min(durs) <= 0:
            raise UserError("请先核对零时长帧。")
        return (im.size, im.info["loop"], frames), durs


def _retime(data, current, target):
    # Change only 24-bit ANMF durations. This keeps the compressed pixels and
    # original blend/disposal flags byte-identical, even for lossy previews.
    raw = bytearray(data)

    def number(offset, length):
        return int.from_bytes(raw[offset:offset+length], "little")

    if raw[:4] != b"RIFF" or raw[8:12] != b"WEBP" or number(4, 4) + 8 != len(raw):
        raise UserError("WebP 文件头或总长度异常。")
    pos, k = 12, 0
    while pos < len(raw):
        size = number(pos + 4, 4)
        if pos + 8 + size > len(raw):
            raise UserError("WebP 数据不完整。")
        if raw[pos:pos+4] == b"ANMF":
            if size < 16 or k >= len(current) or number(pos + 20, 3) != current[k] or not 0 < target[k] < 2**24:
                raise UserError("WebP 逐格时长与解码记录不符。")
            raw[pos+20:pos+23] = target[k].to_bytes(3, "little")
            k += 1
        pos += 8 + size + (size & 1)
    if pos != len(raw) or k != len(current):
        raise UserError("WebP 帧数不符。")
    return bytes(raw)


def preview(root, row, out, ident):
    source = (root / row["source"]).read_bytes()
    actual = (root / row["preview"]).read_bytes()
    before = hashlib.sha256(actual).hexdigest()
    ref = hashlib.sha256(source).hexdigest()
    if row.get("source_sha256", ref) != ref or row.get("preview_sha256", before) != before:
        raise UserError("试压片或原片版本发生变化，重新核对选帧。")
    (_, loop, _), base = _timeline(source)
    visual, current = _timeline(actual)
    if loop != visual[1]:
        raise UserError("试压片的循环方式发生变化。")
    indices = row.get("indices", list(range(len(base))))
    mandatory = [0, len(base)-1, *row.get("keyframes", [])]
    if (len(indices) != len(current) or any(type(n) is not int or n < 0 or n >= len(base) for n in indices + mandatory)
            or sorted(set(indices)) != indices or not set(mandatory).issubset(indices)):
        raise UserError(f"{ident} 选帧遗漏首尾、关键手位或与试压片帧数不符，请回原片重选。")
    target = [sum(base[start:stop]) for start, stop in zip(indices, indices[1:] + [len(base)])]
    if target != current:
        if not out or row.get("fix_timing") is not True:
            raise UserError(f"{ident} 逐帧时长不一致，实测 {sum(current)} 毫秒，原片 {sum(base)} 毫秒。")
        actual = _retime(actual, current, target)
        if _timeline(actual) != (visual, target):
            raise UserError(f"{ident} 修正时长后画面或时序发生异常变化。")
    if out:
        folder = out / "web"
        folder.mkdir(exist_ok=True)
        with (folder / f"{ident}.webp").open("xb") as stream:
            stream.write(actual)
    return dict(id=ident, sha256=hashlib.sha256(actual).hexdigest(), source_sha256=ref,
                preview_sha256=before, source_frames=len(base), web_frames=len(current),
                replaced_timing=target != current, original_web_ms=sum(current), duration_ms=sum(target),
                last_ms=target[-1], indices=indices, durations=target)
