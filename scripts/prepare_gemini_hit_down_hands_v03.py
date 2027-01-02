"""Prepare local hand/cuff edits for tools25..28; no generation/native writes.

Source anatomy is read from original NPKs, and all edit-target references use
one shared world crop. Checked points are manual skin/weapon observations.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import prepare_gemini_neutral_refs as source
import render_gemini_pilot as weapon

OUT=ROOT/'output/gemini_fighter_v03/hit_down_refs'
DESIGN=ROOT/'design/gemini_fighter/revision_v03'
NATIVE=ROOT/'output/gemini_fighter_v03/native_frames'
CROP=(165,235,345,415)
SIZE=(1536,768)
CELL=(768,768)
SCALE=CELL[0]/(CROP[2]-CROP[0])
FRAMES=[25,26,27,28]
FONT='C:/Windows/Fonts/consola.ttf'
MASTER=ROOT/'output/gemini_fighter_v03/parts/raw/gemini_master_0.png'
LANDMARKS={
    25:{'frame':25,'hands':[
        {'id':'visible_upper','fist_or_palm_center':[266,315],'wrist_center':[261,316]},
        {'id':'visible_lower','fist_or_palm_center':[265,330],'wrist_center':[265,324]}],
        'notes':['Two exposed fists. Upper forearm runs right across the torso; lower fist hangs beneath the second thin forearm. Do not use either gold tonfa guard centroid as a palm point.']},
    26:{'frame':26,'hands':[
        {'id':'image_left','fist_or_palm_center':[243,302],'wrist_center':[238,305]},
        {'id':'image_right','fist_or_palm_center':[267,319],'wrist_center':[265,315]}],
        'notes':['Two exposed fists. Image-left forearm rises diagonally into the chest-level fist; image-right forearm extends down-right.']},
    27:{'frame':27,'hands':[
        {'id':'image_left','fist_or_palm_center':[224,342],'wrist_center':[226,347]},
        {'id':'image_right','fist_or_palm_center':[240,343],'wrist_center':[235,343]}],
        'notes':['Two exposed fists. Image-left fist sits above a near-vertical wrist/forearm; image-right fist connects to a short horizontal forearm. Existing Gemini fists are substantially higher/rightward.']},
    28:{'frame':28,'hands':[
        {'id':'visible_upper','fist_or_palm_center':[235,339],'wrist_center':[230,341]},
        {'id':'visible_lower','fist_or_palm_center':[227,379],'wrist_center':[223,375]}],
        'notes':['Two exposed fists. Upper fist points up-right; lower fist finishes the down-right forearm at y379. The lower hand is below the gold guard, not at its center.']},
}

# Manual search envelopes only: never use these polygons as compositing masks.
# The overlap of cloth, hair and actual anatomy must be resolved on the new art.
ROI_CANDIDATES={
    25:[
        {'id':'upper_crossed_forearm_cuff_hand','bounds':[243,302,274,322],
         'polygon':[[243,306],[249,302],[267,303],[274,309],[274,319],[261,322],[250,320],[243,315]],
         'targets':['visible_upper'],'observation':'Current upper hand/cuff are above the original upper fist. Include old bare hand at the right of the chest and the crossing lower sleeve; exclude shoulder and bodice behind it.'},
        {'id':'lower_forearm_cuff_hand','bounds':[258,311,274,336],
         'polygon':[[260,311],[270,312],[274,322],[273,333],[268,336],[258,332],[258,321]],
         'targets':['visible_lower'],'observation':'Current lower hand sits around the waist above the required y330 fist. Reconnect the thin descending forearm/cuff; protect the nearby skirt hem and thigh.'},
    ],
    26:[
        {'id':'image_left_forearm_cuff_hand','bounds':[228,297,250,319],
         'polygon':[[235,297],[248,298],[250,306],[242,310],[237,319],[228,314],[228,307]],
         'targets':['image_left'],'observation':'Current chest-level hand is already close to the source palm. Repair wrist direction and sleeve opening without moving the chest or shoulder; the wide lower sleeve is the relevant cloth.'},
        {'id':'image_right_forearm_cuff_hand','bounds':[258,305,285,326],
         'polygon':[[258,305],[270,306],[279,311],[285,316],[285,323],[277,326],[266,325],[261,318]],
         'targets':['image_right'],'observation':'Current outward fist lies about ten pixels to the right of the source palm. Reconnect the lower forearm/cuff to source wrist (265,315), moving the hand inward to (267,319), and remove the old hand. Preserve shoulder and upper arm.'},
    ],
    27:[
        {'id':'image_left_forearm_cuff_old_and_target_hand','bounds':[217,321,244,364],
         'polygon':[[229,321],[240,321],[244,338],[239,352],[232,364],[222,364],[217,352],[217,338],[225,337]],
         'targets':['image_left'],'observation':'Current high fist near x235/y328 must be removed, while the new fist belongs at (224,342). A connected lower forearm runs down toward the existing elbow; keep the face/hair behind this repair unchanged except where newly occluded by the corrected hand.'},
        {'id':'image_right_forearm_cuff_old_and_target_hand','bounds':[229,321,256,354],
         'polygon':[[241,321],[253,321],[256,331],[252,345],[243,352],[230,354],[229,342],[235,337]],
         'targets':['image_right'],'observation':'Include the old high right fist and cuff, and the new horizontal wrist/palm near y343. Existing thigh, hip, skirt and chest in this broad envelope are protected.'},
    ],
    28:[
        {'id':'upper_forearm_cuff_old_and_target_hand','bounds':[217,320,253,359],
         'polygon':[[241,320],[251,320],[253,329],[247,342],[238,346],[229,355],[219,359],[217,350],[224,340],[234,332]],
         'targets':['visible_upper'],'observation':'Current upper fist near x245/y328 is too high/right. Move only lower arm/cuff/hand into source wrist (230,341) and palm (235,339), with old hand removed; retain shoulder and the raised leg behind it.'},
        {'id':'lower_forearm_cuff_old_and_target_hand','bounds':[213,359,245,385],
         'polygon':[[213,361],[225,359],[237,362],[245,370],[239,377],[231,385],[221,384],[216,375]],
         'targets':['visible_lower'],'observation':'Current lower bare hand/cuff near x234/y368 must reconnect down-left to the source forearm, ending with the palm at (227,379). Hair, tail and coat trim share this envelope and need manual protection.'},
    ],
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rel(path):
    return path.relative_to(ROOT).as_posix()


def armed(frame,kind):
    page=source.neutral(frame)[0]
    for layer in weapon.WEAPON_ROWS[kind]['layers']:
        page.alpha_composite(weapon.weapon_world(kind,layer,frame))
    return page


def inspect_frame(frame,current):
    crop=(205,275,290,350) if frame<27 else (190,330,300,390)
    scale=12
    cw,ch=(crop[2]-crop[0])*scale,(crop[3]-crop[1])*scale
    page=Image.new('RGB',(cw*2,(ch+34)*2),(128,128,128))
    pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,20)
    pictures=[('CURRENT GEMINI',current),('SOURCE SKIN',source.world('skin/ft_body0000',frame)),
              ('SOURCE + TONFA',armed(frame,'tonfa')),('SOURCE + BOXGLOVE',armed(frame,'boxglove'))]
    for i,(label,im) in enumerate(pictures):
        x,y=i%2*cw,i//2*(ch+34)+34
        tile=im.crop(crop).resize((cw,ch),Image.Resampling.NEAREST)
        page.paste(tile,(x,y),tile)
        pen.text((x+4,y-28),f'{frame}: {label}',font=font,fill='white')
        if i==1:
            for wx in range((crop[0]+4)//5*5,crop[2],5):
                xx=x+(wx-crop[0])*scale
                pen.line((xx,y,xx,y+ch),fill=(95,95,95))
                pen.text((xx+1,y),str(wx),font=font,fill='white')
            for wy in range((crop[1]+4)//5*5,crop[3],5):
                yy=y+(wy-crop[1])*scale
                pen.line((x,yy,x+cw,yy),fill=(95,95,95))
                pen.text((x+1,yy+1),str(wy),font=font,fill='white')
        for h in LANDMARKS.get(frame,{}).get('hands',[]):
            for key,color,r in [('fist_or_palm_center',(255,0,255),11),('wrist_center',(0,235,255),6)]:
                px,py=h[key]
                px,py=x+(px-crop[0])*scale,y+(py-crop[1])*scale
                pen.ellipse((px-r,py-r,px+r,py+r),outline=color,width=3)
    page.save(OUT/f'inspect_{frame:04d}_12x.png')


def inspect_closeups():
    specs=[
        ('inspect_0025_0026_right_fists_30x.png',[(25,(250,307,280,337)),(26,(255,304,285,334))]),
        ('inspect_0027_fists_30x.png',[(27,(215,334,245,354))]),
        ('inspect_0028_fists_30x.png',[(28,(220,330,250,355)),(28,(210,360,240,385))]),
    ]
    font=ImageFont.truetype(FONT,20)
    for name,tiles in specs:
        height=max(c[3]-c[1] for f,c in tiles)*30+100
        page=Image.new('RGB',(900*len(tiles),height),(128,128,128))
        pen=ImageDraw.Draw(page)
        for i,(f,crop) in enumerate(tiles):
            x0,y0=i*900,100
            tile=source.world('skin/ft_body0000',f).crop(crop).resize((900,(crop[3]-crop[1])*30),Image.Resampling.NEAREST)
            page.paste(tile,(x0,y0),tile)
            pen.text((x0+4,0),f'TOOL {f}: ORIGINAL SKIN 30x',font=font,fill='white')
            for wx in range(crop[0],crop[2]):
                if wx%2==0:
                    xx=x0+(wx-crop[0])*30
                    pen.line((xx,y0,xx,height),fill=(100,100,100))
                    pen.text((xx+2,70),str(wx),font=font,fill='white')
            for wy in range(crop[1],crop[3]):
                if wy%2==0:
                    yy=y0+(wy-crop[1])*30
                    pen.line((x0,yy,x0+900,yy),fill=(100,100,100))
                    pen.text((x0,yy+1),str(wy),font=font,fill='white')
        page.save(OUT/name)


def grid(frames,images,path,mark=False,roi=False):
    page=Image.new('RGB',SIZE,(128,128,128))
    pen=ImageDraw.Draw(page)
    records=[]
    font=ImageFont.truetype(FONT,19)
    for i,frame in enumerate(frames):
        x,y=i*CELL[0],0
        tile=images[frame].crop(CROP).resize(CELL,Image.Resampling.NEAREST)
        page.paste(tile,(x,y),tile)
        points=[]
        for h in LANDMARKS[frame]['hands']:
            p,w=h['fist_or_palm_center'],h['wrist_center']
            px,py=x+(p[0]-CROP[0])*SCALE,y+(p[1]-CROP[1])*SCALE
            wx,wy=x+(w[0]-CROP[0])*SCALE,y+(w[1]-CROP[1])*SCALE
            if mark:
                pen.ellipse((px-10,py-10,px+10,py+10),outline=(255,0,255),width=4)
                pen.line(((px,py),(wx,wy)),fill=(0,235,255),width=2)
                pen.ellipse((wx-5,wy-5,wx+5,wy+5),fill=(0,235,255))
            points.append({'id':h['id'],'fist_or_palm_center':[px,py],'wrist_center':[wx,wy]})
        if roi:
            for region in ROI_CANDIDATES[frame]:
                polygon=[(x+(px-CROP[0])*SCALE,y+(py-CROP[1])*SCALE) for px,py in region['polygon']]
                pen.line(polygon+[polygon[0]],fill=(255,235,0),width=3)
            pen.text((x+10,y+10),f'{frame}: CANDIDATE ENVELOPE, NOT MASK',font=font,fill=(255,235,0))
        records.append({'frame':frame,'cell':i,'world_to_sheet':{'scale':SCALE,'translate':[x-CROP[0]*SCALE,y-CROP[1]*SCALE]},'checked_points_sheet':points})
    page.save(path)
    return {'path':rel(path),'sha256':sha(path),'records':records}


PROMPT="""Edit Image 1, the existing TWO-frame Gemini {motion} sprite sheet, with minimal local changes. Image 2 is the SAME Gemini image with checked original grip coordinates: magenta rings mark visible fist/palm centers, cyan dots mark wrists. Image 3 shows a gray original body plus the real tonfa, only to explain forearm/wrist direction and weapon grip. Do not copy that body's appearance.

