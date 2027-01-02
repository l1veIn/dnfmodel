"""CPU-only timing proposals. No writes to the kit, original clip, or adopted frames."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read(path):
    return Path(path).read_text("utf-8-sig")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def best_path(scores, gap=4):
    """Maximise accumulated score, with unreachable predecessors explicitly absent."""
    links = []
    prev = None
    for row in scores:
        parent, step = {}, {}
        best = None
        for t, value in enumerate(row):
            if prev is not None:
                j = t - gap
                if j in prev and (best is None or prev[j] > prev[best]):
                    best = j
                if best is None:
                    continue
            if value is None:
                continue
            step[t] = float(value) + (prev[best] if best is not None else 0)
            parent[t] = best
        if not step:
            return []
        links.append(parent)
        prev = step
    if not prev:
        return []
    t = max(prev, key=prev.get)
    path = []
    for parent in reversed(links):
        path.append(t)
        t = parent[t]
    return path[::-1]


def decode(path, m, scale):
    import av
    import numpy as np
    frames = []
    w, h = m["w"], m["h"]
    with av.open(str(path)) as reader:
        stream = reader.streams.video[0]
        stream.codec_context.thread_count = 1
        require(stream.average_rate == 24, "时基不符，先核对帧率")
        for f in reader.decode(stream):
            require((f.width, f.height) == (w * scale, h * scale), "取景尺寸不符，先核对整段固定裁窗")
            require(len(frames) < m["T"], "多出解码帧")
            frames.append(f.reformat(width=w, height=h, format="rgb24").to_ndarray())
    require(len(frames) == m["T"], "视频不完整")
    return np.stack(frames)


def features(rgb):
    """Cheap preview masks against neutral matte. Never used to produce the delivered alpha."""
    import numpy as np
    edge = np.concatenate([rgb[:, 0], rgb[:, -1], rgb[:, :, 0], rgb[:, :, -1]], axis=1)
    bg = np.median(edge, axis=1).astype(np.int16)
    delta = np.abs(rgb.astype(np.int16) - bg[:, None, None, :]).max(axis=-1)
    matte = (delta > 26) | (np.ptp(rgb, axis=-1) > 22)
    area = matte.sum((1, 2))
    # Use the bottom region as an additional cue, not as a presumed shoe or ground plane.
    mask = matte[:, ::2, ::2]
    low = mask[:, int(mask.shape[1] * 0.58):]
    return mask, low, area


def propose(task, lane, out, *, task_sha, lane_sha, control_sha=None, usable_end=None):
    import numpy as np
    from PIL import Image, ImageDraw
    m = json.loads(read(task))
    motion = task.parent / m["motion"]
    require(motion.resolve().parent == task.parent.resolve(), "控片路径超出任务目录")
    require(digest(task) == task_sha and digest(lane) == lane_sha, "任务或回片已换版")
    sha = digest(motion)
    require(control_sha is None or sha == control_sha, "控片已换版")
    first, count = m["first"], m["n"]
    spans = m["spans"][first:first + count]
    require(0 <= first and 0 < count == len(spans) and 0 < m["T"] <= 2048, "缺正式格位")
    require(0 < m["w"] <= 1024 and 0 < m["h"] <= 1024, "任务尺寸异常")
    require(all(0 <= a < b <= m["T"] and str(slot) in m["org"] for slot, a, b in spans), "时窗或原点缺失")
    require(all(a[2] <= b[1] for a, b in zip(spans, spans[1:])), "时窗顺序不符")
    mids = [(a + b) // 2 for _, a, b in spans]
    ref = decode(motion, m, m["rz"])[mids]
    video = decode(lane, m, m["z"])
    end = len(video) if usable_end is None else usable_end
    require(spans[-1][-1] <= end <= len(video), "收尾排除范围侵入正片")
    base, base_low, ref_area = features(ref)
    cand, low, areas = features(video)
    require(bool((ref_area >= 25).all()), "控片中有空姿势，须核原始格位或留白")
    delta = np.abs(np.diff(video.astype(np.int16), axis=0)).mean((1, 2, 3))
    change = np.maximum(np.r_[0, delta], np.r_[delta, 0])
    times = np.arange(len(video))
    missing = np.flatnonzero(areas < 25).tolist()
    scores, reasons = [], []

    def overlap(a, b):
        return 2 * (a & b).sum((1, 2)) / np.maximum(a.sum() + b.sum((1, 2)), 1)

    for i, mid in enumerate(mids):
        # Cost for timing drift is deliberately small to retain later cycles and brief gestures.
        score = (0.72 * overlap(base[i], cand) + 0.28 * overlap(base_low[i], low)
                 - 0.0008 * abs(times - mid) - 0.004 * np.minimum(change, 12))
        scores.append([None if t in missing or not 0 < t < end-1 else float(x) for t, x in enumerate(score)])
    stable = [[v if change[t] < 3 and 1 <= t < len(video)-1 else None for t, v in enumerate(row)] for row in scores]
    chosen = best_path(stable)
    if not chosen:
        reasons.append("稳定帧无法连成完整时序，已列运动帧备选，须逐格复看")
        chosen = best_path(scores)
    require(len(chosen) == count, "找不到间隔至少 4 帧的完整时序，保留原片单独复查")
    if missing:
        reasons.append("正式时窗存在空帧" if any(a <= t < b for _, a, b in spans for t in missing)
                       else "仅预热或收尾存在空帧，核末势")
    if len(spans) > 1 and np.ptp(base.astype(int), axis=0).sum() > 50 and change.max() < 0.8:
        reasons.append("控制姿势变化而回片近乎静止")
    rows = []
    w, h = m["w"], m["h"]
    sheet = Image.new("RGB", (w * 6, (h + 22) * count), "#141820")
    draw = ImageDraw.Draw(sheet)
    for i, ((slot, a, b), t, mid, row) in enumerate(zip(spans, chosen, mids, scores)):
        ranked = sorted((k for k, v in enumerate(row) if v is not None), key=lambda k: -row[k])
        alternatives = []
        for k in ranked:
            if all(abs(k - q) >= 4 for q in [t, *alternatives]):
                alternatives.append(k)
                if len(alternatives) == 3:
                    break
        flags = []
        if not a <= t < b:
            flags.append("跨时窗")
        if row[t] < 0.55 or row[ranked[0]] - row[t] > 0.1:
            flags.append("复核姿势与换脚")
        if change[t] >= 3:
            flags.append("快动作")
        rows.append(dict(slot=slot, window=[a, b], org=m["org"][str(slot)], mid=mid, t=t,
                         alternatives=alternatives, score=round(row[t], 4), flags=flags))
        if "replay" in m:
            require(len(m.get("runs", [])) == count and m["runs"][i]["frame"] == slot,
                    "录像原始姿势和控片挑帧窗口不一致")
            run = m["runs"][i]
            rows[-1].update(occurrence=i+1, source_ms=[run["start_ms"], run["end_ms"]],
                            replay_sha256=m["replay"]["sha256"])
        images = [(f"#{slot} REF", ref[i]), (f"MID t{mid}", video[mid]), (f"PICK t{t}", video[t])]
        images.extend((f"ALT t{k}", video[k]) for k in alternatives)
        for col, (title, pixels) in enumerate(images):
            x, y = col * w, i * (h + 22)
            draw.text((x+2, y+3), title, fill="#ffcb71" if col == 2 else "white")
            sheet.paste(Image.fromarray(pixels), (x, y + 20))
    sheet.save(out / "timing.png", compress_level=2)
    require(digest(motion) == sha and digest(task) == task_sha and digest(lane) == lane_sha, "挑帧中途素材发生变化")
    return dict(rows=rows, reasons=reasons, missing=missing, control=str(motion), control_sha=sha,
                frames=len(video), loop=m.get("loop", False), board_sha=digest(out / "timing.png"))
