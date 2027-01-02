"""Which way to draw a new character, and where the new way keeps its data.

The new way (the video workflow) records the original motion with a model on this computer and turns the recording into 1x
pixels; the old way draws frame by frame. Which one a computer can do is the program's own answer (``h3 判断 --json``, read
only); this module turns it into a recommendation and a sentence for the player. "Not possible here" is an ordinary answer.

The program ships in the skill (``h3/``) and is never written to. The player's part (settings, characters and about 40 GB of
downloads) is a data folder. Nobody has to choose it: until something has to be written it is only a suggestion, and the first
command that writes creates it (see h3.py). It is then kept in ``<workspace>/.local/craft.json``. ``DNFMODEL_CRAFT_KIT``
names another one for a single run; ``none`` = act as if the new way did not exist.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import NamedTuple

import dnfmodel_env as env
from .common import UserError, emit, norm, projects, read_json, write_json

FOLDER = "DNF新工艺工具包"
ENTRY, MARK, SETTINGS = "新工艺.py", "引擎/版本.txt", "配置.json"
COMMAND = "dnfmodel h3"
H3_LOCAL, H3_CLOUD, RESUME_LEGACY = "h3_local", "h3_cloud", "resume_legacy"
NEW, OLD = "new", "old"
CLOUD_NEXT = 'pudding_cloud(action="quote")'
CLOUD_ACTION = "quote_pudding_cloud"
CLOUD_TIP = "推荐使用【布丁云】云端 H3 渲染（无需本地高配显卡，也不用下载约 37GB 本地模型），请先查询布丁点余额与本次试录/全套预估点数，经你确认后再开始。"
ROOM = 60e9     # bytes: the downloads while they are being installed (45 GB) and the first characters
LONGEST = 180   # characters: the program's own files in the folder must stay below Windows' 260


def config_path():
    return env.WORK / ".local" / "craft.json"


def register(add):
    sp = add("craft", cmd_craft, "判断新角色走本地 H3（h3_local）还是布丁云 H3（h3_cloud），或续做已有工程，只读")
    sp.add_argument("--role", help="目标职业，玩家怎么叫就怎么写")
    sp.add_argument("--name", help="角色名或工程 ID。已经做过的按原来的工艺接着做")
    sp.add_argument("--prefer", choices=[H3_LOCAL, H3_CLOUD, NEW, OLD], help="玩家点名要的工艺")
    place = sp.add_mutually_exclusive_group()
    place.add_argument("--set", metavar="文件夹", help="新工艺的数据（设置、角色、约 40GB 的模型）改放这里。不设会自动挑一个盘")
    place.add_argument("--forget", action="store_true", help="取消登记（不删里面的东西）")
    return sp


# ---------------------------------------------------------------- the program


def has_program(folder):
    return (Path(folder) / ENTRY).is_file()


is_kit = has_program


def bundled():
    """The copy that came with this dnfmodel: in the skill folder, both in the repository and installed."""
    return next((p for p in (env.TOOL / "skills" / "dnfmodel" / "h3", env.TOOL.parent / "h3") if has_program(p)), None)


def version_of(folder):
    """() for a toolkit from before the mark existed: older than any other."""
    try:
        return tuple(int(n) for n in re.findall(r"\d+", (Path(folder) / MARK).read_text("utf-8-sig"))[:3])
    except (OSError, ValueError):
        return ()


def program(place):
    """The newer of the bundled program and the one in the data folder. The latter only when the player put the folder there
    on purpose: a folder that was merely found is data, its code is not run."""
    ours = bundled()
    if place.path and place.source in ("env", "registered") and has_program(place.path):
        if not ours or version_of(place.path) > version_of(ours):
            return place.path
    return ours


# ---------------------------------------------------------------- the data folder


class Place(NamedTuple):
    path: Path | None
    source: str          # env, registered, found, suggested, none
    gone: bool = False   # registered, but not there now: an unplugged drive, or the player moved it


def is_data(folder):
    return any((Path(folder) / n).exists() for n in (SETTINGS, "工作区", ENTRY))


def registered():
    try:
        saved = read_json(config_path(), {})
    except (UserError, OSError):
        return None
    value = (saved.get("home") or saved.get("toolkit")) if isinstance(saved, dict) else None  # toolkit: up to 0.5
    return Path(value) if isinstance(value, str) and value else None


def _disk_kind(root):
    """(is it an SSD, is it a USB disk), asked without administrator rights. None = Windows does not say."""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    handle = k.CreateFileW(f"\\\\.\\{root[:2]}", 0, 3, None, 3, 0, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        return None, False

    def ask(prop, size):  # IOCTL_STORAGE_QUERY_PROPERTY
        query, answer, got = (ctypes.c_ulong * 3)(prop), (ctypes.c_ubyte * size)(), ctypes.c_ulong()
        ok = k.DeviceIoControl(ctypes.c_void_p(handle), 0x2D1400, query, 12, answer, size, ctypes.byref(got), None)
        return bytes(answer) if ok else None
    try:
        seek, device = ask(7, 12), ask(0, 1024)  # StorageDeviceSeekPenaltyProperty, StorageDeviceProperty (BusType)
        return None if seek is None else not seek[8], bool(device) and int.from_bytes(device[28:32], "little") == 7
    finally:
        k.CloseHandle(ctypes.c_void_p(handle))


def drives():
    """[(root, free bytes, SSD or None, USB)] of the fixed disks."""
    import dnf_paths
    rows = []
    for root in dnf_paths._drive_roots():
        try:
            rows.append((str(root), shutil.disk_usage(root).free, *_disk_kind(str(root))))
        except OSError:
            continue
    return rows


def suggest(rows=None):
    """Where the data folder goes when nobody chose. The fixed disk with the most room; but every take reads all the models
    (35 GB) again, so among those with enough room an SSD comes before a hard disk, and a USB disk last."""
    rows = drives() if rows is None else rows
    if not rows:
        return Path.home() / FOLDER
    enough = [r for r in rows if r[1] >= ROOM]
    best = max(enough, key=lambda r: (not r[3], r[2] is not False, r[1])) if enough else max(rows, key=lambda r: r[1])
    return Path(best[0]) / FOLDER


def locate():
    """The data folder, whether it exists or not."""
    forced = (os.environ.get("DNFMODEL_CRAFT_KIT") or "").strip()
    if forced:
        return Place(None, "none") if forced.lower() == "none" else Place(Path(forced).expanduser().resolve(), "env")
    saved = registered()
    if saved:
        return Place(saved, "registered", gone=not saved.is_dir())
    rows, home = drives(), Path.home()
    for base in dict.fromkeys([env.WORK.parent, Path(env.WORK.anchor), *(Path(r[0]) for r in rows), home, home / "Desktop",
                               home / "Documents", home / "Downloads"]):
        if is_data(base / FOLDER):
            return Place(base / FOLDER, "found")
    return Place(suggest(rows), "suggested")


def game_path():
    """The game folder dnfmodel already knows, or None."""
    import dnf_paths
    try:
        return dnf_paths.resolve_game()
    except (dnf_paths.GamePathError, OSError):
        return None


def adopt(home):
    """Keep this data folder from now on, and give a new one its settings: everything automatic, the known game path filled in."""
    settings, ours = home / SETTINGS, bundled()
    if not settings.exists() and ours:
        sample, game = read_json(ours / "配置.示例.json"), game_path()
        sample.update({"游戏ImagePacks2": game.as_posix()} if game else {})
        write_json(settings, sample)
    write_json(config_path(), dict(schema=2, home=str(home)))


def choose(folder):
    """The data folder for ``craft --set``: the folder itself when it is new, empty or already ours, else one of our own in it."""
    path = Path(os.path.expandvars(str(folder).strip().strip('"'))).expanduser()
    if not path.is_absolute():
        raise UserError("要写完整的路径，从盘符开始写。没有改动登记。")
    path = path.resolve()
    if path.is_file():
        raise UserError(f"{path} 是一个文件，不是文件夹。没有改动登记。")
    if path == Path(path.anchor) or path.is_dir() and not is_data(path) and any(path.iterdir()):
        path /= FOLDER
    ours, game = bundled(), game_path()
    for inside, what in ((ours and ours.parent, "dnfmodel 自己的安装目录，升级时会被整个换掉"), (game and game.parent, "游戏目录")):
        if inside and path.is_relative_to(inside.resolve()):
            raise UserError(f"不能放在 {inside} 里：这是{what}。换一个位置。没有改动登记。")
    if len(str(path)) > LONGEST:
        raise UserError(f"这个位置的路径太长（{len(str(path))} 个字，最多 {LONGEST} 个），换个短一点的。没有改动登记。")
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".写得进吗"
        probe.write_text("", "utf-8")
        probe.unlink()
    except OSError as exc:
        raise UserError(f"{path} 写不进去（{exc.strerror or exc}）。换一个位置，或让玩家允许写这个文件夹。没有改动登记。") from exc
    return path


# ---------------------------------------------------------------- asking the program


def environ(home):
    """What the program has to know: where the data is, and how its commands are written here."""
    out = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "PATCH_ID", "XGY_ROLE", "XGY_BOOT", "XGY_PORT")}
    out.update(XGY_HOME=str(home), XGY_SAY=COMMAND, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    game = game_path()
    if game:
        out["XGY_GAME"] = str(game)
    return out


def ask(where, home, role=None):
    """The program's verdict. Returns (answer, None) or (None, why)."""
    command = [sys.executable, "-X", "utf8", str(where / ENTRY), "判断", *(["--职业", role] if role else []), "--json"]
    try:
        r = subprocess.run(command, env=environ(home), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=90)
        answer = json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired):
        return None, "没有响应"
    except (ValueError, IndexError):
        return None, "自检没有通过：" + ((r.stderr or r.stdout).strip().splitlines() or ["没有输出"])[-1][:200]
    if not isinstance(answer, dict) or answer.get("schema") != 1 or "verdict" not in answer.get("gpu", {}):
        return None, "回答看不懂，可能版本不一致"
    return answer, None


