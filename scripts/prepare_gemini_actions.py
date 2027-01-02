"""Prepare Gemini motion definitions and imagegen-ready pose reference sheets.

No paid calls, no game writes. Only this project's configuration and references.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / 'design/gemini_fighter'
OUT = ROOT / 'output/gemini_fighter_v01'
os.environ['PATCH_ID'] = 'gemini_fighter'
sys.path.insert(0, str(ROOT / '.claude/skills/dnf-character-patch/scripts'))
from kit import sheets
from kit.config import P

GROUPS = [
    (0,3,'休闲待机'), (4,8,'战斗待机'), (9,16,'走路'), (17,24,'奔跑'),
    (25,26,'受击'), (27,31,'倒地'), (32,33,'蹲下与拾取'), (34,41,'肩撞与冲击'),
    (42,48,'跳跃'), (49,51,'空中攻击'), (52,53,'普通攻击一'), (54,55,'普通攻击二起手'),
    (56,63,'上勾拳与崩拳'), (64,70,'高踢与踢击'), (71,73,'前冲拳'),
    (74,78,'抛投准备'), (79,82,'投掷与发射'), (83,88,'翻身投掷'),
    (89,96,'下段踢与高踢'), (97,102,'背摔与空绞'), (103,108,'骑乘击打'),
    (109,112,'加buff施法'), (113,116,'踩踏与跃起'), (117,124,'腾空连段'),
    (125,129,'冲刺攻击'), (130,135,'连段与收招'),
]

MOTIONS = {
 'idle': 'Cell 1 is relaxed standing, facing right, one bare hand low and the other resting near the waist. Cell 2 is the fighter guard stance: legs wide and both closed bare fists guarding in front of the chest, elbows bent, the forward fist on the RIGHT. These are two distinct base poses, not two consecutive independently redrawn breathing frames. Match each original hand, shoulder, hip and boot position. Hair and coat tails hang behind the arms. Both hands and both boots remain completely visible. Long wide bell sleeves hang below the forearms rather than replacing the fists.',
 'walk': 'An eight-frame WALK cycle moving to the RIGHT, read left to right then next row. Keep exactly the same small adult head, face, neck and upper torso across all eight cells. Preserve the original small vertical bob, not a new bounce. Each boot matches its corresponding source footprint, including the leg passing behind the standing leg. Arms alternate clearly: do not hide their swing behind hair. The short skirt lifts slightly with each advancing thigh; both complete boots are visible. Hair, thick tail and long split coat tails trail to the LEFT. No extra jump, no jogging. Fists are relaxed bare hands.',
 'run': 'An eight-frame RUN cycle dashing to the RIGHT with the original strong forward torso lean. The head, face, neck and chest must be the SAME design in all eight cells and follow only the small source head-position trajectory. Cells 1-4 and 5-8 repeat the same four core stride phases; do not change the face or clothing between repeated phases. In each cell copy which knee drives forward, which rear boot folds up, and the exact forward/back arm swing from the reference. Long hair, fluffy tail, sleeves and long coat tails trail LEFT behind her. Hands are empty closed fists. Keep both complete boots, with no chopped feet.',
 'motion_025_031': 'Cells 1-2 show upright hit reactions, first a guarded flinch then the chest turning with the hit. Cell 3 falls sideways almost horizontally with one leg kicked out; cell 4 rotates lower with the reaching arm raised. Cells 5-7 lie on the ground with the original bent legs and low silhouette. Preserve all limb directions and body rotations. The tail attaches behind the pelvis in every orientation and never emerges from the stomach. Hair spreads behind the head on the ground. Do not turn the prone poses into standing poses.',
 'motion_032_039': 'Cells 1-2 crouch very low on a bent support leg with a hand reaching to the ground. Cell 3 begins rising into a low forward movement. Cells 4-8 perform the accelerating shoulder/torso drive to the RIGHT: copy the original deep forward lean, leading bent knee, rear leg and alternating shoulder position. Keep each forearm, fist, shin and boot exactly at the corresponding source location. Hair and coat tails stream LEFT. Long hair cannot cover the hands.',
 'motion_040_047': 'Cells 1-2 finish the forward driving/shoulder movement, crouched with the original forward lean. Cell 3 returns to guarded standing ready to jump. Cells 4-7 are the jump ascent/airborne phases: knees bend and feet lift exactly as the source, with the torso mostly upright. Cell 8 opens to the wider airborne guard. Do not place any airborne foot on an imaginary ground. Keep the tail behind the hips and sleeves below each visible fist.',
 'motion_048_055': 'Cell 1 completes airborne wide guard. Cell 2 is a tightly tucked airborne knee/body pose; cell 3 extends one leg diagonally to the RIGHT while the other leg stays bent. Cell 4 holds that air strike. Cell 5 resets to wide guarded stance, cell 6 reaches one arm forward to the RIGHT, cell 7 brings both fists close into the chest to wind up, cell 8 continues the guarded windup. Follow the exact source body facing and wrist endpoints. The two legs and boots must remain distinct.',
 'motion_056_063': 'An uppercut/forward punch sequence: cells 1-2 drive forward low, with front knee bent and one arm drawn back; cells 3-5 rise into a long forward-and-upward fist to the upper RIGHT while the rear arm guards. Cells 6-8 lift the fist above the head into the upward strike, with the body tilted as shown. Copy the source hand heights, elbow bends and both exact boot footprints. The long sleeve hangs behind the raised forearm and does not replace the bare fist. No weapon or magic effect.',
 'motion_064_071': 'Cells 1-2 crouch to load the kick. Cells 3-5 execute a high side kick to the RIGHT, one leg extended nearly horizontally at chest height while the supporting leg stays planted, with the reference torso lean. Cell 6 recoils with a bent raised knee. Cell 7 resets the arms and legs into a guarded landing. Cell 8 leans backward with the front hand held out to start the next punch. Match every original support boot, lifted boot and hand, not a generic fighting pose.',
 'motion_072_079': 'Cells 1-2 extend a straight forward punch to the RIGHT in a wide stance. Cells 3-7 bring the arms back across/in front of the torso in guarded throwing preparation; they are a quiet hand-and-shoulder progression, so maintain one consistent face and stable torso. Cell 8 starts a fast forward dash with the torso low and leading fist thrust to the RIGHT. Hair and coat tails stay BEHIND the movement to the LEFT, with visible bare hands.',
 'motion_080_087': 'Cells 1-3 continue the fast forward thrust to the RIGHT, showing the reference rear leg stretch and leading bent knee. Cell 4 recoils upward with an arm behind the head. Cells 5-8 perform a low sweeping/throwing lunge to the RIGHT, ending with the hand reaching low near the forward boot. Preserve the source extreme torso lean and long leg span, with the pelvis and head at the matching source locations. Tail remains attached behind the pelvis and streams LEFT. No invented ground shadow.',
 'motion_088_095': 'Cell 1 completes the very low forward sweep. Cells 2-3 gather the knee in a compact guard. Cells 4-5 extend the low/front kick to the RIGHT with the upper body counterbalanced backward. Cell 6 recoils with the near knee bent. Cell 7 extends a higher kick to the RIGHT. Cell 8 returns to a guarded bent-knee position. Follow the actual source boot height and knee angle in each cell; do not use the same generic kick. Keep all bare fists clearly separate from sleeve hems.',
 'motion_096_103': 'Cell 1 extends the high kick toward upper RIGHT. Cells 2-4 hunch forward into a low grappling guard with both hands reaching in front of the body. Cell 5 leans dramatically backward with one arm up. Cell 6 curls backward almost horizontally into the throw transition. Cell 7 turns upside down with one hand touching low and boots high. Cell 8 lands into a one-knee crouch. Keep the original rotation and foreshortening, no standing replacements. Hair/tail fall consistently with momentum and gravity.',
 'motion_104_111': 'Cells 1-5 are a close-to-ground kneeling/mounted striking sequence: one knee down, the other foot supporting, with alternating raised and forward fists exactly as the source. Keep the head and torso size fixed while arms change; preserve the visible support boot and knee. Cells 6-8 stand upright with hands slightly forward in the buff-casting pose, keeping the repeated shoulders, torso and face consistent. No floating props or weapon. Sleeve fabric may hang below elbows but cannot cover fists.',
 'motion_112_119': 'Cell 1 finishes the upright buff-casting pose. Cell 2 rotates down into a compact horizontal curled stomp/spin with knees tight. Cell 3 lifts into a compact jumping knee pose. Cells 4-5 extend upward with arms raised and legs trailing below. Cell 6 descends toward guarded landing. Cell 7 lunges diagonally to the RIGHT with an extended leg. Cell 8 inverts into a hand-supported tumble, one leg high and torso near ground. Preserve all source rotations and copy both hands and both boots.',
 'motion_120_127': 'Cells 1-2 launch through a diagonal airborne movement to the RIGHT, copying the original strong torso angle and knee positions. Cell 3 reaches a fist straight above the head with a compact crouched lower body. Cell 4 lifts one knee and raises the guard. Cell 5 tucks into an airborne twist. Cell 6 drops into a low forward guard. Cells 7-8 accelerate into a wide low dash/attack to the RIGHT with the rear leg stretched back LEFT and front knee bent. Hair/tail/coat tails trail LEFT and never cover the hands.',
 'motion_128_135': 'Cells 1-2 are deep side-leaning dash attack follow-throughs, hips extended and body counterbalanced backward. Cell 3 turns with one arm low in recovery. Cells 4-5 launch a forward punch/lunge toward the RIGHT, one leg extended back LEFT. Cell 6 rises and reaches up and forward. Cell 7 twists into a compact horizontal airborne attack; cell 8 settles into a tucked jumping guard with both knees bent. Precisely follow the reference head tilt, torso rotation, hand endpoints and both boots in every cell.',
}

COMMON = (' Preserve the exact master design: cat ears, two curled side buns and ahoge, pink/amber eyes, very long violet hair with pink-lavender ends, large navy bell sleeves with pale frilled cuffs, short navy-white skirt, full-length split coat tails, thick fluffy violet tail BEHIND the pelvis, thigh star garter and complete folded white boots with navy iridescent soles. Simplify only tiny chains and star interiors. Never shorten the large sleeves, hair, coat tails or tail. Every cell must remain the same tall adult character, same head size, same garment panels and palette. Both bare empty hands stay readable, in front of hair and sleeve hems. Leave safe margins on every edge of every cell; no body part or tail may touch a neighboring cell.')

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', 'utf-8')

def group_for(index):
    return next((a,b,name) for a,b,name in GROUPS if a <= index <= b)

def definitions():
    data = {}
    clips = []
    # Only two independent drawings. Breathing is synthesized from each base.
    data['idle'] = dict(frames=[0,4], cols=2, size='16:9', pad_x=95, pad_y=36,
                        ref_cells=[0,1], hold=True, clips={}, micro={}, motion=MOTIONS['idle'] + COMMON)
    for start,end,cell,name in [(0,3,0,'休闲待机'),(4,8,1,'战斗待机')]:
        ident = f'clip_{start:03d}_{end:03d}'
        data['idle']['clips'][ident] = [dict(slot=i,cell=cell) for i in range(start,end+1)]
        clips.append(dict(name=name, action=name, start=start, end=end, sheet='idle', fps=6.25 if start==0 else 8.3333))
        phases = [0,.6,1,.4] if start==0 else [0,.7,1,.5,-.25]
        for i,value in zip(range(start,end+1),phases):
            data['idle']['micro'][str(i)] = dict(
                lift=[[0,0],[.19,0],[.28,-.45*value],[.45,-.35*value],[.66,0],[1,0]],
                shear=[[0,0],[.18,0],[.27,.3*value],[.52,.45*value],[.78,.25*value],[.89,0],[1,0]])
    ranges = [('walk',9,16), ('run',17,24), ('motion_025_031',25,31)] + [(f'motion_{start:03d}_{min(start+7,135):03d}',start,min(start+7,135)) for start in range(32,136,8)]
    for name,start,end in ranges:
        frames=list(range(start,end+1))
        sheet = dict(frames=frames,cols=4,size='16:9',pad_x=110 if start>=25 else 95,pad_y=40,
                     ref_cells=list(range(len(frames))),clips={},motion=MOTIONS[name]+COMMON)
        # Use upright, non-hand-above-head cells when possible, to avoid scale bias.
        if name=='run': sheet['ref_cells']=[0,1,2,3]
        if name=='motion_025_031': sheet['ref_cells']=[0,1]
        if name=='motion_032_039': sheet['ref_cells']=[2,3,4,5,6,7]
        if name=='motion_040_047': sheet['ref_cells']=[0,1,2]
        if name=='motion_048_055': sheet['ref_cells']=[4,5,6,7]
        if name=='motion_056_063': sheet['ref_cells']=[0,1,2,3,4]
        if name=='motion_064_071': sheet['ref_cells']=[0,1,5,6,7]
        if name=='motion_072_079': sheet['ref_cells']=[0,1,2,3,4,5,6]
        if name=='motion_080_087': sheet['ref_cells']=[0,1,2,3]
        if name=='motion_088_095': sheet['ref_cells']=[1,2,5,7]
        if name=='motion_096_103': sheet['ref_cells']=[1,2,3]
        if name=='motion_104_111': sheet['ref_cells']=[5,6,7]
        if name=='motion_112_119': sheet['ref_cells']=[0,5]
        if name=='motion_120_127': sheet['ref_cells']=[3,5,6,7]
        if name=='motion_128_135': sheet['ref_cells']=[2,3,4]
        cursor=start
        while cursor<=end:
            _,g_end,action=group_for(cursor)
            stop=min(g_end,end)
            ident=f'clip_{cursor:03d}_{stop:03d}'
            sheet['clips'][ident]=[dict(slot=i,cell=i-start) for i in range(cursor,stop+1)]
            clip=dict(name=action,action=action,start=cursor,end=stop,sheet=name)
            if name in ('walk','run'):
                clip.update(anchor='head',anchor_px=48,fps=10 if name=='walk' else 14.2857)
            clips.append(clip)
            cursor=stop+1
        data[name]=sheet
    assert [i for c in clips for i in range(c['start'],c['end']+1)]==list(range(136))
    return data,clips

def exact_repeats():
    seen={}; reuse={}
    for i in range(P.frames):
        pixels=np.asarray(Image.open(P.composites/f'{i:04d}.png').convert('RGBA')).copy()
        pixels[pixels[...,3]==0]=0
        digest=hashlib.sha256(pixels.tobytes()).hexdigest()
        if digest in seen: reuse[str(i)]=seen[digest]
        else: seen[digest]=i
    return reuse

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refs-only', action='store_true')
    args=parser.parse_args()
    if not args.refs_only:
        definitions_data,clips=definitions()
        save(DESIGN/'pose_sheets.json',definitions_data)
        save(DESIGN/'clips.json',dict(clips=clips, frame_numbering='zero_based', source='Current official 136-frame body; historical ANI supplies action grouping only.'))
        save(DESIGN/'reuse.json',exact_repeats())
    data=json.loads((DESIGN/'pose_sheets.json').read_text('utf-8'))
    (OUT/'parts/prompts').mkdir(parents=True,exist_ok=True)
    manifest=[]
    for name in data:
        layout=sheets.load(name)
        path=sheets.refs(name)
        prompt=sheets.SHEET_PROMPT.format(identity=P.character['identity'],count=len(layout['frames']),cols=layout['cols'],rows=layout['rows'],motion=layout['motion'],hands_rule=P.character['hands_rule'],style=P.sheet_style or sheets.DEFAULT_STYLE)
        prompt+='\nComposition: exactly '+str(layout['width'])+' x '+str(layout['height'])+' canvas, '+str(layout['cols'])+' columns, '+str(layout['rows'])+' rows, equally spaced cells, no grid lines or labels.'
        prompt_path=OUT/f'parts/prompts/poses_{name}_v1.txt'
        prompt_path.write_text(prompt,'utf-8')
        manifest.append(dict(name=name,frames=layout['frames'],reference=str(path),prompt=str(prompt_path),output=str(OUT/f'parts/raw/poses_{name}_v1_0.png')))
    save(OUT/'parts/imagegen_jobs.json',manifest)
    print('Prepared',len(data),'sheets and',len(P.clips()),'clips; no paid calls.')

if __name__=='__main__': main()
