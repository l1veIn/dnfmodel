"""`dnfmodel media`: what audio and video share — the class's sound map, file checks, replace/undo, costs, prices and
network settings for paid services, and the inbox for files made elsewhere.

Registered through cli.COMMAND_MODULES (``register(add)``). The work itself lives in audio.py, video.py and secrets.py;
this module only parses arguments and words the results for players.
"""
from __future__ import annotations

from pathlib import Path

from .common import UserError, emit, env, read_json, resolve_project, write_json

ACTIONS = ("map", "probe", "check", "undo", "revert", "remove", "history", "costs", "price", "net", "inbox")


def _pid(a, what="工程"):
    if not a.args:
        raise UserError(f"需要{what}：dnfmodel media {a.action} <工程> ...")
    return resolve_project(a.args[0])["id"]


def _arg(a, k, what):
    if len(a.args) <= k:
        raise UserError(f"需要{what}。")
    return a.args[k]


def _design(pid):
    from .audio import _design as design_of
    return design_of(pid)[1]


def probe(file):
    """Audio or picture/video: what the file is and what it still needs. Reads the file only."""
    path = Path(file)
    if not path.is_file():
        raise UserError(f"找不到文件 {file}")
    from . import audio, video
    with path.open("rb") as stream:
        head = stream.read(16)
    is_video = False
    if audio.audio_kind(head) not in ("mp3", "wav", "ogg", "flac"):  # those may carry cover art, which is not a video
        try:
            info = video.probe(path)
            is_video = True
        except Exception:  # noqa: BLE001  no picture: try it as audio
            is_video = False
    if not is_video:
        r = audio.probe_file(path)
        r["type"] = "audio"
        return r
    from .video import SPECS
    fits = []
    for kind, s in SPECS.items():
        w, h = s["size"]
        note = "可以" if info["width"] >= w * 0.5 and info["height"] >= h * 0.5 else "尺寸偏小，会放大发糊"
        fits.append(dict(kind=kind, label=s["label"], size=[w, h], note=note))
    return dict(type="video", file=path.name, **info, fits=fits,
                background="带透明通道" if info.get("alpha") else "没有透明通道：处理时会按纯色背景抠图（推荐洋红）")


def probe_text(r):
    if r["type"] == "audio":
        head = (f"{r['file']}：{r.get('container') or '未知格式'}，" +
                (f"{r.get('codec')} {r.get('rate')} Hz {r.get('channels')} 声道，{r.get('seconds')} 秒" if r["readable"] else f"读不出声音（{r.get('reason')}）"))
        tail = ("已经是游戏格式。" if r["game_format"] else "") + "导入后会：" + "；".join(r["steps"]) + "。"
        return head + "\n" + tail + (("\n" + r["fix"]) if r.get("fix") else "")
    lines = [f"{r['file']}：{r['width']}×{r['height']}" + (f"，{r['fps']:g} fps，{r['seconds']} 秒" if r.get("seconds") else "，静态图片")
             + f"，{r['background']}。"]
    lines += [f"- 做{x['label']}（{x['size'][0]}×{x['size'][1]}）：{x['note']}" for x in r["fits"]]
    return "\n".join(lines)


def _audio_has(design, ref):
    from . import audio
    data = audio.load_manifest(design)
    try:
        audio._match_slot(data, ref)
        return True
    except UserError as exc:
        return "对应多条" in str(exc)  # an ambiguous sound name is still audio: let audio.undo say which ones


def _latest(design):
    """'audio' or 'video', whichever has the newer op that can still be undone, or None."""
    from . import audio, video
    best = None
    for name, hist in (("audio", audio.load_manifest(design).get("history") or []), ("video", video.manifest(design).get("history") or [])):
        for h in reversed(hist):
            if h.get("op") != "undo" and not h.get("undone"):
                if best is None or (h.get("t") or "") >= best[1]:
                    best = (name, h.get("t") or "")
                break
    return best[0] if best else None


