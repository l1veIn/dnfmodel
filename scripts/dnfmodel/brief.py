"""The production brief: what the player wants, kept in design/<id>/brief.json so any later session can continue.

The agent runs the conversation. This module decides which one or two questions matter next, remembers every answer
with its source (player, default, agent), applies recommended defaults when the player says "you decide", and turns the
brief into a workload and cost estimate.
"""
from __future__ import annotations

import json
from pathlib import Path

from .common import UserError, env, now, norm, read_json, valid_id, write_json, projects, save_registry, registry

DATA = Path(__file__).resolve().parent / "data"
SOURCES = ("user", "default", "agent")


def interview():
    return read_json(DATA / "interview.json")


def module_catalog():
    return read_json(DATA / "modules.json")["modules"]


def class_table():
    return read_json(DATA / "classes.json")["classes"]


def brief_path(ident):
    return env.DESIGN / ident / "brief.json"


def load(ident, create=False, attach=False):
    path = brief_path(ident)
    if path.exists():
        return read_json(path)
    if attach and not create and (env.DESIGN / ident / "patch.json").exists():
        # `new` already built this project (SKILL.md: new → brief set/note/defaults): attach its brief quietly, with the
        # character and class it was built with, instead of sending the agent to an interview it should skip.
        data = start(ident)
        data.pop("attached", None)
        return data
    if not create:
        raise UserError(f"工程 {ident} 还没有需求记录。先用 dnfmodel brief start {ident} 开始访谈。")
    return {"schema": 1, "id": ident, "created": now(), "answers": {}, "module_overrides": {}, "notes": []}


def save(ident, data):
    data["updated"] = now()
    write_json(brief_path(ident), data)
    return data


def _question(key):
    for q in interview()["questions"]:
        if q["key"] == key:
            return q
    raise UserError(f"未知的需求项 {key}。可用项见 dnfmodel brief next --all。")


def answer(data, key):
    item = data["answers"].get(key)
    return item["value"] if item else None


def modules(data):
    """Enabled module ids: the scope preset plus explicit additions and removals."""
    preset = answer(data, "scope.preset") or "quick"
    if preset == "quick" and answer(data, "scope.after_pilot") == "full":
        preset = "full"  # "先做两组，满意后继续全部动作": the full set is planned, gated by the pilot approval
    chosen = list(interview()["presets"].get(preset, interview()["presets"]["quick"]))
    for module, enabled in data.get("module_overrides", {}).items():
        if enabled and module not in chosen:
            chosen.append(module)
        if not enabled and module in chosen:
            chosen.remove(module)
    order = [m["id"] for m in module_catalog()]
    return sorted(chosen, key=lambda m: order.index(m) if m in order else len(order))


def applicable(data, q):
    for key, value in (q.get("when") or {}).items():
        if answer(data, key) != value:
            return False
    wanted = q.get("when_module")
    if wanted and not set(wanted) & set(modules(data)):
        return False
    return True


def pending(data, include_optional=True):
    rows = []
    stage_order = [s["id"] for s in interview()["stages"]]
    for q in interview()["questions"]:
        if q["key"] in data["answers"] or not applicable(data, q):
            continue
        if not include_optional and q.get("optional"):
            continue
        rows.append(q)
    rows.sort(key=lambda q: stage_order.index(q["stage"]))
    return rows


def _coerce(q, value):
    kind = q.get("type")
    if kind == "choice":
        values = [o["value"] for o in q["options"]]
        if value not in values:
            labels = {norm(o["label"]): o["value"] for o in q["options"]}
            match = labels.get(norm(value)) or next((o["value"] for o in q["options"] if norm(value) in norm(o["label"])), None)
            if not match:
                raise UserError(f"{q['key']} 可选：{'、'.join(values)}")
            value = match
    elif kind == "multi":
        items = value if isinstance(value, list) else [v for v in str(value).replace("，", ",").split(",") if v.strip()]
        values = [o["value"] for o in q["options"]]
        bad = [v for v in items if v.strip() not in values]
        if bad:
            raise UserError(f"{q['key']} 可选：{'、'.join(values)}")
        value = [v.strip() for v in items]
    elif kind == "number":
        try:
            value = float(value)
        except (TypeError, ValueError) as exc:
            raise UserError(f"{q['key']} 需要数字") from exc
        if value < 0:
            raise UserError(f"{q['key']} 不能为负数")
    elif kind == "modules":
        if value not in ("preset",):
            raise UserError("增减模块请用 dnfmodel brief modules <id> --on 模块 --off 模块")
    else:
        value = str(value).strip()
        if not value:
            raise UserError(f"{q['key']} 不能为空")
    return value


