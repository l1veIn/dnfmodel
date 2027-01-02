"""Inverse sample and manually compose two hit-reaction hand edits.

Only writes hit_closeup_reports/boards/prepared_hit. No native/config/issues.
Shared crop affine only; anatomical masks are reviewed on the new art, not
copied from the preparation job's broad search envelopes.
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
JOBS=ROOT/'design/gemini_fighter/revision_v03/hit_closeup_jobs.json'
REPORTS=OUT/'hit_closeup_reports'
BOARDS=OUT/'boards/hit_closeup_inspect'
PREPARED=OUT/'prepared_hit'
FONT='C:/Windows/Fonts/consola.ttf'
KINDS=['none','tonfa','boxglove','gauntlet','claw','knuckle']
REVIEWS={
    25:{'raw_sha256':'322de6a9c2276bc1c4a3bfa0a9d772c335dd5ff0b1066fe20b986052ce3bfec9',
        'accepted':True,'status':'candidate_local_composition_pending_root_review',
        'candidate_hands_approx':[
            {'id':'visible_upper','palm':[266,315],'wrist':[262,316]},
            {'id':'visible_lower','palm':[265,331],'wrist':[265,328]}],
        'findings':['Exactly2 visible hands. Both old high fists are relocated; no guide colors were observed.',
                    'Upper forearm is a continuous crossed sleeve ending in a horizontal fist at the source upper socket.',
                    'Lower cuff lies below the source wrist mark; with the5 original weapons the descending sleeve continues into the socket and only the expected lower fingertips show. This coordinate difference is recorded rather than treated as an automatic2px failure.'],
        'weapons_checked':['tonfa','boxglove','gauntlet','claw','knuckle'],'user_approved':False},
    26:{'raw_sha256':'d420f2b58a0a58124784b0740049c5c4bee2b6827947047492bff4ce97aa004f',
        'accepted':True,'status':'candidate_local_composition_pending_root_review',
        'candidate_hands_approx':[
            {'id':'image_left','palm':[242,302],'wrist':[238,305]},
            {'id':'image_right','palm':[269,320],'wrist':[268,317]}],
        'findings':['Exactly2 visible hands. Chest-level fist remains near its source position with a continuous wrist/cuff.',
                    'Outward fist moves about8 native pixels inward from the old x277 hand; old outer fist/ruffle pixels are replaced by the generated background.',
                    'New bare-hand/cuff position differs by a few native pixels from manual source marks; actual5-weapon composites show a continuous socket and no second hand.'],
        'weapons_checked':['tonfa','boxglove','gauntlet','claw','knuckle'],'user_approved':False},
}
# These are manually traced unions of visible old/new distal-arm silhouettes,
# including old-hand cleanup. They are not the reference search polygons.
MASK_POLYGONS={
    25:[
        [[247,308],[251,308],[253,310],[258,311],[264,312],[268,312],[270,314],[270,317],[267,319],[263,319],[260,319],[256,319],[251,318],[247,316],[246,312]],
        [[261,306],[265,306],[268,306],[270,308],[271,310],[270,312],[267,314],[263,314],[260,311]],
        [[263,316],[267,316],[268,320],[268,324],[269,327],[269,331],[268,333],[262,333],[260,331],[261,327],[262,324],[260,323],[260,320]],
        [[259,321],[262,321],[263,323],[262,325],[260,327],[259,327],[258,325],[258,323]],
    ],
    26:[
        [[239,298],[244,298],[247,300],[247,304],[244,306],[240,307],[238,306],[237,305],[238,302]],
        [[262,307],[266,307],[270,309],[274,311],[278,312],[281,315],[282,318],[282,322],[279,324],[275,324],[272,323],[270,325],[266,325],[263,323],[262,320],[261,317],[261,313]],
        [[267,306],[270,307],[274,309],[278,311],[279,314],[275,315],[270,312],[266,310]],
    ],
}
# One old distal-sleeve outline pixel becomes disconnected after the new arm
# bends inward; it is deliberately cleared from the generated background.
MASK_PIXELS={26:[[268,306]]}


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def rel(path):return Path(path).relative_to(ROOT).as_posix()
def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n','utf-8')


def inverse(job):
    raw_path=ROOT/job['raw_path'];raw=Image.open(raw_path).convert('RGB')
    rw,rh=job['reference_size'];crop=job['crop']
    scale=min(raw.width/rw,raw.height/rh)
    pad=[(raw.width-rw*scale)/2,(raw.height-rh*scale)/2]
    q=rw*scale/(crop[2]-crop[0])
    assert abs(q-rh*scale/(crop[3]-crop[1]))<1e-6
    rgba,matte=pilot.gray_matte(raw)
    affine=(q,0,pad[0]-q*crop[0],0,q,pad[1]-q*crop[1])
    im=pilot.transformed_cell(rgba,affine)
    path=REPORTS/'inverse'/f'{job["frames"][0]:04d}.png'
    path.parent.mkdir(parents=True,exist_ok=True);im.save(path)
    return im,{'raw':rel(raw_path),'raw_sha256':sha(raw_path),'raw_size':list(raw.size),
               'world_crop':crop,'reference_size':[rw,rh],'uniform_scale':q,'world_to_raw_affine':list(affine),
               'outer_padding':pad,'per_frame_fit':False,'local_warp':False,'palette_quantization':False,
               'grade_or_outline_pass':False,'matte':matte,'expected_foreground_at_crop_edge':True,
               'inverse_path':rel(path),'inverse_sha256':sha(path)}


def armed(image,frame,kind):
    im=image.copy()
    if kind!='none':
        for layer in pilot.WEAPON_ROWS[kind]['layers']:im.alpha_composite(pilot.weapon_world(kind,layer,frame))
    return im


def original(frame,kind):
    return armed(source.neutral(frame)[0],frame,kind)


def board(frame,baseline,edited,hands,kind,guides=True,candidate=None):
    crop=(238,300,282,339) if frame==25 else (225,295,285,332)
    z=16 if frame==25 else 12
    w,h=(crop[2]-crop[0])*z,(crop[3]-crop[1])*z
    variants=[(baseline,'V02'),(edited,'RAW INVERSE')]
    if candidate is not None:variants.append((candidate,'LOCAL COMPOSITE'))
    variants.append((None,'SOURCE SKIN/SHOES'))
    page=Image.new('RGB',(w*len(variants),h+60),(112,115,123));pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,16)
    for col,(im,label) in enumerate(variants):
        shown=original(frame,kind) if im is None else armed(im,frame,kind)
        bg=Image.new('RGBA',(crop[2]-crop[0],crop[3]-crop[1]),(112,115,123,255));bg.alpha_composite(shown.crop(crop))
        x=col*w;page.paste(bg.convert('RGB').resize((w,h),Image.Resampling.NEAREST),(x,60))
        pen.text((x+3,2),f'{frame} {kind}: {label}',font=font,fill='white')
        if guides:
            for wx in range(crop[0],crop[2]+1):
                if wx%5==0:
                    xx=x+(wx-crop[0])*z;pen.line((xx,60,xx,h+60),fill=(75,82,95))
                    pen.text((xx+1,25),str(wx),font=font,fill=(230,225,150))
            for wy in range(crop[1],crop[3]+1):
                if wy%5==0:
                    yy=60+(wy-crop[1])*z;pen.line((x,yy,x+w,yy),fill=(75,82,95))
                    pen.text((x+1,yy),str(wy),font=font,fill=(230,225,150))
            for hand in hands:
                for key,color,r in [('fist_or_palm_center',(255,0,255),10),('wrist_center',(0,235,255),5)]:
                    px,py=hand[key];px=x+(px-crop[0])*z;py=60+(py-crop[1])*z
                    pen.ellipse((px-r,py-r,px+r,py+r),outline=color,width=2)
    path=BOARDS/f'{frame:04d}_{kind}{"_composed" if candidate is not None else ""}{"" if guides else "_clean"}.png'
    page.save(path);return {'path':rel(path),'sha256':sha(path),'crop':list(crop),'scale':z,'guides':guides}


def matrix(frame,baseline,edited,candidate=None):
    crop=(225,295,285,340);z=8;w,h=60*z,45*z
    variants=[(baseline,'V02'),(edited,'RAW')]
    if candidate is not None:variants.append((candidate,'COMPOSITE'))
    variants.append((None,'SOURCE'))
    page=Image.new('RGB',(w*len(KINDS),(h+25)*len(variants)),(112,115,123));pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,17)
    for row,(im,label) in enumerate(variants):
        for col,kind in enumerate(KINDS):
            shown=original(frame,kind) if im is None else armed(im,frame,kind)
            bg=Image.new('RGBA',(60,45),(112,115,123,255));bg.alpha_composite(shown.crop(crop))
            x,y=col*w,row*(h+25);page.paste(bg.convert('RGB').resize((w,h),Image.Resampling.NEAREST),(x,y+25))
            pen.text((x+2,y+2),f'{frame} {label}: {kind}',font=font,fill='white')
    path=BOARDS/f'{frame:04d}_weapon_matrix{"_composed" if candidate is not None else ""}.png'
    page.save(path);return {'path':rel(path),'sha256':sha(path),'crop':list(crop),'scale':z}


def compose(frame,base,edit):
    mask=Image.new('L',(500,500));pen=ImageDraw.Draw(mask)
    for polygon in MASK_POLYGONS[frame]:pen.polygon([tuple(p) for p in polygon],fill=255)
    for point in MASK_PIXELS.get(frame,[]):pen.point(tuple(point),fill=255)
    candidate=Image.composite(edit,base,mask)
    a,b,m=np.asarray(base),np.asarray(candidate),np.asarray(mask)>0
    assert np.array_equal(a[~m],b[~m])
    protected={25:{'head':(200,250,282,300),'exposed_shoulder':(243,297,250,305),
                   'exposed_abdomen':(249,320,258,322),'legs_below_hand':(0,334,500,500)},
               26:{'head':(200,250,282,296),'exposed_shoulder':(230,297,235,301),
                   'exposed_abdomen':(247,314,258,320),'legs_below_hand':(0,330,500,500)}}[frame]
    checks={}
    for name,(x0,y0,x1,y1) in protected.items():
        changed=int(np.any(a[y0:y1,x0:x1]!=b[y0:y1,x0:x1],axis=-1).sum())
        if changed:raise ValueError(f'{frame}: protected visible {name} changed')
        checks[name]={'roi':[x0,y0,x1,y1],'rgba_changed_pixels':changed}
    path=PREPARED/f'{frame:04d}.png';candidate.save(path)
    mp=REPORTS/'masks'/f'{frame:04d}.png';mp.parent.mkdir(parents=True,exist_ok=True);mask.save(mp)
    return candidate,{'path':rel(path),'sha256':sha(path),'mask':rel(mp),'mask_sha256':sha(mp),
                      'manual_polygons':MASK_POLYGONS[frame],'mask_is_reference_roi_envelope':False,
                      'manual_cleanup_pixels':MASK_PIXELS.get(frame,[]),
                      'changed_native_pixels':int(np.any(a!=b,axis=-1).sum()),'outside_mask_rgba_exact':True,
                      'protected_visible_region_checks':checks,'new_arm_occlusion_only_within_manual_mask':True}


def mask_board(frame,base,edit,candidate):
    crop=(230,295,285,338);z=14;w,h=55*z,43*z
    mask=Image.open(REPORTS/'masks'/f'{frame:04d}.png')
    overlay=base.copy();color=Image.new('RGBA',(500,500),(255,205,0,90))
    overlay.alpha_composite(Image.composite(color,Image.new('RGBA',(500,500)),mask))
    page=Image.new('RGB',(w*4,h+30),(112,115,123));pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,17)
    for i,(im,label) in enumerate([(base,'V02'),(edit,'GENERATED INVERSE'),(candidate,'LOCAL COMPOSITE'),(overlay,'MANUAL ARM/CUFF/CLEANUP MASK')]):
        bg=Image.new('RGBA',(55,43),(112,115,123,255));bg.alpha_composite(im.crop(crop))
        page.paste(bg.convert('RGB').resize((w,h),Image.Resampling.NEAREST),(i*w,30))
        pen.text((i*w+3,3),f'{frame} {label}',font=font,fill='white')
    path=BOARDS/f'{frame:04d}_mask_comparison.png';page.save(path)
    return {'path':rel(path),'sha256':sha(path),'crop':list(crop),'scale':z}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--inspect',action='store_true');args=parser.parse_args()
    for p in [REPORTS,BOARDS,PREPARED]:p.mkdir(parents=True,exist_ok=True)
    jobs=json.loads(JOBS.read_text('utf-8'))['jobs'];records=[]
    for job in jobs:
        f=job['frames'][0];bp=ROOT/job['native_input']['path'];before=sha(bp)
        if before!=job['native_input']['sha256']:raise ValueError(f'{f}: baseline changed')
        base=Image.open(bp).convert('RGBA');edit,trace=inverse(job)
        review=REVIEWS.get(f);matches=bool(review and review['raw_sha256']==trace['raw_sha256'])
        accepted=bool(matches and review.get('accepted') and f in MASK_POLYGONS and not args.inspect)
        candidate,composition=compose(f,base,edit) if accepted else (None,None)
        hands=job['source_landmarks'][0]['hands']
        boards=[board(f,base,edit,hands,k,g,candidate) for k in KINDS for g in [True,False]]
        boards.append(matrix(f,base,edit,candidate))
        if candidate is not None:boards.append(mask_board(f,base,edit,candidate))
        if sha(bp)!=before:raise ValueError(f'{f}: baseline mutated during processing')
        records.append({'frame':f,'baseline_path':rel(bp),'baseline_sha256':before,'inverse_sampling':trace,
                        'review_matches_raw':matches,'review':review if matches else None,'expected_visible_hands':2,
                        'source_hands':hands,'accepted_for_composition':accepted,'composition':composition,'boards':boards})
    report={'schema':1,'status':'reviewed' if all(r['review_matches_raw'] for r in records) else 'pending_manual_review',
            'source_uncertainty_native_px':2,'candidate_uncertainty_native_px':2,
            'policy':'Manual coordinates are approximate observations, not a hard2px gate. Judge true wrist/fist/forearm connection and all5 fixed original weapon layers. Reject detached wrists, extra hands, leaked guides, and unresolved old-hand pixels. No local warp or full rectangle replacement.',
            'frames':records,'native_writes':False,'config_writes':False,'issue_writes':False,'package_writes':False}
    rp=REPORTS/'composition.json';save(rp,report)
    old=PREPARED/'manifest.json'
    prior=json.loads(old.read_text('utf-8')) if old.exists() else {}
    existing={r['frame']:r for r in prior.get('frames',[]) if isinstance(r,dict) and 'frame'in r}
    for r in records:
        if r['accepted_for_composition']:existing[r['frame']]={'frame':r['frame'],**r['composition'],'review_report':rel(rp)}
    save(PREPARED/'manifest.json',{'schema':1,'status':'partial_local_composites' if existing else 'no_accepted_composites',
         'frames':[existing[f] for f in sorted(existing)],'png_count':len(existing),'source_report':rel(rp),
         'native_writes':False,'config_writes':False,'issue_writes':False,'user_approved':False})
    print(json.dumps({'status':report['status'],'accepted_frames':[r['frame'] for r in records if r['accepted_for_composition']],'report':rel(rp)}))


if __name__=='__main__':main()
