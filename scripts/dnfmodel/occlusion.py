"""Weapon parts the original body hides and the new one shows: every frame with every configured weapon, before packaging.

    dnfmodel front-check <ID>                                all drawn frames, all weapons; exit code 1 when something is over the limit
    dnfmodel front-check <ID> --frames 34,49                 only these player frames
    dnfmodel front-check <ID> --ok 34 --note "看到了什么"      looked at it and it is fine; void as soon as the frame is redrawn

The package puts the whole new body in the skin layer and leaves the costume layers empty, so a weapon layer the original
draws between body and clothes ends up in front of everything. grip-check looks at the pixels round the hand and does not
see that. Both sides are drawn with the workbench's own overlay, so this is the review page, measured. Reads frames only.
"""
from __future__ import annotations

import copy

import numpy as np
from PIL import Image, ImageDraw

from . import plan
from .common import UserError, emit, env, now, out_dir, patch_data, read_json, resolve_project, write_json

LIMIT = 29      # squares; below this it is mostly a rim of the hilt
SHEET = 8       # rows per picture


def _flat(overlay, value):
    """The same overlay with every weapon pixel painted one grey, so the finished picture tells where a weapon shows."""
    twin = copy.copy(overlay)

    def layer(kind, name, frame):
        alpha = overlay.weapon_layer(kind, name, frame).getchannel("A").point(lambda v: 255 if v >= 128 else 0)
        grey = Image.new("L", alpha.size, value)
        return Image.merge("RGBA", (grey, grey, grey, alpha))
    twin.weapon_layer = layer
    return twin


def _shown(pair, image, frame, side, kind):
    """Where the weapon is at least half visible: the picture there follows the weapon's colour."""
    dark, light = (np.asarray(o.compose(image, frame, side, kind).convert("RGBA")).astype(int) for o in pair)
    return light[..., 0] - dark[..., 0] >= 128


def exposed(overlay, native, new, frame, kind, pair=None):
    """Mask of weapon squares hidden by the original's body or clothes, on the new body, and in front of it."""
    pair = pair or (_flat(overlay, 0), _flat(overlay, 255))
    split = frame in overlay.foreground and (overlay.trial or {}).get("default_enabled")
    empty = Image.new("RGBA", new.size)
    weapon = _shown(pair, empty, frame, "new", kind)
    hidden = weapon & (np.asarray(native)[..., 3] >= 128) & ~_shown(pair, native, frame, "native", kind)
    return hidden & (np.asarray(new)[..., 3] >= 128) & _shown(pair, new, frame, "new", kind + (":split" if split else ""))


def _row(overlay, native, new, frame, kind, mask, zoom=3, pad=14):
    ys, xs = np.nonzero(mask)
    boxes = [im.getbbox() for im in (native, new) if im.getbbox()] + [(int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)]
    box = (max(0, min(b[0] for b in boxes) - pad), max(0, min(b[1] for b in boxes) - pad),
           min(new.width, max(b[2] for b in boxes) + pad), min(new.height, max(b[3] for b in boxes) + pad))
    after = overlay.compose(new, frame, "new", kind)
    marked = np.array(after.convert("RGBA"))
    marked[mask] = (255, 40, 40, 255)
    size = ((box[2] - box[0]) * zoom, (box[3] - box[1]) * zoom)
    out = Image.new("RGB", (3 * (size[0] + 6), size[1] + 16), (52, 58, 72))
    draw = ImageDraw.Draw(out)
    for n, (im, name) in enumerate(((overlay.compose(native, frame, "native", kind), "orig"), (after, "new"),
                                    (Image.fromarray(marked), f"exposed {int(mask.sum())}"))):
        tile = im.crop(box).resize(size, Image.Resampling.NEAREST)
        out.paste(tile, (n * (size[0] + 6), 16), tile)
        draw.text((n * (size[0] + 6) + 3, 2), f"#{frame + 1} {kind} {name}", fill=(225, 228, 235))
    return out


def _sheets(rows, folder):
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("front_*.png"):
        old.unlink()    # pictures of the run before would read as this one
    made = []
    for n in range(0, len(rows), SHEET):
        part = rows[n:n + SHEET]
        page = Image.new("RGB", (max(r.width for r in part), sum(r.height + 6 for r in part)), (27, 31, 42))
        y = 0
        for r in part:
            page.paste(r, (0, y))
            y += r.height + 6
        path = folder / f"front_{n // SHEET + 1:02d}.png"
        page.save(path)
        made.append(env.rel(path))
    return made


def _exempt_path(design):
    return env.DESIGN / design / "workbench" / "front_ok.json"


