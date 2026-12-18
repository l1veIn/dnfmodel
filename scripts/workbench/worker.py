"""Renders one design folder's frames for the review board. The main server starts one per design on demand; it exits after an idle hour.

    python scripts/workbench/worker.py <design id> <port>

Assets:
- character: the main rig, one unit per action (clips.json), via the patch kit. Needs PATCH_ID, which is why this is a separate process.
- one asset per category of the design's built NPK (categories.py): growtype, weapon, cut-in, awakening frames, effects, summons.
  One unit per IMG, compared with the official IMG of the same path (found through the resource library).
  design/<id>/workbench/assets.json only gives groups friendlier names.
Each unit is served as one atlas per side (render.py), cached on disk. Manual edits are stored in the design workbench.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
import traceback
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dnfmodel_env import WORK as ROOT, TOOL  # noqa: E402  ROOT is the player workspace; code lives under TOOL
sys.path.insert(0, str(TOOL / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import categories  # noqa: E402
import render  # noqa: E402
import character_preview  # noqa: E402
import illustration_drafts  # noqa: E402
from frame_edit import FrameEditConflict, FrameEditor  # noqa: E402

IDLE = 3600
EDIT_LIMIT = 200_000
last_request = [time.monotonic()]


def problem(label, error):
    """A plain-Chinese line for the page and the API when an optional part of the build cannot be read. The traceback goes to
    design/<id>/workbench/worker.log for the agent; the character review keeps working."""
    traceback.print_exception(error)
    detail = f"{type(error).__name__}: {error}"[:300]
    return (f"{label}没能读出来（{detail}）。人物动作不受影响，照常可以复核；"
            "这部分请让 Agent 运行 dnfmodel doctor 并查看工程的 workbench/worker.log。")


# ---------------------------------------------------------------- character (the main rig)


class Character:
    kind = "character"

    def __init__(self, ident):
        os.environ["PATCH_ID"] = ident
        from dnfmodel_env import KIT_SCRIPTS
        sys.path.insert(0, str(KIT_SCRIPTS))
        from kit import motion, review_page, source
        from kit.config import P
        self.ident, self.P, self.page, self.source = ident, P, review_page, source
        self.motion = motion
        self.id, self.label = "character", "人物动作"
        self.editor = FrameEditor(ROOT, ident, P.canvas, P.frames, source.native_world, review_page._new)
        self.preview = character_preview.load(ident, ROOT, P, source)
        self.preview_signature = self.preview.signature if self.preview else None
        self.weapon = self.preview.label if self.preview else P.weapon["label"] if P.weapon else None
        self.weapon_options = self.preview.options if self.preview else []
        self.weapon_default = self.preview.default if self.preview else None
        self.weapon_note = self.preview.note if self.preview else None
        self._units = None
        self._units_lock = threading.RLock()

    @staticmethod
    def available(ident):
        data = json.loads((ROOT / "design" / ident / "patch.json").read_text("utf-8"))
        out = ROOT / "output" / data.get("out", f"{ident}_v{data['version']}")
        return (out / "native_frames").is_dir() and (ROOT / "design" / ident / "clips.json").exists()

    def version_of(self, frames):
        stamps = [(self.page.FRAMES / f"{i:04d}.png").stat().st_mtime_ns for i in frames]
        edit_version = self.editor.version(frames)
        if self.P.data.get("partial_review"):
            token = hashlib.sha256(str((stamps, edit_version)).encode("ascii")).hexdigest()[:20]
            return f"pilot-{token}"
        newest = max(stamps)
        return f"{newest}:{edit_version}" if edit_version else newest // 1_000_000_000

    def reference_version(self, frames):
        newest = max((self.P.composites / f"{i:04d}.png").stat().st_mtime_ns for i in frames)
        return f"{self.P.materials.name}:{newest}"

    def _review_meta(self, rows):
        # Keys are original IMG slots, not the zero-based position in this action.
        hints = self.P.data.get("review_frames") or {}
        result = []
        for row in rows:
            info = hints.get(str(row["i"]), {})
            delay = info.get("delay_ms")
            meta = row.copy()
            from kit import grips as grip_reading  # one reading of [x, y], [[x, y], [x, y]], candidates and no grip
            parsed = grip_reading.parse(info)
            points = [p for p in parsed["points"] if all(0 <= v < self.P.canvas for v in p)]
            if points:
                meta["grip"] = points[0]       # the focus point older pages read
                meta["grips"] = points         # every hand: a fighter's two fists, two pistols
                meta["grip_source"] = parsed["source"]
                if parsed["source"] not in grip_reading.CHECKED:
                    meta["grip_estimated"] = True
            if type(delay) is int and delay > 0:
                meta["delay_ms"] = delay
            if self.preview and row["i"] in self.preview.foreground:
                meta["foreground_trial"] = self.preview.trial["label"]
                meta["foreground_default"] = self.preview.trial.get("default_enabled", False)
            result.append(meta)
        return result

    def units(self):
        # Frames change under a running worker (final, a repair): recompute when any frame file is newer than the cached units,
        # or the page keeps old versions and boxes, the browser serves its cached atlases ("看到战斗待机和骑乘击打没变化") and
        # cells are cut with a stale grid ("原版和新版都在抖").
        with self._units_lock:
            stamp = (self.page._version(), self.editor.stamp())
            if self._units is not None and getattr(self, "_stamp", None) == stamp:
                return list(self._units.values())
            previous = self._units if self._units is not None and self._stamp[0] == stamp[0] else {}
            # Explicit workbench refresh also picks up a newly assigned review tier.
            # Editorial priorities are not part of a sprite's version or approval.
            options = json.loads((self.P.run / "patch.json").read_text("utf-8")).get("motion_review")
            out = []
            for a in self.page._actions():
                frames = [r["i"] for r in a["frames"]]
                version = self.version_of(frames)
                reference_version = self.reference_version(frames)
                old = previous.get(a["name"])
                if old is not None and old["version"] == version and old["reference_version"] == reference_version:
                    out.append(old)
                    continue
                box = a["box"]
                if self.preview:
                    box = self.preview.box(frames, self.source.native_world, self.editor.render)
                elif isinstance(version, str):
                    box = self._edited_box(box, frames)
                meta = self._review_meta(a["frames"])
                review = self.motion.review_for(a["name"], options)
                review["holds"] = self.motion.hold_indices(meta)
                out.append(dict(id=a["name"], label=a["name"], group="", box=box, frames=frames, meta=meta, motion=review, version=version,
                                reference_version=reference_version, player="sprite",
                                atlas=render.layout(box[2] - box[0], box[3] - box[1], len(frames))))
            self._stamp = stamp
            self._units = {u["id"]: u for u in out}
            return out

    def _edited_box(self, box, frames):
        left, top, right, bottom = box
        for frame in frames:
            bounds = self.editor.render(frame).getbbox()
            if bounds:
                x0, y0, x1, y1 = bounds
                left, top = min(left, x0 - self.page.PAD), min(top, y0 - self.page.PAD)
                right, bottom = max(right, x1 + self.page.PAD), max(bottom, y1 + self.page.PAD)
        return [max(0, left), max(0, top), min(self.P.canvas, right), min(self.P.canvas, bottom)]

    def save_edit(self, slot, payload):
        with self._units_lock:
            return self.editor.save(slot, payload)

    def invalidate_units(self):
        with self._units_lock:
            self._units = None
            self.page.data_cache.clear()
            self.page.version_seen[0] = -10.0

    def unit(self, unit_id):
        with self._units_lock:
            self.units()
            return self._units[unit_id]

    def _image(self, i, side, weapon):
        with render.lock:
            image = self.source.native_world(i) if side == "native" else self.editor.render(i)
            if self.preview:
                return self.preview.compose(image, i, side, weapon)
            if weapon and self.weapon:
                image = self.source.armed(image, i)
        return image

    def frame(self, unit_id, side, k, weapon, box=None):
        u = self.unit(unit_id)
        return render.webp(self._image(u["frames"][k], side, weapon).crop(tuple(box or u["box"])))

    def atlas(self, unit_id, side, weapon, box=None):
        u = self.unit(unit_id)
        # The page cuts the atlas with the grid of the box it was given. The box follows the frames, and the units are recomputed
        # whenever a fix asks for the frame version, so render with the page's box: otherwise every cell is cut 1-2 px off and
        # both sides seem to shake ("原版和新版都在抖").
        box = list(box or u["box"])
        grid = render.layout(box[2] - box[0], box[3] - box[1], len(u["frames"]))
        stamp = self.reference_version(u["frames"]) if side == "native" else u["version"]
        choice = self.preview.normalize(weapon) if self.preview else int(bool(weapon))
        signature = self.preview.signature if self.preview else "legacy"
        key = f"char|{self.ident}|{unit_id}|{side}|{choice}|{signature}|{stamp}|{box}"
        return render.cached(key, lambda: render.atlas([self._image(i, side, weapon).crop(tuple(box)) for i in u["frames"]], grid))


# ---------------------------------------------------------------- one category of the built NPK


class ImgAsset:
    kind = "img"

    def __init__(self, key, npk, paths, names):
        """names maps a path to a friendlier group label from assets.json; other paths group by folder."""
        self.id, self.label = key, categories.LABEL[key]
        self.npk = str(npk)
        self.screen = categories.PLAYER[key] == "screen"
        self.paths = {p: names.get(p) or p.rsplit("/", 2)[-2] for p in sorted(paths, key=lambda p: (names.get(p) or p.rsplit("/", 2)[-2], p))}
        self.version = int(Path(self.npk).stat().st_mtime)
        self._units = None
        self.error = None

    def units(self):
        if self._units is not None:  # bound to one NPK; refresh() makes new assets for a new build
            return list(self._units.values())
        out, failed = [], []
        for path, group in self.paths.items():
            try:
                official = render.official_npk(path)
                box, count, _ = render.unit_box([self.npk, official], path, self.screen)
            except Exception as error:  # noqa: BLE001 - one unreadable IMG must not hide the others or the character
                failed.append((path, error))
                continue
            out.append(dict(id=path, label=path.rsplit("/", 1)[1][:-4], group=group, box=box, frames=list(range(count)), meta=[{}] * count,
                            version=self.version, player="screen" if self.screen else "sprite", official=bool(official),
                            npk=Path(official).name if official else None, atlas=render.layout(box[2] - box[0], box[3] - box[1], count, self.screen)))
        self._units = {u["id"]: u for u in out}
        self.error = None
        if failed:
            path, error = failed[0]
            more = f"等 {len(failed)} 个文件" if len(failed) > 1 else ""
            self.error = problem(f"{self.label}（{path.rsplit('/', 1)[-1]}{more}）", error)
        return out

    def unit(self, unit_id):
        if self._units is None:
            self.units()
        return self._units[unit_id]

    def _source(self, unit_id, side):
        return self.npk if side == "new" else render.official_npk(unit_id)

    def frame(self, unit_id, side, k, weapon, box=None):
        return render.webp(render.frame(self._source(unit_id, side), unit_id, k, tuple(box or self.unit(unit_id)["box"])))

    def atlas(self, unit_id, side, weapon, box=None):
        u = self.unit(unit_id)
        return render.img_atlas(self._source(unit_id, side), unit_id, tuple(box or u["box"]), len(u["frames"]), self.screen)


# ---------------------------------------------------------------- project and HTTP


def built_npk(ident):
    """The NPK this design is reviewed against: the project's newest build for its current design, otherwise the build its patch.json names."""
    import progress
    data = json.loads((ROOT / "design" / ident / "patch.json").read_text("utf-8"))
    own = f"{data['npk_stem']}_v{data['version']:02d}.NPK"
    for p in progress.registry():
        if ident in p["designs"]:
            built = progress.versions(p)
            pick = built[0] if p.get("current") == ident and built else next((v for v in built if v["name"] == own), None)
            return ROOT / pick["path"] if pick else None
    hits = list((ROOT / "output").glob(f"*/{own}"))
    return hits[0] if hits else None


