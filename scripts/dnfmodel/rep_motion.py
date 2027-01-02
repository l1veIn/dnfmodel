"""Plan offline motion guides from ordered, observed body poses. Standard library only."""
from __future__ import annotations

from functools import lru_cache
from statistics import median

from . import control
from .common import UserError


MIN_HOLD = 3  # Model cells, not decoded video frames.
FIRST = control.INTRO + control.WARMUP
MAX_POSES = (control.CELLS - FIRST) // MIN_HOLD


def _continuous(runs, count):
    """A gap has no pose evidence. Neither targets nor warm-up can cross it."""
    group = []
    for n, row in enumerate(runs, 1):
        keys = ("frame", "start_ms", "end_ms", "block")
        if not isinstance(row, dict) or any(type(row.get(k)) is not int for k in keys):
            raise UserError(f"录像第 {n} 个姿势缺少整数帧号、时间或区块号。")
        if not 0 <= row["frame"] < count:
            raise UserError(f"录像第 {n} 个姿势超出本体的 {count} 格，请核对职业与版本。")
        if row["end_ms"] < row["start_ms"]:
            raise UserError(f"录像第 {n} 个姿势的结束时间早于起始时间。")
        if group:
            prev = group[-1]
            if prev["block"] != row["block"] or row["start_ms"] > prev["end_ms"]:
                yield group
                group = []
            elif row["start_ms"] < prev["end_ms"]:
                raise UserError(f"录像第 {n} 个姿势与上一姿势时间交叠，请核对本体轨迹。")
        group.append(dict(row))
    if group:
        yield group


def _duration(row):
    return row["end_ms"] - row["start_ms"]


@lru_cache(maxsize=24)
def _profile(role):
    """Cache only the bundled annotations. A role scan may process hundreds of recordings."""
    info = control.query(role)
    segments = info.pop("segments")
    job = control.catalog()[info["body"]]
    idle, travel, normal, reference = {job["待机帧"]}, set(), set(), set()
    for seg in segments:
        # Only classify unambiguous labels. A running shot can still be a skill pose.
        name = seg["name"][2:]
        if name in ("待机", "休闲待机", "战斗待机", "站立", "站姿", "站立待机"):
            idle.update(seg["frames"])
        if seg["loop"] and name in ("走路", "跑步", "奔跑", "悬浮跑", "空手疾跑", "跑步后半"):
            travel.update(seg["frames"])
        (reference if seg["reference_only"] else normal).update(seg["frames"])
    return info, segments, job, idle, travel, normal, reference - normal


