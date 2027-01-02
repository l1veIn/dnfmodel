"""DNF patch workbench: a dashboard of every patch project, each project's progress and versions, and a review board. Design: docs/workbench_design.md.

    python scripts/workbench/server.py [--port=8800]

Files stay the source of truth: projects are listed in design/projects.json, their state is read from design/ and output/,
verdicts and issues are design/<design>/workbench/issues.jsonl. Frames come from one worker process per design folder
(scripts/workbench/worker.py), started on first use.
Bound to 127.0.0.1 only. Never writes to the game folder.
"""
from __future__ import annotations

import hashlib
import io
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dnfmodel_env import WORK as ROOT, TOOL  # noqa: E402  ROOT is the player workspace; code lives under TOOL
sys.path.insert(0, str(TOOL / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import game  # noqa: E402
import buff  # noqa: E402
import issues  # noqa: E402
import progress  # noqa: E402
import studio  # noqa: E402
import dnf_paths  # noqa: E402
import render  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
DESIGN = ROOT / "design"
OUTPUT = ROOT / "output"
LIMIT = 200_000
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
# A renderer imports a complete design and its client archives. Keep at most
# the current design and one recent comparison, even in large workspaces.
MAX_WORKERS = 2
workers, workers_lock = {}, threading.Condition()
closing = False
units_cache, cover_cache = {}, {}


# ---------------------------------------------------------------- design folders (review board)


def designs():
    owner = {d: p["id"] for p in progress.registry() for d in p["designs"]}
    out = []
    for path in sorted(DESIGN.glob("*/patch.json")):
        ident = path.parent.name
        data = json.loads(path.read_text("utf-8"))
        state = issues.replay(ident)
        out.append(dict(id=ident, title=data.get("title", ident), version=data.get("version"), project=owner.get(ident),
                        open=sum(1 for i in state["issues"] if i["status"] == "open"), fixed=sum(1 for i in state["issues"] if i["status"] == "fixed"),
                        events=bool(issues.read_events(ident))))
    return out


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _stop_worker(w):
    process = w["process"]
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    process.stdin.close()


def _start_worker(ident):
    port = free_port()
    log = DESIGN / ident / "workbench"
    log.mkdir(parents=True, exist_ok=True)
    game = dnf_paths.GAME or ROOT / ".local" / "no-client"
    with (log / "worker.log").open("w", encoding="utf-8") as stream:
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "worker.py"), ident, str(port)],
                                   cwd=ROOT, stdin=subprocess.PIPE, stdout=stream, stderr=subprocess.STDOUT,
                                   env={**os.environ, dnf_paths.ENV: str(game), "OPENBLAS_NUM_THREADS": "1",
                                        "DNF_WORKER_PARENT_PIPE": "1"})
    units_cache.pop(ident, None)
    return dict(process=process, port=port, users=0, ready=False)


@contextmanager
def worker(ident):
    """Pin the renderer through the whole request. Never evict a busy editor."""
    if not (DESIGN / ident / "patch.json").exists():
        raise KeyError(ident)
    with workers_lock:
        while True:
            if closing:
                raise RuntimeError("工作台正在关闭")
            w = workers.get(ident)
            if w and w["process"].poll() is None:
                break
            if w:
                _stop_worker(workers.pop(ident))
            if len(workers) >= MAX_WORKERS:
                idle = next((key for key, item in workers.items() if not item["users"]), None)
                if idle is None:
                    workers_lock.wait()
                    continue
                _stop_worker(workers.pop(idle))
            w = _start_worker(ident)
            break
        workers.pop(ident, None)
        workers[ident] = w  # dict order: least recently used first
        w["users"] += 1
    try:
        port = w["port"]
        if not w["ready"]:
            for _ in range(240):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/ping", timeout=1) as r:
                        r.read()
                    w["ready"] = True
                    break
                except (urllib.error.URLError, OSError):
                    if w["process"].poll() is not None:
                        raise RuntimeError(f"worker for {ident} exited; see design/{ident}/workbench/worker.log")
                    time.sleep(0.5)
            else:
                raise RuntimeError(f"worker for {ident} did not start")
        yield port
    finally:
        with workers_lock:
            w["users"] -= 1
            workers_lock.notify_all()


