"""Build one offline control clip from installed default layers, in the 500 + 100 margin coordinate system.

Based on the MIT DNF 新工艺工具包 by l1veIn (2026). All role-specific masks are evaluated on the user's
sprites, never a project pickle, a downloaded hook or an embedded game image. No model runtime.
"""
from __future__ import annotations

import av
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as nd

from dnf_resources import ImgArchive, read_npk

from .common import UserError

Y, X = np.ogrid[:700, :700]
UNIT = np.ones((3, 3))
LUMA = [.30, .59, .11]


def solid(mask):
    """Remove thin motion-blur streaks drawn into some source frames, keeping limbs and their edges."""
    core = nd.binary_opening(mask, structure=UNIT, iterations=2)
    labels, count = nd.label(core, structure=UNIT)
    if not count:
        return mask
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    near = nd.binary_dilation(labels == sizes.argmax(), iterations=12)
    keep = np.isin(labels, np.unique(labels[near & (labels > 0)])) & (sizes[labels] >= 24)
    return nd.binary_dilation(keep, iterations=3) & mask


def bounds(mask):
    y, x = np.where(mask)
    if not len(x):
        raise UserError("有姿势的原版轮廓为空，需重新核对图层和帧号。")
    return int(x.min()), int(y.min()), int(x.max()) + 1, int(y.max()) + 1


def _archives(job, packs):
    """Read just the default layers of the requested class. Never scan installed patches."""
    p = f"sprite_character_{job['class']}_{job['equipment']}_avatar_"
    prefix = f"sprite/character/{job['class']}/{job['equipment']}/avatar/"
    entries, data = {}, {}
    for name in job["叠层顺序"]:
        pack = packs / (p + name.split("/")[0] + ".NPK")
        if pack not in entries:
            entries[pack] = {row["path"]: row for row in read_npk(pack)}
        rec = entries[pack][prefix + name + ".img"]
        with pack.open("rb") as stream:
            stream.seek(rec["offset"])
            data[name] = ImgArchive(stream.read(rec["length"]))
    count = data[job["素体"]].count
    if count != job["帧数"]:
        raise UserError(f"原版素体 {count} 格，离线动作表 {job['帧数']} 格。骨架发生变化，需复核后再生成。")
    return data


def _layer(archive, i):
    f = archive.resolve(i)
    world = Image.new("RGBA", (700, 700))
    if f["width"] > 1 and f["height"] > 1:
        world.alpha_composite(archive.image(i).convert("RGBA"), (100 + f["x"], 100 + f["y"]))
    return world


def _composite(job, layers, role, i):
    # Some long braids overlap the arms. Only on the mannequin, remove the hair beyond the face.
    short = role in ("女格斗家", "帝国骑士")
    full = Image.new("RGBA", (700, 700))
    neat = full.copy() if short else None
    owner = np.full((700, 700), -1, np.int8)
    keep = np.zeros_like(owner, bool)
    for k, (name, layer) in enumerate(layers.items()):
        image = _layer(layer, i)
        a = np.asarray(image)[..., 3]
        owner[a > 127] = k
        if not name.startswith("coat/"):
            keep |= a > 0
        full.alpha_composite(image)
        if short:
            if name.startswith("hair/"):
                x, y = job["头心"][str(i)]
                alpha = np.where((X - x)**2 + (Y - y)**2 <= 17**2, a, 0).astype(np.uint8)
                image.putalpha(Image.fromarray(alpha))
            neat.alpha_composite(image)
    original = np.array(full)
    original[~(solid(original[..., 3] > 0) | keep)] = 0
    pose = np.array(neat) if short else original.copy()
    pose[original[..., 3] == 0] = 0
    return original, pose, owner


def _poly(polygons):
    canvas = Image.new("L", (700, 700))
    draw = ImageDraw.Draw(canvas)
    for polygon in polygons:
        draw.polygon([(x + 100, y + 100) for x, y in polygon], fill=1)
    return np.asarray(canvas) > 0


def _large(mask, size):
    labels, _ = nd.label(mask)
    return mask & (np.bincount(labels.ravel())[labels] >= size)


