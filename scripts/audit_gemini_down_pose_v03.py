"""Independent original-skin/shoes versus generated knockdown pose audit.

Only writes down_pose_audit evidence and report. Landmarks are manually read
on native-coordinate rulers, never found through alpha-bounds fitting.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.optimize import linprog

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import prepare_gemini_neutral_refs as source

OUT=ROOT/'output/gemini_fighter_v03/down_pose_audit'
STAGED=ROOT/'output/gemini_fighter_v03/staged/down_pose_redraw_27_28'
RAW=ROOT/'output/gemini_fighter_v03/raw/down_pose_redraw_27_28.png'
FONT='C:/Windows/Fonts/consola.ttf'

# Hand-read on this report's fixed-world rulers. The face location is the
# visual center of exposed facial features; toe is the visible forward toe
# silhouette, excluding the heel. All carry +/-2 native px of uncertainty.
BODY = {
    27: {
        'face_visual_center': {'source':[210,350],'candidate':[215,346]},
        'upper_boot_toe': {'source':[296,333],'candidate':[297,325]},
        'lower_boot_toe': {'source':[296,387],'candidate':[298,385]},
    },
    28: {
        'face_visual_center': {'source':[204,368],'candidate':[210,360]},
        'upper_boot_toe': {'source':[301,325],'candidate':[303,325]},
        'lower_boot_toe': {'source':[301,386],'candidate':[304,385]},
    },
}
HANDS = {
    27: [
        {'id':'image_left','source_palm':[224,342],'source_wrist':[226,347],
         'candidate_palm':[224,337],'candidate_wrist':[224,340]},
        {'id':'image_right','source_palm':[240,343],'source_wrist':[235,343],
         'candidate_palm':[237,340],'candidate_wrist':[237,343]},
    ],
    28: [
        {'id':'visible_upper','source_palm':[235,339],'source_wrist':[230,341],
         'candidate_palm':[238,331],'candidate_wrist':[234,334]},
        {'id':'visible_lower','source_palm':[227,379],'source_wrist':[223,375],
         'candidate_palm':[231,381],'candidate_wrist':[228,379]},
    ],
}


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def rel(path): return Path(path).relative_to(ROOT).as_posix()


def ruler(frame, images, labels, crop, zoom, name, grid=True):
    width,height=(crop[2]-crop[0])*zoom,(crop[3]-crop[1])*zoom
    ml,mt=48,44
    page=Image.new('RGB',((width+ml+8)*len(images),height+mt+8),(36,40,48))
    pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,15)
    for col,(im,label) in enumerate(zip(images,labels)):
        x=col*(width+ml+8)+ml
        bg=Image.new('RGBA',(crop[2]-crop[0],crop[3]-crop[1]),(112,115,123,255))
        bg.alpha_composite(im.crop(crop))
        page.paste(bg.convert('RGB').resize((width,height),Image.Resampling.NEAREST),(x,mt))
        pen.text((x,2),f'{frame} {label}',font=font,fill='white')
        if grid:
            for wx in range(crop[0],crop[2]+1):
                xx=x+(wx-crop[0])*zoom
                if wx%5==0:
                    pen.line((xx,mt,xx,mt+height),fill=(70,78,90),width=1)
                    pen.text((xx+1,22),str(wx),font=font,fill=(230,220,120))
            for wy in range(crop[1],crop[3]+1):
                yy=mt+(wy-crop[1])*zoom
                if wy%5==0:
                    pen.line((x,yy,x+width,yy),fill=(70,78,90),width=1)
                    pen.text((x-45,yy),str(wy),font=font,fill=(230,220,120))
    path=OUT/f'{frame:04d}_{name}.png'
    page.save(path)
    return {'path':rel(path),'sha256':sha(path),'world_crop':list(crop),'scale':zoom,
            'native_pixels_per_grid_major':5,'labels':labels,'alpha_fit':False}


def body_fit():
    records=[{'frame':f,'id':k,**v} for f,points in BODY.items() for k,v in points.items()]
    a=np.array([r['candidate'] for r in records],dtype=float)
    b=np.array([r['source'] for r in records],dtype=float)
    am,bm=a.mean(axis=0),b.mean(axis=0)
    s=float(np.sum((a-am)*(b-bm))/np.sum((a-am)**2))
    t=bm-s*am
    predicted=s*a+t
    residual=predicted-b
    for r,p,e in zip(records,predicted,residual):
        r['predicted_source']=p.tolist();r['residual_xy']=e.tolist();r['residual_l2']=float(np.linalg.norm(e))
    # An independent Chebyshev minimization checks whether choosing a different
    # common S,T can bring every nominal body coordinate inside +/-2 px.
    matrix=[];rhs=[]
    for new,old in zip(a,b):
        for k in range(2):
            row=[new[k],1.0 if k==0 else 0.0,1.0 if k==1 else 0.0,-1.0]
            matrix.append(row);rhs.append(old[k])
            matrix.append([-row[0],-row[1],-row[2],-1.0]);rhs.append(-old[k])
    lp=linprog([0,0,0,1],A_ub=matrix,b_ub=rhs,bounds=[(0.01,None),(None,None),(None,None),(0,None)],method='highs')
    assert lp.success
    return {'formula':'source_world_xy = S * candidate_world_xy + T',
            'body_points_only':True,'hand_points_used':False,'alpha_bounds_used':False,'rotation_used':False,
            'least_squares':{'S':s,'T':t.tolist(),'rms_coordinate_px':float(np.sqrt(np.mean(residual**2))),
                             'max_abs_coordinate_px':float(np.max(np.abs(residual))),'records':records},
            'minimax':{'S':float(lp.x[0]),'T':lp.x[1:3].tolist(),'minimum_possible_max_abs_coordinate_px':float(lp.x[3]),
                       'all_nominal_body_coordinates_within_2px':bool(lp.x[3]<=2.0)},
            'applied':False,'purpose':'Diagnostic only. Approximate manual points carry +/-2px each; this is not an exact anatomical proof or permission to publish a calibration.'}


def annotated_body(frame, original, candidate):
    crop=(195,312,315,400);z=10;ml=48;mt=44;w=1200;h=880
    info=ruler(frame,[original,candidate],['ORIGINAL: MANUAL BODY POINTS','NEW: MANUAL BODY POINTS'],crop,z,'body_points_ruler')
    path=ROOT/info['path'];page=Image.open(path).convert('RGB');p=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,17)
    for col,key in enumerate(['source','candidate']):
        x0=col*(w+ml+8)+ml
        for i,(name,point) in enumerate(BODY[frame].items(),start=1):
            x,y=point[key];x=x0+(x-crop[0])*z;y=mt+(y-crop[1])*z
            p.ellipse((x-6,y-6,x+6,y+6),outline=(255,40,255),width=2)
            p.text((x+9,y-17),str(i),font=font,fill=(255,240,255))
    page.save(path);info['sha256']=sha(path);info['manual_point_order']=list(BODY[frame])
    return info


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    report={'schema':1,'raw':{'path':rel(RAW),'sha256':sha(RAW)},
            'measurement_method':'Manual anatomical landmark reading on original-world pixel rulers. No alpha-box fit, no hand points in body calibration.',
            'manual_uncertainty_native_px':2,'native_writes':False,'config_writes':False,'issue_writes':False,
            'status':'requires_pose_redraw','frames':[]}
    for frame in [27,28]:
        skin=source.world('skin/ft_body0000',frame)
        shoes=source.composite(frame,source.SHOES)
        original=skin.copy();original.alpha_composite(shoes)
        for kind,im in [('source_skin',skin),('source_skin_shoes',original)]: im.save(OUT/f'{frame:04d}_{kind}.png')
        candidate=Image.open(STAGED/f'{frame:04d}.png').convert('RGBA')
        images=[original,candidate]
        labels=['ORIGINAL SKIN+SHOES (NO HAIR/CLOTHES)','NEW STAGED']
        boards=[ruler(frame,images,labels,(195,312,315,400),10,'body_ruler'),
                ruler(frame,images,labels,(195,312,315,400),10,'body_clean',False),
                ruler(frame,[skin,candidate],['ORIGINAL SKIN ONLY','NEW STAGED'],(195,330,245,375),20,'face_ruler'),
                ruler(frame,images,labels,(270,315,310,345),24,'upper_boot_ruler'),
                ruler(frame,images,labels,(270,365,310,395),24,'lower_boot_ruler'),
                ruler(frame,[skin,candidate],['ORIGINAL SKIN ONLY','NEW STAGED'],(215,328,246,387),24,'hands_ruler')]
        boards.append(annotated_body(frame,original,candidate))
        body=[]
        for name,p in BODY[frame].items():
            body.append({'id':name,**p,'candidate_minus_source_xy':(np.array(p['candidate'])-p['source']).tolist(),
                         'manual_uncertainty_native_px':2})
        hands=[]
        for hand in HANDS[frame]:
            hands.append({**hand,'palm_candidate_minus_source_xy':(np.array(hand['candidate_palm'])-hand['source_palm']).tolist(),
                          'wrist_candidate_minus_source_xy':(np.array(hand['candidate_wrist'])-hand['source_wrist']).tolist(),
                          'manual_uncertainty_native_px':2,'used_in_body_fit':False})
        report['frames'].append({'frame':frame,'staged_path':rel(STAGED/f'{frame:04d}.png'),
            'staged_sha256':sha(STAGED/f'{frame:04d}.png'),
            'source_skin_path':rel(OUT/f'{frame:04d}_source_skin.png'),'source_skin_sha256':sha(OUT/f'{frame:04d}_source_skin.png'),
            'source_skin_shoes_path':rel(OUT/f'{frame:04d}_source_skin_shoes.png'),'source_skin_shoes_sha256':sha(OUT/f'{frame:04d}_source_skin_shoes.png'),
            'rulers':boards,'body_landmarks':body,'hands':hands,
            'unmeasurable_landmarks':{'upper_ankle':None,'lower_ankle':None,'hip_center':None,'shoulder_joint_center':None},
            'unmeasurable_reason':'True anatomical ankle centers are hidden by opaque high boots; hip/shoulder joints are hidden by costume/hair. Boot openings/folds are not substituted for joints. These locations cannot be established to +/-2 px.'})
    report['uniform_group_calibration']=body_fit()
    report['decision']={
        'one_uniform_S_T_validated':False,'recommendation':'Reject as a source-pose replacement; request pose redraw rather than apply a shared body correction.',
        'body_reasons':['27: upper toe is about 8px above source but lower toe only about 2px above; foot spread/orientation differs.',
                        '28: toes are close while visible face is about 6px right and 8px above source.',
                        'The best common uniform S,T still leaves body-coordinate residuals beyond the +/-2px measurement scale.'],
        'hand_reasons':['27 fists are about 5px and 3px high; left wrist about 7px high.',
                        '28 upper fist is about 8px high while lower fist is about 2px low and 4px right. Their distinct arm endpoints cannot be repaired by a common body translation.'],
        'confidence_limit':'All manual point locations are approximate +/-2 native pixels. Face and toe design differ between characters; measurements do not claim hidden skeleton recovery. Obscured joints remain null.',
        'forbidden_shortcuts':['Do not use hand points to fit body scale.','Do not alpha-box fit.','Do not distort individual limbs or move weapons to conceal grip errors.']}
    report['source_avatar_layers']=source.SOURCES
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps({'frames':len(report['frames']),'report':rel(OUT/'report.json')}))


if __name__=='__main__':main()
