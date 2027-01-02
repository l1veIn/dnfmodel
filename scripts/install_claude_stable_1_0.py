"""Install the accepted Claude v14 for stable 1.0; --restore reverses only this swap.

No game is started or stopped. The two named project NPKs are the only game
targets. Verified backups stay in this workspace; cross-volume copies are
staged before same-directory atomic renames in the game folder.
"""
from __future__ import annotations

import argparse
import base64
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = (ROOT / "output/claude_gunner_v14").resolve()
BACKUPS = OUT / "install_backup"
GAME = Path("C:/WeGameApps/地下城与勇士：创新世纪").resolve()
NPK = GAME / "ImagePacks2"
BUFF = GAME / "Video/Character/Cutscene_buf"
OLD = "A_Claude_FGunner_v11.NPK"
NEW = "A_Claude_FGunner_v14.NPK"
OLD_SHA = "393dcc1040fa96ba61b5f7934a899d1490d389beca6ce417fa9e09d951fbac53"
NEW_SHA = "1e1a0058e069ed01a3d8ac2b0150169a8eb4257de19594ab52d4470b2fe4f6a0"
BUILD_BASE_SHA = "cc0526fe9a1fee533d095893de41a305ea4bcb9708cbab626f6b09976d8442bd"


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def read(path):
    return json.loads(Path(path).read_text("utf-8"))


def write(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".writing")
    require(path.resolve().is_relative_to(OUT), "Receipt outside this release")
    require(not temporary.exists(), "Unfinished receipt already exists")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", "utf-8")
    temporary.replace(path)


def closed():
    proc = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], check=True,
                          capture_output=True, text=True, errors="replace")
    names = {row[0].casefold() for row in csv.reader(io.StringIO(proc.stdout)) if row}
    running = names & {"dnf.exe", "dnfclient.exe", "dnfchina.exe", "dnf_x64.exe"}
    require(not running, "Exit DNF before installing/restoring; no process is closed: " + ", ".join(sorted(running)))


def game_path(name):
    require(name in {OLD, NEW}, "Only the v11/v14 Claude project NPKs may change")
    path = (NPK / name).resolve()
    require(path.parent == NPK and path.is_relative_to(GAME), "Unexpected game target")
    return path


def temporary_path(name, token, suffix):
    require(name in {OLD, NEW} and re.fullmatch(r"[0-9_]+", token), "Invalid temporary target")
    require(suffix in {"installing", "retiring"}, "Invalid temporary suffix")
    path = (NPK / ("." + name + "." + token + "." + suffix)).resolve()
    require(path.parent == NPK and path.name.startswith(".A_Claude_FGunner_v"), "Unexpected temporary path")
    return path


def inventory():
    files = [p for p in NPK.iterdir() if p.is_file() and p.suffix.casefold() == ".npk" and p.name not in {OLD, NEW}]
    if BUFF.is_dir():
        files += [p for p in BUFF.rglob("*") if p.is_file()]
    return {p.relative_to(GAME).as_posix(): [p.stat().st_size, p.stat().st_mtime_ns]
            for p in sorted(files)}


def protected_hashes():
    files = [p for p in NPK.glob("A_*.NPK") if p.name not in {OLD, NEW}]
    if BUFF.is_dir():
        files += [p for p in BUFF.rglob("*") if p.is_file()]
    return {p.relative_to(GAME).as_posix(): sha(p) for p in sorted(files)}


def check_unchanged(before, hashes):
    require(inventory() == before, "Other NPK/buff file inventory changed")
    for relative, expected in hashes.items():
        path = (GAME / relative).resolve(strict=True)
        require(path.is_relative_to(GAME) and (path.parent == NPK or path.is_relative_to(BUFF)), "Invalid protected path")
        require(sha(path) == expected, "Other installed patch/buff changed: " + relative)


def backup_copy(source, destination, expected):
    destination = destination.resolve()
    require(destination.is_relative_to(BACKUPS.resolve()) and not destination.exists(), "Backup path must be new and inside this release")
    require(sha(source) == expected, "Input changed before backup")
    shutil.copy2(source, destination)
    require(sha(destination) == expected and sha(source) == expected, "Backup verification failed")