def _distance(points, x, y):
    # Distances only where the sprite has ink, rather than millions of blank canvas pixels.
    d = np.full(x.shape, np.inf)
    for (a, b), (c, e) in zip(points, points[1:]):
        u, v = c - a, e - b
        t = np.clip(((x - a)*u + (y - b)*v) / (u*u + v*v + 1e-6), 0, 1)
        d = np.minimum(d, np.hypot(x - a - t*u, y - b - t*v))
    return d


def _far(job, role, i, skin):
    """Polygons, shaded model or foreground-restricted limb polylines. Do not guess a missing mark."""
    gun = role == "男神枪手"
    mage = role == "女法师"
    if role == "女枪手" and 119 <= i <= 136:
        i = 119 + (i - 119) % 6
    a = skin(i)
    m = a[..., 3] > 0
    key = str(i)
    if "FAR" in job:
        marked = _poly(job["FAR"][key]) & m
        rest = m & ~marked
        return marked | (rest & ~_large(rest, 45))
    if role == "女鬼剑":
        lum = a[..., :3] @ LUMA
        mean = nd.uniform_filter(np.where(m, lum, 0.), 3) / np.maximum(nd.uniform_filter(m * 1., 3), .01)
        dark = _large(nd.binary_opening(m & (mean < 172), UNIT) & m, 45)
        v = np.clip(lum / 235., .2, 1.)
        _, top, _, bottom = bounds(m)
        dark[:int(top + (bottom - 1 - top) * .22)] = False
        return dark & (np.floor(v * 235) - np.floor(v * 70) > 60)
    if gun and 79 <= i <= 86:
        return _far(job, role, i - 24, skin) & m & (Y >= 410)
    yy, xx = np.where(m)
    far = np.zeros_like(m)
    if gun and key in job["RUN"]:
        f, n = (_distance(p, xx, yy) for p in job["RUN"][key])
        far[yy, xx] = (f <= 6.5) & (f < n) & (n > 3.4) & (yy >= 408)
        return _large(far, 12)
    if mage and 18 <= i <= 21:
        l, t, r, b = bounds(skin(18)[..., 3] > 0)
        x0 = (l + r) / 2 - 45
        y0 = (t + b) / 2 - 61 + int(yy.max()) + 1 - b
        f = _distance([(38, 61), (38, 75), (34, 85), (39, 95)], xx - x0, yy - y0)
        n = _distance([(40, 47.5), (35, 62.5), (26, 80), (19, 92.5), (19, 98)], xx - x0, yy - y0)
        far[yy, xx] = (f < n) & (f <= 6) & (yy >= y0 + 58)
        return far
    lines = job["ZL" if gun else "KL"][key]
    left, top, right, bottom = bounds(m)
    center = (left + right) // 2
    arm, leg = (5., 7.5) if role == "女枪手" else (6., 8.5)
    radii = dict(n=3., N=2.2, T=3.6)
    if gun or mage:  # early annotations were measured on enlarged contact sheets
        arm = leg = 6.5
        radii = dict(n=3.6, N=2.6, T=4.2 if gun else 3.6)
        if gun:
            k, dx, dy = 3040/2576/5, center - 38 - (i - 55)*76, bottom + 5 - 143
        else:
            k, dx, dy = 1/6, center - 42 - i % 5 * 84, bottom + 5 - 100 - i // 5 * 100
    else:
        k, dx, dy = 1., 100, 100
    d = {name: _distance([(x*k + dx, y*k + dy) for x, y in points], xx, yy) for name, points in lines.items()}
    for name, radius in (("F", arm), ("f", leg)):
        if name not in d:
            continue
        use = d[name] <= radius
        for near in radii.keys() & d.keys():
            use &= (d[name] < d[near]) & (d[near] > radii[near])
        if gun or mage:
            use &= (yy >= top + 17) | ((d["F"] < 4) if mage and "F" in d else False)
        else:
            x, y = job["头心"][key]
            use &= (xx - x)**2 + (yy - y)**2 > 121
        far[yy[use], xx[use]] = True
    return _large(far, 12)


