"""Standalone DNF motion references. Catalog and timing are intentionally standard-library only.

Ported from DNF 新工艺工具包 (MIT, Copyright (c) 2026 l1veIn). Only original animation
annotations are bundled. A reference movie uses local client layers and never invokes a model.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .common import UserError, emit, env, sha256

CATALOG = Path(__file__).with_name("data") / "control" / "catalog.json"
SHARED = {"黑暗武士": "男鬼剑", "缔造者": "女法师"}
CADENCE = (1, 4, 4, 4, 4)
FPS, CELLS, INTRO, WARMUP = 24, 37, 3, 3


def register(add):
    sp = add("control", cmd_control, "离线查职业动作、节拍与远侧标色。--render 从本机原版生成单段控制片，无需显卡或工具包")
    sp.add_argument("role", nargs="?", help="职业、职业 ID 或可唯一定位的转职")
    sp.add_argument("segment", nargs="?", help="段号或名字，例如 02、走路")
    sp.add_argument("--render", action="store_true", help="在工作区导出控制片、对照图和时间表。只读客户端，不上传")


def catalog():
    return json.loads(CATALOG.read_text("utf-8"))


def timeline(idle, ids, loop):
    """Return zero-based [pose, start, exclusive end] spans. All poses use the same phase clock."""
    hold, extra = divmod(CELLS - INTRO - WARMUP, len(ids)) if ids else (0, 0)
    if hold < 3:
        raise UserError("每段应有 1 至 10 个目标姿势，请核对职业分段。")
    seq = [(idle, INTRO), (ids[-1] if loop else ids[0], WARMUP)] + [(i, hold) for i in ids]
    j = 0
    while extra:
        n = min(hold, extra) if loop else extra
        seq.append((ids[j] if loop else ids[-1], n))
        extra -= n
        j += 1
    clock = [0]
    for k in range(CELLS):
        clock.append(clock[-1] + CADENCE[k % len(CADENCE)])
    spans, k = [], 0
    for i, n in seq:
        spans.append([i, clock[k], clock[k + n]])
        k += n
    return dict(fps=FPS, T=clock[-1], tokens=CELLS, hold=hold, first=2, n=len(ids), spans=spans)


def segment(job, key):
    s = job["分段"][key]
    loop = bool(s.get("循环"))
    return dict(name=key, frames=s["帧"], window=s.get("窗口", job["窗口"]), loop=loop, tint=loop,
                pic2=bool(s.get("背面图")), coat=bool(s.get("绿衣摆")), reference_only=bool(s.get("只供参考")))


def query(role=None, number=None):
    jobs = catalog()
    if not role:
        rows = [dict(role=r, segments=len(j["分段"]), loops=sum(bool(v.get("循环")) for v in j["分段"].values()),
                     reference_only=sum(bool(v.get("只供参考")) for v in j["分段"].values())) for r, j in jobs.items()]
        return dict(roles=len(rows) + len(SHARED), bodies=len(rows), shared=SHARED, jobs=rows,
                    **{k: sum(j[k] for j in rows) for k in ("segments", "loops", "reference_only")})
    if role not in jobs and role not in SHARED:
        from .extras import find
        role = find(role)[0]["职业"]
    body = SHARED.get(role, role)
    job = jobs[body]
    out = dict(role=role, body=body, shared_with=[r for r in [body, *SHARED] if r != role and SHARED.get(r, r) == body],
               frame_count=job["帧数"])
    keys = job["分段"]
    if not number:
        return dict(out, segments=[segment(job, k) for k in keys])
    hits = [k for k in keys if number in (k, k[:2], k[2:], str(int(k[:2])))]
    if len(hits) != 1:
        raise UserError(f"无法唯一匹配 {role} 的“{number}”，请使用两位段号。可选 " + "、".join(keys))
    row = segment(job, hits[0])
    return dict(out, **row, **timeline(job["待机帧"], row["frames"], row["loop"]))


def render(plan):
    from dnf_paths import GamePathError, require_game
    try:
        packs = require_game()
    except GamePathError as exc:
        raise UserError(f"控制片要从本机读取原版，请先确认客户端。动作表仍可离线查询。{exc}") from exc
    root = (env.WORK / "exports" / "control").resolve()
    if root.is_relative_to(packs.resolve().parent) or not root.is_relative_to(env.WORK.resolve()):
        raise UserError("控制片只能写入游戏目录外的工作区，请核对工作区位置。")
    try:
        from .control_pose import prepare
    except ImportError as exc:
        raise UserError(f"生成控制片需要工作台的图像和视频依赖，请先检查 dnfmodel 运行环境。{exc}") from exc
    root.mkdir(parents=True, exist_ok=True)
    # A failed read/encode never leaves an apparently complete job. Never reuse an existing output folder.
    with tempfile.TemporaryDirectory(dir=root, prefix=".building-") as temp:
        stage = Path(temp)
        try:
            meta = prepare(catalog()[plan["body"]], plan, packs, stage)
        except (ValueError, IndexError, KeyError, NotImplementedError, FileNotFoundError) as exc:
            raise UserError(f"控制片未完成，请核对本机原版、图层和版本。{exc}") from exc
        meta["sha256"] = {meta[k]: sha256(stage / meta[k]) for k in ("motion", "board")}
        if "replay" in meta:
            from .rep_preview import write_preview
            write_preview(stage, meta)
            meta["sha256"]["preview.html"] = sha256(stage / "preview.html")
        name = plan["name"][:2] + ".json"
        (stage / name).write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", "utf-8")
        target = root / f"{plan['role']}_{plan['name']}_{stage.name.removeprefix('.building-')}"
        stage.rename(target)
    return dict(meta, folder=str(target), metadata=str(target / name), video=str(target / meta["motion"]),
                **({"page": str(target / "preview.html")} if "replay" in meta else {}),
                preview=str(target / meta["board"]))


def cmd_control(a):
    if a.render and not (a.role and a.segment):
        raise UserError("每次生成一段，请指定职业和段号，例如 control 弓箭手 02 --render。")
    out = query(a.role, a.segment)
    if not a.role:
        lines = [f"{out['roles']} 个职业入口，{out['bodies']} 套骨架，{out['segments']} 段（含 {out['reference_only']} 段仅供参考），"
                 f"{out['loops']} 段循环带远近标色。"]
        lines += [f"{j['role']}  {j['segments']} 段，{j['loops']} 段标色" for j in out["jobs"]]
        lines += [f"{a} 共用 {b} 的本体" for a, b in SHARED.items()]
    else:
        lines = [f"{out['role']}   骨架 {out['body']}   原版 {out['frame_count']} 格"]
        if out["shared_with"]:
            lines.append("共用外观  " + "、".join(out["shared_with"]))
        for s in [out] if a.segment else out["segments"]:
            notes = [v for k, v in (("tint", "远侧蓝色"), ("coat", "衣摆绿色"), ("pic2", "需背面参考"),
                                     ("reference_only", "只供参考")) if s[k]]
            lines.append(f"{s['name']}  {len(s['frames'])} 姿势  " + "  ".join(notes))
        if a.segment:
            lines += [f"{out['T']} 帧 / {FPS} fps，每段左闭右开，前两项是待机、预热",
                      "  ".join(f"#{i} [{start},{end})" for i, start, end in out["spans"])]
        if a.render:
            out = render(out)
            lines += ["原版与控制图  " + out["preview"], "控制片  " + out["video"], "时间表  " + out["metadata"],
                      "本机离线准备完成。需复核动作与标色，未生成新角色、未上传。"]
    emit(out, a.json, "\n".join(lines))
