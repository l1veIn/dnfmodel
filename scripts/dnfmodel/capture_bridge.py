"""Isolated adapter to the kit. Only local recording needs its own model interpreter.

Do not import the kit into the main CLI: it binds role, paths and hook modules
at import time. A check builds the real encoder graph in a temporary input
directory. It never starts a backend. Only record uses the kit's recording
queue, memory watchdog, retry policy, per-segment seed cap and GPU lock.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import uuid


def require(condition, problem):
    if not condition:
        raise ValueError(problem)


def digest(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load(path):
    return json.loads(path.read_text("utf-8-sig"))


def save(path, payload):
    temp = path.with_name(uuid.uuid4().hex + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), "utf-8")
    os.replace(temp, path)


def allocation(pool, project, stage):
    name = hashlib.sha256((project + "\n" + stage).encode()).hexdigest()
    return Path(pool) / "slots" / (name + ".json")


def claim(path, row):
    path.parent.mkdir(exist_ok=True, parents=True)
    try:
        with path.open("x", encoding="utf-8") as f:
            json.dump(row, f, ensure_ascii=False)
    except FileExistsError:
        return False
    return True


@contextlib.contextmanager
def exclusive(path):
    """OS releases this extra inter-process lock even after a worker crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b" ")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise ValueError("另一个工作进程正在操作同一资源，请先处理已占用段。") from e
        yield


def configure(ctx, key, desc, backs):
    """Override only process-local switches, never write 分段 or the job library."""
    spec = ctx.SEGS["分段"][key]
    if backs is not None:
        require(set(backs) <= set(spec["帧"]), f"{key} 背向格位不属于原版动作。")
    action = desc.get("动作", {}).get(key) or ctx.JOB.get("动作描述", {}).get(key, "")
    if backs == [] and re.search(r"back (?:is )?(?:fully )?to the camera|seen from behind|facing away", action, re.I):
        raise ValueError(f"{key} 动作描述含明确背向，但登记为纯正面。请核对格位和动作文本。")
    suspect = bool(re.search(r"背身|背向|背射|转身|回身|旋身|背面|前滚|翻滚|back (?:is )?(?:fully )?to the camera|"
                             r"seen from behind|facing away|<Picture 2>", key + " " + action, re.I))
    if backs or spec.get("背面图") or suspect:
        spec["背面图"] = 1
    if spec.get("绿衣摆"):
        # The toolkit appends a profession-specific string AFTER reading the
        # character description. Ignore the former costume by default.
        ctx.JOB["衣摆描述"] = " " + (desc.get("衣摆描述") or
            "The green panels are motion guides only. Ignore their costume and preserve the outfit in Picture 1.")
    return suspect


def validate_text(key, spec, desc, job, text):
    own = desc.get("动作", {}).get(key)
    action = own or job.get("动作描述", {}).get(key, "")
    require(action and action.strip() in text, f"{key} 最终任务未包含完整动作描述。")
    require(not re.search(r"@[A-Za-z]+@", text), f"{key} 提示词模板未展开。")
    if not own:
        hits = [w for w in job.get("描述要改的词", []) if re.search(r"\b" + re.escape(w), action, re.I)]
        require(not hits, f"{key} 旧职业动作带服饰词 {hits}，请在本角色描述中改写该段。")
    for token in desc.get("禁用词", []):
        require(token and token.casefold() not in text.casefold(), f"{key} 最终任务仍含禁用词 {token}。")
    if spec.get("绿衣摆") and not desc.get("衣摆描述"):
        require("brown split coat tails" not in text.lower(), f"{key} 仍含旧角色长衣摆。")


@contextlib.contextmanager
def action_note(control, key, desc, job, note):
    if not note:
        yield
        return
    original = control.text
    action = desc.get("动作", {}).get(key) or job.get("动作描述", {}).get(key)
    def extra(k, spec):
        text = original(k, spec)
        require(k == key and action and text.count(action) == 1, "动作补充没有唯一的插入位置。")
        return text.replace(action, action.rstrip() + " " + note)
    control.text = extra
    try:
        yield
    finally:
        control.text = original


