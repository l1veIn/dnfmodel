"""Render the unwarped Gemini A/B/C pilot into original IMG world coordinates.

Technical gray-matte removal and one global sheet transform only. This script
never fits a figure by its alpha box, repositions anatomy, writes NPKs, or
changes the current patch. Unknown generated anatomy measurements stay null.
"""
from __future__ import annotations

import hashlib
import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import prepare_gemini_neutral_refs as source
from dnf_resources import ImgArchive, read_npk

OUT = ROOT / 'output/gemini_neutral_pilot'
FRAMES = [0, 4, 9, 13, 17, 19, 53, 66]
CROP = (157, 198, 341, 405)
REFERENCE_SIZE = (2048, 1152)
REFERENCE_CELL = (512, 576)
WORLD_SCALE = 512 / (CROP[2] - CROP[0])
CANVAS = (500, 500)
WEAPON_ROWS = json.loads((ROOT / 'output/gemini_weapon_audit/recommendations.json').read_text('utf-8'))['weapons']
WEAPON_CACHE = {}
WEAPON_SOURCES = {}
FONT_PATH = Path('C:/Windows/Fonts/consola.ttf')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def weapon_world(kind, layer, frame):
    key = kind, layer
    if key not in WEAPON_CACHE:
        pack = source.GAME / f'sprite_character_fighter_equipment_weapon_{kind}.NPK'
        wanted = f'sprite/character/fighter/equipment/weapon/{kind}/{layer}.img'
        row = next(r for r in read_npk(pack) if r['path'] == wanted)
        with pack.open('rb') as stream:
            stream.seek(row['offset'])
            raw = stream.read(row['length'])
        WEAPON_CACHE[key] = ImgArchive(raw)
        WEAPON_SOURCES[f'{kind}/{layer}'] = {
            'npk': str(pack), 'path': wanted,
            'img_sha256': hashlib.sha256(raw).hexdigest(),
            'frame_count': row['frame_count'],
        }
    archive = WEAPON_CACHE[key]
    metadata = archive.resolve(frame)
    page = Image.new('RGBA', CANVAS)
    if metadata['width'] > 1 and metadata['height'] > 1:
        page.alpha_composite(archive.image(frame).convert('RGBA'), (metadata['x'], metadata['y']))
    return page


def gray_matte(cell):
    """Use color separation, without spatial growth, shrink, or hole filling.

    Background is an achromatic mid-gray. A direct color mask preserves hair
    holes and small costume details. The final alpha is hard native sprite
    alpha; RGB under transparent pixels is zero. No anatomy/component fitting.
    """
    pixels = np.asarray(cell.convert('RGB')).astype(np.float32)
    edges = np.concatenate([pixels[:5].reshape(-1, 3), pixels[-5:].reshape(-1, 3),
                            pixels[:, :5].reshape(-1, 3), pixels[:, -5:].reshape(-1, 3)])
    bg = np.median(edges, axis=0)
    distance = np.linalg.norm(pixels - bg, axis=2)
    chroma = pixels.max(axis=2) - pixels.min(axis=2)
    luma = pixels.mean(axis=2)
    foreground = (distance > 12) & ((chroma > 10) | (luma > 185) | (luma < 62))
    labels, count = ndimage.label(foreground)
    sizes = np.bincount(labels.ravel())
    keep = sizes >= 8
    keep[0] = False
    foreground = keep[labels]
    # A source figure touching a cell edge cannot be repaired by a local crop.
    edge_touch = bool(foreground[:3].any() or foreground[-3:].any() or
                      foreground[:, :3].any() or foreground[:, -3:].any())
    rgba = np.dstack([pixels.astype(np.uint8), foreground.astype(np.uint8) * 255])
    rgba[~foreground, :3] = 0
    return Image.fromarray(rgba, 'RGBA'), {
        'background_rgb': bg.tolist(), 'edge_touch': edge_touch,
        'source_foreground_bbox': list(Image.fromarray(foreground).getbbox()) if foreground.any() else None,
        'matte': 'distance>12 AND (chroma>10 OR mean>185 OR mean<62); disconnected components<8 raw pixels removed',
        'morphological_geometry_changes': False,
    }


