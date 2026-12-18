"""Class motion database: every class skeleton on this machine, measured read-only from the game client.

    dnfmodel classdb                       the classes found, and whether their data is cached and still current
    dnfmodel classdb --class 女格斗家        one class: action groups, timing, layers and each action's motion in words
    dnfmodel classdb --project <id>        the class of a project, with the project's own action groups
    dnfmodel classdb --all                 every class (the support matrix)
    add --json for the data, --refresh to measure again, --frames to include every frame's tracks in --json

The analysis lives in kit/class_survey.py; results are cached in <workspace>/kb/classes/ per skeleton, client files and
action-group version, so a second character of the same class reuses them. Class facts only: a character's own points,
reviews and decisions stay in its project (design/<id>/motion/). Nothing here writes to the game folder.
"""
from __future__ import annotations

import json
import sys
import time

from .common import UserError, emit, env, now, patch_data, read_json

LEVELS = {
    "verified": "已完整分析和验证",
    "auto": "已自动提取待验证",
    "basic": "只有基础动作支持",
    "unavailable": "因资源或解码问题暂不可用",
}


def _kit():
    for p in (str(env.KIT_SCRIPTS), str(env.HERE)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from kit import class_survey
    return class_survey


def _game():
    """The client folder, or None with the reason."""
    try:
        from dnf_paths import require_game
        return require_game(), None
    except Exception as exc:  # noqa: BLE001 - GamePathError and friends: no client is a normal state here
        return None, str(exc)


def _checks():
    path = env.KIT / "assets" / "class_checks.json"
    return json.loads(path.read_text("utf-8")) if path.is_file() else {}


def verify(profile, checks=None):
    """Compare the measured tracks with the checked values shipped for this class (assets/class_checks.json): face and upper
    coat centres, shoe bottom, per screen side when two shoe pieces are found. None when nothing is shipped for the class."""
    checks = checks if checks is not None else _checks()
    entry = checks.get(profile["class_info"]["id"])
    if not entry or entry.get("frames") != profile["class_info"]["frames"]:
        return None
    diffs, compared = [], 0
    for row in entry["rows"]:
        m = profile["frames"].get(str(row["slot"]))
        if not m:
            diffs.append(dict(slot=row["slot"], what="missing"))
            continue
        for key, want in (("face", row.get("face")), ("torso", row.get("torso")), ("shoe_bottom", row.get("shoe_bottom"))):
            if want is None:
                continue
            compared += 1
            if m.get(key) != want:
                diffs.append(dict(slot=row["slot"], frame=row["slot"] + 1, what=key, expected=want, measured=m.get(key)))
        sides = row.get("sides")
        if sides and len(m.get("feet") or []) == 2:
            compared += 1
            got = [f["bottom"] for f in m["feet"]]
            if got != sides:
                diffs.append(dict(slot=row["slot"], frame=row["slot"] + 1, what="sides", expected=sides, measured=got))
    return dict(source=entry.get("source"), compared=compared, differences=len(diffs), diffs=diffs[:20])


def level(profile, check):
    clips = profile["clips"]
    if clips["unnamed"] == 0 and check and check["differences"] == 0 and check["compared"]:
        return "verified"
    if clips["unnamed"] == 0:
        return "auto"
    return "basic"


def matrix_row(profile, seconds=None, check=None):
    ci = profile["class_info"]
    t = profile["timing"]
    lvl = level(profile, check)
    vis = profile.get("visibility", {})
    return dict(
        id=ci["id"], name=ci["name"], prefix=ci["prefix"], frames=ci["frames"], aliases=ci["aliases"], level=lvl,
        level_label=LEVELS[lvl], groups=profile["clips"]["groups"], named=profile["clips"]["named"],
        unnamed=profile["clips"]["unnamed"], clips_source=profile["clips"]["info"]["source"],
        timing=t["source"], timing_animations=len(t.get("animations") or []),
        timing_valid=sum(a["valid"] for a in t.get("animations") or []),
        weapons=[k["kind"] for k in profile["equipment"]["kinds"]], default_weapon=profile["equipment"]["default"]["kind"],
        layers=len(profile["layers"]["order"]), order_source=profile["layers"]["order_source"],
        repeated_frames=sum(len(v) - 1 for v in profile.get("repeated_frames", [])),
        visible=dict(head=vis.get("head"), torso=vis.get("torso"), hip=vis.get("hip"), feet=vis.get("feet"),
                     weapon=vis.get("weapon"), grips=vis.get("grips"), hands=vis.get("hands")),
        check=None if not check else dict(source=check["source"], compared=check["compared"], differences=check["differences"]),
        seconds=seconds if seconds is not None else profile.get("seconds"), cache=(profile.get("cache") or {}).get("state"))


def _strip(profile, frames=False):
    out = dict(profile)
    if not frames:
        out.pop("frames", None)
        out["groups"] = [{k: v for k, v in g.items() if k != "similarity"} | dict(similarity={k: v for k, v in g["similarity"].items()
                                                                                              if k != "steps"})
                         for g in profile["groups"]]
    return out


def _rows(game):
    from character_catalog import list_characters
    errors = []
    rows = list_characters(game, errors=errors)
    return rows, errors


def _resolve(name, game):
    from character_catalog import resolve_character
    try:
        return resolve_character(name, game)
    except ValueError as exc:
        raise UserError(str(exc)) from None


def _cached_only(reason, as_json):
    """No client: show what was measured before, never as current."""
    folder = env.WORK / "kb" / "classes"
    found = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            data = json.loads(path.read_text("utf-8"))
            ci = data["class_info"]
            found.append(dict(id=ci["id"], name=ci["name"], frames=ci["frames"], path=str(path), state="unconfirmed"))
        except (ValueError, KeyError):
            continue
    text = ("没有找到游戏客户端，职业动作资料要从本机客户端只读测量。" + reason + "\n"
            "请玩家把 DNF 游戏目录（WeGame 里地下城与勇士的安装位置）发过来，再用 dnfmodel game --set <路径> 保存。")
    if found:
        text += "\n以前测过的职业（客户端是否更新过无法确认，只能参考）：" + "、".join(f"{f['name']}（{f['frames']} 帧）" for f in found)
    emit(dict(ok=False, reason="no_client", detail=reason, cached=found), as_json, text)
    return 2


def survey_one(row, game, clips=None, refresh=False, log=None):
    cs = _kit()
    t0 = time.time()
    profile = cs.survey(row, game, env.WORK, clips=clips, refresh=refresh, log=log)
    seconds = round(time.time() - t0, 1)
    check = verify(profile)
    return profile, check, seconds


def cmd_classdb(a):
    game, why = _game()
    if game is None:
        return _cached_only(why, a.json)
    log = (lambda m: print(m, file=sys.stderr)) if not a.json else None
    if a.project:
        from .common import resolve_project
        prow = resolve_project(a.project)
        design = prow.get("current") or prow["designs"][0]
        data = patch_data(design)
        if not data:
            raise UserError(f"工程 {prow['id']} 还没有建立职业工程（dnfmodel new）。")
        clips = (read_json(env.DESIGN / design / "clips.json", {}) or {}).get("clips")
        sys.path.insert(0, str(env.KIT_SCRIPTS))
        from kit.motion import role_of
        row = _resolve(role_of(data), game)
        if row["frames"] != data.get("frames"):
            raise UserError(f"工程是 {data.get('frames')} 帧，本机 {row['name']} 是 {row['frames']} 帧：客户端换过骨架，先核对工程。")
        profile, check, seconds = survey_one(row, game, clips=clips, refresh=a.refresh, log=log)
        return _show(profile, check, seconds, a)
    if a.cls:
        row = _resolve(a.cls, game)
        profile, check, seconds = survey_one(row, game, refresh=a.refresh, log=log)
        return _show(profile, check, seconds, a)
    rows, errors = _rows(game)
    if a.all:
        matrix = []
        for row in rows:
            try:
                profile, check, seconds = survey_one(row, game, refresh=a.refresh, log=log)
                matrix.append(matrix_row(profile, seconds, check))
            except Exception as exc:  # noqa: BLE001 - one unreadable class must not hide the others
                matrix.append(dict(id=row["id"], name=row["name"], frames=row["frames"], level="unavailable",
                                   level_label=LEVELS["unavailable"], error=f"{type(exc).__name__}: {exc}"))
        for e in errors:
            matrix.append(dict(id=None, name=e, level="unavailable", level_label=LEVELS["unavailable"], error=e))
        text = "\n".join(f"{m['name']}（{m.get('id')}，{m.get('frames')} 帧）：{m['level_label']}"
                         + (f"，{m['named']}/{m['groups']} 组已命名，时序 {m['timing']}，{m['seconds']} 秒（{m['cache']}）" if "groups" in m else f"：{m.get('error')}")
                         for m in matrix)
        emit(dict(ok=True, t=now(), game=str(game), classes=matrix), a.json, text)
        return 0
    cs = _kit()
    listing = []
    for row in rows:
        skel = cs.skeleton(row, game)
        preset = cs._preset(skel.id, skel.short, skel.frames)
        version = cs.class_version(skel)
        _, state = cs.read_cache(cs.cache_path(env.WORK, skel, version), cs.fingerprint(skel, game, version))
        listing.append(dict(id=row["id"], name=row["name"], frames=row["frames"], prefix=row["prefix"], cache=state,
                            clips="preset" if preset.get("clips") else "auto"))
    words = dict(hit="已测，当前有效", stale="已测，但客户端或分段变了，要重测", missing="还没测", broken="缓存损坏，要重测")
    text = "\n".join(f"{r['name']}（{r['id']}，{r['frames']} 帧）：{words[r['cache']]}" + ("" if r["clips"] == "preset" else "，动作分段多为待辨认")
                     for r in listing) + "\n用 dnfmodel classdb --class <职业> 查看或测量一个职业，--all 全部。"
    emit(dict(ok=True, classes=listing, errors=errors), a.json, text)
    return 0


def _show(profile, check, seconds, a):
    cs = _kit()
    row = matrix_row(profile, seconds, check)
    if a.json:
        out = _strip(profile, a.frames)
        out.update(ok=True, matrix=row, check=check)
        emit(out, True)
        return 0
    text = cs.summary_text(profile)
    text = (f"支持程度：{row['level_label']}" + (f"（与验收证据对照 {check['compared']} 项，差异 {check['differences']}）" if check else "")
            + f"；{'读取缓存' if row['cache'] == 'hit' else '本次测量'} {seconds} 秒\n" + text)
    emit(None, False, text)
    return 0


def register(add):
    sp = add("classdb", cmd_classdb, "职业动作资料：本机每个职业的动作分组、时序、图层和原版动作规律（只读客户端）")
    sp.add_argument("--class", dest="cls", help="职业名、别名或 ID，例如 女格斗家、女鬼剑、gunner_at")
    sp.add_argument("--project", help="按这个工程的职业和它自己的动作分组")
    sp.add_argument("--all", action="store_true", help="测量本机全部职业（支持矩阵）")
    sp.add_argument("--refresh", action="store_true", help="不用缓存，重新测量")
    sp.add_argument("--frames", action="store_true", help="--json 时附上每一帧的测量")
    return sp
