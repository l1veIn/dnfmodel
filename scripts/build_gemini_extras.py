"""Prepare and build Gemini's offline illustrations, glow layers and awakening body art.

No network calls or game writes. Generated images are imported explicitly.
"""
from __future__ import annotations
import argparse
import colorsys
import hashlib
import json
import math
import re
import shutil
import sqlite3
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps, ImageFilter
from scipy import ndimage

from dnf_resources import ImgArchive, read_npk, write_v2
from survey_gunner_effects import reader
from gunner_props_build import write_shared_npk
from package_hero_illustrations import meta, shape, canvas
from build_interface_portraits_v01 import preserve_write

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/gemini_extras_v01'
DESIGN = ROOT / 'design/gemini_fighter'
GAME = Path('C:/WeGameApps/地下城与勇士：创新世纪/ImagePacks2')
SHARED = ROOT / 'output/interface_portraits_v01/package_v01/A_AI_InterfacePortraits_v01.NPK'
MASTER = ROOT / 'output/gemini_fighter_v01/parts/raw/gemini_master_0.png'
ROLE = ['nenmaster', 'striker', 'streetfighter', 'grappler']

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', 'utf-8')

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def rel(path):
    return Path(path).resolve().relative_to(ROOT).as_posix()

def find_path(path):
    db=sqlite3.connect(f'file:{ROOT / "kb/kb.sqlite"}?mode=ro', uri=True)
    hit=db.execute('select n.name from img i join npk n on n.id=i.npk where i.path=? and lower(n.name) like "sprite%"', (path,)).fetchone();db.close()
    if not hit: raise KeyError(path)
    return GAME/hit[0]

def load(path, source=None):
    source=Path(source) if source else find_path(path)
    row=next(r for r in read_npk(source) if r['path']==path)
    with source.open('rb') as f:
        f.seek(row['offset']); raw=f.read(row['length'])
    return reader(raw,row['version']),row,source,raw

def image(img,k):
    p=img.image(k)
    return p.convert('RGBA') if p is not None else Image.new('RGBA',(1,1))

def key_gray(im):
    a=np.array(im.convert('RGBA')); rgb=a[:,:,:3].astype(float)
    # Only flat neutral gray; retain white cuffs and all lavender interiors.
    dist=np.max(np.abs(rgb-128),axis=2); chroma=rgb.max(2)-rgb.min(2)
    background=(dist<28)&(chroma<18)
    labels,n=ndimage.label(background); edge=np.unique(np.r_[labels[0],labels[-1],labels[:,0],labels[:,-1]])
    connected=np.isin(labels,edge[edge>0]);a[connected]=0
    return Image.fromarray(a,'RGBA')

