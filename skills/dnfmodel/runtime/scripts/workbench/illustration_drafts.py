"""Read full-canvas illustration PNGs in the usual IMG review player."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

import categories
import render

_CATEGORIES = ("buffart", "cutin")
_MAX_FRAMES = 256
_MAX_CANVAS_SIDE = 4096
_MAX_ATLAS_PIXELS = 64_000_000


@dataclass(frozen=True)
class Draft:
    path: str
    label: str
    group: str
    folder: Path
    count: int
    canvas: tuple[int, int]
    official: str

    def file(self, slot: int) -> Path:
        path = (self.folder / f"{slot:03d}.png").resolve()
        if path.parent != self.folder or not path.is_file():
            raise ValueError(f"缺少草稿帧 {self.folder.name}/{slot:03d}.png")
        return path

    def version(self) -> str:
        def stat(path: Path) -> tuple[int, int]:
            info = path.stat()
            return info.st_mtime_ns, info.st_size

        stamp = (self.folder, stat(self.folder), stat(Path(self.official)),
                 tuple(stat(self.file(slot)) for slot in range(self.count)))
        return hashlib.sha256(repr(stamp).encode("utf-8")).hexdigest()[:24]


class DraftAsset:
    kind = "img"

    def __init__(self, category: str, drafts: list[Draft]):
        self.id = category
        self.label = categories.LABEL[category]
        self.player = categories.PLAYER[category]
        self.screen = self.player == "screen"
        self._drafts = {draft.path: draft for draft in drafts}

    def units(self):
        return [self.unit(path) for path in self._drafts]

    def unit(self, unit_id):
        draft = self._drafts[unit_id]
        width, height = draft.canvas
        return dict(id=draft.path, label=draft.label, group=draft.group, box=(0, 0, width, height),
                    frames=list(range(draft.count)), meta=[{} for _ in range(draft.count)],
                    version=draft.version(), player=self.player, official=True,
                    npk=Path(draft.official).name, atlas=render.layout(width, height, draft.count, self.screen))

    @staticmethod
    def _picture(draft, side, slot, box):
        if side == "native":
            return render.frame(draft.official, draft.path, slot, box)
        if side != "new":
            raise ValueError("草稿对照侧无效")
        with Image.open(draft.file(slot)) as image:
            if image.format != "PNG" or image.size != draft.canvas:
                raise ValueError(f"草稿帧 {slot:03d} 的格式或画布尺寸不符")
            return image.convert("RGBA").crop(box)

    @staticmethod
    def _box(draft, box):
        if box is None:
            return (0, 0, *draft.canvas)
        return tuple(box)

    def frame(self, unit_id, side, k, weapon, box=None):
        draft = self._drafts[unit_id]
        if not 0 <= k < draft.count:
            raise ValueError("草稿帧号超出范围")
        return render.webp(self._picture(draft, side, k, self._box(draft, box)))

    def atlas(self, unit_id, side, weapon, box=None):
        draft = self._drafts[unit_id]
        box = self._box(draft, box)
        grid = render.layout(box[2] - box[0], box[3] - box[1], draft.count, self.screen)
        if grid["cw"] * grid["ch"] * grid["cols"] * grid["rows"] > _MAX_ATLAS_PIXELS:
            raise ValueError("草稿帧表太大")
        version = draft.version()
        key = f"illustration-draft|{draft.path}|{version}|{side}|{box}|{self.screen}"

        def build():
            data = render.atlas((self._picture(draft, side, slot, box) for slot in range(draft.count)), grid)
            if draft.version() != version:
                raise ValueError("草稿帧已更新，请刷新审核台")
            return data

        return render.cached(key, build)


def _read_draft(root: Path, row):
    category, path = row.get("category"), row.get("path")
    if (category not in _CATEGORIES or not isinstance(path, str)
            or not path.endswith(".img") or categories.classify(path) not in _CATEGORIES):
        raise ValueError("草稿须对应一条官方切入图或觉醒特写 IMG")
    count, canvas = row.get("frames"), row.get("canvas")
    if type(count) is not int or not 1 <= count <= _MAX_FRAMES:
        raise ValueError("草稿帧数超出范围")
    if not isinstance(canvas, list) or len(canvas) != 2 or any(
        type(side) is not int or not 1 <= side <= _MAX_CANVAS_SIDE for side in canvas
    ):
        raise ValueError("草稿画布尺寸超出范围")
    relative_folder = row.get("folder")
    if not isinstance(relative_folder, str) or not relative_folder or Path(relative_folder).anchor:
        raise ValueError("草稿帧目录须为工作区相对路径")
    output = (root / "output").resolve()
    folder = (root / relative_folder).resolve()
    if folder == output or not folder.is_relative_to(output) or not folder.is_dir():
        raise ValueError("草稿帧目录须位于 output 下")

    official = render.official_npk(path)
    if not official or not Path(official).is_file():
        raise ValueError(f"官方素材索引中没有 {path}")
    original = render.load_img(official, path)
    if count > len(original.frames) or any(
        (cw, ch) != tuple(canvas) for _, _, _, _, cw, ch in render.geometry(original)[:count]
    ):
        raise ValueError(f"草稿帧数或画布与官方 IMG 不符：{path}")
    label, group = row.get("label"), row.get("group")
    if not isinstance(label, str) or not label.strip() or not isinstance(group, str):
        raise ValueError("草稿需要有效的名称和分组")
    return category, Draft(path, label, group, folder, count, tuple(canvas), official)


def load(root, ident):
    """Return existing draft asset groups for a review design, or an empty mapping."""
    if not isinstance(ident, str) or not re.fullmatch(r"[\w-]+", ident):
        raise ValueError("项目标识无效")
    root = Path(root).resolve()
    spec = root / "design" / ident / "workbench" / "illustration_drafts.json"
    if not spec.is_file():
        return {}
    data = json.loads(spec.read_text("utf-8"))
    rows = data.get("units") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) > 128:
        raise ValueError("草稿清单须包含单位列表")
    grouped = {category: [] for category in _CATEGORIES}
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("草稿清单单位格式无效")
        category, draft = _read_draft(root, row)
        if draft.path in seen:
            raise ValueError(f"草稿 IMG 路径重复：{draft.path}")
        seen.add(draft.path)
        grouped[category].append(draft)
    return {category: DraftAsset(category, drafts) for category, drafts in grouped.items() if drafts}
