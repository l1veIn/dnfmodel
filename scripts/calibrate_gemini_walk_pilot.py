"""Merge independent anatomy measurements and add one globally calibrated walk.

Only one uniform full-body similarity is shared by all eight frames. Its inputs
are the mean face and representative sole heights, never costume alpha area or
hands. Uncalibrated C_walk, original/v01, and all source files are preserved.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import statistics
import sys

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import render_gemini_pilot as renderer

OUT = ROOT / 'output/gemini_neutral_pilot'
FRAMES = list(range(9, 17))


def read(path):
    return json.loads(path.read_text('utf-8'))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def landmarks(entry):
    points = []
    for i, hand in enumerate(entry.get('hands', [])):
        for name, field, kind, label in [(f'hand{i}', 'fist_or_palm_center', 'hand', f'拳心{i+1}'),
                                         (f'wrist{i}', 'wrist_center', 'wrist', f'腕点{i+1}')]:
            if hand.get(field) is not None:
                points.append({'id': name, 'name': label, 'kind': kind, 'point': hand[field]})
    for key, kind, label in [('face_center', 'face', '脸心'), ('main_sole_point', 'sole', '主要脚底')]:
        if entry.get(key) is not None:
            points.append({'id': key, 'kind': kind, 'name': label, 'point': entry[key]})
    return points


def metrics(entry, source, *, calibrated=False):
    errors = []
    for i, hand in enumerate(entry.get('hands', [])):
        point = hand.get('fist_or_palm_center')
        target = source['hands'][i].get('fist_or_palm_center') if i < len(source['hands']) else None
        errors.append(float(np.linalg.norm(np.array(point) - target)) if point and target else None)
    span = entry['main_sole_y'] - entry['face_center'][1]
    source_span = source['main_sole_y'] - source['face_center'][1]
    return {
        'body_height_px': None, 'body_height_ratio': None,
        'left_hand_error_px': round(errors[0], 3) if errors and errors[0] is not None else None,
        'right_hand_error_px': round(errors[1], 3) if len(errors) > 1 and errors[1] is not None else None,
        'face_delta_y_px': round(entry['face_center'][1] - source['face_center'][1], 3),
        'sole_delta_y_px': round(entry['main_sole_y'] - source['main_sole_y'], 3),
        'face_to_sole_span_px': round(span, 3),
        'face_to_sole_span_ratio': round(span / source_span, 4),
        'hand_errors_px': errors,
        'note': ('整组同一个全身等比缩放+平移；脸/脚为标定输入，双手为未参与拟合的验证点。点由变换前人工实测坐标推导，含栅格化误差，尚未判通过。' if calibrated else
                 '原坐标人工实测；每个点约±2px，源/新图相对每轴最坏约±4px。跨度是脸心至主要脚底的纵向距离，不能当人体总高。') +
                (' 手点不清晰的项保留待测。' if any(v is None for v in errors) else ''),
    }


def main():
    manual_path = OUT / 'manual_measurements.json'
    manifest_path = OUT / 'review/manifest.json'
    manual, manifest = read(manual_path), read(manifest_path)
    original_manifest_sha = sha(manifest_path)
    source = {(r['set'], r['frame']): r for r in manual['sources']}
    rows = {r['frame']: r for r in manifest['frames']}
    for entry in manual['measurements']:
        target = source[entry['set'], entry['frame']]
        row = rows[entry['frame']]
        row['source_landmarks'] = landmarks(target)
        row.setdefault('variant_landmarks', {})[entry['variant']] = landmarks(entry)
        row.setdefault('metrics', {}).setdefault(entry['variant'], {}).update(metrics(entry, target))
        row['metrics'].setdefault('original', {}).update(metrics(target, target))
        row['metrics']['original']['note'] = '原版人工标注基准；误差为与自身比较，不能用来评价生成图。主要脚底在腾空帧不代表地面接触。'

    inputs = manual['summary']['walk_calibration_inputs']
    source_face = np.array(inputs['source_mean_face_xy'], dtype=float)
    generated_face = np.array(inputs['generated_mean_face_xy'], dtype=float)
    source_sole_y = inputs['source_mean_main_sole_xy'][1]
    generated_sole_y = inputs['generated_mean_main_sole_xy'][1]
    scale = float((source_sole_y - source_face[1]) / (generated_sole_y - generated_face[1]))
    translation = source_face - scale * generated_face
    if not 0.5 < scale < 1.5:
        raise ValueError('Unexpected calibration scale; inspect the actual annotations')
    inverse = (1 / scale, 0, -translation[0] / scale, 0, 1 / scale, -translation[1] / scale)
    transform_point = lambda p: [round(float(x), 4) for x in scale * np.array(p) + translation]
    trace = {
        'schema': 1, 'method': 'ONE uniform full-body scale+translation for ALL eight consecutive frames',
        'calibration_inputs': inputs, 'manual_measurements_sha256': sha(manual_path),
        'source_manifest_sha256_before_merge': original_manifest_sha,
        'scale': scale, 'translation_xy': translation.tolist(), 'formula': 'D_xy = scale * C_walk_xy + translation_xy',
        'frames': FRAMES, 'hands_used_for_fit': False, 'alpha_bbox_used_for_fit': False,
        'per_frame_fit': False, 'local_warp': False, 'head_copy': False,
        'unmodified_C_walk_preserved': True,
        'calibration_is_not_independent_validation': True,
        'point_uncertainty': 'Original/new manual coordinates about +/-2px each; transformed points also include <=~1px raster uncertainty.',
        'records': [],
    }
    measurements, all_hand_errors, tiles = [], [], []
    for frame in FRAMES:
        raw_path = OUT / 'world/C_walk/none' / f'{frame:04d}.png'
        original = Image.open(raw_path).convert('RGBA')
        original_hash = sha(raw_path)
        figure = renderer.transformed_cell(original, inverse)
        native_path = OUT / 'world/D_walk/none' / f'{frame:04d}.png'
        native_path.parent.mkdir(parents=True, exist_ok=True)
        figure.save(native_path)
        row = rows[frame]
        row['images']['D_walk'] = {'none': '../' + native_path.relative_to(OUT).as_posix()}
        for kind, weapon in renderer.WEAPON_ROWS.items():
            armed = figure.copy()
            for layer in weapon['layers']:
                armed.alpha_composite(renderer.weapon_world(kind, layer, frame))
            path = OUT / 'world/D_walk' / kind / f'{frame:04d}.png'
            path.parent.mkdir(parents=True, exist_ok=True)
            armed.save(path)
            row['images']['D_walk'][kind] = '../' + path.relative_to(OUT).as_posix()
        entry = copy.deepcopy(next(e for e in manual['measurements'] if e['variant'] == 'C_walk' and e['frame'] == frame))
        entry['variant'] = 'D_walk'
        entry['method'] = 'Derived from actual manually measured C_walk points by the common full-body transform, not new target assignments.'
        entry['face_center'] = transform_point(entry['face_center'])
        entry['main_sole_point'] = transform_point(entry['main_sole_point'])
        entry['main_sole_y'] = entry['main_sole_point'][1]
        for hand in entry['hands']:
            for key in ('fist_or_palm_center', 'wrist_center'):
                if hand.get(key) is not None:
                    hand[key] = transform_point(hand[key])
            for key in ('fist_error_px', 'wrist_error_px'):
                hand.pop(key, None)
        measured = metrics(entry, source['walk', frame], calibrated=True)
        all_hand_errors.extend(e for e in measured['hand_errors_px'] if e is not None)
        entry['metrics'] = measured
        measurements.append(entry)
        row['metrics']['D_walk'] = measured
        row['variant_landmarks']['D_walk'] = landmarks(entry)
        grid = renderer.draw_measurement(figure, frame, 'D_walk', box=(150, 224, 335, 416), scale=4)
        grid_path = OUT / 'measurement_grids/D_walk' / f'{frame:04d}.png'
        grid_path.parent.mkdir(parents=True, exist_ok=True)
        grid.save(grid_path)
        tiles.append(grid)
        if sha(raw_path) != original_hash:
            raise ValueError('C_walk changed during calibration')
        trace['records'].append({'frame': frame, 'source_sha256': original_hash, 'output_sha256': sha(native_path),
                                 'inverse_affine': list(inverse)})
    grid_all = Image.new('RGB', (tiles[0].width * 4, tiles[0].height * 2), (32, 36, 44))
    for i, tile in enumerate(tiles):
        grid_all.paste(tile, (i % 4 * tile.width, i // 4 * tile.height))
    grid_all.save(OUT / 'measurement_grids/D_walk/walk_world_grid.png')
    summary = {'measured_visible_hands': len(all_hand_errors),
               'mean_held_out_fist_error_px': statistics.mean(all_hand_errors),
               'max_held_out_fist_error_px': max(all_hand_errors),
               'status': 'diagnostic_candidate_not_passed', 'not_a_full_patch_fix': True}
    trace['held_out_validation'] = summary
    save(OUT / 'walk_calibration.json', trace)
    save(OUT / 'calibrated_measurements.json', {'schema': 1, 'measurements': measurements, 'summary': summary})
    if not any(v['id'] == 'D_walk' for v in manifest['variants']):
        manifest['variants'].append({'id': 'D_walk', 'label': 'D 素模走路·整组人体标定',
                                     'description': '仅一个全身等比缩放与平移；双手不参与标定。'})
    for group in manifest['groups']:
        if group['id'] == 'walk':
            group['variants'] = ['original', 'v01', 'C_walk', 'D_walk']
            group['label'] = '连续走路9–16：原始素模C / 整组人体标定D'
    new_links = [
        {'label': '独立人工测量：真实脸、脚底、双拳（每点约±2px）', 'url': '../manual_measurements.json'},
        {'label': 'D整组标定参数与未参与拟合的手点误差', 'url': '../walk_calibration.json'},
        {'label': 'D整组标定后逐帧网格', 'url': '../measurement_grids/D_walk/walk_world_grid.png'},
    ]
    new_urls = {r['url'] for r in new_links}
    manifest['links'] = [r for r in manifest.get('links', []) if r.get('url') not in new_urls] + new_links
    manifest['measurement_note'] = '基础0/17/53/66的A/B/C与连续走路8帧已有独立人工测量；每点约±2px，相对每轴最坏±4px。其余未知为待测。D点由实际C点做同一全身变换推导，不等于把源目标赋给新图；脸/脚参与标定，双手留出验证。人体总高未完整标注，脸脚跨度不能当总高。'
    manifest['note'] = 'basic A/B/C、hard C、连续walk C原样保留：统一参考矩阵，无逐帧拟合或局部修补。独立D仅对连续walk8帧共用同一个人体尺度标定。所有候选均未通过整套验收；66手势及126/128朝向仍错误。未改v01、未写游戏。'
    manifest['frames'] = [rows[k] for k in sorted(rows)]
    save(manifest_path, manifest)
    print(json.dumps({'scale': scale, 'translation': translation.tolist(), **summary}, ensure_ascii=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