def _existing(name):
    """(project ID, whether the ID itself was given). Project names read like “女魔法师改甲”, so a part of the name counts."""
    key = norm(name)
    hits = []
    for row in projects():
        if norm(row["id"]) == key:
            return row["id"], True
        fields = [norm(v) for v in (row.get("name"), row.get("character"), *row.get("aliases", [])) if v]
        if key in fields or (len(key) > 1 and any(key in v for v in fields)):
            hits.append(row["id"])
    return "、".join(hits) or None, False


def _cloud_reason(gpu_text, prefix=""):
    base = (gpu_text or "").replace("这次改用逐帧画，用法和以前一样。", "").replace("这次改用逐帧画。", "").strip()
    if "布丁云" not in base:
        base = (base + " " if base else "") + CLOUD_TIP
    return prefix + base


def judge(role=None, name=None, prefer=None):
    place = locate()
    where = program(place) if place.path and os.name == "nt" else None
    out = dict(ok=True, route=H3_CLOUD, reason="", tell_player=True, trial=False, needs_consent=False,
               cloud_available=True, requires_cloud_consent=False, next_action=None,
               fixes=[], warnings=[], gpu=None, job=None, setup=None, next=None, project=None,
               prefer=prefer, ambiguous=False, command=COMMAND,
               home=dict(path=str(place.path) if place.path else None, exists=bool(place.path) and place.path.is_dir(), source=place.source),
               program=dict(path=str(where), version=".".join(map(str, version_of(where))) or None) if where else None)

    def done(route, reason, **more):
        out["cpu"] = {"offline": ["extras", "fx atlas", "fx plan", "control"],
                      "with_client": ["fx preview", "fx build", "control --render"],
                      "generates_character_art": False, "needs_external_toolkit": False}
        out.update(route=route, reason=reason, **more)
        return out

    def answer_now():
        return ask(where, suggest() if place.gone else place.path, role)

    old, exact = _existing(name) if name else (None, False)
    want_h3 = prefer in (NEW, H3_LOCAL, H3_CLOUD)
    if old and prefer is None and not exact and where:
        answer, _ = answer_now()
        if any(norm(r["name"]) == norm(name) for r in (answer or {}).get("roles", [])):
            return done(RESUME_LEGACY, f"“{name}”有两份：已有工程 {old}，和新工艺里的“{name}”。你想接着做哪一份？",
                        project=old, ambiguous=True, next_action="ask_which_project")
    if old and not want_h3:
        return done(RESUME_LEGACY, f"“{name}”已有旧工程 {old}，按原来的工艺接着做。",
                    project=old, tell_player=False, next_action="resume_legacy")
    if old:
        out["warnings"].append(f"“{name}”已有旧工程 {old}。新工艺会另起一份重做，旧工程不动，先跟玩家说清楚。")
    if prefer == OLD:
        return done(OLD, "按你点名的逐帧旧工艺做。", cloud_available=True, requires_cloud_consent=False,
                    tell_player=False, next_action="legacy_manual")
    if not where:
        why = ("当前系统不是 Windows，本机无法直接运行本地 H3 模型。" if os.name != "nt"
               else "本次已禁用本地 H3 环境。" if not place.path
               else "本地 H3 程序不完整（可重新安装 dnfmodel 修复）。")
        return done(H3_CLOUD, f"{why}{CLOUD_TIP}", cloud_available=True, requires_cloud_consent=True,
                    next_action=CLOUD_ACTION, next=CLOUD_NEXT, tell_player=True)
    answer, why = answer_now()
    if not answer:
        return done(H3_CLOUD, f"本机 H3 自检未通过（{why}）。{CLOUD_TIP}", cloud_available=True,
                    requires_cloud_consent=True, next_action=CLOUD_ACTION, next=CLOUD_NEXT, tell_player=True)
    gpu, job, setup = answer["gpu"], answer.get("job"), answer.get("setup") or {}
    out.update(gpu=gpu, job=job, setup=None if place.gone else setup, fixes=list(answer.get("fixes") or []))
    if place.gone:
        out["fixes"] = [f for f in out["fixes"] if "盘只剩" not in f["problem"]]  # that was about the suggested place
        out["fixes"].insert(0, dict(problem=f"登记的数据文件夹找不到了：{place.path}", blocking=True, fix="它在移动硬盘上就先接好硬盘。搬过家就运行 "
                                    "dnfmodel craft --set 新位置。确定不要了就运行 dnfmodel craft --forget，会换个位置重新下载"))
    able = gpu["verdict"] != "insufficient"
    mine = next((r for r in answer.get("roles", []) if name and norm(r["name"]) == norm(name)), None)
    if mine:
        if not able:
            out["warnings"].append("这台电脑跑不动本地视频模型，录新动作可改用布丁云；已有帧和打包都能在本机继续。")
            return done(H3_CLOUD, _cloud_reason(gpu["text"], f"“{name}”是新工艺角色；"),
                        project=mine["name"], cloud_available=True, requires_cloud_consent=True,
                        next_action=CLOUD_ACTION, next=f"{COMMAND} 进度 {mine['name']}", tell_player=True)
        return done(H3_LOCAL, f"“{name}”就是用新工艺做的，接着做。", project=mine["name"],
                    cloud_available=True, requires_cloud_consent=False,
                    next_action="h3_local_continue", next=f"{COMMAND} 进度 {mine['name']}", tell_player=False)
    if job and job["status"] != "ready":
        out["warnings"].append(f"{job['text']}。")
    if not job:
        out["warnings"].append("没有给职业，资料是否齐全还没判断。加上 --role 再判断一次。")
    if prefer == H3_CLOUD or not able:
        prefix = "按你点名使用布丁云 H3 工艺。" if prefer == H3_CLOUD else ""
        return done(H3_CLOUD, _cloud_reason(gpu["text"], prefix), cloud_available=True,
                    requires_cloud_consent=True, next_action=CLOUD_ACTION, next=CLOUD_NEXT, tell_player=True)
    out["trial"] = gpu["verdict"] != "ok"
    reason = ("按你点名的本地 H3 新工艺做。" if prefer in (NEW, H3_LOCAL) else "") + gpu["text"]
    install = (setup.get("install") or {}).get("status")
    if place.gone:
        return done(H3_LOCAL, reason + "也可以直接选择【布丁云】免下载云端渲染。", cloud_available=True,
                    requires_cloud_consent=False, next_action="fix_missing_home")
    if setup.get("ready"):
        reason += "本机可免费运行本地 H3；如果想更快出片，也可以随时选择【布丁云】云端渲染。"
        step = f"{COMMAND} 新建 {''.join((name or '角色名').split())} --职业 {job['name'] if job else '职业'} --英文 英文名"
        action = "h3_local_new"
    elif install == "running":
        reason, step, action = reason + setup["install"]["text"], f"{COMMAND} 安装 --进度", "h3_local_install_progress"
    elif setup.get("consented"):
        reason += "上次的下载还没完，接着下就行；也可以选择【布丁云】免下载更快渲染。"
        step, action = f"{COMMAND} 安装 --同意 --后台", "h3_local_install_resume"
    else:
        out["needs_consent"] = True
        reason += (f"本机可免费运行本地 H3：第一次用要先下载约 {setup.get('download_gb', '?')}GB"
                   f"（100M 宽带约 {setup.get('minutes_100m', '?')} 分钟），你同意以后才开始；"
                   "也可以选择【布丁云】免下载、更快云端渲染。")
        step, action = f"{COMMAND} 安装", "h3_local_install"
    return done(H3_LOCAL, reason, cloud_available=True, requires_cloud_consent=False, next_action=action, next=step)