# Preferences about how the player likes to work, not about one character: a new brief starts from what the player said
# in their latest other brief (source "default" with "from"), so a second project does not ask again. Answers the player
# gives in this brief replace them.
CARRY = ("budget.paid", "budget.cap_usd", "scope.preset", "scope.after_pilot", "style.preset", "priority.focus",
         "audio.provider", "audio.language", "video.capability")


def carried_preferences(ident):
    """(project id, {key: value}, notes) from the most recently updated other brief with answers the player gave."""
    best = None
    for path in env.DESIGN.glob("*/brief.json"):
        if path.parent.name == ident:
            continue
        data = read_json(path, {}) or {}
        said = {k: v["value"] for k, v in (data.get("answers") or {}).items()
                if k in CARRY and v.get("source") == "user"}
        if not said:
            continue
        key = data.get("updated") or data.get("created") or ""
        if best is None or key > best[0]:
            best = (key, path.parent.name, said, [n["text"] for n in data.get("notes", []) if n.get("source") == "user"])
    return (best[1], best[2], best[3]) if best else (None, {}, [])


def _gender_from_class(data, force=False):
    """The class decides the body: 女格斗家 is a female body. Filled as a default unless the player said otherwise."""
    target = answer(data, "target.class")
    info = class_info(target) if target else None
    old = data["answers"].get("character.gender")
    if not info or info.get("gender") not in ("female", "male") or (old and old.get("source") == "user"):
        return None
    if old and not force:
        return None
    data["answers"]["character.gender"] = {"value": info["gender"], "source": "default", "from": f"职业 {info['name']}", "t": now()}
    return info["gender"]


def set_answers(ident, pairs, source="user", keep_user=False):
    """Record answers. keep_user: an agent or default value never replaces something the player said themselves."""
    if source not in SOURCES:
        raise UserError(f"来源只能是 {'、'.join(SOURCES)}")
    data = load(ident, attach=True)
    changed = {}
    for key, value in pairs.items():
        q = _question(key)
        value = _coerce(q, value)
        old = data["answers"].get(key)
        if keep_user and old and old.get("source") == "user" and source != "user":
            continue
        data["answers"][key] = {"value": value, "source": source, "t": now()}
        changed[key] = value
    if "target.class" in changed and "character.gender" not in changed and _gender_from_class(data, force=True):
        changed["character.gender"] = answer(data, "character.gender")
    if {"character.name", "target.class"} & set(changed):
        _sync_registry(ident, data)
    save(ident, data)
    return changed


def apply_defaults(ident, stage=None, everything=False):
    """Use the recommended value for questions that have one. Required questions without a recommendation stay open."""
    data = load(ident, attach=True)
    applied = {}
    if (not stage or stage == "who") and _gender_from_class(data):
        applied["character.gender"] = answer(data, "character.gender")
    for _ in range(4):  # later questions can become applicable once earlier defaults are in
        progress = False
        for q in pending(data):
            if stage and q["stage"] != stage:
                continue
            if not everything and not stage and q["stage"] not in ("style", "scope", "priority", "target", "refs", "audio", "video"):
                continue
            rec = q.get("recommend")
            if rec is None:
                continue
            value = q["options"][0]["value"] if rec == "first" else rec
            data["answers"][q["key"]] = {"value": value, "source": "default", "t": now()}
            applied[q["key"]] = value
            progress = True
        if not progress:
            break
    save(ident, data)
    return applied


def set_modules(ident, on=(), off=()):
    known = {m["id"] for m in module_catalog()}
    data = load(ident, attach=True)
    for module in list(on) + list(off):
        if module not in known:
            raise UserError(f"未知模块 {module}。可选：{'、'.join(sorted(known))}")
    for module in on:
        data["module_overrides"][module] = True
    for module in off:
        data["module_overrides"][module] = False
    save(ident, data)
    return modules(data)


def add_note(ident, text, source="user"):
    """The player's own words about conditions and limits ("满意后再做全套", "别用收费服务"), kept verbatim."""
    data = load(ident, attach=True)
    data.setdefault("notes", []).append({"text": text, "source": source, "t": now()})
    save(ident, data)
    return data["notes"]