def undo(pid, ref=None, which=None):
    from . import audio, video
    design = _design(pid)
    if not which:
        which = ("audio" if _audio_has(design, ref) else "video") if ref else _latest(design)
    if not which:
        raise UserError("没有可以撤销的音频替换或演出打包。")
    return dict(kind=which, **(audio.undo(pid, ref) if which == "audio" else video.undo(pid, ref)))


def history(pid):
    from . import audio, video
    rows = [dict(kind="audio", **r) for r in audio.history(pid)] + [dict(kind="video", **r) for r in video.history(pid)]
    return sorted(rows, key=lambda r: r.get("t") or "")


def history_text(rows):
    words = {"set": "替换", "replace": "替换", "revert": "恢复原版", "undo": "撤销", "build": "打包", "remove": "移除"}
    lines = []
    for r in rows:
        what = r.get("slot") or (f"{r.get('item')} → {r.get('target') or ''}".rstrip(" →"))
        lines.append(f"{r.get('t', '')} {'音频' if r['kind'] == 'audio' else '演出'} {words.get(r['op'], r['op'])} {what}"
                     + ("（已撤销）" if r.get("undone") else ""))
    return "\n".join(lines) or "还没有替换记录。"


def costs(pid):
    from . import secrets
    return secrets.costs_summary(_design(pid))


def costs_text(r):
    cap = f"，上限 {r['cap_usd']:g} 美元" if r.get("cap_usd") is not None else ""
    policy = {"none": "不用付费服务", "ask": "每次问", "cap": "有上限"}.get(r.get("policy"), "还没问过")
    lines = [f"付费调用 {r['calls']} 次，估算合计 {r['estimated_usd']:g} 美元（玩家选择：{policy}{cap}）。"]
    if r["unestimated"]:
        lines.append(f"其中 {r['unestimated']} 次没有估价。")
    if r["failed"]:
        lines.append(f"另有 {r['failed']} 次失败，没有计入合计；是否收费以服务商账单为准。")
    lines.append(r["note"])
    return "\n".join(lines)


def _save(kind, key, value):
    path = env.STATE / "providers.json"
    data = read_json(path, {}) or {}
    data.setdefault(kind, {})[key] = value
    write_json(path, data)
    return value


def set_price(kind, provider, clear=False, **values):
    from . import secrets
    if kind not in ("audio", "video"):
        raise UserError("第一个参数是 audio 或 video。")
    path = env.STATE / "providers.json"
    prices = dict(((read_json(path, {}) or {}).get(kind, {}) or {}).get("prices") or {})
    if clear:
        prices.pop(provider, None)
    else:
        given = {k: float(v) for k, v in values.items() if v is not None}
        if not given:
            return dict(kind=kind, provider=provider, price=secrets.prices(kind, provider))
        if any(v < 0 for v in given.values()):
            raise UserError("单价不能是负数。")
        prices[provider] = dict(prices.get(provider) or {}, **given)
    _save(kind, "prices", prices)
    return dict(kind=kind, provider=provider, price=secrets.prices(kind, provider),
                note="单价由玩家按服务商当前价格填写，本工具不内置任何价格。估算只用于预算核对，实际以账单为准。")


def set_net(kind, **values):
    from . import secrets
    if kind not in ("audio", "video"):
        raise UserError("第一个参数是 audio 或 video。")
    given = {k: v for k, v in values.items() if v is not None}
    if given:
        path = env.STATE / "providers.json"
        net = dict(((read_json(path, {}) or {}).get(kind, {}) or {}).get("net") or {})
        net.update(given)
        _save(kind, "net", net)
    return dict(kind=kind, **secrets.net_policy(kind))