def in_short():
    """(True, or None when this computer cannot do it locally; one line) for ``dnfmodel doctor``. None when there is nothing to say."""
    place = locate()
    where = program(place) if place.path and os.name == "nt" else None
    if not where:
        return None
    answer, why = ask(where, suggest() if place.gone else place.path)
    if not answer:
        return None, f"现在判断不了（{why}），可直接使用布丁云端 H3 渲染。"
    able, setup = answer["gpu"]["verdict"] != "insufficient", answer.get("setup") or {}
    if not able:
        return None, _cloud_reason(answer["gpu"]["text"])
    state = (f"登记的数据文件夹找不到了：{place.path}" if place.gone else "要用的都装好了。" if setup.get("ready")
             else setup["install"]["text"].splitlines()[0] if (setup.get("install") or {}).get("status") == "running"
             else f"还没装，要下载约 {setup.get('download_gb', '?')}GB（也可选布丁云免下载）。")
    return True, answer["gpu"]["text"] + state


def cmd_craft(a):
    note = None
    if a.set:
        before, home = registered(), choose(a.set)
        adopt(home)
        note = f"新工艺的数据以后放在 {home}。"
        if before and before.is_dir() and before.resolve() != home and not (home / "工作区").is_dir():
            note += f"原来的 {before} 没有动，里面的角色和模型不会自己跟过来。要接着用，就把里面的东西整个搬过来。"
    elif a.forget:
        config_path().unlink(missing_ok=True)
        note = "已取消登记，文件夹里的东西没有删。"
    out = judge(a.role, a.name, a.prefer)
    if note:
        out["note"] = note
    labels = {H3_LOCAL: "本地 H3 新工艺：", H3_CLOUD: "布丁云 H3 工艺：", RESUME_LEGACY: "续做已有工程：", OLD: "旧工艺："}
    lines = [note] if note else []
    lines += [labels.get(out["route"], "") + out["reason"], *("注意：" + w for w in out["warnings"]),
              *(("要先处理：" if f["blocking"] else "建议处理：") + f"{f['problem']}。{f['fix']}。" for f in out["fixes"])]
    if out["route"] == H3_LOCAL and out["home"]["path"]:
        home = out["home"]
        lines.append(f"数据文件夹：{home['path']}" + ("" if home["exists"] else "（现在找不到）" if home["source"] == "registered" else "（还没建，要用时自动建）"))
    if out["next"]:
        lines.append("下一步：" + out["next"])
    lines.append("无独显也能免费查动作/技能、用 fx 换色预览、用 control --render 制作动作参考、做语音/特效等额外内容。")
    emit(out, a.json, "\n".join(lines))
