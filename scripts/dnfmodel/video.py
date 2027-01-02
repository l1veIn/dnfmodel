"""Buff animations, awakening cut-ins, stills and close-ups: plan, import or generate a video, turn it into game frames, pack.

A video file is only a source. The game shows these as:

- Buff: a Bink 1 movie with alpha under <game>/Video/Character/Cutscene_buf/<official name>.bk2. The project's verified
  preset is 470x668, 15 fps, about 19 frames; encoding needs RAD Video Tools, which the player installs. The Claude
  gunner buff made this way was confirmed in game by the player (output/claude_buff_v07/user_acceptance.json).
- Awakening cut-in: an IMG of transparent frames in sprite_character_<cls>_effect_cutin.NPK
  (sprite/character/<cls>/effect/cutin/<name>.img). The third awakening canvas is 1067x600. The frame count must match
  the official IMG, because skill scripts address frames by index.
- First awakening still: sprite_interface_skillcutscene.NPK, sprite/interface/skillcutscene/<prefix><n>.img, 415x339.

Anything that changes when or how a skill plays (timing, camera, new effects) lives in the PVF skill scripts and is out of
scope: this tool replaces pictures, never game logic.

Providers share one interface: command (any local CLI), comfyui (a local workflow), mock (synthetic clip for tests).
Without any, `plan` writes a storyboard, keyframe list and prompts for any web tool, and `import` takes the result.
A provider marked paid (`video provider --paid`) passes secrets.require_paid_ok before its adapter runs, whatever it is.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import secrets
from .common import UserError, append_jsonl, env, now, out_dir, patch_data, project, read_json, sha256, write_json

SPECS = {
    "buff": dict(label="Buff 立绘动画", size=(470, 668), fps=15, frames=19, background="transparent",
                 target="Video/Character/Cutscene_buf/<官方文件名>.bk2", format="Bink 1 + alpha（RAD Video Tools 编码）",
                 anchor="bottom", fill="height",
                 verified="Claude 女枪 Buff 已由玩家实机确认；其他职业沿用同一格式，未逐一实机验证。"),
    "cutin": dict(label="觉醒切入动画", size=(1067, 600), fps=None, frames=None, background="transparent",
                  target="sprite_character_<职业>_effect_cutin.NPK 中的 effect/cutin/<名称>.img", format="IMG 透明帧序列",
                  anchor="center", verified="龙娘 v07、鲸鱼娘 v06 切入已离线回读，未实机验证。帧数必须与原版 IMG 相同。"),
    "still": dict(label="一觉插图", size=(415, 339), fps=None, frames=1, background="transparent",
                  target="sprite_interface_skillcutscene.NPK 中的 skillcutscene/<前缀><序号>.img", format="IMG 单帧",
                  anchor="center", verified="离线回读。"),
    "closeup": dict(label="角色特写或技能演出参考", size=(800, 450), fps=12, frames=None, background="any",
                    target="仅用于展示或做成切入前的素材", format="GIF/WebP 预览", anchor="center", verified="展示用途。"),
}


def _design(pid):
    row = project(pid)
    return row, row.get("current") or row["designs"][0]


def folder(design):
    return env.DESIGN / design / "video"


def manifest(design):
    return read_json(folder(design) / "manifest.json", {"schema": 1, "items": []})


def save(design, data):
    data["updated"] = now()
    write_json(folder(design) / "manifest.json", data)


def spec(kind):
    if kind not in SPECS:
        raise UserError(f"未知的演出类型 {kind}。可选：{'、'.join(SPECS)}")
    return SPECS[kind]


# ---------------------------------------------------------------- planning


# Art direction per kind (references/art-direction.md). Beats are the storyboard; style is written into the prompt.
BEATS = {
    "buff": ["登场：人物从画面下方或一侧带着动势进入，衣摆和头发被带起",
             "亮相：转向镜头，摆出招牌姿势和表情，停留最久",
             "定格：保持亮相姿势，只有头发、衣摆和光效轻微飘动，可接回首帧"],
    "cutin": ["入场：一格漫画分镜从侧面斜切滑入，带速度线",
              "定格：分镜里人物大特写，招牌表情和招式，觉醒台词时刻",
              "离场：集中线和光效炸开，分镜带出画面"],
    "still": ["一格漫画分镜：人物上半身大特写，招牌表情和招式"],
    "closeup": ["特写：面部与标志物", "动作：一个代表性招式"],
}
MANGA = ("日式漫画风格：粗细变化明显的黑色手绘描边（外轮廓最粗），人物外围是手绘漫画分格框（略不规则的黑色粗框，可以斜放），"
         "格内用集中线或速度线和网点做背景，赛璐璐两三档明暗、高对比，只用角色的主色做点缀")
STYLE = {
    "buff": lambda w, h: (f"竖长窄画面 {w}x{h}：人物从画面底边一直顶到上边，头顶贴近上边（留不到画面高度 3% 的空隙），"
                          "下半身可以被底边截断；身体和手臂收在画面宽度里，不要向两侧伸展。"
                          "正面或四分之三侧面，镜头略仰，脸和表情清楚，轮廓剪影一眼认得出；突出人物风采，帅气出场。"
                          "背后可以有角色主色的光效，不要场景"),
    "cutin": lambda w, h: f"{MANGA}。画面 {w}x{h}，分镜格可以斜切画面但人物的脸完整不出画",
    "still": lambda w, h: f"{MANGA}。画面 {w}x{h}，分镜格放在画面中间，四周留出底色",
    "closeup": lambda w, h: f"画面 {w}x{h}，镜头固定，角色完整不出画",
}
# What an agent looks at before showing a keyframe, clip or still to the player. No program can judge these.
LOOK = ["手：每只露出来的手五根手指，没有多指、少指、粘连或扭反，拇指在正确的一侧，握拳像拳头，握东西时手指包住",
        "脸：五官对称、和视觉设定是同一张脸，眼睛没有错位或融化；整段视频每一帧都是同一个人",
        "身体：手臂和腿的数量、关节弯折方向正确，没有多出或缺失的肢体，衣服和身体没有穿插",
        "服装：标志性服饰、发型、主色和视觉设定一致，没有凭空多出的饰品",
        "文字：画面里没有文字、拟声字、签名、水印或乱码",
        "抠图：头发和半透明光效边缘没有洋红或绿色残边"]
LOOK_KIND = {
    "buff": "构图：人物顶满画面高度、头顶没被切掉、两侧没碰边；看起来是帅气登场，不是站着不动",
    "cutin": "画风：缩到游戏大小（1067×600）仍能看出粗描边和漫画分格框",
    "still": "画风：缩到游戏大小（415×339）仍能看出粗描边和漫画分格框，脸占画面足够大",
}


def look_list(kind):
    return LOOK + ([LOOK_KIND[kind]] if kind in LOOK_KIND else [])


def plan(pid, kind, beats=None):
    """Storyboard, keyframes and prompts. Works with no video model at all."""
    row, design = _design(pid)
    s = spec(kind)
    data = patch_data(design) or {}
    identity = (data.get("character") or {}).get("identity") or ""
    if "TODO" in identity:
        identity = ""
    name = row.get("character") or row["name"]
    if not identity and (env.DESIGN / design / "visual_bible.md").exists():
        try:
            from .bible import _identity
            identity = _identity((env.DESIGN / design / "visual_bible.md").read_text("utf-8"))
        except ImportError:
            pass
    identity = identity.strip().rstrip("。") + "。" if identity.strip() else "（外观描述待补：先完成 dnfmodel bible。）"
    beats = beats or BEATS[kind]
    w, h = s["size"]
    shots = (f"{len(beats)} 个镜头：" + "；".join(beats)) if len(beats) > 1 else beats[0]
    work = "2D 静态插图" if kind == "still" else "2D 动画角色演出"
    prompt = (f"{name}，{identity} {work}，{shots}。{STYLE[kind](w, h)}。"
              "手部结构正确，每只手五根手指。"
              + ("画面外的底色用纯色洋红 #FF00FF，便于抠图，无文字无水印无拟声字。" if s["background"] == "transparent"
                 else "无文字无水印。"))
    keyframes = [dict(beat=b, file=f"keyframe_{i+1:02d}.png", note="与视觉设定一致，纯洋红底色") for i, b in enumerate(beats)]
    tips = {"buff": ["时长 2–3 秒即可，游戏里只有约 1.3 秒（19 帧），过长会在抽帧时压缩得很快。",
                     "人物要顶满画面高度；姿势横向展开时只能整体缩小，高度就顶不满。",
                     "亮相后保持姿势，首帧和末帧接近时更自然。"],
            "cutin": ["时长 2–4 秒即可，打包时会按原版帧数抽帧。", "漫画分格框和速度线是画面的一部分，框外留洋红底色。"],
            "still": ["漫画分格框和网点是画面的一部分，框外留洋红底色。"],
            "closeup": ["只作展示用途。"]}[kind]
    doc = dict(kind=kind, label=s["label"], created=now(), spec=dict(s, size=list(s["size"])), beats=beats, prompt=prompt,
               keyframes=keyframes, look=look_list(kind),
               import_hint=f"生成后：dnfmodel video import {row['id']} <文件> --kind {kind}",
               tips=tips + ["背景只用纯色（推荐洋红），不要渐变或场景，方便抠成透明。"])
    out = folder(design) / f"{kind}_plan.json"
    write_json(out, doc)
    md = [f"# {s['label']} · {name}", "", f"游戏格式：{s['format']}，画布 {w}×{h}。{s['verified']}", "", "## 分镜", ""]
    md += [f"{i+1}. {b}" for i, b in enumerate(beats)]
    md += ["", "## 提示词", "", prompt, "", "## 关键帧", ""] + [f"- {k['file']}：{k['beat']}" for k in keyframes]
    md += ["", "## 做好以后", "", doc["import_hint"], ""] + [f"- {t}" for t in doc["tips"]]
    md += ["", "## 给玩家看之前逐帧看", ""] + [f"- {t}" for t in doc["look"]]
    md += ["", f"看过后记下：dnfmodel video review {row['id']} <素材ID> --ok --note \"看了什么\"（有问题用 --problem）。"]
    (folder(design) / f"{kind}_plan.md").write_text("\n".join(md) + "\n", "utf-8", newline="\n")
    return dict(plan=env.rel(out), markdown=env.rel(folder(design) / f"{kind}_plan.md"), prompt=prompt, spec=doc["spec"])


# ---------------------------------------------------------------- sources


def probe(path):
    import av
    with av.open(str(path)) as c:
        if not c.streams.video:
            raise UserError("文件里没有视频画面。")
        v = c.streams.video[0]
        fps = float(v.average_rate) if v.average_rate else None
        frames = v.frames or None
        duration = float(c.duration / 1e6) if c.duration else (float(v.duration * v.time_base) if v.duration else None)
        fmt = v.codec_context.format.name if v.codec_context.format else ""
        return dict(width=v.width, height=v.height, fps=round(fps, 3) if fps else None, frames=frames,
                    seconds=round(duration, 3) if duration else None, codec=v.codec_context.name, pixel_format=fmt,
                    alpha="a" in fmt.replace("gray", ""), audio=bool(c.streams.audio))


def _register(design, kind, file, provider_name, meta):
    data = manifest(design)
    taken = {i["id"] for i in data["items"] + (data.get("removed") or [])}
    n = len([i for i in data["items"] + (data.get("removed") or []) if i["kind"] == kind]) + 1
    while f"{kind}_{n:02d}" in taken:  # ids are never reused, also after an item was removed
        n += 1
    ident = f"{kind}_{n:02d}"
    item = dict(id=ident, kind=kind, provider=provider_name, source=env.rel(file), probe=probe(file), meta=meta,
                imported=now(), processed=None, built=None, ingame_verified=False, mock=provider_name == "mock")
    data["items"].append(item)
    save(design, data)
    return item


class unique_path:
    """A stored file name nobody used before: `with unique_path(folder, stem, suffix) as path:` then write path.

    The name keeps the readable stem and second-resolution time; a counter is added when that name or its reservation
    is taken, so two imports or generations in the same second (an agent working fast) each keep their own file and an
    existing stored file is never overwritten. The reservation is a sibling ``.lock`` file created with O_EXCL (atomic
    across processes), so the output path itself stays absent for tools that refuse to overwrite. On failure a
    half-written output is removed; the lock is always removed.
    """

    def __init__(self, directory, stem, suffix):
        self.directory, self.stem, self.suffix = Path(directory), stem, suffix

    def __enter__(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        base = f"{self.stem}_{time.strftime('%Y%m%d-%H%M%S')}"
        for n in range(1, 10000):
            path = self.directory / f"{base}{'' if n == 1 else f'_{n:02d}'}{self.suffix}"
            lock = path.with_name(path.name + ".lock")
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                continue
            if path.exists():
                lock.unlink()
                continue
            self.path, self.lock = path, lock
            return path
        raise UserError(f"{self.directory} 里同名文件太多，无法保存新文件。")

    def __exit__(self, kind, value, tb):
        if kind is not None:
            self.path.unlink(missing_ok=True)
        self.lock.unlink(missing_ok=True)
        return False


def import_file(pid, file, kind, note=None):
    row, design = _design(pid)
    spec(kind)
    file = Path(file)
    if not file.is_file():
        raise UserError(f"找不到文件 {file}")
    with unique_path(folder(design) / "sources", kind, file.suffix.lower()) as dest:
        shutil.copy2(file, dest)  # a copy: the player's file is only read
        return _register(design, kind, dest, "import", dict(original_name=file.name, note=note or "玩家提供"))


INBOX = "收件箱"
INBOX_SUFFIXES = (".mp4", ".webm", ".mov", ".mkv", ".avi", ".gif", ".webp", ".apng", ".png", ".jpg", ".jpeg")


def inbox(pid, kind=None):
    """The "made it somewhere else" flow: design/<id>/video/收件箱/<kind>/ folders, each with a note (format, size, the
    plan's prompt when there is one). The player saves files there from any website or tool; every call imports each new
    file once (by content hash), copies only, and lists what it skipped and why."""
    row, design = _design(pid)
    kinds = [spec(kind) and kind] if kind else list(SPECS)
    base = folder(design) / INBOX
    data = manifest(design)
    seen = data.get("inbox_seen") or {}
    created, imported, skipped = [], [], []
    for k in kinds:
        s = SPECS[k]
        target = base / k
        if not target.is_dir():
            target.mkdir(parents=True)
            created.append(env.rel(target))
        note = target / "说明.txt"
        if not note.exists():
            plan_prompt = read_json(folder(design) / f"{k}_plan.json", {}).get("prompt")
            w, h = s["size"]
            note.write_text(f"{s['label']}：把在网页或其他工具里生成好的视频或图片放进这个文件夹，然后告诉 Agent“放好了”。\n"
                            f"游戏格式：{s['format']}，画布 {w}×{h}。背景用纯色（推荐洋红），角色不要碰到画面边缘。\n"
                            + (f"提示词：{plan_prompt}\n" if plan_prompt else f"需要提示词时先运行 dnfmodel video plan {row['id']} --kind {k}。\n")
                            + "放进来的文件只会被复制，原文件不改。\n", "utf-8", newline="\r\n")
        for f in sorted(target.iterdir()):
            if not f.is_file() or f.name == "说明.txt":
                continue
            if f.suffix.lower() not in INBOX_SUFFIXES:
                skipped.append(dict(file=f.name, kind=k, reason=f"不是视频或图片（{f.suffix or '无扩展名'}）"))
                continue
            digest = sha256(f)
            if digest in seen:
                continue
            try:
                item = import_file(row["id"], f, k, note=f"来自收件箱 {k}/{f.name}")
            except Exception as exc:  # noqa: BLE001  one unreadable file must not stop the others
                skipped.append(dict(file=f.name, kind=k, reason=str(exc)[:200]))
                continue
            data = manifest(design)
            seen[digest] = item["id"]
            data["inbox_seen"] = seen
            save(design, data)
            imported.append(item)
    if not (folder(design) / "manifest.json").exists():
        save(design, data)
    return dict(folder=env.rel(base), created=created, imported=imported, skipped=skipped)


def inbox_text(r):
    lines = []
    if r["imported"]:
        lines.append("已导入：" + "、".join(f"{i['id']}（{i['meta']['original_name']}）" for i in r["imported"]))
    if r["skipped"]:
        lines.append("没有导入：" + "；".join(f"{x['kind']}/{x['file']}：{x['reason']}" for x in r["skipped"]))
    if not r["imported"] and not r["skipped"]:
        lines.append(f"收件箱里没有新文件。请玩家把生成好的文件放进 {r['folder']} 下对应的文件夹（buff、cutin、still、closeup），再运行一次。")
    return "\n".join(lines)


def providers_config():
    return read_json(env.STATE / "providers.json", {}).get("video", {})


def is_paid(name, cfg=None):
    """Mock never costs money. Any other provider costs money when the player marked the video setting as paid."""
    cfg = providers_config() if cfg is None else cfg
    return name != "mock" and (name in INHERENTLY_PAID or bool(cfg.get("paid")))


def generate(pid, kind, prompt=None, provider_name=None, image=None, seconds=4, confirm_paid=False, estimate_usd=None,
             confirm_no_estimate=False):
    """Make a clip with a provider (see ADAPTERS / register_adapter). Order: paid guard (with the saved-price estimate when
    none is given), then the adapter. A paid call is logged to costs.jsonl whether it worked or not."""
    row, design = _design(pid)
    s = spec(kind)
    cfg = providers_config()
    name = provider_name or cfg.get("provider") or "mock"
    adapter = ADAPTERS.get(name)
    if adapter is None:
        raise UserError(f"未知的视频方式 {name}。可用：{'、'.join(ADAPTERS)}；也可以在网页或别的工具里生成后用 video import 导入。")
    paid = is_paid(name, cfg)
    policy, how = None, None
    if paid:  # one guard before any adapter: no request, subprocess or file is touched when it refuses
        if estimate_usd is None:
            estimate_usd, how = secrets.estimate("video", name, seconds=seconds)
            how = how if estimate_usd is not None else None
        elif estimate_usd < 0:
            raise UserError("--estimate-usd 不能是负数。")
        else:
            how = "调用方给出的估算"
        policy = secrets.require_paid_ok(design, row["id"], name, confirm_paid, estimate_usd,
                                         f"{s['label']} {seconds:g} 秒" + (f"，{how}" if how else ""),
                                         confirm_no_estimate=confirm_no_estimate)
    prompt = prompt or read_json(folder(design) / f"{kind}_plan.json", {}).get("prompt") or f"{row['name']} {s['label']}"
    try:
        with unique_path(folder(design) / "sources", f"{kind}_{name}", ".mp4") as out:
            meta = adapter(cfg, prompt, image, out, seconds, s)
            if not out.is_file() or not out.stat().st_size:
                raise UserError(f"{name} 没有写出视频文件。")
            try:
                probe(out)
            except Exception as exc:  # noqa: BLE001  a broken file never gets registered
                raise UserError(f"{name} 写出的文件读不出画面（{str(exc)[:160]}），没有登记到工程。") from exc
    except UserError as exc:
        if paid:
            secrets.record_cost(design, "video", name, False, estimate_usd, how, getattr(exc, "attempts", 1), seconds=seconds,
                                error=str(exc)[:300])
        raise
    if paid:
        secrets.record_cost(design, "video", name, True, estimate_usd, how, (meta or {}).get("attempts", 1), seconds=seconds,
                            budget_note=(policy or {}).get("note"))
        if policy and policy.get("note"):
            meta = dict(meta, budget_note=policy["note"])
        if estimate_usd is not None:
            meta = dict(meta, estimate_usd=float(estimate_usd), estimate_how=how)
    return _register(design, kind, out, name, dict(meta, prompt=prompt))


def _mock_clip(out, s, seconds):
    """A synthetic clip on a magenta key: a figure-like ellipse sliding in. For tests only."""
    import av
    import numpy as np
    w, h = (min(s["size"][0], 640), min(s["size"][1], 640))
    w, h = w - w % 2, h - h % 2
    fps = 24
    with av.open(str(out), "w") as c:
        v = c.add_stream("libx264" if "libx264" in av.codecs_available else "mpeg4", rate=fps)
        v.width, v.height, v.pix_fmt = w, h, "yuv420p"
        for k in range(int(seconds * fps)):
            frame = np.zeros((h, w, 3), np.uint8)
            frame[...] = (255, 0, 255)
            yy, xx = np.mgrid[0:h, 0:w]
            cx = int(w * (0.2 + 0.6 * k / (seconds * fps)))
            body = ((xx - cx) / (w * 0.12)) ** 2 + ((yy - h * 0.55) / (h * 0.35)) ** 2 < 1
            frame[body] = (60 + k % 120, 120, 220)
            for packet in v.encode(av.VideoFrame.from_ndarray(frame, format="rgb24")):
                c.mux(packet)
        for packet in v.encode(None):
            c.mux(packet)
    return dict(mock=True, note="模拟视频，只用于测试流程，不是真实生成")


def _run_command(cfg, prompt, image, out, seconds, s=None):
    template = cfg.get("command")
    if not template:
        raise UserError("还没有配置视频命令。用 dnfmodel video provider --command \"工具 --prompt {prompt} --image {image} --out {out}\"。")
    values = dict(prompt=prompt, image=str(image or ""), out=str(out), seconds=seconds)
    args = [a.format(**values).strip('"') for a in shlex.split(template, posix=os.name != "nt")]
    from .audio import run_tool
    return run_tool(args, out, "视频命令", float(cfg.get("timeout") or 3600))


def _run_comfyui(cfg, prompt, image, out, seconds, s=None):
    """Queue a saved API-format workflow on a local ComfyUI; network failures become a plain message."""
    url = (cfg.get("comfyui_url") or "http://127.0.0.1:8188").rstrip("/")
    try:
        return _comfyui_job(url, cfg, prompt, image, out)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[-300:]
        except OSError:
            pass
        raise UserError(f"ComfyUI（{url}）返回错误 {exc.code}：{detail or exc.reason}。常见原因：工作流里缺节点或模型、显存不足。"
                        "在 ComfyUI 窗口里看报错，修好后重试；视频没有生成。") from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        reason = getattr(exc, "reason", exc)
        raise UserError(f"连不上本机的 ComfyUI（{url}，{reason}）。先启动 ComfyUI，或用 dnfmodel video provider --comfyui-url 改地址；"
                        "也可以不生成，直接 video import 玩家自己的视频。") from exc


def _comfyui_job(url, cfg, prompt, image, out):
    """Text fields equal to {{prompt}} / {{image}} in the workflow are filled in."""
    host = urllib.parse.urlparse(url).hostname
    if host not in ("127.0.0.1", "localhost"):
        raise UserError("只连接本机的 ComfyUI。")
    workflow_path = cfg.get("workflow")
    if not workflow_path or not Path(workflow_path).is_file():
        raise UserError("需要 ComfyUI 的 API 格式工作流文件。用 dnfmodel video provider --workflow <文件> 设置。")
    graph = json.loads(Path(workflow_path).read_text("utf-8"))
    text = json.dumps(graph).replace("{{prompt}}", json.dumps(prompt)[1:-1]).replace("{{image}}", str(image or "").replace("\\", "/"))
    body = json.dumps({"prompt": json.loads(text)}).encode("utf-8")
    with urllib.request.urlopen(urllib.request.Request(url + "/prompt", data=body, headers={"Content-Type": "application/json"}), timeout=30) as r:
        prompt_id = json.loads(r.read())["prompt_id"]
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        with urllib.request.urlopen(f"{url}/history/{prompt_id}", timeout=30) as r:
            history = json.loads(r.read()).get(prompt_id)
        if history and history.get("outputs"):
            for node in history["outputs"].values():
                for key in ("gifs", "videos", "images"):
                    for item in node.get(key, []):
                        if Path(item["filename"]).suffix.lower() in (".mp4", ".webm", ".gif", ".webp", ".mov"):
                            query = urllib.parse.urlencode(dict(filename=item["filename"], subfolder=item.get("subfolder", ""), type=item.get("type", "output")))
                            with urllib.request.urlopen(f"{url}/view?{query}", timeout=300) as r:
                                Path(out).write_bytes(r.read())
                            return dict(comfyui=url, prompt_id=prompt_id)
            raise UserError("ComfyUI 任务完成，但没有输出视频文件。")
        time.sleep(3)
    raise UserError("ComfyUI 一小时内没有完成。")


# Every way to make a clip: adapter(cfg, prompt, image, out, seconds, spec) writes `out` (an .mp4 path; any container
# PyAV reads is fine) and returns a metadata dict, or raises UserError / secrets.ServiceError. generate() runs the paid
# guard before calling any of these. No hosted video service is built in: add one with register_adapter(..., paid=True),
# or let the player generate anywhere and import the file (video import, or the media inbox folder).
ADAPTERS = {"mock": lambda cfg, prompt, image, out, seconds, s: _mock_clip(out, s, seconds),
            "command": lambda *a: _run_command(*a), "comfyui": lambda *a: _run_comfyui(*a)}
INHERENTLY_PAID = set()


def register_adapter(name, adapter, paid=False):
    """Add a way to make clips. paid=True makes every call pass the paid guard (confirmation, budget, cost log)."""
    if not name or not callable(adapter) or name == "mock":
        raise ValueError("register_adapter needs a new name and a callable")
    ADAPTERS[name] = adapter
    if paid:
        INHERENTLY_PAID.add(name)
    else:
        INHERENTLY_PAID.discard(name)
    return adapter


# ---------------------------------------------------------------- processing


def _key_color(rgb):
    import numpy as np
    corners = np.concatenate([rgb[:8, :8].reshape(-1, 3), rgb[:8, -8:].reshape(-1, 3), rgb[-8:, :8].reshape(-1, 3), rgb[-8:, -8:].reshape(-1, 3)])
    return np.median(corners, axis=0)


def remove_background(rgba, mode="auto", color=None, tolerance=60.0, softness=40.0):
    """Alpha from a solid background: distance to the key color with a soft edge, then spill toward the subject."""
    import numpy as np
    if mode == "none":
        return rgba
    rgb = rgba[..., :3].astype(np.float32)
    if mode == "luma":
        alpha = np.clip(rgb.max(axis=2) * 2.0, 0, 255)
    else:
        key = np.array(color, np.float32) if color is not None else {
            "green": np.array([0, 255, 0], np.float32), "magenta": np.array([255, 0, 255], np.float32),
            "black": np.array([0, 0, 0], np.float32), "white": np.array([255, 255, 255], np.float32)}.get(mode)
        if key is None:
            key = _key_color(rgb)
        dist = np.sqrt(((rgb - key) ** 2).sum(axis=2))
        alpha = np.clip((dist - tolerance) / max(softness, 1) * 255, 0, 255)
        edge = (alpha > 0) & (alpha < 255)
        if edge.any():  # pull the key color out of semi-transparent edge pixels
            a = (alpha[edge] / 255.0)[:, None]
            rgb[edge] = np.clip((rgb[edge] - key * (1 - a)) / np.maximum(a, 0.05), 0, 255)
    out = rgba.copy()
    out[..., :3] = rgb.astype(np.uint8)
    out[..., 3] = np.minimum(rgba[..., 3], alpha.astype(np.uint8))
    return out


def _frames(path, start=None, end=None):
    import av
    with av.open(str(path)) as c:
        v = c.streams.video[0]
        for frame in c.decode(video=0):
            t = float(frame.pts * frame.time_base) if frame.pts is not None else None
            if start is not None and t is not None and t < start:
                continue
            if end is not None and t is not None and t > end:
                break
            yield frame.to_ndarray(format="rgba"), t


def _fit(image, size, anchor):
    from PIL import Image
    box = image.getbbox()
    if not box:
        return Image.new("RGBA", size, (0, 0, 0, 0)), None
    return image, box


def process(pid, item_id, key="auto", key_color=None, tolerance=60.0, softness=40.0, start=None, end=None,
            frames=None, fps=None, size=None, crop=None, margin=0.04):
    """Video to the kind's frame sequence: key out the background, crop to the union of the subject, fit the canvas,
    resample time to the target frame count, write PNG frames and an animated preview."""
    import numpy as np
    from PIL import Image
    row, design = _design(pid)
    data = manifest(design)
    item = next((i for i in data["items"] if i["id"] == item_id), None)
    if not item:
        raise UserError(f"没有素材 {item_id}。用 dnfmodel video list 查看。")
    s = spec(item["kind"])
    w, h = size or s["size"]
    source = env.WORK / item["source"]
    raw, times = [], []
    for array, t in _frames(source, start, end):
        if item["probe"].get("alpha") and key == "auto":
            keyed = array
        else:
            keyed = remove_background(array, key, key_color, tolerance, softness)
        raw.append(Image.fromarray(keyed, "RGBA"))
        times.append(t)
        if len(raw) > 2000:
            raise UserError("视频太长，请用 --start/--end 截一段（2000 帧以内）。")
    if not raw:
        raise UserError("没有读到任何帧。检查 --start/--end。")
    if crop:
        cw, ch, cx, cy = crop
        union = (cx, cy, cx + cw, cy + ch)
    else:
        boxes = [im.getchannel("A").point(lambda a: 255 if a > 24 else 0).getbbox() for im in raw]
        boxes = [b for b in boxes if b]
        if not boxes:
            raise UserError("抠图后整段都是透明的。换 --key 方式或调低 --tolerance。")
        union = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    target_count = frames or s["frames"] or (round(len(raw) * (fps or 12) / (item["probe"].get("fps") or 24)) or 1)
    picks = [round(k * (len(raw) - 1) / max(target_count - 1, 1)) for k in range(target_count)] if target_count > 1 else [len(raw) // 2]
    out_frames = folder(design) / item["id"] / "frames"
    if out_frames.exists():
        shutil.rmtree(out_frames)
    out_frames.mkdir(parents=True)
    uw, uh = union[2] - union[0], union[3] - union[1]
    if s.get("fill") == "height":  # Buff: from the bottom edge to just under the top, as wide as the pose allows
        scale = min(w * (1 - 2 * margin) / uw, h * (1 - FILL_TOP) / uh)
    else:
        scale = min(w * (1 - 2 * margin) / uw, h * (1 - 2 * margin) / uh)
    nw, nh = max(1, round(uw * scale)), max(1, round(uh * scale))
    ox = (w - nw) // 2
    if s.get("fill") == "height":
        oy = h - nh
    elif s["anchor"] == "bottom":
        oy = h - nh - round(h * margin)
    else:
        oy = (h - nh) // 2
    hashes = []
    rendered = []
    for k, index in enumerate(picks):
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        part = raw[index].crop(union).resize((nw, nh), Image.LANCZOS)
        canvas.alpha_composite(part, (ox, oy))
        name = out_frames / f"frame_{k:04d}.png"
        canvas.save(name)
        hashes.append(sha256(name))
        rendered.append(canvas)
    preview_fps = fps or s["fps"] or 12
    duration = max(20, round(1000 / preview_fps))
    preview = folder(design) / item["id"] / "preview.webp"
    rendered[0].save(preview, save_all=True, append_images=rendered[1:], lossless=False, quality=85, duration=duration, loop=0)
    gif = folder(design) / item["id"] / "preview.gif"
    checker = []
    for im in rendered:
        bg = Image.new("RGBA", im.size, (54, 60, 74, 255))
        bg.alpha_composite(im)
        checker.append(bg.convert("RGB").resize((max(1, w // 2), max(1, h // 2))))
    checker[0].save(gif, save_all=True, append_images=checker[1:], duration=duration, loop=0)
    alpha_visible = [float((np.asarray(im)[..., 3] > 24).mean()) for im in rendered]
    item["processed"] = dict(frames=len(rendered), size=[w, h], fps=preview_fps, folder=env.rel(out_frames), preview=env.rel(preview),
                             preview_gif=env.rel(gif), crop=list(union), key=key, frame_sha256=hashes, scale=round(scale, 4),
                             coverage=dict(min=round(min(alpha_visible), 3), max=round(max(alpha_visible), 3)), t=now())
    if item.get("built"):  # the old build stays (export still has it) until the next build archives it
        item["rebuild_needed"] = True
    rows = _check_item(design, item)
    item["checks"] = dict(rows=rows, worst=max((r["status"] for r in rows), key=_RANK.get), t=now())
    save(design, data)
    return item


# ---------------------------------------------------------------- resource checks

CHECK_WORDS = {"ok": "通过", "warn": "注意", "fail": "不通过", "missing": "缺数据"}
FILL_TOP = 0.02    # a Buff leaves at most this much of the height above the head
FILL_MIN = 0.90    # below this share of the canvas height a Buff does not "fill the screen"
_RANK = {"ok": 0, "missing": 1, "warn": 2, "fail": 3}


def _check_item(design, item):
    """Checks of one item's source and frames against its kind's game format: transparency, canvas size, frame count,
    frame rate, enlargement, leftover key colour, subject cut by the canvas edge, encoder. Each row is ok / warn / fail /
    missing (no data: never reported as a pass)."""
    import numpy as np
    from PIL import Image
    s = spec(item["kind"])
    rows = []

    def add(name, status, detail):
        rows.append(dict(name=name, status=status, word=CHECK_WORDS[status], detail=detail))

    pr = item.get("probe") or {}
    p = item.get("processed")
    if item["kind"] == "buff" and pr.get("seconds") and pr["seconds"] > 4:
        add("时长", "warn", f"素材 {pr['seconds']:g} 秒，Buff 只有约 {s['frames']} 帧（{s['fps']} fps 约 {s['frames'] / s['fps']:.1f} 秒），"
                          "长视频会被抽稀，动作显得很快。用 --start/--end 截一段。")
    if not p:
        add("处理", "missing", "还没有处理成游戏帧：先运行 dnfmodel video process。")
        return rows
    files = sorted((env.WORK / p["folder"]).glob("frame_*.png"))
    if len(files) != p.get("frames"):
        add("帧文件", "fail", f"记录 {p.get('frames')} 帧，磁盘上只有 {len(files)} 帧。重新 process。")
        return rows
    w, h = s["size"]
    size = tuple(p.get("size") or ())
    if size != (w, h):
        add("画布尺寸", "warn", f"{size[0]}×{size[1]}，这类演出的已知画布是 {w}×{h}（用了 --size）。确认原版就是这个尺寸再打包。")
    else:
        add("画布尺寸", "ok", f"{w}×{h}")
    if s["frames"] and item["kind"] == "still" and len(files) != 1:
        add("帧数", "fail", f"一觉插图是单帧，现在 {len(files)} 帧。用 --frames 1 重新处理。")
    elif s["frames"] and len(files) != s["frames"]:
        add("帧数", "warn", f"{len(files)} 帧，已验证的 Buff 是 {s['frames']} 帧。")
    elif item["kind"] == "cutin":
        official = (item.get("built") or {}).get("official") or {}
        if official.get("frame_count"):
            add("帧数", "ok" if official["frame_count"] == len(files) else "fail", f"{len(files)} 帧，原版 {official['frame_count']} 帧")
        else:
            add("帧数", "missing", f"{len(files)} 帧。原版帧数要在打包时按目标 IMG 核对（build 会拒绝帧数不同的）。")
    else:
        add("帧数", "ok", f"{len(files)} 帧")
    if item["kind"] == "buff":
        fps = p.get("fps")
        add("帧率", "ok" if fps == s["fps"] else "warn", f"{fps:g} fps" + ("" if fps == s["fps"] else f"，已验证的 Buff 是 {s['fps']} fps"))
    crop = p.get("crop")
    if crop and len(crop) == 4:
        uw, uh = max(crop[2] - crop[0], 1), max(crop[3] - crop[1], 1)
        scale = p.get("scale") or min(size[0] * 0.92 / uw, size[1] * 0.92 / uh)
        add("清晰度", "warn" if scale > 1.5 else "ok",
            f"角色部分放大了约 {scale:.1f} 倍" + ("，可能发糊。尽量用更大的原素材。" if scale > 1.5 else ""))
    empty, opaque, edge, spill, tallest, widest = 0, 0, 0, 0.0, 0, 0
    fill_height = s.get("fill") == "height"
    for f in files:
        a = np.asarray(Image.open(f).convert("RGBA"))
        alpha = a[..., 3]
        visible = alpha > 24
        if not visible.any():
            empty += 1
            continue
        ys, xs = np.nonzero(visible)
        box = alpha[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        if (box > 240).mean() > 0.98:  # the subject fills its own bounding box: a rectangle of background came along
            opaque += 1
        tallest = max(tallest, int(ys.max() - ys.min() + 1))
        widest = max(widest, int(xs.max() - xs.min() + 1))
        # A Buff stands on the bottom edge on purpose; only the top and the sides cut it.
        if ys.min() == 0 or xs.min() == 0 or xs.max() == alpha.shape[1] - 1 or (
                not fill_height and ys.max() == alpha.shape[0] - 1):
            edge += 1
        rgb = a[..., :3].astype(np.int32)[visible]
        keys = np.array([[255, 0, 255], [0, 255, 0]])
        near = (np.abs(rgb[:, None, :] - keys[None]).sum(axis=2) < 90).any(axis=1)
        spill = max(spill, float(near.mean()))
    n = len(files)
    if empty == n:
        add("透明背景", "fail", "所有帧都是全透明，抠图把角色也抠掉了。换 --key 或调低 --tolerance。")
    elif opaque:
        add("透明背景", "warn", f"{opaque}/{n} 帧画面是不透明的方块，游戏里会带一块方形背景。素材背景要用纯色（推荐洋红）再抠。")
    else:
        add("透明背景", "ok", "每帧都有透明背景" + (f"，其中 {empty} 帧全透明（淡入淡出时正常）" if empty else ""))
    if spill > 0.005:
        add("抠图残留", "warn", f"可见像素里约 {spill * 100:.1f}% 接近洋红或绿色背景色，边缘可能有色边。对照预览看头发和半透明特效。")
    elif empty < n:
        add("抠图残留", "ok", "没有明显的背景色残留")
    if edge:
        where = "头顶或两侧" if fill_height else "画布边缘"
        add("画布边缘", "warn", f"{edge}/{n} 帧里角色碰到{where}，可能被裁掉。原素材四周留空，或调 --crop。")
    if fill_height and empty < n:
        share = tallest / size[1]
        if share >= FILL_MIN:
            add("顶满高度", "ok", f"人物最高占画面高度的 {share * 100:.0f}%")
        else:
            why = ("姿势横向展开，窄画面里只能整体缩小" if widest >= size[0] * 0.9
                   else "素材里人物没有从底边顶到上边，或者有大片透明光效把裁切范围撑大了")
            add("顶满高度", "warn", f"人物最高只占画面高度的 {share * 100:.0f}%（要 {FILL_MIN * 100:.0f}% 以上）：{why}。"
                                    "按 art-direction 重新生成竖向、收拢的姿势，或用 --crop 只框人物。")
    looked = item.get("looked") or {}
    things = "、".join(t.split("：")[0] for t in look_list(item["kind"]))
    if not looked or looked.get("frames") != p.get("frame_sha256"):
        add("看图确认", "missing", ("画面改过，要重新看" if looked else "还没看图")
            + f"：逐帧看{things}（清单见 plan 或 art-direction），再 dnfmodel video review。")
    elif looked.get("ok"):
        add("看图确认", "ok", f"已看：{looked.get('note') or '未写说明'}")
    else:
        add("看图确认", "fail", f"看到问题：{looked.get('note')}。重新生成或修改后再看；同一处最多试 2 次，之后交给玩家判断。")
    if item["kind"] == "buff":
        tool = Path(read_json(env.STATE / "providers.json", {}).get("video", {}).get("bink") or os.environ.get("DNFMODEL_RADVIDEO") or "")
        add("Bink 编码器", "ok" if tool.is_file() else "missing",
            "RAD Video Tools 已设置" if tool.is_file() else "没有 RAD Video Tools：可以先准备帧序列，编码要玩家自己安装后再 build。")
    return rows


def review(pid, item_id, ok, note):
    """The agent's own look at the processed frames (look_list): fingers, face, limbs, costume, text, edges, composition.
    Tied to the frame hashes: reprocessing makes it stale."""
    if not note or not note.strip():
        raise UserError("写一句看到了什么：--note \"两只手各五指、脸和设定一致、没有文字\"。")
    row, design = _design(pid)
    data = manifest(design)
    item = next((i for i in data["items"] if i["id"] == item_id), None)
    if not item:
        raise UserError(f"没有素材 {item_id}。用 dnfmodel video list 查看。")
    p = item.get("processed")
    if not p:
        raise UserError(f"{item_id} 还没有处理成游戏帧：先 dnfmodel video process，再看图。")
    item["looked"] = dict(ok=bool(ok), note=note.strip(), frames=p.get("frame_sha256"), t=now())
    rows = _check_item(design, item)
    item["checks"] = dict(rows=rows, worst=max((r["status"] for r in rows), key=_RANK.get), t=now())
    save(design, data)
    return dict(item=item_id, ok=bool(ok), note=item["looked"]["note"], rows=rows)


def check(pid, item_id=None):
    """Resource checks for one item or every item; saved on the item. Returns rows and the worst status per item."""
    row, design = _design(pid)
    data = manifest(design)
    chosen = [i for i in data["items"] if item_id in (None, i["id"])]
    if item_id and not chosen:
        raise UserError(f"没有素材 {item_id}。用 dnfmodel video list 查看。")
    out = []
    for item in chosen:
        rows = _check_item(design, item)
        worst = max((r["status"] for r in rows), key=_RANK.get, default="missing")
        item["checks"] = dict(rows=rows, worst=worst, t=now())
        out.append(dict(item=item["id"], kind=item["kind"], worst=worst, word=CHECK_WORDS[worst], rows=rows))
    save(design, data)
    return out


def check_text(results):
    lines = []
    for r in results:
        lines.append(f"{r['item']}（{SPECS[r['kind']]['label']}）：{r['word']}")
        lines += [f"  - {x['name']}：{x['word']}，{x['detail']}" for x in r["rows"]]
    return "\n".join(lines) or "还没有素材。"


# ---------------------------------------------------------------- building


def _official_img(img_path):
    from dnf_resources import read_npk
    from dnf_paths import require_game
    game = require_game()
    path = img_path.lower()
    parts = path.split("/")
    if parts[:2] == ["sprite", "character"]:
        candidates = sorted(game.glob(f"sprite_character_{parts[2]}_effect_cutin*.NPK")) or sorted(game.glob(f"sprite_character_{parts[2]}*.NPK"))
    elif parts[:2] == ["sprite", "interface"]:
        candidates = sorted(game.glob(f"sprite_interface_{parts[2]}*.NPK"))
    else:
        candidates = []
    for npk in candidates:
        for entry in read_npk(npk):
            if entry["path"].lower() == path:
                return dict(npk=npk.name, frame_count=entry.get("frame_count"), version=entry.get("version"))
    return None


# ---------------------------------------------------------------- is the target this project's own?
#
# A replacement only counts when its target is an official file of the project's class: an IMG or Buff video the client
# really has, named for this class. Anything else (not in the client, another class's file, no client to check against)
# is refused unless the agent passes --custom-path on purpose, the same flag audio uses for sound paths. Such a build is
# recorded with target_verified=False and never counts as done in the project's progress.

CUSTOM_HINT = ("确认是有意替换（例如玩家明确要改别的职业的文件）才加 --custom-path：结果会记为“目标未核对”，不算这个模块完成。"
               "否则用 dnfmodel video official --class <职业> 或工作台“游戏资源”换成本职业的原版文件。")


def _profession(design):
    """The project's class id like gunner_at, or None when the project has none yet."""
    from .audio import class_of
    try:
        return class_of(design)
    except UserError:
        return None


def _class_text(design, profession):
    row = next((r for r in read_json(env.REGISTRY, {}).get("projects", []) if design in (r.get("designs") or [r.get("id")])), {})
    name = row.get("class")
    return f"{name}（{profession}）" if name and profession else (profession or name or "未确定职业")


def _img_owner(path, profession):
    """True when the IMG belongs to this class, False when it belongs to another, None when it cannot be told.

    Cut-ins: sprite/character/<class folder>/effect/cutin/, where the folder is shared by both genders and the
    'at'-equipment side's files start with "at" (the workbench's rule). Awakening stills: the class's skillcutscene
    prefix from the workbench resource categories (ghostf_, atgunner_, fighter_ ...). The survey (extras.py) is asked
    first, because some official files do not follow those names (priest_redeemer_neo.img belongs to the female priest).
    """
    import re
    from . import extras
    if not profession:
        return None
    owner = extras.picture_owner(path)
    if owner:
        return owner == profession
    cls = profession.removesuffix("_at")
    at_side = profession.endswith("_at")
    parts = path.split("/")
    if len(parts) == 6 and parts[:2] == ["sprite", "character"] and parts[3:5] == ["effect", "cutin"]:
        stem = re.sub(r"^(\(\w+\))+", "", parts[5].removesuffix(".img"))
        return parts[2] == cls and stem.startswith("at") == at_side
    if path.startswith("sprite/interface/skillcutscene/"):
        try:
            import categories
        except ImportError:
            return None
        if profession not in categories.PREFIXES:
            return None
        return categories.portrait_of(path, profession)
    return None


def _check_img(design, img_path, custom_path):
    """(path, official entry or None, verified, problems). Refuses an unverified target unless custom_path."""
    from dnf_paths import GamePathError
    path = img_path.replace("\\", "/").strip().strip("/").lower()
    if not path.startswith("sprite/") or not path.endswith(".img") or ".." in path.split("/"):
        raise UserError(f"{img_path} 不是游戏 IMG 路径。应类似 sprite/character/gunner/effect/cutin/atgunner_mechanic_neo.img。")
    profession = _profession(design)
    problems = []
    try:
        official = _official_img(path)
        if not official:
            problems.append(f"客户端里没有 {path}，替换它不会有效果")
    except (GamePathError, UserError) as exc:
        official = None
        problems.append(f"没有可用的游戏客户端，无法核对 {path}（{exc}）")
    owner = _img_owner(path, profession)
    if owner is False:
        problems.append(f"{path} 不是本工程职业的文件。本工程是 {_class_text(design, profession)}，改它会换掉别的职业的演出")
    elif owner is None:
        problems.append(f"无法判断 {path} 属于哪个职业（只核对 effect/cutin 切入和 skillcutscene 插图）。本工程是 {_class_text(design, profession)}")
    if problems and not custom_path:
        raise UserError("；".join(problems) + "。" + CUSTOM_HINT)
    return path, official, not problems, problems


def _check_buff(design, buff_name, custom_path):
    """(official file name, verified, problems) for a Buff video. Refuses an unverified target unless custom_path."""
    from dnf_paths import GamePathError
    name = (buff_name or "").strip()
    if not name.lower().endswith(".bk2") or any(c in name for c in '/\\:') or name in (".bk2",) or name.startswith("."):
        raise UserError(f"{buff_name} 不是 Buff 视频文件名。应是原版文件名本身，例如 06_gunner_F_buf_meca.bk2，不带目录。")
    profession = _profession(design)
    prefix = BUFF_PREFIX.get(profession or "")
    problems = []
    try:
        rows = [r for r in official_names()["rows"] if r["folder"] == "Cutscene_buf"]
    except (GamePathError, UserError) as exc:
        rows = None
        problems.append(f"没有可用的游戏客户端，无法核对 {name}（{exc}）")
    if rows is not None:
        found = next((r["file"] for r in rows if r["file"].lower() == name.lower()), None)
        if not found:
            problems.append(f"客户端的 Video/Character/Cutscene_buf 里没有 {name}，替换它不会有效果")
        else:
            name = found
    owner_prefix = name.split("_", 1)[0] if "_" in name else ""
    owners = [k for k, v in BUFF_PREFIX.items() if v == owner_prefix]
    from . import extras
    surveyed = extras.buff_owner(name)
    if surveyed and surveyed == profession:
        pass
    elif surveyed:
        problems.append(f"{name} 不是本工程职业的 Buff 视频，它是 {surveyed} 的。本工程是 {_class_text(design, profession)}")
    elif not prefix:
        problems.append(f"还没有 {_class_text(design, profession)} 的 Buff 视频前缀，无法核对 {name} 是否属于本职业")
    elif owner_prefix != prefix:
        whose = f"前缀 {owner_prefix} 是 {'、'.join(owners)} 的 Buff" if owners else "文件名不是本职业的前缀"
        problems.append(f"{name} 不是本工程职业的 Buff 视频（{whose}）。本工程是 {_class_text(design, profession)}，"
                        f"它的 Buff 视频以 {prefix}_ 开头")
    if problems and not custom_path:
        raise UserError("；".join(problems) + "。" + CUSTOM_HINT)
    return name, not problems, problems


def _kept_frames(official, img_path, image, slot):
    """All frames of a still whose official file holds more than one picture: the new one at slot, the client's own elsewhere.

    One gunblader file shows two subclasses, one per frame, and the game needs both frames.
    """
    from PIL import Image
    from dnf_paths import require_game
    from dnf_resources import ImgArchive, read_npk
    npk = require_game() / official["npk"]
    entry = next(e for e in read_npk(npk) if e["path"].lower() == img_path.lower())
    with npk.open("rb") as stream:
        stream.seek(entry["offset"])
        archive = ImgArchive(stream.read(entry["length"]))
    out = []
    for k in range(archive.count):
        if k == slot:
            out.append(image)
            continue
        frame = archive.frames[k]
        while "link" in frame:
            frame = archive.frames[frame["link"]]
        if (frame["canvas_width"], frame["canvas_height"]) != image.size:
            raise UserError(f"原版第 {k} 帧画布 {frame['canvas_width']}×{frame['canvas_height']}，新素材 {image.width}×{image.height}，合不到一个文件里。"
                            f"用 dnfmodel video process … --size {frame['canvas_width']}x{frame['canvas_height']} 重新处理。")
        canvas = Image.new("RGBA", image.size, (0, 0, 0, 0))
        canvas.paste(archive.image(k).convert("RGBA"), (frame["x"], frame["y"]))
        out.append(canvas)
    return out


def _still_slot(img_path, count, slot):
    """Which frame of a several-picture still the new picture replaces: --slot-frame, else what the survey says."""
    from . import extras
    if slot is None:
        slot = extras.picture_slot(img_path)
    if slot is None:
        raise UserError(f"原版 {img_path} 有 {count} 帧，每帧是一张独立的插画，新素材只有 1 帧。"
                        f"加 --slot-frame <0–{count - 1}> 指明替换第几帧，其余帧会自动放本机客户端里的原图。")
    if not 0 <= slot < count:
        raise UserError(f"--slot-frame {slot} 超出范围：原版 {img_path} 只有 {count} 帧，从 0 数。")
    return slot


def _item_dir(design, item_id):
    meta = patch_data(design) or {}
    return (out_dir(design, meta) if meta else env.OUTPUT / design) / "video" / item_id


def target_key(built):
    """What a build replaces in the game: the IMG path, or buff:<file name> for a Buff video. None when not built."""
    if not built:
        return None
    if built.get("kind") == "buff" or built.get("target"):
        name = built.get("target") or Path(built.get("file") or "").name
        return f"buff:{name.lower()}" if name else None
    return (built.get("img_path") or "").lower() or None


def _archive(item_dir):
    """Move an item's current build files (report, NPK or .bk2, Bink stage) into old/<time>/ under the same folder, where
    export does not look. Nothing is deleted. Returns the archive's workspace-relative path, or None if there was nothing."""
    item_dir = Path(item_dir)
    kids = [c for c in item_dir.iterdir() if c.name != "old"] if item_dir.is_dir() else []
    if not kids:
        return None
    base = time.strftime("%Y%m%d-%H%M%S")
    for n in range(1, 10000):
        dest = item_dir / "old" / (base if n == 1 else f"{base}_{n:02d}")
        try:
            dest.mkdir(parents=True)
            break
        except FileExistsError:
            continue
    for c in kids:
        shutil.move(str(c), str(dest / c.name))
    return env.rel(dest)


def _unarchive(item_dir, archive):
    """Put an archived build back as the item's current build (the caller archived whatever was current first)."""
    src = env.WORK / archive
    if not src.is_dir():
        raise UserError(f"找不到之前的打包结果 {archive}，无法恢复。")
    Path(item_dir).mkdir(parents=True, exist_ok=True)
    for c in list(src.iterdir()):
        shutil.move(str(c), str(Path(item_dir) / c.name))
    src.rmdir()


def build(pid, item_id, img_path=None, buff_name=None, allow_count_mismatch=False, custom_path=False, slot_frame=None):
    """Pack a processed item for the game. The target is checked first (see _check_img / _check_buff).

    One target has one current replacement: building item B for a target item A already replaces archives A's build
    (old/<time>/ in A's folder; export skips it), and rebuilding an item archives its own previous build. Both are in
    the manifest's history, so `media undo` puts the earlier build back.
    """
    row, design = _design(pid)
    data = manifest(design)
    item = next((i for i in data["items"] if i["id"] == item_id), None)
    if not item or not item.get("processed"):
        raise UserError("先用 dnfmodel video process 处理这段素材。")
    kind = item["kind"]
    frames_dir = env.WORK / item["processed"]["folder"]
    files = sorted(frames_dir.glob("frame_*.png"))
    if not files:
        raise UserError(f"{item_id} 的帧文件不见了（{item['processed']['folder']}）。重新运行 dnfmodel video process {pid} {item_id}。")
    meta = patch_data(design) or {}
    out = _item_dir(design, item["id"])
    if kind in ("cutin", "still"):
        if not img_path:
            raise UserError("需要指定要替换的 IMG 路径，例如 sprite/character/gunner/effect/cutin/atgunner_mechanic_neo.img。可在工作台“游戏资源”里查。")
        img_path, official, verified, problems = _check_img(design, img_path, custom_path)
        count = (official or {}).get("frame_count") or 0
        slot = _still_slot(img_path, count, slot_frame) if kind == "still" and len(files) == 1 < count and not allow_count_mismatch else None
        if slot_frame is not None and slot is None:
            raise UserError("--slot-frame 只用于原版一个文件里有几张插画、而新素材只有 1 帧的一觉插图。"
                            + (f"{img_path} 原版 {count} 帧，新素材 {len(files)} 帧。" if count else "这个目标在客户端里读不到。"))
        if slot is not None:  # before anything is archived: a client problem must leave the current build alone
            from PIL import Image
            images = _kept_frames(official, img_path, Image.open(files[0]).convert("RGBA"), slot)
        elif official and official["frame_count"] and official["frame_count"] != len(files) and not allow_count_mismatch:
            raise UserError(f"原版 {img_path} 有 {official['frame_count']} 帧，新素材 {len(files)} 帧。"
                            f"用 dnfmodel video process {pid} {item_id} --frames {official['frame_count']} 重新抽帧。")
        key = img_path.lower()
    elif kind == "buff":
        if not buff_name:
            raise UserError("需要原版 Buff 视频文件名，例如 06_gunner_F_buf_meca.bk2。工作台“游戏资源”的 Buff 视频列表里能查到。")
        buff_name, verified, problems = _check_buff(design, buff_name, custom_path)
        key = f"buff:{buff_name.lower()}"
    else:
        raise UserError("这种素材只做展示，不打包进游戏。")
    # the checks passed: set aside this item's previous build and whatever other item currently replaces the same target
    self_before = dict(built=item.get("built"), archive=_archive(out)) if item.get("built") or out.is_dir() else None
    if self_before and not self_before["archive"]:
        self_before = None
    displaced = []
    for other in data["items"]:
        if other is not item and other.get("built") and target_key(other["built"]) == key:
            displaced.append(dict(item=other["id"], built=other["built"], archive=_archive(_item_dir(design, other["id"]))))
            other["built"] = None
    if kind in ("cutin", "still"):
        out.mkdir(parents=True, exist_ok=True)
        from PIL import Image
        from dnf_resources import read_npk, write_npk, write_v2, ImgArchive
        if slot is None:
            images = [Image.open(f).convert("RGBA") for f in files]
        w, h = images[0].size
        metadata = [dict(x=0, y=0, canvas_width=w, canvas_height=h) for _ in images]
        img = write_v2(images, metadata, preserve_links=False)
        stem = (meta.get("npk_stem") or f"A_{design}") + f"_{item['id']}"
        package = out / f"{stem}.NPK"
        package.write_bytes(write_npk([(img_path.lower(), img)]))
        entry = read_npk(package)[0]
        with package.open("rb") as stream:
            stream.seek(entry["offset"])
            archive = ImgArchive(stream.read(entry["length"]))
        same = all(archive.image(k).tobytes() == images[k].tobytes() for k in range(len(images)))
        report = dict(kind=kind, package=env.rel(package), sha256=sha256(package), img_path=img_path.lower(), frames=len(images),
                      official=official, readback_frames=archive.count, readback_pixels_identical=same, ingame_verified=False,
                      install_hint="放入游戏 ImagePacks2。只替换图片，演出时机由游戏原有技能决定。", built=now())
        if slot is not None:
            report["replaced_frame"] = slot
            report["kept_official_frames"] = [k for k in range(len(images)) if k != slot]
    else:
        out.mkdir(parents=True, exist_ok=True)
        stage = out / "bink"
        (stage / "frames").mkdir(parents=True)
        for f in files:
            shutil.copy2(f, stage / "frames" / f.name)
        from PIL import Image
        size = Image.open(files[0]).size
        man = dict(size=list(size), frames=len(files), fps=item["processed"]["fps"],
                   frame_sha256=[sha256(stage / "frames" / f.name) for f in files], target=buff_name)
        write_json(stage / "manifest.json", man)
        config = stage / "encode.json"
        tool = Path(read_json(env.STATE / "providers.json", {}).get("video", {}).get("bink") or os.environ.get("DNFMODEL_RADVIDEO") or "")
        if not tool.is_file():
            write_json(stage / "pending.json", dict(status="needs_encoder", target=buff_name, frames=len(files),
                                                    note="帧序列已准备好。安装 RAD Video Tools 后运行 dnfmodel video provider --bink <radvideo64.exe 路径>，再重新 build。"))
            report = dict(kind=kind, status="needs_encoder", staged=env.rel(stage), target=buff_name,
                          note="Bink 编码需要 RAD Video Tools（玩家自行从 RAD 官网获取）。帧序列和清单已就绪。", ingame_verified=False)
        else:
            import encode_buff  # the verified RAD encode-and-decode check used for the Claude gunner buff
            if not stage.resolve().is_relative_to(env.OUTPUT.resolve()):
                raise UserError("Bink 编码目录必须在工作区的 output 中。")
            write_json(config, dict(output=stage.resolve().relative_to(env.WORK.resolve()).as_posix()))
            result = encode_buff.encode(config, tool)
            movie = stage / "portrait.bik"
            final = out / buff_name
            shutil.copy2(movie, final)
            report = dict(kind=kind, status="encoded", file=env.rel(final), sha256=sha256(final), encode=result, target=buff_name,
                          install_hint=f"放入游戏 Video/Character/Cutscene_buf/{buff_name}，先备份原文件。", ingame_verified=False, built=now())
    report["target_verified"] = verified
    if not verified:
        report["target_problems"] = problems
        report["install_hint"] = ("目标未核对（--custom-path）：" + "；".join(problems) + "。不算这个模块完成，安装前先和玩家确认。"
                                  + (report.get("install_hint") or ""))
    if displaced:
        report["replaced_items"] = [d["item"] for d in displaced]
    write_json(out / "build_report.json", report)
    item["built"] = report
    item.pop("rebuild_needed", None)
    data.setdefault("history", []).append(dict(op="build", item=item["id"], target=key, self_before=self_before,
                                               displaced=displaced, t=now()))
    save(design, data)
    return report


# ---------------------------------------------------------------- replace and undo


def _find_op(data, ref):
    """The latest op (build or remove) not yet undone that matches an item id or a target (IMG path or Buff name)."""
    history = data.get("history") or []
    key = (ref or "").replace("\\", "/").strip().lower()
    for k in range(len(history) - 1, -1, -1):
        op = history[k]
        if op.get("op") not in ("build", "remove") or op.get("undone"):
            continue
        if not key or key in (op.get("item", "").lower(), op.get("target") or "", (op.get("target") or "").removeprefix("buff:")):
            return k, op
    return None, None


def undo(pid, ref=None):
    """Undo the latest build or removal (of one item or target, or of any). The game target gets back what it had before
    (an earlier build, or the original when there was none); the undone build is archived, never deleted."""
    row, design = _design(pid)
    data = manifest(design)
    index, op = _find_op(data, ref)
    if op is None:
        raise UserError("没有可以撤销的演出打包或删除。" if not ref else f"{ref} 没有可以撤销的打包或删除。用 dnfmodel media history {pid} 查看记录。")
    items = {i["id"]: i for i in data["items"]}
    lines = []
    if op["op"] == "build":
        item = items.get(op["item"])
        undone_archive = _archive(_item_dir(design, op["item"]))
        if item is not None:
            item["built"] = None
        before = op.get("self_before")
        if before and item is not None:
            _unarchive(_item_dir(design, op["item"]), before["archive"])
            item["built"] = before["built"]
            lines.append(f"{op['item']} 换回上一次的打包结果")
        for d in op.get("displaced") or []:
            other = items.get(d["item"])
            if other is None or not d.get("archive"):
                continue
            _archive(_item_dir(design, d["item"]))
            _unarchive(_item_dir(design, d["item"]), d["archive"])
            other["built"] = d["built"]
            lines.append(f"{d['item']} 重新成为 {op['target'].removeprefix('buff:')} 的替换")
        if not lines:
            lines.append(f"{op['target'].removeprefix('buff:')} 恢复为游戏原版（不再导出这一项）")
        record = dict(op="undo", undid=index, item=op["item"], archive=undone_archive, t=now())
    else:  # remove: the item comes back, with its build unless another item now replaces the same target
        removed = data.get("removed") or []
        item = next((i for i in removed if i["id"] == op["item"]), None)
        if item is None:
            raise UserError(f"找不到被删除的素材 {op['item']}。")
        data["removed"] = [i for i in removed if i is not item]
        built, archive = op.get("built"), op.get("archive")
        taken = built and any(target_key(i.get("built")) == target_key(built) for i in data["items"])
        item["built"] = None
        if built and archive and not taken:
            _archive(_item_dir(design, item["id"]))
            _unarchive(_item_dir(design, item["id"]), archive)
            item["built"] = built
        data["items"].append(item)
        lines.append(f"{item['id']} 已恢复" + ("，打包结果也恢复了" if item["built"] else ("；它原来的目标现在由别的素材替换，需要时重新 build" if taken else "")))
        record = dict(op="undo", undid=index, item=item["id"], t=now())
    op["undone"] = now()
    data.setdefault("history", []).append(record)
    save(design, data)
    return dict(item=op["item"], target=op.get("target"), notes=lines, text="已撤销：" + "；".join(lines) + "。文件都保留在工程里。")


def remove(pid, item_id):
    """Take an imported or generated item out of the project (wrong file, not wanted). Its source, frames and build are
    kept on disk; the build is archived so export no longer ships it. `media undo` brings it back."""
    row, design = _design(pid)
    data = manifest(design)
    item = next((i for i in data["items"] if i["id"] == item_id), None)
    if not item:
        raise UserError(f"没有素材 {item_id}。用 dnfmodel video list 查看。")
    archive = _archive(_item_dir(design, item_id)) if item.get("built") else None
    data["items"] = [i for i in data["items"] if i is not item]
    data.setdefault("removed", []).append(dict(item, removed=now()))
    data.setdefault("history", []).append(dict(op="remove", item=item_id, target=target_key(item.get("built")),
                                               built=item.get("built"), archive=archive, t=now()))
    save(design, data)
    return dict(item=item_id, archived=archive,
                text=f"已从工程里移除 {item_id}（文件都保留" + ("，打包结果已收起，导出时不再包含" if archive else "") + "）。可以用 media undo 恢复。")


def history(pid):
    row, design = _design(pid)
    rows = []
    for k, h in enumerate(manifest(design).get("history") or []):
        rows.append(dict(index=k, op=h.get("op"), item=h.get("item"), target=h.get("target"), t=h.get("t"), undone=h.get("undone"),
                         replaced_items=[d["item"] for d in h.get("displaced") or []] or None))
    return rows


BUFF_PREFIX = {"swordman": "01", "swordman_at": "02", "fighter_at": "03", "fighter": "04", "gunner": "05", "gunner_at": "06",
               "mage_at": "07", "mage": "08", "priest": "09", "priest_at": "10", "thief": "11", "knight": "12",
               "demoniclancer": "14", "gunblader": "15", "archer": "16", "imperialknight": "17"}


def official_names(class_id=None):
    """The client's Buff and awakening videos, read from the folder. Names only: the official files are encrypted."""
    from dnf_paths import require_game
    root = require_game().parent / "Video" / "Character"
    prefix = BUFF_PREFIX.get(class_id or "")
    if class_id and not prefix:
        raise UserError(f"还没有 {class_id} 的视频前缀。可省略 --class 列出全部。")
    rows = []
    for folder in ("Cutscene_buf", "Cutscene_rage", "Cutscene_buf_add"):
        base = root / folder
        if not base.is_dir():
            continue
        for f in sorted(base.glob("*.bk2")):
            if prefix and (folder == "Cutscene_buf_add" or not f.name.startswith(prefix + "_")):
                continue
            rows.append(dict(folder=folder, file=f.name, size=f.stat().st_size))
    return dict(root=str(root), class_id=class_id, rows=rows)


def listing(pid):
    row, design = _design(pid)
    return dict(project=row["id"], design=design, specs={k: dict(v, size=list(v["size"])) for k, v in SPECS.items()}, items=manifest(design)["items"])


# ---------------------------------------------------------------- progress

MODULE_KINDS = {"buff": ("buff",), "awakening_video": ("cutin", "awakening"), "awakening_art": ("still", "awakening_art")}


def _output_exists(item):
    """True when the item's game file was written and is still on disk: an encoded .bk2 or a built NPK."""
    built = item.get("built") or {}
    path = built.get("file") if item.get("kind") == "buff" else built.get("package")
    if item.get("kind") == "buff" and built.get("status") != "encoded":
        return False
    return bool(path) and (env.WORK / path).is_file()


def _workbench_buffs(design):
    """Buff assets registered in the workbench (design/<id>/workbench/buff.json) whose encode report exists."""
    assets = read_json(env.DESIGN / design / "workbench" / "buff.json", {}) or {}
    done = []
    for asset in assets.get("assets") or []:
        report = asset.get("encoding_report")
        if not report or (env.WORK / report).is_file():
            done.append(asset)
    return done


def _target_verified(design, item, profession):
    """Whether the built item's target was checked as this class's official file.

    Builds from before targets were checked carry no target_verified: they are judged now by the class rule alone
    (name prefix for a Buff, class folder or prefix for an IMG), which needs no client.
    """
    built = item.get("built") or {}
    if "target_verified" in built:
        return bool(built["target_verified"])
    if item.get("kind") == "buff":
        name = built.get("target") or Path(built.get("file") or "").name
        from . import extras
        surveyed = extras.buff_owner(name)
        if surveyed:
            return surveyed == profession
        prefix = BUFF_PREFIX.get(profession or "")
        return bool(prefix and name.startswith(prefix + "_"))
    return _img_owner((built.get("img_path") or "").lower(), profession) is True


def module_status(design):
    """{module: (status, detail)} for buff, awakening_video and awakening_art, from files that exist on disk.

    done: a game file was produced (.bk2 encoded, NPK built) for a verified target of this class, or a workbench Buff is
    registered with its encode report. A build for an unverified target (--custom-path) is listed but never counts.
    blocked: frames are ready but the Buff still waits for the RAD encoder. in_progress: material imported or processed.
    """
    items = manifest(design).get("items") or []
    profession = _profession(design) if any(i.get("built") for i in items) else None
    result = {}
    for module, kinds in MODULE_KINDS.items():
        mine = [i for i in items if i.get("kind") in kinds]
        built = [i for i in mine if _output_exists(i)]
        ready = [i for i in built if _target_verified(design, i, profession) and not i.get("rebuild_needed")]
        stale = [i for i in built if i.get("rebuild_needed")]
        unverified = len([i for i in built if not _target_verified(design, i, profession)])
        extra = _workbench_buffs(design) if module == "buff" else []
        waiting = [i for i in mine if (i.get("built") or {}).get("status") == "needs_encoder"]
        processed = [i for i in mine if i.get("processed")]
        note = f"{unverified} 项打包的目标未核对（不是本职业或客户端里没有），不计入完成。" if unverified else ""
        if stale:
            note += f"{len(stale)} 项重新处理过、还没重新打包（dnfmodel video build）。"
        if ready or extra:
            status = "done"
            detail = f"{len(ready) + len(extra)} 项已生成游戏文件" + (f"，共 {len(mine) + len(extra)} 项素材。" if mine else "。") + note
        elif waiting:
            status = "blocked"
            detail = f"{len(waiting)} 项帧序列已准备好，等 RAD Video Tools 编码成 .bk2（dnfmodel video provider --bink）。" + note
        elif mine:
            status = "in_progress"
            detail = f"{len(mine)} 项素材，处理好 {len(processed)} 项，" + (note or "还没打包。")
        else:
            status, detail = "todo", ""
        result[module] = (status, detail)
    return result
