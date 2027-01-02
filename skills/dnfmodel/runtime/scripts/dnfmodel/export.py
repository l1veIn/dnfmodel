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


def _frame_shas(design, data):
    from . import plan as plans
    return {str(s): plans.frame_sha(design, data, s) for s in sorted(plans.drawn(design, data))}


def package_state(design, data=None):
    """Whether the package in output is the frames as they are now (review3 M4).

    state: none (no package), current, old (packed from other frames: `changed` lists the workbench frame numbers when the
    build recorded them), unknown (built outside dnfmodel export, or the package no longer matches what was recorded)."""
    data = data if data is not None else (patch_data(design) or {})
    try:
        out = out_dir(design, data)
        npk = out / f"{data['npk_stem']}_v{int(data['version']):02d}.NPK"
    except (KeyError, TypeError, ValueError, UserError):
        return dict(state="none", npk=None)
    if not npk.is_file():
        return dict(state="none", npk=npk.name)
    from . import stage as stages
    npk_sha = sha256(npk)
    digest = stages.frames_digest(design, data)
    record = read_json(out / "npk_frames.json", {}) or {}
    packed, frames = None, None
    if record.get("sha256") == npk_sha:
        packed, frames = record.get("frames_digest"), record.get("frames")
    else:  # an export made before npk_frames.json was written names the package and the frames it was made from
        for row in reversed(read_jsonl(env.DESIGN / design / "exports.jsonl")):
            if row.get("sha256") == npk_sha and row.get("frames_digest"):
                packed = row["frames_digest"]
                break
    state = "unknown" if packed is None else "current" if packed == digest else "old"
    changed = []
    if state == "old" and isinstance(frames, dict):
        now_shas = _frame_shas(design, data)
        changed = sorted(int(k) + 1 for k in set(now_shas) | set(frames) if now_shas.get(k) != frames.get(k))
    return dict(state=state, npk=npk.name, sha256=npk_sha, packed=packed, digest=digest, changed=changed)


def old_package_text(info):
    """One sentence on a package that is not the frames now, for status, stage and export."""
    if info["state"] == "old":
        return (f"{info['npk']} 打包时的画面和现在不一样" + (f"（{_frames(info['changed'])}不同）" if info.get("changed") else "")
                + "，包里不是现在的样子")
    if info["state"] == "unknown":
        return f"不知道 {info['npk']} 是哪一版画面打的包（不是 dnfmodel export 打的，或打包后文件变了）"
    return ""


def _frames_state(design, data):
    out = out_dir(design, data)
    from . import plan as plans
    have = sorted(plans.drawn(design, data))   # an empty frame or one of an unfinished import is not drawn
    missing = [i for i in range(data["frames"]) if i not in set(have)]
    newest = max(((out / "native_frames") / f"{i:04d}.png").stat().st_mtime for i in have) if have else 0
    return out, have, missing, newest


def grip_report_stale(design, data, report_path=None):
    """Player frame numbers the whole-equipment grip report (qa/grip/all/report.json) does not describe as they are now:
    rows made on other pixels (plan.frame_sha, workbench edits included), frames it does not have, and - for old reports
    without fingerprints - frames newer than the report. Every frame when there is no report. File times alone are never
    trusted for reports that name their pixels: a restore brings back old files with old times."""
    from . import plan as plans
    out = out_dir(design, data)
    path = Path(report_path) if report_path else out / "qa" / "grip" / "all" / "report.json"
    have = sorted(plans.drawn(design, data))
    if not path.is_file():
        return [s + 1 for s in have]
    try:
        report = read_json(path)
    except (OSError, ValueError, UserError):
        return [s + 1 for s in have]
    mtime = path.stat().st_mtime
    rows = {r.get("slot"): r for r in report.get("rows", []) if r.get("slot") is not None}
    stale = []
    for s in have:
        row = rows.get(s)
        if row is None:  # drawn since the report (or the report counted it as missing)
            stale.append(s + 1)
        elif row.get("frame_sha"):
            if row["frame_sha"] != plans.frame_sha(design, data, s):
                stale.append(s + 1)
        elif (out / "native_frames" / f"{s:04d}.png").stat().st_mtime > mtime:
            stale.append(s + 1)
    return stale