def ask(ident, path, *, payload=None, **query):
    with worker(ident) as port:
        url = f"http://127.0.0.1:{port}{path}" + (f"?{urlencode(query)}" if query else "")
        request = url if payload is None else urllib.request.Request(
            url, data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=600) as r:
            return r.read(), r.headers.get("Content-Type")


def units(ident, refresh=False):
    # Always ask the worker: its units notice changed frames by themselves and are cheap to list. A copy held here went stale
    # after every final, so the page kept old versions and the browser kept showing old atlases.
    if True:
        body, _ = ask(ident, "/units", **({"refresh": 1} if refresh else {}))
        units_cache[ident] = json.loads(body)
    return units_cache[ident]


def unit_index(ident):
    return {(a["id"], u["id"]): u for a in units(ident) for u in a["units"]}


def official_note(asset, unit):
    """Why an IMG unit has no official original, for the review page: no_client, absent or unreadable (see render.official_status).
    The worker finds the original with the same lookup; this only explains a miss instead of one vague message."""
    if asset.get("kind") != "img" or unit.get("npk") or not str(unit.get("id", "")).lower().endswith(".img"):
        return None
    status = render.official_status(unit["id"])
    if status["state"] == "found":  # the client has it now (e.g. the game folder was just set); the worker refreshes on reload
        return dict(state="found", npk=Path(status["npk"]).name)
    return dict(state=status["state"], errors=sorted(status["errors"].values())[:3])


def approved_board(ident):
    """Only the verified static board of this design. The URL never accepts a file path."""
    if not ident or ident in (".", "..") or any(c in ident for c in "/\\:") or not (DESIGN / ident / "patch.json").is_file():
        raise KeyError(ident)
    if not (DESIGN / ident / "baseline").is_dir():
        return None
    from dnfmodel.baseline import approved_reference
    from dnfmodel.common import UserError
    try:
        board = approved_reference(ROOT, ident)
        if board and not board.resolve().is_relative_to((DESIGN / ident / "baseline").resolve()):
            raise ValueError("外观基准路径无效")
        return board
    except (OSError, UserError) as error:
        raise ValueError("外观基准不可用，请重新核对确认记录和图片。") from error


def design_state(ident, refresh=False):
    if refresh:
        render.reset()
    listing = units(ident, refresh)
    state = issues.replay(ident)
    for a in listing:
        for u in a["units"]:
            u["review"] = issues.unit_summary(state, a["id"], u["id"], u["version"])
            note = official_note(a, u)
            if note:
                u["official_note"] = note
    result = dict(assets=listing, issues=state["issues"], units=state["units"])
    if any(a["kind"] == "character" for a in listing):
        import player
        result["pilot"] = player.pilot_info(ident, player.patch_data(ident))
        try:
            result["baseline"] = bool(approved_board(ident))
        except ValueError as error:
            result["baseline_error"] = str(error)
    return result


def _prepare_event(ident, payload, index=None):
    """A page's issue event, validated and with the pixels the player was looking at, not yet numbered or written."""
    index = unit_index(ident) if index is None else index
    event = issues.validate(payload, index, by="user")
    if event["op"] in ("reopen", "verify", "withdraw", "note") and not any(i["issue"] == event["issue"] for i in issues.replay(ident)["issues"]):
        raise ValueError("unknown issue")
    if event["op"] == "open" and event["asset"] == "character":
        # The pixels the player was looking at: a later session can tell whether the frame changed since.
        try:
            import player
            marked = set(event["frames"]) | {m["frame"] for m in event["marks"]}
            if "frame" in event.get("context", {}):
                marked.add(event["context"]["frame"])
            event["frames_sha"] = player.frame_shas(ident, marked)
        except Exception:  # noqa: BLE001 - an old runtime without player.py still records the issue
            pass
    return event


def _write_event(ident, event):
    with issues.LOCK:
        if event["op"] == "open":
            event["issue"] = issues.next_issue(ident)
        return issues.append(ident, event)


def post_event(ident, payload, index=None):
    return _write_event(ident, _prepare_event(ident, payload, index))


def player_overview(ident):
    import player
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", ident):
        raise KeyError(ident)
    return player.overview(ident)


