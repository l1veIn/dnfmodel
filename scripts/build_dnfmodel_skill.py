"""Generate skills/dnfmodel/runtime and skills/dnfmodel/references/kit from the repository's sources.

The skill folder is what `npx skills add l1veIn/dnfmodel --skill dnfmodel` and the npm package ship, so it must be
self-contained. The sources stay where they always were (scripts/, .claude/skills/dnf-character-patch/); this copies an
explicit allowlist into the skill, never a whole folder, and refuses local paths and credentials.

    python scripts/build_dnfmodel_skill.py                   regenerate
    python scripts/build_dnfmodel_skill.py --check           exit 1 when the committed copy differs from the sources (text
                                                             files compared with LF line endings, other files byte for byte), or
                                                             skills/dnfmodel holds a file that is neither generated nor a
                                                             known hand-written file (prepack runs this)
    python scripts/build_dnfmodel_skill.py --package-files   the exact file list `npm pack` must produce, as JSON

Every build also checks the import closure: a bundled .py that imports a module which exists in the repository (scripts/,
scripts/workbench/, the patch kit) but is not bundled fails the build, unless the import is listed in DEV_ONLY and guarded by
`except ModuleNotFoundError` so the packaged command can say in Chinese that the step needs the developer repository.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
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
    "dnf_kb.py", "avatar_data.py", "encode_buff.py", "dnf_img.py",
    "dnfmodel/__init__.py", "dnfmodel/__main__.py", "dnfmodel/cli.py", "dnfmodel/common.py", "dnfmodel/brief.py",
    "dnfmodel/status.py", "dnfmodel/history.py", "dnfmodel/export.py", "dnfmodel/doctor.py", "dnfmodel/secrets.py",
    "dnfmodel/audio.py", "dnfmodel/audio_events.py", "dnfmodel/voice_batch.py",
    "dnfmodel/video.py", "dnfmodel/bible.py", "dnfmodel/migrate.py", "dnfmodel/plan.py", "dnfmodel/sheet.py",
    "dnfmodel/motion.py", "dnfmodel/support.py", "dnfmodel/portrait.py", "dnfmodel/matte.py", "dnfmodel/continuity.py",
    "dnfmodel/seal.py", "dnfmodel/baseline.py",
    "dnfmodel/picks.py", "dnfmodel/pick_frames.py", "dnfmodel/capture_preflight.py", "dnfmodel/capture_bridge.py",
    "dnfmodel/release_check.py", "dnfmodel/release_check_preview.py", "dnfmodel/pick_gear.py", "dnfmodel/pick_board.py",
    # Command modules registered by cli.COMMAND_MODULES (an uncommitted draft must never ship just because it exists).
    "dnfmodel/stage.py", "dnfmodel/repair.py", "dnfmodel/classdb.py", "dnfmodel/boards.py", "dnfmodel/efficiency.py",
    "dnfmodel/media.py", "dnfmodel/followup.py", "dnfmodel/craft.py", "dnfmodel/extras.py",
    "dnfmodel/fx.py", "dnfmodel/fx_color.py", "dnfmodel/fx_render.py", "dnfmodel/data/fx_cases.json",
    "dnfmodel/fx_atlas.py", "dnfmodel/data/fx_atlas.html",
    "dnfmodel/control.py", "dnfmodel/control_pose.py", "dnfmodel/data/control/catalog.json",
    "dnfmodel/replay.py", "dnfmodel/rep_catalog.py", "dnfmodel/rep_trace.py", "dnfmodel/rep_motion.py",
    "dnfmodel/rep_index.py", "dnfmodel/rep_preview.py", "dnfmodel/rep_report.py",
    "dnfmodel/occlusion.py", "dnfmodel/style.py", "dnfmodel/pixelart.py", "dnfmodel/data/style.json",
    "dnfmodel/data/interview.json", "dnfmodel/data/modules.json", "dnfmodel/data/classes.json",
    # What each class has besides its body, one table per class (scripts/build_extras_data.py).
    *(f"dnfmodel/data/extras/{n}.json" for n in ("archer", "creator", "demoniclancer", "demonicswordsman", "fighter", "fighter_at",
                                                "gunblader", "gunner", "gunner_at", "imperialknight", "knight", "mage",
                                                "mage_at", "priest", "priest_at", "swordman", "swordman_at", "thief")),
    *(f"workbench/{n}.py" for n in ("addons", "ani", "bootstrap", "buff", "categories", "character_preview", "customize",
                                     "frame_edit", "game", "illustration_drafts", "issues", "open_workbench", "progress",
                                     "render", "server", "studio", "worker", "product", "player", "voices")),
    "workbench/example_projects.json",
    *(f"workbench/static/{n}" for n in ("ani.css", "ani.html", "ani.js", "ani_browser.js", "ani_player.js", "ani_viewport.js",
                                        "app.js", "buff.js", "dash.css", "dash.js", "frame_edit.css", "frame_edit.js", "game.js",
                                        "index.html", "review.html", "simple.js", "skill_player.js", "studio.js",
                                        "style.css", "voice.js")),
]
KIT_FILES = [
    "scripts/patch.py",
    *(f"scripts/kit/{n}.py" for n in ("__init__", "art", "config", "grip_check", "grips", "handfix", "hands", "holds", "motion",
                                       "motion_tracks", "class_survey", "process", "release", "review", "review_page", "rig", "sheets", "source", "video")),
    "assets/preview.html", "assets/review_page.html", "assets/fslayer_246.json", "assets/character_motions.json",
    "assets/motion_rules.json", "assets/class_checks.json",
]
KIT_DOCS = ["acceptance", "costume_layers", "effects", "motion_review", "patch_json", "production", "prompts", "targeted_release"]
OTHER = {"requirements-workbench.txt": "requirements-workbench.txt",
         "licenses/ExtractorSharp-LICENSE.txt": "licenses/ExtractorSharp-LICENSE.txt"}
# Hand-written files of the skill folder (everything else there is generated above). Keep in step with git: a test compares.
HAND_WRITTEN = ("SKILL.md", "agents/openai.yaml", "bin/dnfmodel.cjs", "references/*.md", "references/professions/*.md",
                "references/actions/*.md")
# Never in the skill folder or the npm package, whatever their content: game data, local settings and credentials.
REFUSED_NAMES = ("*.npk", "*.img", "*.bk2", "*.ogg", "*.rep", "*.env", ".env*", "*.pem", "*.key", "*.p12", "*.pfx", "*secret*", "*credential*",
                 "*token*", "*password*", "*settings*.json", "*config*.json", "providers.json", "dnf.json", "id_rsa*", ".npmrc")
CODE_SUFFIXES = (".py", ".js", ".cjs", ".md", ".html", ".css")
# Text files are generated with LF line endings and compared with --check after CRLF -> LF, so a Windows checkout with
# core.autocrlf=true (CRLF on disk) matches the sources; .gitattributes keeps skills/dnfmodel LF in fresh clones anyway.
# Any other file is copied and compared byte for byte.
TEXT_SUFFIXES = (".py", ".js", ".cjs", ".html", ".md", ".json", ".txt", ".css", ".yaml")
TEXT_NAMES = ("VERSION",)
# Imports of repository modules that are deliberately not shipped (reviewed). Each must sit in a try with an
# `except ModuleNotFoundError` (or ImportError) handler so the installed tool explains instead of printing a traceback.
DEV_ONLY = {
    "runtime/patchkit/scripts/kit/video.py": {"fatfish_full_ref2va", "fatfish_h3_pose_walk", "fatfish_h3_walk"},
}
# Folders the bundled code puts on sys.path (dnfmodel_env, workbench workers, patch.py).
IMPORT_ROOTS = ("runtime/scripts", "runtime/scripts/workbench", "runtime/patchkit/scripts")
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


REPO_PATH = re.compile(r"`((?:docs|design|output|materials|scripts|tests)/[^`<>*]+)`")


def repo_paths_to_labels(text, shipped=()):
    """Backticked repository paths that are not in the skill (docs/x.md, design/<a real project>/..., output/...) read as
    files the agent could open; in the package they are only the source of a lesson. They become plain labels:
    `docs/gemini_fighter_v05.md` -> 历史记录 gemini_fighter_v05; `design/claude_gunner/x.json` -> 历史工程 claude_gunner 的 x.json.
    Placeholders (design/<ID>/brief.json) stay: those are the player's workspace. shipped: script names under scripts/
    that the runtime carries (runtime/scripts/<name>)."""
    def label(match):
        path = match.group(1).rstrip("/")
        head, _, rest = path.partition("/")
        if head == "docs":
            return "历史记录 " + rest.removesuffix(".md")
        if head == "scripts":
            return f"`runtime/scripts/{rest}`" if rest in shipped else f"仓库脚本 {rest}（不随 Skill 分发）"
        if head == "tests":
            return f"仓库测试 {rest}（不随 Skill 分发）"
        name, _, inner = rest.partition("/")
        kind = {"design": "历史工程", "output": "历史输出", "materials": "历史素材"}[head]
        return f"{kind} {name}" + (f" 的 {inner}" if inner else "")
    return REPO_PATH.sub(label, text)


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
        text = repo_paths_to_labels(_rewrite_links(source.read_text("utf-8"), source), SCRIPTS)
        files[f"references/kit/{name}.md"] = ("<!-- 由 scripts/build_dnfmodel_skill.py 生成，源文件 .claude/skills/dnf-character-patch/references/"
                                              f"{name}.md -->\n" + text).encode("utf-8")
    for name, data in files.items():
        if is_text(name):
            data = data.replace(b"\r\n", b"\n")
            files[name] = data
            hits = [m.group(0) for m in FORBIDDEN.finditer(data)]
            if any(h for h in hits if not any(h.startswith(a[:len(h)]) for a in ALLOWED_MENTIONS)):
                raise SystemExit(f"{name} 含本机路径或疑似密钥：{hits[:3]}，请检查。")
    problems = import_problems(files)
    if problems:
        raise SystemExit("发行包缺少运行时依赖的模块（加进 SCRIPTS，或确属开发专用时登记到 DEV_ONLY 并加 try/except）：\n  "
                         + "\n  ".join(problems))
    return files


def _repo_modules():
    """Top-level module names that exist in the repository's script folders, so an import of one is ours, not a pip package."""
    names = set()
    for base in (ROOT / "scripts", ROOT / "scripts" / "workbench", ROOT / KIT / "scripts"):
        for path in base.iterdir():
            if path.suffix == ".py":
                names.add(path.stem)
            elif path.is_dir() and path.name != "__pycache__" and any(path.glob("*.py")):
                names.add(path.name)
    return names