BAD_LABEL_CHARS = '\\/:*?"<>|'


def check_label(label):
    """The export folder's name part: refused (with the reason) when it would leave the exports folder or Windows cannot
    use it as a folder name. Returns the label to use ('' for none)."""
    label = (label or "").strip()
    if not label:
        return ""
    bad = sorted({c for c in label if c in BAD_LABEL_CHARS or ord(c) < 32})
    if ".." in label or label.startswith(".") or "/" in bad or "\\" in bad:
        raise UserError(f"--label “{label}”不能含路径（/、\\、..）：它只是导出文件夹名字的一部分，导出一定放在 exports/<工程>/ 里。"
                        "换一个名字，例如 --label 第二版。")
    if bad:
        raise UserError(f"--label “{label}”里有 Windows 文件夹名不能用的字符：{' '.join(repr(c)[1:-1] for c in bad)}。"
                        "去掉这些字符再导出，例如 --label 第二版_改手。")
    if label.endswith((" ", ".")):
        raise UserError(f"--label “{label}”不能以空格或句点结尾（Windows 文件夹名会出错）。")
    return label[:40]


def export(pid, label="", skip_grip=False, skip_build=False, allow_old=False):
    """allow_old (--allow-old-package): with --skip-build, export a package that is not the frames as they are now. Without
    it such an export is refused before anything is written; with it the folder name says 旧画面 / 画面未核对."""
    label = check_label(label)
    row = project(pid)
    design = row.get("current") or row["designs"][0]
    data = patch_data(design)
    if not data:
        raise UserError("这个工程还没有建立职业工程，无法导出。")
    if not isinstance(data.get("frames"), int) or data["frames"] <= 0:
        raise UserError(f"design/{design}/patch.json 里没有写帧数（frames），不知道一共要画多少帧，无法导出。按职业补上 frames 再导出。")
    out, have, missing, newest = _frames_state(design, data)
    from . import plan as plans
    if plans.import_in_progress(design):
        raise UserError(plans.interrupted_import_text(design) + "补完后再导出。")
    if missing:
        raise UserError(f"还有 {len(missing)} 帧没画（工作台帧号 {missing[0] + 1} 起）。补齐后再导出，小样请在工作台查看。")
    old_package = None
    if skip_build:
        old_package = package_state(design, data)
        recorded = (read_json(out / "validation.json", {}) or {}).get("sha256")
        # A package its validation.json does not describe is refused further down with that reason.
        if recorded and recorded == old_package.get("sha256") and old_package["state"] in ("old", "unknown") and not allow_old:
            raise UserError(f"--skip-build：{old_package_text(old_package)}，导出去的"
                            + ("不是现在的画面" if old_package["state"] == "old" else "可能不是现在的画面")
                            + "，已停止，没有生成导出文件夹。"
                            f"去掉 --skip-build 重新打包后导出（dnfmodel export {row['id']}）。"
                            "确实要导出这个旧包时加 --allow-old-package，导出文件夹名会带“旧画面”。")
    notes = []    # for the agent: stdout, --json and manifest.json (commands, paths, what to tell the player)
    player = []   # for 先看我.txt: plain words for the player, no paths, commands or instructions to the agent
    grip = out / "qa" / "grip" / "all" / "report.json"
    if not skip_grip and grip_report_stale(design, data, grip):
        run_kit(design, "grip-check", "--weapon=all")
    report = read_json(grip, {}) if grip.exists() else {}
    still = grip_report_stale(design, data, grip) if grip.exists() else []
    if still:
        notes.append(f"握点检查报告和现在的第 {still[:12]} 帧对不上（检查后画面又变了{'，--skip-grip 没有重跑' if skip_grip else ''}），"
                     "这部分结果不算数，导出后请重跑握点检查。")
        player.append(f"{_frames(still)}在最后一次检查之后又改过，拿武器的样子还没重新检查。")
    elif skip_grip and not grip.exists():
        notes.append("--skip-grip：没有握点检查报告，这次导出没有检查拿武器的样子。")
        player.append("这次没有检查拿武器的样子。")
    if report.get("flagged"):
        notes.append(f"握点检查有 {len(report['flagged'])} 帧待看（工作台帧号 {report['flagged'][:12]}）。导出不阻止，但请先确认是遮挡而不是脱手。")
        player.append(f"{_frames(report['flagged'])}拿武器的手可能没对上（也可能只是被挡住），进游戏前带上武器看一眼。")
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
        where = {i["issue"]: _issue_place(i) for i in state}
        if open_:
            player.append(f"还有 {len(open_)} 处你标的问题没改：" + "；".join(where[n] for n in open_[:6]) + _more(open_, 6) + "。")
        if fixed:
            player.append(f"还有 {len(fixed)} 处改好了、等你复核：" + "；".join(where[n] for n in fixed[:6]) + _more(fixed, 6) + "。")
    from . import plan as plans
    from . import motion
    try:  # before export: every action against the class rules, on the frames as they are now
        motion_report = motion.analyse(row["id"])
        msum = dict(problems=motion_report.get("problems", 0), open=motion_report.get("open", 0),
                    flagged=motion_report["summary"]["flagged"], no_data=motion_report["summary"]["no_data"],
                    report=env.rel(motion.folder(design) / "report.md"))
        if msum["open"]:
            notes.append(f"动作检查有 {msum['open']} 条没看过的发现（其中问题 {msum['problems']} 条），在 {msum['report']}。导出不阻止，先看证据图。")
            player.append(f"程序自查动作时还有 {msum['open']} 处没逐条看完，可能有小瑕疵。")
    except Exception as exc:  # noqa: BLE001 - the motion review must never stop an export, but it is never silent
        msum = dict(error=f"{type(exc).__name__}: {exc}")
        notes.append(f"动作检查没跑成（{msum['error']}），这次导出没有动作检查结果，不算通过。先修好再运行 dnfmodel motion {row['id']}。")
        player.append("这次没有做动作自查（程序出错了），动作可能有没发现的问题。")
    if msum.get("no_data"):
        notes.append(f"动作检查有 {len(msum['no_data'])} 组缺数据（{'、'.join(msum['no_data'][:8])}），程序没量，不算通过：看 {msum.get('report')}。")
    unchecked = plans.unverified_grips(design, data)
    if unchecked:
        notes.append(f"有 {len(unchecked)} 帧的握持没人核对过（工作台帧号 {[s + 1 for s in unchecked[:12]]}）。")
        player.append(f"有 {len(unchecked)} 帧拿武器的样子还没人逐帧对过（{_frames([s + 1 for s in unchecked])}）。")
    hidden = plans.hidden_grips(design, data)
    stage_view = stage_manifest(design, data)
    notes += [n for n in stage_view.get("notes", []) if n not in notes]
    player += [p for p in stage_view.get("player_notes", []) if p not in player]
    if stage_view.get("not_reviewed"):
        notes.append(f"有 {len(stage_view['not_reviewed'])} 组动作 Agent 还没看图复核（{'、'.join(stage_view['not_reviewed'][:8])}）。导出不阻止，先告诉玩家。")
        rest = stage_view["not_reviewed"]
        player.append(f"有 {len(rest)} 组动作还没有逐帧看过：{'、'.join(rest[:8])}{_more(rest, 8, '组')}。")
    if stage_view.get("repairs_for_player"):
        notes.append(f"有 {len(stage_view['repairs_for_player'])} 处自动修了两次还不理想，留着最好的一版，请玩家看过再分享。")
        player.append(f"有 {len(stage_view['repairs_for_player'])} 处自动修了两次还不太理想，留的是最好的一版，分享前请你看一眼。")
    npk = out / f"{data['npk_stem']}_v{int(data['version']):02d}.NPK"
    from . import stage as stages
    digest = stages.frames_digest(design, data)
    built_from = out / "npk_frames.json"   # which frames the package in output was packed from (written after each build)
    if not skip_build:
        last = (read_jsonl(env.DESIGN / design / "exports.jsonl") or [{}])[-1]
        if npk.exists() and last.get("frames_digest") != digest:
            notes.append(f"上次导出后画面有变化，已重新打包 {npk.name}。")
            player.append("上次导出后画面有改动，这次是重新打包的。")
        built_from.unlink(missing_ok=True)
        run_kit(design, "build")
    if not npk.exists():
        raise UserError(f"没有找到打包结果 {npk.name}。")
    validation = read_json(out / "validation.json", {}) or {}
    npk_sha = sha256(npk)
    if validation.get("sha256") != npk_sha:
        # A build killed while writing (or an older tool writing in place) leaves a package its validation.json does not
        # describe: never ship it as "checked".
        raise UserError(f"{npk.name} 和打包时的校验记录（validation.json）对不上"
                        + ("（没有校验记录）" if not validation else "（文件被改过或打包中途被打断）")
                        + "，不能导出。去掉 --skip-build 重新打包后再导出。")
    if skip_build:
        record = read_json(built_from, {}) or {}
        packed = record.get("frames_digest") if record.get("sha256") == npk_sha else None
        if packed is None:
            notes.append(f"--skip-build：不知道 {npk.name} 是哪一版画面打的包，导出记录不算“已导出最新版本”。要确定就去掉 --skip-build。")
            player.append("这次没有重新打包，包里可能不是最新的画面。")
        elif packed != digest:
            notes.append(f"--skip-build：{npk.name} 是画面改动之前打的包，导出的是旧画面。去掉 --skip-build 重新导出才是现在的样子。")
            player.append("这次导出的是改动之前的画面，不是最新的样子。")
        digest = packed
    else:
        write_json(built_from, dict(sha256=npk_sha, frames_digest=digest, frames=_frame_shas(design, data), t=now()))
    home = env.EXPORTS / row["id"]
    name = (label or 'v%02d' % int(data['version']))[:40]
    if skip_build and old_package and old_package["state"] != "current":
        name = ("旧画面_" if old_package["state"] == "old" else "画面未核对_") + name   # --allow-old-package: the name says so
    target = home / f"{stamp()}_{name}"
    if target.resolve().parent != home.resolve():  # belt and braces after check_label
        raise UserError(f"导出位置不在 {env.rel(home)} 里，已停止。")
    # Written in a hidden folder and renamed at the end: an export killed halfway leaves no folder that looks finished
    # (the player opens the newest one). Leftovers of earlier killed exports are removed.
    home.mkdir(parents=True, exist_ok=True)
    for old in home.glob(".*.partial"):
        shutil.rmtree(old, ignore_errors=True)
    final, target = target, home / f".{target.name}.partial"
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
                    issues=dict(open=open_, fixed_awaiting_review=fixed), grip_unchecked=[s + 1 for s in unchecked],
                    grip_hidden=[s + 1 for s in hidden], grip_report_stale=still, motion=msum, frames_digest=digest,
                    stage=stage_view,
                    notes=notes, player_notes=player, contains_mock=mock, ingame_verified=False,
                    statement="离线打包和回读校验已通过。是否在游戏里正常显示需要玩家进游戏确认。")
    write_json(target / "manifest.json", manifest)
    (target / "先看我.txt").write_text(
        f"{row['name']}\n\n"
        f"1. 先退出游戏。\n2. 把 {npk.name} 放进游戏目录的 ImagePacks2 文件夹。\n"
        + ("· sound 文件夹里的音效包放进游戏的 SoundPacks 文件夹（不覆盖原文件，拿走就恢复原版；只在女法师普攻上实机确认过，其他请进游戏听一遍）。\n" if audio else "")
        + ("· video 文件夹里的 .NPK 放进 ImagePacks2；.bk2 替换游戏 Video/Character/Cutscene_buf 里的同名文件（先备份原文件）。\n"
           if any(f.startswith("video/") for f in files) else "")
        + "卸载：退出游戏，把放进去的文件拿走即可。\n\n"
        + "\n".join(player) + ("\n" if player else "")
        + ("注意：本版包含测试用的模拟素材，不要分享。\n" if mock else "")
        + "离线校验通过，游戏内效果请自己确认。\n", "utf-8", newline="\r\n")
    os.replace(target, final)
    target = final
    append_jsonl(env.DESIGN / design / "exports.jsonl", dict(op="export", folder=env.rel(target), npk=npk.name, sha256=sha256(npk), label=label,
                                                            frames_digest=digest))
    deliver = delivery(target, npk.name)
    return dict(folder=str(target), files=files, notes=notes, player_notes=player, npk=npk.name, contains_mock=mock,
                deliver=deliver, deliver_text=delivery_text(deliver, len(have), stage_view))