def _tails(job, key, owner, original, mask):
    """Only the marked outer-coat components, leaving the brown belt alone."""
    c = original[..., :3].astype(int)
    coat = np.isin(owner, [2, 7, 9])
    coat &= ((c[..., 0] - c[..., 1] > 22) & (c[..., 2] >= c[..., 1] - 4)) | (c.min(-1) > 150)
    labels, count = nd.label(nd.binary_opening(coat, np.ones((2, 2))))
    sizes = np.bincount(labels.ravel())
    order = sorted((j for j in range(1, count + 1) if sizes[j] >= 14), key=lambda j: -sizes[j])
    selected = np.isin(labels, [order[j] for j in job["TB"].get(key, [0]) if j < len(order)])
    if int(key) in job["CLIP"]:
        return selected & ~nd.binary_dilation(mask)
    return nd.binary_dilation(selected) & (original[..., 3] > 0)


def _kick(pose, i, leg, bare):
    # Female gunner, three smeared kicking legs. Restore the motion guide only.
    x, y = X - 100, Y - 100
    if i == 109:
        cut = ((x >= 306) & (y >= 241)) | (x >= 318)
    elif i == 113:
        cut = ((y <= 233) & (x >= 212)) | ((y <= 242) & (x >= 246))
    elif i == 114:
        cut = ((y <= 226) & (x <= 231) | (y <= 229) & (x <= 218) | (y <= 232) & (x <= 207))
        cut &= ~((x > 207) & (x <= 216) & (y >= 228))
    else:
        raise UserError(f"女枪手 #{i} 缺少起脚参考。")
    pose[cut] = 0
    points, radii = leg
    best = np.full((700, 700), np.inf)
    length, side = np.zeros_like(best), np.zeros_like(best)
    acc = 0
    for ((a, b), (c, d)), (r, s) in zip(zip(points, points[1:]), zip(radii, radii[1:])):
        dx, dy = c - a, d - b
        span = np.hypot(dx, dy)
        t = np.clip(((x-a)*dx + (y-b)*dy) / span**2, 0, 1)
        distance = np.hypot(x-a-t*dx, y-b-t*dy) - (r + (s-r)*t)
        use = distance < best
        best[use], length[use] = distance[use], (acc + t*span)[use]
        side[use] = ((x-a)*dy - (y-b)*dx)[use] / span
        foot = acc
        acc += span
    mask = (best <= 0) & ((pose[..., 3] == 0) | (length > 14))
    edge = mask & (best > -1.1) & ~(nd.binary_dilation(pose[..., 3] > 0) & (length < 16))
    pose[mask] = [245, 196, 168, 255]
    pose[mask & (side * (-1 if i == 109 else 1) > 1.5)] = [208, 140, 132, 255]
    if not bare:
        pose[mask & (length > foot - 21)] = [225, 222, 240, 255]
        pose[mask & (length > foot - 23) & (length <= foot - 19)] = [176, 92, 28, 255]
        pose[mask & (length > foot - 6) & (length <= foot - 3)] = [30, 130, 60, 255]
        pose[mask & (length > foot + 4)] = [70, 60, 80, 255]
    pose[edge] = [110, 52, 48, 255] if bare else [72, 48, 60, 255]


def _arm(pose, i, arm):
    (x, y), (u, v) = arm
    size = np.hypot(u-x, v-y)
    t = ((X-x)*(u-x) + (Y-y)*(v-y)) / size**2
    d = np.abs((X-x)*(v-y) - (Y-y)*(u-x)) / size
    limit = {99: .25, 177: .35, 65: .30, 114: .05}.get(i, .12)
    pose[(t > limit) & (t < 1.6) & (d < 17) & ~((t < .3) & (d > 9))] = 0
    if i in (168, 170, 172):
        pose[(t > .17) & (t < 1.6) & (d < 24) & (X > 373) & (Y < 452)] = 0
    r = 4.2 - 1.4 * np.clip(t, 0, 1)
    mask = (d <= r) & (t >= 0) & (t <= 1)
    pose[mask] = [58, 56, 64, 255]
    pose[mask & (d > r - 1.1)] = [22, 20, 26, 255]
    hand = np.hypot(X-u, Y-v)
    pose[hand <= 3.6] = [240, 205, 180, 255]
    pose[(hand <= 3.6) & (hand > 2.6)] = [150, 90, 70, 255]


