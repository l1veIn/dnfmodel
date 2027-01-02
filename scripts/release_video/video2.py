"""Storyboard of the second short: 「第四位 AI 娘：Gemini」. Cut to output/release_video_v01/audio/beats_gemini.json.
Gemini is drawn from props/gemini and props/gm_* (gemini.py); the other three come from the workbench backend as before.

  video2.py stills <t|bN> [...]     -> output/release_video_v01/stills/g_<t>.jpg
  video2.py sheet <start> <end> <count>
  video2.py part <start> <end> <out.mp4> [every]
  video2.py all [workers]           -> output/release_video_v01/gemini_v01.mp4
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
import video as V

OUT = V.OUT
BEATS = json.loads((OUT / "audio/beats_gemini.json").read_text())
B = BEATS["beats"]
TOTAL = BEATS["duration"]
BEAT = 0.685
RESULT = OUT / "gemini_v01.mp4"
ART = E.ROOT / "output/gemini_extras_v01"
PORTRAIT = E.ROOT / "output/gemini_buff_v01/source_generated.png"

G, D, M, GM = V.G, V.D, V.M, "gemini"
VIOLET = (140, 96, 232)
V.NAME[GM], V.SUB[GM], V.COLOR[GM] = "Gemini", "女格斗家 · Gemini", VIOLET
hero, pose, Mob, fx = V.hero, V.pose, V.Mob, V.fx


def b(index):
    low = int(math.floor(index))
    if low >= len(B) - 1:
        return B[-1] + (index - (len(B) - 1)) * BEAT
    return B[low] + (B[low + 1] - B[low]) * (index - low)


def gp(name, loop=None, first=0, last=None, delay=None):
    """Gemini body action from props/gemini."""
    return S.prop(GM, name, loop, delay, first, last)


def gemini(scene, x, y, facing=1, idle="stay"):
    actor = S.Actor(gp(idle), x=x, y=y, facing=facing, name="Gemini")
    actor.role, actor.walk_clip, actor.color = GM, gp("move"), VIOLET
    return scene.add(actor)


def rush(actor, t0, t1, x, y=None, clip=None):
    """Run to x and stop."""
    x0 = actor.pos.at(t0)[0]
    if x != x0:
        actor.face(t0, 1 if x > x0 else -1)
    actor.play(t0, clip or (gp("dash") if actor.role == GM else S.act(actor.role, "dash")))
    actor.move(t0, t1, x=x, y=y)
    actor.play(t1, actor.idle)


def mode(scene, t, text, sub, hold=2.6):
    scene.over(t, t + hold, F.skill_caption(text, sub, VIOLET, hold))


def dim(scene, t0, t1, amount=0.55, ramp=0.3):
    """Darken the map behind the actors so additive skill light keeps its colour."""
    def fn(canvas, local, view):
        level = min(1.0, local / ramp, (t1 - t0 - local) / ramp)
        canvas *= 1 - amount * max(0.0, level)
    scene.back_fx.append((t0, t1, fn))


# ------------------------------------------------------------------ scenes

def scene_arrival(t0, t1):
    """Picks up the teaser: the circle in Seria's room, the shadow turns out to be Gemini."""
    bg = S.Background("seria_room", hide=("gate_new_glow", "objects_front"), freeze=("storage",))
    sc = S.Scene(bg)
    T = lambda beat: b(beat) - t0
    gy = bg.y(300)
    sc.cam(0, x=448, y=gy - 110, zoom=1.5)
    seria = next((o for o in bg.sorted + bg.back if "seria" in (o.spec.get("ani") or "").lower()), None)
    anchor = sc.add(S.Actor(S.SpriteClip([(None, 100, "normal")]), x=seria.px if seria else 445, y=(seria.py if seria else 310), shadow=False))
    anchor.color = (200, 90, 130)
    gx, gyy = 500, gy + 16
    cat = gemini(sc, gx, gyy, 1, "rest")
    reveal = T(2)
    cat.show(-1, False); cat.show(reveal)

    view = sc.view(0)
    k = S.W / view.width
    px, py = (v * k for v in view.project(gx, gyy, 0))
    ring, size, (rx, ry), pillar = V.summon_art()
    bodies, halos, (fig_x, fig_y) = V.shadow_figure(k)
    fig_h, fig_w = bodies[0].shape
    light = (150, 225, 255)
    dark = np.array((0.72, 0.86, 1.15), np.float32) * 0.36

    def summon(frame, local):
        rng = np.random.default_rng(int(local * 24))
        after = local - reveal
        power = (1.0 - 0.12 * float(rng.random())) if after < 0 else max(0.0, 1 - after / 1.6)
        lit = 0.0 if after < 0 else O.ease_out(after / 0.7)
        if lit < 0.999:
            frame[:] = (frame * (dark * (1 - lit) + lit)).clip(0, 255).astype(np.uint8)
        if power > 0:
            matrix = cv2.getRotationMatrix2D((size / 2, size / 2), local * 40, 1.0)
            flat = cv2.resize(cv2.warpAffine(ring, matrix, (size, size), flags=cv2.INTER_LINEAR), (2 * rx, 2 * ry), interpolation=cv2.INTER_AREA)
            V.glow(frame, flat, px - rx, py - ry, 1.25 * power, light)
            V.glow(frame, pillar, px - rx, py - 640, 0.8 * power, light)
        if after < 0:
            x, y = int(px - fig_x), int(py - fig_y)
            pick = int(local / 0.24) % 4
            V.glow(frame, halos[pick], x, y, 0.5, light)
            region = frame[y:y + fig_h, x:x + fig_w]
            alpha = bodies[pick][..., None] * 0.94
            region[:] = (region * (1 - alpha) + np.array((10, 16, 34), np.float32) * alpha).astype(np.uint8)
        flash = 0.95 * max(0.0, 1 - abs(after) / 0.3) if after < 0 else 0.95 * max(0.0, 1 - after / 0.45)
        if flash > 0:
            frame[:] = (frame * (1 - flash) + 255 * flash).astype(np.uint8)
    sc.over(0, reveal + 1.7, summon)
    sc.over(0.2, reveal - 0.2, F.corner_tag("上回说到……", x=60, y=50, size=36))
    sc.over(reveal + 0.5, T(7), F.corner_tag("阿拉德大陆 · 赛丽亚的房间", x=60, y=50, size=36))
    for n in range(5):
        V.spark(sc, reveal + 0.05 + n * 0.07, gx - 40 + n * 20, gyy - 30 - (n * 37) % 70, 1.2, (200, 170, 255))

    sc.say(cat, T(2.7), "这是哪儿？(⊙_⊙)", hold=1.5)
    sc.say(anchor, T(5.1), "又、又来一位冒险家？！\nΣ(°Д°;)", hold=1.6, dz=150)

    dragon, claude, whale = hero(sc, D, 60, gy + 6), hero(sc, G, 40, gy - 8), hero(sc, M, 20, gy + 28)
    rush(dragon, T(7.4), T(8.5), 392)
    cat.face(T(8.2), -1)
    cat.hop(T(8.5), 0.22, 12)
    sc.say(dragon, T(8.6), "新人？先打一架！\n(｀・ω・´)", hold=1.35, kind="shout")
    claude.walk(T(7.6), T(10.4), 322)
    sc.say(claude, T(10.8), "欢迎来到阿拉德。(＾▽＾)", hold=1.35)
    whale.walk(T(7.8), T(12.6), 252)
    sc.say(whale, T(13.0), "有带吃的吗……(¯﹃¯)", hold=1.35, kind="think")
    t = T(15.2)
    cat.play(t, gp("buff", loop=False), then="idle")
    cat.hop(t + 0.1, 0.3, 16)
    sc.say(cat, t, "本喵是 Gemini！\n什么都会的多模态喵 (=^･ω･^=)", hold=2.1)
    sc.say(dragon, T(18.5), "证明一下！(¬_¬)", hold=1.0, kind="shout")
    sc.over(0, 0.5, F.fade(0.5, out=False))
    return sc