DELIVER = (("folder", "文件夹"), ("npk", "补丁 NPK"), ("gif", "对比 GIF（左原版右新版）"), ("preview", "预览页"), ("install", "安装说明"))


def delivery(folder, npk_name):
    """Absolute paths of what the player opens after an export, the ones that exist: folder, npk, gif, preview, install."""
    folder = Path(folder)
    paths = dict(folder=folder, npk=folder / npk_name, gif=folder / "hero_compare.gif", preview=folder / "index.html",
                 install=folder / "安装说明.txt")
    return {k: str(p) for k, p in paths.items() if p.exists()}


def delivery_text(deliver, frames=None, stage_view=None):
    """One short block an agent can pass on to the player as it is."""
    counts = (stage_view or {}).get("counts") or {}
    head = f"已导出 {frames} 帧" if frames else "已导出"
    if counts.get("groups"):
        head += (f"：{counts['groups']} 组动作，程序查过 {counts.get('machine', 0)} 组，Agent 看过 {counts.get('agent', 0)} 组，"
                 f"玩家确认过 {counts.get('player', 0)} 组")
    head += "。离线校验通过，游戏里的样子要进游戏确认。"
    return "\n".join([head] + [f"{label}：{deliver[k]}" for k, label in DELIVER if deliver.get(k)])


