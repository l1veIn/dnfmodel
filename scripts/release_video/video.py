"""Storyboard of the release short: 「AI娘的阿拉德日常」. Cut to output/release_video_v01/audio/beats.json.

  video.py stills <t> [t ...]      -> output/release_video_v01/stills/t_<t>.jpg
  video.py part <start> <end> <out.mp4> [every]
  video.py all [workers]           -> output/release_video_v01/release_v01.mp4
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import engine as E
import fx as F
import overlay as O
import stage as S

OUT = E.ROOT / "output/release_video_v01"
BEATS = json.loads((OUT / "audio/beats.json").read_text())
B = BEATS["beats"]
TOTAL = BEATS["duration"]
BEAT = 0.6734
MANGA = E.ROOT / "output/awakening_manga_upgrade_v01"
ILLUS = OUT / "illustrations"

G, D, M = "gunner_at", "swordman_at", "mage"
NAME = {G: "Claude 大小姐", D: "GPT 龙娘", M: "大肥鱼"}
SUB = {G: "女枪手 · Claude 大小姐", D: "女鬼剑 · GPT 龙娘", M: "女法师 · 鲸鱼娘女仆"}
COLOR = {G: F.COLORS["claude"], D: F.COLORS["dragon"], M: F.COLORS["whale"]}


def b(index):
    """Global time of beat `index` (fractional allowed)."""
    low = int(math.floor(index))
    if low >= len(B) - 1:
        return B[-1] + (index - (len(B) - 1)) * BEAT
    return B[low] + (B[low + 1] - B[low]) * (index - low)


def hero(scene, role, x, y, facing=1):
    actor = S.Actor(S.act(role, "stay"), x=x, y=y, facing=facing, name=NAME[role])
    actor.role, actor.walk_clip, actor.color = role, S.act(role, "move"), COLOR[role]
    return scene.add(actor)


def pose(role, name, end=None, start=0.0, speed=1.0):
    return S.act(role, name, loop=False, speed=speed, start=start, end=end)


_star = None


def spark(scene, t, x, y, size=1.0, color=(255, 236, 170)):
    global _star
    if _star is None:
        n = 96
        ys, xs = np.mgrid[0:n, 0:n].astype(np.float32) - (n - 1) / 2
        r = np.hypot(xs, ys) / (n / 2)
        rays = np.maximum(np.exp(-(xs / 3.0) ** 2), np.exp(-(ys / 3.0) ** 2)) * np.clip(1 - r, 0, 1)
        glow = np.clip(1 - r * 1.6, 0, 1) ** 2
        alpha = np.clip(rays + glow, 0, 1)
        _star = np.dstack([alpha * 255] * 3 + [alpha * 255]).astype(np.float32)
    tint = tuple(color) + (255,)

    def fn(canvas, local, view):
        p = local / 0.16
        scale = size * (0.5 + 1.1 * p)
        px, py = view.project(x, y, 0)
        matrix = np.array([[scale, 0, px - 48 * scale], [0, scale, py - 48 * scale]], dtype=np.float64)
        E.blit(canvas, (_star, 0, 0), matrix, "add", tint, 1 - p * 0.8)
    scene.world_fx.append((t, t + 0.16, fn))


class Mob:
    def __init__(self, scene, kind, x, y, facing=-1, scale=1.0):
        self.scene, self.kind = scene, kind
        self.actor = scene.add(S.Actor(S.prop(kind, "stay"), x=x, y=y, facing=facing, scale=scale))
        self.actor.walk_clip = S.prop(kind, "move")
        self.scale = scale

    def hit(self, t, dx=14, lift=0, sparks=True):
        a = self.actor
        a.play(t, S.prop(self.kind, "damage1" if int(t * 7) % 2 else "damage2", loop=False, delay=260))
        a.flash(t)
        x, y, z = a.pos.at(t)
        if lift:
            a.hop(t, 0.36, lift, dx)
        else:
            a.move(t, t + 0.12, x=x + dx, ease="out")
        if sparks:
            spark(self.scene, t, x, y - 40 * self.scale - z, 0.9 * self.scale)

    def launch(self, t, dx=260, height=170, spin=True):
        a = self.actor
        a.play(t, S.prop(self.kind, "down", loop=False, delay=110), then=None)
        a.flash(t)
        x, y, _ = a.pos.at(t)
        spark(self.scene, t, x, y - 40 * self.scale, 1.3 * self.scale)
        a.hop(t, 0.62, height, dx)
        a.fade(t + 0.9, t + 1.25, 1.0, 0.0)
        a.show(t + 1.25, False)

    def fall(self, t, fade=True):
        a = self.actor
        a.play(t, S.prop(self.kind, "down", loop=False, delay=120), then=None)
        a.flash(t)
        if fade:
            a.fade(t + 1.1, t + 1.5, 1.0, 0.0)
            a.show(t + 1.5, False)


def caption(scene, t, clip, role, hold=None, text=None):
    hold = hold or min(2.2, max(1.0, clip.duration / 1000.0))
    scene.over(t, t + hold, F.skill_caption(text or clip.name, SUB[role], COLOR[role], hold))


def cast(scene, actor, t, clip, text=None, hold=None, cap=True, then="idle"):
    end = actor.play(t, clip, then)
    if cap:
        caption(scene, t, clip, actor.role, hold, text)
    return end


# ------------------------------------------------------------------ scenes

def scene_seria(t0, t1):
    """Cold open: the three drop into Seria's room."""
    bg = S.Background("seria_room", hide=("gate_new_glow", "objects_front"), freeze=("storage",))
    sc = S.Scene(bg)
    T = lambda beat: b(beat) - t0
    gy = bg.y(300)
    sc.cam(0, x=448, y=gy - 110, zoom=1.5)
    seria = next((o for o in bg.sorted + bg.back if "seria" in (o.spec.get("ani") or "").lower()), None)
    anchor = sc.add(S.Actor(S.SpriteClip([(None, 100, "normal")]), x=seria.px if seria else 445, y=(seria.py if seria else 310), shadow=False))
    anchor.color = (200, 90, 130)
    sc.over(0.3, T(2.6), F.corner_tag("阿拉德大陆 · 赛丽亚的房间", x=60, y=50, size=36))

    dragon, claude, whale = hero(sc, D, 520, gy + 4, -1), hero(sc, G, 400, gy - 6), hero(sc, M, 462, gy + 24)
    for actor in (dragon, claude, whale):
        actor.show(-1, False)
    # dragon: straight down, hard landing
    t = T(2)
    dragon.show(t)
    dragon.pos.set(t, (520, gy + 4, 520)); dragon.pos.set(t + 0.28, (520, gy + 4, 0), "in")
    dragon.play(t, pose(D, "jump", end=500), then="idle")
    sc.shake(t + 0.28, 0.25, 7)
    sc.say(dragon, t + 0.45, "到！", hold=1.0, kind="shout", size=46)
    # Claude: floats down, composed
    t = T(4)
    claude.show(t)
    claude.pos.set(t, (400, gy - 6, 420)); claude.pos.set(t + 1.25, (400, gy - 6, 0), "out")
    sc.say(claude, t + 1.3, "打扰了。", hold=1.25)
    # whale: face-plant
    t = T(7)
    whale.show(t)
    whale.pos.set(t, (462, gy + 24, 560)); whale.pos.set(t + 0.3, (462, gy + 24, 0), "in")
    whale.play(t, pose(M, "down", end=700), then=None)
    sc.shake(t + 0.3, 0.4, 12)
    dragon.hop(t + 0.3, 0.3, 26); claude.hop(t + 0.34, 0.3, 18)
    sc.say(whale, t + 0.8, "……地板，五星好评。", hold=1.7, kind="think", dz=70)
    sc.say(anchor, T(10.3), "冒、冒险家……\n这次一口气来了三位？", hold=2.4, dz=150)
    whale.play(T(12), pose(M, "sit"), then=None)
    sc.say(dragon, T(12.6), "走，砍怪去！", hold=1.2, kind="shout")
    dragon.face(T(13), 1)
    sc.say(claude, T(14.4), "请先看一下新手教程……", hold=1.3)
    sc.over(0, 0.8, F.fade(0.8, out=False))
    return sc