def scene_title(t0, t1):
    sc = S.Scene(None, (238, 232, 252))
    backdrop = O.halftone(S.W, S.H, (186, 160, 250))
    order = [("striker", -170, 0.0), ("nenmaster", 290, 0.08), ("streetfighter", 750, 0.16), ("grappler", 1200, 0.24)]
    arts = [(O.scaled(O.load_rgba(ART / f"keyart_{name}.png"), 1.3), x, delay) for name, x, delay in order]
    title = O.label("第四位 AI 娘：Gemini", 150, (255, 255, 255), (36, 24, 74), 14)
    sub = O.ribbon("DNF 小剧场 · 女格斗家整体替换补丁 (=^･ω･^=)", 48, (36, 24, 74), (236, 220, 255), 30)

    def fn(frame, local):
        frame[:] = backdrop[..., :3]
        for art, x, delay in arts:
            p = O.back_out((local - delay) / 0.3) if local > delay else 0.0
            O.paste(frame, art, x, 30 + (1 - p) * 900 - local * 6, min(1.0, p * 2))
        grow = O.back_out((local - 0.35) / 0.25) if local > 0.35 else 0.0
        if grow > 0:
            image = O.scaled(title, max(0.05, grow))
            O.paste(frame, image, (S.W - image.shape[1]) / 2, 790 - image.shape[0] / 2)
        if local > 0.6:
            O.paste(frame, sub, (S.W - sub.shape[1]) / 2 + (1 - O.ease_out((local - 0.6) / 0.2)) * 300, 930, min(1.0, (local - 0.6) / 0.15))
    sc.over(0, t1 - t0 + 1, fn)
    return sc


