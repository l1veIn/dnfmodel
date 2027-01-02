"""DNF look: what to decide before drawing a character, the prompt for it, and a check before a candidate is shown.

    dnfmodel style form <ID>                                  make, then check, design/<ID>/style_form.json
    dnfmodel style face <职业>                                 where the eyes go on this class's head
    dnfmodel style board <小人.png> [--out F]                  a 1x sprite enlarged as the board to draw on
    dnfmodel style prompt <ID> --view front --tall 98          the prompt, filled from the form and the face table
    dnfmodel style check <图...> [--cell 12] [--type 浅] [--out F]   grid, tones and lone squares against official limits

Rules and numbers are in references/dnf-style.md; data/style.json holds the tables. None of it needs the client or the video
toolkit. Passing means "built like an official sprite"; whether it looks good is for the player to say.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path

import dnfmodel_env as env
from .common import UserError, emit, norm, patch_data, read_json, resolve_project, write_json

WIDE, HIGH = 1024, 1536
KINDS = ("浅", "中", "深")
FORM = {
    "怎么填": "把每个【】换掉。给出图模型看的写英文短句。识别点最多 5 条，排不进的删掉，不要缩小硬塞。材质从 dnfmodel style form 列出的色表里选，"
              "表里没有的颜色写进 自定色。眼睛比一般角色大的，大眼 写 true",
    "类型": "【浅 / 中 / 深】", "材质": [], "自定色": "", "一句话": "【姓名、年龄感、气质；孩子写 wholesome all-ages】",
    "识别点": ["【发型剪影】", "【主衣大色块】", "【一处高饱和小物】", "【袜鞋】"],
    "镶边": "【只给一种衣料的外沿：哪种颜色、走哪里】", "留空": "【哪几大片里面不画东西】", "深色放哪": "【两三处整块深色：披风里侧 / 裙里 / 袜 / 鞋】",
    "头发": "【发型发色一句话】", "瞳色": "【亮色 / 深色，例 bright green / dark green】", "大眼": False, "背面": "【背面看到什么】",
    "左右": "【只在一侧的东西，写角色自己的哪一侧，例 long glove on her own left arm；没有就写 none】",
    "方向": {"1": "【均衡】", "2": "【留白最多】", "3": "【深色最重】", "4": "【头和领口最细】"},
}
FIX = {
    "孤点": "散点太多，头发和衣料并成长条", "零散单格": "碎格偏多，去掉小花纹和过渡色", "色数": "颜色太多", "深色成片": "整块深色不够，挑一两处衣服里侧、袜或鞋做成整块",
    "近白": "白不够，受光面用接近纯白的整块", "最亮": "最亮处不够亮", "糊差": "相邻颜色太接近，会糊", "大块平涂": "大面切得太碎", "强边": "线和花纹太密",
    "最暗": "最深处不够深", "近黑边": "近黑描边的占比不在官方范围", "白边比": "白色旁边描边的深浅不在官方范围",
}
PROMPT = """HARD RULES (most important, check them before finishing):
1. This is real 1x game pixel art shown enlarged {z} times. The picture is a {w} x {h} board of big squares; every square is {z}x{z} screen pixels and holds ONE flat colour. The thinnest line, the smallest dot, one eye pixel = one whole {z}-pixel square. Never draw anything finer than a square, never shift squares by half a step, no blur, no gradient, no anti-aliasing.
2. The figure is about {tall} squares tall. Keep its size, position, standing pose, hands and feet exactly as in image 1.
3. Few big shapes: every material is 3 to 5 flat tones, each tone a connected band 2 to 5 squares wide, neighbours one tone apart. No lone squares scattered inside hair or cloth.
TASK: {task}
ATTACHED IN ORDER: {attached}
CHARACTER: {who}, fully clothed, standing calmly, empty hands. {view}
KEEP READABLE, nothing else: {points}.
{sides}TRIM: only one, {trim}, one square wide and unbroken. QUIET AREAS: {quiet}. SOLID DARK: {dark}.
HAIR: 5 to 7 tones, vertical connected locks 1 to 3 squares wide, {hair}; brightest towards the face side of the crown, darkest at the back of the head; tips end in one square; no speckles.
{face}
COLOURS (light to dark, use only these ramps): {ramps}. Shadows lean to blue-violet, never plain grey.
{tone}
THIS VERSION: {direction}
Canvas {W}x{H}, portrait. Background plain flat grey RGB 128,128,128, no weapon, no text, no ground shadow, no effects."""


@functools.lru_cache(maxsize=1)
def table():
    return json.loads((Path(__file__).with_name("data") / "style.json").read_text("utf-8"))


# ---------------------------------------------------------------- face


def face_of(role):
    """(class id, its face row) for a class id or a name players use."""
    from character_catalog import ROLES
    key, rows = norm(role or ""), table()["脸"]
    for ident, row in rows.items():
        if key and key in map(norm, (ident, row["职业"], *ROLES[ident][:1], *ROLES[ident][2].split())):
            return ident, row
    raise UserError(f"脸模板里没有“{role}”。已有：" + "、".join(r["职业"] for r in rows.values())
                    + "。黑暗武士和缔造者没有量过；按资源索引它们分别和男鬼剑、女法师共用素体，可以查那两个，再和原版小人对一眼。")


def face_prompt(row, iris="", big=False):
    light, _, dark = (iris or "mid tone / dark tone").partition("/")
    light, dark = light.strip(), (dark or light).strip()
    up, low = (light, dark) if row["上亮"] else (dark, light)
    text = (f"FACE: flat skin. The eye line sits {row['眼高比']:.0%} of the way down the bare head (same place as image 1). Near eye: one dark lash line "
            f"{row['睫']} squares long, directly under it 1 square of white on the left touching {'1 to 2 squares' if big else '1 square'} of iris on the right, ")
    text += f"two rows high, the upper iris square {up}, the lower one {low}." if row["行数"] == 2 else f"one row high, iris {light}."
    text += (f" Far eye: {row['瞳距']} squares further right, {'1 to 2 squares' if big else 'one square'} wide, no white." if row["远眼"]
             else " The far eye is hidden, only a shadow square.")
    text += (" Brow and lash are one merged dark line sloping down to the nose." if row["男"] and not row["眉"]
             else " A thin brow one or two tones darker than skin, or hidden by the fringe.")
    text += (" No mouth.", " Mouth: 1 square.", " Mouth: 2 squares.")[min(2, row["嘴"])]
    return text + " The fringe never covers the near eye; a side lock falls on the far side of the face, never between the eyes. No highlight dot, no blush, no nose line, no outlined eyeball."


def face_text(ident, row):
    iris = "；".join(f"{'上' if k == 0 else '下'}格 {q[0]},{q[1]}" if row["行数"] == 2 else f"{q[0]},{q[1]}" for k, q in enumerate(row["瞳"]))
    return "\n".join([
        f"{row['职业']}（{ident}）：头高 {row['头高']} 格，头宽 {row['头宽']} 格，眼睛在光头高度的 {row['眼高比']:.0%}",
        f"近眼：上面压 {row['睫']} 格深睫毛，眼白 {row['白'][0]},{row['白'][1]}，瞳 {iris}（头框里的 右,下，从 0 数）",
        (f"瞳 2 行，{'上亮下深' if row['上亮'] else '上深下亮'}" if row["行数"] == 2 else "瞳 1 行")
        + (f"，到远眼 {row['瞳距']} 格，远眼没有眼白" if row["远眼"] else "，远眼看不见，只有一格阴影") + f"，嘴 {row['嘴']} 格",
        "模板只管眼睛的位置和瞳距。大眼角色的瞳可以 2 格宽。改过眼睛要和改之前并排看神态，变差就不改。"])


# ---------------------------------------------------------------- form


def form_path(design):
    return env.DESIGN / design / "style_form.json"


def form_problems(form):
    todo = [k for k in FORM if k not in ("怎么填", "方向", "大眼") and ("【" in json.dumps(form.get(k, "" if k == "左右" else "【"), ensure_ascii=False))]
    out = ["还没填：" + "、".join(todo)] if todo else []
    if "类型" not in todo and form.get("类型") not in KINDS:
        out.append("类型 只能是 浅、中、深")
    points = form.get("识别点")
    if not isinstance(points, list) or not 1 <= len(points) <= 5:
        out.append("识别点要 1–5 条，多出来的删掉")
    materials = form.get("材质") if isinstance(form.get("材质"), list) else []
    unknown = [str(m) for m in materials if m not in table()["色表"]]
    if unknown:
        out.append(f"色表里没有 {'、'.join(unknown)}，写进 自定色")
    if not materials and not form.get("自定色"):
        out.append("材质 和 自定色 至少填一项")
    ways = form.get("方向")
    if not isinstance(ways, dict) or not any("【" not in str(v) for v in ways.values()):
        out.append("方向 至少填好一个")
    return out


def load_form(design):
    path = form_path(design)
    if not path.exists():
        raise UserError(f"还没有画风清单。先运行 dnfmodel style form {design}，填好再继续。")
    form = read_json(path)
    if not isinstance(form, dict):
        raise UserError(f"{env.rel(path)} 应该是一个 JSON 对象。改名放一边，再运行 dnfmodel style form {design} 重新建。")
    return form


def form(pid):
    row = resolve_project(pid)
    design = row.get("current") or row["designs"][0]
    path = form_path(design)
    made = not path.exists()
    if made:
        write_json(path, FORM)
    problems = form_problems(load_form(design))
    return dict(path=env.rel(path), created=made, ok=not problems, problems=problems, ramps=list(table()["色表"]))


def prompt(pid, view, tall, cell=None, way=None, edit=False):
    row = resolve_project(pid)
    design = row.get("current") or row["designs"][0]
    q = load_form(design)
    problems = form_problems(q)
    if problems:
        raise UserError(f"{env.rel(form_path(design))} 还没填好：" + "；".join(problems))
    ready = [k for k, v in q["方向"].items() if "【" not in str(v)]
    way = way or ready[0]
    if way not in ready:
        raise UserError(f"方向 {way} 没有填。已填：" + "、".join(ready))
    meta = patch_data(design) or {}
    if not meta.get("class"):
        raise UserError("工程还没有确定职业，查不到脸模板。先用 dnfmodel new 建职业工程。")
    ident = meta["class"] + ("_at" if meta.get("equipment") == "atequipment" else "")
    z, back = cell or cell_for(tall), view == "back"
    ramps = [": ".join((name, rgb)) for name, rgb in (table()["色表"][m] for m in q["材质"])] + ([q["自定色"]] if q["自定色"] else [])
    task = ("Edit image 1: re-pixel this sprite square by square on its own board." if edit
            else "Repaint image 1 as one sprite of the character described below, in place. Nothing of its old clothes or hair remains.")
    attached = "(1) the sprite to edit; " + ("(2) the approved FRONT view of the same character: copy its hair, garments, trims, colours and hem height exactly; "
                                             if back else "") + "then the wanted character, design only."
    if back:
        task += " It must be the same character as image 2, seen from behind."
        face = (f"BACK VIEW: {q['背面']}. A hand or forearm held in front of the body is hidden from behind: only the upper arms and elbows show beside a "
                "flat plain back. Do not draw front-only parts (face, bow, buttons, buckle, knee guards) on the back.")
    else:
        face = face_prompt(table()["脸"][ident], q["瞳色"], q.get("大眼")) if ident in table()["脸"] else (
            "FACE: same eye position as image 1; near eye = dark upper lash, one white square, one iris square; no highlight dot, no blush, no nose line.")
    sides = str(q.get("左右") or "").strip()
    sides = "" if sides.lower() in ("", "none", "无", "没有") else (
        f"ONE-SIDED PARTS: {sides}. Left and right are the character's own; in this view the character's own right side is at the "
        f"{'right' if back else 'left'} of the picture. Left and right never swap.\n")
    text = PROMPT.format(
        sides=sides,
        z=z, w=WIDE // z, h=HIGH // z, W=WIDE, H=HIGH, tall=tall, task=task, attached=attached, who=q["一句话"],
        view="Seen from behind, back of the head only, no face, feet in the same places as image 1." if back else "Facing three-quarters to screen-right.",
        points="; ".join(f"{i}. {x}" for i, x in enumerate(q["识别点"], 1)), trim=q["镶边"], quiet=q["留空"], dark=q["深色放哪"], hair=q["头发"],
        face=face, ramps="; ".join(ramps), tone=table()["明暗写法"][q["类型"]], direction=q["方向"][way])
    return dict(view=view, cell=z, direction=way, size=[WIDE, HIGH], prompt=text)


# ---------------------------------------------------------------- board


def cell_for(tall):
    z = min(12, HIGH // (tall + 16))
    if z < 6:
        raise UserError(f"人物 {tall} 格高，放不进 {WIDE}×{HIGH} 的画布。要用 1 倍大小的小人。")
    return z


def _sprite(path):
    """An RGBA array when the file is a 1x sprite with a transparent background, else None."""
    import numpy as np
    from PIL import Image
    try:
        image = Image.open(path)
        image.load()
    except (OSError, ValueError) as exc:
        raise UserError(f"打不开图片 {path}：{exc}")
    a = np.array(image.convert("RGBA"))
    a[..., 3] = np.where(a[..., 3] > 127, 255, 0)
    if a[..., 3].all() or not a[..., 3].any():
        return None, a
    from .pixelart import crop
    a = crop(a)
    return (a, a) if a.shape[0] <= 260 else (None, a)


def board(path, out, cell=None):
    import numpy as np
    from PIL import Image
    a, _ = _sprite(path)
    if a is None:
        raise UserError(f"{path} 不是 1 倍大小的透明底小人（高不超过 260 格）。用原版待机帧，或 style check --out 存下的落格图。")
    z = cell or cell_for(a.shape[0])
    w, h = WIDE // z, HIGH // z
    x, y = (w - a.shape[1]) // 2, h - 7 - a.shape[0]
    if x < 0 or y < 0:
        raise UserError(f"小人 {a.shape[1]}×{a.shape[0]} 格，每格 {z} 像素放不下。去掉 --cell 让命令自己算。")
    cells = np.full((h, w, 3), 128, np.uint8)
    m = a[..., 3] > 0
    cells[y:y + a.shape[0], x:x + a.shape[1]][m] = a[m][:, :3]
    big = cells.repeat(z, 0).repeat(z, 1)
    canvas = np.full((HIGH, WIDE, 3), 128, np.uint8)
    oy, ox = (HIGH - big.shape[0]) // 2, (WIDE - big.shape[1]) // 2
    canvas[oy:oy + big.shape[0], ox:ox + big.shape[1]] = big
    out = Path(out) if out else Path(path).with_name(Path(path).stem + "_board.png")
    if out.exists():
        raise UserError(f"{out} 已存在，不覆盖。用 --out 换个名字。")
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(canvas).save(out)
    return dict(board=str(out), cell=z, tall=int(a.shape[0]), size=[WIDE, HIGH])


# ---------------------------------------------------------------- check


def _outside(measured, limits):
    count = ("最亮", "最暗", "色数")
    rows = []
    for name, (low, high) in limits.items():
        value = measured[name]
        if value is None or low <= round(value, 3) <= high:
            continue
        show = (lambda x: f"{x:.0f}") if name in count else (lambda x: f"{x * 100:.1f}".removesuffix(".0") + "%")
        want = f"不超过 {show(high)}" if low == 0 else f"至少 {show(low)}" if high in (1, 256) else f"{show(low)}–{show(high)}"
        rows.append(dict(name=name, value=round(float(value), 3), text=f"{name} {show(value)}（{want}）：{FIX[name]}"))
    return rows


def judge(a, kind=None, face=False):
    """Check one 1x sprite. hard: do not show it yet. notes: look closer, official art breaks these now and then."""
    from . import pixelart
    m = pixelart.measure(a)
    natural = "浅" if m["浅色"] > .33 else "深" if m["暗色"] > .45 else "中"
    m["白边比"] = pixelart.white_edge(a)
    kind = kind or natural
    hard = _outside(m, table()["硬线"][kind])
    taken = {r["name"] for r in hard}
    notes = [r for r in _outside(m, table()["提示线"][kind]) if r["name"] not in taken]
    if kind != natural:
        notes.append(dict(name="类型", value=None, text=f"按“{kind}”检查，但这张图量出来是“{natural}”"))
    if m["色数"] > 120:
        notes.append(dict(name="缩小的帧", value=None, text="颜色很多，像是高清图缩小得到的动作帧。这些线是给按格画的定妆图定的，动作帧按 quality.md 查"))
    if face and not pixelart.eye_found(a):
        notes.append(dict(name="眼睛", value=None, text="没找到“左眼白右瞳、上压睫毛”的眼睛，放大看脸"))
    return dict(kind=kind, tall=int(a.shape[0]), hard=hard, notes=notes,
                measured={k: None if v is None else round(float(v), 3) for k, v in m.items()})


def check(path, cell=None, kind=None, view="front", out=None):
    from . import pixelart
    a, raw = _sprite(path)
    result, found = {}, None
    if a is None:
        if not cell:
            raise UserError(f"{Path(path).name} 是放大的画，要说明每格几像素：--cell 12（style board 输出的 cell）。")
        if not 6 <= cell <= 20:
            raise UserError("--cell 要在 6–20 之间。")
        if min(raw.shape[:2]) < 30 * cell:
            raise UserError(f"{Path(path).name} 太小，每格 {cell} 像素不到 30 格宽。")
        import numpy as np
        back = np.where(raw[..., 3:] > 0, raw[..., :3], 128).astype(np.uint8)
        found = pixelart.grid(back, cell)
        a = pixelart.land(back, cell)
        if a is None:
            raise UserError(f"{Path(path).name} 里没找到人物。背景要是一整片纯灰。")
    result = judge(a, kind, face=view == "front")
    if found:
        result["grid"] = found
        if not found["合格"]:
            width = f"约 {found['格宽']:g} 像素" if found["格宽"] else "量不出"
            result["hard"].insert(0, dict(name="按格画", value=found["格宽"], text=f"按格画：实际一格{width}（要 {cell}），碎段 {found['碎段']:.0%}。落格会碎，重画"))
    if out:
        from PIL import Image
        target = Path(out)
        if target.exists():
            raise UserError(f"{target} 已存在，不覆盖。用 --out 换个名字。")
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(a).save(target)
        result["sprite"] = str(target)
    return dict(file=str(path), ok=not result["hard"], **result)


def check_text(r):
    m = r["measured"]
    grid = f"实际一格约 {r['grid']['格宽']:g} 像素，" if r.get("grid", {}).get("格宽") else ""
    lines = [f"{Path(r['file']).name}：{dict(中='中间').get(r['kind'], r['kind'])}色角色，高 {r['tall']} 格，{grid}单格 {m['零散单格']:.0%}，孤点 {m['孤点']:.0%}。"
             + ("必查项全过" if r["ok"] else "先不要给玩家看")]
    lines += [f"  不合格  {x['text']}" for x in r["hard"]] + [f"  放大看  {x['text']}" for x in r["notes"]]
    return "\n".join(lines)


# ---------------------------------------------------------------- command


def cmd_style(a):
    if a.cmd == "face":
        if not a.target:
            rows = table()["脸"]
            return emit(rows, a.json, "\n".join(face_text(*face_of(k)).splitlines()[0] for k in rows))
        ident, row = face_of(a.target[0])
        return emit(dict(id=ident, **row, prompt=face_prompt(row)), a.json, face_text(ident, row))
    if not a.target:
        raise UserError({"form": "需要工程：dnfmodel style form <ID>", "prompt": "需要工程：dnfmodel style prompt <ID> --tall <小人高多少格>",
                         "board": "需要 1 倍小人：dnfmodel style board <小人.png>", "check": "需要图片：dnfmodel style check <图> --cell 12"}[a.cmd])
    if len(a.target) > 1 and (a.cmd != "check" or a.out):
        raise UserError("这个命令一次只收一个目标。" if a.cmd != "check" else "--out 只能配一张图。")
    if a.cmd == "form":
        r = form(a.target[0])
        return emit(r, a.json, (f"已建好 {r['path']}，把【】换掉再运行一次。" if r["created"] else f"{r['path']}：" + ("填好了" if r["ok"] else "；".join(r["problems"])))
                    + f"\n色表：{'、'.join(r['ramps'])}")
    if a.cmd == "prompt":
        if not a.tall:
            raise UserError("要写 --tall：小人高多少格（style board 会输出）。")
        r = prompt(a.target[0], a.view, a.tall, a.cell, a.direction, a.edit)
        return emit(r, a.json, r["prompt"])
    if a.cmd == "board":
        r = board(a.target[0], a.out, a.cell)
        return emit(r, a.json, f"底图 {r['board']}：每格 {r['cell']} 像素，人物高 {r['tall']} 格")
    rows = [check(p, a.cell, a.type, a.view, a.out) for p in a.target]
    emit(rows, a.json, "\n".join(map(check_text, rows)))
    return 0 if all(r["ok"] for r in rows) else 1


def register(add):
    sp = add("style", cmd_style, "DNF 画风：出图前的取舍清单、脸模板、底图和提示词，给玩家看之前的把关")
    sp.add_argument("cmd", choices=["form", "face", "board", "prompt", "check"])
    sp.add_argument("target", nargs="*", help="form/prompt：工程；face：职业；board：1 倍小人；check：一张或几张图")
    sp.add_argument("--cell", type=int, help="放大的画每格几像素（board 会输出）")
    sp.add_argument("--type", choices=KINDS, help="check：按哪一类检查，不写就按图判断")
    sp.add_argument("--view", choices=["front", "back"], default="front")
    sp.add_argument("--tall", type=int, help="prompt：小人高多少格")
    sp.add_argument("--direction", help="prompt：用清单里的哪个方向，例如 2")
    sp.add_argument("--edit", action="store_true", help="prompt：底图已经是这个角色的旧小人，照着重画")
    sp.add_argument("--out", help="board：底图存哪；check：把落成 1 倍的小人存下来")
    return sp
