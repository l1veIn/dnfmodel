"""Versions of a project's own work: snapshots, restore, save-as copies, backups and importing projects from another workspace.

What a design owns (its MANAGED set) is a list of folders, each restored exactly:

- design/<design>/            settings, prompts, brief, workbench manual edits (frame_edits/), audio and video work
- output/<out>/native_frames/ the finished frames
- output/<out>/layers/        layer art the frame editor composites
- the folder workbench/frame_edit.json points at, wherever it is in the workspace (``ref/<path>`` in a snapshot)
- output/<out>/parts/         original large drawings, with --raw

Inside them, logs that must never go back in time (KEEP_LOGS: the review log, gate verdicts and this history) are copied into
snapshots but never restored or removed, and caches (``*.log``, ``__pycache__``, ``node_modules``) are ignored. Restoring
first snapshots the current state ('before_restore'), then makes every managed folder match the snapshot: changed files are
put back, files added later are removed. Files are staged and swapped in, and a failure midway puts every touched file
back. Game-derived materials are never copied: they are rebuilt from the client (``patch <design> composites``).

Snapshots (schema 3) keep file contents once in the workspace content store (``store/sha256/<aa>/<sha256>``, see
efficiency.py): a snapshot folder holds its manifest and a copy of the finished frames (DIRECT, read there by other tools);
every other entry names the sha256 of its content in the store, and a file that did not change since the last snapshot
costs nothing. Kept records (KEEP_LOGS, KEEP_FOLDERS) are listed with their hash but are
never restored, as before. Snapshots of schema 2 and earlier (full copies in the snapshot folder) restore unchanged.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from .common import (UserError, append_jsonl, env, now, out_dir, patch_data, read_json, read_jsonl, registry, save_registry,
                     sha256, stamp, valid_id, write_json, project)

# stage.json holds the production stage records (agent reviews, repair attempts and their counts, restore events), every
# one bound to the pixels it was made on: going back in time would reset the repair limit, so it is kept like the others.
# workbench/decisions.jsonl: the player's button presses in the workbench (workbench/player.py), append-only like issues.
# motion/reviews.json: the agent's verdicts on motion findings, each bound to the pixels it judged (like stage.json).
KEEP_LOGS = frozenset(("workbench/issues.jsonl", "workbench/gates.jsonl", "workbench/decisions.jsonl", "history.jsonl",
                       "production.json", "stage.json", "motion/reviews.json"))
# Records that only grow: the generated sheets the frames were cut from, their import logs and check boards. Restoring the
# picture must not delete the raw drawings made after the snapshot (they stay in before_restore anyway, but kept is kinder).
# stage_candidates/ keeps every automatic repair candidate, the best one of which the player may still pick; repair/ keeps
# the repair jobs with their candidates and the exact copies of adopted frames' previous files (undo needs them).
KEEP_FOLDERS = ("sheets/", "stage_candidates/", "repair/")
SKIP_DIRS = frozenset(("__pycache__", "node_modules", ".git"))
TEMP_SUFFIX = ".dnfmodel-tmp"
FRAME_EDITS = "design/workbench/frame_edits/"
MANIFEST_SCHEMA = 3
# Still copied into the snapshot folder: the finished frames are small and other tools read them there directly
# (boards.py _snapshot_frames, repair.py _snapshot_frames, the workbench before/after views).
DIRECT = ("output/native_frames/",)
BACKUP_META = "dnfmodel-project.json"
_replace = os.replace  # every swap during a restore goes through here, so a test can make one fail


# ---------------------------------------------------------------- the managed set


def _junk(name):
    return name.endswith(".log") or name.endswith(TEMP_SUFFIX) or (name.startswith(".") and name.endswith(".tmp"))


def _walk(base):
    """Files under base as (path, posix path relative to base), without caches, temp files or staging folders."""
    base = Path(base)
    if not base.is_dir():
        return
    found = []
    for folder, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith((".restore-", ".import-")))
        for name in files:
            if not _junk(name):
                path = Path(folder) / name
                found.append((path, path.relative_to(base).as_posix()))
    yield from sorted(found, key=lambda item: item[1])


def _ws(path):
    return Path(path).resolve().relative_to(env.WORK.resolve()).as_posix()


def _layer_ref(design, base=None):
    """The layer folder the frame editor reads for this design, when it is inside the workspace."""
    base = Path(base or env.WORK)
    try:
        config = json.loads((base / "design" / design / "workbench" / "frame_edit.json").read_text("utf-8-sig"))
    except (OSError, ValueError):
        return None
    layers = config.get("layers") if isinstance(config, dict) else None
    if not isinstance(layers, str) or not layers or Path(layers).is_absolute():
        return None
    folder = (base / layers).resolve()
    if folder == base.resolve() or not folder.is_relative_to(base.resolve()):
        return None
    return folder


def _roots(design, data, raw=False):
    """The folders a design owns, as (snapshot prefix, workspace folder)."""
    roots = [("design/", env.DESIGN / design)]
    out = out_dir(design, data) if data else None
    if out is not None:
        roots += [("output/native_frames/", out / "native_frames"), ("output/layers/", out / "layers")]
        if raw:
            roots.append(("output/parts/", out / "parts"))
    layers = _layer_ref(design)
    if layers is not None and not any(_overlaps(layers, folder) for _, folder in roots):
        if out is not None and layers.is_relative_to(out.resolve()):
            roots.append((f"output/{layers.relative_to(out.resolve()).as_posix()}/", layers))
        else:
            roots.append((f"ref/{_ws(layers)}/", layers))
    return roots


def _overlaps(a, b):
    a, b = Path(a).resolve(), Path(b).resolve()
    return a.is_relative_to(b) or b.is_relative_to(a)


def _kept(snap_path):
    if not snap_path.startswith("design/"):
        return False
    rel = snap_path[len("design/"):]
    return rel in KEEP_LOGS or rel.startswith(KEEP_FOLDERS)


def _manifest_roots(manifest):
    """(prefix, workspace folder, existed) for every managed folder of a snapshot, also for snapshots made by 0.1.0."""
    design = manifest["design"]
    if manifest.get("roots"):
        return [(r["prefix"], env.WORK / r["path"], r.get("existed", True)) for r in manifest["roots"]]
    roots = [("design/", env.DESIGN / design, True)]
    if manifest.get("out"):
        out = env.OUTPUT / manifest["out"]
        roots.append(("output/native_frames/", out / "native_frames", True))
        if any(f["path"].startswith("output/parts/raw/") for f in manifest["files"]):
            roots.append(("output/parts/raw/", out / "parts" / "raw", True))
    return roots


# ---------------------------------------------------------------- snapshots


def _snap_file(source, entry):
    """Where the content of one manifest entry is: the content store (schema 3) or the snapshot folder (older)."""
    if entry.get("store") == "sha256":
        from .efficiency import store_path
        return store_path(entry["sha256"])
    return source / entry["path"]


def _clean_label(label):
    return re.sub(r"[^\w\u4e00-\u9fff-]+", "_", label or "snapshot").strip("_")[:40] or "snapshot"


def snapshot(pid, label="", raw=False, quiet=False, design=None):
    row = project(pid)
    design = design or row.get("current") or (row.get("designs") or [None])[0]
    if not design or not (env.DESIGN / design).is_dir():
        raise UserError(f"工程 {pid} 还没有设计文件夹，没有可保存的内容。")
    data = patch_data(design)
    label = _clean_label(label)
    base = env.BACKUPS / row["id"] / f"{stamp()}_{label}"
    target, n = base, 1
    while target.exists():
        n += 1
        target = base.with_name(f"{base.name}_{n}")
    created_ns = time.time_ns()
    roots, files = [], []
    from .efficiency import put
    for prefix, folder in _roots(design, data, raw):
        roots.append(dict(prefix=prefix, path=_ws(folder), existed=folder.is_dir()))
        for path, rel in _walk(folder):
            if (prefix + rel).startswith(DIRECT):
                dest = target / prefix / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
                files.append(dict(path=prefix + rel, sha256=sha256(dest), bytes=dest.stat().st_size))
                continue
            stored = put(path)  # content once in store/sha256; an unchanged file is not copied again
            files.append(dict(path=prefix + rel, sha256=stored["sha256"], bytes=stored["bytes"], store="sha256",
                              mtime_ns=path.stat().st_mtime_ns))
    manifest = dict(schema=MANIFEST_SCHEMA, project=row["id"], design=design, label=label, created=now(), created_ns=created_ns,
                    tool=env.tool_version(), out=data.get("out") if data else None, raw=raw, roots=roots,
                    frames=sum(1 for f in files if f["path"].startswith("output/native_frames/")), files=files)
    target.mkdir(parents=True, exist_ok=True)
    write_json(target / "manifest.json", manifest)
    append_jsonl(env.DESIGN / design / "history.jsonl", dict(op="snapshot", snapshot=target.name, label=label, files=len(files)))
    if not quiet:
        print(f"已保存快照 {target.name}，{len(files)} 个文件。")
    return dict(name=target.name, path=env.rel(target), files=len(files), frames=manifest["frames"])


def _created_ns(manifest, name):
    if manifest.get("created_ns"):
        return int(manifest["created_ns"])
    try:
        return int(datetime.fromisoformat(manifest["created"]).timestamp()) * 1_000_000_000
    except (KeyError, TypeError, ValueError):
        pass
    try:
        return int(datetime.strptime(name[:15], "%Y%m%d-%H%M%S").timestamp()) * 1_000_000_000
    except ValueError:
        return 0


def snapshots(pid):
    row = project(pid)
    folder = env.BACKUPS / row["id"]
    rows = []
    for path in folder.glob("*/manifest.json") if folder.is_dir() else []:
        try:
            m = read_json(path)
        except (OSError, ValueError, UserError):
            continue
        rows.append(dict(name=path.parent.name, label=m.get("label"), created=m.get("created"), frames=m.get("frames"),
                         files=len(m.get("files", [])), design=m.get("design"), _order=_created_ns(m, path.parent.name)))
    rows.sort(key=lambda r: (r["_order"], r["name"]), reverse=True)
    for r in rows:
        r.pop("_order")
    return rows


def _pick(pid, name):
    rows = snapshots(pid)
    if not rows:
        raise UserError("这个工程还没有快照。")
    if name in (None, "", "latest", "上一个"):
        return rows[0]["name"]
    label = _clean_label(name)
    for test in (lambda r: r["name"] == name, lambda r: r.get("label") in (name, label), lambda r: name in r["name"]):
        hits = [r["name"] for r in rows if test(r)]
        if hits:
            return hits[0]
    raise UserError("找不到这个快照。可选：" + "、".join(f"{r['name']}" for r in rows[:8]))


# ---------------------------------------------------------------- restore


def _plan(source, manifest, roots):
    """What restoring makes of the workspace: (target, snapshot file or None to remove, sha256)."""
    wanted = {}
    for f in manifest["files"]:
        if _kept(f["path"]):
            continue
        for prefix, folder, _ in roots:
            if f["path"].startswith(prefix):
                wanted[folder / f["path"][len(prefix):]] = (_snap_file(source, f), f["sha256"], f.get("mtime_ns"))
                break
    plan = []
    for prefix, folder, _ in roots:
        for path, rel in _walk(folder):
            if (prefix + rel).startswith("design/") and _kept(prefix + rel):
                continue
            if path not in wanted:
                plan.append((path, None, None, None))
    for target, (src, digest, mtime_ns) in wanted.items():
        if not (target.is_file() and target.stat().st_size == src.stat().st_size and sha256(target) == digest):
            plan.append((target, src, digest, mtime_ns))
    return plan


def _prune(folder, keep_root):
    """Remove folders a restore left empty, deepest first. Caches such as node_modules are not entered."""
    if not folder.is_dir():
        return
    found = []
    for path, dirs, _ in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith((".restore-", ".import-"))]
        found.append(Path(path))
    for path in reversed(found):
        if path == folder and keep_root:
            continue
        try:
            if not any(path.iterdir()):
                path.rmdir()
        except OSError:
            pass


def _swap(plan, staging, pick=None):
    """Put every planned file in place. On any failure, every touched file goes back and the error is raised."""
    new, old = staging / "new", staging / "old"
    try:
        for i, (target, src, digest, mtime_ns) in enumerate(plan):
            if src is not None:
                staged = new / str(i)
                staged.parent.mkdir(parents=True, exist_ok=True)
                # copyfile, not copy2: a stored object is read-only and its time is when it was first stored; the restored
                # file is writable and gets the file time it had when the snapshot was made.
                shutil.copyfile(src, staged)
                if mtime_ns:
                    os.utime(staged, ns=(mtime_ns, mtime_ns))
                else:
                    shutil.copystat(src, staged)
                if sha256(staged) != digest:
                    raise UserError(f"快照文件 {src.name} 复制后校验失败，未恢复，工程没有改动。")
    except OSError as exc:
        raise UserError(f"准备恢复的文件时失败（{exc}），未恢复，工程没有改动。常见原因是磁盘空间不足。") from exc
    # The journal says where every file goes before the first one moves: a restore killed while moving files (power cut,
    # closed terminal) is found by pending_restores() and put back by recover().
    write_json(staging / "journal.json", dict(phase="moving", snapshot=pick, t=now(), entries=[
        dict(i=i, target=str(target), src=src is not None, existed=target.exists()) for i, (target, src, _, _) in enumerate(plan)]))
    done = []
    try:
        for i, (target, src, _, _) in enumerate(plan):
            moved = None
            if target.exists():
                moved = old / str(i)
                moved.parent.mkdir(parents=True, exist_ok=True)
                _replace(target, moved)
            done.append((target, moved))
            if src is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                _replace(new / str(i), target)
    except BaseException as exc:
        stuck = []
        for target, moved in reversed(done):
            try:
                target.unlink(missing_ok=True)
                if moved is not None:
                    os.replace(moved, target)
            except OSError:
                stuck.append(target)
        if stuck:
            raise UserError(f"恢复中途失败（{exc}），有 {len(stuck)} 个文件没能放回，原文件保存在 {staging}。"
                            "不要删除这个文件夹，恢复前的状态也另存为快照 before_restore。") from exc
        raise UserError(f"恢复中途失败（{exc}），已把文件放回恢复前的样子，工程没有改动。"
                        "常见原因是工作台或看图软件正在打开这些图片，关掉后再试。") from exc
    return done


def pending_restores(pid_or_id):
    """Restores that stopped while moving files (the process was killed): [{folder, snapshot, t, files}]."""
    folder = env.BACKUPS / pid_or_id
    out = []
    for staging in sorted(folder.glob(".restore-*")) if folder.is_dir() else []:
        journal = read_json(staging / "journal.json", None)
        if not journal or journal.get("phase") != "moving":
            if not any(p.is_file() for p in (staging / "old").rglob("*")):
                continue  # killed while copying: nothing in the project was touched
        out.append(dict(folder=staging, snapshot=(journal or {}).get("snapshot"), t=(journal or {}).get("t"),
                        files=len((journal or {}).get("entries", []))))
    return out


def pending_text(pid_or_id):
    """One line for status / resume / stage when a restore did not finish, or ''."""
    left = pending_restores(pid_or_id)
    if not left:
        return ""
    snap = left[-1].get("snapshot")
    return (f"上次恢复{('快照 ' + snap) if snap else ''}没做完（进程中途被关掉），有的帧可能暂时不在原处，不要重画。"
            f"运行 dnfmodel restore {pid_or_id} --recover 放回恢复前的样子，再按需重新恢复。")


def _recover_one(staging):
    """Undo a restore that was killed while moving files: every original goes back from old/, every file it had put in a
    place that was empty before is removed. Returns (put back, removed)."""
    journal = read_json(staging / "journal.json", None)
    old, new = staging / "old", staging / "new"
    back = removed = 0
    if journal is None:  # an older tool, or the journal itself was not written: put back what was moved out, by index
        if any(p.is_file() for p in old.rglob("*")):
            raise UserError(f"{env.rel(staging)} 里有上次恢复移走的文件，但没有记录它们原来的位置（旧版本留下的）。"
                            "不要删除这个文件夹；恢复前的状态在快照 before_restore 里，可以 restore 那个快照。")
        shutil.rmtree(staging, ignore_errors=True)
        return 0, 0
    for e in reversed(journal["entries"]):
        target = Path(e["target"])
        moved = old / str(e["i"])
        if moved.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(moved, target)
            back += 1
        elif e["src"] and not e["existed"] and not (new / str(e["i"])).exists() and target.exists():
            target.unlink()
            removed += 1
    shutil.rmtree(staging, ignore_errors=True)
    return back, removed


def recover(pid):
    """dnfmodel restore <id> --recover: put back what interrupted restores moved. dict(recovered, back, removed)."""
    row = project(pid)
    from . import plan as plans
    with plans.locked(env.BACKUPS / row["id"] / "restore.lock", timeout=300):
        pending = pending_restores(row["id"])
        busy = {str(item["folder"]) for item in pending}
        for staging in (env.BACKUPS / row["id"]).glob(".restore-*"):
            if str(staging) not in busy:
                shutil.rmtree(staging, ignore_errors=True)  # killed while copying: the project was never touched
        done = []
        for item in pending:
            back, removed = _recover_one(item["folder"])
            done.append(dict(snapshot=item.get("snapshot"), back=back, removed=removed))
        if done:
            design = row.get("current") or (row.get("designs") or [row["id"]])[0]
            append_jsonl(env.DESIGN / design / "history.jsonl", dict(op="restore_recovered", items=done))
    return dict(recovered=len(done), items=done,
                back=sum(d["back"] for d in done), removed=sum(d["removed"] for d in done))


def restore(pid, name=None, only_frames=False):
    """Bring a snapshot back exactly. The current state is saved first as a 'before_restore' snapshot. One restore at a
    time per project (a second one waits); an earlier restore that was killed is put back first."""
    row = project(pid)
    from . import plan as plans
    with plans.locked(env.BACKUPS / row["id"] / "restore.lock", timeout=300):
        recovered = recover(pid)
        result = _restore(pid, name, only_frames)
    if recovered and recovered["recovered"]:
        result["recovered"] = recovered
        result["note"] = ("先放回了上次没做完的恢复移走的文件，再恢复这次的快照。\n" + (result.get("note") or "")).strip()
    return result


def _restore(pid, name=None, only_frames=False):
    row = project(pid)
    pick = _pick(pid, name)
    source = env.BACKUPS / row["id"] / pick
    manifest = read_json(source / "manifest.json")
    for f in manifest["files"]:
        if _kept(f["path"]):
            continue  # kept records are never restored: no need to read them
        src = _snap_file(source, f)
        if not src.is_file() or sha256(src) != f["sha256"]:
            raise UserError(f"快照 {pick} 中的 {f['path']} 缺失或校验失败，未恢复。"
                            + ("（内容库 store/sha256 里缺这个文件：别手动删除 store 文件夹。）" if f.get("store") else ""))
    design = manifest["design"]
    roots = _manifest_roots(manifest)
    if only_frames:
        roots = [r for r in roots if r[0] != "design/"]
        roots.append((FRAME_EDITS, env.DESIGN / design / "workbench" / "frame_edits",
                      any(f["path"].startswith(FRAME_EDITS) for f in manifest["files"])))
    plan = _plan(source, manifest, roots)
    stage_before = _stage_hook("before_restore", design)
    fixes_before = _fixes_hook(design)
    raw = any(prefix.startswith("output/parts/") for prefix, _, _ in roots)
    before = snapshot(pid, "before_restore", raw=raw, quiet=True, design=design)
    staging = Path(tempfile.mkdtemp(prefix=".restore-", dir=env.BACKUPS / row["id"]))
    write_json(staging / "journal.json", dict(phase="copying", snapshot=pick, t=now(), entries=[]))
    try:
        _swap(plan, staging, pick)
    except UserError:
        if not any(p.is_file() for p in (staging / "old").rglob("*")):  # keep it only when files could not go back
            shutil.rmtree(staging, ignore_errors=True)
        _prune_roots(roots)
        raise
    shutil.rmtree(staging, ignore_errors=True)
    _prune_roots(roots)
    if not only_frames and design in row.get("designs", []) and row.get("current") != design:
        reg = registry()
        for entry in reg["projects"]:
            if entry["id"] == row["id"]:
                entry["current"] = design
        save_registry(reg)
    written = sum(1 for _, src, _, _ in plan if src is not None)
    removed = len(plan) - written
    append_jsonl(env.DESIGN / design / "history.jsonl",
                 dict(op="restore", snapshot=pick, saved_before=before["name"], files=written, removed=removed, frames_only=only_frames))
    staged = _stage_hook("after_restore", design, stage_before or {}, pick) or {}
    note = ""
    if not only_frames and not (env.DESIGN / design / "patch.json").is_file():
        # A snapshot from the interview, before `new`: the class project goes, the originals and drawn frames (never part of
        # that snapshot) stay, and the project is back in the interview so `dnfmodel new` with the same ID builds it again.
        kept = [p for p in (env.MATERIALS / f"{design}_source", env.OUTPUT / f"{design}_v01") if p.exists()]
        reg = registry()
        for entry in reg["projects"]:
            if entry["id"] == row["id"]:
                entry["stage"] = "interview"
        save_registry(reg)
        note = ("这个快照在建立职业工程之前（访谈阶段）。" + ("原版资料和已画的帧不在快照范围内，保留着；" if kept else "")
                + "用同一个项目 ID 运行 dnfmodel new 会重新建立职业工程" + ("并接着用它们。" if kept else "。"))
    if staged.get("text"):
        note = (note + "\n" if note else "") + staged["text"]
    reopened = _fixes_hook(design, fixes_before, pick)
    try:
        from . import plan as plans
        revived = plans.revive_approvals(design)
    except Exception:  # noqa: BLE001 - the restore itself is what matters; the stage view still compares the pixels
        revived = []
    if revived:
        note = (note + "\n" if note else "") + f"{'、'.join(revived)} 恢复成了玩家确认时的画面，确认重新生效。"
    if reopened:
        note = (note + "\n" if note else "") + ("问题单 " + "、".join(f"#{n}" for n in reopened)
                                              + " 的修改随恢复撤回了，已自动退回“待修”（原因记在问题单里）。")
    return dict(restored=pick, files=written, removed=removed, before=before["name"], design=design, note=note,
                stage=dict(changed=staged.get("affected", []), missing=staged.get("missing", [])), reopened_issues=reopened)


def _stage_hook(name, design, *args):
    """Production stage bookkeeping around a restore (stage.before_restore / after_restore). Never stops a restore."""
    try:
        from . import stage
        return getattr(stage, name)(design, *args)
    except Exception:  # noqa: BLE001 - the restore itself is what matters; the stage view recomputes from the pixels anyway
        return None


def _fixes_hook(design, before=None, pick=None):
    """Around a restore: the frames of fixed issues before it (before is None), then reopen the fixes it took back."""
    try:
        from . import followup
        if before is None:
            return followup.fixed_frames_now(design)
        return followup.reopen_changed(design, f"恢复快照 {pick}", before=before)
    except Exception:  # noqa: BLE001 - the restore itself is what matters; `dnfmodel issues` still shows every issue
        return {} if before is None else []


def _prune_roots(roots):
    for prefix, folder, existed in roots:
        _prune(folder, keep_root=existed or prefix == "design/")


# ---------------------------------------------------------------- save as


def fork(pid, new_id, name=None):
    """Save a copy as a new project: own design folder, own output folder, own NPK name."""
    if not valid_id(new_id):
        raise UserError("新工程 ID 用英文字母、数字、下划线或短横线。")
    row = project(pid)
    reg = registry()
    if any(new_id.casefold() in {p["id"].casefold(), *map(str.casefold, p.get("designs", []))} for p in reg["projects"]):
        raise UserError(f"ID {new_id} 已存在。")
    design = row.get("current") or (row.get("designs") or [None])[0]
    if not design:
        raise UserError(f"工程 {pid} 还没有设计文件夹，无法另存。")
    if (env.DESIGN / new_id).exists():
        raise UserError(f"design/{new_id} 已存在，未覆盖。")
    old_data = patch_data(design)
    old_out = out_dir(design, old_data) if old_data else None
    new_out = None
    if old_data:
        new_out = env.OUTPUT / f"{new_id}_v{int(old_data.get('version', 1)):02d}"
        if new_out.exists():
            raise UserError(f"output/{new_out.name} 已存在，未覆盖。")
    shutil.copytree(env.DESIGN / design, env.DESIGN / new_id,
                    ignore=shutil.ignore_patterns("*.log", "__pycache__", "node_modules", "issues.jsonl", "gates.jsonl", "history.jsonl"))
    data = patch_data(new_id)
    if data:
        stem = re.sub(r"[^A-Za-z0-9_]", "_", new_id)
        data.update(out=new_out.name, npk_stem=f"A_{stem}")
        data["title"] = (name or row["name"]) + " · 另存"
        for folder in ("native_frames", "layers"):
            if (old_out / folder).is_dir():
                shutil.copytree(old_out / folder, new_out / folder)
        write_json(env.DESIGN / new_id / "patch.json", data)
        layers = _layer_ref(design)
        config = env.DESIGN / new_id / "workbench" / "frame_edit.json"
        if layers is not None and config.exists() and layers.is_relative_to(old_out.resolve()):
            # The copy edits its own layers, not the original's.
            write_json(config, dict(read_json(config), layers=_ws(new_out) + "/" + layers.relative_to(old_out.resolve()).as_posix()))
    entry = {k: v for k, v in row.items() if k not in ("stable_release", "current_release", "costs", "summary")}
    entry.update(id=new_id, name=name or f"{row['name']}（另存）", designs=[new_id], current=new_id,
                 npk=[data["npk_stem"]] if data else [], exact_stem=True, forked_from=dict(project=row["id"], design=design, t=now()))
    reg["projects"].insert(0, entry)
    save_registry(reg)
    append_jsonl(env.DESIGN / new_id / "history.jsonl", dict(op="fork", source=row["id"]))
    return entry


# ---------------------------------------------------------------- backup


def _build_files(out):
    """Packed results and previews: kept by a full backup, rebuilt by `build` otherwise."""
    if not out.is_dir():
        return
    for path in sorted(out.iterdir()):
        if path.is_file() and path.suffix.lower() in (".npk", ".sha256", ".json", ".gif"):
            yield path
    for path, _ in _walk(out / "preview"):
        yield path


def backup(pid, target=None, light=False, raw=False):
    """One zip of the project's own work for safekeeping or moving computers. Never game files.

    Full (default): every design's managed set with original drawings, packed results, and all snapshots, so
    `restore` works on the other computer. Light: the work needed to continue (settings, frames, layers, manual edits,
    review log), without snapshots, packed results or (unless raw) original drawings.
    """
    row = project(pid)
    designs = [d for d in row.get("designs", []) if (env.DESIGN / d).is_dir()]
    if not designs:
        raise UserError(f"工程 {pid} 没有设计文件夹，没有可备份的内容。")
    entries = {}
    for design in designs:
        data = patch_data(design)
        for _, folder in _roots(design, data, raw=raw or not light):
            for path, rel in _walk(folder):
                entries[f"{_ws(folder)}/{rel}"] = path
        out = out_dir(design, data) if data else None
        if out is not None and not light:
            for path in _build_files(out):
                entries[_ws(path)] = path
    snaps = 0
    if not light:
        from .efficiency import store_path
        for path, rel in _walk(env.BACKUPS / row["id"]):
            entries[f"backups/{row['id']}/{rel}"] = path
            snaps += rel.endswith("/manifest.json") and rel.count("/") == 1
            if rel.endswith("/manifest.json") and rel.count("/") == 1:
                for f in (read_json(path).get("files") or []):
                    if f.get("store") == "sha256":  # each content once, however many snapshots name it
                        entries[f"store/sha256/{f['sha256'][:2]}/{f['sha256']}"] = store_path(f["sha256"])
    folder = Path(target) if target else env.EXPORTS / row["id"] / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{row['id']}_{stamp()}{'_light' if light else ''}.dnfmodel.zip"
    n = 1
    while path.exists():
        n += 1
        path = path.with_name(f"{row['id']}_{stamp()}_{n}{'_light' if light else ''}.dnfmodel.zip")
    files = [dict(path=name, sha256=sha256(file), bytes=file.stat().st_size) for name, file in sorted(entries.items())]
    meta = dict(schema=2, kind="light" if light else "full", raw=raw or not light, project=row, created=now(),
                tool=env.tool_version(), snapshots=snaps, files=files)
    temp = path.with_name(path.name + TEMP_SUFFIX)
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(BACKUP_META, json.dumps(meta, ensure_ascii=False, indent=2))
        for name, file in sorted(entries.items()):
            archive.write(file, name)
    os.replace(temp, path)
    return dict(path=str(path), files=len(files), bytes=path.stat().st_size, kind=meta["kind"], snapshots=snaps)


# ---------------------------------------------------------------- import


def _same(a, b):
    a, b = Path(a), Path(b)
    return a.is_file() and b.is_file() and a.stat().st_size == b.stat().st_size and sha256(a) == sha256(b)


def _copy_in(src, target):
    """Copy one file so that a crash never leaves a half-written file under the real name."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + TEMP_SUFFIX)
    shutil.copy2(src, temp)
    os.replace(temp, target)