def scene_modes(t0, t1, first):
    """Lorien: the four fighter schools as Gemini's 'modalities', the trio watching."""
    bg = S.Background("lorien_room", bottom=480, hide=("|passive",))
    sc = S.Scene(bg)
    R = lambda r: b(first + r) - t0
    gy = bg.y(272)
    home = 500
    sc.cam(0, x=640, y=gy - 104, zoom=1.5)
    cat = gemini(sc, home, gy)
    claude, dragon, whale = hero(sc, G, 346, gy + 2), hero(sc, D, 398, gy + 34), hero(sc, M, 408, gy - 30)
    whale.play(0, pose(M, "sit"), then=None)

    def wave(when, arrive, specs):
        mobs = []
        for kind, x, dy, scale in specs:
            mob = Mob(sc, kind, x + 330, gy + dy, -1, scale)
            mob.actor.show(-1, False); mob.actor.show(when)
            mob.actor.walk(when, arrive, x, face=False)
            mobs.append(mob)
        return mobs

    def back(t, duration=0.45):
        rush(cat, t, t + duration, home)
        cat.face(t + duration, 1)

    # ---- 1 striker: fists and feet
    mode(sc, R(0.4), "模态一 · 散打", "拳脚连击")
    g1, g2 = wave(R(0), R(2), [("goblin", 610, -4, 1.0), ("goblin", 668, 12, 1.0)])
    rush(cat, R(1.6), R(2.15), 566)
    t = R(2.2)
    cat.chain(t, [gp("attack1", loop=False), gp("attack2", loop=False), gp("attack3", loop=False), gp("groundkickkick", loop=False)], then=None)
    g1.hit(t + 0.12, 5); g1.hit(t + 0.62, 6); g1.hit(t + 1.1, 12, lift=14); g2.hit(t + 1.16, 12, lift=10)
    cat.move(t + 0.9, t + 1.2, x=584, ease="out")
    g1.launch(t + 1.66, 300, 210); sc.shake(t + 1.66, 0.2, 5)
    t += 2.04
    cat.move(t, t + 0.2, x=610, ease="out")
    cat.play(t, gp("crashlowkick", loop=False), then=None)
    g2.hit(t + 0.32, 8)
    t += 0.74
    cat.play(t, gp("risingupper", loop=False, last=4, delay=110), then="idle")
    cat.hop(t + 0.05, 0.5, 64, 26)
    g2.launch(t + 0.12, 220, 300); sc.shake(t + 0.12, 0.25, 7)
    sc.say(dragon, R(7.4), "拳脚还行嘛。(｀・ω・´)", hold=1.4)
    back(R(8.6))

    # ---- 2 nen master: violet nen shots
    mode(sc, R(11), "模态二 · 气功", "念气波 · 特效换成了 Gemini 紫")
    mobs = wave(R(10.2), R(12.6), [("goblin", 700, -10, 1.0), ("lugaru", 770, 10, 1.0), ("goblin", 838, -2, 1.0)])

    def shot(t, mob, big=False):
        cat.play(t, gp("shoot", loop=False, delay=90 if not big else 150), then="idle")
        fx(sc, t, S.prop("gm_energyball", "shoot", loop=False), home, gy + 1)
        mx = mob.actor.pos.at(t)[0]
        fly = 0.26 if not big else 0.5
        name = "energyballcharge" if big else "energyball"
        ball = fx(sc, t + 0.08, S.prop("gm_po", name, loop=not big), home + 70, gy + 2, 62, 1, 1.0, hold=fly)
        ball.move(t + 0.08, t + 0.08 + fly, x=mx + (160 if big else -10))
        return t + 0.08 + fly

    dim(sc, R(12.6), R(17.3))
    for n, beat in enumerate((13, 14)):
        land = shot(R(beat), mobs[n])
        mx = mobs[n].actor.pos.at(land)[0]
        fx(sc, land, S.prop("gm_po", "energyballexp", loop=False), mx - 6, gy + 3, 62)
        mobs[n].launch(land, 200 + n * 40, 150)
    t = R(15)
    cat.play(t, gp("charge", loop=True))
    fx(sc, t, S.prop("gm_energyball", "charge", loop=True), home, gy + 1, hold=R(16) - t)
    fx(sc, t, S.prop("gm_energyball", "cast", loop=True), home, gy + 1, hold=R(16) - t)
    land = shot(R(16), mobs[2], big=True)
    fx(sc, R(16), S.prop("gm_energyball", "fullcharge", loop=False), home, gy + 1)
    mobs[2].launch(R(16) + 0.36, 320, 220); sc.shake(R(16) + 0.36, 0.3, 9)
    sc.say(claude, R(17.6), "念气弹是紫色的？(・_・;)", hold=1.4)
    cat.face(R(19.4), -1)
    sc.say(cat, R(19.8), "品牌一致性很重要喵 (≧▽≦)", hold=1.5)
    sc.say(claude, R(22.2), "……这话好耳熟。(ー_ー)", hold=1.2, kind="think")
    cat.face(R(23.6), 1)

    # ---- 3 brawler: poison mist
    mode(sc, R(24), "模态三 · 街霸", "毒雾 · 引爆")
    mobs = wave(R(23), R(25.6), [("lugaru", 700, -8, 1.0), ("goblin", 748, 14, 1.0)])
    t = R(26)
    dim(sc, R(25.8), R(30.2), 0.45)
    cat.play(t, gp("poisonmist", loop=False, last=4), then="idle")
    cat.hop(t, 0.36, 26)
    cloud_x = 716
    fx(sc, t + 0.3, S.prop("gm_po_poisonmist", "bigsmokebottom", loop=False), cloud_x, gy + 16)
    fx(sc, t + 0.95, S.prop("gm_po_poisonmist", "bigsmokebottom", loop=True, first=4), cloud_x, gy + 16, hold=R(29) - t - 0.95)
    for n, mob in enumerate(mobs):
        mob.hit(t + 0.8 + n * 0.2, 0, sparks=False); mob.hit(t + 1.5 + n * 0.15, 0, sparks=False)
    sc.say(mobs[0].actor, t + 0.9, "咳咳？！(＞﹏＜)", hold=1.1, dz=80)
    t = R(29)
    cat.play(t, gp("poisonmistexplosion", loop=False), then="idle")
    fx(sc, t + 0.12, S.prop("gm_po_poisonmist", "explosion", loop=False), cloud_x, gy + 18, 52, 1, 1.25)
    for n, mob in enumerate(mobs):
        mob.launch(t + 0.2 + n * 0.04, 260 + n * 70, 230 - n * 40)
    sc.shake(t + 0.2, 0.35, 11)
    sc.say(claude, R(30.2), "下毒……这合规吗？(；´Д｀)", hold=1.4)
    cat.face(R(32), -1)
    sc.say(cat, R(32.4), "这叫红队测试喵 (¬_¬)", hold=1.4)
    cat.face(R(35.4), 1)

    # ---- 4 grappler: suplex
    mode(sc, R(35.4), "模态四 · 柔道", "背摔")
    tau = Mob(sc, "taumini", 640 + 330, gy - 3, -1, 1.0)
    tau.actor.show(-1, False); tau.actor.show(R(34.6))
    tau.actor.walk(R(34.6), R(37), 650, face=False)
    sc.say(tau.actor, R(37.1), "哞？(°o°)", hold=0.9, dz=96)
    rush(cat, R(37.6), R(38.2), 612)
    t = R(38.25)
    cat.play(t, gp("trysuplex", loop=False, delay=220), then=None)
    t += 0.22
    cat.play(t, gp("suplex", loop=False), then=None)
    a = tau.actor
    a.play(t + 0.28, S.prop("taumini", "down", loop=False, delay=120), then=None)
    a.pos.set(t + 0.28, (650, gy - 3, 0)); a.pos.set(t + 0.4, (606, gy - 3, 84), "out"); a.pos.set(t + 0.54, (548, gy - 3, 0), "in")
    a.flash(t + 0.54)
    V.spark(sc, t + 0.54, 548, gy - 10, 1.8, (220, 190, 255))
    fx(sc, t + 0.54, S.prop("gm_po", "suplexsub", loop=False), 548, gy + 4)
    sc.shake(t + 0.54, 0.4, 14)
    dragon.hop(t + 0.56, 0.3, 20); claude.hop(t + 0.6, 0.3, 14)
    a.fade(t + 1.5, t + 1.9, 1.0, 0.0); a.show(t + 1.9, False)
    cat.play(t + 1.25, cat.idle)
    sc.say(dragon, R(40.2), "那么大只也摔？！(＃°Д°)", hold=1.3, kind="shout")
    back(R(42))
    cat.face(R(42.5), -1)
    t = R(43)
    cat.play(t, gp("buff", loop=False), then="idle")
    sc.say(cat, t, "拳、气、毒、摔，\n四种模态全都会喵 ヾ(≧▽≦*)o", hold=2.0)
    whale.hop(R(46.3), 0.25, 10)
    sc.say(whale, R(46.3), "……好吵。(。-ω-)zzz", hold=1.3, kind="think", dz=80)
    sc.cam(R(47), x=640, zoom=1.5); sc.cam(R(48.6), x=520, zoom=2.0)
    sc.say(cat, R(48.2), "嗯？有鱼的味道…… (ΦωΦ)", hold=1.25)
    return sc


