"""Export exact-coordinate neutral female-fighter pose references.

Read-only against official NPKs. The output is a gray clothed/mannequin pose
guide, not a change to Gemini's appearance. No image generation is performed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from dnf_resources import ImgArchive, read_npk

GAME = Path('C:/WeGameApps/地下城与勇士：创新世纪/ImagePacks2')
OUT = ROOT / 'output/gemini_neutral_pilot/refs'
DESIGN = ROOT / 'design/gemini_neutral_pilot'
CANVAS = (500, 500)
PACK = 'sprite_character_fighter_equipment'
PREFIX = 'sprite/character/fighter/equipment/avatar/'
SETS = {
    'basic': [0, 4, 9, 13, 17, 19, 53, 66],
    'hard': [74, 97, 101, 102, 113, 119, 126, 128],
}
ORDER = [
    'skin/ft_body0000', 'face/ft_face0000b', 'hair/ft_hair0000d',
    'coat/ft_coat0000d', 'hair/ft_hair0000b', 'pants/ft_pants0000d',
    'shoes/ft_shoes0000b', 'shoes/ft_shoes0000a',
    'coat/ft_coat0000a', 'hair/ft_hair0000a',
]
SHOES = ['shoes/ft_shoes0000b', 'shoes/ft_shoes0000a']
ARCHIVES = {}
SOURCES = {}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def archive(layer):
    if layer not in ARCHIVES:
        pack = GAME / f'{PACK}_avatar_{layer.split("/")[0]}.NPK'
        wanted = PREFIX + layer + '.img'
        row = next(row for row in read_npk(pack) if row['path'] == wanted)
        with pack.open('rb') as stream:
            stream.seek(row['offset'])
            raw = stream.read(row['length'])
        ARCHIVES[layer] = ImgArchive(raw)
        SOURCES[layer] = {
            'npk': str(pack), 'path': wanted, 'frame_count': row['frame_count'],
            'img_sha256': hashlib.sha256(raw).hexdigest(),
        }
    return ARCHIVES[layer]


def world(layer, index):
    img = archive(layer)
    f = img.resolve(index)
    page = Image.new('RGBA', CANVAS)
    if f['width'] > 1 and f['height'] > 1:
        page.alpha_composite(img.image(index).convert('RGBA'), (f['x'], f['y']))
    return page


def composite(index, layers):
    page = Image.new('RGBA', CANVAS)
    for layer in layers:
        page.alpha_composite(world(layer, index))
    return page


def gray_manikin(image, shoe=False):
    """Remove skin/costume hues while retaining exact alpha and joint shading.

    The whole body is represented as a neutral gray, opaque unitard/mannequin;
    no peach skin is exported as a model reference. Discrete shades retain the
    source elbow/knee/hand overlaps without reconstructing or moving anatomy.
    """
    a = np.array(image.convert('RGBA'))
    rgb = a[..., :3].astype(float)
    luma = .2126 * rgb[..., 0] + .7152 * rgb[..., 1] + .0722 * rgb[..., 2]
    cuts = np.array([65, 105, 145, 185, 220])
    palette = np.array([45, 75, 107, 143, 176, 199] if shoe else [50, 82, 117, 153, 184, 207], np.uint8)
    values = palette[np.digitize(luma, cuts)]
    a[..., :3] = values[..., None]
    a[a[..., 3] == 0, :3] = 0
    assert np.array_equal(a[..., 0], a[..., 1])
    assert np.array_equal(a[..., 1], a[..., 2])
    assert np.array_equal(a[..., 3], np.asarray(image)[..., 3])
    return Image.fromarray(a, 'RGBA')


def neutral(index):
    skin = world('skin/ft_body0000', index)
    result = gray_manikin(skin)
    shoe_layer = composite(index, SHOES)
    result.alpha_composite(gray_manikin(shoe_layer, shoe=True))
    expected = np.maximum(np.array(skin.getchannel('A')), np.array(shoe_layer.getchannel('A')))
    actual = np.array(result.getchannel('A'))
    # Official sprite pixels are binary alpha, so overlay retains this union.
    assert np.array_equal(actual, expected), f'Changed source silhouette {index}'
    return result, skin, shoe_layer


def make_grid(frames, images, crop, output, annotated=False, landmarks=None):
    width, height, cols, rows = 2048, 1152, 4, 2
    cw, ch = width // cols, height // rows
    world_w, world_h = crop[2] - crop[0], crop[3] - crop[1]
    scale = min(cw / world_w, ch / world_h)
    draw_w, draw_h = round(world_w * scale), round(world_h * scale)
    px, py = (cw - draw_w) // 2, (ch - draw_h) // 2
    page = Image.new('RGB', (width, height), (128, 128, 128))
    pen = ImageDraw.Draw(page)
    records = []
    for cell, slot in enumerate(frames):
        im = images[slot].crop(crop).resize((draw_w, draw_h), Image.Resampling.NEAREST)
        dx, dy = cell % cols * cw + px, cell // cols * ch + py
        page.paste(im, (dx, dy), im)
        if annotated:
            pen.text((cell % cols * cw + 8, cell // cols * ch + 8), f'cell {cell+1} / tool {slot}', fill=(255, 240, 100))
        for hand in (landmarks or {}).get(slot, {}).get('hands', []):
            fx, fy = hand['fist_or_palm_center']
            wx, wy = hand['wrist_center']
            fist = (dx + (fx - crop[0]) * scale, dy + (fy - crop[1]) * scale)
            wrist = (dx + (wx - crop[0]) * scale, dy + (wy - crop[1]) * scale)
            pen.line([fist, wrist], fill=(0, 235, 255), width=2)
            pen.ellipse([fist[0]-8, fist[1]-8, fist[0]+8, fist[1]+8], outline=(255, 0, 255), width=3)
            pen.ellipse([wrist[0]-4, wrist[1]-4, wrist[0]+4, wrist[1]+4], fill=(0, 235, 255))
        records.append({'slot': slot, 'cell': cell, 'world_to_sheet': {
            'scale': scale, 'translate': [dx - crop[0] * scale, dy - crop[1] * scale],
            'formula': 'sheet_xy = world_xy * scale + translate',
        }})
    page.save(output)
    return {'path': str(output.relative_to(ROOT)), 'size': [width, height],
            'cols': cols, 'rows': rows, 'cell_size': [cw, ch], 'world_crop': list(crop),
            'uniform_scale': scale, 'records': records, 'sha256': digest(output),
            'per_frame_independent_fit': False, 'annotations': annotated,
            'manual_hand_anchor_frames': [s for s in frames if s in (landmarks or {})]}


def comparison(frames, versions, crop, output):
    # Fixed world transform in every tile; differences remain visible.
    z = 2
    iw, ih = (crop[2] - crop[0]) * z, (crop[3] - crop[1]) * z
    columns, tile_w, tile_h = 2, iw * 3, ih + 32
    page = Image.new('RGB', (tile_w * columns, tile_h * math.ceil(len(frames) / columns)), (65, 74, 94))
    pen = ImageDraw.Draw(page)
    for row, slot in enumerate(frames):
        x0, y0 = row % columns * tile_w, row // columns * tile_h
        for col, (label, images) in enumerate(versions):
            im = images[slot].crop(crop).resize((iw, ih), Image.Resampling.NEAREST)
            page.paste(im, (x0 + col * iw, y0 + 28), im)
            pen.text((x0 + col * iw + 5, y0 + 7), f'{slot} {label}', fill=(255, 240, 180))
    page.save(output)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--all', action='store_true', help='Also export all 136 exact-coordinate neutral frames')
    parser.add_argument('--landmarks', type=Path, help='Validated original-world wrist/fist JSON from weapon audit')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    DESIGN.mkdir(parents=True, exist_ok=True)
    selected = list(dict.fromkeys(sum(SETS.values(), [])))
    exported = list(range(136)) if args.all else selected
    original, hairless, plain = {}, {}, {}
    frame_records = {}
    for name in ['original_frames', 'hairless_frames', 'neutral_frames', 'neutral_skin_only']:
        (OUT / name).mkdir(exist_ok=True)
    for slot in exported:
        original[slot] = composite(slot, ORDER)
        # This ablation removes ONLY the hair so it can test the braid's
        # influence without changing the old costume or face accessory.
        hairless[slot] = composite(slot, [l for l in ORDER if not l.startswith('hair/')])
        plain[slot], skin, shoes = neutral(slot)
        gray_skin = gray_manikin(skin)
        gray_skin.save(OUT / 'neutral_skin_only' / f'{slot:04d}.png')
        for kind, mapping in [('original', original), ('hairless', hairless), ('neutral', plain)]:
            mapping[slot].save(OUT / f'{kind}_frames' / f'{slot:04d}.png')
        face = archive('face/ft_face0000b').resolve(slot)
        frame_records[str(slot)] = {
            'skin_bbox': list(skin.getbbox()), 'shoe_bbox': list(shoes.getbbox()) if shoes.getbbox() else None,
            'neutral_bbox': list(plain[slot].getbbox()), 'official_bbox': list(original[slot].getbbox()),
            'face_layer_rectangle': [face['x'], face['y'], face['width'], face['height']],
            'neutral_alpha_is_exact_skin_shoe_union': True,
            'skin_pixels_preserved_before_shoe_overlay': int((np.asarray(skin)[..., 3] > 0).sum()),
            'native_pixel_translation': [0, 0], 'native_pixel_scale': 1,
            'neutral_sha256': digest(OUT / 'neutral_frames' / f'{slot:04d}.png'),
        }
    # One common crop for all test figures, including the original hair. Its
    # 8:9 ratio gives true 16:9 four-by-two grids with no per-cell fit or shift.
    boxes = [images[slot].getbbox() for images in [original, plain] for slot in selected]
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    units = math.ceil(max((x1 - x0 + 28) / 8, (y1 - y0 + 28) / 9))
    crop_w, crop_h = units * 8, units * 9
    center = (x0 + x1) / 2
    left, bottom = math.floor(center - crop_w / 2), y1 + 14
    crop = (left, bottom - crop_h, left + crop_w, bottom)
    landmark_rows = {}
    landmark_info = None
    if args.landmarks:
        payload = json.loads(args.landmarks.read_text('utf-8'))
        for row in payload['frames']:
            slot = row['frame']
            if slot not in selected:
                continue
            if row.get('coordinate_space') != '500x500 original IMG world':
                raise ValueError('Manual landmarks need original 500x500 world coordinates')
            if row.get('manual_annotation_uncertainty_px', 99) > 2:
                raise ValueError('Unreviewed/uncertain hand landmarks')
            alpha = np.array(world('skin/ft_body0000', slot).getchannel('A')) > 0
            for hand in row['hands']:
                for key in ['fist_or_palm_center', 'wrist_center']:
                    x, y = hand[key]
                    if not 0 <= x < 500 or not 0 <= y < 500:
                        raise ValueError('Hand landmark left the native canvas')
                    if not alpha[max(0,y-3):min(500,y+4),max(0,x-3):min(500,x+4)].any():
                        raise ValueError(f'{slot}: {key} not near original body')
            landmark_rows[slot] = row
        landmark_info = {'source': str(args.landmarks.resolve()), 'sha256': digest(args.landmarks),
                         'verified_frames': sorted(landmark_rows),
                         'missing_selected_frames': sorted(set(selected) - set(landmark_rows)),
                         'hand_count': sum(len(row['hands']) for row in landmark_rows.values()),
                         'annotation_uncertainty_game_px': 2,
                         'fist_color': [255, 0, 255], 'fist_symbol': 'magenta outline circle',
                         'wrist_color': [0, 235, 255], 'wrist_symbol': 'cyan filled dot',
                         'line': 'cyan line from wrist joint to fist/palm center; guide only, never rendered as part of Gemini'}
    grids = {}
    for set_name, frames in SETS.items():
        grids[set_name] = {}
        for kind, images in [('original', original), ('hairless', hairless), ('neutral', plain)]:
            file = OUT / f'{kind}_{set_name}.png'
            grids[set_name][kind] = make_grid(frames, images, crop, file)
            make_grid(frames, images, crop, OUT / f'{kind}_{set_name}_marked.png', annotated=True)
            if landmark_rows:
                grids[set_name][kind + '_anchors'] = make_grid(
                    frames, images, crop, OUT / f'{kind}_{set_name}_anchors.png', landmarks=landmark_rows)
        comparison(frames, [('official', original), ('no hair', hairless), ('gray manikin', plain)],
                   crop, OUT / f'comparison_{set_name}.png')
    manifest = {
        'schema': 1, 'purpose': 'Image-generation reference only; Gemini costume and existing v01 are unchanged.',
        'status': 'neutral_reference_ready_for_pilot', 'selected_frames': selected, 'exported_frames': exported,
        'canvas': list(CANVAS), 'sources': SOURCES,
        'semantic_layers': {
            'body_pose_authority': 'skin/ft_body0000', 'contact_footwear': SHOES,
            'face_layer_used_as_pixels': False,
            'face_layer_reason': 'ft_face0000b is a dark face accessory; body skin already contains facial orientation. Its rectangle is recorded as a locator only.',
            'excluded_from_neutral': ['all hair', 'cap', 'coat', 'pants', 'belt', 'neck', 'face accessory'],
            'neutral_color': 'whole body represented by a gray opaque one-piece/mannequin, preserving original discrete joint shading; footwear is desaturated gray',
            'missing_limb_reconstruction': 'none; official skin contains the complete body in every exported frame',
            'silhouette_source': 'exact alpha union of skin and official shoes; no outline from hair or costume is admitted',
        },
        'frame_records': frame_records, 'grids': grids,
        'coordinate_policy': 'All frames stay at their original 500x500 world coordinates. Every grid uses one shared world crop and one uniform affine scale. No per-frame centering, independent scaling, morphology, hand relocation or foot relocation.',
        'generation_usage': 'Use the unmarked neutral_<set>.png as the pose reference; original_<set>.png is the control. hairless_<set>.png removes ONLY original hair while preserving original clothes and face accessory, to isolate the braid variable. Gemini master remains the independent appearance authority.',
        'joint_markers': landmark_info or 'Not added: final wrist/fist anchors await weapon-audit confirmation.',
        'paid_calls': 0, 'game_writes': False, 'v01_writes': False,
    }
    target = DESIGN / 'reference_manifest.json'
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'manifest': str(target), 'frames': len(exported), 'crop': crop,
                      'grids': [g['path'] for values in grids.values() for g in values.values()]}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
