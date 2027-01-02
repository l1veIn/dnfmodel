"""Secondary-only idle animation; anatomy and entire ankle/boot regions are locked.

This is animation sampling of an existing sprite, not a painted replacement.
The former head/neck realignment and narrow transition bands are not used.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from scipy import ndimage
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import render_gemini_revision_v02 as renderer
OUT=ROOT/'output/gemini_fighter_v02'
OLD=ROOT/'output/gemini_fighter_v01/native_frames'


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def bump(shape, box):
    y,x=np.indices(shape)
    x0,y0,x1,y1=box
    # Smooth compact envelope: zero value and slope at all ROI boundaries.
    xx=np.clip((x-x0)/(x1-x0),0,1); yy=np.clip((y-y0)/(y1-y0),0,1)
    return (np.sin(np.pi*xx)**2)*(np.sin(np.pi*yy)**2)


def create(ident,frames,hair_phases,cloth_phases):
    basepath=OLD/f'{frames[0]:04d}.png'
    base=np.array(Image.open(basepath).convert('RGBA'))
    h,w=base.shape[:2]; yy,xx=np.indices((h,w),dtype=float)
    rgb=base[...,:3].astype(float)
    skin=(base[...,3]>0)&(rgb[...,0]>135)&(rgb[...,0]-rgb[...,2]>10)&(rgb[...,0]-rgb[...,1]>5)&(rgb[...,1]-rgb[...,2]<35)
    protected=skin.copy()
    protected[250:302,236:271]=True  # full skull, face and neck
    protected[290:400,235:276]=True  # torso and central pelvis/legs
    protected[328:,:]=True          # whole lower body, including ankles and boots
    # Entire hand neighborhoods, not only tips or a center pixel.
    if ident=='combat_idle':
        protected[289:311,239:258]=True
        protected[290:312,272:292]=True
        hair_boxes=[(208,272,243,327)]
        cloth_boxes=[(271,307,291,327),(215,302,238,327)]
    else:
        protected[314:338,232:251]=True
        protected[314:338,262:282]=True
        hair_boxes=[(209,273,243,327),(259,281,282,323)]
        cloth_boxes=[(214,308,238,327),(268,307,288,327)]
    clearance=np.clip(ndimage.distance_transform_edt(~protected)/7,0,1)
    hair=np.maximum.reduce([bump((h,w),b) for b in hair_boxes])*clearance
    cloth=np.maximum.reduce([bump((h,w),b) for b in cloth_boxes])*clearance
    premult=base.astype(float)/255; premult[...,:3]*=premult[...,3:]
    rendered={}; checks=[]
    for frame,hp,cp in zip(frames,hair_phases,cloth_phases):
        dx=1.1*hp*hair+0.8*cp*cloth
        dy=0.35*hp*hair-0.65*cp*cloth
        # Conservative inverse-map Jacobian bound, far from the old 5px/3px folds.
        dxx=np.gradient(dx,axis=1); dxy=np.gradient(dx,axis=0)
        dyx=np.gradient(dy,axis=1); dyy=np.gradient(dy,axis=0)
        jac=(1-dxx)*(1-dyy)-dxy*dyx
        if jac.min()<0.5: raise ValueError('Non-smooth secondary flow')
        sampled=np.stack([ndimage.map_coordinates(premult[...,c],[yy-dy,xx-dx],order=1,mode='constant',cval=0) for c in range(4)],axis=2)
        a=sampled[...,3]; color=np.clip(sampled[...,:3]/np.maximum(a[...,None],1e-8),0,1)
        result=np.dstack([np.rint(color*255).astype('uint8'),(a>=.5).astype('uint8')*255])
        untouched=(np.abs(dx)+np.abs(dy))<1e-9
        result[untouched]=base[untouched]
        result[protected]=base[protected]
        assert np.array_equal(result[328:],base[328:])
        assert np.array_equal(result[protected],base[protected])
        im=Image.fromarray(result,'RGBA'); target=OUT/'native_frames'/f'{frame:04d}.png'; im.save(target)
        rendered[frame]=im
        checks.append({'frame':frame,'sha256':sha(target),'protected_changed_pixels':int(np.any(result[protected]!=base[protected],axis=1).sum()),
                       'lower_body_changed_pixels':int(np.any(result[328:]!=base[328:],axis=2).sum()),
                       'all_changed_pixels':int(np.any(result!=base,axis=2).sum()),'min_inverse_jacobian':float(jac.min()),
                       'hair_phase':hp,'cloth_phase':cp})
    renderer.board({'id':ident,'frames':frames,'crop':[195,240,310,405]},rendered)
    # Native-sized anatomy remains fixed; enlarged GIF is for visible cloth inspection.
    gif=[]
    for f in frames:
        page=Image.new('RGBA',(230,330),(40,47,61,255)); page.alpha_composite(rendered[f].crop((195,240,310,405)).resize((230,330),Image.Resampling.NEAREST));gif.append(page.convert('RGB'))
    gif[0].save(OUT/'boards'/ident/'secondary.gif',save_all=True,append_images=gif[1:],duration=140,loop=0)
    return {'id':ident,'base':str(basepath.relative_to(ROOT)),'base_sha256':sha(basepath),'frames':frames,
            'method':'Existing pose held pixel-identical; smooth <=1.1px flow restricted to loose hair/outer-cloth regions, all anatomy and y>=328 locked.',
            'protected_skin_and_face':True,'entire_ankles_and_boots_locked':True,'checks':checks}


def main():
    reports=[create('combat_idle',list(range(4,9)),[0,1,.4,-.8,-.3],[.3,0,1,.4,-.8]),
             create('buff_cast',list(range(109,113)),[0,1,.3,-.7],[.4,-.3,1,0])]
    p=OUT/'secondary_animation_report.json'; p.write_text(json.dumps({'schema':1,'reports':reports,'applied':True,'game_writes':False},ensure_ascii=False,indent=2),'utf-8')
    print(json.dumps({'frames':sum(len(r['frames']) for r in reports),'all_protected_pixels_unchanged':True,'report':str(p)},ensure_ascii=False))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8'); main()