def validate_task(m, role, key, spec, backs):
    require(m["name"] == key and m["role"] == role, f"{key} 角色或动作名称不匹配。")
    require(m["pic2"] in (0, 1), f"{key} pic2 必须是 0 或 1。")
    require(not (backs or spec.get("背面图")) or m["pic2"], f"{key} 应使用背图，实际任务 pic2=0。")
    require(all(m[k] == key[:2] + tail for k, tail in (("A", "_A.png"), ("back", "_back.png"), ("motion", "_motion.mp4"))),
            f"{key} 定妆或控制片名与段号不符。")
    require(m["w"] > 0 and m["h"] > 0 and not ((m["w"] | m["h"]) % 8)
            and m["z"] > 0 and m["rz"] > 0 and bool(m["loop"]) == bool(spec.get("循环")), f"{key} 窗口或循环标记异常。")
    first, n = m["first"], m["n"]
    segments = m["spans"]
    require(first >= 0 and n > 0 and first + n <= len(segments), f"{key} 起止范围错误。")
    require([i for i, _, _ in segments[first:first+n]] == spec["帧"], f"{key} 格位与职业原版不一致。")
    prev = 0
    for i, start, end in segments:
        origin = m["org"].get(str(i))
        require(start == prev and end > start and origin and len(origin) == 2, f"{key} 时点有断层或格位 {i} 缺少原点。")
        prev = end
    require(prev == m["T"], f"{key} 时点与控制片长度不符。")


def graph_inputs(graph, m, directory):
    """Read the nodes actually wired to H3, including their copied input bytes."""
    inputs = graph["6"]["inputs"]
    require(inputs["ref_images.ref_image_0"] == ["5", 0] and inputs["ref_videos.ref_video_0"] == ["8", 0]
            and graph["8"]["inputs"]["video"] == ["7", 0], "编码节点未实际接入正面或动作。")
    require((inputs["width"], inputs["height"], inputs["length"]) ==
            (m["w"]*m["z"], m["h"]*m["z"], m["T"]), "实际编码尺寸或时长不一致。")
    files = {"A": graph["5"]["inputs"]["image"], "motion": graph["7"]["inputs"]["file"]}
    ref = inputs.get("ref_images.ref_image_1")
    if m["pic2"]:
        require(ref == ["9", 0], "pic2 已开，但编码节点没有接入背面图。")
        files["back"] = graph["9"]["inputs"]["image"]
    else:
        require(ref is None, "单图任务意外引用其他背面图。")
    require(all(f == "cur_" + m[k] for k, f in files.items()), "录制输入串段。")
    return {key: sha(directory / name) for key, name in files.items()}


def validate_views(ctx, control, m, source):
    """Compare task refs to the chosen sprites, not only to each other."""
    with TemporaryDirectory() as tmp:
        heights = []
        for key, view in (("A", "正面"), ("back", "背面参考" if ctx.sheet_file("背面参考") else "背面")):
            sprite = ctx.sheet(view)
            heights.append(ctx.crop(sprite).shape[0])
            expected = Path(tmp) / m[key]
            control.pic(sprite, expected, m["w"], m["h"])
            require(ctx.np.array_equal(ctx.rd(source / m[key]), ctx.rd(expected)), f"{view}任务图与已选定妆不符。")
        require(abs(heights[0]-heights[1]) <= 2, f"已选正背高度 {heights}，相差超过 2 格。")
    with control.av.open(str(source / m["motion"])) as video:
        stream = video.streams.video[0]
        require((stream.width, stream.height, stream.average_rate) == (m["w"]*m["rz"], m["h"]*m["rz"], 24),
                "控制片尺寸或帧率不一致。")
        require(sum(1 for _ in video.decode(video=0)) == m["T"], "控制片实际帧数不匹配。")