def swap(old_name, new_name, source, old_sha, new_sha, token, before, hashes):
    """Rename only on C:; D: source and backup are never treated as atomic moves."""
    old, new = game_path(old_name), game_path(new_name)
    staged = temporary_path(new_name, token, "installing")
    retired = temporary_path(old_name, token, "retiring")
    require(old.is_file() and sha(old) == old_sha and not new.exists(), "Installed Claude version differs from the reviewed swap")
    require(not staged.exists() and not retired.exists(), "An unfinished swap already exists")
    old_moved = new_installed = False
    try:
        shutil.copy2(source, staged)
        require(sha(staged) == new_sha, "Staged NPK hash mismatch")
        closed()
        check_unchanged(before, hashes)
        require(sha(old) == old_sha and not new.exists(), "Claude package changed before commit")
        os.rename(old, retired)  # Same-directory atomic rename; destination must be absent.
        old_moved = True
        os.rename(staged, new)
        new_installed = True
        require(sha(new) == new_sha and not old.exists(), "Installed NPK failed verification")
        check_unchanged(before, hashes)
    except BaseException:
        if new_installed and new.exists():
            require(sha(new) == new_sha, "Changed v14 target blocks automatic rollback")
            new.unlink()  # This invocation's generated copy; the source remains intact.
        if old_moved and retired.exists():
            require(not old.exists() and sha(retired) == old_sha, "Changed old target blocks rollback")
            os.rename(retired, old)
        raise
    finally:
        if staged.exists():
            require(staged.parent == NPK and staged.name.endswith(".installing"), "Unsafe temporary cleanup")
            staged.unlink()
    require(sha(retired) == old_sha, "Retired original changed; retain it for inspection")
    retired.unlink()  # A verified permanent workspace backup was made before this swap.


def restore_command(session, receipt):
    expression = ("& '" + sys.executable.replace("'", "''") + "' '" + str(Path(__file__).resolve()).replace("'", "''")
                  + "' --restore '" + str(receipt).replace("'", "''") + "'; exit $LASTEXITCODE")
    encoded = base64.b64encode(expression.encode("utf-16-le")).decode("ascii")
    command = session / "恢复到v11.cmd"
    command.write_bytes(("@echo off\r\npowershell.exe -NoProfile -EncodedCommand " + encoded + "\r\npause\r\n").encode("ascii"))
    return command