def scene_fish(t0, t1, first):
    """Hendon Myre gate: the cat finds out one of her new friends is a very large fish."""
    bg = S.Background("hendon_gate")
    sc = S.Scene(bg)
    Q = lambda q: b(first + q) - t0
    gy = bg.y(250)
    sc.cam(0, x=430, y=gy - 105, zoom=1.5)
    claude, dragon = hero(sc, G, 236, gy - 10), hero(sc, D, 312, gy + 12)
    cat, whale = gemini(sc, 420, gy + 2), hero(sc, M, 540, gy + 4, -1)
    sc.over(0.2, Q(4), F.corner_tag("赫顿玛尔", x=60, y=50, size=36))
    sc.say(cat, Q(0.4), "好大一条鱼喵！！(=ΦωΦ=)", hold=1.3, kind="shout")
    whale.hop(Q(0.5), 0.25, 14)
    sc.say(whale, Q(2.5), "我是鲸鱼！哺乳动物！\n(；′⌒`)", hold=1.35)
    sc.say(cat, Q(4.6), "开饭喵！o(≧口≦)o", hold=0.9, kind="shout")
    # chase right, then back left past the other two
    rush(whale, Q(5.6), Q(8.2), 960)
    rush(cat, Q(5.9), Q(8.4), 880)
    sc.cam(Q(5.6), x=430); sc.cam(Q(8.2), x=790)
    sc.say(whale, Q(6.0), "不要过来啊啊啊\nε=ε=┌(;>д<)┘", hold=1.4)
    whale.hop(Q(8.2), 0.22, 18)
    rush(whale, Q(8.5), Q(11.6), 150, gy - 2)
    cat.play(Q(8.4), gp("stay")); cat.hop(Q(8.4), 0.2, 8)
    rush(cat, Q(9.0), Q(11.8), 420)
    sc.cam(Q(8.6), x=790); sc.cam(Q(11.6), x=430)
    sc.say(cat, Q(9.3), "别跑喵～ (ﾉ>ω<)ﾉ", hold=1.2)
    whale.face(Q(11.7), 1)
    sc.say(claude, Q(12.0), "严谨地说，鲸鱼确实不是鱼。\n(ー_ー)", hold=1.5)
    sc.say(dragon, Q(14.3), "现在是科普的时候吗！\n(╯°□°)╯", hold=1.25, kind="shout")
    # Claude settles it with a skewer
    claude.face(Q(16.2), 1)
    claude.play(Q(16.3), S.act(G, "buff", loop=False))
    sc.say(claude, Q(16.4), "请用这个代替：烤鱼串。(＾▽＾)", hold=1.5)
    cat.hop(Q(18.7), 0.22, 18); cat.hop(Q(18.7) + 0.26, 0.22, 18)
    sc.say(cat, Q(18.7), "喵！！！╰(*°▽°*)╯", hold=1.0, kind="shout")
    cat.play(Q(20.2), gp("sit", loop=False), then=None)
    sc.cam(Q(20), x=430, zoom=1.5); sc.cam(Q(22), x=330, zoom=1.9)
    sc.say(cat, Q(20.4), "决定了，本喵住下了喵 (˘ω˘)", hold=1.4)
    sc.say(whale, Q(22.6), "……烤鱼也是鱼啊。(T_T)", hold=1.3, kind="think")
    return sc