def inspect_stage(ctx, control, record, key, backs, desc):
    spec = ctx.SEGS["分段"][key]
    base = ctx.OUT / "任务"
    matches = [f for f in base.glob(key[:2] + "*.json") if f.name[2] not in "._" and "api" not in f.name]
    path = base / (key + ".json")
    require(matches == [path], f"{key} 任务缺失或同段存在多个任务。")
    m = load(path)
    require(ctx.task(key) == m, "工具包实际读入的任务不一致。")
    validate_task(m, ctx.NAME, key, spec, backs)
    text = path.with_suffix(".txt").read_text("utf-8").strip()
    validate_text(key, spec, desc, ctx.JOB, text)
    # Retain the actual attached-ref flag on a deliberately dual-reference task.
    effective = dict(spec, 背面图=m["pic2"])
    require(text == control.text(key, effective).strip(), f"{key} 最终任务文本与当前角色描述或衣摆设置不一致，先复核再备料。")
    validate_views(ctx, control, m, base)
    original = record.backend.IN
    try:
        with TemporaryDirectory() as tmp:
            record.backend.IN = Path(tmp)
            graph = record.graph("E", record.Files(key, 0))
            selected = graph_inputs(graph, m, record.backend.IN)
    finally:
        record.backend.IN = original
    require(graph["6"]["inputs"]["prompt"] == text, "编码节点没有使用当前任务的完整提示词。")
    require(selected == {k: sha(base / m[k]) for k in selected}, "编码时参考图或控制片内容发生变动。")
    require(backs is not None, f"{key} 尚未逐格标记背向，按原版编号给 --back {key[:2]}=格位列表，纯正面填 -。")
    review = ctx.OUT / "审图" / ("控制_" + key[:2] + ".png")
    require(review.is_file(), f"{key} 缺控制审图。")
    evidence = dict(graph={k: v for k, v in graph.items() if k != "40"}, files=selected, task=m, backs=sorted(backs),
                    workflow=sha(ctx.ENG / "模板/工作流.json"), adapter=sha(ctx.ENG / "record.py"),
                    review=sha(review), prompt=sha(path.with_suffix(".txt")))
    return dict(ok=True, project=ctx.NAME, stage=key[:2], task=str(path), window=[m["w"], m["h"]],
                slots=spec["帧"], back_slots=backs, pic2=bool(m["pic2"]), review=str(review),
                task_sha=sha(path), control_sha=selected["motion"], files=selected,
                prompt=str(path.with_suffix(".txt")), input_sha256=digest(evidence))


@contextlib.contextmanager
def preparing(pool, name, no):
    if not pool:
        yield
        return
    path = allocation(pool, name, no)
    row = dict(project=name, stage=no, owner="prepare", ticket=uuid.uuid4().hex)
    require(claim(path, row), f"{name} {no} 已有占用票，不能替换控制和任务。")
    try:
        yield
    finally:
        if path.exists() and load(path) == row:
            path.unlink()


