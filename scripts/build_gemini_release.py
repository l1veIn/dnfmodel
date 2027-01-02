"""Build and verify the Gemini review candidate; never writes to the game.

Run --build-base only after every pose and the final stability stage are ready.
Then run without flags after extras and the four cut-in videos have completed.
Shared portraits are a separate v02 replacement for the entire existing addon.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import urllib.parse
import urllib.request
import zipfile

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
os.environ['PATCH_ID'] = 'gemini_fighter'
sys.path.insert(0, str(ROOT / 'scripts'))
from dnf_resources import ImgArchive, read_npk
from gunner_props_build import write_shared_npk
from survey_gunner_effects import reader

DESIGN = ROOT / 'design/gemini_fighter'
OUT = ROOT / 'output/gemini_fighter_v01'
SOURCES = OUT / 'release_sources'
BASE = SOURCES / 'character_base.NPK'
FINAL = OUT / 'A_Gemini_FFighter_v01.NPK'
SHARED_DIR = OUT / 'release_shared'
SHARED = SHARED_DIR / 'A_AI_InterfacePortraits_v02.NPK'
SHARED_BASE = ROOT / 'output/interface_portraits_v01/package_v01/A_AI_InterfacePortraits_v01.NPK'
SHARED_MANIFEST = SHARED_BASE.parent / 'manifest.json'
EXTRAS = ROOT / 'output/gemini_extras_v01/manifest.json'
CUTINS = ROOT / 'output/gemini_cutins_v01/manifest.json'
BUFF_PACKAGE = ROOT / 'output/gemini_buff_v01/package'
GAME = Path('C:/WeGameApps/地下城与勇士：创新世纪')
FIGHTER_SHARED = {
    'sprite/interface2/classchange/classchange_cha/classchange_cha.img': list(range(5, 9)),
    'sprite/interface2/classchange/experienceclassillust.img': list(range(5, 9)),
    'sprite/interface2/awakening2/awakening_cha/awakening2_cha.img': list(range(5, 9)),
    'sprite/interface2/powerwar_rvr/assault/character_cut/character_cut.img': [16, *range(17, 21), *range(22, 26), *range(27, 31)],
}


def snapshot_game():
    target = OUT / 'release_game_before.json'
    if target.exists():
        return jread(target)
    paths = sorted((GAME / 'ImagePacks2').glob('A_*.NPK'))
    paths += sorted((GAME / 'Video/Character/Cutscene_buf').glob('04_fighter_F_buf_*.bk2'))
    result = {str(path.resolve()): sha(path) for path in paths}
    save(target, result)
    return result


def verify_game_untouched():
    before = snapshot_game()
    current_names = {str(p.resolve()) for p in (GAME / 'ImagePacks2').glob('A_*.NPK')}
    old_names = {name for name in before if Path(name).suffix.upper() == '.NPK'}
    if current_names != old_names:
        raise ValueError('Installed patch filenames changed during candidate assembly')
    if any(not Path(name).is_file() or sha(name) != digest for name, digest in before.items()):
        raise ValueError('Protected game file changed during candidate assembly')
    return {'protected_files': len(before), 'all_sha256_unchanged': True}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def jread(path):
    return json.loads(Path(path).read_text('utf-8'))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def rel(path):
    return Path(path).resolve().relative_to(ROOT).as_posix()


def package_payloads(path):
    path = Path(path)
    rows = read_npk(path)
    if len({r['path'] for r in rows}) != len(rows):
        raise ValueError(f'Duplicate IMG paths: {path}')
    result, shared_payloads = {}, {}
    with path.open('rb') as stream:
        for row in rows:
            key = (row['offset'], row['length'])
            if key not in shared_payloads:
                stream.seek(row['offset'])
                shared_payloads[key] = stream.read(row['length'])
            result[row['path']] = shared_payloads[key]
    return rows, result


def check_payloads(path, expected):
    rows, actual = package_payloads(path)
    if actual != expected:
        raise ValueError(f'NPK roundtrip mismatch: {path}')
    return rows


def stable_inputs():
    cfg = jread(DESIGN / 'patch.json')
    expected = set(range(cfg['frames']))
    actual = {int(p.stem) for p in (OUT / 'native_frames').glob('*.png')}
    if actual != expected or cfg['frames'] != 136 or (cfg['class'], cfg['equipment']) != ('fighter', 'equipment'):
        raise ValueError('Complete 136 native frames required before packaging')
    stability = jread(OUT / 'stability/stability_report.json')
    if (not stability.get('applied')
            or stability.get('regions_sha256') != sha(OUT / 'stability/regions.json')):
        raise ValueError('Final native stability stage has not been applied')
    for index, digest in stability['after_sha256'].items():
        if sha(OUT / f'native_frames/{int(index):04d}.png') != digest:
            raise ValueError('Stable frames changed; rerun final stability stage')
    holds = jread(OUT / 'hold_stability/repair_report.json')
    if (not holds.get('applied') or holds['plan_sha256'] != sha(OUT / 'hold_stability/regions.json')
            or holds['official_audit_sha256'] != sha(OUT / 'hold_stability/official_action_audit.json')):
        raise ValueError('Final held-pose stability plan has not been applied')
    for index, digest in holds['after_sha256'].items():
        if sha(OUT / f'native_frames/{int(index):04d}.png') != digest:
            raise ValueError('Held-pose frames changed; rerun their stability stage')
    final = jread(OUT / 'hold_stability/final_native_validation.json')
    if (final.get('frame_count') != 136 or not final.get('all_nonempty')
            or final.get('canvas_edge_contacts') != 0 or not final.get('basic_sha_matches')
            or {int(i) for i in final['native_frames']} != expected):
        raise ValueError('Authoritative final 136-frame validation is incomplete')
    for index, record in final['native_frames'].items():
        if sha(OUT / f'native_frames/{int(index):04d}.png') != record['sha256']:
            raise ValueError('Native frame differs from the authoritative final validation')
    return cfg, stability


def build_base():
    from collections import Counter
    snapshot_game()
    cfg, _ = stable_inputs()
    os.environ['PATCH_ID'] = 'gemini_fighter'
    sys.path.insert(0, str(ROOT / '.claude/skills/dnf-character-patch/scripts'))
    from kit import release
    release.build()
    # Fighter skin uses only the 136-frame rig, but several costume packages
    # also contain 137/144/161/201-frame variants. The generic builder infers
    # alternate rigs only from skin counts, so explicitly leave these official.
    rows, payloads = package_payloads(FINAL)
    excluded = [row for row in rows if '/avatar/' in row['path'] and row['frame_count'] != cfg['frames']]
    if excluded:
        for row in excluded:
            payloads.pop(row['path'])
        FINAL.write_bytes(write_shared_npk(sorted(payloads.items())))
        rows = check_payloads(FINAL, payloads)
        report = jread(OUT / 'validation.json')
        report.update(sha256=sha(FINAL), bytes=FINAL.stat().st_size, entries=len(rows),
                      other_rig_paths_left_official={str(k): v for k, v in Counter(r['frame_count'] for r in excluded).items()},
                      other_rig_excluded_paths=[r['path'] for r in excluded])
        report['coverage']['costume'] -= len(excluded)
        save(OUT / 'validation.json', report)
        (OUT / (FINAL.name + '.sha256')).write_text(report['sha256'] + '  ' + FINAL.name + '\n', 'ascii')
    release.preview()
    SOURCES.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FINAL, BASE)
    shutil.copy2(OUT / 'validation.json', SOURCES / 'character_validation.json')
    save(SOURCES / 'character_inputs.json', {
        'base': rel(BASE), 'sha256': sha(BASE),
        'native_sha256': {str(i): sha(OUT / f'native_frames/{i:04d}.png') for i in range(136)},
        'stability_report_sha256': sha(OUT / 'stability/stability_report.json'),
        'design_source_sha256': {rel(path): sha(path) for path in sorted(DESIGN.glob('*.json'))},
    })
    return {'base': rel(BASE), 'bytes': BASE.stat().st_size, 'sha256': sha(BASE)}


def manifest_package(manifest):
    if manifest.get('missing_awakening_poses'):
        raise ValueError('Extras have unfinished awakening poses')
    if manifest.get('installed') or manifest.get('ingame_verified'):
        raise ValueError('Review assembly expects explicitly uninstalled inputs')
    value = manifest.get('package') or manifest.get('npk')
    if not value:
        raise ValueError('Overlay manifest lacks package path')
    path = Path(value)
    path = (path if path.is_absolute() else ROOT / path).resolve(strict=True)
    if not path.is_relative_to(ROOT / 'output'):
        raise ValueError('Overlay source must stay in workspace output')
    if manifest.get('sha256') != sha(path):
        raise ValueError('Overlay differs from its finished manifest')
    if 'partial' in path.name.lower() or manifest.get('status') == 'partial_in_production':
        raise ValueError('Partial production packages cannot be released')
    return path


def is_gemini_path(path):
    if path.startswith('sprite/character/fighter/effect/'):
        return not Path(path).name.lower().startswith('at')
    if path.startswith('sprite/interface/skillcutscene/'):
        return re.sub(r'^(\([^)]*\))+', '', Path(path).stem).startswith('fighter_')
    return (path == 'sprite/interface2/charactercreatever2/characterillust/fighterf.img'
            or path.startswith('sprite/interface2/adventurer2020/neo_fighterf_'))


def completed_scope(extras_manifest, cutin_manifest, extras, cutins):
    expected_awake = {
        'sprite/character/fighter/effect/chainawakeningskill/awakebody_striker_0000.img': 70,
        'sprite/character/fighter/effect/doublelightningdragon/awakebody_nenmaster_0000.img': 56,
        'sprite/character/fighter/effect/finaleofthequeen/awakebody_grappler_0000.img': 41,
        'sprite/character/fighter/effect/snakechaos/awakebody_streetfighter_0000.img': 37,
    }
    actual_awake = {r['path']: r['frames'] for r in extras_manifest['records'] if 'awakebody' in r['path']}
    if actual_awake != expected_awake:
        raise ValueError('All four 204-frame awakening body sequences are required')
    if sum('/skillcutscene/' in p for p in extras) != 9:
        raise ValueError('Exactly nine female-fighter awakening portraits are required')
    if sum('/effect/cutin/' in p for p in extras) != 4 or len(cutins) != 7:
        raise ValueError('Four second-awakening and seven neo-cut-in IMG targets required')
    if not cutin_manifest.get('all_7_img_readback_rgba_geometry_links_verified'):
        raise ValueError('Cut-in overlay readback has not completed')
    if not cutin_manifest.get('continuous_browser_playback_qa', {}).get('passed'):
        raise ValueError('Continuous cut-in playback must be checked before packaging')
    families = cutin_manifest.get('families', {})
    if set(families) != {'nenmaster', 'striker', 'streetfighter', 'grappler'}:
        raise ValueError('Four completed video families required')
    cost = sum(float(families[name]['cost_usd']) for name in families)
    if abs(cost - float(cutin_manifest['total_video_cost_usd'])) > .000001:
        raise ValueError('Video total differs from per-task receipts')
    encoding = jread(ROOT / 'output/gemini_buff_v01/preview/encoding_report.json')
    if not encoding.get('verified') or encoding.get('status') != 'encoded' or encoding.get('codec') != 'binkvideo':
        raise ValueError('A verified native Bink buff is required')
    return {'awakebody_frames': sum(actual_awake.values()), 'video_cost_usd': round(cost, 6)}


def meta(frame):
    if 'link' in frame:
        return {'link': frame['link']}
    return {k: frame.get(k) for k in ('x', 'y', 'canvas_width', 'canvas_height', 'cw', 'ch') if k in frame}


def verify_shared(old_rows, old, revised):
    details = []
    by_path = {r['path']: r for r in old_rows}
    if set(old) != set(revised):
        raise ValueError('Shared addon must retain every previous entry')
    for path in old:
        if path not in FIGHTER_SHARED:
            if old[path] != revised[path]:
                raise ValueError('An inherited addon payload was altered')
            continue
        a = reader(old[path], by_path[path]['version'])
        b = ImgArchive(revised[path])
        if a.count != b.count:
            raise ValueError('Shared IMG frame count changed')
        targets = set(FIGHTER_SHARED[path])
        same = 0
        for index in range(a.count):
            if index in targets:
                continue
            if meta(a.frames[index]) != meta(b.frames[index]):
                raise ValueError('Other class shared frame geometry/link changed')
            if not np.array_equal(np.asarray(a.image(index)), np.asarray(b.image(index))):
                raise ValueError('Other class shared frame pixels changed')
            fa, fb = a.frames[index], b.frames[index]
            if 'link' not in fa and all(k in fa and k in fb for k in ('data_offset', 'data_length')):
                blob_a = a.data[fa['data_offset']:fa['data_offset'] + fa['data_length']]
                blob_b = b.data[fb['data_offset']:fb['data_offset'] + fb['data_length']]
                if blob_a != blob_b:
                    raise ValueError('Other class compressed image block changed')
            same += 1
        details.append({'path': path, 'gemini_frames': sorted(targets),
                        'other_frames_pixels_geometry_preserved': same})
    return details


def build_shared(old_rows, old, revised, old_manifest):
    details = verify_shared(old_rows, old, revised)
    SHARED_DIR.mkdir(parents=True, exist_ok=True)
    SHARED.write_bytes(write_shared_npk(sorted(revised.items())))
    rows = check_payloads(SHARED, revised)
    counts = {r['path']: r['frame_count'] for r in rows}
    manifest = copy.deepcopy(old_manifest)
    manifest.update(id='ai_interface_portraits_v02', label='共享界面立绘 v02 · 新增 Gemini',
                    status='packaged_local_candidate', npk=rel(SHARED), sha256=sha(SHARED),
                    size=SHARED.stat().st_size, installed=False, ingame_verified=False,
                    user_aesthetic_approved=False, supersedes='ai_interface_portraits_v01',
                    base_npk=rel(SHARED_BASE), base_sha256=sha(SHARED_BASE),
                    gemini_preservation_checks=details)
    # v01 stays enabled for the three installed projects during review. The
    # full replacement bytes are inherited here, but only Gemini associates
    # with v02 until an actual installation updates the project associations.
    manifest['inherited_projects'] = copy.deepcopy(manifest['projects'])
    manifest['projects'] = {'gemini': FIGHTER_SHARED}
    for edit in manifest['edits']:
        path = edit['path']
        edit['payload_sha256'] = hashlib.sha256(revised[path]).hexdigest()
        edit['frame_count'] = counts[path]
        if path in FIGHTER_SHARED:
            edit['changed_frames'] = sorted(set(edit['changed_frames']) | set(FIGHTER_SHARED[path]))
            edit.setdefault('project_targets', {})['gemini'] = FIGHTER_SHARED[path]
            edit.setdefault('frame_labels', {}).update({str(k): 'Gemini · 女格斗家' for k in FIGHTER_SHARED[path]})
            edit['previous_pack_non_target_frames_preserved'] = True
    manifest['stage_manifest'] = rel(OUT / 'release_manifest.json')
    manifest.pop('stage_manifest_sha256', None)
    manifest['preview'] = rel(shared_preview(old_rows, old, revised))
    save(SHARED_DIR / 'manifest.json', manifest)
    return manifest


def shared_preview(old_rows, old, revised):
    """A compact original/new view of only the new Gemini shared-frame slots."""
    import html
    folder = SHARED_DIR / 'preview'
    folder.mkdir(parents=True, exist_ok=True)
    by_path = {row['path']: row for row in old_rows}
    cards = []
    for group, (path, indices) in enumerate(FIGHTER_SHARED.items()):
        before = reader(old[path], by_path[path]['version'])
        after = ImgArchive(revised[path])
        for index in indices:
            images = []
            for side, archive in [('official', before), ('gemini', after)]:
                f = archive.resolve(index)
                cw, ch = f.get('canvas_width', f.get('cw')), f.get('canvas_height', f.get('ch'))
                if not cw or not ch or cw * ch > 16_000_000:
                    raise ValueError('Invalid shared preview geometry')
                page = Image.new('RGBA', (cw, ch))
                page.alpha_composite(archive.image(index).convert('RGBA'), (f['x'], f['y']))
                page.thumbnail((420, 620), Image.Resampling.LANCZOS)
                filename = f'{group}_{index:03d}_{side}.webp'
                page.save(folder / filename, lossless=True, exact=True)
                images.append(f'<figure><figcaption>{side}</figcaption><img src="{filename}"></figure>')
            cards.append('<section><h2>' + html.escape(Path(path).stem) + f' · frame {index}</h2><div>' + ''.join(images) + '</div></section>')
    page = '''<!doctype html><meta charset="utf-8"><title>Gemini · 共享界面候选</title>
<style>body{background:#171d29;color:#e7e7f0;font:15px system-ui;margin:24px}h1{font-size:24px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(650px,1fr));gap:18px}section{background:#252d3e;border:1px solid #43506a;border-radius:12px;padding:16px}h2{font-size:16px}section div{display:flex;align-items:center;justify-content:space-around}figure{margin:0;text-align:center;max-width:49%}img{max-width:100%;max-height:620px;object-fit:contain}figcaption{padding:6px;color:#aebbd8}a{color:#c2a8ff}</style>
<h1>Gemini · 转职、二觉与PK共享立绘</h1><p>女格斗家对应帧的原版／候选对照。共享v02仍未安装；原三个角色的帧保留验证另见manifest。</p><p><a href="/#/p/gemini">返回工作台项目</a></p><main>''' + ''.join(cards) + '</main>'
    target = folder / 'index.html'
    target.write_text(page, 'utf-8')
    return target


def register_shared_candidate():
    path = ROOT / 'design/workbench_addons.json'
    registry = jread(path)
    desired = {'id': 'ai_interface_portraits_v02',
               'manifest': rel(SHARED_DIR / 'manifest.json'), 'enabled': True}
    matches = [r for r in registry['addons'] if r['id'] == desired['id']]
    if matches and matches != [desired]:
        raise ValueError('Existing shared v02 registration differs; inspect before editing')
    if not matches:
        registry['addons'].append(desired)
        save(path, registry)


def verify_body(path, native):
    rows, payloads = package_payloads(path)
    name = 'sprite/character/fighter/equipment/avatar/skin/ft_body0000.img'
    img = ImgArchive(payloads[name])
    if img.count != 136:
        raise ValueError('Main skeleton count changed')
    full_exact, visible_exact = [], []
    for index in range(136):
        f = img.resolve(index)
        world = Image.new('RGBA', (500, 500))
        world.paste(img.image(index), (f['x'], f['y']))
        actual = np.asarray(world)
        expected = np.asarray(Image.open(native / f'{index:04d}.png').convert('RGBA'))
        if not np.array_equal(actual[:, :, 3], expected[:, :, 3]):
            raise ValueError(f'Body alpha differs at {index}')
        visible = expected[:, :, 3] > 0
        if not np.array_equal(actual[visible], expected[visible]):
            raise ValueError(f'Visible body RGBA differs at {index}')
        visible_exact.append(index)
        if np.array_equal(actual, expected):
            full_exact.append(index)
    return {'frames': 136, 'alpha_and_visible_rgba_exact': len(visible_exact),
            'full_canvas_rgba_exact': len(full_exact), 'npk_body_sha256': hashlib.sha256(payloads[name]).hexdigest()}


def cutin_decode_budget(entries):
    records = []
    unique_payloads = {}
    for path, payload in entries.items():
        if '/effect/cutin/' not in path:
            continue
        img = ImgArchive(payload)
        real = [f for f in img.frames if 'link' not in f]
        amount = sum(int(f['width']) * int(f['height']) * 4 for f in real)
        group = 'second_awakening' if Path(path).stem.endswith('2nd') else 'neo_awakening_and_variants'
        digest = hashlib.sha256(payload).hexdigest()
        unique_payloads[digest] = amount
        records.append({'path': path, 'group': group, 'frames': img.count,
                        'nonlink_frames': len(real), 'rgba8_decoded_bytes_sum': amount})
    return {'method': 'Sum width*height*4 over non-link frames in each cut-in IMG; RGBA8 theoretical allocation only.',
            'actual_game_peak_memory': 'not measured; resources may stream, share, release or upload differently',
            'by_img': records,
            'by_group_bytes': {group: sum(r['rgba8_decoded_bytes_sum'] for r in records if r['group'] == group)
                               for group in ('second_awakening', 'neo_awakening_and_variants')},
            'all_path_bytes_sum': sum(r['rgba8_decoded_bytes_sum'] for r in records),
            'unique_payload_bytes_sum': sum(unique_payloads.values())}


def size_notes(manifest, archive):
    doc = ROOT / 'docs/gemini_fighter_v01.md'
    text = doc.read_text('utf-8').split('\n## 体积与理论解码量\n', 1)[0]
    mib = lambda value: f'{value / 1048576:.2f} MiB'
    budget = manifest['cutin_rgba8_theoretical_budget']
    text += '\n## 体积与理论解码量\n\n'
    text += f"人物完整 NPK：{manifest['bytes']:,} 字节（{mib(manifest['bytes'])}）；共享界面 v02：{manifest['shared_addon']['bytes']:,} 字节（{mib(manifest['shared_addon']['bytes'])}）。"
    if archive is not None:
        text += f'最终 ZIP：{archive.stat().st_size:,} 字节（{mib(archive.stat().st_size)}）。'
    else:
        text += '最终 ZIP 大小见工作区的 release_zip_validation.json。'
    text += '\n\n所有切入 IMG 中非 link 帧的 `Σ width × height × 4` 为：\n\n'
    text += '| 范围 | RGBA8 理论总量 |\n|---|---:|\n'
    for name, label in [('second_awakening', '四套二觉'), ('neo_awakening_and_variants', '三觉与柔道变体/补图')]:
        value = budget['by_group_bytes'][name]
        text += f'| {label} | {value:,} 字节（{mib(value)}） |\n'
    text += f"| 全路径合计 | {budget['all_path_bytes_sum']:,} 字节（{mib(budget['all_path_bytes_sum'])}） |\n"
    text += f"\n若只按独立 IMG payload 去重计数，合计 {budget['unique_payload_bytes_sum']:,} 字节（{mib(budget['unique_payload_bytes_sum'])}）。这些是逐帧图像全部以 RGBA8 同时展开的理论量，**不是实测游戏峰值内存**；游戏可能分批读取、共享、释放或上传资源。每张 IMG 的明细保存在 release_manifest.json。\n"
    doc.write_text(text, 'utf-8')


def write_notes(manifest):
    report = manifest['body_validation']
    production = manifest['character_production']
    doc_path = ROOT / 'docs/gemini_fighter_v01.md'
    doc = doc_path.read_text('utf-8')
    summary = (f"人物动作使用 136 帧主骨架，{production['base_sheets']} 张主动作表和 "
               f"{production['repair_sheets']} 张局部修复表，共 {production['pose_sheets']} 张；"
               f"{production['clips']} 个分段在审核台归为 {production['actions']} 组动作。")
    doc = re.sub(r'人物动作使用 136 帧主骨架，[^。]+。', summary, doc, count=1)
    doc_path.write_text(doc, 'utf-8')
    text = f'''女格斗家改 Gemini v01 · 工作台审核候选

人物：ImagePacks2/A_Gemini_FFighter_v01.NPK
共享界面：ImagePacks2/A_AI_InterfacePortraits_v02.NPK
buff：Video/Character/Cutscene_buf/ 下四个04_fighter_F_buf_*.bk2

当前未安装、未启动游戏、未实机验证。请先在工作台审核。
人物动作136帧，配套四转职觉醒切入、立绘、人物技能帧与紫色技能光效。
完整范围与独立限制见gemini_fighter_v01.md和release_manifest.json。

安装需另行执行：退出游戏后放入两份NPK；共享v02完整继承当前三个人物的界面立绘，需把旧A_AI_InterfacePortraits_v01.NPK移出，不能同时安装两版。buff覆盖前必须保留官方四文件备份，本包没有自动覆盖脚本。
回退：退出游戏后移走A_Gemini_FFighter_v01.NPK；移走共享v02并恢复现有共享v01；buff恢复安装前备份。其他三个人物NPK无需更改。

原版其他骨架保持官方。未替换武器。少量技能发光层可能与男格斗共用，不能据文件名保证性别独占。
四段三觉视频真实回执共$6.24；图像使用内置工具，无65535图像调用。
参考图为用户提供的民间二创，原作者和授权未核实。Google/Gemini元素仅个人自用，不发布、不商用。

人物NPK SHA256: {manifest['sha256']}
共享NPK SHA256: {manifest['shared_addon']['sha256']}
人物回读: {report['alpha_and_visible_rgba_exact']}/136帧alpha与可见RGBA完全一致。
'''
    (OUT / '安装说明.txt').write_text(text, 'utf-8')


def zip_release(manifest):
    target = OUT.parent / 'gemini_fighter_v01.zip'
    files = [(FINAL, 'ImagePacks2/' + FINAL.name), (SHARED, 'ImagePacks2/' + SHARED.name),
             (OUT / '安装说明.txt', '安装说明.txt'),
             (SOURCES / 'packaged_guide.md', 'gemini_fighter_v01.md'),
             (SOURCES / 'packaged_release_manifest.json', 'release_manifest.json'),
             (SHARED_DIR / 'manifest.json', 'shared_portraits_manifest.json'),
             (EXTRAS, 'validation/extras_manifest.json'), (CUTINS, 'validation/cutins_manifest.json'),
             (ROOT / 'output/gemini_buff_v01/preview/encoding_report.json', 'validation/buff_encoding_report.json'),
             (ROOT / 'output/gemini_buff_v01/preview/preview_native.mp4', 'preview/buff_native.mp4')]
    files += [(p, p.relative_to(BUFF_PACKAGE).as_posix()) for p in BUFF_PACKAGE.rglob('*') if p.is_file()]
    files += [(p, 'preview/shared/' + p.relative_to(SHARED_DIR / 'preview').as_posix())
              for p in (SHARED_DIR / 'preview').rglob('*') if p.is_file()]
    for name in ('preview/hero_compare.gif', 'stability/stability_report.json', 'stability/regions.json',
                 'hold_stability/official_action_audit.json', 'hold_stability/regions.json'):
        p = OUT / name
        if p.is_file():
            files.append((p, name))
    files.append((OUT / 'hold_stability/repair_report.json', 'hold_stability/repair_report.json'))
    files.append((OUT / 'hold_stability/final_native_validation.json', 'hold_stability/final_native_validation.json'))
    with zipfile.ZipFile(target, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for source, name in files:
            archive.write(source, name)
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None:
            raise ValueError('Release ZIP CRC validation failed')
        members = archive.namelist()
        if len(set(members)) != len(members):
            raise ValueError('Duplicate release ZIP member')
        for source, name in files:
            if hashlib.sha256(archive.read(name)).hexdigest() != sha(source):
                raise ValueError('ZIP member SHA differs from its source')
    save(OUT / 'release_zip_validation.json', {'file': rel(target), 'sha256': sha(target),
         'bytes': target.stat().st_size, 'all_member_sha_exact': True,
         'members': [{'name': name, 'source': rel(source), 'sha256': sha(source)} for source, name in files]})
    return target


def assemble():
    cfg, stability = stable_inputs()
    inputs = jread(SOURCES / 'character_inputs.json')
    if inputs['sha256'] != sha(BASE):
        raise ValueError('Character base changed since its signed build')
    for index, digest in inputs['native_sha256'].items():
        if sha(OUT / f'native_frames/{int(index):04d}.png') != digest:
            raise ValueError('Native frames changed after the character base build')
    em, cm = jread(EXTRAS), jread(CUTINS)
    ep, cp = manifest_package(em), manifest_package(cm)
    _, merged = package_payloads(BASE)
    base_validation = jread(SOURCES / 'character_validation.json')
    excluded_other_rig_paths = set(base_validation.get('other_rig_excluded_paths', []))
    old_rows, old = package_payloads(SHARED_BASE)
    _, extra = package_payloads(ep)
    _, cutin = package_payloads(cp)
    scope = completed_scope(em, cm, extra, cutin)
    if not set(old) <= set(extra):
        raise ValueError('Extras must include the full previous shared addon')
    shared = {name: extra.pop(name) for name in old}
    shared_manifest = build_shared(old_rows, old, shared, jread(SHARED_MANIFEST))
    exact_extras = {record['path']: record for record in em['records'] if record['path'] not in old}
    exact_cutins = {record['path']: record for record in cm['entries']}
    if set(extra) != set(exact_extras) or set(cutin) != set(exact_cutins):
        raise ValueError('Overlay NPK paths differ from their explicit finished manifests')
    for name, payload in extra.items():
        if hashlib.sha256(payload).hexdigest() != exact_extras[name]['payload_sha256']:
            raise ValueError('Extra IMG differs from its scoped manifest payload')
    for name, payload in cutin.items():
        if hashlib.sha256(payload).hexdigest() != exact_cutins[name]['sha256']:
            raise ValueError('Cut-in IMG differs from its scoped manifest payload')
    for label, entries in [('extras', extra), ('cutins', cutin)]:
        for name, payload in entries.items():
            if not is_gemini_path(name):
                raise ValueError(f'Unrelated {label} path: {name}')
            if name in merged:
                raise ValueError(f'Overlay source path collision: {name}')
            merged[name] = payload
    if excluded_other_rig_paths.intersection(merged):
        raise ValueError('An excluded alternate-rig avatar path returned in the merged package')
    temporary = OUT / 'release_candidate.NPK'
    temporary.write_bytes(write_shared_npk(sorted(merged.items())))
    rows = check_payloads(temporary, merged)
    body_check = verify_body(temporary, OUT / 'native_frames')
    temporary.replace(FINAL)
    from collections import Counter
    sys.path.insert(0, str(ROOT / 'scripts/workbench'))
    import categories
    classification = dict(Counter(categories.classify(r['path']) for r in rows))
    sheets = jread(DESIGN / 'pose_sheets.json')
    clips = jread(DESIGN / 'clips.json')['clips']
    production = {'pose_sheets': len(sheets), 'base_sheets': sum('replace' not in s for s in sheets.values()),
                  'repair_sheets': sum('replace' in s for s in sheets.values()), 'clips': len(clips),
                  'actions': len({c.get('action', c['name']) for c in clips})}
    manifest = {
        'schema': 1, 'title': '女格斗家改 Gemini v01', 'status': 'offline_candidate_ready_for_review',
        'created_at': datetime.now().astimezone().isoformat(), 'npk': rel(FINAL), 'package': rel(FINAL),
        'sha256': sha(FINAL), 'bytes': FINAL.stat().st_size, 'entries': len(rows),
        'categories': classification, 'duplicate_paths': 0, 'npk_payload_readback_exact': True,
        'character_production': production,
        'cutin_rgba8_theoretical_budget': cutin_decode_budget(merged),
        'body_validation': body_check, 'other_rig_paths_left_official': base_validation['other_rig_paths_left_official'],
        'other_rig_excluded_paths': sorted(excluded_other_rig_paths),
        'other_rig_excluded_paths_absent_verified': len(excluded_other_rig_paths),
        'stability_report': rel(OUT / 'stability/stability_report.json'),
        'stability_report_sha256': sha(OUT / 'stability/stability_report.json'),
        'held_pose_report': rel(OUT / 'hold_stability/repair_report.json'),
        'held_pose_report_sha256': sha(OUT / 'hold_stability/repair_report.json'),
        'final_native_validation': rel(OUT / 'hold_stability/final_native_validation.json'),
        'final_native_validation_sha256': sha(OUT / 'hold_stability/final_native_validation.json'),
        'design_source_sha256': inputs.get('design_source_sha256', {}),
        'overlay_sources': {
            'character': {'package': rel(BASE), 'sha256': sha(BASE)},
            'extras': {'package': rel(ep), 'manifest': rel(EXTRAS), 'sha256': sha(ep)},
            'cutins': {'package': rel(cp), 'manifest': rel(CUTINS), 'sha256': sha(cp)},
        },
        'shared_addon': {'package': rel(SHARED), 'manifest': rel(SHARED_DIR / 'manifest.json'),
                         'sha256': sha(SHARED), 'bytes': SHARED.stat().st_size,
                         'replaces': SHARED_BASE.name, 'other_previous_entries_byte_preserved': len(old) - 4},
        'buff': {'package_manifest': rel(BUFF_PACKAGE / 'package_manifest.json'), 'targets': 4, 'installed': False},
        'completed_scope': scope,
        'cost_usd': {'video_receipts': scope['video_cost_usd'], '65535_images': 0, 'builtin_image_billing': 'not counted as external 65535 spending'},
        'installed': False, 'ingame_verified': False, 'user_aesthetic_approved': False,
        'limitations': ['武器保持官方，独立武器遮挡需用户实机确认。', '少量技能发光层可能男女共享。',
                        '三觉在固定官方帧数/坐标与画布内采样，实际ANI播放速度须实机确认。'],
        'game_preservation': verify_game_untouched(),
    }
    save(OUT / 'release_manifest.json', manifest)
    final_validation = copy.deepcopy(base_validation)
    final_validation.update(package=str(FINAL), sha256=manifest['sha256'], bytes=manifest['bytes'],
                            entries=manifest['entries'], categories=classification,
                            body_validation=body_check, merged_overlay_payloads_exact=True,
                            other_rig_excluded_paths_absent_verified=len(excluded_other_rig_paths))
    save(OUT / 'validation.json', final_validation)
    (OUT / (FINAL.name + '.sha256')).write_text(manifest['sha256'] + '  ' + FINAL.name + '\n', 'ascii')
    write_notes(manifest)
    register_shared_candidate()
    size_notes(manifest, None)
    shutil.copy2(ROOT / 'docs/gemini_fighter_v01.md', SOURCES / 'packaged_guide.md')
    shutil.copy2(OUT / 'release_manifest.json', SOURCES / 'packaged_release_manifest.json')
    zip_path = zip_release(manifest)
    # A ZIP cannot contain its own exact size without a circular dependency.
    # Its immutable staged guide is verified above; the workbench guide adds
    # the final ZIP size after packing, with no change to signed archive bytes.
    size_notes(manifest, zip_path)
    manifest['zip'] = jread(OUT / 'release_zip_validation.json')
    manifest['packaged_manifest_sha256'] = sha(SOURCES / 'packaged_release_manifest.json')
    manifest['packaged_guide_sha256'] = sha(SOURCES / 'packaged_guide.md')
    manifest['postpack_note'] = 'ZIP embeds immutable pre-pack guide/manifest; workspace copies additionally report final archive size and SHA.'
    save(OUT / 'release_manifest.json', manifest)
    return {k: manifest[k] for k in ('npk', 'sha256', 'bytes', 'entries', 'categories')} | {'zip': rel(zip_path)}


def http_check():
    root = 'http://127.0.0.1:8800'
    checks = []
    for route in ('/', '/review', '/api/projects/gemini', '/api/projects/gemini/buff',
                  '/api/projects/gemini/buff/portrait', '/api/p/gemini_fighter/state?refresh=1'):
        with urllib.request.urlopen(root + route, timeout=180) as response:
            body = response.read()
            content_type = response.headers.get('Content-Type', '')
            checks.append({'route': route, 'status': response.status, 'bytes': len(body)})
            if 'application/json' in content_type:
                data = json.loads(body)
                if route.endswith('/state?refresh=1'):
                    checks[-1]['assets'] = {a['id']: len(a['units']) for a in data['assets']}
                    expected_assets = {'character', 'cutin', 'buffart', 'portrait', 'awake', 'effect'}
                    if not expected_assets <= set(checks[-1]['assets']):
                        raise ValueError('Complete candidate categories missing from refreshed review worker')
                elif route == '/api/projects/gemini':
                    names = [v['name'] for v in data['versions']]
                    if names != [FINAL.name]:
                        raise ValueError('Workbench must list only the complete Gemini v01 candidate')
                    checks[-1]['versions'] = names
                    checks[-1]['addons'] = [a['id'] for a in data.get('addons', [])]
                    if checks[-1]['addons'] != ['ai_interface_portraits_v02']:
                        raise ValueError('Gemini shared v02 candidate is missing or overlaps another addon')
                elif route.endswith('/buff'):
                    checks[-1]['buff_status'] = data['assets'][0]['status']
                    if data['assets'][0]['warnings']:
                        raise ValueError('Buff workbench warnings present')
    save(OUT / 'release_http_validation.json', {'checks': checks, 'game_writes': False})
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-base', action='store_true')
    parser.add_argument('--http-check', action='store_true')
    args = parser.parse_args()
    result = build_base() if args.build_base else http_check() if args.http_check else assemble()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
