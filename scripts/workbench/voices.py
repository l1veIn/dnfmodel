"""The voice page: list a class's voice lines and replace, undo, process and pack them. All the work is dnfmodel.audio, on the
same design/<design>/audio/manifest.json the command line uses. Writes only inside the project (design/ and output/).
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dnfmodel_env import DESIGN  # noqa: E402

UPLOAD_LIMIT = 20 << 20
SECONDS_LIMIT = 120  # the longest official line is about 16 s; a whole song decoded in memory is a mistake
SUFFIXES = (".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".wma")
ACTIONS = ("voice-undo", "voice-revert", "voice-process", "voice-build", "voice-reveal")
RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)$")


def _plain(func):
    """dnfmodel's UserError as the ValueError the server answers with 400 and its message."""
    def run(*args, **kwargs):
        from dnfmodel.common import UserError
        try:
            return func(*args, **kwargs)
        except UserError as exc:
            raise ValueError(str(exc)) from exc
        except OSError as exc:
            raise ValueError(f"读写文件失败：{exc}") from exc
    return run


@_plain
def board(p):
    from dnfmodel import audio
    return audio.voices(p["id"])


def _slots(p, slots, known):
    """The page's slots, each one of known. Anything else (another class, a path outside, a repeat) is refused."""
    if not isinstance(slots, list) or not slots or not all(isinstance(s, str) for s in slots) or len(set(slots)) != len(slots):
        raise ValueError("没有选中要处理的语音。")
    for slot in slots:
        if slot not in known:
            raise ValueError(f"{slot} 不是本工程职业的语音，没有改动。")
    return slots


def file_name(name):
    """A safe name for the project's copy: the player's own file name without folders and characters Windows refuses."""
    base = re.split(r"[/\\]", str(name or ""))[-1]
    stem, dot, suffix = base.rpartition(".")
    suffix = "." + suffix.lower() if dot else ""
    if suffix not in SUFFIXES:
        raise ValueError("这个文件不是能用的音频格式。可以用 " + "、".join(s[1:].upper() for s in SUFFIXES) + "。")
    stem = re.sub(r'[<>:"|?*\x00-\x1f]', "_", stem).strip(" .")[:60] or "audio"
    return ("_" + stem if RESERVED.match(stem) else stem) + suffix


@_plain
def upload(p, slots, name, data):
    """Import one file for one or several voice lines of the project's class."""
    from dnfmodel import audio
    state = audio.voices(p["id"])
    slots = _slots(p, slots, {line["slot"] for e in state["events"] for line in e["lines"]})
    name = file_name(name)
    if not data:
        raise ValueError("文件是空的。")
    if len(data) > UPLOAD_LIMIT:
        raise ValueError(f"文件超过 {UPLOAD_LIMIT >> 20} MB。")
    folder = DESIGN / state["design"] / "audio"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".upload-", dir=folder) as temp:
        file = Path(temp) / name
        file.write_bytes(data)
        seconds = _seconds(file)
        if seconds and seconds > SECONDS_LIMIT:
            raise ValueError(f"这段音频有 {seconds:.0f} 秒，太长了。先剪成要用的那一句（最长 {SECONDS_LIMIT} 秒）再放进来。")
        audio.import_group(p["id"], file, slots)
    return audio.voices(p["id"])


def _seconds(file):
    """The length the file's header states, without decoding it. None when it does not say (the import checks the rest)."""
    import av
    try:
        with av.open(str(file)) as container:
            return container.duration / 1_000_000 if container.duration else None
    except Exception:  # noqa: BLE001 - unreadable here: import_file tries FFmpeg and words the refusal
        return None


@_plain
def act(p, action, payload):
    from dnfmodel import audio
    pid = p["id"]
    if action == "voice-build":
        audio.build(pid)
    elif action == "voice-reveal":
        package = audio.package_path(audio._design(pid)[1])  # noqa: SLF001 - never a path from the page
        if not package.is_file():
            raise ValueError("还没有打好的包。")
        subprocess.Popen(["explorer", "/select,", str(package)])
        return dict(opened=package.name)
    elif action == "voice-process":
        _, design = audio._design(pid)  # noqa: SLF001
        waiting = {i["slot"] for i in audio.load_manifest(design)["items"]}
        audio.process(pid, _slots(p, payload.get("slots"), waiting))
    else:
        state = audio.voices(pid)
        lines = {line["slot"]: line for e in state["events"] for line in e["lines"]}
        for slot in _slots(p, payload.get("slots"), lines):
            if action == "voice-undo":
                audio.undo(pid, slot)
            elif lines[slot]["new"]:
                audio.revert(pid, slot)
    return audio.voices(pid)
