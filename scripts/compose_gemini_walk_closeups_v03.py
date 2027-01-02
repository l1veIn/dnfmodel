"""Inverse-sample and locally compose reviewed single-frame walk arm edits.

The fixed reference crop is the only sampling transform. Broad reference ROI
envelopes are not masks; only manually traced arm/cuff/old-hand regions may
replace v02 pixels. Never writes native/config/issues/packages.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image,ImageDraw,ImageFont

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import render_gemini_pilot as pilot
import prepare_gemini_neutral_refs as source

OUT=ROOT/'output/gemini_fighter_v03'
JOBS=ROOT/'design/gemini_fighter/revision_v03/walk_closeup_jobs.json'
REPORTS=OUT/'walk_closeup_reports'
BOARDS=OUT/'boards/walk_closeup_inspect'
FONT='C:/Windows/Fonts/consola.ttf'
KINDS=['none','boxglove','gauntlet','claw','knuckle','tonfa']
RAW_HASHES={
    9:'5dfe92f1a525a97650893045a711d824df593abb7912386cb89559a6783f8131',
    10:'2f0c3a98d9e552f656e08f5c7bfa5249f8a0390b5f67c37e1d0d9cbba6d6791c',
    11:'97d2213cc39157c8e14300b44ecc090643221f97e7d38447943514a39ce0ec6d',
    12:'9a652d62db758624b2437a72473073f401d62e3ad471bc263a4c87da45f6aaac',
    13:'6feda87a1bc7c281e02d04da4f99ed993c2edb9c4c81661f1787c1351e3bd61b',
    14:'87f2652335ef33dbbf72532865741d3d67a0214b544d8bced029c324c9d32156',
    15:'db605e6bd5ed12aaff6a52b36f33b71b6fd9ba80c52723b57725947c76872707',
    16:'b49fe3edda384793dce893b6020cbfc811457975d3b85ef0026e6194866b5061',
}
REVIEW_NOTES={
    9:'Both hands are connected through their own cuffs. Approximate palms (236,327)/(271,323) are near manual source targets. All five original weapon overlays cover the hands without the former low hanging-fist leak.',
    10:'Both corrected palms/wrists are close to the manual source points; sleeve connections are continuous. All five weapon overlays remove the former exposed hand below the image-left glove.',
    11:'Use ONLY image-left lower arm from the two-hand closeup. Its lowered cuff/fist is covered by all five weapons. The closeup right fist remains too far right and is explicitly rejected; use the separately repainted right11 crop instead.',
    12:'One new visible hand and connected diagonal forearm. Its wrist/palm follow source orientation, all five weapons cover it. Preserve skirt-under thigh pixels: they are not an extra rear hand.',
    13:'One connected closed fist, no baked reference rings. Palm is approximately (260,325) versus source (258,324); the +/-2 source/new measurement uncertainty and clean five-weapon coverage permit review composition.',
    14:'One connected wrist/fist on the source pose, all five weapons cover it. Keep original skirt-under leg pixels rather than treating skin color as a second hand.',
    15:'Both new closed fists and cuffs align visually with the source grips and all five weapons. A lower skirt-under skin patch is conservatively protected as rear thigh, after independent anatomy review found no separate old cuff/wrist/fingers.',
    16:'Both connected fists now occupy their weapon grips. All five weapons cover the formerly left-displaced image-left fist; no independent duplicate hand remains in the selected arm regions.',
}
REVIEWS={f:{'raw_sha256':RAW_HASHES[f],'accepted':True,'generated_measurement_uncertainty_native_px':2,
            'notes':REVIEW_NOTES[f],'five_weapon_raw_visual_review':{k:'acceptable' for k in KINDS if k!='none'}} for f in RAW_HASHES}
REVIEWS[11]['five_weapon_raw_visual_review']={k:'Selected image-left arm acceptable; raw right arm rejected and replaced by separate right11 repaint.' for k in KINDS if k!='none'}

# Traced on actual old/new sleeve, cuff and hand outlines, not copied from the
# preparation search envelopes. Deliberately avoid torso, hair outside the
# local sleeve boundary and actual legs under the skirt.
MASK_POLYGONS={
    9:[[[237,310],[242,309],[244,317],[245,322],[242,325],[241,329],[238,333],[231,334],[229,331],[230,326],[228,323],[228,320],[231,318],[235,316]],
       [[260,310],[265,312],[269,314],[272,317],[273,320],[277,321],[278,325],[275,329],[270,329],[267,326],[264,324],[262,321]]],
    10:[[[240,310],[246,310],[249,319],[249,324],[248,329],[245,336],[237,336],[236,331],[237,326],[233,324],[233,321],[236,318],[239,317]],
        [[260,310],[266,311],[270,314],[273,318],[277,320],[279,323],[278,327],[274,329],[269,327],[266,324],[263,322]]],
    11:[[[242,310],[249,311],[252,321],[253,325],[252,330],[250,336],[244,337],[241,333],[242,327],[238,326],[238,323],[241,319]]],
    12:[[[243,309],[248,310],[253,314],[256,317],[261,320],[262,324],[260,328],[255,328],[251,326],[247,327],[243,327],[241,324],[240,320],[242,316]]],
    13:[[[243,309],[248,310],[252,314],[256,317],[261,320],[265,324],[265,327],[261,329],[257,329],[254,326],[249,326],[246,328],[244,327],[242,322]]],
    14:[[[242,309],[247,310],[250,314],[253,317],[258,320],[261,323],[259,327],[256,329],[251,327],[247,327],[243,328],[240,325],[239,320]]],
    15:[[[242,311],[248,312],[250,318],[251,322],[251,326],[248,328],[244,327],[240,325],[238,324],[239,319],[241,317]],
        [[259,310],[264,311],[268,315],[269,320],[270,324],[266,327],[261,326],[258,323],[258,317]]],
    16:[[[235,310],[243,310],[247,318],[247,324],[245,328],[241,333],[235,335],[229,335],[227,332],[228,327],[228,322],[231,319],[234,316]],
        [[260,310],[266,311],[270,314],[273,318],[277,320],[279,323],[278,327],[274,329],[269,327],[266,324],[263,322]]],
}
PROTECTED_RECTANGLES={12:[[240,329,270,345]],13:[[245,330,270,345]],
                      14:[[240,330,270,345]],15:[[247,328,254,336]]}
RIGHT11={'raw_sha256':'ca1159c0fa14220c822954dff76946f420a0aef25aa8bd333cc05bb3d0992fe3',
         'accepted':True,'approximate_generated_palm':[265,324],'source_palm':[263,323],
         'measurement_uncertainty_native_px':2,
         'note':'Single-fist repaint moved the hand inward. The palm is slightly right/down of the manual target but all five weapon overlays cover it cleanly; cuff/forearm reconnect. Old right fist and cuff edge are cleared by the actual-outline selection.',
         'polygons':[[[259,312],[264,312],[269,315],[273,318],[275,321],[275,326],[271,329],[265,328],[261,324],[259,320]]]}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rel(path):
    return Path(path).relative_to(ROOT).as_posix()


def inverse(job):
    raw_path=ROOT/job['raw_path']
    raw=Image.open(raw_path).convert('RGB')
    rw,rh=job['reference_size']
    crop=job['crop']
    scale=min(raw.width/rw,raw.height/rh)
    pad=[(raw.width-rw*scale)/2,(raw.height-rh*scale)/2]
    q=rw*scale/(crop[2]-crop[0])
    assert abs(q-rh*scale/(crop[3]-crop[1]))<1e-6
    cell,matte=pilot.gray_matte(raw)
    # Border foreground is expected: this is a local crop through hair/legs.
    affine=(q,0,pad[0]-q*crop[0],0,q,pad[1]-q*crop[1])
    image=pilot.transformed_cell(cell,affine)
    frame=job['frames'][0]
    path=REPORTS/'inverse'/f'{job["id"]}.png'
    path.parent.mkdir(parents=True,exist_ok=True)
    image.save(path)
    return image,{'raw':rel(raw_path),'raw_sha256':sha(raw_path),'raw_size':list(raw.size),
                  'reference_size':[rw,rh],'world_crop':crop,'world_to_raw_affine':list(affine),
                  'uniform_scale':q,'outer_padding':pad,'per_frame_fit':False,'local_warp':False,
                  'palette_quantization':False,'grade_or_outline_pass':False,
                  'matte':matte,'expected_foreground_at_crop_edge':True,
                  'inverse_path':rel(path),'inverse_sha256':sha(path)}


def armed(image,frame,kind):
    image=image.copy()
    if kind!='none':
        for layer in pilot.WEAPON_ROWS[kind]['layers']:
            image.alpha_composite(pilot.weapon_world(kind,layer,frame))
    return image


def hand_board(frame,baseline,edited,hands,kind,guides=True,candidate=None):
    crop=(225,302,282,339)
    zoom=14
    tile=((crop[2]-crop[0])*zoom,(crop[3]-crop[1])*zoom)
    rows=[(baseline,'V02 BASELINE'),(edited,'RAW INVERSE: NOT COMPOSED')]
    if candidate is not None:
        rows.append((candidate,'LOCAL COMPOSITE'))
    rows.append((source.composite(frame,source.ORDER),'ORIGINAL SOURCE'))
    page=Image.new('RGB',(tile[0]*len(rows),tile[1]+64),(112,115,123))
    pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,18)
    for col,(im,label) in enumerate(rows):
        shown=pilot.official_armed(frame,kind) if col==len(rows)-1 and kind!='none' else armed(im,frame,kind)
        bg=Image.new('RGBA',(crop[2]-crop[0],crop[3]-crop[1]),(112,115,123,255))
        bg.alpha_composite(shown.crop(crop))
        x0=col*tile[0]
        page.paste(bg.convert('RGB').resize(tile,Image.Resampling.NEAREST),(x0,64))
        pen.text((x0+4,3),f'{frame} / {kind} / {label}',font=font,fill='white')
        if guides:
            for wx in range(225,283,5):
                xx=x0+(wx-crop[0])*zoom
                pen.line((xx,64,xx,page.height),fill=(85,87,95))
                pen.text((xx+1,27),str(wx),font=font,fill=(210,210,210))
            for wy in range(305,340,5):
                yy=64+(wy-crop[1])*zoom
                pen.line((x0,yy,x0+tile[0],yy),fill=(85,87,95))
                pen.text((x0+1,yy),str(wy),font=font,fill=(210,210,210))
            for hand in hands:
                for key,color,r in [('fist_or_palm_center',(255,0,255),11),('wrist_center',(0,235,255),6)]:
                    x,y=hand[key]
                    x,y=x0+(x-crop[0])*zoom,64+(y-crop[1])*zoom
                    pen.ellipse((x-r,y-r,x+r,y+r),outline=color,width=3)
    suffix='_composed' if candidate is not None else ''
    path=BOARDS/f'{frame:04d}_{kind}{suffix}{"" if guides else "_clean"}.png'
    path.parent.mkdir(parents=True,exist_ok=True)
    page.save(path)
    return rel(path)


def matrix(frame,baseline,edited,candidate=None):
    crop=(225,302,282,339)
    zoom=8
    tw,th=(crop[2]-crop[0])*zoom,(crop[3]-crop[1])*zoom
    rows=[(baseline,'V02'),(edited,'RAW')]
    if candidate is not None:
        rows.append((candidate,'COMPOSITE'))
    rows.append((None,'SOURCE'))
    page=Image.new('RGB',(tw*len(KINDS),(th+25)*len(rows)),(112,115,123))
    pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,17)
    for row,(im,label) in enumerate(rows):
        for col,kind in enumerate(KINDS):
            if im is None:
                shown=pilot.official_armed(frame,kind) if kind!='none' else source.composite(frame,source.ORDER)
            else:
                shown=armed(im,frame,kind)
            bg=Image.new('RGBA',(crop[2]-crop[0],crop[3]-crop[1]),(112,115,123,255))
            bg.alpha_composite(shown.crop(crop))
            x,y=col*tw,row*(th+25)
            page.paste(bg.convert('RGB').resize((tw,th),Image.Resampling.NEAREST),(x,y+25))
            pen.text((x+3,y+2),f'{frame} {label} / {kind}',font=font,fill='white')
    path=BOARDS/f'{frame:04d}_weapon_matrix{"_composed" if candidate is not None else ""}.png'
    page.save(path)
    return rel(path)


def compose(frame,baseline,edits):
    mask=Image.new('L',(500,500))
    result=baseline.copy()
    component_records=[]
    for image,polygons,label in edits:
        component_mask=Image.new('L',(500,500))
        pen=ImageDraw.Draw(component_mask)
        for polygon in polygons:
            pen.polygon([tuple(p) for p in polygon],fill=255)
        for rect in PROTECTED_RECTANGLES.get(frame,[]):
            pen.rectangle(tuple(rect),fill=0)
        result=Image.composite(image,result,component_mask)
        mask=Image.fromarray(np.maximum(np.asarray(mask),np.asarray(component_mask)),'L')
        component_records.append({'label':label,'manual_polygons':polygons})
    a,b,m=np.asarray(baseline),np.asarray(result),np.asarray(mask)>0
    assert np.array_equal(a[~m],b[~m])
    path=OUT/'prepared_walk'/f'{frame:04d}.png'
    path.parent.mkdir(parents=True,exist_ok=True)
    result.save(path)
    mask_path=REPORTS/'masks'/f'{frame:04d}.png'
    mask_path.parent.mkdir(parents=True,exist_ok=True)
    mask.save(mask_path)
    return result,{'path':rel(path),'sha256':sha(path),'mask':rel(mask_path),'mask_sha256':sha(mask_path),
                   'components':component_records,'protected_rectangles':PROTECTED_RECTANGLES.get(frame,[]),'mask_is_roi_envelope':False,
                   'changed_native_pixels':int(np.any(a!=b,axis=2).sum()),'unchanged_outside_mask':True,
                   'head_body_legs_not_replaced':True}


def final_contact(records):
    page=Image.new('RGB',(1536,800),(112,115,123))
    pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,18)
    for i,r in enumerate(records):
        if not r['accepted_for_composition']:
            continue
        im=Image.open(ROOT/r['composition']['path']).convert('RGBA')
        tile=im.crop((180,235,345,400)).resize((384,384),Image.Resampling.NEAREST)
        x,y=i%4*384,i//4*400
        page.paste(tile,(x,y+16),tile)
        pen.text((x+4,y),str(r['frame']),font=font,fill='white')
    path=BOARDS/'prepared_walk_contact.png'
    page.save(path)
    return rel(path)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--frames',type=int,nargs='+',default=list(range(9,17)))
    args=parser.parse_args()
    jobs=[j for j in json.loads(JOBS.read_text('utf-8'))['jobs'] if j['frames'][0] in args.frames and (ROOT/j['raw_path']).is_file()]
    REPORTS.mkdir(parents=True,exist_ok=True)
    BOARDS.mkdir(parents=True,exist_ok=True)
    records=[]
    for job in jobs:
        f=job['frames'][0]
        base_path=ROOT/job['native_input']['path']
        before=sha(base_path)
        baseline=Image.open(base_path).convert('RGBA')
        edited,trace=inverse(job)
        review=REVIEWS.get(f)
        matches=bool(review and review['raw_sha256']==trace['raw_sha256'])
        accepted=bool(matches and review.get('accepted') and f in MASK_POLYGONS)
        candidate=None
        composition=None
        supplemental=None
        if accepted:
            edits=[(edited,MASK_POLYGONS[f],'closeup_selected_lower_arm')]
            if f==11:
                right_job=json.loads((REPORTS/'right11_refs/job.json').read_text('utf-8'))
                right_job['raw_path']='output/gemini_fighter_v03/raw/walk_right11_fix.png'
                right_image,right_trace=inverse(right_job)
                right_match=right_trace['raw_sha256']==RIGHT11['raw_sha256']
                supplemental={'inverse_sampling':right_trace,'review':RIGHT11 if right_match else None,'accepted':bool(right_match and RIGHT11['accepted'])}
                if supplemental['accepted']:
                    edits.append((right_image,RIGHT11['polygons'],'single_right_forearm_repaint'))
            candidate,composition=compose(f,baseline,edits)
        hands=job['source_landmarks'][0]['hands']
        boards=[hand_board(f,baseline,edited,hands,kind,guides,candidate) for kind in KINDS for guides in (True,False)]
        boards.append(matrix(f,baseline,edited,candidate))
        if sha(base_path)!=before:
            raise ValueError(f'Baseline {f} changed during preparation')
        records.append({'frame':f,'baseline':rel(base_path),'baseline_sha256':before,'inverse_sampling':trace,
                        'review':review if matches else None,'review_matches_raw':matches,
                        'expected_visible_hand_count':job['expected_visible_hand_count'],
                        'checked_source_hands':hands,'accepted_for_composition':accepted,
                        'supplemental_right11':supplemental,
                        'all_hands_repaired':bool(accepted and (f!=11 or supplemental and supplemental['accepted'])),
                        'composition':composition,'boards':boards})
    report={'schema':1,'status':'reviewed' if all(r['review_matches_raw'] for r in records) else 'pending_manual_review',
            'frames':records,'source_uncertainty_native_px':2,
            'acceptance_policy':'Source marks are manual +/-2 px observations, not a hard automated precision threshold. Review actual fist/wrist/forearm construction, number of visible hands, clean old-hand removal and all five original weapons. No local warp, per-frame fitting or full-frame replacement.',
            'native_writes':False,'config_writes':False,'issue_writes':False,'package_writes':False}
    report['final_contact']=final_contact(records)
    report['leg_anatomy_note']='Frames12 and15 skirt-under skin was independently rechecked for thigh continuity and protected. Frame15(248..252,328..334) has no reliably separate cuff/wrist/finger chain; it is not deleted as an old hand.'
    report['mask_scope']='Manual local sleeve/forearm/cuff/fist selections, including old-arm silhouette cleanup where certain. All RGBA bytes outside the union mask match v02 exactly; protected leg/garment rectangles are explicitly excluded.'
    path=REPORTS/'composition.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n','utf-8')
    prepared=OUT/'prepared_walk'
    prepared.mkdir(exist_ok=True)
    existing_path=prepared/'manifest.json'
    old=json.loads(existing_path.read_text('utf-8')) if existing_path.is_file() else {}
    existing={r['frame']:r for r in old.get('frames',[]) if isinstance(r,dict) and 'frame' in r}
    for r in records:
        if r['accepted_for_composition']:
            existing[r['frame']]={'frame':r['frame'],**r['composition'],'all_hands_repaired':r['all_hands_repaired'],'review_report':rel(path)}
    manifest={'schema':1,'status':'partial_local_composites' if existing else 'no_accepted_composites',
              'frames':[existing[f] for f in sorted(existing)],'png_count':len(existing),
              'source_report':rel(path),'native_writes':False,'config_writes':False,'issue_writes':False,
              'full_walk_cycle_approved':False}
    existing_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps({'frames':[r['frame'] for r in records],'status':report['status'],
                      'accepted_frames':[r['frame'] for r in records if r['accepted_for_composition']],
                      'report':rel(path)},ensure_ascii=False))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