def scene_ending(t0, t1):
    sc = S.Scene(None, (238, 232, 252))
    paper = O.halftone(S.W, S.H, (206, 188, 252), 26)
    art = O.load_rgba(PORTRAIT)
    art = O.scaled(art, 1120 / art.shape[0])
    lines = O.speed_lines(S.W, S.H, 7, (255, 255, 255), 60, 0.55)
    name = O.label("第四位 AI 娘", 84, (255, 236, 180), (36, 24, 74), 9)
    title = O.label("Gemini 参上！", 150, (255, 255, 255), (36, 24, 74), 15)
    kao = O.label("(=^･ω･^=)", 92, (255, 255, 255), (36, 24, 74), 9)
    info = O.label("女格斗家 → Gemini 猫娘 · 整体替换补丁\n补丁内容与下载见简介", 46, (255, 255, 255), (36, 24, 74), 7, spacing=14)
    team = O.ribbon("Claude 大小姐 / GPT 龙娘 / 大肥鱼 见上一期", 40, (36, 24, 74), (236, 220, 255), 26)
    credit = O.label("Gemini 猫娘为民间二创形象，与官方无关 · 仅供同好交流 · 小剧场为素材合成演出，非实机录像", 26, (255, 255, 255), (36, 24, 74), 4, bold=False)

    def fn(frame, local):
        frame[:] = paper[..., :3]
        O.paste(frame, lines, 0, 0, 0.35)
        slide = O.back_out(min(1.0, local / 0.4), 1.1)
        O.paste(frame, art, 60 - (1 - slide) * 800, -20 - local * 5, min(1.0, local / 0.2))
        x = min(860, S.W - 40 - title.shape[1])
        for n, (image, y) in enumerate(((name, 120), (title, 210), (kao, 430), (info, 590), (team, 770))):
            p = O.back_out(min(1.0, max(0.0, local - 0.25 - n * 0.14) / 0.25))
            if p > 0:
                O.paste(frame, image, x + (1 - p) * 600, y, min(1.0, p * 1.5))
        O.paste(frame, credit, (S.W - credit.shape[1]) / 2, S.H - credit.shape[0] - 22, min(1.0, max(0.0, (local - 1.3) / 0.4)) * 0.92)
    sc.over(0, t1 - t0 + 1, fn)
    return sc


