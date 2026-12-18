"""Resolve DNF's ImagePacks2 for the workbench, KB scanner and character kit.

Uses only the standard library, including before the project's Python environment
exists. Discovery is read-only. An explicit choice is stored in this workspace.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

try:  # the saved choice belongs to the player workspace; a lone copy of this file keeps it next to itself
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from dnfmodel_env import LOCAL  # noqa: E402
except ImportError:
    LOCAL = Path(__file__).resolve().parents[1] / ".local"

CONFIG = LOCAL / "dnf.json"
ENV = "DNF_IMAGEPACKS2"
HINT = "请玩家把 DNF 游戏目录或 ImagePacks2 文件夹的完整路径发过来。"
_LIBRARIES = (
    "WeGameApps", "WeGame/WeGameApps", "WeGameApps/rail_apps",
    "腾讯游戏", "Tencent Games", "Games", "Games/WeGameApps",
    "Program Files/Tencent", "Program Files (x86)/Tencent",
)


class GamePathError(ValueError):
    def __init__(self, message, candidates=()):
        self.candidates = tuple(candidates)
        super().__init__(message)


def _drive_roots():
    """Fixed local Windows disks only. Never enumerate a mapped network drive."""
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        drives = kernel.GetLogicalDrives()
        for index in range(26):
            root = chr(ord("A") + index) + ":\\"
            if drives & (1 << index) and kernel.GetDriveTypeW(root) == 3:
                yield Path(root)


def _skin_pack(path):
    # NPK signature and directory bounds (see dnf_resources.read_npk). Don't
    # import the full reader here: its Pillow dependency may not be installed.
    try:
        with path.open("rb") as stream:
            header = stream.read(20)
            count = int.from_bytes(header[16:20], "little")
            return (header[:16] == b"NeoplePack_Bill\0" and len(header) == 20
                    and 0 < count <= (os.fstat(stream.fileno()).st_size - 20) // 264)
    except OSError:
        return False


def is_game_dir(path):
    """Match a readable official character archive, not a folder of A_*.NPK mods."""
    try:
        folder = Path(path)
        if not folder.is_dir():
            return False
        if _skin_pack(folder / "sprite_character_swordman_atequipment_avatar_skin.NPK"):
            return True
        return any(_skin_pack(p) for p in folder.glob("sprite_character_*_avatar_skin.NPK"))
    except (OSError, ValueError):
        return False


def _library_candidates(library):
    # Only immediate children of known game libraries, never recursive globs.
    try:
        if library.is_dir():
            yield library / "ImagePacks2"
            for game in library.iterdir():
                if (library.name.casefold() in ("wegameapps", "rail_apps")
                        or game.name.casefold().startswith(("地下城与勇士", "dnf", "dungeon"))):
                    yield game / "ImagePacks2"
    except OSError:
        return


def _common_candidates():
    for drive in _drive_roots():
        for name in ("DNF", "地下城与勇士", "地下城与勇士：创新世纪"):
            yield drive / name / "ImagePacks2"
        for library in _LIBRARIES:
            yield from _library_candidates(drive / library)


def _valid_paths(candidates):
    found = set()
    for candidate in candidates:
        if is_game_dir(candidate):
            try:
                found.add(candidate.resolve(strict=True))
            except (OSError, RuntimeError):
                continue
    return sorted(found)


def discover_games():
    """All validated default installations, independent of any override."""
    return _valid_paths(_common_candidates())


def _choose(paths, missing):
    if not paths:
        raise GamePathError(f"{missing}。{HINT}")
    if len(paths) > 1:
        raise GamePathError("找到了多个 DNF 客户端，请告诉 Codex 使用哪一个。\n"
                            + "\n".join(map(str, paths)), paths)
    return paths[0]


def _explicit(value, source):
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if not isinstance(value, str) or not (value := value.strip().strip('"').strip()):
        raise GamePathError(f"{source}没有有效路径。{HINT}")
    try:
        base = Path(value) if "%" in value and Path(value).exists() else Path(os.path.expandvars(value)).expanduser()
        if base.name.casefold() == "dnf.exe" and base.is_file():
            base = base.parent
        if base.name.casefold() == "imagepacks2":
            candidates = [base]
        elif base.name.casefold() in ("wegameapps", "rail_apps", "games", "腾讯游戏", "tencent games"):
            candidates = _library_candidates(base)
        else:
            subdir = base / "ImagePacks2"
            candidates = [subdir if subdir.is_dir() else base]
        paths = _valid_paths(candidates)
    except (OSError, RuntimeError, ValueError):
        paths = []
    return _choose(paths, f"{source}“{value}”中找不到可读的原版角色 NPK")


def resolve_game(path=None):
    """Explicit path > environment > saved choice > unique default installation.

    A missing or invalid override must never silently redirect a build.
    """
    if path is not None:
        return _explicit(path, "指定位置")
    if ENV in os.environ:
        try:
            return _explicit(os.environ[ENV], f"环境变量 {ENV} 指向的位置")
        except GamePathError as exc:
            raise _env_conflict(os.environ[ENV], exc) from None
    try:
        value = json.loads(CONFIG.read_text(encoding="utf-8-sig"))["imagepacks2"]
    except FileNotFoundError:
        return _choose(discover_games(), "未在常见安装位置找到 DNF 原版资源")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise GamePathError(f"无法读取 {CONFIG.name}，请重新指定游戏路径（dnfmodel game --set <路径>）或清除本地设置（dnfmodel game --clear）。") from exc
    return _explicit(value, "工作台已保存的位置")


def _env_conflict(value, exc):
    """The override is wrong. Say what else is known, so nobody asks the player for a path that is already saved."""
    usable = []
    try:
        saved = json.loads(CONFIG.read_text(encoding="utf-8-sig"))["imagepacks2"]
        usable.append(("已保存的位置", _explicit(saved, "已保存的位置")))
    except (OSError, ValueError, KeyError, TypeError, GamePathError):
        pass
    try:
        for found in discover_games():
            if all(Path(found) != Path(p) for _, p in usable):
                usable.append(("本机找到的客户端", found))
    except OSError:
        pass
    head = (f"环境变量 {ENV} 指向“{str(value).strip()}”，那里没有可读的原版角色 NPK。"
            "这个变量比保存的设置优先，所以没有自动改用别的位置。")
    if not usable:
        return GamePathError(head + "本机也没有保存或找到其他可用的客户端。" + HINT, exc.candidates)
    listed = "；".join(f"{label}：{path}" for label, path in usable)
    return GamePathError(head + f"可用的有 {listed}。不用让玩家重新发路径：只在这次的命令里去掉这个变量"
                         f"（PowerShell：Remove-Item Env:{ENV}；cmd：set {ENV}=），或把它改成上面的位置。"
                         "这个变量多半是别的工具留下的，要不要永久删除由玩家决定。", [p for _, p in usable])


def configure_game(path):
    """Validate first, then atomically save the canonical folder for future runs."""
    folder = _explicit(path, "指定位置")
    tmp = None
    try:
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=CONFIG.parent, delete=False) as stream:
            tmp = Path(stream.name)
            json.dump({"imagepacks2": str(folder)}, stream, ensure_ascii=False, indent=2)
        tmp.replace(CONFIG)
    except OSError as exc:
        raise GamePathError(f"无法写入 {CONFIG}，请先把工作台完整解压到可写目录。") from exc
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return folder


def clear_game_config():
    try:
        CONFIG.unlink(missing_ok=True)
    except OSError as exc:
        raise GamePathError(f"无法清除 {CONFIG}，请检查工作台目录写入权限。") from exc


# Existing workers and their in-memory archive caches must use the same game
# throughout their lifetime. Reopen the workbench to pick up changed settings.
GAME: Path | None = None
GAME_ERROR: GamePathError | None = None
if __name__ != "__main__":
    try:
        GAME = resolve_game()
    except GamePathError as error:
        GAME_ERROR = error


def require_game():
    """Fail at the point of use, leaving the dashboard and offline commands usable."""
    if GAME_ERROR is not None:
        raise GamePathError(str(GAME_ERROR), GAME_ERROR.candidates)
    return GAME if GAME is not None else resolve_game()


def main():
    parser = argparse.ArgumentParser(description="检查或保存这份工作台的 DNF 游戏路径")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--check", action="store_true", help="检查当前配置（默认）")
    choice.add_argument("--set", metavar="PATH", help="设置游戏根目录或 ImagePacks2")
    choice.add_argument("--clear", action="store_true", help="清除保存的路径")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    args = parser.parse_args()
    folder = None
    try:
        if args.set is not None:
            folder = configure_game(args.set)
            message = f"已保存 {folder}，请重新打开工作台。"
        elif args.clear:
            clear_game_config()
            message = "已清除保存的游戏路径，请重新打开工作台。"
        else:
            folder = resolve_game()
            message = f"已找到 DNF 角色资源 {folder}"
        if (args.clear or args.set is not None) and ENV in os.environ:
            message += f"当前环境变量 {ENV} 优先于工作台设置。"
        result = dict(ok=True, path=str(folder) if folder else None, message=message, candidates=[])
    except GamePathError as exc:
        result = dict(ok=False, path=None, message=str(exc), candidates=list(map(str, exc.candidates)))
    print(json.dumps(result, ensure_ascii=False) if args.json else result["message"])
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