def prepare(ctx, control, record, key, req, desc):
    """Publish the task JSON last, back up changed inputs before replacement."""
    no = key[:2]
    base = ctx.OUT / "任务"
    out = base / (key + ".json")
    matches = [p for p in base.glob(no + "*.json") if p.name[2] not in "._" and "api" not in p.name]
    require(not matches or matches == [out], f"{key} 已有同号异名任务，不改现有输入。")
    if out.exists() and not req["revise"]:
        return
    require(not record.queue_file().exists(), "该工程仍有未完成的本机录制队列。")
    running = record.running()
    require(not running or running["角色"] != ctx.NAME, "同角色仍在录制。")
    spec = ctx.SEGS["分段"][key]
    validate_text(key, spec, desc, ctx.JOB, control.text(key, spec))
    ctx.OUT.mkdir(exist_ok=True, parents=True)
    with preparing(req["pool"], ctx.NAME, no), TemporaryDirectory(dir=ctx.OUT) as tmp:
        source = Path(tmp)
        control.OUT = source
        try:
            control.make(key)
            m = load(source / "任务" / out.name)
            validate_task(m, ctx.NAME, key, spec, req["views"].get(no))
            validate_views(ctx, control, m, source / "任务")
            # The toolkit prints a warning on crop loss. Treat that as a
            # preflight failure here, before the new task becomes visible.
            def count(frame):
                return int((frame[..., 3] > 0).sum())
            for i in spec["帧"]:
                actor = control.doll(i, int(bool(m["loop"])), m["coat"])
                require(count(actor) == count(control.cut(actor, i, m)), f"{key} {i} 格原版出窗，需加大窗口。")
        finally:
            control.OUT = ctx.OUT
        if out.exists():
            old = load(out)
            require(all(old[k] == m[k] for k in ("spans", "first", "n", "org", "z", "rz", "w", "h")),
                    "新任务的落格坐标、窗口或时间轴已变。请用独立版本保留旧片对应关系。")
        files = [p.relative_to(source) for p in source.rglob("*") if p.is_file()]
        files.sort(key=lambda f: f.suffix == ".json")
        existing = [f for f in files if (ctx.OUT / f).exists()]
        if existing:
            require(req["revise"], f"{key} 已有部分输入，请先核对已有任务。")
            backup = ctx.OUT / "备料历史" / (no + "_" + uuid.uuid4().hex)
            for f in existing:
                (backup / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ctx.OUT / f, backup / f)
                require(sha(backup / f) == sha(ctx.OUT / f), "备料快照不完整。")
        for f in files:
            (ctx.OUT / f).parent.mkdir(parents=True, exist_ok=True)
            os.replace(source / f, ctx.OUT / f)


def check_selected(ctx, control, record, req):
    parts, rows = req["stages"], []
    desc = load(ctx.RD / "描述.json")
    ctx.hook("doll")  # load per-character overrides before applying the safe coat prompt
    # Compatibility with projects that already used a character-specific hook
    # to remove the template clothing. Do not inherit the profession default.
    coat = ctx.JOB.get("衣摆描述")
    if (ctx.RD / "钩子.py").exists() and coat and coat != load(ctx.JD / "资料.json").get("衣摆描述"):
        desc.setdefault("衣摆描述", coat.strip())
    if req["group"]:
        require(len(parts) in (2, 3), "拼栏只接受同角色的两或三段。")
        if req["cmd"] == "prepare":
            group = [ctx.SEGS["分段"][ctx.seg(no)] for no in parts]
            dims = [s.get("窗口") or ctx.JOB["窗口"] for s in group]
            for no in parts:
                configure(ctx, ctx.seg(no), desc, req["views"].get(no))
            dual = any(s.get("背面图") for s in group)
            for spec in group:
                spec["窗口"] = [max(v) for v in zip(*dims)]
                if dual:
                    spec["背面图"] = 1
    for no in parts:
        try:
            key = ctx.seg(no)
            require(len([k for k in ctx.SEGS["分段"] if k.startswith(no)]) == 1, "角色分段编号重复。")
            backs = req["views"].get(no)
            configure(ctx, key, desc, backs)
            with action_note(control, key, desc, ctx.JOB, req["notes"].get(no)):
                if req["cmd"] == "prepare":
                    prepare(ctx, control, record, key, req, desc)
                rows.append(inspect_stage(ctx, control, record, key, backs, desc))
        except (OSError, KeyError, ValueError, TypeError, IndexError, SystemExit) as e:
            rows.append(dict(ok=False, stage=no, error=str(e)))
    result = dict(ok=all(r["ok"] for r in rows), project=ctx.NAME, rows=rows)
    if result["ok"] and req["group"]:
        keys = {(tuple(r["window"]), r["files"]["A"], r["files"].get("back")) for r in rows}
        if len(keys) != 1:
            result.update(ok=False, error="拼栏的窗口、定妆像素或背面接入不一致。按窗口及图数分组，勿混用。")
    return result


