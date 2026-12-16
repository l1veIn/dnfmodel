"""Offline integration check for a trusted local git archive or DNF-Workbench-Starter.zip.

Run with an external Python containing requirements-workbench.txt. Example:
  python scripts/character_smoke.py --roles 女鬼剑 男格斗家 --jobs 2
No install command, HTTP server, generated art or project writes. Every job owns
a fresh temporary extraction. Its synthetic test NPK and GIF are discarded.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, redirect_stdout
import hashlib
import io
import json
import multiprocessing
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile

DEFAULT_ZIP = Path(__file__).resolve().parents[1] / "output/DNF-Workbench-Starter.zip"
PATCH = ".claude/skills/dnf-character-patch/scripts/patch.py"
KEY = "smoke_test"
PYTHON = Path(sys.executable).absolute()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


@contextmanager
def starter(archive):
    """Load only the archive's modules, never the working tree's scripts."""
    with tempfile.TemporaryDirectory(prefix="DNF 角色自检 ") as tmp:
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            prefix = bundle.namelist()[0].split("/")[0]
            check(re.fullmatch(r"[a-zA-Z0-9_-]+", prefix), "Bad repository root")
            root = Path(tmp).resolve() / prefix
            for entry in bundle.infolist():
                path = Path(tmp) / entry.filename
                check(entry.filename.startswith(prefix + "/") and ":" not in entry.filename
                      and path.resolve().is_relative_to(root), "Unexpected ZIP member")
            bundle.extractall(tmp)
        if prefix == "DNF-Workbench":
            check(read(root / "design/projects.json")["projects"] == [], "Starter projects must be empty")
        check(not any((root / name).exists() for name in ("output", "materials", ".local", ".venv")),
              "Expected a clean starter")
        for name in [PATCH, "scripts/new_character.py", "scripts/character_catalog.py"]:
            check((root / name).is_file(), f"Starter missing {name}")
        old_path = sys.path[:]
        sys.path[:0] = [str(root / "scripts"), str(root / "scripts/workbench")]
        try:
            yield root
        finally:
            sys.path[:] = old_path


def run(root, script, *args):
    cmd = [str(PYTHON), "-B", "-X", "utf8", str(root / script), *args]
    result = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=600)
    if result.returncode:
        raise RuntimeError(f"{script} failed ({result.returncode})\n" + (result.stdout + result.stderr)[-1600:])
    return result.stdout


def marker(side, slot):
    """The geometry is entirely synthetic. Every slot has a unique color and origin."""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (side, side))
    draw = ImageDraw.Draw(im)
    x, y = side // 2 - 16 + slot % 9, side // 2 - 10 + slot % 7
    draw.rectangle((x, y, x + 22, y + 24), (slot % 256, 200, (slot // 256) % 256, 255))
    draw.ellipse((x + 4, y - 13, x + 18, y + 1), fill="#ff215e")
    return im


def sample(root, spec, target):
    """Exercise a real partial review, including its issue log and missing-frame guard."""
    import worker
    import issues
    from PIL import Image
    check(worker.ROOT == issues.ROOT == root, "Review worker is outside the temporary starter")
    groups = {}
    for clip in read(root / "design" / KEY / "clips.json")["clips"]:
        name = clip.get("action", clip["name"])
        groups.setdefault(name, []).extend(range(clip["start"], clip["end"] + 1))
    slots = list(range(spec["frames"]))
    check(sorted(i for action in groups.values() for i in action) == slots, "Incomplete or duplicated clip slots")
    first = next(iter(groups.values()))
    check(0 < len(first) < len(slots), "Need more than one review action")
    side = spec.get("canvas", 500)
    target.mkdir(parents=True, exist_ok=True)
    for i in first:
        marker(side, i).save(target / f"{i:04d}.png")
    check(worker.Character.available(KEY), "No partial review")
    person = worker.Character(KEY)
    units = person.units()
    check(len(units) == 1 and units[0]["frames"] == first, "Partial review must only show completed actions")
    unit = units[0]
    images = []
    for source in ("native", "new"):
        data = person.frame(unit["id"], source, 0, person.weapon_default or bool(person.weapon))
        with Image.open(io.BytesIO(data)) as frame:
            check(frame.getbbox(), f"Empty review frame ({source})")
            images.append(frame.tobytes())
    check(images[0] != images[1], "Both preview sides are identical")
    run(root, PATCH, KEY, "grip-check")
    audit = read(target.parent / "qa" / "grip" / person.weapon_default / "report.json")
    check([r["slot"] for r in audit["rows"]] == sorted(first), "Grip check lost the pilot frame ids")
    check(audit["visual_review_required"] and len(audit["missing"]) + len(first) == len(slots),
          "Grip check silently certified an incomplete project")
    mark = {"frame": first[0], "x": side // 2, "y": side // 2, "r": 3}
    index = {("character", unit["id"]): unit}
    number = issues.next_issue(KEY)
    event = issues.validate(dict(op="open", asset="character", unit=unit["id"],
                                 frames=first[:2], marks=[mark], note="仅测试标记"), index)
    issues.append(KEY, dict(event, issue=number))
    check(issues.replay(KEY)["issues"][0]["marks"] == [mark], "Lost issue mark")
    check("仅测试标记" in run(root, PATCH, KEY, "issues"), "Issue not visible to assistant")
    for op, by, status in (("fixed", "claude", "fixed"), ("verify", "user", "verified")):
        issues.append(KEY, issues.validate(dict(op=op, issue=number), index, by=by))
        check(issues.replay(KEY)["issues"][0]["status"] == status, "Issue transition failed")
    from kit import release
    try:
        release.body_img()
    except SystemExit as exc:
        check("缺少" in str(exc), f"Unexpected packaging error: {exc}")
    else:
        raise ValueError("Packaging accepted missing frames")
    for i in set(slots).difference(first):
        marker(side, i).save(target / f"{i:04d}.png")
    person.invalidate_units()
    full = person.units()
    check(sorted(i for u in full for i in u["frames"]) == slots, "Full reviewer lost slots")
    return dict(actions=len(full), pilot_frames=len(first), grip_pilot=audit["comparisons"],
                issue="verified", missing_frames_blocked=True)


def readback(output, spec):
    """Check the actual delivery ZIP and decode its main skin and every GIF frame."""
    from PIL import Image
    from dnf_resources import read_npk, ImgArchive
    report = read(output / "validation.json")
    npk = output / Path(report["package"]).name
    gif = output / "preview/hero_compare.gif"
    raw = npk.read_bytes()
    count, side = spec["frames"], spec.get("canvas", 500)
    check(hashlib.sha256(raw).hexdigest() == report["sha256"] and report["frames"] == count
          and report["decoded_frames_match_rendered_pngs"] is True, "Invalid build validation")
    with zipfile.ZipFile(output.with_suffix(".zip")) as delivery:
        for path in [npk, gif]:
            check(delivery.read(output.name + "/" + path.name) == path.read_bytes(), "Delivery ZIP differs")
    entries = read_npk(npk)
    check(len(entries) == report["entries"], "NPK entry count mismatch")
    body = f"sprite/character/{spec['class']}/{spec['equipment']}/avatar/{spec['body']}.img"
    row = next((item for item in entries if item["path"] == body), None)
    check(row, f"Missing {body}")
    skin = ImgArchive(raw[row["offset"]:row["offset"] + row["length"]])
    check(skin.count == count, "NPK skin count mismatch")
    for i in range(count):
        expected = marker(side, i)
        box = expected.getbbox()
        info = skin.resolve(i)
        actual = skin.image(i).convert("RGBA")
        crop = expected.crop(box)
        check((info["x"], info["y"]) == box[:2] and actual.size == crop.size
              and actual.tobytes() == crop.tobytes(), f"NPK differs at slot {i}")
    with Image.open(gif) as anim:
        check(anim.format == "GIF" and anim.n_frames == count and anim.info.get("loop") == 0, "Invalid GIF")
        duration = 0
        for i in range(count):
            anim.seek(i)
            anim.load()
            delay = anim.info.get("duration", 0)
            check(delay > 0, f"GIF delay missing at slot {i}")
            duration += delay
    return dict(npk_entries=len(entries), decoded_slots=count, gif_frames=count, gif_ms=duration)


def job(args):
    archive, game, role = args
    name = role["name"]
    started = time.monotonic()
    result = dict(id=role["id"], name=name, frames=role["frames"], ok=False)
    phase = "extract"
    try:
        os.environ["DNF_IMAGEPACKS2"] = game
        os.environ.pop("PATCH_ID", None)
        os.environ.pop("PYTHONPATH", None)
        os.environ["PYTHONIOENCODING"] = "utf-8"
        with starter(archive) as root, redirect_stdout(io.StringIO()):
            phase = "new_character"
            print(f"[{name}] {phase}", file=sys.stderr, flush=True)
            ref = root / "marker.png"
            marker(64, 0).save(ref)
            previous = read(root / "design/projects.json")["projects"]
            run(root, "scripts/new_character.py", KEY, "--role", name, "--name", "几何占位自检", "--reference", str(ref))
            phase = "composites"
            entries = read(root / "design/projects.json")["projects"]
            check(entries[1:] == previous and entries[0]["current"] == KEY, "Registration failed")
            spec = read(root / "design" / KEY / "patch.json")
            refs = root / "materials" / spec["materials"] / "pilot"
            plans = read(refs / "index.json")
            check(len(plans) >= 4, "Common motions unavailable")
            for plan in plans:
                for tag in ("clean", "gear", "guide"):
                    check((refs / f"{plan['part']:02d}_{tag}.png").is_file(), f"Missing {tag} reference")
            result["core_reference_groups"] = len(plans)
            check((spec["class"], spec["equipment"], spec["frames"]) == (role["cls"], role["eq"], role["frames"]),
                  "Selected class or frame count differs from catalog")
            check((root / spec["character"]["reference_image"]).read_bytes() == ref.read_bytes(), "Reference differs")
            check(spec["out"] == KEY + "_v01" and spec["materials"] == KEY + "_source", "Unexpected output directories")
            output = root / "output" / spec["out"]
            refs = root / "materials" / spec["materials"] / "reference_composite"
            check((refs / "contact_all.png").is_file() and len(list((refs / "frames").glob("*.png"))) == spec["frames"],
                  "Missing reference frames")
            phase = "review"
            result.update(sample(root, spec, output / "native_frames"))
            phase = "build"
            print(f"[{name}] {phase}", file=sys.stderr, flush=True)
            run(root, PATCH, KEY, "build")
            phase = "readback"
            result.update(readback(output, spec))
            phase = "cleanup"
        result["ok"] = True
    except (Exception, SystemExit):
        result.update(phase=phase, error=traceback.format_exc()[-2000:])
    result["seconds"] = round(time.monotonic() - started, 2)
    print(f"[{name}] {'OK' if result['ok'] else 'FAIL ' + phase} {result['seconds']}s", file=sys.stderr, flush=True)
    return result


def select(rows, names):
    if not names:
        return rows
    wanted = []
    for key in re.split(r"[,，\s]+", " ".join(names).strip()):
        matches = [r for r in rows if key in [r["name"], r["id"], *r.get("aliases", [])]]
        check(len(matches) == 1, f"Unknown or ambiguous role {key}, use --list")
        if matches[0] not in wanted:
            wanted.append(matches[0])
    return wanted


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archive", type=Path, default=DEFAULT_ZIP, help="本地可信的空白工作台压缩包")
    ap.add_argument("--game", help="仅用于本次检查的游戏路径")
    ap.add_argument("--list", action="store_true", help="只列出可测试职业")
    ap.add_argument("--roles", nargs="+", help="职业中文名或 ID，默认全部")
    ap.add_argument("--jobs", type=int, choices=[1, 2, 3], default=2)
    args = ap.parse_args()
    started = time.monotonic()
    # Use one immutable snapshot even when a fresh starter build replaces the file mid-run.
    archive = args.archive.read_bytes()
    with starter(archive) as root, redirect_stdout(io.StringIO()):
        import dnf_paths
        import character_catalog
        check(Path(character_catalog.__file__).resolve().is_relative_to(root), "Wrong starter catalog")
        game = dnf_paths.resolve_game(args.game)
        skipped = []
        rows = select(character_catalog.list_characters(game, errors=skipped), args.roles)
        check(rows, "No testable roles")
    for problem in skipped:
        print(problem, file=sys.stderr)
    if args.list:
        print(json.dumps([dict(id=r["id"], name=r["name"], frames=r["frames"]) for r in rows], ensure_ascii=False))
        return 0
    # Each imported kit stores one immutable PATCH_ID and its own caches.
    # Always spawn a fresh process per role, cap native math threads as well.
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[key] = "1"
    count = min(len(rows), args.jobs)
    with multiprocessing.get_context("spawn").Pool(count, maxtasksperchild=1) as pool:
        results = pool.map(job, [(archive, str(game), row) for row in rows], chunksize=1)
    passed = sum(r["ok"] for r in results)
    print(json.dumps(dict(archive_sha256=hashlib.sha256(archive).hexdigest(),
                          total=len(rows), passed=passed, jobs=count, skipped=skipped, results=results,
                          seconds=round(time.monotonic() - started, 2)), ensure_ascii=False, indent=2))
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps(dict(error=str(exc)), ensure_ascii=False))
        raise SystemExit(2)
