"""Preflight selected kit segments without preparing an entire character.

Inspect the toolkit's graph in an isolated workbench process. Only explicit
local recording switches to the model interpreter and uses the GPU.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

from .common import UserError, emit


def pair(front, back=None, cell=None, kind=None, tall=None):
    from .style import check
    if tall is not None and tall <= 0:
        raise UserError("原版身高必须是正数。")
    sides = [check(front, cell, kind, "front")]
    if back:
        sides.append(check(back, cell, kind, "back"))
    heights = [s["tall"] for s in sides]
    diff = abs(heights[0] - heights[1]) if back else None
    errors = [v["text"] for s in sides for v in s["hard"]]
    if diff is not None and diff > 2:
        errors.append(f"正背身高差 {diff} 格，最多 2 格。先核对头饰、发顶和鞋底。")
    return dict(ok=not errors, complete=bool(back), target_height=tall, heights=heights,
                height_delta=diff, back_range=[heights[0] - 2, heights[0] + 2],
                grid_range=[round(.9 * cell, 3), round(1.12 * cell, 3)] if cell else None,
                sides=sides, errors=errors)


def _views(parts, values):
    result = {}
    for value in values:
        stage, _, slots = value.partition("=")
        if stage not in parts or stage in result or not re.fullmatch(r"-|[0-9]+(,[0-9]+)*", slots):
            raise UserError("背向请按已选段写一次，例如 --back 14=106,107 或 --back 01=-。")
        ids = [] if slots == "-" else [int(k) for k in slots.split(",")]
        if len(ids) != len(set(ids)):
            raise UserError("同一背向格位不能重复登记。")
        result[stage] = ids
    return result


def _kit(kit, request):
    from .craft import locate, is_kit
    folder = Path(kit) if kit else locate()[0]
    if not folder or not is_kit(folder):
        raise UserError("找不到新工艺工具包。用 craft --set 登记或指定 --kit。")
    args = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("capture_bridge.py")),
            str(folder.resolve())]
    clean = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "XGY_ROLE")}
    proc = subprocess.run(args, cwd=folder, env=clean, text=True, encoding="utf-8", errors="replace",
                          input=json.dumps(request), capture_output=True)
    try:
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        if proc.returncode or not isinstance(result, dict) or "ok" not in result:
            raise ValueError()
    except (ValueError, IndexError):
        detail = (proc.stderr or proc.stdout).strip()[-450:] or str(proc.returncode)
        raise UserError("新工艺预检未完成，检查工具包环境和任务输入。" + detail) from None
    return result


def cmd_capture(a):
    if a.cmd == "pair":
        if len(a.parts) > 1:
            raise UserError("一次只检查同一造型的一对正背。")
        result = pair(a.target, a.parts[0] if a.parts else None, a.cell, a.type, a.tall)
        from .style import check_text
        lines = [check_text(s) for s in result["sides"]]
        low, high = result["back_range"]
        lines.append(f"背面参考身高 {low}–{high} 格。" +
                     (f"实测相差 {result['height_delta']} 格。" if a.parts else "缺背面，当前只检查了正面。"))
        if a.tall:
            lines.append(f"原版参照 {a.tall} 格。")
        if a.cell:
            lines.append("允许格宽 " + "–".join(map(str, result["grid_range"])) + " 像素。")
        if result["height_delta"] and result["height_delta"] > 2:
            lines.append(result["errors"][-1])
        emit(result, a.json, "\n".join(lines))
        return 0 if result["ok"] else 1
    if not a.parts or any(not re.fullmatch(r"[0-9]{2}", p) for p in a.parts) or len(set(a.parts)) != len(a.parts):
        raise UserError("只列要核对的两位段号，不能重复。")
    if not a.target.strip() or a.target in (".", "..") or re.search(r"[\\/:\x00-\x1f]", a.target):
        raise UserError("需要新工艺角色名，不要填写文件路径。")
    if a.cmd == "record":
        if len(a.parts) != 1 or not a.pool or not a.review or not a.review.strip() or not re.fullmatch("[a-f0-9]{64}", a.ticket or ""):
            raise UserError("本机一次只录一段，需提供整期共用的 --pool、预检 --ticket 和实际观察 --review。")
        if not 0 <= a.seed < 2 ** 64:
            raise UserError("种子须为无符号 64 位整数。")
    elif a.review or a.ticket:
        raise UserError("--ticket 和 --review 只用于 record。")
    if a.revise and (a.cmd != "prepare" or not a.pool):
        raise UserError("重备需要 prepare 和整期共用的 --pool。")
    notes = {}
    for value in a.action_note:
        no, _, note = value.partition("=")
        if no not in a.parts or no in notes or not note.strip():
            raise UserError("动作补充逐段写一次，例如 --action-note '18=Hide the face during the roll.'")
        notes[no] = note.strip()
    result = _kit(a.kit, dict(cmd=a.cmd, project=a.target, stages=a.parts,
                             views=_views(a.parts, a.back), notes=notes, group=a.group, revise=a.revise, seed=a.seed, ticket=a.ticket,
                             pool=str(Path(a.pool).resolve()) if a.pool else None, review=a.review))
    # The signatures and file paths are consumed by the coordinator as well.
    emit(result, True)
    return 0 if result["ok"] else 1


def register(add):
    sp = add("capture", cmd_capture, "新工艺正背比例、局部备料、正式录制输入检查与单段本地录制")
    sp.add_argument("cmd", choices=["pair", "prepare", "check", "record"])
    sp.add_argument("target", help="pair 填正面图，其他命令填新工艺工程名")
    sp.add_argument("parts", nargs="*", help="pair 可加背面图，其他命令填两位段号")
    sp.add_argument("--kit", help="新工艺工具包根目录")
    sp.add_argument("--cell", type=int, help="pair 的画布格宽")
    sp.add_argument("--tall", type=int, help="pair 原版站姿参照高度")
    sp.add_argument("--type", choices=("浅", "中", "深"))
    sp.add_argument("--back", default=[], action="append", metavar="段号=格位列表", help="按零基文件号标记，例如 14=106,107，纯正面 01=-")
    sp.add_argument("--action-note", default=[], action="append", metavar="段号=文字", help="把补充说明附在该段完整原动作之后")
    sp.add_argument("--group", action="store_true", help="仅处理这两或三段作为一组，备料时统一窗口，预检时核实定妆一致")
    sp.add_argument("--revise", action="store_true", help="只重备所选未占用段，保留旧输入快照")
    sp.add_argument("--pool", help="当期跨云端与显卡共用的占用目录")
    sp.add_argument("--ticket", help="check 返回的 input_sha256")
    sp.add_argument("--seed", type=int, default=20261222)
    sp.add_argument("--review", help="复核原版格位、定妆、控制图与最终提示后的具体观察")
    return sp
