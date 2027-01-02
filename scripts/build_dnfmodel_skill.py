"""Generate skills/dnfmodel/runtime and skills/dnfmodel/references/kit from the repository's sources.

The skill folder is what `npx skills add l1veIn/dnfmodel --skill dnfmodel` and the npm package ship, so it must be
self-contained. The sources stay where they always were (scripts/, .claude/skills/dnf-character-patch/); this copies an
explicit allowlist into the skill, never a whole folder, and refuses local paths, credentials and the names of characters.
The new-workflow program in skills/dnfmodel/h3 is the one large part written by hand in the skill itself: it ships as it is,
and the same rules are applied to it (h3_refusal, content_problems).

    python scripts/build_dnfmodel_skill.py                   regenerate; also gives h3/ its version and the line endings of a
                                                             fresh clone, and lists what --check would refuse
    python scripts/build_dnfmodel_skill.py --check           exit 1 when the committed copy differs from the sources (text
                                                             files compared with LF line endings, other files byte for byte), or
                                                             skills/dnfmodel holds a file that is neither generated nor a
                                                             known hand-written file, or text that must not be published
                                                             (prepack runs this)
    python scripts/build_dnfmodel_skill.py --package-files   the exact file list `npm pack` must produce, as JSON

Every build also checks the import closure: a bundled .py that imports a module which exists in the repository (scripts/,
scripts/workbench/, the patch kit) but is not bundled fails the build, unless the import is listed in DEV_ONLY and guarded by
`except ModuleNotFoundError` so the packaged command can say in Chinese that the step needs the developer repository.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import functools
import hashlib
import json
import os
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


def command_modules():
    """The command modules cli.py registers. They all ship, and no other: a draft in scripts/dnfmodel must never ship just
    because it exists, and a registered module left out would break every command of the installed copy."""
    for node in ast.parse((ROOT / "scripts/dnfmodel/cli.py").read_text("utf-8")).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "COMMAND_MODULES":
            return ast.literal_eval(node.value)
    raise SystemExit("scripts/dnfmodel/cli.py 里找不到 COMMAND_MODULES。")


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
ROOT_FILES = ("package.json", "README.md", "LICENSE")  # npm packs these besides the skill folder
# Hand-written files of the skill folder (everything else there is generated above, or part of h3/). Keep in step with git: a
# test compares.
HAND_WRITTEN = ("SKILL.md", "agents/openai.yaml", "bin/dnfmodel.cjs", "references/*.md", "references/professions/*.md",
                "references/actions/*.md")
# h3/ is the program of the new workflow. It runs under another interpreter with its own sys.path, so import_problems does not
# look at it. It is all text: code, class data and handbooks.
H3_SUFFIXES = (".py", ".json", ".txt", ".md", ".cmd", ".ps1", ".html")
H3_LIMIT = 1_000_000  # bytes a file; the largest is about 160 KB
H3_VERSION = "引擎/版本.txt"  # craft.py compares it when a player has another copy of the program
H3_NEEDED = ("新工艺.py", "新工艺.cmd", "说明.md", "第三方清单.md", "配置.示例.json", "LICENSE", "引擎/paths.py", H3_VERSION)
# What using the program leaves at its top level when the player's data is not kept elsewhere (XGY_HOME).
H3_PLAYER = ("配置.json", "工作区", "运行环境", "角色", "进度.md", "将上传文件清单.txt")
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
# What no shipped text may contain.
PRIVATE = {
    "本机路径": re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]{1,2}(?![\\/])[^\s\"'`）]*"),
    "个人目录": re.compile(r"(?i)[\\/](?:users|home)[\\/]+[^\\/\s\"'`]+"),
    "邮箱": re.compile(r"(?i)[\w.+-]+@(?:[\w-]+\.)+(?:com|cn|net|org|edu|gov|io|me|co|cc|dev|top|xyz|info)\b"),  # not c@np.array
    "密钥": re.compile(r"(?i)\b(?:sk-[a-z0-9_-]{16,}|hf_[a-z0-9]{20,}|gh[pousr]_[a-z0-9]{20,}|AKIA[0-9A-Z]{16}"
                      r"|(?:xi-)?(?:api[_-]?key|token|password|secret)[\"']?\s*[=:]\s*[\"'][^\"'\s]{16,}[\"'])"),
    "内嵌的图片或音视频": re.compile(r"data:(?:image|audio|video|font)/[^;,\s]+;base64,[A-Za-z0-9+/=]{100}|[A-Za-z0-9+/]{1000}"),
}
# The same on every computer, or an example; reviewed.
ALLOWED_MENTIONS = ("C:/Windows", "c:\\pagefile.sys", "D:\\我的补丁", "D:\\\\{FOLDER}")
# Characters (and works) nobody here owns must not be named either. They are kept as name_key(name), so that this file does not
# publish them; add one with the output of name_key("名字"). Han names are looked for inside every run of Han characters, Latin
# ones word by word (also inside isName and name_v02).
NAMES = dict.fromkeys("""
    0189a4f99042 048bad350f35 058ba68a9fdc 0596d4576870 077dc27f3c90 0b41cbc5945e 0d3925437ca4 0e6b9f3dd891 10d87a909971
    119055597dbb 14c9a3cce8f7 1536f394d7eb 1856970938f1 19d343bab4cf 1d65392a5b3f 1e7a6442c2f8 1ee9b4522807 20c3b17a3909
    211d27b49edc 215abc3fe56e 21b9c3992ac1 289bd629bd01 2f050637af1f 2f438974590a 2fa68caa5265 30e678f0ac23 31859a26d659
    32fc6b3c4ffd 332b415a1734 339b0087cb1d 35479920ce2a 3902d7a91073 396c16ecb0ba 3adcd63557f8 3d7dd07e0152 3fa45758c925
    43f2bd063109 4531abaaac2d 46739329d885 46b6816658f9 474cac5faa37 4c299d4d0a33 4edaae8c6cb5 51f50f3dabd7 5413e5b79aec
    59d3b3bfce87 5cde1d773901 5df101993fd9 61f5364f3344 629dc598c8b2 64b38d090868 675ec7085e62 6915e054d5c1 6a4114a56e97
    6b9fd1239eeb 71a79be798a0 7b300fbea6a5 82958f0f53bf 82e2251da1cd 83d6c0d5fadd 864026120aea 86c50b4ca5cd 879396c7d74d
    88f787baa2b9 8941bb3d981f 8d7f4ada1dda 8dac86c16f74 8dcca2f61cf2 90fbd36b4e28 916302d4f782 9b244fbaec1c 9e552aac18b6
    a0379e06d964 a1441b3f21ee a159d362d45c a392b330a5a0 a8aa51c46e55 acab7e12c81a bada33b3b024 bc282fdce57d be494ab8cf74
    c020ef0b179b c08065e40ea3 c3f3e8804204 c48c0a3e984a c66267d9d41c c6edc65d0954 c9c729ede489 cbb19836558b cfdc0952d376
    cfe27e7d0d28 d1597c51ed6c d38a94bf62f6 d588e832322b d7091fcdc290 dca3ebb397b7 deb83200e895 dfae50a2d24f e140f1d07c7f
    e1a10e8972dd e56b2bf940a8 e5e7ad0e7438 e63d07686f1e e9ff6ec34243 eb9e73522e09 ed3ff2594207 ee29a101b227 ef09301bf5fc
    f2165aee8578 f2f98b3abc6f f89ea6667786 f8bf57b6e22d f914a84f6d68 fcaef3764586 fe09b0cf73e5""".split())
# The kit's documents and the historical ANI page name finished projects after their characters. Their generated copies say
# this instead: (in a document, in code).
NAMES |= {"aaf68ada0efc": ("白头套", "addon"), "7644c756d791": ("企鹅头套", None), "f06dce48eac4": ("企鹅头套", None),
          "7335bd13c1d3": ("某武士角色", None), "ebde61840718": ("某武士角色", None), "0f60cc22b53c": ("某武士角色", None)}
ANI_PAGE = tuple(f"runtime/scripts/workbench/{n}" for n in ("ani.py", "static/ani.js", "static/skill_player.js"))
WORD = re.compile(r"[一-鿿]+|[A-Z]?[a-z]+|[A-Z]+")


def version():
    return json.loads((ROOT / "package.json").read_text("utf-8"))["version"]


@functools.lru_cache(maxsize=None)
def name_key(name):
    return hashlib.sha256(name.lower().encode("utf-8")).hexdigest()[:12]


@functools.lru_cache(maxsize=None)
def _names_in_word(word):
    spans = [(0, len(word))] if word.isascii() else [(i, i + n) for n in range(6, 0, -1) for i in range(len(word) - n + 1)]
    found = []
    for a, b in spans:  # longest first: a full name, not the shorter one inside it
        if name_key(word[a:b]) in NAMES and not any(a < d and c < b for c, d in found):
            found.append((a, b))
    return sorted(found)


def names_in(text):
    """[(start, end)] of every character name of NAMES in the text."""
    return [(m.start() + a, m.start() + b) for m in WORD.finditer(text) for a, b in _names_in_word(m[0])]


def anonymous(text, code=False):
    """The text with the names that have a stand-in in NAMES replaced by it, in the same case."""
    out, last = [], 0
    for a, b in names_in(text):
        name, label = text[a:b], (NAMES[name_key(text[a:b])] or (None, None))[code]
        if label:
            out += [text[last:a], label.upper() if name.isupper() else label.capitalize() if name.istitle() else label]
            last = b
    return "".join(out) + text[last:]


def private_info(text):
    """[(line, what, the text)] of local paths, personal data, keys and embedded media."""
    rows = [(text.count("\n", 0, m.start()) + 1, what, m[0][:80]) for what, pattern in PRIVATE.items()
            for m in pattern.finditer(text) if not m[0].startswith(ALLOWED_MENTIONS)]
    computer = os.environ.get("COMPUTERNAME", "").lower()
    at = text.lower().find(computer) if len(computer) > 3 else -1
    return rows + ([(text.count("\n", 0, at) + 1, "电脑名", computer)] if at >= 0 else [])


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
        text = anonymous(repo_paths_to_labels(_rewrite_links(source.read_text("utf-8"), source), SCRIPTS))
        files[f"references/kit/{name}.md"] = ("<!-- 由 scripts/build_dnfmodel_skill.py 生成，源文件 .claude/skills/dnf-character-patch/references/"
                                              f"{name}.md -->\n" + text).encode("utf-8")
    for name in ANI_PAGE:  # its private add-on is never in the package, so another name for it changes nothing there
        files[name] = anonymous(files[name].decode("utf-8"), code=True).encode("utf-8")
    for name, data in files.items():
        if is_text(name):
            files[name] = data.replace(b"\r\n", b"\n")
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


def h3_refusal(rel, size=0):
    """Why a file of the new-workflow program must not ship, or None. rel: its path below h3/."""
    parts = rel.split("/")
    if parts[0] in H3_PLAYER:
        return "玩家自己的设置、图或下载，不属于程序"
    if any(p.startswith("额外") for p in parts):
        return "额外内容不随这一版发布"
    if not rel.endswith(H3_SUFFIXES) and parts[-1] != "LICENSE":
        return "只发代码、资料和说明，不发图片、模型和没下完的文件"
    return f"{size / 1e6:.1f} MB，太大" if size > H3_LIMIT else None


def as_shipped(rel, data):
    """The bytes a file of h3/ must have: the line endings .gitattributes gives it in a fresh clone (LF, and CRLF in batch
    files, whose `goto` needs it), so that npm, which packs the files on disk, and git install the same; and in its version
    file the version of the package."""
    if rel == "h3/" + H3_VERSION:
        return f"{version()}\n".encode()
    data = data.replace(b"\r\n", b"\n")
    return data.replace(b"\n", b"\r\n") if rel.endswith(".cmd") else data


def hand_written(rel):
    if rel.startswith("h3/"):
        return h3_refusal(rel[3:]) is None
    return any(fnmatch.fnmatchcase(rel, pattern) and rel.count("/") == pattern.count("/") for pattern in HAND_WRITTEN)


def refused(rel):
    low = rel.lower().rsplit("/", 1)[-1]
    if low.endswith(CODE_SUFFIXES) and not fnmatch.fnmatchcase(low, ".env*"):
        return False  # source files such as dnfmodel/secrets.py are reviewed and content-scanned (PRIVATE) instead
    return any(fnmatch.fnmatchcase(low, pattern) for pattern in REFUSED_NAMES)


def skill_files():
    """[(relative path, Path)] in skills/dnfmodel, without Python caches. A player's folder in h3/ is one entry: it can hold
    40 GB of models."""
    rows, folders = [], [SKILL]
    while folders:
        for path in folders.pop().iterdir():
            if path.name == "__pycache__" or path.suffix == ".pyc":
                continue
            if path.is_dir() and not (path.parent == SKILL / "h3" and path.name in H3_PLAYER):
                folders.append(path)
            else:
                rows.append((path.relative_to(SKILL).as_posix(), path))
    return sorted(rows)


def content_problems(rel, data):
    """What must not be published in one text file."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [f"{rel}：不是 UTF-8 文本"]
    rows = [f"{rel}:{line} 含{what}：{hit}" for line, what, hit in private_info(text)]
    rows += [f"{rel}:{text.count(chr(10), 0, a) + 1} 写了具体的角色名：{text[a:b]}" for a, b in names_in(text)]
    if rel.startswith("h3/") and data != as_shipped(rel, data):
        rows.append(f"{rel}：{'版本号' if rel.endswith(H3_VERSION) else '换行'}不对，运行 python scripts/build_dnfmodel_skill.py 会改好")
    return rows