def cmd_media(a):
    from . import audio, video
    act = a.action
    if act == "map":
        r = audio.mapping(_pid(a), a.group)
        return emit(r, a.json, audio.mapping_text(r))
    if act == "probe":
        r = probe(_arg(a, 0, "文件路径：dnfmodel media probe <文件>"))
        return emit(r, a.json, probe_text(r))
    if act == "check":
        r = video.check(_pid(a), a.args[1] if len(a.args) > 1 else None)
        return emit(r, a.json, video.check_text(r))
    if act == "undo":
        r = undo(_pid(a), a.args[1] if len(a.args) > 1 else None, "audio" if a.audio else "video" if a.video else None)
        return emit(r, a.json, r["text"])
    if act == "revert":
        r = audio.revert(_pid(a), _arg(a, 1, "要恢复原版的音效：dnfmodel media revert <工程> <音效路径或文件名>"))
        return emit(r, a.json, r["text"])
    if act == "remove":
        r = video.remove(_pid(a), _arg(a, 1, "素材 ID：dnfmodel media remove <工程> <素材ID>"))
        return emit(r, a.json, r["text"])
    if act == "history":
        rows = history(_pid(a))
        return emit(rows, a.json, history_text(rows))
    if act == "costs":
        r = costs(_pid(a))
        return emit(r, a.json, costs_text(r))
    if act == "price":
        r = set_price(_arg(a, 0, "audio 或 video"), _arg(a, 1, "服务名，如 elevenlabs、command、comfyui"), a.clear,
                      usd_per_1k_chars=a.usd_per_1k_chars, usd_per_call=a.usd_per_call, usd_per_second=a.usd_per_second)
        shown = "、".join(f"{k}={v:g}" for k, v in r["price"].items()) or "未设置"
        return emit(r, a.json, f"{r['kind']} {r['provider']} 单价：{shown}。" + (r.get("note") or ""))
    if act == "net":
        r = set_net(_arg(a, 0, "audio 或 video"), retries=a.retries, timeout=a.timeout, backoff=a.backoff)
        return emit(r, a.json, f"{r['kind']}：失败最多重试 {r['retries']} 次，每次等 {r['timeout']:g} 秒，间隔从 {r['backoff']:g} 秒起翻倍。")
    if act == "inbox":
        r = video.inbox(_pid(a), a.kind)
        return emit(r, a.json, video.inbox_text(r))
    raise UserError(f"未知操作 {act}")


def register(add):
    sp = add("media", cmd_media, "配音和演出的共用操作：音效对照表、文件检查、撤销、费用、单价和收件箱")
    sp.add_argument("action", choices=ACTIONS, help="map 音效对照表；probe 检查文件；check 检查演出素材；undo 撤销；revert 音效恢复原版；"
                    "remove 移除演出素材；history 记录；costs 付费记录；price 单价；net 重试和超时；inbox 收件箱导入")
    sp.add_argument("args", nargs="*", help="工程，以及音效、素材 ID 或文件")
    sp.add_argument("--group", help="map：只看一组（voice 语音、attack_sfx 攻击音效、skill_sfx 技能音效、hurt 受击音效）")
    sp.add_argument("--kind", choices=["buff", "cutin", "still", "closeup"], help="inbox：只处理一种")
    sp.add_argument("--audio", action="store_true", help="undo：只撤销音频")
    sp.add_argument("--video", action="store_true", help="undo：只撤销演出")
    sp.add_argument("--usd-per-1k-chars", type=float, help="price：每千字符美元")
    sp.add_argument("--usd-per-call", type=float, help="price：每次调用美元")
    sp.add_argument("--usd-per-second", type=float, help="price：每秒美元")
    sp.add_argument("--clear", action="store_true", help="price：删除这个服务的单价")
    sp.add_argument("--retries", type=int, help="net：失败后最多重试几次（0–5）")
    sp.add_argument("--timeout", type=float, help="net：每次请求最多等几秒")
    sp.add_argument("--backoff", type=float, help="net：第一次重试前等几秒，之后翻倍")
    return sp