def _import_plan(source, row, designs, copy_builds):
    """Files to bring over for one project, and why it cannot be imported (None when it can). Writes nothing."""
    required, optional, notes = {}, {}, []

    def add(folder, dest, into):
        for path, rel in _walk(folder):
            into.setdefault(f"{dest}/{rel}", path)

    blockers = []
    for design in designs:
        src = source / "design" / design
        add(src, f"design/{design}", required)
        blockers.append((src, env.DESIGN / design))
        try:
            data = read_json(src / "patch.json") if (src / "patch.json").exists() else None
        except UserError as exc:
            return None, None, None, f"{design} 的 patch.json 无法读取（{exc}）"
        if not data:
            continue
        out = data.get("out", f"{design}_v{data.get('version', 1)}")
        src_out = source / "output" / out
        for folder in ("native_frames", "layers", "parts"):
            add(src_out / folder, f"output/{out}/{folder}", required)
            blockers.append((src_out / folder, env.OUTPUT / out / folder))
        layers = _layer_ref(design, source)
        if layers is not None:
            rel = layers.relative_to(source.resolve()).as_posix()
            if layers.is_dir():
                add(layers, rel, required)
                blockers.append((layers, env.WORK / rel))
            else:
                notes.append(f"{design} 的手改图层目录 {rel} 在旧工作区里不存在，帧编辑器打不开这个设计。")
        for folder in ("preview", "qa"):
            add(src_out / folder, f"output/{out}/{folder}", optional)
        if copy_builds and src_out.is_dir():
            for path in sorted(src_out.iterdir()):
                if path.is_file() and path.suffix.lower() in (".npk", ".sha256", ".json", ".gif"):
                    optional.setdefault(f"output/{out}/{path.name}", path)
        mats = data.get("materials")
        if mats and (source / "materials" / mats).is_dir():
            mine = env.MATERIALS / mats
            theirs = dict((rel, path) for path, rel in _walk(source / "materials" / mats))
            if mine.is_dir() and any(rel not in theirs or not _same(theirs[rel], path) for path, rel in _walk(mine)):
                notes.append(f"materials/{mats} 当前工作区已有不同版本，保留现有的。")
            else:
                for rel, path in theirs.items():
                    optional.setdefault(f"materials/{mats}/{rel}", path)
    add(source / "backups" / row["id"], f"backups/{row['id']}", optional)
    for manifest in sorted((source / "backups" / row["id"]).glob("*/manifest.json")):
        try:
            rows = read_json(manifest).get("files") or []
        except (OSError, ValueError, UserError):
            continue
        for f in rows:
            if f.get("store") == "sha256":
                name = f"store/sha256/{f['sha256'][:2]}/{f['sha256']}"
                optional.setdefault(name, source / name)
    # Review logs a retry finds already here (an earlier attempt may have appended to them) are kept as they are.
    logs = {f"design/{d}/{log}" for d in designs for log in KEEP_LOGS}
    for name in logs & required.keys():
        optional[name] = required.pop(name)
    # A folder that already exists here may only be an earlier, interrupted copy of the same files.
    for src, dest in blockers:
        if not dest.is_dir():
            continue
        theirs = {rel for _, rel in _walk(src)} | (KEEP_LOGS if dest.parent == env.DESIGN else set())
        for path, rel in _walk(dest):
            if rel not in theirs:
                return None, None, None, f"当前工作区的 {_ws(path)} 不属于这个旧工程，未覆盖"
    for name, src in required.items():
        target = env.WORK / name
        if target.exists() and not _same(src, target):
            return None, None, None, f"当前工作区的 {name} 与旧工程内容不同，未覆盖"
    for name in [n for n, src in optional.items() if (env.WORK / n).exists() and not _same(src, env.WORK / n)]:
        if name not in logs:
            notes.append(f"{name} 当前工作区已有不同版本，保留现有的。")
        optional.pop(name)
    return required, optional, notes, None


