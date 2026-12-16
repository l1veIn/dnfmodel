"""Build a small Windows character workbench from an allowlist. Never archive an entire workspace."""
from pathlib import Path
import json
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASE = "DNF-Workbench/"
SKILL = ".claude/skills/dnf-character-patch"
# The vendor checkout under tools/ is optional and ignored by Git. Ship the
# original notice at its historical path in the standalone distribution.
LICENSE_SOURCE = "licenses/ExtractorSharp-LICENSE.txt"
LICENSE_TARGET = "tools/vendor/ExtractorSharp/LICENSE"
# Explicit file names catch incomplete checkouts and keep local experiments out.
SOURCES = (
    "AGENTS.md", "新手先看.txt", "打开补丁工作台.cmd", "requirements-workbench.txt",
    "scripts/new_fslayer.py", "scripts/new_character.py", "scripts/character_catalog.py",
    "scripts/dnf_resources.py", "scripts/dnf_paths.py",
    "scripts/survey_gunner_effects.py", "scripts/dnf_kb.py", "scripts/avatar_data.py",
    "scripts/workbench/get_uv.ps1", "scripts/workbench/example_projects.json",
    *(f"scripts/workbench/{name}.py" for name in (
        "addons", "ani", "bootstrap", "buff", "categories", "character_preview", "customize",
        "frame_edit", "game", "illustration_drafts", "issues", "open_workbench", "progress",
        "render", "server", "studio", "worker",
    )),
    *(f"scripts/workbench/static/{name}" for name in (
        "ani.css", "ani.html", "ani.js", "ani_browser.js", "ani_player.js", "ani_viewport.js",
        "app.js", "buff.js", "dash.css", "dash.js", "frame_edit.css", "frame_edit.js", "game.js",
        "index.html", "review.html", "skill_player.js", "studio.js", "style.css",
    )),
    f"{SKILL}/SKILL.md",
    *(f"{SKILL}/references/{name}.md" for name in (
        "acceptance", "costume_layers", "effects", "motion_review", "patch_json", "production",
        "prompts", "targeted_release",
    )),
    f"{SKILL}/assets/preview.html", f"{SKILL}/assets/review_page.html",
    f"{SKILL}/assets/fslayer_246.json", f"{SKILL}/assets/character_motions.json",
    f"{SKILL}/scripts/patch.py",
    *(f"{SKILL}/scripts/kit/{name}.py" for name in (
        "__init__", "art", "config", "grip_check", "handfix", "hands", "holds", "motion",
        "process", "release", "review", "review_page", "rig", "sheets", "source", "video",
    )),
    "kb/README.md", LICENSE_SOURCE,
)


def build(target):
    items = {"design/projects.json": b'{"projects":[]}\n',
             ".gitignore": b".venv/\n.local/\n__pycache__/\nmaterials/\noutput/\nrefs/\nkb/*.sqlite\ndesign/*/\n"}
    for name in SOURCES:
        file = ROOT / name
        if not file.is_file():
            raise FileNotFoundError(name)
        if not file.resolve().is_relative_to(ROOT) or file.is_symlink():
            raise ValueError(file)
        data = file.read_bytes()
        if name == LICENSE_SOURCE:
            name = LICENSE_TARGET
        if name.endswith(".cmd") or name == LICENSE_TARGET:
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if name == "scripts/workbench/static/index.html":
            # Character edition has no local wardrobe library or historical ANI database.
            for link in (b"navStudio", b"navAni", b"navGame"):
                data = data.replace(b'<a id="' + link + b'"', b'<a hidden id="' + link + b'"')
        if name == "新手先看.txt":
            items["README.md"] = data.removeprefix(b"\xef\xbb\xbf")
            data = b"\xef\xbb\xbf" + items["README.md"]
        if re.search(rb"(?i)[a-z]:[/\\](?:users|videostudio|wegameapps|dnfmodel)[/\\]|sk-[a-zA-Z0-9_-]{30,}", data):
            raise ValueError(f"Review local path or credential in {name}")
        items[name] = data
    if json.loads(items["design/projects.json"])["projects"]:
        raise ValueError("expected a clean project list")
    target.parent.mkdir(exist_ok=True, parents=True)
    tmp = target.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w") as archive:
        for name, data in sorted(items.items()):
            archive.writestr(zipfile.ZipInfo(BASE + name), data, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(tmp) as archive:
        if archive.testzip() is not None:
            raise ValueError("ZIP failed verification")
    tmp.replace(target)
    print(f"{target.name}: {len(items)} files, {target.stat().st_size} bytes")


if __name__ == "__main__":
    build(ROOT / "output/DNF-Workbench-Starter.zip")
