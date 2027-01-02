"""Publish Gemini's read-only reference trial under the workbench's preview rule.

The parent-produced review/manifest.json and world PNGs remain untouched. Every
image copied to the preview is checked against the declared world canvas. This
script neither generates art nor changes the active patch, server, or game.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
from urllib.parse import unquote, urlparse

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "output/gemini_neutral_pilot"
SOURCE = PILOT / "review"
TARGET = PILOT / "preview"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def resolve_source(value, directory):
    """Resolve only local files in this workspace; no downloads or path escape."""
    if not isinstance(value, str) or not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme in ("http", "https"):
        if parsed.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("Preview assets must be local, not external URLs")
        value = unquote(parsed.path)
    elif parsed.scheme and not re.match(r"^[A-Za-z]:[/\\]", value):
        return None
    else:
        value = unquote(parsed.path) if not re.match(r"^[A-Za-z]:[/\\]", value) else value
    if value.startswith("/"):
        result = ROOT / value.lstrip("/")
    elif Path(value).is_absolute():
        result = Path(value)
    else:
        options = [directory / value, PILOT / value, ROOT / value]
        result = next((path for path in options if path.is_file()), options[0])
    result = result.resolve()
    if not result.is_relative_to(ROOT):
        raise ValueError(f"Asset leaves the workspace: {value}")
    return result if result.is_file() else None


class Publisher:
    def __init__(self, source, target, canvas):
        self.source = source
        self.target = target
        self.assets = target / "assets"
        self.assets.mkdir(parents=True, exist_ok=True)
        self.canvas = tuple(canvas)
        self.records = {}

    def asset(self, value, *, directory=None, world=False, required=False):
        original = resolve_source(value, directory or self.source.parent)
        if original is None:
            if required:
                raise FileNotFoundError(f"Missing preview image: {value}")
            return None
        if world:
            with Image.open(original) as image:
                if image.size != self.canvas:
                    raise ValueError(f"World canvas differs: {original}: {image.size} != {self.canvas}")
        digest = sha(original)
        cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", original.name)
        if not cleaned or cleaned.startswith("."):
            cleaned = "asset" + original.suffix
        filename = digest[:16] + "_" + cleaned
        output = self.assets / filename
        if not output.is_file() or sha(output) != digest:
            shutil.copy2(original, output)
        if sha(output) != digest:
            raise ValueError("Preview asset copy failed SHA verification")
        relative = str(original.relative_to(ROOT))
        verified = world or self.records.get(relative, {}).get("world_canvas_verified", False)
        self.records[relative] = {
            "source_sha256": digest,
            "output": str(output.relative_to(ROOT)),
            "bytes": original.stat().st_size,
            "world_canvas_verified": verified,
        }
        return "assets/" + filename


def build(source_path=None, target_path=None):
    source = (source_path or SOURCE / "manifest.json").resolve()
    target = (target_path or TARGET).resolve()
    if not source.is_relative_to(PILOT):
        raise ValueError("The source manifest must stay within the Gemini pilot")
    if not target.is_relative_to(PILOT) or "preview" not in target.relative_to(PILOT).parts:
        raise ValueError("The published review must stay in a Gemini preview directory")
    manifest = read_json(source)
    if manifest.get("schema") != 1 or not isinstance(manifest.get("frames"), list):
        raise ValueError("Expected schema1 with a frames array")
    canvas = manifest.get("canvas", [500, 500])
    if canvas != [500, 500]:
        raise ValueError("This diagnostic review requires the native500×500 world canvas")
    ids = [frame.get("frame") for frame in manifest["frames"]]
    if any(not isinstance(slot, int) or isinstance(slot, bool) for slot in ids) or len(ids) != len(set(ids)):
        raise ValueError("Duplicate or invalid native frame IDs")
    target.mkdir(parents=True, exist_ok=True)
    publish = Publisher(source, target, canvas)
    output = copy.deepcopy(manifest)
    world_count = 0
    for frame in output["frames"]:
        if not isinstance(frame.get("images", {}), dict):
            raise ValueError("Frame images must map variant names to world images")
        for variant, values in frame.get("images", {}).items():
            if isinstance(values, str):
                frame["images"][variant] = publish.asset(values, world=True, required=True)
                world_count += 1
            elif isinstance(values, dict):
                for weapon, value in values.items():
                    if value is None:
                        continue
                    if not isinstance(value, str):
                        raise ValueError("Image paths must be strings or null for pending assets")
                    values[weapon] = publish.asset(value, world=True, required=True)
                    world_count += 1
            elif values is not None:
                raise ValueError("Variant image value must be a path, weapon map, or null")
    for link in output.get("links", []):
        if link.get("url"):
            copied = publish.asset(link["url"])
            if copied:
                link["url"] = copied

    # The UI source remains in review/. Serving only its copied preview bundle
    # preserves the existing workbench static-output allowlist.
    html = (SOURCE / "index.html").read_text(encoding="utf-8")

    def rewrite(match):
        attribute, url = match.group(1), match.group(2)
        if url in ("pilot_review.css", "pilot_review.js") or url.startswith(("/#", "/review#")):
            return match.group(0)
        copied = publish.asset(url, directory=SOURCE)
        return f'{attribute}="{copied}"' if copied else match.group(0)

    html = re.sub(r'(href|src)="([^"]+)"', rewrite, html)
    (target / "index.html").write_text(html, encoding="utf-8")
    for filename in ("pilot_review.css", "pilot_review.js"):
        shutil.copy2(SOURCE / filename, target / filename)
    write_json(target / "manifest.json", output)
    report = {
        "source_manifest": str(source.relative_to(ROOT)),
        "source_manifest_sha256": sha(source),
        "published_manifest_sha256": sha(target / "manifest.json"),
        "frames": len(ids),
        "world_image_references": world_count,
        "unique_copied_files": len(publish.records),
        "url": "http://127.0.0.1:8800/" + (target / "index.html").relative_to(ROOT).as_posix(),
        "source_assets_unchanged": all(sha(ROOT / relative) == item["source_sha256"] for relative, item in publish.records.items()),
        "game_writes": False,
        "records": publish.records,
    }
    write_json(target / "publication_report.json", report)
    print(json.dumps({k: report[k] for k in ("frames", "world_image_references", "unique_copied_files", "url", "source_assets_unchanged")}, ensure_ascii=False))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    build(arguments.manifest, arguments.output)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    main()
