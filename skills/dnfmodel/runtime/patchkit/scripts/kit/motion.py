"""Read-only review priorities shared by the pre-production CLI and the character viewer.

Action names suggest where to spend time. They never decide approval or change a pose.
"""
from __future__ import annotations

import json
import re


TIERS = {"core": "常用精修", "standard": "常规复核", "fast": "快速动作"}
CORE = {
    "idle": r"(?:(?:普通|默认|城镇|站立|休闲|战斗|叉腰)?待机(?:站立|抬手)?|站立|站姿|叉腰站|战斗站姿|idle|stand|stay|rest)",
    "walk": r"(?:(?:普通|默认|城镇|战斗|向前|向后)?(?:走路|行走|步行)|walk|move)",
    "run": r"(?:(?:普通|默认|城镇|战斗)?(?:跑步|奔跑|跑动|跑)|run|dash)",
    "jump": r"(?:(?:普通|常规|原地|基础)?(?:跳跃|起跳|跃起|跳起|小跳|落地)(?:起跳|落地|上升|下落|滞空)?|jump|jumpstart|jumpend|land)",
}
FAST = re.compile(
    r"翻转|翻滚|翻身|空翻|高飞|腾跃|腾空|空中|飞踢|突进|冲刺|回旋|横扫|连段|连斩|斩击|挥斩|"
    r"上挑|横斩|下劈|背身刺|转身刺|回身斩|上撩|高踢|平[打a]|攻击|突刺|"
    r"flip|somersault|aerial|attack|slash|combo"
)
HINTS = {
    "idle": "看呼吸和循环接缝。脸、肩和脚底要稳，飘带自然下垂，握点不漂。",
    "walk": "看前后两步和循环接缝。空着的手臂与同侧腿反向摆动，核对落脚、袖口和握点。",
    "run": "看蹬地、腾空和落脚。肩肘与袖口连贯，头身比例、服饰和握点保持稳定。",
    "jump": "连看起跳、腾空和落地。核对脸和体型、重心轨迹、衣摆跟随和手部对位。",
    "core": "按正常节奏反复看，再慢放查脸、体型、衣饰、支点和握点是否稳定。",
    "standard": "先看整段衔接，再查起收姿势、人物轮廓和手部对位。",
    "fast": "原速看完整性和握点，重点查断肢、裁切、脱手和停留姿势。过渡帧稍大可保留。",
}


def review_for(name, options=None):
    """Resolve one exact action override before falling back to conservative name matching."""
    key = re.sub(r"[\s_\-·]", "", name.casefold())
    family = next((kind for kind, pattern in CORE.items() if re.fullmatch(pattern, key)), None)
    default = "core" if family else "fast" if FAST.search(key) else "standard"
    overrides = (options or {}).get("actions", {})
    tier = overrides.get(name, default)
    if tier not in TIERS:
        raise ValueError(f"motion_review.actions[{name!r}] 应为 core、standard 或 fast")
    hint = family if tier == "core" and family else tier
    return dict(tier=tier, label=TIERS[tier], hint=HINTS[hint], override=name in overrides)


def hold_indices(rows):
    """Highlight noticeable pauses, never use timing to classify a whole action."""
    return [k for k, row in enumerate(rows)
            if type(row.get("delay_ms")) is int and row["delay_ms"] >= 200]


def plan(patch):
    groups = {}
    for clip in patch.clips():
        name = clip.get("action", clip["name"])
        groups.setdefault(name, []).extend(range(clip["start"], clip["end"] + 1))
    hints = patch.data.get("review_frames", {})
    entries = []
    options = patch.data.get("motion_review", {})
    for name, slots in groups.items():
        review = review_for(name, options)
        rows = [hints.get(str(i), {}) for i in slots]
        holds = [slots[k] for k in hold_indices(rows)]
        entries.append(dict(name=name, slots=slots, holds=holds, **review))
    unknown = sorted(set(options.get("actions", {})) - set(groups))
    return dict(actions=sorted(entries, key=lambda item: list(TIERS).index(item["tier"])),
                unmatched_overrides=unknown)


def print_plan(patch, as_json=False):
    result = plan(patch)
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print("工作台帧号从 1 开始。先复核常用动作，所有持武器姿势都要检查握点及人物完整性。")
    for tier, label in TIERS.items():
        actions = [a for a in result["actions"] if a["tier"] == tier]
        if not actions:
            continue
        print(f"\n{label} · {len(actions)} 组")
        for action in actions:
            holds = "、".join(str(i + 1) for i in action["holds"])
            note = f" · 留意停留帧 {holds}" if holds and tier == "fast" else ""
            origin = " · 项目指定" if action["override"] else ""
            print(f"  {action['name']} · {len(action['slots'])} 帧{origin}{note}")
            if tier == "core":
                print("    " + action["hint"])
        if tier != "core":
            print("  " + HINTS[tier])
    if result["unmatched_overrides"]:
        print("\n未匹配到动作的项目配置：" + "、".join(result["unmatched_overrides"]))


# ---------------------------------------------------------------- shared motion rules
#
# One entry point for what an action is and how it should move: the sheet prompt, the motion checks and the agent's review
# read the same answer. assets/motion_rules.json holds families shared by every class and per-class facts measured on that
# class's own original (known) or still guesses (inferred), each with its source. A project can override in patch.json
# "motion_rules": {"<action>": {"family": "...", "loop": true, "prompt": [...], "prompt_replace": false, "notes": [...],
# "known": [...], "inferred": [...]}}.

ORDER_FULL = ("battle_idle", "idle", "walk", "run", "jump")      # whole-name matches, the strict ones first
ORDER_PART = ("down", "hit", "air", "cast", "attack")             # word inside the name