# ------------------------------------------------------------------ timeline

def build():
    tl = S.Timeline(60)
    cuts = [b(20), b(24), b(74), b(98)]
    tl.add(scene_arrival(0.0, b(20)), 0.0, b(20))
    tl.add(scene_title(b(20), b(24)), b(20), b(24))
    tl.add(scene_modes(b(24), b(74), 24), b(24), b(74))
    tl.add(scene_fish(b(74), b(98), 74), b(74), b(98))
    tl.add(scene_ending(b(98), TOTAL), b(98), TOTAL)
    for cut in cuts:
        tl.over(cut - 0.25, cut + 0.25, F.wipe(color=(240, 232, 255), duration=0.5, accent=(60, 40, 120)))
    fade = BEATS["fade_start"]
    tl.over(fade + 0.3, TOTAL + 1, F.fade(TOTAL - fade - 0.6))
    return tl


def main():
    mode_name = sys.argv[1]
    tl = build()
    stills = OUT / "stills"
    stills.mkdir(exist_ok=True)
    if mode_name == "stills":
        for value in sys.argv[2:]:
            t = b(float(value[1:])) if value.startswith("b") else float(value)
            tl.still(t, stills / f"g_{value}.jpg", 0.5)
            print(value, round(t, 2))
    elif mode_name == "sheet":
        start, end, count = float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4])
        frames = [np.asarray(Image.fromarray(tl.frame(start + (end - start) * n / max(1, count - 1))).resize((640, 360))) for n in range(count)]
        columns = 3
        rows = [np.concatenate(frames[r:r + columns] + [np.zeros_like(frames[0])] * (columns - len(frames[r:r + columns])), 1) for r in range(0, count, columns)]
        Image.fromarray(np.concatenate(rows, 0)).save(stills / f"gsheet_{sys.argv[2]}_{sys.argv[3]}.jpg", quality=88)
    elif mode_name == "part":
        tl.render(sys.argv[4], float(sys.argv[2]), float(sys.argv[3]), every=int(sys.argv[5]) if len(sys.argv) > 5 else 1)
    elif mode_name == "all":
        workers = int(sys.argv[2]) if len(sys.argv) > 2 else 3
        parts = OUT / "parts_gemini"
        parts.mkdir(exist_ok=True)
        frames = int(round(TOTAL * 60))
        edges = [round(frames * n / workers) / 60 for n in range(workers + 1)]
        jobs = [subprocess.Popen([sys.executable, __file__, "part", str(edges[n]), str(edges[n + 1]), str(parts / f"p{n:02d}.mp4")]) for n in range(workers)]
        codes = [job.wait() for job in jobs]
        print("parts", codes)
        if any(codes):
            raise SystemExit("a render worker failed; see log")
        (parts / "list.txt").write_text("".join(f"file 'p{n:02d}.mp4'\n" for n in range(workers)))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(parts / "list.txt"), "-i", str(OUT / "audio/bgm_gemini.wav"),
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(RESULT)], check=True)
        print(RESULT)


if __name__ == "__main__":
    main()
