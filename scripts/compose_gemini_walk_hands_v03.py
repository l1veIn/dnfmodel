"""Inspect and selectively compose generated walk hands, without publishing.

Inverse sampling uses the shared world crop and affine from the reference job.
Only explicitly reviewed anatomical masks may reach prepared_walk; the broad
reference search envelopes are never used as masks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import render_gemini_pilot as pilot
import prepare_gemini_neutral_refs as source

OUT = ROOT / 'output/gemini_fighter_v03'
BASE = ROOT / 'output/gemini_fighter_v02/native_frames'
JOBS = ROOT / 'design/gemini_fighter/revision_v03/walk_hand_jobs.json'
FONT = 'C:/Windows/Fonts/consola.ttf'

# Manual inspection is of the inverse-sampled raw, not the weapon sprite's
# center. No rejected anatomy is translated, stretched, or painted by code.
REJECTIONS = {
    9: 'Closest of the new left hands, but the wrist and palm remain lower than source; not accepted independently of the incomplete walk cycle.',
    10: 'Left palm remains about 4-5 native pixels too low; source palm (240,326), edited palm approximately (241,330-331).',
    11: 'Left cuff opening/wrist stays below source and the outward right fist is too far right; weapon overlay does not repair their anatomy.',
    12: 'Palm is nearer source, but the visible wrist/cuff is still right/down of (253,318); rear-hand cleanup and thigh protection are not established.',
    13: 'Generated skin contains baked magenta/cyan reference-guide pixels. The fist/wrist is not a clean publishable hand drawing.',
    14: 'Visible left palm remains left/down of source (255,324), and occluded rear-hand cleanup is not established.',
    15: 'Left palm remains about 5 native pixels below source (246,324).',
    16: 'Left palm remains about 5 native pixels left of source (240,326), with a lower wrist and palm.',
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def relative(path):
    return Path(path).relative_to(ROOT).as_posix()


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def inverse(job):
    raw_path = OUT / 'raw' / f'{job["id"]}.png'
    raw = Image.open(raw_path).convert('RGB')
    ref_w, ref_h = job['reference_size']
    crop = job['crop']
    cols, rows = job['cols'], job['rows']
    scale = min(raw.width / ref_w, raw.height / ref_h)
    pad = [(raw.width - ref_w * scale) / 2, (raw.height - ref_h * scale) / 2]
    cell_w, cell_h = ref_w / cols, ref_h / rows
    q = cell_w * scale / (crop[2] - crop[0])
    assert abs(q - cell_h * scale / (crop[3] - crop[1])) < 1e-6
    images, trace = {}, []
    for k, frame in enumerate(job['frames']):
        left, top = pad[0] + k % cols * cell_w * scale, pad[1] + k // cols * cell_h * scale
        enclosure = [math.floor(left), math.floor(top), math.ceil(left + cell_w * scale), math.ceil(top + cell_h * scale)]
        cell, matte = pilot.gray_matte(raw.crop(enclosure))
        if matte['edge_touch']:
            raise ValueError(f'{job["id"]}/{frame}: foreground touches cell edge')
        affine = (q, 0, left - q * crop[0] - enclosure[0], 0, q, top - q * crop[1] - enclosure[1])
        image = pilot.transformed_cell(cell, affine)
        path = OUT / 'staged' / job['id'] / f'{frame:04d}.png'
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path)
        images[frame] = image
        trace.append({'frame': frame, 'raw_enclosure': enclosure, 'world_to_cell_affine': list(affine),
                      'matte': matte, 'staged_path': relative(path), 'staged_sha256': sha(path)})
    return images, {'job': job['id'], 'raw': relative(raw_path), 'raw_sha256': sha(raw_path),
                    'raw_size': list(raw.size), 'reference_size': [ref_w, ref_h], 'world_crop': crop,
                    'uniform_scale': q, 'outer_padding': pad, 'per_frame_fit': False,
                    'local_warp': False, 'palette_quantization': False, 'grade_or_outline_pass': False,
                    'records': trace}


def armed(image, frame, kind):
    result = image.copy()
    if kind != 'none':
        for layer in pilot.WEAPON_ROWS[kind]['layers']:
            result.alpha_composite(pilot.weapon_world(kind, layer, frame))
    return result


def hand_board(frame, old, edited, hands, kind='none', candidate=None, guides=True):
    crop, zoom = (220, 302, 284, 342), 12
    tile = ((crop[2] - crop[0]) * zoom, (crop[3] - crop[1]) * zoom)
    images = [old, edited, source.composite(frame, source.ORDER)]
    labels = ['V02 BASELINE', 'RAW INVERSE: NOT COMPOSED', 'ORIGINAL SOURCE']
    if candidate is not None:
        images.insert(2, candidate)
        labels.insert(2, 'PREPARED LOCAL COMPOSITE')
    page = Image.new('RGB', (tile[0] * len(images), tile[1] + 64), (108, 110, 116))
    pen = ImageDraw.Draw(page)
    font = ImageFont.truetype(FONT, 18)
    for col, (image, label) in enumerate(zip(images, labels)):
        if col == len(images) - 1 and kind != 'none':
            shown = pilot.official_armed(frame, kind)
        else:
            shown = armed(image, frame, kind)
        bg = Image.new('RGBA', (64, 40), (112, 115, 123, 255))
        bg.alpha_composite(shown.crop(crop))
        x = col * tile[0]
        page.paste(bg.convert('RGB').resize(tile, Image.Resampling.NEAREST), (x, 64))
        pen.text((x + 4, 3), f'{frame} / {kind} / {label}', font=font, fill='white')
        for wx in (range(220, 285, 5) if guides else []):
            xx = x + (wx - crop[0]) * zoom
            pen.line((xx, 64, xx, page.height), fill=(85, 87, 95))
            pen.text((xx + 1, 25), str(wx), font=font, fill=(200, 200, 200))
        for wy in (range(305, 342, 5) if guides else []):
            yy = 64 + (wy - crop[1]) * zoom
            pen.line((x, yy, x + tile[0], yy), fill=(85, 87, 95))
            pen.text((x + 1, yy), str(wy), font=font, fill=(200, 200, 200))
        for hand in (hands if guides else []):
            for key, color, r in [('fist_or_palm_center', (255, 0, 255), 10), ('wrist_center', (0, 235, 255), 5)]:
                px, py = hand[key]
                px, py = x + (px - crop[0]) * zoom, 64 + (py - crop[1]) * zoom
                pen.ellipse((px-r, py-r, px+r, py+r), outline=color, width=3)
    path = OUT / 'boards' / 'walk_hands_inspect' / f'{frame:04d}_{kind}{"" if guides else "_clean"}.png'
    path.parent.mkdir(parents=True, exist_ok=True)
    page.save(path)
    return relative(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--inspect', action='store_true')
    args = parser.parse_args()
    jobs = json.loads(JOBS.read_text('utf-8'))['jobs']
    report = {'schema': 1, 'status': 'rejected', 'applied': False, 'native_writes': False,
              'config_writes': False, 'issue_writes': False, 'package_writes': False,
              'masks_are_reference_roi_envelopes': False, 'manual_masks_created': False,
              'accepted_frames': [], 'prepared_walk_images': [],
              'decision': 'Reject the complete two-sheet candidate. Required grip relocation was not reliably achieved; no local warp or forced anatomical repair is permitted.',
              'independent_visual_review': {'reviewer': 'walk_hands_v03', 'frames': [9, 11, 12],
                  'result': 'All three fail. 9 palm remains about 3px low; 11 palm about 4px low and right fist too far right; 12 wrist remains right/down and old rear-hand skin is still present.'},
              'approximate_measurement_uncertainty_native_px': 2,
              'source_uncertainty_native_px': 2, 'jobs': [], 'frames': []}
    for job in jobs:
        images, trace = inverse(job)
        report['jobs'].append(trace)
        for points in job['source_landmarks']:
            frame = points['frame']
            old = Image.open(BASE / f'{frame:04d}.png').convert('RGBA')
            boards = [hand_board(frame, old, images[frame], points['hands'], kind, guides=guides)
                      for kind in ['none', 'tonfa', 'boxglove'] for guides in [True, False]]
            report['frames'].append({'frame': frame, 'baseline_sha256': sha(BASE / f'{frame:04d}.png'),
                                     'expected_visible_hands': len(points['hands']), 'checked_source_hands': points['hands'],
                                     'accepted_for_composition': False, 'rejection': REJECTIONS[frame], 'boards': boards})
    save_json(OUT / 'walk_hands_composition_report.json', report)
    save_json(OUT / 'prepared_walk' / 'manifest.json', {
        'schema': 1, 'status': 'rejected_no_composites', 'frames': [], 'png_count': 0,
        'source_report': relative(OUT / 'walk_hands_composition_report.json'),
        'reason': report['decision'], 'native_writes': False,
    })
    print(json.dumps({'status': report['status'], 'frames': len(report['frames']), 'report': relative(OUT / 'walk_hands_composition_report.json')}))


if __name__ == '__main__':
    main()
