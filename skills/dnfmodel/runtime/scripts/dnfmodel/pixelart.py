"""Turn an enlarged pixel drawing back into a 1x sprite and measure whether it is built like the official ones.

numpy and scipy only; no client, project or video toolkit. Everything works on arrays: a drawing is an RGB uint8 array on a
flat background, a sprite is an RGBA uint8 array with alpha 0 or 255. style.py holds the commands and the limits.
"""
from __future__ import annotations

from collections import Counter
import warnings

import numpy as np
from scipy import ndimage as nd
from scipy.cluster.vq import kmeans2

LUMA = np.array([.299, .587, .114])
BOX = np.ones((3, 3), int)
CODE = np.array([65536, 256, 1])
# Outline colour beside a light material, measured on official pale characters.
EDGE = {"白": (127, 119, 151), "肤": (183, 103, 87), "金": (151, 95, 55), "绿": (71, 127, 47), "蓝": (79, 103, 167),
        "红": (119, 31, 39), "紫": (135, 87, 143)}


# ---------------------------------------------------------------- is the drawing really on a grid?


def _runs(image, threshold=30):
    """Distances between neighbouring hard edges inside the figure, at sub-pixel precision."""
    a = np.asarray(image)[..., :3].astype(float)
    back = np.median(np.concatenate([a[:6].reshape(-1, 3), a[:, :4].reshape(-1, 3)]), 0)
    out = []
    for g in (a, a.transpose(1, 0, 2)):
        inside = np.abs(g - back).max(-1) > 30
        for y in range(1, g.shape[0], 3):
            if inside[y].sum() < 8:
                continue
            step = np.abs(np.diff(g[y], axis=0)).max(-1)
            k = np.where(step > 10)[0]
            if len(k) < 2:
                continue
            groups = np.split(k, np.where(np.diff(k) > 1)[0] + 1)
            edges = [(q * step[q]).sum() / step[q].sum() for q in groups if step[q].sum() > threshold and len(q) <= 5]
            out += [v - u for u, v in zip(edges, edges[1:]) if 2.2 < v - u < 60 and inside[y, int((u + v) / 2 + .5)]]
    return np.array(out)


def grid(image, cell):
    """How large one square was really drawn: {"格宽": pixels or None, "碎段": share of runs shorter than 3/4 of a square, "合格"}."""
    d = _runs(image)
    if len(d) < 200:
        return {"格宽": None, "碎段": 0.0, "合格": False}
    periods = np.arange(3.5, 20.01, .05)
    near = d[d <= 48]
    score = np.array([np.cos(2 * np.pi * near[near <= 6.5 * p] / p).mean() - 1.5 * (near < .6 * p).mean() for p in periods])
    i = np.where(score >= score.max() - .06)[0][-1]   # the largest period that fits: its halves fit as well
    j = max(range(max(0, i - 6), min(len(periods), i + 7)), key=lambda t: score[t])
    width, short = float(periods[j]), float((d <= .75 * cell).mean())
    return {"格宽": round(width, 2), "碎段": round(short, 3), "合格": bool(.9 <= width / cell <= 1.12 and short <= .25)}


# ---------------------------------------------------------------- drawing -> sprite


def _sample(image, z):
    """One colour per z*z square, at the grid offset where the squares are flattest."""
    h, w = image.shape[0] // z - 1, image.shape[1] // z - 1
    g, best = image.astype(np.float32), None
    for oy in range(z):
        for ox in range(z):
            v = float(g[oy:oy + h * z, ox:ox + w * z].reshape(h, z, w, z, 3)[:, 1:-1, :, 1:-1].std((1, 3)).mean())
            if best is None or v < best[0]:
                best = (v, oy, ox)
    _, oy, ox = best
    k = z // 4
    cells = image[oy:oy + h * z, ox:ox + w * z].reshape(h, z, w, z, 3).transpose(0, 2, 1, 3, 4)[:, :, k:z - k, k:z - k]
    return np.median(cells.reshape(h, w, -1, 3), 2).astype(int)


