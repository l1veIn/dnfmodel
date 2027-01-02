"""1080p overlays for the release video: speech bubbles, captions, cards, picture panels."""
from __future__ import annotations

import math
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
FONT = "C:/Windows/Fonts/msyh.ttc"


@lru_cache(maxsize=64)
def font(size, bold=True):
    return ImageFont.truetype(FONT_BOLD if bold else FONT, size)


def ease_out(t):
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def ease_in_out(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def back_out(t, s=1.70158):
    t = min(1.0, max(0.0, t)) - 1
    return t * t * ((s + 1) * t + s) + 1


def paste(frame, image, x, y, opacity=1.0):
    """Alpha-composite an RGBA uint8 array onto an HxWx3 uint8 frame at integer x, y (top-left)."""
    if image is None or opacity <= 0:
        return
    h, w = image.shape[:2]
    x, y = int(round(x)), int(round(y))
    x0, y0, x1, y1 = max(0, x), max(0, y), min(frame.shape[1], x + w), min(frame.shape[0], y + h)
    if x1 <= x0 or y1 <= y0:
        return
    src = image[y0 - y:y1 - y, x0 - x:x1 - x]
    alpha = src[..., 3:4].astype(np.float32) * (opacity / 255.0)
    dst = frame[y0:y1, x0:x1]
    dst[:] = (dst * (1 - alpha) + src[..., :3] * alpha).astype(np.uint8)


def scaled(image, scale):
    if abs(scale - 1) < 1e-3:
        return image
    h, w = image.shape[:2]
    size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)


def text_size(text, size, bold=True, spacing=6):
    box = ImageDraw.Draw(Image.new("L", (4, 4))).multiline_textbbox((0, 0), text, font=font(size, bold), spacing=spacing)
    return box[2] - box[0], box[3] - box[1], box[0], box[1]