def _sync_registry(ident, data):
    """An interview-stage project is listed in the workspace so later sessions and the workbench find it."""
    reg = registry()
    name = answer(data, "character.name") or ident
    target = answer(data, "target.class")
    info = class_info(target) if target else None
    cls = info["name"] if info else (target or "待定")
    row = next((p for p in reg["projects"] if p["id"] == ident or ident in p.get("designs", [])), None)
    if row is None:
        reg["projects"].insert(0, {"id": ident, "name": f"{cls}改{name}" if target else name, "character": name, "class": cls,
                                   "designs": [ident], "current": ident, "npk": [], "exact_stem": True,
                                   "stage": "interview", "brief": f"design/{ident}/brief.json"})
    elif row.get("stage") == "interview":
        row.update(name=f"{cls}改{name}" if target else name, character=name, **{"class": cls})
    elif (env.DESIGN / ident / "patch.json").exists():  # built (`new` ran first): the brief is attached, the row is kept
        row.setdefault("brief", f"design/{ident}/brief.json")
    save_registry(reg)


def _other_character(row, answers):
    """Why `brief start` for a built project is about someone else (a different character or class than the project was
    built for), or "" when it is the same project."""
    name = answers.get("character.name")
    if name not in (None, "") and row.get("character") and norm(str(name)) != norm(row["character"]):
        return f"（那个工程做的是 {row['character']}）"
    cls = answers.get("target.class")
    if cls not in (None, "") and row.get("class"):
        mine, theirs = class_info(cls), class_info(row["class"])
        same = mine["id"] == theirs["id"] if mine and theirs else norm(str(cls)) == norm(row["class"])
        if not same:
            return f"（那个工程用的职业是 {row['class']}）"
    return ""


def start(ident, **answers):
    """Start (or continue) the interview of ident. When `new` already built the project and it has no brief yet, the brief
    is created for that project, with the character and class it was built with, so the player's wishes ("先做两组，满意后做
    全套") can be recorded with brief set / note. An ID taken by a project of another character or class is refused."""
    if not valid_id(ident):
        raise UserError("工程 ID 用英文字母、数字、下划线或短横线，最长 60 个字符，例如 tsunade。")
    taken = next((p for p in projects() if p["id"].casefold() == ident.casefold()
                  or ident.casefold() in {d.casefold() for d in p.get("designs", [])}), None)
    built = bool(taken) and taken.get("stage") != "interview" and (env.DESIGN / ident / "patch.json").exists()
    if built:
        other = _other_character(taken, answers)
        if other:
            raise UserError(f"ID {ident} 已被工程“{taken['name']}”使用{other}。继续那个工程，或换一个 ID。")
    env.ensure_workspace()
    attached = built and not brief_path(ident).exists()
    data = load(ident, create=True)
    for key, value in answers.items():
        if value not in (None, ""):
            q = _question(key)
            data["answers"][key] = {"value": _coerce(q, value), "source": "user", "t": now()}
    if built:  # what the project was built with answers these, unless the player said it here
        for key, value in (("character.name", taken.get("character")), ("target.class", taken.get("class"))):
            if value and key not in data["answers"]:
                data["answers"][key] = {"value": _coerce(_question(key), value), "source": "agent", "t": now()}
    _gender_from_class(data)
    origin, said, notes = carried_preferences(ident)
    carried = {}
    for key, value in said.items():
        if key not in data["answers"]:
            data["answers"][key] = {"value": value, "source": "default", "from": origin, "t": now()}
            carried[key] = value
    if carried:
        data["carried"] = dict(project=origin, answers=carried, notes=notes)
    save(ident, data)
    _sync_registry(ident, data)
    return dict(data, attached=taken["id"]) if attached else data


def carried_text(data):
    """One line for the agent: which preferences came from another project (to say to the player, not to ask again)."""
    c = data.get("carried")
    if not c:
        return ""
    labels = []
    for key, value in c["answers"].items():
        q = _question(key)
        names = {o["value"]: o["label"] for o in q.get("options", [])}
        shown = "、".join(names.get(v, v) for v in value) if isinstance(value, list) else names.get(value, value)
        labels.append(f"{q['ask'].rstrip('？?')}：{shown}")
    text = (f"沿用了玩家在工程 {c['project']} 里说过的偏好（记为默认值，不用再问；跟玩家说一声，玩家改口就用 brief set 覆盖）："
            + "；".join(labels) + "。")
    if c.get("notes"):
        text += " 那个工程里玩家的原话（没有自动沿用，需要时再问）：" + "；".join(f"“{n}”" for n in c["notes"][:4]) + "。"
    return text


