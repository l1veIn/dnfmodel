"""Four-keyframe source sheets for Gemini v03 idle repaint, no paid calls.

Official NPKs are read-only. Every tile retains one common original-world
transform. Native frames/config/packages are never modified by this script.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import prepare_gemini_neutral_refs as source
import render_gemini_pilot as weapon

OUT = ROOT / 'output/gemini_fighter_v03/refs'
DESIGN = ROOT / 'design/gemini_fighter/revision_v03'
CROP = (180, 235, 345, 400)
SIZE = (1536, 1536)
CELL = (768, 768)
SCALE = CELL[0] / (CROP[2] - CROP[0])


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def known_landmarks():
    payload = json.loads((ROOT / 'design/gemini_fighter/revision_v02/reference_jobs.json').read_text('utf-8'))
    return {row['frame']: row for job in payload['jobs'] for row in job['source_landmarks']}


def grid(frames, images, target, anchors=None):
    page = Image.new('RGB', SIZE, (128, 128, 128))
    pen = ImageDraw.Draw(page)
    records = []
    for i, frame in enumerate(frames):
        x, y = (i % 2) * CELL[0], (i // 2) * CELL[1]
        cropped = images[frame].crop(CROP).resize(CELL, Image.Resampling.NEAREST)
        page.paste(cropped, (x, y), cropped)
        if anchors:
            for hand in anchors.get(frame, {}).get('hands') or []:
                p, w = hand.get('fist_or_palm_center'), hand.get('wrist_center')
                if p:
                    fx, fy = x + (p[0] - CROP[0]) * SCALE, y + (p[1] - CROP[1]) * SCALE
                    pen.ellipse((fx-10, fy-10, fx+10, fy+10), outline=(255, 0, 255), width=4)
                if w:
                    wx, wy = x + (w[0] - CROP[0]) * SCALE, y + (w[1] - CROP[1]) * SCALE
                    pen.ellipse((wx-5, wy-5, wx+5, wy+5), fill=(0, 235, 255))
                    if p: pen.line(((fx, fy), (wx, wy)), fill=(0, 235, 255), width=2)
        records.append({'frame': frame, 'cell': i, 'world_to_sheet': {'scale': SCALE,
                        'translate': [x-CROP[0]*SCALE, y-CROP[1]*SCALE]}})
    page.save(target)
    return {'path': target.relative_to(ROOT).as_posix(), 'sha256': sha(target), 'records': records}


APPEARANCE = "Same adult slim-athletic Gemini as appearance reference: long periwinkle-violet hair with pink-lavender ends, cat ears, twin side buns, ahoge, iridescent star clip, pink/amber eyes; navy cropped star bodice, WIDE detached navy bell sleeves with white-lavender ruffled cuffs and gold trim, short navy-white ruffled skirt, long split coat tails and star charms, thick fluffy violet tail behind pelvis, thigh star garter, folded white calf boots with navy toes and iridescent soles. Keep all large silhouette features. Crisp clean cel shading, dark violet outlines, not chibi."
COMMON = "Use case: stylized-concept. Production 2D-game sprite animation sheet: exactly FOUR complete figures in2 equal columns and2 equal rows on a square canvas. Image1 is appearance only; gray Image2 is exact original body pose/coordinate authority. Keep the same body size and tile margins, head size, wrists, fist endpoints and boot coordinates. Never fit figures to hair/ears/tail area. Magenta rings mark checked fist centers and cyan dots wrists; each bare hand goes on its point. Missing markers mean unmeasured, not missing hands. No weapon, guide mark, grid, text, floor, shadow or effect in output. Uniform RGB128 gray background. Keep all hair, sleeves, tail and boots within each tile. "


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (DESIGN / 'prompts').mkdir(parents=True, exist_ok=True)
    landmarks = known_landmarks()
    jobs = []
    specs = [
        ('combat_idle_four', [4,5,6,7], [4,5,6,7,8], [0,1,2,3,0],
         'Four newly drawn keyframes of grounded COMBAT READY IDLE. Both feet are ROOTED: entire boot/ankle-below regions remain in the SAME place, same stance width. Above the ankles the WHOLE connected body gently rocks with readiness: knees/hips/torso/shoulders/head move together through subtle weight shift, never freeze the torso and wiggle only hair. A small living sway, not steps, dancing or an attack. Phase1 balanced, phase2 a tiny forward settling, phase3 return through center, phase4 a tiny backward settling; smooth loop to1. Clenched fists stay in a martial guard, forearms follow source. Hair and bell-sleeve fabric respond naturally to this body motion; same face and costume across all four. Do not replace real new drawings with geometric stretching or a repeated still.'),
        ('buff_cast_four', [109,110,111,112], [109,110,111,112], [0,1,2,3],
         'Four newly drawn keyframes of powerful AURA CHARGE. The anatomical pose is held: same head/face/torso, shoulders, bent forearms, bare clenched fists, hips, legs and feet at the source positions. Her two fists stay down at either side of the waist as the source, NOT raised into a chest guard. Hair and loose clothing visibly lift, ripple and settle across four distinct drawings as power gathers; preserve identity and garment construction. No aura is painted into the character sprite. Sleeve cuffs end BEHIND the bare hands: weapon grips remain readable and the forearms have the exact source orientation/perspective. Weapons are separate original game layers: never draw weapons or fake weapon fragments. Do not freeze the whole image or make four copied poses with only a pixel shift.'),
    ]
    for ident, frames, native_slots, mapping, motion in specs:
        folder = OUT / ident
        folder.mkdir(exist_ok=True)
        neutral, original, nt, nb, ot, ob = {}, {}, {}, {}, {}, {}
        for frame in frames:
            neutral[frame] = source.neutral(frame)[0]
            original[frame] = source.composite(frame, source.ORDER)
            nt[frame], nb[frame] = neutral[frame].copy(), neutral[frame].copy()
            for kind, table in [('tonfa', nt), ('boxglove', nb)]:
                for layer in weapon.WEAPON_ROWS[kind]['layers']:
                    table[frame].alpha_composite(weapon.weapon_world(kind, layer, frame))
            ot[frame], ob[frame] = weapon.official_armed(frame, 'tonfa'), weapon.official_armed(frame, 'boxglove')
        exports = {}
        for name, images in [('neutral', neutral), ('neutral_tonfa', nt), ('neutral_boxglove', nb),
                             ('original_tonfa', ot), ('original_boxglove', ob)]:
            exports[name] = grid(frames, images, folder / f'{name}.png')
        exports['neutral_anchors'] = grid(frames, neutral, folder/'neutral_anchors.png', landmarks)
        prompt = COMMON + '\n\n' + motion + '\n\n' + APPEARANCE
        prompt_path = DESIGN / 'prompts' / f'{ident}.txt'
        prompt_path.write_text(prompt + '\n', 'utf-8')
        jobs.append({'id': ident, 'frames': frames, 'native_slots': native_slots, 'native_cell_mapping': mapping,
                     'reference_size': list(SIZE), 'cols': 2, 'rows': 2, 'crop': list(CROP),
                     'reference_plain': exports['neutral']['path'], 'reference_anchors': exports['neutral_anchors']['path'],
                     'reference_neutral_tonfa': exports['neutral_tonfa']['path'], 'reference_neutral_boxglove': exports['neutral_boxglove']['path'],
                     'reference_original_tonfa': exports['original_tonfa']['path'], 'reference_original_boxglove': exports['original_boxglove']['path'],
                     'prompt': prompt_path.relative_to(ROOT).as_posix(), 'exports': exports,
                     'source_landmarks': [landmarks.get(f, {'frame':f, 'hands':None}) for f in frames],
                     'unmeasured_hand_frames': [f for f in frames if not (landmarks.get(f,{}).get('hands'))],
                     'coordinate_policy': 'Unmodified native source body+shoes; all four use one world crop and uniform affine. No per-frame scale/center/pose edits.',
                     'user_foot_lock_overrides_minor_source_shoe_pixel_changes': ident == 'combat_idle_four',
                     'repaint_required': True, 'procedural_micro_not_used': True})
    supplement = DESIGN / 'source_landmarks_idle_checked.json'
    if supplement.is_file():
        checked = dict(landmarks)
        for row in json.loads(supplement.read_text('utf-8'))['frames']:
            alpha = source.world('skin/ft_body0000', row['frame']).getchannel('A')
            for hand in row['hands']:
                for field in ('fist_or_palm_center', 'wrist_center'):
                    point = hand.get(field)
                    if point and alpha.getpixel(tuple(point)) == 0:
                        raise ValueError(f'Checked hand left original skin: {row["frame"]} {field}')
            checked[row['frame']] = row
        job = jobs[0]
        images = {f: source.neutral(f)[0] for f in job['frames']}
        record = grid(job['frames'], images, OUT/job['id']/'neutral_anchors_checked.png', checked)
        job.update(reference_anchors_checked=record['path'], checked_anchor_sha256=record['sha256'],
                   source_landmarks_checked=[checked[f] for f in job['frames']], checked_hand_frames=job['frames'],
                   initial_anchor_reference_preserved=True,
                   slot8_validation_note='Slot8 closes loop by reusing cell0. Its own original weapon grips must still be checked; similar source poses do not imply identical grips.')
    save_json(DESIGN/'idle_jobs.json', {'schema':1, 'jobs':jobs, 'source_avatar_layers':source.SOURCES,
                                      'source_weapon_layers':weapon.WEAPON_SOURCES, 'paid_calls':0, 'native_writes':False, 'game_writes':False})
    print(json.dumps({'jobs':[j['id'] for j in jobs], 'crop':list(CROP), 'size':list(SIZE),
                      'unmeasured_hands':{j['id']:j['unmeasured_hand_frames'] for j in jobs}}, ensure_ascii=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