def import_project(source, pid=None, copy_builds=True, rebuild=True):
    """Bring projects from another workspace (an old checkout, a backup zip or a friend's export) into this one.

    Everything is checked before anything is written. Existing projects are never overwritten, a project that cannot be
    imported is skipped with the reason, and running the same import again completes an interrupted one.
    """
    source = Path(source)
    if source.is_file() and source.suffix.lower() == ".zip":
        return _import_zip(source, rebuild)
    reg_path = source / "design" / "projects.json"
    if not reg_path.is_file():
        raise UserError(f"{source} 不是 dnfmodel 工作区（缺 design/projects.json）。")
    if source.resolve() == env.WORK.resolve():
        raise UserError("来源就是当前工作区，无需导入。")
    other = read_json(reg_path).get("projects", [])
    rows = [p for p in other if pid in (None, p["id"]) or (pid and pid in (p.get("designs") or []))]
    if not rows:
        raise UserError(f"{source} 中没有工程 {pid}。可选：" + "、".join(p["id"] for p in other))
    env.ensure_workspace()
    reg = registry()
    taken = {p["id"].casefold() for p in reg["projects"]} | {d.casefold() for p in reg["projects"] for d in p.get("designs", [])}
    results, plans = [], []
    for row in rows:
        designs = row.get("designs") or []
        if row["id"].casefold() in taken or any(d.casefold() in taken for d in designs):
            results.append(dict(id=row["id"], skipped="当前工作区已有同名工程（已导入过或重名），未覆盖"))
            continue
        if not designs:
            extra = f"；旧工作区的 design/{row['id']} 是试验资料，需要时可手动查看" if (source / "design" / row["id"]).is_dir() else ""
            results.append(dict(id=row["id"], skipped="只有登记记录，没有设计文件夹（多为已归档的早期试验），无需导入" + extra))
            continue
        present = [d for d in designs if (source / "design" / d).is_dir()]
        if not present:
            results.append(dict(id=row["id"], skipped="旧工作区里找不到它的设计文件夹"))
            continue
        required, optional, notes, problem = _import_plan(source, row, present, copy_builds)
        if problem:
            results.append(dict(id=row["id"], skipped=problem))
            continue
        result = dict(id=row["id"], designs=present)
        results.append(result)
        plans.append((row, present, required, optional, notes, result))
    for row, present, required, optional, notes, result in plans:
        copied = reused = 0
        for name, src in {**optional, **required}.items():
            target = env.WORK / name
            if target.exists():
                reused += 1
                continue
            _copy_in(src, target)
            copied += 1
        missing = [d for d in row.get("designs", []) if d not in present]
        current = row.get("current") if row.get("current") in present else present[-1]
        entry = dict(row, designs=present, current=current, imported_from=dict(path=str(source), t=now()))
        if missing:
            entry["missing_designs"] = missing
            notes.append("旧工作区缺少这些设计文件夹，未导入：" + "、".join(missing))
        reg = registry()
        reg["projects"].append(entry)
        save_registry(reg)
        append_jsonl(env.DESIGN / current / "history.jsonl", dict(op="import", source=str(source), files=copied, reused=reused))
        result.update(files=copied, reused=reused, notes=notes, materials=regenerable(present, rebuild, current))
    return results


