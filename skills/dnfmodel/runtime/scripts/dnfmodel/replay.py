"""Client-side motion evidence, pose proposals and CPU reference movies."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile

from . import control, rep_catalog, rep_motion, rep_trace
from .common import UserError, emit, env


def register(add):
    sp = add("replay", cmd, "离线查技能录像、按实录姿势切段，生成 CPU 控片或全职业覆盖表")
    sp.add_argument("action", choices=("list", "inspect", "plan", "index"))
    sp.add_argument("role", nargs="?", help="职业名。index 可改用 --all")
    sp.add_argument("skill", nargs="?", help="完整录像名，例如 Excalibur。list 时可模糊搜索")
    sp.add_argument("--variant", type=str.lower, choices=("base", "vp1", "vp2"))
    sp.add_argument("--segment", type=int, help="plan 中从 1 开始的连续段序号")
    sp.add_argument("--render", action="store_true", help="plan 仅导出一个指定段或首个推荐段，含动态对照页")
    sp.add_argument("--expect", help="指定 index 结果里的录像 SHA256，客户端更新时阻止沿用旧段号")
    sp.add_argument("--all", action="store_true", help="index 扫描全部职业，客户端只读")


def _client():
    from dnf_paths import GamePathError, require_game
    try:
        client = require_game().resolve().parent
    except GamePathError as exc:
        raise UserError(f"请先确认本地客户端。无客户端可用 control 查询已有手标动作表。{exc}") from exc
    root = client / "Replay" / "SkillReplay"
    if not root.is_dir():
        raise UserError("当前客户端缺少 Replay/SkillReplay。可用 control 查询已有手标动作表。")
    return client, root


def _export(client, root, roles):
    from .rep_index import index
    work = env.WORK.resolve()
    output = (work / "exports" / "replay").resolve()
    if output.is_relative_to(client) or not output.is_relative_to(work):
        raise UserError("录像图鉴只能保存到客户端外的工作区。")
    report = index(root, roles)
    from .rep_report import write_report
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output, prefix=".building-") as temp:
        stage = Path(temp)
        (stage / "index.json").write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")), "utf-8")
        write_report(stage, report)
        target = output / ("coverage-" + stage.name.removeprefix(".building-"))
        stage.rename(target)
    return dict(report["summary"], page=str(target / "index.html"), metadata=str(target / "index.json"))


def _validate(a):
    if a.all and (a.action != "index" or a.role):
        raise UserError("--all 只用于 replay index --all，不能同时指定职业。")
    if not a.all and not a.role:
        raise UserError("请指定录像所属职业。")
    if a.action == "index" and (a.skill or a.variant):
        raise UserError("index 统计整个职业，单技能分析请用 inspect 或 plan。")
    if a.action != "plan" and (a.render or a.segment is not None):
        raise UserError("--render 和 --segment 只用于 replay plan。")
    if a.action in ("plan", "inspect") and not a.skill:
        raise UserError("需要技能名，可先用 replay list 查看本职业的录像。")
    if a.action in ("index", "list") and a.expect is not None:
        raise UserError("--expect 仅用于 inspect 和 plan。")


def cmd(a):
    _validate(a)
    role = control.query(a.role)["role"] if a.role else None
    client, root = _client()
    if a.action == "index":
        result = _export(client, root, [role] if role else list(rep_catalog.FOLDERS))
        return emit(result, a.json, f"{result['roles']} 个职业，{result['bodies']} 套本体。"
                    f"{result['with_pose']} 条录像含本体姿势，{result['errors']} 条异常，{result['placeholders']} 条占位。\n"
                    f"去重帧位 {result['observed_slots']}/{result['unique_slots']}，仅为录像证据。\n"
                    + result["page"] + "\n" + result["metadata"])
    if a.action == "list":
        needle = (a.skill or "").casefold()
        rows = [r for r in rep_catalog.entries(root, role) if (not a.variant or r["variant"] == a.variant)
                and needle in (r["path"]+" "+r.get("title", "")).casefold()]
        return emit(dict(role=role, count=len(rows), entries=rows), a.json,
                    "\n".join([f"{role}  {len(rows)} 条"] +
                              [r["path"] + " " + r.get("title", "") + ("  占位" if r["placeholder"] else "")
                               for r in rows]))
    rec = rep_catalog.resolve(root, role, a.skill, a.variant or "base")
    rig = control.SHARED.get(role, role)
    observed = rep_trace.read(root / rec["path"], control.catalog()[rig], layers=a.action == "inspect" or a.render)
    if a.expect is not None and a.expect.lower() != observed["sha256"]:
        raise UserError("录像指纹已变化，请重新生成计划，不能按旧段号录制。")
    source = dict(rec, sha256=observed["sha256"], version=observed["version"])
    runs = observed["runs"]
    line = f"{role}  {rec['path']}  {observed['records']} 个时间记录，{len(runs)} 个连续姿势，{len(observed['gaps'])} 处缺口"
    if a.action == "inspect":
        return emit(dict(replay=source, body=rig, **observed), a.json,
                    line + f"\n已识别绘制指令中的特效 IMG {len(observed['effect_observed'])} 个。"
                    "完整图层、帧号和时点见 --json。\n" +
                    "  ".join(f"#{r['frame']} [{r['start_ms']},{r['end_ms']})" for r in runs))
    plans = rep_motion.build_plans(role, runs)
    recommended = rep_motion.suggest_indices(plans, runs) if plans else []
    number = a.segment
    if number is None and a.render:
        if not recommended:
            raise UserError("没有推荐的动态本体段。请核对变身、待机或缺口，必要时改用手标 control。")
        number = recommended[0]
    if number is not None:
        if not 1 <= number <= len(plans):
            raise UserError(f"未找到第 {number} 段。该录像可查看 {len(plans)} 段。")
        chosen = dict(plans[number-1], replay=source, recommended=number in recommended)
        if a.render:
            start, end = chosen["start_ms"], chosen["end_ms"]
            chosen["effect_calls"] = []
            for call in observed["effect_calls"]:
                overlaps = [[max(t0, start), min(t1, end)] for t0, t1 in call["intervals_ms"]
                            if t1 >= start and (t0 < end or t0 == end == observed["end_ms"])]
                if overlaps:
                    chosen["effect_calls"].append(dict(call, intervals_ms=overlaps))
            result = control.render(chosen)
            return emit(result, a.json, line + "\n动作对照  " + result["page"] + "\n控片  " + result["video"]
                        + "\n时间表  " + result["metadata"] + "\n仅重放本体姿态，未还原场景，未上传。")
        plans = [chosen]
    lines = [line]
    for row in plans:
        mark = "建议" if row["index"] in recommended else "备查"
        lines.append(f"{row['index']:02} {mark}  {row['start_ms']}–{row['end_ms']} ms  " +
                     " → ".join(map(str, row["frames"])))
    if not plans:
        lines.append("没有识别到可用的本体姿势，请查变身或手标动作。")
    emit(dict(replay=source, body=rig, recommended=recommended, plans=plans, gaps=observed["gaps"],
              skipped_records=observed["skipped_records"]), a.json, "\n".join(lines))
