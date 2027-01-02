"""Build a deterministic, rebuildable source ZIP without including any player's workspace.

    python scripts/build_dnfmodel_source.py <destination directory>
"""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import build_dnfmodel_skill as skill

TOOLS = ("build_dnfmodel_skill.py", "build_dnfmodel_source.py", "prepack_check.cjs", "import_control_catalog.py",
         "build_extras_data.py")
TESTS = ("dnfmodel_control", "dnfmodel_dsh", "dnfmodel_fx", "dnfmodel_fx_color", "capture_preflight",
         "dnfmodel_rep_catalog", "dnfmodel_rep_motion", "dnfmodel_rep_preview", "dnfmodel_replay",
         "parallel_picks", "audio_events", "voice_batch", "release_check")


def sources():
    if skill.check():
        raise SystemExit("请先同步 Skill。")
    names = set(skill.package_files()) | set(skill.OTHER)
    names.update("scripts/" + n for n in (*skill.SCRIPTS, *TOOLS))
    names.update("tests/test_" + n + ".py" for n in TESTS)
    names.update(skill.KIT + "/" + n for n in skill.KIT_FILES)
    names.update(f"{skill.KIT}/references/{name}.md" for name in skill.KIT_DOCS)
    names.update({"docs/dnfmodel/architecture.md", "docs/dnfmodel/limitations.md", "docs/dnfmodel/acceptance.md",
                  "docs/dnfmodel/skills-contributing.md"})
    for name in sorted(names):
        f = skill.ROOT / name
        if not f.resolve().is_relative_to(skill.ROOT) or f.is_symlink():
            raise SystemExit(f"源码清单不能引用外部文件或符号链接 {name}")
        data = f.read_bytes().replace(b"\r\n", b"\n") if skill.is_text(name) else f.read_bytes()
        if any(not any(h.startswith(exc[:len(h)]) for exc in skill.ALLOWED_MENTIONS)
               for h in skill.FORBIDDEN.findall(data)):
            raise SystemExit(f"源码中含本机路径或疑似密钥 {name}")
        yield name, data


def build(destination):
    prefix = "dnfmodel-" + skill.version()
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / (prefix + "-source.zip")
    with TemporaryDirectory(dir=destination) as tmp:
        path = Path(tmp) / target.name
        with ZipFile(path, "w") as z:
            for name, data in sources():
                item = ZipInfo(prefix + "/" + name)
                item.create_system = 3
                item.external_attr = (0o100755 if name.endswith(".cjs") else 0o100644) << 16
                z.writestr(item, data, compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(path) as z:
            z.extractall(tmp)
        subprocess.run([sys.executable, "-B", "-X", "utf8", "scripts/build_dnfmodel_skill.py", "--check"],
                       cwd=Path(tmp) / prefix, check=True)
        if target.exists():
            if target.read_bytes() != path.read_bytes():
                raise SystemExit("此版本已有不同源码包。为保留旧版，请另选输出目录。")
        else:
            path.rename(target)
        print(target.name, hashlib.sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
