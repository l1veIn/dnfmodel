"""Prepare edit-only walk hand references; never repaint or write native frames.

Every sheet uses one fixed world crop and uniform scale. Existing Gemini walk
is the edit target, while checked original grips are coordinate constraints.
ROI candidates are manually reviewed bounds, not anatomical segmentation.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import prepare_gemini_neutral_refs as source
import render_gemini_pilot as weapon

OUT = ROOT / 'output/gemini_fighter_v03/walk_refs'
DESIGN = ROOT / 'design/gemini_fighter/revision_v03'
NATIVE = ROOT / 'output/gemini_fighter_v02/native_frames'
LANDMARKS = ROOT / 'output/gemini_neutral_pilot/walk_source_landmarks.json'
CROP = (180, 235, 345, 400)
SIZE = (1536, 1536)
CELL = (768, 768)
SCALE = 768 / 165

# These are deliberately hand-reviewed SEARCH ENVELOPES, not compositing masks.
# Sleeve/cuff/hand pixels may share each envelope with protected hair or skirt.
# Bounds use native 500x500 world coordinates, with right/bottom exclusive.
ROI_CANDIDATES = {
    9: [
        {'id':'image_left_lower_sleeve_and_hand', 'bounds':[230,306,249,335],
         'polygon':[[240,306],[248,309],[248,327],[241,335],[230,334],[230,320]],
         'targets':['image_order_0'], 'observation':'Current left hand hangs below the target; include existing white cuff and hand down to y334, retaining the shoulder above y306.'},
        {'id':'image_right_lower_sleeve_and_hand', 'bounds':[259,309,278,330],
         'polygon':[[259,309],[266,311],[278,322],[278,327],[270,330],[261,326]],
         'targets':['image_order_1'], 'observation':'Current outward hand is near the target; wrist angle and cuff connection need repair. Keep torso to the left and thigh below.'},
    ],
    10: [
        {'id':'image_left_lower_sleeve_and_hand', 'bounds':[233,306,251,337],
         'polygon':[[240,306],[249,309],[251,327],[247,337],[236,337],[233,323]],
         'targets':['image_order_0'], 'observation':'Current hanging hand is lower than the checked palm; restore lower sleeve/cuff shape, preserving shoulder and skirt behind.'},
        {'id':'image_right_lower_sleeve_and_hand', 'bounds':[259,309,279,329],
         'polygon':[[259,309],[266,311],[279,322],[279,327],[272,329],[261,326]],
         'targets':['image_order_1'], 'observation':'Source wrist is a few pixels left of the present cuff; include the outward bare hand and its cuff, not torso or leg.'},
    ],
    11: [
        {'id':'image_left_lower_sleeve_and_hand', 'bounds':[238,307,254,338],
         'polygon':[[242,307],[251,309],[254,328],[251,338],[243,338],[238,323]],
         'targets':['image_order_0'], 'observation':'Left target lies on existing cuff; current hand below y327 must be replaced. Protect adjacent skirt and leg, rather than treating every skin pixel as hand.'},
        {'id':'image_right_lower_sleeve_and_hand', 'bounds':[257,309,273,332],
         'polygon':[[257,309],[264,311],[273,323],[271,331],[264,332],[258,326]],
         'targets':['image_order_1'], 'observation':'Include existing outward hand and white cuff to rotate wrist toward the checked grip. Adjacent thigh remains unchanged.'},
    ],
    12: [
        {'id':'single_visible_hand_and_old_extra_hand_cleanup', 'bounds':[240,307,270,338],
         'polygon':[[244,307],[260,309],[269,320],[270,329],[265,332],[257,329],[253,338],[244,338],[240,324]],
         'targets':['image_order_0'], 'observation':'Only one source hand is visible. Existing Gemini shows downward flesh under both cuff edges; distinguish wrong rear-hand flesh from the skirt and two thighs manually. Retain one connected forearm to palm (257,323), hide rear hand, and preserve thighs. This broad envelope is not safe as a rectangle mask.'},
    ],
    13: [
        {'id':'single_visible_hand_and_old_extra_hand_cleanup', 'bounds':[242,308,270,337],
         'polygon':[[246,308],[260,310],[270,321],[268,329],[261,332],[254,330],[253,337],[244,337],[242,325]],
         'targets':['image_order_0'], 'observation':'One checked hand at (258,324). Both current cuff edges overlap skirt/thigh; repair visible cuff and hide the rear hand, keeping the existing front leg and skirt construction. Do not erase all flesh inside the envelope.'},
    ],
    14: [
        {'id':'single_visible_hand_and_old_extra_hand_cleanup', 'bounds':[238,308,269,338],
         'polygon':[[242,308],[257,310],[269,321],[269,328],[261,332],[254,330],[251,338],[242,338],[238,325]],
         'targets':['image_order_0'], 'observation':'One checked hand at (255,324); current two cuff ends and low flesh overlap dark skirt and thighs. Keep one palm, align forearm from (251,319), and preserve all actual leg pixels.'},
    ],
    15: [
        {'id':'image_left_lower_sleeve_and_hand', 'bounds':[238,307,254,337],
         'polygon':[[242,307],[251,309],[254,326],[251,337],[242,337],[238,325]],
         'targets':['image_order_0'], 'observation':'Source left palm is above the current hanging hand; include cuff and old hand, not the skirt hem and thigh beside it.'},
        {'id':'image_right_lower_sleeve_and_hand', 'bounds':[257,308,271,334],
         'polygon':[[257,308],[264,311],[271,323],[270,333],[264,334],[258,326]],
         'targets':['image_order_1'], 'observation':'Narrow right sleeve needs wrist/hand connection at source (261,317)->(263,322). Lower cuff and old hand are editable; adjacent leg is protected.'},
    ],
    16: [
        {'id':'image_left_lower_sleeve_and_hand', 'bounds':[227,306,249,337],
         'polygon':[[237,306],[247,309],[249,325],[243,337],[231,337],[227,322]],
         'targets':['image_order_0'], 'observation':'Current left hanging hand is left/below source grip. Include existing broad white cuff and the old hand but retain hair crossing behind its upper left edge.'},
        {'id':'image_right_lower_sleeve_and_hand', 'bounds':[259,309,279,329],
         'polygon':[[259,309],[266,311],[279,322],[278,328],[271,329],[261,326]],
         'targets':['image_order_1'], 'observation':'Current outward hand is close to palm target; fix forearm direction, cuff opening and wrist only. Protect torso/skirt and right thigh.'},
    ],
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative(path):
    return path.relative_to(ROOT).as_posix()


def grid(frames, images, path, landmarks=None):
    page = Image.new('RGB', SIZE, (128, 128, 128))
    pen = ImageDraw.Draw(page)
    records = []
    for i, frame in enumerate(frames):
        x, y = i % 2 * CELL[0], i // 2 * CELL[1]
        tile = images[frame].crop(CROP).resize(CELL, Image.Resampling.NEAREST)
        page.paste(tile, (x, y), tile)
        transformed = []
        for hand in (landmarks or {}).get(frame, {}).get('hands', []):
            p, w = hand['fist_or_palm_center'], hand['wrist_center']
            px, py = x + (p[0] - CROP[0]) * SCALE, y + (p[1] - CROP[1]) * SCALE
            wx, wy = x + (w[0] - CROP[0]) * SCALE, y + (w[1] - CROP[1]) * SCALE
            pen.ellipse((px-10, py-10, px+10, py+10), outline=(255, 0, 255), width=4)
            pen.line(((px, py), (wx, wy)), fill=(0, 235, 255), width=2)
            pen.ellipse((wx-5, wy-5, wx+5, wy+5), fill=(0, 235, 255))
            transformed.append({'id':hand['id'], 'fist_or_palm_center':[px,py], 'wrist_center':[wx,wy]})
        records.append({'frame':frame, 'cell':i,
                        'world_to_sheet':{'scale':SCALE, 'translate':[x-CROP[0]*SCALE,y-CROP[1]*SCALE]},
                        'checked_points_sheet':transformed})
    page.save(path)
    return {'path':relative(path), 'sha256':sha(path), 'records':records}


def inspect(frames, images, original, landmarks, path):
    crop = (210, 275, 295, 345)
    scale = 8
    tile = ((crop[2]-crop[0])*scale, (crop[3]-crop[1])*scale)
    page = Image.new('RGB',(tile[0]*2, (tile[1]+28)*len(frames)),(128,128,128))
    pen = ImageDraw.Draw(page)
    font = ImageFont.truetype('C:/Windows/Fonts/consola.ttf',18)
    for row, frame in enumerate(frames):
        for col, image in enumerate((images[frame], original[frame])):
            x,y=col*tile[0], row*(tile[1]+28)+28
            im=image.crop(crop).resize(tile,Image.Resampling.NEAREST)
            page.paste(im,(x,y),im)
            pen.text((x+3,y-25),f'{frame}: '+('CURRENT GEMINI' if col == 0 else 'SOURCE + TONFA'),font=font,fill='white')
            for hand in landmarks[frame]['hands']:
                for key,color,r in [('fist_or_palm_center',(255,0,255),8),('wrist_center',(0,235,255),4)]:
                    px,py=hand[key]
                    px,py=x+(px-crop[0])*scale,y+(py-crop[1])*scale
                    pen.ellipse((px-r,py-r,px+r,py+r),outline=color,width=3)
            if col == 0:
                for wx in range(215,295,5):
                    xx=x+(wx-crop[0])*scale
                    pen.line((xx,y,xx,y+tile[1]),fill=(95,95,95),width=1)
                    pen.text((xx+1,y),str(wx),font=font,fill='white')
                for wy in range(280,345,5):
                    yy=y+(wy-crop[1])*scale
                    pen.line((x,yy,x+tile[0],yy),fill=(95,95,95),width=1)
                    pen.text((x+1,yy+1),str(wy),font=font,fill='white')
    page.save(path)


def roi_preview(frames, images, path):
    records=grid(frames,images,path)
    page=Image.open(path).convert('RGB')
    pen=ImageDraw.Draw(page)
    font=ImageFont.truetype('C:/Windows/Fonts/consola.ttf',22)
    for i,frame in enumerate(frames):
        x,y=i%2*CELL[0],i//2*CELL[1]
        for j,roi in enumerate(ROI_CANDIDATES[frame]):
            polygon=[(x+(px-CROP[0])*SCALE,y+(py-CROP[1])*SCALE) for px,py in roi['polygon']]
            pen.line(polygon+[polygon[0]],fill=(255,235,0),width=3)
        pen.text((x+12,y+12),f'{frame}: CANDIDATE ENVELOPE, NOT MASK',font=font,fill=(255,235,0))
    page.save(path)
    return {'path':relative(path),'sha256':sha(path),'preview_only':True}


PROMPT = """Edit Image 1, an existing four-frame Gemini walk sprite sheet, with minimal local changes. Image 2 is that SAME Gemini sheet with checked original grip coordinates: magenta rings are visible fist/palm centers, cyan dots are wrists. Image 3 is a gray original body plus the real tonfa, only to explain forearm direction, wrist angle and weapon grip; do not copy its body, hairstyle or clothing.