def drop(ident):
    """Remove an interview-stage entry from the project list (a `new` that failed and will not be retried). The interview
    answers in design/<id>/brief.json stay on disk; a project that was built is never removed here."""
    reg = registry()
    row = next((p for p in reg["projects"] if p["id"] == ident), None)
    if row is None:
        raise UserError(f"项目列表里没有 {ident}。")
    if row.get("stage") != "interview" or (env.DESIGN / ident / "patch.json").exists():
        raise UserError(f"{ident} 已经建好工程，不是访谈中的登记，这里不删。")
    reg["projects"] = [p for p in reg["projects"] if p is not row]
    save_registry(reg)
    return dict(id=ident, dropped=True, brief=f"design/{ident}/brief.json" if brief_path(ident).exists() else None)


# ---------------------------------------------------------------- presentation


def describe(q, data=None):
    row = {"key": q["key"], "stage": q["stage"], "ask": q["ask"], "hint": q.get("hint", ""),
           "required": bool(q.get("required")), "type": q.get("type", "text")}
    if q.get("options"):
        row["options"] = [{k: o[k] for k in ("value", "label", "detail") if k in o} for o in q["options"]]
    if "recommend" in q:
        row["recommend"] = q["recommend"]
    if q["key"] == "target.class":
        row["how"] = "结合角色的战斗方式、武器和体型，用 dnfmodel recommend-class --text \"...\" 给出两三个推荐并说明共享影响。"
    if q["key"] == "audio.provider" and data is not None and answer(data, "budget.paid") == "none":
        # The player said no paid services: the free ways first, ElevenLabs last and marked; a voice the player asked for
        # is recommended from their own recording or files, not "later" (review3 L12).
        opts = [o for o in row["options"] if o["value"] != "elevenlabs"] + [
            dict(o, detail=o.get("detail", "") + "你说过不用付费服务，不会用它。") for o in row["options"] if o["value"] == "elevenlabs"]
        row["options"] = opts
        row["hint"] = "不花钱也能做：你自己录一句（手机录音就行），或者用你有使用权的音频文件，我来裁剪、调音量、转格式。"
        wanted = any((data.get("module_overrides") or {}).get(m) for m in ("voice", "sfx"))
        if wanted:
            row["recommend"] = "local_files"
    if q["key"] == "scope.modules" and data is not None:
        row["current"] = modules(data)
        row["options"] = [{"value": m["id"], "label": m["label"], "detail": m["detail"], "support": m["support"]}
                          for m in module_catalog()]
    return row


def next_questions(ident, count=2):
    data = load(ident)
    rows = pending(data)
    required = [q for q in rows if q.get("required")]
    # One decision at a time: required questions of the earliest open stage first, then that stage's optional ones.
    if required:
        stage = required[0]["stage"]
        chosen = [q for q in rows if q["stage"] == stage][:count]
    else:
        chosen = rows[:count]
    return dict(id=ident, done=not rows, remaining=len(rows), modules=modules(data),
                questions=[describe(q, data) for q in chosen])


DEFAULT_WORDS = {"auto": "按职业默认", "none": "没有", "default": "默认那一套", "preset": "按推荐的范围"}


def summary(ident):
    data = load(ident)
    labels = {}
    for q in interview()["questions"]:
        item = data["answers"].get(q["key"])
        if not item:
            continue
        value = item["value"]
        if q.get("options"):
            names = {o["value"]: o["label"] for o in q["options"]}
            value = [names.get(v, v) for v in value] if isinstance(value, list) else names.get(value, value)
        elif item.get("source") == "default" and value in DEFAULT_WORDS:  # a recommended free-text value, in words (review3 L10)
            value = DEFAULT_WORDS[value]
        labels[q["key"]] = {"ask": q["ask"], "value": value, "raw": item["value"], "source": item["source"],
                            **({"from": item["from"]} if item.get("from") else {})}
    catalog = {m["id"]: m for m in module_catalog()}
    return dict(id=ident, answers=labels, modules=[dict(id=m, label=catalog[m]["label"], support=catalog[m]["support"])
                                                   for m in modules(data) if m in catalog],
                pending=[q["key"] for q in pending(data)],
                pending_required=[q["key"] for q in pending(data, include_optional=False)], notes=data.get("notes", []))


# ---------------------------------------------------------------- target class


