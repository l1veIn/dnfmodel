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
                 anchor="bottom", verified="Claude 女枪 Buff 已由玩家实机确认；其他职业沿用同一格式，未逐一实机验证。"),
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
        from .bible import _identity
        identity = _identity((env.DESIGN / design / "visual_bible.md").read_text("utf-8"))
    identity = identity.strip().rstrip("。") + "。" if identity.strip() else "（外观描述待补：先完成 dnfmodel bible。）"
    beats = beats or {
        "buff": ["起势：角色从下方抬头进入画面", "亮相：表情和标志动作，停留最久", "收势：回到可循环的姿态"],
        "cutin": ["入场：横向滑入或镜头推进", "定格：大幅特写，觉醒台词时刻", "离场：光效或速度线带出"],
        "still": ["单张构图：上半身特写，标志性表情和武器"],
        "closeup": ["特写：面部与标志物", "动作：一个代表性招式"],
    }[kind]
    w, h = s["size"]
    prompt = (f"{name}，{identity} 2D 动画角色演出，{len(beats)} 个镜头：" + "；".join(beats) +
              f"。画面 {w}x{h} 比例，镜头固定，角色完整不出画，"
              + ("纯色洋红 #FF00FF 背景，便于抠图，无文字无水印。" if s["background"] == "transparent" else "无文字无水印。"))
    keyframes = [dict(beat=b, file=f"keyframe_{i+1:02d}.png", note="与视觉设定一致，透明或纯洋红背景") for i, b in enumerate(beats)]
    doc = dict(kind=kind, label=s["label"], created=now(), spec=dict(s, size=list(s["size"])), beats=beats, prompt=prompt,
               keyframes=keyframes, import_hint=f"生成视频后：dnfmodel video import {row['id']} <文件> --kind {kind}",
               tips=["时长 2–4 秒即可，过长会在抽帧时压缩。",
                     "背景用纯色（推荐洋红），不要渐变或场景，方便抠成透明。",
                     "角色不要被画面边缘裁掉，留出四周空白。",
                     "首帧和末帧接近时，Buff 循环更自然。"])
    out = folder(design) / f"{kind}_plan.json"
    write_json(out, doc)
    md = [f"# {s['label']} · {name}", "", f"游戏格式：{s['format']}，画布 {w}×{h}。{s['verified']}", "", "## 分镜", ""]
    md += [f"{i+1}. {b}" for i, b in enumerate(beats)]
    md += ["", "## 提示词", "", prompt, "", "## 关键帧", ""] + [f"- {k['file']}：{k['beat']}" for k in keyframes]
    md += ["", "## 做好以后", "", doc["import_hint"], ""] + [f"- {t}" for t in doc["tips"]]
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
    ident = f"{kind}_{len([i for i in data['items'] if i['kind'] == kind]) + 1:02d}"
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


def providers_config():
    return read_json(env.STATE / "providers.json", {}).get("video", {})


def is_paid(name, cfg=None):
    """Mock never costs money. Any other provider costs money when the player marked the video setting as paid."""
    cfg = providers_config() if cfg is None else cfg
    return name != "mock" and (name in INHERENTLY_PAID or bool(cfg.get("paid")))


def generate(pid, kind, prompt=None, provider_name=None, image=None, seconds=4, confirm_paid=False, estimate_usd=None,
             confirm_no_estimate=False):
    row, design = _design(pid)
    s = spec(kind)
    cfg = providers_config()
    name = provider_name or cfg.get("provider") or "mock"
    adapter = ADAPTERS.get(name)
    if adapter is None:
        raise UserError("未知的视频方式。可用：command、comfyui、mock；也可以在网页生成后用 video import 导入。")
    paid = is_paid(name, cfg)
    policy = None
    if paid:  # one guard before any adapter: no request, subprocess or file is touched when it refuses
        policy = secrets.require_paid_ok(design, row["id"], name, confirm_paid, estimate_usd, f"{s['label']} {seconds:g} 秒",
                                         confirm_no_estimate=confirm_no_estimate)
    prompt = prompt or read_json(folder(design) / f"{kind}_plan.json", {}).get("prompt") or f"{row['name']} {s['label']}"
    with unique_path(folder(design) / "sources", f"{kind}_{name}", ".mp4") as out:
        meta = adapter(cfg, prompt, image, out, seconds, s)
        if not out.is_file():
            raise UserError(f"{name} 没有写出视频文件。")
    if paid:
        cost = dict(kind="video", provider=name, seconds=seconds, estimate_only=True, note="以服务商账单为准")
        if estimate_usd is not None:
            cost["estimate_usd"] = float(estimate_usd)
        append_jsonl(env.DESIGN / design / "costs.jsonl", cost)
        if policy and policy.get("note"):
            meta = dict(meta, budget_note=policy["note"])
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
    result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
    if result.returncode or not Path(out).is_file():
        raise UserError(f"视频命令失败（{result.returncode}）：{(result.stderr or result.stdout)[-400:]}")
    return dict(command=args[0])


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


# Every way to make a clip. generate() runs the paid guard before calling any of these; add new ones here only.
ADAPTERS = {"mock": lambda cfg, prompt, image, out, seconds, s: _mock_clip(out, s, seconds),
            "command": lambda *a: _run_command(*a), "comfyui": lambda *a: _run_comfyui(*a)}