def _doll(job, plan, layers, skin, i):
    role, key = plan["body"], str(i)
    original, pose, owner = _composite(job, layers, role, i)
    m = skin(i)[..., 3] > 0
    if key in job.get("CUT", {}) or key in job.get("THIN", {}):
        trimmed = m & ~_poly(job["CUT"].get(key, []))
        thin = _poly([job["THIN"][key]]) if key in job["THIN"] else np.zeros_like(trimmed)
        trimmed &= ~thin | nd.binary_opening(trimmed, np.ones((3, 2)))
        labels, count = nd.label(trimmed, UNIT)
        if count == 0:
            raise UserError(f"#{i} 残影修正后为空。")
        m = labels == 1 + np.bincount(labels.ravel())[1:].argmax()
    if key in job.get("LEG", {}):
        bare = skin(i).copy()
        _kick(bare, i, job["LEG"][key], True)
        _kick(pose, i, job["LEG"][key], False)
        m = bare[..., 3] > 0
    if role == "女法师" and i in (105, 108):
        # Suppress the highlight that obscures the face on these original guide frames.
        a, b = job["头心"]["101"]
        x, y = job["头心"][key]
        d = np.hypot(Y-y, X-x)
        bare = skin(i).copy()
        for dest, src in ((bare, skin(101)), (pose, _composite(job, layers, role, 101)[0])):
            high = (dest[..., :3].min(-1) >= 250) & (dest[..., 3] > 0) & (d <= 16)
            dest[high] = 0
            mask = ((d <= 9.5) | high) & (X < x+12)
            dest[mask] = np.roll(src, (y-b, x-a), (0, 1))[mask]
        m = bare[..., 3] > 0
    pose[~nd.binary_dilation(m, UNIT, iterations=2)] = 0
    blue, green = 0, 0
    if plan["tint"] and i in plan["frames"]:
        far = _far(job, role, i, skin)
        iy, ix = nd.distance_transform_edt(~m, return_distances=False, return_indices=True)
        marked = far[iy, ix] & (pose[..., 3] > 0)
        if role == "女鬼剑":
            c = pose[..., :3]
            marked &= ~((c.min(-1) > 120) & (c.max(-1) - c.min(-1) < 45) & ~m)
        blue = int(marked.sum())
        if not blue:
            raise UserError(f"原版 #{i} 没有可见的远侧肢体标记，需核对职业标注。")
        v = np.clip(pose[marked, :3] @ LUMA / 255 * .6 + .4, 0, 1)
        pose[marked, :3] = v[:, None] * [60, 110, 255]
    if plan["coat"] and i != job["待机帧"]:
        cloth = _tails(job, key, owner, original, m)
        green = int(cloth.sum())
        v = np.clip(original[cloth, :3] @ LUMA / 255 * .75 + .4, 0, 1)
        pose[cloth, :3] = v[:, None] * [50, 215, 90]
        pose[cloth, 3] = 255
    if key in job.get("ARM", {}):
        _arm(pose, i, job["ARM"][key])
    bounds(pose[..., 3] > 0)
    return original, pose, dict(blue=blue, green=green)