def recommend_class(text="", gender=None, limit=3):
    """Rank classes by the character's fighting style, weapon and body, from player-facing keywords."""
    words = norm(text)
    rows = []
    for c in class_table():
        if gender in ("female", "male") and c["gender"] != gender:
            continue
        hits = [k for k in c["keywords"] if norm(k) and norm(k) in words]
        score = len(hits) * 2 + (1 if c.get("example") else 0) * 0.1
        rows.append((score, hits, c))
    rows.sort(key=lambda r: r[0], reverse=True)
    out = []
    for score, hits, c in rows[:limit]:
        out.append(dict(id=c["id"], name=c["name"], score=round(score, 1), matched=hits, weapon=c["weapon"], body=c["body"],
                        example=c.get("example"), shared=shared_note(c)))
    return out


def shared_note(c):
    subs = "、".join(c.get("subclasses", []))
    note = f"{c['name']}的身体动作由{subs}共用。整身补丁装上后，这些转职看到的都是新角色。" if subs else ""
    return note + "同一职业同一时间只能装一个整身补丁，多个外观可以各自保存、分开安装。"


def class_info(name):
    key = norm(name)
    for c in class_table():
        if key in (norm(c["id"]), norm(c["name"])) or key == norm(c["name"].replace("士", "")):
            return c
    for c in class_table():
        if key and (key in norm(c["name"]) or norm(c["name"]) in key):
            return c
    return None


# ---------------------------------------------------------------- estimate

KNOWN_FRAMES = {"swordman_at": 246, "gunner_at": 143, "fighter": 136, "mage": 174}
CASE = "参考松本乱菊案例：一张正面图起步，246 帧整身补丁，从发图到导出 NPK 用时 2 小时 39 分，含人工检查和多轮返修。"


def _rig(target):
    """Frames and pilot slots of the target class from the local client, else from known presets."""
    info = dict(frames=None, pilot=None, source="预设")
    c = class_info(target) if target else None
    ident = c["id"] if c else None
    try:
        from character_catalog import resolve_character
        role = resolve_character(target)
        info.update(frames=role["frames"], source="本机客户端", id=role["id"], prefix=role["prefix"])
        ident = role["id"]
    except Exception:  # noqa: BLE001 - no client or unknown name: fall back to the table
        if ident in KNOWN_FRAMES:
            info.update(frames=KNOWN_FRAMES[ident], id=ident)
    kit = env.KIT / "assets"
    try:
        if ident == "swordman_at":
            info["pilot"] = 12
        elif info.get("prefix"):
            motions = read_json(kit / "character_motions.json").get(info["prefix"], {})
            slots = [c for c in motions.get("clips", []) if c.get("action") in ("休闲待机", "奔跑", "跑步")]
            info["pilot"] = sum(c["end"] - c["start"] + 1 for c in slots) or None
    except (OSError, ValueError, UserError):
        pass
    return info