ONLY redraw visible hands, connected lower forearms and sleeve cuff openings required to meet the marked grips and wrist angles. Preserve the current head, face, hair, cat ears, body, shoulders, upper arms, costume details, skirt, tail, legs, boots, pose, scale and all other pixels exactly. No full-character redraw or per-tile fitting. Reconnect each cuff naturally to its correct forearm; hands stay outside the cuffs. Visible hand counts: {counts}. Keep occluded hands occluded, with no invented limbs or duplicate hands.

Return the same 1536x768 TWO-column ONE-row sheet with precisely the same character positions and RGB128 gray background. No weapons, marks, guides, text, floor, effects or shadows. Only the corrected local hand/forearm/cuff regions will be composited back onto the unchanged Gemini frames.
"""

DOWN_REDRAW_PROMPT="""Redraw the TWO neutral source figures in Image 1 as the exact Gemini character in Image 2. Image 1 is the EDIT TARGET and exact body-pose/coordinate authority: two original knockdown frames, left tool27, right tool28, in one fixed 1536x768 two-column one-row layout. Image 2 is APPEARANCE ONLY. Image 3 is the same source poses with the real tonfa, only to explain wrist angles, forearm direction and gripping perspective; never draw its weapons.

Fully repaint each gray figure into Gemini. Follow the source head position, face direction, shoulder line, connected torso/hips, arm bends, wrist/hand positions, leg angles and boot endpoints exactly. Keep its native adult body size and the exact shared tile margins; do not recenter, scale, raise the head or copy the old Gemini knockdown pose. These are two distinct original poses, not copies of one drawing. Tool27 has both fists near the upper torso with one near-vertical wrist and one short horizontal forearm; tool28 has one fist extending up-right and the other at the end of the down-right forearm. Copy all occlusions from Image 1. Magenta rings are the checked visible fist/palm centers and cyan dots are wrists: place each bare hand on its ring and connect it to its own wrist. Both frames have exactly two visible hands. Do not move the head to make space for the fists.

