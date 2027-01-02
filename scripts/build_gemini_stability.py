"""Inspect/apply reproducible native-pixel stability for Gemini's basic actions.

Run AFTER kit final and BEFORE packing. Inspect first, then use --apply with the
visually checked regions JSON. Never calls generation APIs or writes to the game.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from dnf_resources import ImgArchive, read_npk

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/gemini_fighter_v01'
WORK=OUT/'stability'
NATIVE=OUT/'native_frames'
SOURCE=ROOT/'materials/gemini_fighter_source/reference_composite/frames'
GROUPS={
 'rest':dict(frames=list(range(0,4)),source_face=[[246,280],[246,280],[246,281],[246,281]],duration_ms=160),
 'combat_idle':dict(frames=list(range(4,9)),source_face=[[243,284],[244,284],[245,285],[244,286],[243,285]],duration_ms=120),
 'walk':dict(frames=list(range(9,17)),source_face=[[253,y] for y in [281,280,279,280,281,280,279,280]],duration_ms=100),
 'run':dict(frames=list(range(17,25)),source_face=[[274,298],[275,297],[276,295],[275,296]]*2,duration_ms=70),
}

def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf-8')
def rgba(path): return np.array(Image.open(path).convert('RGBA'))

def shift(arr,dx,dy):
    """Integer-pixel translation without wraparound or interpolation."""
    out=np.zeros_like(arr);h,w=arr.shape[:2]
    dx,dy=int(dx),int(dy)
    x0=max(0,-dx);x1=min(w,w-dx);y0=max(0,-dy);y1=min(h,h-dy)
    if x1>x0 and y1>y0: out[y0+dy:y1+dy,x0+dx:x1+dx]=arr[y0:y1,x0:x1]
    return out

def pixels_box(arr):
    ys,xs=np.where(arr[...,3]>128)
    if not len(xs): raise ValueError('Empty figure')
    return [int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)]

def face_candidate(arr):
    """A skin-component suggestion only; human-reviewed regions remain required."""
    x0,y0,x1,y1=pixels_box(arr)
    height=y1-y0
    p=arr[...,:3].astype(np.int16);r,g,b=p[...,0],p[...,1],p[...,2]
    skin=(arr[...,3]>128)&(r>135)&(r-g>10)&(r-b>5)&(g-b<80)
    yy,xx=np.mgrid[:arr.shape[0],:arr.shape[1]]
    skin&=(yy>=y0+height*.07)&(yy<y0+height*.38)
    lab,n=ndimage.label(skin)
    candidates=[]
    for ident in range(1,n+1):
        py,px=np.where(lab==ident)
        if len(px)<5: continue
        area=len(px)
        # Ear interiors sit near the top; arms are lower. Favor the face band.
        t=(float(py.mean())-y0)/height
        weight=area*np.exp(-((t-.22)/.12)**2)
        candidates.append((weight,px,py))
    if not candidates: raise ValueError('Could not suggest face location; specify a manual head_box')
    _,px,py=max(candidates,key=lambda v:v[0])
    return [int(px.min()),int(py.min()),int(px.max()+1),int(py.max()+1)]

def match_delta(base,moving,box,reach=14):
    """Locate same head area; returns observed displacement, not correction."""
    x0,y0,x1,y1=box
    a=base[y0:y1,x0:x1].astype(np.int16)
    solid=a[...,3]>128
    best=None
    for dy in range(-reach,reach+1):
        for dx in range(-reach,reach+1):
            if min(x0+dx,y0+dy)<0 or x1+dx>moving.shape[1] or y1+dy>moving.shape[0]:continue
            b=moving[y0+dy:y1+dy,x0+dx:x1+dx].astype(np.int16)
            union=solid|(b[...,3]>128)
            if not union.any():continue
            # Alpha, value and RGB support avoid following a single pink fringe.
            delta=np.abs(a-b)
            cost=float(delta.max(2)[union].mean())+.24*(abs(dx)+abs(dy))
            if best is None or cost<best[0]:best=(cost,dx,dy)
    if best is None: raise ValueError('No head-registration candidate')
    return [best[1],best[2]],round(best[0],4)

def region_copy(base,out,box,delta=(0,0)):
    x0,y0,x1,y1=map(int,box);dx,dy=map(int,delta)
    if x0+dx<0 or y0+dy<0 or x1+dx>out.shape[1] or y1+dy>out.shape[0]:
        raise ValueError('Stable region would leave canvas')
    out[y0+dy:y1+dy,x0+dx:x1+dx]=base[y0:y1,x0:x1]

def official_evidence():
    """Verify trajectories and static support against current official bytes."""
    game=Path('C:/WeGameApps/地下城与勇士：创新世纪/ImagePacks2')
    pack=game/'sprite_character_fighter_equipment_avatar_face.NPK'
    entry=next(row for row in read_npk(pack) if row['path'].endswith('/ft_face0000b.img'))
    with pack.open('rb') as stream:
        stream.seek(entry['offset']);raw=stream.read(entry['length'])
    archive=ImgArchive(raw)
    groups={}
    for name,spec in GROUPS.items():
        positions=[];content=[]
        for slot in spec['frames']:
            frame=archive.resolve(slot);positions.append([frame['x'],frame['y']])
            pixels=np.array(archive.image(slot).convert('RGBA'));pixels[pixels[...,3]==0]=0
            content.append(hashlib.sha256(pixels.tobytes()).hexdigest())
        assert positions==spec['source_face'],f'Official face trajectory changed: {name}'
        assert len(set(content))==1,f'Official facial pixels changed within {name}'
        groups[name]=dict(positions=positions,face_rgba_sha256=content[0],face_content_identical=True)
    combat=[rgba(SOURCE/f'{i:04d}.png') for i in range(4,9)]
    shoe_pack=game/'sprite_character_fighter_equipment_avatar_shoes.NPK'
    shoe_entry=next(row for row in read_npk(shoe_pack) if row['path'].endswith('/ft_shoes0000a.img'))
    with shoe_pack.open('rb') as stream:
        stream.seek(shoe_entry['offset']);shoe_raw=stream.read(shoe_entry['length'])
    shoes=ImgArchive(shoe_raw)
    shoe0=np.array(shoes.image(0).convert('RGBA'))
    shoe_position=[shoes.resolve(0)[k] for k in ('x','y')]
    for slot in range(1,4):
        np.testing.assert_array_equal(np.array(shoes.image(slot).convert('RGBA')),shoe0)
        assert [shoes.resolve(slot)[k] for k in ('x','y')]==shoe_position
    for image in combat[1:]:np.testing.assert_array_equal(image[379:385],combat[0][379:385])
    return dict(official_pack=str(pack),official_img=entry['path'],official_img_sha256=hashlib.sha256(raw).hexdigest(),
                groups=groups,rest_static_source_layer=dict(img=shoe_entry['path'],img_sha256=hashlib.sha256(shoe_raw).hexdigest(),xy=shoe_position,rgba_sha256=hashlib.sha256(shoe0.tobytes()).hexdigest(),frames=[0,1,2,3]),combat_static_source_rows=[379,385],
                source_composite_sha256={str(i):sha(SOURCE/f'{i:04d}.png') for i in range(25)})

def contact(images,slots,regions,path,label):
    boxes=[pixels_box(a) for a in images]
    crop=[min(b[0] for b in boxes)-7,min(b[1] for b in boxes)-7,max(b[2] for b in boxes)+7,max(b[3] for b in boxes)+7]
    w,h=crop[2]-crop[0],crop[3]-crop[1];scale=4
    board=Image.new('RGB',((w*scale+12)*len(images),h*scale+34),(42,49,63));pen=ImageDraw.Draw(board)
    for k,(arr,slot) in enumerate(zip(images,slots)):
        im=Image.fromarray(arr,'RGBA').crop(tuple(crop)).resize((w*scale,h*scale),Image.Resampling.NEAREST)
        xx=k*(w*scale+12)+6
        board.paste(im,(xx,28),im);pen.text((xx,5),f'{label} tool {slot}',fill='white')
        for name,box in regions.items():
            x0,y0,x1,y1=box
            pen.rectangle([xx+(x0-crop[0])*scale,28+(y0-crop[1])*scale,xx+(x1-crop[0])*scale,28+(y1-crop[1])*scale],outline=(255,205,70),width=1)
    board.save(path)

def proposed_regions():
    groups={}
    for name,spec in GROUPS.items():
        base=rgba(NATIVE/f"{spec['frames'][0]:04d}.png")
        f=face_candidate(base);bx=pixels_box(base)
        cx=(f[0]+f[2])//2
        # Small fixed face+front fringe; do not freeze the trailing long hair.
        head=[f[0]-2,max(bx[1],f[1]-5),f[2]+2,f[3]+2]
        # The invariant body core stays narrow to avoid replacing the arm swing.
        torso=[cx-3,f[3]+3,cx+3,min(f[3]+17,bx[3]-20)]
        fixed=[]
        if name=='rest':fixed=[[0,bx[3]-max(20,round((bx[3]-bx[1])*.245)),base.shape[1],base.shape[0]]]
        if name=='combat_idle':fixed=[[0,bx[3]-4,base.shape[1],base.shape[0]]]
        groups[name]=dict(base=spec['frames'][0],head_box=head,torso_boxes=[torso],fixed_boxes=fixed,
                          source_face=spec['source_face'],reviewed=False,
                          note='Suggested ROI; check yellow boxes against arms, hair, face and boots before setting reviewed:true. Optional observed_head_deltas overrides template matching per frame.')
    return dict(schema=1,groups=groups,warning='This file is a proposal. --apply requires every group reviewed:true. Pixel assertions verify the chosen regions, not overall pose quality.')

def inspect(regions_path):
    WORK.mkdir(parents=True,exist_ok=True)
    for frame in range(25):
        if not (NATIVE/f'{frame:04d}.png').exists():raise SystemExit(f'Missing native frame {frame}; run cut/final first.')
    if regions_path.exists(): cfg=json.loads(regions_path.read_text('utf-8'))
    else:
        cfg=proposed_regions();save(regions_path,cfg)
    measurements={}
    for name,spec in GROUPS.items():
        images=[rgba(NATIVE/f'{i:04d}.png') for i in spec['frames']]
        group=cfg['groups'][name]
        regs={'face':group['head_box']}
        regs.update({f'torso{k}':b for k,b in enumerate(group.get('torso_boxes',[]))})
        regs.update({f'fixed{k}':b for k,b in enumerate(group.get('fixed_boxes',[]))})
        contact(images,spec['frames'],regs,WORK/f'{name}_inspect.png','Before')
        measurements[name]=dict(frames=spec['frames'],head_registration={str(i):dict(zip(('observed_delta','cost'),match_delta(images[0],a,group['head_box']))) for i,a in zip(spec['frames'],images)})
    save(WORK/'inspection.json',dict(regions=str(regions_path),measurements=measurements,official_evidence=official_evidence()))
    print(json.dumps(dict(regions=str(regions_path),inspection=str(WORK/'inspection.json')),ensure_ascii=False))

def snapshot(refresh=False):
    before=WORK/'before'
    old=before/'manifest.json'
    files={str(i):NATIVE/f'{i:04d}.png' for i in range(25)}
    if old.exists() and not refresh:
        prev=json.loads(old.read_text('utf-8'))
        report_path=WORK/'stability_report.json'
        accepted=json.loads(report_path.read_text('utf-8')).get('after_sha256',{}) if report_path.exists() else {}
        mismatch=[i for i,p in files.items() if sha(p) not in (prev['sha256'][i],accepted.get(i))]
        if mismatch:raise SystemExit('Native source changed since prior stability run; inspect, then use --refresh-baseline. Frames '+','.join(mismatch))
        return before
    before.mkdir(parents=True,exist_ok=True)
    for i,p in files.items():shutil.copy2(p,before/p.name)
    save(old,dict(created=datetime.now(timezone.utc).isoformat(),sha256={i:sha(p) for i,p in files.items()},note='Original kit final output before native region locking.'))
    return before

def apply(regions_path,refresh=False):
    cfg=json.loads(regions_path.read_text('utf-8'))
    if any(not cfg['groups'].get(name,{}).get('reviewed') for name in GROUPS):raise SystemExit('Review inspect boards and set reviewed:true for all four groups before --apply.')
    evidence=official_evidence()
    before=snapshot(refresh)
    after_sha={};checks={}
    untouched={p.name:sha(p) for p in NATIVE.glob('*.png') if int(p.stem)>24}
    staged=WORK/'staged';staged.mkdir(parents=True,exist_ok=True)
    for name,spec in GROUPS.items():
        group=cfg['groups'][name]
        slots=spec['frames'];base=rgba(before/f'{slots[0]:04d}.png')
        head=group['head_box'];sources=np.array(spec['source_face'],int)
        deltas=(sources-sources[0]).tolist()
        images=[];rows=[]
        for slot,wanted in zip(slots,deltas):
            arr=rgba(before/f'{slot:04d}.png')
            manual=group.get('observed_head_deltas',{}).get(str(slot))
            observed,cost=(manual,None) if manual is not None else match_delta(base,arr,head)
            correction=[wanted[0]-observed[0],wanted[1]-observed[1]]
            fixed=shift(arr,*correction)
            for box in [head,*group.get('torso_boxes',[])]:region_copy(base,fixed,box,wanted)
            for box in group.get('fixed_boxes',[]):region_copy(base,fixed,box)
            # Verbatim region equality after reversing only legitimate trajectory.
            for box in [head,*group.get('torso_boxes',[])]:
                x0,y0,x1,y1=box;dx,dy=wanted
                np.testing.assert_array_equal(fixed[y0+dy:y1+dy,x0+dx:x1+dx],base[y0:y1,x0:x1])
            for box in group.get('fixed_boxes',[]):
                x0,y0,x1,y1=box;np.testing.assert_array_equal(fixed[y0:y1,x0:x1],base[y0:y1,x0:x1])
            image=Image.fromarray(fixed,'RGBA');path=staged/f'{slot:04d}.png';image.save(path)
            images.append(fixed)
            rows.append(dict(slot=slot,wanted_source_delta=wanted,observed_head_delta=observed,global_correction=correction,match_cost=cost,head_max_rgba_error=0,torso_max_rgba_error=0,fixed_max_rgba_error=0))
        changed=[int(np.any(images[k]!=images[(k+1)%len(images)],axis=2).sum()) for k in range(len(images))]
        if not all(changed):raise ValueError(f'{name}: an adjacent transition became completely static: {changed}')
        contact(images,slots,{},WORK/f'{name}_after.png','After')
        crop=[min(pixels_box(a)[0] for a in images)-8,min(pixels_box(a)[1] for a in images)-8,max(pixels_box(a)[2] for a in images)+8,max(pixels_box(a)[3] for a in images)+8]
        animation=[]
        for arr in images:
            im=Image.fromarray(arr,'RGBA').crop(tuple(crop));bg=Image.new('RGBA',im.size,(42,49,63,255));bg.alpha_composite(im)
            animation.append(bg.convert('RGB').resize((im.width*4,im.height*4),Image.Resampling.NEAREST))
        animation[0].save(WORK/f'{name}.gif',save_all=True,append_images=animation[1:],duration=spec['duration_ms'],loop=0)
        checks[name]=dict(regions=group,frames=rows,adjacent_changed_pixels=changed,source_evidence='Current official face-layer coordinates; historical ANI duration is a preview reference only.')
    for slot in range(25):
        src=staged/f'{slot:04d}.png';dst=NATIVE/src.name
        shutil.copy2(src,dst);after_sha[str(slot)]=sha(dst)
    assert all(sha(NATIVE/name)==digest for name,digest in untouched.items()),'Unrelated action changed'
    report=dict(applied=True,ingame_verified=False,source_final_sha256=json.loads((before/'manifest.json').read_text('utf-8'))['sha256'],after_sha256=after_sha,official_evidence=evidence,
                regions_sha256=sha(regions_path),groups=checks,other_frames_unchanged=len(untouched),
                method='Final native RGBA registration, canonical head/torso ROI copying with official relative face trajectory, fixed contact ROI copying. Integer pixels only; no interpolation.',
                limitations='ROI equality proves selected stable pixels. Complete pose, face identity, clothing and limb clearance require visual review. Re-running final replaces these native repairs; rerun this stage after any final pass.')
    save(WORK/'stability_report.json',report)
    print(json.dumps(dict(applied=True,report=str(WORK/'stability_report.json'),other_frames_unchanged=len(untouched)),ensure_ascii=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--regions',type=Path,default=WORK/'regions.json')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--refresh-baseline',action='store_true')
    args=parser.parse_args()
    if args.apply:apply(args.regions,args.refresh_baseline)
    else:inspect(args.regions)
