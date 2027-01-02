"""Rescale only Gemini repair frames with a frozen, verified final palette.

No full-final pass: unaffected native PNGs are byte preserved. Re-runs restore
the saved selection rows, so factors never accumulate. Run before stability.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parents[1]
os.environ['PATCH_ID']='gemini_fighter'
sys.path.insert(0,str(ROOT/'.claude/skills/dnf-character-patch/scripts'))
from kit import art, process
from kit.config import P
from kit.source import figure_mask

WORK=P.out/'repair_scale'
DEFAULT={**{str(i):1.07 for i in [43,44,45,46,126,127,128,129]},'125':.898}

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf-8')

def render(ident,report,row,palette):
    color,alpha=process.graded(ident,row,report['window'])
    sprite=art.finish(color,alpha,palette)
    left,top=art.placement(report['window'],row['scale'],row['offset'][0]+row['track'][0],row['offset'][1]+row['track'][1])
    world=Image.new('RGBA',(P.canvas+400,P.canvas+400));world.paste(sprite,(left+200,top+200))
    return world.crop((200,200,200+P.canvas,200+P.canvas))

def foot_feature(image,slot):
    alpha=np.array(image.getchannel('A'))>128
    source=figure_mask(slot);ys,xs=np.where(source)
    band=source[int(ys.max()-(ys.max()-ys.min())*.22):ys.max()+1]
    cols=np.where(band.any(0))[0]
    left,right=max(0,int(cols.min())-6),min(P.canvas,int(cols.max())+7)
    rows=np.where(alpha[:,left:right].any(1))[0]
    bottom=int(rows.max())
    y,x=np.where(alpha[max(0,bottom-2):bottom+1,left:right])
    return [float(x.mean()+left),bottom]

def run(apply=False,factors_path=None,refresh=False):
    WORK.mkdir(parents=True,exist_ok=True)
    factors=json.loads(factors_path.read_text('utf-8')) if factors_path else DEFAULT
    targets={int(k):float(v) for k,v in factors.items()}
    manifests=WORK/'baseline.json';pal_path=WORK/'palette.png'
    owners={i:c['id'] for c in P.clips() for i in range(c['start'],c['end']+1)}
    if manifests.exists() and not refresh:
        baseline=json.loads(manifests.read_text('utf-8'))
        palette=Image.open(pal_path)
    else:
        identifiers=[c['id'] for c in P.clips()]
        palette=process.collect_palette(identifiers)
        reproduction={}
        for slot in [0,4,9,17,42,43,44,47,125,126,128,130]:
            ident=owners[slot];report=process.selection(ident);row=next(r for r in report['frames'] if r['slot']==slot)
            expected=np.array(Image.open(P.out/f'native_frames/{slot:04d}.png').convert('RGBA'));actual=np.array(render(ident,report,row,palette))
            visible=(expected[...,3]>0)|(actual[...,3]>0)
            error=int(np.abs(expected.astype(np.int16)-actual.astype(np.int16))[visible].max(initial=0))
            if error:raise ValueError(f'Frozen palette reproduction mismatch for {slot}: {error}')
            reproduction[str(slot)]=error
        saved=Image.new('P',(1,1));saved.putpalette(palette.getpalette());saved.save(pal_path)
        baseline=dict(selection={ident:process.selection(ident) for ident in sorted({owners[i] for i in targets})},
                      source_sha256={str(i):sha(P.out/f'native_frames/{i:04d}.png') for i in targets},palette_reproduction_max_rgba_error=reproduction)
        save(manifests,baseline)
        for slot in targets:
            image=Image.open(P.out/f'native_frames/{slot:04d}.png');(WORK/'before').mkdir(exist_ok=True);image.save(WORK/f'before/{slot:04d}.png')
    others={p.name:sha(p) for p in (P.out/'native_frames').glob('*.png') if int(p.stem) not in targets}
    results=[];rows_by_clip={};images={}
    for slot,factor in targets.items():
        ident=owners[slot];report=copy.deepcopy(baseline['selection'][ident]);row=next(r for r in report['frames'] if r['slot']==slot)
        before=render(ident,report,row,palette);old_feature=foot_feature(before,slot)
        row['scale']=round(row['scale']*factor,6)
        after=render(ident,report,row,palette);new_feature=foot_feature(after,slot)
        dx=int(round(old_feature[0]-new_feature[0]));dy=int(old_feature[1]-new_feature[1])
        row['offset']=[row['offset'][0]+dx,row['offset'][1]+dy]
        if 'offset_before_ground' in row:row['offset_before_ground']=[row['offset_before_ground'][0]+dx,row['offset_before_ground'][1]+dy]
        row['final_native_size_correction']=factor
        after=render(ident,report,row,palette)
        folder=WORK/'staged';folder.mkdir(exist_ok=True);after.save(folder/f'{slot:04d}.png');images[slot]=after
        rows_by_clip.setdefault(ident,{})[slot]=row
        results.append(dict(slot=slot,factor=factor,scale_before=next(r for r in baseline['selection'][ident]['frames'] if r['slot']==slot)['scale'],scale_after=row['scale'],
                            old_foot_feature=old_feature,new_foot_feature=foot_feature(after,slot),placement_correction=[dx,dy],bbox_before=list(before.getbbox()),bbox_after=list(after.getbbox())))
    # Same world coordinates and exact pixel scale as the animation reviewer.
    for name,slots,crop in [('jump',[42,43,44,45,46,47],(205,265,285,390)),('dash',[125,126,127,128,129,130],(195,270,325,390))]:
        w,h=crop[2]-crop[0],crop[3]-crop[1];scale=4;b=Image.new('RGB',(len(slots)*(w*scale+8),2*(h*scale+24)),(43,50,64));pen=ImageDraw.Draw(b)
        for row_index in range(2):
            for k,slot in enumerate(slots):
                im=Image.open(WORK/f'before/{slot:04d}.png').convert('RGBA') if slot in targets else Image.open(P.out/f'native_frames/{slot:04d}.png').convert('RGBA')
                if row_index and slot in images:im=images[slot]
                part=im.crop(crop).resize((w*scale,h*scale),Image.Resampling.NEAREST);x=k*(w*scale+8);y=row_index*(h*scale+24);b.paste(part,(x,y+24),part);pen.text((x+5,y+5),f'{"After" if row_index else "Before"} {slot}',fill='white')
        b.save(WORK/f'{name}_comparison.png')
    if apply:
        for ident,replacements in rows_by_clip.items():
            current=process.selection(ident)
            for k,row in enumerate(current['frames']):
                if row['slot'] in replacements:current['frames'][k]=replacements[row['slot']]
            process.store(ident,current)
        for slot,image in images.items():image.save(P.out/f'native_frames/{slot:04d}.png')
    assert all(sha(P.out/'native_frames'/name)==digest for name,digest in others.items())
    report=dict(applied=apply,palette_sha256=sha(pal_path),palette_reproduction_max_rgba_error=baseline['palette_reproduction_max_rgba_error'],frames=results,
                factors=factors,other_frames_byte_unchanged=len(others),after_sha256={str(i):sha(P.out/f'native_frames/{i:04d}.png') for i in targets} if apply else {},
                method='Render HD again with frozen final96-color palette; correct only individual repair scales and preserve measured sole feature. No whole-clip scaling, no regeneration, no global final.')
    save(WORK/'report.json',report);print(json.dumps(dict(applied=apply,report=str(WORK/'report.json')),ensure_ascii=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--apply',action='store_true');parser.add_argument('--factors',type=Path);parser.add_argument('--refresh-baseline',action='store_true');args=parser.parse_args()
    run(args.apply,args.factors,args.refresh_baseline)
