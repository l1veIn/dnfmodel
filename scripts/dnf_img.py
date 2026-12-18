"""Read the frames of one IMG from an NPK: the shared reader for the workbench, the game browser and older scripts.

V5 IMGs (DXT atlases, most effects and many avatar extras) are read here; V2/V4/V6 go through dnf_resources.ImgArchive.
Layout from tools/vendor/ExtractorSharp (MIT), FifthHandler.cs. Read only: nothing here writes into the game folder.

This module ships with the dnfmodel runtime (scripts/build_dnfmodel_skill.py). survey_gunner_effects re-exports V5 and
reader from here, so the legacy scripts that import them from there keep working.
"""
from __future__ import annotations

import io
import struct
import sys
import zlib
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dnf_resources import ImgArchive  # noqa: E402


class V5:
    """Frame table and DXT atlases of one V5 IMG."""

    def __init__(self, data: bytes):
        self.data = data
        _, version, self.count = struct.unpack_from("<QII", data, 16)
        if version != 5:
            raise ValueError(f"not V5: {version}")
        off = 32
        table_count, _ = struct.unpack_from("<ii", data, off)
        off += 8
        palette = struct.unpack_from("<i", data, off)[0]
        off += 4 + palette * 4
        self.textures = []
        for _ in range(table_count):
            _, kind, _, length, full, w, h = struct.unpack_from("<7i", data, off)
            off += 28
            self.textures.append(dict(kind=kind, length=length, full=full, w=w, h=h))
        self.frames = []
        for i in range(self.count):
            kind = struct.unpack_from("<i", data, off)[0]
            off += 4
            if kind == 17:
                self.frames.append(dict(index=i, link=struct.unpack_from("<i", data, off)[0]))
                off += 4
                continue
            comp, w, h, length, x, y, cw, ch = struct.unpack_from("<8i", data, off)
            off += 32
            frame = dict(index=i, kind=kind, comp=comp, w=w, h=h, length=length, x=x, y=y, cw=cw, ch=ch)
            if kind < 17 and length != 0:
                frame["inline"] = True
            else:
                _, tex, x0, y0, x1, y1, top = struct.unpack_from("<7i", data, off)
                off += 28
                frame.update(tex=tex, rect=(x0, y0, x1, y1), rotated=top != 0)
            self.frames.append(frame)
        for tex in self.textures:
            tex["offset"] = off
            off += tex["length"]
        for frame in self.frames:
            if frame.get("inline"):
                frame["offset"] = off
                off += frame["length"]
        self._cache = {}

    def _atlas(self, index):
        if index not in self._cache:
            tex = self.textures[index]
            raw = zlib.decompress(self.data[tex["offset"]:tex["offset"] + tex["length"]])
            self._cache[index] = Image.open(io.BytesIO(raw)).convert("RGBA")
        return self._cache[index]

    def resolve(self, index):
        frame = self.frames[index]
        seen = set()
        while "link" in frame:
            if frame["index"] in seen:
                raise ValueError("cyclic link")
            seen.add(frame["index"])
            frame = self.frames[frame["link"]]
        return frame

    def image(self, index):
        frame = self.resolve(index)
        if frame["w"] <= 1 and frame["h"] <= 1:
            return None
        if frame.get("inline"):
            raw = zlib.decompress(self.data[frame["offset"]:frame["offset"] + frame["length"]]) if frame["comp"] == 6 else self.data[frame["offset"]:frame["offset"] + frame["length"]]
            if frame["kind"] == 16:
                return Image.frombytes("RGBA", (frame["w"], frame["h"]), raw, "raw", "BGRA")
            return None
        crop = self._atlas(frame["tex"]).crop(frame["rect"])
        return crop.transpose(Image.ROTATE_270) if frame["rotated"] else crop


def reader(data, version):
    """The frames of one IMG payload: V5 here, other versions through ImgArchive with w/h aliases for width/height."""
    if version == 5:
        return V5(data)
    img = ImgArchive(data)
    for frame in img.frames:
        if "link" not in frame:
            frame["w"], frame["h"] = frame["width"], frame["height"]
    return img
