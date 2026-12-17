"""Export a finished version: run the checks and the build, then gather what a player shares or installs into exports/.

Uses the proven kit commands (grip-check, build) unchanged. Nothing is installed or uploaded here.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .common import UserError, append_jsonl, env, now, out_dir, patch_data, project, read_json, read_jsonl, sha256, stamp, write_json


def run_kit(design, *args, check=True):
    """Run patch.py for one design in its own process, as the kit expects (one project per process)."""
    cmd = [sys.executable, "-X", "utf8", str(env.PATCH_CLI), design, *args]
    environ = dict(os.environ, PYTHONUTF8="1")
    environ.pop("PATCH_ID", None)
    result = subprocess.run(cmd, cwd=env.WORK, env=environ, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and result.returncode:
        raise UserError(f"patch.py {' '.join(args)} 失败（{result.returncode}）：\n{(result.stdout + result.stderr)[-1500:]}")
    return result


def _frames_state(design, data):
    out = out_dir(design, data)
    have = sorted(int(p.stem) for p in (out / "native_frames").glob("[0-9][0-9][0-9][0-9].png")) if (out / "native_frames").is_dir() else []
    missing = [i for i in range(data["frames"]) if i not in set(have)]
    newest = max(((out / "native_frames") / f"{i:04d}.png").stat().st_mtime for i in have) if have else 0
    return out, have, missing, newest


def export(pid, label="", skip_grip=False, skip_build=False):
    row = project(pid)
    design = row.get("current") or row["designs"][0]
    data = patch_data(design)
    if not data:
        raise UserError("这个工程还没有建立职业工程，无法导出。")
    out, have, missing, newest = _frames_state(design, data)
    if missing:
        raise UserError(f"还有 {len(missing)} 帧没画（工作台帧号 {missing[0] + 1} 起）。补齐后再导出，小样请在工作台查看。")
    notes = []
    grip = out / "qa" / "grip" / "all" / "report.json"
    if not skip_grip and (not grip.exists() or grip.stat().st_mtime < newest):
        run_kit(design, "grip-check", "--weapon=all")
    report = read_json(grip, {}) if grip.exists() else {}
    if report.get("flagged"):
        notes.append(f"握点检查有 {len(report['flagged'])} 帧待看（工作台帧号 {report['flagged'][:12]}）。导出不阻止，但请先确认是遮挡而不是脱手。")
    try:
        sys.path.insert(0, str(env.HERE / "workbench"))
        import issues as review_log
        state = review_log.replay(design)["issues"]
    except Exception:  # noqa: BLE001 - an unreadable review log must not hide the export
        state = []
    open_ = [i["issue"] for i in state if i["status"] == "open"]
    fixed = [i["issue"] for i in state if i["status"] == "fixed"]
    if open_ or fixed:
        notes.append(f"工作台还有 {len(open_)} 个待修、{len(fixed)} 个已修待玩家复核的问题（#{'、#'.join(map(str, (open_ + fixed)[:8]))}）。"
                     "导出不阻止，但先告诉玩家这些还没解决。")
    from . import plan as plans
    from . import motion
    try:  # before export: every action against the class rules, on the frames as they are now
        motion_report = motion.analyse(row["id"])
        msum = dict(problems=motion_report.get("problems", 0), open=motion_report.get("open", 0),
                    flagged=motion_report["summary"]["flagged"], no_data=motion_report["summary"]["no_data"],
                    report=env.rel(motion.folder(design) / "report.md"))
        if msum["open"]:
            notes.append(f"动作检查有 {msum['open']} 条没看过的发现（其中问题 {msum['problems']} 条），在 {msum['report']}。导出不阻止，先看证据图。")
    except Exception as exc:  # noqa: BLE001 - the motion review must never stop an export
        msum = dict(error=f"{type(exc).__name__}: {exc}")
    unchecked = plans.unverified_grips(design, data)
    if unchecked:
        notes.append(f"有 {len(unchecked)} 帧的握持没人核对过（工作台帧号 {[s + 1 for s in unchecked[:12]]}）。")
    stage_view = stage_manifest(design, data)
    if stage_view.get("not_reviewed"):
        notes.append(f"有 {len(stage_view['not_reviewed'])} 组动作 Agent 还没看图复核（{'、'.join(stage_view['not_reviewed'][:8])}）。导出不阻止，先告诉玩家。")
    if stage_view.get("repairs_for_player"):
        notes.append(f"有 {len(stage_view['repairs_for_player'])} 处自动修了两次还不理想，留着最好的一版，请玩家看过再分享。")
    npk = out / f"{data['npk_stem']}_v{int(data['version']):02d}.NPK"
    if not skip_build:
        if npk.exists() and npk.stat().st_mtime < newest:
            notes.append(f"上次打包后有帧更新，已重新打包 {npk.name}。")
        run_kit(design, "build")
    if not npk.exists():
        raise UserError(f"没有找到打包结果 {npk.name}。")
    validation = read_json(out / "validation.json", {})
    target = env.EXPORTS / row["id"] / f"{stamp()}_{(label or 'v%02d' % int(data['version']))[:40]}"
    target.mkdir(parents=True)
    files = []
    for path in (npk, out / "validation.json", out / "安装说明.txt", out / "preview" / "hero_compare.gif", out / "preview" / "index.html"):
        if path.exists():
            if path.suffix in (".json", ".html", ".txt"):  # shared with other players: no user name or local folders inside
                (target / path.name).write_text(_scrub(path.read_text("utf-8", errors="replace")), "utf-8")
            else:
                shutil.copy2(path, target / path.name)
            files.append(path.name)
    audio = sorted((out / "audio").glob("*.npk")) if (out / "audio").is_dir() else []
    for path in audio:
        (target / "sound").mkdir(exist_ok=True)
        shutil.copy2(path, target / "sound" / path.name)
        files.append(f"sound/{path.name}")
    for report_path in sorted((out / "video").glob("*/build_report.json")) if (out / "video").is_dir() else []:
        built = read_json(report_path)
        for key in ("package", "file"):
            if built.get(key) and (env.WORK / built[key]).is_file():
                src = env.WORK / built[key]
                (target / "video").mkdir(exist_ok=True)
                shutil.copy2(src, target / "video" / src.name)
                files.append(f"video/{src.name}")
    mock = [i["slot"] for i in read_json(env.DESIGN / design / "audio" / "manifest.json", {"items": []})["items"] if i.get("mock")]
    mock += [i["id"] for i in read_json(env.DESIGN / design / "video" / "manifest.json", {"items": []})["items"] if i.get("mock")]
    manifest = dict(schema=1, project=row["id"], name=row["name"], design=design, version=data["version"], label=label, created=now(),
                    tool=env.tool_version(), files=[dict(name=f, sha256=sha256(target / f)) for f in files],
                    frames=len(have), validation=dict(decoded_frames_match=validation.get("decoded_frames_match_rendered_pngs"),
                                                      game_runtime_validated=validation.get("game_runtime_validated", False)),
                    grip=dict(flagged=report.get("flagged", []), manual=len(report.get("manual", [])), missing=report.get("missing", [])),
                    issues=dict(open=open_, fixed_awaiting_review=fixed), grip_unchecked=[s + 1 for s in unchecked], motion=msum,
                    stage=stage_view,
                    notes=notes, contains_mock=mock, ingame_verified=False,
                    statement="离线打包和回读校验已通过。是否在游戏里正常显示需要玩家进游戏确认。")
    write_json(target / "manifest.json", manifest)
    (target / "先看我.txt").write_text(
        f"{row['name']}\n\n"
        f"1. 先退出游戏。\n2. 把 {npk.name} 放进游戏目录的 ImagePacks2 文件夹。\n"
        + ("· sound 文件夹里的音效包放进游戏的 SoundPacks 文件夹（先备份，效果未经本工具实机验证）。\n" if audio else "")
        + ("· video 文件夹里的 .NPK 放进 ImagePacks2；.bk2 替换游戏 Video/Character/Cutscene_buf 里的同名文件（先备份原文件）。\n"
           if any(f.startswith("video/") for f in files) else "")
        + "卸载：退出游戏，把放进去的文件拿走即可。\n\n"
        + "\n".join(notes) + ("\n" if notes else "")
        + ("注意：本版包含测试用的模拟素材，不要分享。\n" if mock else "")
        + "离线校验通过，游戏内效果请自己确认。\n", "utf-8", newline="\r\n")
    append_jsonl(env.DESIGN / design / "exports.jsonl", dict(op="export", folder=env.rel(target), npk=npk.name, sha256=sha256(npk), label=label))
    return dict(folder=str(target), files=files, notes=notes, npk=npk.name, contains_mock=mock)


def stage_manifest(design, data):
    """The production stage as the export records it: phase and, per level, which action groups are not there yet.
    Uses the frames as they are now (after the motion review that export just ran)."""
    try:
        from . import stage
        s = stage.summary(design, data, limit=0)
    except Exception as exc:  # noqa: BLE001 - the stage view must never stop an export
        return dict(error=f"{type(exc).__name__}: {exc}")
    groups = s.get("groups", [])
    return dict(phase=s["phase"], phase_text=s["phase_text"], counts=s.get("counts", {}),
                machine_not_passed=[g["action"] for g in groups if g["machine"]["state"] not in ("pass",)],
                not_reviewed=[g["action"] for g in groups if g["agent"]["state"] != "ok"],
                player_approved=[g["action"] for g in groups if g["player"]["state"] == "approved"],
                player_to_look=[g["action"] for g in groups if g["player"]["state"] in ("changed", "asked_again", "missing")],
                repairs_for_player=[r["key"] for r in s.get("repairs", {}).get("escalated", [])],
                waiting=[w["text"] for w in s.get("waiting", [])], gaps=s.get("gaps", []))


def _scrub(text):
    """Replace this computer's folders in a shared text file: workspace, game, tool, home (also JSON-escaped forms)."""
    places = [(env.WORK, "<工作区>"), (env.TOOL, "<dnfmodel>"), (env.STATE, "<dnfmodel 本机数据>")]
    try:
        import dnf_paths
        places.append((dnf_paths.resolve_game().parent, "<游戏目录>"))
    except Exception:  # noqa: BLE001 - no game here: nothing to hide
        pass
    places.append((Path(os.path.expanduser("~")), "<用户目录>"))
    for folder, label in sorted(places, key=lambda x: -len(str(x[0]))):
        for form in {str(folder), str(folder).replace("\\", "/"), json.dumps(str(folder))[1:-1]}:
            if len(form) > 3:
                text = text.replace(form, label)
    return text


def exports(pid):
    row = project(pid)
    rows = []
    for design in row.get("designs", []):
        rows += read_jsonl(env.DESIGN / design / "exports.jsonl")
    return sorted(rows, key=lambda r: r.get("t", ""), reverse=True)