def cache_paths(folder, ticket, seed):
    location = folder / "按输入缓存" / ticket
    return location / "encoder.cond.pt", location / f"s{seed}.lat.pt"


def guarded_worker(ctx, record, req, row):
    """Called by the kit's own queue instead of a bare record.py _跑.

    Apply a cache namespace in this worker only. Unversioned legacy .pt files
    and all .mp4s are untouched. Each completed stage receives a hash receipt.
    """
    no, seed = row["stage"], req["seed"]
    require(sys.argv[2:] == [no, str(seed)], "实际启动段号或种子与签收不符。")
    state = load(allocation(req["pool"], ctx.NAME, no))
    require(state["owner"] == "local" and state["ticket"] == req["ticket"] and state["seed"] == seed
            and state["status"] == "running", "当前段已失去本地领取凭证。")
    original_files, original_graph, original_note = record.Files, record.graph, record.note
    cond, latent = cache_paths(ctx.OUT / "录像", req["ticket"], seed)
    cond.parent.mkdir(parents=True, exist_ok=True)
    stages = {"E": cond, "S": latent}
    for file in stages.values():
        if file.exists():
            receipt = file.with_suffix(".sha256")
            if not receipt.is_file() or receipt.read_text("ascii") != sha(file):
                file.rename(file.with_name(uuid.uuid4().hex + ".unverified"))

    class Files(original_files):
        def __init__(self, key, number):
            super().__init__(key, number)
            self.C, self.L = cond, latent

    def graph(step, files):
        g = original_graph(step, files)
        if step == "E":
            m = ctx.task(files.k)
            require(graph_inputs(g, m, record.backend.IN) == row["files"], "编码输入在领取后发生变化。")
            require(g["6"]["inputs"]["prompt"] == prompt, "提示词在领取后发生变化。")
        return g

    def note(**event):
        original_note(**event)
        file = stages.get(event["步骤"])
        if file:
            file.with_suffix(".sha256").write_text(sha(file), "ascii")

    prompt = Path(row["prompt"]).read_text("utf-8").strip()
    record.Files, record.graph, record.note = Files, graph, note
    record.one(no, str(seed))


def previous_takes(path, project, stage, used, seed):
    """A removed allocation by itself is not permission to redo good clips."""
    history = path.parent.parent / ".picks" / "faults" / path.stem
    old_seeds = {str(value) for value in used}
    archived = set()
    for entry in history.glob("*.json"):
        fault = load(entry)
        old = fault["previous"]
        require(fault["project"] == project and fault["stage"] == stage
                and fault["reason"].strip() and re.fullmatch("[a-f0-9]{64}", fault["source"]),
                "坏段履历与本次任务不一致。")
        if old.get("owner") == "local":
            require(old["project"] == project and old["stage"] == stage and old["video_sha256"] == fault["source"]
                    and sha(Path(old["video"])) == fault["source"], "原始坏段录像与归档不一致。")
            archived.add(str(old["seed"]))
    require(str(seed) not in old_seeds | archived, "重录必须选择未用过的新种子。")
    require(old_seeds <= archived, "本段已有录像或采样记录。先核实在途任务、复取原片，确认仍需重录再用 picks transfer。")
    return old_seeds | archived


