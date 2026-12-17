"""Production cost: fewer generated images, less time, less context and fewer player steps for the next character of a class.

    dnfmodel efficiency dupes [<project>] [--class 女格斗家]   repeated / near / locally changed frames of the original, as
                                                              suggestions for a shared drawing base (never skips a pose)
    dnfmodel efficiency estimate [<project>] [--class ...]   sheets and image generations per phase, next to `dnfmodel estimate`
    dnfmodel efficiency todo <project>                        what really still has to be generated (read only)
    dnfmodel efficiency store-audit [<project>] [--zip X]     big files stored more than once, and what a content store would save
    dnfmodel efficiency store-put <file> | store-get <sha> <dest> | store-verify
                                                              the content-addressed store <workspace>/store/sha256/

Nothing here draws, decides that a pose need not be drawn, deletes a user file or writes to the game folder. `dupes` and
`estimate` cache their measurements in <workspace>/kb/efficiency/; `todo` and `store-audit` only read. Thresholds marked
TRIAL are suggestions, never gates.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
import zipfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

from .common import UserError, emit, env, now, out_dir, patch_data, read_json, resolve_project, sha256

VERSION = 1
IOU_CANDIDATE = 0.70    # TRIAL: two silhouettes overlapping this much are compared pixel by pixel
CROSS_TOP = 4           # TRIAL: per frame, at most this many frames of other actions are compared
SHARE_KINDS = ("identical", "shifted", "near")
KIND_TEXT = {"identical": "完全相同", "shifted": "同一张图整体平移", "near": "近似（差异很小）", "local": "仅局部变化",
             "different": "明显不同"}
# Sheet capacity and repair images measured on the 赤燕 acceptance run (scratchpad chiyan_ws, 2026-12-18, one run, female
# fighter 136 frames): 13 full-set sheets of 8-12 frames (median 9) after a 12-frame pilot sheet; 16 distinct generated
# sheets for 136 frames, 2 of them small repair sheets (idlefix 4 frames, return19 1 frame). Used only when the workspace has
# no sheet records of its own.
CHIYAN = dict(source="赤燕验收记录（2026-12-18，女格斗家 136 帧，一次运行）", per_sheet=[8, 12], median=9, sheets=16,
              main_sheets=14, repair_sheets=2, frames=136, reimports=6)
DEFAULT_CAP = (8, 12)
STORE_MIN = 256 * 1024  # store-audit default: files from 256 KB


def _kit():
    for p in (str(env.KIT_SCRIPTS), str(env.HERE)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from kit import class_survey
    return class_survey


def _design_of(pid):
    row = resolve_project(pid)
    design = row.get("current") or (row.get("designs") or [None])[0]
    if not design or not (env.DESIGN / design).is_dir():
        raise UserError(f"工程 {row['id']} 还没有设计文件夹。")
    return row, design, patch_data(design) or {}


def _game():
    try:
        from dnf_paths import require_game
        return require_game()
    except Exception:  # noqa: BLE001 - no client is a normal state here
        return None


def _frames_text(frames):
    nums = sorted(set(int(n) for n in frames))
    parts, start = [], None
    for k, n in enumerate(nums):
        if start is None:
            start = n
        if k + 1 == len(nums) or nums[k + 1] != n + 1:
            parts.append(f"{start}–{n}" if n > start else f"{n}")
            start = None
    return "、".join(parts)


# ================================================================ 1. repeated frames of the original


def load_folder(folder):
    """{slot: RGBA array} of 0000.png ... in a folder (a project's reference composites)."""
    import numpy as np
    from PIL import Image
    out = {}
    for p in sorted(Path(folder).glob("[0-9][0-9][0-9][0-9].png")):
        with Image.open(p) as im:
            out[int(p.stem)] = np.asarray(im.convert("RGBA"))
    return out


def analyse(images, groups=None, weapons=None, log=None):
    """Compare frames of one skeleton. images {slot: RGBA array, same size}; groups {action: [slots]}; weapons {slot: RGBA}
    (optional, the default weapon layer) to tell whether shared frames also hold the weapon the same way.

    Every pair of the same action whose silhouettes overlap at least IOU_CANDIDATE, and the CROSS_TOP closest frames of other
    actions, are compared with class_survey.pair_stats (identical / shifted / near / local / different, with IoU, changed
    share, changed box). Returns pairs, clusters of frames that could share one drawing, and local-change bases."""
    import numpy as np
    cs = _kit()
    t0 = time.time()
    slots = sorted(images)
    groups = groups or {"全部": slots}
    action = {}
    for name, members in groups.items():
        for s in members:
            action.setdefault(s, name)
    n = len(slots)
    if not n:
        return dict(frames=0, pairs=[], clusters=[], local=[], summary={}, seconds=0.0)
    shas = {s: hashlib.sha1(images[s].tobytes()).hexdigest()[:16] for s in slots}
    masks = np.stack([images[s][..., 3] > 0 for s in slots])
    any_px = masks.any(0)
    ys, xs = np.nonzero(any_px)
    if len(ys):
        masks = masks[:, ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    m = masks.reshape(n, -1).astype(np.float32)
    inter = m @ m.T
    area = np.diag(inter)
    union = area[:, None] + area[None, :] - inter
    iou = np.where(union > 0, inter / np.maximum(union, 1), 1.0)
    index = {s: k for k, s in enumerate(slots)}
    todo = set()
    for members in groups.values():
        ms = [s for s in members if s in index]
        for a in range(len(ms)):
            for b in range(a + 1, len(ms)):
                i, j = index[ms[a]], index[ms[b]]
                if iou[i, j] >= IOU_CANDIDATE or shas[ms[a]] == shas[ms[b]]:
                    todo.add((min(ms[a], ms[b]), max(ms[a], ms[b])))
    for i, s in enumerate(slots):
        order = np.argsort(-iou[i])
        picked = 0
        for j in order:
            t = slots[int(j)]
            if t == s or action.get(t) == action.get(s):
                continue
            if iou[i, j] < IOU_CANDIDATE and shas[s] != shas[t]:
                break
            todo.add((min(s, t), max(s, t)))
            picked += 1
            if picked >= CROSS_TOP:
                break
    for a in range(n):  # identical frames anywhere, even outside the top few
        for b in range(a + 1, n):
            if shas[slots[a]] == shas[slots[b]]:
                todo.add((slots[a], slots[b]))
    pairs = []
    for a, b in sorted(todo):
        st = cs.pair_stats(images[a], images[b])
        if st["kind"] == "different":
            continue
        row = dict(a=a + 1, b=b + 1, kind=st["kind"], iou=st["iou"], changed_ratio=st["changed_ratio"],
                   box_ratio=st["box_ratio"], changed_box=st["changed_box"], same_action=action.get(a) == action.get(b),
                   actions=[action.get(a), action.get(b)])
        if st.get("shift"):
            row.update(shift=st["shift"], shifted_ratio=st["shifted_ratio"])
        if weapons is not None and a in weapons and b in weapons:
            wa, wb = weapons[a], weapons[b]
            if not (wa[..., 3] > 0).any() and not (wb[..., 3] > 0).any():
                row["weapon"] = "none"
            else:
                row["weapon"] = "same" if np.array_equal(wa, wb) else cs.pair_stats(wa, wb)["kind"]
        pairs.append(row)
    # Clusters of frames that could share one drawing (identical, shifted or near), by union-find.
    parent = {s + 1: s + 1 for s in slots}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p in pairs:
        if p["kind"] in SHARE_KINDS:
            ra, rb = find(p["a"]), find(p["b"])
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    members = defaultdict(list)
    for f in parent:
        members[find(f)].append(f)
    clusters = []
    for root, frames in sorted(members.items()):
        if len(frames) < 2:
            continue
        inside = [p for p in pairs if p["a"] in frames and p["b"] in frames and p["kind"] in SHARE_KINDS]
        kinds = Counter(p["kind"] for p in inside)
        worst = max((p["changed_ratio"] if p["kind"] != "shifted" else p.get("shifted_ratio", 0.0)) for p in inside)
        weapon = sorted({p.get("weapon") for p in inside if p.get("weapon")})
        kind = "identical" if set(kinds) == {"identical"} else "shifted" if "shifted" in kinds and "near" not in kinds else "near"
        clusters.append(dict(base=min(frames), frames=sorted(frames), frames_text=_frames_text(frames), kind=kind,
                             kind_text=KIND_TEXT[kind], actions=sorted({action.get(f - 1) for f in frames}, key=str),
                             pairs=inside, worst_changed_ratio=round(worst, 4), weapon=weapon or None,
                             advice=_share_advice(kind, weapon)))
    # Local changes: per frame, the closest earlier-or-other frame it differs from only locally (not already shared).
    shared = {f for c in clusters for f in c["frames"]}
    best = {}
    for p in pairs:
        if p["kind"] != "local":
            continue
        for f, other in ((p["b"], p["a"]), (p["a"], p["b"])):
            if f in shared and (find(f) != f or find(f) == find(other)):
                continue  # f already reuses its cluster's base drawing, or both are the same drawing
            if f not in best or p["changed_ratio"] < best[f]["changed_ratio"]:
                best[f] = dict(p, frame=f, base=other)
    local = []
    used = set()
    for f, p in sorted(best.items(), key=lambda kv: kv[1]["changed_ratio"]):
        if (p["base"], f) in used or (f, p["base"]) in used:
            continue
        used.add((f, p["base"]))
        local.append(dict(frame=f, base=p["base"], changed_ratio=p["changed_ratio"], box_ratio=p["box_ratio"],
                          changed_box=p["changed_box"], iou=p["iou"], actions=p["actions"], weapon=p.get("weapon"),
                          advice=f"第 {f} 帧和第 {p['base']} 帧只在局部不同（变化像素占人物 {p['changed_ratio']:.1%}，变化区域占人物外框 "
                                 f"{p['box_ratio']:.0%}）：可以先画第 {p['base']} 帧，再以它为底只改变化区域；变化区域外要和它一致。"))
    identical = defaultdict(list)
    for s in slots:
        identical[shas[s]].append(s + 1)
    identical_sets = sorted((v for v in identical.values() if len(v) > 1), key=lambda v: v[0])
    share_frames = sum(len(c["frames"]) - 1 for c in clusters)
    summary = dict(frames=n, compared_pairs=len(todo), identical_sets=len(identical_sets),
                   identical_extra=sum(len(v) - 1 for v in identical_sets), share_clusters=len(clusters),
                   share_frames=share_frames, local_frames=len(local),
                   cross_action_pairs=sum(1 for p in pairs if not p["same_action"]),
                   kinds=dict(Counter(p["kind"] for p in pairs)))
    return dict(frames=n, pairs=pairs, clusters=clusters, local=local, identical=identical_sets, summary=summary,
                thresholds=dict(iou_candidate=IOU_CANDIDATE, cross_top=CROSS_TOP, near=cs.NEAR_CHANGED, local=cs.LOCAL_CHANGED,
                                local_box=cs.LOCAL_BOX, pixel=cs.PIXEL_DIFF, shift_px=cs.SHIFT, trial=True),
                seconds=round(time.time() - t0, 1))


def _share_advice(kind, weapon):
    text = {"identical": "原版这几帧像素完全相同：新画稿可以先画基准帧，其余帧沿用后逐帧在工作台对照核对。",
            "shifted": "原版是同一张图整体平移几个像素：可以共用一张画稿，按原版位置放好，再核对脚底和握点。",
            "near": "原版差异很小：可以同一张画稿为底，逐帧对照差异后微调。"}[kind]
    if weapon and any(w not in ("same", "none") for w in weapon):
        text += "注意：这几帧的武器位置不同，手的姿势可能要分别画。"
    return text + "这只是省工建议：每一帧仍按原版核对，不会自动跳过。"


def _cache_file(key):
    return env.KB / "efficiency" / f"dupes_{key}.json"


def _cached(key, fp, refresh, compute):
    path = _cache_file(key)
    if not refresh and path.is_file():
        try:
            data = json.loads(path.read_text("utf-8"))
            if data.get("fingerprint") == fp and data.get("version") == VERSION:
                data["cache"] = "hit"
                return data
        except ValueError:
            pass
    data = compute()
    data.update(fingerprint=fp, version=VERSION, t=now())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    tmp.replace(path)
    data["cache"] = "computed"
    return data


def _folder_fp(folder):
    files = sorted(Path(folder).glob("[0-9][0-9][0-9][0-9].png"))
    return hashlib.sha1(json.dumps([(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in files]).encode()).hexdigest()[:16]


def dupes_project(pid, refresh=False, log=None):
    """Repeated frames of a project's original reference composites, grouped by its own clips.json."""
    from . import plan as plans
    row, design, data = _design_of(pid)
    folder = env.MATERIALS / (data.get("materials") or f"{design}_source") / "reference_composite" / "frames"
    if not folder.is_dir():
        raise UserError(f"没有找到原版参考帧（{env.rel(folder)}）：先用 patch {design} composites 从客户端导出。")
    groups = plans.clips(design)
    fp = hashlib.sha1(json.dumps([_folder_fp(folder), groups], ensure_ascii=False).encode()).hexdigest()[:16]

    def compute():
        images = load_folder(folder)
        weapons = _client_weapons(data, sorted(images))
        r = analyse(images, groups or None, weapons=weapons, log=log)
        r.update(source=dict(kind="project", folder=env.rel(folder), weapon="client" if weapons else "缺数据（没有客户端，未比较武器）"))
        return r

    r = _cached(f"project_{design}", fp, refresh, compute)
    r.update(project=row["id"], design=design)
    return r


def _client_weapons(data, slots):
    """{slot: default weapon layers as one RGBA} from the client, or None (no client / unknown class)."""
    game = _game()
    if not game or not data.get("class"):
        return None
    try:
        import numpy as np
        from PIL import Image
        cs = _kit()
        sys.path.insert(0, str(env.KIT_SCRIPTS))
        from kit.motion import role_of
        from character_catalog import resolve_character
        row = resolve_character(role_of(data), game)
        if row["frames"] != data.get("frames"):
            return None
        skel = cs.skeleton(row, game)
        src = cs.Layers(skel, game)
        out = {}
        for s in slots:
            world = Image.new("RGBA", (cs.CANVAS, cs.CANVAS))
            for layer in skel.weapon["layers"]:
                world.alpha_composite(src.weapon_world(s, layer))
            out[s] = np.asarray(world)
        return out
    except Exception:  # noqa: BLE001 - the weapon comparison is optional; say "缺数据" instead of failing
        return None


def dupes_class(name, refresh=False, log=None):
    """Repeated frames of one class skeleton read from the client (read only), grouped by the class's action groups."""
    import numpy as np
    from PIL import Image
    game = _game()
    if not game:
        raise UserError("没有找到游戏客户端：职业原版要从本机客户端只读读取。先用 dnfmodel game --set <路径> 保存游戏目录，"
                        "或者对已有工程用 dnfmodel efficiency dupes <工程>。")
    cs = _kit()
    from character_catalog import resolve_character
    try:
        row = resolve_character(name, game)
    except ValueError as exc:
        raise UserError(str(exc)) from None
    skel = cs.skeleton(row, game)
    version = cs.class_version(skel)
    fp = cs.fingerprint(skel, game, version)

    def compute():
        src = cs.Layers(skel, game)
        clip_list, info = cs.class_clips(skel, src)
        groups = cs.groups_of(clip_list)
        images, weapons = {}, {}
        for s in range(skel.frames):
            images[s] = np.asarray(src.composite(s))
            world = Image.new("RGBA", (cs.CANVAS, cs.CANVAS))
            for layer in skel.weapon["layers"]:
                world.alpha_composite(src.weapon_world(s, layer))
            weapons[s] = np.asarray(world)
        r = analyse(images, groups, weapons=weapons, log=log)
        r.update(source=dict(kind="client", skeleton=skel.key, clips=info.get("source"), weapon=skel.weapon["kind"]))
        return r

    r = _cached(f"class_{skel.key}", fp, refresh, compute)
    r.update(class_info=dict(id=row["id"], name=row["name"], frames=row["frames"]))
    return r


def dupes_text(r):
    s = r["summary"]
    who = (r.get("class_info") or {}).get("name") or r.get("project")
    lines = [f"{who}：原版 {s['frames']} 帧，比较了 {s['compared_pairs']} 对（轮廓重合度达到 {r['thresholds']['iou_candidate']:.0%} 的才逐像素比）。",
             f"- 完全相同：{s['identical_sets']} 组，多出 {s['identical_extra']} 帧",
             f"- 可共用一张画稿的候选：{s['share_clusters']} 组，涉及 {s['share_frames']} 帧可以沿用基准帧（完全相同、整体平移或差异很小）",
             f"- 只有局部变化、可以某帧为底局部改画：{s['local_frames']} 帧",
             "这些只是省工建议，每帧仍按原版核对；不会自动跳过任何要画的姿势。比较用的是不带武器的人物合成图。"]
    for c in r["clusters"][:12]:
        lines.append(f"  · 第 {c['frames_text']} 帧（{'、'.join(str(a) for a in c['actions'])}）：{c['kind_text']}，最大差异 "
                     f"{c['worst_changed_ratio']:.1%}" + (f"，武器 {'/'.join(c['weapon'])}" if c.get("weapon") else ""))
    for p in r["local"][:8]:
        lines.append(f"  · 第 {p['frame']} 帧以第 {p['base']} 帧为底：变化 {p['changed_ratio']:.1%}，区域 {p['box_ratio']:.0%}")
    return "\n".join(lines)


# ================================================================ 2. sheets and image generations


def calibration():
    """Frames per sheet and repair sheets measured from this workspace's sheet records, else the 赤燕 acceptance numbers."""
    per, images, reimports, repair = [], 0, 0, 0
    for batch in sorted(env.DESIGN.glob("*/sheets/*/batch.json")):
        try:
            b = read_json(batch)
        except (OSError, ValueError, UserError):
            continue
        folder = batch.parent
        place = read_json(folder / "placement.json", {"imports": []}) if (folder / "placement.json").is_file() else {"imports": []}
        sources = sorted((folder / "sources").glob("*")) if (folder / "sources").is_dir() else []
        unique = {sha256(p) for p in sources}
        if not place.get("imports"):
            continue
        n = len(b.get("slots") or [])
        images += len(unique)
        reimports += max(0, len(sources) - len(unique))
        if n <= 4 and not b.get("pilot"):
            repair += len(unique)
        else:
            per.append(n)
    if len(per) < 3:
        return dict(CHIYAN, measured=False)
    per.sort()
    return dict(source=f"本工作区的动作表记录（{len(per)} 张主表）", per_sheet=[per[0], per[-1]], median=per[len(per) // 2],
                sheets=images, main_sheets=len(per), repair_sheets=repair, reimports=reimports, measured=True)


def pack(sizes, cap, keep_order=True):
    """Number of sheets for actions of these frame counts: whole actions never split unless one is bigger than a sheet.
    keep_order: actions in clip order (how batches are usually drawn); else first-fit decreasing (the fewest sheets)."""
    sheets = []
    items = list(sizes) if keep_order else sorted(sizes, reverse=True)
    for n in items:
        if n > cap:
            full, rest = divmod(n, cap)
            sheets += [cap] * full
            n = rest
            if not n:
                continue
        if keep_order:
            if sheets and sheets[-1] + n <= cap:
                sheets[-1] += n
            else:
                sheets.append(n)
        else:
            for k, used in enumerate(sheets):
                if used + n <= cap:
                    sheets[k] += n
                    break
            else:
                sheets.append(n)
    return len(sheets)


def _phases_project(design, data):
    """(groups {action: slots}, {phase: [actions]}, pilot slots) the way stage.py splits them."""
    from . import plan as plans
    from . import stage
    groups, _, _, families = stage._context(design, data)
    pilot = plans.pilot(design, data)
    p1a, p1b, p2, gaps = stage._phase_groups(design, data, groups, families, pilot)
    return groups, dict(phase1a=p1a, phase1b=p1b, phase2=p2), pilot["slots"], gaps


def _phases_class(name):
    """The same split for a class without a project: the class's own action groups (client) and the shared motion rules."""
    from . import plan as plans
    game = _game()
    if not game:
        raise UserError("没有找到游戏客户端，按职业估算要读本机的动作分组。先保存游戏路径，或对已有工程估算。")
    cs = _kit()
    from character_catalog import resolve_character
    from kit import motion as kmotion
    try:
        row = resolve_character(name, game)
    except ValueError as exc:
        raise UserError(str(exc)) from None
    skel = cs.skeleton(row, game)
    version = cs.class_version(skel)
    cached, state = cs.read_cache(cs.cache_path(env.WORK, skel, version), cs.fingerprint(skel, game, version))
    if state == "hit":
        clip_list = cached["clips"]["list"]
    else:
        clip_list, _ = cs.class_clips(skel, cs.Layers(skel, game))
    groups = cs.groups_of(clip_list)
    data = {"class": skel.cls, "equipment": skel.equipment, "frames": skel.frames}
    rules = kmotion.load_rules()
    fam = {a: kmotion.rules_for(a, data, rules)["family"] for a in groups}
    idle = [a for a in groups if plans.IDLE.search(a) and not plans.NOT_IDLE.search(a)]
    run = [a for a in groups if plans.RUN.search(a)]
    p1a = ([idle[0]] if idle else []) + ([run[0]] if run else [])
    rest = [a for a in groups if a not in p1a]
    p1b = [a for a in rest if fam[a] in ("battle_idle", "walk", "jump", "idle", "run")]
    p2 = [a for a in rest if a not in p1b]
    slots = sorted(s for a in p1a for s in groups[a])
    return groups, dict(phase1a=p1a, phase1b=p1b, phase2=p2), slots, [], row


def estimate(pid=None, cls=None, cap=None, dupes=None):
    """Sheets and generations per phase. cap: (low, high) frames per sheet. dupes: a dupes() result to show what sharing
    drawings could save (optional, never subtracted from the main range)."""
    from . import brief as briefs
    cal = calibration()
    lo_cap, hi_cap = cap or tuple(cal["per_sheet"]) or DEFAULT_CAP
    lo_cap, hi_cap = min(lo_cap, hi_cap), max(lo_cap, hi_cap)
    have = set()
    if pid:
        row, design, data = _design_of(pid)
        groups, phases, pilot, gaps = _phases_project(design, data)
        from . import plan as plans
        have = plans.drawn(design, data)
        who = dict(project=row["id"], design=design, target=row.get("class"), frames=data.get("frames"))
    elif cls:
        groups, phases, pilot, gaps, crow = _phases_class(cls)
        who = dict(project=None, target=crow["name"], frames=crow["frames"])
    else:
        raise UserError("要给工程名，或者 --class 职业名。")
    def cost(sizes, phase):
        sizes = [n for n in sizes if n]
        lo = pack(sizes, hi_cap, keep_order=False) if sizes else 0
        hi = pack(sizes, lo_cap, keep_order=True) if sizes else 0
        # Images: one per sheet when it works the first time; up to twice as many with redraws (the same upper bound as
        # dnfmodel estimate; the pilot gets up to three tries there and here).
        return [lo, hi], [lo, hi * (3 if phase == "phase1a" else 2)]

    out = []
    keys = ("sheets", "images", "todo_sheets", "todo_images")
    total = {k: [0, 0] for k in keys}
    total.update(frames=0, todo=0)
    for phase, label in (("phase1a", "第一阶段·小样（待机和跑步）"), ("phase1b", "第一阶段·常用动作（战斗待机、走路、跳跃等）"),
                         ("phase2", "第二阶段·其余动作")):
        actions = phases[phase]
        sizes = [len(groups[a]) for a in actions]
        todo = [len([s for s in groups[a] if s not in have]) for a in actions]
        sheets, images = cost(sizes, phase)
        todo_sheets, todo_images = cost(todo, phase)
        row = dict(phase=phase, label=label, actions=actions, frames=sum(sizes), todo=sum(todo), sheets=sheets, images=images,
                   todo_sheets=todo_sheets, todo_images=todo_images)
        out.append(row)
        for k in keys:
            total[k] = [total[k][0] + row[k][0], total[k][1] + row[k][1]]
        total["frames"] += sum(sizes)
        total["todo"] += sum(todo)
    design_images = [1, 3]  # the character sheet for the visual bible, as in dnfmodel estimate
    total["images_with_design"] = [total["images"][0] + design_images[0], total["images"][1] + design_images[1]]
    saving = None
    if dupes:
        share = dupes["summary"]["share_frames"]
        saving = dict(frames=share, local_frames=dupes["summary"]["local_frames"],
                      sheets=[share // hi_cap, share // lo_cap],
                      note="原版里完全相同、整体平移或差异很小的帧，如果新画稿沿用基准帧，最多少画这么多帧；局部变化帧仍要画，只是有底稿。"
                           "只是建议，不从上面的区间里扣除。")
    coarse = None
    if pid:
        try:
            coarse = briefs.estimate(design)
        except Exception:  # noqa: BLE001 - a legacy project without a brief: no coarse estimate to compare with
            coarse = None
    align = None
    rig_frames = ((coarse or {}).get("rig") or {}).get("frames")
    if coarse and rig_frames and who.get("frames") and rig_frames != who["frames"]:
        align = dict(comparable=False, estimate_frames=rig_frames, frames=who["frames"], overlap=None,
                     note=f"dnfmodel estimate 按职业 {rig_frames} 帧估算，工程是 {who['frames']} 帧，两者不可比。")
        coarse = None
    if coarse:
        # Compare the same scope: dnfmodel estimate counts the pilot only when chosen, the rest only with full_motion.
        mods = set(coarse.get("modules") or [])
        scope = (["phase1a"] if "pilot" in mods else []) + (["phase1b", "phase2"] if "full_motion" in mods else [])
        here = list(design_images)
        for row in out:
            if row["phase"] in scope:
                here = [here[0] + row["images"][0], here[1] + row["images"][1]]
        lo_b, hi_b = coarse["model_calls"]["images"]
        extra = sum(1 for m in mods if m in ("custom_weapon", "awakening_art", "buff", "awakening_video"))
        align = dict(comparable=True, estimate_images=[lo_b, hi_b], here=here, scope=scope, other_modules=extra,
                     overlap=here[0] <= hi_b and lo_b <= here[1],
                     note="dnfmodel estimate 按剩余帧每 6 帧一组粗估（每组 1–2 次），小样 2–6 次、设定图 1–3 次；这里按整组动作拼表、"
                          f"每张 {lo_cap}–{hi_cap} 帧细算，上限用同一规则（每张最多重画一次，小样三次）。"
                          + ("dnfmodel estimate 里还含武器、Buff、觉醒等其他模块的出图，这里不算。" if extra else ""))
    return dict(who=who, calibration=cal, cap=[lo_cap, hi_cap], phases=out, total=total, design_images=design_images,
                gaps=gaps, saving=saving, align=align,
                note="区间下限：每张表一次成功、动作按最省的方式拼表；上限：按出图顺序拼表、每张表重画一次（小样三次）。")


def estimate_text(r):
    w = r["who"]
    cal = r["calibration"]
    lines = [f"{w.get('project') or w.get('target')}：{w.get('target') or ''} {w.get('frames')} 帧，每张动作表 {r['cap'][0]}–{r['cap'][1]} 帧"
             f"（{cal['source']}）。"]
    for p in r["phases"]:
        if not p["actions"]:
            continue
        left = "" if p["todo"] == p["frames"] else (f"；还要画 {p['todo']} 帧，动作表 {p['todo_sheets'][0]}–{p['todo_sheets'][1]} 张，"
                                                     f"出图 {p['todo_images'][0]}–{p['todo_images'][1]} 次")
        lines.append(f"- {p['label']}：{len(p['actions'])} 组 {p['frames']} 帧，动作表 {p['sheets'][0]}–{p['sheets'][1]} 张，"
                     f"出图 {p['images'][0]}–{p['images'][1]} 次{left}")
    t = r["total"]
    lines.append(f"从头做：动作表 {t['sheets'][0]}–{t['sheets'][1]} 张，出图 {t['images'][0]}–{t['images'][1]} 次；加上设定图共 "
                 f"{t['images_with_design'][0]}–{t['images_with_design'][1]} 次。")
    if t["todo"] != t["frames"]:
        lines.append(f"按现在的进度还要画 {t['todo']} 帧：动作表 {t['todo_sheets'][0]}–{t['todo_sheets'][1]} 张，"
                     f"出图 {t['todo_images'][0]}–{t['todo_images'][1]} 次。")
    if r.get("align") and not r["align"]["comparable"]:
        lines.append(r["align"]["note"])
    elif r.get("align"):
        a = r["align"]
        lines.append(f"对照 dnfmodel estimate（同样范围）：那边 {a['estimate_images'][0]}–{a['estimate_images'][1]} 次，这里 "
                     f"{a['here'][0]}–{a['here'][1]} 次（{'区间有重叠，不矛盾' if a['overlap'] else '区间不重叠，要核对'}）。{a['note']}")
    if r.get("saving"):
        s = r["saving"]
        lines.append(f"原版重复帧：沿用基准帧最多少画 {s['frames']} 帧（约 {s['sheets'][0]}–{s['sheets'][1]} 张表），另有 {s['local_frames']} 帧可以局部改画。只是建议。")
    lines.append(r["note"])
    return "\n".join(lines)


# ================================================================ 3. content-addressed store


def store_root(work=None):
    return Path(work or env.WORK) / "store" / "sha256"


def store_path(digest, work=None):
    return store_root(work) / digest[:2] / digest


def put(path, work=None):
    """Store a file once by content. Returns dict(sha256, bytes, path, new). An existing object is reused (never rewritten)."""
    path = Path(path)
    if not path.is_file():
        raise UserError(f"没有这个文件：{path}")
    digest = sha256(path)
    target = store_path(digest, work)
    size = path.stat().st_size
    new = False
    if not (target.is_file() and target.stat().st_size == size):
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f"{target.name}.{os.getpid()}.{time.time_ns()}.dnfmodel-tmp")  # two writers never share one
        shutil.copyfile(path, tmp)
        if sha256(tmp) != digest:
            tmp.unlink()
            raise UserError(f"写入内容库时校验失败：{path}")
        try:
            os.replace(tmp, target)
            new = True
        except PermissionError:
            # Another process stored the same content first (Windows refuses to replace its read-only file): keep theirs.
            tmp.unlink(missing_ok=True)
            if not (target.is_file() and sha256(target) == digest):
                raise
        try:  # read-only: a stored object is never edited in place (also not through a hard link)
            os.chmod(target, 0o444)
        except OSError:
            pass
    return dict(sha256=digest, bytes=size, path=str(target), new=new)


def ref_of(path, work=None, name=None):
    """A reference a project can keep instead of a copy: {store, sha256, bytes, name}."""
    info = put(path, work)
    return dict(store="sha256", sha256=info["sha256"], bytes=info["bytes"], name=name or Path(path).name)


def get(ref, dest, work=None, link=False, mtime_ns=None):
    """Write the stored content of a reference (dict or sha256 text) to dest as an ordinary writable copy, and verify it.
    link=True makes a hard link instead (read-only, saves space; only for files nobody edits). mtime_ns: the file time to
    give the copy (a restore keeps frame file times, which the stage records compare against)."""
    digest = ref["sha256"] if isinstance(ref, dict) else str(ref)
    source = store_path(digest, work)
    if not source.is_file():
        raise UserError(f"内容库里没有 {digest[:12]}…（store/sha256 被移动或删除了？）")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".dnfmodel-tmp")
    if tmp.exists():
        tmp.unlink()
    linked = False
    if link:
        try:
            os.link(source, tmp)
            linked = True
        except OSError:
            linked = False
    if not linked:
        shutil.copyfile(source, tmp)
    if sha256(tmp) != digest:
        tmp.unlink()
        raise UserError(f"内容库里的 {digest[:12]}… 校验不对，文件可能损坏。")
    if not linked:
        os.chmod(tmp, 0o666)
        if mtime_ns:
            os.utime(tmp, ns=(int(mtime_ns), int(mtime_ns)))
    os.replace(tmp, dest)
    return dict(path=str(dest), sha256=digest, linked=linked)


def verify(work=None):
    """Re-hash every stored object. Returns dict(objects, bytes, bad=[...])."""
    root = store_root(work)
    bad, count, size = [], 0, 0
    for p in sorted(root.glob("*/*")) if root.is_dir() else []:
        if p.name.endswith(".dnfmodel-tmp"):
            continue
        count += 1
        size += p.stat().st_size
        if sha256(p) != p.name:
            bad.append(str(p))
    return dict(objects=count, bytes=size, bad=bad)


def _quick(path, size):
    """A cheap first-and-last-64KB fingerprint to rule out most same-size files before a full hash."""
    h = hashlib.sha1()
    with open(path, "rb") as f:
        h.update(f.read(65536))
        if size > 131072:
            f.seek(-65536, 2)
            h.update(f.read())
    return h.hexdigest()


def _category(rel):
    parts = rel.split("/")
    low = rel.lower()
    if parts[0] == "backups":
        if "sheets" in parts and "sources" in parts:
            return "快照里的原始动作表"
        if "sheets" in parts:
            return "快照里的动作表参考板和检查图"
        if "parts" in parts:
            return "快照里的原始大图"
        return "快照（其他文件）"
    if "sheets" in parts and "sources" in parts:
        return "工程里的原始动作表"
    if "jobs" in parts and "input" in parts:
        return "生成任务输入里的参考图副本"
    if parts[0] == "output" and "parts" in parts:
        return "工程里的原始大图（各版本各存一份）"
    if low.endswith((".npk", ".zip")):
        return "打包结果和压缩包"
    if parts[0] == "exports":
        return "导出和备份"
    if parts[0] == "store":
        return "内容库"
    return "其他文件"


def audit(roots=None, min_bytes=STORE_MIN, work=None):
    """Big files stored more than once under the workspace (design, output, backups, exports, store). Read only.
    Same size first, then a quick partial hash, then the full sha256, so a large output folder is not read entirely."""
    work = Path(work or env.WORK)
    roots = [Path(r) for r in (roots or [work / d for d in ("design", "output", "backups", "exports", "store")])]
    by_size = defaultdict(list)
    scanned, total = 0, 0
    for root in roots:
        if not root.exists():
            continue
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules", ".git")]
            for name in files:
                p = Path(folder) / name
                try:
                    size = p.stat().st_size
                except OSError:
                    continue
                if size < min_bytes or name.endswith(".dnfmodel-tmp"):
                    continue
                scanned += 1
                total += size
                by_size[size].append(p)
    groups, hashed = [], 0
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        quick = defaultdict(list)
        for p in paths:
            quick[_quick(p, size)].append(p)
        for same in quick.values():
            if len(same) < 2:
                continue
            full = defaultdict(list)
            for p in same:
                full[sha256(p)].append(p)
                hashed += 1
            for digest, ps in full.items():
                if len(ps) > 1:
                    rels = sorted((_rel(p, work) for p in ps), key=lambda r: (r.startswith("backups/"), len(r), r))
                    groups.append(dict(sha256=digest, bytes=size, copies=len(ps), wasted=size * (len(ps) - 1),
                                       categories=dict(Counter(_category(r) for r in rels)), paths=rels[:6],
                                       more=max(0, len(rels) - 6), _extra=rels[1:]))
    groups.sort(key=lambda g: -g["wasted"])
    wasted = sum(g["wasted"] for g in groups)
    by_cat = Counter()
    for g in groups:  # the first path (outside snapshots, shortest) is the one to keep; the others are the waste
        for r in g.pop("_extra"):
            by_cat[_category(r)] += g["bytes"]
    return dict(min_bytes=min_bytes, scanned=scanned, bytes=total, duplicate_groups=len(groups), wasted=wasted,
                wasted_by_category=dict(by_cat.most_common()), groups=groups[:40], fully_hashed=hashed,
                note="只统计，不删除、不移动任何文件。重复是指内容完全相同（sha256 一致）。")


def _rel(path, work):
    try:
        return Path(path).resolve().relative_to(Path(work).resolve()).as_posix()
    except ValueError:
        return str(path)


def audit_zip(path):
    """Redundancy inside a dnfmodel backup zip, from its member list and file table only (nothing is extracted)."""
    path = Path(path)
    with zipfile.ZipFile(path) as z:
        try:
            meta = json.loads(z.read("dnfmodel-project.json"))
        except KeyError:
            raise UserError("这不是 dnfmodel 备份（缺 dnfmodel-project.json）。") from None
        infos = {i.filename: i for i in z.infolist()}
    files = meta.get("files") or []
    raw = sum(f["bytes"] for f in files)
    seen, unique_raw, unique_zip = {}, 0, 0
    snaps = defaultdict(lambda: dict(files=0, bytes=0, new_bytes=0))
    cats = Counter()
    order = sorted(files, key=lambda f: (not f["path"].startswith("backups/"), f["path"]))  # oldest snapshots first
    for f in order:
        info = infos.get(f["path"])
        first = f["sha256"] not in seen
        if first:
            seen[f["sha256"]] = f["bytes"]
            unique_raw += f["bytes"]
            unique_zip += info.compress_size if info else f["bytes"]
        else:
            cats[_category(f["path"])] += f["bytes"]
        parts = f["path"].split("/")
        if parts[0] == "backups" and len(parts) > 3:
            s = snaps[parts[2]]
            s["files"] += 1
            s["bytes"] += f["bytes"]
            s["new_bytes"] += f["bytes"] if first else 0
    zipped = sum(i.compress_size for i in infos.values())
    live = [f for f in files if not f["path"].startswith("backups/")]
    return dict(path=str(path), zip_bytes=path.stat().st_size, kind=meta.get("kind"), snapshots=meta.get("snapshots"),
                files=len(files), raw_bytes=raw, unique_files=len(seen), unique_bytes=unique_raw,
                redundancy=round(1 - unique_raw / raw, 4) if raw else 0.0, zipped_bytes=zipped,
                zipped_if_deduplicated=unique_zip, live_files=len(live), live_bytes=sum(f["bytes"] for f in live),
                duplicate_bytes_by_category=dict(cats.most_common()),
                per_snapshot=[dict(name=k, **v) for k, v in sorted(snaps.items())],
                note="按备份里的文件表（sha256）统计，没有解压。去重后体积是每种内容只留第一份时的压缩大小。")


def _mb(n):
    return f"{n / 1e6:.1f} MB"


def audit_text(r):
    if "zip_bytes" in r:
        lines = [f"备份 {Path(r['path']).name}：{_mb(r['zip_bytes'])}，{r['snapshots']} 个快照，{r['files']} 个文件。",
                 f"- 解压后 {_mb(r['raw_bytes'])}，其中内容不重复的只有 {_mb(r['unique_bytes'])}（{r['unique_files']} 个），冗余 {r['redundancy']:.1%}",
                 f"- 按内容去重后压缩包约 {_mb(r['zipped_if_deduplicated'])}（现在 {_mb(r['zipped_bytes'])}）",
                 f"- 当前工程本身 {_mb(r['live_bytes'])}（{r['live_files']} 个文件）"]
        for c, b in r["duplicate_bytes_by_category"].items():
            lines.append(f"  · 重复的{c}：{_mb(b)}")
        lines.append(r["note"])
        return "\n".join(lines)
    lines = [f"扫描了 {r['scanned']} 个大于 {r['min_bytes'] // 1024} KB 的文件，共 {_mb(r['bytes'])}。",
             f"内容完全相同的重复：{r['duplicate_groups']} 组，多占 {_mb(r['wasted'])}。"]
    for c, b in r["wasted_by_category"].items():
        lines.append(f"  · {c}：{_mb(b)}")
    for g in r["groups"][:8]:
        lines.append(f"  · {g['copies']} 份 × {_mb(g['bytes'])}：{g['paths'][0]} …")
    lines.append(r["note"])
    return "\n".join(lines)


# ================================================================ 4. what still has to be generated


@contextmanager
def _read_only_stage():
    """stage.summary saves what a read learned (grip observations, pose cache) into stage.json; todo must not write."""
    from . import stage
    saved = (stage._save_observations, stage.save)
    stage._save_observations = lambda design, record: None
    stage.save = lambda design, record: record
    try:
        yield stage
    finally:
        stage._save_observations, stage.save = saved


def _attestations(design, data, groups):
    """{slot: [(source, sha, verdict)]}: every record that names the exact pixels of a frame."""
    from . import plan as plans
    out = defaultdict(list)
    prod = plans.load(design)
    for name, given in (prod.get("approved_actions") or {}).items():
        for s, sha in (given.get("frames") or {}).items():
            out[int(s)].append(("player", sha, "ok"))
    for s, sha in ((prod.get("pilot_approved") or {}).get("frames") or {}).items():
        out[int(s)].append(("player", sha, "ok"))
    for s, entry in (prod.get("grip_review") or {}).items():
        if (entry or {}).get("frame_sha") and entry.get("state") in ("looked", "anchored"):
            out[int(s)].append(("grip_review", entry["frame_sha"], "ok"))
    record = read_json(env.DESIGN / design / "stage.json", {}) or {}
    for name, rows in (record.get("agent") or {}).items():
        for r in rows or []:
            for s, sha in (r.get("frames") or {}).items():
                out[int(s)].append(("agent", sha, r.get("verdict") or "ok"))
    for slot, obs in (record.get("grip") or {}).items():
        for o in obs or []:
            out[int(slot)].append(("grip_check", o.get("sha"), "flag" if o.get("flagged") else "ok"))
    for place in sorted((env.DESIGN / design / "sheets").glob("*/placement.json")):
        try:
            rows = read_json(place).get("imports") or []
        except (OSError, ValueError, UserError):
            continue
        for imp in rows:
            for f in imp.get("frames") or []:
                if f.get("sha"):  # imports that record the written pixels (see the sheet.py proposal)
                    out[int(f["slot"])].append(("import", f["sha"], "ok"))
    return out


def _pending_imports(design, have, groups):
    """Sheets already planned or generated whose frames are not in the project now: use them before generating again."""
    rows = []
    for batch in sorted((env.DESIGN / design / "sheets").glob("*/batch.json")):
        try:
            b = read_json(batch)
        except (OSError, ValueError, UserError):
            continue
        slots = [int(s) for s in b.get("slots") or []]
        missing = [s for s in slots if s not in have]
        if not missing:
            continue
        folder = batch.parent
        place = read_json(folder / "placement.json", {"imports": []}) if (folder / "placement.json").is_file() else {"imports": []}
        sources = sorted((folder / "sources").glob("*")) if (folder / "sources").is_dir() else []
        dry = (folder / "dry_run").is_dir() and any((folder / "dry_run").glob("*.png"))
        if sources:
            state, text = "generated", (f"这批图已经生成并导入过（{env.rel(sources[-1])}），现在缺第 {_frames_text([s + 1 for s in missing])} 帧"
                                        "（多半是恢复了更早的快照）：先用这张原图 sheet import --dry-run 对照，再正式导入，不要重新生图。"
                                        "正式导入会重写这一批的全部帧，已满意的帧先确认。")
        elif dry:
            last = (place.get("imports") or [{}])[-1].get("image") if place.get("imports") else None
            state, text = "dry_run", ("这批图试导入过（dry_run/ 有预览）但没有正式导入：找到当时的图"
                                      + (f"（{last}）" if last else "") + "正式导入即可，不要重新生图。")
        else:
            state, text = "planned", "提示词和参考板已经备好（prompt.md），还没出图：直接用它出图，不用重新 sheet plan。"
        rows.append(dict(batch=b.get("batch") or folder.name, state=state, slots=missing, frames_text=_frames_text([s + 1 for s in missing]),
                         sources=[env.rel(p) for p in sources[-1:]], prompt=env.rel(folder / "prompt.md") if (folder / "prompt.md").is_file() else None,
                         text=text))
    return rows


def todo(pid):
    """Read only. Frames by state, what really still has to be generated, and the batches to do it in."""
    from . import plan as plans
    row, design, data = _design_of(pid)
    groups = plans.clips(design)
    have = plans.drawn(design, data)
    total = data.get("frames") or (max((s for g in groups.values() for s in g), default=-1) + 1)
    shas = {s: plans.frame_sha(design, data, s) for s in have}
    att = _attestations(design, data, groups)
    frames = {}
    for s in range(total):
        if s not in have:
            frames[s] = dict(state="missing")
            continue
        rows = att.get(s, [])
        current = [r for r in rows if r[1] == shas[s]]
        agent_now = [r for r in current if r[0] == "agent"]  # newest first, as stage.json keeps them
        if agent_now and agent_now[0][2] == "redraw" and not any(r[0] == "player" for r in current):
            frames[s] = dict(state="redraw", by=["agent"])
        elif current and all(r[0] == "import" for r in current):
            frames[s] = dict(state="imported", by=["import"])  # unchanged since its sheet import, nobody reviewed it yet
        elif current:
            frames[s] = dict(state="verified", by=sorted({r[0] for r in current}))
        elif rows:
            frames[s] = dict(state="changed", by=sorted({r[0] for r in rows}))  # records exist, but for other pixels
        else:
            frames[s] = dict(state="drawn_unverified")
    stage_view, batches = None, []
    try:
        with _read_only_stage() as stage:
            stage_view = stage.summary(design, data, limit=99)
        batches = stage_view.get("next_batches") or []
        for g in stage_view.get("groups") or []:
            if (g.get("agent") or {}).get("state") == "redraw":
                for s in g["slots"]:
                    if frames.get(s, {}).get("state") in ("verified", "imported", "drawn_unverified", "changed"):
                        frames[s] = dict(state="redraw", by=["agent"])
    except Exception:  # noqa: BLE001 - no stage module or a legacy project it cannot read: frames and sheets still answer
        stage_view, batches = None, []
    pending = _pending_imports(design, have, groups)
    waiting_import = {s for p in pending if p["state"] in ("generated", "dry_run") for s in p["slots"]}
    action_of = {s: a for a, ss in groups.items() for s in ss}
    need = sorted(s for s, f in frames.items() if f["state"] in ("missing", "redraw") and s not in waiting_import)
    out_batches = []
    covered = set()
    for b in batches:
        slots = [s for s in b.get("slots") or [] if s in need]
        if not slots:
            continue
        covered.update(slots)
        out_batches.append(dict(source="stage", actions=b.get("actions"), slots=slots, frames_text=_frames_text([s + 1 for s in slots]),
                                phase=b.get("phase"), reason=b.get("reason")))
    redraw = [s for s in need if frames[s]["state"] == "redraw" and s not in covered]
    if redraw:
        acts = sorted({action_of.get(s, "?") for s in redraw}, key=str)
        out_batches.append(dict(source="redraw", actions=acts, slots=redraw, frames_text=_frames_text([s + 1 for s in redraw]),
                                phase=None, reason="Agent 看过当前画面判定要重画"))
        covered.update(redraw)
    later = [s for s in need if s not in covered]
    if later:
        acts = []
        for s in later:
            a = action_of.get(s, "未分组")
            if a not in acts:
                acts.append(a)
        out_batches.append(dict(source="later", actions=acts, slots=later, frames_text=_frames_text([s + 1 for s in later]),
                                phase=None, reason="当前阶段之后才画（stage 只列当前阶段的批次）"))
    counts = Counter(f["state"] for f in frames.values())
    by_state = {}
    for s, f in sorted(frames.items()):
        by_state.setdefault(f["state"], []).append(s + 1)
    return dict(project=row["id"], design=design, frames=total, counts=dict(counts),
                phase=(stage_view or {}).get("phase"), phase_text=(stage_view or {}).get("phase_text"),
                generate=dict(frames=len(need), slots=need, frames_text=_frames_text([s + 1 for s in need])),
                reuse=pending, batches=out_batches,
                by_state={k: dict(frames=v, frames_text=_frames_text(v)) for k, v in by_state.items()},
                note="只读：不改工程状态。帧号从 1 开始。verified：当前画面和玩家确认、Agent 复核或握点记录的画面一致；imported：导入后没改过、"
                     "还没人复核；changed：有记录但画面"
                     "已经变了，要重新检查（不用重新生图）；drawn_unverified：画了但没有绑定画面的记录；redraw 和 missing 才需要生成。")


def todo_text(r):
    c = r["counts"]
    lines = [f"{r['project']}：{r['frames']} 帧。" + (f"阶段：{r['phase_text']}。" if r.get("phase_text") else ""),
             f"- 已画且核对过当前画面：{c.get('verified', 0)}；导入后没改过、待复核：{c.get('imported', 0)}；"
             f"画了但没有绑定画面的记录：{c.get('drawn_unverified', 0)}；记录之后又改过、要重看：{c.get('changed', 0)}",
             f"- 真正还要生成：{r['generate']['frames']} 帧" + (f"（第 {r['generate']['frames_text']} 帧）" if r["generate"]["frames"] else "")]
    for p in r["reuse"]:
        lines.append(f"  · 批次 {p['batch']}（第 {p['frames_text']} 帧）：{p['text']}")
    for b in r["batches"][:6]:
        lines.append(f"  · 下一批：{'、'.join(str(a) for a in b['actions'] or [])} 第 {b['frames_text']} 帧 — {b['reason']}")
    return "\n".join(lines)


# ================================================================ CLI


def cmd_efficiency(a):
    act = a.action
    args = a.args or []
    if act == "dupes":
        if a.cls:
            r = dupes_class(a.cls, refresh=a.refresh)
        elif args:
            r = dupes_project(args[0], refresh=a.refresh)
        else:
            raise UserError("要给工程名，或者 --class 职业名。")
        if a.json:
            out = dict(r)
            if not a.all:
                out["pairs"] = [p for p in r["pairs"]][:200]
            return emit(out, True)
        return emit(r, False, dupes_text(r))
    if act == "estimate":
        d = None
        try:
            d = dupes_class(a.cls) if a.cls else dupes_project(args[0]) if args else None
        except Exception:  # noqa: BLE001 - the repeated-frame saving is an optional extra line of the estimate
            d = None
        cap = tuple(int(x) for x in a.cap.split("-")) if a.cap else None
        if cap and len(cap) == 1:
            cap = (cap[0], cap[0])
        r = estimate(args[0] if args else None, cls=a.cls, cap=cap, dupes=d)
        return emit(r, a.json, estimate_text(r))
    if act == "todo":
        if not args:
            raise UserError("要给工程名：dnfmodel efficiency todo <工程>")
        r = todo(args[0])
        return emit(r, a.json, todo_text(r))
    if act == "store-audit":
        if a.zip:
            r = audit_zip(a.zip)
        elif args:
            row, design, data = _design_of(args[0])
            roots = [env.DESIGN / design, env.BACKUPS / row["id"], env.EXPORTS / row["id"]]
            out = out_dir(design, data)
            if out is not None:
                roots.append(out)
            r = audit(roots, min_bytes=a.min_kb * 1024)
            r["project"] = row["id"]
        else:
            r = audit(min_bytes=a.min_kb * 1024)
        return emit(r, a.json, audit_text(r))
    if act == "store-put":
        if not args:
            raise UserError("要给文件：dnfmodel efficiency store-put <文件>")
        rows = [ref_of(p) for p in args]
        return emit(dict(refs=rows), a.json, "\n".join(f"{r['name']} → 内容库 {r['sha256'][:12]}…（{_mb(r['bytes'])}）" for r in rows))
    if act == "store-get":
        if len(args) != 2:
            raise UserError("用法：dnfmodel efficiency store-get <sha256> <目标文件>")
        r = get(args[0], args[1])
        return emit(r, a.json, f"已取出到 {r['path']}" + ("（硬链接）" if r["linked"] else ""))
    if act == "store-verify":
        r = verify()
        return emit(r, a.json, f"内容库 {r['objects']} 个文件，{_mb(r['bytes'])}；" + (f"校验不对 {len(r['bad'])} 个" if r["bad"] else "全部校验通过"))
    raise UserError(f"未知操作 {act}")


def register(add):
    sp = add("efficiency", cmd_efficiency, "省工和省空间：原版重复帧、出图次数细算、还要生成什么、重复保存的大文件")
    sp.add_argument("action", choices=["dupes", "estimate", "todo", "store-audit", "store-put", "store-get", "store-verify"])
    sp.add_argument("args", nargs="*", help="工程名；store-put 的文件；store-get 的 sha256 和目标文件")
    sp.add_argument("--class", dest="cls", help="按职业（不需要工程），例如 女格斗家")
    sp.add_argument("--refresh", action="store_true", help="dupes：不用缓存，重新比较")
    sp.add_argument("--all", action="store_true", help="dupes --json：列出全部帧对")
    sp.add_argument("--cap", help="estimate：每张动作表的帧数范围，例如 8-12")
    sp.add_argument("--zip", help="store-audit：分析一个 .dnfmodel.zip 备份（只读文件表，不解压）")
    sp.add_argument("--min-kb", type=int, default=STORE_MIN // 1024, help="store-audit：只看大于这个大小的文件（KB）")
    return sp
