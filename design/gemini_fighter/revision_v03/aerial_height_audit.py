"""Read-only aerial117..124 anatomy audit; never writes production/native assets."""
from pathlib import Path
import hashlib
import json
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
import prepare_gemini_neutral_refs as source
import render_gemini_pilot as pilot

HERE = Path(__file__).resolve().parent
OUT = ROOT / 'output/gemini_fighter_v03/aerial_height_audit'
DATA = json.loads((HERE / 'aerial_height_landmarks.json').read_text('utf-8'))
ROWS = DATA['measurements']
FONT = ImageFont.truetype('C:/Windows/Fonts/consola.ttf', 14)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fit(points):
    generated = np.array([pair[0] for pair in points], dtype=float)
    official = np.array([pair[1] for pair in points], dtype=float)
    gc, oc = generated.mean(axis=0), official.mean(axis=0)
    scale = float(np.sum((generated - gc) * (official - oc)) /
                  np.sum((generated - gc) ** 2))
    translation = oc - scale * gc
    return scale, translation


def anchors(row):
    ids = ['ankle_left', 'ankle_right'] if row['frame'] == 117 else ['ankle_left']
    return [(row['v02']['face'], row['source']['face']),
            (np.mean([row['v02'][name] for name in ids], axis=0),
             np.mean([row['source'][name] for name in ids], axis=0))]


def residuals(row, scale, translation):
    result = {}
    for name, point in row['v02'].items():
        if point is None or row['source'][name] is None:
            result[name] = {'point': None, 'reason': 'anatomical joint occluded; not guessed'}
            continue
        transformed = np.array(point) * scale + translation
        error = transformed - np.array(row['source'][name])
        result[name] = {'transformed_xy': transformed.tolist(),
                        'source_xy': row['source'][name],
                        'offset_xy': error.tolist(),
                        'distance_px': float(np.linalg.norm(error))}
    return result


def tile(image, crop, scale=6):
    bg = Image.new('RGBA', (crop[2] - crop[0], crop[3] - crop[1]),
                   (112, 115, 123, 255))
    bg.alpha_composite(image.crop(crop))
    return bg.convert('RGB').resize((bg.width * scale, bg.height * scale),
                                    Image.Resampling.NEAREST)