def transformed_cell(cell, affine):
    # Premultiply before resampling so the gray matte cannot bleed into edges.
    premultiplied = cell.convert('RGBa')
    output = premultiplied.transform(CANVAS, Image.Transform.AFFINE, affine,
                                    Image.Resampling.BICUBIC, fillcolor=(0, 0, 0, 0)).convert('RGBA')
    a = np.array(output)
    solid = a[..., 3] >= 128
    a[..., 3] = solid.astype(np.uint8) * 255
    a[~solid, :3] = 0
    return Image.fromarray(a, 'RGBA')


def render_sheet(variant, frames=FRAMES, sheet_name=None):
    path = OUT / 'raw' / (sheet_name or f'{variant}_basic.png')
    raw = Image.open(path).convert('RGB')
    # One scalar preserves the original grid aspect. Any subpixel surplus
    # belongs equally to outer padding, never to an independent cell fit.
    sheet_scale = min(raw.width / REFERENCE_SIZE[0], raw.height / REFERENCE_SIZE[1])
    padding = [(raw.width - REFERENCE_SIZE[0] * sheet_scale) / 2,
               (raw.height - REFERENCE_SIZE[1] * sheet_scale) / 2]
    q = sheet_scale * WORLD_SCALE
    images, records = {}, []
    for cell_index, frame in enumerate(frames):
        column, row = cell_index % 4, cell_index // 4
        left = padding[0] + column * REFERENCE_CELL[0] * sheet_scale
        top = padding[1] + row * REFERENCE_CELL[1] * sheet_scale
        right = left + REFERENCE_CELL[0] * sheet_scale
        bottom = top + REFERENCE_CELL[1] * sheet_scale
        enclosure = [math.floor(left), math.floor(top), math.ceil(right), math.ceil(bottom)]
        cropped, matte = gray_matte(raw.crop(enclosure))
        if matte['edge_touch']:
            raise ValueError(f'{variant} frame {frame}: source foreground touches cell edge; no automatic crop/fit allowed')
        tx = left - CROP[0] * q - enclosure[0]
        ty = top - CROP[1] * q - enclosure[1]
        affine = (q, 0, tx, 0, q, ty)
        images[frame] = transformed_cell(cropped, affine)
        if images[frame].getbbox() is None:
            raise ValueError(f'Empty transformed figure: {variant} {frame}')
        records.append({
            'frame': frame, 'cell': cell_index,
            'raw_cell_float': [left, top, right, bottom],
            'raw_integer_enclosure': enclosure,
            'world_to_cell_source_affine': list(affine),
            'world_to_raw': {'scale': q, 'translate': [left - CROP[0] * q, top - CROP[1] * q]},
            'formula': 'raw_xy = world_xy * scale + translate',
            'matte': matte,
            'independent_fit': False, 'anatomy_warp': False,
        })
    return images, {
        'raw': str(path.relative_to(ROOT)), 'raw_sha256': sha(path), 'raw_size': list(raw.size),
        'reference_size': list(REFERENCE_SIZE), 'common_world_crop': list(CROP),
        'uniform_sheet_scale': sheet_scale, 'uniform_world_to_raw_scale': q,
        'outer_padding_raw_px': padding, 'records': records,
        'native_alpha_threshold': 128, 'palette_quantization': False,
        'per_frame_independent_fit': False, 'local_warp': False,
    }


def official_armed(frame, kind):
    layers = WEAPON_ROWS[kind]['layers']
    page = Image.new('RGBA', CANVAS)
    for layer in source.ORDER:
        page.alpha_composite(source.world(layer, frame))
        if layer == 'coat/ft_coat0000d':
            page.alpha_composite(weapon_world(kind, layers[0], frame))
    page.alpha_composite(weapon_world(kind, layers[1], frame))
    return page