def scene_title(t0, t1):
    sc = S.Scene(None, (250, 244, 232))
    backdrop = O.halftone(S.W, S.H, (255, 196, 92))
    panels = [(MANGA / "whale/raw/element.png", -30, 0.10), (MANGA / "claude/raw/launcher.png", 610, 0.0), (MANGA / "dragon/raw/blade.png", 1250, 0.2)]
    arts = [(O.scaled(O.load_rgba(p, 1100), 0.62), x, delay) for p, x, delay in panels]
    title = O.label("AI娘的阿拉德日常", 150, (255, 255, 255), (30, 26, 46), 14)
    sub = O.ribbon("DNF 三角色补丁 · 发布小剧场", 48, (30, 26, 46), (255, 232, 170), 30)

    def fn(frame, local):
        frame[:] = backdrop[..., :3]
        for art, x, delay in arts:
            p = O.back_out((local - delay) / 0.3) if local > delay else 0.0
            O.paste(frame, art, x, 40 + (1 - p) * 900 - local * 6, min(1.0, p * 2))
        grow = O.back_out((local - 0.35) / 0.25) if local > 0.35 else 0.0
        if grow > 0:
            image = O.scaled(title, max(0.05, grow))
            O.paste(frame, image, (S.W - image.shape[1]) / 2, 690 - image.shape[0] / 2)
        if local > 0.6:
            O.paste(frame, sub, (S.W - sub.shape[1]) / 2 + (1 - O.ease_out((local - 0.6) / 0.2)) * 300, 850, min(1.0, (local - 0.6) / 0.15))
    sc.over(0, t1 - t0 + 1, fn)
    return sc


def scene_town(t0, t1):
    """Elvenguard: one gag per girl, each opened by her manga cut-in."""
    bg = S.Background("elvenguard", bottom=556)
    sc = S.Scene(bg)
    T = lambda beat: b(beat) - t0
    gy = bg.y(290)
    dragon, claude, whale = hero(sc, D, 300, gy), hero(sc, G, 200, gy - 14), hero(sc, M, 90, gy + 16)
    sc.cam(0, x=420, y=gy - 105, zoom=1.5)
    # walk in
    dragon.play(0, S.act(D, "dash")); dragon.move(0, T(22.5), x=640); dragon.play(T(22.5), dragon.idle)
    claude.walk(0, T(23.5), 520)
    whale.walk(0, T(25.5), 400)
    sc.cam(T(23.5), x=760, ease="inout")
    sc.say(whale, T(21), "等等我……", hold=1.5, kind="think")
    sc.over(0.2, T(23.5), F.corner_tag("艾尔文防线", x=60, y=50, size=36))

    # ---- dragon
    tl_cut = T(24)
    sc.over(tl_cut, tl_cut + 1.35, F.manga_cutin(MANGA / "dragon/raw/blade.png", NAME[D], SUB[D], COLOR[D]))
    gob = Mob(sc, "goblin", 1180, gy)
    gob.actor.walk(T(24), T(26), 800)
    sc.say(gob.actor, T(26.1), "咕？", hold=0.9, dz=80)
    sc.say(dragon, T(26.6), "先砍了再说！", hold=1.2, kind="shout")
    dragon.move(T(27.4), T(27.9), x=720, ease="out"); dragon.play(T(27.4), S.act(D, "dash"));
    t = T(28)
    end = cast(sc, dragon, t, S.skill(D, 86), then=None)
    gob.hit(t + 0.25, 10, lift=120)
    t = end
    end = cast(sc, dragon, t, S.skill(D, 94))
    gob.hit(t + 0.3, 10, lift=40); gob.launch(t + 0.62, 420, 260)
    sc.shake(t + 0.62, 0.25, 6)
    sc.say(claude, T(30.6), "它还什么都没做呢……", hold=1.3)

    # ---- Claude
    tl_cut = T(32)
    sc.over(tl_cut, tl_cut + 1.35, F.manga_cutin(MANGA / "claude/raw/launcher.png", NAME[G], SUB[G], COLOR[G], side="left"))
    gob2 = Mob(sc, "goblin", 1250, gy - 6)
    gob2.actor.walk(T(32), T(34), 900)
    claude.walk(T(32.2), T(33.8), 660, gy - 8)
    dragon.walk(T(32.2), T(33.5), 560, gy + 14); dragon.face(T(33.6), 1)
    sc.cam(T(34), x=800)
    sc.say(claude, T(34.2), "请稍等，\n容我先做个风险评估。", hold=1.9)
    sc.say(gob2.actor, T(35.6), "？", hold=0.8, dz=80)
    t = T(37)
    cast(sc, claude, t, S.skill(G, 13))
    for n in range(5):
        gob2.hit(t + 0.25 + n * 0.22, 6, sparks=n % 2 == 0)
    gob2.fall(t + 1.4)
    gob2.actor.fx  # burnt goblin stays dark while it falls
    sc.say(claude, T(40), "评估完毕：\n已经没有风险了。", hold=1.8)
    sc.say(dragon, T(41), "你管这叫评估？！", hold=1.2, kind="shout")

    # ---- whale
    tl_cut = T(42.6)
    sc.over(tl_cut, tl_cut + 1.35, F.manga_cutin(MANGA / "whale/raw/element.png", NAME[M], SUB[M], COLOR[M]))
    whale.play(T(30), pose(M, "sit"), then=None)
    whale.pos.set(T(43), (400, gy + 16, 0)); whale.pos.set(T(43.01), (620, gy + 22, 0))
    claude.pos.set(T(43), (660, gy - 8, 0)); claude.pos.set(T(43.01), (540, gy - 10, 0))
    dragon.pos.set(T(43), (560, gy + 14, 0)); dragon.pos.set(T(43.01), (700, gy + 2, 0)); dragon.face(T(43.01), -1)
    sc.cam(T(43), x=800); sc.cam(T(43.01), x=780, ease="linear")
    sc.say(whale, T(44.6), "Zzz……", hold=1.5, kind="think", dz=80)
    mobs = [Mob(sc, "goblin", 1300 + n * 70, gy - 20 + n * 22) for n in range(3)]
    for n, mob in enumerate(mobs):
        mob.actor.walk(T(44.5), T(47), 880 + n * 62, None)
    sc.say(dragon, T(46), "喂，醒醒，怪来了。", hold=1.3)
    whale.hop(T(47.3), 0.25, 14)
    sc.say(whale, T(47.3), "开饭了？", hold=1.1, dz=90)
    whale.play(T(48.2), whale.idle)
    dragon.move(T(48.2), T(48.8), x=450, ease="out"); dragon.face(T(48.9), 1)
    t = T(49)
    cast(sc, whale, t, S.skill(M, 133))
    for n, mob in enumerate(mobs):
        mob.launch(t + 0.62 + n * 0.05, 300 + n * 60, 240 - n * 30)
    sc.shake(t + 0.62, 0.4, 12)
    sc.say(claude, T(51.6), "……", hold=1.0, kind="think")
    sc.say(dragon, T(52), "三只全抢了？！", hold=1.3, kind="shout")
    whale.play(T(53), pose(M, "sit"), then=None)
    sc.say(whale, T(53.3), "不是饭啊……那我再睡会儿。", hold=1.7, kind="think", dz=80)
    return sc


