"""Review fixed-affine hit hand edits before any local composition.

No native/config/issue/package writes. Rejected anatomy is never relocated by
code, and broad reference ROI candidates are never promoted to actual masks.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import render_gemini_pilot as pilot
import prepare_gemini_neutral_refs as source

OUT=ROOT/'output/gemini_fighter_v03'
JOBS=ROOT/'design/gemini_fighter/revision_v03/hit_down_hand_jobs.json'
FONT='C:/Windows/Fonts/consola.ttf'
CHECKED_RAW_SHA256='883e4ecb9a40436016923270deca03e726938c9192fe9417d93b4080a967d19b'
CHECKS={
    25:{'accepted':False,'measurement_uncertainty_native_px':2,
        'hands':[
            {'id':'visible_upper','approximate_generated_palm':[266,310],'source_palm':[266,315],
             'approximate_palm_error':[0,-5],'palm_within_2px':False,
             'source_wrist':[261,316],'wrist_observation':'The new cuff/wrist remains above the checked wrist; exact generated wrist center is not claimed.'},
            {'id':'visible_lower','approximate_generated_palm':[263,325],'source_palm':[265,330],
             'approximate_palm_error':[-2,-5],'palm_within_2px':False,
             'source_wrist':[265,324],'wrist_observation':'The hand is above its intended endpoint, with a cuff below it; the apparent connection does not override the failed palm position.'},
        ],
        'rejection':'Both newly drawn fists remain about 5 native pixels too high. A local mask cannot correct those anatomical endpoints, and code relocation/deformation is prohibited.'},
    26:{'accepted':False,'measurement_uncertainty_native_px':2,
        'hands':[
            {'id':'image_left','approximate_generated_palm':[244,303],'source_palm':[243,302],
             'approximate_palm_error':[1,1],'palm_within_2px':True,
             'source_wrist':[238,305],'approximate_generated_wrist':[241,305],
             'wrist_observation':'Palm is close, but bare-wrist/cuff connection appears roughly 3 px right of source. Not independently accepted as a clean source-wrist match.'},
            {'id':'image_right','approximate_generated_palm':[276,318],'source_palm':[267,319],
             'approximate_palm_error':[9,-1],'palm_within_2px':False,
             'source_wrist':[265,315],'approximate_generated_wrist':[273,316],
             'wrist_observation':'Fist and wrist remain far right of source; weapon gold guard overlaps the sleeve, not the intended bare hand.'},
        ],
        'rejection':'The image-right fist remains about 9 native pixels too far right. Image-left palm proximity is insufficient to pass the two-hand frame or justify a partial unreviewed sleeve mask.'},
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rel(path):
    return Path(path).relative_to(ROOT).as_posix()


def inverse(job):
    raw_path=OUT/'raw'/f'{job["id"]}.png'
    raw=Image.open(raw_path).convert('RGB')
    rw,rh=job['reference_size']
    crop=job['crop']
    scale=min(raw.width/rw,raw.height/rh)
    pad=[(raw.width-rw*scale)/2,(raw.height-rh*scale)/2]
    cw,ch=rw/job['cols'],rh/job['rows']
    q=cw*scale/(crop[2]-crop[0])
    assert abs(q-ch*scale/(crop[3]-crop[1]))<1e-6
    images,records={},[]
    for k,frame in enumerate(job['frames']):
        left,top=pad[0]+k%job['cols']*cw*scale,pad[1]+k//job['cols']*ch*scale
        enclosure=[math.floor(left),math.floor(top),math.ceil(left+cw*scale),math.ceil(top+ch*scale)]
        cell,matte=pilot.gray_matte(raw.crop(enclosure))
        if matte['edge_touch']:
            raise ValueError(f'{frame}: generated foreground touches tile edge')
        affine=(q,0,left-q*crop[0]-enclosure[0],0,q,top-q*crop[1]-enclosure[1])
        image=pilot.transformed_cell(cell,affine)
        path=OUT/'staged'/job['id']/f'{frame:04d}.png'
        path.parent.mkdir(parents=True,exist_ok=True)
        image.save(path)
        images[frame]=image
        records.append({'frame':frame,'raw_enclosure':enclosure,'world_to_cell_affine':list(affine),
                        'matte':matte,'staged_path':rel(path),'staged_sha256':sha(path)})
    return images,{'job':job['id'],'raw':rel(raw_path),'raw_sha256':sha(raw_path),'raw_size':list(raw.size),
                   'reference_size':[rw,rh],'world_crop':crop,'uniform_scale':q,'outer_padding':pad,
                   'per_frame_fit':False,'local_warp':False,'grade_or_outline_pass':False,
                   'palette_quantization':False,'records':records}


def armed(image,frame,kind):
    image=image.copy()
    if kind!='none':
        for layer in pilot.WEAPON_ROWS[kind]['layers']:
            image.alpha_composite(pilot.weapon_world(kind,layer,frame))
    return image


def board(frame,baseline,edited,hands,kind,guides):
    crop=(225,294,286,338)
    zoom=16
    tile=((crop[2]-crop[0])*zoom,(crop[3]-crop[1])*zoom)
    page=Image.new('RGB',(tile[0]*3,tile[1]+64),(112,115,123))
    pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,20)
    for col,(im,label) in enumerate([(baseline,'CURRENT BASELINE'),(edited,'RAW INVERSE: NOT COMPOSED'),(source.composite(frame,source.ORDER),'ORIGINAL SOURCE')]):
        shown=pilot.official_armed(frame,kind) if col==2 and kind!='none' else armed(im,frame,kind)
        matte=Image.new('RGBA',(crop[2]-crop[0],crop[3]-crop[1]),(112,115,123,255))
        matte.alpha_composite(shown.crop(crop))
        x0=col*tile[0]
        page.paste(matte.convert('RGB').resize(tile,Image.Resampling.NEAREST),(x0,64))
        pen.text((x0+4,3),f'{frame} / {kind} / {label}',font=font,fill='white')
        if guides:
            for x in range(225,287,5):
                xx=x0+(x-crop[0])*zoom
                pen.line((xx,64,xx,page.height),fill=(85,87,95))
                pen.text((xx+1,28),str(x),font=font,fill=(210,210,210))
            for y in range(295,339,5):
                yy=64+(y-crop[1])*zoom
                pen.line((x0,yy,x0+tile[0],yy),fill=(85,87,95))
                pen.text((x0+1,yy),str(y),font=font,fill=(210,210,210))
            for hand in hands:
                for key,color,r in [('fist_or_palm_center',(255,0,255),13),('wrist_center',(0,235,255),7)]:
                    px,py=hand[key]
                    px,py=x0+(px-crop[0])*zoom,64+(py-crop[1])*zoom
                    pen.ellipse((px-r,py-r,px+r,py+r),outline=color,width=3)
    path=OUT/'boards'/'hit_hands_inspect'/f'{frame:04d}_{kind}{"" if guides else "_clean"}.png'
    path.parent.mkdir(parents=True,exist_ok=True)
    page.save(path)
    return rel(path)


def main():
    job=next(j for j in json.loads(JOBS.read_text('utf-8'))['jobs'] if j['id']=='hit_hands_25_26')
    baselines={r['frame']:ROOT/r['path'] for r in job['native_inputs']}
    hashes={f:sha(path) for f,path in baselines.items()}
    images,trace=inverse(job)
    matching_review=trace['raw_sha256']==CHECKED_RAW_SHA256
    frames=[]
    for points in job['source_landmarks']:
        f=points['frame']
        old=Image.open(baselines[f]).convert('RGBA')
        boards=[board(f,old,images[f],points['hands'],kind,guides) for kind in ('none','tonfa','boxglove') for guides in (True,False)]
        frames.append({'frame':f,'baseline':rel(baselines[f]),'baseline_sha256':hashes[f],
                       'expected_visible_hands':2,'source_hands':points['hands'],'boards':boards,
                       'manual_review':CHECKS.get(f) if matching_review else None,'accepted_for_composition':False})
    if any(sha(path)!=hashes[f] for f,path in baselines.items()):
        raise ValueError('Native baseline changed during inspection; rerun')
    status='rejected' if CHECKS and matching_review else 'pending_manual_review'
    report={'schema':1,'status':status,'applied':False,'accepted_frames':[],'prepared_hit_images':[],
            'native_writes':False,'config_writes':False,'issue_writes':False,'package_writes':False,
            'source_native_unchanged':True,'manual_masks_created':False,'reference_roi_envelopes_used_as_masks':False,
            'manual_review_bound_to_raw_sha256':CHECKED_RAW_SHA256,'manual_review_matches_current_raw':matching_review,
            'source_uncertainty_native_px':2,'measurement_method':'Manual visual review of inverse-sampled original-world hands, with fixed grid and checked original skin palm/wrist points. No weapon-centroid alignment or local hand deformation.',
            'decision':'Reject frames whose palm/wrist is more than 2 native pixels from the checked source or whose sleeve/forearm does not connect. No full-frame replacement is allowed.',
            'inverse_sampling':trace,'frames':frames}
    (OUT/'hit_hands_composition_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n','utf-8')
    prepared=OUT/'prepared_hit'
    prepared.mkdir(exist_ok=True)
    (prepared/'manifest.json').write_text(json.dumps({'schema':1,'status':status+'_no_composites','frames':[],'png_count':0,
        'source_report':rel(OUT/'hit_hands_composition_report.json'),'native_writes':False,'reason':report['decision']},ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps({'status':status,'report':rel(OUT/'hit_hands_composition_report.json'),'frames':len(frames),'prepared_hit_pngs':0},ensure_ascii=False))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
