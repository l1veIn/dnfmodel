"""Reusable 1080p overlay effects: manga cut-ins, wipes, captions, title and ending cards.
Every factory returns fn(frame, local_seconds) for Scene.over / Timeline.over."""
from __future__ import annotations

import math

import cv2
import numpy as np
from PIL import Image, ImageDraw

import overlay as O

W, H = 1920, 1080
COLORS = {"claude": (238, 120, 44), "dragon": (150, 110, 230), "whale": (56, 120, 226)}


def _poly_mask(points):
    image = Image.new("L", (W, H), 0)
    ImageDraw.Draw(image).polygon(points, fill=255)
    return np.asarray(image)


def band(frame, progress_in, progress_out, color, slant=260, texture=None):
    """Diagonal colour band that sweeps in from the left and leaves to the right."""
    left = -slant + (W + slant * 2) * progress_out - slant
    right = -slant + (W + slant * 2) * progress_in
    if right <= left:
        return None
    mask = _poly_mask([(left + slant, 0), (right + slant, 0), (right - slant, H), (left - slant, H)])
    fill = texture if texture is not None else np.broadcast_to(np.array(color, np.uint8), (H, W, 3))
    alpha = mask[..., None].astype(np.float32) / 255.0
    frame[:] = (frame * (1 - alpha) + fill[..., :3] * alpha).astype(np.uint8)
    return mask


def wipe(color=(250, 246, 236), duration=0.5, accent=(30, 30, 46)):
    """Scene change: band covers the frame in the first half and uncovers in the second.
    Put the scene cut at local = duration / 2."""
    def fn(frame, local):
        p = local / duration
        cover, leave = O.ease_in_out(min(1.0, p * 2)), O.ease_in_out(max(0.0, p * 2 - 1))
        band(frame, min(1.0, cover * 1.04), leave * 0.98 - 0.02, accent, slant=300)
        band(frame, cover, leave, color, slant=300)
    return fn


def flash(color=(255, 255, 255), duration=0.18, strength=0.9):
    def fn(frame, local):
        alpha = strength * max(0.0, 1 - local / duration)
        frame[:] = (frame * (1 - alpha) + np.array(color, np.float32) * alpha).astype(np.uint8)
    return fn


def fade(duration, out=True, color=(0, 0, 0)):
    def fn(frame, local):
        alpha = min(1.0, max(0.0, local / duration))
        alpha = alpha if out else 1 - alpha
        frame[:] = (frame * (1 - alpha) + np.array(color, np.float32) * alpha).astype(np.uint8)
    return fn


def letterbox(height=96, fade_time=0.3, total=None):
    def fn(frame, local):
        amount = O.ease_out(local / fade_time)
        if total is not None:
            amount = min(amount, O.ease_out((total - local) / fade_time))
        bar = int(height * amount)
        if bar > 0:
            frame[:bar] = 0
            frame[-bar:] = 0
    return fn


def manga_cutin(path, name, sub, color, duration=1.35, side="right", lines_seed=1):
    """Awakening-manga panel slams in over a halftone band with the character's name plate."""
    art = O.load_rgba(path, 1180)
    art = O.scaled(art, 1000 / art.shape[0])
    backdrop = O.halftone(W, H, color)
    lines = O.speed_lines(W, H, lines_seed, (255, 255, 255), 70, 0.5)
    plate = O.ribbon(name, 78, (24, 24, 40), (255, 255, 255), 34)
    subtitle = O.label(sub, 40, (255, 255, 255), (24, 24, 40), 6)

    def fn(frame, local):
        t_in, t_out = min(1.0, local / 0.22), max(0.0, (local - (duration - 0.22)) / 0.22)
        mask = band(frame, O.ease_out(t_in), O.ease_in_out(t_out) if t_out > 0 else 0.0, color, slant=220, texture=backdrop)
        if mask is None:
            return
        O.paste(frame, lines, 0, 0, 0.55 * min(1.0, t_in) * (1 - t_out))
        slide = (1 - O.back_out(min(1.0, local / 0.3))) * 700 + O.ease_in_out(t_out) * -1500
        drift = local * 26
        direction = 1 if side == "right" else -1
        x = (W * 0.5 if side == "right" else W * 0.5 - art.shape[1]) + direction * (slide + 40 - drift)
        O.paste(frame, art, x, (H - art.shape[0]) / 2 + 10, 1 - t_out)
        text_in = O.back_out(min(1.0, max(0.0, local - 0.12) / 0.25))
        tx = (140 if side == "right" else W - 140 - plate.shape[1]) - direction * (1 - text_in) * 500 + direction * O.ease_in_out(t_out) * 1400
        O.paste(frame, plate, tx, H * 0.56, 1 - t_out)
        O.paste(frame, subtitle, tx + 30, H * 0.56 + plate.shape[0] + 6, min(1.0, text_in) * (1 - t_out))
    return fn


