"""Audit official held poses and stabilize Gemini secondary actions at native size.

No API calls and no writes to the game. --audit reads current official layers.
The native repair plan is reviewed locally before --apply, after the final grade.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import shutil

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/gemini_fighter_v01'
WORK=OUT/'hold_stability'
NATIVE=OUT/'native_frames'
os.environ['PATCH_ID']='gemini_fighter'
sys.path.insert(0,str(ROOT/'.claude/skills/dnf-character-patch/scripts'))
from kit.config import P
from kit.source import archive, layer_world
from build_gemini_stability import shift, pixels_box, match_delta, region_copy, sha

FACE_GROUPS=[(36,41),(44,46),(56,57),(58,60),(61,63),(67,69),(74,78),(80,82),(89,96),(97,98),(104,105),(107,108),(126,129)]
BODY_GROUPS=[(30,31),(45,46),(50,51),(86,88),(109,112),(115,116),(128,129)]

AUDIT_GROUPS=[
    (25,26,'受击'),(27,28,'倒地过渡'),(29,31,'躺地'),(30,31,'躺地停留'),(32,33,'蹲下'),(34,41,'肩撞'),
    (42,48,'跳跃'),(43,46,'跳跃中段'),(44,46,'跳跃后段'),(45,46,'跳跃停留'),(49,51,'空中攻击'),(50,51,'空中攻击停留'),
    (52,53,'普通攻击一'),(54,55,'普通攻击二起手'),(56,57,'前冲起手'),(58,60,'前冲上举'),(59,60,'上举停留靴'),(61,63,'上勾拳'),
    (64,65,'踢击准备'),(66,68,'高踢'),(67,69,'高踢到收腿'),(70,73,'前冲拳'),(74,78,'抛投准备'),(75,77,'抛投准备静态腿脚'),
    (79,82,'发射'),(80,82,'发射后段'),(83,85,'投掷过渡'),(86,88,'低扫停留'),(89,96,'低踢与高踢'),
    (91,93,'低踢'),(97,98,'背摔准备'),(99,102,'背摔'),(103,108,'骑乘击打'),(104,105,'骑乘右击'),(107,108,'骑乘左击'),
    (109,112,'buff施法'),(113,114,'踩踏过渡'),(115,116,'跃起停留'),(117,124,'腾空连段'),(125,129,'冲刺攻击'),(126,129,'冲刺展开'),(128,129,'冲刺反倾停留'),(130,135,'连段收招'),
]

def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf-8')

def read_native(slot):return np.array(Image.open(NATIVE/f'{slot:04d}.png').convert('RGBA'))

def layer_stability(layer,slots,offsets):
    arrays=np.stack([shift(np.array(layer_world(layer,i)),*offset) for i,offset in zip(slots,offsets)])
    visible=np.any(arrays[...,3]>128,axis=0)
    fixed=np.all(arrays==arrays[:1],axis=(0,3))&visible
    components=[]
    labels,count=ndimage.label(fixed)
    for index in range(1,count+1):
        ys,xs=np.where(labels==index)
        if len(xs)>=15:components.append(dict(pixels=len(xs),bbox=[int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)]))
    components.sort(key=lambda item:item['pixels'],reverse=True)
    opaque=int(visible.sum());unchanged=int(fixed.sum())
    return dict(visible_union_pixels=opaque,unchanged_pixels=unchanged,unchanged_ratio=round(unchanged/max(opaque,1),4),
                complete_layer_identical=bool(np.array_equal(arrays,np.repeat(arrays[:1],len(slots),axis=0))),
                largest_static_components=components[:6]),fixed

def audit():
    WORK.mkdir(parents=True,exist_ok=True)
    face=archive('face/ft_face0000b')
    layers=[P.body,'coat/ft_coat0000a','pants/ft_pants0000d','shoes/ft_shoes0000a']
    records=[]
    for start,end,title in AUDIT_GROUPS:
        slots=list(range(start,end+1))
        positions=[[face.resolve(i)['x'],face.resolve(i)['y']] for i in slots]
        face_sha=[hashlib.sha256(face.image(i).convert('RGBA').tobytes()).hexdigest() for i in slots]
        empty=[face.image(i).getbbox() is None for i in slots]
        usable=not any(empty)
        offsets=[[positions[0][0]-p[0],positions[0][1]-p[1]] for p in positions] if usable else [[0,0]]*len(slots)
        info={}; masks={}
        for layer in layers:info[layer],masks[layer]=layer_stability(layer,slots,offsets)
        invariant=all(v['complete_layer_identical'] for v in info.values())
        action=('same_body_with_local_loose_motion' if invariant else 'face_only_follow_source_trajectory' if usable and len(set(face_sha))==1 else 'preserve_full_pose_motion_no_shared_face')
        key=f'{start:03d}_{end:03d}'
        rgb=np.zeros((P.canvas,P.canvas,3),np.uint8)
        rgb[...,1]=masks[P.body]*190;rgb[...,0]=masks['coat/ft_coat0000a']*160;rgb[...,2]=masks['pants/ft_pants0000d']*140
        Image.fromarray(rgb,'RGB').crop((170,255,365,395)).resize((780,560),Image.Resampling.NEAREST).save(WORK/f'official_static_{key}.png')
        records.append(dict(id=key,title=title,frames=slots,official_face_xy=positions,official_face_rgba_sha256=face_sha,
                            face_content_identical=usable and len(set(face_sha))==1,contains_empty_face=not usable,
                            source_normalization='Official face position translated to group first frame' if usable else 'Absolute world pixels (face absent in at least one pose)',
                            layers=info,recommended_strategy=action))
    report=dict(schema=1,official_layers={layer:hashlib.sha256(archive(layer).data).hexdigest() for layer in ['face/ft_face0000b',*layers]},
                warning='A repeated face never proves a repeated torso. Whole-body locking is proposed only if body, coat, pants and shoes are all byte-identical after source translation. Arm/leg changes always remain.',groups=records)
    save(WORK/'official_action_audit.json',report)
    print(json.dumps(dict(audit=str(WORK/'official_action_audit.json'),groups=len(records),whole_body_holds=[r['id'] for r in records if r['recommended_strategy']=='same_body_with_local_loose_motion']),ensure_ascii=False))
    return report

def face_proposal(arr,source_xy):
    rgb=arr[...,:3].astype(np.int16);r,g,b=rgb[...,0],rgb[...,1],rgb[...,2]
    mask=(arr[...,3]>128)&(r>140)&(r-g>10)&(r-b>5)&(g-b<85)
    labels,count=ndimage.label(mask)
    candidates=[]
    sx,sy=source_xy
    for index in range(1,count+1):
        ys,xs=np.where(labels==index)
        if len(xs)<5:continue
        # Current source head position is a search prior, not a click/ROI truth.
        distance=(float(xs.mean())-(sx+4))**2+(float(ys.mean())-(sy+4))**2
        score=distance-2*min(len(xs),50)
        candidates.append((score,[int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)]))
    if not candidates:raise ValueError('No face candidate')
    box=min(candidates,key=lambda row:row[0])[1]
    return [box[0]-2,box[1]-4,box[2]+2,box[3]+2]

def plan():
    face=archive('face/ft_face0000b');groups=[]
    for start,end in sorted(FACE_GROUPS+BODY_GROUPS):
        arr=read_native(start);bbox=pixels_box(arr)
        xy=[[face.resolve(i)['x'],face.resolve(i)['y']] for i in range(start,end+1)]
        head=face_proposal(arr,xy[0])
        kind='held_body_local_motion' if (start,end) in BODY_GROUPS else 'face_only'
        group=dict(id=f'{start:03d}_{end:03d}',frames=list(range(start,end+1)),strategy=kind,head_box=head,
                   source_face_xy=xy,reviewed=False)
        if kind=='held_body_local_motion':
            # Only a draft: trailing hair on the left of the torso/head must be
            # checked against hands, forearms, skirt and the base's real outline.
            group['motion_regions']=[dict(poly=[[bbox[0]-3,bbox[1]-3],[head[0]-3,bbox[1]-3],[head[0]-3,head[3]+16],[bbox[0]-3,head[3]+16]],dx=1,dy=0,feather=4)]
        groups.append(group)
    return dict(schema=1,groups=groups,note='Manual native-grid region review is required before apply; small shared face blocks do not freeze arms or legs.')

def native_contact(group,arrays,path,grid=False):
    boxes=[pixels_box(a) for a in arrays]
    crop=[min(b[0] for b in boxes)-5,min(b[1] for b in boxes)-5,max(b[2] for b in boxes)+5,max(b[3] for b in boxes)+5]
    w,h=crop[2]-crop[0],crop[3]-crop[1];scale=4
    board=Image.new('RGB',((w*scale+12)*len(arrays),h*scale+35),(43,50,64));pen=ImageDraw.Draw(board)
    for k,(arr,slot) in enumerate(zip(arrays,group['frames'])):
        im=Image.fromarray(arr,'RGBA').crop(tuple(crop)).resize((w*scale,h*scale),Image.Resampling.NEAREST)
        ox=k*(w*scale+12)+6
        board.paste(im,(ox,28),im);pen.text((ox,6),f'tool {slot}',fill='white')
        if grid:
            hx0,hy0,hx1,hy1=group['head_box']
            # Group head rectangle is translated using the official trajectory.
            source=np.array(group['source_face_xy']);dx,dy=(source[k]-source[0]).tolist()
            pen.rectangle([ox+(hx0+dx-crop[0])*scale,28+(hy0+dy-crop[1])*scale,ox+(hx1+dx-crop[0])*scale,28+(hy1+dy-crop[1])*scale],outline='yellow')
            for region in group.get('motion_regions',[]):
                points=[(ox+(x-crop[0])*scale,28+(y-crop[1])*scale) for x,y in region['poly']]
                pen.line(points+[points[0]],fill=(100,240,210),width=2)
    board.save(path)

def inspect(path):
    WORK.mkdir(parents=True,exist_ok=True)
    if path.exists():cfg=json.loads(path.read_text('utf-8'))
    else:cfg=plan();save(path,cfg)
    for group in cfg['groups']:
        arrays=[read_native(i) for i in group['frames']]
        native_contact(group,arrays,WORK/f"inspect_{group['id']}.png",True)
        # Coordinate-grid base portrait for correcting automatic skin guesses.
        arr=arrays[0];sx,sy=group['source_face_xy'][0]
        crop=(sx-32,sy-25,sx+34,sy+35);scale=8
        im=Image.fromarray(arr,'RGBA').crop(crop).resize((66*scale,60*scale),Image.Resampling.NEAREST)
        bg=Image.new('RGBA',im.size,(43,50,64,255));bg.alpha_composite(im);pen=ImageDraw.Draw(bg)
        for x in range((crop[0]//5+1)*5,crop[2],5):
            px=(x-crop[0])*scale;pen.line((px,0,px,im.height),fill=(90,90,90));pen.text((px+1,0),str(x),fill='yellow')
        for y in range((crop[1]//5+1)*5,crop[3],5):
            py=(y-crop[1])*scale;pen.line((0,py,im.width,py),fill=(90,90,90));pen.text((0,py+1),str(y),fill='yellow')
        bg.save(WORK/f"grid_{group['id']}.png")
    print(json.dumps(dict(plan=str(path),groups=len(cfg['groups'])),ensure_ascii=False))

def local_micro(base,regions,phase):
    h,w=base.shape[:2];yy,xx=np.mgrid[:h,:w].astype(np.float32)
    fx=np.zeros((h,w),np.float32);fy=np.zeros((h,w),np.float32);support=np.zeros((h,w),bool)
    for region in regions:
        mask=Image.new('L',(w,h));ImageDraw.Draw(mask).polygon([tuple(p) for p in region['poly']],fill=255)
        raw=np.array(mask)>0
        # Feather creates a zero-displacement root while nearest-neighbor
        # native sampling preserves palette colors and opaque linework.
        weight=ndimage.gaussian_filter(raw.astype(np.float32),region.get('feather',4)/2)
        weight[~raw]=0
        fx+=weight*region.get('dx',0)*phase;fy+=weight*region.get('dy',0)*phase
        support|=raw
    moved=(np.abs(fx)>=.5)|(np.abs(fy)>=.5)
    warped=np.stack([ndimage.map_coordinates(base[...,c],[yy-fy,xx-fx],order=0,mode='constant',cval=0) for c in range(4)],axis=2)
    out=np.where(moved[...,None],warped,base).astype(np.uint8)
    np.testing.assert_array_equal(out[~support],base[~support])
    return out,support

def register_local_head(arr,base,head,observed,wanted,feather=3):
    """Move only a small head/neck neighborhood, leaving arm/boot poses intact.

    The union covers both old and desired facial positions so a moved face never
    remains as a second ghost. Small integer corrections are allowed; a large
    anatomical mismatch is an art repair, not something this stage hides.
    """
    correction=np.array(wanted,int)-np.array(observed,int)
    if np.abs(correction).max()>8:
        raise ValueError(f'Head registration requires an art repair, correction={correction.tolist()}')
    if not correction.any():return arr.copy(),np.zeros(arr.shape[:2],bool),correction.tolist()
    x0,y0,x1,y1=head
    ox,oy=observed;wx,wy=wanted
    box=[min(x0+ox,x0+wx),min(y0+oy,y0+wy),max(x1+ox,x1+wx),max(y1+oy,y1+wy)]
    h,w=arr.shape[:2];yy,xx=np.mgrid[:h,:w].astype(np.float32)
    dx=np.maximum(np.maximum(box[0]-xx,xx-(box[2]-1)),0)
    dy=np.maximum(np.maximum(box[1]-yy,yy-(box[3]-1)),0)
    weight=np.clip(1-np.maximum(dx,dy)/max(feather,1),0,1)
    support=weight>0
    sample_x=xx-weight*correction[0];sample_y=yy-weight*correction[1]
    warped=np.stack([ndimage.map_coordinates(arr[...,c],[sample_y,sample_x],order=0,mode='constant',cval=0) for c in range(4)],axis=2)
    out=np.where(support[...,None],warped,arr).astype(np.uint8)
    np.testing.assert_array_equal(out[~support],arr[~support])
    return out,support,correction.tolist()

def apply(path,refresh=False):
    cfg=json.loads(path.read_text('utf-8'))
    if any(not g.get('reviewed') for g in cfg['groups']):raise SystemExit('Locally review native region grids and set reviewed:true before apply.')
    official=audit()
    proof={g['id']:g for g in official['groups']}
    before=WORK/'before';before.mkdir(parents=True,exist_ok=True)
    manifest_path=before/'manifest.json'
    slots=sorted({i for group in cfg['groups'] for i in group['frames']})
    untouched={p.name:sha(p) for p in NATIVE.glob('*.png') if int(p.stem) not in slots}
    if manifest_path.exists() and not refresh:
        old=json.loads(manifest_path.read_text('utf-8'))
        after=json.loads((WORK/'repair_report.json').read_text('utf-8')).get('after_sha256',{}) if (WORK/'repair_report.json').exists() else {}
        bad=[i for i in slots if sha(NATIVE/f'{i:04d}.png') not in (old['sha256'].get(str(i)),after.get(str(i)))]
        if bad:raise SystemExit('Native final changed; inspect then pass --refresh-baseline: '+','.join(map(str,bad)))
    else:
        for slot in slots:shutil.copy2(NATIVE/f'{slot:04d}.png',before/f'{slot:04d}.png')
        save(manifest_path,dict(created=datetime.now(timezone.utc).isoformat(),sha256={str(i):sha(NATIVE/f'{i:04d}.png') for i in slots}))
    staged=WORK/'staged';staged.mkdir(parents=True,exist_ok=True)
    reports=[];after_sha={};working={}
    for group in sorted(cfg['groups'],key=lambda g:(g['frames'][0],g['strategy']=='held_body_local_motion')):
        ids=group['frames'];base=working.get(ids[0],np.array(Image.open(before/f'{ids[0]:04d}.png').convert('RGBA'))).copy();images=[];rows=[]
        if group['strategy']=='held_body_local_motion':
            assert group['id'] in proof and proof[group['id']]['recommended_strategy']=='same_body_with_local_loose_motion'
        else:
            # The group must have exactly identical official face content.
            face=archive('face/ft_face0000b')
            assert len({hashlib.sha256(face.image(i).convert('RGBA').tobytes()).hexdigest() for i in ids})==1
        source=np.array(group['source_face_xy']);deltas=(source-source[0]).tolist()
        phases=[0,1] if len(ids)==2 else [0,1,-1] if len(ids)==3 else [0,1,0,-1] if len(ids)==4 else np.sin(np.arange(len(ids))*2*np.pi/len(ids)).tolist()
        for slot,delta,phase in zip(ids,deltas,phases):
            arr=working.get(slot,np.array(Image.open(before/f'{slot:04d}.png').convert('RGBA'))).copy()
            if group['strategy']=='held_body_local_motion':
                fixed,support=local_micro(base,group['motion_regions'],phase)
                x0,y0,x1,y1=group['head_box']
                assert not support[y0:y1,x0:x1].any(),'Loose motion polygon overlaps stable face'
                outside_changed=int(np.any(fixed!=base,axis=2)[~support].sum())
                assert outside_changed==0
                observed=delta;correction=[0,0];cost=0
            else:
                manual=group.get('observed_head_deltas',{}).get(str(slot))
                observed,cost=(manual,None) if manual is not None else match_delta(base,arr,group['head_box'],max(abs(int(v)) for v in delta)+12)
                fixed,support,correction=register_local_head(arr,base,group['head_box'],observed,delta,group.get('head_feather',3))
                region_copy(base,fixed,group['head_box'],delta)
                allowed=support.copy();hx0,hy0,hx1,hy1=group['head_box'];ddx,ddy=delta
                allowed[hy0+ddy:hy1+ddy,hx0+ddx:hx1+ddx]=True
                np.testing.assert_array_equal(fixed[~allowed],arr[~allowed])
                outside_changed=0
            # These boxes are allowed only with independent source evidence of
            # a static layer; they never stand in for an unchanged whole pose.
            for rule in group.get('fixed_regions',[]):
                if slot not in rule['frames']:continue
                source_proof=proof[rule['source_group']]
                for layer in rule['source_layers']:
                    assert source_proof['layers'][layer]['complete_layer_identical'],f'Fixed source layer changed: {layer}'
                origin=rule['base'];canonical=working.get(origin,np.array(Image.open(before/f'{origin:04d}.png').convert('RGBA')))
                for box in rule['boxes']:region_copy(canonical,fixed,box)
            x0,y0,x1,y1=group['head_box'];dx,dy=delta
            np.testing.assert_array_equal(fixed[y0+dy:y1+dy,x0+dx:x1+dx],base[y0:y1,x0:x1])
            filename=f'{slot:04d}.png';Image.fromarray(fixed,'RGBA').save(staged/filename);working[slot]=fixed;images.append(fixed)
            rows.append(dict(slot=slot,official_face_delta=delta,observed_head_delta=observed,local_head_correction=correction,head_match_cost=cost,face_max_rgba_error=0,outside_micro_support_changed_pixels=outside_changed))
        changes=[int(np.any(images[k]!=images[(k+1)%len(images)],axis=2).sum()) for k in range(len(images))]
        if not all(changes):raise ValueError(f"{group['id']} became static: {changes}")
        native_contact(group,images,WORK/f"after_{group['id']}.png")
        boxes=[pixels_box(a) for a in images];crop=(min(b[0] for b in boxes)-6,min(b[1] for b in boxes)-6,max(b[2] for b in boxes)+6,max(b[3] for b in boxes)+6)
        animation=[]
        for arr in images:
            im=Image.fromarray(arr,'RGBA').crop(crop);bg=Image.new('RGBA',im.size,(43,50,64,255));bg.alpha_composite(im)
            animation.append(bg.convert('RGB').resize((im.width*4,im.height*4),Image.Resampling.NEAREST))
        animation[0].save(WORK/f"{group['id']}.gif",save_all=True,append_images=animation[1:],duration=120,loop=0)
        reports.append(dict(id=group['id'],strategy=group['strategy'],regions=group,frames=rows,adjacent_changed_pixels=changes))
    for slot in slots:
        src=staged/f'{slot:04d}.png';dst=NATIVE/src.name;shutil.copy2(src,dst);after_sha[str(slot)]=sha(dst)
    assert all(sha(NATIVE/name)==digest for name,digest in untouched.items()),'Non-targeted native frames changed'
    report=dict(applied=True,ingame_verified=False,plan_sha256=sha(path),official_audit_sha256=sha(WORK/'official_action_audit.json'),
                before_sha256=json.loads(manifest_path.read_text('utf-8'))['sha256'],after_sha256=after_sha,
                repaired_frames=len(slots),untouched_frames_verified=len(untouched),groups=reports,
                limitation='Same facial block is copied only where official face pixels and visually checked orientation agree. A small local head/neck registration preserves the remaining pose pixels. Seven verified whole-body holds use one body plus localized native loose movement. Independently verified pants/boots regions are fixed without freezing arms. Preview uses manual120ms, not a game ANI runtime.')
    save(WORK/'repair_report.json',report)
    # Validate the final layered result again, including overlapping face/hold
    # groups (45-46 and128-129), rather than trusting intermediate assertions.
    final_checks=[]
    for group in cfg['groups']:
        ids=group['frames'];base=read_native(ids[0]);positions=np.array(group['source_face_xy']);deltas=positions-positions[0]
        for slot,delta in zip(ids,deltas):
            arr=read_native(slot);x0,y0,x1,y1=group['head_box'];dx,dy=map(int,delta)
            np.testing.assert_array_equal(arr[y0+dy:y1+dy,x0+dx:x1+dx],base[y0:y1,x0:x1])
            if group['strategy']=='held_body_local_motion':
                _,support=local_micro(base,group['motion_regions'],0)
                np.testing.assert_array_equal(arr[~support],base[~support])
            for rule in group.get('fixed_regions',[]):
                if slot not in rule['frames']:continue
                canonical=read_native(rule['base'])
                for box in rule['boxes']:
                    bx0,by0,bx1,by1=box;np.testing.assert_array_equal(arr[by0:by1,bx0:bx1],canonical[by0:by1,bx0:bx1])
        final_checks.append(dict(group=group['id'],final_face_max_rgba_error=0,held_body_outside_motion_error=0 if group['strategy']=='held_body_local_motion' else None))
    manifest={}
    for slot in range(P.frames):
        path_native=NATIVE/f'{slot:04d}.png';arr=read_native(slot)
        assert arr[...,3].any(),f'Empty native frame {slot}'
        assert not (arr[0,:,3].any() or arr[-1,:,3].any() or arr[:,0,3].any() or arr[:,-1,3].any()),f'Figure hits native canvas edge: {slot}'
        manifest[str(slot)]=dict(sha256=sha(path_native),bbox=pixels_box(arr),opaque_pixels=int((arr[...,3]>128).sum()))
    basic=json.loads((P.out/'stability/stability_report.json').read_text('utf-8'))
    assert all(sha(NATIVE/f'{int(slot):04d}.png')==digest for slot,digest in basic['after_sha256'].items()),'Basic stable actions changed'
    save(WORK/'final_native_validation.json',dict(frame_count=P.frames,all_nonempty=True,canvas_edge_contacts=0,basic_sha_matches=True,
                groups=final_checks,native_frames=manifest,ingame_verified=False,
                explicit_limits='Per-region pixel equality and manual contact-sheet review; historical ANI preview timing is not modern client runtime validation.'))
    print(json.dumps(dict(applied=True,frames=len(slots),report=str(WORK/'repair_report.json')),ensure_ascii=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audit',action='store_true')
    parser.add_argument('--inspect',action='store_true')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--refresh-baseline',action='store_true')
    parser.add_argument('--plan',type=Path,default=WORK/'regions.json')
    args=parser.parse_args()
    if args.inspect:inspect(args.plan)
    elif args.apply:apply(args.plan,args.refresh_baseline)
    else:audit()