INHERENTLY_PAID = frozenset()  # hosted video APIs added later belong here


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
    scale = min(w * (1 - 2 * margin) / uw, h * (1 - 2 * margin) / uh)
    nw, nh = max(1, round(uw * scale)), max(1, round(uh * scale))
    ox = (w - nw) // 2
    oy = h - nh - round(h * margin) if s["anchor"] == "bottom" else (h - nh) // 2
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
                             preview_gif=env.rel(gif), crop=list(union), key=key, frame_sha256=hashes,
                             coverage=dict(min=round(min(alpha_visible), 3), max=round(max(alpha_visible), 3)), t=now())
    item["built"] = None
    save(design, data)
    return item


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
    prefix from the workbench resource categories (ghostf_, atgunner_, fighter_ ...).
    """
    import re
    if not profession:
        return None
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
    if not prefix:
        problems.append(f"还没有 {_class_text(design, profession)} 的 Buff 视频前缀，无法核对 {name} 是否属于本职业")
    elif owner_prefix != prefix:
        whose = f"前缀 {owner_prefix} 是 {'、'.join(owners)} 的 Buff" if owners else "文件名不是本职业的前缀"
        problems.append(f"{name} 不是本工程职业的 Buff 视频（{whose}）。本工程是 {_class_text(design, profession)}，"
                        f"它的 Buff 视频以 {prefix}_ 开头")
    if problems and not custom_path:
        raise UserError("；".join(problems) + "。" + CUSTOM_HINT)
    return name, not problems, problems


def build(pid, item_id, img_path=None, buff_name=None, allow_count_mismatch=False, custom_path=False):
    """Pack a processed item for the game. The target is checked first (see _check_img / _check_buff)."""
    row, design = _design(pid)
    data = manifest(design)
    item = next((i for i in data["items"] if i["id"] == item_id), None)
    if not item or not item.get("processed"):
        raise UserError("先用 dnfmodel video process 处理这段素材。")
    kind = item["kind"]
    frames_dir = env.WORK / item["processed"]["folder"]
    files = sorted(frames_dir.glob("frame_*.png"))
    meta = patch_data(design) or {}
    out = (out_dir(design, meta) if meta else env.OUTPUT / design) / "video" / item["id"]
    if kind in ("cutin", "still"):
        if not img_path:
            raise UserError("需要指定要替换的 IMG 路径，例如 sprite/character/gunner/effect/cutin/atgunner_mechanic_neo.img。可在工作台“游戏资源”里查。")
        img_path, official, verified, problems = _check_img(design, img_path, custom_path)
        out.mkdir(parents=True, exist_ok=True)
        if official and official["frame_count"] and official["frame_count"] != len(files) and not allow_count_mismatch:
            raise UserError(f"原版 {img_path} 有 {official['frame_count']} 帧，新素材 {len(files)} 帧。"
                            f"用 dnfmodel video process {pid} {item_id} --frames {official['frame_count']} 重新抽帧。")
        from PIL import Image
        from dnf_resources import read_npk, write_npk, write_v2, ImgArchive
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
    elif kind == "buff":
        if not buff_name:
            raise UserError("需要原版 Buff 视频文件名，例如 06_gunner_F_buf_meca.bk2。工作台“游戏资源”的 Buff 视频列表里能查到。")
        buff_name, verified, problems = _check_buff(design, buff_name, custom_path)
        out.mkdir(parents=True, exist_ok=True)
        stage = out / "bink"
        if stage.exists():
            shutil.rmtree(stage)
        (stage / "frames").mkdir(parents=True)
        for f in files:
            shutil.copy2(f, stage / "frames" / f.name)
        from PIL import Image
        size = Image.open(files[0]).size
        man = dict(size=list(size), frames=len(files), fps=item["processed"]["fps"],
                   frame_sha256=[sha256(stage / "frames" / f.name) for f in files], target=buff_name)
        write_json(stage / "manifest.json", man)
        config = stage / "encode.json"
        tool =Path(read_json(env.STATE / "providers.json", {}).get("video", {}).get("bink") or os.environ.get("DNFMODEL_RADVIDEO") or "")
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
    else:
        raise UserError("这种素材只做展示，不打包进游戏。")
    report["target_verified"] = verified
    if not verified:
        report["target_problems"] = problems
        report["install_hint"] = ("目标未核对（--custom-path）：" + "；".join(problems) + "。不算这个模块完成，安装前先和玩家确认。"
                                  + (report.get("install_hint") or ""))
    write_json(out / "build_report.json", report)
    item["built"] = report
    save(design, data)
    return report


BUFF_PREFIX = {"swordman": "01", "swordman_at": "02", "fighter_at": "03", "fighter": "04", "gunner": "05", "gunner_at": "06",
               "mage_at": "07", "mage": "08", "priest": "09", "priest_at": "10", "thief": "11", "knight": "12",
               "demoniclancer": "14", "gunblader": "15", "archer": "16"}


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
        ready = [i for i in built if _target_verified(design, i, profession)]
        unverified = len(built) - len(ready)
        extra = _workbench_buffs(design) if module == "buff" else []
        waiting = [i for i in mine if (i.get("built") or {}).get("status") == "needs_encoder"]
        processed = [i for i in mine if i.get("processed")]
        note = f"{unverified} 项打包的目标未核对（不是本职业或客户端里没有），不计入完成。" if unverified else ""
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
