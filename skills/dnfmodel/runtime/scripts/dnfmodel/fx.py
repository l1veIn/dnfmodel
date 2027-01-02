"""Small, offline skill recipes. The plan path runs with just Python's standard library."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re

from . import extras
from .common import UserError, emit, norm


def _lookup(cls, sub, skill):
    table, name = extras.find(cls, sub)
    if not name or not norm(skill):
        raise UserError("请指定职业、转职和技能。")
    base = table["转职"][name]["技能特效"]
    extra = extras.mechanic_cases(table, name)
    if extra:
        # Preserve the historical layer roles and cross-class warning even if the directory is indexed.
        base = [s for s in base if s["目录"] not in {e["目录"] for e in extra}]
    rows = extras._named([((s["技能名"], s["目录"], *s.get("别名", [])), s) for s in base + extra], skill)
    if len(rows) != 1:
        names = "、".join(f"{s['技能名'] or '待确认'}（{s['目录']}）" for s in rows)
        if names:
            raise UserError(f"匹配到多组资源，请指定唯一目录。{names}")
        raise UserError(f"没有找到对应特效。先查 extras {table['职业']} {name} --type fx，召唤物可能在独立目录。")
    s = rows[0]
    if not s.get("补充"):
        s = extras._skill_row(table, s, True)
    layers = json.loads(extras.CASES.read_text("utf-8"))["layers"] if table["id"] == "mage" else {}
    if s["目录"] in layers:
        for e in s["IMG"]:
            if Path(e["IMG"]).name in layers[s["目录"]]:
                e["历史分工"] = "橘子主题旧包实际替换"
    return table, name, s


def plan(cls, sub, skill, *, element=None, images=(), shared=False, inferred=False):
    table, name, s = _lookup(cls, sub, skill)
    notes, blockers = [], []
    if s.get("补充"):
        notes.append("来自机械师历史工程，仅含当次处理的层。召唤物还会引用怪物目录，实体、碎片和光效要分开核对。")
    if any(e.get("历史分工") for e in s["IMG"]) and not s.get("补充"):
        notes.append("旧包清单只证明替换过哪些层。释放顺序、混合方式和当前实机表现仍需核对。")
    if s.get("共用") or s.get("男女可能共用"):
        notes.append("可能连带影响" + ("、".join(s.get("共用") or []) or "另一性别的转职") + "。")
        if not shared:
            blockers.append("确认共用影响后才可加 --include-shared。")
    if s.get("归属推测") or not s["技能名"]:
        notes.append("转职归属为推测。")
        if not inferred:
            blockers.append("先核实原图与转职，再加 --accept-inferred。")
    if s.get("原名灰图"):
        notes.append(extras.GREY)
    attrs = s.get("属性", {})
    if element and element not in attrs:
        raise UserError("没有该属性分组。可选范围为 " + ("、".join(attrs) or "无，请按单个 IMG 选择"))
    groups = defaultdict(list)
    for attr, layers in attrs.items():
        for layer in layers:
            groups[layer].append(attr)
    wanted = set()
    for text in images:
        matches = [e["IMG"] for e in s["IMG"] if text.casefold() in (e["IMG"].casefold(), Path(e["IMG"]).name.casefold())]
        if len(matches) != 1:
            raise UserError(f"无法唯一定位 {text}，请从计划中选择完整 IMG 路径。")
        wanted.add(matches[0])
    rows, skipped = [], defaultdict(int)
    for e in s["IMG"]:
        path = e["IMG"]
        base = Path(path).name
        tags = groups.get(path.split("/" + s["目录"] + "/", 1)[-1], [])
        reason = ""
        if wanted and path not in wanted:
            reason = "未点选"
        elif re.search(r"awakebody|/cutin/|skillcutscene", path, re.I):
            reason = "独立演出或人物层"
        elif element and element not in tags:
            reason = "其他属性" if tags else "未分属性"
        elif element and len(tags) > 1:
            reason = "多属性共用"
        if reason:
            skipped[reason] += 1
        rows.append(dict(e, 属性=tags, 文件=base, 跳过=reason))
    if not any(not r["跳过"] for r in rows):
        blockers.append("没有独立可改图层。检查属性与图层选择。")
    if attrs and not element and not images:
        notes.append("当前范围包含多个属性。只改一种时指定 --element，保留共用收尾。")
    selected = [r for r in rows if not r["跳过"]]
    return dict(职业=table["职业"], 转职=name, 技能=s["技能名"] or s["目录"], 目录=s["目录"],
                依据="旧工程机械师 v08" if s.get("补充") else f"职业索引 {table['盘点日期']}",
                NPK=s["NPK"], 主色=s.get("主色", []), 属性=list(attrs), 总层数=len(rows),
                候选层=len(selected), 候选帧位=sum(r["帧数"] for r in selected), 保留=dict(skipped),
                提示=notes, 暂停原因=blockers, 图层=rows)


def brief(p):
    lines = [f"{p['职业']} · {p['转职']} · {p['技能']}    {p['候选层']}/{p['总层数']} 层，{p['候选帧位']} 帧位",
             p["NPK"], *p["提示"], *p["暂停原因"]]
    if p["属性"]:
        lines.append("属性可选 " + "、".join(p["属性"]))
    if p["保留"]:
        lines.append("保留 " + "，".join(f"{k} {v} 层" for k, v in p["保留"].items()))
    for e in p["图层"]:
        if not e["跳过"]:
            lines.append(f"  {e['文件']}  {e['版本']}  {e['帧数']} 帧  {'/'.join(e['属性'])}  {e.get('历史分工', '')}".rstrip())
    return "\n".join(lines)


def cmd_fx(a):
    if a.action == "atlas":
        from .fx_atlas import export_atlas
        r = export_atlas()
        return emit(r, a.json, f"离线技能图鉴  {r['atlas']}\n{r['classes']} 职业，{r['jobs']} 转职，{r['entries']} 条归属记录。")
    if a.action == "build":
        from .fx_render import build
        r = build(a.ticket)
        return emit(r, a.json, f"离线回读通过，未安装。{r['package']}\n{r['report']}")
    recipe = dict(cls=a.cls, sub=a.sub, skill=a.skill, element=a.element, images=a.img,
                  shared=a.include_shared, inferred=a.accept_inferred)
    p = plan(**recipe)
    if a.action == "plan":
        p["next"] = "resolve_scope" if p["暂停原因"] else "preview"
        text = brief(p)
        if a.brief:
            p["历史命中层"] = sum(bool(row.get("历史分工")) for row in p["图层"])
            p["图层"] = [{"文件": row["文件"], "帧数": row["帧数"]} for row in p["图层"] if not row["跳过"]][:8]
            p["其余候选层"] = p["候选层"] - len(p["图层"])
            text = "\n".join(line for line in text.splitlines() if not line.startswith("  "))
        return emit(p, a.json, text)
    from .fx_render import preview
    r = preview(p, recipe, a.mapping)
    return emit(r, a.json, f"离线预览 {r['preview']}\n{r['changed_layers']} 层有变化。核对后可用 fx build {r['ticket']} 导出。")


def register(add):
    sp = add("fx", cmd_fx, "技能特效的资源范围、CPU 换色预览与离线 NPK", json_flag=False)
    actions = sp.add_subparsers(dest="action", required=True)
    atlas = actions.add_parser("atlas", help="生成可搜索的离线技能图鉴，无需客户端")
    atlas.add_argument("--json", action="store_true")
    for cmd, help_text in (("plan", "离线查图层、属性、共用影响和旧工程依据"), ("preview", "只读客户端并生成对照页")):
        sub = actions.add_parser(cmd, help=help_text)
        sub.add_argument("cls", metavar="职业")
        sub.add_argument("sub", metavar="转职")
        sub.add_argument("skill", metavar="技能或目录")
        sub.add_argument("--element", help="仅改该属性独用的层，保留多属性共用层")
        sub.add_argument("--img", action="append", default=[], help="限定精确 IMG 名，可多次给出")
        sub.add_argument("--include-shared", action="store_true", help="已确认跨职业共用影响")
        sub.add_argument("--accept-inferred", action="store_true", help="已核实推测归属")
        if cmd == "preview":
            sub.add_argument("--map", dest="mapping", required=True, help="例如 蓝>金,紫>红")
        else:
            sub.add_argument("--brief", action="store_true", help="短摘要，JSON 最多列 8 个候选层")
        sub.add_argument("--json", action="store_true")
    sub = actions.add_parser("build", help="按预览凭据重新核实来源，导出并回读")
    sub.add_argument("ticket", help="预览返回的 ticket")
    sub.add_argument("--json", action="store_true")
    return sp
