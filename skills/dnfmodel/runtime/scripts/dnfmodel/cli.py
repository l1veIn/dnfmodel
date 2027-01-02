"""dnfmodel command line. Agents call it; players normally never type it.

Run ``dnfmodel <command> --help`` for details. Every command that reports state accepts --json.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys

from .common import UserError, configure_stdio, emit, env, find_projects, last_activity, pick_project, projects, resolve_project


LEGACY_UNBUNDLED = "该逐帧旧工艺命令已从精简工艺包移除；新角色请运行 dnfmodel craft / dnfmodel h3 或使用布丁云，历史旧工程请在完整开发仓库中维护。"


def _legacy(module_name):
    try:
        return importlib.import_module(f".{module_name}", __package__)
    except ImportError:
        raise UserError(LEGACY_UNBUNDLED) from None


def _legacy_top(module_name):
    try:
        return importlib.import_module(module_name)
    except ImportError:
        raise UserError(LEGACY_UNBUNDLED) from None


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
    design = row.get("current") or next(iter(row.get("designs") or []), None)
    if not design:  # registered only (an early trial, an interview): there is no project folder to read yet
        raise UserError(f"{row.get('name') or row['id']}（{row['id']}）还没有建立职业工程，没有可看的帧和问题。"
                        f"需要的话先用 dnfmodel new {row['id']} --role <职业> --name <角色名> 建立。")
    return row, design


# ---------------------------------------------------------------- commands


def cmd_version(a):
    emit(dict(version=env.tool_version(), tool=str(env.TOOL), workspace=str(env.WORK), state=str(env.STATE)), a.json,
         f"dnfmodel {env.tool_version()}")


def cmd_doctor(a):
    from . import doctor
    r = doctor.run(focus=a.focus or (), project_id=a.project)
    emit(r, a.json, doctor.as_text(r))
    return r["exit_code"]


ASK_GAME_DIR = "请在 WeGame 里打开 DNF 的“游戏安装目录”，把资源管理器地址栏里的路径复制发给我。"


def setup_outcome(r, agents=()):
    """What `npx -y dnfmodel` ends with. Installing the skill and having the game's resources are two outcomes: the last
    line says which one the player is at, in words the agent can relay. Exit codes: 0 skill installed and the game found
    (ready); 2 skill installed, the game folder is still to be asked for or chosen; 3 skill installed, the runtime is
    broken (Python, dependencies or workspace; see the ✗ lines)."""
    code = r["exit_code"]
    if code == 3:
        return 3, dict(kind="fix_runtime"), "Skill 已装好，但运行环境还有问题（见上面 ✗ 的项目），修好后再开始。"
    if code == 2:
        candidates = r.get("game_candidates") or []
        if candidates and not os.environ.get("DNF_IMAGEPACKS2"):
            listed = "；".join(f"{i}) {c}" for i, c in enumerate(candidates, 1))
            say = f"你电脑上有 {len(candidates)} 个 DNF 客户端，想用哪一个？"
            return 2, dict(kind="choose_game", candidates=candidates, say=say), (
                f"Skill 已装好，但本机找到 {len(candidates)} 个 DNF 客户端：{listed}。"
                f"请问玩家：「{say}」选定后运行 dnfmodel game --set <路径>。")
        if candidates:
            return 2, dict(kind="fix_game_env", candidates=candidates), (
                "Skill 已装好，但环境变量 DNF_IMAGEPACKS2 指向的位置不对（见上面游戏客户端一项），不用让玩家重新发路径。")
        return 2, dict(kind="ask_game_dir", say=ASK_GAME_DIR), (
            f"Skill 已装好，但还没找到 DNF 游戏客户端。请对玩家说：「{ASK_GAME_DIR}」收到后运行 dnfmodel game --set <路径>。")
    where = {"codex": "打开 Codex，输入 $dnfmodel 我要制作一个角色补丁", "claude": "打开 Claude Code，输入 /dnfmodel 我要制作一个角色补丁",
             "dsh": "打开 dsh，告诉它「使用 dnfmodel 查一下驭剑士的雷鸣千军破」"}
    howto = "；或".join(where[a] for a in agents if a in where) or "打开 Codex 或 Claude Code，输入 $dnfmodel 我要制作一个角色补丁"
    return 0, dict(kind="start"), f"Skill 已装好，游戏客户端也找到了。可以开始了：{howto}"


def cmd_setup(a):
    """Prepare the workspace. The Node launcher installs the skill and Python before this runs."""
    env.ensure_workspace()
    from . import doctor
    r = doctor.run()
    # The launcher names the agents it just installed for; run on its own, look at what is in the user folders.
    listed = os.environ.get("DNFMODEL_INSTALLED_AGENTS")
    agents = [s for s in listed.split(",") if s] if listed is not None else sorted({i["agent"] for i in doctor.skill_installs()})
    code, step, line = setup_outcome(r, agents)
    if not agents:
        line = line.replace("Skill 已装好", "工具可以运行（未向 Agent 用户目录安装 Skill）", 1)
    emit(dict(workspace=str(env.WORK), doctor=r, skill_installed=bool(agents), ready=code == 0, exit_code=code, next=step, message=line),
         a.json, doctor.as_text(r) + f"\n工作区：{env.WORK}\n\n{line}")
    return code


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
    try:
        from . import brief
    except ImportError:
        brief = None
    rows = [resolve_character(a.name, weapon=a.weapon)] if a.name else list_characters()
    for row in rows:
        info = brief.class_info(row["name"]) or brief.class_info(row["id"]) if brief else None
        row["shared"] = brief.shared_note(info) if (brief and info) else ""
    emit(rows if not a.name else rows[0], a.json,
         "\n".join(f"{r['name']}  {r['id']}  {r['frames']} 帧  默认装备 {r['weapon_label']}" for r in rows))


def cmd_recommend(a):
    brief = _legacy("brief")
    rows = brief.recommend_class(a.text or "", a.gender, a.limit)
    emit(rows, a.json, "\n".join(f"{r['name']}：{('匹配 ' + '、'.join(r['matched'])) if r['matched'] else '体型参考'}。{r['body']} {r['shared']}" for r in rows))


def cmd_brief(a):
    brief = _legacy("brief")
    if a.action == "start":
        data = brief.start(a.id, **{"character.name": a.name, "character.work": a.work, "target.class": getattr(a, "cls", None)})
        r = dict(brief.next_questions(a.id), carried=data.get("carried"), attached=data.get("attached"))
        carried = brief.carried_text(data)
        head = (f"工程 {a.id} 已经建好，现在给它补上需求记录（角色名和职业按工程填好）。玩家说过的偏好用 brief set / brief note 记下。"
                if data.get("attached") else f"已开始记录 {a.id} 的需求。")
        return emit(r, a.json, head + "\n" + (carried + "\n" if carried else "") + _questions_text(r))
    if a.action == "drop":
        r = brief.drop(a.id)
        return emit(r, a.json, f"已从项目列表去掉访谈中的 {a.id}。" + (f"需求记录还在 {r['brief']}，以后 brief start {a.id} 可以接着用。" if r["brief"] else ""))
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
    if a.action == "note":
        text = " ".join(a.pairs).strip()
        if not text:
            raise UserError("brief note 后面写玩家的原话，例如：先看两组，满意后做全套，不用额外收费服务")
        r = brief.add_note(a.id, text, a.source)
        return emit(r, a.json, f"已记下玩家的原话：{text}")
    if a.action == "show":
        s = brief.summary(a.id)
        text = [f"{a.id} 的需求"] + [f"- {v['ask']} {v['value']}{('（沿用' + v['from'] + '）') if v.get('from') else '（推荐值）' if v['source'] == 'default' else ''}" for v in s["answers"].values()]
        text.append("模块：" + "、".join(m["label"] for m in s["modules"]))
        if s.get("pending_required"):
            text.append(f"还有 {len(s['pending_required'])} 项没问。")
        elif s["pending"]:
            text.append(f"可选的还有 {len(s['pending'])} 项（玩家没提就不用问）。")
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
    brief = _legacy("brief")
    row = resolve_project(a.project)
    r = brief.estimate(row.get("current") or row["id"])
    emit(r, a.json, brief.as_text(r))


def same_class_projects(role, ident):
    """Built projects of the same class (registry), newest first: [{id, name, character, frames}]."""
    brief = _legacy("brief")
    from .common import registry
    info = brief.class_info(role)
    if not info:
        return []
    out = []
    for row in registry()["projects"]:
        if row["id"] == ident or row.get("stage") == "interview":
            continue
        cls = row.get("class") or ""
        if cls and (brief.class_info(cls) or {}).get("id") == info["id"]:
            out.append(dict(id=row["id"], name=row.get("name"), character=row.get("character")))
    return out


def cmd_new(a):
    script = env.HERE / "new_character.py"
    if not script.is_file():
        raise UserError(LEGACY_UNBUNDLED)
    others = same_class_projects(a.role, a.id)
    if others:
        print(f"这台电脑上已经有 {len(others)} 个同职业的工程：" + "、".join(f"{o['name']}（{o['id']}）" for o in others[:6])
              + "。这次是另建一个新工程，旧的不受影响；但同一职业同一时间只能装一个整身补丁，装新的前要拿掉旧的。"
              "如果玩家其实是想继续旧的，先停下来问清楚。", flush=True)
    args = [sys.executable, "-X", "utf8", str(script), a.id, "--role", a.role, "--name", a.name]
    if a.reference:
        # A relative path means the folder the command was run in (as sheet import reads it), not the workspace the
        # child process runs in (review3 M1).
        reference = Path(a.reference).expanduser()
        reference = reference if reference.is_absolute() else Path.cwd() / reference
        if not reference.is_file():
            raise UserError(f"找不到参考图 {reference}。确认图片已经保存到这个位置（相对路径按运行命令的文件夹算），再运行同一条 new。"
                            + _interview_left(a.id))
        args += ["--reference", str(reference.resolve())]
    if a.weapon:
        args += ["--weapon", a.weapon]
    env.ensure_workspace()  # a new --home / DNFMODEL_HOME folder: the child runs inside it ("目录名称无效" otherwise)
    result = subprocess.call(args, cwd=env.WORK)
    if result == 0:
        try:
            brief = _legacy("brief")
            brief.load(a.id)
            brief.set_answers(a.id, {"target.class": a.role}, "agent", keep_user=True)
            if a.reference:  # the player handed over this picture: that answers the reference question
                brief.set_answers(a.id, {"refs.kind": "upload"}, "user", keep_user=True)
        except UserError:
            pass
        from .common import registry, save_registry
        reg = registry()
        for row in reg["projects"]:
            if row["id"] == a.id:
                row.pop("stage", None)
        save_registry(reg)
    else:
        hint = _interview_left(a.id)
        if hint:
            print("建项没成功。" + hint, file=sys.stderr)
    return result


def _interview_left(pid):
    """What the interview entry brief start left in the project list means after a failed new ("" when there is none)."""
    from .common import registry
    if not any(p["id"] == pid and p.get("stage") == "interview" for p in registry()["projects"]):
        return ""
    return (f"项目列表里的 {pid}（访谈中）是 brief start 留下的需求记录，不是坏工程：改好问题后再运行同一条 new 就会接着用它；"
            f"不做了就运行 dnfmodel brief drop {pid} 把它从列表里去掉（需求记录文件保留）。")


def cmd_bible(a):
    bible = _legacy("bible")
    if a.action == "init":
        path = bible.init(a.project)
        return emit(dict(path=str(path)), a.json, f"已生成视觉设定草稿 {env.rel(path)}，请补全后用 dnfmodel bible {a.project} sync 同步到出图设定。")
    if a.action == "sync":
        r = bible.sync(a.project)
        return emit(r, a.json, "已同步到 patch.json 的角色设定。")
    emit(bible.show(a.project), a.json)


def cmd_projects(a):
    try:
        from . import status
    except ImportError:
        status = None
    rows = sorted(projects(), key=last_activity, reverse=True)
    out = []
    for row in rows:
        if status is None:
            out.append(dict(id=row["id"], name=row.get("name"), cls=row.get("class"), character=row.get("character"),
                            stage="已有工程", frames={}, open_issues=0, fixed_issues=0, next="dnfmodel craft --name " + row["id"]))
            continue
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


def _candidates(rows):
    """What a player would recognise of each project they may mean: frames done, stage, last change."""
    status = _legacy("status")
    out = []
    for r in rows:
        try:
            st = status.project_status(r)
        except Exception:  # noqa: BLE001 - a broken project is still a candidate the player may mean
            st = dict(frames={}, stage="无法读取")
        fr = st.get("frames") or {}
        out.append(dict(id=r["id"], name=r.get("name"), character=r.get("character"), cls=r.get("class"),
                        frames_done=fr.get("done"), frames_total=fr.get("total"), stage=st.get("stage"),
                        last_activity=last_activity(r)))
    return out


def _named_pick(text):
    """(row, picked) for a name given to resume/status: picked["ambiguous"] when several projects fit the words."""
    row, picked = pick_project(text)
    if picked["ambiguous"]:
        by_id = {r["id"]: r for r in projects()}
        picked["candidates"] = _candidates([by_id[c["id"]] for c in picked["candidates"] if c["id"] in by_id])
    return row, picked


def _ambiguity_line(picked, row):
    def cand(c):
        done = f"{c['frames_done']}/{c['frames_total']} 帧" if c.get("frames_total") else "还没建工程"
        return f"{c['name']}（{c['id']}，{done}，{c.get('stage') or ''}）"
    how = (f"“{picked['query']}”对应好几个工程，按最近修改选了 {row['id']}" if picked.get("query")
           else f"没给名字，按最近修改选了 {row['id']}")
    return ("注意：有 " + str(len(picked["candidates"])) + " 个看起来一样的工程：" + "；".join(cand(c) for c in picked["candidates"])
            + f"。{how}。先问玩家说的是哪一个（例如“全套那个还是小样那个？”），再用 dnfmodel resume <工程ID> 接着做。")


def cmd_status(a):
    status = _legacy("status")
    if a.project:
        row, picked = _named_pick(a.project)
    else:
        row, picked = resolve_project(None), None
    s = status.project_status(row)
    if picked and picked["by"] != "ID":   # an exact project ID is what the agent meant: nothing to report
        s["picked"], s["ambiguous"] = picked, picked["ambiguous"]
    text = status.as_text(s)
    if picked and picked["ambiguous"]:
        text = _ambiguity_line(picked, row) + "\n" + text
    emit(s, a.json, text)


def _decisions(design):
    """What the player decided in the interview, in their words, for the next session to honour."""
    brief = _legacy("brief")
    try:
        s = brief.summary(design)
    except UserError:
        return None
    pick = {k: v for k, v in s["answers"].items()}
    def val(key):
        item = pick.get(key)
        return None if not item else dict(value=item["raw"], label=item["value"], source=item["source"])
    return dict(character=val("character.name"), work=val("character.work"), target_class=val("target.class"),
                mode=val("target.mode"), weapon=val("target.weapon"), refs=val("refs.kind"), style=val("style.preset"),
                style_notes=val("style.notes"), scope=val("scope.preset"), after_pilot=val("scope.after_pilot"),
                focus=val("priority.focus"), paid=val("budget.paid"), cap_usd=val("budget.cap_usd"),
                modules=[m["label"] for m in s["modules"]], pending=s["pending"], notes=s.get("notes", []))


def _decision_text(d):
    if not d:
        return []
    def show(item, fallback="未定"):
        if not item:
            return fallback
        label = item["label"] if not isinstance(item["label"], list) else "、".join(map(str, item["label"]))
        label = str(label).replace("（推荐）", "")
        return label + ("（玩家说的）" if item["source"] == "user" else "（推荐值）" if item["source"] == "default" else "（Agent 定的）")
    lines = [f"玩家的决定：职业 {show(d['target_class'])}；画风 {show(d['style'])}；范围 {show(d['scope'])}"
             + (f"，小样后 {show(d['after_pilot'])}" if d.get("after_pilot") else "") + f"；付费服务 {show(d['paid'])}。"]
    if d.get("style_notes") and d["style_notes"]["value"] not in ("none", ""):
        lines.append(f"画风要求：{d['style_notes']['label']}")
    for note in d.get("notes") or []:
        lines.append(f"备注：{note.get('text') if isinstance(note, dict) else note}")
    return lines


def _same_name(row, rows):
    """Other projects a player could mean by the same words: same project name, or same character and class."""
    def key(r):
        return (r.get("character") or "", r.get("class") or "")
    return [r for r in rows if r["id"] != row["id"]
            and ((r.get("name") and r.get("name") == row.get("name")) or (r.get("character") and key(r) == key(row)))]


def cmd_resume(a):
    status = _legacy("status")
    issues = _legacy_top("issues")
    picked = None
    if not a.project:
        # No name: the most recently changed project, but never silently when another one looks the same to the player.
        rows = sorted(projects(), key=last_activity, reverse=True)
        if not rows:
            raise UserError("工作区里还没有工程。")
        # A project whose files cannot be read is not picked silently: it is named, and the next one is resumed.
        broken = []
        for r in list(rows):
            try:
                status.project_status(r)
                break
            except UserError as exc:
                broken.append(dict(id=r["id"], name=r.get("name"), stage="无法读取", why=str(exc)))
                rows.remove(r)
        if not rows:
            raise UserError("工作区里的工程都无法读取：" + "；".join(f"{b['id']}：{b['why']}" for b in broken))
        twins = _same_name(rows[0], rows)
        picked = dict(query=None, by="最近修改", ambiguous=bool(twins), candidates=_candidates([rows[0]] + twins))
        picked["unreadable"] = broken
        row = rows[0]
    else:
        row, picked = _named_pick(a.project)
    s = status.project_status(row)
    if picked and picked["by"] != "ID":
        s["picked"] = picked
        s["ambiguous"] = picked["ambiguous"]
    state = issues.replay(s["design"]) if (env.DESIGN / s["design"] / "patch.json").exists() else {"issues": []}
    def detail(i):
        # What the player wrote after opening the issue (an answer to issue-ask, a note in the professional view): the
        # original words alone are not the request any more (review3 L5).
        added = [h.get("note", "") for h in i.get("history", [])[1:] if h.get("by") == "user" and h.get("op") == "note" and h.get("note")]
        return dict(issue=i["issue"], unit=i["unit"], frames=[f + 1 for f in i.get("frames", [])], slots=i.get("frames", []),
                    marks=i.get("marks", []), note=i.get("note", ""), player_added=added, status=i["status"])

    def said(i):
        return i["note"] + ("（玩家补充：" + "；".join(i["player_added"]) + "）" if i.get("player_added") else "")
    s["open_issue_details"] = [detail(i) for i in state["issues"] if i["status"] == "open"]
    s["review_issue_details"] = [detail(i) for i in state["issues"] if i["status"] == "fixed"]
    s["need_info_issue_details"] = [dict(detail(i), asked=next((h.get("note", "") for h in reversed(i["history"]) if h["op"] == "need_info"), ""))
                                    for i in state["issues"] if i["status"] == "need_info"]
    s["decisions"] = _decisions(s["design"])
    history, export = _legacy("history"), _legacy("export")
    snaps, outs = history.snapshots(row["id"]), export.exports(row["id"])
    s["last_snapshot"] = snaps[0] if snaps else None
    s["last_export"] = outs[0] if outs else None
    if s["last_export"] and s["last_export"].get("folder") and not (env.WORK / s["last_export"]["folder"]).exists():
        s["last_export"] = dict(s["last_export"], missing_here=True)
    lines = [status.as_text(s)] + _decision_text(s["decisions"])
    for b in (picked or {}).get("unreadable") or []:
        lines.insert(0, f"注意：最近修改的工程 {b['id']} 无法读取（{b['why']}），没有选它，接着做的是 {row['id']}。"
                        f"先看坏的文件（可以用 dnfmodel snapshots {b['id']} 找快照再 restore）。")
    if picked and picked["ambiguous"]:
        lines.insert(0, _ambiguity_line(picked, row))
    if s.get("references"):
        lines.append("参考图：" + "、".join(s["references"]))
    elif s.get("design") and s.get("stage") != "访谈中":
        lines.append("参考图：未提供（工程里还没有玩家的参考图，按聊天里的图或文字描述画）")
    if s["last_snapshot"]:
        lines.append(f"最近快照：{s['last_snapshot']['name']}")
    if s["last_export"]:
        lines.append(f"最近导出：{s['last_export'].get('folder')}"
                     + ("（这台电脑上没有这个文件夹：导出记录是随备份带过来的，需要时重新导出）" if s["last_export"].get("missing_here") else ""))
    for i in s["open_issue_details"]:
        lines.append(f"  待修 #{i['issue']} {i['unit']} 工作台第 {i['frames']} 帧（文件序号 {i['slots']}）：{said(i)}")
    for i in s["review_issue_details"]:
        lines.append(f"  待复核 #{i['issue']} {i['unit']} 工作台第 {i['frames']} 帧：{said(i)}")
    for i in s["need_info_issue_details"]:
        lines.append(f"  等玩家说明 #{i['issue']} {i['unit']} 工作台第 {i['frames']} 帧：{i['note']}（Agent 回复：{i['asked']}）")
    emit(s, a.json, "\n".join(lines))


def cmd_pilot(a):
    plan = _legacy("plan")
    row, design = _design_of(a.project)
    if a.action == "set":
        r = plan.set_pilot(design, a.clip or (), [int(x) for part in (a.slots or []) for x in _slots(part)], a.source)
        return emit(r, a.json, f"小样定为：{'、'.join(r['actions']) or '指定帧'}，共 {len(r['slots'])} 帧。")
    if a.action == "review":
        r = plan.review_pilot(design, a.note or "")
        return emit(r, a.json, "已记录本版小样连播复审。玩家确认后再登记批准。")
    if a.action == "approve":
        r = plan.approve_pilot(design, a.note or "", a.source)
        unchecked = [s + 1 for s in plan.unverified_grips(design) if s in (r.get("pilot") or {}).get("slots", [])]
        r = dict(r, grip_unverified=unchecked)
        return emit(r, a.json, "已记录：玩家确认小样。这些动作之后不会被覆盖，除非玩家要求重画。"
                    + (f"注意：第 {_frames_text(unchecked)} 帧的握持还没人核对过，开工作台带武器看一遍再继续。" if unchecked else ""))
    if a.action == "approve-action":
        r = plan.approve_actions(design, a.clip or (), a.note or "", a.source)
        return emit(r, a.json, "已冻结：" + "、".join(r))
    if a.action == "unlock":
        r = plan.unlock(design, a.clip or ())
        return emit(r, a.json, "仍冻结：" + ("、".join(r) or "无"))
    info = plan.pilot(design)
    note = ""
    if info.get("four_required"):
        note = (info["group_problem"] if info.get("group_problem")
                else "已复审四组连播。" if info.get("reviewed") else "待复审四组连播。")
        info["review_route"] = "/review#p=" + design + "&play=pilot"
    info["approved_actions"] = plan.approvals(design)
    info["complete_actions"] = plan.groups_complete(design)
    emit(info, a.json, f"小样：{'、'.join(info['actions'])}（{len(info['slots'])} 帧，{'已记录' if info['recorded'] else info['source']}）"
                       f"{'，玩家已确认' if info['approved'] else ''}。已冻结：{'、'.join(info['approved_actions']) or '无'}。" + note)


def cmd_sheet(a):
    sheet = _legacy("sheet")
    try:
        slots = [x for part in (a.slots or []) for x in _slots(part)]
        # --frames: the player's / stage's frame numbers (from 1); the same frames as --slots one lower.
        slots += [x - 1 for part in (getattr(a, "frames", None) or []) for x in _slots(part)]
    except ValueError as exc:
        raise UserError(str(exc)) from None
    if any(s < 0 for s in slots):
        raise UserError("--slots 是文件序号，从 0 开始；--frames 是工作台帧号，从 1 开始。不能是负数。")
    if a.action == "check" and a.clip and slots:
        clip_groups = _legacy("plan").clips
        row_, design_ = _design_of(a.project)
        groups = clip_groups(design_)
        unknown = [c for c in a.clip if c not in groups]
        if unknown:
            raise UserError(f"没有动作“{'、'.join(unknown)}”。可选：" + "、".join(groups))
        inside = {s for c in a.clip for s in groups[c]}
        stray = [s for s in slots if s not in inside]
        if stray:
            raise UserError(f"第 {_frames_text([s + 1 for s in stray])} 帧（工作台帧号）不属于{'、'.join(a.clip)}"
                            f"（{'、'.join(a.clip)}是第 {_frames_text([s + 1 for s in sorted(inside)])} 帧）。stage 里写的是工作台帧号，用 --frames 照抄；"
                            "--slots 是文件序号（帧号减 1）。")
    context = None
    if a.action == "plan" and a.next:
        stage = _legacy("stage")
        row, design = _design_of(a.project)
        batches = stage.next_batches(design, None, 1)
        if not batches:
            raise UserError("当前阶段没有还要画的批次。用 dnfmodel stage " + a.project + " 看阶段和等玩家的事。")
        # Exactly the batch's frames (the ones still missing): frames already drawn, checked or approved are not drawn again.
        # The action names go along as context for the prompt and the record.
        context, slots, a.clip = list(batches[0]["actions"]), list(batches[0]["slots"]), None
        print(f"按阶段建议的下一批：{'、'.join(context)} 第 {batches[0].get('frames_text', '')} 帧（{batches[0].get('reason', '')}）",
              file=sys.stderr)
    if a.action == "plan":
        r = sheet.plan(a.project, a.clip or (), slots, a.batch, a.cols, record_pilot=a.pilot, context_actions=context,
                       mannequin=a.mannequin)
        text = (f"动作表参考已准备（{'、'.join(r['actions']) or '指定帧'}，第 {r.get('frames_text') or len(r['slots'])} 帧）：\n"
                f"  给模型的姿势图 {r['pose']}\n  带帧号的对照 {r['key']}\n  提示词 {r['prompt']}")
        text += "".join(f"\n注意：{w}" for w in r.get("warnings") or []) + "".join(f"\n说明：{n}" for n in r.get("notes") or [])
        return emit(r, a.json, text)
    if a.action == "import":
        if not a.image:
            raise UserError("sheet import 需要图片路径。")
        r = sheet.import_sheet(a.project, a.image, a.batch, a.order, a.boxes, a.anchors, a.background, a.scale, a.align,
                               a.replace_approved, a.dry_run, a.link)
        lines = [f"{'试切' if r['dry_run'] else '已导入'} {len(r['frames'])} 帧（批次 {r['batch']}，缩放 {r['sheet_scale']}）。", *r["notes"],
                 f"切分标记：{r['segments']}", f"检查图：{r['check']}"]
        for f in r["frames"]:
            if f["flags"]:
                lines.append(f"  第 {f['frame']} 帧：" + "；".join(f["flags"]))
        if not r["dry_run"]:
            lines.append(f"导入前快照：{r['snapshot_before']}。先看检查图，再开工作台带武器复查。")
            m = r.get("motion") or {}
            if m.get("groups"):
                def said(g):
                    if g["state"] == "pass":
                        return "通过"
                    if g["state"] == "no_data":
                        return "缺数据"
                    return f"问题 {g['problems']} 条、线索 {g['clues']} 条"
                lines.append("动作检查（整组，含这批以外的相邻帧）：" + "；".join(f"{n} {said(g)}" for n, g in m["groups"].items())
                             + f"。详情 {m.get('report')}")
            if m.get("waiting"):
                lines.append("还没画齐、暂不检查的动作：" + "、".join(m["waiting"]))
            if r["grip_unverified"]:
                partial = {f: h for f, h in r["grip_unverified_hands"].items() if len(h) == 1}
                lines.append(f"第 {_frames_text(r['grip_unverified'])} 帧有拳头没对位，工具没有核对这些手的握持（握点检查也看不出围巾、袖子挡住了握住武器的地方）。"
                             + (f"其中只差一只手的：" + "，".join(f"第 {f} 帧握点 {h[0]}" for f, h in list(partial.items())[:8]) + "。" if partial else "")
                             + "看检查图的握点放大：拳头不在握点上就用 --anchors 重新导入（两只拳头用 | 隔开）；看过没问题再运行 "
                             f"sheet check {a.project} --slots <文件序号> --grip-ok --hand 1|2|both --note \"看到了什么\"。")
        return emit(r, a.json, "\n".join(lines))
    if a.action == "targets":
        r = sheet.set_targets(a.project, a.set, [x for part in (a.none or []) for x in _slots(part)], a.detect, slots)
        lines = [f"第 {t['frame']} 帧（文件 {t['slot']}）：{t['text']}" + (f" {t['points']}" if t["points"] else "") for t in r["targets"]]
        return emit(r, a.json, "\n".join(lines) or "没有改动。用 --slots 查看，--set 登记，--detect 从原版武器图层估计。")
    if a.grip_ok:
        r = sheet.confirm_grips(a.project, slots, a.note, hand=a.hand, hidden=a.hidden)
        left = r.get("still_to_look")
        left = sorted(set(left if left is not None else []) | set(r["unverified"]))
        return emit(r, a.json, f"已记录握点{'被遮挡（Agent 看过，看不到握持）' if a.hidden else '确认'}：第 {_frames_text(r['confirmed'])} 帧。"
                               + (f"（第 {_frames_text(r['from_report'])} 帧的握点取自握点检查报告。）" if r["from_report"] else "")
                               + (f"第 {_frames_text(r['skipped'])} 帧没有握点，没记。" if r["skipped"] else "")
                               + (f"还有第 {_frames_text(left)} 帧的握持没人看过。" if left else "所有已画的帧握点都核对过了。"))
    if a.clip and not slots:  # check only the frames of these actions (the missing-original message names their frames)
        clip_groups = _legacy("plan").clips
        groups = clip_groups(_design_of(a.project)[1])
        unknown = [c for c in a.clip if c not in groups]
        if unknown:
            raise UserError(f"没有动作“{'、'.join(unknown)}”。可选：" + "、".join(groups))
        slots = [s for c in a.clip for s in groups[c]]
    r = sheet.check(a.project, slots or None, a.batch)
    lines = [f"检查图：{r['board']}" + ("" if r["weapon"] else f"（没有叠武器：{r['weapon_note']}）")]
    for f in r["frames"]:
        if f["flags"]:
            lines.append(f"  第 {f['frame']} 帧：" + "；".join(f["flags"]))
        if f.get("notes"):
            lines.append(f"  第 {f['frame']} 帧（说明）：" + "；".join(f["notes"]))
    if r.get("unreadable_note"):
        lines.append(r["unreadable_note"])
    lines.append(r["note"])
    emit(r, a.json, "\n".join(lines))


def cmd_motion(a):
    motion = _legacy("motion")
    if a.points:
        r = motion.set_points(a.project, a.points)
        return emit(r, a.json, f"已记下 {len(r['points'])} 帧的关键点。")
    if a.review:
        r = motion.review(a.project, a.review, a.verdict, a.note)
        return emit(r, a.json, f"已记录：{r['finding']} → {'没问题' if r['verdict'] == 'ok' else '要重画'}。")
    log = (lambda m: print(m, file=sys.stderr)) if not a.json else None
    if a.original:
        r = motion.original_summary(a.project, log)
        return emit(r, a.json, "\n\n".join(g["text"] for g in r["groups"]))
    r = motion.analyse(a.project, a.clip or (), log=log)
    emit(r, a.json, motion.as_text(r))


def _frames_text(frames, limit=12):
    """Numbers for "第 … 帧": every caller adds the 帧, so a cut list ends "等，共 32" (not "等 32 帧 帧")."""
    text = "、".join(str(f) for f in frames[:limit])
    return text + (f" 等，共 {len(frames)}" if len(frames) > limit else "")


def _slots(text):
    """'9-12,151' -> [9, 10, 11, 12, 151] (file numbers, from 0)."""
    out = []
    for part in str(text).replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part.lstrip("-"):
            lo, hi = part.lstrip("-").split("-", 1) if not part.startswith("-") else (part, "")
            if not hi:
                raise ValueError(f"“{part}”不是帧号：帧号不能是负数。")
            lo, hi = int(lo), int(hi)
            if hi < lo:
                raise ValueError(f"范围“{part}”写反了：小的在前，例如 {hi}-{lo}。")
            out += list(range(lo, hi + 1))
        else:
            out.append(int(part))
    return out


def cmd_issues(a):
    issues = _legacy_top("issues")
    row, design = _design_of(a.project)
    if a.json:
        player = _legacy_top("player")
        return emit(dict(issues.replay(design), decisions=player.pending(design)), True)
    issues.cmd_list(design, a.all)


def cmd_decisions(a):
    """What the player clicked in the workbench (continue, change, restyle, accept, previous ...), for the agent to act on."""
    player = _legacy_top("player")
    row, design = _design_of(a.project)
    if a.ack is not None:
        if not (a.note or "").strip():
            raise UserError("要写一句做了什么，例如 --note \"已按玩家要求恢复上一版第 19 帧\"。")
        try:
            r = player.ack(design, a.ack, a.note.strip())
        except ValueError as exc:  # an unknown number: a message, not a traceback
            raise UserError(str(exc) + "用 dnfmodel decisions " + row["id"] + " --all 查看编号。") from None
        text = f"已记下：工作台决定 #{a.ack} 处理完毕。"
        chosen = next((d for d in player.decisions(design) if d["id"] == a.ack), {})
        if chosen.get("button") == "pilot_continue":
            plan = _legacy("plan")
            if not plan.pilot(design).get("approved"):
                r = dict(r, pilot_not_recorded=True)
                text += (f"注意：玩家点的是“满意继续”，但小样确认还没记下：运行 dnfmodel pilot {row['id']} approve --note "
                         "\"玩家在工作台点了满意继续\"，status 才会往下走。")
        return emit(r, a.json, text)
    rows = player.decisions(design, include_done=a.all)
    emit(dict(project=row["id"], decisions=rows), a.json, player.as_text(rows))


def cmd_issue_fix(a):
    issues = _legacy_top("issues")
    row, design = _design_of(a.project)
    item = next((i for i in issues.replay(design)["issues"] if i["issue"] == a.number), None)
    if item is None:
        raise UserError(f"没有 #{a.number} 号问题。用 dnfmodel issues {a.project} 查看。")
    why = issues.fix_refusal(item, a.note)
    if why:
        raise UserError(why)
    event = dict(op="fixed", by="agent", issue=a.number, note=a.note.strip())
    version = issues._unit_version(design, item["asset"], item["unit"])
    if version is not None:
        event["frames_version"] = version
    followup = _legacy("followup")
    slots = followup.slots_of(item)
    if slots and item.get("asset", "character") == "character":
        # The pixels the fix is about: an undo or restore that brings other pixels back reopens the issue (dnfmodel followup).
        event["frames_sha"] = followup.current_shas(design, slots)
    issues.append(design, event)
    frames = "、".join(str(f + 1) for f in item.get("frames", []))
    emit(dict(project=row["id"], issue=a.number, unit=item["unit"], frames=[f + 1 for f in item.get("frames", [])], status="fixed",
              note=event["note"], frames_version=event.get("frames_version")), getattr(a, "json", False),
         f"#{a.number}（{item['unit']}" + (f" 第 {frames} 帧" if frames else "") + "）已标为已修，等玩家在工作台复核。")


VERIFY_NOT_READY = 4  # workbench --verify: the service answers, but there is nothing to show the player yet (see "reason")


def cmd_workbench(a):
    sys.path.insert(0, str(env.HERE / "workbench"))
    open_workbench = _legacy_top("open_workbench")
    if a.stop:
        r = open_workbench.stop()
        emit(r, a.json, f"工作台已关闭（端口 {r['port']}，进程 {r['pid']}）。" if r["stopped"] else r["reason"])
        return 0 if r["stopped"] or r["port"] is None else 1
    opened = open_workbench.open_server()
    port = opened["port"]
    base = f"http://{open_workbench.HOST}:{port}/"
    result = dict(url=base)
    # An older workbench left running across an upgrade: replaced (restarted) or, when it could not be stopped safely, still
    # running beside the new one (old_workbench, with how to close it).
    result.update({k: opened[k] for k in ("restarted", "old_workbench") if opened.get(k)})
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
    v = result.get("verify")
    if v:
        if v["ready"]:
            text.append(f"已核对：{v['units']} 组动作可看，带装备对照正常。")
        else:
            text.append(f"工作台已启动，但还没有可看的动作：{v['reason']}")
        text += [f"提示：{p}" for p in v["problems"]]
    text += open_workbench.notes(opened)
    emit(result, a.json, "\n".join(text))
    return VERIFY_NOT_READY if v and not v["ready"] else 0


def _verify_review(port, design):
    """reachable: the workbench answered. ready: at least one group can be shown with the weapon overlay, i.e. the review link
    can go to the player. units / first / armed_frame_ok keep their old meaning; problems are optional parts that failed to load."""
    import urllib.error
    import urllib.parse
    import urllib.request
    base = f"http://127.0.0.1:{port}"
    out = dict(reachable=True, ready=False, reason=None, units=0, first=None, armed_frame_ok=False, problems=[])

    def fetch(url):
        try:
            with urllib.request.urlopen(url, timeout=600) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as error:
            with error:
                body = error.read()
            try:
                message = json.loads(body).get("error")
            except ValueError:
                message = None
            raise RuntimeError(message or f"HTTP {error.code}") from None
        except OSError as error:  # the server dropped the connection: report it, do not crash
            raise RuntimeError(f"工作台连接中断（{type(error).__name__}），请看工程的 workbench/worker.log") from None

    try:
        _, body = fetch(f"{base}/api/p/{design}/state?refresh=1")
        state = json.loads(body)
    except RuntimeError as error:
        out["reason"] = f"读取这个工程失败：{error}"
        return out
    out["problems"] = [a["error"] for a in state.get("assets", []) if a.get("error")]
    units = [(a["id"], u) for a in state["assets"] for u in a["units"]]
    out.update(units=len(units), first=units[0][1]["id"] if units else None)
    if not units:
        out["reason"] = "这个工程还没有画好的动作帧（小样至少要有一组动作的全部帧）。"
        return out
    asset, unit = units[0]
    query = urllib.parse.urlencode(dict(asset=asset, unit=unit["id"], side="new", k=0, weapon="1", v=unit.get("version", "")))
    try:
        status, frame = fetch(f"{base}/api/p/{design}/frame?{query}")
        out["armed_frame_ok"] = status == 200 and len(frame) > 100
    except RuntimeError as error:
        out["reason"] = f"带装备的对照画面没能生成：{error}"
        return out
    if not out["armed_frame_ok"]:
        out["reason"] = "带装备的对照画面是空的。"
        return out
    try:  # the player's simple view opens with this; a workbench from an older version answers 404 here
        fetch(f"{base}/api/p/{urllib.parse.quote(design)}/player")
    except RuntimeError as error:
        out["reason"] = (f"玩家的简洁视图打不开（{error}）。多半是升级前打开的旧版工作台还在运行："
                         "运行 dnfmodel workbench --stop，或按提示关掉旧的那个，再重新打开。")
        return out
    out["ready"] = True
    return out


def cmd_patch(a):
    if not env.PATCH_CLI.is_file():
        raise UserError(LEGACY_UNBUNDLED)
    row, design = (None, a.design)
    if not (env.DESIGN / design / "patch.json").exists():
        row, design = _design_of(a.design)
    environ = dict(os.environ)
    environ.pop("PATCH_ID", None)
    return subprocess.call([sys.executable, "-X", "utf8", str(env.PATCH_CLI), design, *a.args], cwd=env.WORK, env=environ)


def cmd_history(a):
    history = _legacy("history")
    if a.cmd == "snapshot":
        r = history.snapshot(resolve_project(a.project)["id"], a.label or "", a.raw, quiet=a.json)
        return emit(r, a.json, None) if a.json else None
    if a.cmd == "snapshots":
        rows = history.snapshots(resolve_project(a.project)["id"])
        return emit(rows, a.json, "\n".join(f"{r['name']}  {r['frames']} 帧" for r in rows) or "还没有快照。")
    if a.cmd == "restore" and a.recover:
        r = history.recover(resolve_project(a.project)["id"])
        return emit(r, a.json, (f"已放回上次没做完的恢复移走的 {r['back']} 个文件（移除它放进去的 {r['removed']} 个），工程回到那次恢复之前的样子。"
                                "需要的话再运行一次 restore。") if r["recovered"] else "没有没做完的恢复。")
    if a.cmd == "restore":
        r = history.restore(resolve_project(a.project)["id"], a.snapshot, a.frames_only)
        return emit(r, a.json, (r["note"] + "\n" if r.get("note") else "") + f"已恢复 {r['restored']}（放回 {r['files']} 个文件，移除之后新增的 {r['removed']} 个），"
                               f"恢复前的状态另存为 {r['before']}。问题单和审核记录保持不变。")
    if a.cmd == "fork":
        r = history.fork(resolve_project(a.project)["id"], a.new_id, a.name)
        return emit(r, a.json, f"已另存为新工程 {r['name']}（{r['id']}）。")
    if a.cmd == "backup":
        r = history.backup(resolve_project(a.project)["id"], a.to, light=a.light, raw=a.raw)
        kind = "精简备份（不含快照）" if r["kind"] == "light" else f"完整备份（含 {r['snapshots']} 个快照）"
        return emit(r, a.json, f"{kind}：{r['path']}（{r['files']} 个文件）")
    if a.cmd == "import":
        r = history.import_project(a.source, a.project, not a.no_builds, not a.no_rebuild)
        return emit(r, a.json, history.import_text(r))
    if a.cmd == "history":
        rows = history.history(resolve_project(a.project)["id"])
        return emit(rows, a.json, "\n".join(f"{r.get('t', '')} {r['op']} {r.get('snapshot') or r.get('folder') or ''}" for r in rows) or "没有记录。")


def cmd_export(a):
    export = _legacy("export")
    if a.list:
        rows = export.export_list(resolve_project(a.project)["id"])
        return emit(rows, a.json, export.export_list_text(rows))
    r = export.export(resolve_project(a.project)["id"], a.label or "", a.skip_grip, a.skip_build, a.allow_old_package)
    # The block first (the agent passes it on to the player as it is), the agent's own notes after it.
    emit(r, a.json, (r.get("deliver_text") or f"已导出到 {r['folder']}") + "".join(f"\n（给 Agent）{n}" for n in r["notes"]))


def cmd_audio(a):
    from . import audio
    if a.cmd == "batch":
        from . import voice_batch
        if not a.recipe or not a.dest:
            raise UserError("按选句表制作需要 --recipe 和 --dest。")
        try:
            result = voice_batch.build(audio._game_root(), a.recipe, a.dest)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise UserError(f"选句表或音频无法处理。{exc}") from exc
        label = "局部试听样包" if result["sample"] else "离线候选包"
        return emit(result, a.json, f"已生成{label} {result['package']}，共 {result['entries']} 个语音路径。未安装。")
    if a.cmd == "coverage":
        from . import audio_events
        if not a.cls or not a.npk:
            raise UserError("逐款复核需要 --class 职业ID 和 --npk 文件，可分别重复指定。")
        try:
            result = audio_events.check_packages(audio._game_root(), a.cls, a.npk, a.preserved)
        except (OSError, ValueError) as exc:
            raise UserError(f"无法核对语音覆盖范围。{exc}") from exc
        msg = [f"已替换 {result['covered']} / {result['total']}，有据保留 {len(result['preserved'])}，"
               f"未处理 {result['remaining']}，格式异常 {len(result['invalid_audio'])}。",
               f"部分覆盖组 {len(result['partial_groups'])}，整组未配 {len(result['untouched_groups'])}，"
               f"越界或重复 {len(result['unexpected']) + len(result['duplicates'])}。",
               f"同名候选已用 {len(result['candidate_used'])}，未用 {len(result['missing_candidates'])}。"
               "详见 --json 的 review。仅离线核对。"]
        return emit(result, a.json, "\n".join(msg))
    if a.cmd == "catalog":
        if a.cls and len(a.cls) != 1:
            raise UserError("catalog 一次查看一个职业。多职业复核请用 audio coverage。")
        cid = a.cls[0] if a.cls else audio.class_of(_design_of(a.project)[1])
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
        if not any((a.set, a.voice, a.audio_command, a.ffmpeg, a.paid, a.free)):
            return emit(audio.providers_config().get("audio", {}), True)
        values = dict(provider=a.set, voice_id=a.voice, command=a.audio_command)
        if a.ffmpeg:
            from pathlib import Path
            if not Path(a.ffmpeg).is_file():
                raise UserError(f"找不到 {a.ffmpeg}。需要 ffmpeg.exe 的完整路径。")
            values["ffmpeg"] = str(Path(a.ffmpeg).resolve())
        if a.paid or a.free:
            values["paid"] = bool(a.paid)
        return emit(audio.save_provider("audio", **values), a.json, "已保存音频设置。")
    if a.cmd == "voices":
        return emit(audio.ElevenLabsProvider().voices(), True)
    if a.cmd == "generate":
        if not a.slot or not a.text:
            raise UserError("需要 --slot 和 --text。")
        r = audio.generate(resolve_project(a.project)["id"], a.slot[0], a.text, a.provider, a.mode, a.confirm_paid,
                           custom_path=a.custom_path, estimate_usd=a.estimate_usd, confirm_no_estimate=a.confirm_no_estimate,
                           voice=a.voice, seconds=a.seconds, language=a.language, stability=a.stability, speed=a.speed)
        return emit(r, a.json, f"已生成 {r['slot']}（{r['provider']}{'，模拟' if r.get('mock') else ''}），先 process 再试听。")
    if a.cmd == "import":
        if not a.slot or not a.file:
            raise UserError("需要音频文件和 --slot。")
        if len(a.slot) > 1:
            rows = audio.import_group(resolve_project(a.project)["id"], a.file, a.slot, a.note, a.custom_path)
            return emit(rows, a.json, f"已把同一个文件用到 {len(rows)} 条：" + "、".join(r["slot"].rsplit("/", 1)[-1] for r in rows))
        r = audio.import_file(resolve_project(a.project)["id"], a.file, a.slot[0], a.note, a.custom_path)
        return emit(r, a.json, f"已导入 {r['slot']}" + ("（自定义路径，未在客户端核对）。" if r.get("custom_path") else "。"))
    if a.cmd == "process":
        rows = audio.process(resolve_project(a.project)["id"], a.slot or None, not a.no_match)
        return emit(rows, a.json, "\n".join(f"{r['slot']}：{r['processed']['seconds']} 秒，响度 {r['processed']['rms_db']} dB（原版 {r['processed']['target_rms_db']} dB），{r['processed']['encoder']}" for r in rows))
    if a.cmd == "build":
        r = audio.build(resolve_project(a.project)["id"], a.custom_path)
        extra = f" 其中 {len(r['unverified_paths'])} 条是未核对的自定义路径。" if r.get("unverified_paths") else ""
        return emit(r, a.json, f"已打包 {r['package']}，{r['entries']} 条，回读一致。{extra}{r['install_hint']}")
    if a.cmd == "list":
        return emit(audio.listing(resolve_project(a.project)["id"]), True)


def cmd_video(a):
    from . import video
    if a.cmd == "provider":
        if not any((a.set, a.video_command, a.comfyui_url, a.workflow, a.bink, a.paid, a.free)):
            return emit(video.providers_config(), True)
        from . import audio
        values = dict(provider=a.set, command=a.video_command, comfyui_url=a.comfyui_url, workflow=a.workflow, bink=a.bink)
        if a.paid or a.free:
            values["paid"] = bool(a.paid)
        return emit(audio.save_provider("video", **values), a.json, "已保存视频设置。")
    if a.cmd == "official":
        r = video.official_names(a.cls)
        return emit(r, a.json, "\n".join([f"{r['root']}（{len(r['rows'])} 个）"] + [f"- {x['folder']}/{x['file']}" for x in r["rows"]]))
    pid = resolve_project(a.project)["id"]
    if a.cmd == "plan":
        r = video.plan(pid, a.kind)
        return emit(r, a.json, f"分镜和提示词：{r['markdown']}\n{r['prompt']}")
    if a.cmd == "import":
        if not a.item:
            raise UserError("需要视频或图片文件：dnfmodel video import <工程> <文件> --kind buff|cutin|still|closeup")
        if not a.kind:
            raise UserError("需要 --kind：buff（Buff 动画）、cutin（觉醒切入）、still（一觉插图）或 closeup（展示用）。")
        r = video.import_file(pid, a.item, a.kind, a.note)
        return emit(r, a.json, f"已导入 {r['id']}：{r['probe']['width']}×{r['probe']['height']}" + (f"，{r['probe']['seconds']} 秒。" if r['probe'].get('seconds') else "，静态图片。"))
    if a.cmd == "generate":
        if not a.kind:
            raise UserError("需要 --kind：buff、cutin、still 或 closeup。")
        r = video.generate(pid, a.kind, a.prompt, a.provider, a.image, a.seconds, a.confirm_paid, a.estimate_usd,
                           a.confirm_no_estimate)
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
    if a.cmd == "review":
        if not a.item:
            raise UserError("需要素材 ID：dnfmodel video review <工程> <素材ID> --ok --note \"看到了什么\"")
        if not (a.ok or a.problem):
            raise UserError("看完选一个：--ok（没问题）或 --problem（有问题），再用 --note 写一句看到了什么。")
        r = video.review(pid, a.item, a.ok, a.note)
        return emit(r, a.json, f"{r['item']}：已记下（{'没问题' if r['ok'] else '有问题'}）{r['note']}")
    if a.cmd == "build":
        r = video.build(pid, a.item, a.img_path, a.buff_name, a.allow_count_mismatch, a.custom_path, a.slot_frame)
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
    migrate = _legacy("migrate")
    r = migrate.run(write_briefs=a.write_briefs)
    emit(r, a.json, migrate.as_text(r))


# ---------------------------------------------------------------- parser


def parser(selected=None):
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
    sp.add_argument("--for", dest="focus", action="append", choices=["audio", "video", "all"], help="同时检查音频或视频能力；问到的能力没就绪时退出码 4")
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
    sp.add_argument("action", choices=["start", "next", "set", "defaults", "modules", "show", "note", "drop"])
    sp.add_argument("id")
    sp.add_argument("pairs", nargs="*", help="set 时的 key=value；note 时是玩家原话")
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
    sp = add("pilot", cmd_pilot, "小样用哪些动作、玩家是否确认、哪些动作已冻结")
    sp.add_argument("project")
    sp.add_argument("action", nargs="?", default="show", choices=["show", "set", "review", "approve", "approve-action", "unlock"])
    sp.add_argument("--clip", action="append", help="动作名（clips.json 或小样参考里的名字），可重复")
    sp.add_argument("--slots", action="append", help="文件序号，如 9-12,151-158")
    sp.add_argument("--note")
    sp.add_argument("--source", default="user", choices=["user", "agent", "default"])
    sp = add("sheet", cmd_sheet, "动作表：plan 准备姿势参考和提示词，import 把生成的动作表切成帧放进工程，check 检查已画的帧")
    sp.add_argument("action", choices=["plan", "import", "check", "targets"])
    sp.add_argument("project")
    sp.add_argument("image", nargs="?", help="import 时：生成的动作表图片")
    sp.add_argument("--clip", action="append", help="动作名，可重复；不写就是小样")
    sp.add_argument("--slots", action="append", help="文件序号，如 13-22")
    sp.add_argument("--batch", help="批次名（plan 生成，import 用同一个名字）")
    sp.add_argument("--cols", type=int)
    sp.add_argument("--mannequin", action="store_true", help="plan：附加原生素体灰模作姿势图，保留原版对照。读取失败时整批用原版")
    sp.add_argument("--pilot", action="store_true", help="plan：把这些动作记为小样")
    sp.add_argument("--next", action="store_true", help="plan：按当前制作阶段建议的下一批（dnfmodel stage 里的第一批）")
    sp.add_argument("--order", help="import：图里人物从左到右、从上到下对应的文件序号，如 9,10,11,12")
    sp.add_argument("--boxes", help="import：每个人物的框 [[x0,y0,x1,y1],...]（JSON 或文件），自动切分失败时用")
    sp.add_argument("--anchors", help="import：拳头位置（图片像素）。简写 9:196,372，两只拳头 9:196,372|240,380，只给握点 2：9#2:240,380；"
                                       "或 JSON {帧号: {hands:[[x,y],[x,y]], dx, dy, scale, align}}")
    sp.add_argument("--background", default="auto", help="auto、transparent、flat 或 #808080")
    sp.add_argument("--scale", type=float, help="import：整张图的缩放，默认按原版身高自动算")
    sp.add_argument("--align", default="auto", choices=["auto", "fit", "feet", "grip", "grip-feet"],
                    help="fit 按脚底和轮廓；grip 拳头对准握点；grip-feet 整张图统一缩放（±8%% 内）让拳头和脚底同时对上")
    sp.add_argument("--link", type=int, help="import：把离得多近的碎块并到同一个人物（像素）")
    sp.add_argument("--replace-approved", action="store_true", help="玩家要求重画已确认的动作时才用")
    sp.add_argument("--dry-run", action="store_true", help="只试切和出检查图，不写入工程")
    sp.add_argument("--grip-ok", action="store_true", help="check：看过带武器的检查图，确认 --slots 这几帧拳头握住了武器（要写 --note）")
    sp.add_argument("--note", help="check --grip-ok：看到了什么")
    sp.add_argument("--frames", action="append", help="工作台帧号（从 1 开始，和 stage、问题单一样），如 9-12；和 --slots 二选一")
    sp.add_argument("--hand", choices=["1", "2", "both"], help="check --grip-ok：两个握点的帧要写看的是哪只手")
    sp.add_argument("--hidden", action="store_true", help="check --grip-ok：看过了，但这只手被挡住看不到握持（不算核对通过，也不算没核对）")
    sp.add_argument("--set", help="targets：登记原版握点（世界坐标），如 0:236,324|262,314;1:240,320")
    sp.add_argument("--none", action="append", help="targets：这些帧原版不握武器，如 30-33")
    sp.add_argument("--detect", action="store_true", help="targets：从原版武器图层估计没登记的握点（需要游戏客户端）")
    sp = add("motion", cmd_motion, "按职业原版检查动作：脚、头和躯干的节奏、走跑腾空、跳跃阶段（只读，程序量、Agent 看）")
    sp.add_argument("project")
    sp.add_argument("--clip", action="append", help="只查这些动作，可重复")
    sp.add_argument("--original", action="store_true", help="只看原版每组动作的特点（不需要画稿）")
    sp.add_argument("--review", help="记录 Agent 看证据图后的判断：报告里的发现 id")
    sp.add_argument("--verdict", choices=["ok", "redraw"], help="--review：ok 看过没问题，redraw 要重画")
    sp.add_argument("--note", help="--review：看到了什么")
    sp.add_argument("--points", help="新画稿的关键点（世界坐标）：9:head=250,283;feet=232,385|257,380，多帧用 / 隔开；"
                                     "还可写 hands=、soles=、shoulders=、elbows=（多个点用 | 隔开）；"
                                     "返修时分清前后手用 front_hand=x,y、back_hand=x,y（序号是文件序号）")
    sp = add("decisions", cmd_decisions, "玩家在工作台点的按钮（满意继续、这里要改、还是上一个好…），处理完用 --ack 编号 --note 记下")
    sp.add_argument("project")
    sp.add_argument("--all", action="store_true", help="包括已处理的")
    sp.add_argument("--ack", type=int, help="把这个编号的决定标为已处理")
    sp.add_argument("--note", help="--ack：做了什么")
    sp = add("issues", cmd_issues, "工作台里标记的问题")
    sp.add_argument("project")
    sp.add_argument("--all", action="store_true")
    sp = add("issue-fix", cmd_issue_fix, "把问题标记为已修待复核")
    sp.add_argument("project")
    sp.add_argument("number", type=int)
    sp.add_argument("note")
    sp = add("workbench", cmd_workbench, "启动工作台并给出网址")
    sp.add_argument("project", nargs="?")
    sp.add_argument("--no-browser", action="store_true")
    sp.add_argument("--stop", action="store_true", help="关闭这个工作区当前在运行的工作台（连同它的预览进程）")
    sp.add_argument("--verify", action="store_true",
                    help=f"核对审核页能看到动作和带装备对照；服务已启动但还没有可看的动作时退出码 {VERIFY_NOT_READY}")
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
            sp.add_argument("--recover", action="store_true", help="上次恢复中途被关掉时：把它移走的文件放回，回到那次恢复之前")
        if name == "fork":
            sp.add_argument("new_id")
            sp.add_argument("--name")
        if name == "backup":
            sp.add_argument("--to")
            sp.add_argument("--light", action="store_true", help="精简导出：不含快照、打包结果和原始大图")
            sp.add_argument("--raw", action="store_true", help="精简导出也带上原始大图（完整备份本来就带）")
    sp = add("import", cmd_history, "从另一个工作区或备份导入工程")
    sp.set_defaults(cmd="import")
    sp.add_argument("source")
    sp.add_argument("--project")
    sp.add_argument("--no-builds", action="store_true")
    sp.add_argument("--no-rebuild", action="store_true", help="不自动从游戏重新生成原版参考帧")
    sp = add("export", cmd_export, "检查、打包并导出到 exports/")
    sp.add_argument("project")
    sp.add_argument("--label")
    sp.add_argument("--skip-grip", action="store_true")
    sp.add_argument("--skip-build", action="store_true", help="不重新打包，用 output 里现有的 NPK（必须是现在的画面打的包）")
    sp.add_argument("--allow-old-package", action="store_true",
                    help="--skip-build 时，即使现有 NPK 不是现在的画面也导出（文件夹名带“旧画面”）。一般不要用")
    sp.add_argument("--list", action="store_true")

    sp = add("audio", cmd_audio, "配音和音效")
    sp.add_argument("cmd", choices=["catalog", "coverage", "batch", "provider", "voices", "generate", "import", "process", "build", "list"])
    sp.add_argument("project", nargs="?")
    sp.add_argument("file", nargs="?")
    sp.add_argument("--class", dest="cls", action="append")
    sp.add_argument("--npk", action="append", help="coverage 复核同款语音成品，可重复")
    sp.add_argument("--preserved", help="coverage 有据保留的原声路径与理由 JSON")
    sp.add_argument("--recipe", help="batch 经逐句确认的角色语音选段 JSON")
    sp.add_argument("--dest", help="batch 新输出目录，位于游戏目录外")
    sp.add_argument("--category")
    sp.add_argument("--set", choices=["elevenlabs", "command", "mock"])
    sp.add_argument("--voice")
    sp.add_argument("--command", dest="audio_command", help="本机音频工具的命令模板，{out} 是 .wav 输出路径")
    sp.add_argument("--ffmpeg", help="带 libvorbis 的 ffmpeg.exe 路径（也可设置环境变量 DNFMODEL_FFMPEG）")
    sp.add_argument("--paid", action="store_true", help="这个音频工具会产生费用，每次调用前要玩家确认")
    sp.add_argument("--free", action="store_true", help="取消 --paid 标记")
    sp.add_argument("--custom-path", action="store_true", help="允许客户端里没有的或别的职业的音效路径（标为未核对、不算完成，打包时也要加）")
    sp.add_argument("--estimate-usd", type=float, help="本次付费调用的估计费用（美元），用于核对预算上限")
    sp.add_argument("--confirm-no-estimate", action="store_true", help="设了付费上限但这次无法估价，玩家明确同意不估价也调用")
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
    sp.add_argument("cmd", choices=["provider", "plan", "import", "generate", "process", "review", "build", "list", "official"])
    sp.add_argument("project", nargs="?")
    sp.add_argument("item", nargs="?", help="import 时为文件，process/build 时为素材 ID")
    sp.add_argument("--kind", choices=["buff", "cutin", "still", "closeup"])
    sp.add_argument("--class", dest="cls", help="official 时按职业筛选，如 gunner_at")
    sp.add_argument("--set", choices=["command", "comfyui", "mock"])
    sp.add_argument("--command", dest="video_command", help="本机视频工具的命令模板，可用 {prompt} {image} {out} {seconds}")
    sp.add_argument("--comfyui-url")
    sp.add_argument("--workflow")
    sp.add_argument("--bink", help="RAD Video Tools 的 radvideo64.exe")
    sp.add_argument("--paid", action="store_true", help="这个视频方式会产生费用")
    sp.add_argument("--free", action="store_true", help="取消 --paid 标记")
    sp.add_argument("--estimate-usd", type=float, help="本次付费调用的估计费用（美元），用于核对预算上限")
    sp.add_argument("--confirm-no-estimate", action="store_true", help="设了付费上限但这次无法估价，玩家明确同意不估价也调用")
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
    sp.add_argument("--slot-frame", type=int, help="build 一觉插图时：原版一个文件里有几张插画，新素材替换第几帧（从 0 数），其余帧放原图")
    sp.add_argument("--custom-path", action="store_true", help="build 时允许别的职业或客户端里核对不到的目标（标为未核对，不算完成）")
    sp.add_argument("--note", help="import：备注；review：看到了什么")
    look = sp.add_mutually_exclusive_group()
    look.add_argument("--ok", action="store_true", help="review：手指、脸、肢体、服装、文字、构图都看过，没问题")
    look.add_argument("--problem", action="store_true", help="review：看到了问题（写在 --note 里）")
    sp.add_argument("--confirm-paid", action="store_true")

    sp = add("secret", cmd_secret, "付费服务的密钥：status 查看，set 在自己的终端里保存，delete 删除")
    sp.add_argument("cmd", choices=["status", "set", "delete"])
    sp.add_argument("service", nargs="?")
    sp.add_argument("--from-env")
    sp = add("migrate", cmd_migrate, "检查旧工程，按需补充需求记录")
    sp.add_argument("--write-briefs", action="store_true", help="为没有需求记录的旧工程生成一份（不改动其他文件）")
    # Never import the image/video stack to register unrelated commands in short-lived agent
    # processes. Unknown commands and top-level help still get the full parser.
    if selected in sub.choices:
        return p
    for name in ((selected,) if selected in COMMAND_MODULES else COMMAND_MODULES):
        try:
            module = importlib.import_module(f".{name}", __package__)
        except ModuleNotFoundError as exc:
            if exc.name != f"{__package__}.{name}":
                raise
            continue
        module.register(add)
    return p


# Modules that register their own subcommands (each owns its parser block and command function).
COMMAND_MODULES = ("seal", "baseline", "continuity", "stage", "repair", "classdb", "boards", "efficiency", "media",
                   "followup", "craft", "h3", "extras", "style", "occlusion", "picks", "capture_preflight", "release_check",
                   "fx", "control", "replay")


def main(argv=None):
    configure_stdio()
    argsv = sys.argv[1:] if argv is None else argv
    args = parser(argsv[0] if argsv else None).parse_args(argsv)
    try:
        code = args.func(args)
    except UserError as exc:
        if getattr(args, "json", False):
            print(json.dumps(dict(ok=False, error=str(exc)), ensure_ascii=False))
        else:
            print(str(exc), file=sys.stderr)
        return 1
    except OSError as exc:
        message = _os_error_text(exc)
        if getattr(args, "json", False):
            print(json.dumps(dict(ok=False, error=message), ensure_ascii=False))
        else:
            print(message, file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130
    return code if isinstance(code, int) else 0


def _os_error_text(exc):
    """A file-system failure in words a player and an agent can act on, never a traceback."""
    where = getattr(exc, "filename", None) or ""
    work = str(env.WORK)
    # Whatever path failed, an unwritable workspace is the thing to fix first.
    try:
        env.WORK.mkdir(parents=True, exist_ok=True)
        probe = env.WORK / ".dnfmodel-write-test"
        probe.write_text("", "utf-8")
        probe.unlink()
        writable = True
    except OSError:
        writable = False
    if not writable:
        return (f"工作区 {work} 不能写入（{exc.strerror or exc}）。dnfmodel 要在这里保存工程，所以连列出工程也需要写权限。"
                "如果你是在 Agent 的只读沙箱里运行，请让玩家允许写入这个文件夹（或整个会话可写）后再试；"
                "也可以换一个位置：dnfmodel --home <可写的文件夹> ...，或设置 DNFMODEL_HOME。")
    return (f"读写文件失败：{where or ''}（{exc.strerror or exc}）。常见原因：文件被工作台或看图软件占用、磁盘满、没有权限，"
            "或 Agent 运行在只读沙箱。处理后重试；工程文件没有被改坏。")