REPEAT_SECONDS = 120  # the same "这里需要修改" draft sent again within this time is a retry, not a second issue


def _draft_sha(event):
    keep = {k: event.get(k) for k in ("asset", "unit", "frames", "marks", "note", "context")}
    return hashlib.sha1(json.dumps(keep, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _recent(stamp, seconds):
    import datetime
    try:
        when = datetime.datetime.fromisoformat(str(stamp))
    except ValueError:
        return False
    now = datetime.datetime.now(when.tzinfo) if when.tzinfo else datetime.datetime.now()
    return abs((now - when).total_seconds()) <= seconds


def _issue_event(ident, number):
    return next((e for e in issues.read_events(ident) if e.get("op") == "open" and e.get("issue") == number), None)


def post_decision(ident, payload):
    """A plain-view button: optionally an issue first (\"这里需要修改\"), the review verdict a repair button implies, then the
    decision itself. Everything is checked before anything is written, so a refused button changes nothing; a retry with the
    same key (or the same issue draft right away) returns the first result instead of a second issue. Nothing here starts
    any drawing; the agent reads the decision."""
    import player
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", ident) or not (DESIGN / ident / "patch.json").exists():
        raise KeyError(ident)
    button = payload.get("button")
    if button not in player.BUTTONS:
        raise ValueError(f"unknown button {button!r}")
    draft = payload.get("issue_draft")
    if draft is not None and (button not in ("pilot_change", "full_change") or not isinstance(draft, dict)):
        raise ValueError("an issue goes with a change button")
    index = unit_index(ident) if payload.get("unit") is not None or draft is not None else None
    with issues.LOCK, player._log_lock(ident):  # noqa: SLF001 - one decision at a time, across threads and processes
        key = payload.get("key")
        prior = player.find_key(ident, key) if isinstance(key, str) else None
        if prior is None and draft is not None:
            # 1. check everything first
            issue_event = _prepare_event(ident, dict(draft, op="open", context=payload.get("context")), index)
            digest = _draft_sha(issue_event)
            prior = next((d for d in reversed(player.read_log(ident)) if d.get("op") == "decide" and d.get("draft_sha") == digest
                          and _recent(d.get("t"), REPEAT_SECONDS)), None)
        else:
            issue_event, digest = None, None
        if prior is not None:
            opened = _issue_event(ident, prior.get("issue")) if prior.get("draft_sha") else None
            return dict(decision=prior, issue=opened, repeated=True, message="已记录你的决定，等待 Agent 读取。")
        verdict, extra = None, {}
        if button in ("repair_accept", "repair_more") and isinstance(payload.get("issue"), int) and draft is None:
            known = {i["issue"]: i for i in issues.replay(ident)["issues"]}
            item = known.get(payload["issue"])
            if item is None:
                raise ValueError("unknown issue")
            op = "verify" if button == "repair_accept" else "reopen"
            if item["status"] == "fixed" or (op == "reopen" and item["status"] == "verified"):
                note = payload.get("note") or ("工作台：这次可以了" if op == "verify" else "工作台：继续调整")
                verdict = issues.validate(dict(op=op, issue=item["issue"], note=note), index or {}, by="user")
                extra["issue_op"] = op
        if digest:
            extra["draft_sha"] = digest
        clean = {k: v for k, v in payload.items() if k not in ("issue_draft", "issue")} if draft is not None else \
            {k: v for k, v in payload.items() if k != "issue_draft"}
        decision = player.check(ident, clean, index, extra)
        # 2. everything is valid: write the issue, the verdict, then the decision
        if issue_event is not None:
            issue_event = _write_event(ident, issue_event)
            decision["issue"] = issue_event["issue"]
        if verdict is not None:
            issues.append(ident, verdict)
        decision = player.append_decision(ident, decision)
    return dict(decision=decision, issue=issue_event, message="已记录你的决定，等待 Agent 读取。")


# ---------------------------------------------------------------- projects (dashboard)


def dashboard():
    visible, examples = progress.dashboard_projects()
    projects = [progress.summary(p) for p in visible]
    known = {a["name"] for p in projects for a in p.get("addons", [])}
    stems = [s.lower() for p in visible for s in p["npk"]]
    installed = progress.game_patches()
    others = [n for n in installed if n not in known and not any(n.lower().startswith(s) for s in stems)]
    # This is the server's startup snapshot. A client change gets a new instance.
    client = dict(ready=dnf_paths.GAME is not None, message=str(dnf_paths.GAME_ERROR or ""),
                  candidates=list(map(str, getattr(dnf_paths.GAME_ERROR, "candidates", ()))))
    return dict(projects=projects, examples=examples, game=installed, others=others, client=client)


def version_file(pid, name, kind):
    """A built NPK or its release zip, only if it belongs to the project (the name comes from the page)."""
    v = next((v for v in progress.versions(progress.project(pid)) if v["name"] == name), None)
    if v is None:
        raise KeyError(name)
    rel = v["path"] if kind == "npk" else v["zip"]
    if not rel:
        raise KeyError(f"{name} has no {kind}")
    return ROOT / rel


def cover_png(pid):
    path = progress.cover(progress.project(pid))
    if path is None:
        raise KeyError("cover")
    key = (str(path), path.stat().st_mtime)
    if cover_cache.get(pid, (None,))[0] != key:
        from PIL import Image
        image = Image.open(path).convert("RGBA")
        box = image.getbbox() or (0, 0, image.width, image.height)
        image = image.crop(box)
        image.thumbnail((360, 360), Image.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        cover_cache[pid] = (key, buffer.getvalue())
    return cover_cache[pid][1]


def add_gate(pid, payload):
    p = progress.project(pid)
    if not p.get("current"):
        raise ValueError("archived project")
    names = {v["name"] for v in progress.versions(p)}
    if payload.get("version") not in names or payload.get("gate") not in ("ingame", "ingame_failed"):
        raise ValueError("bad gate")
    note = payload.get("note", "")
    if not isinstance(note, str) or len(note) > issues.NOTE_LIMIT:
        raise ValueError("bad note")
    event = dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), gate=payload["gate"], version=payload["version"], note=note, by="user")
    path = DESIGN / p["current"] / "workbench" / "gates.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with issues.LOCK, path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def reveal(pid, payload):
    """Open Explorer with the file selected. The path is resolved from the project's own versions, never taken from the page."""
    target = version_file(pid, payload.get("name"), payload.get("kind", "npk"))
    subprocess.Popen(["explorer", "/select,", str(target)])
    return dict(opened=str(target.relative_to(ROOT)))


def static_output(rel):
    """Comparison pages under output/<build>/preview/ only."""
    path = (OUTPUT / rel).resolve()
    if OUTPUT.resolve() not in path.parents or "preview" not in path.relative_to(OUTPUT.resolve()).parts or not path.is_file():
        raise KeyError(rel)
    return path


class BodyError(ValueError):
    pass


def _body_text(raw):
    """A request body as text: UTF-8 (what the page sends); else the Chinese Windows encoding a console curl uses
    (GB18030 covers GBK). Anything else is refused with what to do instead."""
    if not raw:
        return "{}"
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("gb18030")
    except UnicodeDecodeError:
        raise BodyError("请求内容不是 UTF-8 文本（也不是中文 Windows 的 GBK）。把 JSON 存成 UTF-8 文件，用 curl --data-binary @文件 发送。") from None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, body, kind="application/json; charset=utf-8", code=200, cache="no-store", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, value, code=200):
        self._send(json.dumps(value, ensure_ascii=False).encode("utf-8"), code=code)

    def _file(self, path, download=False):
        size = path.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(size))
        if download:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(path.name)}")
        self.end_headers()
        with path.open("rb") as stream:
            while chunk := stream.read(1 << 20):
                self.wfile.write(chunk)

    def _frame_edit(self, ident, *, slot=None, payload=None):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", ident):
            return self._json(dict(error="找不到这个方案"), 404)
        try:
            if payload is None:
                body, _ = ask(ident, "/frame-edit", slot=slot)
            else:
                body, _ = ask(ident, "/frame-edit", payload=payload)
            return self._send(body)
        except urllib.error.HTTPError as error:
            with error:
                return self._send(error.read(), code=error.code)
        except KeyError:
            return self._json(dict(error="找不到这个方案"), 404)
        except (RuntimeError, urllib.error.URLError) as error:
            return self._json(dict(error=str(error)), 502)

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        parts = [unquote(p) for p in url.path.split("/") if p]
        try:
            if not parts:
                return self._send((STATIC / "index.html").read_bytes(), TYPES[".html"])
            if parts == ["review"]:
                return self._send((STATIC / "review.html").read_bytes(), TYPES[".html"])
            if parts == ["ani"]:
                return self._send((STATIC / "ani.html").read_bytes(), TYPES[".html"])
            if parts[0] == "static" and len(parts) == 2 and (STATIC / parts[1]).suffix in TYPES and (STATIC / parts[1]).exists():
                return self._send((STATIC / parts[1]).read_bytes(), TYPES[(STATIC / parts[1]).suffix])
            if parts[0] == "output":
                return self._file(static_output("/".join(parts[1:])))
            if parts == ["api", "health"]:
                # version and build: the code this server started with, so a newer launcher does not reuse it (open_workbench)
                from open_workbench import instance_id
                return self._json(dict(app="dnf-workbench", instance=instance_id(), pid=os.getpid(), **IDENTITY))
            if parts == ["api", "dashboard"]:
                return self._json(dashboard())
            if parts[:2] == ["api", "ani"] and len(parts) == 3:
                import ani
                what = parts[2]
                if what == "catalog":
                    return self._json(ani.catalog(role=q.get("role", "gunner_at"), q=q.get("q", ""),
                                                  category=q.get("category", ""), offset=int(q.get("offset", 0)),
                                                  limit=int(q.get("limit", 60)), include_metadata=q.get("meta", "1") != "0"))
                if what == "animation":
                    return self._json(ani.animation(q["id"]))
                if what == "presentation":
                    return self._json(ani.presentation(q["skill"], role=q.get("role", "gunner_at")))
                if what == "trace":
                    return self._json(ani.trace(q["skill"], role=q.get("role", "gunner_at"),
                                                presentation=q.get("presentation", "")))
                if what == "revision":
                    return self._json(ani.revision(role=q.get("role", "gunner_at"), source=q.get("source", "patched")))
                if what == "icon":
                    return self._send(ani.icon(q["skill"], role=q.get("role", "gunner_at")),
                                      "image/png", cache="private, max-age=3600")
                if what == "geometry":
                    return self._json(ani.geometry(path=q["path"], source=q.get("source", "official"),
                                                   role=q.get("role", "gunner_at"), weapon=q.get("weapon", "default")))
                if what in ("frame", "image"):
                    args = dict(path=q["path"], index=int(q["index"]), source=q.get("source", "official"),
                                role=q.get("role", "gunner_at"), weapon=q.get("weapon", "default"))
                    if what == "frame":
                        return self._json(ani.frame(**args))
                    return self._send(ani.image(**args), "image/png", cache="private, max-age=60")
            if parts[:2] == ["api", "projects"] and len(parts) >= 3:
                pid = parts[2]
                if len(parts) == 3:
                    return self._json(progress.detail(progress.project(pid)))
                if parts[3] == "buff":
                    project = progress.project(pid)
                    if len(parts) == 4:
                        return self._json(dict(project=pid, assets=buff.assets(project)))
                    if len(parts) == 5:
                        return self._json(buff.detail(project, parts[4]))
                    if len(parts) == 6 and parts[5] == "file":
                        kind = q.get("kind", "animation")
                        frame = int(q["k"]) if kind in ("frame", "encoded_frame") else None
                        return self._file(buff.file(project, parts[4], kind, frame), download=kind in ("mov", "bink"))
                    raise KeyError("buff route")
                if parts[3] == "product":
                    import product
                    return self._json(product.detail(progress.project(pid)))
                if len(parts) == 4 and parts[3] == "voices":
                    import voices
                    return self._json(voices.board(progress.project(pid)))
                if parts[3] == "media":
                    import product
                    path, kind = product.media(progress.project(pid), q["path"])
                    return self._send(path.read_bytes(), kind, cache="no-store")
                if parts[3] == "sound":
                    import product
                    progress.project(pid)
                    return self._send(product.original_sound(q["path"]), "audio/ogg", cache="max-age=3600")
                if parts[3] == "cover.png":
                    return self._send(cover_png(pid), "image/png", cache="max-age=60")
                if parts[3] == "download":
                    return self._file(version_file(pid, q["name"], q.get("kind", "npk")), download=True)
                if len(parts) == 4 and parts[3] == "addon-download":
                    import addons
                    return self._file(addons.file_for_project(progress.project(pid), q.get("id")), download=True)
                if parts[3] == "doc":
                    name = q["name"]
                    if "/" in name or "\\" in name or not name.endswith(".md") or not (ROOT / "docs" / name).is_file():
                        raise KeyError(name)
                    return self._send((ROOT / "docs" / name).read_bytes(), "text/plain; charset=utf-8")
            if parts[:2] == ["api", "studio"] and len(parts) == 3:
                what = parts[2]
                if what == "roles":
                    return self._json(studio.roles())
                if what == "role":
                    r = q["role"]
                    return self._json(dict(role=studio.role(r), cls=studio.class_folder(r), default=studio.default_outfit(r), overlays=studio.overlays(r), actions=studio.actions(r)))
                if what == "items":
                    return self._json(studio.items(q["role"], q["slot"], q.get("q", ""), int(q.get("offset", 0))))
                if what == "sets":
                    return self._json(studio.sets(q["role"], q.get("q", "")))
                if what == "wardrobe":
                    return self._json(studio.wardrobe())
                if what == "exports":
                    return self._json(studio.exports())
                if what == "export_file":
                    path = studio.export_file(q["folder"], q.get("kind", "npk"))
                    return self._file(path, download=q.get("kind", "npk") == "npk")
                if what == "atlas":
                    outfit = json.loads(q["outfit"])
                    overlay = studio.valid_overlay(q.get("overlay", ""))
                    return self._send(studio.atlas(q["role"], outfit, overlay, json.loads(q.get("customization", "null"))), "image/webp", cache="max-age=86400")
                if what == "frame":
                    overlay = studio.valid_overlay(q.get("overlay", ""))
                    return self._send(studio.frame(q["role"], json.loads(q["outfit"]), overlay, json.loads(q.get("customization", "null")), int(q["k"])), "image/webp")
            if parts[:2] == ["api", "game"] and len(parts) == 3:
                if parts[2] == "classes":
                    return self._json(game.classes())
                if parts[2] == "skills":
                    return self._json(game.skills(q["cls"]))
                if parts[2] == "skill":
                    return self._json(game.skill(q["cls"], q["folder"]))
                if parts[2] == "video_preview":
                    try:
                        return self._send(game.video_preview(q["folder"], q["file"]), "image/webp", cache="max-age=3600")
                    except ValueError:
                        return self._json(dict(error="这个视频是 Neople 加密格式，无法预览"), 415)
                if parts[2] == "videos":
                    return self._json(game.videos(q.get("cls")))
                if parts[2] == "frame":
                    return self._send(game.frame(q["path"], q["src"], int(q["k"])), "image/webp", cache="max-age=86400")
                if parts[2] == "atlas":
                    return self._send(game.atlas(q["path"], q["src"]), "image/webp", cache="max-age=86400")  # the page versions the URL
            if parts == ["api", "designs"]:
                return self._json(designs())
            if len(parts) >= 4 and parts[:2] == ["api", "p"]:
                ident, what = parts[2], parts[3]
                if what == "state":
                    return self._json(design_state(ident, refresh=q.get("refresh") == "1"))
                if what == "baseline" and len(parts) == 4:
                    board = approved_board(ident)
                    if not board:
                        return self._json(dict(error="尚无已确认的外观基准"), 404)
                    return self._send(board.read_bytes(), "image/png")
                if what == "frame-edit" and len(parts) == 4:
                    try:
                        slot = int(q.get("slot", ""))
                    except ValueError:
                        return self._json(dict(error="需要整数帧号"), 400)
                    return self._frame_edit(ident, slot=slot)
                if what == "frame":
                    body, kind = ask(ident, "/frame", asset=q["asset"], unit=q["unit"], side=q["side"], k=q["k"], weapon=q.get("weapon", "0"), box=q.get("box", ""), v=q.get("v", ""))
                    return self._send(body, kind or "image/webp", cache="max-age=86400")  # the page puts the unit version in the URL
                if what == "atlas":
                    body, kind = ask(ident, "/atlas", asset=q["asset"], unit=q["unit"], side=q["side"], weapon=q.get("weapon", "0"), box=q.get("box", ""), v=q.get("v", ""))
                    cache = "no-store" if q["side"] == "mannequin" else "max-age=86400"
                    return self._send(body, kind or "image/webp", cache=cache)
                if what == "player":
                    return self._json(player_overview(ident))
                if what == "decisions":
                    import player
                    if not (DESIGN / ident / "patch.json").exists():
                        raise KeyError(ident)
                    return self._json(dict(decisions=player.decisions(ident, include_done=q.get("all") == "1")))
                if what == "repair-file":
                    import player
                    path, kind = player.repair_file(ident, q["path"])
                    return self._send(path.read_bytes(), kind, cache="no-store")
                if what == "version":
                    body, _ = ask(ident, "/version", asset=q["asset"], unit=q["unit"])
                    units_cache.pop(ident, None)
                    return self._send(body)
        except KeyError as error:
            return self._json(dict(error=f"unknown {error}"), 404)
        except (ValueError, TypeError) as error:
            return self._json(dict(error=str(error)), 400)
        except urllib.error.HTTPError as error:
            if error.code in (409, 500):  # 500: the worker's own plain-Chinese diagnostic, passed on as is
                with error:
                    return self._send(error.read(), code=error.code)
            return self._json(dict(error=str(error)), 502)
        except (RuntimeError, urllib.error.URLError) as error:
            return self._json(dict(error=str(error)), 502)
        except (ConnectionError, BrokenPipeError):
            return None
        return self._json(dict(error="not found"), 404)

    def do_POST(self):
        url = urlparse(self.path)
        parts = [unquote(p) for p in url.path.split("/") if p]
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self.close_connection = True
            return self._json(dict(error="bad content length"), 400)
        limit, upload = LIMIT, len(parts) == 4 and parts[:2] == ["api", "projects"] and parts[3] == "voice-import"
        if upload:
            import voices
            limit = voices.UPLOAD_LIMIT
        if length < 0 or length > limit:
            self.close_connection = True  # the body stays unread; it must not be taken for the next request
            return self._json(dict(error=f"文件超过 {limit >> 20} MB" if upload else "too large"), 413)
        # A page on another site cannot post here: browsers send Origin on cross-site POSTs.
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
            self.rfile.read(length)  # within the limit; left unread it would be taken for the next request
            return self._json(dict(error="cross-site request refused"), 403)
        try:
            if upload:
                q = parse_qs(url.query)
                data = self.rfile.read(length)
                if len(data) != length:
                    raise ValueError("文件没有传完，没有改动。")
                return self._json(voices.upload(progress.project(parts[2]), q.get("slot"), (q.get("name") or [""])[0], data))
            payload = json.loads(_body_text(self.rfile.read(length)))
            if not isinstance(payload, dict):
                raise ValueError("expected an object")
            if parts == ["api", "shutdown"]:
                # `dnfmodel workbench --stop`: the token is in this workspace's .local folder, so only someone who can read
                # the workspace (the launcher on this computer) stops the server; a web page cannot.
                if not STOP_TOKEN or payload.get("token") != STOP_TOKEN:
                    return self._json(dict(error="bad token"), 403)
                self._json(dict(stopping=True, pid=os.getpid()))
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return None
            if len(parts) == 4 and parts[:2] == ["api", "p"] and parts[3] == "frame-edit":
                return self._frame_edit(parts[2], payload=payload)
            if len(parts) == 4 and parts[:2] == ["api", "p"] and parts[3] == "decision":
                result = post_decision(parts[2], payload)
                return self._json(dict(result, state=design_state(parts[2]) if result["issue"] or result["decision"].get("issue_op") else None))
            if len(parts) == 4 and parts[:2] == ["api", "p"] and parts[3] == "event":
                event = post_event(parts[2], payload)
                return self._json(dict(event=event, state=design_state(parts[2])))
            if parts == ["api", "studio", "compose"]:
                outfit = payload.get("outfit", {})
                overlay = studio.valid_overlay(payload.get("overlay", ""))
                plan = studio.compose(payload["role"], outfit, overlay, payload.get("customization"))
                plan.pop("name_key", None)
                return self._json(plan)
            if parts == ["api", "studio", "atlas"]:
                overlay = studio.valid_overlay(payload.get("overlay", ""))
                return self._send(studio.atlas(payload["role"], payload.get("outfit", {}), overlay, payload.get("customization")), "image/webp")
            if parts == ["api", "studio", "frame"]:
                overlay = studio.valid_overlay(payload.get("overlay", ""))
                return self._send(studio.frame(payload["role"], payload.get("outfit", {}), overlay, payload.get("customization"), payload.get("k")), "image/webp")
            if parts == ["api", "studio", "sample"]:
                return self._json(studio.sample(payload))
            if parts == ["api", "studio", "current"]:
                return self._json(studio.set_current(payload))
            if parts == ["api", "studio", "export"]:
                if not isinstance(payload.get("name", ""), str) or not isinstance(payload.get("overlay", ""), str):
                    raise ValueError("bad export")
                return self._json(studio.export_outfit(payload))
            if parts == ["api", "studio", "reveal"]:
                path = studio.export_file(payload.get("folder", ""), "npk")
                subprocess.Popen(["explorer", "/select,", str(path)])
                return self._json(dict(opened=path.name))
            if parts == ["api", "studio", "wardrobe", "save"]:
                return self._json(studio.save_outfit(payload))
            if parts == ["api", "studio", "wardrobe", "delete"]:
                return self._json(studio.delete_outfit(payload))
            if parts == ["api", "game", "name"]:
                return self._json(game.save_name(payload))
            if len(parts) == 4 and parts[:2] == ["api", "projects"]:
                if parts[3] == "gate":
                    return self._json(dict(event=add_gate(parts[2], payload), project=progress.detail(progress.project(parts[2]))))
                if parts[3] == "reveal":
                    return self._json(reveal(parts[2], payload))
                import voices
                if parts[3] in voices.ACTIONS:
                    return self._json(voices.act(progress.project(parts[2]), parts[3], payload))
        except (ValueError, TypeError, KeyError) as error:
            return self._json(dict(error=str(error)), 400)
        except (RuntimeError, urllib.error.URLError) as error:  # the design's frame worker could not answer
            return self._json(dict(error=str(error)), 502)
        return self._json(dict(error="not found"), 404)

    def log_message(self, *args):
        pass