def draw_measurement(image, frame, variant, box=(175, 245, 335, 400), scale=5):
    # Fixed world bounds for all variants; text margins sit outside the map.
    margin_l, margin_t = 48, 46
    w, h = (box[2] - box[0]) * scale, (box[3] - box[1]) * scale
    page = Image.new('RGB', (w + margin_l + 12, h + margin_t + 16), (32, 36, 44))
    region = Image.new('RGBA', (box[2] - box[0], box[3] - box[1]), (112, 115, 123, 255))
    region.alpha_composite(image.crop(box))
    page.paste(region.convert('RGB').resize((w, h), Image.Resampling.NEAREST), (margin_l, margin_t))
    # Lines use a translucent overlay so anatomical edges stay visible.
    overlay = Image.new('RGBA', page.size)
    pen = ImageDraw.Draw(overlay)
    font = ImageFont.truetype(str(FONT_PATH), 13) if FONT_PATH.exists() else ImageFont.load_default()
    for x in range(box[0], box[2] + 1):
        if x % 2 and x % 5:
            continue
        sx = margin_l + (x - box[0]) * scale
        major = x % 5 == 0
        pen.line([(sx, margin_t), (sx, margin_t + h)], fill=(245, 230, 150, 95 if major else 30))
        if major and x % 10 == 0:
            pen.text((sx - 12, margin_t - 18), str(x), fill=(245, 230, 150, 255), font=font)
    for y in range(box[1], box[3] + 1):
        if y % 2 and y % 5:
            continue
        sy = margin_t + (y - box[1]) * scale
        major = y % 5 == 0
        pen.line([(margin_l, sy), (margin_l + w, sy)], fill=(245, 230, 150, 95 if major else 30))
        if major:
            pen.text((10, sy - 7), str(y), fill=(245, 230, 150, 255), font=font)
    page = Image.alpha_composite(page.convert('RGBA'), overlay).convert('RGB')
    pen = ImageDraw.Draw(page)
    pen.text((12, 8), f'{variant}  frame {frame:04d} | 2px minor / 5px major | original-world xy', fill=(255, 245, 195), font=font)
    return page


def bbox_record(image):
    box = image.getbbox()
    return {'bbox': list(box) if box else None, 'height_px': box[3] - box[1] if box else 0,
            'meaning': 'full native alpha extent, includes hair/ears/tail/costume; NOT anatomical body height'}


