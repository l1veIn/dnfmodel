"""Build a local, auditable slot coverage proposal. No client bytes enter the distribution."""
from __future__ import annotations

from collections import defaultdict

from . import control, rep_catalog, rep_motion, rep_trace
from .common import UserError


def _cover(rows, info):
    """Greedy coverage. Overlaps remain in the movie as context; assign each target only once."""
    pending = set(range(info["frame_count"]))
    automatic, fallback = [], []
    options = [(r, set(r["frames"])) for r in rows]
    while options:
        def rank(pair):
            row, frames = pair
            fresh = len(frames & pending)
            return (fresh, -(len(row["frames"])-fresh), -len(row["flags"]), row["variant"] == "base",
                    row["end_ms"]-row["start_ms"])
        row, frames = max(options, key=rank)
        if pending.isdisjoint(frames):
            break
        automatic.append(dict(row, new_frames=sorted(pending & frames)))
        pending.difference_update(frames)
        options = [pair for pair in options if not pending.isdisjoint(pair[1])]
    for seg in info["segments"]:
        if seg["reference_only"]:
            continue
        extra = pending.intersection(seg["frames"])
        if extra:
            fallback.append(dict(name=seg["name"], frames=sorted(extra)))
            pending -= extra
    return dict(automatic=automatic, fallback=fallback, unassigned=sorted(pending))


def inspect_role(root, role):
    info = control.query(role)
    job = control.catalog()[info["body"]]
    records = rep_catalog.entries(root, role)
    rows, seen, errors, sources = [], set(), [], []
    linked = defaultdict(list)
    resources = defaultdict(list)
    with_pose = 0
    for rec in records:
        if rec["placeholder"]:
            continue
        try:
            result = rep_trace.read(root / rec["path"], job, layers="paths")
            runs = result["runs"]
            plans = rep_motion.build_plans(role, runs) if runs else []
        except (UserError, OSError) as exc:
            errors.append(dict(path=rec["path"], error=str(exc)))
            continue
        with_pose += bool(runs)
        seen.update(r["frame"] for r in runs)
        sources.append(dict(rec, **{k: result[k] for k in (
            "version", "sha256", "records", "skipped_records", "missing_command_ids")},
                            poses=len(runs), segments=len(plans)))
        for path in result["effect_observed"]:
            linked[path].append(rec["path"])
        for path in result["effect_resources"]:
            resources[path].append(rec["path"])
        for plan in plans:
            if plan["reference_only"]:
                continue
            rows.append(dict(rec, sha256=result["sha256"], **{key: plan[key] for key in (
                "index", "start_ms", "end_ms", "frames", "flags")}))
    return dict(role=role, body=info["body"], frame_count=info["frame_count"],
                shared_with=info["shared_with"], recordings=len(records), readable=len(sources),
                with_pose=with_pose, placeholders=sum(r["placeholder"] for r in records),
                placeholder_paths=[r["path"] for r in records if r["placeholder"]],
                errors=errors, observed=sorted(seen), unobserved=sorted(set(range(info["frame_count"])) - seen),
                sources=sources, effect_calls=dict(linked), effect_resources=dict(resources), **_cover(rows, info))


def index(root, roles):
    rows = [inspect_role(root, role) for role in roles]
    bodies = {}
    for row in rows:
        rig = bodies.setdefault(row["body"], dict(observed=set(), frame_count=row["frame_count"]))
        rig["observed"].update(row["observed"])
    summary = {k: sum(row[k] for row in rows) for k in ("recordings", "readable", "with_pose", "placeholders")}
    summary.update(roles=len(rows), bodies=len(bodies), errors=sum(len(row["errors"]) for row in rows),
                   unique_slots=sum(r["frame_count"] for r in bodies.values()),
                   observed_slots=sum(len(r["observed"]) for r in bodies.values()))
    return dict(schema=1, summary=summary, roles=rows)
