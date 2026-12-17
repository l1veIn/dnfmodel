"""Versions of a project's own work: snapshots, restore, save-as copies, backups and importing projects from another workspace.

A snapshot copies what the player made (design/<id> settings, the finished frames, manual frame edits, audio and video
work) into backups/<id>/<stamp>_<label>/ with a manifest of SHA-256 sums. Game-derived materials are not copied: they are
rebuilt from the client. Restoring always snapshots the current state first, and never rewrites the review log, so the
history of issues and verdicts stays complete.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

from .common import (UserError, append_jsonl, env, now, out_dir, patch_data, read_json, read_jsonl, registry, save_registry,
                     sha256, stamp, valid_id, write_json, project)

KEEP_LOGS = ("workbench/issues.jsonl", "workbench/gates.jsonl", "history.jsonl")
SKIP_DIRS = {"__pycache__"}


def _design_files(design):
    root = env.DESIGN / design
    for path in sorted(root.rglob("*")):
        if path.is_file() and not SKIP_DIRS & set(path.relative_to(root).parts) and not path.name.endswith(".log"):
            yield path, path.relative_to(root).as_posix()


def _frame_files(design, data, raw=False):
    out = out_dir(design, data)
    if out is None:
        return
    folders = ["native_frames"] + (["parts/raw"] if raw else [])
    for folder in folders:
        base = out / folder
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    yield path, f"{folder}/{path.relative_to(base).as_posix()}"


def snapshot(pid, label="", raw=False, quiet=False):
    row = project(pid)
    design = row.get("current") or row["designs"][0]
    data = patch_data(design)
    label = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", label or "snapshot").strip("_")[:40] or "snapshot"
    base = env.BACKUPS / row["id"] / f"{stamp()}_{label}"
    target, n = base, 1
    while target.exists():
        n += 1
        target = base.with_name(f"{base.name}_{n}")
    files = []
    for path, rel in _design_files(design):
        dest = target / "design" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        files.append(dict(path=f"design/{rel}", sha256=sha256(dest), bytes=dest.stat().st_size))
    for path, rel in (_frame_files(design, data, raw) if data else []):
        dest = target / "output" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        files.append(dict(path=f"output/{rel}", sha256=sha256(dest), bytes=dest.stat().st_size))
    manifest = dict(schema=1, project=row["id"], design=design, label=label, created=now(), tool=env.tool_version(),
                    out=data.get("out") if data else None, frames=sum(1 for f in files if f["path"].startswith("output/native_frames/")),
                    files=files)
    write_json(target / "manifest.json", manifest)
    append_jsonl(env.DESIGN / design / "history.jsonl", dict(op="snapshot", snapshot=target.name, label=label, files=len(files)))
    if not quiet:
        print(f"已保存快照 {target.name}，{len(files)} 个文件。")
    return dict(name=target.name, path=env.rel(target), files=len(files), frames=manifest["frames"])


def snapshots(pid):
    row = project(pid)
    folder = env.BACKUPS / row["id"]
    rows = []
    for path in sorted(folder.glob("*/manifest.json"), reverse=True) if folder.is_dir() else []:
        try:
            m = read_json(path)
        except (OSError, ValueError, UserError):
            continue
        rows.append(dict(name=path.parent.name, label=m.get("label"), created=m.get("created"), frames=m.get("frames"),
                         files=len(m.get("files", []))))
    return rows


def _pick(pid, name):
    rows = snapshots(pid)
    if not rows:
        raise UserError("这个工程还没有快照。")
    if name in (None, "", "latest", "上一个"):
        return rows[0]["name"]
    hits = [r["name"] for r in rows if r["name"] == name or name in r["name"] or name == r.get("label")]
    if not hits:
        raise UserError("找不到这个快照。可选：" + "、".join(r["name"] for r in rows[:8]))
    return hits[0]


def restore(pid, name=None, only_frames=False):
    """Bring a snapshot back. The current state is saved first as a 'before_restore' snapshot."""
    row = project(pid)
    pick = _pick(pid, name)
    source = env.BACKUPS / row["id"] / pick
    manifest = read_json(source / "manifest.json")
    for f in manifest["files"]:
        if sha256(source / f["path"]) != f["sha256"]:
            raise UserError(f"快照 {pick} 中的 {f['path']} 校验失败，未恢复。")
    before = snapshot(pid, "before_restore", quiet=True)
    design = manifest["design"]
    data = read_json(source / "design" / "patch.json") if (source / "design" / "patch.json").exists() else patch_data(design)
    restored = 0
    if not only_frames:
        for f in manifest["files"]:
            if not f["path"].startswith("design/"):
                continue
            rel = f["path"][len("design/"):]
            if rel in KEEP_LOGS:
                continue
            dest = env.DESIGN / design / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / f["path"], dest)
            restored += 1
    frames = [f for f in manifest["files"] if f["path"].startswith("output/native_frames/")]
    if frames and data:
        folder = out_dir(design, data) / "native_frames"
        wanted = {f["path"].rsplit("/", 1)[1] for f in frames}
        if folder.is_dir():
            for path in folder.glob("*.png"):
                if path.name not in wanted:
                    path.unlink()
        folder.mkdir(parents=True, exist_ok=True)
        for f in frames:
            shutil.copy2(source / f["path"], folder / f["path"].rsplit("/", 1)[1])
            restored += 1
    append_jsonl(env.DESIGN / design / "history.jsonl", dict(op="restore", snapshot=pick, saved_before=before["name"], files=restored))
    return dict(restored=pick, files=restored, before=before["name"])


def fork(pid, new_id, name=None):
    """Save a copy as a new project: own design folder, own output folder, own NPK name."""
    if not valid_id(new_id):
        raise UserError("新工程 ID 用英文字母、数字、下划线或短横线。")
    row = project(pid)
    reg = registry()
    if any(new_id.casefold() in {p["id"].casefold(), *map(str.casefold, p.get("designs", []))} for p in reg["projects"]):
        raise UserError(f"ID {new_id} 已存在。")
    design = row.get("current") or row["designs"][0]
    if (env.DESIGN / new_id).exists():
        raise UserError(f"design/{new_id} 已存在，未覆盖。")
    shutil.copytree(env.DESIGN / design, env.DESIGN / new_id,
                    ignore=shutil.ignore_patterns("*.log", "__pycache__", "issues.jsonl", "gates.jsonl", "history.jsonl"))
    data = patch_data(new_id)
    if data:
        old_out = out_dir(design, data)
        stem = re.sub(r"[^A-Za-z0-9_]", "_", new_id)
        data.update(out=f"{new_id}_v{int(data.get('version', 1)):02d}", npk_stem=f"A_{stem}")
        data["title"] = (name or row["name"]) + " · 另存"
        new_out = env.OUTPUT / data["out"]
        if new_out.exists():
            raise UserError(f"output/{data['out']} 已存在，未覆盖。")
        if (old_out / "native_frames").is_dir():
            shutil.copytree(old_out / "native_frames", new_out / "native_frames")
        write_json(env.DESIGN / new_id / "patch.json", data)
    entry = {k: v for k, v in row.items() if k not in ("stable_release", "current_release", "costs", "summary")}
    entry.update(id=new_id, name=name or f"{row['name']}（另存）", designs=[new_id], current=new_id,
                 npk=[data["npk_stem"]] if data else [], exact_stem=True, forked_from=dict(project=row["id"], design=design, t=now()))
    reg["projects"].insert(0, entry)
    save_registry(reg)
    append_jsonl(env.DESIGN / new_id / "history.jsonl", dict(op="fork", source=row["id"]))
    return entry


def backup(pid, target=None):
    """One zip of the project's own work for safekeeping or moving computers. No game files."""
    row = project(pid)
    folder = Path(target) if target else env.EXPORTS / row["id"] / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{row['id']}_{stamp()}.dnfmodel.zip"
    count = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("dnfmodel-project.json", __import__("json").dumps(dict(schema=1, project=row, created=now(),
                                                                                tool=env.tool_version()), ensure_ascii=False, indent=2))
        for design in row["designs"]:
            data = patch_data(design)
            for file, rel in _design_files(design):
                archive.write(file, f"design/{design}/{rel}")
                count += 1
            for file, rel in (_frame_files(design, data, raw=True) if data else []):
                archive.write(file, f"output/{data['out']}/{rel}")
                count += 1
    return dict(path=str(path), files=count, bytes=path.stat().st_size)