def run(design, frames=None, limit=LIMIT, overlay=None, native_of=None):
    """frames: slots to check (default: every drawn one). overlay, native_of: tests; read from the game client otherwise."""
    data = patch_data(design)
    if not data:
        raise UserError("这个工程还没有 patch.json，先用 dnfmodel new 建职业工程。")
    if overlay is None:
        from .boards import _overlay
        overlay = _overlay(design)
        if overlay is None:
            raise UserError("要用游戏客户端里的装备图层来比，这台电脑现在读不到客户端，或这个工程没有工作台装备设置。先运行 dnfmodel doctor。")
        native_of = overlay.source.native_world
    drawn = sorted(plan.drawn(design, data))
    slots = [s for s in drawn if frames is None or s in frames]
    if not slots:
        raise UserError("这些帧还没有画。" if drawn else "还没有画好的帧。")
    pair = (_flat(overlay, 0), _flat(overlay, 255))
    excused = read_json(_exempt_path(design), {}) or {}
    found, skipped, light, pictures = [], [], set(), []
    for s in slots:
        native, new = native_of(s), plan.frame_image(design, data, s)
        hits = {}
        for kind in overlay.weapons:
            mask = exposed(overlay, native, new, s, kind, pair)
            n = int(mask.sum())
            if n > limit:
                hits[kind] = (n, mask)
            elif n >= 10:
                light.add(s + 1)
        if not hits:
            continue
        row = dict(frame=s + 1, slot=s, weapons={overlay.weapons[k]["label"]: n for k, (n, _) in hits.items()})
        ok = excused.get(str(s))
        if ok and ok["frame_sha"] == plan.frame_sha(design, data, s):
            skipped.append({**row, "note": ok["note"]})
            continue
        found.append(row)
        pictures += [_row(overlay, native, new, s, k, mask) for k, (_, mask) in hits.items()]
    folder = out_dir(design, data) / "qa" / "front"
    report = dict(project=design, checked=len(slots), drawn=len(drawn), total=data.get("frames"), weapons=[w["label"] for w in overlay.weapons.values()],
                  limit=limit, found=found, excused=skipped, light=sorted(light - {r["frame"] for r in found + skipped}),
                  boards=_sheets(pictures, folder))
    write_json(folder / "report.json", report)
    return report


def as_text(r):
    head = f"查了 {r['checked']} 帧 × {len(r['weapons'])} 种武器"
    if r["checked"] < (r["total"] or 0):
        head += f"（全套 {r['total']} 帧）"
    if r["found"]:
        lines = [f"{head}，{len(r['found'])} 帧的武器原版被身体挡住，现在却露在身前："]
        lines += [f"  第 {x['frame']} 帧（文件 {x['slot']:04d}）  " + "、".join(f"{k} {n} 格" for k, n in x["weapons"].items()) for x in r["found"]]
        lines += ["看图（左原版，中现在，右红色是多露出来的）：", *("  " + p for p in r["boards"]),
                  "怎么处理见 references/export.md 的“武器该挡没挡”。看过没问题的：dnfmodel front-check <ID> --ok 帧号 --note \"看到了什么\""]
    else:
        lines = [f"{head}，没有超过 {r['limit']} 格的。"]
    if r["excused"]:
        lines.append("看过并放行的：第 " + "、".join(str(x["frame"]) for x in r["excused"]) + " 帧。重画后会重新列出。")
    if r["light"]:
        lines.append(f"另有 {len(r['light'])} 帧露出 10–{r['limit']} 格，多半只是刀柄边，没有出图：第 " + "、".join(map(str, r["light"])) + " 帧。")
    return "\n".join(lines)


def allow(design, slots, note):
    if not (note or "").strip():
        raise UserError("--ok 要带 --note，写清看图看到了什么。")
    data = patch_data(design)
    have = plan.drawn(design, data)
    missing = [s + 1 for s in slots if s not in have]
    if missing:
        raise UserError("还没有画第 " + "、".join(map(str, missing)) + " 帧，不能放行。")
    path = _exempt_path(design)
    rows = read_json(path, {}) or {}
    rows.update({str(s): dict(frame_sha=plan.frame_sha(design, data, s), note=note.strip(), at=now()) for s in slots})
    write_json(path, rows)
    return dict(ok=[s + 1 for s in slots], path=env.rel(path))


def cmd_front(a):
    from .boards import _frames_arg
    try:
        picked, passed = ([f - 1 for f in _frames_arg(t) or []] for t in (a.frames, a.ok))
    except ValueError:
        raise UserError("帧号写玩家帧号，如 19 或 19,20 或 18-21。") from None
    row = resolve_project(a.project)
    design = row.get("current") or row["designs"][0]
    if passed:
        r = allow(design, passed, a.note)
        return emit(r, a.json, "已放行第 " + "、".join(map(str, r["ok"])) + " 帧，重画后失效。")
    r = run(design, picked or None, a.limit)
    emit(r, a.json, as_text(r))
    return 1 if r["found"] else 0


def register(add):
    sp = add("front-check", cmd_front, "出包前查全部帧 × 全部武器：原版被身体挡住的武器有没有露到身前（只读画面，要游戏客户端）")
    sp.add_argument("project")
    sp.add_argument("--frames", help="只查这些玩家帧号，如 19 或 18-21")
    sp.add_argument("--limit", type=int, default=LIMIT, help=f"超过多少格才算，默认 {LIMIT}")
    sp.add_argument("--ok", metavar="帧号", help="看过图确认没问题的玩家帧号；这一帧重画后失效")
    sp.add_argument("--note", help="和 --ok 一起写：看到了什么")
    return sp
