"""Prepare a project-local Python environment and check DNF before opening the workbench."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import dnfmodel_env  # noqa: E402

ROOT = dnfmodel_env.TOOL
REQUIREMENTS = ROOT / "requirements-workbench.txt"
# A development checkout keeps its own .venv as before. An installed copy keeps Python outside the
# skill folder, so upgrading or reinstalling the skill does not throw the environment away.
ENV_ROOT = ROOT if dnfmodel_env.is_dev_checkout() else dnfmodel_env.STATE
MARKER = ".dnf-workbench"
# Run the probe *in* the candidate, including native extension imports. A copied
# python.exe or a package directory alone does not mean a usable environment.
PROBE = """
import sys, pathlib
assert sys.version_info >= (3, 11) and sys.maxsize > 2**32
assert sys.prefix != sys.base_prefix and pathlib.Path(sys.prefix).samefile(sys.argv[1])
from PIL import Image
import numpy
from scipy import ndimage
import av
"""


def interpreter(env):
    return env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def usable(env):
    py = interpreter(env)
    if py.is_file():
        try:
            return subprocess.run([str(py), "-I", "-c", PROBE, str(env)], capture_output=True, timeout=45).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    return False


def prepare(root):
    """Leave pre-existing, unrelated or damaged environments untouched."""
    places = (root / ".venv", root / ".local/workbench-venv")
    for env in places:
        if usable(env):
            return interpreter(env)
    if os.environ.get("DNF_WORKBENCH_OFFLINE") == "1":
        raise RuntimeError("已设置 DNF_WORKBENCH_OFFLINE=1，尚未准备好完整的本地环境，请联网初始化一次。")
    for env in places:
        if env.exists() and (not (env / MARKER).is_file() or not env.resolve().is_relative_to(root.resolve())):
            continue
        print(f"首次准备工作台依赖，完成后可离线启动。使用 {env}", flush=True)
        if not env.exists():
            env.mkdir(parents=True)
            (env / MARKER).touch()
        # Only reuse a directory we created. Never clear an environment.
        py = interpreter(env)
        if not py.exists() or not py.samefile(sys.executable):
            subprocess.run([sys.executable, "-I", "-X", "utf8", "-m", "venv", str(env)], check=True)
        elif subprocess.run([str(py), "-I", "-m", "pip", "--version"], capture_output=True).returncode:
            subprocess.run([str(py), "-I", "-m", "ensurepip"], check=True)
        subprocess.run([str(py), "-I", "-X", "utf8", "-m", "pip", "--isolated", "--disable-pip-version-check",
                        "--no-input", "--require-virtualenv", "install", "--only-binary=:all:",
                        "--timeout", "60", "--retries", "2", "-r", str(REQUIREMENTS)], check=True)
        if not usable(env):
            raise RuntimeError("依赖安装后仍无法导入。请让 Codex 检查此环境的 Python、Pillow、NumPy、SciPy 和 PyAV。")
        return py
    raise RuntimeError("两个本地环境目录已经存在但不可用。为保留原内容，请让 Codex 检查这两个目录或换一个空目录解压。")


def main(argv=None):
    ap = argparse.ArgumentParser(description="准备独立环境并打开 DNF 补丁工作台")
    ap.add_argument("--check", action="store_true", help="准备环境，检查资源，不启动服务器")
    ap.add_argument("--game", metavar="PATH", help="校验并保存游戏目录或 ImagePacks2 的位置")
    ap.add_argument("--no-browser", "--no-open", action="store_true", help="启动服务器并打印网址，不打开浏览器")
    args = ap.parse_args(argv)

    if sys.version_info < (3, 11) or sys.maxsize <= 2**32:
        print("请使用 64 位 Python 3.11 或更高版本。")
        return 3
    for file in [REQUIREMENTS, HERE / "open_workbench.py", HERE / "server.py",
                 HERE / "static/index.html", HERE.parent / "dnf_paths.py", dnfmodel_env.PATCH_CLI]:
        if not file.is_file():
            print(f"工作台缺少 {file.relative_to(ROOT)}，请重新安装 dnfmodel 或把新版工作台完整解压。")
            return 3
    try:
        dnfmodel_env.ensure_workspace()
    except OSError as exc:
        print(f"无法在 {dnfmodel_env.WORK} 建立工作区，请换一个可写目录。{exc}")
        return 3

    sys.path.insert(0, str(HERE.parent))
    import dnf_paths

    if args.game is not None:
        try:
            game = dnf_paths.configure_game(args.game)
        except dnf_paths.GamePathError as exc:
            print(f"[GAME] {exc}")
            return 2
        if dnf_paths.ENV in os.environ:
            print(f"已保存路径。下次启动时仍以环境变量 {dnf_paths.ENV} 为先。")
        os.environ[dnf_paths.ENV] = str(game)
    else:
        game = dnf_paths.GAME
    if game is None:
        print(f"[GAME] {dnf_paths.GAME_ERROR}\n可先查看工作台，原版对照和职业制作需要有效的客户端资源。", flush=True)
    else:
        print(f"[GAME] {game}", flush=True)
    try:
        py = prepare(ENV_ROOT)
        print(f"[PYTHON] {py}", flush=True)
        if args.check:
            return 0 if game else 2
        flags = ["--no-browser"] if args.no_browser else []
        return subprocess.call([str(py), "-X", "utf8", str(HERE / "open_workbench.py"), *flags], cwd=dnfmodel_env.WORK)
    except subprocess.CalledProcessError:
        print("环境准备失败。请检查网络、磁盘空间和 64 位 Python 的版本，连接可用的 PyPI 后重试。")
    except (OSError, RuntimeError) as exc:
        print(f"工作台初始化失败。{exc}")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
