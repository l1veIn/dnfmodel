"""Where dnfmodel's code, the player's projects and the runtime state live. Standard library only.

Three places, kept apart so that upgrading or removing the tool never touches a player's work:

TOOL       the code: this repository in development, or the installed skill's ``runtime`` folder.
WORK       the player's workspace: design/, materials/, output/, kb/, exports/, backups/, .local/dnf.json.
STATE      per-user runtime state: Python environments, downloaded uv, skill install backups, settings.

Workspace resolution, first match wins:

1. ``DNFMODEL_HOME``.
2. A development checkout (TOOL has ``design/projects.json`` and ``.git``) is its own workspace, so every historical
   command, document and project in the repository keeps working unchanged.
3. The ``workspace`` saved in ``STATE/config.json`` (``dnfmodel workspace --set``).
4. ``~/DNFModel``.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
WORKSPACE_SCHEMA = 2
WORKSPACE_FILE = "dnfmodel-workspace.json"


def _kit_scripts():
    for candidate in (TOOL / "patchkit" / "scripts", TOOL / ".claude" / "skills" / "dnf-character-patch" / "scripts"):
        if (candidate / "patch.py").is_file():
            return candidate
    return TOOL / "patchkit" / "scripts"


KIT_SCRIPTS = _kit_scripts()
KIT = KIT_SCRIPTS.parent
PATCH_CLI = KIT_SCRIPTS / "patch.py"


def is_dev_checkout(path=TOOL):
    path = Path(path)
    return (path / ".git").exists() and (path / "design" / "projects.json").is_file()


def state_dir():
    value = os.environ.get("DNFMODEL_STATE")
    if value:
        return Path(value).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "dnfmodel"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "dnfmodel"


STATE = state_dir()
CONFIG = STATE / "config.json"


def read_config():
    try:
        value = json.loads(CONFIG.read_text("utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write_config(**changes):
    data = read_config()
    data.update({k: v for k, v in changes.items() if v is not None})
    for key in [k for k, v in changes.items() if v is None]:
        data.pop(key, None)
    atomic_write_json(CONFIG, data)
    return data


def default_workspace():
    return Path.home() / "DNFModel"


def _expand(value):
    """%USERPROFILE%\\x or ~/x as written in a setting; but a folder that exists as written (one whose name has "%PATH%" in it)
    is that folder, never another place the variables point to."""
    literal = Path(value)
    if "%" in value and literal.exists():
        return literal
    return Path(os.path.expandvars(value)).expanduser()


def resolve_workspace():
    """Returns (path, source). source is env, dev, config or default."""
    value = os.environ.get("DNFMODEL_HOME")
    if value and value.strip():
        return _expand(value.strip().strip('"')), "env"
    if is_dev_checkout():
        return TOOL, "dev"
    saved = read_config().get("workspace")
    if isinstance(saved, str) and saved.strip():
        return Path(saved).expanduser(), "config"
    return default_workspace(), "default"


WORK, WORK_SOURCE = resolve_workspace()
DESIGN = WORK / "design"
OUTPUT = WORK / "output"
MATERIALS = WORK / "materials"
KB = WORK / "kb"
EXPORTS = WORK / "exports"
BACKUPS = WORK / "backups"
LOCAL = WORK / ".local"
REGISTRY = DESIGN / "projects.json"


# Windows refuses to rename over a file that anybody has open, even only for reading, and refuses to open one at the moment
# it is swapped. The writers' lock (plan.locked) does not cover readers, so a page refresh could make an import fail.
# Inside this process a read and a swap of the same file take turns; against other processes (a command line, an editor, a
# virus scanner) both try again for a moment.
BUSY_SECONDS = 2.0
_FILE_LOCKS = {}
_FILE_GUARD = threading.Lock()


def _file_lock(path):
    key = os.path.normcase(os.path.abspath(path))
    with _FILE_GUARD:
        return _FILE_LOCKS.setdefault(key, threading.Lock())


def _while_busy(path, action):
    """action() on `path` in turn with this process's other threads, tried again while another program has the file open."""
    deadline, pause = None, .005
    while True:
        try:
            with _file_lock(path):
                return action()
        except PermissionError as exc:
            if os.path.isdir(path) or (os.path.exists(path) and not os.access(path, os.W_OK)):
                raise  # a folder or a read-only file: waiting does not help
            deadline = deadline or time.monotonic() + BUSY_SECONDS
            if time.monotonic() >= deadline:
                raise PermissionError(exc.errno, f"文件被别的程序占用，等了 {BUSY_SECONDS:g} 秒还没放开。原来的内容没有改动，关掉正在用它的程序再试",
                                      str(path)) from exc
        time.sleep(pause)
        pause = min(pause * 2, .1)


def replace_file(temp, path):
    """Rename the finished file `temp` over `path`. When that fails, `path` is as it was and `temp` is gone."""
    try:
        _while_busy(path, lambda: os.replace(temp, path))
    except OSError:
        Path(temp).unlink(missing_ok=True)
        raise


def read_text(path, encoding="utf-8-sig"):
    return _while_busy(path, lambda: Path(path).read_text(encoding))


def atomic_write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp") as tmp:
        tmp.write(text)
    replace_file(tmp.name, path)


def ensure_workspace(path=None):
    """Create the folders of an empty workspace. Existing files are never replaced."""
    root = Path(path) if path else WORK
    for folder in ("design", "materials", "output", "exports", "backups", ".local"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    registry = root / "design" / "projects.json"
    if not registry.exists():
        atomic_write_json(registry, {"note": "dnfmodel 补丁工程登记表。每个工程一条，状态从各自文件读取。", "projects": []})
    marker = root / WORKSPACE_FILE
    if not marker.exists() and not is_dev_checkout(root):
        atomic_write_json(marker, {"schema": WORKSPACE_SCHEMA, "app": "dnfmodel"})
    return root


def tool_version():
    for candidate in (TOOL / "VERSION", TOOL.parent / "package.json", TOOL / "package.json"):
        try:
            if candidate.name == "VERSION":
                return candidate.read_text("utf-8").strip()
            return json.loads(candidate.read_text("utf-8"))["version"]
        except (OSError, ValueError, KeyError):
            continue
    return "dev"


def add_paths():
    """Make the shared modules importable: scripts/, scripts/workbench and the patch kit."""
    for folder in (HERE, HERE / "workbench", KIT_SCRIPTS):
        text = str(folder)
        if text not in sys.path:
            sys.path.insert(0, text)


def rel(path):
    """A path for messages and records: relative to the workspace when inside it."""
    path = Path(path)
    try:
        return path.resolve().relative_to(WORK.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)