# (role, skill id, presentation option, repeats); beats are planned from the clip length
MONTAGE = [(D, 128, None, 1), (G, 241, None, 4), (M, 199, None, 1), (D, 230, None, 1), (G, 237, None, 1), (M, 242, None, 1),
           (D, 219, None, 1), (G, 248, None, 1), (M, 150, None, 1), (D, 150, None, 1), (G, 36, None, 1), (M, 211, None, 1),
           (D, 146, None, 1), (M, 71, None, 1), (D, 216, None, 1), (G, 237, 1, 1), (D, 227, None, 1)]
MONTAGE2 = [(D, 73, None, 1), (G, 234, None, 1), (M, 239, None, 1), (D, 157, None, 1), (G, 236, None, 1), (D, 224, None, 1),
            (M, 126, None, 1), (G, 233, None, 1), (D, 72, None, 1)]


def plan(items, budget):
    """Give each skill enough whole beats to play out, inside `budget` beats."""
    rows = []
    for role, skill_id, option, repeats in items:
        seconds = S.skill(role, skill_id, option).duration / 1000.0 * repeats
        need = max(2, math.ceil((seconds + 0.3) / BEAT))
        if sum(r[-1] for r in rows) + need > budget:
            break
        rows.append([role, skill_id, option, repeats, seconds, need])
    spare = budget - sum(r[-1] for r in rows)
    for row in sorted(rows, key=lambda r: r[5] * BEAT - r[4]):
        if spare <= 0:
            break
        row[5] += 1
        spare -= 1
    rows[-1][5] += max(0, spare)
    return rows


def scene_solo(role, skill_id, t0, t1, index, bg, option=None, repeats=1):
    """One skill on training monsters in Lorien."""
    sc = S.Scene(bg)
    gy = bg.y(250 + (index % 3) * 22)
    flip = index % 4 == 3
    base = 300 + (index * 173) % 520
    x = base + (420 if flip else 0)
    actor = hero(sc, role, x, gy, -1 if flip else 1)
    direction = -1 if flip else 1
    clip = S.skill(role, skill_id, option)
    box = E.clip_bounds(clip.clip)
    reach = min(360, max(150, box[2] * 0.7))
    slot = t1 - t0
    duration = clip.duration / 1000.0 * repeats
    start = min(0.55, max(0.1, (slot - duration) * 0.4))
    sc.cam(0, x=x + direction * 150, y=gy - 100, zoom=1.5)
    sc.cam(slot, x=x + direction * 175, ease="linear")
    kinds = ["goblin", "goblin", "lugaru"]
    mobs = []
    for n in range(2):
        target = x + direction * (reach * (0.55 + 0.4 * n))
        mob = Mob(sc, kinds[(index + n) % 3], target + direction * 90, gy - 10 + n * 16, -direction)
        mob.actor.walk(0, start + 0.05, target, face=False)
        mobs.append(mob)
    caption(sc, start, clip, role, hold=min(slot - start - 0.1, max(1.1, duration + 0.3)))
    actor.chain(start, [clip] * repeats)
    hits = max(1, min(5, int(duration / 0.35)))
    for n in range(hits):
        when = start + duration * (0.3 + 0.6 * n / hits)
        for m, mob in enumerate(mobs):
            if n == hits - 1:
                mob.launch(when + m * 0.05, direction * (220 + 60 * m), 150 + 40 * m)
            else:
                mob.hit(when + m * 0.04, direction * 8, lift=18 if n % 2 else 0)
    if duration > 1.0:
        sc.shake(start + duration * 0.8, 0.2, 5)
    return sc


# ------------------------------------------------------------------ Claude's arsenal

def fx(scene, t, clip, x, y, z=0.0, facing=1, scale=1.0, hold=None):
    """One-shot (or held) prop animation in the world; returns its actor so it can be moved."""
    actor = S.Actor(clip, x=x, y=y, z=z, facing=facing, shadow=False, scale=scale)
    actor.play(t, clip, None)
    actor.show(-1, False); actor.show(t); actor.show(t + (hold if hold is not None else clip.duration / 1000.0), False)
    return scene.add(actor)


_streak = None


def streak(scene, t, x, y, z, reach, color=(255, 214, 140), life=0.09, length=70):
    """Tracer round: a short additive dash flying `reach` px along x."""
    global _streak
    if _streak is None:
        xs = np.linspace(0, 1, 64, dtype=np.float32)[None, :] ** 2
        ys = np.exp(-((np.arange(7, dtype=np.float32) - 3) / 1.3) ** 2)[:, None]
        alpha = xs * ys
        _streak = np.dstack([alpha * 255] * 4).astype(np.float32)
    tint = tuple(color) + (255,)

    def fn(canvas, local, view):
        p = local / life
        px, py = view.project(x + reach * p - length, y, z)
        k = length / 64.0 * view.scale
        matrix = np.array([[k, 0, px], [0, view.scale, py - 3 * view.scale]], dtype=np.float64)
        E.blit(canvas, (_streak, 0, 0), matrix, "add", tint, 1.0)
    scene.world_fx.append((t, t + life, fn))


def armed(weapon, body, back=None, front=None, loop=False):
    """Claude's body action with a heavy weapon's back / front layers."""
    layers = ([S.prop(weapon, back, loop=loop)] if back else []) + [S.act(G, body, loop=loop)] + ([S.prop(weapon, front, loop=loop)] if front else [])
    return S.Stack(layers, loop, duration=layers[-1].duration if loop else None)


