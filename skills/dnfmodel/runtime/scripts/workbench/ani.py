"""Read-only ANI catalogue and exact IMG frames, with bounded local caches.

ANI timing/transforms and explicit ALS events are generated separately. This
module does not infer them, rebuild character art, or write game resources.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from functools import lru_cache
import io
import hashlib
import json
import math
from pathlib import Path
import sys
import re
import sqlite3
import struct
import threading
import zlib
from urllib.parse import urlencode

from PIL import Image
from dnf_paths import GAME

try:
    from opencc import OpenCC
    _converter = OpenCC("t2s")
except (ImportError, OSError, ValueError):
    _converter = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dnfmodel_env import WORK as ROOT, TOOL  # noqa: E402  ROOT is the player workspace; code lives under TOOL
DATA = ROOT / "output/ani_workbench_v01"
OVERLAY = ROOT / "output/ani_workbench_v02/skills.json"
if (ROOT / "output/ani_workbench_v03/skills.json").is_file():
    OVERLAY = ROOT / "output/ani_workbench_v03/skills.json"
KB = ROOT / "kb/kb.sqlite"
DORO = ROOT / "design/doro_orange_effects"
DORO_SCENES = tuple(DORO / "workbench" / f"ani_{name}.json" for name in ("missile", "rain", "candy"))
ROLES = {
    "gunner_at": dict(project="claude", design="claude_gunner", label="女枪手 · Claude 大小姐"),
    "swordman_at": dict(project="dragon", design="gpt_dragon_slayer_v03", label="女鬼剑 · GPT 龙娘"),
    "mage": dict(project="whale", design="fatfish_whale_maid", label="女法师 · 鲸鱼娘"),
}
SOURCES = {"official", "claude", "dragon", "whale", "doro", "installed", "patched"}
MAX_PAYLOAD = 128 * 1024 * 1024
MAX_PIXELS = 16_777_216
_lock = threading.RLock()
_catalogue = None
_overlay_cache = None


class _Bounded:
    def __init__(self, count, byte_limit):
        self.count, self.byte_limit = count, byte_limit
        self.items = OrderedDict()
        self.bytes = 0

    def get(self, key):
        hit = self.items.pop(key, None)
        if hit is not None:
            self.items[key] = hit
            return hit[0]
        return None

    def put(self, key, value, size):
        previous = self.items.pop(key, None)
        if previous:
            self.bytes -= previous[1]
        if size > self.byte_limit:
            return value
        self.items[key] = value, size
        self.bytes += size
        while len(self.items) > self.count or self.bytes > self.byte_limit:
            _, (_, old_size) = self.items.popitem(last=False)
            self.bytes -= old_size
        return value

    def clear(self):
        self.items.clear()
        self.bytes = 0


_readers = _Bounded(4, 64 * 1024 * 1024)
_pictures = _Bounded(128, 24 * 1024 * 1024)
_indexes = _Bounded(16, 32 * 1024 * 1024)
_headers = _Bounded(32, 16 * 1024 * 1024)
_geometries = _Bounded(24, 12 * 1024 * 1024)
_icons = _Bounded(256, 8 * 1024 * 1024)
_workspace_images = _Bounded(16, 16 * 1024 * 1024)
_workspace_shapes = _Bounded(4, 2 * 1024 * 1024)


def reset():
    """Drop only this module's bounded caches, e.g. after regenerating data."""
    global _catalogue, _overlay_cache
    with _lock:
        _catalogue = None
        _overlay_cache = None
        _readers.clear()
        _pictures.clear()
        _indexes.clear()
        _headers.clear()
        _geometries.clear()
        _icons.clear()
        _workspace_images.clear()
        _workspace_shapes.clear()
        _official.cache_clear()
        _configuration.cache_clear()
        _outfit_layers.cache_clear()
        _animation_json.cache_clear()
        _simplified.cache_clear()


def _token(path):
    path = Path(path)
    stat = path.stat()
    return str(path.resolve()), stat.st_size, stat.st_mtime_ns


def _role(role):
    if role not in ROLES:
        raise ValueError("Unsupported ANI role; choose gunner_at, swordman_at or mage")
    return role


def _integer(value, name, minimum=0, maximum=None):
    if isinstance(value, bool) or not re.fullmatch(r"\d+", str(value)):
        raise ValueError(f"{name} must be a nonnegative integer")
    value = int(value)
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{name} is outside the allowed range")
    return value


@lru_cache(maxsize=4096)
def _simplified(value):
    # Archive names are mostly ASCII. Avoid running a conversion trie over
    # thousands of unchanged paths on each catalogue search.
    return _converter.convert(value) if _converter is not None and re.search(r"[\u3400-\u9fff]", value) else value


def _search_text(value):
    return _simplified(str(value)).casefold()


def _display_skill(skill):
    result = dict(skill)
    original = skill.get("originalName", skill.get("name", ""))
    if isinstance(original, str):
        result.update(originalName=original, name=_simplified(original), displayName=_simplified(original))
    if isinstance(skill.get("name2"), str) and skill["name2"]:
        result.update(originalName2=skill.get("originalName2", skill["name2"]), name2=_simplified(skill["name2"]))
    description = skill.get("originalDescription", skill.get("description"))
    if isinstance(description, str):
        result.update(originalDescription=description, description=_simplified(description))
    if isinstance(skill.get("composition"), dict):
        result["composition"] = _display_named(skill["composition"])
    for key in ("presentationOptions", "summons"):
        if isinstance(skill.get(key), list):
            result[key] = [_display_named(item) if isinstance(item, dict) else item for item in skill[key]]
    return result


def _display_named(record):
    result = dict(record)
    original = record.get("originalName", record.get("name"))
    if isinstance(original, str):
        result.update(originalName=original, name=_simplified(original), displayName=_simplified(original))
    return result


def _display_role(record):
    result = _display_named(record)
    if isinstance(record.get("jobs"), list):
        result["jobs"] = [_display_named(job) if isinstance(job, dict) else _simplified(job) if isinstance(job, str) else job
                          for job in record["jobs"]]
    if isinstance(record.get("growtypeNames"), dict):
        original = record.get("originalGrowtypeNames", record["growtypeNames"])
        result["originalGrowtypeNames"] = dict(original)
        result["growtypeNames"] = {key: _simplified(value) if isinstance(value, str) else value for key, value in original.items()}
    return result