def group_names(ident, paths):
    """Group labels from design/<id>/workbench/assets.json (optional): {"assets": [{"groups": [{"label", "match": [path tails or IMG stems]}]}]}."""
    spec_path = ROOT / "design" / ident / "workbench" / "assets.json"
    if not spec_path.exists():
        return {}
    names = {}
    for spec in json.loads(spec_path.read_text("utf-8")).get("assets", []):
        for group in spec.get("groups", []):
            match = [m.lower() for m in group["match"]]
            for p in paths:
                low = p.lower()
                stem = low.rsplit("/", 1)[1][:-4]
                if p not in names and any(low.endswith(f"/{m}.img") or stem == m for m in match):
                    names[p] = group.get("label", group["id"])
    return names


class Project:
    """The character asset, then one asset per category of the built NPK, in the same order for every project."""

    def __init__(self, ident):
        self.id = ident
        self.assets = {}
        self.problems = []
        self._listing = None
        self.refresh()

    def listing(self):
        # Rebuilt each time from the assets' own caches, which notice changed frames; only the dicts are new.
        # An optional asset that cannot be read becomes an empty tab with "error" (plain Chinese), never a dropped connection.
        rows = []
        for a in self.assets.values():
            try:
                units, error = a.units(), getattr(a, "error", None)
            except Exception as failure:  # noqa: BLE001
                if a.kind == "character":
                    raise
                units, error = [], problem(a.label, failure)
            row = dict(id=a.id, label=a.label, kind=a.kind, weapon=getattr(a, "weapon", None),
                       weapon_options=getattr(a, "weapon_options", []),
                       weapon_default=getattr(a, "weapon_default", None),
                       preview_signature=getattr(a, "preview_signature", None),
                       weapon_note=getattr(a, "weapon_note", None), units=units)
            if error:
                row["error"] = error
            rows.append(row)
        for key, label, error in self.problems:
            rows.append(dict(id=key, label=label, kind="img", weapon=None, weapon_options=[], weapon_default=None,
                             preview_signature=None, weapon_note=None, units=[], error=error))
        self._listing = rows
        return self._listing

    def refresh(self):
        """Reload the current build and drop assets/caches bound to a previous NPK."""
        render.reset()
        assets = {}
        character = self.assets.get("character")
        if character is None and Character.available(self.id):
            character = Character(self.id)
        if character is not None:
            character.invalidate_units()
            assets[character.id] = character
        problems = []
        try:
            npk = built_npk(self.id)
            if npk and npk.exists():
                paths = list(render.npk_entries(str(npk)))
                by_key = {}
                for path in paths:
                    by_key.setdefault(categories.classify(path), []).append(path)
                names = group_names(self.id, paths)
                for key, _, _ in categories.CATEGORIES:
                    if key != "avatar" and by_key.get(key):
                        assets[key] = ImgAsset(key, npk, by_key[key], names)
        except Exception as error:  # noqa: BLE001 - the exported NPK is optional for reviewing the character
            problems.append(("build", "导出的补丁", problem("已导出的补丁里的附加外观", error)))
        try:
            assets.update(illustration_drafts.load(ROOT, self.id))
        except Exception as error:  # noqa: BLE001
            problems.append(("drafts", "插图草稿", problem("插图草稿", error)))
        self.assets = assets
        self.problems = problems
        self._listing = None


