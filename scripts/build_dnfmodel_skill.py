"""Generate skills/dnfmodel/runtime and skills/dnfmodel/references/kit from the repository's sources.

The skill folder is what `npx skills add l1veIn/dnfmodel --skill dnfmodel` and the npm package ship, so it must be
self-contained. The sources stay where they always were (scripts/, .claude/skills/dnf-character-patch/); this copies an
explicit allowlist into the skill, never a whole folder, and refuses local paths and credentials.

    python scripts/build_dnfmodel_skill.py           regenerate
    python scripts/build_dnfmodel_skill.py --check   exit 1 when the committed copy differs from the sources
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "dnfmodel"
RUNTIME = SKILL / "runtime"
KIT_REFS = SKILL / "references" / "kit"
KIT = ".claude/skills/dnf-character-patch"
REPO_URL = "https://github.com/l1veIn/dnfmodel/blob/main/"

SCRIPTS = [
    "dnfmodel_env.py", "dnfmodel_cli.py", "dnf_paths.py", "dnf_resources.py", "character_catalog.py", "new_character.py",
    "dnf_kb.py", "avatar_data.py", "encode_buff.py",
    "dnfmodel/__init__.py", "dnfmodel/__main__.py", "dnfmodel/cli.py", "dnfmodel/common.py", "dnfmodel/brief.py",
    "dnfmodel/status.py", "dnfmodel/history.py", "dnfmodel/export.py", "dnfmodel/doctor.py", "dnfmodel/secrets.py",
    "dnfmodel/audio.py", "dnfmodel/video.py", "dnfmodel/bible.py", "dnfmodel/migrate.py",
    "dnfmodel/data/interview.json", "dnfmodel/data/modules.json", "dnfmodel/data/classes.json",
    *(f"workbench/{n}.py" for n in ("addons", "ani", "bootstrap", "buff", "categories", "character_preview", "customize",
                                     "frame_edit", "game", "illustration_drafts", "issues", "open_workbench", "progress",
                                     "render", "server", "studio", "worker", "product")),
    "workbench/example_projects.json",
    *(f"workbench/static/{n}" for n in ("ani.css", "ani.html", "ani.js", "ani_browser.js", "ani_player.js", "ani_viewport.js",
                                        "app.js", "buff.js", "dash.css", "dash.js", "frame_edit.css", "frame_edit.js", "game.js",
                                        "index.html", "review.html", "skill_player.js", "studio.js", "style.css")),
]
KIT_FILES = [
    "scripts/patch.py",
    *(f"scripts/kit/{n}.py" for n in ("__init__", "art", "config", "grip_check", "handfix", "hands", "holds", "motion",
                                       "process", "release", "review", "review_page", "rig", "sheets", "source", "video")),
    "assets/preview.html", "assets/review_page.html", "assets/fslayer_246.json", "assets/character_motions.json",
]
KIT_DOCS = ["acceptance", "costume_layers", "effects", "motion_review", "patch_json", "production", "prompts", "targeted_release"]
OTHER = {"requirements-workbench.txt": "requirements-workbench.txt",
         "licenses/ExtractorSharp-LICENSE.txt": "licenses/ExtractorSharp-LICENSE.txt"}
FORBIDDEN = re.compile(rb"(?i)[a-z]:[/\\](?:users|videostudio|wegameapps|dnfmodel)[/\\]|sk-[a-zA-Z0-9_-]{30,}|xi-api-key\s*[:=]\s*['\"][0-9a-f]{20,}")
# Lines in shipped code that mention a developer machine only as an example or historical default; reviewed.
ALLOWED_MENTIONS = (b"C:\\\\WeGameApps", b"D:\\\\\xe7\xa4\xba\xe4\xbe\x8b")


def version():
    return json.loads((ROOT / "package.json").read_text("utf-8"))["version"]


def _rewrite_links(text, source):
    """Links from the kit references that leave the skill point at the repository on GitHub."""
    def fix(match):
        label, target = match.group(1), match.group(2)
        if re.match(r"[a-z]+://|#", target):
            return match.group(0)
        resolved = (source.parent / target.split("#")[0]).resolve()
        anchor = "#" + target.split("#", 1)[1] if "#" in target else ""
        try:
            rel = resolved.relative_to((ROOT / KIT / "references").resolve())
            return f"[{label}]({rel.as_posix()}{anchor})"
        except ValueError:
            pass
        try:
            rel = resolved.relative_to(ROOT)
        except ValueError:
            return match.group(0)
        return f"[{label}]({REPO_URL}{rel.as_posix()}{anchor})"
    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", fix, text)


def planned():
    files = {}
    for name in SCRIPTS:
        files[f"runtime/scripts/{name}"] = (ROOT / "scripts" / name).read_bytes()
    for name in KIT_FILES:
        files[f"runtime/patchkit/{name}"] = (ROOT / KIT / name).read_bytes()
    for src, dst in OTHER.items():
        files[f"runtime/{dst}"] = (ROOT / src).read_bytes()
    index = files["runtime/scripts/workbench/static/index.html"]
    # The packaged edition has no local wardrobe library or historical ANI database: hide those entries until they exist.
    for link in (b"navStudio", b"navAni", b"navGame"):
        index = index.replace(b'<a id="' + link + b'"', b'<a hidden id="' + link + b'"')
    files["runtime/scripts/workbench/static/index.html"] = index
    files["runtime/VERSION"] = (version() + "\n").encode()
    files["runtime/README.md"] = ("# dnfmodel runtime\n\n由 `scripts/build_dnfmodel_skill.py` 从仓库源码生成，请勿直接修改。\n"
                                  "源码位置：`scripts/`、`.claude/skills/dnf-character-patch/`。\n").encode("utf-8")
    for name in KIT_DOCS:
        source = ROOT / KIT / "references" / f"{name}.md"
        text = _rewrite_links(source.read_text("utf-8"), source)
        files[f"references/kit/{name}.md"] = ("<!-- 由 scripts/build_dnfmodel_skill.py 生成，源文件 .claude/skills/dnf-character-patch/references/"
                                              f"{name}.md -->\n" + text).encode("utf-8")
    for name, data in files.items():
        if name.endswith((".py", ".js", ".html", ".md", ".json", ".txt", ".css")):
            data = data.replace(b"\r\n", b"\n")
            files[name] = data
            hits = [m.group(0) for m in FORBIDDEN.finditer(data)]
            if any(h for h in hits if not any(h.startswith(a[:len(h)]) for a in ALLOWED_MENTIONS)):
                raise SystemExit(f"{name} 含本机路径或疑似密钥：{hits[:3]}，请检查。")
    return files


def generated_paths():
    rows = []
    for base in (RUNTIME, KIT_REFS):
        if base.exists():
            rows += [p for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    return {p.relative_to(SKILL).as_posix(): p for p in rows}


def build():
    files = planned()
    for base in (RUNTIME, KIT_REFS):
        if base.exists():
            shutil.rmtree(base)
    for name, data in files.items():
        target = SKILL / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    digest = hashlib.sha256(b"".join(name.encode() + files[name] for name in sorted(files))).hexdigest()
    print(f"skills/dnfmodel：{len(files)} 个生成文件，版本 {version()}，sha256 {digest[:16]}")


def check():
    files = planned()
    existing = generated_paths()
    problems = [n for n in files if n not in existing or existing[n].read_bytes() != files[n]]
    problems += [n for n in existing if n not in files]
    if problems:
        print("skills/dnfmodel 与源码不一致，请运行 python scripts/build_dnfmodel_skill.py：")
        for n in problems[:20]:
            print("  ", n)
        return 1
    print(f"skills/dnfmodel 与源码一致（{len(files)} 个生成文件）。")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    raise SystemExit(check() if ap.parse_args().check else build())