def _fit(boxes, window):
    """Lock a common camera across consecutive poses. Enlarge in units of 8 instead of cutting off a limb."""
    left, right, top, bottom = 12, 5, 8, 7
    w, h = window
    for x0, y0, x1, y1 in boxes.values():
        w = max(w, (x1 - x0 + left + right + 7) // 8 * 8)
        h = max(h, (y1 - y0 + top + bottom + 7) // 8 * 8)
    groups = []
    for i, box in boxes.items():
        if groups:
            old = groups[-1][1]
            merged = tuple(f(a, b) for f, a, b in zip((min, min, max, max), box, old))
            if merged[2] - merged[0] <= w-left-right and merged[3] - merged[1] <= h-top-bottom:
                groups[-1][0].append(i)
                groups[-1][1] = merged
                continue
        groups.append([[i], box])
    org = {}
    for ids, (x0, _, x1, y1) in groups:
        x = max(0, min(700-w, (x0-left+x1+right)//2 - w//2))
        y = max(0, min(700-h, y1+bottom-h))
        org.update({str(i): [x, y] for i in ids})
    return w, h, org


def _video(path, meta, poses):
    with av.open(str(path), "w") as output:
        stream = output.add_stream("libx264", rate=meta["fps"])
        codec = stream.codec_context
        codec.width, codec.height = meta["w"] * meta["rz"], meta["h"] * meta["rz"]
        codec.pix_fmt = "yuv420p"
        codec.options = {"crf": "8", "threads": "2"}
        for i, a, b in meta["spans"]:
            for _ in range(a, b):
                for packet in stream.encode(av.VideoFrame.from_ndarray(poses[i], format="rgb24")):
                    output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    with av.open(str(path)) as clip:
        count = sum(1 for _ in clip.decode(video=0))
        if count != meta["T"] or clip.streams.video[0].average_rate != meta["fps"]:
            raise UserError(f"控制片回读与目标不一致，读到 {count} 帧。")


def prepare(job, plan, packs, stage):
    layers = _archives(job, packs)

    def skin(i):
        return np.asarray(_layer(layers[job["素体"]], i))

    ids = plan["frames"]
    poses, boxes, marks = {}, {}, {}
    # Place warm-up last in camera fitting so a non-target idle cannot shift the walking frames.
    for i in dict.fromkeys([*ids, job["待机帧"], *(s[0] for s in plan["spans"])]):
        original, pose, marks[str(i)] = _doll(job, plan, layers, skin, i)
        poses[i] = original, pose
        boxes[i] = bounds((pose[..., 3] > 0) | (original[..., 3] > 0))
    window = plan["window"]
    if "runs" in plan:
        # A replay can bridge several old segments. Use one camera for every pose,
        # including the incoming pose, even when a sprite recurs later.
        x0, y0, x1, y1 = (fn(v) for fn, v in zip((min, min, max, max), zip(*boxes.values())))
        window = [max(window[0], (x1-x0+17+7)//8*8), max(window[1], (y1-y0+15+7)//8*8)]
        if max(window) > 700:
            raise UserError("录像姿势跨度超过参考画布，请拆段复核。")
    w, h, org = _fit(boxes, window)
    n, scale = plan["name"][:2], 3
    board = Image.new("RGB", (len(ids) * w * scale, h * scale * 2), (128, 128, 128))
    draw = ImageDraw.Draw(board)
    frames = {}
    for i, layers_pair in poses.items():
        x, y = org[str(i)]
        for row, image in enumerate(layers_pair):
            tile = image[y:y+h, x:x+w]
            if np.count_nonzero(tile[..., 3]) != np.count_nonzero(image[..., 3]):
                raise UserError(f"原版 #{i} 超出取景，未导出。")
            rgb = np.where(tile[..., 3:] > 0, tile[..., :3], 128).astype(np.uint8)
            enlarged = rgb.repeat(scale, 0).repeat(scale, 1)
            for index, target in enumerate(ids):
                if i != target:
                    continue
                at = index * w * scale
                board.paste(Image.fromarray(enlarged), (at, row*h*scale))
                if row == 0:
                    draw.text((at + 5, 4), f"#{i}", fill="yellow")
            if row == 1:
                frames[i] = enlarged
    meta = dict(plan, w=w, h=h, rz=scale, z=4, org=org, marks=marks, motion=n+"_motion.mp4", board=n+"_control.png",
                coordinates="700x700, world + 100", resized=[w, h] != plan["window"], type="control-only")
    board.save(stage / meta["board"])
    _video(stage / meta["motion"], meta, frames)
    return meta