def load_rules():
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "assets" / "motion_rules.json"
    return json.loads(path.read_text("utf-8"))


def role_of(data):
    """The class table id of a project (fighter, swordman_at, gunner_at, mage ...) from patch.json class and equipment."""
    cls = (data or {}).get("class") or ""
    return cls + ("_at" if (data or {}).get("equipment") == "atequipment" else "") if cls else None


def family_of(name, rules=None):
    rules = rules or load_rules()
    key = re.sub(r"[\s_\-·]", "", name.casefold())
    fams = rules["families"]
    for fam in ORDER_FULL:
        if fams[fam]["match"] and re.fullmatch(fams[fam]["match"], key):
            return fam
    for fam in ORDER_PART:
        if fam in fams and fams[fam]["match"] and re.search(fams[fam]["match"], key):
            return fam
    return "standard"


def _facts(items, kind, scope, default_source):
    """Class or project facts as {kind, text, source, scope}; plain strings get the default source."""
    out = []
    for item in items or []:
        if isinstance(item, str):
            item = {"text": item}
        out.append(dict(kind=item.get("kind", kind), text=item["text"], source=item.get("source") or default_source, scope=scope))
    return out


def _source_words(text, sources):
    """'layers + evidence_ft（…）' -> the sources spelled out, joined with '；'. Unknown words stay as they are."""
    out = []
    for part in str(text).split(" + "):
        part = part.strip()
        for key, words in sources.items():
            if part == key or part.startswith(key + "（") or part.startswith(key + " "):
                part = words + part[len(key):]
                break
        out.append(part)
    return "；".join(out)


def _class_action(entry, name, slots):
    """(action entry, how it was found, a sentence when a same-named action has other frames). Name first, then the frames
    of the project's group (a project may call 叉腰待机 叉腰站). A same-named action on other frames is not the same action."""
    actions = (entry or {}).get("actions", {})
    span = [slots[0] + 1, slots[-1] + 1] if slots else None
    hit = actions.get(name)
    if hit is not None:
        if span and hit.get("frames") and list(hit["frames"]) != span:
            return {}, None, (f"职业规则里的“{name}”是第 {hit['frames'][0]}–{hit['frames'][1]} 帧，本工程这一组是第 {span[0]}–{span[1]} 帧，"
                              "分段不同，不套用职业帧号，只用通用规则。")
        return hit, "name", None
    if span:
        for other, act in actions.items():
            if act.get("frames") and list(act["frames"]) == span:
                return act, f"frames ({other})", None
    return {}, None, None


def rules_for(name, data=None, rules=None, slots=None):
    """Everything the tools know about one action of this project: family, loop, checks, prompt lines, review words, the
    class's known facts and guesses with their sources, and where each came from. slots: the project's frames of this group
    (file numbers from 0), when known, so a class action is matched by its frames and never applied to other frames. Never
    invents a class fact: a class without its own entry, or a project whose frame count differs from the class entry, gets
    the family rules only and says so."""
    rules = rules or load_rules()
    data = data or {}
    slots = sorted(slots) if slots else None
    role = role_of(data)
    entry = rules["classes"].get(role or "")
    applies = bool(entry) and (not data.get("frames") or entry.get("frames") == data.get("frames"))
    action, matched, mismatch = _class_action(entry, name, slots) if applies else ({}, None, None)
    project = (data.get("motion_rules") or {}).get(name, {})
    family = project.get("family") or action.get("family") or family_of(name, rules)
    fam = rules["families"][family]
    loop = project.get("loop", action.get("loop", fam["loop"]))
    source = "project" if project else "class" if action else "family"
    prompt = list(fam["prompt"])
    for layer in (action, project):
        if layer.get("prompt_replace") and layer.get("prompt"):
            prompt = []
        prompt += list(layer.get("prompt", []))
    gap = None
    if not entry:
        gap = "这个职业还没有手写的动作指南，只用通用动作规则和本机原版测量。"
    elif not applies:
        gap = f"职业指南按 {entry.get('frames')} 帧的骨架写的，本工程 {data.get('frames')} 帧，职业帧号不适用，只用通用规则。"
    elif mismatch:
        gap = mismatch
    facts = []
    word = lambda s: _source_words(s, rules.get("sources", {}))  # noqa: E731
    if applies:
        facts += [dict(f, source=word(f["source"])) for f in _facts(entry.get("notes"), "known", "class", "职业规则")]
        facts += [dict(f, source=word(f["source"])) for f in _facts(action.get("known"), "known", "action", "职业规则")]
        facts += [dict(f, source=word(f["source"])) for f in _facts(action.get("inferred"), "inferred", "action", "职业规则")]
    facts += _facts(project.get("known"), "known", "project", "project")
    facts += _facts(project.get("inferred"), "inferred", "project", "project")
    return dict(name=name, family=family, family_label=fam["label"], loop=bool(loop),
                loop_source="project" if "loop" in project else "class" if "loop" in action else "family (推断)",
                checks=list(fam["checks"]), prompt=prompt, review=fam["review"],
                known=[f["text"] for f in facts if f["kind"] == "known"],
                inferred=[f["text"] for f in facts if f["kind"] == "inferred"], facts=facts,
                tracks=dict(action.get("tracks") or {}), notes=list(project.get("notes", [])),
                class_label=(entry or {}).get("label"), guide=(entry or {}).get("guide") if applies else None,
                fallback_guide=rules.get("generic_guide"), class_frames=(action or {}).get("frames"), matched=matched,
                source=source, gap=gap, version=rules["version"], thresholds=rules["thresholds"])