def scene_arsenal(t0, t1, bg):
    """Claude's mechanic summons and launcher weapons, all carrying the patch's own livery."""
    sc = S.Scene(bg)
    T = lambda r: b(95 + r) - t0
    gy = bg.y(272)
    cx = 470
    sc.cam(0, x=630, y=gy - 104, zoom=1.5)
    claude = hero(sc, G, cx, gy)
    dragon, whale = hero(sc, D, 368, gy + 32), hero(sc, M, 404, gy - 30)
    whale.play(0, pose(M, "sit"), then=None)
    sc.over(0.2, T(3), F.corner_tag("机械操控 & 重火器 · 道具全部换装", x=60, y=50, size=34))
    sc.say(claude, T(1.5), "接下来介绍几位同事。", hold=1.4)

    def wave(when, arrive, specs):
        mobs = []
        for kind, x, dy, scale in specs:
            mob = Mob(sc, kind, x + 330, gy + dy, -1, scale)
            mob.actor.show(-1, False); mob.actor.show(when)
            mob.actor.walk(when, arrive, x, face=False)
            mobs.append(mob)
        return mobs

    def boom(t, x, y, size=0.5):
        fx(sc, t, S.prop("c_factory", "exp1", loop=False), x, y + 2, 0, 1, size)

    # ---- RX-78: three little robots dropped in, they walk up and blow
    mobs = wave(T(0.5), T(3), [("goblin", 800, -12, 1.0), ("goblin", 850, 14, 1.0), ("goblin", 905, -2, 1.0)])
    sc.over(T(3), T(3) + 2.4, F.skill_caption("RX-78 追击者", SUB[G], COLOR[G], 2.4))
    for n, mob in enumerate(mobs):
        t = T(3) + n * 0.34
        claude.play(t, pose(G, "setrobot", end=150), then="idle")
        x, y = cx + 70 + n * 34, gy - 12 + n * 13
        bot = sc.add(S.Actor(S.prop("c_rx78", "move"), x=x, y=y, z=250, shadow=False))
        bot.show(-1, False); bot.show(t)
        bot.play(t, S.prop("c_rx78", "drop", loop=True))
        bot.move(t, t + 0.22, z=0, ease="in")
        fx(sc, t + 0.2, S.prop("c_rx78", "dropeffect", loop=False), x, y + 1)
        land = t + 0.5
        bot.play(t + 0.22, S.prop("c_rx78", "stay"))
        bot.play(land, S.prop("c_rx78", "move"))
        mx, my, _ = mob.actor.pos.at(T(3))
        arrive = land + 1.25 + n * 0.1
        bot.move(land, arrive, x=mx - 26, y=my + 1)
        bot.play(arrive, S.prop("c_rx78", "boom", loop=False), None)
        bot.show(arrive + 0.2, False)
        boom(arrive + 0.2, mx - 16, gy + 16, 0.42)
        mob.launch(arrive + 0.22, 240 + n * 50, 200 - n * 25)
        sc.shake(arrive + 0.2, 0.2, 5)
    sc.say(whale, T(4.4), "会走路的点心……", hold=1.5, kind="think", dz=80)

    # ---- interceptor factory
    fxx, fyy = 610, gy - 34
    t = T(8)
    sc.over(t, t + 2.4, F.skill_caption("拦截机工厂", SUB[G], COLOR[G], 2.4))
    claude.play(t, S.act(G, "buff", loop=False))
    factory = sc.add(S.Actor(S.prop("c_factory", "body", loop=True), x=fxx, y=fyy, shadow=False))
    factory.show(-1, False); factory.show(t + 0.25)
    factory.play(t + 0.25, S.prop("c_factory", "appearbody", loop=False), None)
    fx(sc, t + 0.25, S.prop("c_factory", "appeareffect", loop=False), fxx, fyy + 1)
    fx(sc, t + 0.97, S.prop("c_factory", "effect", loop=True), fxx, fyy + 1, hold=t1 - t0)
    sc.shake(t + 0.9, 0.25, 5)
    sc.cam(T(9.3), x=630, y=gy - 104, zoom=1.5); sc.cam(T(10), x=fxx, y=fyy - 62, zoom=3.0)
    sc.cam(T(11.6), x=fxx, y=fyy - 62, zoom=3.0); sc.cam(T(12.2), x=670, y=gy - 104, zoom=1.5)
    sc.say(dragon, T(10), "连工厂都印了 logo？！", hold=1.3, kind="shout")
    sc.say(claude, T(11.2), "品牌一致性很重要。", hold=1.4)
    mobs = wave(T(9), T(12.5), [("lugaru", 820, -16, 1.0), ("goblin", 870, 16, 1.0), ("goblin", 915, -4, 1.0), ("lugaru", 960, 22, 1.0)])
    launch = T(12.3)
    fx(sc, launch, S.prop("c_factory", "summoneffect1", loop=False), fxx - 10, fyy + 2)
    for n in range(5):
        t = launch + 0.1 + n * 0.14
        mob = mobs[n % len(mobs)]
        mx, my, _ = mob.actor.pos.at(T(12.5))
        bird = sc.add(S.Actor(S.prop("c_sparrow", "body3", loop=True), x=fxx - 30 + n * 14, y=fyy + 3 + n, z=70, shadow=False))
        bird.show(-1, False); bird.show(t)
        bird.play(t, S.prop("c_sparrow", "appear", loop=False), then=S.prop("c_sparrow", "body3", loop=True))
        bird.move(t, t + 0.7, z=150 + (n % 3) * 18, ease="out")
        hover = (mx - 150 - (n % 2) * 40, my + 2, 120 + (n % 3) * 22)
        bird.pos.set(t + 1.5 + n * 0.05, hover, "inout")
        for k in range(3):
            shot = T(15) + k * 0.46 + n * 0.07
            bird.play(shot, S.prop("c_sparrow", "shoot1", loop=False), then=S.prop("c_sparrow", "body3", loop=True))
            pellet = fx(sc, shot + 0.08, S.prop("c_factory", "bullet", loop=True), hover[0] + 24, hover[1], hover[2] - 8, hold=0.2)
            pellet.move(shot + 0.08, shot + 0.28, x=mx - 6, z=38)
            mob.hit(shot + 0.28, 4, lift=10 if k == 1 else 0, sparks=(n + k) % 2 == 0)
        dive = T(17) + n * 0.06
        bird.move(dive - 0.25, dive, x=mx - 8, z=34, ease="in")
        bird.show(dive, False)
        fx(sc, dive, S.prop("c_g1", "expland", loop=False), mx - 4, my + 2, 0, 1, 1.5)
    for n, mob in enumerate(mobs):
        mob.launch(T(17) + 0.05 + n * 0.05, 230 + n * 45, 170 + (n % 2) * 50)
    boom(T(17) + 0.04, 880, gy + 24, 0.6)
    sc.shake(T(17), 0.35, 8)

    # ---- G-1 / G-2 / G-3 (she steps clear of the factory first)
    cx = 730
    claude.walk(T(17.4), T(18.4), cx)
    sc.cam(T(17.4), x=670, y=gy - 104, zoom=1.5); sc.cam(T(18.5), x=900)
    t = T(18.5)
    mobs = wave(T(16.6), T(19), [("lugaru", 1060, 8, 1.0), ("lugaru", 1140, -10, 1.0)])
    sc.over(t, t + 3.0, F.skill_caption("G-1 科罗纳 · G-2 旋雷者 · G-3 捕食者", SUB[G], COLOR[G], 3.0))
    claude.play(t, S.act(G, "command1", loop=False))
    orbs = []
    for n, (name, idle, ox, oz) in enumerate((("c_g1", "staynormal", 62, 104), ("c_g2", "staychargenormal", 22, 150), ("c_g3", "round", -34, 128))):
        when = t + 0.15 + n * 0.16
        fx(sc, when, S.prop("c_g1" if name == "c_g3" else name, "transformeffect", loop=False), cx + ox, gy + 2, oz, 1, 0.8)
        orb = sc.add(S.Actor(S.prop(name, idle, loop=True), x=cx + ox, y=gy + 1, z=oz, shadow=False))
        orb.show(-1, False); orb.show(when + 0.05)
        for k in range(1, 6):
            orb.pos.set(when + k * 0.4, (cx + ox, gy + 1, oz + (6 if k % 2 else -6)), "inout")
        orbs.append(orb)
    sc.say(whale, T(19.6), "圆圆的……是团子吗？", hold=1.4, dz=80)
    sc.say(claude, T(21), "不是。请不要咬。", hold=1.2)
    a, c = (m.actor.pos.at(T(19)) for m in mobs)
    t = T(21.5)  # G-1 shot
    fx(sc, t, S.prop("c_g1", "attack2", loop=False), cx + 62, gy + 2, 104)
    shot = fx(sc, t + 0.1, S.prop("c_g1", "bullet", loop=True), cx + 80, gy + 2, 104, hold=0.3)
    shot.move(t + 0.1, t + 0.4, x=a[0] - 10, z=40)
    fx(sc, t + 0.4, S.prop("c_g1", "expland", loop=False), a[0], a[1] + 2, 6, 1, 1.3)
    mobs[0].hit(t + 0.4, 10, lift=40)
    t = T(22.4)  # G-2 beam
    orbs[1].pos.set(t - 0.3, (cx + 22, gy + 1, 150)); orbs[1].pos.set(t, (a[0] - 300, gy + 1, 46), "out")
    fx(sc, t, S.prop("c_g2", "spark", loop=False, delay=70), a[0] - 290, gy + 2, 46, 1, 1.25)
    for n, mob in enumerate(mobs):
        mob.hit(t + 0.1 + n * 0.08, 8); mob.hit(t + 0.34 + n * 0.08, 8, lift=16)
    t = T(23.3)  # G-3 from above
    c = mobs[1].actor.pos.at(t)
    orbs[2].pos.set(t - 0.4, (cx - 34, gy + 1, 128)); orbs[2].pos.set(t, (c[0], c[1] + 1, 250), "out")
    for k in range(2):
        fx(sc, t + k * 0.36, S.prop("c_g3", "beam", loop=False), c[0], c[1] + 2, 250)
        fx(sc, t + k * 0.36, S.prop("c_g3", "hit", loop=True), c[0], c[1] + 3, 20, hold=0.36)
        mobs[1].hit(t + 0.05 + k * 0.36, 2, sparks=False)
    for n, mob in enumerate(mobs):
        mob.launch(t + 0.75 + n * 0.06, 240 + n * 40, 190)
    sc.shake(t + 0.75, 0.25, 6)
    for orb in orbs:
        orb.fade(T(24.6), T(25), 1.0, 0.0); orb.show(T(25), False)

    # ---- launcher weapons
    mobs = wave(T(22.5), T(25), [("goblin", 1050, -14, 1.0), ("goblin", 1095, 16, 1.0), ("lugaru", 1140, 0, 1.0)])
    bx = 1225
    bull = Mob(sc, "taumini", 1560, gy + 4, -1, 1.15)
    bull.actor.show(-1, False); bull.actor.show(T(22.5)); bull.actor.walk(T(22.5), T(25.4), bx, face=False)
    t = T(25.2)  # gatling
    sc.over(t, t + 2.2, F.skill_caption("M-137 格林机枪", SUB[G], COLOR[G], 2.2))
    end = claude.play(t, armed("c_gatling", "subweaponfrontrapid1", "atfrontrapid1b", "atfrontrapid1a"), None)
    stop = T(28.6)
    claude.play(end, armed("c_gatling", "subweaponfrontrapid2", None, "atfrontrapid2a", loop=True))
    claude.play(stop, claude.idle)
    n = 0
    while end + n * 0.07 < stop:
        when = end + n * 0.07
        streak(sc, when, cx + 175, gy + 2, 62 + (n * 7) % 9 - 4, 300 + (n * 37) % 120)
        if n % 3 == 0:
            spark(sc, when, cx + 182, gy - 62, 0.7, (255, 200, 120))
            target = mobs[(n // 3) % 3] if when < stop - 0.5 else bull
            target.hit(when + 0.07, 5, lift=8 if n % 2 else 0)
        n += 1
    for k, mob in enumerate(mobs):
        mob.launch(stop - 0.45 + k * 0.07, 260 + k * 50, 160 + k * 30)
    t = T(29)  # anti-tank rifle
    sc.over(t, t + 1.3, F.skill_caption("反坦克炮", SUB[G], COLOR[G], 1.3))
    end = claude.play(t, armed("c_steyr", "subweaponfrontonce1", "atfrontonce1b", "atfrontonce1a"), None)
    claude.play(end, armed("c_steyr", "subweaponfrontonce2", None, "atfrontonce2a"), None)
    sc.over(end, end + 0.14, F.flash(duration=0.14, strength=0.5))
    spark(sc, end, cx + 122, gy - 76, 1.6, (255, 220, 150))
    streak(sc, end, cx + 120, gy + 2, 76, bx - cx - 150, (255, 240, 200), 0.12, 130)
    claude.move(end, end + 0.18, x=cx - 16, ease="out"); claude.move(end + 0.5, end + 0.8, x=cx)
    boom(end + 0.12, bx - 10, gy + 30, 0.8)
    bull.hit(end + 0.12, 26, lift=36)
    sc.shake(end + 0.12, 0.4, 11)
    claude.play(T(30.8), claude.idle)
    t = T(31)  # laser rifle
    sc.over(t, t + 2.2, F.skill_caption("激光炮", SUB[G], COLOR[G], 2.2))
    end = claude.play(t, armed("c_laser", "subweaponfrontonce1", "atfrontonce1b", "atfrontonce1a"), None)
    claude.play(end, S.Stack([S.prop("c_laser", "atfrontonce2b", loop=True), S.act(G, "subweaponfrontonce2", loop=False)], False), None)
    fx(sc, end + 0.2, S.prop("c_laser", "firering", loop=False), cx, gy + 2)
    fire = end + 0.25
    muzzle = cx + 118 + 200
    fx(sc, fire, S.prop("c_laserobj", "laserfire", loop=False, delay=105), muzzle, gy + 3, 96)
    tiles = int((bx + 150 - muzzle) // 100)
    for k in range(tiles):
        fx(sc, fire, S.prop("c_laserobj", "lasertile", loop=False, delay=105), muzzle + k * 100, gy + 3, 96)
    fx(sc, fire, S.prop("c_laserobj", "laserend", loop=False, delay=105), muzzle + tiles * 100, gy + 3, 96)
    for k in range(5):
        bull.hit(fire + 0.32 + k * 0.11, 5, sparks=k % 2 == 0)
    sc.shake(fire + 0.3, 0.6, 7)
    bull.fall(fire + 0.9)
    claude.play(fire + 1.05, claude.idle)
    sc.cam(T(33), x=900, y=gy - 104, zoom=1.5); sc.cam(T(33.9), x=650)
    sc.say(claude, T(33.5), "以上。感谢各位观看。", hold=1.3)
    sc.say(dragon, T(34.5), "……我也想要一座工厂。", hold=1.2)
    return sc


def scene_daily(t0, t1):
    """Second pass opens with basic motions as a little street chase."""
    bg = S.Background("hendon_gate")
    sc = S.Scene(bg)
    T = lambda beat: b(beat + 32) - t0
    gy = bg.y(250)
    sc.cam(0, x=420, y=gy - 105, zoom=1.5)
    sc.over(0.2, T(103), F.corner_tag("赫顿玛尔 · 走路 / 跑步 / 跳跃 / 坐下 / 受击 也都换好了", x=60, y=50, size=34))
    whale, claude, dragon = hero(sc, M, 150, gy + 14), hero(sc, G, 250, gy - 6), hero(sc, D, 350, gy + 4)
    # walk together
    for actor, x in ((whale, 420), (claude, 520), (dragon, 620)):
        actor.walk(0, T(102.5), x)
    sc.cam(T(102.5), x=560)
    sc.say(whale, T(100), "听说赫顿玛尔的烤串很有名。", hold=1.6)
    sc.say(dragon, T(102.6), "比谁先到！", hold=1.0, kind="shout")
    # dragon dashes, Claude follows with jumps, whale trips
    dragon.play(T(103.4), S.act(D, "dash")); dragon.move(T(103.4), T(105.4), x=980); dragon.play(T(105.4), dragon.idle)
    claude.play(T(103.8), S.act(G, "dash")); claude.move(T(103.8), T(106), x=880); claude.play(T(106), claude.idle)
    claude.hop(T(104.6), 0.5, 70)
    whale.play(T(104), S.act(M, "dash")); whale.move(T(104), T(105.2), x=560)
    whale.play(T(105.2), pose(M, "down", end=700), then=None); whale.move(T(105.2), T(105.6), x=610, ease="out")
    sc.shake(T(105.25), 0.25, 6)
    sc.cam(T(103.4), x=560); sc.cam(T(106), x=800)
    sc.say(claude, T(104.2), "街上请不要奔跑——", hold=1.2)
    sc.say(whale, T(105.6), "……先睡了。", hold=1.3, kind="think", dz=60)
    # dragon comes back and bonks her awake
    dragon.walk(T(106.4), T(107.6), 680);
    dragon.play(T(107.7), S.skill(D, 86, speed=1.2), then="idle")
    whale.play(T(107.9), pose(M, "damage2", end=500), then=None); whale.flash(T(107.9)); whale.hop(T(107.9), 0.3, 30, 10)
    sc.say(whale, T(108), "疼！", hold=0.9, kind="shout", dz=90)
    whale.play(T(109.2), whale.idle); whale.face(T(109.2), 1)
    claude.walk(T(107), T(108.4), 780); claude.face(T(108.5), -1)
    # sit together, cheer
    sc.say(claude, T(109.6), "烤串买好了，三人份。", hold=1.5)
    for actor, name in ((whale, "sit"), (claude, "sit"), (dragon, "sit")):
        actor.play(T(111.2), pose(actor.role, name), then=None)
    sc.cam(T(111), x=700, zoom=1.5); sc.cam(T(113), x=700, zoom=2.0)
    sc.say(dragon, T(111.6), "我要最大的那串。", hold=1.3)
    sc.say(whale, T(112.9), "都是我的。", hold=1.2)
    for n, (actor, name) in enumerate(((dragon, "buff"), (claude, "buff"), (whale, "cast2"))):
        actor.play(T(114.6) + n * 0.12, S.act(actor.role, name, loop=False))
    sc.say(claude, T(114.4), "那么——干杯！", hold=1.3, kind="shout")
    return sc


def scene_boss(t0, t1):
    """Team fight nobody could record in game: all three on one screen."""
    bg = S.Background("lorien_boss", bottom=480)
    sc = S.Scene(bg)
    T = lambda beat: b(beat + 56) - t0
    gy = bg.y(250)
    sc.cam(0, x=560, y=gy - 110, zoom=1.5)
    sc.over(0.2, T(120.5), F.corner_tag("洛兰深处 · 三人组队", x=60, y=50, size=36))
    dragon, claude, whale = hero(sc, D, 300, gy + 6), hero(sc, G, 210, gy - 18), hero(sc, M, 130, gy + 26)
    for actor, x in ((dragon, 640), (claude, 540), (whale, 450)):
        actor.walk(0, T(119.5), x)
    boss = Mob(sc, "taumini", 1010, gy, -1, 1.3)
    adds = [Mob(sc, kind, 900 + n * 70, gy - 34 + n * 30) for n, kind in enumerate(("goblin", "lugaru", "goblin"))]
    sc.cam(T(119.5), x=740)
    sc.say(boss.actor, T(119.2), "哞——！！", hold=1.2, kind="shout", size=56, dz=150)
    sc.shake(T(119.2), 0.5, 5)
    sc.say(dragon, T(121), "大的归我。", hold=1.1)
    sc.say(claude, T(122), "建议分工合作。", hold=1.1)
    sc.say(whale, T(123), "打完能吃吗？", hold=1.2)

    # round 1: everyone at once
    t = T(125)
    cast(sc, dragon, t, S.skill(D, 73), hold=1.2)
    cast(sc, claude, t + 0.3, S.skill(G, 241), cap=False, then=None)
    claude.chain(t + 0.3, [S.skill(G, 241)] * 5)
    cast(sc, whale, t + 0.5, S.skill(M, 211), cap=False)
    for n in range(6):
        (adds[n % 3]).hit(t + 0.4 + n * 0.22, 6, lift=14 if n % 2 else 0)
        boss.hit(t + 0.5 + n * 0.3, 3, sparks=n % 2 == 0)
    adds[0].launch(t + 1.7, 260, 190)
    # round 2
    t = T(128)
    sc.over(t - 0.67, t + 0.3, F.manga_cutin(MANGA / "claude/raw/spit.png", NAME[G], "火力全开", COLOR[G], duration=0.97, side="left"))
    cast(sc, claude, t, S.skill(G, 232))
    for n in range(5):
        boss.hit(t + 0.5 + n * 0.18, 4, sparks=True)
    adds[1].launch(t + 0.7, 320, 150)
    adds[2].launch(t + 0.8, 380, 210)
    sc.shake(t + 0.5, 0.8, 6)
    t = T(131)
    sc.over(t - 0.67, t + 0.3, F.manga_cutin(MANGA / "dragon/raw/weapon.png", NAME[D], "轮到我了", COLOR[D], duration=0.97))
    dragon.move(t, t + 0.3, x=820, ease="out")
    end = cast(sc, dragon, t, S.skill(D, 128), then=None)
    boss.hit(t + 0.45, 8, lift=50)
    end = cast(sc, dragon, end, S.skill(D, 224))
    for n in range(5):
        boss.hit(end - 1.3 + n * 0.22, 3, lift=12 if n % 2 else 0)
    t = T(135.5)
    sc.over(t - 0.67, t + 0.3, F.manga_cutin(MANGA / "whale/raw/summon.png", NAME[M], "吃饭前先收拾干净", COLOR[M], duration=0.97, side="left"))
    cast(sc, whale, t, S.skill(M, 249), hold=2.2)
    for n in range(7):
        boss.hit(t + 0.8 + n * 0.3, 2, sparks=n % 2 == 0)
    sc.say(boss.actor, T(138.6), "哞……？", hold=1.0, dz=150)

    # finale: three at once
    t = T(141)
    sc.cam(T(140), x=700, zoom=1.5); sc.cam(T(141), x=720, zoom=1.2)
    dragon.walk(T(139.2), T(140.6), 640); dragon.face(T(140.7), 1)
    sc.say(dragon, T(139.4), "一起上！", hold=1.0, kind="shout")
    strips = [(MANGA / "whale/raw/mado.png", COLOR[M]), (MANGA / "claude/raw/ranger.png", COLOR[G]), (MANGA / "dragon/raw/demonslayer.png", COLOR[D])]
    arts = [(O.cover(O.load_rgba(p, 1200), 640, 1080, 1.25, 0.56, 0.42), color) for p, color in strips]

    def triple(frame, local):
        for n, (art, color) in enumerate(arts):
            p = O.ease_out((local - n * 0.08) / 0.18)
            out = O.ease_in_out((local - 0.95) / 0.2)
            if p <= 0:
                continue
            y = int((1 - p) * (1080 if n % 2 == 0 else -1080) + out * (-1080 if n % 2 == 0 else 1080))
            x0 = n * 640
            src0, src1 = max(0, -y), min(1080, 1080 - y)
            if src1 > src0:
                frame[y + src0:y + src1, x0:x0 + 640] = art[src0:src1]
                frame[y + src0:y + src1, x0:x0 + 8] = 20
                frame[y + src0:y + src1, x0 + 632:x0 + 640] = 20
    sc.over(t - BEAT * 2, t - BEAT * 2 + 1.2, triple)
    cast(sc, dragon, t, S.skill(D, 161), hold=2.0, cap=False)
    cast(sc, claude, t + 0.15, S.skill(G, 236), cap=False)
    cast(sc, whale, t + 0.3, S.skill(M, 253), cap=False)
    sc.over(t, t + 2.4, F.skill_caption("三人合击", "Claude 大小姐 × GPT 龙娘 × 大肥鱼", (255, 214, 120), 2.4))
    for n in range(9):
        boss.hit(t + 0.5 + n * 0.25, 2, lift=10 if n % 3 == 0 else 0)
    sc.shake(t + 0.6, 2.2, 8)
    end = t + 2.9
    sc.over(end - 0.1, end + 0.5, F.flash(duration=0.6, strength=1.0))
    boss.fall(end, fade=False)
    sc.cam(end, x=720, zoom=1.2); sc.cam(end + 0.6, x=760, zoom=1.5)
    # victory
    v = T(147.5)
    for n, (actor, name) in enumerate(((dragon, "buff"), (claude, "buff"), (whale, "cast2"))):
        actor.play(v + n * 0.15, S.act(actor.role, name, loop=False))
    sc.say(whale, T(148.6), "所以……这个能吃吗？", hold=1.5)
    sc.say(dragon, T(150.6), "不能！", hold=1.1, kind="shout")
    sc.say(claude, T(150.75), "不可以。", hold=1.0)
    return sc


def scene_ending(t0, t1):
    sc = S.Scene(None, (246, 238, 222))
    T = lambda beat: b(beat) - t0
    paper = O.halftone(S.W, S.H, (250, 232, 196), 26)
    sc.over(0, t1 - t0 + 1, lambda frame, local: frame.__setitem__(slice(None), paper[..., :3]))
    shots = [("end_picnic_r1_0.png", "艾尔文防线 · 下午茶", 620, 470, -5), ("end_market_0.png", "赫顿玛尔 · 采购日", 1300, 500, 4),
             ("end_victory_0.png", "洛兰 · 今日战果", 700, 600, 3), ("end_selfie_0.png", "明天也一起冒险吧", 1240, 590, -3)]
    step = 4
    first = 212
    for n, (name, text, x, y, angle) in enumerate(shots):
        start = T(first + n * step)
        sc.over(start, t1 - t0 + 1, F.polaroid(ILLUS / name, 1.0, x, y, angle, 1020, text))
    final = T(first + 4 * step)
    sc.over(final, t1 - t0 + 1, F.picture(ILLUS / "end_selfie_0.png", t1 - t0 - final, (1.0, 1.07), ((0.5, 0.5), (0.5, 0.46)), fade_in=0.5))
    title = O.label("AI娘的阿拉德日常", 96, (255, 255, 255), (30, 26, 46), 10)
    lines = O.label("实机演示见 P2  ·  补丁内容与下载见简介", 46, (255, 236, 180), (30, 26, 46), 7)
    credit = O.label("Claude 大小姐 / GPT 龙娘 / 大肥鱼（鲸鱼娘女仆）均为民间二创形象，与各官方无关 · 仅供同好交流", 26, (255, 255, 255), (30, 26, 46), 4, bold=False)

    def text(frame, local):
        a = min(1.0, max(0.0, (local - 0.5) / 0.4))
        O.paste(frame, title, (S.W - title.shape[1]) / 2, 70, a)
        O.paste(frame, lines, (S.W - lines.shape[1]) / 2, 70 + title.shape[0] + 4, min(1.0, max(0.0, (local - 0.9) / 0.4)))
        O.paste(frame, credit, (S.W - credit.shape[1]) / 2, S.H - credit.shape[0] - 24, min(1.0, max(0.0, (local - 1.3) / 0.4)) * 0.9)
    sc.over(final, t1 - t0 + 1, text)
    return sc


def summon_art():
    """Summoning circle (flat, squashed onto the floor per frame) and the light rising from it.
    -> ring, its size, floor half-axes (rx, ry), pillar."""
    from PIL import ImageDraw, ImageFilter
    # magic circle, drawn flat then squashed onto the floor every frame
    size = 900
    art = Image.new("L", (size, size), 0)
    pen = ImageDraw.Draw(art)
    c = size / 2
    for radius, width in ((430, 7), (400, 3), (300, 4), (150, 3)):
        pen.ellipse([c - radius, c - radius, c + radius, c + radius], outline=255, width=width)
    for turn in (0, math.pi):
        points = [(c + math.cos(turn + math.tau * n / 3 - math.pi / 2) * 300, c + math.sin(turn + math.tau * n / 3 - math.pi / 2) * 300) for n in range(3)]
        pen.polygon(points, outline=255, width=4)
    for n in range(24):
        angle = math.tau * n / 24
        r0, r1 = (404, 426) if n % 2 else (408, 422)
        pen.line([(c + math.cos(angle) * r0, c + math.sin(angle) * r0), (c + math.cos(angle) * r1, c + math.sin(angle) * r1)], fill=255, width=6 if n % 3 == 0 else 3)
    for n in range(6):
        angle = math.tau * n / 6 + math.pi / 6
        x, y = c + math.cos(angle) * 225, c + math.sin(angle) * 225
        pen.ellipse([x - 26, y - 26, x + 26, y + 26], outline=255, width=3)
        pen.ellipse([x - 7, y - 7, x + 7, y + 7], fill=255)
    ring = np.maximum(np.asarray(art, np.float32), np.asarray(art.filter(ImageFilter.GaussianBlur(10)), np.float32) * 1.6).clip(0, 255) / 255.0
    rx, ry = 380, 110

    # light rising from the circle
    ys, xs = np.mgrid[0:640, 0:2 * rx].astype(np.float32)
    pillar = np.clip(1 - np.abs(xs - rx) / rx, 0, 1) ** 1.5 * (ys / 640.0) ** 2
    return ring, size, (rx, ry), pillar


def shadow_figure(k):
    """Official female fighter's standing frames as soft shadows at 1080p scale k.
    -> bodies, halos, (foot x, foot y) inside them."""
    # an out-of-focus figure: the official female fighter's standing frames (fighter_shadow.py), shown as a shadow only
    folder = OUT / "props/teaser_fighter"
    masks = [np.asarray(Image.open(folder / f"f{n:03d}.png"))[..., 3] for n in range(4)]
    ys_, xs_ = np.nonzero(np.maximum.reduce(masks))
    left, right, top, foot = xs_.min() - 30, xs_.max() + 31, ys_.min() - 30, ys_.max() + 1
    feet = np.nonzero(masks[0][foot - 5:foot])[1]
    foot_x = (feet.min() + feet.max()) / 2 - left
    bodies, halos = [], []
    for mask in masks:
        crop = cv2.resize(mask[top:foot + 30, left:right].astype(np.float32) / 255.0, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC).clip(0, 1)
        bodies.append(cv2.GaussianBlur(crop, (0, 0), 2.6))
        halos.append(cv2.GaussianBlur(crop, (0, 0), 24))
    fig_h, fig_w = bodies[0].shape
    fig_x, fig_y = foot_x * k, (foot - top) * k
    return bodies, halos, (fig_x, fig_y)


def glow(frame, image, x, y, amount, color):
    """Add a single-channel light image onto a 1080p frame."""
    h, w = image.shape[:2]
    x, y = int(round(x)), int(round(y))
    x0, y0, x1, y1 = max(0, x), max(0, y), min(S.W, x + w), min(S.H, y + h)
    if x1 <= x0 or y1 <= y0 or amount <= 0:
        return
    part = image[y0 - y:y1 - y, x0 - x:x1 - x, None] * (np.asarray(color, np.float32) * amount)
    frame[y0:y1, x0:x1] = np.clip(frame[y0:y1, x0:x1] + part, 0, 255).astype(np.uint8)


def scene_teaser(t0, t1):
    """Stinger over the noise that ends the track: back in Seria's room, a summoning circle flickers on and someone new arrives."""
    bg = S.Background("seria_room", hide=("gate_new_glow", "objects_front"), freeze=("storage",))
    sc = S.Scene(bg)
    gy = bg.y(300)
    sc.cam(0, x=448, y=gy - 110, zoom=1.5)
    view = sc.view(0)
    k = S.W / view.width
    px, py = (v * k for v in view.project(462, gy + 16, 0))
    span = t1 - t0
    noise0 = BEATS["noise_start"] - t0
    envelope = np.array(BEATS["noise_envelope_50hz"], np.float32)
    envelope = np.clip(envelope / max(1e-6, float(envelope.max())), 0, 1)
    peak = noise0 + float(np.argmax(envelope)) / 50.0
    glow_color = np.array((150, 225, 255), np.float32)

    ring, size, (rx, ry), pillar = summon_art()
    c = size / 2
    bodies, halos, (fig_x, fig_y) = shadow_figure(k)
    fig_h, fig_w = bodies[0].shape
    bubble, tip = O.bubble("这是哪儿？", 56, "say", "left", (60, 110, 150))
    line = O.label("下一位 AI 娘，召唤中……", 42, (215, 240, 255), (16, 22, 40), 6)

    def add(frame, image, x, y, amount, color=glow_color):
        glow(frame, image, x, y, amount, color)

    def fn(frame, local):
        rng = np.random.default_rng(int(local * 24))
        stutter = float(rng.choice([0.25, 0.6, 1.0, 1.0])) if local < peak + 0.2 else 1.0 - 0.12 * float(rng.random())
        index = int((local - noise0) * 50)
        heard = float(envelope[index]) if 0 <= index < len(envelope) else 0.0
        settled = 0.72 * O.ease_in_out((local - (peak - 0.3)) / 0.6)
        power = max(heard, settled) * stutter * min(1.0, max(0.0, (span - 0.25 - local) / 0.5) + 0.0)
        room = 0.20 + 0.16 * power
        frame[:] = (frame * (np.array((0.72, 0.86, 1.15), np.float32) * room)).clip(0, 255).astype(np.uint8)
        angle = local * 40
        matrix = cv2.getRotationMatrix2D((c, c), angle, 1.0)
        turned = cv2.warpAffine(ring, matrix, (size, size), flags=cv2.INTER_LINEAR)
        flat = cv2.resize(turned, (2 * rx, 2 * ry), interpolation=cv2.INTER_AREA)
        add(frame, flat, px - rx, py - ry, 1.25 * power)
        add(frame, pillar, px - rx, py - 640, 0.8 * power)
        shown = O.ease_in_out((local - (peak - 0.75)) / 0.9) * (0.7 + 0.3 * stutter)
        if shown > 0:
            dx = float(rng.integers(-3, 4)) if local < peak + 0.3 else 0.0
            x, y = int(px - fig_x + dx), int(py - fig_y)
            pick = int(local / 0.24) % 4
            add(frame, halos[pick], x, y, 0.5 * shown * power)
            region = frame[y:y + fig_h, x:x + fig_w]
            alpha = bodies[pick][..., None] * (0.94 * shown)
            region[:] = (region * (1 - alpha) + np.array((10, 16, 34), np.float32) * alpha).astype(np.uint8)
        flash = 0.55 * max(0.0, 1 - abs(local - peak) / 0.22)
        if flash > 0:
            frame[:] = (frame * (1 - flash) + 255 * flash).astype(np.uint8)
        said = local - (peak + 0.45)
        if said > 0:
            grow = O.back_out(said / 0.18) if said < 0.18 else 1.0
            image = O.scaled(bubble, max(0.05, grow))
            O.paste(frame, image, px + 36 - tip[0] * grow, py - fig_y + 30 * k - tip[1] * grow, min(1.0, (span - 0.3 - local) / 0.3))
        told = local - (peak + 1.2)
        if told > 0:
            O.paste(frame, line, (S.W - line.shape[1]) / 2, 978, min(1.0, told / 0.4) * min(1.0, max(0.0, (span - 0.3 - local) / 0.3)))
    sc.over(0, span + 1, fn)
    sc.over(0, 0.35, F.fade(0.35, out=False))
    sc.over(span - 0.75, span + 1, F.fade(0.45))
    return sc


# ------------------------------------------------------------------ timeline

def build():
    tl = S.Timeline(60)
    cuts = []

    def add(maker, start, end, *args, wipe=True):
        tl.add(maker(start, end, *args) if not args else maker(*args), start, end)
        if wipe and start > 0:
            cuts.append(start)

    add(scene_seria, 0.0, b(16))
    add(scene_title, b(16), b(20))
    add(scene_town, b(20), b(56))
    lorien = S.Background("lorien_room", bottom=480, hide=("|passive",))

    def montage(items, first, last, title, shift):
        beat = first
        for index, (role, skill_id, option, repeats, seconds, beats) in enumerate(plan(items, last - first)):
            start, end = b(beat), b(beat + beats)
            tl.add(scene_solo(role, skill_id, start, end, index + shift, lorien, option, repeats), start, end)
            if index == 0:
                cuts.append(start)
                tl.over(start + 0.25, start + 1.3, F.centered(title, 110, (255, 255, 255), (30, 26, 46), y=300, duration=1.05))
            else:
                tl.over(start, start + 0.1, F.flash(duration=0.1, strength=0.55))
            print(f"  beat {beat:>3} +{beats} {NAME[role]} {S.skill(role, skill_id, option).name} {seconds:.2f}s", flush=True)
            beat += beats
        assert beat == last, (beat, last)

    montage(MONTAGE, 56, 95, "小技能连发", 0)
    add(scene_arsenal, b(95), b(131), b(95), b(131), lorien)
    tl.over(b(95) + 0.25, b(95) + 1.3, F.centered("Claude 大小姐的军火库", 104, (255, 255, 255), (30, 26, 46), y=300, duration=1.05))
    add(scene_daily, b(131), b(149))
    montage(MONTAGE2, 149, 173, "再来点大的", 5)
    add(scene_boss, b(173), b(209.5))
    stinger = BEATS["noise_start"] - 0.3
    add(scene_ending, b(209.5), stinger)
    add(scene_teaser, stinger, TOTAL, wipe=False)
    for cut in cuts:
        tl.over(cut - 0.25, cut + 0.25, F.wipe(duration=0.5))
    tl.over(stinger - 2.2, stinger, F.fade(2.0))
    return tl


def main():
    mode = sys.argv[1]
    tl = build()
    if mode == "stills":
        (OUT / "stills").mkdir(exist_ok=True)
        for value in sys.argv[2:]:
            t = b(float(value[1:])) if value.startswith("b") else float(value)
            tl.still(t, OUT / "stills" / f"t_{value}.jpg", 0.5)
            print(value, round(t, 2))
    elif mode == "sheet":
        (OUT / "stills").mkdir(exist_ok=True)
        start, end, count = float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4])
        frames = [np.asarray(Image.fromarray(tl.frame(start + (end - start) * n / max(1, count - 1))).resize((640, 360))) for n in range(count)]
        columns = 3
        rows = [np.concatenate(frames[r:r + columns] + [np.zeros_like(frames[0])] * (columns - len(frames[r:r + columns])), 1) for r in range(0, count, columns)]
        Image.fromarray(np.concatenate(rows, 0)).save(OUT / "stills" / f"sheet_{sys.argv[2]}_{sys.argv[3]}.jpg", quality=88)
    elif mode == "part":
        tl.render(sys.argv[4], float(sys.argv[2]), float(sys.argv[3]), every=int(sys.argv[5]) if len(sys.argv) > 5 else 1)
    elif mode == "all":
        workers = int(sys.argv[2]) if len(sys.argv) > 2 else 3
        parts = OUT / "parts"
        parts.mkdir(exist_ok=True)
        frames = int(round(TOTAL * 60))
        edges = [round(frames * n / workers) / 60 for n in range(workers + 1)]
        jobs = [subprocess.Popen([sys.executable, __file__, "part", str(edges[n]), str(edges[n + 1]), str(parts / f"p{n:02d}.mp4")]) for n in range(workers)]
        codes = [job.wait() for job in jobs]
        print("parts", codes)
        if any(codes):
            raise SystemExit("a render worker failed; see log")
        (parts / "list.txt").write_text("".join(f"file 'p{n:02d}.mp4'\n" for n in range(workers)))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(parts / "list.txt"), "-i", str(OUT / "audio/bgm_loop.wav"),
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(OUT / "release_v04.mp4")], check=True)
        print(OUT / "release_v04.mp4")


if __name__ == "__main__":
    main()