Keep Gemini's full design from Image 2: adult slim athletic catgirl; long periwinkle-violet hair with pink-lavender ends, cat ears, twin side buns, ahoge, iridescent star clip, pink/amber eyes, navy cropped star bodice, very wide detached navy bell sleeves with pale ruffled cuffs and gold trim, short navy/white ruffled skirt, split coat tails and star charms, fluffy violet tail behind the pelvis, thigh star garter, folded white calf boots with navy toes and iridescent soles. Hair, sleeves, skirt and tail follow the exact source pose and gravity naturally without changing anatomical endpoints. Crisp clean cel shading and dark violet outlines, consistent details across both frames. Do not copy the original fighter's braid, original clothes or gray material.

Return the same 1536x768 two-column one-row sheet on uniform RGB128 gray. Complete figures fit their original tiles. No weapons, guide rings/dots/lines, text, grid, floor, contact shadow or effects. Head/shoulder/hip/ankle locations have no numerical annotations; follow the visible source anatomy rather than inventing measurements.
"""


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--inspect-only',action='store_true')
    args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    current={f:Image.open(NATIVE/f'{f:04d}.png').convert('RGBA') for f in FRAMES}
    initial_native_hashes={f:sha(NATIVE/f'{f:04d}.png') for f in FRAMES}
    for f in FRAMES:
        inspect_frame(f,current[f])
    inspect_closeups()
    if args.inspect_only:
        print(json.dumps({'inspections':[rel(OUT/f'inspect_{f:04d}_12x.png') for f in FRAMES]},ensure_ascii=False))
        return
    points=[]
    for f in FRAMES:
        alpha=source.world('skin/ft_body0000',f).getchannel('A')
        for h in LANDMARKS[f]['hands']:
            for key in ('fist_or_palm_center','wrist_center'):
                point=h[key]
                if not alpha.getpixel(tuple(point)):
                    raise ValueError(f'Point outside original skin: {f} {h["id"]} {key} {point}')
                points.append({'frame':f,'hand':h['id'],'field':key,'point':point,'original_skin_alpha':alpha.getpixel(tuple(point))})
    landmark_payload={'schema':1,'coordinate_space':'500x500 original IMG world','manual_annotation_uncertainty_px':2,
                      'annotation_method':'Manual visual annotation on original skin at 12x, with 30x fist closeups for hit right-side hands and both down frames. Compared with exact source tonfa and boxglove layers. No weapon centroids or inferred joint points.',
                      'frames':[dict(LANDMARKS[f],visually_checked_on=[rel(OUT/f'inspect_{f:04d}_12x.png'),rel(OUT/('inspect_0025_0026_right_fists_30x.png' if f<27 else f'inspect_{f:04d}_fists_30x.png'))]) for f in FRAMES],
                      'checked_original_skin_points':points,
                      'non_hand_landmarks':'Not localized; no shoulder, elbow, face or hip coordinates are fabricated.'}
    landmark_path=DESIGN/'hit_down_source_landmarks_checked.json'
    landmark_path.write_text(json.dumps(landmark_payload,ensure_ascii=False,indent=2)+'\n','utf-8')
    prompts=DESIGN/'hit_down_prompts'
    prompts.mkdir(parents=True,exist_ok=True)
    jobs=[]
    for ident,frames,motion in [('hit_hands_25_26',[25,26],'hit reaction'),('down_hands_27_28',[27,28],'knockdown')]:
        folder=OUT/ident
        folder.mkdir(exist_ok=True)
        directions={f:armed(f,'tonfa') for f in frames}
        exports={
            'target':grid(frames,current,folder/'target.png'),
            'target_marked':grid(frames,current,folder/'target_marked.png',mark=True),
            'source_neutral_tonfa':grid(frames,directions,folder/'source_neutral_tonfa.png'),
            'roi_candidates_preview':grid(frames,current,folder/'roi_candidates_preview.png',roi=True),
        }
        prompt_path=prompts/f'{ident}.txt'
        prompt=PROMPT.format(motion=motion,counts=', '.join(f'frame {f}: 2 visible hands' for f in frames))
        if 27 in frames:
            prompt+='\nFrame 27 has a local overlap: the checked image-left fist is next to the existing face. Keep the face/head artwork unchanged; only the corrected hand may newly occlude its edge as a foreground hand. Never move or redraw the face to make room.\n'
        prompt_path.write_text(prompt,'utf-8')
        jobs.append({'id':ident,'frames':frames,'native_slots':frames,'native_cell_mapping':[0,1],
                     'reference_size':list(SIZE),'cols':2,'rows':1,'crop':list(CROP),
                     'reference_edit_target':exports['target']['path'],
                     'reference_marked_target':exports['target_marked']['path'],
                     'reference_wrist_direction':exports['source_neutral_tonfa']['path'],
                     'reference_order':['target','target_marked','source_neutral_tonfa'],
                     'prompt':rel(prompt_path),'exports':exports,
                     'source_landmarks':[LANDMARKS[f] for f in frames],
                     'native_inputs':[{'frame':f,'path':rel(NATIVE/f'{f:04d}.png'),'sha256':sha(NATIVE/f'{f:04d}.png')} for f in frames],
                     'roi_candidates_status':'Manually reviewed search envelopes, not approved masks; verify final per-pixel boundaries against generated artwork.',
                     'roi_candidates':[{'frame':f,'coordinate_space':'500x500 original IMG world','regions':ROI_CANDIDATES[f],
                                        'protected_inside_envelopes':['head and facial features','hair unless newly occluded by corrected hand','bodice and torso','skirt/coat trim, actual thigh and leg pixels','tail'],
                                        'must_not_use_as_mask':'The polygon only bounds possible local repair. Manually choose hand/forearm/cuff pixels and old wrong-hand cleanup, preserving adjacent anatomy and costume.'} for f in frames],
                     'compositing_policy':'Only selected new hand/forearm/cuff pixels and required old-hand cleanup may replace current native art; all body/head/leg pixels outside that local selection remain byte-identical.',
                     'coordinate_policy':'One shared fixed 500x500 world crop and uniform affine for all four frames. No per-frame fitting, scaling or recentering.',
                     'source_visible_hand_count':[2,2]})
        if 27 in frames:
            jobs[-1]['known_constraint_conflicts']=[{'frame':27,'kind':'new_hand_overlaps_existing_face_edge',
                'description':'Source image-left palm (224,342) falls near the current Gemini face edge because existing body/head positioning differs from source. The source grip is checked, not shifted to avoid overlap. Do not alter head to resolve it; manually review foreground-hand occlusion before using this local repair.'}]
            neutral={f:source.neutral(f)[0] for f in frames}
            neutral_plain=grid(frames,neutral,folder/'neutral.png')
            neutral_anchors=grid(frames,neutral,folder/'neutral_anchors.png',mark=True)
            redraw_prompt=prompts/'down_pose_redraw.txt'
            redraw_prompt.write_text(DOWN_REDRAW_PROMPT,'utf-8')
            redraw={'id':'down_pose_redraw_27_28','frames':frames,'native_slots':frames,'native_cell_mapping':[0,1],
                    'reference_size':list(SIZE),'cols':2,'rows':1,'crop':list(CROP),
                    'reference_edit_target':neutral_anchors['path'],'reference_edit_target_plain':neutral_plain['path'],
                    'reference_appearance':rel(MASTER),'reference_appearance_sha256':sha(MASTER),
                    'reference_wrist_direction':exports['source_neutral_tonfa']['path'],
                    'reference_order':['neutral_anchors','Gemini_master','source_neutral_tonfa'],
                    'exports':{'neutral':neutral_plain,'neutral_anchors':neutral_anchors},'prompt':rel(redraw_prompt),
                    'source_landmarks':[LANDMARKS[f] for f in frames],
                    'non_hand_landmarks':{'head':None,'shoulders':None,'hips':None,'ankles':None},
                    'coordinate_policy':'Full repaint of exact original skin+shoes source anatomy. One shared fixed world crop, no body fitting or invented coordinate annotations.',
                    'reason':'Existing tool27 Gemini head/body pose conflicts with checked original weapon grip. Full source-pose redraw is separately prepared and does not replace local hand-edit prompts.',
                    'native_writes':False,'paid_calls':0}
            (DESIGN/'hit_down_pose_redraw_job.json').write_text(json.dumps(redraw,ensure_ascii=False,indent=2)+'\n','utf-8')
            jobs[-1]['pose_redraw_alternative']={'job':rel(DESIGN/'hit_down_pose_redraw_job.json'),'prompt':rel(redraw_prompt),
                                                  'reference_edit_target':neutral_anchors['path'],'reference_edit_target_plain':neutral_plain['path']}
    result={'schema':1,'jobs':jobs,'source_landmarks_path':rel(landmark_path),'source_landmarks_sha256':sha(landmark_path),
            'source_avatar_layers':source.SOURCES,'source_weapon_layers':weapon.WEAPON_SOURCES,
            'paid_calls':0,'native_writes':False,'game_writes':False,
            'validation':{'source_skin_point_count':len(points),'all_points_on_original_skin':True,'reference_sizes_checked':True}}
    for j in jobs:
        for e in j['exports'].values():
            if Image.open(ROOT/e['path']).size!=SIZE:
                raise ValueError(f'Unexpected output sheet size: {e["path"]}')
    if any(sha(NATIVE/f'{f:04d}.png')!=initial_native_hashes[f] for f in FRAMES):
        raise ValueError('Current native input changed while references were being prepared; rerun against the new current art.')
    result['validation']['native_hashes_unchanged']=True
    (DESIGN/'hit_down_hand_jobs.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps({'jobs':[j['id'] for j in jobs],'reference_size':list(SIZE),'world_crop':list(CROP),'checked_source_points':len(points),'paid_calls':0,'native_writes':False},ensure_ascii=False))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
