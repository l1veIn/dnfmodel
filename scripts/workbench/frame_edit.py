"""Non-destructive native-pixel edits for the workbench character reviewer."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import sys
import tempfile
import threading
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dnfmodel_env import replace_file  # noqa: E402


LAYERS = (
    ("coat_d", "后侧衣层"),
    ("cap_b", "后帽层"),
    ("coat_a", "主衣层"),
    ("cap_a", "前帽层"),
    ("coat_c", "前侧衣层"),
)
HEAD_LAYERS = frozenset(("cap_a", "cap_b"))


class FrameEditConflict(ValueError):
    """The saved edit or its source art changed since the frame was opened."""


def png_uri(image):
    stream = io.BytesIO()
    image.save(stream, "PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


class FrameEditor:
    def __init__(self, root: Path, ident: str, size: int, frame_count: int, native_frame, new_frame):
        if not isinstance(ident, str) or not re.fullmatch(r"[\w-]+", ident):
            raise ValueError("项目标识无效")
        self.root = Path(root).resolve()
        self.size = size
        self.frame_count = frame_count
        self.native_frame = native_frame
        self.new_frame = new_frame
        self.directory = self.root / "design" / ident / "workbench" / "frame_edits"
        self.layer_root = self._configured_layer_root()
        self.supports_head = self.layer_root is not None
        self.layer_specs = LAYERS if self.supports_head else (("picture", "合成图"),)
        self._layer_ids = {key for key, _ in self.layer_specs}
        self._lock = threading.RLock()
        self._generation = 0

    def _configured_layer_root(self):
        path = self.directory.parent / "frame_edit.json"
        try:
            config = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return None
        layers = config.get("layers") if isinstance(config, dict) else None
        if not isinstance(layers, str) or not layers or Path(layers).is_absolute():
            raise ValueError("图层目录必须是工作区内的相对路径")
        directory = (self.root / layers).resolve()
        if directory == self.root or not directory.is_relative_to(self.root):
            raise ValueError("图层目录必须位于工作区内")
        return directory

    def _path(self, slot):
        if type(slot) is not int or not 0 <= slot < self.frame_count:
            raise ValueError("帧号超出范围")
        return self.directory / f"{slot:04d}.json"

    def _read_bytes(self, slot):
        try:
            return self._path(slot).read_bytes()
        except FileNotFoundError:
            return b""

    def _canvas(self, image):
        image = image.convert("RGBA")
        if image.size != (self.size, self.size):
            raise ValueError("源图层尺寸与原生画布不符")
        return image

    def _load_layers(self, slot):
        if not self.supports_head:
            return {"picture": self._canvas(self.new_frame(slot))}
        layers = {}
        for key, _ in self.layer_specs:
            with Image.open(self.layer_root / f"{slot:03d}" / f"{key}.png") as image:
                layers[key] = self._canvas(image)
        return layers

    def _record(self, slot, raw):
        if not raw:
            return {"slot": slot, "offset": [0, 0], "pixels": {}}
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or data.get("schema") != 1 or data.get("slot") != slot:
                raise ValueError("invalid stored edit")
            return self._validated(slot, data)
        except (ValueError, TypeError) as error:
            raise ValueError(f"第 {slot} 帧的手改记录无效") from error

    def _validated(self, slot, payload, layers=None):
        if not isinstance(payload, dict) or type(payload.get("slot")) is not int or payload["slot"] != slot:
            raise ValueError("提交的帧号与正在编辑的帧不一致")
        offset = payload.get("offset")
        if (not isinstance(offset, list) or len(offset) != 2
                or any(type(value) is not int or abs(value) >= self.size for value in offset)):
            raise ValueError("头套位移必须是画布范围内的整数像素")
        if offset != [0, 0] and not self.supports_head:
            raise ValueError("这个设计没有可移动的独立头套层")
        pixels = payload.get("pixels")
        if not isinstance(pixels, dict) or not pixels.keys() <= self._layer_ids:
            raise ValueError("提交了无效的像素图层")
        clean = {}
        for key in sorted(pixels):
            if not isinstance(pixels[key], list):
                raise ValueError("像素修改必须是列表")
            dots = {}
            for dot in pixels[key]:
                if not isinstance(dot, list) or len(dot) != 6 or any(type(value) is not int for value in dot):
                    raise ValueError("每个像素修改需要整数坐标和四个 RGBA 色值")
                x, y, *color = dot
                if not (0 <= x < self.size and 0 <= y < self.size) or any(not 0 <= c <= 255 for c in color):
                    raise ValueError("像素坐标或 RGBA 色值超出范围")
                dots[x, y] = tuple(color)
            changes = [[x, y, *color] for (x, y), color in sorted(dots.items())
                       if layers is None or layers[key].getpixel((x, y)) != color]
            if changes:
                clean[key] = changes
        return {"slot": slot, "offset": offset.copy(), "pixels": clean}

    @staticmethod
    def _revision(raw, layers):
        digest = hashlib.sha256(raw)
        for image in layers.values():
            digest.update(image.tobytes())
        return digest.hexdigest()

    def _state(self, data, raw, layers):
        return {**data, "revision": self._revision(raw, layers), "movable_head": self.supports_head,
                "offset_limit": self.size - 1}

    def read(self, slot):
        with self._lock:
            raw = self._read_bytes(slot)
            layers = self._load_layers(slot)
            state = self._state(self._record(slot, raw), raw, layers)
        return {**state, "width": self.size, "height": self.size,
                "layers": [{"id": key, "label": label, "png": png_uri(layers[key])} for key, label in self.layer_specs],
                "original": png_uri(self._canvas(self.native_frame(slot)))}

    @staticmethod
    def _paint(image, dots):
        if not dots:
            return image
        edited = image.copy()
        for x, y, *color in dots:
            edited.putpixel((x, y), tuple(color))
        return edited

    def _check_head_bounds(self, state, layers):
        dx, dy = state["offset"]
        if dx == 0 and dy == 0:
            return
        for key in HEAD_LAYERS:
            image = self._paint(layers[key], state["pixels"].get(key))
            bounds = image.getchannel("A").getbbox()
            if bounds is not None:
                x0, y0, x1, y1 = bounds
                if not (0 <= x0 + dx <= x1 + dx <= self.size and 0 <= y0 + dy <= y1 + dy <= self.size):
                    raise ValueError("头套移动后会超出原生画布")

    def save(self, slot, payload):
        path = self._path(slot)
        if not isinstance(payload, dict) or not isinstance(payload.get("revision"), str):
            raise ValueError("提交中缺少当前帧的编辑版本")
        with self._lock:
            raw = self._read_bytes(slot)
            layers = self._load_layers(slot)
            if payload["revision"] != self._revision(raw, layers):
                raise FrameEditConflict("这一帧已更新，请重新打开后再修改")
            state = self._validated(slot, payload, layers)
            self._check_head_bounds(state, layers)
            if state["pixels"] or state["offset"] != [0, 0]:
                document = {"schema": 1, **state}
                updated = (json.dumps(document, separators=(",", ":")) + "\n").encode("utf-8")
            else:
                updated = b""
            if updated != raw:
                if updated:
                    self._write_atomic(path, updated)
                else:
                    path.unlink(missing_ok=True)
                self._generation += 1
            return self._state(state, updated, layers)

    @staticmethod
    def _write_atomic(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp", delete=False) as out:
            temp = Path(out.name)
        try:
            temp.write_bytes(data)
            replace_file(temp, path)
        finally:
            temp.unlink(missing_ok=True)

    def render(self, slot):
        with self._lock:
            raw = self._read_bytes(slot)
        if not raw:
            return self.new_frame(slot)
        state = self._record(slot, raw)
        layers = self._load_layers(slot)
        if not self.supports_head:
            return self._paint(layers["picture"], state["pixels"].get("picture"))
        result = Image.new("RGBA", (self.size, self.size))
        for key, image in layers.items():
            offset = tuple(state["offset"]) if key in HEAD_LAYERS else (0, 0)
            result.alpha_composite(self._paint(image, state["pixels"].get(key)), offset)
        return result

    def stamp(self):
        with self._lock:
            try:
                directory_time = self.directory.stat().st_mtime_ns
            except FileNotFoundError:
                directory_time = 0
            return self._generation, directory_time

    def version(self, slots):
        with self._lock:
            raw = [self._read_bytes(slot) for slot in sorted(set(slots))]
        edited = [record for record in raw if record]
        return hashlib.sha256(b"".join(edited)).hexdigest()[:24] if edited else None