def _keep(mask, structure, smallest):
    lab, n = nd.label(mask, structure)
    if not n:
        return mask
    size = np.bincount(lab.ravel())
    size[0] = 0
    return mask & (size >= smallest(size.max()))[lab]


def _figure(cells):
    """The figure on a flat background, with background seen through hair or arms removed too."""
    border = np.concatenate([cells[:4].reshape(-1, 3), cells[:, :3].reshape(-1, 3), cells[:, -3:].reshape(-1, 3)])
    far = np.abs(cells - np.median(border, 0)).max(-1)
    chroma = cells.max(-1) - cells.min(-1)
    lab, _ = nd.label((far <= 26) & (chroma <= 16))
    outside = set(np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])) - {0}
    figure = ~np.isin(lab, list(outside))
    figure &= ~_keep(figure & (far <= 14) & (chroma <= 8), None, lambda top: 2)
    return _keep(figure, BOX, lambda top: max(25, .004 * top))


def _drop_background_edge(a):
    """Outline squares that still show the grey background take the darkest real neighbour."""
    a = a.copy()
    m = a[..., 3] > 0
    c = a[..., :3].astype(int)
    todo = m & (c.max(-1) - c.min(-1) <= 10) & (np.abs(c - 128).max(-1) <= 16) & nd.binary_dilation(~m, BOX)
    for _ in range(6):
        if not todo.any():
            break
        b, left = a.copy(), todo.copy()
        for y, x in zip(*np.where(todo)):
            box = (slice(max(0, y - 1), y + 2), slice(max(0, x - 1), x + 2))
            near = a[box][m[box] & ~todo[box]]
            if len(near):
                b[y, x] = near[near[:, :3].astype(int).sum(1).argmin()]
                left[y, x] = False
        a, todo = b, left
    return a


def _lab(c):
    """OKLab times 100 with the hue axes stretched: white hair, cream cloth and skin are close in lightness."""
    c = np.asarray(c, float) / 255
    c = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
    lms = np.cbrt(c @ np.array([[.4122214708, .2119034982, .0883024619], [.5363325363, .6806995451, .2817188376],
                                [.0514459929, .1073969566, .6299787005]]))
    return (100 * lms) @ np.array([[.2104542553, 1.9779984951, .0259040371], [.7936177850, -2.4285922050, .7827717662],
                                   [-.0040720468, .4505937099, -.8086757660]]) * [1, 2.2, 2.2]