def _bundled_module(files, dotted, roots=IMPORT_ROOTS):
    parts = dotted.split(".")
    for root in roots:
        stem = "/".join([root, *parts])
        if f"{stem}.py" in files or f"{stem}/__init__.py" in files or any(n.startswith(stem + "/") for n in files):
            return True
    return False


def _defined(source):
    """Top-level names a package __init__ defines, for `from . import name`."""
    if source is None:
        return set()
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                names |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {(a.asname or a.name).split(".")[0] for a in node.names}
    return names


def _guarded(node, parents):
    """True when node sits in the body of a try whose handlers catch ModuleNotFoundError or ImportError."""
    child, parent = node, parents.get(node)
    while parent is not None:
        if isinstance(parent, ast.Try) and child in parent.body:
            for handler in parent.handlers:
                kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
                if any(isinstance(k, ast.Name) and k.id in ("ModuleNotFoundError", "ImportError") for k in kinds):
                    return True
        child, parent = parent, parents.get(parent)
    return False


def import_problems(files, local=None, dev_only=None):
    """Imports in bundled .py files that would fail in the installed copy. files: {skill-relative path: bytes}."""
    local = _repo_modules() if local is None else local
    dev_only = DEV_ONLY if dev_only is None else dev_only
    problems = []
    for name, data in sorted(files.items()):
        if not name.endswith(".py"):
            continue
        tree = ast.parse(data, filename=name)
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        here = name.rsplit("/", 1)[0]
        for node in ast.walk(tree):
            wanted = []  # (dotted name, alternative when the last part may be an attribute)
            if isinstance(node, ast.Import):
                wanted = [(a.name, None) for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level:
                base = here
                for _ in range(node.level - 1):
                    base = base.rsplit("/", 1)[0]
                stem = "/".join([base, *(node.module.split(".") if node.module else [])])
                if node.module and not _bundled_module(files, stem.replace("/", "."), roots=("",)) and f"{stem}.py" not in files:
                    problems.append(f"{name}:{node.lineno} 相对导入 {'.' * node.level}{node.module} 不在发行包里")
                if not node.module:
                    for a in node.names:
                        if (f"{stem}/{a.name}.py" not in files and not any(n.startswith(f"{stem}/{a.name}/") for n in files)
                                and a.name not in _defined(files.get(f"{stem}/__init__.py"))):
                            problems.append(f"{name}:{node.lineno} 相对导入 .{a.name} 不在发行包里")
                continue
            elif isinstance(node, ast.ImportFrom):
                wanted = [(f"{node.module}.{a.name}", node.module) for a in node.names]
            elif (isinstance(node, ast.Call) and isinstance(node.func, (ast.Attribute, ast.Name))
                  and getattr(node.func, "attr", getattr(node.func, "id", None)) == "import_module"
                  and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                wanted = [(node.args[0].value, None)]
            for dotted, parent in wanted:
                top = dotted.split(".")[0]
                if top not in local or _bundled_module(files, dotted) or (parent and _bundled_module(files, parent)):
                    continue
                if top in dev_only.get(name, ()):
                    if not _guarded(node, parents):
                        problems.append(f"{name}:{node.lineno} 开发专用模块 {top} 没有放在 try/except ModuleNotFoundError 里")
                    continue
                problems.append(f"{name}:{node.lineno} 导入了仓库模块 {dotted}，但发行包里没有")
    return sorted(set(problems))


def is_text(name):
    return name.endswith(TEXT_SUFFIXES) or name.rsplit("/", 1)[-1] in TEXT_NAMES


def comparable(name, data):
    """What --check compares: text with LF line endings (whatever core.autocrlf did on checkout), anything else as is."""
    return data.replace(b"\r\n", b"\n") if is_text(name) else data


def hand_written(rel):
    return any(fnmatch.fnmatchcase(rel, pattern) and rel.count("/") == pattern.count("/") for pattern in HAND_WRITTEN)


def refused(rel):
    low = rel.lower().rsplit("/", 1)[-1]
    if low.endswith(CODE_SUFFIXES) and not fnmatch.fnmatchcase(low, ".env*"):
        return False  # source files such as dnfmodel/secrets.py are reviewed and content-scanned (FORBIDDEN) instead
    return any(fnmatch.fnmatchcase(low, pattern) for pattern in REFUSED_NAMES)


def tree_problems(files=None):
    """Files in skills/dnfmodel that would be shipped but are neither generated nor hand-written, or have refused names."""
    files = planned() if files is None else files
    problems = []
    for path in sorted(SKILL.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        rel = path.relative_to(SKILL).as_posix()
        if refused(rel):
            problems.append(f"{rel}：游戏资源、本机配置或疑似凭据，不能进入发行包")
        elif rel not in files and not hand_written(rel):
            problems.append(f"{rel}：不是生成文件，也不在手写文件清单 HAND_WRITTEN 里")
    return problems


def package_files(files=None):
    """What `npm pack` must list: package.json, README.md, LICENSE and the skill folder (generated plus hand-written)."""
    files = planned() if files is None else files
    names = {"package.json", "README.md", "LICENSE"}
    names |= {f"skills/dnfmodel/{n}" for n in files}
    for path in SKILL.rglob("*"):
        rel = path.relative_to(SKILL).as_posix()
        if path.is_file() and hand_written(rel):
            names.add(f"skills/dnfmodel/{rel}")
    return sorted(names)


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
    problems = [n for n in files if n not in existing or comparable(n, existing[n].read_bytes()) != files[n]]
    problems += [n for n in existing if n not in files]
    if problems:
        print("skills/dnfmodel 与源码不一致，请运行 python scripts/build_dnfmodel_skill.py：")
        for n in problems[:20]:
            print("  ", n)
        return 1
    stray = tree_problems(files)
    if stray:
        print("skills/dnfmodel 里有不该发行的文件，请移走后再打包：")
        for n in stray[:20]:
            print("  ", n)
        return 1
    print(f"skills/dnfmodel 与源码一致（{len(files)} 个生成文件），没有多余文件。")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--package-files", action="store_true")
    opts = ap.parse_args()
    if opts.package_files:
        print(json.dumps(package_files(), ensure_ascii=False))
        raise SystemExit(0)
    raise SystemExit(check() if opts.check else build())