def estimate(ident):
    data = load(ident)
    target = answer(data, "target.class")
    chosen = modules(data)
    rig = _rig(target) if target else dict(frames=None, pilot=None, source="未选职业")
    frames = rig.get("frames")
    pilot = rig.get("pilot") or 12
    phases, calls, paid = [], dict(images=[0, 0], sheets=[0, 0]), []
    # Frames per sheet: this workspace's sheet records, else the 赤燕 run (136 frames, 16 sheets) - the same numbers and
    # the same retry rule as dnfmodel efficiency estimate (one redraw per sheet, three tries for the pilot).
    from .efficiency import calibration, DEFAULT_CAP
    cal = calibration()
    lo_cap, hi_cap = sorted(cal.get("per_sheet") or DEFAULT_CAP)

    def add_images(lo, hi):
        calls["images"][0] += lo
        calls["images"][1] += hi

    def add_sheets(frames_n, tries):
        lo, hi = -(-frames_n // hi_cap), -(-frames_n // lo_cap)
        calls["sheets"][0] += lo
        calls["sheets"][1] += hi
        add_images(lo, hi * tries)

    if answer(data, "refs.kind") in ("upload", "existing"):
        # The player's picture is the design: interview.md asks for a design image only from words (review3 L10).
        phases.append(dict(module="base_design", label="角色设定",
                           work="按你给的图整理视觉设定，不另外出设定图；图上看不到的角度按设定推断，做小样时一起给你看。"))
    else:
        phases.append(dict(module="base_design", label="角色设定", work="整理参考和视觉设定，出一张设定图给你确认。"))
        add_images(1, 3)
    if "pilot" in chosen:
        phases.append(dict(module="pilot", label="待机和跑步小样", frames=pilot,
                           work=f"约 {pilot} 帧。按原版动作画两组，工作台左右对照。"))
        add_sheets(pilot, 3)
    if "full_motion" in chosen:
        rest = (frames - pilot) if frames else None
        phases.append(dict(module="full_motion", label="全部动作", frames=rest,
                           work=f"剩余约 {rest} 帧，按动作分组绘制。" if rest else "帧数要等选定职业后确定。"))
        if rest:
            add_sheets(rest, 2)
    if "weapon_fit" in chosen:
        phases.append(dict(module="weapon_fit", label="武器贴合", work="程序检查握点，常用动作精修。返修通常是少量局部重画。"))
    if "npk_export" in chosen or "showcase" in chosen:
        phases.append(dict(module="npk_export", label="打包和展示", work="本地程序完成，不调用模型。"))
    for module, label, work in (("custom_weapon", "自定义武器", "按武器动作帧数重画，单独成包。"),
                                ("buff", "Buff 演出", "一张立绘做成短循环动画，编码成 Bink 视频。"),
                                ("skill_fx", "技能特效", "按技能逐个评估，先做一个代表技能。"),
                                ("awakening_art", "觉醒插图", "一到两张大图。"),
                                ("awakening_video", "觉醒动画", "分镜和关键帧，视频由你选的工具生成。"),
                                ("voice", "角色配音", "先试听三五条，满意再批量。"),
                                ("sfx", "攻击与打击音效", "先试听几条，满意再批量。")):
        if module in chosen:
            phases.append(dict(module=module, label=label, work=work))
            if module in ("custom_weapon", "awakening_art"):
                add_images(2, 6)
            if module in ("buff", "awakening_video"):
                add_images(2, 5)
                paid.append(dict(module=module, service="视频生成（可选）",
                                 note="用第三方视频 API 时按秒计费，价格以服务商为准。项目历史记录：Grok 1080p 约 0.52 美元/秒（2026-11，仅供参考）。没有视频服务也能做关键帧版本。"))
            if module in ("voice", "sfx"):
                paid.append(dict(module=module, service="ElevenLabs 或你的音频工具",
                                 note="语音按字符数计费，音效按次数计费，价格以你的账户页面为准。用自己的音频文件不产生费用。"))
    hours = None
    if frames:
        # Setup, the visual bible and the player's review rounds dominate a pilot; drawing and checking scale with frames.
        total = frames if "full_motion" in chosen else pilot
        hours = [round(0.3 + total * 0.4 / 60, 1), round(0.6 + total * 1.2 / 60, 1)]
    cap = answer(data, "budget.cap_usd")
    return dict(id=ident, target=target, rig=rig, modules=chosen, phases=phases,
                model_calls=dict(images=calls["images"], sheets=calls["sheets"], per_sheet=[lo_cap, hi_cap],
                                 calibration=cal.get("source"),
                                 note=f"动作表按每张 {lo_cap}–{hi_cap} 帧估（{cal.get('source')}），出图次数含返修余量（每张最多重画一次，"
                                      "小样三次）。用 Codex 或 Claude 会话自带的出图能力时消耗订阅额度，不另外计费。"),
                paid_services=paid, paid_policy=answer(data, "budget.paid") or "none", budget_cap_usd=cap,
                local_compute="打包、检查和预览在本机完成，不产生费用。本地 ComfyUI 等只占用你的显卡和时间。",
                hours=hours, hours_note=(CASE + " 实际时间取决于返修次数。") if hours else "选定职业后才能估算。")


def as_text(row):
    lines = [f"工程 {row['id']}：{row.get('target') or '职业待定'}"]
    for p in row["phases"]:
        lines.append(f"- {p['label']}：{p['work']}")
    lo, hi = row["model_calls"]["images"]
    sheets = row["model_calls"].get("sheets") or [0, 0]
    lines.append((f"预计动作表 {sheets[0]}–{sheets[1]} 张，" if sheets[1] else "") + f"预计出图 {lo}–{hi} 次。{row['model_calls']['note']}")
    for p in row["paid_services"]:
        lines.append(f"- 可能另付费：{p['service']}。{p['note']}")
    if row["hours"]:
        lines.append(f"预计 {row['hours'][0]}–{row['hours'][1]} 小时。{row['hours_note']}")
    return "\n".join(lines)


def to_json(value):
    return json.dumps(value, ensure_ascii=False, indent=2)
