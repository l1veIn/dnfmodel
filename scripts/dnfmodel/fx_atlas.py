"""Build a searchable, self-contained atlas using only public metadata and the standard library."""
import hashlib
import json
from pathlib import Path
import tempfile

from . import extras
from .common import UserError, env


def _row(s, history):
    groups = s.get("属性", {})
    counts = {g: sum(sum(i in v for v in groups.values()) == 1 for i in names) for g, names in groups.items()}
    files = [line.split("|", 1)[0] for line in s["IMG"]] if not s.get("补充") else []
    old = [n for n in files if n in history.get(s["目录"], ())]
    notes = []
    if s.get("共用"):
        notes.append("与 " + "、".join(s["共用"]) + " 共用")
    if s.get("男女可能共用") or s["目录"] == "sparrowfactory":
        notes.append("男女职业可能共用")
    if s.get("原名灰图"):
        notes.append("原名灰图，需检查有色版本")
    if s.get("归属推测") or not s["技能名"]:
        notes.append("转职归属待核实")
    if s.get("补充"):
        notes.append(s["补充"])
    return dict(skill=s["技能名"] or s["目录"], folder=s["目录"], files=len(s["IMG"]), frames=s["帧数"],
                colors=s.get("主色", []), notes=notes, elements=counts, history=old,
                suggested=bool(s.get("推荐")), legacy=bool(s.get("补充")))


def index():
    tables = extras.tables()
    old = json.loads(extras.CASES.read_text("utf-8"))["layers"]
    items = []
    for t in tables:
        for job, v in t["转职"].items():
            rows = v["技能特效"]
            seen = {s["目录"] for s in rows}
            supplement = [s for s in extras.mechanic_cases(t, job) if s["目录"] not in seen]
            for s in rows + supplement:
                item = _row(s, old if t["id"] == "mage" else {})
                item.update(role=t["职业"], job=job, aliases=[*v["别名"], *s.get("别名", [])])
                items.append(item)
    return dict(classes=len(tables), jobs=sum(len(t["转职"]) for t in tables),
                entries=sum(not s["legacy"] for s in items), supplements=sum(s["legacy"] for s in items),
                dates=sorted(set(t["盘点日期"] for t in tables)), items=items)


def export_atlas():
    work = env.WORK.resolve()
    root = (work / "exports" / "atlas").resolve()
    if not root.is_relative_to(work) or any(d.name.lower() in ("imagepacks2", "soundpacks") or
                                            (d / "ImagePacks2").is_dir() for d in (root, *root.parents)):
        raise UserError("请在游戏目录之外的独立工作区生成图鉴。")
    data = index()
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    template = Path(__file__).with_name("data").joinpath("fx_atlas.html").read_text("utf-8")
    html = template.replace("__ATLAS_DATA__", text).encode()
    root.mkdir(parents=True, exist_ok=True)
    target = root / ("技能图鉴-" + hashlib.sha256(html).hexdigest()[:12] + ".html")
    if target.exists():
        if target.is_symlink() or target.read_bytes() != html:
            raise UserError("同名图鉴已被修改，请保留原件并另选工作区。")
    else:
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp) / "index.html"
            stage.write_bytes(html)
            stage.rename(target)
    return {k: v for k, v in data.items() if k != "items"} | {"atlas": str(target)}