def prepare():
    scope=json.loads((OUT/'scope.json').read_text('utf-8')); sheets=[]
    for entry in scope:
        if 'awakebody' not in entry['path']:continue
        img,row,source,raw=load(entry['path'],entry['source_npk'])
        unique={};ids=[];reuse={}
        for k in range(img.count):
            p=image(img,k)
            if not p.getbbox():continue
            key=hashlib.sha256(str(p.size).encode()+p.tobytes()).hexdigest()
            if key in unique:reuse[str(k)]=unique[key]
            else:unique[key]=k;ids.append(k)
        stem=Path(entry['path']).stem
        for offset in range(0,len(ids),12):
            indices=ids[offset:offset+12];name=f'{stem}_{offset//12:02d}'
            board=Image.new('RGB',(1536,1024),(128,128,128));records=[]
            for cell,k in enumerate(indices):
                p=image(img,k); bbox=p.getbbox();p=p.crop(bbox)
                scale=min(285/p.height,290/p.width)
                size=(round(p.width*scale),round(p.height*scale));p=p.resize(size,Image.Resampling.NEAREST)
                x=cell%4*384+(384-p.width)//2;y=cell//4*(1024//3)+(1024//3-p.height)//2
                board.paste(p,(x,y),p)
                records.append(dict(frame=k,cell=cell,original_bbox=list(bbox),source_size=list(image(img,k).size)))
            target=OUT/'refs'/f'{name}.png';target.parent.mkdir(parents=True,exist_ok=True);board.save(target)
            prompt=(f'Production animation pose sheet for the SAME adult Gemini catgirl as reference 1. Reference 2 is a {len(indices)}-pose original game animation sheet, arranged EXACTLY four columns and three rows in row-major order. Redraw each occupied cell as Gemini with exactly the same pose, facing, camera view, body lean, head orientation, arm, hand, knee and foot locations. Preserve upside-down poses, foreshortening, back views and airborne kicks exactly. Do not turn poses into standing poses. Original body/clothing/hair are not her design. Gemini has purple cat ears, two side hair buns, an ahoge, long violet-lavender hair with pinkish tips, a gold-rimmed four-point star hairclip, a navy cropped high-collar sleeveless top, pale chest inset, huge detached navy bell sleeves with white ruffled cuffs, short navy and white asymmetric ruffled skirt, long split violet coat tails with star charms, thick purple fluffy cat tail behind her pelvis, white calf boots with navy toes. Both bare hands visible, no gloves or weapons. Preserve all her large silhouette shapes and adult proportions. Her hair trails her movement and stays behind arms and hands; coat tails follow rotation. Keep EACH figure fully within the SAME cell with at least 15% margins; keep exactly the same pose and relative character size as each source. Use the entire 1536x1024 canvas, exact 4 by 3 equal-cell layout, NO grid lines, NO captions or numbers. Last unoccupied cells remain blank. Crisp uniform cel shading and dark violet outlines, not pixel art or painterly. Pure uniform RGB128,128,128 background, no floor, shadows, effects, extra characters or decorations. Do not add the original orange ribbons, original long ropes, or original clothing.')
            sheets.append(dict(name=name,path=entry['path'],source_npk=str(source),frames=indices,records=records,refs=rel(target),output=f'output/gemini_extras_v01/raw/{name}.png',prompt=prompt))
        entry['reuse']=reuse
    save(OUT/'scope.json',scope);save(DESIGN/'extras_sheets.json',sheets)
    print(json.dumps({'sheets':len(sheets),'unique_frames':sum(len(s['frames']) for s in sheets)}))

