"""Shared helpers for the dnfmodel commands: workspace, registry, project lookup, JSON files and output."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dnfmodel_env as env  # noqa: E402

env.add_paths()

ID_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,59}")
RESERVED = re.compile(r"(?i)(init|survey|con|prn|aux|nul|com\d|lpt\d)")


class UserError(Exception):
    """A problem the player or agent can act on. Printed without a traceback."""


def now():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def stamp():
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text("utf-8-sig"))
    except FileNotFoundError:
        if default is not None:
            return default
        raise
    except ValueError as exc:
        raise UserError(f"{env.rel(path)} 不是有效的 JSON：{exc}") from exc


def write_json(path, data):
    env.atomic_write_json(path, data)
    return path


def append_jsonl(path, event):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {"t": now(), **event}
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return event


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text("utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def valid_id(ident):
    return bool(ID_PATTERN.fullmatch(ident or "")) and not RESERVED.fullmatch(ident)


def norm(text):
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return re.sub(r"[\s_./()\-·・]", "", text)


# ---------------------------------------------------------------- registry


def registry():
    env.ensure_workspace()
    return read_json(env.REGISTRY, {"projects": []})


def save_registry(data):
    write_json(env.REGISTRY, data)


def projects():
    return registry().get("projects", [])


def project(pid):
    for row in projects():
        if row["id"] == pid:
            return row
    raise UserError(f"没有找到工程 {pid}。用 dnfmodel projects 查看已有工程。")


def design_dir(design):
    return env.DESIGN / design


def patch_data(design):
    path = design_dir(design) / "patch.json"
    if not path.exists():
        return None
    data = read_json(path)
    if not isinstance(data, dict):
        raise UserError(f"{env.rel(path)} 不是工程设置（应该是一个 JSON 对象）。从快照恢复这个文件，或用 dnfmodel new 重新建。")
    if "frames" in data and not isinstance(data["frames"], int):
        try:
            data["frames"] = int(str(data["frames"]).strip())   # "20" written by hand: the number it says
        except ValueError:
            raise UserError(f"{env.rel(path)} 里的 frames 要写帧数（数字），现在是 {data['frames']!r}。") from None
    return data


def out_dir(design, data=None):
    data = data if data is not None else patch_data(design)
    if not data:
        return None
    if data.get("out"):
        return env.OUTPUT / data["out"]
    # No "out": `new` and `fork` name the folder <id>_v01; older tools <id>_v1. Use the one that exists.
    try:
        version = int(data.get("version", 1))
    except (TypeError, ValueError):
        version = 1
    names = [f"{design}_v{version:02d}", f"{design}_v{version}"]
    return next((env.OUTPUT / n for n in names if (env.OUTPUT / n).is_dir()), env.OUTPUT / names[0])


def last_activity(row):
    """Most recent change in the project's design folders and frames, as a timestamp."""
    newest = 0.0
    for design in row.get("designs", []):
        folder = design_dir(design)
        for path in (folder / "patch.json", folder / "brief.json", folder / "workbench" / "issues.jsonl",
                     folder / "clips.json", folder / "history.jsonl"):
            try:
                newest = max(newest, path.stat().st_mtime)
            except OSError:
                pass
        try:
            out = out_dir(design)
        except UserError:  # a broken patch.json: the project still sorts, by its files' times
            out = None
        if out is not None:
            frames = out / "native_frames"
            try:
                newest = max(newest, frames.stat().st_mtime)
            except OSError:
                pass
    return newest


def find_projects(text):
    """Projects matching an ID, name, character, class or design folder, best first."""
    key = norm(text)
    scored = []
    for row in projects():
        fields = [row.get("id"), row.get("name"), row.get("character"), row.get("class"), *row.get("designs", [])]
        fields += row.get("aliases", [])
        score = 0
        for value in fields:
            value = norm(value)
            if not value:
                continue
            if value == key:
                score = max(score, 3)
            elif key and (key in value or value in key):
                score = max(score, 2)
        if score:
            scored.append((score, last_activity(row), row))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [row for _, _, row in scored]


def resolve_project(text):
    """One project for a free-text reference. Raises with the candidates when ambiguous."""
    if not text:
        rows = sorted(projects(), key=last_activity, reverse=True)
        if not rows:
            raise UserError("工作区里还没有工程。")
        return rows[0]
    try:
        return project(text)
    except UserError:
        pass
    rows = find_projects(text)
    if not rows:
        raise UserError(f"没有找到与“{text}”对应的工程。用 dnfmodel projects 查看已有工程。")
    if len(rows) > 1 and norm(rows[0].get("character")) != norm(text) and norm(rows[0]["id"]) != norm(text):
        best = rows[0]
        others = "、".join(f"{r['name']}（{r['id']}）" for r in rows[1:4])
        print(f"按最近修改选择了 {best['name']}（{best['id']}）。其他候选：{others}", file=sys.stderr)
    return rows[0]


# ---------------------------------------------------------------- output


def emit(data, as_json=False, text=None):
    """Print JSON for agents or a short text for people."""
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text is not None:
        print(text)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def configure_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