def export_variant(variant, images, group, measurement_box=CROP):
    """Export additional world cells without changing existing basic images."""
    paths, tiles = {}, []
    destination = OUT / 'measurement_grids' / variant
    destination.mkdir(parents=True, exist_ok=True)
    frames = list(images)
    for frame, naked in images.items():
        paths[frame] = {}
        for kind in ['none'] + list(WEAPON_ROWS):
            image = naked.copy()
            if kind != 'none':
                if variant == 'original':
                    image = official_armed(frame, kind)
                else:
                    for layer in WEAPON_ROWS[kind]['layers']:
                        image.alpha_composite(weapon_world(kind, layer, frame))
            path = OUT / 'world' / variant / kind / f'{frame:04d}.png'
            path.parent.mkdir(parents=True, exist_ok=True)
            image.save(path)
            paths[frame][kind] = '../' + path.relative_to(OUT).as_posix()
        tile = draw_measurement(naked, frame, variant, box=measurement_box)
        tile.save(destination / f'{frame:04d}.png')
        tiles.append(tile)
    sheet = Image.new('RGB', (tiles[0].width * 4, tiles[0].height * 2), (32, 36, 44))
    for i, tile in enumerate(tiles):
        sheet.paste(tile, (i % 4 * tile.width, i // 4 * tile.height))
    sheet.save(destination / f'{group}_world_grid.png')
    # A clean montage is useful for pose/direction inspection, independently
    # of the measurement overlay. Its crop and scale are common to all cells.
    z = 3
    tw, th = (CROP[2] - CROP[0]) * z, (CROP[3] - CROP[1]) * z + 26
    clean = Image.new('RGB', (tw * 4, th * 2), (100, 100, 100))
    pen = ImageDraw.Draw(clean)
    for i, frame in enumerate(frames):
        x, y = i % 4 * tw, i // 4 * th
        image = images[frame].crop(CROP).resize((tw, th - 26), Image.Resampling.NEAREST)
        clean.paste(image, (x, y + 26), image)
        pen.text((x + 8, y + 8), f'{variant} frame {frame:04d} / fixed world crop', fill='white')
    clean.save(destination / f'{group}_world_unmarked.png')
    return paths


def empty_metric(image=None, note=None):
    value = {'body_height_px': None, 'body_height_ratio': None,
             'left_hand_error_px': None, 'right_hand_error_px': None,
             'note': note or '尚未人工实测人体高度与生成拳/腕坐标；源点注释精度约±2px。'}
    if image is not None:
        value['alpha_bbox_auxiliary'] = bbox_record(image)
    return value


def source_points(manual):
    points = []
    for number, hand in enumerate(manual['hands']):
        points.extend([
            {'id': f'hand{number}', 'name': f'拳心{number + 1}', 'point': hand['fist_or_palm_center'], 'kind': 'hand'},
            {'id': f'wrist{number}', 'name': f'腕点{number + 1}', 'point': hand['wrist_center'], 'kind': 'wrist'},
        ])
    return points


def append_hard_walk():
    """Add hard/walk sheets and merge the latest manual review data safely."""
    hard = [74, 97, 101, 102, 113, 119, 126, 128]
    walk = list(range(9, 17))
    manifest_path = OUT / 'review/manifest.json'
    prior = json.loads(manifest_path.read_text('utf-8'))
    prior_sha = sha(manifest_path)
    backup = OUT / 'measurement_grids' / f'manifest_before_append_{prior_sha[:16]}.json'
    if not backup.exists():
        backup.write_bytes(manifest_path.read_bytes())
    manual_path = ROOT / 'output/gemini_weapon_audit/manual_landmarks.json'
    walk_manual_path = OUT / 'walk_source_landmarks.json'
    manual = {r['frame']: r for r in json.loads(manual_path.read_text('utf-8'))['frames']}
    manual.update({r['frame']: r for r in json.loads(walk_manual_path.read_text('utf-8'))['frames']})
    c_hard, hard_trace = render_sheet('C', hard, 'C_hard.png')
    c_walk, walk_trace = render_sheet('C_walk', walk, 'C_walk.png')
    trace = {
        'schema': 1, 'script': str(Path(__file__).relative_to(ROOT)), 'script_sha256': sha(__file__),
        'prior_manifest_sha256': prior_sha,
        'source_landmark_sha256': sha(manual_path), 'walk_landmark_sha256': sha(walk_manual_path),
        'variants': {'C_hard': hard_trace, 'C_walk': walk_trace},
        'native_world_files': {},
        'preserve_manual_data': True, 'native_geometry_fit': False,
    }
    new_images = {'C': c_hard, 'C_walk': c_walk}
    new_paths = {'C': export_variant('C', c_hard, 'hard'),
                 'C_walk': export_variant('C_walk', c_walk, 'walk')}
    for variant in ['original', 'v01']:
        new_images[variant] = {}
        new_paths[variant] = {}
        for group, frames in [('hard', hard), ('walk', walk)]:
            images = {frame: (source.composite(frame, source.ORDER) if variant == 'original' else
                             Image.open(ROOT / 'output/gemini_fighter_v01/native_frames' / f'{frame:04d}.png').convert('RGBA'))
                      for frame in frames}
            new_images[variant].update(images)
            new_paths[variant].update(export_variant(variant, images, group))
    # Re-read immediately before merge: root may have added manual measurements
    # while the PNG exports were running. Existing frame fields win; only the
    # appended variant images and fresh auxiliary alpha extents are populated.
    latest = json.loads(manifest_path.read_text('utf-8'))
    rows = {row['frame']: row for row in latest['frames']}
    for variant, images in new_images.items():
        for frame, image in images.items():
            row = rows.setdefault(frame, {'frame': frame, 'label': f'原生帧 {frame:04d}', 'images': {},
                                          'metrics': {}, 'variant_landmarks': {},
                                          'source_landmarks': source_points(manual[frame]),
                                          'manual_annotation_uncertainty_px': 2})
            row.setdefault('images', {})[variant] = new_paths[variant][frame]
            row.setdefault('metrics', {}).setdefault(variant, empty_metric(image))
            row['metrics'][variant]['alpha_bbox_auxiliary'] = bbox_record(image)
            if variant != 'original':
                row.setdefault('variant_landmarks', {}).setdefault(variant, [])
            if variant == 'C' and frame in [126, 128]:
                row['metrics'][variant]['orientation_pass'] = False
                row['metrics'][variant]['note'] = '人工视觉已确认生成朝向错误，未通过；不得用镜像或移动部件掩盖。人体/手点数值仍待实测。'
            trace['native_world_files'].setdefault(variant, {})[str(frame)] = {
                'sha256': sha(OUT / 'world' / variant / 'none' / f'{frame:04d}.png'), **bbox_record(image)}
            if variant == 'v01':
                trace.setdefault('v01_inputs', {})[str(frame)] = {
                    'path': f'output/gemini_fighter_v01/native_frames/{frame:04d}.png',
                    'sha256': sha(ROOT / 'output/gemini_fighter_v01/native_frames' / f'{frame:04d}.png'),
                    'translation': [0, 0], 'scale': 1}
    # Explicit missing entries never point to v01/basic/another sheet.
    for frame in hard:
        for variant in ['A', 'B', 'C_walk']:
            rows[frame]['images'].setdefault(variant, None)
            rows[frame]['metrics'].setdefault(variant, empty_metric(note='该组此方案未生成、未测；不使用其他方案替代。'))
    for frame in walk:
        if frame not in FRAMES:
            for variant in ['A', 'B', 'C']:
                rows[frame]['images'].setdefault(variant, None)
                rows[frame]['metrics'].setdefault(variant, empty_metric(note='basic方案此帧未生成；连续walk只使用独立C_walk。'))
    latest['default_group'] = 'basic'
    for group in latest['groups']:
        if group['id'] == 'basic':
            group['variants'] = ['original', 'v01', 'A', 'B', 'C']
    new_groups = [
        {'id': 'hard', 'label': '困难8帧：C素模；A/B未生成未测；126/128朝向错误未通过',
         'frames': hard, 'variants': ['original', 'v01', 'C']},
        {'id': 'walk', 'label': '连续行走9–16：独立C_walk；不混用basic9/13',
         'frames': walk, 'variants': ['original', 'v01', 'C_walk']},
    ]
    latest['groups'] = [g for g in latest['groups'] if g['id'] not in ['hard', 'walk']] + new_groups
    if not any(v['id'] == 'C_walk' for v in latest['variants']):
        latest['variants'].append({'id': 'C_walk', 'label': 'C 素模连续行走（独立新图）'})
    latest['frames'] = [rows[frame] for frame in sorted(rows)]
    # Weapons and the new sheets can extend beyond the old basic-only view.
    # The display receives one shared union, never separate figure framing.
    world_boxes = [Image.open(path).getbbox() for path in (OUT / 'world').rglob('*.png')]
    latest['view_box'] = [max(0, min(b[0] for b in world_boxes) - 10),
                          max(0, min(b[1] for b in world_boxes) - 10),
                          min(500, max(b[2] for b in world_boxes) + 10),
                          min(500, max(b[3] for b in world_boxes) + 10)]
    latest['sequences'] = [s for s in latest.get('sequences', []) if s.get('id') != 'walk_9_16'] + [
        {'id': 'walk_9_16', 'label': '连续行走9–16', 'group': 'walk', 'frames': walk, 'fps': 10,
         'note': '全为C_walk同一新sheet连续帧；original/v01对照同原生帧号。'}]
    links = [
        {'label': 'C困难8帧固定世界坐标总览（126/128方向错误）', 'url': '../measurement_grids/C/hard_world_unmarked.png'},
        {'label': 'C困难8帧2px/5px测量网格', 'url': '../measurement_grids/C/hard_world_grid.png'},
        {'label': 'C_walk连续9–16固定世界坐标总览', 'url': '../measurement_grids/C_walk/walk_world_unmarked.png'},
        {'label': 'C_walk连续9–16的2px/5px测量网格', 'url': '../measurement_grids/C_walk/walk_world_grid.png'},
        {'label': '新增hard/walk渲染SHA及固定逆变换追溯', 'url': '../measurement_grids/render_trace_additional.json'},
        {'label': '连续行走原版拳/腕人工点', 'url': '../walk_source_landmarks.json'},
    ]
    previous_urls = {link['url'] for link in links}
    latest['links'] = [link for link in latest.get('links', []) if link.get('url') not in previous_urls] + links
    latest['measurement_note'] = '已记录的人工数据保留；未人工实测人体高度/拳腕点为null。源点精度约±2px。透明bbox含发耳尾衣摆，不能当人体高度。hard126/128朝向错误未通过；其他帧仍须真实测量。'
    latest['note'] = 'basic8帧有A/B/C；hard8帧仅C；连续walk9–16仅独立C_walk，9/13不使用basic新图替代。统一crop[157,198,341,405]同一比例逆变换，未独立拟合尺寸/位置或移动部件，未写游戏。'
    trace['official_avatar_sources'] = source.SOURCES
    trace['official_weapon_sources'] = WEAPON_SOURCES
    write_json(OUT / 'measurement_grids/render_trace_additional.json', trace)
    write_json(manifest_path, latest)
    print(json.dumps({'frames': len(latest['frames']), 'groups': [g['id'] for g in latest['groups']],
                      'world_pngs': len(list((OUT / 'world').rglob('*.png'))),
                      'new_group_variant': 'C_walk', 'manual_preserved': True}, ensure_ascii=False))


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    (OUT / 'world').mkdir(parents=True, exist_ok=True)
    grids = OUT / 'measurement_grids'
    grids.mkdir(exist_ok=True)
    manual_path = ROOT / 'output/gemini_weapon_audit/manual_landmarks.json'
    manual = {r['frame']: r for r in json.loads(manual_path.read_text('utf-8'))['frames']}
    variants = {
        'original': {frame: source.composite(frame, source.ORDER) for frame in FRAMES},
        'v01': {frame: Image.open(ROOT / 'output/gemini_fighter_v01/native_frames' / f'{frame:04d}.png').convert('RGBA') for frame in FRAMES},
    }
    trace = {'schema': 1, 'script': str(Path(__file__).relative_to(ROOT)), 'script_sha256': sha(__file__),
             'source_landmark_sha256': sha(manual_path), 'variants': {},
             'v01_inputs': {str(frame): {
                 'path': f'output/gemini_fighter_v01/native_frames/{frame:04d}.png',
                 'sha256': sha(ROOT / 'output/gemini_fighter_v01/native_frames' / f'{frame:04d}.png'),
                 'translation': [0, 0], 'scale': 1,
             } for frame in FRAMES},
             'avatar_layer_order': source.ORDER,
             'weapon_composition': {
                 'original': 'native b after coat_d before hair_b; native c above all avatar layers',
                 'v01_A_B_C': 'both native b/c above the whole skin0 replacement, without hand fitting',
             }}
    for variant in ('A', 'B', 'C'):
        variants[variant], trace['variants'][variant] = render_sheet(variant)
    weapon_kinds = ['none'] + list(WEAPON_ROWS)
    image_paths = {frame: {} for frame in FRAMES}
    grid_links = []
    for variant, images in variants.items():
        tiles = []
        variant_grid = grids / variant
        variant_grid.mkdir(exist_ok=True)
        for frame in FRAMES:
            image_paths[frame][variant] = {}
            if images[frame].size != CANVAS:
                raise ValueError(f'Unexpected native canvas: {variant} {frame}: {images[frame].size}')
            for kind in weapon_kinds:
                image = images[frame].copy()
                if kind != 'none':
                    if variant == 'original':
                        image = official_armed(frame, kind)
                    else:
                        # Whole Gemini figure replaces skin at z0. Both native
                        # weapon layers therefore overlay the entire sprite.
                        for layer in WEAPON_ROWS[kind]['layers']:
                            image.alpha_composite(weapon_world(kind, layer, frame))
                path = OUT / 'world' / variant / kind / f'{frame:04d}.png'
                path.parent.mkdir(parents=True, exist_ok=True)
                image.save(path)
                image_paths[frame][variant][kind] = '../' + path.relative_to(OUT).as_posix()
            tile = draw_measurement(images[frame], frame, variant)
            tile.save(variant_grid / f'{frame:04d}.png')
            tiles.append(tile)
        sheet = Image.new('RGB', (tiles[0].width * 4, tiles[0].height * 2), (32, 36, 44))
        for i, tile in enumerate(tiles):
            sheet.paste(tile, (i % 4 * tile.width, i // 4 * tile.height))
        path = variant_grid / 'basic_world_grid.png'
        sheet.save(path)
        grid_links.append({'label': f'{variant} 8帧原坐标标尺近景（2px/5px）', 'url': '../' + path.relative_to(OUT).as_posix()})
    trace['official_avatar_sources'] = source.SOURCES
    trace['official_weapon_sources'] = WEAPON_SOURCES
    trace['native_world_files'] = {
        variant: {str(frame): {'sha256': sha(OUT / 'world' / variant / 'none' / f'{frame:04d}.png'),
                               **bbox_record(images[frame])} for frame in FRAMES}
        for variant, images in variants.items()
    }
    trace_path = grids / 'render_trace.json'
    write_json(trace_path, trace)
    frames = []
    for frame in FRAMES:
        hands = []
        for number, hand in enumerate(manual[frame]['hands']):
            hands.extend([
                {'id': f'hand{number}', 'name': f'拳心{number + 1}', 'point': hand['fist_or_palm_center'], 'kind': 'hand'},
                {'id': f'wrist{number}', 'name': f'腕点{number + 1}', 'point': hand['wrist_center'], 'kind': 'wrist'},
            ])
        metrics = {}
        for variant in variants:
            metrics[variant] = {
                'body_height_px': None, 'body_height_ratio': None,
                'left_hand_error_px': None, 'right_hand_error_px': None,
                'note': '尚未人工标注人体高度及生成手点；源拳/腕点注释精度约±2px。',
                'alpha_bbox_auxiliary': bbox_record(variants[variant][frame]),
            }
        frames.append({'frame': frame, 'label': f'原生帧 {frame:04d}', 'images': image_paths[frame],
                       'metrics': metrics, 'source_landmarks': hands,
                       'variant_landmarks': {v: [] for v in variants if v != 'original'},
                       'manual_annotation_uncertainty_px': 2})
    all_boxes = [im.getbbox() for ims in variants.values() for im in ims.values()]
    view_box = [max(0, min(b[0] for b in all_boxes) - 10), max(0, min(b[1] for b in all_boxes) - 10),
                min(500, max(b[2] for b in all_boxes) + 10), min(500, max(b[3] for b in all_boxes) + 10)]
    labels = {'original': '原版（真实图层）', 'v01': '旧版 Gemini v01', 'A': 'A 原版完整参考', 'B': 'B 仅去原发辫', 'C': 'C 灰色贴身素模'}
    manifest = {
        'schema': 1, 'title': 'Gemini 女格斗家 · 原坐标 A/B/C 素模试验',
        'canvas': list(CANVAS), 'view_box': view_box,
        'variants': [{'id': variant, 'label': labels[variant]} for variant in variants],
        'weapons': [{'id': 'none', 'label': '无武器'}] + [{'id': k, 'label': r['label']} for k, r in WEAPON_ROWS.items()],
        'groups': [{'id': 'basic', 'label': '基础8帧：未做任何尺寸或位置拟合', 'frames': FRAMES}],
        'frames': frames, 'links': grid_links + [
            {'label': '渲染变换、原图 SHA、透明 bbox（含发耳尾，不是身高）', 'url': '../measurement_grids/render_trace.json'},
            {'label': '原始人工拳/腕坐标（精度约±2px）', 'url': '../../gemini_weapon_audit/manual_landmarks.json'},
        ],
        'weapon_note': '原版武器b在coat_d与hair_b之间、c在人物上方；v01/A/B/C为skin0整人替换，真实b/c均覆盖整人。武器未随新手位置移动。五类均为原版真实图层，b/c不等于左右手。',
        'measurement_note': '新图手点和人体高度尚未人工实测，全部为null。源拳/腕点约±2px；透明包围盒高度包含发、耳、尾、衣摆，不能当人体高度。13与19原版仅可见一只拳，不补画被遮挡另一只。',
        'note': '仅基础8帧A/B/C已生图；hard无新图。统一参考crop[157,198,341,405]、4×2同一比例反变换，未按人物bbox居中或缩放，未移动头、手、脚，未写入游戏或修改v01。',
    }
    write_json(OUT / 'review/manifest.json', manifest)
    print(json.dumps({'frames': len(FRAMES), 'variants': list(variants), 'world_pngs': len(FRAMES) * len(variants) * len(weapon_kinds),
                      'view_box': view_box, 'manifest': str(OUT / 'review/manifest.json'),
                      'scale': trace['variants']['A']['uniform_world_to_raw_scale'], 'source_edge_touches': False}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--append-hard-walk', action='store_true', help='Append independent hard/walk sheets, preserving manual fields')
    args = parser.parse_args()
    if args.append_hard_walk:
        sys.stdout.reconfigure(encoding='utf-8')
        append_hard_walk()
    else:
        main()