ONLY redraw the visible hands, connected lower forearms and sleeve cuff openings needed to meet those marked grips. Match each wrist angle to the source and reconnect its sleeve naturally. Preserve the existing face, head, hair, ears, torso, shoulders, upper arms, costume details, skirt, tail, legs, boots, position, scale and walk motion exactly as Image 1. No full-character redraw, no per-tile recentering or resizing. Keep all unchanged pixels and the uniform RGB128 gray background.

The marked hand count is authoritative: {counts}. An occluded rear hand stays occluded; never invent another hand, extra fingers or weapon. No weapons, marks, guide lines, text or effects in the edited result. Return the same 1536x1536 2x2 layout, with each character in precisely the same position. Other body parts must remain stable across frames. This result will be used only as a local hand/forearm/cuff repair, composited onto the unchanged original Gemini walk.
"""


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    prompts = DESIGN / 'prompts_walk'
    prompts.mkdir(parents=True,exist_ok=True)
    points = json.loads(LANDMARKS.read_text('utf-8'))
    landmarks = {r['frame']:r for r in points['frames']}
    jobs=[]
    for frames in ([9,10,11,12],[13,14,15,16]):
        ident=f'walk_hands_{frames[0]:02d}_{frames[-1]:02d}'
        folder=OUT/ident
        folder.mkdir(exist_ok=True)
        current={f:Image.open(NATIVE/f'{f:04d}.png').convert('RGBA') for f in frames}
        armed={}
        for f in frames:
            armed[f]=source.neutral(f)[0]
            for layer in weapon.WEAPON_ROWS['tonfa']['layers']:
                armed[f].alpha_composite(weapon.weapon_world('tonfa',layer,f))
        exports={
            'target':grid(frames,current,folder/'target.png'),
            'target_marked':grid(frames,current,folder/'target_marked.png',landmarks),
            'source_neutral_tonfa':grid(frames,armed,folder/'source_neutral_tonfa.png'),
            'roi_candidates_preview':roi_preview(frames,current,folder/'roi_candidates_preview.png'),
        }
        inspect(frames,current,armed,landmarks,folder/'inspect_forearms.png')
        prompt_path=prompts/f'{ident}.txt'
        prompt_path.write_text(PROMPT.format(counts=', '.join(f'frame {f}: {len(landmarks[f]["hands"])} visible hand(s)' for f in frames)),'utf-8')
        jobs.append({'id':ident,'frames':frames,'native_slots':frames,'native_cell_mapping':[0,1,2,3],
                     'reference_size':list(SIZE),'cols':2,'rows':2,'crop':list(CROP),
                     'reference_edit_target':exports['target']['path'],
                     'reference_marked_target':exports['target_marked']['path'],
                     'reference_wrist_direction':exports['source_neutral_tonfa']['path'],
                     'reference_order':['target','target_marked','source_neutral_tonfa'],
                     'prompt':relative(prompt_path),'exports':exports,
                     'source_landmarks':[landmarks[f] for f in frames],
                     'native_inputs':[{'frame':f,'path':relative(NATIVE/f'{f:04d}.png'),'sha256':sha(NATIVE/f'{f:04d}.png')} for f in frames],
                     'roi_candidates_status':'Manually reviewed search envelopes, not approved masks; verify final per-pixel boundaries against generated artwork.',
                     'roi_candidates':[{'frame':f,'coordinate_space':'500x500 original IMG world','hand_count':len(landmarks[f]['hands']),
                                        'regions':ROI_CANDIDATES[f],
                                        'protected_inside_envelopes':['hair behind/overlapping lower sleeve','torso and bodice','skirt/coat-tail and gold trim','actual thigh and leg pixels'],
                                        'must_not_use_as_mask':'A polygon only bounds where local editing may be needed; it does not identify anatomy. Manually select cuff/forearm/old hand and avoid the protected overlapping regions.'} for f in frames],
                     'compositing_policy':'Preserve every native pixel outside manually selected hand/forearm/cuff masks. Do not replace full frames from edited sheets.',
                     'coordinate_policy':'One fixed original 500x500 world crop and affine for every tile. No alpha-box fitting, local scaling, recentering or invented landmarks.'})
    result={'schema':1,'jobs':jobs,'source_landmarks_path':relative(LANDMARKS),'source_landmarks_sha256':sha(LANDMARKS),
            'source_avatar_layers':source.SOURCES,'source_weapon_layers':weapon.WEAPON_SOURCES,
            'paid_calls':0,'native_writes':False,'game_writes':False}
    (DESIGN/'walk_hand_jobs.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps({'jobs':[j['id'] for j in jobs],'references':[j['reference_edit_target'] for j in jobs]},ensure_ascii=False))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