def cut_one(sheet):
    raw=ROOT/sheet['output'];im=Image.open(raw).convert('RGBA')
    img,_,_,_=load(sheet['path'],sheet['source_npk']);records=[]
    for cell,k in enumerate(sheet['frames']):
        # Cells keep exact fractions even when the generator returns another pixel resolution.
        box=(round(cell%4*im.width/4),round(cell//4*im.height/3),round((cell%4+1)*im.width/4),round((cell//4+1)*im.height/3))
        p=key_gray(im.crop(box));arr=np.array(p);labels,n=ndimage.label(arr[:,:,3]>48)
        if n:
            counts=np.bincount(labels.ravel());counts[0]=0;main=labels==counts.argmax();keep=ndimage.distance_transform_edt(~main)<3;arr[~keep]=0;p=Image.fromarray(arr)
        bbox=p.getbbox()
        if bbox is None:raise ValueError(f'{sheet["name"]} cell{cell} empty')
        if min(bbox[0],bbox[1],p.width-bbox[2],p.height-bbox[3])<2:raise ValueError(f'{sheet["name"]} cell{cell} touches cell edge')
        p=p.crop(bbox);old=image(img,k);g=img.resolve(k);scale=old.height/p.height
        p=p.resize((max(1,round(p.width*scale)),max(1,round(p.height*scale))),Image.Resampling.LANCZOS)
        # One scale preserves anatomy; original sole / local center remain stable.
        x=int(g['x'])+(old.width-p.width)//2;y=int(g['y'])+old.height-p.height
        page=Image.new('RGBA',(g.get('cw',g.get('canvas_width')),g.get('ch',g.get('canvas_height'))));page.alpha_composite(p,(x,y))
        target=OUT/'awake_frames'/Path(sheet['path']).stem/f'frame_{k:04d}.png';target.parent.mkdir(parents=True,exist_ok=True);page.save(target)
        records.append(dict(frame=k,path=rel(target),sha256=sha(target),bbox=list(page.getbbox()),source=rel(raw)))
    return records

def cut():
    sheets=json.loads((DESIGN/'extras_sheets.json').read_text('utf-8'));allrecords=[]
    for sheet in sheets:
        if (ROOT/sheet['output']).exists():allrecords.extend(cut_one(sheet))
    save(OUT/'awake_cut_manifest.json',allrecords)
    print(json.dumps({'cut_unique':len(allrecords),'expected':sum(len(x['frames']) for x in sheets)}))

def role_for(path):
    p=path.lower()
    if 'nen' in p:return 'nenmaster'
    if 'strik' in p:return 'striker'
    if 'street' in p:return 'streetfighter'
    return 'grappler'

def fit_portrait(art,size,mode='cover'):
    if mode=='cover':return ImageOps.fit(art,size,Image.Resampling.LANCZOS,centering=(.5,.30))
    fitted=ImageOps.contain(art,size,Image.Resampling.LANCZOS);page=Image.new('RGBA',size);page.alpha_composite(fitted,((size[0]-fitted.width)//2,size[1]-fitted.height));return page

def pack_img(path,img,images,metadata,entries,records,source,changed=None,version=None):
    payload=(preserve_write(img,images,metadata,changed,version)[0] if changed is not None else write_v2(images,metadata,preserve_links=True))
    chk=ImgArchive(payload)
    for k,f in enumerate(chk.frames):
        if meta(f)!=metadata[k]:raise ValueError(f'metadata differs:{path} {k}')
        if 'link' not in f and not np.array_equal(np.asarray(image(chk,k)),np.asarray(images[k])):raise ValueError(f'RGBA differs:{path} {k}')
    entries[path]=payload;records.append(dict(path=path,source_npk=str(source),frames=img.count,rgba_readback_exact=True,payload_sha256=hashlib.sha256(payload).hexdigest(),changed_frames=sorted(changed) if changed is not None else 'all_nonempty'))

def static(entries,records):
    arts={r:Image.open(OUT/f'keyart_{r}.png').convert('RGBA') for r in ROLE}
    closed={};eye_report={}
    sheet=Image.open(OUT/'keyart_sheet_closedeyes_v01.png').convert('RGBA')
    eye_boxes={
        'nenmaster': [(343,130,383,165),(395,116,442,150)],
        'striker': [(359,118,402,153),(407,118,451,150)],
        'streetfighter': [(360,100,401,135),(412,87,453,121)],
        'grappler': [(354,122,394,153),(395,108,434,141)],
    }
    for j,role in enumerate(ROLE):
        raw=sheet.crop((j%2*768,j//2*512,(j%2+1)*768,(j//2+1)*512))
        if raw.size!=arts[role].size:raise ValueError('Eye edit changed source registration')
        mask=Image.new('L',raw.size);draw=ImageDraw.Draw(mask)
        for box in eye_boxes[role]:draw.ellipse(box,fill=255)
        mask=mask.filter(ImageFilter.GaussianBlur(1))
        blink=Image.composite(raw,arts[role],mask);blink.putalpha(arts[role].getchannel('A'))
        diff=np.max(np.abs(np.asarray(blink).astype(int)-np.asarray(arts[role]).astype(int)),axis=2)>0
        outside=int(np.count_nonzero(diff & (np.asarray(mask)==0)))
        if outside:raise ValueError('Blink changed outside eye masks')
        closed[role]=blink;blink.save(OUT/f'keyart_{role}_closedeyes.png')
        eye_report[role]=dict(outside_eye_mask_changed=outside,eye_changed_pixels=int(diff.sum()),eye_boxes=eye_boxes[role])
    save(OUT/'avatar_blink_validation.json',dict(source_sha256=sha(OUT/'keyart_sheet_closedeyes_v01.png'),reports=eye_report,method='One original pose; only native eyelid patches blended inside explicit masks, original alpha and all outside-eye pixels exact.'))
    scope=json.loads((OUT/'scope.json').read_text('utf-8'))
    targets=[e['path'] for e in scope if '2nd.img' in e['path']]
    sysdb=sqlite3.connect(f'file:{ROOT / "kb/kb.sqlite"}?mode=ro',uri=True)
    paths=[r[0] for r in sysdb.execute('select distinct path from img where path like "sprite/interface/skillcutscene/%fighter_%" or path="sprite/interface2/charactercreatever2/characterillust/fighterf.img" or path like "sprite/interface2/adventurer2020/neo_fighterf_%"')]
    targets += [p for p in paths if ('/skillcutscene/' not in p or re.sub(r'^\([^)]*\)', '', Path(p).stem).startswith('fighter_'))]
    for path in targets:
        img,row,source,_=load(path);art=arts[role_for(path)];images=[];metadata=[]
        for k,f in enumerate(img.frames):
            if 'link' in f:images.append(Image.new('RGBA',(1,1)));metadata.append(meta(f));continue
            old=image(img,k);g=meta(f);size=canvas(f)
            if old.getbbox() is None or old.size==(1,1):images.append(old);metadata.append(g);continue
            if path.endswith('/fighterf.img'):
                art=key_gray(Image.open(MASTER));art=art.crop(art.getbbox());height=round(size[1]*.94);fit=art.resize((round(art.width*height/art.height),height),Image.Resampling.LANCZOS);page=Image.new('RGBA',size);page.alpha_composite(fit,(max(360,(size[0]-fit.width)//2),size[1]-fit.height))
            elif '/adventurer2020/' in path:
                # Deliberate close face, not a miniature whole-body thumbnail.
                phase=([0,.5,1,1,.5,0][k-(img.count-6)] if k>=img.count-6 else 0)
                alive=Image.blend(art,closed[role_for(path)],phase) if phase else art
                face=alive.crop((215,0,500,285));page=fit_portrait(face,size)
            else:
                page=fit_portrait(art,size)
                if '/effect/cutin/' in path:
                    # Preserve the official aperture: its alpha is presentation timing.
                    oldpage=Image.new('RGBA',size);oldpage.alpha_composite(old,(f['x'],f['y']));a=np.array(page);a[:,:,3]=np.minimum(a[:,:,3],np.asarray(oldpage)[:,:,3]);page=Image.fromarray(a)
            target=OUT/'portraits'/Path(path).stem/f'frame_{k:04d}.png';target.parent.mkdir(parents=True,exist_ok=True);page.save(target)
            bbox=page.getbbox()
            if bbox:images.append(page.crop(bbox));g.update(x=bbox[0],y=bbox[1])
            else:images.append(Image.new('RGBA',(1,1)));g.update(x=0,y=0)
            metadata.append(g)
        pack_img(path,img,images,metadata,entries,records,source)

def shared(entries,records):
    if not SHARED.exists():raise FileNotFoundError(SHARED)
    # Carry every old shared-pack IMG so installing the merged candidate is atomic.
    raw=SHARED.read_bytes()
    for row in read_npk(SHARED):entries[row['path']]=raw[row['offset']:row['offset']+row['length']]
    shared_paths=['sprite/interface2/classchange/classchange_cha/classchange_cha.img','sprite/interface2/classchange/experienceclassillust.img','sprite/interface2/awakening2/awakening_cha/awakening2_cha.img','sprite/interface2/powerwar_rvr/assault/character_cut/character_cut.img']
    preserved=0;detail=[]
    for path in shared_paths:
        img,row,source,_=load(path,SHARED);images=[image(img,k) if 'link' not in f else Image.new('RGBA',(1,1)) for k,f in enumerate(img.frames)];metadata=[meta(f) for f in img.frames]
        mapping={k:ROLE[(k-5)%4] for k in range(5,9)}
        if 'character_cut' in path:mapping={16:'nenmaster',**{start+i:ROLE[i] for start in (17,22,27) for i in range(4)}}
        changed=set()
        for k,role in mapping.items():
            if 'link' in img.frames[k] or not images[k].getbbox():continue
            size=canvas(img.frames[k]);art=Image.open(OUT/f'keyart_{role}.png').convert('RGBA');page=fit_portrait(art,size,'contain' if 'experience' not in path else 'cover')
            bbox=page.getbbox();images[k]=page.crop(bbox);metadata[k].update(x=bbox[0],y=bbox[1]);changed.add(k)
        payload,preserves_raw=preserve_write(img,images,metadata,changed,row['version']);chk=ImgArchive(payload)
        for k,f in enumerate(chk.frames):
            if 'link' in f:continue
            if k not in changed:
                if not np.array_equal(np.asarray(image(chk,k)),np.asarray(image(img,k))):raise ValueError('Other class shared portrait altered')
                if meta(f)!=meta(img.frames[k]):raise ValueError('Other class shared geometry altered')
                preserved+=1
            elif not np.array_equal(np.asarray(image(chk,k)),np.asarray(images[k])):raise ValueError('Shared target readback differs')
        entries[path]=payload;records.append(dict(path=path,source_npk=str(source),frames=img.count,changed_frames=sorted(changed),non_target_raw_compressed_blocks_preserved=preserves_raw,rgba_readback_exact=True))
        detail.append(dict(path=path,changed=sorted(changed),source_sha256=sha(SHARED)))
    save(OUT/'shared_validation.json',dict(base=rel(SHARED),base_sha256=sha(SHARED),non_target_frames_rgba_preserved=preserved,edits=detail,installed=False))

def awake(entries,records,required=True):
    scope=json.loads((OUT/'scope.json').read_text('utf-8'));missing=[]
    for spec in scope:
        path=spec['path']
        if 'awakebody' not in path:continue
        img,row,source,_=load(path,spec['source_npk']);images=[];metadata=[]
        for k,f in enumerate(img.frames):
            if 'link' in f:images.append(Image.new('RGBA',(1,1)));metadata.append(meta(f));continue
            old=image(img,k);g=meta(f)
            if not old.getbbox():images.append(old);metadata.append(g);continue
            index=int(spec.get('reuse',{}).get(str(k),k));target=OUT/'awake_frames'/Path(path).stem/f'frame_{index:04d}.png'
            if not target.exists():missing.append(f'{Path(path).stem}:{k}');continue
            page=Image.open(target).convert('RGBA');bbox=page.getbbox();images.append(page.crop(bbox));g.update(x=bbox[0],y=bbox[1]);metadata.append(g)
        if len(images)==img.count:pack_img(path,img,images,metadata,entries,records,source)
    if missing and required:raise ValueError('Missing awakening poses: '+','.join(missing))
    return missing

def glow(entries,records):
    stops=np.array([[0,0,0],[52,24,111],[117,69,222],[181,133,255],[244,230,255]],float);pos=[0,.18,.48,.78,1]
    total_pixels=0
    selected={
        'energyball': ['nentan_b.img','nentan_s.img','nencast.img','nencast_g.img'],
        'nenguard': ['renenguardglow02.img','renenguardglow01.img'],
        'nenflower': ['lightningloopd.img','over-magnetic.img','casting0d.img','castingcover2.img'],
        'strongestlowkick': ['wind-1.img','wind-2.img','wind-3.img','in-circle.img','in-line.img'],
        'suplexcyclone': ['suplexcyclonefinish03.img','suplexcycloneshock02.img','suplexcycloneshock01.img'],
        'poisonmist': ['03_explosion01_d.img','02_smoke01_d.img','02_smoke02_d.img','03_explosion02_n.img'],
    }
    family_report=[]
    for family in ['energyball','nenguard','nenflower','strongestlowkick','suplexcyclone','poisonmist']:
        pack=GAME/f'sprite_character_fighter_effect_{family}.NPK'
        if not pack.exists():continue
        family_pixels=0;written=[]
        for row in read_npk(pack):
            # No character, opaque props or summoned beings are recolored.
            if Path(row['path']).name not in selected[family]:continue
            img,_,source,_=load(row['path'],pack);images=[];metadata=[];changed=0
            pixel_budget=sum(shape(f)[0]*shape(f)[1] for f in img.frames if 'link' not in f)
            if family_pixels+pixel_budget>1_000_000 or total_pixels+pixel_budget>6_000_000:raise ValueError('Explicit glow selection exceeds fair family/global pixel budget')
            for k,f in enumerate(img.frames):
                metadata.append(meta(f))
                if 'link' in f:images.append(Image.new('RGBA',(1,1)));continue
                im=image(img,k);a=np.array(im);rgb=a[:,:,:3].astype(float)/255;mx=rgb.max(2);mask=(a[:,:,3]>0)&(mx>.02)
                if np.count_nonzero(mask):
                    luma=np.sqrt(np.sum(rgb*rgb*np.array([.2126,.7152,.0722]),axis=2));new=np.stack([np.interp(luma,pos,stops[:,c]) for c in range(3)],axis=2);a[:,:,:3][mask]=np.rint(new[mask]).astype(np.uint8);changed+=np.count_nonzero(mask)
                images.append(Image.fromarray(a,'RGBA'))
            if changed:
                pack_img(row['path'],img,images,metadata,entries,records,source)
                total_pixels+=pixel_budget
                family_pixels+=pixel_budget
                written.append(row['path'])
        if not written:raise ValueError('Every scoped skill family must have an emitted light layer')
        family_report.append(dict(family=family,pixels=family_pixels,paths=written))
    save(OUT/'glow_scope.json',dict(global_pixel_budget=6_000_000,per_family_pixel_budget=1_000_000,actual_pixels=total_pixels,families=family_report,method='Explicit luminous-layer whitelist. Body, leg, stone and other solid-object layers excluded. Original alpha/geometry/links preserved; RGB luminance maps to Gemini violet. No at-prefixed male variants included.'))

def build(partial=False):
    entries={};records=[];static(entries,records);shared(entries,records);missing=awake(entries,records,not partial);glow(entries,records)
    target=OUT/('A_Gemini_Extras_partial.NPK' if partial else 'A_Gemini_Extras_v01.NPK');target.write_bytes(write_shared_npk(sorted(entries.items())))
    rows=read_npk(target)
    for row in rows:
        with target.open('rb') as f:f.seek(row['offset']);actual=f.read(row['length'])
        if actual!=entries[row['path']]:raise ValueError('NPK payload readback differs')
    report=dict(status='partial_in_production' if missing else 'offline_candidate_ready_for_review',package=rel(target),sha256=sha(target),bytes=target.stat().st_size,entries=len(entries),records=records,missing_awakening_poses=missing,installed=False,ingame_verified=False,npk_payload_readback_exact=True,shared_base_sha256=sha(SHARED),generation='Built-in image_gen, prompts preserved in extras_sheets.json; no 65535 image API calls',limitations=['技能光效按明度映射为Gemini紫色；无at前缀包可能与男格斗共享，实机确认前不安装。'])
    save(OUT/('partial_manifest.json' if partial else 'manifest.json'),report);save(DESIGN/'extras_v01.json',report);print(json.dumps({k:report[k] for k in ['status','package','bytes','entries']},ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','cut','build','partial']);args=p.parse_args()
    {'prepare':prepare,'cut':cut,'build':build,'partial':lambda:build(True)}[args.action]()