def _member_path(name, pid):
    parts = PurePosixPath(name).parts
    if (not parts or name.startswith(("/", "\\")) or ":" in parts[0] or ".." in parts or "\\" in name
            or parts[0] not in ("design", "output", "backups", "store")
            or (parts[0] == "backups" and (len(parts) < 3 or parts[1] != pid))
            or (parts[0] == "store" and (len(parts) != 4 or parts[1] != "sha256" or parts[3][:2] != parts[2]))):
        raise UserError(f"备份中有越界路径 {name}，未导入。")
    target = (env.WORK / name).resolve()
    if not target.is_relative_to(env.WORK.resolve()):
        raise UserError(f"备份中有越界路径 {name}，未导入。")
    return target


def _import_zip(path, rebuild=True):
    import hashlib
    env.ensure_workspace()
    with zipfile.ZipFile(path) as archive:
        try:
            meta = json.loads(archive.read(BACKUP_META))
        except KeyError:
            raise UserError(f"{path.name} 不是 dnfmodel 备份（缺 {BACKUP_META}）。") from None
        row = meta["project"]
        reg = registry()
        if row["id"].casefold() in {p["id"].casefold() for p in reg["projects"]}:
            raise UserError(f"当前工作区已有工程 {row['id']}，未导入。")
        sums = {f["path"]: f["sha256"] for f in meta.get("files", [])}
        # Every file the backup's list names must be in it: a member lost in copying is named before anything is written.
        names = {info.filename for info in archive.infolist() if not info.is_dir()}
        lost = sorted(set(sums) - names)
        if lost:
            raise UserError(f"备份 {path.name} 少了 {len(lost)} 个文件（如 {lost[0]}），可能复制时没拷全。没有导入，什么都没改。"
                            "重新复制备份文件后再导入。")

        def digest(info):
            h = hashlib.sha256()
            with archive.open(info) as stream:
                for block in iter(lambda: stream.read(1 << 20), b""):
                    h.update(block)
            return h.hexdigest()

        todo, reused, conflicts = [], 0, []
        for info in archive.infolist():
            if info.is_dir() or info.filename == BACKUP_META:
                continue
            target = _member_path(info.filename, row["id"])
            if target.exists():
                if target.is_file() and target.stat().st_size == info.file_size and sha256(target) == digest(info):
                    reused += 1
                else:
                    conflicts.append(info.filename)
                continue
            todo.append((info, target))
        if conflicts:
            raise UserError(f"当前工作区已有 {len(conflicts)} 个内容不同的同名文件（如 {conflicts[0]}），未导入，什么都没改。")
        for info, target in todo:
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(target.name + TEMP_SUFFIX)
            with archive.open(info) as stream, temp.open("wb") as out:
                shutil.copyfileobj(stream, out)
            if info.filename in sums and sha256(temp) != sums[info.filename]:
                temp.unlink(missing_ok=True)
                raise UserError(f"备份中的 {info.filename} 已损坏（校验不符），已停止。重新复制备份文件后再导入一次即可接着完成。")
            os.replace(temp, target)
    designs = [d for d in row.get("designs", []) if (env.DESIGN / d).is_dir()]
    reg = registry()
    reg["projects"].append(dict(row, imported_from=dict(path=str(path), t=now())))
    save_registry(reg)
    current = row.get("current") if row.get("current") in designs else (designs[-1] if designs else None)
    if current:
        append_jsonl(env.DESIGN / current / "history.jsonl", dict(op="import", source=str(path), files=len(todo), reused=reused))
    kind = meta.get("kind") or "light"
    notes = [] if kind == "full" else ["这是精简备份，不含快照和打包结果；快照只在原电脑上。"]
    return [dict(id=row["id"], designs=designs, from_backup=True, kind=kind, files=len(todo), reused=reused,
                 snapshots=len(snapshots(row["id"])), notes=notes, materials=regenerable(designs, rebuild, current))]