def _more(items, shown, unit="处"):
    """'，还有 18 组' when a list in 先看我.txt was cut (review3 L9: 8 of 26 groups read as all of them)."""
    return f"，还有 {len(items) - shown} {unit}没列出" if len(items) > shown else ""


def _frames(numbers, most=12):
    """Player frame numbers in plain words, the unit included: 第 3、4、19 帧; a cut list says how many in all,
    第 1、2、…、12 帧等 32 帧 (the caller adds no 帧 of its own: regression "等 32 帧 帧")."""
    numbers = list(numbers)
    text = "第 " + "、".join(map(str, numbers[:most])) + " 帧"
    return text + (f"等 {len(numbers)} 帧" if len(numbers) > most else "")


def _issue_place(item):
    """Where an issue is, in the player's words: 跑步第 19 帧."""
    frames = [s + 1 for s in (item.get("frames") or [])]
    name = item.get("unit") or ""  # character issues are filed per action group (its name)
    return f"{name}{_frames(frames, 4)}" if frames else (name or f"第 {item['issue']} 条")


def stage_manifest(design, data):
    """The production stage as the export records it: phase and, per level, which action groups are not there yet.
    Uses the frames as they are now (after the motion review that export just ran). notes: plain lines for the player."""
    try:
        from . import stage
        from . import plan as plans
        s = stage.summary(design, data, limit=0)
        hidden = [f for h in s.get("grip_hidden", []) for f in h["frames"]]
        hidden += [s_ + 1 for s_ in plans.hidden_grips(design, data) if s_ + 1 not in hidden]
    except Exception as exc:  # noqa: BLE001 - the stage view must never stop an export
        return dict(error=f"{type(exc).__name__}: {exc}", notes=[])
    groups = s.get("groups", [])
    notes = []
    if s.get("no_clips"):
        notes.append("这个工程没有动作分段（clips.json），程序没法按动作检查，所以没有任何一组算“自查过”。导出不阻止，但要告诉玩家这一点。")
    if s.get("ungrouped"):
        notes.append(f"第 {s['ungrouped'][:12]} 帧不在任何动作分段里，没被检查过。")
    if hidden:
        notes.append(f"有 {len(hidden)} 帧的手被挡住、看不到握持（Agent 看过，工作台帧号 {sorted(hidden)[:12]}）：不算核对通过，请玩家带武器看一眼。")
    player = []
    # The player's approval no longer counts (the frames changed, the player asked for a redraw, or an older version did not
    # record what the player saw): the readme says so, not only status (regression D-7).
    again = [a for w in s.get("waiting", []) if w.get("kind") == "reapprove" for a in w.get("actions", [])]
    if again:
        notes += [w["text"] + "导出不阻止，但要告诉玩家这一版还没被认可。" for w in s.get("waiting", []) if w.get("kind") == "reapprove"]
        player.append(f"你之前确认过的{'、'.join(again[:6])}{_more(again, 6, '组')}，这一版改过了（或者当时没记下你看到的画面），"
                      "你的确认还不算数：分享前请在工作台再看一眼。")
    # Groups the tool split by itself and could not name (classes without a hand-written guide): checked less (regression D-11).
    unnamed = [n for n in plans.clips(design) if n.startswith("待辨认")]
    if unnamed:
        notes.append(f"还有 {len(unnamed)} 组动作是“待辨认”（工具按画面自动分的段，没有名字，也没有职业规则可查）："
                     f"{'、'.join(unnamed[:6])}{_more(unnamed, 6, '组')}。导出不阻止，先告诉玩家。")
        player.append(f"有 {len(unnamed)} 组动作是工具按画面自动分的段，没认出具体是什么动作，检查得比其他动作粗，进游戏后留意一下这些动作。")
    return dict(phase=s["phase"], phase_text=s["phase_text"], counts=s.get("counts", {}), no_clips=bool(s.get("no_clips")),
                reapprove=again, unnamed=unnamed, player_notes=player,
                ungrouped=s.get("ungrouped", []), grip_hidden=sorted(hidden),
                machine_not_passed=[g["action"] for g in groups if g["machine"]["state"] not in ("pass",)],
                not_reviewed=[g["action"] for g in groups if g["agent"]["state"] != "ok"],
                player_approved=[g["action"] for g in groups if g["player"]["state"] == "approved"],
                player_to_look=[g["action"] for g in groups if g["player"]["state"] in ("changed", "asked_again", "missing")],
                repairs_for_player=[r["key"] for r in s.get("repairs", {}).get("escalated", [])],
                waiting=[w["text"] for w in s.get("waiting", [])], gaps=s.get("gaps", []), notes=notes)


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
        # JSON files written with ensure_ascii=False keep Chinese folder names as they are; older ones escape them (\uXXXX)
        forms = {str(folder), str(folder).replace("\\", "/"), json.dumps(str(folder))[1:-1],
                 json.dumps(str(folder), ensure_ascii=False)[1:-1]}
        for form in forms:
            if len(form) > 3:
                text = text.replace(form, label)
    return text