def skill_caption(text, sub="", color=(255, 214, 120), duration=1.2, x=96, y=884):
    name = O.label(text, 60, (255, 255, 255), (22, 22, 36), 7)
    small = O.label(sub, 30, color, (22, 22, 36), 5) if sub else None

    def fn(frame, local):
        enter = O.ease_out(local / 0.14)
        leave = min(1.0, max(0.0, (duration - local) / 0.14))
        bar_w = int((name.shape[1] + 40) * enter)
        if bar_w > 4:
            region = frame[y + name.shape[0] - 14:y + name.shape[0] - 6, x:x + bar_w]
            region[:] = (region * (1 - leave) + np.array(color, np.float32) * leave).astype(np.uint8)
        O.paste(frame, name, x - (1 - enter) * 60, y, enter * leave)
        if small is not None:
            O.paste(frame, small, x + 6, y - small.shape[0] + 12, enter * leave)
    return fn


def corner_tag(text, color=(255, 255, 255), size=30, x=None, y=40):
    image = O.label(text, size, color, (22, 22, 36), 5)

    def fn(frame, local):
        O.paste(frame, image, W - image.shape[1] - 40 if x is None else x, y, min(1.0, local / 0.2) * 0.92)
    return fn


def centered(text, size=72, fill=(255, 255, 255), stroke=(22, 22, 36), y=None, pop=True, duration=None, stroke_width=8):
    image = O.label(text, size, fill, stroke, stroke_width)

    def fn(frame, local):
        grow = O.back_out(local / 0.2) if pop and local < 0.2 else 1.0
        alpha = 1.0 if duration is None else min(1.0, max(0.0, (duration - local) / 0.15))
        scaled = O.scaled(image, max(0.05, grow))
        O.paste(frame, scaled, (W - scaled.shape[1]) / 2, (H * 0.5 if y is None else y) - scaled.shape[0] / 2, alpha)
    return fn


def picture(path, duration, zoom=(1.0, 1.08), pan=((0.5, 0.5), (0.5, 0.5)), fade_in=0.4, fade_out=0.0):
    """Full-frame illustration with slow Ken Burns move."""
    image = O.load_rgba(path)

    def fn(frame, local):
        p = min(1.0, local / duration)
        shot = O.cover(image, W, H, zoom[0] + (zoom[1] - zoom[0]) * p,
                       pan[0][0] + (pan[1][0] - pan[0][0]) * p, pan[0][1] + (pan[1][1] - pan[0][1]) * p)
        alpha = min(1.0, local / fade_in) if fade_in else 1.0
        if fade_out:
            alpha = min(alpha, max(0.0, (duration - local) / fade_out))
        if alpha >= 1:
            frame[:] = shot
        else:
            frame[:] = (frame * (1 - alpha) + shot * alpha).astype(np.uint8)
    return fn


def polaroid(path, duration, x, y, angle=-4.0, width=980, caption=""):
    """Illustration as a tilted photo that drops onto the frame."""
    image = Image.open(path).convert("RGB")
    ratio = width / image.width
    image = image.resize((width, int(image.height * ratio)), Image.LANCZOS)
    border, foot = 26, 96 if caption else 26
    card = Image.new("RGBA", (image.width + border * 2, image.height + border + foot), (252, 250, 244, 255))
    card.paste(image, (border, border))
    if caption:
        draw = ImageDraw.Draw(card)
        font = O.font(40)
        box = draw.textbbox((0, 0), caption, font=font)
        draw.text(((card.width - box[2]) / 2, image.height + border + (foot - box[3]) / 2 - 4), caption, font=font, fill=(50, 50, 66))
    shadow = Image.new("RGBA", (card.width + 60, card.height + 60), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rectangle([40, 44, card.width + 40, card.height + 44], fill=(0, 0, 0, 110))
    shadow.alpha_composite(card, (20, 20))
    rotated = np.asarray(shadow.rotate(angle, expand=True, resample=Image.BICUBIC))

    def fn(frame, local):
        drop = O.back_out(min(1.0, local / 0.32), 1.2)
        scale = 1.25 - 0.25 * drop
        scaled = O.scaled(rotated, scale)
        O.paste(frame, scaled, x - scaled.shape[1] / 2, y - scaled.shape[0] / 2 - (1 - drop) * 120, min(1.0, local / 0.15))
    return fn