def tree_problems(files=None):
    """Files in skills/dnfmodel that would be shipped but are neither generated nor hand-written, have refused names, or contain
    what must not be published; and files the new-workflow program cannot do without."""
    files = planned() if files is None else files
    problems = []
    for rel, path in skill_files():
        if refused(rel):
            problems.append(f"{rel}：游戏资源、本机配置或疑似凭据，不能进入发行包")
        elif rel in files:
            continue
        elif rel.startswith("h3/") and (why := h3_refusal(rel[3:], path.stat().st_size)):
            problems.append(f"{rel}：{why}")
        elif not hand_written(rel):
            problems.append(f"{rel}：" + ("源码里没有它，重新生成会清掉" if rel.startswith(("runtime/", "references/kit/")) else
                                         "不是生成文件，也不在手写文件清单 HAND_WRITTEN 里"))
        else:
            problems += content_problems(rel, path.read_bytes())
    for rel, data in [*files.items(), *((n, (ROOT / n).read_bytes()) for n in ROOT_FILES)]:
        if is_text(rel) or rel in ROOT_FILES:
            problems += content_problems(rel, data)
    return problems + [f"h3/{n}：新工艺程序缺这个文件" for n in H3_NEEDED if not (SKILL / "h3" / n).is_file()]


def package_files(files=None):
    """What `npm pack` must list: package.json, README.md, LICENSE and the skill folder (generated plus hand-written)."""
    files = planned() if files is None else files
    names = set(ROOT_FILES)
    names |= {f"skills/dnfmodel/{n}" for n in files}
    names |= {f"skills/dnfmodel/{rel}" for rel, path in skill_files() if path.is_file() and hand_written(rel)}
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
    report(tree_problems(files), "发布前还要处理")


def tidy():
    """Puts right what as_shipped() asks for: an editor on Windows writes CRLF, and a release changes the version."""
    for rel, path in skill_files():
        if rel.startswith("h3/") and hand_written(rel):
            data = path.read_bytes()
            if data != as_shipped(rel, data):
                path.write_bytes(as_shipped(rel, data))


def report(problems, title):
    if problems:
        print(f"{title}（{len(problems)} 处）：")
        for n in problems[:200]:
            print("  ", n)


def check():
    files = planned()
    existing = generated_paths()
    stale = [n for n in files if n not in existing or comparable(n, existing[n].read_bytes()) != files[n]]
    stray = tree_problems(files)
    report(stale, "skills/dnfmodel 与源码不一致，请运行 python scripts/build_dnfmodel_skill.py")
    report(stray, "skills/dnfmodel 里有不该发行的文件或内容，请处理后再打包")
    if stale or stray:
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
    if opts.check:
        raise SystemExit(check())
    tidy()
    build()