# ---------------------------------------------------------------- materials rebuilt from the game


def _game_ready():
    try:
        import dnf_paths
        return dnf_paths.resolve_game() is not None
    except Exception:  # noqa: BLE001 - any problem means: not available now
        return False


REBUILD = ("import sys; sys.path.insert(0, sys.argv[1]); from kit import source; source.export_composites()")


def _rebuild_composites(design):
    environ = {k: v for k, v in os.environ.items() if k != "PATCH_ID"}
    environ.update(PATCH_ID=design, DNFMODEL_HOME=str(env.WORK), PYTHONUTF8="1")
    try:
        result = subprocess.run([sys.executable, "-X", "utf8", "-c", REBUILD, str(env.KIT_SCRIPTS)], cwd=env.WORK, env=environ,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    tail = (result.stderr or result.stdout).strip().splitlines()
    return result.returncode == 0, tail[-1] if tail else ""


def regenerable(designs, rebuild=True, current=None):
    """Game-derived reference frames these designs need (grip-check, review, build). Rebuilt when the game is set up.

    Designs sharing one materials folder are checked once, through the current design.
    """
    rows, seen = [], set()
    ready = None
    for design in sorted(designs, key=lambda d: d != current):
        data = patch_data(design)
        if not data or not data.get("materials") or not data.get("composite_order") or data["materials"] in seen:
            continue
        mats = data["materials"]
        seen.add(mats)
        frames = env.MATERIALS / mats / "reference_composite" / "frames"
        need = int(data.get("frames") or 0)
        have = len(list(frames.glob("*.png"))) if frames.is_dir() else 0
        if need and have >= need:
            continue
        row = dict(design=design, materials=mats, have=have, need=need, state="missing")
        if rebuild:
            ready = _game_ready() if ready is None else ready
            if ready:
                ok, detail = _rebuild_composites(design)
                row["state"] = "rebuilt" if ok else "failed"
                row["detail"] = detail
        command = f"dnfmodel patch {design} composites"
        row["message"] = {
            "rebuilt": f"已从游戏客户端重新生成原版参考帧 materials/{mats}（{need} 帧），握点检查和审核页可以直接用。",
            "failed": f"原版参考帧 materials/{mats} 重新生成失败（{row.get('detail', '')}）。确认游戏路径后运行 {command}。",
            "missing": (f"原版参考帧 materials/{mats} 没有一起带过来（来自游戏文件，可以重新生成）。"
                        f"先用 dnfmodel game 确认本机游戏路径，再运行 {command}，之后握点检查和审核页才能对照原版。"),
        }[row["state"]]
        rows.append(row)
    return rows


def import_text(rows):
    """Short text for people: one line per project, then what to do next."""
    lines = []
    for r in rows:
        if r.get("skipped"):
            lines.append(f"{r['id']}：跳过，{r['skipped']}")
            continue
        extra = f"，含 {r['snapshots']} 个快照" if r.get("snapshots") else ""
        lines.append(f"{r['id']}：已导入（{len(r.get('designs', []))} 个设计{extra}）")
        lines += [f"  {n}" for n in r.get("notes", [])] + [f"  {m['message']}" for m in r.get("materials", [])]
    return "\n".join(lines) or "没有导入任何工程。"


def history(pid):
    row = project(pid)
    events = []
    for design in row.get("designs", []):
        for e in read_jsonl(env.DESIGN / design / "history.jsonl"):
            events.append(dict(e, design=design))
    return sorted(events, key=lambda e: e.get("t", ""), reverse=True)
