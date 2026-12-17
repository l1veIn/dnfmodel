"""Check a workspace made by an older version and bring it up to date without touching existing files.

Older projects (before dnfmodel 0.1) have patch.json, clips.json and the review log but no brief. They keep working as
they are. With --write-briefs a brief.json is added from the registry entry, so status reports the modules they had.
"""
from __future__ import annotations

from .common import env, now, patch_data, projects, read_json, write_json


def run(write_briefs=False):
    env.ensure_workspace()
    marker = env.WORK / env.WORKSPACE_FILE
    rows = []
    for row in projects():
        design = row.get("current") or (row.get("designs") or [row["id"]])[0]
        has_patch = patch_data(design) is not None
        brief_path = env.DESIGN / design / "brief.json"
        state = dict(id=row["id"], design=design, patch=has_patch, brief=brief_path.exists(), action="ok")
        if has_patch and not brief_path.exists():
            state["action"] = "legacy"
            if write_briefs:
                answers = {"character.name": row.get("character") or row["name"], "target.class": row.get("class") or "",
                           "target.mode": "whole_body", "scope.preset": "full", "refs.kind": "existing",
                           "style.preset": "custom", "budget.paid": "ask"}
                write_json(brief_path, dict(schema=1, id=design, created=now(), migrated=True,
                                            answers={k: dict(value=v, source="agent", t=now()) for k, v in answers.items() if v},
                                            module_overrides={}, notes=["由旧工程迁移生成，按完整角色记录。"]))
                state["action"] = "brief_written"
        if not has_patch and not brief_path.exists():
            state["action"] = "example_or_missing"
        rows.append(state)
    if not env.is_dev_checkout(env.WORK):
        data = read_json(marker, {})
        if data.get("schema", 0) < env.WORKSPACE_SCHEMA:
            write_json(marker, dict(data, schema=env.WORKSPACE_SCHEMA, app="dnfmodel", migrated=now()))
    return dict(workspace=str(env.WORK), schema=env.WORKSPACE_SCHEMA, projects=rows,
                legacy=sum(1 for r in rows if r["action"] == "legacy"))


def as_text(r):
    lines = [f"工作区 {r['workspace']}，{len(r['projects'])} 个工程。"]
    labels = {"ok": "正常", "legacy": "旧工程（可用，无需求记录）", "brief_written": "已补需求记录", "example_or_missing": "仅示例配置或缺文件"}
    for p in r["projects"]:
        lines.append(f"- {p['id']}：{labels[p['action']]}")
    return "\n".join(lines)
