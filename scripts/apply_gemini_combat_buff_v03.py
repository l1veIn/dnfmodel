"""Apply only reviewed combat/buff PNGs, then write a fresh review snapshot.

No packaging, activation, issue-event updates, rendering, or game writes.
Later authorized batches can extend selected_changed_frames in a fresh report;
this script owns only 4..8 and109..112 and preserves every other current file.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys

import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import package_gemini_v03 as package

OUT=ROOT/'output/gemini_fighter_v03'
PREPARED=OUT/'prepared_native'
NATIVE=OUT/'native_frames'
OWNED=[4,5,6,7,8,109,110,111,112]
COMPLETED=[4,18,28,29]
REPORT=OUT/'repair_report.json'
GEOMETRY=OUT/'weapon_geometry_review.json'
CEL=OUT/'cel_composition_report.json'
RECEIPT=OUT/'integration/apply_combat_buff_v03.json'
BACKUP=OUT/'integration/combat_buff_before_apply'


def read(path):return json.loads(Path(path).read_text('utf-8-sig'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def rel(path):return Path(path).relative_to(ROOT).as_posix()
def stamp():return datetime.now().astimezone().isoformat()
def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.writing')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n','utf-8')
    tmp.replace(path)


def reviewed_inputs():
    review,cel=read(GEOMETRY),read(CEL)
    evidence={}
    cel_checks={r['frame']:r for group in cel['reports'] for r in group['checks']}
    for group,frames,combinations in [('combat',OWNED[:5],25),('buff',OWNED[5:],20)]:
        row=review[group]
        if (row['frames']!=frames or row['checked_combinations']!=combinations or
            row['candidate_for_user_review'] is not True or row['user_approved'] is not False or
            row['hard_geometry_fix_required_in_this_review'] is not False):
            raise ValueError(f'{group}: independent static geometry review is not ready')
        for frame in frames:
            path=PREPARED/f'{frame:04d}.png'
            stated=row['input_images'][str(frame)]
            if stated['path']!=rel(path) or sha(path)!=stated['sha256'] or sha(path)!=cel_checks[frame]['sha256']:
                raise ValueError(f'{frame}: prepared PNG no longer matches reviewed geometry/cel art')
            if cel_checks[frame]['shared_layer_changed_pixels']!=0:
                raise ValueError(f'{frame}: held cel layer changed')
            im=Image.open(path)
            if im.mode!='RGBA' or im.size!=(500,500):raise ValueError(f'{frame}: not native500RGBA')
            evidence[str(frame)]={'path':rel(path),'sha256':sha(path),'mtime_ns':path.stat().st_mtime_ns}
    feet={}
    for group,frames,rois in [
        ('combat',OWNED[:5],[(214,370,233,391),(267,370,287,391)]),
        ('buff',OWNED[5:],[(229,365,242,385),(247,365,263,385)]),
    ]:
        base=Image.open(PREPARED/f'{frames[0]:04d}.png').convert('RGBA')
        feet[group]={}
        for frame in frames:
            im=Image.open(PREPARED/f'{frame:04d}.png').convert('RGBA')
            feet[group][str(frame)]=[]
            for roi in rois:
                a,b=np.array(base.crop(roi)),np.array(im.crop(roi))
                changed=int(np.any(a!=b,axis=-1).sum());visible=int((a[...,3]>0).sum())
                if changed or not visible:raise ValueError(f'{group}/{frame}: foot lock not proven at{roi}')
                feet[group][str(frame)].append({'roi':list(roi),'rgba_changed_pixels':changed,'reference_visible_pixels':visible})
    if evidence['4']['sha256']!=evidence['8']['sha256']:raise ValueError('Frame8 must reuse painted key4')
    return evidence,feet,{'geometry_report':rel(GEOMETRY),'geometry_report_sha256':sha(GEOMETRY),
                          'cel_report':rel(CEL),'cel_report_sha256':sha(CEL),
                          'static_weapon_combinations':45,'source_weapon_pixels_unchanged':True}


def verify_report():
    ready,rows,baseline,records=package.preflight(REPORT)
    body,encoded,unique=package.body_img(records)
    # body_img decodes and compares all136 RGBA images and every stored world
    # coordinate; the encoded payload is discarded rather than written to NPK.
    return ready,{'all136_rgba_and_geometry_exact':True,'hidden_transparent_rgb_preserved':True,
                  'body_payload_sha256':hashlib.sha256(body).hexdigest(),'body_payload_bytes':len(body),
                  'unique_encoded_frames':unique,'package_written':False}


def apply():
    base_check,rows,baseline,original,scope=package.inspect_base()
    before=package.native_records()
    reviewed,feet,evidence=reviewed_inputs()
    active=ROOT/'design/gemini_fighter/patch.json'
    issues=ROOT/'design/gemini_fighter/workbench/issues.jsonl'
    controls={'active_config_sha256':sha(active),'issue_log_sha256':sha(issues)}
    previous=None
    previous_data=None
    other_changed=[int(i) for i,r in before.items() if int(i) not in OWNED and r['sha256']!=original[i]['source_sha256']]
    if other_changed:
        # Preserve independently integrated later batches only when their own
        # complete review report already binds the current native snapshot.
        previous=package.preflight(REPORT)[0]
        if previous['status']!='ready_to_review' or previous['packaging_allowed'] is not True:
            raise ValueError('Other changed batches must already have a ready-to-review report')
        previous_data=read(REPORT)
        if not set(other_changed)<=set(previous['selected_changed_frames']):
            raise ValueError('Other changed frames lack a current ready report')
    for frame in OWNED:
        if before[str(frame)]['sha256'] not in {original[str(frame)]['source_sha256'],reviewed[str(frame)]['sha256']}:
            raise ValueError(f'{frame}: refuse to overwrite other unreviewed native artwork')
    for i,r in before.items():
        if int(i) not in OWNED and int(i) not in other_changed:
            if r['sha256']!=original[i]['source_sha256'] or r['mtime_ns']!=original[i]['source_mtime_ns']:
                raise ValueError(f'{i}: inherited PNG differs in bytes or mtime')
    if package.native_records()!=before:raise ValueError('Native snapshot changed during precheck')
    copied=[]
    for frame in OWNED:
        path=NATIVE/f'{frame:04d}.png'
        if sha(path)==reviewed[str(frame)]['sha256']:continue
        backup=BACKUP/path.name;backup.parent.mkdir(parents=True,exist_ok=True)
        if backup.exists():
            if sha(backup)!=before[str(frame)]['sha256']:raise ValueError(f'{frame}: existing backup differs')
        else:shutil.copy2(path,backup)
        tmp=path.with_suffix('.png.applying')
        if tmp.exists():raise ValueError(f'{frame}: unresolved temporary native copy')
        shutil.copy2(PREPARED/path.name,tmp)
        if sha(tmp)!=reviewed[str(frame)]['sha256']:raise ValueError(f'{frame}: prepared art changed during copy')
        tmp.replace(path);copied.append(frame)
    after=package.native_records()
    for i,r in after.items():
        if int(i) not in OWNED and r!=before[i]:raise ValueError(f'{i}: non-owned native changed during apply')
        if int(i) in OWNED and r['sha256']!=reviewed[i]['sha256']:raise ValueError(f'{i}: native copy readback differs')
    if controls!={'active_config_sha256':sha(active),'issue_log_sha256':sha(issues)}:
        raise ValueError('Active config or issue log changed during apply')
    selected=sorted(int(i) for i,r in after.items() if r['sha256']!=original[i]['source_sha256'])
    completed=sorted(set(COMPLETED)|set(previous['completed_issues'] if previous else []))
    remaining=sorted(set(scope['open_issue_ids'])-set(completed))
    repair={'schema':1,'status':'ready_to_review','packaging_allowed':True,'created_at':stamp(),
            'selected_changed_frames':selected,'native_sha256':{i:r['sha256'] for i,r in after.items()},
            'completed_issues':completed,'remaining_issues':remaining,
            'completed_issue_semantics':'Maker-repaired candidates only; not user approval and no issue-event log is modified.',
            'user_approved':False,'accepted_user_actions':scope['accepted_units'],'accepted_user_action_count':3,
            'accepted_user_frame_count':9,'still_not_user_approved_action_count':scope['pending_unit_count'],
            'protected_frames':[{'frame':r['frame'],'sha256':r['sha256'],'mtime_ns':r['mtime_ns']} for r in scope['protected_frames']],
            'review_scope':rel(package.SCOPE),'review_scope_sha256':sha(package.SCOPE),
            'applied_batch':{'id':'combat_buff_reviewed_v03','frames':OWNED,'reviewed_inputs':reviewed,
                             'completed_issues':COMPLETED,'foot_lock':feet,**evidence},
            'snapshot_policy':'This is the current136-native snapshot. Later authorized batches may extend selected_changed_frames through a fresh report;9 is not a fixed final change count.',
            'inherited_native_count':136-len(selected),'no_local_warp':True,'no_procedural_micro_animation':True,
            'installed':False,'game_started':False,'game_writes':False,'active_config_changed':False,'issue_log_changed':False,
            'limitations':['Static grip geometry checked with all5 weapon types.','Exact native ANI timing and user aesthetic approval remain review work.','All other rejected action groups remain unapproved.']}
    if previous_data:
        prior=previous_data.get('applied_batches',[previous_data.get('applied_batch')])
        repair['applied_batches']=[r for r in prior if r and r.get('id')!='combat_buff_reviewed_v03']+[repair['applied_batch']]
    save(REPORT,repair)
    ready,roundtrip=verify_report()
    receipt={'schema':1,'status':'applied_ready_to_review_preflight_passed','created_at':stamp(),
             'owned_frames':OWNED,'copied_this_run':copied,'selected_changed_frames_at_snapshot':selected,
             'before_native_records':before,'after_native_records':after,
             'non_owned_native_sha_and_mtime_unchanged':True,'unchanged_from_v02_count':136-len(selected),
             'protected_9_sha_and_mtime_exact':True,'controls':controls,
             'repair_report':rel(REPORT),'repair_report_sha256':sha(REPORT),
             'preflight':{k:v for k,v in ready.items() if k!='native_records'},'roundtrip':roundtrip,
             'build_run':False,'package_written':False,'activated':False,'game_writes':False}
    save(RECEIPT,receipt)
    print(json.dumps({k:receipt[k] for k in ['status','owned_frames','copied_this_run','selected_changed_frames_at_snapshot','unchanged_from_v02_count','repair_report','repair_report_sha256','build_run','activated']},ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['apply','verify'])
    args=parser.parse_args()
    if args.action=='apply':apply()
    else:
        ready,roundtrip=verify_report()
        print(json.dumps({'preflight':{k:v for k,v in ready.items() if k!='native_records'},'roundtrip':roundtrip},ensure_ascii=False))
