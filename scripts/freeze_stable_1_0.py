"""Freeze the three user-approved stable 1.0 releases; never install or delete.

Existing internal NPK names remain compatible with the workbench and ANI.
The manifest, not a development directory's old version number, is the new
release/baseline authority. --verify checks the frozen files after cleanup.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

from dnf_resources import ImgArchive, read_npk

ROOT = Path(__file__).resolve().parents[1]
GAME = Path("C:/WeGameApps/地下城与勇士：创新世纪")
OUT = ROOT / "output/stable_1_0"
AUDIT = ROOT / "output/stable_1_0_audit"
ACCEPTANCE = "可以了,这个版本可以打包进游戏了,同时这个版本可以作为稳定版1.0  之前的版本可以清理掉节省空间了, 龙娘和鲸鱼娘的补丁也是一样.现在版本就是稳定版"
PROJECTS = [
    ("claude", "claude_gunner", 14, "claude_gunner_v14", "A_Claude_FGunner_v14.NPK",
     "1e1a0058e069ed01a3d8ac2b0150169a8eb4257de19594ab52d4470b2fe4f6a0", "claude_buff_v07"),
    ("dragon", "gpt_dragon_slayer_v03", 7, "gpt_dragon_slayer_v07", "A_GPTDragon_FSlayer_v07.NPK",
     "2deed06dd68ee5d53cc6c62db39ad98d7c8ade7dba25dfc21ddbd6089cc615ae", "dragon_buff_v05"),
    ("whale", "fatfish_whale_maid", 6, "fatfish_whale_maid_v06", "A_FatfishWhaleMaid_FMage_v06.NPK",
     "fb1b0d18208d5c058207f81c1c0355b2b7bd0ea3c372d8a9ae36fefdf07a8823", "whale_buff_v02"),
]


def read(path):
    return json.loads(Path(path).read_text("utf-8"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", "utf-8")


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def rel(path):
    return Path(path).resolve().relative_to(ROOT).as_posix()


def verify_body(package, config):
    cfg = read(config)
    production = ROOT / "output" / cfg["out"]
    native = production / "native_frames"
    paths = sorted(native.glob("*.png"))
    assert {p.name for p in paths} == {f"{i:04d}.png" for i in range(cfg["frames"])}
    key = f"sprite/character/{cfg['class']}/{cfg['equipment']}/avatar/{cfg['body']}.img"
    rows = read_npk(package)
    row = next(r for r in rows if r["path"] == key)
    with package.open("rb") as stream:
        stream.seek(row["offset"])
        img = ImgArchive(stream.read(row["length"]))
    assert img.count == cfg["frames"]
    hashes = {}
    for i, path in enumerate(paths):
        with Image.open(path) as image:
            expected = image.convert("RGBA")
        frame = img.resolve(i)
        world = Image.new("RGBA", expected.size)
        world.paste(img.image(i).convert("RGBA"), (frame["x"], frame["y"]))
        a, b = np.asarray(world), np.asarray(expected)
        visible = b[..., 3] > 0
        assert np.array_equal(a[..., 3], b[..., 3]), f"{path}: packed/native alpha differs"
        assert np.array_equal(a[visible], b[visible]), f"{path}: packed/native visible RGBA differs"
        hashes[str(path.resolve())] = sha(path)
    return production, hashes, {"passed": True, "frames": img.count, "body_img": key,
                               "alpha_and_visible_rgba_match": True, "npk_entries": len(rows)}


def freeze():
    assert not (OUT / "manifest.json").exists(), "Stable 1.0 is already frozen; use --verify"
    OUT.mkdir(parents=True, exist_ok=True)
    AUDIT.mkdir(parents=True, exist_ok=True)
    project_file = ROOT / "design/projects.json"
    data = read(project_file)
    protected, components, packages = {}, [], []
    stamp = datetime.now(timezone(timedelta(hours=8))).isoformat()
    for ident, design, version, folder, name, expected, buff_dir in PROJECTS:
        source = ROOT / "output" / folder / name
        installed = GAME / "ImagePacks2" / name
        assert sha(source) == sha(installed) == expected, f"Installed stable package differs: {ident}"
        production, native_hashes, decoded = verify_body(source, ROOT / "design" / design / "patch.json")
        protected.update(native_hashes)
        protected[str(source.resolve())] = expected
        protected[str(installed.resolve())] = expected
        for sub in ("clips", "parts"):
            for path in sorted((production / sub).rglob("*")):
                if path.is_file():
                    protected[str(path.resolve())] = sha(path)
        buff_preview = ROOT / "output" / buff_dir / "preview"
        buff_manifest = read(buff_preview / "manifest.json")
        encoding = read(buff_preview / "encoding_report.json")
        video_source = buff_preview / encoding["file"]
        buff_sha = encoding["file_sha256"]
        assert sha(video_source) == buff_sha
        targets = []
        for target in buff_manifest["targets"]:
            name_ = target if isinstance(target, str) else target["relative_to_video_character"]
            game_target = GAME / "Video/Character" / name_
            assert sha(game_target) == buff_sha, f"Installed buff differs: {ident}/{name_}"
            protected[str(game_target.resolve())] = buff_sha
            targets.append(str(game_target.resolve()))
        assert len(targets) == 5
        for path in sorted(buff_preview.rglob("*")):
            if path.is_file():
                protected[str(path.resolve())] = sha(path)
        stable = {"version": "1.0", "status": "stable", "development_version": version,
                  "package": rel(source), "sha256": expected, "user_accepted_at": stamp,
                  "manifest": "output/stable_1_0/manifest.json"}
        project = next(p for p in data["projects"] if p["id"] == ident)
        project["stable_release"] = stable
        label = {"claude": "Claude 大小姐", "dragon": "GPT 龙娘", "whale": "鲸鱼娘女仆"}[ident]
        project["summary"] = (f"{label}已由用户定为稳定版1.0并安装（内部人物v{version:02d}）。"
                              "当前人物/技能/切入、配套buff与共享界面均保持；旧发布包按稳定版清理清单退役，制作源和记录保留。")
        row = {"id": ident, "name": project["name"], "design": design, **stable,
               "installed": str(installed.resolve()), "bytes": source.stat().st_size,
               "production_root": rel(production), "body_verification": decoded,
               "buff": {"source_version": buff_dir, "manifest": rel(buff_preview / "manifest.json"),
                        "encoded_source": rel(video_source), "sha256": buff_sha, "installed_targets": targets}}
        packages.append(row)
        write(source.parent / "stable_release.json", {**row, "promoted_from": f"v{version:02d}"})
        components.append({"kind": "character", "id": ident, "source": rel(source),
                           "installed": str(installed.resolve()), "sha256": expected})
        components.append({"kind": "buff", "id": ident, "source": rel(video_source),
                           "installed": targets, "sha256": buff_sha})
    shared_name = "A_AI_InterfacePortraits_v01.NPK"
    shared = list((ROOT / "output/interface_portraits_v01").rglob(shared_name))
    assert len(shared) == 1
    shared_installed = GAME / "ImagePacks2" / shared_name
    shared_sha = sha(shared[0])
    assert sha(shared_installed) == shared_sha
    protected[str(shared[0].resolve())] = protected[str(shared_installed.resolve())] = shared_sha
    components.append({"kind": "shared_interface", "source": rel(shared[0]),
                       "installed": str(shared_installed.resolve()), "sha256": shared_sha})
    # Keep the single already published current ZIP too; no extra binary copies.
    current_zip = ROOT / "output/claude_gunner_v14/A_Claude_FGunner_v14.zip"
    protected[str(current_zip.resolve())] = sha(current_zip)
    write(project_file, data)
    approval = {"accepted_at": stamp, "by": "user", "source": "user_chat_transcription",
                "exact_user_text": ACCEPTANCE, "stable_version": "1.0", "projects": [p["id"] for p in packages],
                "authorized": ["install_Claude_v14", "promote_current_three_releases_to_stable_1.0", "clean_superseded_versions"]}
    write(OUT / "user_acceptance.json", approval)
    manifest = {"stable_version": "1.0", "status": "stable", "created_at": stamp,
                "projects": packages, "components": components,
                "shared_interface_sha256": shared_sha, "native_frame_count": sum(p["body_verification"]["frames"] for p in packages),
                "installed_buff_targets": 15, "new_generation_calls": 0,
                "game_started_or_stopped": False, "user_declared_stable": True,
                "file_naming": "Internal v14/v07/v06 filenames stay unchanged for ANI/workbench compatibility; public release is stable 1.0.",
                "future_build_baseline": "Use these three complete stable NPKs; historical incremental builders/rollback binary dependencies are retired by the cleanup ledger."}
    write(OUT / "manifest.json", manifest)
    write(OUT / "protected_sources.json", {"files": protected, "file_count": len(protected)})
    (OUT / "checksums.sha256").write_text("".join(f"{c['sha256']}  {c['source']}\n" for c in components), "utf-8")
    verify()


def verify():
    manifest = read(OUT / "manifest.json")
    protected = read(OUT / "protected_sources.json")["files"]
    for path, expected in protected.items():
        assert sha(Path(path)) == expected, f"Frozen stable source changed: {path}"
    active = {p.name for p in (GAME / "ImagePacks2").glob("A_*.NPK")}
    expected_active = {Path(c["source"]).name for c in manifest["components"] if c["kind"] in {"character", "shared_interface"}}
    assert expected_active <= active
    for _, _, _, _, name, _, _ in PROJECTS:
        stem = name.rsplit("_v", 1)[0]
        assert {p.name for p in (GAME / "ImagePacks2").glob(stem + "_v*.NPK")} == {name}
    result = {"passed": True, "stable_version": "1.0", "verified_files": len(protected),
              "native_frames": manifest["native_frame_count"], "buff_targets": 15,
              "active_project_npks": sorted(expected_active), "game_started_or_stopped": False}
    write(OUT / "verification.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    verify() if "--verify" in sys.argv else freeze()
