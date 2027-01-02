"""Read-only original walk 9--16 reference extraction for Gemini neutral trial.

The gray mannequin reuses the exact skin+shoe pixels and common world mapping
of prepare_gemini_neutral_refs. Landmarks are human visual annotations, never
weapon centroids. Only writes this trial's walk_refs and walk landmark JSON.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import prepare_gemini_neutral_refs as ref

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/gemini_neutral_pilot/walk_refs'
LANDMARKS = ROOT / 'output/gemini_neutral_pilot/walk_source_landmarks.json'
FRAMES = list(range(9, 17))
CROP = (157, 198, 341, 405)
WEAPON_CACHE = {}


def weapon_world(kind, layer, slot):
    key = (kind, layer)
    if key not in WEAPON_CACHE:
        pack = ref.GAME / f'{ref.PACK}_weapon_{kind}.NPK'
        wanted = f'sprite/character/fighter/equipment/weapon/{kind}/{layer}.img'
        row = next(row for row in ref.read_npk(pack) if row['path'] == wanted)
        with pack.open('rb') as stream:
            stream.seek(row['offset'])
            raw = stream.read(row['length'])
        WEAPON_CACHE[key] = ref.ImgArchive(raw)
    archive = WEAPON_CACHE[key]
    f = archive.resolve(slot)
    result = Image.new('RGBA', (500, 500))
    if f['width'] > 1 and f['height'] > 1:
        result.alpha_composite(archive.image(slot).convert('RGBA'), (f['x'], f['y']))
    return result


def inspection(images, title, output):
    crop = (210, 275, 295, 345)
    scale = 5
    cw, ch = (crop[2]-crop[0])*scale, (crop[3]-crop[1])*scale + 24
    page = Image.new('RGB', (cw*4, ch*2), (80, 85, 90))
    pen = ImageDraw.Draw(page)
    for index, slot in enumerate(FRAMES):
        dx, dy = index % 4*cw, index // 4*ch + 24
        im = images[slot].crop(crop).resize((cw, ch-24), Image.Resampling.NEAREST)
        page.paste(im, (dx, dy), im)
        pen.text((dx+4, dy-20), f'{title} frame {slot} world x210..295 y275..345', fill='white')
        for wx in range(210, 296, 5):
            sx = dx+(wx-crop[0])*scale
            pen.line([(sx, dy), (sx, dy+ch-24)], fill=(65, 110, 110), width=1)
            if wx % 10 == 0:
                pen.text((sx+1, dy+2), str(wx), fill=(150, 240, 240))
        for wy in range(275, 346, 5):
            sy = dy+(wy-crop[1])*scale
            pen.line([(dx, sy), (dx+cw, sy)], fill=(65, 110, 110), width=1)
            if wy % 10 == 0:
                pen.text((dx+1, sy+2), str(wy), fill=(150, 240, 240))
    page.save(output)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    original, plain, skin, armed_box, armed_tonfa = {}, {}, {}, {}, {}
    for slot in FRAMES:
        plain[slot], skin[slot], shoes = ref.neutral(slot)
        original[slot] = ref.composite(slot, ref.ORDER)
        for target, kind, layers in [
            (armed_box, 'boxglove', ['bglove0000b', 'bglove0000c']),
            (armed_tonfa, 'tonfa', ['tonfa0000b', 'tonfa0000c']),
        ]:
            target[slot] = skin[slot].copy()
            for layer in layers:
                target[slot].alpha_composite(weapon_world(kind, layer, slot))
        for label, image in [('skin', skin[slot]), ('neutral', plain[slot])]:
            (OUT / f'{label}_frames').mkdir(exist_ok=True)
            image.save(OUT / f'{label}_frames' / f'{slot:04d}.png')
    inspection(skin, 'skin', OUT/'inspect_skin_hands.png')
    inspection(armed_box, 'skin+boxglove', OUT/'inspect_boxglove_hands.png')
    inspection(armed_tonfa, 'skin+tonfa', OUT/'inspect_tonfa_hands.png')
    landmarks = {}
    if LANDMARKS.exists():
        payload = json.loads(LANDMARKS.read_text('utf-8'))
        landmarks = {row['frame']: row for row in payload['frames']}
        assert sorted(landmarks) == FRAMES
        for slot, row in landmarks.items():
            assert row['coordinate_space'] == '500x500 original IMG world'
            assert row['manual_annotation_uncertainty_px'] <= 2
            alpha = np.asarray(skin[slot].getchannel('A')) > 0
            for hand in row['hands']:
                for key in ['fist_or_palm_center', 'wrist_center']:
                    x, y = hand[key]
                    assert 0 <= x < 500 and 0 <= y < 500
                    assert alpha[max(0,y-2):y+3, max(0,x-2):x+3].any(), (slot, key, [x,y])
    grids = {}
    for name, images in [('neutral', plain), ('original', original)]:
        grids[name] = ref.make_grid(FRAMES, images, CROP, OUT/f'{name}_walk.png')
        if landmarks:
            grids[name+'_anchors'] = ref.make_grid(FRAMES, images, CROP, OUT/f'{name}_walk_anchors.png', True, landmarks)
    (OUT/'walk_reference_manifest.json').write_text(json.dumps({
        'schema': 1, 'purpose':'Continuous original walking animation, all original frames 9 through 16 in order',
        'frames': FRAMES, 'source_canvas':[500,500], 'world_crop':list(CROP),
        'neutral_method':'Exact original skin plus shoes alpha; neutral gray RGB; no pose reconstruction',
        'per_frame_fit':False, 'per_frame_translation':[0,0], 'per_frame_scale':1,
        'landmark_file':str(LANDMARKS.relative_to(ROOT)) if landmarks else None,
        'landmark_file_sha256':ref.digest(LANDMARKS) if landmarks else None,
        'visible_hand_count':sum(len(row['hands']) for row in landmarks.values()),
        'occluded_hand_policy':'Do not invent a second point for original walk frames 12, 13, 14',
        'grids':grids, 'sources':ref.SOURCES,
    }, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps({'output':str(OUT),'frames':FRAMES,'landmark_count':len(landmarks)}))


if __name__ == '__main__':
    main()
