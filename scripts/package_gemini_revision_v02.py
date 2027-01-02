"""Package a manifest-selected Gemini v02 repair over the complete v01 NPK.

Only the 39 main-rig avatar/skin IMG aliases change. Every other IMG payload,
path and entry order is inherited byte-for-byte. No legacy final/stability warp
is called, no config/review verdict is written, and no game file is touched.

The explicit repair report contract is schema1, status partial_ready_for_review
or ready_for_review, packaging_allowed:true, selected_changed_frames:[tool IDs],
and native_sha256:{"0":PNG SHA,...,"135":PNG SHA}. A copied baseline is refused.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from dnf_resources import ImgArchive, read_npk, write_v2
from package_action_repairs import write_shared_npk

DESIGN = ROOT / 'design/gemini_fighter'
OUT = ROOT / 'output/gemini_fighter_v02'
BASE = ROOT / 'output/gemini_fighter_v01/A_Gemini_FFighter_v01.NPK'
BASE_SHA = '1c644788c88ac91d310b36c9cb0114cd726c7ae9b914f99df26c15f9b806b6de'
TARGET = OUT / 'A_Gemini_FFighter_v02.NPK'
ZIP = ROOT / 'output/gemini_fighter_v02_revision.zip'
SCOPE = DESIGN / 'revision_v02/issue_scope.json'
BASELINE = OUT / 'revision_baseline.json'
SKIN = 'sprite/character/fighter/equipment/avatar/skin/'
COUNT = 136
ALLOWED_STATUS = {'partial_ready_for_review', 'ready_for_review'}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def jread(path):
    return json.loads(Path(path).read_text('utf-8-sig'))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def rel(path):
    return Path(path).resolve().relative_to(ROOT).as_posix()


def stamp():
    return datetime.now().astimezone().isoformat()


def workspace_path(path):
    path = Path(path)
    path = (path if path.is_absolute() else ROOT / path).resolve(strict=True)
    if not path.is_relative_to(ROOT):
        raise ValueError('Repair report must stay within the workspace')
    return path


def full_rgba_box(image):
    # Preserve even invisible RGB, which the already-reviewed v01 native PNGs
    # contain around their alpha edges. This is a lossless storage crop only.
    red, green, blue, alpha = image.split()
    return ImageChops.lighter(ImageChops.lighter(red, green), ImageChops.lighter(blue, alpha)).getbbox()


def native_records():
    folder = OUT / 'native_frames'
    names = {p.name for p in folder.glob('*.png')}
    if names != {f'{i:04d}.png' for i in range(COUNT)}:
        raise ValueError('Exactly all136 native PNGs are required')
    records = {}
    for i in range(COUNT):
        path = folder / f'{i:04d}.png'
        with Image.open(path) as source:
            image = source.convert('RGBA')
            if image.size != (500, 500) or image.getchannel('A').getbbox() is None:
                raise ValueError(f'Native frame{i} is empty or not500x500')
            a = image.getchannel('A').getbbox()
            if a[0] == 0 or a[1] == 0 or a[2] == 500 or a[3] == 500:
                raise ValueError(f'Native frame{i} touches the world canvas edge')
            records[str(i)] = {'sha256': sha(path), 'mtime_ns': path.stat().st_mtime_ns,
                               'alpha_bbox': list(a), 'storage_bbox': list(full_rgba_box(image))}
    return records


def baseline_records():
    baseline = jread(BASELINE)
    if baseline.get('source_version') != 1 or baseline.get('target_version') != 2:
        raise ValueError('Unexpected Gemini baseline')
    records = {}
    for entry in baseline['copies']:
        source = Path(entry['source'])
        if source.parent.as_posix().endswith('gemini_fighter_v01/native_frames'):
            records[str(int(source.stem))] = entry
    if set(records) != {str(i) for i in range(COUNT)}:
        raise ValueError('Baseline must cover all136 original native frames')
    return baseline, records


def inspect_base():
    if sha(BASE) != BASE_SHA:
        raise ValueError('Complete v01 source NPK changed')
    rows = read_npk(BASE)
    if len(rows) != 17675 or len({r['path'] for r in rows}) != len(rows):
        raise ValueError('Unexpected v01 paths')
    targets = [r for r in rows if r['path'].startswith(SKIN) and r['frame_count'] == COUNT]
    if len(targets) != 39 or any(r['path'].startswith(SKIN) and r['frame_count'] != COUNT for r in rows):
        raise ValueError('Unexpected main-rig skin coverage')
    baseline, original = baseline_records()
    scope = jread(SCOPE)
    protected = sorted(set(scope['approved_frames']) | set(scope['context_only_frames']))
    for i in protected:
        path = OUT / f'native_frames/{i:04d}.png'
        old = original[str(i)]
        if sha(path) != old['source_sha256'] or path.stat().st_mtime_ns != old['source_mtime_ns']:
            raise ValueError(f'Approved/context frame{i} changed bytes or mtime')
    for entry in baseline['inherited_unchanged']:
        if sha(ROOT / entry['path']) != entry['sha256']:
            raise ValueError(f'Inherited source changed: {entry["path"]}')
    return {'base_sha256': BASE_SHA, 'base_entries': len(rows), 'skin_paths_to_replace': len(targets),
            'approved_frames_protected': len(scope['approved_frames']),
            'context_frames_protected': len(scope['context_only_frames']),
            'inherited_source_files_unchanged': len(baseline['inherited_unchanged']),
            'baseline_is_not_a_repair': True}, rows, baseline, original, scope


def preflight(report_path):
    report_path = workspace_path(report_path)
    report = jread(report_path)
    if report.get('schema') != 1 or report.get('status') not in ALLOWED_STATUS or report.get('packaging_allowed') is not True:
        raise ValueError('Repair report must explicitly allow packaging with a ready or partial-ready status')
    selected = report.get('selected_changed_frames')
    if (not isinstance(selected, list) or not selected or any(type(i) is not int or i not in range(COUNT) for i in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError('Provide distinct selected_changed_frames; a copied baseline cannot be packaged')
    base_check, rows, baseline, original, scope = inspect_base()
    selected = sorted(selected)
    if not set(selected) <= set(scope['explicit_minimum_repair_frames']):
        raise ValueError('Selected changes extend outside the explicit repair scope')
    records = native_records()
    stated = report.get('native_sha256', {})
    if set(stated) != set(records) or any(stated[i] != record['sha256'] for i, record in records.items()):
        raise ValueError('Repair report native_sha256 must exactly describe the current all136 PNGs')
    actual = sorted(int(i) for i, record in records.items() if record['sha256'] != original[i]['source_sha256'])
    if actual != selected:
        raise ValueError(f'Actual changed PNGs{actual} differ from selected frames{selected}')
    for i in range(COUNT):
        if i not in selected:
            if records[str(i)]['mtime_ns'] != original[str(i)]['source_mtime_ns']:
                raise ValueError(f'Unselected frame{i} mtime changed')
        else:
            old = Image.open(ROOT / original[str(i)]['source']).convert('RGBA').convert('RGBa')
            new = Image.open(OUT / f'native_frames/{i:04d}.png').convert('RGBA').convert('RGBa')
            if new.tobytes() == old.tobytes():
                raise ValueError(f'Selected frame{i} only changes encoding/hidden RGB, not visible art')
    known = {i['issue'] for i in scope['open_issues']}
    completed = report.get('completed_issues', [])
    if not isinstance(completed, list) or not set(completed) <= known:
        raise ValueError('Unknown completed issue IDs')
    remaining = sorted(known - set(completed))
    if 'remaining_issues' in report and sorted(report['remaining_issues']) != remaining:
        raise ValueError('Remaining issue list conflicts with completed issues')
    if report['status'] == 'ready_for_review' and remaining:
        raise ValueError('Use partial_ready_for_review while any original review issues remain')
    result = {'status': report['status'], 'packaging_allowed': True, 'selected_changed_frames': selected,
              'completed_issues': sorted(completed), 'remaining_issues': remaining,
              'repair_report': rel(report_path), 'repair_report_sha256': sha(report_path),
              'issue_scope_sha256': sha(SCOPE), 'baseline_sha256': sha(BASELINE),
              'native_records': records, **base_check}
    return result, rows, baseline, records


def body_img(records):
    images, metadata, seen, encoded = [], [], {}, []
    for i in range(COUNT):
        image = Image.open(OUT / f'native_frames/{i:04d}.png').convert('RGBA')
        box = tuple(records[str(i)]['storage_bbox'])
        cropped = image.crop(box)
        key = (box, hashlib.sha256(cropped.tobytes()).hexdigest())
        images.append(cropped)
        if key in seen:
            frame = {'link': seen[key]}
        else:
            seen[key] = i
            frame = {'x': box[0], 'y': box[1], 'canvas_width': 500, 'canvas_height': 500}
        metadata.append(frame)
        encoded.append({'frame': i, 'storage_bbox': list(box), 'metadata': frame})
    payload = write_v2(images, metadata, preserve_links=True)
    check = ImgArchive(payload)
    if check.count != COUNT:
        raise ValueError('Encoded body has the wrong frame count')
    for i in range(COUNT):
        meta = check.resolve(i)
        box = records[str(i)]['storage_bbox']
        if (meta['x'], meta['y'], meta['width'], meta['height'], meta['canvas_width'], meta['canvas_height']) != (
                box[0], box[1], box[2]-box[0], box[3]-box[1], 500, 500):
            raise ValueError(f'Body geometry changed at frame{i}')
        world = Image.new('RGBA', (500, 500))
        world.paste(check.image(i), (meta['x'], meta['y']))
        expected = Image.open(OUT / f'native_frames/{i:04d}.png').convert('RGBA')
        if world.tobytes() != expected.tobytes():
            raise ValueError(f'All-channel RGBA body roundtrip failed at frame{i}')
    return payload, encoded, len(seen)


def verify_package(path, base_rows, body, records):
    original = BASE.read_bytes()
    actual = path.read_bytes()
    rows = read_npk(path)
    if [r['path'] for r in rows] != [r['path'] for r in base_rows]:
        raise ValueError('NPK entry paths or order changed')
    preserved, skins = 0, 0
    for old, row in zip(base_rows, rows, strict=True):
        payload = actual[row['offset']:row['offset']+row['length']]
        if row['path'].startswith(SKIN) and old['frame_count'] == COUNT:
            if payload != body or row['frame_count'] != COUNT:
                raise ValueError(f'Main-rig skin is not the verified body: {row["path"]}')
            skins += 1
        else:
            if payload != original[old['offset']:old['offset']+old['length']]:
                raise ValueError(f'Inherited non-skin payload changed: {row["path"]}')
            preserved += 1
    if skins != 39 or preserved != 17636:
        raise ValueError('Unexpected inherited payload counts')
    # Decode the payload recovered from the NPK, not merely the pre-write body.
    first = next(row for row in rows if row['path'].startswith(SKIN))
    readback = ImgArchive(actual[first['offset']:first['offset']+first['length']])
    for i in range(COUNT):
        meta = readback.resolve(i)
        world = Image.new('RGBA', (500, 500))
        world.paste(readback.image(i), (meta['x'], meta['y']))
        if world.tobytes() != Image.open(OUT / f'native_frames/{i:04d}.png').convert('RGBA').tobytes():
            raise ValueError(f'NPK readback differs from native RGBA at frame{i}')
    if native_records() != records:
        raise ValueError('Native files changed during packaging')
    return {'entries': len(rows), 'skin_paths_replaced': skins, 'other_payloads_byte_identical': preserved,
            'all_paths_and_order_preserved': True, 'all136_rgba_and_geometry_exact': True,
            'transparent_hidden_rgb_also_preserved': True}


def instructions(status, selected, completed, remaining, inherited):
    label = '部分修复审核候选' if status == 'partial_ready_for_review' else '修复审核候选'
    sources = '\n'.join(f"- {entry['path']}\n  SHA256: {entry['sha256']}" for entry in inherited)
    return f'''Gemini 女格斗家 v02 · {label}

只修人物动作，当前替换{len(selected)}个原生帧：{selected}（工具编号，从0开始）。
已完成的问题：{completed}；仍待修的问题：{remaining}。
这里的“完成”来自制作修复报告，不代表用户复核或实机通过。

主包 A_Gemini_FFighter_v02.NPK 继承v01的全部切入图、觉醒人物、技能特效和透明时装层；仅39个136帧skin别名替换为当前新人物帧。
已有27个用户通过帧及14个上下文帧保留原PNG和mtime。原v01产物未覆盖，安全回退仍可用。

这是本地审核候选，未安装、未启动游戏、未实机验证。安装时应退出游戏，v01与v02主包不能同时放在ImagePacks2；选择一个版本。卸载时退出游戏并移走A_Gemini_FFighter_v02.NPK；回退使用保存的v01主包。

本ZIP仅含主NPK、SHA与本次修复/验证报告、说明；不重复携带大型共享界面立绘包和buff视频。共享立绘和buff仍沿用v01配套候选，文件与原SHA不变；本脚本不会安装或生成它们。
继承来源：
{sources}

用户提供的Gemini民间二创参考，原作者与授权未核实。Google/Gemini标识仅个人自用，不发布、不商用。
'''


def build(report_path):
    if TARGET.exists() or ZIP.exists():
        raise ValueError('Refuse to overwrite an existing local candidate; retain it or use a new release version')
    ready, rows, baseline, records = preflight(report_path)
    body, encoding, unique = body_img(records)
    original = BASE.read_bytes()
    entries = [(row['path'], body if row['path'].startswith(SKIN) and row['frame_count'] == COUNT else
                original[row['offset']:row['offset']+row['length']]) for row in rows]
    temporary = TARGET.with_suffix('.NPK.building')
    if temporary.exists():
        raise ValueError('A prior temporary candidate exists; inspect it before retrying')
    temporary.write_bytes(write_shared_npk(entries))
    validation = verify_package(temporary, rows, body, records)
    # Repeat immutable source/protection checks after the expensive build.
    after, _, _, _ = preflight(report_path)
    if ready != after:
        raise ValueError('Repair inputs changed while building')
    temporary.replace(TARGET)
    report = {**ready, **validation, 'schema': 1, 'created_at': stamp(), 'package': rel(TARGET),
              'sha256': sha(TARGET), 'bytes': TARGET.stat().st_size, 'version': 2,
              'unique_encoded_character_frames': unique, 'body_payload_sha256': hashlib.sha256(body).hexdigest(),
              'installed': False, 'ingame_verified': False, 'user_aesthetic_approved': False,
              'baseline_repaired_entirely': ready['status'] == 'ready_for_review',
              'inherited_unchanged': baseline['inherited_unchanged'],
              'native_sha256': {i: r['sha256'] for i, r in records.items()},
              'builder_sha256': sha(Path(__file__)), 'no_legacy_stability_or_warp_pipeline': True}
    save(OUT / 'revision_package_manifest.json', report)
    save(OUT / 'character_frame_encoding_v02.json', {'frames': encoding, 'body_sha256': report['body_payload_sha256']})
    digest = OUT / (TARGET.name + '.sha256')
    digest.write_text(report['sha256'] + '  ' + TARGET.name + '\n', 'ascii')
    readme = OUT / '修复候选说明.txt'
    readme.write_text(instructions(ready['status'], ready['selected_changed_frames'], ready['completed_issues'],
                                  ready['remaining_issues'], baseline['inherited_unchanged']), 'utf-8')
    copied_report = OUT / 'packaged_repair_report.json'
    shutil.copy2(workspace_path(report_path), copied_report)
    temporary_zip = ZIP.with_suffix('.zip.building')
    if temporary_zip.exists():
        raise ValueError('A prior temporary ZIP exists; inspect before retrying')
    files = [TARGET, digest, readme, OUT / 'revision_package_manifest.json', copied_report,
             OUT / 'character_frame_encoding_v02.json', SCOPE]
    with zipfile.ZipFile(temporary_zip, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in files:
            archive.write(path, path.name)
    with zipfile.ZipFile(temporary_zip) as archive:
        if archive.testzip() is not None or set(archive.namelist()) != {p.name for p in files}:
            raise ValueError('ZIP integrity or file list verification failed')
        for path in files:
            if hashlib.sha256(archive.read(path.name)).hexdigest() != sha(path):
                raise ValueError(f'ZIP payload differs: {path.name}')
    temporary_zip.replace(ZIP)
    save(OUT / 'revision_zip_validation.json', {'zip': rel(ZIP), 'sha256': sha(ZIP), 'bytes': ZIP.stat().st_size,
                                              'files': [p.name for p in files], 'all_sha256_verified': True,
                                              'large_shared_buff_not_duplicated': True})
    print(json.dumps({key: report[key] for key in ('status', 'package', 'sha256', 'bytes', 'selected_changed_frames',
                                                   'remaining_issues', 'skin_paths_replaced', 'other_payloads_byte_identical')}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('inspect-base', 'preflight', 'build', 'verify'))
    parser.add_argument('--repair-report', type=Path)
    args = parser.parse_args()
    if args.action == 'inspect-base':
        print(json.dumps(inspect_base()[0], ensure_ascii=False))
        return
    if not args.repair_report:
        parser.error('--repair-report is required for this action')
    if args.action == 'preflight':
        report = preflight(args.repair_report)[0]
        print(json.dumps({k: v for k, v in report.items() if k != 'native_records'}, ensure_ascii=False))
    elif args.action == 'build':
        build(args.repair_report)
    else:
        ready, rows, _, records = preflight(args.repair_report)
        body, _, _ = body_img(records)
        report = verify_package(TARGET, rows, body, records)
        published = jread(OUT / 'revision_package_manifest.json')
        if sha(TARGET) != published['sha256'] or ready['repair_report_sha256'] != published['repair_report_sha256']:
            raise ValueError('Published candidate no longer matches its manifest')
        print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