def armed(image, kind, frame):
    result = image.copy()
    for layer in pilot.WEAPON_ROWS[kind]['layers']:
        result.alpha_composite(pilot.weapon_world(kind, layer, frame))
    return result


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    images = {}
    inputs = {}
    for frame in range(117, 125):
        path = ROOT / 'output/gemini_fighter_v02/native_frames' / f'{frame:04d}.png'
        official_skin = source.world('skin/ft_body0000', frame)
        official = source.composite(frame, source.ORDER)
        current = Image.open(path).convert('RGBA')
        images[frame] = {'source_skin': official_skin, 'source_full': official,
                         'v02': current}
        inputs[str(frame)] = {'v02_path': path.relative_to(ROOT).as_posix(),
                              'v02_sha256': sha(path)}
        hd = ROOT / 'output/gemini_fighter_v02/clips' / (
            'clip_117_119' if frame < 120 else 'clip_120_124') / 'hd' / f'{frame:04d}.png'
        inputs[str(frame)]['hd_anatomy_reference'] = {
            'path': hd.relative_to(ROOT).as_posix(), 'sha256': sha(hd)}
        for tag, image in images[frame].items():
            p = OUT / f'{frame:04d}_{tag}.png'
            image.save(p)
            inputs[str(frame)][tag + '_audit_export_sha256'] = sha(p)

    common_scale, common_t = fit([pair for row in ROWS for pair in anchors(row)])
    report = {'schema': 1, 'status': 'analysis_only_redraw_required',
              'manual_landmarks': str((HERE / 'aerial_height_landmarks.json').relative_to(ROOT)),
              'inputs': inputs, 'manual_keys': [117, 120, 124],
              'full_sequence_only_qualitatively_screened': list(range(117, 125)),
              'shared_uniform_fit': {'scale': common_scale, 'translation_xy': common_t.tolist(),
                                     'rotation': False, 'local_warp': False,
                                     'fit_anchors': DATA['calibration_anchors'],
                                     'production_applied': False},
              'key_results': [], 'native_changed': False,
              'config_changed': False, 'issues_changed': False}
    for row in ROWS:
        fs, ft = fit(anchors(row))
        ids = ['ankle_left', 'ankle_right'] if row['frame'] == 117 else ['ankle_left']
        spans = {tag: float(np.mean([row[tag][name][1] for name in ids]) - row[tag]['face'][1])
                 for tag in ['source', 'v02']}
        report['key_results'].append({'frame': row['frame'],
                                      'face_to_long_ankle_vertical_span_px': spans,
                                      'source_over_v02_span_ratio': spans['source'] / spans['v02'],
                                      'common_fit_all_landmark_residuals': residuals(row, common_scale, common_t),
                                      'independent_frame_fit_diagnostic_only': {
                                          'scale': fs, 'translation_xy': ft.tolist(),
                                          'all_landmark_residuals': residuals(row, fs, ft)}})

    # Shared crop, ordered keys; no alpha extent is used as anatomy height.
    crop = (160, 190, 350, 400)
    w, h = 760, 840
    sheet = Image.new('RGB', (w * 4, (h + 28) * 4), (32, 36, 44))
    d = ImageDraw.Draw(sheet)
    for index, frame in enumerate(range(117, 125)):
        col, block = index % 4, index // 4
        for row, tag in enumerate(['source_full', 'v02']):
            x, y = col * w, (block * 2 + row) * (h + 28)
            sheet.paste(tile(images[frame][tag], crop, 4), (x, y + 28))
            d.text((x + 6, y + 5), f'{frame} {tag}', fill='white', font=FONT)
    sheet.save(OUT / 'all8_source_v02_same_world.png')

    # Only diagnostic previews use the proposed single whole-image affine.
    crop = (210, 260, 300, 350)
    w = h = 540
    for kind in ['boxglove', 'tonfa']:
        sheet = Image.new('RGB', (w * 5, (h + 28) * 3), (32, 36, 44))
        d = ImageDraw.Draw(sheet)
        for row, frame in enumerate([117, 120, 124]):
            current = images[frame]['v02']
            inverse = (1 / common_scale, 0, -common_t[0] / common_scale,
                       0, 1 / common_scale, -common_t[1] / common_scale)
            fitted = current.transform(current.size, Image.Transform.AFFINE, inverse,
                                       resample=Image.Resampling.NEAREST)
            views = [(pilot.official_armed(frame, kind), 'official ' + kind),
                     (current, 'v02 bare'),
                     (armed(current, kind, frame), 'v02 ' + kind),
                     (fitted, 'shared fit bare (analysis)'),
                     (armed(fitted, kind, frame), 'shared fit ' + kind + ' (analysis)')]
            for col, (image, label) in enumerate(views):
                x, y = col * w, row * (h + 28)
                sheet.paste(tile(image, crop), (x, y + 28))
                d.text((x + 6, y + 5), f'{frame} {label}', fill='white', font=FONT)
        sheet.save(OUT / f'three_keys_common_fit_{kind}.png')

    # Marks were placed only after reading the original images and HD hand anatomy.
    crop = (210, 260, 300, 395)
    colors = {'face': (255, 240, 0), 'hip_proxy': (80, 255, 160),
              'ankle_left': (40, 200, 255), 'ankle_right': (40, 200, 255),
              'palm_left': (255, 80, 180), 'palm_right': (255, 80, 180),
              'wrist_left': (255, 170, 80), 'wrist_right': (255, 170, 80)}
    for row in ROWS:
        page = Image.new('RGB', (1620, 880), (32, 36, 44))
        d = ImageDraw.Draw(page)
        for col, tag in enumerate(['source', 'v02']):
            x = col * 810
            page.paste(tile(images[row['frame']]['source_skin' if tag == 'source' else tag], crop), (x, 30))
            d.text((x + 8, 8), f"{row['frame']} {tag}: actual manual anchors", fill='white', font=FONT)
            for i, (name, point) in enumerate(row[tag].items()):
                if point is None:
                    d.text((x + 548, 50 + i * 26), f'{name} null (occluded)', fill=(180, 180, 180), font=FONT)
                    continue
                px = x + (point[0] - crop[0]) * 6
                py = 30 + (point[1] - crop[1]) * 6
                color = colors[name]
                d.ellipse((px - 4, py - 4, px + 4, py + 4), outline=color, width=2)
                d.text((x + 548, 50 + i * 26), f'{name} {point}', fill=color, font=FONT)
        page.save(OUT / f"{row['frame']:04d}_manual_anchors.png")

    report['findings'] = [
        'One shared uniform scale/translation cannot fix all three keys. V02 faces117 and124 are both y304, while official faces are y299 and285. Their14px target-y difference cannot be produced by a common nonrotating uniform transform of equal input y.',
        'Hand errors are pose errors.117 rear fist is at chest level instead of beside the head;120 rear hand is far left/down and forward hand is open;124 raised hand is open and waist-side fist is too high relative to source body.',
        'Per-key independent fits are diagnostic only, not an acceptable group repair. Even those leave hand and torso/leg proportion residuals and cannot turn open hands into the original closed grip.',
        'Redraw the body/arm/hand poses from neutral official anatomy plus fixed native weapon sockets, retaining the Gemini identity/costume. Use one group anatomy calibration only after the pose drawings agree.',
        'Hip and boot-covered ankle points are approximate and have declared uncertainty. No full alphaBBox, ears/hair/tail or costume area was used as height.'
    ]
    report['official_sources'] = source.SOURCES
    report['analysis_figures'] = [
        'all8_source_v02_same_world.png', 'three_keys_common_fit_boxglove.png',
        'three_keys_common_fit_tonfa.png'] + [f'{f:04d}_manual_anchors.png' for f in [117, 120, 124]]
    report['measurement_note'] = (
        'Final manually verified117 generated rear-fist center is239,310 and wrist235,311. '
        'Earlier provisional spoken estimate237,320 was the cuff region and was corrected before final JSON. '
        'Annotated anchor figures show the actual fist. Occluded bent ankle points are null.')
    report['recommendation_by_key'] = {
        '117': 'Body scale close to source; rebuild raised-side elbow/forearm/closed fist at fixed native weapon socket. Centroid fitting cannot repair the wrist direction.',
        '120': 'Rebuild rear arm and forearm direction; close forward hand to canonical grip. Do not fit the whole group to its forward lean.',
        '124': 'Rebuild long-leg/body proportions and raised/waist-side arms from official neutral anatomy; draw closed hands. Do not enlarge117..124 merely to fix124.'}
    (OUT / 'aerial_height_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', 'utf-8')
    print(json.dumps({'report': str(OUT / 'aerial_height_report.json'),
                      'scale': common_scale, 'translation': common_t.tolist()}, ensure_ascii=False))


if __name__ == '__main__':
    main()