def exports(pid):
    row = project(pid)
    rows = []
    for design in row.get("designs", []):
        rows += read_jsonl(env.DESIGN / design / "exports.jsonl")
    return sorted(rows, key=lambda r: r.get("t", ""), reverse=True)


def export_list(pid):
    """exports() for `export --list`: each row says whether it holds the frames as they are now (current) and whether its
    folder is on this computer (missing_here: an export record that came with a backup)."""
    row = project(pid)
    from . import stage as stages
    out = []
    for design in row.get("designs", []):
        try:
            digest = stages.frames_digest(design)
        except UserError:
            digest = None
        for r in read_jsonl(env.DESIGN / design / "exports.jsonl"):
            out.append(dict(r, current=bool(digest) and r.get("frames_digest") == digest,
                            missing_here=bool(r.get("folder")) and not (env.WORK / r["folder"]).exists()))
    return sorted(out, key=lambda r: r.get("t", ""), reverse=True)


def export_list_text(rows):
    def tags(r):
        t = [] if r["current"] else ["不是现在的画面"]
        if r["missing_here"]:
            t.append("这台电脑上没有这个文件夹")
        return f"（{'；'.join(t)}）" if t else ""
    return "\n".join(f"{r.get('t', '')} {r.get('npk', '')} {r.get('folder', '')}{tags(r)}" for r in rows) or "还没有导出记录。"