def _merge_colours(a, most=48, closest=3.2, cap=40):
    """Greedy pairwise merging: colours closer than `closest` first, then down to `most`. A colour's area counts up to `cap`
    only, so a gem of a few squares is not swallowed by the cloth around it."""
    m = a[..., 3] > 0
    u, inv, n = np.unique(a[m][:, :3] // 8 * 8 + 7, axis=0, return_inverse=True, return_counts=True)
    inv, lab, rep, size = inv.ravel(), _lab(u), np.arange(len(u)), n.astype(float)
    if len(u) > 160:
        kept = []
        for i in np.argsort(-size, kind="stable"):
            if kept:
                d = np.sqrt(((lab[kept] - lab[i]) ** 2).sum(-1))
                k = d.argmin()
                if d[k] < closest:
                    rep[i] = kept[k]
                    size[kept[k]] += size[i]
                    continue
            kept.append(i)
    live = rep == np.arange(len(u))
    dist = np.sqrt(((lab[:, None] - lab[None]) ** 2).sum(-1))
    dist[~live] = 1e9
    dist[:, ~live] = 1e9
    np.fill_diagonal(dist, 1e9)
    while True:
        s = np.minimum(size, cap)
        near = dist < closest
        if near.any():
            cost = np.where(near, dist, 1e9)
        elif live.sum() > most:
            cost = np.where(dist < 1e8, dist * dist * s[:, None] * s[None] / (s[:, None] + s[None]), 1e18)
        else:
            break
        i, j = np.unravel_index(cost.argmin(), cost.shape)
        if size[i] < size[j]:
            i, j = j, i
        size[i] += size[j]
        live[j] = False
        dist[j] = 1e9
        dist[:, j] = 1e9
        rep[rep == j] = i
    out = a.copy()
    out[m, :3] = u[rep[inv]]
    return out


def _palette(a, most=48):
    """The drawing's own colours averaged into at most `most`, so grain does not survive as lone squares."""
    m = a[..., 3] > 0
    x = a[m][:, :3].astype(float)
    if len(np.unique(x, axis=0)) <= most:
        return a
    weight = np.sqrt([.3, .59, .11])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")   # an empty cluster is harmless here
        centres = [kmeans2(x * weight, most, minit="++", seed=k) for k in range(4)]
    centre, label = min(centres, key=lambda t: ((t[0][t[1]] - x * weight) ** 2).sum())
    out = a.copy()
    out[m, :3] = (np.clip(centre / weight, 0, 255) // 8 * 8 + 7)[label]
    return out


def _absorb_points(a, tolerance=28):
    """A square unlike all eight neighbours joins the closest one if the colours are close. Eyes and jewels are not close."""
    out, m, c = a.copy(), a[..., 3] > 0, a[..., :3].astype(int)
    for y, x in zip(*np.where(m)):
        box = (slice(max(0, y - 1), y + 2), slice(max(0, x - 1), x + 2))
        near = Counter(map(tuple, c[box][m[box]]))
        me = tuple(c[y, x])
        near[me] -= 1
        if near[me] > 0 or not +near:
            continue
        gap = {q: max(abs(p - r) for p, r in zip(q, me)) for q in +near}
        pick = min(gap, key=lambda q: gap[q] - 3 * near[q])
        if gap[pick] <= tolerance:
            out[y, x, :3] = pick
    return out


def _merge_darks(a, closest=5.):
    """Dark tones the eye cannot tell apart become one, so a dark area is not broken by hidden texture."""
    m = a[..., 3] > 0
    u, n = np.unique(a[m][:, :3], axis=0, return_counts=True)
    lab, kept, out = _lab(u), [], a.copy()
    for i in np.argsort(-n):
        if u[i] @ LUMA >= 75:
            continue
        d = [(float(np.sqrt(((lab[i] - lab[k]) ** 2).sum())), k) for k in kept]
        if d and min(d)[0] < closest:
            out[(a[..., :3] == u[i]).all(-1) & m, :3] = u[min(d)[1]]
        else:
            kept.append(i)
    return out


def _smooth(a, ref, strength, fixed, rounds=6):
    """Each square may take a neighbour's colour when that saves more broken border than it costs in colour. Eyes, gems and
    trims are far from their neighbours in colour, so they stay. The outline may not get lighter."""
    m = a[..., 3] > 0
    u, inv = np.unique(a[m][:, :3], axis=0, return_inverse=True)
    g = np.full((m.shape[0] + 2, m.shape[1] + 2), -1)
    g[1:-1, 1:-1][m] = inv.ravel()
    lab, want = _lab(u), _lab(ref[..., :3])
    edge = m & ~nd.binary_erosion(m)
    around = [(dy, dx, 1. if not dy or not dx else .6) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    points = list(zip(*np.where(m & ~fixed)))
    for r in range(rounds):
        changed = 0
        for y, x in points if r % 2 == 0 else points[::-1]:
            me, total, share = g[y + 1, x + 1], 0., {}
            for dy, dx, w in around:
                q = g[y + 1 + dy, x + 1 + dx]
                if q >= 0:
                    total += w
                    share[q] = share.get(q, 0) + w
            if share.get(me, 0) >= .6 * total:
                continue
            best, pick = 1e9, me
            for q in (me, *(k for k in share if k != me)):
                if edge[y, x] and q != me and lab[q, 0] > want[y, x, 0] + 1.5:
                    continue
                d = lab[q] - want[y, x]
                e = min(float(d @ d), 900.) / 64 + strength * (total - share.get(q, 0))
                if e < best - 1e-9:
                    best, pick = e, q
            if pick != me:
                g[y + 1, x + 1] = pick
                changed += 1
        if not changed:
            break
    out = a.copy()
    out[m, :3] = u[g[1:-1, 1:-1][m]]
    return out


def _face(a):
    """A box around the largest patch of skin in the upper third, all False for a back view."""
    m = a[..., 3] > 0
    box = np.zeros(m.shape, bool)
    ys = np.where(m.any(1))[0]
    h = ys[-1] - ys[0] + 1
    r, g, b = (a[..., k].astype(int) for k in range(3))
    skin = m & (r > 185) & (r - b >= 20) & (r - b < 120) & (r >= g + 6) & (g >= b - 6) & (g > 125)
    skin[ys[0] + int(.32 * h):] = False
    lab, n = nd.label(skin, BOX)
    if not n:
        return box
    size = np.bincount(lab.ravel())
    size[0] = 0
    if size.max() < 18:
        return box
    y, x = np.where(lab == size.argmax())
    box[max(0, y.min() - 1):min(y.max(), y.min() + int(.15 * h)) + 2, max(0, x.min() - 1):x.max() + 2] = True
    return box & m


def _lines(a, step=3.5, length=7):
    """Folds and trims one square wide and at least `length` long: they must not be nibbled away."""
    m = a[..., 3] > 0
    light = np.pad(np.where(m, _lab(a[..., :3])[..., 0], np.nan), 1, constant_values=np.nan)
    out = np.zeros(m.shape, bool)
    for sign in (1, -1):
        for axis in (0, 1):
            before, after = (sign * (light - np.roll(light, t, axis))[1:-1, 1:-1] for t in (1, -1))
            lab, _ = nd.label((before > step) & (after > step), BOX)
            size = np.bincount(lab.ravel())
            size[0] = 0
            out |= (size >= length)[lab]
    return out & m


def tidy(a, target=.20):
    """Fewer colours and fewer lone squares; the outline's shape and the face are kept. Stops as soon as at most `target` of the
    figure is single squares (the official middle value is about .19)."""
    a = a.copy()
    m = a[..., 3] > 0
    a[m, :3] = a[m][:, :3] // 8 * 8 + 7
    fixed = _face(a)
    b = _merge_colours(a, 56, 2.4)
    if fixed.any() and len(np.unique(a[m][:, :3], axis=0)) > 160:
        face = a.copy()
        face[~fixed] = 0
        a[fixed] = _merge_colours(face, 16, 2.)[fixed]
    b[fixed] = a[fixed]
    fixed = fixed | _lines(b)
    out = b
    for strength in (.2, .35, .5, .75):
        if measure(out)["零散单格"] <= target:
            break
        out = _smooth(b, a, strength, fixed)
    return out


def land(image, cell):
    """An enlarged drawing (RGB array, `cell` pixels per square) -> cropped 1x RGBA sprite, or None when no figure is found."""
    cells = _sample(np.asarray(image)[..., :3], cell)
    m = _figure(cells)
    if m.sum() < 200:
        return None
    a = np.zeros((*m.shape, 4), np.uint8)
    a[m, :3] = cells[m]
    a[m, 3] = 255
    a = _merge_darks(tidy(_drop_background_edge(_absorb_points(_palette(a)))))
    return crop(soft_edges(a) if measure(a)["浅色"] > .33 else a)


def crop(a):
    ys, xs = np.nonzero(a[..., 3])
    return a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


# ---------------------------------------------------------------- outlines


def _material(c):
    import colorsys
    h, s, v = colorsys.rgb_to_hsv(*(x / 255 for x in c))
    h, y = h * 360, float(np.dot(c, LUMA))
    if y < 95:
        return None   # a dark material is its own dark outline
    if s < .17:
        return "白" if y > 150 else None
    if (h < 33 or h > 345) and s < .45 and v > .8:
        return "肤"
    return ("红" if h < 20 or h > 330 else "金" if h < 70 else "绿" if h < 170 else "蓝" if h < 255 else "紫")


def _outline(a):
    """(y, x, material inside, colour inside, outline colour, how many squares inside have about that colour)"""
    m = np.pad(a[..., 3] > 0, 3)
    c = np.pad(a[..., :3].astype(int), ((3, 3), (3, 3), (0, 0)))
    edge = m & ~nd.binary_erosion(m)
    inside = m & ~edge
    for y, x in zip(*np.where(edge)):
        near = [tuple(c[y + j, x + i]) for j in range(-2, 3) for i in range(-2, 3) if inside[y + j, x + i]]
        if len(near) < 4:
            continue
        near.sort(key=lambda k: -np.dot(k, LUMA))
        fill = Counter(near[:max(3, len(near) // 2)]).most_common(1)[0][0]
        line = tuple(c[y, x])
        alike = sum(max(abs(p - q) for p, q in zip(line, k)) <= 16 for k in near)
        yield y - 3, x - 3, _material(fill), fill, line, alike


def soft_edges(a):
    """A black outline beside a light material becomes that material's own deeper colour. Dark cloth is left alone."""
    out = a.copy()
    for y, x, material, _, line, alike in _outline(a):
        if material and alike < 3 and np.dot(line, LUMA) < np.dot(EDGE[material], LUMA) - 8:
            out[y, x, :3] = EDGE[material]
    return out


# ---------------------------------------------------------------- measuring a sprite


def measure(a):
    """Shares of the figure's squares unless noted. Names are the ones used in references/dnf-style.md."""
    a = np.pad(np.asarray(a), ((2, 2), (2, 2), (0, 0)))
    m = a[..., 3] > 127
    y = a[..., :3].astype(float) @ LUMA
    n = max(1, int(m.sum()))
    v = np.where(m, a[..., :3].astype(int) @ CODE, -1)
    one = big = 0
    for q in np.unique(v[m]):
        lab, _ = nd.label(v == q)
        size = np.bincount(lab.ravel())[1:]
        one += int((size == 1).sum())
        big += int(size[size >= 12].sum())
    step = np.concatenate([np.abs(np.diff(y, axis=0))[m[1:] & m[:-1]], np.abs(np.diff(y, axis=1))[m[:, 1:] & m[:, :-1]]])
    alike = np.any([np.roll(v, (dy, dx), (0, 1)) == v for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx], 0)
    edge = m & ~nd.binary_erosion(m)
    return {"浅色": float((m & (y > 170)).sum() / n), "暗色": float((m & (y < 60)).sum() / n),
            "深色成片": float(nd.binary_opening(m & (y < 95), BOX).sum() / n), "大块平涂": big / n, "零散单格": one / n,
            "孤点": float((m & ~alike).sum() / n), "糊差": float(((step > 0) & (step < 24)).mean()),
            "强边": float((step > 45).mean()), "近白": float((m & (y > 225)).sum() / n), "最亮": float(np.percentile(y[m], 95)),
            "最暗": float(np.percentile(y[m], 5)), "色数": len(np.unique(v[m])), "近黑边": float((y[edge] < 40).mean())}


def white_edge(a):
    """Outline brightness beside white as a share of the white, or None with too little white to say."""
    r = [np.dot(line, LUMA) / np.dot(fill, LUMA) for _, _, material, fill, line, _ in _outline(np.asarray(a)) if material == "白"]
    return float(np.median(r)) if len(r) >= 20 else None


def eye_found(a):
    """Whether the head has a white square with a darker one to its right and a dark lash above."""
    m = a[..., 3] > 127
    ys = np.where(m.any(1))[0]
    h = ys[-1] - ys[0] + 1
    c, y = a[..., :3].astype(int), a[..., :3] @ LUMA
    white = (y > 170) & (c.max(-1) - c.min(-1) < 75) & m
    pair = white[:, :-1] & (y[:, :-1] - y[:, 1:] > 45) & m[:, 1:]
    above = np.minimum(np.roll(y, 1, 0), np.roll(y, 2, 0))[:, :-1]
    return bool((pair & (above < 125))[ys[0] + 3:ys[0] + int(.3 * h)].any())
