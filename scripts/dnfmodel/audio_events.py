"""Read-only audit of DNF character voices against the installed client's audio.xml.

A playable target is counted once per internal OGG path. XML tag aliases,
unresolved references, XML-only declarations and archive-only OGGs remain
distinguishable. Never rewrite audio.xml or derive an install path from a tag.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from pathlib import Path
import xml.etree.ElementTree as ET

from . import audio


def _path(value):
    return value.strip().replace("\\", "/").lower()


def _selection(ids, available):
    if ids is None:
        return list(available)
    selected = list(dict.fromkeys([ids] if isinstance(ids, str) else ids))
    if not selected or set(selected).difference(available):
        raise ValueError(f"Invalid voice class selection: {selected}")
    return selected


def _packs(root, classes):
    from dnf_resources import read_npk

    files = {}
    for cid in classes:
        folder = audio.sound_folder(cid)
        pack = root / "SoundPacks" / f"sounds_char_{folder}.npk"
        # Effect and weapon packs are deliberately not searched for voices.
        with pack.open("rb") as stream:
            for entry in read_npk(pack):
                name = _path(entry["path"])
                if not name.endswith(".ogg") or not name.startswith(f"sounds/char/{folder}/"):
                    continue
                if name in files:
                    raise ValueError(f"Duplicate character sound in {pack.name}: {name}")
                stream.seek(entry["offset"])
                data = stream.read(entry["length"])
                info = audio.ogg_info(data) if len(data) >= 30 else None
                files[name] = dict(path=name, class_id=cid, folder=folder, pack=pack.name,
                                   offset=entry["offset"], bytes=entry["length"], **(info or {}))
    return files


def _index(root, folders):
    # Index first: a PLAYTAG can refer to a later RANDOM, which may itself
    # refer to another RANDOM. Declarations and references sometimes include
    # stray whitespace. Preserve the original attributes in each branch.
    refs, voices, effects = defaultdict(list), defaultdict(list), defaultdict(list)
    for node in root.iter():
        key = (node.get("ID") or "").strip()
        if key and node.tag != "ITEM":
            refs[key].append(node)
        if not node.get("FILE"):
            continue
        path = _path(node.get("FILE"))
        parts = path.split("/")
        if len(parts) < 4 or parts[:2] != ["sounds", "char"] or parts[2] not in folders:
            continue
        if node.tag == "VOICE":
            voices[path].append(key)
        elif node.tag in ("EFFECT", "UNINTERRUPTED_EFFECT"):
            effects[path].append(key)
    return refs, voices, effects


def _groups(root, refs, voices, files, orphans):
    """Keep choice probabilities, stage order, nested references and empty branches.

    A GROUP inside RANDOMGROUP declares the alternatives and their weights.
    A standalone GROUP schedules its items. PLAYTAGs represent different
    playback points using the same alternative, not independent choices.
    """
    def expand(ref, stack):
        key = (ref.get("TAG") or "").strip()
        branch = dict(ref.attrib)
        if not key:
            branch["silent"] = True
        elif key in stack:
            branch["cycle"] = list(stack) + [key]
        elif key not in refs:
            branch["unresolved"] = key
            if key.lower() in orphans:
                branch["candidates"] = sorted(orphans[key.lower()])
        else:
            targets = []
            for node in refs[key]:
                target = dict(kind=node.tag)
                if node.tag in ("GROUP", "RANDOM", "PLAYTAG"):
                    target["items"] = [expand(x, (*stack, key)) for x in node.findall("ITEM")]
                elif node.get("FILE"):
                    path = _path(node.get("FILE"))
                    if path in voices:
                        # An EFFECT tag can be an alias for a VOICE file. Only
                        # paths with a VOICE declaration are eligible here.
                        target["path" if path in files else "missing_file"] = path
                targets.append(target)
            branch["targets"] = targets
        return branch

    def collect(branch, found):
        for key in ("path", "missing_file", "unresolved"):
            if key in branch:
                found[key].add(branch[key])
        if "cycle" in branch:
            found["cycle"].add(" -> ".join(branch["cycle"]))
        found["candidate"].update(branch.get("candidates", ()))
        for field in ("items", "targets"):
            for child in branch.get(field, ()):
                collect(child, found)

    for node in root:
        if node.tag not in ("RANDOM", "RANDOMGROUP", "GROUP"):
            continue
        if node.tag == "RANDOMGROUP":
            ids = [x.get("ID") or "" for x in node.findall("PLAYTAG")]
            name = node.get("ID") or "/".join(ids)
            choices = [dict(x.attrib) for x in node.findall("GROUP/ITEM")]
            branches = [dict(id=x.get("ID"), items=[expand(y, ()) for y in x.findall("ITEM")])
                        for x in node.findall("PLAYTAG")]
        else:
            name = node.get("ID") or ""
            choices = []
            branches = [expand(x, (name.strip(),)) for x in node.findall("ITEM")]
        found = defaultdict(set)
        for branch in branches:
            collect(branch, found)
        if found["path"] or found["missing_file"] or found["candidate"]:
            yield dict(kind=node.tag, id=name, attributes=dict(node.attrib),
                       choices=choices, branches=branches, paths=sorted(found["path"]),
                       missing_files=sorted(found["missing_file"]), unresolved=sorted(found["unresolved"]),
                       cycles=sorted(found["cycle"]), candidates=sorted(found["candidate"]))


def scan(game_root, class_ids=None):
    """Return a JSON-ready index. Pass a class ID or several for partial installs.

    Read only original character NPKs. The same appearance can require two
    classes, e.g. ['mage', 'creator']. Each retains its own voice directory.
    """
    root = Path(game_root)
    classes = _selection(class_ids, audio.FOLDERS)
    folders = {audio.sound_folder(c): c for c in classes}
    tree = ET.parse(root / "audio.xml").getroot()
    refs, voices, effects = _index(tree, folders)
    files = _packs(root, classes)
    orphans = defaultdict(set)
    for path in files.keys() - voices.keys() - effects.keys():
        orphans[Path(path).stem].add(path)
    groups = list(_groups(tree, refs, voices, files, orphans))
    candidates = defaultdict(set)
    for group in groups:
        for path in group["candidates"]:
            candidates[path].add(group["id"])
    rows, review, unmapped = [], [], []
    for path, info in sorted(files.items()):
        info["tags"] = sorted(set(voices.get(path, ())))
        info["effect_aliases"] = sorted(set(effects.get(path, ())))
        if path in voices:
            rows.append(info)
        elif path in candidates:
            review.append(dict(info, references=sorted(candidates[path])))
        else:
            unmapped.append(info)
    missing = [dict(path=path, tags=sorted(set(voices[path])), class_id=folders[path.split("/")[2]])
               for path in sorted(voices.keys() - files.keys())]
    return dict(class_ids=classes, items=rows, candidates=review, groups=groups,
                missing_files=missing, unmapped=unmapped)


def audit(index, paths, class_ids=None, *, preserved=None):
    """Compare expanded NPK paths or flattened clip targets, not clip counts.

    complete means all confirmed paths are accounted for. covered and
    fully_replaced count actual replacements only. preserved maps paths to
    explicit reasons, e.g. a verified silent OGG. review records uncertainties
    that cannot be resolved from the local client. A filename candidate never
    satisfies a missing confirmed path.
    """
    classes = _selection(class_ids, index["class_ids"])
    def selected(rows):
        return {r["path"] for r in rows if r["class_id"] in classes}

    counts = Counter(_path(p) for p in ([paths] if isinstance(paths, str) else paths))
    actual = set(counts)
    expected = selected(index["items"])
    candidates = selected(index["candidates"])
    absent = selected(index["missing_files"])
    if preserved is not None and not isinstance(preserved, Mapping):
        raise ValueError("preserved must map each original path to a reason")
    kept = {}
    for name, reason in (preserved or {}).items():
        path = _path(name)
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"Preserving {path} needs a specific reason")
        if path not in expected or path in actual or path in kept:
            raise ValueError(f"Unknown, replaced or duplicate preserved voice: {path}")
        kept[path] = reason.strip()
    raw_missing = sorted(expected - actual)
    missing = sorted(expected - actual - kept.keys())
    unexpected = sorted(actual - expected - candidates)
    duplicate = sorted(k for k, count in counts.items() if count > 1)
    untouched, partial, issues, retained = [], [], [], []
    full, accounted = Counter(), Counter()
    for group in index["groups"]:
        targets = expected.intersection(group["paths"])
        absent_here = absent.intersection(group["missing_files"])
        candidates_here = candidates.intersection(group["candidates"])
        if not (targets or absent_here or candidates_here):
            continue
        ref = dict(kind=group["kind"], id=group["id"])
        if absent_here or group["unresolved"] or group["cycles"]:
            issues.append(dict(**ref, missing_files=sorted(absent_here), candidates=sorted(candidates_here),
                               unresolved=group["unresolved"], cycles=group["cycles"]))
        if targets:
            kept_here = targets.intersection(kept)
            omitted = targets - actual - kept_here
            if kept_here or omitted:
                state = dict(**ref, missing=sorted(omitted), total=len(targets),
                             covered=len(targets & actual), preserved=sorted(kept_here))
                if kept_here:
                    retained.append(state)
                if omitted:
                    bucket = partial if targets & actual or kept_here else untouched
                    bucket.append(state)
            else:
                full[group["kind"]] += 1
            if not omitted:
                accounted[group["kind"]] += 1
    complete = bool(expected) and not (missing or unexpected or duplicate or partial)
    active_partial = [g for g in partial if g["covered"]]
    return dict(class_ids=classes, total=len(expected), covered=len(expected & actual),
                complete=complete, fully_replaced=complete and not kept,
                preserved=kept, raw_missing=raw_missing, remaining=len(missing),
                missing=missing, unexpected=unexpected, duplicates=duplicate,
                full_groups=dict(full), partial_groups=partial, active_partial_groups=active_partial,
                untouched_groups=untouched,
                preserved_groups=retained, accounted_groups=dict(accounted),
                candidate_used=sorted(candidates & actual), missing_candidates=sorted(candidates - actual),
                review=dict(missing_files=sorted(absent), groups=issues, unmapped=sorted(selected(index["unmapped"]))))


def check_packages(game_root, class_ids, packages, preserved_path=None):
    """Read installed originals and standalone candidates without writing game files."""
    import json
    from dnf_resources import read_npk

    index = scan(game_root, class_ids)
    originals = {r["path"]: r for r in index["items"] + index["candidates"]}
    names, errors = [], []
    for filename in packages:
        package = Path(filename)
        with package.open("rb") as stream:
            for row in read_npk(package):
                path = _path(row["path"])
                names.append(path)
                stream.seek(row["offset"])
                blob = stream.read(row["length"])
                spec = audio.ogg_info(blob)
                base = originals.get(path)
                if len(blob) != row["length"] or not spec or not spec.get("seconds"):
                    errors.append(dict(path=path, error="invalid Ogg Vorbis"))
                elif base and any(spec[key] != base.get(key) for key in ("rate", "channels")):
                    errors.append(dict(path=path, error="format mismatch", actual=spec,
                                       expected={key: base.get(key) for key in ("rate", "channels")}))
    reasons = json.loads(Path(preserved_path).read_text("utf-8-sig")) if preserved_path else None
    result = audit(index, names, preserved=reasons)
    result["invalid_audio"] = errors
    if errors:
        result["complete"] = result["fully_replaced"] = False
    return result
