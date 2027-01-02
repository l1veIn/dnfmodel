"""只读检查待机和跑步小样。运行 python -B design/rangiku_fslayer_pilot/verify.py [文件.gif ...]"""
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageSequence


ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "output/rangiku_fslayer_pilot_v01/native_frames"
REFERENCE = ROOT / "materials/rangiku_fslayer_source/reference_composite/frames"
SLOTS = (*range(9, 13), *range(151, 159))


def silhouette(path):
    with Image.open(path) as image:
        if image.format != "PNG" or image.size != (500, 500):
            raise ValueError(f"应为 500×500 PNG，实际 {image.size} {image.format}")
        alpha = np.asarray(image.convert("RGBA"))[..., 3]
    if not np.any(alpha):
        raise ValueError("全透明空帧")
    if alpha.min() > 0:
        raise ValueError("没有全透明背景")
    y, x = np.nonzero(alpha)
    box = tuple(map(int, (x.min(), y.min(), x.max() + 1, y.max() + 1)))
    solid = np.flatnonzero((alpha >= 128).any(axis=1))
    return box, solid[[0, -1]] if solid.size else None


def verify_sprite(slot):
    name = f"{slot:04d}.png"
    box, tips = silhouette(NATIVE / name)
    _, original = silhouette(REFERENCE / name)
    delta = "未知"
    if tips is not None and original is not None:
        head, foot = tips - original
        delta = f"{head:+d}/{foot:+d}"
    edge = " 触边" if 0 in box[:2] or 500 in box[2:] else ""
    print(f"{name}  {box}  {delta}{edge}")


def changes(previous, current):
    # 只比较可见像素和透明度。GIF 调色板索引可能逐帧变化。
    visible = (previous[..., 3] > 0) | (current[..., 3] > 0)
    changed = visible & np.any(previous != current, axis=2)
    mid = changed.shape[1] // 2
    return f"{changed[:, :mid].sum()}/{changed[:, mid:].sum()}"


def verify_gif(path):
    delays, steps = [], []
    first = previous = None
    with Image.open(path) as image:
        if image.format != "GIF":
            raise ValueError("文件格式不是 GIF")
        loop = image.info.get("loop")
        size = image.size
        for frame in ImageSequence.Iterator(image):
            delays.append(frame.info.get("duration"))
            # Pillow 按 GIF 处置方式解码完整帧，保留首帧用于检查循环接缝。
            current = np.asarray(frame.convert("RGBA"))
            if previous is None:
                first = current
            else:
                steps.append(changes(previous, current))
            previous = current
    if not delays:
        raise ValueError("GIF 无帧")
    total = "未知" if None in delays else f"{sum(delays)} ms"
    loop_text = "无限" if loop == 0 else ("未声明" if loop is None else f"loop={loop}")
    print(f"{path}  {size[0]}×{size[1]}  {len(delays)} 帧  循环 {loop_text}  单轮 {total}")
    print("  帧时长 ms", " ".join("?" if ms is None else str(ms) for ms in delays))
    print("  变化像素 左/右", *steps, "末→首", changes(previous, first))


def main(gifs):
    print("外框 [左,上,右,下)  头顶/脚底 Δy 像素（相对原版，正值向下，按 α≥128 上下缘估算，含衣发）")
    errors = 0
    for item in (*SLOTS, *gifs):
        try:
            if isinstance(item, int):
                verify_sprite(item)
            else:
                verify_gif(item)
        except (OSError, ValueError, SyntaxError) as exc:
            print(f"{item}  检查失败  {exc}")
            errors += 1
    return int(errors > 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