def import_project(source, pid=None, copy_builds=True):
    """Bring a project from another workspace (an old checkout, a backup zip or a friend's export) into this one.

    Existing projects are never overwritten. Materials are copied when present, else rebuilt later with
    `dnfmodel patch <design> composites`.
    """
    source = Path(source)
    if source.is_file() and source.suffix == ".zip":
        return _import_zip(source)
    reg_path = source / "design" / "projects.json"
    if not reg_path.is_file():
        raise UserError(f"{source} 不是 dnfmodel 工作区（缺 design/projects.json）。")
    other = read_json(reg_path)["projects"]
    rows = [p for p in other if pid in (None, p["id"]) or (pid and pid in p.get("designs", []))]
    if not rows:
        raise UserError(f"{source} 中没有工程 {pid}。可选：" + "、".join(p["id"] for p in other))
    if source.resolve() == env.WORK.resolve():
        raise UserError("来源就是当前工作区，无需导入。")
    reg = registry()
    taken = {p["id"].casefold() for p in reg["projects"]} | {d.casefold() for p in reg["projects"] for d in p.get("designs", [])}
    done = []
    for row in rows:
        if row["id"].casefold() in taken or any(d.casefold() in taken for d in row.get("designs", [])):
            done.append(dict(id=row["id"], skipped="当前工作区已有同名工程"))
            continue
        copied = 0
        for design in row.get("designs", []):
            src = source / "design" / design
            if not src.is_dir():
                continue
            shutil.copytree(src, env.DESIGN / design, ignore=shutil.ignore_patterns("*.log", "__pycache__"))
            data = read_json(src / "patch.json") if (src / "patch.json").exists() else None
            if not data:
                continue
            out = data.get("out", f"{design}_v{data.get('version', 1)}")
            src_out, dst_out = source / "output" / out, env.OUTPUT / out
            if src_out.is_dir() and not dst_out.exists():
                for folder in ("native_frames", "preview", "qa"):
                    if (src_out / folder).is_dir():
                        shutil.copytree(src_out / folder, dst_out / folder)
                if copy_builds:
                    for file in list(src_out.glob("*.NPK")) + list(src_out.glob("*.npk")) + list(src_out.glob("*.json")):
                        dst_out.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(file, dst_out / file.name)
                copied += 1
            mats = data.get("materials")
            if mats and (source / "materials" / mats).is_dir() and not (env.MATERIALS / mats).exists():
                shutil.copytree(source / "materials" / mats, env.MATERIALS / mats)
        entry = dict(row, imported_from=dict(path=str(source), t=now()))
        reg["projects"].append(entry)
        append_jsonl(env.DESIGN / (row.get("current") or row["designs"][0]) / "history.jsonl",
                     dict(op="import", source=str(source), outputs=copied))
        done.append(dict(id=row["id"], designs=row.get("designs", []), outputs=copied))
    save_registry(reg)
    return done


