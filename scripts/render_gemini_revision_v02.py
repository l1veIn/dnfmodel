"""Stage user-reviewed Gemini repairs without the former local deformation pass.

Each job carries its own shared source crop. Anatomical calibration is explicit
and applies uniformly to an entire sheet. Optional alignment is a whole-sprite
translation, never a head/neck warp, body copy block, or hand graft.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
os.environ['PATCH_ID'] = 'gemini_fighter'
sys.path.insert(0, str(ROOT / '.claude/skills/dnf-character-patch/scripts'))
from kit import art
import render_gemini_pilot as pilot
import prepare_gemini_neutral_refs as source

OUT = ROOT / 'output/gemini_fighter_v02'
DESIGN = ROOT / 'design/gemini_fighter/revision_v02'
FONT = 'C:/Windows/Fonts/consola.ttf'


def read(path):
    return json.loads(Path(path).read_text('utf-8'))


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def path(value):
    p = Path(value)
    return p if p.is_absolute() else ROOT / p


def load_jobs():
    p = DESIGN / 'reference_jobs.json'
    obj = read(p)
    return obj.get('jobs', obj) if isinstance(obj, dict) else obj


def palette():
    old = ROOT / 'output/gemini_fighter_v01/native_frames'
    pixels = []
    for f in [0, 4, 9, 17, 53, 66, 98, 113, 130]:
        a = np.array(Image.open(old / f'{f:04d}.png').convert('RGBA'))
        pixels.append(a[a[..., 3] > 0, :3])
    return Image.fromarray(np.concatenate(pixels).reshape(-1, 1, 3), 'RGB').quantize(128, method=Image.Quantize.MEDIANCUT)


def render(job, apply=False):
    ident = job['id']
    raw_path = path(job['raw_path']) if job.get('raw_path') else OUT / 'raw' / f'{ident}.png'
    raw = Image.open(raw_path).convert('RGB')
    crop = job['crop']
    cols, rows = job.get('cols', 4), job.get('rows', 2)
    ref_w, ref_h = job.get('reference_size', [2048, 1152])
    cell_w, cell_h = ref_w / cols, ref_h / rows
    sheet_scale = min(raw.width / ref_w, raw.height / ref_h)
    padding = [(raw.width - ref_w * sheet_scale) / 2, (raw.height - ref_h * sheet_scale) / 2]
    q = cell_w * sheet_scale / (crop[2] - crop[0])
    if abs(q - cell_h * sheet_scale / (crop[3] - crop[1])) > 1e-5:
        raise ValueError('Reference crop/cell aspect mismatch')
    cp = DESIGN / 'calibration.json'
    calibration = read(cp).get(ident, {}) if cp.exists() else {}
    s = calibration.get('scale', 1.0)
    t = np.array(calibration.get('translation', [0, 0]), dtype=float)
    if s <= 0:
        raise ValueError('Calibration must be a positive uniform scale')
    p = palette()
    rendered, trace = {}, []
    frames = job['frames']
    replacements = set(job.get('replace_frames', frames))
    for k, frame in enumerate(frames):
        if frame in rendered:
            continue
        left, top = padding[0] + k % cols * cell_w * sheet_scale, padding[1] + k // cols * cell_h * sheet_scale
        top_pad = job.get('cell_top_padding_raw_px', 0)
        enclosure = [math.floor(left), max(0, math.floor(top) - top_pad), math.ceil(left + cell_w * sheet_scale), math.ceil(top + cell_h * sheet_scale)]
        cell, matte = pilot.gray_matte(raw.crop(enclosure))
        if matte['edge_touch']:
            raise ValueError(f'{ident}/{frame}: art cropped by its cell; must redraw')
        align = calibration.get('whole_frame_translation', {}).get(str(frame), [0, 0])
        total_t = t + np.array(align)
        affine = (q / s, 0, left - q * crop[0] - enclosure[0] - q * total_t[0] / s,
                  0, q / s, top - q * crop[1] - enclosure[1] - q * total_t[1] / s)
        native = pilot.transformed_cell(cell, affine)
        a = np.array(native).astype(np.float32) / 255
        finished = art.finish(art.sharpen(art.grade(a[..., :3])), a[..., 3], palette=p, outline=True)
        native_path = OUT / 'staged' / ident / f'{frame:04d}.png'
        native_path.parent.mkdir(parents=True, exist_ok=True)
        finished.save(native_path)
        # Publish only explicitly replaced frames; context remains untouched.
        if apply and frame in replacements:
            finished.save(OUT / 'native_frames' / native_path.name)
        rendered[frame] = finished
        trace.append({'frame': frame, 'cell': k, 'raw_enclosure': enclosure, 'world_to_raw_affine': list(affine),
                      'matte': matte, 'staged_sha256': sha(native_path), 'selected_for_replacement': frame in replacements})
    report = {'job': ident, 'raw': str(raw_path.relative_to(ROOT)), 'raw_sha256': sha(raw_path),
              'crop': crop, 'uniform_world_to_raw_scale': q, 'calibration': calibration,
              'anatomical_points_not_alpha_required_for_calibration': True,
              'local_warp': False, 'graft': False, 'head_copy': False,
              'applied': apply, 'records': trace}
    save(OUT / 'render_reports' / f'{ident}.json', report)
    board(job, rendered)
    return report


def armed(im, frame, weapon):
    im = im.copy()
    if weapon != 'none':
        for layer in pilot.WEAPON_ROWS[weapon]['layers']:
            im.alpha_composite(pilot.weapon_world(weapon, layer, frame))
    return im


def board(job, rendered):
    frames = list(dict.fromkeys(job['frames']))
    folder = OUT / 'boards' / job['id']
    folder.mkdir(parents=True, exist_ok=True)
    bbox = job['crop']
    # All columns and sides share the exact same world box and zoom.
    scale = 3
    width, height = (bbox[2] - bbox[0]) * scale, (bbox[3] - bbox[1]) * scale
    font = ImageFont.truetype(FONT, 16)
    label_new = job.get('candidate_label', 'v02')
    for weapon in ('none', 'tonfa', 'boxglove'):
        page = Image.new('RGB', (width * len(frames), (height + 25) * 3), (36, 42, 54))
        for col, frame in enumerate(frames):
            original = source.composite(frame, source.ORDER) if weapon == 'none' else pilot.official_armed(frame, weapon)
            old = Image.open(ROOT / 'output/gemini_fighter_v01/native_frames' / f'{frame:04d}.png').convert('RGBA')
            for row, (label, im) in enumerate([('source', original), ('v01', armed(old, frame, weapon)), (label_new, armed(rendered[frame], frame, weapon))]):
                tile = Image.new('RGBA', (bbox[2] - bbox[0], bbox[3] - bbox[1]), (104, 109, 121, 255))
                tile.alpha_composite(im.crop(bbox))
                page.paste(tile.convert('RGB').resize((width, height), Image.Resampling.NEAREST), (col * width, row * (height + 25) + 25))
                ImageDraw.Draw(page).text((col * width + 5, row * (height + 25) + 3), f'{label} tool{frame} user{frame+1}', font=font, fill='white')
        page.save(folder / f'{weapon}.png')
    tiles = [pilot.draw_measurement(rendered[f], f, label_new, box=tuple(bbox), scale=4) for f in frames]
    grid = Image.new('RGB', (tiles[0].width * 4, tiles[0].height * math.ceil(len(tiles) / 4)), (32, 36, 44))
    for i, tile in enumerate(tiles):
        grid.paste(tile, (i % 4 * tile.width, i // 4 * tile.height))
        tile.save(folder / f'grid_{frames[i]:04d}.png')
    grid.save(folder / 'measurements.png')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('job')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    job = next(j for j in load_jobs() if j['id'] == args.job)
    report = render(job, args.apply)
    print(json.dumps({k: report[k] for k in ('job', 'raw_sha256', 'calibration', 'applied')}, ensure_ascii=False))