def _clean_path(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 700:
        raise ValueError("Invalid ANI image path")
    value = value.replace("\\", "/").strip().lower()
    if value.startswith("/") or ":" in value or "\0" in value or any(x in {"", ".", ".."} for x in value.split("/")):
        raise ValueError("ANI image paths must be archive-relative")
    if not value.endswith(".img"):
        raise ValueError("ANI frame access requires an IMG reference")
    return value if value.startswith("sprite/") else "sprite/" + value


def _template(path):
    result = re.sub(r"%0?([1-6])?d", lambda m: "0" * int(m.group(1) or 1), path)
    if "%" in result:
        raise ValueError("Unsupported IMG template; only default numeric substitutions are supported")
    return result


def _doro_tokens():
    return tuple(_token(path) for path in DORO_SCENES if path.is_file())


@lru_cache(maxsize=4)
def _doro_data(tokens):
    presentations, animations = {}, {}
    for path, size, _ in tokens:
        if size > 256 * 1024:
            raise ValueError("Doro preview record exceeds 256 KiB")
        data = json.loads(Path(path).read_text("utf-8"))
        skill = data["skill"]
        if skill in presentations or not re.fullmatch(r"skill_[a-f0-9]{24}", skill):
            raise ValueError("Invalid or repeated Doro skill id")
        options = data["presentations"]
        ids = [option["id"] for option in options]
        if len(ids) != len(set(ids)) or any(not re.fullmatch(r"doro-[a-z0-9-]+", id) for id in ids):
            raise ValueError("Invalid or repeated Doro presentation id")
        presentations[skill] = [dict(option, comparisonSource="doro") for option in options]
        for animation in data.get("animations", []):
            id = animation["id"]
            if id in animations or not re.fullmatch(r"doro_[a-z0-9_]+", id):
                raise ValueError("Invalid or repeated Doro animation id")
            for frame in animation["frames"]:
                if frame.get("imagePath"):
                    _clean_path(frame["imagePath"])
            animations[id] = dict(animation, role="mage")
    return presentations, animations


def _catalog_data():
    global _catalogue
    path = DATA / "catalog.json"
    if not path.is_file():
        return {}, {}, {r: set() for r in ROLES}
    base_token = _token(path)
    overlay, _ = _overlay_data()
    extra_folder = OVERLAY.parent / "animations"
    doro_tokens = _doro_tokens()
    token = (base_token, _token(OVERLAY) if OVERLAY.is_file() else None,
             _token(extra_folder) if extra_folder.is_dir() else None, doro_tokens)
    if _catalogue and _catalogue[0] == token:
        return _catalogue[1:]
    if base_token[1] > 64 * 1024 * 1024:
        raise ValueError("ANI catalogue exceeds the supported size")
    data = json.loads(path.read_text("utf-8"))
    rows = data.get("entries", data.get("items", []))
    if not isinstance(rows, list):
        raise ValueError("ANI catalogue entries must be a list")
    original_by_id = {r.get("id"): r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)}
    sources, source_issues = _catalog_sources(data, overlay)
    data = dict(data, sources=sources)
    extras, extra_issues = _extra_entries(data, overlay, original_by_id)
    _, doro_animations = _doro_data(doro_tokens)
    rows = rows + extras
    data = dict(data, entries=rows, extraAnimationIssues=source_issues + extra_issues)
    by_id, allowed = {}, {r: set() for r in ROLES}
    for row in rows:
        if not isinstance(row, dict) or row.get("role") not in ROLES or not isinstance(row.get("id"), str):
            continue
        by_id[row["id"]] = row
        for image in row.get("images", []):
            if isinstance(image, dict):
                image = image.get("path", image.get("imagePath"))
            try:
                clean = _clean_path(image)
                allowed[row["role"]].update((clean, _template(clean)))
            except ValueError:
                continue  # Unsupported declarations stay visible in the catalogue's issues.
    for id, animation in doro_animations.items():
        if id in by_id:
            raise ValueError("Doro preview animation collides with the historical catalogue")
        by_id[id] = dict(id=id, role="mage", entryOrigin="doro-preview")
        for frame in animation["frames"]:
            if frame.get("imagePath"):
                clean = _clean_path(frame["imagePath"])
                allowed["mage"].update((clean, _template(clean)))
    _catalogue = (token, data, by_id, allowed)
    return data, by_id, allowed


def _catalog_sources(data, overlay):
    """Keep each historical source separate, including its content hash."""
    sources = [dict(s) for s in data.get("sources", []) if isinstance(s, dict)]
    known = {s.get("id", s.get("sourceId")): s for s in sources}
    issues = []
    for source in overlay.get("sources", []):
        if not isinstance(source, dict):
            continue
        id = source.get("id", source.get("sourceId"))
        sha = source.get("sha256", source.get("sourceSha256"))
        old = known.get(id)
        if old is not None:
            old_sha = old.get("sha256", old.get("sourceSha256"))
            if sha and old_sha and sha != old_sha:
                issues.append(dict(code="source_identity_mismatch", sourceId=id,
                                   message="Overlay cannot replace the hash of a historical source."))
            continue
        if not isinstance(id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", id) or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            issues.append(dict(code="source_identity_invalid", sourceId=id,
                               message="Additional historical sources require an id and SHA-256."))
            continue
        item = dict(source, id=id, sha256=sha)
        sources.append(item)
        known[id] = item
    return sources, issues


def _extra_file(id):
    folder = (OVERLAY.parent / "animations").resolve()
    path = (folder / (id + ".json")).resolve()
    if not re.fullmatch(r"ani_[0-9a-f]{24}", id) or path.parent != folder:
        raise ValueError("Invalid extra animation id/path")
    return path


def _extra_entries(data, overlay, original_by_id):
    declared = overlay.get("extraAnimations", [])
    if not isinstance(declared, list) or len(declared) > 4096:
        raise ValueError("Invalid or oversized extra animation declaration")
    sources = {s.get("id", s.get("sourceId")) for s in data.get("sources", []) if isinstance(s, dict)}
    valid, issues, seen, byte_total = [], [], set(), 0
    for entry in declared:
        try:
            if not isinstance(entry, dict) or entry.get("role") not in ROLES or entry.get("sourceId") not in sources:
                raise ValueError("Extra animation has an unknown role/source")
            id, role, source_id, archive_path = (entry.get(k) for k in ("id", "role", "sourceId", "path"))
            if not isinstance(archive_path, str) or not archive_path.lower().endswith(".ani"):
                raise ValueError("Extra animation requires an archive ANI path")
            normalized = archive_path.replace("\\", "/").lower()
            if normalized.startswith("/") or ":" in normalized or any(p in {"", ".", ".."} for p in normalized.split("/")):
                raise ValueError("Extra animation archive path is unsafe")
            expected = "ani_" + hashlib.sha256((source_id + "|" + role + "|" + normalized).encode("utf-8")).hexdigest()[:24]
            if id != expected:
                raise ValueError("Extra animation id does not match its source/role/path")
            if id in original_by_id:
                old = original_by_id[id]
                if any(old.get(k) != entry.get(k) for k in ("role", "sourceId", "path")):
                    raise ValueError("Extra animation collides with a different v01 identity")
                continue  # Existing v01 data always wins, without an override.
            if id in seen:
                raise ValueError("Duplicate extra animation id")
            file = _extra_file(id)
            if not file.is_file():
                raise ValueError("Extra animation file is missing")
            file_token = _token(file)
            byte_total += file_token[1]
            if byte_total > 32 * 1024 * 1024:
                raise ValueError("Extra animation validation exceeds the 32 MiB aggregate limit")
            animation = _animation_json(file_token)
            if any(animation.get(k) != entry.get(k) for k in ("id", "role", "path", "sourceId")):
                raise ValueError("Extra animation file identity differs from its declaration")
            declared_images, actual_images = set(), set()
            for image in entry.get("images", []):
                try:
                    declared_images.add(_clean_path(image))
                except ValueError:
                    pass
            for frame in animation.get("frames", []):
                try:
                    actual_images.add(_clean_path(frame.get("imagePath")))
                except (ValueError, AttributeError):
                    pass
            if actual_images != declared_images:
                raise ValueError("Extra animation images differ from the actual frame references")
            valid.append(dict(entry, entryOrigin="overlay-extra"))
            seen.add(id)
        except (ValueError, KeyError, OSError, TypeError) as error:
            issues.append(dict(id=entry.get("id") if isinstance(entry, dict) else None,
                               code="extra_animation_unavailable", message=str(error)))
    return valid, issues


