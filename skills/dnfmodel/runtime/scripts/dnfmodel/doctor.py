"""Environment check for the agent: what works, what is missing and what to do, in player terms.

Core checks always run. Optional capabilities (audio, video, Bink) are reported only when asked for or when the project's
brief turns those modules on, so a player who wants no voice acting is never asked about an ElevenLabs key.
Exit codes follow the old launcher: 0 ready, 2 game path undecided, 3 runtime problem.
"""
from __future__ import annotations

import importlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from .common import env, projects, read_json

CORE_MODULES = ("PIL", "numpy", "scipy", "av")


def _check(name, ok, detail, fix=None, level="core"):
    return dict(name=name, ok=None if ok is None else bool(ok), detail=detail, fix=fix, level=level)


def _writable(folder):
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".write-test-", delete=True):
            pass
        return True, None
    except OSError as exc:
        return False, str(exc)


def skill_installs():
    home = Path.home()
    # dsh's own user install. The shared ~/.agents copy is listed once, with Codex.
    setting = os.environ.get("DSH_HOME", "")
    dsh = setting if setting.strip() else "~/.dsh"
    dsh_home = home if dsh == "~" else home / dsh[2:] if dsh.startswith(("~/", "~\\")) else Path(dsh).absolute()
    places = {"codex": [home / ".agents" / "skills" / "dnfmodel", Path(os.environ.get("CODEX_HOME") or home / ".codex") / "skills" / "dnfmodel"],
              "claude": [Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude") / "skills" / "dnfmodel"],
              "dsh": [dsh_home / "skills" / "dnfmodel"]}
    found = []
    for agent, paths in places.items():
        for path in paths:
            if (path / "SKILL.md").is_file():
                version = None
                try:
                    version = (path / "runtime" / "VERSION").read_text("utf-8").strip()
                except OSError:
                    pass
                found.append(dict(agent=agent, path=str(path), version=version))
    return found


def wanted_modules(project_id=None):
    try:
        from . import brief
    except ImportError:
        return set()
    try:
        rows = projects()
        ids = [project_id] if project_id else [p.get("current") or p["id"] for p in rows if p.get("stage") == "interview" or (env.DESIGN / (p.get("current") or p["id"]) / "brief.json").exists()]
        wanted = set()
        for ident in ids:
            try:
                wanted |= set(brief.modules(brief.load(ident)))
            except Exception:  # noqa: BLE001
                continue
        return wanted
    except Exception:  # noqa: BLE001
        return set()


def no_paid_voice(project_id=None):
    """Why no ElevenLabs key is needed, from the player's own answers (the project's brief, else their latest brief): they
    said no paid services, or their own audio files. None when nothing says so."""
    try:
        if project_id:
            paths = [env.DESIGN / project_id / "brief.json"]
        else:
            paths = sorted(env.DESIGN.glob("*/brief.json"), key=lambda p: (read_json(p, {}) or {}).get("updated", ""), reverse=True)[:1]
        for path in paths:
            data = read_json(path, {}) or {}
            said = {k: v.get("value") for k, v in (data.get("answers") or {}).items() if v.get("source") in ("user", "default")
                    and (v.get("source") == "user" or v.get("from"))}
            if said.get("audio.provider") == "elevenlabs":
                return None
            if said.get("budget.paid") == "none":
                return f"玩家说过不用收费服务（{path.parent.name}）"
            if said.get("audio.provider") == "local_files":
                return f"玩家用自己的音频文件（{path.parent.name}）"
    except Exception:  # noqa: BLE001 - an unreadable brief only means the usual advice
        return None
    return None


def run(focus=(), project_id=None):
    checks = []
    py_ok = sys.version_info >= (3, 11) and sys.maxsize > 2**32
    checks.append(_check("系统", os.name == "nt", f"{platform.system()} {platform.release()} {platform.machine()}",
                         None if os.name == "nt" else "游戏客户端和打包主要在 Windows 上验证。其他系统可以整理设定，但读取客户端需要 Windows 安装目录。"))
    checks.append(_check("Python", py_ok, f"{sys.version.split()[0]} {sys.executable}", "需要 64 位 Python 3.11 以上。"))
    missing = []
    for name in CORE_MODULES:
        try:
            importlib.import_module(name)
        except Exception:  # noqa: BLE001
            missing.append(name)
    checks.append(_check("依赖", not missing, "Pillow、NumPy、SciPy、PyAV 已就绪" if not missing else f"缺少 {'、'.join(missing)}",
                         "运行 dnfmodel setup 重新准备运行环境。"))
    ok, err = _writable(env.WORK)
    checks.append(_check("工作区", ok, f"{env.WORK}（{ {'env': '环境变量 DNFMODEL_HOME', 'dev': '开发仓库', 'config': '已保存的设置', 'default': '默认位置'}[env.WORK_SOURCE] }）",
                         None if ok else f"无法写入：{err}。用 dnfmodel workspace --set <可写目录> 换个位置。"))
    try:
        usage = shutil.disk_usage(env.WORK if env.WORK.exists() else env.WORK.anchor)
        free = usage.free / 2**30
        checks.append(_check("磁盘空间", free > 3, f"剩余 {free:.1f} GB", "一个完整工程连同中间图约需 1–3 GB，建议清理空间。"))
    except OSError:
        pass
    import dnf_paths
    game, candidates, game_msg = None, [], ""
    try:
        game = dnf_paths.resolve_game()
    except dnf_paths.GamePathError as exc:
        candidates, game_msg = [str(c) for c in exc.candidates], str(exc)
    if game:
        root = game.parent
        checks.append(_check("游戏客户端", True, str(game)))
        checks.append(_check("游戏音效", (root / "SoundPacks").is_dir(), str(root / "SoundPacks"), "客户端可能不完整。", level="audio"))
        checks.append(_check("游戏视频", (root / "Video" / "Character").is_dir(), str(root / "Video" / "Character"), "客户端可能不完整。", level="video"))
    elif candidates and dnf_paths.ENV in os.environ:
        checks.append(_check("游戏客户端", False, game_msg, "不需要玩家重新发路径：只在这次命令里去掉或改正这个环境变量后重试。"))
    elif candidates:
        checks.append(_check("游戏客户端", False, "找到多个客户端：" + "；".join(candidates), "请玩家选一个，然后运行 dnfmodel game --set <路径>。"))
    else:
        checks.append(_check("游戏客户端", False, game_msg or "没有找到",
                             "请玩家在 WeGame 打开 DNF 的“游戏安装目录”，复制资源管理器地址栏的路径发过来，然后运行 dnfmodel game --set <路径>。"))
    checks.append(_check("出图能力", None, "由当前 Agent 会话提供，程序无法检测。Agent 应自己确认能否看图和出图。",
                         "没有出图能力时，可以先完成需求访谈、角色设定和动作规划。", level="info"))
    image_cli = os.environ.get("DNF_IMAGE_CLI")
    if image_cli:
        checks.append(_check("外部出图工具", Path(image_cli).is_file(), image_cli, "DNF_IMAGE_CLI 指向的文件不存在。", level="info"))

    wanted = wanted_modules(project_id)
    focus = set(focus)
    if focus & {"audio", "all"} or wanted & {"voice", "sfx"}:
        from . import audio, secrets
        enc = audio.encoder()  # a real 0.1 s Ogg Vorbis encode, not a feature list
        if enc["ok"]:
            detail = enc["name"] + (f" {enc['path']}" if enc.get("path") else "") + ("" if enc["channels"] == 1 else "（双声道兼容模式）")
        else:
            detail = "没有能用的 Ogg Vorbis 编码器。已尝试：" + "；".join(enc["tried"])
        checks.append(_check("音频编码", enc["ok"], detail, enc.get("fix") or enc.get("note"), level="audio"))
        st = secrets.status("elevenlabs")
        cfg = audio.providers_config().get("audio", {})
        unpaid = no_paid_voice(project_id)
        if not st["configured"] and unpaid and cfg.get("provider") != "elevenlabs":
            # The player said no paid services (or their own files): the key is not missing, it is not wanted.
            checks.append(_check("ElevenLabs", None, f"未配置，也不需要：{unpaid}。不要让玩家去设置密钥。", level="audio"))
        else:
            checks.append(_check("ElevenLabs", st["configured"], f"已配置（{st['source']}）" if st["configured"] else "未配置",
                                 "需要时请玩家在自己的终端运行 dnfmodel secret set elevenlabs。也可以改用自己的音频文件。", level="audio"))
        if cfg.get("provider"):
            checks.append(_check("音频方式", True, cfg["provider"], level="audio"))
    if focus & {"video", "all"} or wanted & {"buff", "awakening_video", "awakening_art"}:
        from . import video
        cfg = video.providers_config()
        bink = cfg.get("bink") or os.environ.get("DNFMODEL_RADVIDEO")
        checks.append(_check("Bink 编码器", bool(bink and Path(bink).is_file()), bink or "未配置",
                             "Buff 视频需要 RAD Video Tools（玩家从 RAD 官网获取）。没有时仍可准备帧序列和预览。", level="video"))
        checks.append(_check("视频方式", True, cfg.get("provider") or "未设置（可在网页生成后导入）", level="video"))
        if cfg.get("provider") == "comfyui":
            url = (cfg.get("comfyui_url") or "http://127.0.0.1:8188").rstrip("/")
            try:
                with urllib.request.urlopen(url + "/system_stats", timeout=3):
                    reachable = True
            except OSError:
                reachable = False
            checks.append(_check("ComfyUI", reachable, url, "ComfyUI 没有运行。请玩家先启动它。", level="video"))
        ff = shutil.which("ffmpeg")
        checks.append(_check("ffmpeg", True, ff or "未安装（PyAV 可处理大多数视频）", level="video"))
    from . import craft
    new_way = craft.in_short()  # information only: the old way of drawing needs nothing of it
    if new_way:
        checks.append(_check("新工艺", *new_way, level="info"))
    checks.append(_check("Skill 安装", True, "；".join(f"{i['agent']} {i['version'] or ''} {i['path']}" for i in skill_installs()) or "未在用户目录找到（开发模式或项目内安装）", level="info"))
    core_failed = [c for c in checks if c["level"] == "core" and c["ok"] is False]
    game_missing = not game
    code = 3 if any(c["name"] in ("Python", "依赖", "工作区") for c in core_failed) else 2 if game_missing else 0
    # Optional capabilities never change the exit code (basic character work does not need them), but they are not
    # reported as ready when their own check failed.
    # An unconfigured ElevenLabs key only matters when the player chose ElevenLabs; their own files need no key.
    chosen_audio = (read_json(env.STATE / "providers.json", {}) or {}).get("audio", {}).get("provider")
    optional = [c["name"] for c in checks if c["level"] in ("audio", "video") and c["ok"] is False
                and (c["name"] != "ElevenLabs" or chosen_audio == "elevenlabs")]
    levels = {"audio", "video"} if "all" in focus else set(focus)
    asked = [c["name"] for c in checks if c["level"] in levels and c["ok"] is False and c["name"] in optional]
    if asked and code == 0:
        code = 4  # the caller asked about this capability: "not ready" must not look like success
    summary = {0: "环境就绪", 2: "需要游戏路径", 4: f"{'、'.join(asked)}还没就绪"}.get(code, "运行环境有问题")
    if optional and code != 4:
        summary += f"；{'、'.join(optional)}还没就绪（基础角色制作不受影响）"
    return dict(version=env.tool_version(), tool=str(env.TOOL), workspace=str(env.WORK), workspace_source=env.WORK_SOURCE,
                state=str(env.STATE), python=sys.executable, game=str(game) if game else None, game_candidates=candidates,
                modules_wanted=sorted(wanted), checks=checks, exit_code=code, optional_not_ready=optional, summary=summary)


def as_text(r):
    mark = {True: "✓", False: "✗", None: "·"}
    lines = [f"dnfmodel {r['version']}  {r['summary']}"]
    for c in r["checks"]:
        lines.append(f"{mark[c['ok']]} {c['name']}：{c['detail']}")
        if c["ok"] is False and c.get("fix"):
            lines.append(f"    → {c['fix']}")
    return "\n".join(lines)


def to_json(r):
    return json.dumps(r, ensure_ascii=False, indent=2)
