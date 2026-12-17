"""dnfmodel command line. Agents call it; players normally never type it.

Run ``dnfmodel <command> --help`` for details. Every command that reports state accepts --json.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

from .common import UserError, configure_stdio, emit, env, find_projects, last_activity, projects, resolve_project


def _kv(pairs):
    out = {}
    for pair in pairs:
        if "=" not in pair:
            raise UserError(f"需要 key=value，收到 {pair}")
        key, value = pair.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def _design_of(text):
    row = resolve_project(text)
    return row, row.get("current") or row["designs"][0]


# ---------------------------------------------------------------- commands


def cmd_version(a):
    emit(dict(version=env.tool_version(), tool=str(env.TOOL), workspace=str(env.WORK), state=str(env.STATE)), a.json,
         f"dnfmodel {env.tool_version()}")


def cmd_doctor(a):
    from . import doctor
    r = doctor.run(focus=a.focus or (), project_id=a.project)
    emit(r, a.json, doctor.as_text(r))
    return r["exit_code"]


def cmd_setup(a):
    """Prepare the workspace. The Node launcher installs the skill and Python before this runs."""
    env.ensure_workspace()
    from . import doctor
    r = doctor.run()
    emit(dict(workspace=str(env.WORK), doctor=r), a.json, doctor.as_text(r) + f"\n工作区：{env.WORK}")
    return 0 if r["exit_code"] in (0, 2) else r["exit_code"]


def cmd_workspace(a):
    if a.set:
        from pathlib import Path
        path = Path(a.set).expanduser().resolve()
        env.ensure_workspace(path)
        env.write_config(workspace=str(path))
        note = "当前会话设置了 DNFMODEL_HOME，它仍然优先。" if os.environ.get("DNFMODEL_HOME") else ""
        return emit(dict(workspace=str(path), saved=True), a.json, f"已切换工作区到 {path}。{note}")
    emit(dict(workspace=str(env.WORK), source=env.WORK_SOURCE, state=str(env.STATE), projects=len(projects())), a.json,
         f"工作区 {env.WORK}（{env.WORK_SOURCE}），{len(projects())} 个工程")


def cmd_game(a):
    import dnf_paths
    if a.set:
        try:
            folder = dnf_paths.configure_game(a.set)
        except dnf_paths.GamePathError as exc:
            emit(dict(ok=False, message=str(exc), candidates=list(map(str, exc.candidates))), a.json, str(exc))
            return 2
        return emit(dict(ok=True, path=str(folder)), a.json, f"已保存游戏路径 {folder}")
    if a.list:
        rows = [str(p) for p in dnf_paths.discover_games()]
        return emit(dict(candidates=rows), a.json, "\n".join(rows) or "常见位置没有找到 DNF 客户端。")
    if a.clear:
        dnf_paths.clear_game_config()
        return emit(dict(ok=True), a.json, "已清除保存的游戏路径。")
    try:
        folder = dnf_paths.resolve_game()
        emit(dict(ok=True, path=str(folder)), a.json, f"游戏资源：{folder}")
    except dnf_paths.GamePathError as exc:
        emit(dict(ok=False, message=str(exc), candidates=list(map(str, exc.candidates))), a.json, str(exc))
        return 2


def cmd_catalog(a):
    from character_catalog import list_characters, resolve_character
    from . import brief
    rows = [resolve_character(a.name, weapon=a.weapon)] if a.name else list_characters()
    for row in rows:
        info = brief.class_info(row["name"]) or brief.class_info(row["id"])
        row["shared"] = brief.shared_note(info) if info else ""
    emit(rows if not a.name else rows[0], a.json,
         "\n".join(f"{r['name']}  {r['id']}  {r['frames']} 帧  默认装备 {r['weapon_label']}" for r in rows))


def cmd_recommend(a):
    from . import brief
    rows = brief.recommend_class(a.text or "", a.gender, a.limit)
    emit(rows, a.json, "\n".join(f"{r['name']}：{('匹配 ' + '、'.join(r['matched'])) if r['matched'] else '体型参考'}。{r['body']} {r['shared']}" for r in rows))


def cmd_brief(a):
    from . import brief
    if a.action == "start":
        data = brief.start(a.id, **{"character.name": a.name, "character.work": a.work, "target.class": getattr(a, "cls", None)})
        return emit(brief.next_questions(a.id), a.json, f"已开始记录 {a.id} 的需求。\n" + _questions_text(brief.next_questions(a.id)))
    if a.action == "next":
        r = brief.next_questions(a.id, a.count)
        return emit(r, a.json, _questions_text(r))
    if a.action == "set":
        changed = brief.set_answers(a.id, _kv(a.pairs), a.source)
        return emit(dict(changed=changed, next=brief.next_questions(a.id)), a.json, "已记录：" + "，".join(f"{k}={v}" for k, v in changed.items()))
    if a.action == "defaults":
        applied = brief.apply_defaults(a.id, a.stage, a.all)
        return emit(dict(applied=applied, next=brief.next_questions(a.id)), a.json,
                    ("按推荐填写：" + "，".join(f"{k}={v}" for k, v in applied.items())) if applied else "没有可以按推荐填写的项。")
    if a.action == "modules":
        mods = brief.set_modules(a.id, a.on or (), a.off or ())
        return emit(dict(modules=mods), a.json, "当前模块：" + "、".join(mods))
    if a.action == "show":
        s = brief.summary(a.id)
        text = [f"{a.id} 的需求"] + [f"- {v['ask']} {v['value']}{'（推荐值）' if v['source'] == 'default' else ''}" for v in s["answers"].values()]
        text.append("模块：" + "、".join(m["label"] for m in s["modules"]))
        if s["pending"]:
            text.append(f"还有 {len(s['pending'])} 项没问。")
        return emit(s, a.json, "\n".join(text))


def _questions_text(r):
    if r["done"]:
        return "需求都问完了。"
    lines = []
    for q in r["questions"]:
        lines.append(f"[{q['key']}] {q['ask']}  {q.get('hint', '')}")
        for o in q.get("options", []):
            rec = " ← 推荐" if q.get("recommend") == o["value"] or (isinstance(q.get("recommend"), list) and o["value"] in q["recommend"]) else ""
            lines.append(f"    {o['value']}: {o['label']}{rec}")
    lines.append(f"还剩 {r['remaining']} 项。")
    return "\n".join(lines)


def cmd_estimate(a):
    from . import brief
    row = resolve_project(a.project)
    r = brief.estimate(row.get("current") or row["id"])
    emit(r, a.json, brief.as_text(r))


def cmd_new(a):
    script = env.HERE / "new_character.py"
    args = [sys.executable, "-X", "utf8", str(script), a.id, "--role", a.role, "--name", a.name]
    if a.reference:
        args += ["--reference", a.reference]
    if a.weapon:
        args += ["--weapon", a.weapon]
    result = subprocess.call(args, cwd=env.WORK)
    if result == 0:
        try:
            from . import brief
            brief.load(a.id)
            brief.set_answers(a.id, {"target.class": a.role}, "agent")
        except UserError:
            pass
        from .common import registry, save_registry
        reg = registry()
        for row in reg["projects"]:
            if row["id"] == a.id:
                row.pop("stage", None)
        save_registry(reg)
    return result


def cmd_bible(a):
    from . import bible
    if a.action == "init":
        path = bible.init(a.project)
        return emit(dict(path=str(path)), a.json, f"已生成视觉设定草稿 {env.rel(path)}，请补全后用 dnfmodel bible {a.project} sync 同步到出图设定。")
    if a.action == "sync":
        r = bible.sync(a.project)
        return emit(r, a.json, "已同步到 patch.json 的角色设定。")
    emit(bible.show(a.project), a.json)


def cmd_projects(a):
    from . import status
    rows = sorted(projects(), key=last_activity, reverse=True)
    out = []
    for row in rows:
        try:
            s = status.project_status(row)
        except Exception as exc:  # noqa: BLE001
            s = dict(id=row["id"], name=row.get("name"), stage="无法读取", next=str(exc), frames={}, issues=dict(open=[], fixed=[]))
        out.append(dict(id=s["id"], name=s.get("name"), cls=row.get("class"), character=row.get("character"), stage=s["stage"],
                        frames=s.get("frames"), open_issues=len(s["issues"]["open"]), fixed_issues=len(s["issues"]["fixed"]), next=s["next"]))
    emit(out, a.json, "\n".join(f"{r['name']}（{r['id']}） {r['stage']}  帧 {(r['frames'] or {}).get('done', '-')}/{(r['frames'] or {}).get('total') or '-'}"
                                 f"  待修 {r['open_issues']}  → {r['next']}" for r in out) or "工作区里还没有工程。")


def cmd_find(a):
    rows = find_projects(a.text)
    emit([dict(id=r["id"], name=r["name"], character=r.get("character"), cls=r.get("class"), current=r.get("current")) for r in rows], a.json,
         "\n".join(f"{r['name']}（{r['id']}）" for r in rows) or "没有找到。")


def cmd_status(a):
    from . import status
    s = status.project_status(resolve_project(a.project))
    emit(s, a.json, status.as_text(s))


def cmd_resume(a):
    from . import status
    import issues
    row = resolve_project(a.project)
    s = status.project_status(row)
    state = issues.replay(s["design"]) if (env.DESIGN / s["design"] / "patch.json").exists() else {"issues": []}
    open_rows = [dict(issue=i["issue"], unit=i["unit"], frames=[f + 1 for f in i.get("frames", [])], slots=i.get("frames", []),
                      marks=i.get("marks", []), note=i.get("note", ""), status=i["status"])
                 for i in state["issues"] if i["status"] in ("open",)]
    s["open_issue_details"] = open_rows
    from . import history, export
    snaps, outs = history.snapshots(row["id"]), export.exports(row["id"])
    s["last_snapshot"] = snaps[0] if snaps else None
    s["last_export"] = outs[0] if outs else None
    lines = [status.as_text(s)]
    if s["last_snapshot"]:
        lines.append(f"最近快照：{s['last_snapshot']['name']}")
    if s["last_export"]:
        lines.append(f"最近导出：{s['last_export'].get('folder')}")
    for i in open_rows:
        lines.append(f"  #{i['issue']} {i['unit']} 工作台第 {i['frames']} 帧（文件序号 {i['slots']}）：{i['note']}")
    emit(s, a.json, "\n".join(lines))


def cmd_issues(a):
    import issues
    row, design = _design_of(a.project)
    if a.json:
        return emit(issues.replay(design), True)
    issues.cmd_list(design, a.all)


def cmd_issue_fix(a):
    import issues
    row, design = _design_of(a.project)
    issues.cmd_fixed(design, a.number, a.note)


def cmd_workbench(a):
    sys.path.insert(0, str(env.HERE / "workbench"))
    import open_workbench
    port = open_workbench.find_or_start()
    base = f"http://{open_workbench.HOST}:{port}/"
    result = dict(url=base)
    if a.project:
        row, design = _design_of(a.project)
        result.update(project=row["id"], design=design, review=f"{base}review#p={design}", dashboard=f"{base}#/p/{row['id']}")
        if a.verify:
            result["verify"] = _verify_review(port, design)
    if not a.no_browser:
        import webbrowser
        webbrowser.open(result.get("review") or base)
    text = [f"工作台：{base}"]
    if result.get("review"):
        text.append(f"审核页：{result['review']}")
    if result.get("verify"):
        v = result["verify"]
        text.append(f"已核对：{v['units']} 组动作可看，带装备对照 {'正常' if v['armed_frame_ok'] else '异常'}。")
    emit(result, a.json, "\n".join(text))


def _verify_review(port, design):
    import urllib.parse
    import urllib.request
    base = f"http://127.0.0.1:{port}"
    with urllib.request.urlopen(f"{base}/api/p/{design}/state?refresh=1", timeout=600) as r:
        state = json.loads(r.read())
    units = [(a["id"], u) for a in state["assets"] for u in a["units"]]
    ok = False
    if units:
        asset, unit = units[0]
        query = urllib.parse.urlencode(dict(asset=asset, unit=unit["id"], side="new", k=0, weapon="1", v=unit.get("version", "")))
        with urllib.request.urlopen(f"{base}/api/p/{design}/frame?{query}", timeout=600) as r:
            ok = r.status == 200 and len(r.read()) > 100
    return dict(units=len(units), first=units[0][1]["id"] if units else None, armed_frame_ok=ok)


def cmd_patch(a):
    row, design = (None, a.design)
    if not (env.DESIGN / design / "patch.json").exists():
        row, design = _design_of(a.design)
    environ = dict(os.environ)
    environ.pop("PATCH_ID", None)
    return subprocess.call([sys.executable, "-X", "utf8", str(env.PATCH_CLI), design, *a.args], cwd=env.WORK, env=environ)


def cmd_history(a):
    from . import history
    if a.cmd == "snapshot":
        r = history.snapshot(resolve_project(a.project)["id"], a.label or "", a.raw, quiet=a.json)
        return emit(r, a.json, None) if a.json else None
    if a.cmd == "snapshots":
        rows = history.snapshots(resolve_project(a.project)["id"])
        return emit(rows, a.json, "\n".join(f"{r['name']}  {r['frames']} 帧" for r in rows) or "还没有快照。")
    if a.cmd == "restore":
        r = history.restore(resolve_project(a.project)["id"], a.snapshot, a.frames_only)
        return emit(r, a.json, f"已恢复 {r['restored']}，恢复前的状态另存为 {r['before']}。")
    if a.cmd == "fork":
        r = history.fork(resolve_project(a.project)["id"], a.new_id, a.name)
        return emit(r, a.json, f"已另存为新工程 {r['name']}（{r['id']}）。")
    if a.cmd == "backup":
        r = history.backup(resolve_project(a.project)["id"], a.to)
        return emit(r, a.json, f"备份：{r['path']}（{r['files']} 个文件）")
    if a.cmd == "import":
        r = history.import_project(a.source, a.project, not a.no_builds)
        return emit(r, a.json, "\n".join(f"{x['id']}：{x.get('skipped') or '已导入'}" for x in r))
    if a.cmd == "history":
        rows = history.history(resolve_project(a.project)["id"])
        return emit(rows, a.json, "\n".join(f"{r.get('t', '')} {r['op']} {r.get('snapshot') or r.get('folder') or ''}" for r in rows) or "没有记录。")


def cmd_export(a):
    from . import export
    if a.list:
        rows = export.exports(resolve_project(a.project)["id"])
        return emit(rows, a.json, "\n".join(f"{r['t']} {r['npk']} {r['folder']}" for r in rows) or "还没有导出记录。")
    r = export.export(resolve_project(a.project)["id"], a.label or "", a.skip_grip, a.skip_build)
    emit(r, a.json, f"已导出到 {r['folder']}\n" + "\n".join(r["notes"]))


def cmd_audio(a):
    from . import audio
    if a.cmd == "catalog":
        cid = a.cls or audio.class_of(_design_of(a.project)[1])
        r = audio.catalog(cid)
        if a.category:
            r["items"] = [i for i in r["items"] if i["group"] == a.category or i["category"] == a.category]
        if a.json:
            return emit(r, True)
        groups = {}
        for i in r["items"]:
            groups.setdefault(i["label"], []).append(i)
        lines = [f"{cid} 的原版音效：{len(r['items'])} 条（{'、'.join(r['packs'])}）"]
        for label, rows in groups.items():
            sample = "、".join(x["path"].rsplit("/", 1)[-1] for x in rows[:6])
            lines.append(f"- {label} {len(rows)} 条：{sample}{' …' if len(rows) > 6 else ''}")
        return print("\n".join(lines))
    if a.cmd == "provider":
        if not any((a.set, a.voice, a.command)):
            return emit(audio.providers_config().get("audio", {}), True)
        return emit(audio.save_provider("audio", provider=a.set, voice_id=a.voice, command=a.command), a.json, "已保存音频设置。")
    if a.cmd == "voices":
        return emit(audio.ElevenLabsProvider().voices(), True)
    if a.cmd == "generate":
        if not a.slot or not a.text:
            raise UserError("需要 --slot 和 --text。")
        r = audio.generate(resolve_project(a.project)["id"], a.slot[0], a.text, a.provider, a.mode, a.confirm_paid,
                           voice=a.voice, seconds=a.seconds, language=a.language, stability=a.stability, speed=a.speed)
        return emit(r, a.json, f"已生成 {r['slot']}（{r['provider']}{'，模拟' if r.get('mock') else ''}），先 process 再试听。")
    if a.cmd == "import":
        if not a.slot or not a.file:
            raise UserError("需要音频文件和 --slot。")
        r = audio.import_file(resolve_project(a.project)["id"], a.file, a.slot[0], a.note)
        return emit(r, a.json, f"已导入 {r['slot']}。")
    if a.cmd == "process":
        rows = audio.process(resolve_project(a.project)["id"], a.slot or None, not a.no_match)
        return emit(rows, a.json, "\n".join(f"{r['slot']}：{r['processed']['seconds']} 秒，响度 {r['processed']['rms_db']} dB（原版 {r['processed']['target_rms_db']} dB），{r['processed']['encoder']}" for r in rows))
    if a.cmd == "build":
        r = audio.build(resolve_project(a.project)["id"])
        return emit(r, a.json, f"已打包 {r['package']}，{r['entries']} 条，回读一致。{r['install_hint']}")
    if a.cmd == "list":
        return emit(audio.listing(resolve_project(a.project)["id"]), True)


def cmd_video(a):
    from . import video
    if a.cmd == "provider":
        if not any((a.set, a.command, a.comfyui_url, a.workflow, a.bink, a.paid)):
            return emit(video.providers_config(), True)
        from . import audio
        values = dict(provider=a.set, command=a.command, comfyui_url=a.comfyui_url, workflow=a.workflow, bink=a.bink)
        if a.paid:
            values["paid"] = True
        return emit(audio.save_provider("video", **values), a.json, "已保存视频设置。")
    if a.cmd == "official":
        r = video.official_names(a.cls)
        return emit(r, a.json, "\n".join([f"{r['root']}（{len(r['rows'])} 个）"] + [f"- {x['folder']}/{x['file']}" for x in r["rows"]]))
    pid = resolve_project(a.project)["id"]
    if a.cmd == "plan":
        r = video.plan(pid, a.kind)
        return emit(r, a.json, f"分镜和提示词：{r['markdown']}\n{r['prompt']}")
    if a.cmd == "import":
        r = video.import_file(pid, a.file, a.kind, a.note)
        return emit(r, a.json, f"已导入 {r['id']}：{r['probe']['width']}×{r['probe']['height']}，{r['probe'].get('seconds')} 秒。")
    if a.cmd == "generate":
        r = video.generate(pid, a.kind, a.prompt, a.provider, a.image, a.seconds, a.confirm_paid)
        return emit(r, a.json, f"已生成 {r['id']}（{r['provider']}{'，模拟' if r.get('mock') else ''}）。")
    if a.cmd == "process":
        size = tuple(int(v) for v in a.size.lower().split("x")) if a.size else None
        crop = None
        if a.crop:
            dims, x, y = a.crop.split("+")
            cw, ch = dims.lower().split("x")
            crop = (int(cw), int(ch), int(x), int(y))
        r = video.process(pid, a.item, a.key, None, a.tolerance, a.softness, a.start, a.end, a.frames, a.fps, size, crop)
        p = r["processed"]
        return emit(r, a.json, f"{r['id']}：{p['frames']} 帧 {p['size'][0]}×{p['size'][1]}，预览 {p['preview']}")
    if a.cmd == "build":
        r = video.build(pid, a.item, a.img_path, a.buff_name, a.allow_count_mismatch)
        return emit(r, a.json, json.dumps(r, ensure_ascii=False, indent=2))
    if a.cmd == "list":
        return emit(video.listing(pid), True)


def cmd_secret(a):
    from . import secrets
    if a.cmd == "status":
        services = [a.service] if a.service else list(secrets.SERVICES)
        rows = [secrets.status(s) for s in services]
        return emit(rows, a.json, "\n".join(f"{r['service']}：{'已配置（' + r['source'] + '）' if r['configured'] else '未配置'}" for r in rows))
    if a.cmd == "set":
        r = secrets.set_interactive(a.service, a.from_env)
        return emit(r, a.json, f"已保存 {a.service} 的密钥到{r['source']}。")
    if a.cmd == "delete":
        r = secrets.delete(a.service)
        return emit(r, a.json, "已删除。" if r["deleted"] else "没有找到保存的密钥。")


def cmd_migrate(a):
    from . import migrate
    r = migrate.run(write_briefs=a.write_briefs)
    emit(r, a.json, migrate.as_text(r))


# ---------------------------------------------------------------- parser


def parser():
    p = argparse.ArgumentParser(prog="dnfmodel", description="用 AI 制作 DNF 角色补丁。通常由 Agent 调用。")
    p.add_argument("--home", help="本次使用的工作区（也可设置环境变量 DNFMODEL_HOME）")
    sub = p.add_subparsers(dest="command", required=True)

    def add(name, func, help_text, json_flag=True):
        sp = sub.add_parser(name, help=help_text, description=help_text)
        if json_flag:
            sp.add_argument("--json", action="store_true", help="输出 JSON")
        sp.set_defaults(func=func)
        return sp

    add("version", cmd_version, "版本和目录")
    sp = add("doctor", cmd_doctor, "检查运行环境、游戏客户端和可选能力")
    sp.add_argument("--for", dest="focus", action="append", choices=["audio", "video", "all"], help="同时检查音频或视频能力")
    sp.add_argument("--project", help="按这个工程选中的模块检查")
    add("setup", cmd_setup, "准备工作区并检查环境（Node 启动器负责安装 Skill 和 Python）")
    sp = add("workspace", cmd_workspace, "查看或切换工作区")
    sp.add_argument("--set", help="新的工作区目录")
    sp = add("game", cmd_game, "查看、查找或保存游戏路径")
    sp.add_argument("--set", help="游戏目录或 ImagePacks2")
    sp.add_argument("--list", action="store_true", help="列出常见位置找到的客户端")
    sp.add_argument("--clear", action="store_true")
    sp = add("catalog", cmd_catalog, "本机客户端的职业、骨架和装备")
    sp.add_argument("name", nargs="?")
    sp.add_argument("--weapon")
    sp = add("recommend-class", cmd_recommend, "按战斗方式、武器和体型推荐目标职业")
    sp.add_argument("--text", help="角色的战斗方式、武器、体型关键词")
    sp.add_argument("--gender", choices=["female", "male"])
    sp.add_argument("--limit", type=int, default=3)
    sp = add("brief", cmd_brief, "需求访谈记录")
    sp.add_argument("action", choices=["start", "next", "set", "defaults", "modules", "show"])
    sp.add_argument("id")
    sp.add_argument("pairs", nargs="*", help="set 时的 key=value")
    sp.add_argument("--name")
    sp.add_argument("--work")
    sp.add_argument("--class", dest="cls")
    sp.add_argument("--count", type=int, default=2)
    sp.add_argument("--source", default="user", choices=["user", "default", "agent"])
    sp.add_argument("--stage")
    sp.add_argument("--all", action="store_true")
    sp.add_argument("--on", action="append")
    sp.add_argument("--off", action="append")
    sp = add("estimate", cmd_estimate, "工作量、出图次数和可能的费用")
    sp.add_argument("project", nargs="?")
    sp = add("new", cmd_new, "建立职业工程：整理原版、登记、准备小样参考", json_flag=False)
    sp.add_argument("id")
    sp.add_argument("--role", required=True)
    sp.add_argument("--name", required=True)
    sp.add_argument("--reference")
    sp.add_argument("--weapon")
    sp = add("bible", cmd_bible, "角色视觉设定：init 生成草稿，sync 同步到出图设定，show 查看")
    sp.add_argument("project")
    sp.add_argument("action", nargs="?", default="show", choices=["show", "init", "sync"])
    add("projects", cmd_projects, "列出所有工程和下一步")
    sp = add("find", cmd_find, "按名字找工程")
    sp.add_argument("text")
    sp = add("status", cmd_status, "工程完成了什么、还缺什么")
    sp.add_argument("project", nargs="?")
    sp = add("resume", cmd_resume, "接着上次的工作：最近的工程、待修问题和下一步")
    sp.add_argument("project", nargs="?")
    sp = add("issues", cmd_issues, "工作台里标记的问题")
    sp.add_argument("project")
    sp.add_argument("--all", action="store_true")
    sp = add("issue-fix", cmd_issue_fix, "把问题标记为已修待复核", json_flag=False)
    sp.add_argument("project")
    sp.add_argument("number", type=int)
    sp.add_argument("note")
    sp = add("workbench", cmd_workbench, "启动工作台并给出网址")
    sp.add_argument("project", nargs="?")
    sp.add_argument("--no-browser", action="store_true")
    sp.add_argument("--verify", action="store_true", help="核对审核页能看到动作和带装备对照")
    sp = add("patch", cmd_patch, "直接调用制作工具 patch.py", json_flag=False)
    sp.add_argument("design")
    sp.add_argument("args", nargs=argparse.REMAINDER)
    for name, help_text in (("snapshot", "保存一个版本快照"), ("snapshots", "列出快照"), ("restore", "回到某个快照"),
                            ("fork", "另存为新工程"), ("backup", "打包备份工程"), ("history", "工程的版本记录")):
        sp = add(name, cmd_history, help_text)
        sp.set_defaults(cmd=name)
        sp.add_argument("project")
        if name == "snapshot":
            sp.add_argument("--label")
            sp.add_argument("--raw", action="store_true", help="连同原始大图")
        if name == "restore":
            sp.add_argument("snapshot", nargs="?")
            sp.add_argument("--frames-only", action="store_true")
        if name == "fork":
            sp.add_argument("new_id")
            sp.add_argument("--name")
        if name == "backup":
            sp.add_argument("--to")
    sp = add("import", cmd_history, "从另一个工作区或备份导入工程")
    sp.set_defaults(cmd="import")
    sp.add_argument("source")
    sp.add_argument("--project")
    sp.add_argument("--no-builds", action="store_true")
    sp = add("export", cmd_export, "检查、打包并导出到 exports/")
    sp.add_argument("project")
    sp.add_argument("--label")
    sp.add_argument("--skip-grip", action="store_true")
    sp.add_argument("--skip-build", action="store_true")
    sp.add_argument("--list", action="store_true")

    sp = add("audio", cmd_audio, "配音和音效")
    sp.add_argument("cmd", choices=["catalog", "provider", "voices", "generate", "import", "process", "build", "list"])
    sp.add_argument("project", nargs="?")
    sp.add_argument("file", nargs="?")
    sp.add_argument("--class", dest="cls")
    sp.add_argument("--category")
    sp.add_argument("--set", choices=["elevenlabs", "command", "mock"])
    sp.add_argument("--voice")
    sp.add_argument("--command")
    sp.add_argument("--slot", action="append")
    sp.add_argument("--text")
    sp.add_argument("--provider", choices=["elevenlabs", "command", "mock"])
    sp.add_argument("--mode", default="voice", choices=["voice", "sfx"])
    sp.add_argument("--seconds", type=float)
    sp.add_argument("--language")
    sp.add_argument("--stability", type=float)
    sp.add_argument("--speed", type=float)
    sp.add_argument("--note")
    sp.add_argument("--no-match", action="store_true", help="不按原版响度匹配")
    sp.add_argument("--confirm-paid", action="store_true", help="玩家已同意本次付费调用")

    sp = add("video", cmd_video, "Buff、觉醒插图和动画演出")
    sp.add_argument("cmd", choices=["provider", "plan", "import", "generate", "process", "build", "list", "official"])
    sp.add_argument("project", nargs="?")
    sp.add_argument("item", nargs="?", help="import 时为文件，process/build 时为素材 ID")
    sp.add_argument("--kind", choices=["buff", "cutin", "still", "closeup"])
    sp.add_argument("--class", dest="cls", help="official 时按职业筛选，如 gunner_at")
    sp.add_argument("--set", choices=["command", "comfyui", "mock"])
    sp.add_argument("--command")
    sp.add_argument("--comfyui-url")
    sp.add_argument("--workflow")
    sp.add_argument("--bink", help="RAD Video Tools 的 radvideo64.exe")
    sp.add_argument("--paid", action="store_true", help="这个视频方式会产生费用")
    sp.add_argument("--prompt")
    sp.add_argument("--image")
    sp.add_argument("--provider", choices=["command", "comfyui", "mock"])
    sp.add_argument("--seconds", type=float, default=4)
    sp.add_argument("--key", default="auto", choices=["auto", "green", "magenta", "black", "white", "luma", "none"])
    sp.add_argument("--tolerance", type=float, default=60.0)
    sp.add_argument("--softness", type=float, default=40.0)
    sp.add_argument("--start", type=float)
    sp.add_argument("--end", type=float)
    sp.add_argument("--frames", type=int)
    sp.add_argument("--fps", type=float)
    sp.add_argument("--size", help="宽x高")
    sp.add_argument("--crop", help="宽x高+X+Y")
    sp.add_argument("--img-path")
    sp.add_argument("--buff-name")
    sp.add_argument("--allow-count-mismatch", action="store_true")
    sp.add_argument("--note")
    sp.add_argument("--confirm-paid", action="store_true")

    sp = add("secret", cmd_secret, "付费服务的密钥：status 查看，set 在自己的终端里保存，delete 删除")
    sp.add_argument("cmd", choices=["status", "set", "delete"])
    sp.add_argument("service", nargs="?")
    sp.add_argument("--from-env")
    sp = add("migrate", cmd_migrate, "检查旧工程，按需补充需求记录")
    sp.add_argument("--write-briefs", action="store_true", help="为没有需求记录的旧工程生成一份（不改动其他文件）")
    return p


def main(argv=None):
    configure_stdio()
    args = parser().parse_args(argv)
    if args.command == "video" and args.cmd == "import":
        args.file = args.item
    try:
        code = args.func(args)
    except UserError as exc:
        if getattr(args, "json", False):
            print(json.dumps(dict(ok=False, error=str(exc)), ensure_ascii=False))
        else:
            print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return code if isinstance(code, int) else 0
