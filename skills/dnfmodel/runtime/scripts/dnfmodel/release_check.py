"""Offline handoff checks. No networking, publication, installation or in-place changes."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import shutil

from . import audio, audio_events
from .common import UserError, emit, env


def _require(ok, reason):
    if not ok:
        raise UserError(reason)


def _read(path):
    return path.read_bytes()


def _json(path):
    return json.loads(_read(path).decode("utf-8-sig"))


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _hash(path):
    return _digest(_read(path))


def _save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False, allow_nan=False)


def _name(key):
    _require(isinstance(key, str) and re.fullmatch("[a-z0-9][a-z0-9_-]{0,79}", key)
             and not re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)\d", key), f"无效的独立编号 {key!r}。")
    return key


def _internal(name):
    path = name.replace("\\", "/").lower()
    _require(path.startswith("sounds/") and path.endswith(".ogg") and ":" not in path
             and not {"", ".", ".."}.intersection(path.split("/")), "非规范声音路径。")
    return path


def _unpack(path):
    from dnf_resources import read_npk
    table = {}
    with path.open("rb") as stream:
        for entry in read_npk(path):
            key = _internal(entry["path"])
            stream.seek(entry["offset"])
            data = stream.read(entry["length"])
            info = audio.ogg_info(data)
            _require(key not in table and len(data) == entry["length"] and info and info["seconds"],
                     f"{key} 重复或不是有效 Ogg Vorbis。")
            table[key] = dict(sha256=_digest(data), rate=info["rate"], channels=info["channels"], size=len(data))
    _require(table, "语音包为空。")
    return table


def _public(value):
    text = value.strip()
    _require(text and not re.search(r"(?i)[a-z]:[\\/]|file:|https?://|\\\\|/(?:users|home)/|[\x00-\x1f]", text),
             "试听标签或台词为空，或含本机路径、网址与控制符。")
    return text


def _clip_index(doc, table, *, dist=None, actor=None):
    seen, hashes, files = {}, set(), set()
    for clip in doc["clips"]:
        h = clip["sha256"]
        # Local production indexes may have a row per trigger. The deployed manifest is deduplicated.
        _require(clip["targets"] and (not dist or h not in hashes), "试听条目重复或遗漏 targets。")
        hashes.add(h)
        for t in clip["targets"]:
            key = _internal(t)
            _require(key not in seen and key in table and h == table[key]["sha256"], f"试听索引与 NPK 不符 {key}。")
            seen[key] = clip
        if dist:
            rel = clip["url"]
            file = (dist / rel).resolve()
            _require(rel.startswith(f"voices/{actor}/") and file.is_relative_to(dist / "voices" / actor)
                     and file.suffix == ".ogg" and file not in files
                     and file.stat().st_size == clip["size"] and _hash(file) == h, "试听文件越界、重复或内容错误。")
            files.add(file)
    _require(set(seen) == set(table), "试听索引遗漏包内路径。")
    return seen


def voice(root, row, out=None):
    """Expand shared clips before comparing, never compare two NPK wrappers for equality."""
    ident = _name(row["id"])
    package = root / row["package"]
    package_hash = _hash(package)
    _require(row.get("sha256", package_hash) == package_hash, "录音版本与签收包不一致。")
    table = _unpack(package)
    label_file = root / row["labels"] if row.get("labels") else next(
        (package.parent / name for name in ("逐条回读.json", "voice_labels.json", "manifest.json")
         if (package.parent / name).is_file()), None)
    index_file = root / row["index"] if row.get("index") else package.with_name("试听索引.json")
    indexed, index = {}, {}
    if index_file.is_file() or row.get("index"):
        index = _json(index_file)
        _require(index.get("sha256", package_hash) == package_hash, "试听索引不是本次签收包。")
        indexed = _clip_index(index, table)
    if label_file:
        data = _json(label_file)
        lines = data["lines"] if isinstance(data, dict) else data
    else:
        lines = [dict(record, path=name) for name, record in indexed.items()]
    labels, groups, pending = {}, defaultdict(list), []
    for line in lines:
        key = _internal(line.get("path") or line["target"])
        _require(key in table and key not in labels, f"台词目标缺失或重复 {key}。")
        target = table[key]
        _require(all(line.get(k, v) == v for k, v in target.items()), f"台词来源格式或内容不符 {key}。")
        label = _public(line.get("label") or line.get("title") or "")
        text = _public(line.get("transcript") or line.get("text") or "")
        if indexed:
            _require(indexed[key]["transcript"] == text, f"索引台词与逐条回读冲突 {key}。")
        state = line.get("speaker_status", row.get("speaker_status", "unrecorded"))
        _require(state in ("confirmed", "unrecorded", "uncertain"), f"错标或无效的声源状态 {key}。")
        if state != "confirmed":
            pending.append(dict(path=key, status=state))
        labels[key] = dict(path=key, label=label, transcript=text)
        if line.get("category"):
            labels[key]["category"] = _public(line["category"])
        groups[target["sha256"]].append(key)
    _require(set(labels) == set(table), "标签未覆盖所有 NPK 目标。")
    used, revisions = set(), row.get("captions", {})
    _require(set(revisions) <= set(groups), "台词修订引用的音频已变化。")
    for digest, keys in groups.items():
        texts = {labels[k]["transcript"] for k in keys}
        if digest in revisions:
            edit = revisions[digest]
            _require(set(edit["from"]) == texts and edit["reason"].strip(), "台词修订缺少听审依据或旧文本不符。")
            transcript = _public(edit["to"])
        else:
            _require(len(texts) == 1, "同一份录音出现不同台词或发声说明，请复听并登记 captions。")
            transcript = next(iter(texts))
        names = list(dict.fromkeys(labels[k]["label"] for k in keys))
        title = " / ".join(names)
        if len(keys) > 1:
            title += f"（联动 {len(keys)} 处）"
        if title in used:
            title += f" · {Path(keys[0]).stem}"
        _require(title not in used, "同名试听条目无法区分，请指定不同的中文名。")
        used.add(title)
        for key in keys:
            labels[key]["label"] = title
            labels[key]["transcript"] = transcript
    answer = dict(id=ident, package=package_hash, targets=len(table), clips=len(groups), linked=sum(
        len(paths) > 1 for paths in groups.values()), speaker_review=pending,
        coverage_checked=False, bundle_checked=False, preview_checked=False, captions=len(revisions))
    classes = row.get("classes") or index.get("classes")
    if classes:
        game = root / row["game"] if row.get("game") else audio._game_root()
        report = audio_events.check_packages(game, classes, [package],
                                             root / row["preserved"] if row.get("preserved") else None)
        _require(not (report["invalid_audio"] or report["duplicates"] or report["unexpected"]),
                 f"{ident} 原声采样率、声道、格式或目标不符。")
        _require(not report["active_partial_groups"], f"{ident} 已启用的随机或多段技能仍缺段，请复查 audio coverage。")
        answer.update(coverage_checked=True, covered=report["covered"], missing=report["remaining"],
                      complete=report["complete"], full_groups=report["full_groups"],
                      missing_candidates=len(report["missing_candidates"]), review_groups=len(report["review"]["groups"]))
    if row.get("bundle"):
        bundle = root / row["bundle"]
        _require(_unpack(bundle) == table, "复装包逐路径音频与签收包不符。")
        answer.update(bundle_checked=True, bundle_sha256=_hash(bundle))
    if row.get("manifest"):
        manifest = (root / row["manifest"]).resolve()
        _require(manifest.parent.name == ident and manifest.parents[1].name == "voices", "试听目录与角色不符。")
        doc = _json(manifest)
        _require(doc["skin_id"] == ident and doc["entry_count"] == len(table) and doc["clip_count"] == len(groups),
                 "试听清单角色或计数不符。")
        remote = _clip_index(doc, table, dist=manifest.parents[2], actor=ident)
        _require(all(remote[k].get("transcript") == v["transcript"] for k, v in labels.items()),
                 "实际试听清单台词缺失或变动。")
        _require(len({_public(c["label"]) for c in doc["clips"]}) == len(groups), "试听清单命名重复。")
        answer.update(preview_checked=True, manifest_sha256=_hash(manifest))
    if out:
        dest = out / "input" / ident
        dest.mkdir(parents=True)
        shutil.copyfile(package, dest / "voice.npk")
        _require(_hash(dest / "voice.npk") == package_hash, "拷贝过程中语音包发生变化。")
        _save(dest / "voice_labels.json", {"lines": list(labels.values())})
    return answer


def _rows(skins):
    rows = {s["id"]: s for s in skins}
    _require(len(rows) == len(skins), "目录有重复编号。")
    return rows


def catalog(root, spec):
    """Check the approved delta against two frozen official catalog snapshots."""
    old, new = (_json(root / spec[k]) for k in ("before", "after"))
    a, b = _rows(old["skins"]), _rows(new["skins"])
    additions, voices = spec.get("add", []), spec.get("voice_only", [])
    _require(additions or voices, "需列明本批新增或只改语音的编号。")
    _require(len(set(additions + voices)) == len(additions + voices), "本批角色编号重复。")
    _require(set(b) - set(a) == set(additions) and set(voices) <= set(a), "目录与本批名单不一致。")
    _require([key for key in b if key not in additions] == list(a), "原有条目被删除或重排。")
    without = lambda d, keys: {k: v for k, v in d.items() if k not in keys}
    _require(without(old, ("generated_at", "skins")) == without(new, ("generated_at", "skins")), "目录元信息发生变化。")
    codes = {str(x.get("share_code")) for x in a.values()}
    for key, entry in b.items():
        if key in additions:
            code = str(entry.get("share_code", ""))
            _require(re.fullmatch("[0-9]{6}", code) and code not in codes and entry.get("verified_ingame") is False,
                     f"{key} 口令无效、重复或离线包未标记为未实机。")
            codes.add(code)
            kinds = [x["kind"] for x in entry.get("extras", [])]
            _require(len(set(kinds)) == len(kinds), f"{key} 预览类型重复。")
            _require("全转职 Buff" not in entry.get("subtitle", ""), f"{key} 请注明实际 Buff 适用转职。")
        elif key in voices:
            _require(entry.get("voice_pack") and without(entry, ("voice_pack",)) == without(a[key], ("voice_pack",)),
                     f"{key} 超出语音更新范围。")
            original, changed = a[key].get("voice_pack") or {}, entry["voice_pack"]
            if original.get("manifest_url"):
                _require(changed.get("manifest_url") and original["manifest_url"] != changed["manifest_url"],
                         f"{key} 已有试听清单需要独立版本地址，防止旧字幕缓存。")
            if original.get("bundle_url") and original.get("bundle_sha256") != changed.get("bundle_sha256"):
                _require(changed.get("bundle_url") and original["bundle_url"] != changed["bundle_url"],
                         f"{key} 已改动的语音包不能占用旧下载地址。")
        else:
            _require(entry == a[key], f"{key} 混入本批以外的改动。")
    if "metrics_before" in spec or "metrics_after" in spec:
        m, n = (_json(root / spec[k]) for k in ("metrics_before", "metrics_after"))
        _require(without(m, ("skins",)) == without(n, ("skins",)) and set(n["skins"]) - set(m["skins"]) == set(additions)
                 and all(n["skins"].get(k) == v for k, v in m["skins"].items()), "指标文件存在越界改动。")
    return dict(existing=len(a), added=additions, voice_only=voices, metrics_checked="metrics_before" in spec)


def check(plan):
    try:
        path = Path(plan).resolve()
        root = path.parent
        raw = _read(path)
        data = json.loads(raw.decode("utf-8-sig"))
        _require(not set(data).difference({"batch", "watch", "voices", "previews", "catalog"}), "未知验收参数。")
        _require(any(data.get(k) for k in ("watch", "voices", "previews", "catalog")), "请指定离线核对范围。")
        tracked = {root / key: value for key, value in data.get("watch", {}).items()}
        tracked[path] = _digest(raw)

        def stable():
            for file, checksum in tracked.items():
                _require(_hash(file) == checksum, f"{file.name} 已变化。请按新的基线重新合并。")

        stable()
        out = None
        if "batch" in data:
            parent = env.LOCAL / "release-check"
            out = parent / _name(data["batch"])
            _require(not out.exists() and out.resolve().is_relative_to(env.WORK.resolve()), "请使用工作区中的新批次。")
            out.mkdir(parents=True, exist_ok=False)
        result = dict(verified_ingame=False, published=False, watch=len(tracked) - 1, output=str(out) if out else None)
        rows = data.get("voices", [])
        _rows(rows)
        result["voices"] = [voice(root, row, out) for row in rows]
        if data.get("catalog"):
            result["catalog"] = catalog(root, data["catalog"])
        from .release_check_preview import preview
        previews = data.get("previews", [])
        _rows(previews)
        result["previews"] = [preview(root, row, out, _name(row["id"])) for row in previews]
        stable()
        result["summary"] = (f"离线检查完成，{len(rows)} 套语音，{len(previews)} 条网页动画。"
                             "未实机、未发布。声源和范围待核项见报告。")
        if out:
            _save(out / "report.json", result)
        return result
    except (ValueError, KeyError, TypeError, OSError, IndexError, AttributeError) as exc:
        raise UserError(f"离线交接失败，检查本地文件及清单字段。{exc}") from exc


def cmd_check(a):
    result = check(a.plan)
    return emit(result, a.json, result["summary"])


def register(add):
    sp = add("release-check", cmd_check, "离线核对语音、网页动画与布丁酱目录改动，可导出独立交接副本")
    sp.add_argument("plan", help="本机验收计划 JSON，见 references/release-check.md")
    return sp