def make_handler(project):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send(self, body, kind="application/json; charset=utf-8", code=200):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, value, code=200):
            self._send(json.dumps(value, ensure_ascii=False).encode("utf-8"), code=code)

        def _frame_edit(self, slot, payload=None):
            try:
                asset = project.assets["character"]
                result = asset.editor.read(slot) if payload is None else asset.save_edit(slot, payload)
                return self._json(result)
            except FrameEditConflict as error:
                return self._json(dict(error=str(error)), 409)
            except (KeyError, FileNotFoundError):
                return self._json(dict(error="找不到可编辑的人物帧"), 404)
            except ValueError as error:
                return self._json(dict(error=str(error)), 400)

        def do_GET(self):
            last_request[0] = time.monotonic()
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/ping":
                    return self._json(dict(id=project.id, assets=list(project.assets)))
                if url.path == "/units":
                    if q.get("refresh"):
                        project.refresh()
                    return self._json(project.listing())
                if url.path == "/version":
                    asset = project.assets[q["asset"]]
                    if isinstance(asset, Character):
                        asset.invalidate_units()
                    else:
                        asset._units = None
                    return self._json(dict(version=asset.unit(q["unit"])["version"]))
                if url.path == "/frame-edit":
                    return self._frame_edit(int(q["slot"]))
                if url.path in ("/frame", "/atlas"):
                    asset, side = project.assets[q["asset"]], q["side"]
                    if side not in ("native", "new"):
                        raise ValueError("side")
                    weapon = q.get("weapon", "0") if getattr(asset, "preview", None) else q.get("weapon") == "1"
                    box = None
                    if q.get("box"):
                        box = [int(v) for v in q["box"].split(",")]
                        if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
                            raise ValueError("box")
                        if min(box) < 0 or max(box) > 4096:
                            # An effect's original coordinates plus preview padding can extend past the canvas origin.
                            if not isinstance(asset, ImgAsset) or tuple(box) != tuple(asset.unit(q["unit"])["box"]):
                                raise ValueError("box")
                    # Keep the preview's version and cached pixels in one snapshot of the saved edits.
                    editing = isinstance(asset, Character) and side == "new"
                    with asset._units_lock if editing else nullcontext():
                        if editing and q.get("v") and q["v"] != str(asset.unit(q["unit"])["version"]):
                            return self._json(dict(error="画面已更新，请刷新审核台"), 409)
                        if url.path == "/atlas":
                            body = asset.atlas(q["unit"], side, weapon, box)
                        else:
                            body = asset.frame(q["unit"], side, int(q["k"]), weapon, box)
                    return self._send(body, "image/webp")
            except (KeyError, IndexError, ValueError) as error:
                return self._json(dict(error=f"{type(error).__name__}: {error}"), 404)
            except Exception as error:  # noqa: BLE001 - answer in words instead of dropping the connection
                return self._json(dict(error=problem("这一组画面", error)), 500)
            return self._json(dict(error="not found"), 404)

        def do_POST(self):
            last_request[0] = time.monotonic()
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
                self.close_connection = True
                return self._json(dict(error="cross-site request refused"), 403)
            if urlparse(self.path).path != "/frame-edit":
                self.close_connection = True
                return self._json(dict(error="not found"), 404)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 0 or length > EDIT_LIMIT:
                    self.close_connection = True
                    return self._json(dict(error="too large"), 413)
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict) or type(payload.get("slot")) is not int:
                    raise ValueError("需要整数帧号")
            except ValueError as error:
                return self._json(dict(error=str(error)), 400)
            return self._frame_edit(payload["slot"], payload)

        def log_message(self, *args):
            pass

    return Handler


def idle_watch():
    while True:
        time.sleep(30)
        if time.monotonic() - last_request[0] > IDLE:
            os._exit(0)


def main():
    ident, port = sys.argv[1], int(sys.argv[2])
    project = Project(ident)
    threading.Thread(target=idle_watch, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(project))
    print(f"worker {ident} on {port}: {list(project.assets)}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
