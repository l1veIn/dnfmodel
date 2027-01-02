"""Local, resumable receipt inbox and independent, reviewable per-lane proposals."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import uuid

from .common import emit, UserError
from .pick_frames import digest, read, require, propose

ROLES = ("timing", "gear", "identity")
VERSION = 1


def key(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def load(file):
    return json.loads(read(file))


def save(file, data):
    tmp = file.with_name(file.name + "." + uuid.uuid4().hex)
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, file)


@contextmanager
def db(folder):
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(folder / "review.db", timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute("""CREATE TABLE IF NOT EXISTS lanes (
            id TEXT PRIMARY KEY, project TEXT, stage TEXT, revision TEXT, state TEXT, error TEXT, elapsed REAL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS reviews (
            id TEXT, role TEXT, agent TEXT, token TEXT, status TEXT, evidence TEXT,
            PRIMARY KEY(id,role))""")
        con.execute("""CREATE TABLE IF NOT EXISTS history (
            stamp REAL, id TEXT, role TEXT, agent TEXT, action TEXT, detail TEXT)""")
        yield con
        con.commit()
    finally:
        con.close()


@contextmanager
def exclusive(file):
    """OS releases a file lock on process death. Never treat an old timestamp as permission."""
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a+b") as f:
        if not f.tell():
            f.write(b"0")
            f.flush()
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True


def file_pair(task, video, project, stage, task_sha, lane_sha, control_sha=None, **extra):
    task, video = task.resolve(), video.resolve()
    m = load(task)
    require(task.name.startswith(stage) and m["role"] == project and m["name"].startswith(stage),
            "角色、任务或段号不同")
    require(re.fullmatch(r"[0-9]{2}", stage) and project and not set('/\\:').intersection(project)
            and project not in (".", ".."), "角色或段号不合法")
    require(digest(task) == task_sha and digest(video) == lane_sha, "任务或栏内容变更")
    motion = task.parent / m["motion"]
    require(motion.resolve().parent == task.parent.resolve(), "控片不在任务目录")
    require(control_sha is not None and digest(motion) == control_sha, "控片不对应")
    return dict(project=project, stage=stage, task=str(task), video=str(video), task_sha=task_sha,
                lane_sha=lane_sha, control_sha=control_sha, **extra)


def cloud(folder, receipt, splitter, toolkit, alternate=None):
    r = load(receipt)
    project, job, video = r["project"], Path(r["job"]), Path(r["video"])
    require(job.is_absolute() and video.is_absolute(), "需要原片和备料的绝对路径")
    mf = job / "素材.json"
    m = load(mf)
    require(digest(mf) == r["manifest"] and digest(video) == r["source"], "清单或原片校验失败")
    require(all(r[k] == m[k] for k in ("group", "role", "project")), "回执与备料不一致")
    if len(m["group"]) == 1 and "layout" not in m:
        m["layout"] = [dict(id=m["group"][0], task=m["task"], sha=m["motion"])]
    require(m["group"] == [v["id"] for v in m["layout"]] and len(set(m["group"])) == len(m["group"])
            and all(re.fullmatch("[0-9]{2}", v) for v in m["group"]), "栏位、编号或顺序不符")
    explicit = alternate and (r["source"],r["manifest"]) == alternate[:2]
    if explicit:
        dest = alternate[2]
    elif r.get("split"):
        dest = Path(r["split"])
    else:
        dest = folder / "splits" / key(r["manifest"], r["source"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        with exclusive(dest.with_suffix(".lock")) as acquired:
            if not acquired:
                return []
            if not dest.exists():
                require(splitter and splitter.is_file(), "需要本机 leadde-video 的 triples.py 或现有检查目录")
                temp = dest.with_name(dest.name + "." + uuid.uuid4().hex)
                result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(splitter), "split", "--job", str(job),
                                        "--video", str(video), "--out", str(temp)], capture_output=True, timeout=300)
                require(result.returncode in (0, 2) and (temp / "检查.json").is_file(),
                        "分栏未完成 " + (result.stderr or result.stdout).decode("utf8", "replace")[-320:])
                temp.rename(dest)
    check = load(dest / "检查.json")
    require(all(check[k] == r[k] for k in ("manifest", "source", "project", "group")), "分栏与回执不一致")
    rows = []
    for layout in m["layout"]:
        stage = layout["id"]
        if explicit and stage not in check["stages"]:
            continue
        try:
            info = check["stages"][stage]
            require(info.get("status") == "已拆待审" and not info.get("missing") and info.get("border", 0) >= 1,
                    "检查原始画幅、收尾缺帧与四边，保留同批其他栏")
            require(info["task"] == layout["task"], "任务签名不一致")
            if "task_path" in layout:
                task = Path(layout["task_path"])
                require(task.is_absolute() and task.parent.parent.name == project, "核对任务路径与角色")
            else:
                require(toolkit and Path(project).name == project and project not in ("", ".", ".."), "旧清单需要 --toolkit")
                candidates = list((toolkit / "工作区" / project / "任务").glob(stage + "*.json"))
                require(len(candidates) == 1, "同段任务不唯一")
                task = candidates[0]
            tail = info.get("tail_review")
            if tail:
                m0 = load(task)
                end = m0["spans"][m0["first"]+m0["n"]-1][2]
                require(end == tail["end"] and info.get("original_missing")
                        and all(n > end for n in info["original_missing"]), "正式动作中有缺帧或收尾版本不符")
            rows.append(file_pair(task, dest / f"{stage}.mp4", project, stage, layout["task"], info["sha"],
                                  layout["sha"], source=r["source"], original=str(video), manifest=r["manifest"],
                                  manifest_path=str(mf), crop=info.get("crop"), receipt=str(receipt),
                                  verified_window=bool(explicit), tail=tail, split_report=str(dest/"检查.json"),
                                  split_sha=digest(dest/"检查.json")))
        except Exception as exc:
            rows.append(dict(project=project, stage=stage, error=str(exc), source=r["source"], manifest=r["manifest"],
                             receipt=str(receipt), original=str(video)))
    return rows


def local(receipt):
    r = load(receipt)
    if r.get("owner") != "local" or r.get("status") != "received":
        return []
    task, lane = Path(r["task"]), Path(r["video"])
    return [file_pair(task, lane, r["project"], r["stage"], r["task_sha"], r["video_sha256"],
                      r["control_sha"], source=r["video_sha256"], original=str(lane),
                      manifest=r["input_sha256"], receipt=str(receipt))]


def validate(folder, row):
    path = folder / row["id"] / "proposal.json"
    require(row["revision"] and digest(path) == row["revision"], "挑帧建议被改动")
    proposal = load(path)
    files = [(Path(proposal[k]), proposal[v]) for k, v in (
        ("task", "task_sha"), ("video", "lane_sha"), ("control", "control_sha"), ("original", "source"))]
    if "manifest_path" in proposal:
        files.append((Path(proposal["manifest_path"]), proposal["manifest"]))
    if "split_report" in proposal:
        files.append((Path(proposal["split_report"]), proposal["split_sha"]))
    files.append((path.parent / "timing.png", proposal["board_sha"]))
    require(all(digest(p) == h for p, h in files), "原片、任务、控片或复核图已改变，先核版本")
    return proposal


def process(folder, data, retry=False):
    ident = key(VERSION, data["project"], data["stage"], data["manifest"], data["source"])
    start = time.monotonic()
    with exclusive(folder / "locks" / ident) as acquired:
        if not acquired:
            return "busy"
        with db(folder) as con:
            old = con.execute("SELECT * FROM lanes WHERE id=?", (ident,)).fetchone()
        if old and old["state"] == "transferred":
            return "transferred"
        if old and old["revision"]:
            try:
                adopted = validate(folder, old)
                require(adopted.get("verified_window") or not data.get("error"), data.get("error"))
            except (ValueError, OSError, KeyError) as exc:
                with db(folder) as con:
                    con.execute("UPDATE lanes SET error=? WHERE id=?", (str(exc),ident))
                raise
            if old["error"]:
                with db(folder) as con:
                    con.execute("UPDATE lanes SET error='' WHERE id=?", (ident,))
            return "reused"
        if old and old["state"] == "held" and not retry:
            return "held"
        out = folder / ident
        out.mkdir(exist_ok=True)
        rev, error = "", ""
        try:
            require(not data.get("error"), data.get("error"))
            selected = propose(Path(data["task"]), Path(data["video"]), out, task_sha=data["task_sha"],
                               lane_sha=data["lane_sha"], control_sha=data["control_sha"],
                               usable_end=(data.get("tail") or {}).get("end"))
            save(out / "proposal.json", dict(**data, **{k:v for k,v in selected.items() if k not in data}, id=ident,
                                              version=VERSION, board=str(out / "timing.png")))
            rev = digest(out / "proposal.json")
        except Exception as exc:
            error = f"{type(exc).__name__} {exc}"
            save(out / "held.json", data)
        state = "held" if error else "pending"
        with db(folder) as con:
            con.execute("INSERT OR REPLACE INTO lanes VALUES(?,?,?,?,?,?,?)",
                        (ident, data["project"], data["stage"], rev, state, error, time.monotonic()-start))
            if rev:
                con.executemany("INSERT INTO reviews VALUES(?,?,NULL,NULL,'open',NULL)", [(ident, x) for x in ROLES])
        return state


def scan(pool, splitter=None, toolkit=None, workers=3, watch=0, retry=False, use_split=None):
    from collections import Counter
    folder = pool / ".picks"
    require(1 <= workers <= 16 and watch >= 0, "请指定 1–16 个 CPU 工人和非负监听秒数")
    start = time.monotonic()
    seen, errors, counts = {}, {}, Counter()
    alternate = None
    selected = None
    if use_split:
        require(retry, "指定重取目录时须显式使用 --retry")
        proof = load(use_split/"检查.json")
        alternate = (proof["source"], proof["manifest"], use_split.resolve())
        selected = set()
        for receipt in pool.glob("*/回片/*.json"):
            r = load(receipt)
            if (r.get("source"),r.get("manifest")) == alternate[:2]:
                selected.add(receipt)
        require(len(selected)==1 and proof.get("stages"), "重取目录未唯一匹配本期回片或没有待查段")
    # Split and select independently. A long third lane must not stall the next job.
    with ThreadPoolExecutor(min(2, workers)) as io, ThreadPoolExecutor(workers) as cpu:
        pending, active = {}, set()
        while True:
            for pattern in ("*/回片/*.json", "slots/*.json"):
                for file in pool.glob(pattern):
                    if file in active or (selected is not None and file not in selected):
                        continue
                    try:
                        signature = digest(file)
                    except (OSError, ValueError):
                        continue  # being moved between enumeration and read
                    if signature == seen.get(file):
                        continue
                    active.add(file)
                    future = io.submit(local, file) if pattern.startswith("slots") else io.submit(
                        cloud, folder, file, splitter, toolkit, alternate)
                    pending[future] = (file, signature)
            while pending:
                finished = next(as_completed(tuple(pending)))
                file, sig = pending.pop(finished)
                try:
                    result = finished.result()
                    if sig:
                        active.discard(file)
                        seen[file] = sig
                        errors.pop(str(file), None)
                        for item in result:
                            job = cpu.submit(process, folder, item, retry)
                            pending[job] = (file, None)
                    else:
                        counts[result] += 1
                except Exception as exc:
                    active.discard(file)
                    errors[str(file)] = f"{type(exc).__name__} {exc}"
                if watch and time.monotonic() - start < watch:
                    break
            if not pending and time.monotonic() - start >= watch:
                break
            if not pending:
                time.sleep(min(1, max(0, watch - (time.monotonic()-start))))
    return dict(seconds=round(time.monotonic()-start, 3), results=dict(counts), errors=errors)


def listing(folder):
    with db(folder) as con:
        lanes = [dict(r) for r in con.execute("SELECT * FROM lanes ORDER BY project,stage,id")]
        for row in lanes:
            row["reviews"] = {r[0]: [r[1], r[2]] for r in con.execute(
                "SELECT role,status,agent FROM reviews WHERE id=?", (row["id"],))}
            if row["revision"]:
                row["proposal"] = str(folder / row["id"] / "proposal.json")
    return lanes


def claim(folder, agent, role, ident=None):
    require(agent and agent.strip() and role in ROLES, "需要复核人和工序")
    token = uuid.uuid4().hex
    with db(folder) as con:
        if ident:
            held = con.execute("""SELECT l.revision, r.token FROM lanes l JOIN reviews r ON l.id=r.id
                                  WHERE l.id=? AND r.role=? AND r.agent=? AND r.status='busy'""",
                               (ident,role,agent)).fetchone()
            if held:
                timing = con.execute("SELECT evidence FROM reviews WHERE id=? AND role='timing'", (ident,)).fetchone()[0]
                return dict(claimed=True, resumed=True, agent=agent, role=role, claim=held["token"], id=ident,
                            revision=held["revision"], proposal=str(folder/ident/"proposal.json"),
                            timing=json.loads(timing) if timing else None)
        row = con.execute("""SELECT l.* FROM lanes l JOIN reviews r ON l.id=r.id
            WHERE r.role=? AND r.status='open' AND l.state='pending' AND l.error='' AND (? IS NULL OR l.id=?)
            AND (r.role='timing' OR EXISTS(SELECT 1 FROM reviews t WHERE t.id=l.id
                 AND t.role='timing' AND t.status='ok'))
            ORDER BY l.rowid LIMIT 1""", (role, ident, ident)).fetchone()
        if not row:
            return dict(claimed=False)
        con.execute("UPDATE reviews SET agent=?,token=?,status='busy' WHERE id=? AND role=?",
                    (agent, token, row["id"], role))
        con.execute("INSERT INTO history VALUES(?,?,?,?,?,?)",
                    (time.time(), row["id"], role, agent, "claim", token))
        timing = con.execute("SELECT evidence FROM reviews WHERE id=? AND role='timing'", (row["id"],)).fetchone()[0]
    try:
        validate(folder, row)
    except (ValueError, OSError, KeyError) as exc:
        with db(folder) as con:
            con.execute("UPDATE lanes SET error=? WHERE id=?", (str(exc),row["id"]))
            con.execute("UPDATE reviews SET agent=NULL,token=NULL,status='open' WHERE token=?", (token,))
        return dict(claimed=False, id=row["id"], error=str(exc))
    return dict(claimed=True, agent=agent, role=role, claim=token, id=row["id"], revision=row["revision"],
                proposal=str(folder / row["id"] / "proposal.json"), timing=json.loads(timing) if timing else None)


def verify_times(proposal, times):
    require(isinstance(times, list) and len(times) == len(proposal["rows"]), "逐格时点数量不符")
    end = (proposal.get("tail") or {}).get("end",proposal["frames"])
    require(all(type(t) is int and 0 < t < end-1 and t not in proposal["missing"] for t in times),
            "时点为空或缺少相邻帧")
    require(all(a < b for a,b in zip(times, times[1:])), "同一来源时点须递增")


def check_boards(proof, row, times, proposal):
    g = load(proof)
    require(isinstance(g,dict) and g.get("id") == row["id"] and g.get("revision") == row["revision"]
            and g.get("times") == times, "装备图与签收时点不一致")
    ordered = [s["slot"] for s in proposal["rows"]]
    require(g.get("order") == ordered, "装备清单漏格或顺序错误")
    require(isinstance(g.get("boards"), dict) and g["boards"]
            and all(Path(n).name == n and digest(proof.parent/n) == sha for n,sha in g["boards"].items()),
            "装备图已变化")
    require(g.get("weapons") and {f"{int(n):04d}.png" for n in g["order"]} <= set(g["boards"]),
            "装备复核须附各格的真实对照图和装备清单")


def identity(folder, ident):
    from .pick_frames import decode
    from PIL import Image, ImageDraw
    with db(folder) as con:
        row = con.execute("SELECT l.*,r.evidence FROM lanes l JOIN reviews r ON l.id=r.id "
                          "WHERE l.id=? AND r.role='timing' AND r.status='ok'", (ident,)).fetchone()
    require(row is not None, "先签收时点")
    selected = json.loads(row["evidence"])["times"]
    v = validate(folder,row)
    verify_times(v,selected)
    task = load(v["task"])
    w,h = task["w"], task["h"]
    frames = decode(Path(v["video"]), task, task["z"])
    out = folder/ident/("identity-"+uuid.uuid4().hex[:12])
    out.mkdir()
    board = Image.new("RGB", (w*5,(h+20)*len(selected)), "#18212c")
    draw = ImageDraw.Draw(board)
    for j,t in enumerate(selected):
        slot = v["rows"][j]["slot"]
        for k,n in enumerate((selected[max(j-1,0)],t-1,t,t+1,selected[min(j+1,len(selected)-1)])):
            x,y = k*w,j*(h+20)
            draw.text((x+2,y+2),f"#{slot}  t{n}",fill="#ffcb71" if k==2 else "white")
            board.paste(Image.fromarray(frames[n]),(x,y+20))
    path = out/"identity.png"
    board.save(path,compress_level=2)
    validate(folder,row)
    report = dict(id=ident,revision=row["revision"],times=selected,board_sha=digest(path),role="identity")
    save(out/"identity.json",report)
    return dict(proof=str(out/"identity.json"),board=str(path),times=selected)


def check_identity(proof, row, times):
    require(proof.suffix.lower()==".json", "请使用本段 identity 输出的复核清单")
    report=load(proof)
    require(report.get("role")=="identity" and report.get("id")==row["id"] and report.get("revision")==row["revision"]
            and report.get("times")==times and report.get("board_sha")==digest(proof.parent/"identity.png"),
            "外观复核与本段、时点或图像不符")


def gear(folder, ident, root, python):
    require(root and (root/"引擎"/"land.py").is_file(), "请给出当前可信工具包根目录")
    with db(folder) as con:
        row = con.execute("SELECT * FROM lanes WHERE id=?", (ident,)).fetchone()
        require(row and row["revision"], "候选不存在")
        chosen = con.execute("SELECT evidence FROM reviews WHERE id=? AND role='timing' AND status='ok'",
                             (ident,)).fetchone()
    v = validate(folder, row)
    times = json.loads(chosen[0])["times"] if chosen else [r["t"] for r in v["rows"]]
    verify_times(v, times)
    out = folder/ident/("gear-" + uuid.uuid4().hex[:12])
    out.mkdir()
    save(out/"request.json", dict(times=times, proposal=str(folder/ident/"proposal.json"), revision=row["revision"]))
    proc = subprocess.run([str(python), "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("pick_gear.py")),
                           str(root.resolve()), str(out)], capture_output=True, timeout=240)
    require(proc.returncode == 0, "装备核查无法完成 " + proc.stderr.decode("utf-8", "replace")[-680:])
    validate(folder, row)
    proof = out/"gear.json"
    check_boards(proof, row, times, v)
    g = load(proof)
    return dict(proof=str(proof), frames=len(g["metrics"]), weapons=g["weapons"], times=times,
                inspect={n:{k:r["inspect"] for k,r in stat["weapons"].items() if r["inspect"]}
                         for n,stat in g["metrics"].items() if any(r["inspect"] for r in stat["weapons"].values())})


def submit(folder, token, agent, result, note, proof=None, times=None):
    require(token and agent and note and note.strip(), "需要领取号、复核人和实际观察")
    require(result in ("ok", "release", "recut", "rerecord"), "无效复核结果")
    with db(folder) as con:
        r = con.execute("SELECT * FROM reviews WHERE token=? AND agent=? AND status='busy'", (token, agent)).fetchone()
        require(r is not None, "领取号不符或已结案")
        row = con.execute("SELECT * FROM lanes WHERE id=?", (r["id"],)).fetchone()
    evidence = dict(note=note, revision=row["revision"])
    if result != "release":
        v = validate(folder, row)
        require(proof and proof.is_file(), "请附本轮看过的对照图或复核清单")
        evidence.update(proof=str(proof.resolve()), sha=digest(proof))
        if r["role"] in ("gear","identity") and result == "ok":
            with db(folder) as con:
                timing = con.execute("SELECT evidence FROM reviews WHERE id=? AND role='timing' AND status='ok'",
                                     (row["id"],)).fetchone()
            require(timing, "先签收时点")
            checked_times = json.loads(timing[0])["times"]
            if r["role"]=="gear":
                require(proof.suffix.lower()==".json", "装备审核需交 gear 输出的清单及全部实叠图")
                check_boards(proof, row, checked_times, v)
            else:
                check_identity(proof, row, checked_times)
        if r["role"] == "timing" and result == "ok":
            require(proof.resolve()==(folder/row["id"]/"timing.png").resolve()
                    and evidence["sha"]==v["board_sha"], "请使用本段 proposal 对应的原始 timing.png")
            chosen = [x["t"] for x in v["rows"]] if times is None else times
            verify_times(v, chosen)
            evidence["times"] = chosen
        else:
            require(times is None, "只在择时通过时填写时点")
    with db(folder) as con:
        new = "open" if result == "release" else result
        changed = con.execute("""UPDATE reviews SET status=?, evidence=?, token=NULL,agent=?
                              WHERE token=? AND agent=? AND status='busy'""",
                              (new, json.dumps(evidence, ensure_ascii=False), None if new=="open" else agent, token, agent))
        require(changed.rowcount == 1, "领取号已失效")
        con.execute("INSERT INTO history VALUES(?,?,?,?,?,?)", (time.time(), r["id"], r["role"], agent,
                                                               result, json.dumps(evidence, ensure_ascii=False)))
        states = {x[0] for x in con.execute("SELECT status FROM reviews WHERE id=?", (r["id"],))}
        state = next((s for s in ("recut", "rerecord") if s in states), "reviewed" if states == {"ok"} else "pending")
        con.execute("UPDATE lanes SET state=? WHERE id=?", (state, r["id"]))
    return dict(id=r["id"], state=state)


def reopen(folder, ident, note):
    require(ident and note and note.strip(), "需要具体段和返修依据")
    with db(folder) as con:
        row = con.execute("SELECT state FROM lanes WHERE id=?", (ident,)).fetchone()
        require(row and row["state"] in ("recut", "reviewed"), "只有待重取或已复核的段可重新选时")
        require(not con.execute("SELECT 1 FROM reviews WHERE id=? AND status='busy'", (ident,)).fetchone(),
                "仍有人在复核，先交回领取号")
        con.execute("UPDATE reviews SET status='open',agent=NULL,token=NULL,evidence=NULL WHERE id=?", (ident,))
        con.execute("UPDATE lanes SET state='pending' WHERE id=?", (ident,))
        con.execute("INSERT INTO history VALUES(?,?,?,?,?,?)", (time.time(), ident, "", "", "reopen", note))
    return dict(id=ident, state="pending")


def transfer(folder, ident, note, proof):
    """Archive a received bad lane. Never transfer a merely timed-out, unknown or still running task."""
    require(note and note.strip() and proof and proof.is_file(), "需附原片重取失败的复核说明与证据")
    with db(folder) as con:
        row = con.execute("SELECT * FROM lanes WHERE id=?", (ident,)).fetchone()
        require(row and row["state"] in ("rerecord", "held"), "只允许已核实缺失姿势的故障段")
        require(not con.execute("SELECT 1 FROM reviews WHERE id=? AND status='busy'", (ident,)).fetchone(),
                "尚有复核人未交回领取号")
        v = validate(folder, row) if row["revision"] else load(folder/ident/"held.json")
        project, stage = row["project"], row["stage"]
        stem = hashlib.sha256((project+"\n"+stage).encode()).hexdigest()
        slot = folder.parent/"slots"/(stem+".json")
        archive = folder/"faults"/stem/(ident+".json")
        require(v["stage"] == stage and v["project"] == project and digest(v["original"]) == v["source"],
                "原片凭据不一致")
        if archive.exists() and not slot.exists():
            require(load(archive)["source"] == v["source"], "归档来源不符")
        else:
            prev = load(slot)
            require(prev["project"] == project and prev["stage"] == stage, "占用票与候选不符")
            if prev["owner"] == "cloud":
                receipt = folder.parent/prev["batch"]/"回片"/(prev["code"]+".json")
                r = load(receipt)
                require(receipt.resolve() == Path(v["receipt"]).resolve() and r["source"] == v["source"]
                        and r["manifest"] == prev["manifest"] == v["manifest"] and stage in r["group"],
                        "未找到对应已收片的云端凭据")
            else:
                require(prev["owner"] == "local" and prev["status"] == "received"
                        and prev["video_sha256"] == v["source"] and prev["ticket"] == v["manifest"],
                        "本机作业未完成或非当前票")
            archive.parent.mkdir(parents=True, exist_ok=True)
            save(archive, dict(previous=prev, project=project, stage=stage, source=v["source"], reason=note,
                               proof=str(proof.resolve()), proof_sha=digest(proof), at=time.time()))
            require(load(slot)==prev, "占用票发生变化")
            slot.unlink()
        con.execute("UPDATE lanes SET state='transferred' WHERE id=?", (ident,))
        con.execute("INSERT INTO history VALUES(?,?,?,?,?,?)", (time.time(), ident, "", "", "transfer", note))
    return dict(id=ident, archived=str(archive), recorded=False)


def handoff(folder, ident):
    with db(folder) as con:
        row = con.execute("SELECT * FROM lanes WHERE id=?", (ident,)).fetchone()
        require(row and row["state"] == "reviewed", "尚未三项复核通过")
        evidence = {r["role"]: dict(agent=r["agent"], **json.loads(r["evidence"]))
                    for r in con.execute("SELECT * FROM reviews WHERE id=? AND status='ok'", (ident,))}
    v = validate(folder, row)
    require(set(evidence) == set(ROLES) and all(e["revision"] == row["revision"]
            and digest(e["proof"]) == e["sha"] for e in evidence.values()), "复核依据已变更，请重新核查")
    verify_times(v, evidence["timing"]["times"])
    check_boards(Path(evidence["gear"]["proof"]), row, evidence["timing"]["times"], v)
    check_identity(Path(evidence["identity"]["proof"]), row, evidence["timing"]["times"])
    return dict(id=ident, project=row["project"], stage=row["stage"], revision=row["revision"], reviews=evidence,
                proposal=str(folder / ident / "proposal.json"), adopted=False, original=v["original"], source=v["source"],
                selection=[dict(slot=x["slot"], t=t, org=x["org"]) for x,t in zip(v["rows"],evidence["timing"]["times"])])


def cmd(a):
    try:
        pool = Path(a.pool).resolve()
        require(pool.is_dir(), "找不到本期专用目录")
        folder = pool / ".picks"
        require(folder.resolve().parent == pool, "复核目录不在本期内")
        if a.action == "scan":
            splitter = a.splitter or Path.home()/".codex"/"skills"/"leadde-video"/"scripts"/"triples.py"
            result = scan(pool, splitter, a.toolkit, a.workers, a.watch, a.retry, a.use_split)
            emit(result, a.json)
            return 2 if result["errors"] or result["results"].get("held") else 0
        if a.action == "status":
            result = listing(folder)
        elif a.action == "board":
            from .pick_board import render
            result = render(folder, listing(folder))
        elif a.action == "gear":
            result = gear(folder, a.id, a.toolkit, a.python)
        elif a.action == "identity":
            result = identity(folder, a.id)
        elif a.action == "claim":
            result = claim(folder, a.agent, a.role, a.id)
        elif a.action == "submit":
            times = [int(k) for k in a.times.split(",")] if a.times else None
            result = submit(folder, a.claim, a.agent, a.result, a.note, a.proof, times)
        elif a.action == "reopen":
            result = reopen(folder, a.id, a.note)
        elif a.action == "transfer":
            result = transfer(folder, a.id, a.note, a.proof)
        else:
            result = handoff(folder, a.id)
        emit(result, a.json)
    except (ValueError, KeyError, sqlite3.Error, subprocess.TimeoutExpired) as e:
        raise UserError(str(e)) from e


def register(add):
    sp = add("picks", cmd, "按回片并行拆栏、选帧、认领与移交。只生成候选和本机复核记录")
    sp.add_argument("action", choices=["scan", "status", "board", "gear", "identity", "claim", "submit", "reopen", "transfer", "handoff"])
    sp.add_argument("--python", type=Path, default=sys.executable, help="gear 子进程使用的工具包 CPU 解释器")
    sp.add_argument("--pool", type=Path, required=True, help="与云端和本机相同的本期专用根目录")
    sp.add_argument("--toolkit", "--kit", type=Path, help="历史备料必填，读取实际项目任务")
    sp.add_argument("--use-split", type=Path, help="指定整段重新取窗后的检查目录，需 --retry")
    sp.add_argument("--splitter", type=Path, help="已安装的 leadde-video/scripts/triples.py")
    sp.add_argument("--workers", type=int, default=3, help="同时挑帧的 CPU 工人数")
    sp.add_argument("--watch", type=int, default=0, help="监听新回片秒数，默认扫一次")
    sp.add_argument("--retry", action="store_true", help="重试未成功的离线候选，不重新录制")
    sp.add_argument("--id", help="指定本段候选 ID")
    sp.add_argument("--role", choices=ROLES)
    sp.add_argument("--agent")
    sp.add_argument("--claim", help="领取号")
    sp.add_argument("--result", choices=["ok", "release", "recut", "rerecord"])
    sp.add_argument("--proof", type=Path)
    sp.add_argument("--note")
    sp.add_argument("--times", help="正式格逐一对应的绝对解码时点，从 0 计，逗号分隔")
    return sp
