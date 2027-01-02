"""Read-only exact-pose references for the user-audited Gemini v02 repair.

Each action owns a single crop/mapping. All skin and footwear pixels survive;
braid, original clothes and facial accessory never enter the neutral guide.
Unknown manual joints are null, never copied from weapon alpha centroids.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import distance_transform_edt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import prepare_gemini_neutral_refs as src
import render_gemini_pilot as weapon

OUT = ROOT / 'output/gemini_fighter_v02/refs'
DESIGN = ROOT / 'design/gemini_fighter/revision_v02'
FONT = 'C:/Windows/Fonts/consola.ttf'
NOTES = {
 '战斗待机': 'Frame4–8: feet AND ankles stay fixed, not merely toe tips. Keep joins natural; small upper clothing and hair micro-motion. Do not redraw five different body sizes.',
 '奔跑': 'Consecutive run17–24. User accepts old17/18. User frame18 has anatomical LEFT hand/RIGHT leg in front and RIGHT hand/LEFT leg behind; exchange sides smoothly by user21 (tool20), return by user25(tool24). Do not duplicate first stride for all8. Head/torso remain stable while legs cycle.',
 '肩撞与冲击': 'Consecutive34–41 low crouched shoulder charge. Right hand naturally raised behind, LEFT shoulder drives forward. Limbs largely maintain their relative arrangement; compress and release body for force, not a sequence of unrelated punches. Original face remains complete in all frames.',
 '跳跃': 'Consecutive42–48 jump. Read skin body rather than braid: copy head/torso, hands, bent/straight legs and facing exactly. Source braid is absent from this reference.',
 '普通攻击一': '52–53 first ordinary punch; preserve anatomical body height and exact both wrist/fist endpoints, with separate original weapon overlay.',
 '普通攻击二起手': '54–55 next attack preparation; exact both wrists and fists, never infer hand from original hair or weapon center of mass.',
 '上勾拳与崩拳': '56–63 rising hook and burst punch; preserve body dimensions and source wrist/fist motion, not generic boxing poses.',
 '高踢与踢击': '64–70 kicks. User67–69(tool66–68) BOTH hands are BEHIND the back, not guard fists near face; tool69 head must be intact and unwarped. Hair is no hand or weapon.',
 '抛投准备': '74–78 ONE-HAND charging, linked directly into79–82 release. First four frames74–77 keep body almost still, only the right hand moves. Tool78 whole body presses DOWN ending charge. Do not turn this into a two-hand grab.',
 '投掷与发射': '79–82 directly follow74–78 charge. Body limbs almost fixed across four release frames; larger hair/clothing lift and settle portray force. Do not invent four different throws.',
 '翻身投掷': '83–88 turn-and-throw. User84(tool83) right hand charges behind. User85/86(tool84/85) RIGHT arm shoots forward, body turns with BACK toward camera. Do not put left hand in front. User text85,85 treated as ambiguous typo; exact skin/source must decide.',
 '下段踢与高踢': '89–96 consecutive low/high kick. Preserve original height and both hand endpoints; final head intact. Wide source kicks extend beyond old crop x341, so follow this action mapping.',
 '背摔与空绞': '97–102 back throw and aerial spin; user99(tool98) head must not be squashed. Preserve inverted or backbent poses instead of upright reinterpretations.',
 '骑乘击打': '103–108 mounted ground-and-pound on an opponent. Both fists alternate strikes downward to the SAME straight line over the floor enemy, not lateral boxing; preserve body proportions and exact wrists.',
 '加buff施法': '109–112 power charge: ENTIRE BODY stays fixed, while hair and clothing flutter/micro-move to convey aura. Do not shake face, limbs, shoes or torso.',
 '踩踏与跃起': '113–116 difficult aerial stomp: FACE always looks toward the character’s own FEET/target below. Large hair motion is accepted. Do not look at camera or forward away from feet.',
 '腾空连段': '117–124 airborne combo, original body proportions and native weapon-hand points must remain correct; all8 are consecutive.',
 '冲刺攻击': '125–129 dash attack: exact body height, wrists, anatomical head and source face direction; no head/neck local stretching.',
 '连段与收招': '130–135 combo recovery. User131–134(tool130–133) BACK toward CAMERA, RIGHT hand/RIGHT leg in front, elbow strikes forward. Do not replace with front-view runner. Source reach exceeds old worldcrop x341.',
}


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def load_landmarks():
    rows = {}
    for path in [ROOT/'output/gemini_weapon_audit/manual_landmarks.json',
                 ROOT/'output/gemini_neutral_pilot/walk_source_landmarks.json',
                 DESIGN/'source_landmarks_late.json',
                 DESIGN/'source_landmarks.json',
                 DESIGN/'source_landmarks_attacks.json']:
        if path.is_file():
            payload = json.loads(path.read_text('utf-8'))
            for row in payload['frames']:
                rows[row['frame']] = row
    return rows


def make_guides(frames, images, crop, path, landmarks):
    record=src.make_grid(frames,images,crop,path)
    page=Image.open(path).convert('RGB');pen=ImageDraw.Draw(page)
    scale=record['uniform_scale'];cw,ch=record['cell_size']
    w,h=crop[2]-crop[0],crop[3]-crop[1]
    pad_x,pad_y=(cw-round(w*scale))//2,(ch-round(h*scale))//2
    for cell,frame in enumerate(frames):
        dx,dy=cell%4*cw+pad_x,cell//4*ch+pad_y
        for hand in landmarks.get(frame,{}).get('hands') or []:
            f=hand.get('fist_or_palm_center');wr=hand.get('wrist_center')
            if f is not None:
                fp=(dx+(f[0]-crop[0])*scale,dy+(f[1]-crop[1])*scale)
                pen.ellipse([fp[0]-8,fp[1]-8,fp[0]+8,fp[1]+8],outline=(255,0,255),width=3)
            if wr is not None:
                wp=(dx+(wr[0]-crop[0])*scale,dy+(wr[1]-crop[1])*scale)
                pen.ellipse([wp[0]-4,wp[1]-4,wp[0]+4,wp[1]+4],fill=(0,235,255))
                if f is not None:pen.line([fp,wp],fill=(0,235,255),width=2)
    page.save(path);record['sha256']=src.digest(path)
    record['manual_hand_anchor_frames']=[f for f in frames if f in landmarks]
    return record


def inspection(frames, maps, crop, path):
    """Three actual-source views per frame, fixed original world ruler."""
    z=4; w=(crop[2]-crop[0])*z; h=(crop[3]-crop[1])*z+25
    page=Image.new('RGB',(w*3,h*len(frames)),(70,76,84)); pen=ImageDraw.Draw(page)
    font=ImageFont.truetype(FONT,13)
    for i,frame in enumerate(frames):
        for j,(label,images) in enumerate(maps):
            x,y=j*w,i*h+25
            image=images[frame].crop(crop).resize((w,h-25),Image.Resampling.NEAREST)
            page.paste(image,(x,y),image)
            pen.text((x+3,y-22),f'{frame:03d} {label}',font=font,fill='white')
            for xx in range(math.ceil(crop[0]/5)*5,crop[2]+1,5):
                xp=x+(xx-crop[0])*z
                pen.line([(xp,y),(xp,y+h-25)],fill=(80,111,116))
                if xx%10==0:pen.text((xp+1,y+1),str(xx),font=font,fill=(90,230,230))
            for yy in range(math.ceil(crop[1]/5)*5,crop[3]+1,5):
                yp=y+(yy-crop[1])*z
                pen.line([(x,yp),(x+w,yp)],fill=(80,111,116))
                if yy%10==0:pen.text((x+1,yp+1),str(yy),font=font,fill=(90,230,230))
    page.save(path)


def check_each_hand(frame, row, skin, directory):
    """Hard error for off-body targets; emit readable12x source triptychs."""
    alpha=np.array(skin.getchannel('A'))>0
    distance=distance_transform_edt(~alpha)
    details=[]
    font=ImageFont.truetype(FONT,16)
    for number,hand in enumerate(row.get('hands') or []):
        for field in ('fist_or_palm_center','wrist_center'):
            if hand.get(field) is None:continue
            x,y=hand[field]
            if not alpha[y,x]:
                raise ValueError(f'{frame} hand{number} {field} {hand[field]} is {distance[y,x]:.2f}px outside actual skin. Recheck before exporting guides.')
        if hand.get('fist_or_palm_center') is None:
            details.append({'hand':number,'check_status':'unknown fist center; not drawn'});continue
        fx,fy=hand['fist_or_palm_center'];wx,wy=hand.get('wrist_center') or [fx,fy]
        crop=(min(fx,wx)-9,min(fy,wy)-9,max(fx,wx)+10,max(fy,wy)+10)
        z=12;cw=(crop[2]-crop[0])*z;ch=(crop[3]-crop[1])*z
        page=Image.new('RGB',(cw*3,ch+60),(60,68,78));pen=ImageDraw.Draw(page)
        for col,kind in enumerate(('skin','tonfa','boxglove')):
            image=skin.copy()
            if kind!='skin':
                for layer in weapon.WEAPON_ROWS[kind]['layers']:image.alpha_composite(weapon.weapon_world(kind,layer,frame))
            image=image.crop(crop).resize((cw,ch),Image.Resampling.NEAREST)
            x0=col*cw;page.paste(image,(x0,60),image)
            pen.text((x0+4,4),f'f{frame} hand{number} {kind}',font=font,fill='white')
            pen.text((x0+4,23),f'fist {fx},{fy} wrist {wx},{wy}',font=font,fill='white')
            for x in range(crop[0],crop[2]):
                xx=x0+(x-crop[0])*z
                if x%5==0:
                    pen.line([(xx,60),(xx,ch+60)],fill=(70,110,120));pen.text((xx+1,42),str(x),font=font,fill=(120,240,240))
            for y in range(crop[1],crop[3]):
                yy=60+(y-crop[1])*z
                if y%5==0:
                    pen.line([(x0,yy),(x0+cw,yy)],fill=(70,110,120));pen.text((x0+1,yy+1),str(y),font=font,fill=(120,240,240))
            f=(x0+(fx-crop[0]+.5)*z,60+(fy-crop[1]+.5)*z)
            w=(x0+(wx-crop[0]+.5)*z,60+(wy-crop[1]+.5)*z)
            pen.ellipse([f[0]-z*2.2,f[1]-z*2.2,f[0]+z*2.2,f[1]+z*2.2],outline=(255,0,255),width=2)
            if hand.get('wrist_center') is not None:
                pen.line([(w[0]-8,w[1]),(w[0]+8,w[1])],fill=(0,245,255),width=2)
                pen.line([(w[0],w[1]-8),(w[0],w[1]+8)],fill=(0,245,255),width=2)
        path=directory/f'check_{frame:04d}_hand{number}.png';page.save(path)
        details.append({'hand':number,'fist_distance_outside_actual_skin_px':float(distance[fy,fx]),'wrist_distance_outside_actual_skin_px':float(distance[wy,wx]),'check_image':path.relative_to(ROOT).as_posix()})
    return details


def choose_crop(frames, plain, name):
    if name in ('奔跑','肩撞与冲击'):
        return (157,198,341,405)
    boxes=[plain[f].getbbox() for f in frames]
    x0,y0=min(b[0] for b in boxes),min(b[1] for b in boxes)
    x1,y1=max(b[2] for b in boxes),max(b[3] for b in boxes)
    units=math.ceil(max((x1-x0+60)/8,(y1-y0+44)/9))
    width,height=units*8,units*9
    left=math.floor((x0+x1-width)/2);bottom=y1+22
    return (left,bottom-height,left+width,bottom)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    OUT.mkdir(parents=True,exist_ok=True);DESIGN.mkdir(parents=True,exist_ok=True)
    clips=json.loads((ROOT/'design/gemini_fighter/clips.json').read_text('utf-8'))['clips']
    units={}
    for c in clips:
        if c['action'] in NOTES:units.setdefault(c['action'],[]).extend(range(c['start'],c['end']+1))
    # Prioritize the two sheets the root will draw first.
    names=['奔跑','肩撞与冲击']+[n for n in units if n not in ('奔跑','肩撞与冲击')]
    selected=sorted({f for frames in units.values() for f in frames})
    plain,skin,original,tonfa,gloves={},{},{},{},{}
    frames_dir=OUT/'world'
    for kind in ('neutral','skin','original','tonfa','boxglove'):(frames_dir/kind).mkdir(parents=True,exist_ok=True)
    for frame in selected:
        plain[frame],skin[frame],_=src.neutral(frame)
        original[frame]=src.composite(frame,src.ORDER)
        tonfa[frame]=weapon.official_armed(frame,'tonfa')
        gloves[frame]=weapon.official_armed(frame,'boxglove')
        for kind,images in [('neutral',plain),('skin',skin),('original',original),('tonfa',tonfa),('boxglove',gloves)]:images[frame].save(frames_dir/kind/f'{frame:04d}.png')
    manual=load_landmarks(); jobs=[]
    for index,name in enumerate(names):
        frames=units[name];cells=frames+[frames[-1]]*(8-len(frames));ident=f'repair_{index:02d}_{frames[0]:03d}_{frames[-1]:03d}'
        crop=choose_crop(frames,plain,name)
        for frame in frames:
            b=plain[frame].getbbox()
            assert b[0]>=crop[0] and b[1]>=crop[1] and b[2]<=crop[2] and b[3]<=crop[3],(name,frame,b,crop)
        directory=OUT/ident;directory.mkdir(exist_ok=True)
        per_hand_checks={str(f):check_each_hand(f,manual[f],skin[f],directory) for f in frames if f in manual}
        grids={}
        for label,images in [('neutral',plain),('original',original),('tonfa',tonfa),('boxglove',gloves)]:
            grids[label]=src.make_grid(cells,images,crop,directory/f'{label}.png')
        grids['anchors']=make_guides(cells,plain,crop,directory/'neutral_anchors.png',manual)
        if name=='奔跑':
            accepted={f:(Image.open(ROOT/'output/gemini_fighter_v01/native_frames'/f'{f:04d}.png').convert('RGBA') if f in (17,18) else Image.new('RGBA',(500,500))) for f in frames}
            grids['accepted_anchors']=src.make_grid(cells,accepted,crop,directory/'accepted_anchors.png')
        # Native anatomical detail view independent of original braid/clothes.
        boxes=[skin[f].getbbox() for f in frames]
        inspect_box=(min(b[0] for b in boxes)-5,min(b[1] for b in boxes)-5,max(b[2] for b in boxes)+5,max(b[3] for b in boxes)+5)
        skin_armed={}
        glove_skin={}
        for frame in frames:
            skin_armed[frame]=skin[frame].copy();glove_skin[frame]=skin[frame].copy()
            for kind,target in [('tonfa',skin_armed),('boxglove',glove_skin)]:
                for layer in weapon.WEAPON_ROWS[kind]['layers']:target[frame].alpha_composite(weapon.weapon_world(kind,layer,frame))
        # Two half contacts keep maximum display height manageable.
        inspect_files=[]
        for offset in range(0,len(frames),4):
            path=directory/f'inspect_{offset:02d}.png'
            inspection(frames[offset:offset+4],[('skin',skin),('skin+tonfa',skin_armed),('skin+boxglove',glove_skin)],inspect_box,path)
            inspect_files.append(str(path.relative_to(ROOT)))
        body_records=[]
        for frame in frames:
            row=manual.get(frame)
            body_records.append({'frame':frame,'coordinate_space':'500x500 original IMG world',
                'face_center':row.get('face_center') if row else None,'shoulder_center':None,'hip_center':None,'ankles':None,
                'main_sole_point':row.get('main_sole_point') if row else None,
                'hands':row.get('hands') if row else None,'manual_annotation_uncertainty_px':row.get('manual_annotation_uncertainty_px') if row else None,
                'source_status':row.get('status') if row else 'unknown',
                'notes':row.get('notes',[]) if row else ['No manual source joint annotation yet'],
                'occluded_hands':row.get('occluded_hands',[]) if row else [],
                'face_source':row.get('face_source','Actual skin face read visually; faceb accessory excluded') if row and row.get('face_center') is not None else None,
                'main_sole_source':row.get('main_sole_source') if row else None,
                'hand_source':'Existing independently visual-checked manual data' if row else 'Unknown: inspect actual skin/weapon views before adding',
                'source_neutral_alpha_sha256':src.digest(frames_dir/'neutral'/f'{frame:04d}.png')})
        replace_frames={'奔跑':list(range(19,25)),'翻身投掷':[84,85],'背摔与空绞':[],'高踢与踢击':[66,67,68,69]}.get(name,frames)
        job={'id':ident,'action':name,'frames':cells,'replace_frames':replace_frames,'unique_frames':frames,'frame_numbering':'zero_based',
             'crop':list(crop),'cols':4,'rows':2,
             'reference_plain':(directory/'neutral.png').relative_to(ROOT).as_posix(),
             'reference_anchors':(directory/'neutral_anchors.png').relative_to(ROOT).as_posix(),
             'source_landmarks':body_records,
             'source_hand_validation':per_hand_checks,
             'world_crop':list(crop),'reference_size':[2048,1152],'grid':[4,2],
             'reference':str((directory/'neutral.png').relative_to(ROOT)),
             'marked_reference':str((directory/'neutral_anchors.png').relative_to(ROOT)),
             'weapon_reference':str((directory/'tonfa.png').relative_to(ROOT)),
             'secondary_weapon_reference':str((directory/'boxglove.png').relative_to(ROOT)),
             'appearance_anchor':{'frames':[17,18],'path':'output/gemini_fighter_v01/native_frames','role':'User accepts these two run frames; preserve unchanged, use their Gemini identity as continuity reference'} if name=='奔跑' else None,
             'manual_hand_frames':[f for f in frames if f in manual],
             'manual_hand_unknown_frames':[f for f in frames if f not in manual],
             'pose_instruction':NOTES[name], 'body_landmarks':body_records,'grids':grids,'inspection':inspect_files,
             'native_world_canvas':[500,500],'per_frame_fit':False,'local_warp':False,
             'generation_status':'reference_ready; source hand coverage explicitly listed, not fabricated'}
        save(directory/'manifest.json',job);jobs.append(job)
    save(DESIGN/'reference_jobs.json',{'schema':1,'jobs':jobs,'selected_frames':selected,
         'retained_user_passed_frames':[0,1,2,3,*range(9,17),25,26,*range(27,34),49,50,51,71,72,73],
         'policy':'Each action uses ONE fixed crop. Read its per-job transform; old common crop clips source kicks/late elbow poses. Face is actual skin; faceb accessory excluded. Unknown joints null.',
         'source_layers':src.SOURCES,'game_writes':False,'v01_writes':False})
    print(json.dumps({'jobs':len(jobs),'frames':len(selected),'first_jobs':[{'id':j['id'],'reference':j['reference'],'marked_reference':j['marked_reference'],'manual_hand_unknown_frames':j['manual_hand_unknown_frames']} for j in jobs[:2]]},ensure_ascii=False))


if __name__=='__main__':main()