def _import_zip(path):
    import json
    with zipfile.ZipFile(path) as archive:
        meta = json.loads(archive.read("dnfmodel-project.json"))
        row = meta["project"]
        reg = registry()
        taken = {p["id"].casefold() for p in reg["projects"]}
        if row["id"].casefold() in taken:
            raise UserError(f"当前工作区已有工程 {row['id']}，未导入。")
        for name in archive.namelist():
            if name == "dnfmodel-project.json":
                continue
            target = (env.WORK / name).resolve()
            if not (target.is_relative_to(env.DESIGN.resolve()) or target.is_relative_to(env.OUTPUT.resolve())):
                raise UserError(f"备份中有越界路径 {name}，未导入。")
            if target.exists():
                raise UserError(f"{name} 已存在，未导入。")
        archive.extractall(env.WORK, [n for n in archive.namelist() if n != "dnfmodel-project.json"])
    reg["projects"].append(dict(row, imported_from=dict(path=str(path), t=now())))
    save_registry(reg)
    return [dict(id=row["id"], designs=row.get("designs", []), from_backup=True)]


def history(pid):
    row = project(pid)
    events = []
    for design in row.get("designs", []):
        for e in read_jsonl(env.DESIGN / design / "history.jsonl"):
            events.append(dict(e, design=design))
    return sorted(events, key=lambda e: e.get("t", ""), reverse=True)
