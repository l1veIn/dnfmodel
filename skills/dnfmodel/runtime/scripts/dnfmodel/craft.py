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
NEW, OLD = "new", "old"
ROOM = 60e9     # bytes: the downloads while they are being installed (45 GB) and the first characters
LONGEST = 180   # characters: the program's own files in the folder must stay below Windows' 260


def config_path():
    return env.WORK / ".local" / "craft.json"


def register(add):
    sp = add("craft", cmd_craft, "判断新角色走新工艺（先录动作再落成像素）还是旧工艺（逐帧画），只读")
    sp.add_argument("--role", help="目标职业，玩家怎么叫就怎么写")
    sp.add_argument("--name", help="角色名或工程 ID。已经做过的按原来的工艺接着做")
    sp.add_argument("--prefer", choices=[NEW, OLD], help="玩家点名要的工艺")
    place = sp.add_mutually_exclusive_group()
    place.add_argument("--set", metavar="文件夹", help="新工艺的数据（设置、角色、约 40GB 的模型）改放这里。不设会自动挑一个盘")
    place.add_argument("--forget", action="store_true", help="取消登记（不删里面的东西）")
    return sp


# ---------------------------------------------------------------- the program


def has_program(folder):
    return (Path(folder) / ENTRY).is_file()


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


def judge(role=None, name=None, prefer=None):
    place = locate()
    where = program(place) if place.path and os.name == "nt" else None
    out = dict(ok=True, route=OLD, reason="", tell_player=True, trial=False, needs_consent=False, fixes=[], warnings=[], gpu=None,
               job=None, setup=None, next=None, project=None, prefer=prefer, ambiguous=False, command=COMMAND,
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
    if old and prefer is None and not exact and where:
        answer, _ = answer_now()
        if any(norm(r["name"]) == norm(name) for r in (answer or {}).get("roles", [])):
            return done(OLD, f"“{name}”有两份：旧工艺的工程 {old}，和新工艺里的“{name}”。你想接着做哪一份？", project=old, ambiguous=True)
    if old and prefer != NEW:
        return done(OLD, f"“{name}”已有工程 {old}，按原来的工艺接着做。", project=old, tell_player=False)
    if old:
        out["warnings"].append(f"“{name}”已有旧工艺工程 {old}。新工艺会另起一份重做，旧工程不动，先跟玩家说清楚。")
    if prefer == OLD:
        return done(OLD, "按你点名的旧工艺做。", tell_player=False)
    if not where:
        why = "新工艺只能在 Windows 上用" if os.name != "nt" else "这次设成了不用新工艺" if not place.path else "新工艺的程序不完整，重新安装 dnfmodel 可以修好"
        return done(OLD, f"{why}，这次改用逐帧画。", tell_player=bool(prefer) or bool(place.path))
    answer, why = answer_now()
    if not answer:
        return done(OLD, f"新工艺现在用不了（{why}），这次改用逐帧画，用法和以前一样。")
    gpu, job, setup = answer["gpu"], answer.get("job"), answer.get("setup") or {}
    out.update(gpu=gpu, job=job, setup=None if place.gone else setup, fixes=list(answer.get("fixes") or []))
    if place.gone:
        out["fixes"] = [f for f in out["fixes"] if "盘只剩" not in f["problem"]]  # that was about the suggested place
        out["fixes"].insert(0, dict(problem=f"登记的数据文件夹找不到了：{place.path}", blocking=True, fix="它在移动硬盘上就先接好硬盘。搬过家就运行 "
                                    "dnfmodel craft --set 新位置。确定不要了就运行 dnfmodel craft --forget，会换个位置重新下载"))
    able = gpu["verdict"] != "insufficient"
    mine = next((r for r in answer.get("roles", []) if name and norm(r["name"]) == norm(name)), None)
    if mine:
        out["warnings"] = [problem] if problem else []
        return done(NEW, f"“{name}”就是用新工艺做的，接着做。", project=mine["name"], tell_player=False)
    blocked = []
    if gpu["verdict"] == "insufficient":
        blocked.append("这台电脑跑不动本地视频模型")
    if job and job["status"] != "ready":
        if prefer != NEW or job["status"] == "none":
            return done(OLD, f"{job['name']}的动作资料还没整理好，新工艺做不了，这次改用逐帧画，用法和以前一样。")
        out["warnings"].append(f"{job['text']}，要先补资料，会多花一轮。")
    if not job:
        out["warnings"].append("没有给职业，资料是否齐全还没判断。加上 --role 再判断一次。")
    out["trial"] = gpu["verdict"] != "ok"
    reason, install = ("按你点名的新工艺做。" if prefer else "") + gpu["text"], (setup.get("install") or {}).get("status")
    if place.gone:
        return done(NEW, reason)
    if setup.get("ready"):
        step = f"{COMMAND} 新建 {''.join((name or '角色名').split())} --职业 {job['name'] if job else '职业'} --英文 英文名"
    elif install == "running":
        reason, step = reason + setup["install"]["text"], f"{COMMAND} 安装 --进度"
    elif setup.get("consented"):
        reason, step = reason + "上次的下载还没完，接着下就行。", f"{COMMAND} 安装 --同意 --后台"
    else:
        out["needs_consent"] = True
        reason += f"第一次用要先下载约 {setup.get('download_gb', '?')}GB（100M 宽带约 {setup.get('minutes_100m', '?')} 分钟），你同意以后才开始。"
        step = f"{COMMAND} 安装"
    return done(NEW, reason, next=step)


def in_short():
    """(True, or None when this computer cannot do it; one line) for ``dnfmodel doctor``. None when there is nothing to say."""
    place = locate()
    where = program(place) if place.path and os.name == "nt" else None
    if not where:
        return None
    answer, why = ask(where, suggest() if place.gone else place.path)
    if not answer:
        return None, f"现在判断不了（{why}）"
    able, setup = answer["gpu"]["verdict"] != "insufficient", answer.get("setup") or {}
    state = ("" if not able else f"登记的数据文件夹找不到了：{place.path}" if place.gone else "要用的都装好了。" if setup.get("ready")
             else setup["install"]["text"].splitlines()[0] if (setup.get("install") or {}).get("status") == "running"
             else f"还没装，要下载约 {setup.get('download_gb', '?')}GB。")
    return able or None, answer["gpu"]["text"] + state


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
    lines = [("新工艺：" if out["route"] == NEW else "旧工艺：") + out["reason"], *("注意：" + w for w in out["warnings"])]
    lines.append("无独显也能查动作和技能。有客户端可用 control --render 制作动作参考、用 fx 预览并打包换色。生成新角色画面另需素材或生成能力。")
    if out["toolkit"]["path"]:
        lines.append("工具包：" + out["toolkit"]["path"] + ("" if out["toolkit"]["source"] == "registered" else "（还没登记，可用 craft --set 登记）"))
    elif out["toolkit"].get("note"):
        lines.append(out["toolkit"]["note"])
    emit(out, a.json, "\n".join(lines))
