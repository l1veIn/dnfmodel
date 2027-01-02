"""Cel-compose four genuinely painted idle keys; never create procedural motion.

Combat keeps its painted whole-body motion and shares only ankle/foot pixels.
Buff shares the anatomy that the official source holds still, while retaining
the four separately drawn hair and loose-fabric shapes. No local deformation,
hand graft, optical flow, or invented extra phase is performed.
"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image,ImageDraw,ImageFont
from scipy import ndimage

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import render_gemini_revision_v02 as render
OUT=ROOT/'output/gemini_fighter_v03'
DESIGN=ROOT/'design/gemini_fighter/revision_v03'
render.OUT=OUT
render.DESIGN=DESIGN


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p): return json.loads(p.read_text('utf-8'))
def save(p,o):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(o,ensure_ascii=False,indent=2)+'\n','utf-8')


def recover_measurement_inputs(jobs):
    """Archive exactly the uncalibrated inputs actually read on the rulers."""
    expected=read(OUT/'manual_idle_drawings.json')['measurements']
    render.OUT=OUT/'measurement_inputs'
    render.DESIGN=DESIGN/'no_calibration_for_input_archive'
    records=[]
    for job in jobs:
        spec=copy.deepcopy(job)
        raw=OUT/'raw'/('buff_cast_four_v01.png' if job['id']=='buff_cast_four' else 'combat_idle_four.png')
        spec['raw_path']=str(raw)
        spec['replace_frames']=[]
        spec['candidate_label']='measured_input'
        if job['id']=='buff_cast_four':spec['cell_top_padding_raw_px']=16
        render.render(spec,False)
        for row in expected:
            if row['job']!=job['id']:continue
            p=render.OUT/'staged'/job['id']/f"{row['frame']:04d}.png"
            if sha(p)!=row['input_sha256']:
                raise ValueError(f'Cannot reproduce measured input: {p}')
            records.append({'original_measurement_path':row['input'],'archived_path':str(p.relative_to(ROOT)),
                            'sha256':sha(p),'exact_original_sha_reproduced':True})
    render.OUT=OUT;render.DESIGN=DESIGN
    save(OUT/'measurement_inputs/archive_manifest.json',{'schema':1,'records':records})


def line_region(shape,points,radius):
    yy,xx=np.indices(shape); mask=np.zeros(shape,bool)
    for p,q in zip(points[:-1],points[1:]):
        px,py=p;qx,qy=q;vx,vy=qx-px,qy-py
        t=np.clip(((xx-px)*vx+(yy-py)*vy)/max(vx*vx+vy*vy,1e-8),0,1)
        mask|=(xx-px-t*vx)**2+(yy-py-t*vy)**2<=radius*radius
    return mask


def buff_anatomy_mask(arrays):
    mask=np.zeros((500,500),bool)
    # Pale exposed skin across all four drawings, with its immediate outline.
    for arr in arrays:
        c=arr[...,:3].astype(float)
        skin=(arr[...,3]>0)&(c[...,0]>140)&(c[...,1]>90)&(c[...,2]>80)&(c[...,0]-c[...,2]>15)&(c[...,0]-c[...,1]>5)&(c[...,1]-c[...,2]<20)
        mask|=ndimage.binary_dilation(skin,iterations=2)
    mask[262:301,230:265]=True  # same painted head and face in this held pose
    torso=Image.new('1',(500,500))
    ImageDraw.Draw(torso).polygon([(236,294),(255,294),(261,305),(258,330),(237,330),(233,309)],fill=1)
    mask|=np.array(torso).astype(bool)
    mask|=line_region(mask.shape,[(233,307),(229,318),(229,324)],5)
    mask|=line_region(mask.shape,[(258,307),(263,319),(264,324)],5)
    # The boots stay fixed; exclude the violet tail/coat from the upper mask.
    yy,xx=np.indices(mask.shape)
    for arr in arrays:
        c=arr[...,:3].astype(float)
        white=(arr[...,3]>0)&(c.min(2)>125)&(c.max(2)-c.min(2)<45)
        region=(yy>=350)&(yy<370)&(xx>=225)&(xx<=272)
        mask|=ndimage.binary_dilation(white&region,iterations=2)&region
    mask[370:]=True
    return mask


def gif_compare(job,images,kind):
    frames=list(images)
    box=tuple(job['crop']);z=3;w=(box[2]-box[0])*z;h=(box[3]-box[1])*z
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',17)
    pages=[]
    for f in frames:
        source=render.source.composite(f,render.source.ORDER) if kind=='none' else render.pilot.official_armed(f,kind)
        old=Image.open(ROOT/'output/gemini_fighter_v02/native_frames'/f'{f:04d}.png').convert('RGBA')
        new=images[f]
        page=Image.new('RGB',(w*3,h+26),(36,42,54))
        for i,(title,im) in enumerate([('原版',source),('v02',render.armed(old,f,kind)),('v03候选',render.armed(new,f,kind))]):
            bg=Image.new('RGBA',(box[2]-box[0],box[3]-box[1]),(104,109,121,255));bg.alpha_composite(im.crop(box))
            page.paste(bg.convert('RGB').resize((w,h),Image.Resampling.NEAREST),(i*w,26))
            ImageDraw.Draw(page).text((i*w+8,2),title,font=font,fill='white')
        pages.append(page)
    target=OUT/'final_boards'/job['id']/f'{kind}.gif'
    target.parent.mkdir(parents=True,exist_ok=True)
    # Match the current review board's default10fps comparison preview.
    # This is not a claim that encrypted in-game ANI timings were recovered.
    pages[0].save(target,save_all=True,append_images=pages[1:],duration=100,loop=0)


def main():
    jobs=read(DESIGN/'idle_jobs.json')['jobs']
    recover_measurement_inputs(jobs)
    reports=[]
    for job in jobs:
        ident=job['id']; arrays=[np.array(Image.open(OUT/'staged'/ident/f'{f:04d}.png').convert('RGBA')) for f in job['frames']]
        base=arrays[0]
        mask=np.zeros((500,500),bool)
        if ident=='combat_idle_four':
            mask[370:]=True
            note='Four separately painted whole-body phases retained above anatomical ankles; ankle-to-sole layer shares the first painted key.'
        else:
            mask=buff_anatomy_mask(arrays)
            note='Official body is exactly held; share the painted anatomy/boots from key1, retain the four independent painted hair and loose-fabric layers.'
        maskpath=OUT/'cel_masks'/f'{ident}.png';maskpath.parent.mkdir(parents=True,exist_ok=True)
        Image.fromarray(mask.astype('uint8')*255).save(maskpath)
        images={};checks=[]
        for slot,k in zip(job['native_slots'],job['native_cell_mapping']):
            before=arrays[k]; a=before.copy();a[mask]=base[mask]
            assert np.array_equal(a[mask],base[mask])
            assert np.array_equal(a[~mask],before[~mask])
            p=OUT/'prepared_native'/f'{slot:04d}.png';p.parent.mkdir(parents=True,exist_ok=True)
            im=Image.fromarray(a,'RGBA');im.save(p);images[slot]=im
            visible=(a[...,3]>0)|(base[...,3]>0)
            changed=np.any(a!=base,axis=2)&visible
            checks.append({'frame':slot,'cell':k,'sha256':sha(p),'shared_layer_changed_pixels':0,
                           'painted_visible_changed_pixels_from_key1':int(changed.sum()),
                           'unshared_pixels_exact_generated_paint':True})
        previous=render.OUT;render.OUT=OUT/'final_boards_container'
        spec={**job,'candidate_label':'v03_cel_candidate'}
        render.board(spec,images)
        render.OUT=previous
        for kind in ['none','tonfa','boxglove']:gif_compare(job,images,kind)
        reports.append({'id':ident,'four_painted_keys':4,'native_slots':job['native_slots'],
                        'cel_mask':str(maskpath.relative_to(ROOT)),'cel_mask_sha256':sha(maskpath),
                        'method':note,'procedural_micro':False,'local_warp':False,'displacement_field':False,
                        'checks':checks})
    save(OUT/'cel_composition_report.json',{'schema':1,'status':'prepared_for_geometry_review_not_published',
            'reports':reports,'current_patch_untouched':True,'game_writes':False})
    print(json.dumps({'prepared_frames':sum(len(r['checks'])for r in reports),'shared_layer_changed_pixels':0,
                      'local_warp':False,'procedural_micro':False},ensure_ascii=False))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');main()
