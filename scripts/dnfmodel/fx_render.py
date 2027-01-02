"""Render local before/after evidence. Never trust a previous file as a package payload."""
from __future__ import annotations

import base64
import hashlib
from html import escape
import io
import json
from pathlib import Path
import re
import struct
import tempfile
import zlib

import numpy as np
from PIL import Image

from dnf_paths import GamePathError, require_game
from dnf_resources import read_npk, write_npk
from .common import UserError, env
from .fx import plan
from .fx_color import parse_mapping, read_img, recolor


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2).encode()


def _paths():
    try:
        client = require_game().resolve()
    except GamePathError as exc:
        raise UserError(f"预览和导出需要本机客户端。离线仍可用 fx plan。{exc}") from exc
    root = (env.WORK / "exports" / "fx").resolve()
    if root.is_relative_to(client.parent) or not root.is_relative_to(env.WORK.resolve()):
        raise UserError("请使用游戏目录以外的独立工作区。")
    return client, root


def _geometry(f):
    if "link" in f:
        return ("link", f["link"])
    return (f["x"], f["y"], f["w"], f["h"], f.get("cw", f.get("canvas_width")), f.get("ch", f.get("canvas_height")))


def _compare(before, after):
    old, new = read_img(before), read_img(after)
    if (old.version, old.count) != (new.version, new.count):
        raise UserError("IMG 版本或帧数变化。")
    best, peak, changed, pixels, links = None, 0, 0, 0, 0
    for i, original in enumerate(old.frames):
        if _geometry(original) != _geometry(new.frames[i]):
            raise UserError(f"第 {i} 格的裁切、画布、坐标或链接变化。")
        if "link" in original:
            new.resolve(i)
            links += 1
            continue
        a, b = old.image(i), new.image(i)
        if a is None and b is None and max(original["w"], original["h"]) <= 1:
            continue
        if a is None or b is None or a.size != b.size:
            raise UserError(f"无法逐像素核对第 {i} 格。")
        a, b = a.convert("RGBA"), b.convert("RGBA")
        x, y = np.asarray(a), np.asarray(b)
        if not np.array_equal(x[..., 3], y[..., 3]):
            raise UserError(f"第 {i} 格透明度发生变化。")
        delta = np.any(x[..., :3] != y[..., :3], axis=-1) & (x[..., 3] > 0)
        count = int(np.count_nonzero(delta))
        changed += int(count > 0)
        pixels += count
        if count > peak:
            peak = count
            for image in (a, b):
                image.thumbnail((440, 240), Image.Resampling.LANCZOS)
            best = i, a, b
    return dict(frames=old.count, links=links, changed_nonlinks=changed, pixels=pixels), best


def _run(client, p, recipe, mapping, *, samples=False):
    if p["暂停原因"]:
        raise UserError(" ".join(p["暂停原因"]))
    parse_mapping(mapping)
    src = client / p["NPK"]
    if not src.is_file():
        raise UserError(f"客户端没有 {src.name}，请先核对版本。")
    rows = [r for r in p["图层"] if not r["跳过"]]
    results, pairs, payloads = [], [], []
    try:
        entries = read_npk(src)
        index = {e["path"].lower(): e for e in entries}
        if len(index) != len(entries):
            raise UserError("原包内有重复路径，请先复核原版。")
        with src.open("rb") as f:
            for row in rows:
                name = row["IMG"]
                e = index.get(name.lower())
                if not e or e["frame_count"] != row["帧数"] or f'V{e["version"]}' != row["版本"]:
                    raise UserError(f"{name} 与索引的路径、帧数或格式不符，请重新盘点。")
                f.seek(e["offset"])
                raw = f.read(e["length"])
                if not hashlib.sha1(raw).hexdigest().startswith(row["指纹"]):
                    raise UserError(f"{name} 与原版指纹不符，已停止。请核对客户端版本。")
                try:
                    result = recolor(raw, mapping)
                    stats, sample = _compare(raw, result)
                except UserError as exc:
                    raise UserError(f"{name} 未通过，{exc}") from exc
                results.append(dict(path=e["path"], source=_sha(raw), output=_sha(result) if sample else None, **stats))
                if sample:
                    if samples:
                        pairs.append((row["文件"], *sample))
                    else:
                        payloads.append((e["path"], result))
    except (ValueError, struct.error, IndexError, zlib.error) as exc:
        raise UserError(f"无法安全解码 {src.name}，未出包。{exc}") from exc
    if not any(r["output"] for r in results):
        raise UserError("没有可见颜色变化。请检查原片主色、灰图和所选图层。")
    return dict(schema=1, recipe=recipe, mapping=mapping, plan=p, checks=results), pairs, payloads


def _img(im):
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return '<img alt="图层抽样" src="data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode() + '">'