def _overlay_data():
    """Independent presentation annotations; never replace the v01 records."""
    global _overlay_cache
    if not OVERLAY.is_file():
        return {}, {}
    token = _token(OVERLAY)
    if _overlay_cache and _overlay_cache[0] == token:
        return _overlay_cache[1:]
    if token[1] > 32 * 1024 * 1024:
        raise ValueError("Skill presentation overlay exceeds the 32 MiB limit")
    data = json.loads(OVERLAY.read_text("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("skills", []), list):
        raise ValueError("Invalid skill presentation overlay")
    rows = {(s["id"], s["role"]): s for s in data.get("skills", [])
            if isinstance(s, dict) and isinstance(s.get("id"), str) and s.get("role") in ROLES}
    _overlay_cache = token, data, rows
    return data, rows


def _skill_record(skill, role):
    role = _role(role)
    data, _, _ = _catalog_data()
    if not isinstance(skill, str) or len(skill) > 160:
        raise ValueError("Skill must be a catalogue record id")
    row = next((s for s in data.get("skills", []) if s.get("id") == skill and s.get("role") == role), None)
    if row is None:
        raise ValueError("Unknown skill id for the selected role")
    return row


def _finite_number(value):
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _composition_playable(composition, role):
    """A visible preview needs an explicit timed track, not legacy ANI links."""
    if not isinstance(composition, dict) or not isinstance(composition.get("tracks"), list):
        return False
    _, by_id, _ = _catalog_data()
    for track in composition["tracks"]:
        if not isinstance(track, dict):
            continue
        animation_id = track.get("animationId")
        entry = by_id.get(animation_id) if isinstance(animation_id, str) else None
        if not entry or entry.get("role") != role:
            continue
        if track.get("sourceId") and entry.get("sourceId") and track["sourceId"] != entry["sourceId"]:
            continue
        start, end = (_finite_number(track.get(key)) for key in ("startMs", "endMs"))
        if start is None or end is None or start < 0 or end <= start or end > 600000:
            continue
        if any(_finite_number(track.get(key)) is None for key in ("x", "y", "z")):
            continue
        return True
    return False


def _merge_skill(skill, with_icon=True):
    overlay, rows = _overlay_data()
    incoming = rows.get((skill["id"], skill["role"]))
    result = dict(skill)
    problems = []
    if incoming and ((incoming.get("sourceId") and skill.get("sourceId") and incoming["sourceId"] != skill["sourceId"])
                     or (incoming.get("skillId") is not None and skill.get("skillId") is not None and incoming["skillId"] != skill["skillId"])):
        incoming = None
        problems.append(dict(code="overlay_identity_mismatch", message="Presentation source/skill identity differs from the historical registry."))
    if incoming:
        # In particular, do not merge animationIds, status, sourceId or
        # bindingEvidence: a presentation candidate is not a new binding.
        for key in ("kind", "growtypes", "commonSkill", "learnableGrowtypes", "icon", "composition", "presentationOptions", "performanceStatus", "summons", "description", "requiredLevel"):
            if key in incoming:
                result[key] = incoming[key]
        result["originalGrowtypes"] = skill.get("growtypes", [])
        result["presentationEvidence"] = incoming.get("evidence", [])
        if "evidence" not in result:
            result["evidence"] = incoming.get("evidence", [])
    result.setdefault("kind", "unknown")
    result.setdefault("composition", None)
    result.setdefault("summons", [])
    result["presentationReady"] = bool(incoming)
    result["previewable"] = bool(incoming and result["kind"] == "active"
                                 and _composition_playable(result["composition"], skill["role"]))
    if skill["role"] == "mage":
        options, _ = _doro_data(_doro_tokens())
        doro = options.get(skill["id"], [])
        if doro:
            result["presentationOptions"] = [*result.get("presentationOptions", []), *doro]
            if not result["previewable"] and _composition_playable(doro[0], "mage"):
                result.update(composition=doro[0], previewable=True, presentationReady=True)
    result["presentationIssues"] = list(incoming.get("issues", [])) + problems if incoming else problems
    result["presentationSource"] = dict(schemaVersion=overlay.get("schemaVersion", 2),
                                      sourceId=overlay.get("sourceId"), independentOverlay=True)
    if with_icon:
        result["icon"] = _icon_metadata(result)
        if result["icon"].get("available"):
            result["iconUrl"] = result["icon"]["url"]
    return _display_skill(result)


def _icon_metadata(skill):
    raw = skill.get("icon")
    result = dict(raw) if isinstance(raw, dict) else {}
    image_path = result.get("imagePath", result.get("path"))
    image_index = result.get("imageIndex", result.get("index"))
    try:
        path = _clean_path(image_path)
        if "%" in path:
            raise ValueError("Skill icons require a concrete IMG reference")
        index = _integer(image_index, "icon index", 0, 9999)
        package = _official(path, _token(KB)) if KB.is_file() else None
        if package is None:
            raise ValueError("Skill icon is absent from the current official resource index")
        header = _header_geometry(package, path)
        if index >= header["count"]:
            raise ValueError("Skill icon index is outside the official IMG frame table")
        result.update(header["frames"][index])
        result.update(available=True, resolvedPath=path, imagePath=image_path, imageIndex=index,
                      package=package.name, source="official", frameCount=header["count"],
                      url="/api/ani/icon?" + urlencode(dict(skill=skill["id"], role=skill["role"])))
    except (ValueError, KeyError, OSError, NotImplementedError, IndexError, struct.error) as error:
        result.update(available=False, source="official", diagnostics=[dict(code="icon_unavailable", message=str(error))])
    return result


def presentation(skill, role="gunner_at"):
    """One allowlisted skill and its evidence-backed presentation annotations."""
    with _lock:
        result = _merge_skill(_skill_record(skill, role))
        return dict(result, schemaVersion=result["presentationSource"]["schemaVersion"])


def trace(skill, role="gunner_at", presentation=""):
    """Actor ANI steps on the selected preview clock, without merging IMG ids.

    This supplements the browser's actual loaded graph. ALS children remain
    separate source records; this endpoint does not pretend to execute NUT.
    """
    with _lock:
        record = _merge_skill(_skill_record(skill, role), with_icon=False)
        candidates = [record.get("composition"), *record.get("presentationOptions", [])]
        selected = next((p for p in candidates if isinstance(p, dict) and
                         (not presentation or p.get("id") == presentation)), None)
        if selected is None:
            raise ValueError("Unknown presentation for the selected skill")
        catalogue, by_id, _ = _catalog_data()
        entries, evidence, issues = [], [], []
        for order, track in enumerate(selected.get("tracks", [])):
            if not isinstance(track, dict) or track.get("role") != "actor":
                continue
            id = track.get("animationId")
            item = by_id.get(id)
            if not item or item.get("role") != role:
                issues.append(dict(code="trace_animation_unavailable", animationId=id))
                continue
            if track.get("sourceId") and item.get("sourceId") and track["sourceId"] != item["sourceId"]:
                issues.append(dict(code="trace_source_mismatch", animationId=id))
                continue
            start, end = (_finite_number(track.get(key)) for key in ("startMs", "endMs"))
            if start is None or end is None or start < 0 or end < start or end > 600000:
                issues.append(dict(code="trace_time_unresolved", animationId=id))
                continue
            if any(_finite_number(track.get(key)) is None for key in ("x", "y", "z")):
                issues.append(dict(code="trace_coordinate_unresolved", animationId=id))
                continue
            if start == end:
                issues.append(dict(code="trace_instantaneous_manual_only", animationId=id))
            raw = animation(id)
            frames = raw.get("frames", [])
            if not frames:
                continue
            delays = [_finite_number(frame.get("delayMs")) for frame in frames]
            missing = [delay is None or delay < 0 for delay in delays]
            durations = [0 if absent else delay for delay, absent in zip(delays, missing)]
            starts, known, duration, source_known = [], [], 0, True
            for delay, absent in zip(durations, missing):
                starts.append(duration)
                duration += delay
                source_known = source_known and not absent
                known.append(source_known)
            loop_range = raw.get("loopRange") or (raw.get("loop") if isinstance(raw.get("loop"), dict) else {})
            def marker(value, default, low):
                number = _finite_number(value)
                return max(low, min(len(frames) - 1, int(number if number is not None else default)))
            first = marker(loop_range.get("startFrame", loop_range.get("start", raw.get("loopStart"))), 0, 0)
            last = marker(loop_range.get("endFrame", loop_range.get("end", raw.get("loopEnd"))), len(frames) - 1, first)
            loop_start, loop_end = starts[first], starts[last] + durations[last]
            looping = track.get("loop") is True or (_finite_number(track.get("repeat")) or 1) > 1
            track_id = track.get("id", f"track-{order}")
            source_id = raw.get("sourceId", item.get("sourceId", record.get("sourceId")))
            evidence.append(dict(trackId=track_id, animationId=id, sourceId=source_id,
                                 aniPath=raw.get("path", item.get("path")), rawSha256=raw.get("rawSha256"),
                                 sourceEvidence=track.get("sourceEvidence", []),
                                 animationEvidence=item.get("sourceEvidence", item.get("evidence", [])),
                                 layerEvents=raw.get("layerEvents", []),
                                 animationUrl="/api/ani/animation?" + urlencode(dict(id=id))))
            if any(missing):
                issues.append(dict(code="trace_missing_delay_preview_zero", animationId=id,
                                   message="Missing DELAY remains null in rawDelayMs; preview clock uses 0ms explicitly."))
            def append(index, local_time, cycle):
                if len(entries) >= 30000:
                    return False
                frame = frames[index]
                global_time = start + local_time
                if (end > start and global_time >= end) or (end == start and local_time != 0):
                    return True
                value = frame.get("imageIndex")
                img_index = int(value) if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
                entries.append(dict(key=f"{order}:{track_id}:{cycle}:{index}", trackId=track_id,
                                    animationId=id, aniPath=raw.get("path", item.get("path")), aniFrameIndex0=index,
                                    imgPath=frame.get("imagePath"), imgIndex0=img_index,
                                    imgIndex1=img_index + 1 if img_index is not None else None,
                                    localTimeMs=local_time, frameStartMs=starts[index], globalTimeMs=global_time,
                                    cycle=cycle, sourceId=source_id, rawDelayMs=frame.get("delayMs"),
                                    delayMissing=missing[index], delayMs=durations[index],
                                    sourceTimeKnown=known[index] and (cycle == 0 or source_known)))
                return True
            initial = range(last + 1) if looping and loop_end > loop_start else range(len(frames))
            for index in initial:
                if not append(index, starts[index], 0):
                    break
            if looping and loop_end > loop_start:
                cycle, base = 1, loop_end
                while start + base < end and len(entries) < 30000:
                    for index in range(first, last + 1):
                        if not append(index, base + starts[index] - loop_start, cycle):
                            break
                    cycle += 1
                    base += loop_end - loop_start
        if len(entries) >= 30000:
            issues.append(dict(code="trace_limit", message="Trace is limited to 30000 actor occurrences."))
        entries.sort(key=lambda entry: entry["globalTimeMs"])
        return dict(schemaVersion=1, role=role, skill=skill, presentation=selected.get("id"),
                    entries=entries, evidence=evidence, issues=issues, sources=catalogue.get("sources", []),
                    timeBasis="preview-clock-missing-delay-zero", indexConvention=dict(aniFrameIndex0="0-based ANI step", imgIndex0="0-based IMG index", imgIndex1="1-based tool frame"),
                    scope="declared-actor-tracks; actual browser graph also includes separately timed ALS children")


def icon(skill, role="gunner_at"):
    """The registered skill's official icon crop, with original size and alpha."""
    with _lock:
        row = _merge_skill(_skill_record(skill, role))
        meta = row["icon"]
        if not meta.get("available"):
            raise ValueError(meta.get("diagnostics", [{"message": "Skill has no readable icon"}])[0]["message"])
        path, index = meta["resolvedPath"], meta["imageIndex"]
        package = _official(path, _token(KB))
        key = _token(package), path, index
        hit = _icons.get(key)
        if hit is None:
            picture, _ = _decode(package, path, index)
            hit = _png(picture)
            _icons.put(key, hit, len(hit))
        return hit


def catalog(role="gunner_at", q="", category="", offset=0, limit=60, include_metadata=True):
    role = _role(role)
    offset, limit = _integer(offset, "offset"), _integer(limit, "limit", 1, 200)
    if not isinstance(q, str) or len(q) > 160 or not isinstance(category, str) or len(category) > 40:
        raise ValueError("Invalid catalogue filter")
    if not isinstance(include_metadata, bool):
        raise ValueError("include_metadata must be boolean")
    with _lock:
        data, by_id, _ = _catalog_data()
        rows = [r for r in by_id.values() if r["role"] == role and r.get("entryOrigin") != "doro-preview"]
        categories = sorted({r.get("category", "") for r in rows})
        if category and category != "all":
            rows = [r for r in rows if r.get("category") == category]
        query = _search_text(q.strip())
        if query:
            matching_skills = [s for s in data.get("skills", []) if s.get("role") == role and
                               query in _search_text(" ".join(str(s.get(k, "")) for k in ("name", "originalName", "name2", "path")))]
            matching_animations = {id for s in matching_skills for id in s.get("animationIds", [])}
            rows = [r for r in rows if r["id"] in matching_animations or query in
                    _search_text(" ".join(str(r.get(k, "")) for k in ("name", "path", "groupName", "group", "skillIds")))]
        items = rows[offset:offset + limit]
        result = dict(ready=bool(data), schemaVersion=data.get("schemaVersion", 1), role=role,
                      project=ROLES[role]["project"], items=items, entries=items, total=len(rows),
                      offset=offset, limit=limit, categories=categories)
        if include_metadata:
            overlay, _ = _overlay_data()
            result.update(roles=data.get("roles") or [dict(role=k, **v) for k, v in ROLES.items()],
                          skills=[_merge_skill(s) for s in data.get("skills", []) if s.get("role") == role],
                          scenes=[s for s in data.get("scenes", []) if s.get("role") == role],
                          sources=data.get("sources", []), coverage=data.get("coverage", {}),
                          presentationRoles=[_display_role(r) for r in overlay.get("roles", []) if isinstance(r, dict)],
                          presentationCoverage=overlay.get("coverage", {}), extraAnimationIssues=data.get("extraAnimationIssues", []),
                          notes=data.get("notes", []) if data else ["ANI 数据尚未生成，请稍后刷新。"])
        return result


@lru_cache(maxsize=32)
def _animation_json(token):
    if token[1] > 8 * 1024 * 1024:
        raise ValueError("Single ANI record exceeds the supported size")
    return json.loads(Path(token[0]).read_text("utf-8"))


def animation(id):
    with _lock:
        _, by_id, _ = _catalog_data()
        if not isinstance(id, str) or id not in by_id:
            raise ValueError("Unknown ANI id")
        if by_id[id].get("entryOrigin") == "doro-preview":
            return dict(_doro_data(_doro_tokens())[1][id])
        path = (DATA / "animations" / (id + ".json")).resolve()
        if path.parent != (DATA / "animations").resolve():
            raise ValueError("ANI data file has an invalid id")
        if not path.is_file() and by_id[id].get("entryOrigin") == "overlay-extra":
            path = _extra_file(id)
        if not path.is_file():
            raise ValueError("ANI data file is missing or has an invalid id")
        data = _animation_json(_token(path))
        if data.get("id") != id or data.get("role") != by_id[id]["role"]:
            raise ValueError("ANI file identity differs from the catalogue")
        if by_id[id].get("entryOrigin") == "overlay-extra" and any(data.get(k) != by_id[id].get(k) for k in ("path", "sourceId")):
            raise ValueError("Extra ANI source/path identity differs from the catalogue")
        # ALS layerAnimations/layerEvents and all declared transforms pass through;
        # children are fetched lazily by their separately allowlisted ids.
        return dict(data)


def _authorized(path, role):
    clean = _clean_path(path)
    _, _, allowed = _catalog_data()
    if clean not in allowed[role]:
        raise ValueError("IMG is not referenced by this role's ANI catalogue")
    return _template(clean)


def _source(source, role):
    if source not in SOURCES:
        raise ValueError("Unknown ANI comparison source")
    if source in {"patched", "installed"} or source == "doro" and role == "mage":
        return source
    if source != "official" and source != ROLES[role]["project"]:
        raise ValueError("Patch source does not belong to the selected role")
    return source


@contextmanager
def _connection():
    con = sqlite3.connect(f"file:{KB}?mode=ro", uri=True)
    try:
        yield con
    finally:
        con.close()


@lru_cache(maxsize=1024)
def _official(path, kb_token):
    if GAME is None:
        return None
    with _connection() as con:
        row = con.execute("select n.name from img i join npk n on n.id=i.npk where i.path=? and lower(n.name) like 'sprite%' order by n.name limit 1", (path,)).fetchone()
    if not row:
        return None
    name = row[0]
    result = (GAME / name).resolve()
    if Path(name).name != name or result.parent != GAME.resolve():
        raise ValueError("Resource index contains an unsafe package name")
    return result if result.is_file() else None


def _entries(token):
    hit = _indexes.get(token)
    if hit is not None:
        return hit
    from dnf_resources import read_npk
    rows = {r["path"].replace("\\", "/").lower(): r for r in read_npk(Path(token[0]))}
    return _indexes.put(token, rows, sum(1024 + 2 * len(path) for path in rows))


@lru_cache(maxsize=3)
def _configuration(token):
    return json.loads(Path(token[0]).read_text("utf-8"))


def _config(role):
    return _configuration(_token(ROOT / "design" / ROLES[role]["design"] / "patch.json"))


def _project_npks(source, role):
    if source == "official":
        return []
    if source == "doro":
        config = _configuration(_token(DORO / "patch.json"))
        package = ROOT / "output" / config["out"] / f"{config['npk_stem']}_v{config['version']:02d}.NPK"
        return [package] if package.is_file() else []
    config = _config(role)
    stem = config["npk_stem"]
    installed = sorted((p.resolve() for p in GAME.glob(stem + "_v*.NPK") if p.is_file()),
                       key=lambda p: p.stat().st_mtime_ns, reverse=True) if GAME else []
    if installed or source == "installed":
        return installed
    import progress
    versions = progress.versions(progress.project(ROLES[role]["project"]))
    return [(ROOT / v["path"]).resolve() for v in versions
            if v.get("number", 0) > 0 and not v.get("backup")][:1]


def _workspace_folder(role, source):
    if source not in {ROLES[role]["project"], "patched"}:
        return None, 0
    config = _config(role)
    name, count = config.get("out"), config.get("frames", 0)
    if not isinstance(name, str) or not name or not isinstance(count, int) or isinstance(count, bool) or not 0 < count <= 10000:
        return None, 0
    relative = Path(name)
    if relative.is_absolute() or ":" in name or any(part in {".", ".."} for part in relative.parts):
        raise ValueError("Workspace output must stay inside the project output directory")
    folder = (ROOT / "output" / relative / "native_frames").resolve()
    if not folder.is_relative_to((ROOT / "output").resolve()):
        raise ValueError("Workspace frame directory escapes the project output directory")
    return folder, count


def _workspace_file(role, source, index):
    folder, count = _workspace_folder(role, source)
    if folder is None or index >= count:
        return None
    return _workspace_file_token(folder, index)


def _workspace_file_token(folder, index):
    file = (folder / f"{index:04d}.png").resolve()
    if file.parent != folder:
        raise ValueError("Workspace frame symlink escapes its native frame directory")
    try:
        if not file.is_file():
            return None
        stat = file.stat()
        return str(file), stat.st_size, stat.st_mtime_ns
    except FileNotFoundError:
        return None  # An atomic editor save may replace a frame between stats.


def _workspace_inventory(role, source):
    folder, count = _workspace_folder(role, source)
    if folder is None or not folder.is_dir():
        return None, 0, ()
    return folder, count, tuple(_workspace_file_token(folder, index) for index in range(count))


def revision(role="gunner_at", source="patched"):
    """Cheap, read-only project revision; no PNG pixels or ANI graph reload."""
    with _lock:
        role, source = _role(role), _source(source, role)
        folder, count, tokens = _workspace_inventory(role, source)
        packages = _project_npks(source, role)
        config_token = _token(ROOT / "design" / ROLES[role]["design"] / "patch.json")
        kb_token = _token(KB) if KB.is_file() else None
        official_revision = hashlib.sha256(repr((role, config_token, kb_token)).encode()).hexdigest()[:24]
        state = (role, source, config_token, kb_token,
                 tuple(_token(p) for p in packages), tokens)
        digest = official_revision if source == "official" else hashlib.sha256(repr(state).encode()).hexdigest()[:32]
        return dict(role=role, source=ROLES[role]["project"] if source == "patched" else source,
                    revision=digest, officialRevision=official_revision,
                    workspace=dict(available=any(tokens), frameCount=sum(t is not None for t in tokens),
                                   declaredFrameCount=count),
                    packages=[p.name for p in packages],
                    selectionPolicy="workspace-native-then-npk-then-official" if folder else "npk-then-official")


def _workspace_picture(token):
    hit = _workspace_images.get(token)
    if hit is not None:
        return hit
    if not 0 < token[1] <= MAX_PAYLOAD:
        raise ValueError("Workspace PNG is empty or exceeds the supported size")
    with Image.open(token[0]) as raw:
        if raw.size != (500, 500):
            raise ValueError("Native workspace frames require the final 500×500 world canvas")
        picture = raw.convert("RGBA")
    if _token(token[0]) != token:
        raise ValueError("Workspace frame changed while reading; retry on the next revision")
    box = picture.getchannel("A").getbbox()
    meta = dict(origin="workspace", workspacePath=token[0], workspaceFrame=Path(token[0]).name,
                workspaceRevision=hashlib.sha256(repr(token).encode()).hexdigest()[:24],
                x=0, y=0, width=500, height=500, canvasWidth=500, canvasHeight=500,
                visibleBounds=box, contentBounds=box, empty=box is None)
    return _workspace_images.put(token, (picture, meta), 500 * 500 * 4 + 1024)


def _workspace_geometry(role, source):
    _, count, tokens = _workspace_inventory(role, source)
    if not any(tokens):
        return None
    hit = _workspace_shapes.get(tokens)
    if hit is not None:
        return hit
    rows, issues = [], []
    for index, token in enumerate(tokens):
        try:
            rows.append(dict(_workspace_picture(token)[1]) if token else None)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            rows.append(None)
            issues.append(dict(code="workspace_frame_unavailable", index=index, message=str(error)))
    value = dict(frames=rows, count=count, diagnostics=issues,
                 token=hashlib.sha256(repr(tokens).encode()).hexdigest()[:32])
    return _workspace_shapes.put(tokens, value, count * 768 + 1024)


def _select(path, source, role, packages):
    for package in packages:
        if path in _entries(_token(package)):
            return package, source if source == "doro" else ROLES[role]["project"], True, False
    official = _official(path, _token(KB)) if KB.is_file() else None
    if official:
        return official, "official", False, source != "official"
    raise ValueError("IMG has no readable official or selected project payload: " + path)


def _reader(package, path):
    key = _token(package), path
    cached = _readers.get(key)
    if cached is not None:
        return cached
    entry = _entries(key[0]).get(path)
    if entry is None:
        raise ValueError("Package does not contain the referenced IMG")
    if not 0 < entry["length"] <= MAX_PAYLOAD:
        raise ValueError("IMG payload exceeds the 128 MiB per-request limit")
    from survey_gunner_effects import reader
    with package.open("rb") as stream:
        stream.seek(entry["offset"])
        data = stream.read(entry["length"])
    if len(data) != entry["length"]:
        raise ValueError("IMG payload is truncated")
    archive = _v5_type()(data) if entry["version"] == 5 else reader(data, entry["version"])
    if not 0 < len(archive.frames) <= 10000:
        raise ValueError("IMG has an unsupported frame count")
    for texture in getattr(archive, "textures", []):
        if texture["w"] < 0 or texture["h"] < 0 or texture["w"] * texture["h"] > MAX_PIXELS:
            raise ValueError("IMG texture exceeds the supported dimensions")
    return _readers.put(key, archive, len(data) + len(archive.frames) * 256)


def _v5_atlas(archive, index):
    """V5 Texture.Type < LINK is raw ARGB, not DDS (ExtractorSharp Texture.cs)."""
    if index in archive._cache:
        return archive._cache[index]
    texture = archive.textures[index]
    compressed = archive.data[texture["offset"]:texture["offset"] + texture["length"]]
    decoder = zlib.decompressobj()
    raw = decoder.decompress(compressed, MAX_PIXELS * 4 + 4096)
    if not decoder.eof:
        raise ValueError("V5 texture exceeds the decoded-byte limit or is truncated")
    width, height, kind = texture["w"], texture["h"], texture["kind"]
    if kind < 17:
        if kind == 16:
            if len(raw) != width * height * 4:
                raise ValueError("V5 raw BGRA texture length differs from its dimensions")
            image = Image.frombytes("RGBA", (width, height), raw, "raw", "BGRA")
        elif kind in (14, 15):
            if len(raw) != width * height * 2:
                raise ValueError("V5 raw 16-bit texture length differs from its dimensions")
            rgba = bytearray()
            for value, in struct.iter_unpack("<H", raw):
                if kind == 14:
                    channels = [(value >> shift) & 31 for shift in (10, 5, 0)]
                    rgba.extend([(c << 3) | (c >> 2) for c in channels] + [255 if value & 32768 else 0])
                else:
                    rgba.extend([((value >> shift) & 15) * 17 for shift in (8, 4, 0, 12)])
            image = Image.frombytes("RGBA", (width, height), bytes(rgba))
        else:
            raise NotImplementedError(f"V5 raw texture colour format {kind}")
    else:
        image = Image.open(io.BytesIO(raw)).convert("RGBA")
        if image.size != (width, height):
            raise ValueError("V5 DDS texture dimensions differ from its header")
    archive._cache[index] = image
    return image


@lru_cache(maxsize=1)
def _v5_type():
    from survey_gunner_effects import V5

    class V5WithRawAtlas(V5):
        def _atlas(self, index):
            return _v5_atlas(self, index)

    return V5WithRawAtlas


def _decode(package, path, index, palette=0):
    archive = _reader(package, path)
    count = len(archive.frames)
    if index >= count:
        raise ValueError(f"IMG index {index} is outside 0..{count - 1}")
    info = archive.resolve(index)
    width, height = info.get("w", info.get("width", 0)), info.get("h", info.get("height", 0))
    if width < 0 or height < 0 or width * height > MAX_PIXELS:
        raise ValueError("IMG frame exceeds the supported dimensions")
    try:
        if palette and getattr(archive, "version", 5) != 5:
            picture = archive.image(index, palette)
        else:
            picture = archive.image(index)
        picture = picture.convert("RGBA") if picture is not None else Image.new("RGBA", (max(1, width), max(1, height)))
    finally:
        # V5 keeps expanded atlas textures. Retain bounded compressed readers,
        # never an accumulating set of decoded atlases across thousands of ANIs.
        if hasattr(archive, "_cache"):
            archive._cache.clear()
    if picture.width * picture.height > MAX_PIXELS:
        raise ValueError("Decoded IMG frame exceeds the supported dimensions")
    return picture, dict(x=info.get("x", 0), y=info.get("y", 0), width=picture.width, height=picture.height,
                         canvasWidth=info.get("cw", info.get("canvas_width", 500)),
                         canvasHeight=info.get("ch", info.get("canvas_height", 500)), count=count,
                         resolvedIndex=info.get("index", index), empty=not bool(picture.getchannel("A").getbbox()))


def _header_geometry(package, path):
    """Read just V2/4/5/6 metadata; never load/decompress pixel payloads."""
    key = _token(package), path
    hit = _headers.get(key)
    if hit is not None:
        return hit
    entry = _entries(key[0])[path]
    with package.open("rb") as stream:
        stream.seek(entry["offset"])
        consumed = 0

        def take(size):
            nonlocal consumed
            if size < 0 or consumed + size > min(entry["length"], 4 * 1024 * 1024):
                raise ValueError("IMG header exceeds archive bounds or the 4 MiB metadata limit")
            value = stream.read(size)
            if len(value) != size:
                raise ValueError("Truncated IMG frame header")
            consumed += size
            return value

        def number():
            return struct.unpack("<i", take(4))[0]

        head = take(32)
        if head[:16] != b"Neople Img File\0":
            raise ValueError("Invalid IMG signature")
        index_length, version, count = struct.unpack_from("<QII", head, 16)
        if version not in (2, 4, 5, 6) or not 0 < count <= 10000:
            raise ValueError("Unsupported IMG version or frame count")
        if version in (4, 6):
            tables = number() if version == 6 else 1
            if not 0 < tables <= 1024:
                raise ValueError("Invalid palette table count")
            for _ in range(tables):
                colors = number()
                if not 0 < colors <= 256:
                    raise ValueError("Invalid palette size")
                take(colors * 4)
        if version == 5:
            textures, _ = struct.unpack("<2i", take(8))
            palettes = number()
            if not 0 <= textures <= 10000 or not 0 <= palettes <= 65536:
                raise ValueError("Invalid V5 texture/palette count")
            take(palettes * 4)
            for _ in range(textures):
                _, _, _, _, _, width, height = struct.unpack("<7i", take(28))
                if width < 0 or height < 0 or width * height > MAX_PIXELS:
                    raise ValueError("IMG texture exceeds the supported dimensions")
        index_start = consumed
        records = []
        for index in range(count):
            color = number()
            if color == 17:
                records.append(dict(link=number()))
                continue
            compression, width, height, length, x, y, cw, ch = struct.unpack("<8i", take(32))
            if width < 0 or height < 0 or width * height > MAX_PIXELS:
                raise ValueError("Invalid IMG frame dimensions")
            records.append(dict(x=x, y=y, width=width, height=height, canvasWidth=cw, canvasHeight=ch,
                                resolvedIndex=index, empty=width <= 1 and height <= 1))
            if version == 5 and not (color < 17 and length != 0):
                take(28)  # Atlas selector/rectangle/rotation; placement stays x/y.
        if version != 5 and consumed - index_start != index_length:
            raise ValueError("IMG frame index length differs from its header")
    resolved = {}
    for index in range(count):
        cursor, route, seen = index, [], set()
        while cursor not in resolved and "link" in records[cursor]:
            if cursor in seen:
                raise ValueError("Cyclic IMG frame link")
            seen.add(cursor)
            route.append(cursor)
            cursor = records[cursor]["link"]
            if not 0 <= cursor < count:
                raise ValueError("IMG frame link is outside the frame table")
        effective = resolved.get(cursor, records[cursor])
        resolved[cursor] = effective
        resolved[index] = effective
        for item in route:
            resolved[item] = effective
    frames = [dict(resolved[index]) for index in range(count)]
    value = dict(count=count, version=version, frames=frames)
    return _headers.put(key, value, count * 768 + 1024)


def _weapon_value(weapon, role):
    if weapon is None or str(weapon).lower() in {"none", "false", "0", "off", ""}:
        return "none"
    if str(weapon).lower() in {"default", "true", "1", "on"}:
        return _config(role).get("weapon", {}).get("kind", "none")
    value = str(weapon).lower()
    if not re.fullmatch(r"[a-z]{2,16}", value):
        raise ValueError("Invalid weapon selector")
    return {"revolver": "rev"}.get(value, value)


@lru_cache(maxsize=12)
def _outfit_layers(role, weapon, kb_token, config_token):
    import studio
    selected = studio.default_outfit(role)
    info = studio.item_info(role, selected.values())
    hidden = set()
    for item in info.values():
        for tag in item.get("hide", []):
            match = re.match(r"\[(\w+) avatar\]", tag)
            if match:
                hidden.add(match[1])
    fam = studio.role(role)["family"]
    layers = []
    with _connection() as con:
        for slot, item in selected.items():
            if slot in hidden:
                continue
            for path, z, palette in con.execute("select path,z,palette from as_layer where profession=? and item_id=? and family=? order by seq", (role, item, fam)):
                layers.append(dict(path=_clean_path(path), z=z, palette=palette or 0, slot=slot))
        skin = studio.role(role)["skin"]
        if skin:
            layers.append(dict(path=_clean_path(skin), z=0, palette=0, slot="skin"))
        if weapon != "none":
            slot = {"rev": "revolver"}.get(weapon, weapon)
            candidates = con.execute("select item_id,path,z,palette from as_layer where profession=? and slot=? order by item_id,seq", (role, slot))
            chosen = None
            for item, path, z, palette in candidates:
                code = re.search(r"_([a-z]+?)(\d{4,5})[a-z]?\.img$", path)
                if code and int(code.group(2)) == 0:
                    chosen = item
                    break
            if chosen is None:
                raise ValueError("This role has no indexed default weapon of kind " + weapon)
            for path, z, palette in con.execute("select path,z,palette from as_layer where profession=? and item_id=? and family=? order by seq", (role, chosen, fam)):
                layers.append(dict(path=_clean_path(path), z=z, palette=palette or 0, slot="weapon"))
    unique = {layer["path"]: layer for layer in layers}
    return tuple(sorted(unique.values(), key=lambda layer: layer["z"]))


def _body_path(path, role):
    config = _config(role)
    expected = f"sprite/character/{config['class']}/{config['equipment']}/avatar/{config['body']}.img"
    return path == expected.lower()


def _png(image):
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def _raw_frame(path, index, source, role, packages):
    package, effective, patched, fallback = _select(path, source, role, packages)
    picture, meta = _decode(package, path, index)
    return dict(meta, kind="img", effectiveSource=effective, patched=patched, fallback=fallback,
                package=package.name, diagnostics=[]), _png(picture)


def _union(box, meta):
    if meta["width"] <= 1 and meta["height"] <= 1:
        return box  # Transparent placeholder semantics shared by the IMG readers.
    other = (meta["x"], meta["y"], meta["x"] + meta["width"], meta["y"] + meta["height"])
    return other if box is None else (min(box[0], other[0]), min(box[1], other[1]), max(box[2], other[2]), max(box[3], other[3]))


def geometry(path, source="official", role="gunner_at", weapon="default"):
    """All frame placements without PNG decoding; bounds are header-derived."""
    with _lock:
        role, source = _role(role), _source(source, role)
        resolved = _authorized(path, role)
        packages = _project_npks(source, role)
        try:
            if not _body_path(resolved, role):
                package, effective, patched, fallback = _select(resolved, source, role, packages)
                header = _header_geometry(package, resolved)
                return dict(header, ok=True, kind="img", path=path, resolvedPath=resolved, source=source,
                            role=role, package=package.name, effectiveSource=effective, patched=patched,
                            fallback=fallback, diagnostics=[], boundsSource="img_frame_headers")
            weapon = _weapon_value(weapon, role)
            config_path = ROOT / "design" / ROLES[role]["design"] / "patch.json"
            layers = _outfit_layers(role, weapon, _token(KB), _token(config_path))
            workspace = _workspace_geometry(role, source)
            selected, diagnostics = [], []
            for layer in layers:
                try:
                    package, effective, patched, fallback = _select(layer["path"], source, role, packages)
                    selected.append((layer, package, effective, patched, fallback))
                except (ValueError, KeyError, OSError) as error:
                    if layer["slot"] == "skin":
                        raise
                    diagnostics.append(dict(code="avatar_layer_unavailable", path=layer["path"], message=str(error)))
            skin = next((row for row in selected if row[0]["slot"] == "skin"), None)
            if skin is None:
                raise ValueError("Default avatar has no readable skin")
            key = (role, source, weapon, _token(KB), _token(config_path), tuple((r[0]["path"], _token(r[1])) for r in selected),
                   workspace["token"] if workspace else None)
            hit = _geometries.get(key)
            if hit is None:
                count = max(_header_geometry(skin[1], skin[0]["path"])["count"], workspace["count"] if workspace else 0)
                boxes = [None] * count
                used = []
                full_workspace = workspace and len(workspace["frames"]) >= count and all(row is not None for row in workspace["frames"][:count])
                for layer, package, effective, patched, fallback in selected:
                    if full_workspace and layer["slot"] != "weapon":
                        continue
                    try:
                        header = _header_geometry(package, layer["path"])
                        for index, meta in enumerate(header["frames"][:count]):
                            if workspace and index < workspace["count"] and workspace["frames"][index] is not None and layer["slot"] != "weapon":
                                continue  # Native PNG already includes the entire dressed character.
                            boxes[index] = _union(boxes[index], meta)
                        used.append(dict(path=layer["path"], slot=layer["slot"], z=layer["z"], package=package.name,
                                         patched=patched, fallback=fallback, effectiveSource=effective))
                        if header["count"] < count:
                            diagnostics.append(dict(code="avatar_layer_shorter_than_skin", path=layer["path"], message="Layer lacks some avatar indices."))
                    except (ValueError, KeyError, OSError, NotImplementedError) as error:
                        if layer["slot"] == "skin":
                            raise
                        diagnostics.append(dict(code="avatar_layer_unavailable", path=layer["path"], message=str(error)))
                if workspace:
                    diagnostics.extend(workspace["diagnostics"])
                    for index, row in enumerate(workspace["frames"]):
                        if row is None or row["visibleBounds"] is None:
                            continue
                        box, other = boxes[index], row["visibleBounds"]
                        boxes[index] = tuple(other) if box is None else (min(box[0], other[0]), min(box[1], other[1]),
                                                                        max(box[2], other[2]), max(box[3], other[3]))
                    if any(row is not None for row in workspace["frames"]):
                        used.append(dict(path=skin[0]["path"], slot="skin", z=skin[0]["z"], origin="workspace",
                                         frameCount=sum(row is not None for row in workspace["frames"]), patched=True,
                                         fallback=False, effectiveSource=ROLES[role]["project"]))
                if weapon != "none":
                    diagnostics.append(dict(code="weapon_layer_order_unverified", message="武器按 Avatar Studio 资源库 z 排序，未核对本 ANI/ALS 动态遮挡及实机。"))
                patched = any(row["patched"] for row in used)
                frames = [dict(dict(x=0, y=0, width=500, height=500, canvasWidth=500, canvasHeight=500,
                                    visibleBounds=box, contentBounds=box, empty=box is None, origin="npk"),
                               **({key: value for key, value in workspace["frames"][index].items()
                                   if key in {"origin", "workspacePath", "workspaceFrame", "workspaceRevision"}}
                                  if workspace and index < workspace["count"] and workspace["frames"][index] is not None else {}))
                          for index, box in enumerate(boxes)]
                hit = dict(ok=True, kind="avatar", count=count, frames=frames, layers=used, diagnostics=diagnostics,
                           patched=patched, fallback=source != "official" and not patched,
                           effectiveSource=ROLES[role]["project"] if patched else "official", weapon=weapon,
                           boundsSource="workspace_alpha_and_avatar_weapon_headers" if workspace else "default_avatar_layer_headers",
                           weaponLayerOrder="avatar_studio_as_layer_z")
                _geometries.put(key, hit, count * 768 + len(used) * 1024 + 1024)
            return dict(hit, path=path, resolvedPath=resolved, source=source, role=role)
        except (ValueError, KeyError, OSError, NotImplementedError, IndexError, struct.error) as error:
            return dict(ok=False, path=path, resolvedPath=resolved, source=source, role=role, patched=False,
                        diagnostics=[dict(code="unavailable", message=f"{type(error).__name__}: {error}")])


def _body_frame(path, index, source, role, packages, weapon):
    config_path = ROOT / "design" / ROLES[role]["design"] / "patch.json"
    layers = _outfit_layers(role, weapon, _token(KB), _token(config_path))
    skin = next((layer for layer in layers if layer["slot"] == "skin"), None)
    if skin is None:
        raise ValueError("Default avatar has no indexed skin")
    workspace, workspace_issue = None, None
    token = _workspace_file(role, source, index)
    if token:
        try:
            workspace = _workspace_picture(token)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            workspace_issue = dict(code="workspace_frame_unavailable", index=index, message=str(error))
    skin_package, _, _, _ = _select(skin["path"], source, role, packages)
    count = max(_header_geometry(skin_package, skin["path"])["count"], _workspace_folder(role, source)[1] if workspace else 0)
    if index >= count:
        raise ValueError(f"Avatar index {index} is outside 0..{count - 1}")
    world = Image.new("RGBA", (500, 500))
    used, diagnostics = [], []
    if workspace_issue:
        diagnostics.append(workspace_issue)
    if weapon != "none":
        diagnostics.append(dict(code="weapon_layer_order_unverified",
                                message="武器按 Avatar Studio 资源库的 z 值排序；尚未与本 ANI/ALS 的动态遮挡及实机逐帧核对。"))
    for layer in layers:
        if workspace and layer["slot"] != "weapon":
            if layer["slot"] == "skin":
                world.alpha_composite(workspace[0], (0, 0))
                used.append(dict(path=layer["path"], slot="skin", z=layer["z"], palette=0, x=0, y=0,
                                 empty=workspace[1]["empty"], package=workspace[1]["workspaceFrame"], origin="workspace",
                                 workspacePath=workspace[1]["workspacePath"], patched=True, fallback=False,
                                 effectiveSource=ROLES[role]["project"]))
            continue
        try:
            package, effective, patched, fallback = _select(layer["path"], source, role, packages)
            picture, meta = _decode(package, layer["path"], index, layer["palette"])
            x, y = meta["x"], meta["y"]
            if not meta["empty"] and (x < 0 or y < 0 or x + picture.width > 500 or y + picture.height > 500):
                diagnostics.append(dict(code="avatar_layer_outside_canvas", path=layer["path"], message="Layer extends outside the declared 500×500 avatar canvas."))
            world.alpha_composite(picture, (x, y))
            used.append(dict(path=layer["path"], slot=layer["slot"], z=layer["z"], palette=layer["palette"],
                             x=x, y=y, empty=meta["empty"], package=package.name, patched=patched, fallback=fallback, effectiveSource=effective))
        except (KeyError, ValueError, OSError, NotImplementedError, IndexError, struct.error, zlib.error) as error:
            if layer["slot"] == "skin":
                raise ValueError("Avatar skin cannot be decoded: " + str(error)) from error
            diagnostics.append(dict(code="avatar_layer_unavailable", path=layer["path"], message=str(error)))
    patched = any(layer["patched"] for layer in used)
    return dict(kind="avatar", x=0, y=0, width=500, height=500, canvasWidth=500, canvasHeight=500,
                visibleBounds=world.getchannel("A").getbbox(), weaponLayerOrder="avatar_studio_as_layer_z",
                count=count, empty=not bool(world.getchannel("A").getbbox()),
                effectiveSource=ROLES[role]["project"] if patched else "official", patched=patched,
                fallback=source != "official" and not patched, weapon=weapon, layers=used, diagnostics=diagnostics,
                **({key: value for key, value in workspace[1].items()
                    if key in {"origin", "workspacePath", "workspaceFrame", "workspaceRevision"}} if workspace else {"origin": "npk"})), _png(world)


def _render(path, index, source, role, weapon):
    role = _role(role)
    source = _source(source, role)
    index = _integer(index, "index", 0, 9999)
    resolved = _authorized(path, role)
    packages = _project_npks(source, role)
    kind = _body_path(resolved, role)
    weapon = _weapon_value(weapon, role) if kind else "none"
    official_paths = [resolved]
    if kind and KB.is_file():
        config_path = ROOT / "design" / ROLES[role]["design"] / "patch.json"
        official_paths = [layer["path"] for layer in _outfit_layers(role, weapon, _token(KB), _token(config_path))]
    official_tokens = []
    for image_path in official_paths:
        package = _official(image_path, _token(KB)) if KB.is_file() else None
        official_tokens.append(_token(package) if package else (image_path, None))
    key = (resolved, index, source, role, weapon, _token(KB) if KB.is_file() else None,
           tuple(_token(p) for p in packages), tuple(official_tokens),
           _token(ROOT / "design" / ROLES[role]["design"] / "patch.json"),
           _workspace_file(role, source, index) if kind else None)
    hit = _pictures.get(key)
    if hit is None:
        try:
            meta, png = (_body_frame(resolved, index, source, role, packages, weapon) if kind
                         else _raw_frame(resolved, index, source, role, packages))
            hit = dict(meta, ok=True), png
        except (KeyError, ValueError, OSError, NotImplementedError, IndexError, struct.error, zlib.error) as error:
            return dict(ok=False, path=path, resolvedPath=resolved, index=index, source=source, role=role,
                        patched=False, diagnostics=[dict(code="unavailable", message=f"{type(error).__name__}: {error}")]), None
        _pictures.put(key, hit, len(hit[1]) + 2048)
    meta, png = hit
    result = dict(meta, path=path, resolvedPath=resolved, index=index, source=source, role=role)
    result["imageUrl"] = "/api/ani/image?" + urlencode(dict(path=path, index=index, source=source, role=role, weapon=weapon,
                                                          rev=hashlib.sha256(repr(key).encode()).hexdigest()[:24]))
    return result, png


def frame(path, index, source="official", role="gunner_at", weapon="default"):
    with _lock:
        return _render(path, index, source, role, weapon)[0]


def image(path, index, source="official", role="gunner_at", weapon="default"):
    with _lock:
        meta, png = _render(path, index, source, role, weapon)
        if not meta["ok"]:
            raise ValueError(meta["diagnostics"][0]["message"])
        return png
