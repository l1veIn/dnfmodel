"""Project page additions for dnfmodel: brief, module progress, snapshots, exports, audio and video previews. Read only.

Media is served only from the project's own design folder (audio/, video/) and, for side-by-side listening, from the
client's SoundPacks by the exact official path. Paths never come from the page unchecked.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dnfmodel_env import DESIGN  # noqa: E402

MEDIA = {".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac", ".m4a": "audio/mp4", ".aac": "audio/aac",
         ".wav": "audio/wav", ".mp3": "audio/mpeg", ".webp": "image/webp", ".gif": "image/gif",
         ".png": "image/png", ".mp4": "video/mp4", ".webm": "video/webm", ".md": "text/plain; charset=utf-8"}


def _design(p):
    return p.get("current") or (p.get("designs") or [p["id"]])[0]


def detail(p):
    from dnfmodel import status, history, export, audio, video, brief
    design = _design(p)
    out = dict(project=p["id"], design=design)
    try:
        out["status"] = status.project_status(p)
    except Exception as exc:  # noqa: BLE001 - one broken part must not hide the rest
        out["status_error"] = str(exc)
    try:
        out["brief"] = brief.summary(design)
    except Exception:  # noqa: BLE001
        out["brief"] = None
    for key, func in (("snapshots", lambda: history.snapshots(p["id"])), ("exports", lambda: export.exports(p["id"])),
                      ("audio", lambda: audio.load_manifest(design)["items"]), ("video", lambda: video.manifest(design)["items"])):
        try:
            out[key] = func()
        except Exception:  # noqa: BLE001
            out[key] = []
    return out


def media(p, rel):
    """A file under design/<design>/audio or video, for the page's players."""
    design = _design(p)
    base = (DESIGN / design).resolve()
    path = (DESIGN.parent / rel).resolve()
    allowed = [(base / "audio").resolve(), (base / "video").resolve()]
    if not any(path.is_relative_to(a) for a in allowed) or path.suffix.lower() not in MEDIA or not path.is_file():
        raise KeyError(rel)
    return path, MEDIA[path.suffix.lower()]


def original_sound(path):
    """Official bytes of one sound for comparison listening. Only sounds/char/... .ogg paths."""
    if not path.startswith("sounds/char/") or not path.endswith(".ogg") or ".." in path:
        raise KeyError(path)
    from dnfmodel import audio
    from dnfmodel.common import UserError
    try:
        return audio.original_bytes(path)
    except UserError as exc:
        raise KeyError(path) from exc