def record_one(ctx, control, record, req, row):
    no, seed = row["stage"], req["seed"]
    path = allocation(req["pool"], ctx.NAME, no)
    state = dict(project=ctx.NAME, stage=no, owner="local", seed=seed, ticket=req["ticket"],
                 task=row["task"], task_sha=row["task_sha"], control_sha=row["control_sha"],
                 input_sha256=row["input_sha256"], status="running", review=req["review"])
    video = ctx.OUT / "录像" / f"{no}_s{seed}.mp4"
    with exclusive(ctx.WORK / ".dnfmodel-capture.lock"):
        if path.exists():
            return dict(ok=True, skipped=True, reason="已有占用票，未重复录制。", slot=str(path))
        require(not record.running() and not record.queue_file().exists(), "本机已有队列，未启动。")
        require(not record.FLAG.exists(), "当前有暂停标记，先核对队列。")
        require(not ctx.asset("录像", video.name), "同段同种子已有录像，先复核原片。")
        used = previous_takes(path, ctx.NAME, no, record.seeds(no), seed)
        require(len(used) < record.MAXSEED, "该段已到种子上限。")
        if not claim(path, state):
            return dict(ok=True, skipped=True, reason="另一方已领取，未启动。", slot=str(path))
        try:
            # The upstream queue starts [python, __file__, '_跑', no, seed].
            # Route that one subprocess through this adapter for cache checks.
            os.environ["DNF_CAPTURE_WORKER"] = json.dumps([str(ctx.ROOT), req])
            record.__file__ = str(Path(__file__).resolve())
            record.main([(no, str(seed))])
            require(video.is_file() and video.stat().st_size, "未生成回片，检查暂停标记与队列。")
            with control.av.open(str(video)) as stream:
                require(next(stream.decode(video=0), None) is not None, "视频解码失败。")
            current = check_selected(ctx, control, record, req)
            require(current["ok"] and current["rows"][0]["input_sha256"] == req["ticket"], "录制过程中输入发生变化。")
            require(load(path) == state, "本机占用票已变化，未登记回片。")
            state.update(status="received", video=str(video), video_sha256=sha(video))
            save(path, state)
            return dict(ok=True, slot=str(path), **state)
        except BaseException as e:
            if path.exists() and load(path) == state:
                save(path, dict(state, status="hold", error=str(e)[-400:]))
            raise


def main():
    # Keep scripts/dnfmodel/secrets.py from shadowing the standard library
    # when the standalone adapter imports NumPy in the kit interpreter.
    sys.path[:] = [x for x in sys.path if Path(x).resolve() != Path(__file__).resolve().parent]
    worker = sys.argv[1] == "_跑"
    if worker:
        folder, req = json.loads(os.environ["DNF_CAPTURE_WORKER"])
    else:
        folder, req = sys.argv[1], json.load(sys.stdin)
    sys.path.insert(0, str(Path(folder) / "引擎"))
    import paths
    # Preparing references and inspecting the graph only require the workbench environment.
    python = paths.comfy_python() if req["cmd"] == "record" else Path(sys.executable)
    if not worker and python.resolve() != Path(sys.executable).resolve():
        require(len(sys.argv) == 2, "工具包指定的 Python 未切换成功。")
        result = subprocess.run([str(python), "-B", "-X", "utf8", __file__, folder, "--kit-python"],
                                input=json.dumps(req), text=True, encoding="utf-8")
        return result.returncode
    os.environ["XGY_ROLE"] = req["project"]
    import ctx
    import control
    import record
    if req["cmd"] == "prepare":
        with exclusive(ctx.OUT / ".capture-prepare.lock"):
            result = check_selected(ctx, control, record, req)
    else:
        result = check_selected(ctx, control, record, req)
    if req["cmd"] == "record" and result["ok"]:
        row = result["rows"][0]
        require(len(req["stages"]) == 1 and req["review"].strip() and req["ticket"] == row["input_sha256"],
                "复核后本段输入发生变化，请重新 check。")
        if worker:
            guarded_worker(ctx, record, req, row)
            return 0
        result = record_one(ctx, control, record, req, row)
    if worker:
        print(result, file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    try:
        code = main()
    except (Exception, SystemExit) as exc:
        print(json.dumps(dict(ok=False, error=str(exc)), ensure_ascii=False))
        code = 1 if sys.argv[1] == "_跑" else 0
    sys.exit(code)
