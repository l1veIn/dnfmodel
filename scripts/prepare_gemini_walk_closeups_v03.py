"""Prepare eight single-frame hand/forearm edits; never submit generation.

The 64-square world crop is enlarged 24x, without fitting or repositioning any
sprite. Source grip coordinates are authoritative; old-palm annotations only
explain the approximate requested relocation and are not new anatomy targets.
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
import prepare_gemini_walk_hands_v03 as walk
import render_gemini_pilot as weapon

OUT = ROOT / 'output/gemini_fighter_v03/walk_closeup_refs'
DESIGN = ROOT / 'design/gemini_fighter/revision_v03'
NATIVE = ROOT / 'output/gemini_fighter_v02/native_frames'
CROP = (220, 292, 284, 356)
SIZE = (1536, 1536)
SCALE = 24
FONT = 'C:/Windows/Fonts/consola.ttf'

# Manual old-palm annotations explain edit magnitude. They carry +/-2 native
# pixels of uncertainty and must not override the original source targets.
OLD_PALMS = {
    9: [[233,329],[271,324]],
    10: [[241,332],[272,322]],
    11: [[246,332],[268,324]],
    12: [[248,332]],
    13: [[253,332]],
    14: [[250,331]],
    15: [[247,331],[263,330]],
    16: [[233,329],[272,322]],
}
OLD_REAR_HAND = {12:[264,329],13:[262,329],14:[263,330]}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rel(path):
    return Path(path).relative_to(ROOT).as_posix()


def sheet_point(p):
    return [(p[0]-CROP[0])*SCALE,(p[1]-CROP[1])*SCALE]


def export(image, path):
    assert image.size == (500,500)
    crop = image.crop(CROP)
    assert crop.size == (64,64)
    tile = Image.new('RGBA',(64,64),(128,128,128,255))
    tile.alpha_composite(crop)
    tile.convert('RGB').resize(SIZE,Image.Resampling.NEAREST).save(path)
    return {'path':rel(path),'sha256':sha(path),'world_crop':list(CROP),'uniform_scale':SCALE,
            'size':list(SIZE),'alpha_fit':False,'sprite_translation':[0,0]}


def marked(target_path, hands, path):
    page = Image.open(target_path).convert('RGB')
    pen = ImageDraw.Draw(page)
    for h in hands:
        p,w = sheet_point(h['fist_or_palm_center']),sheet_point(h['wrist_center'])
        pen.line((tuple(w),tuple(p)),fill=(0,235,255),width=5)
        pen.ellipse((p[0]-30,p[1]-30,p[0]+30,p[1]+30),outline=(255,0,255),width=7)
        pen.ellipse((w[0]-12,w[1]-12,w[0]+12,w[1]+12),fill=(0,235,255))
    page.save(path)
    return {'path':rel(path),'sha256':sha(path),'guides_only':True,
            'magenta':'source visible fist/palm centers','cyan':'source wrists and forearm direction'}


def inspect(image, hands, frame, path):
    # This auxiliary coordinate map is not an image-generation reference.
    page=Image.open(image).convert('RGB')
    pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,22)
    for wx in range(CROP[0],CROP[2]+1):
        x=(wx-CROP[0])*SCALE
        if wx%5==0:
            pen.line((x,0,x,SIZE[1]),fill=(75,85,100),width=1)
            pen.text((x+1,1),str(wx),font=font,fill='white')
    for wy in range(CROP[1],CROP[3]+1):
        y=(wy-CROP[1])*SCALE
        if wy%5==0:
            pen.line((0,y,SIZE[0],y),fill=(75,85,100),width=1)
            pen.text((1,y+1),str(wy),font=font,fill='white')
    pen.text((8,SIZE[1]-34),f'FRAME {frame} / V02 OLD HANDS / WORLD COORDINATES',font=font,fill='white')
    page.save(path)


def direction(delta):
    x,y=delta
    return ', '.join([f'{abs(x)} px {"right" if x>0 else "left"}' if x else '0 px horizontally',
                      f'{abs(y)} px {"down" if y>0 else "up"}' if y else '0 px vertically'])


def prompt(frame, hands, shifts):
    lines=[]
    for i,(h,s) in enumerate(zip(hands,shifts)):
        p,w=sheet_point(h['fist_or_palm_center']),sheet_point(h['wrist_center'])
        lines.append(f'Visible hand {i+1}: final fist/palm center must be at image pixel ({p[0]},{p[1]}), final wrist center at ({w[0]},{w[1]}). The existing old palm is approximately ({s["old_palm_sheet_px"][0]},{s["old_palm_sheet_px"][1]}): move it approximately {direction(s["requested_delta_sheet_px"])}. These distances are large enough to require moving the actual fist and reconnecting the forearm/cuff, not just recoloring its present location.')
    rear=''
    if frame in OLD_REAR_HAND:
        p=sheet_point(OLD_REAR_HAND[frame])
        rear=f'There is ONLY ONE visible source hand in this frame. Hide/remove the extra old rear hand around image pixel ({p[0]},{p[1]}) and its incorrect cuff opening; continue the proper Gemini garment/occlusion behind it. Do not delete the actual thigh or leg pixels adjacent to it. Never add a second fist.'
    return f'''Edit Image 1, the existing Gemini walk frame {frame} hand/forearm closeup. This is one frame, 1536x1536. Image 2 is the SAME crop with authoritative original grip targets: magenta ring = fist/palm center, cyan dot = wrist. Image 3 is the original gray body with its real tonfa, only to explain forearm direction and grip orientation. Do not copy its body, skin palette, costume or weapon into Gemini.

The required visible-hand count is exactly {len(hands)}. Final geometry must match the marked target positions and the source wrist-to-fist direction.
Old-palm locations and requested relocation distances below are approximate (+/-48 large-image pixels); the marked original source fist and wrist targets are authoritative.
{chr(10).join(lines)}
{rear}

Redraw ONLY the necessary visible hands, connected lower forearms, sleeve cuff openings and the small arm continuation required for a natural connection. Keep the Gemini costume and pixel-art style. The old fist must genuinely leave its old position; do not leave a second hanging hand. Do not bend a sleeve onto the wrong side of the wrist.

Preserve all other original pixels: head/hair crossing this crop, torso/bodice, shoulder connection, skirt/coat-tail, gold trim, actual thighs/legs and background. Keep the same crop, position, scale, 1536x1536 canvas, and RGB128 gray background. No automatic recentering, scaling or body redraw. Do not draw weapons, guide marks, circles, cyan lines, text or effects. Image 2 guides are instructions only and must NOT appear in the edited result. Return a clean edit of Image 1 only.
'''


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    prompts=DESIGN/'prompts_walk_closeup'
    prompts.mkdir(parents=True,exist_ok=True)
    points=json.loads(walk.LANDMARKS.read_text('utf-8'))
    landmark={r['frame']:r for r in points['frames']}
    jobs=[]
    coverage=Image.new('RGB',(4*360,2*384),(70,74,83))
    cp=ImageDraw.Draw(coverage)
    font=ImageFont.truetype(FONT,18)
    for frame in range(9,17):
        ident=f'walk_closeup_{frame:04d}'
        folder=OUT/ident
        folder.mkdir(exist_ok=True)
        image=Image.open(NATIVE/f'{frame:04d}.png').convert('RGBA')
        target=export(image,folder/'target.png')
        hands=landmark[frame]['hands']
        guides=marked(folder/'target.png',hands,folder/'target_marked.png')
        neutral=source.neutral(frame)[0]
        for layer in weapon.WEAPON_ROWS['tonfa']['layers']:
            neutral.alpha_composite(weapon.weapon_world('tonfa',layer,frame))
        original=export(neutral,folder/'source_neutral_tonfa.png')
        inspect(folder/'target.png',hands,frame,folder/'inspect_old_coordinates.png')
        # All previously reviewed lower-arm search envelopes fit this crop.
        for roi in walk.ROI_CANDIDATES[frame]:
            x0,y0,x1,y1=roi['bounds']
            assert CROP[0]<=x0<x1<=CROP[2] and CROP[1]<=y0<y1<=CROP[3]
        shifts=[]
        for old,h in zip(OLD_PALMS[frame],hands):
            new=h['fist_or_palm_center']
            delta=[(new[0]-old[0])*SCALE,(new[1]-old[1])*SCALE]
            shifts.append({'id':h['id'],'old_palm_world_approx':old,'old_palm_sheet_px':sheet_point(old),
                           'source_palm_world':new,'source_palm_sheet_px':sheet_point(new),
                           'source_wrist_world':h['wrist_center'],'source_wrist_sheet_px':sheet_point(h['wrist_center']),
                           'requested_delta_sheet_px':delta,'old_annotation_uncertainty_native_px':2,
                           'requested_delta_direction':direction(delta)})
        pp=prompts/f'{ident}.txt'
        pp.write_text(prompt(frame,hands,shifts),'utf-8')
        jobs.append({'id':ident,'frames':[frame],'native_slots':[frame],'native_cell_mapping':[0],
                     'raw_path':rel(ROOT/'output/gemini_fighter_v03/raw'/f'{ident}.png'),
                     'reference_size':list(SIZE),'cols':1,'rows':1,
                     'crop':list(CROP),'reference_order':['target','target_marked','source_neutral_tonfa'],
                     'reference_edit_target':target['path'],'reference_marked_target':guides['path'],
                     'reference_wrist_direction':original['path'],'exports':{'target':target,'target_marked':guides,'source_neutral_tonfa':original},
                     'prompt':rel(pp),'expected_visible_hand_count':len(hands),'source_landmarks':[landmark[frame]],
                     'old_to_source_palm_relocation':shifts,
                     'old_rear_hand_to_hide_world_approx':OLD_REAR_HAND.get(frame),
                     'native_input':{'path':rel(NATIVE/f'{frame:04d}.png'),'sha256':sha(NATIVE/f'{frame:04d}.png')},
                     'compositing_policy':'After generation, inverse sample with this same affine, manually select actual hand/forearm/cuff anatomy, preserve all other v02 pixels, and reject inaccurate geometry or leaked guides.',
                     'status':'prepared_not_submitted','generation_calls':0,'native_writes':False})
        # A context crop records that the elbow connection is inside the edit
        # window, rather than silently relying on a tight alpha-bound fit.
        ctx=(205,277,305,377)
        bg=Image.new('RGBA',(100,100),(112,115,123,255))
        bg.alpha_composite(image.crop(ctx))
        tile=bg.convert('RGB').resize((360,360),Image.Resampling.NEAREST)
        td=ImageDraw.Draw(tile)
        td.rectangle(tuple(round((v-ctx[k%2])*3.6) for k,v in enumerate(CROP)),outline=(255,230,0),width=3)
        i=frame-9;x=i%4*360;y=i//4*384
        coverage.paste(tile,(x,y+24))
        cp.text((x+4,y+2),f'{frame}: FIXED 64x64 WORLD CROP',font=font,fill='white')
    coverage.save(OUT/'coverage_board.png')
    result={'schema':1,'status':'prepared_not_submitted','jobs':jobs,'world_crop':list(CROP),'uniform_scale':SCALE,
            'old_palm_annotation_method':'Manual visual annotation of v02 hand pixels; approximate +/-2 native px. Original source points remain authoritative.',
            'source_landmarks_path':rel(walk.LANDMARKS),'source_landmarks_sha256':sha(walk.LANDMARKS),
            'coverage_board':rel(OUT/'coverage_board.png'),'paid_calls':0,'native_writes':False,'config_writes':False,'issue_writes':False,
            'crop_coverage':'All 8 manually reviewed lower-arm/cuff/old-hand search envelopes are inside crop; contextual elbow-connection coverage is shown on coverage_board.'}
    path=DESIGN/'walk_closeup_jobs.json'
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps({'jobs':len(jobs),'manifest':rel(path),'generation_calls':0}))


if __name__=='__main__':
    main()