@lru_cache(maxsize=512)
def bubble(text, size=40, kind="say", tail="left", accent=(40, 40, 60)):
    """Speech bubble as RGBA array plus the tail tip position inside it.
    kind: say | shout (spiky) | think (dotted tail) | sys (dark box, no tail)."""
    w, h, ox, oy = text_size(text, size)
    pad_x, pad_y, tail_h = int(size * 0.7), int(size * 0.5), int(size * 0.75) if kind != "sys" else 0
    bw, bh = w + pad_x * 2, h + pad_y * 2
    margin = 10
    image = Image.new("RGBA", (bw + margin * 2, bh + tail_h + margin * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    box = [margin, margin, margin + bw, margin + bh]
    fill = (255, 255, 255, 255) if kind != "sys" else (24, 26, 40, 225)
    outline = accent + (255,) if kind != "sys" else (255, 214, 120, 255)
    tx = margin + (int(bw * 0.28) if tail == "left" else int(bw * 0.72))
    tip = (tx + (-14 if tail == "left" else 14), margin + bh + tail_h)
    if kind == "shout":
        points, spikes = [], max(14, (bw + bh) // 46)
        cx, cy, rx, ry = margin + bw / 2, margin + bh / 2, bw / 2, bh / 2
        for n in range(spikes * 2):
            angle = math.pi * n / spikes
            grow = 1.0 if n % 2 == 0 else 0.86
            points.append((cx + math.cos(angle) * rx * grow * 1.06, cy + math.sin(angle) * ry * grow * 1.12))
        draw.polygon(points, fill=fill, outline=outline, width=5)
    else:
        draw.rounded_rectangle(box, radius=int(size * 0.62) if kind != "sys" else 12, fill=fill, outline=outline, width=5)
    if kind in ("say", "shout"):
        draw.polygon([(tx - 16, margin + bh - 6), (tx + 16, margin + bh - 6), tip], fill=fill)
        draw.line([(tx - 16, margin + bh - 3), tip, (tx + 16, margin + bh - 3)], fill=outline, width=5, joint="curve")
    elif kind == "think":
        for n, radius in enumerate((11, 7, 4)):
            cx = tx + (-1 if tail == "left" else 1) * n * 7
            cy = margin + bh + 8 + n * (tail_h // 3)
            draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=fill, outline=outline, width=4)
    color = (30, 30, 46, 255) if kind != "sys" else (255, 244, 214, 255)
    draw.multiline_text((margin + pad_x - ox, margin + pad_y - oy), text, font=font(size), fill=color, spacing=6, align="center")
    return np.asarray(image), tip


@lru_cache(maxsize=512)
def label(text, size=44, fill=(255, 255, 255), stroke=(20, 20, 34), stroke_width=6, bold=True, shadow=True, spacing=6):
    """Outlined text as RGBA array."""
    w, h, ox, oy = text_size(text, size, bold, spacing)
    pad = stroke_width + 10
    image = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if shadow:
        draw.multiline_text((pad - ox + 4, pad - oy + 5), text, font=font(size, bold), fill=(0, 0, 0, 150),
                            stroke_width=stroke_width, stroke_fill=(0, 0, 0, 150), spacing=spacing, align="center")
    draw.multiline_text((pad - ox, pad - oy), text, font=font(size, bold), fill=fill + (255,),
                        stroke_width=stroke_width, stroke_fill=stroke + (255,), spacing=spacing, align="center")
    return np.asarray(image)


@lru_cache(maxsize=64)
def ribbon(text, size=40, color=(240, 120, 40), text_fill=(255, 255, 255), slant=26):
    """Slanted name plate."""
    w, h, ox, oy = text_size(text, size)
    pad_x, pad_y = int(size * 0.8), int(size * 0.35)
    bw, bh = w + pad_x * 2 + slant, h + pad_y * 2
    image = Image.new("RGBA", (bw + 16, bh + 16), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.polygon([(8 + slant + 6, 14), (bw + 14, 14), (bw + 14 - slant, bh + 14), (14, bh + 14)], fill=(0, 0, 0, 120))
    draw.polygon([(slant + 4, 4), (bw + 4, 4), (bw + 4 - slant, bh + 4), (4, bh + 4)], fill=color + (255,), outline=(20, 20, 34, 255), width=4)
    draw.text((4 + slant / 2 + pad_x - ox, 4 + pad_y - oy), text, font=font(size), fill=text_fill + (255,))
    return np.asarray(image)


def load_rgba(path, max_side=None):
    image = Image.open(path).convert("RGBA")
    if max_side and max(image.size) > max_side:
        ratio = max_side / max(image.size)
        image = image.resize((int(image.width * ratio), int(image.height * ratio)), Image.LANCZOS)
    return np.asarray(image)


def cover(image, width=1920, height=1080, zoom=1.0, cx=0.5, cy=0.5):
    """Crop/scale an RGB(A) array to fill width x height (Ken Burns via zoom/cx/cy)."""
    h, w = image.shape[:2]
    scale = max(width / w, height / h) * zoom
    view_w, view_h = width / scale, height / scale
    x0 = min(max(0.0, cx * w - view_w / 2), w - view_w)
    y0 = min(max(0.0, cy * h - view_h / 2), h - view_h)
    matrix = np.array([[scale, 0, -x0 * scale], [0, scale, -y0 * scale]], dtype=np.float64)
    return cv2.warpAffine(image[..., :3], matrix, (width, height), flags=cv2.INTER_AREA if scale < 0.7 else cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


@lru_cache(maxsize=8)
def speed_lines(width=1920, height=1080, seed=0, color=(255, 255, 255), count=90, inner=0.42):
    """Radial manga focus lines, RGBA."""
    rng = np.random.default_rng(seed)
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    cx, cy, far = width / 2, height / 2, math.hypot(width, height)
    for _ in range(count):
        angle = rng.uniform(0, math.tau)
        spread = rng.uniform(0.004, 0.02)
        start = rng.uniform(inner, inner + 0.25) * min(width, height)
        tip = (cx + math.cos(angle) * start * (width / height) ** 0.5, cy + math.sin(angle) * start)
        a = (cx + math.cos(angle - spread) * far, cy + math.sin(angle - spread) * far)
        b = (cx + math.cos(angle + spread) * far, cy + math.sin(angle + spread) * far)
        draw.polygon([tip, a, b], fill=color + (int(rng.uniform(140, 255)),))
    return np.asarray(image)


@lru_cache(maxsize=8)
def halftone(width=1920, height=1080, color=(255, 190, 60), cell=22):
    """Diagonal fading halftone dots, RGBA: a cheap comic backdrop."""
    image = Image.new("RGBA", (width, height), color + (255,))
    draw = ImageDraw.Draw(image)
    dark = tuple(int(c * 0.82) for c in color)
    for row in range(-1, height // cell + 2):
        for col in range(-1, width // cell + 2):
            x, y = col * cell + (cell // 2 if row % 2 else 0), row * cell
            radius = cell * 0.5 * min(1.0, max(0.0, (x / width * 0.6 + y / height * 0.6)))
            if radius > 0.6:
                draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=dark + (255,))
    return np.asarray(image)


def vignette(frame, strength=0.35):
    h, w = frame.shape[:2]
    key = (h, w, strength)
    if getattr(vignette, "_key", None) != key:
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        d = ((xs - w / 2) / (w / 2)) ** 2 + ((ys - h / 2) / (h / 2)) ** 2
        vignette._mask = (1 - strength * np.clip(d - 0.35, 0, 1.2) / 1.2)[..., None]
        vignette._key = key
    frame[:] = (frame * vignette._mask).astype(np.uint8)
