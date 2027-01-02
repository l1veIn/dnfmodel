"""Maintainer only. Import the MIT toolkit's hand-authored motion facts, never its code or client data.

    python scripts/import_control_catalog.py <toolkit>/职业库

The installer builds from the checked-in JSON. No installation, model or client is needed for this conversion.
"""
import argparse
import ast
import json
from pathlib import Path

DEST = Path(__file__).parent / "dnfmodel/data/control/catalog.json"
ROLES = "女圣职者 女枪手 女格斗家 女法师 女鬼剑 守护者 帝国骑士 弓箭手 暗夜使者 枪剑士 男圣职者 男格斗家 男法师 男神枪手 男鬼剑 魔枪士".split()
JOB = "class equipment 叠层顺序 素体 帧数 待机帧 窗口".split()
SEGMENT = "帧 窗口 循环 背面图 只供参考 绿衣摆".split()
MARKS = "KL FAR ZL RUN TB CLIP ARM CUT THIN LEG".split()


def geometry(node):
    """Only numbers and shapes. Do not execute a module or serialize callable cutouts."""
    if isinstance(node, ast.Dict):
        return {str(ast.literal_eval(k)): geometry(v) for k, v in zip(node.keys, node.values)}
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [geometry(v) for v in node.elts]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id == "dict" and not node.args:
            return {kw.arg: geometry(kw.value) for kw in node.keywords}
        if node.func.id == "R":
            x, y, u, v = map(geometry, node.args)
            return [[x, y], [u, y], [u, v], [x, v]]
    value = ast.literal_eval(node)
    if type(value) not in (float, int):
        raise ValueError("expected a numeric coordinate")
    return value


def extract(folder):
    t = json.loads((folder / "资料.json").read_text("utf-8-sig"))
    motion = {k: t[k] for k in JOB}
    motion["分段"] = {key: {k: row[k] for k in SEGMENT if k in row} for key, row in t["分段"].items()}
    if folder.name in {"女法师", "女枪手", "女格斗家", "帝国骑士", "弓箭手", "男鬼剑", "暗夜使者"}:
        motion["头心"] = t["头心"]
    for node in ast.parse((folder / "原版修正.py").read_text("utf-8-sig")).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            key = node.targets[0].id
            if key in MARKS:
                if key == "LEG":  # positions and radii only, exclusions live in control_pose._kick
                    for v in node.value.values:
                        v.elts = v.elts[:2]
                motion[key] = geometry(node.value)
    return motion


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("library", type=Path)
    library = parser.parse_args().library
    jobs = {name: extract(library / name) for name in ROLES}
    DEST.parent.mkdir(exist_ok=True)
    # Readable per-frame lines instead of tens of thousands of one-number lines.
    encoded = json.dumps(jobs, ensure_ascii=False, separators=(",", ":"))
    DEST.write_text(encoded.replace(',"', ',\n"') + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    main()
