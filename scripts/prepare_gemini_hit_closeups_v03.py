"""Prepare individual hit-arm closeups without submitting generation.

One shared 80x80 original-world crop retains both hands, both lower arms and
their elbow/sleeve connections. Original points remain the authority; old
Gemini palm locations explain requested movement and are only approximate.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import prepare_gemini_neutral_refs as source
import render_gemini_pilot as weapon
import prepare_gemini_hit_down_hands_v03 as hit

OUT=ROOT/'output/gemini_fighter_v03/hit_closeup_refs'
DESIGN=ROOT/'design/gemini_fighter/revision_v03'
NATIVE=ROOT/'output/gemini_fighter_v02/native_frames'
POINTS=DESIGN/'hit_down_source_landmarks_checked.json'
CROP=(215,290,295,370)
SIZE=(1536,1536)
SCALE=SIZE[0]/(CROP[2]-CROP[0])
FONT='C:/Windows/Fonts/consola.ttf'

# Visual annotations of the v02 image, +/-2 native pixels; not source targets.
OLD_PALMS={25:[[267,309],[263,323]],26:[[244,303],[277,318]]}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rel(path):
    return Path(path).relative_to(ROOT).as_posix()


def image_point(point):
    return [round((point[0]-CROP[0])*SCALE,4),round((point[1]-CROP[1])*SCALE,4)]


def export(image,path):
    assert image.size==(500,500)
    tile=Image.new('RGBA',(80,80),(128,128,128,255))
    tile.alpha_composite(image.crop(CROP))
    tile.convert('RGB').resize(SIZE,Image.Resampling.NEAREST).save(path)
    return {'path':rel(path),'sha256':sha(path),'world_crop':list(CROP),'uniform_scale':SCALE,
            'size':list(SIZE),'alpha_fit':False,'sprite_translation':[0,0]}


def marked(target,hands,path):
    page=Image.open(target).convert('RGB')
    pen=ImageDraw.Draw(page)
    for h in hands:
        p,w=image_point(h['fist_or_palm_center']),image_point(h['wrist_center'])
        pen.line((tuple(w),tuple(p)),fill=(0,235,255),width=5)
        pen.ellipse((p[0]-28,p[1]-28,p[0]+28,p[1]+28),outline=(255,0,255),width=7)
        pen.ellipse((w[0]-12,w[1]-12,w[0]+12,w[1]+12),fill=(0,235,255))
    page.save(path)
    return {'path':rel(path),'sha256':sha(path),'guides_only':True,
            'magenta':'checked original visible fist/palm centers','cyan':'checked original wrists and wrist-to-fist direction'}


def inspect(target,frame,path):
    page=Image.open(target).convert('RGB')
    pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,22)
    for wx in range(CROP[0],CROP[2]+1,5):
        xx=(wx-CROP[0])*SCALE
        pen.line((xx,0,xx,SIZE[1]),fill=(75,85,100))
        pen.text((xx+1,1),str(wx),font=font,fill='white')
    for wy in range(CROP[1],CROP[3]+1,5):
        yy=(wy-CROP[1])*SCALE
        pen.line((0,yy,SIZE[0],yy),fill=(75,85,100))
        pen.text((1,yy+1),str(wy),font=font,fill='white')
    pen.text((8,SIZE[1]-34),f'FRAME {frame} / V02 OLD HANDS / WORLD COORDINATES',font=font,fill='white')
    page.save(path)


def direction(delta):
    dx,dy=delta
    return ', '.join([f'{abs(dx):g} px {"right" if dx>0 else "left"}' if dx else '0 px horizontally',
                      f'{abs(dy):g} px {"down" if dy>0 else "up"}' if dy else '0 px vertically'])


def prompt(frame,hands,shifts):
    descriptions=[]
    for i,(h,s) in enumerate(zip(hands,shifts)):
        p,w=image_point(h['fist_or_palm_center']),image_point(h['wrist_center'])
        old=s['old_palm_sheet_px']
        descriptions.append(f'Hand {i+1} ({h["id"]}): final small closed-fist center at image pixel ({p[0]:g},{p[1]:g}); its wrist at ({w[0]:g},{w[1]:g}). The old fist is approximately ({old[0]:g},{old[1]:g}). Move the actual fist approximately {direction(s["requested_delta_sheet_px"])} and reconnect its own forearm/cuff to the cyan wrist. The original native movement is {direction(s["requested_delta_native_px"])}.')
    if frame==25:
        geometry='Both old fists are TOO HIGH. The upper crossed fist must move DOWN by about 6 native pixels; the lower fist must move DOWN by about 7 native pixels and slightly right. Do not preserve their old heights. The upper forearm goes across the torso into its fist; the lower fist hangs under the second forearm. Two compact bare closed fists, each with its own wrist and sleeve opening, never a merged double fist or a hand left inside a cuff.'
    else:
        geometry='The outward image-right fist must move LEFT by about 10 native pixels, toward the torso, with its wrist/cuff reconnected farther left as well. Do not retain that fist at its old far-right endpoint. The image-left chest-level fist is already close: move its center only a little left/up, but make the bare wrist and cuff opening reach the cyan point to its lower-left. Both hands are compact bare closed fists, never open palms, gloves or duplicated old hands.'
    return f'''Edit Image 1, the existing Gemini hit-reaction frame {frame} arm closeup. This is ONE frame on a 1536x1536 canvas. Image 2 is the SAME Gemini crop with authoritative original grip targets: magenta ring = fist/palm center, cyan dot = wrist. Image 3 is the exact original gray body plus its real tonfa, only to explain wrist angle, forearm direction and gripping perspective. Do not copy its body appearance, costume or weapon.

Exactly TWO visible hands. Each must be a separate small closed bare fist, naturally connected to its own lower forearm and cuff. Copy the marked wrist-to-fist directions and exact target locations.
The old-fist estimates below have +/-38.4 image-pixel uncertainty (+/-2 native pixels); the marked ORIGINAL source targets remain authoritative.
{chr(10).join(descriptions)}
{geometry}

Redraw ONLY the required hands, lower forearms, sleeve cuff openings and the small sleeve/arm continuation needed to connect naturally to the existing elbow. The crop deliberately includes both elbow connections. The old fist must actually leave its old position; erase/replace its old hand silhouette locally so there is no second fist, extra hanging hand, duplicate thumb or fake additional arm. Do not merely recolor an unchanged old hand. Restore only the immediately exposed Gemini sleeve/garment where a moved old fist used to be.

Keep all other pixels from Image 1: visible head/hair, shoulders and their placement, torso/bodice, star details and gold trim, skirt/coat-tail, thighs/legs and gray background. Keep the same crop, scale, pose and 1536x1536 canvas; no recentering, resizing or full-body redraw. Preserve the Gemini costume and crisp pixel-art style. No weapons, gloves, guide circles/dots/lines, text, effects, floor or shadows. The guides in Image 2 must NOT appear in the output. Return only a clean edited Image 1.
'''


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    prompts=DESIGN/'prompts_hit_closeup'
    prompts.mkdir(parents=True,exist_ok=True)
    payload=json.loads(POINTS.read_text('utf-8'))
    landmarks={r['frame']:r for r in payload['frames']}
    jobs=[]
    coverage=Image.new('RGB',(880,928),(70,74,83))
    cp=ImageDraw.Draw(coverage)
    font=ImageFont.truetype(FONT,19)
    for row,frame in enumerate((25,26)):
        ident=f'hit_closeup_{frame:04d}'
        folder=OUT/ident
        folder.mkdir(exist_ok=True)
        current=Image.open(NATIVE/f'{frame:04d}.png').convert('RGBA')
        original=source.neutral(frame)[0]
        for layer in weapon.WEAPON_ROWS['tonfa']['layers']:
            original.alpha_composite(weapon.weapon_world('tonfa',layer,frame))
        hands=landmarks[frame]['hands']
        assert len(hands)==2
        alpha=source.world('skin/ft_body0000',frame).getchannel('A')
        for hand in hands:
            for key in ('fist_or_palm_center','wrist_center'):
                p=hand[key]
                assert CROP[0]<=p[0]<CROP[2] and CROP[1]<=p[1]<CROP[3]
                assert alpha.getpixel(tuple(p))>0
        for roi in hit.ROI_CANDIDATES[frame]:
            x0,y0,x1,y1=roi['bounds']
            assert CROP[0]<=x0<x1<=CROP[2] and CROP[1]<=y0<y1<=CROP[3]
        target=export(current,folder/'target.png')
        guides=marked(folder/'target.png',hands,folder/'target_marked.png')
        neutral=export(original,folder/'source_neutral_tonfa.png')
        inspect(folder/'target.png',frame,folder/'inspect_old_coordinates.png')
        shifts=[]
        for old,h in zip(OLD_PALMS[frame],hands):
            new=h['fist_or_palm_center']
            delta=[new[0]-old[0],new[1]-old[1]]
            large=[round(v*SCALE,4) for v in delta]
            shifts.append({'id':h['id'],'old_palm_world_approx':old,'old_palm_sheet_px':image_point(old),
                           'source_palm_world':new,'source_palm_sheet_px':image_point(new),
                           'source_wrist_world':h['wrist_center'],'source_wrist_sheet_px':image_point(h['wrist_center']),
                           'requested_delta_native_px':delta,'requested_delta_sheet_px':large,
                           'requested_delta_direction':direction(large),'old_annotation_uncertainty_native_px':2})
        pp=prompts/f'{ident}.txt'
        pp.write_text(prompt(frame,hands,shifts),'utf-8')
        jobs.append({'id':ident,'frames':[frame],'native_slots':[frame],'native_cell_mapping':[0],
                     'raw_path':rel(ROOT/'output/gemini_fighter_v03/raw'/f'{ident}.png'),
                     'reference_size':list(SIZE),'cols':1,'rows':1,'crop':list(CROP),
                     'reference_order':['target','target_marked','source_neutral_tonfa'],
                     'reference_edit_target':target['path'],'reference_marked_target':guides['path'],
                     'reference_wrist_direction':neutral['path'],'exports':{'target':target,'target_marked':guides,'source_neutral_tonfa':neutral},
                     'prompt':rel(pp),'source_landmarks':[landmarks[frame]],'expected_visible_hand_count':2,
                     'old_to_source_palm_relocation':shifts,
                     'native_input':{'path':rel(NATIVE/f'{frame:04d}.png'),'sha256':sha(NATIVE/f'{frame:04d}.png')},
                     'roi_candidates':hit.ROI_CANDIDATES[frame],
                     'compositing_policy':'After generation inverse-sample with the same affine. Manually select actual hand/forearm/cuff anatomy and old-hand cleanup; preserve other v02 pixels. Reject palms/wrists >2 native px off source, broken sleeve connections, extra hands, or leaked guides. Reference ROI envelopes are not masks.',
                     'status':'prepared_not_submitted','generation_calls':0,'native_writes':False})
        context=(200,270,310,380)
        for col,(im,label) in enumerate(((current,'V02 GEMINI'),(original,'SOURCE GRAY + TONFA'))):
            tile=Image.new('RGBA',(110,110),(112,115,123,255))
            tile.alpha_composite(im.crop(context))
            tile=tile.convert('RGB').resize((440,440),Image.Resampling.NEAREST)
            td=ImageDraw.Draw(tile)
            td.rectangle(((CROP[0]-context[0])*4,(CROP[1]-context[1])*4,(CROP[2]-context[0])*4,(CROP[3]-context[1])*4),outline=(255,230,0),width=3)
            x,y=col*440,row*464
            coverage.paste(tile,(x,y+24))
            cp.text((x+4,y+2),f'{frame}: {label} / FIXED 80x80',font=font,fill='white')
    coverage.save(OUT/'coverage_board.png')
    result={'schema':1,'status':'prepared_not_submitted','jobs':jobs,'world_crop':list(CROP),'uniform_scale':SCALE,
            'source_landmarks_path':rel(POINTS),'source_landmarks_sha256':sha(POINTS),
            'old_palm_annotation_method':'Manual visual annotation of v02 hand pixels, approximate +/-2 native pixels. Source skin points remain authoritative.',
            'coverage_board':rel(OUT/'coverage_board.png'),
            'crop_coverage':'Suggested [225,295,289,359] would crop the original frame26 image-left elbow outline. Both frames therefore share expanded [215,290,295,370]; context previews show original elbow/sleeve connections inside. No numerical elbow centers are fabricated.',
            'non_hand_landmarks':{'head':None,'shoulders':None,'elbows':None,'hips':None,'ankles':None},
            'paid_calls':0,'native_writes':False,'config_writes':False,'issue_writes':False}
    manifest=DESIGN/'hit_closeup_jobs.json'
    manifest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps({'jobs':len(jobs),'manifest':rel(manifest),'world_crop':list(CROP),'uniform_scale':SCALE,'generation_calls':0}))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