def warm():
    """Explicit development helper only. Server startup never loads designs."""
    visible, _ = progress.dashboard_projects()
    for p in visible:
        if p.get("current") and not p.get("archived"):
            try:
                units(p["current"])
            except Exception as error:  # a broken design must not stop the others; the page will show the error when opened
                print(f"warm {p['current']}: {error}", flush=True)


STOP_TOKEN = None
IDENTITY = {}  # version and build of the code this server started with (open_workbench.identity())


def _stop_file():
    from open_workbench import instance_id
    return ROOT / ".local" / f"workbench-{instance_id()[:16]}.stop"


def main():
    global STOP_TOKEN, closing
    sys.stdout.reconfigure(encoding="utf-8")
    port = int(next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--port=")), 8800))
    from open_workbench import identity
    IDENTITY.update(identity())  # before serving: the code as it was at start, not as it is when someone asks later
    print(f"workbench http://127.0.0.1:{port}/ {IDENTITY['version']} {IDENTITY['build']}", flush=True)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    STOP_TOKEN = os.urandom(16).hex()
    stop_file = _stop_file()
    try:
        stop_file.parent.mkdir(parents=True, exist_ok=True)
        stop_file.write_text(json.dumps(dict(pid=os.getpid(), port=port, token=STOP_TOKEN, **IDENTITY)), "ascii")
    except OSError as exc:
        STOP_TOKEN = None
        print(f"stop file not written: {exc}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        with workers_lock:
            closing = True
            workers_lock.notify_all()
            for w in workers.values():
                _stop_worker(w)
            workers.clear()
        try:
            if json.loads(stop_file.read_text("ascii")).get("token") == STOP_TOKEN:
                stop_file.unlink()
        except (OSError, ValueError):
            pass


if __name__ == "__main__":
    main()