def _html(report, pairs):
    p = report["plan"]
    title = escape(" · ".join(p[key] for key in ("职业", "转职", "技能")))
    note = " ".join(escape(x) for x in p["提示"])
    keep = "　".join(f"{escape(k)} {v}" for k, v in p["保留"].items())
    cards = "".join(f'<article><strong>{escape(n)}</strong>　#{i}<section><div>{_img(a)}</div><div>{_img(b)}</div></section></article>'
                    for n, i, a, b in pairs)
    rows = "".join(f"<tr><td>{escape(e['文件'])}</td><td>{e['帧数']}</td><td>{escape(e.get('历史分工', ''))}</td>"
                   f"<td>{escape(e['跳过'] or ('已改' if any(c['path'].casefold()==e['IMG'].casefold() and c['output'] for c in report['checks']) else '无可见变化'))}</td></tr>"
                   for e in p["图层"])
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{title} · 本地换色</title><style>
*{{box-sizing:border-box}}body{{max-width:980px;margin:auto;padding:3vw;font:16px/1.65 system-ui,sans-serif;background:#101724;color:#c7d4e2}}
b,summary{{color:#77e2c5}}h1,strong{{color:white}}h1{{font-size:clamp(22px,4vw,34px);margin:8px 0}}
header,section{{display:grid;grid-template-columns:1fr 1fr;gap:6px;text-align:center}}header{{position:sticky;top:0;background:#101724;padding:12px}}
article{{margin-bottom:14px;padding:16px;background:#202d40;border-radius:12px;overflow-wrap:anywhere}}
section div{{min-width:0;background:#0a101a;display:grid;place-items:center;margin-top:10px;min-height:120px;border-radius:6px}}
#light:checked~article div{{background:#cad5df}}img{{max-width:100%}}summary,label{{cursor:pointer}}table{{width:100%;text-align:left;overflow-wrap:anywhere}}
</style><body><b>DNFMODEL　/　技能特效　·　离线预览</b><h1>{title}</h1>
<p>{escape(report["mapping"])}　·　共 {p["总层数"]} 层，选中 {p["候选层"]} 层，{len(pairs)} 层有可见变化。{keep}</p>
<p>每层展示可见变化像素最多的一格。已核对全部选中层的帧表、坐标与透明度。未模拟游戏的叠光、触发时机及混合顺序。</p>
<p>{note}</p><input type="checkbox" id="light"><label for="light">浅色背景</label>
<header><span>原版</span><b>换色后</b></header>{cards}
<details><summary>查看全部图层与保留原因</summary><table><tr><th>文件</th><th>帧位</th><th>旧工程</th><th>本次处理</th></tr>{rows}</table></details></body></html>"""


def preview(p, recipe, mapping):
    client, root = _paths()
    report, pairs, _ = _run(client, p, recipe, mapping, samples=True)
    receipt = _json(report)
    ticket = _sha(receipt)
    root.mkdir(parents=True, exist_ok=True)
    dest = root / ticket
    with tempfile.TemporaryDirectory(dir=root) as temp:
        page = _html(report, pairs).encode()
        if dest.exists():
            _verify_folder(dest, root)
            if (dest/"recipe.json").read_bytes() != receipt or (dest/"preview.html").read_bytes() != page:
                raise UserError("该版本的预览文件有改动，已保留。请换用独立工作区重做预览。")
        else:
            (Path(temp)/"recipe.json").write_bytes(receipt)
            (Path(temp)/"preview.html").write_bytes(page)
            Path(temp).rename(dest)
    return dict(ticket=ticket, preview=str(dest/"preview.html"), changed_layers=len(pairs), next="review",
                notes=p["提示"], game_verified=False)


def _verify_folder(folder, root):
    if folder.resolve() != root / folder.name or not folder.is_dir():
        raise UserError("没有找到该预览。请在原工作区运行或重做预览。")


def build(ticket):
    if not re.fullmatch("[0-9a-f]{64}", ticket):
        raise UserError("请使用 fx preview 返回的完整 ticket。")
    client, root = _paths()
    dest = root / ticket
    _verify_folder(dest, root)
    raw = (dest/"recipe.json").read_bytes()
    if _sha(raw) != ticket:
        raise UserError("预览记录被改动，不能导出。")
    saved = json.loads(raw)
    recipe = saved["recipe"]
    report, _, payloads = _run(client, plan(**recipe), recipe, saved["mapping"])
    if _json(report) != raw:
        raise UserError("来源、范围或换色结果与预览不一致。请重新预览。")
    name = f"A_DNFModel_FX_{ticket[:12]}.NPK"
    target = dest / "offline"
    with tempfile.TemporaryDirectory(dir=dest) as temp:
        package = Path(temp) / name
        package.write_bytes(write_npk(payloads))
        actual = read_npk(package)
        if [e["path"] for e in actual] != [p for p, _ in payloads]:
            raise UserError("成包图层清单不符。")
        with package.open("rb") as f:
            for entry, (_, expected) in zip(actual, payloads):
                f.seek(entry["offset"])
                if f.read(entry["length"]) != expected:
                    raise UserError("成包内容与已逐帧检查的图层不符。")
        summary = dict(ticket=ticket, sha256=_sha(package.read_bytes()), package=str(target/name),
                       report=str(target/"validation.json"), changed_layers=len(actual),
                       readback=True, game_verified=False, installed=False)
        (Path(temp)/"validation.json").write_bytes(_json(dict(summary, checks=report["checks"])))
        if target.exists():
            _verify_folder(target, dest)
            for file in Path(temp).iterdir():
                if (target/file.name).read_bytes() != file.read_bytes():
                    raise UserError("同版本已有不同成品，已保留。请换用独立工作区。")
        else:
            Path(temp).rename(target)
    return summary