def install():
    closed()
    require(NPK.is_dir() and OUT.is_dir(), "Game folder or built release is missing")
    require(not (OUT / "installation.json").exists(), "Installation receipt already exists; do not overwrite history")
    validation = read(OUT / "validation.json")
    require(validation.get("passed") is True and validation.get("version") == 14,
            "Release must have a successful v14 build validation")
    require(validation.get("changed_frames") == [103] and validation.get("base_sha256") == BUILD_BASE_SHA,
            "Release is not the accepted v14 cape revision over frozen v13")
    expected = validation["sha256"]
    require(expected == NEW_SHA, "Release hash differs from the user-accepted v14 package")
    independent = read(OUT / "independent_validation.json")
    require(independent.get("passed") is True and independent.get("sha256") == expected,
            "Independent package validation must pass for this exact package")
    require(isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected), "Invalid built-package SHA")
    source = (OUT / NEW).resolve(strict=True)
    require(source.parent == OUT and sha(source) == expected, "Built package changed after validation")
    old, new = game_path(OLD), game_path(NEW)
    require({p.name for p in NPK.glob("A_Claude_FGunner*.NPK")} == {OLD}, "Expected exactly the installed Claude v11")
    require(sha(old) == OLD_SHA and not new.exists(), "Installed v11 does not match the reviewed base")
    before, hashes = inventory(), protected_hashes()
    token = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d_%H%M%S_%f")
    session = (BACKUPS / token).resolve()
    require(session.is_relative_to(BACKUPS.resolve()), "Backup session escaped release directory")
    session.mkdir(parents=True, exist_ok=False)
    saved = session / OLD
    backup_copy(old, saved, OLD_SHA)
    recovery_path = session / "recovery.json"
    record = dict(project="claude", stable_release="1.0", installed=True, installed_at=now(), package=str(source), source=str(source),
                  destination=str(new), sha256=expected, bytes=source.stat().st_size,
                  previous_packages=[dict(original=str(old), backup=str(saved), sha256=OLD_SHA, bytes=old.stat().st_size)],
                  backup_directory=str(session), game_root=str(GAME), installer_sha256=sha(__file__),
                  unrelated_inventory=before, protected_hashes=hashes,
                  build_validation_sha256=sha(OUT / "validation.json"),
                  independent_validation_sha256=sha(OUT / "independent_validation.json"),
                  ingame_verified=False,
                  game_runtime_validated=False, game_started_or_stopped=False,
                  official_packages_changed=False, video_directory_changed=False)
    write(recovery_path, {**record, "status": "recovery_prepared_before_swap"})
    restore_script = restore_command(session, recovery_path)
    shutil.copy2(__file__, session / "installer_source.py")
    try:
        swap(OLD, NEW, source, OLD_SHA, expected, token, before, hashes)
    except BaseException:
        write(session / "failed_install.json", dict(at=now(), status="failed_or_rolled_back", game_started_or_stopped=False))
        raise
    require({p.name for p in NPK.glob("A_Claude_FGunner*.NPK")} == {NEW}, "Unexpected active Claude package")
    record.update(status="installed_pending_user_game_test", source_and_installed_hash_match=True,
                  active_project_npks=[NEW], other_inventory_unchanged=True, protected_hashes_unchanged=True,
                  restore_command=str(restore_script), restore_receipt=str(recovery_path))
    write(session / "installation.json", record)
    write(OUT / "installation.json", record)
    return record


def restore(receipt):
    receipt = Path(receipt).resolve(strict=True)
    require(receipt.is_relative_to(BACKUPS.resolve()) and receipt.name in {"recovery.json", "installation.json"}, "Restore requires this release's backup receipt")
    record, session = read(receipt), receipt.parent
    require(session.parent == BACKUPS.resolve() and re.fullmatch(r"[0-9_]+", session.name), "Invalid backup session")
    require(record["project"] == "claude" and record["installed"] and record["game_root"] == str(GAME), "Invalid restore receipt")
    require(record["destination"] == str(game_path(NEW)) and record["source"] == str(OUT / NEW), "Unexpected restore target")
    require(sha(__file__) == record["installer_sha256"], "Installer changed; review its saved source before restoring")
    require(record["sha256"] == NEW_SHA, "Restore receipt does not describe the accepted v14 package")
    saved = (session / OLD).resolve(strict=True)
    require(saved.parent == session and sha(saved) == OLD_SHA, "Old v11 backup is missing or changed")
    closed()
    before, hashes = inventory(), protected_hashes()
    current = game_path(NEW)
    require(current.is_file() and sha(current) == record["sha256"] and not game_path(OLD).exists(), "Restore expects this installed v14 only")
    backup_copy(current, session / NEW, record["sha256"])
    token = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d_%H%M%S_%f")
    swap(NEW, OLD, saved, record["sha256"], OLD_SHA, token, before, hashes)
    result = dict(project="claude", restored=True, restored_at=now(), active_project_npks=[OLD],
                  source_receipt=str(receipt), restored_sha256=sha(game_path(OLD)),
                  other_inventory_unchanged=True, protected_hashes_unchanged=True, ingame_verified=False)
    write(session / "restoration.json", result)
    write(OUT / "installation.json", {**record, "installed": False, "status": "restored_to_v11", "restoration": result})
    return result


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true")
    group.add_argument("--restore", type=Path)
    args = parser.parse_args()
    print(json.dumps(install() if args.install else restore(args.restore), ensure_ascii=False, indent=2))