def _return_to_idle(rows):
    """Detect a slow repeating tail that also matches the opening pose pair.

    Never infer a stance from repetition alone: an attack can also repeat.
    Do not search for a cycle across missing, skipped or ambiguous poses.
    """
    for period in range(2, min(8, (len(rows) - 3) // 2) + 1):
        tail = rows[-2 * period:]
        ids = [r["frame"] for r in tail]
        poses = set(ids)
        if len(poses) < 2 or ids[:period] != ids[period:] or median(map(_duration, tail)) < 120:
            continue
        if (rows[0]["frame"], rows[1]["frame"]) not in zip(ids, ids[1:]):
            continue
        if any(r["frame"] not in poses for r in rows[2:-2 * period]):
            return poses
    return set()


def suggest_indices(plans, runs):
    """Recommend a chronological first cover of distinct skill poses, without deleting any plan."""
    if not plans:
        return []
    _, _, job, idle, travel, _, _ = _profile(plans[0]["role"])
    covered = idle | travel
    selected, position = [], 0
    for rows in _continuous(runs, job["帧数"]):
        # An inferred stance applies only inside the uninterrupted block where it was observed.
        stance = _return_to_idle(rows)
        remaining = len(rows)
        while remaining > 0:
            if position >= len(plans) or not 0 < plans[position]["n"] <= remaining:
                raise UserError("录像和动作段不对应，请从同一条录像重新生成候选段。")
            plan = plans[position]
            targets = set(plan["frames"])
            if not plan["reference_only"] and targets - covered - stance:
                selected.append(plan["index"])
                covered.update(targets - stance)
            remaining -= plan["n"]
            position += 1
    if position != len(plans):
        raise UserError("候选段超出录像记录，请核对录像与动作段版本。")
    return selected


def _cuts(rows, idle):
    """Fewest clips first. Prefer a balanced split after a pause or idle exit."""
    pause = max(180, 2 * median(map(_duration, rows)))
    # Per prefix: clip count, total cut penalty, start of last clip.
    best = [(0, 0, 0)]
    for end, row in enumerate(rows, 1):
        bonus = 40 if _duration(row) >= pause else 0
        if end < len(rows) and row["frame"] in idle and rows[end]["frame"] not in idle:
            bonus += 24
        choices = []
        for start in range(max(0, end - MAX_POSES), end):
            clips, score, _ = best[start]
            n = end - start
            penalty = n*n + 32 * max(0, 3 - n)**2
            choices.append((clips + 1, score + penalty - bonus, start))
        best.append(min(choices))
    spans = []
    end = len(rows)
    while end:
        start = best[end][2]
        spans.append((start, end))
        end = start
    return reversed(spans)


def _timing(idle, warmup, rows):
    """Minimise duration error on the actual 1,4,4,4,4 clock with a stable floor per pose."""
    clock = [0]
    for k in range(control.CELLS):
        clock.append(clock[-1] + control.CADENCE[k % len(control.CADENCE)])
    # Keep a brief gesture visible even beside a very long charge/idle in the source.
    ms = [_duration(row) for row in rows]
    cap = max(300, int(3 * median(ms)))
    weights = [min(cap, max(1, d)) for d in ms]
    total, budget = sum(weights), clock[-1] - clock[FIRST]
    # At each boundary keep only the best cumulative squared error for that end cell.
    costs = {FIRST: (0, [])}
    for i, w in enumerate(weights):
        last = control.CELLS - MIN_HOLD * (len(rows) - i - 1)
        candidates = {}
        for start, (cost, path) in costs.items():
            for end in range(start + MIN_HOLD, last + 1):
                error = (clock[end] - clock[start]) * total - budget * w
                score = cost + error * error
                if end not in candidates or score < candidates[end][0]:
                    candidates[end] = (score, path + [end])
        costs = candidates
    ends = costs[control.CELLS][1]
    spans = [[idle, 0, clock[control.INTRO]], [warmup, clock[control.INTRO], clock[FIRST]]]
    holds = []
    start = FIRST
    for row, end in zip(rows, ends):
        holds.append(end - start)
        spans.append([row["frame"], clock[start], clock[end]])
        start = end
    return dict(fps=control.FPS, T=clock[-1], tokens=control.CELLS, first=2, n=len(rows),
                spans=spans, holds=holds, hold=min(holds), long_hold_capped=max(ms) > cap)


def build_plans(role, runs):
    """Return control.render plans. Input intervals are [start_ms, end_ms) in replay order.

    runs maps target occurrences one-to-one, including repeats. The second pre-roll
    span gives the preceding pose as context without creating a second pickup target.
    """
    if not isinstance(role, str) or not role:
        raise UserError("请先指定录像对应的职业。")
    info, segments, job, idle, _, normal, special = _profile(role)
    plans = []
    for block in _continuous(runs, info["frame_count"]):
        for start, end in _cuts(block, idle):
            rows = block[start:end]
            ids = [r["frame"] for r in rows]
            warmup = block[start - 1]["frame"] if start else ids[0]
            timing = _timing(job["待机帧"], warmup, rows)
            targets = set(ids)
            context = targets | {warmup}
            related = [s for s in segments if not context.isdisjoint(s["frames"])]
            windows = [job["窗口"], *(s["window"] for s in related)]
            window = [max(axis) for axis in zip(*windows)]
            # A partial overlap with a known cycle gives no reliable depth labels.
            loop = any(s["loop"] and s["frames"] == ids for s in related)
            static, idle_only = len(targets) == 1, targets <= idle
            flags = []
            if static:
                flags.append("单一姿势，无法判断动作衔接")
            if idle_only:
                flags.append("整段为待机姿势")
            if targets & special:
                flags.append("包含旧动作表中只供参考的姿势")
            if targets - normal - special:
                flags.append("包含旧动作表未标注的本体帧，需复核轮廓与握点")
            if len(ids) != len(targets):
                flags.append("重复帧位按出现次序保留，回填时择优")
            if any(_duration(r) < 40 for r in rows):
                flags.append("有短于 40 毫秒的姿势，控片已延长供挑帧")
            if timing["long_hold_capped"]:
                flags.append("长停顿已缩短，原时长保留在录像记录中")
            if not loop and any(s["loop"] for s in related):
                flags.append("非已标注的完整循环，未套用远侧标色")
            volume, number = divmod(len(plans), 99)
            name = f"{number + 1:02}录像动作" + (f"第{volume + 1}卷" if volume else "")
            plans.append(dict(info, shared_with=list(info["shared_with"]), **timing,
                              name=name, index=len(plans) + 1, volume=volume + 1,
                              frames=ids, runs=rows, start_ms=rows[0]["start_ms"], end_ms=rows[-1]["end_ms"],
                              block=rows[0]["block"], window=window, loop=loop, tint=loop, coat=False,
                              pic2=any(s["pic2"] for s in related), idle_only=idle_only, static=static,
                              reference_only=static or idle_only or targets <= special, flags=flags))
    return plans
