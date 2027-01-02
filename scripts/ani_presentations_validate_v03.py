"""Validate extracted ANI catalog links and normalized values without rendering game resources."""
from pathlib import Path
from collections import Counter
import hashlib
import json
import math
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output/ani_workbench_v01"


def validate_v03():
    target = ROOT / "output/ani_workbench_v03"
    catalog = json.loads((OUT / "catalog.json").read_text("utf-8"))
    overlay = json.loads((target / "skills.json").read_text("utf-8"))
    base = {e["id"]: e for e in catalog["entries"]}
    entries = {**base, **{e["id"]: e for e in overlay.get("extraAnimations", [])}}
    skills = {s["id"]: s for s in catalog["skills"]}
    errors, stats = [], Counter()
    cache = {}
    source_ids = {s["id"] for s in overlay.get("sources", [])}
    if overlay.get("schemaVersion") != 3 or not source_ids:
        errors.append(["v03-schema-or-sources"])
    frozen_v02 = ROOT / "output/ani_workbench_v02/skills.json"
    frozen_v02_sha = hashlib.sha256(frozen_v02.read_bytes()).hexdigest()
    if frozen_v02_sha != "d8c7fdc327fb9d0ab02abde49e0d00ff967d7575bf093306f7ff409d4fdbf0b0" or frozen_v02_sha != overlay.get("baseOverlaySha256"):
        errors.append(["frozen-v02-overlay-changed"])

    def read_animation(aid):
        if aid not in cache:
            directory = OUT if aid in base else target
            cache[aid] = json.loads((directory / "animations" / f"{aid}.json").read_text("utf-8"))
        return cache[aid]

    def identity(entry, data):
        expected = "ani_" + hashlib.sha256(f"{entry['sourceId']}|{entry['role']}|{entry['path']}".encode()).hexdigest()[:24]
        if expected != entry["id"] or any(entry[k] != data[k] for k in ("id", "role", "sourceId", "path")):
            errors.append(["animation-identity", entry["id"]])

    for entry in overlay.get("extraAnimations", []):
        if entry["id"] in base:
            errors.append(["extra-overwrites-frozen-v01", entry["id"]])
        data = read_animation(entry["id"])
        identity(entry, data)
        norm = lambda p: p.lower().replace("\\", "/").lstrip("/")
        if {norm(p) for p in entry["images"]} != {norm(f["imagePath"]) for f in data["frames"] if f.get("imagePath")}:
            errors.append(["extra-image-allowlist", entry["id"]])
        for child in data.get("layerAnimations", []):
            if child["animationId"] not in entries or entries[child["animationId"]]["role"] != entry["role"]:
                errors.append(["extra-ALS-reference", entry["id"], child["animationId"]])
        for event in data.get("layerEvents", []):
            if event.get("supported") is not False and (event["frame"] < 0 or event["frame"] >= len(data["frames"])):
                errors.append(["extra-ALS-future-frame", entry["id"]])
        stats["extraAnimations"] += 1
        stats["extraFrameSteps"] += len(data["frames"])

    presentations = {}
    for skill in overlay["skills"]:
        original = skills.get(skill["id"])
        if not original or any(skill[k] != original[k] for k in ("role", "skillId", "sourceId", "path")):
            errors.append(["skill-identity", skill["id"]])
        stats[skill["kind"] + "Skills"] += 1
        if skill["kind"] == "passive" and (skill.get("composition") or skill.get("presentationOptions")):
            errors.append(["passive-default-composition", skill["id"]])
        if skill["kind"] == "active" and (skill.get("composition") or {}).get("tracks"):
            stats["activeWithPresentation"] += 1
            if skill["composition"].get("completeness") == "conditional-material-preview":
                stats["activeWithConditionalMaterialPreviewOnly"] += 1
        options = list(skill.get("presentationOptions", []))
        if skill.get("composition"):
            options.append(skill["composition"])
        for p in options:
            if p["id"] in presentations:
                if presentations[p["id"]] != p:
                    errors.append(["presentation-ID-content-collision", p["id"]])
                continue
            presentations[p["id"]] = p
            disk = json.loads((target / "presentations" / (p["id"] + ".json")).read_text("utf-8"))
            if disk != p:
                errors.append(["presentation-file-differs", p["id"]])
            if not p.get("tracks"):
                stats["unplayableOptionalPresentations"] += 1
                continue
            if not p.get("sourceEvidence") or not 0 < p.get("durationMs", 0) <= 600000:
                errors.append(["presentation-evidence-duration", p["id"]])
            if p["primaryAnimationId"] not in entries:
                errors.append(["presentation-primary", p["id"]])
            for track in p["tracks"]:
                entry = entries.get(track.get("animationId"))
                if not entry or entry["role"] != skill["role"] or entry["sourceId"] != skill["sourceId"]:
                    errors.append(["track-role-source-reference", p["id"], track.get("animationId")])
                    continue
                if track.get("sourceId") != entry["sourceId"] or entry["sourceId"] not in source_ids:
                    errors.append(["track-explicit-source", p["id"], track["id"]])
                data = read_animation(entry["id"])
                identity(entry, data)
                if not data.get("frames") or not track.get("sourceEvidence"):
                    errors.append(["empty-track-animation-evidence", p["id"], track["id"]])
                values = [track.get(k) for k in ("startMs", "endMs", "x", "y", "z", "layer")]
                if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
                    errors.append(["nonfinite-track", p["id"], track["id"]])
                elif not 0 <= track["startMs"] < track["endMs"] <= p["durationMs"]:
                    errors.append(["track-outside-timeline", p["id"], track["id"]])
                stats["tracks"] += 1
            stats["playablePresentations"] += 1
        for owner in skill.get("summons", []):
            stats["objectOwnerRecords"] += 1
            for action in owner.get("actions", []):
                aid = action["animationId"]
                if aid not in entries or entries[aid]["role"] != skill["role"]:
                    errors.append(["summon-action-reference", skill["id"], aid])
                stats["objectActionReferences"] += 1

    inventory = json.loads((target / "unresolved_active_inventory.json").read_text("utf-8"))
    unresolved = {s["id"] for s in overlay["skills"] if s["kind"] == "active" and not (s.get("composition") or {}).get("tracks")}
    if unresolved != {s["id"] for s in inventory["skills"]} or any(not s.get("gaps") for s in inventory["skills"]):
        errors.append(["unresolved-inventory-incomplete"])
    if len(skills) != len(overlay["skills"]) or len({s["id"] for s in overlay["skills"]}) != len(overlay["skills"]):
        errors.append(["skill-set-incomplete-or-duplicate"])
    if hashlib.sha256((OUT / "catalog.json").read_bytes()).hexdigest() != overlay["baseCatalogSha256"]:
        errors.append(["base-catalog-changed"])
    prior_validation = json.loads((OUT / "validation.json").read_text("utf-8"))
    if overlay["baseCatalogSha256"] != prior_validation["catalogSha256"]:
        errors.append(["frozen-v01-catalog-changed-since-v01-validation"])
    evidence_paths = json.loads((target / "source_evidence_validation.json").read_text("utf-8"))
    if not evidence_paths.get("passed") or evidence_paths.get("missingPaths"):
        errors.append(["evidence-source-paths-missing", evidence_paths.get("missingPaths")])
    build = json.loads((OUT / "build_report.json").read_text("utf-8"))
    source_path = Path(build["source"]["path"])
    before = source_path.stat()
    with source_path.open("rb") as handle:
        source_sha = hashlib.file_digest(handle, "sha256").hexdigest()
    after = source_path.stat()
    if source_sha != overlay["sourceSha256"] or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        errors.append(["source-PVF-content-or-stat-changed"])
    stats["uniquePresentationRecords"] = len(presentations)
    stats["unresolvedActive"] = len(unresolved)
    native = overlay["coverage"]["nativeSummonLinks"]
    stats["nativeSummonSkills"] = len(native)
    stats["nativeSummonActionReferences"] = sum(s["actions"] for s in native)
    stats["stateSequenceScenarios"] = len(overlay["coverage"]["stateSequenceScenarios"])
    arithmetic_sequences = overlay["coverage"].get("arithmeticInputSequences", [])
    stats["arithmeticInputSequenceVariants"] = len(arithmetic_sequences)
    stats["skillsWithStateSequenceScenarios"] = len({s["id"] for s in overlay["coverage"]["stateSequenceScenarios"] + arithmetic_sequences})
    stats["conditionalNativeMaterialVariants"] = len(overlay["coverage"].get("conditionalNativeMaterialVariants", []))
    stats["avatarFormMaterialVariants"] = len(overlay["coverage"].get("avatarFormMaterialVariants", []))
    literal = json.loads((target / "literal_effect_evidence.json").read_text("utf-8"))
    for ref in literal["literalActorAssignments"]:
        if ref["functionName"] == "setCurrentAnimation_mage_avatar":
            name = ref["literalEvidence"].get("literalBindings", {}).get("name")
            if not isinstance(name, str) or Path(ref["path"]).name.lower() != name.lower():
                errors.append(["unreachable-avatar-helper-case", ref["skillId"], ref["path"], name])
    sg138 = next(s for s in overlay["skills"] if s["role"] == "swordman_at" and s["skillId"] == 138)
    scoped138 = [p for p in sg138.get("presentationOptions", []) if p.get("completeness") == "actor-scoped-branch-sequence-scenario"]
    if len(scoped138) != 4 or any(not p["scenarioDefaults"].get("magicSwordAppendage") or p["scenarioDefaults"].get("elementIndex") not in (1, 2, 3, 4) for p in scoped138):
        errors.append(["sg138-unreachable-joint-condition"])
    if not sg138.get("unreachableLocalTableEntries") or any(e.get("playable") is not False for e in sg138["unreachableLocalTableEntries"]):
        errors.append(["sg138-normal-index0-not-quarantined"])
    stats["literalActorAssignments"] = len(literal["literalActorAssignments"])
    stats["literalEffectDeclarations"] = len(literal["effects"])
    stats["literalEffectPresentationUpgrades"] = len(overlay["coverage"].get("literalEffectPresentationUpgrades", []))
    stats["scopedLocalTableSkills"] = len(overlay["coverage"].get("scopedLocalTablePresentations", []))
    stats["fullyReconstructedActiveSkills"] = overlay["coverage"]["evidenceLevels"]["fullyReconstructedActiveSkills"]
    stats["verifiedPVFEvidencePaths"] = evidence_paths["verifiedSourcePathCount"]
    report = {"passed": not errors, "errors": errors, "stats": dict(stats), "coverage": overlay["coverage"]["roles"],
              "skillsSha256": hashlib.sha256((target / "skills.json").read_bytes()).hexdigest(),
              "sourceVerification": {"path": str(source_path), "sha256": source_sha, "matchesDownloadedSourceSha256": source_sha == overlay["sourceSha256"], "size": after.st_size, "mtimeNs": after.st_mtime_ns},
              "frozenV01CatalogSha256": overlay["baseCatalogSha256"],
              "frozenV02SkillsSha256": frozen_v02_sha,
              "v02Comparison": overlay["coverage"].get("v02Comparison"),
              "evidenceLevels": overlay["coverage"].get("evidenceLevels"),
              "limitations": "Data integrity only; does not claim all active skills reconstructed, native engine equivalence, modern-client timing, or visual acceptance."}
    (target / "validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps({"passed": report["passed"], "stats": dict(stats), "errors": errors}, ensure_ascii=False))
    if errors:
        raise SystemExit(1)


def main():
    catalog_file = OUT / "catalog.json"
    catalog = json.loads(catalog_file.read_text("utf-8"))
    by_id = {entry["id"]: entry for entry in catalog["entries"]}
    errors, disabled_events, loop_examples = [], [], []
    stats, issues, scale_values = Counter(), Counter(), Counter()
    for entry in catalog["entries"]:
        filename = OUT / "animations" / (entry["id"] + ".json")
        if not filename.is_file():
            errors.append(["missing-animation", entry["id"]])
            continue
        animation = json.loads(filename.read_text("utf-8"))
        if (animation["id"], animation["role"]) != (entry["id"], entry["role"]):
            errors.append(["identity-or-role", entry["id"]])
        if bool(animation.get("fullyConsumed") and animation.get("frames")) != entry["supported"]:
            errors.append(["supported-state", entry["id"]])
        stats["animations"] += 1
        stats["frames"] += len(animation.get("frames", []))
        stats["fullyConsumedAnimations"] += bool(animation.get("fullyConsumed"))
        if animation.get("loopStart") is not None or animation.get("loopEnd") is not None:
            stats["loopMarkerAnimations"] += 1
            if len(loop_examples) < 4:
                loop_examples.append({key: animation.get(key) for key in ("id", "path", "loopStart", "loopEnd", "loopRepeatRaw")})
        for frame in animation.get("frames", []):
            for key in ("x", "y", "scaleX", "scaleY", "rotation"):
                value = frame.get(key)
                if not isinstance(value, (float, int)) or not math.isfinite(value):
                    errors.append(["invalid-transform", entry["id"], frame["index"], key])
            scale_values[(frame.get("scaleX"), frame.get("scaleY"))] += 1
            if len(frame.get("rgba", [])) != 4:
                errors.append(["rgba-shape", entry["id"], frame["index"]])
        for child in animation.get("layerAnimations", []):
            child_id = child["animationId"]
            if child_id not in by_id or by_id[child_id]["role"] != entry["role"]:
                errors.append(["child-reference", entry["id"], child_id])
        for event in animation.get("layerEvents", []):
            stats["layerEvents"] += 1
            stats["noneEffectAddEvents"] += bool(event.get("noneEffect"))
            out_of_range = event["frame"] < 0 or event["frame"] >= len(animation.get("frames", []))
            if out_of_range:
                disabled_events.append({"parent": entry["id"], "frame": event["frame"], "frameCount": len(animation.get("frames", []))})
                if event.get("supported") is not False or event.get("timeMs") is not None:
                    errors.append(["out-of-range-event-would-play", entry["id"], event["frame"]])
        issues.update(issue.split(":")[0] for issue in entry["issues"])
    for skill in catalog["skills"]:
        for field in ("animationIds", "candidateAnimationIds"):
            for animation_id in skill.get(field, []):
                if animation_id not in by_id or by_id[animation_id]["role"] != skill["role"]:
                    errors.append(["skill-animation-reference", skill["id"], animation_id])
        if skill["status"] == "registered-state" and not skill.get("bindingEvidence"):
            errors.append(["missing-registration-evidence", skill["id"]])
    for scene in catalog["scenes"]:
        referenced = [scene.get("parentAnimationId")] + [component.get("animationId") for component in scene.get("components", [])]
        for animation_id in referenced:
            if animation_id and (animation_id not in by_id or by_id[animation_id]["role"] != scene["role"]):
                errors.append(["scene-animation-reference", scene["id"], animation_id])
    if len(by_id) != len(catalog["entries"]):
        errors.append(["duplicate-entry-ids"])
    examples = []
    for role, skill_id, animation_id in (
        ("gunner_at", 232, "ani_b031c483fe5cb8dfa931e34e"),
        ("swordman_at", 145, "ani_aee59989970fef26803146b9"),
        ("mage", 249, "ani_d101ce9d1694c5f9e367a511"),
    ):
        skill = next(skill for skill in catalog["skills"] if skill["role"] == role and skill["skillId"] == skill_id)
        scene = next(scene for scene in catalog["scenes"] if scene.get("parentAnimationId") == animation_id)
        examples.append({"role": role, "skillId": skill_id, "skillRecordId": skill["id"], "animationId": animation_id,
                         "sceneId": scene["id"], "url": f"http://127.0.0.1:8800/ani?role={role}&skill={skill['id']}&scene={scene['id']}&id={animation_id}"})
    report = {
        "passed": not errors, "catalogSha256": hashlib.sha256(catalog_file.read_bytes()).hexdigest(),
        "builderSha256": hashlib.sha256((ROOT / "scripts/build_ani_workbench_catalog.cjs").read_bytes()).hexdigest(),
        "errors": errors, "stats": dict(stats), "issues": dict(issues), "explicitlyDisabledOutOfRangeLayerEvents": disabled_events,
        "scaleValueExamples": [{"scaleX": xy[0], "scaleY": xy[1], "frameCount": count} for xy, count in scale_values.most_common(10)],
        "loopExamples": loop_examples, "examples": examples,
        "limits": "Data integrity only. Does not establish modern-client pixel equivalence, native skill state-machine fidelity, or aesthetic acceptance.",
    }
    (OUT / "validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps({"passed": report["passed"], "stats": report["stats"], "disabledEvents": len(disabled_events), "errors": errors}, ensure_ascii=False))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    validate_v03()
