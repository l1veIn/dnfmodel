"""Apply root-reviewed hit25/26 only and refresh the complete native snapshot.

Preserves prior reviewed batches and never builds, activates, or edits issues.
Preflight is refreshed; the final NPK build owns the complete decode roundtrip.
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
REPORT=OUT/'repair_report.json'
COMPOSITION=OUT/'hit_closeup_reports/composition.json'
VALIDATION=OUT/'hit_closeup_reports/validation.json'
OWNED=[25,26]

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text('utf-8-sig'))
def rel(path):return Path(path).relative_to(ROOT).as_posix()
def stamp():return datetime.now().astimezone().isoformat()
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.writing');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf-8');tmp.replace(path)


def apply():
    ready,_,baseline,before=package.preflight(REPORT)
    if ready['status']!='ready_to_review':raise ValueError('Prior native batches lack a ready review snapshot')
    prior=read(REPORT);scope=read(package.SCOPE)
    old_report_sha=sha(REPORT)
    check,composition=read(VALIDATION),read(COMPOSITION)
    if check['composition_report_sha256']!=sha(COMPOSITION):raise ValueError('Composition changed after validation')
    rows={r['frame']:r for r in composition['frames']};validated={r['frame']:r for r in check['frames']}
    original=package.baseline_records()[1]
    if set(rows)!=set(OWNED) or set(validated)!=set(OWNED):raise ValueError('Expected reviewed hit25/26 only')
    inputs={}
    for frame in OWNED:
        r=rows[frame];c=r['composition'];p=ROOT/c['path'];m=ROOT/c['mask'];bp=ROOT/r['baseline_path']
        if not r['accepted_for_composition'] or not r['review_matches_raw']:raise ValueError(f'{frame}: candidate not reviewed')
        if sha(p)!=c['sha256'] or sha(p)!=validated[frame]['sha256'] or sha(m)!=c['mask_sha256']:raise ValueError(f'{frame}: reviewed candidate/mask changed')
        a=np.asarray(Image.open(bp).convert('RGBA'));b=np.asarray(Image.open(p).convert('RGBA'));mask=np.asarray(Image.open(m))>0
        if not np.array_equal(a[~mask],b[~mask]):raise ValueError(f'{frame}: pixels outside arm mask changed')
        if before[str(frame)]['sha256'] not in {r['baseline_sha256'],c['sha256']}:raise ValueError(f'{frame}: refuse to overwrite other native art')
        inputs[str(frame)]={'path':rel(p),'sha256':sha(p),'mask':rel(m),'mask_sha256':sha(m),'outside_mask_rgba_exact':True,
                            'changed_pixels':validated[frame]['changed_pixels']}
    controls={name:sha(ROOT/path) for name,path in [('active_config','design/gemini_fighter/patch.json'),('issue_log','design/gemini_fighter/workbench/issues.jsonl')]}
    if package.native_records()!=before:raise ValueError('Native snapshot changed during hit precheck')
    copied=[]
    for frame in OWNED:
        target=OUT/f'native_frames/{frame:04d}.png'
        if sha(target)==inputs[str(frame)]['sha256']:continue
        backup=OUT/f'integration/hit_before_apply/{frame:04d}.png';backup.parent.mkdir(parents=True,exist_ok=True)
        if backup.exists():
            if sha(backup)!=before[str(frame)]['sha256']:raise ValueError(f'{frame}: existing backup differs')
        else:shutil.copy2(target,backup)
        tmp=target.with_suffix('.png.applying')
        if tmp.exists():raise ValueError(f'{frame}: unresolved temporary native copy')
        shutil.copy2(ROOT/inputs[str(frame)]['path'],tmp)
        if sha(tmp)!=inputs[str(frame)]['sha256']:raise ValueError(f'{frame}: candidate changed during copy')
        tmp.replace(target);copied.append(frame)
    after=package.native_records()
    for i,r in after.items():
        if int(i) not in OWNED and r!=before[i]:raise ValueError(f'{i}: non-owned native changed during hit apply')
    selected=sorted(int(i) for i,r in after.items() if r['sha256']!=original[i]['source_sha256'])
    completed=sorted(set(prior['completed_issues'])|{24})
    hit_batch={'id':'hit_closeup_local_repair_v03','frames':OWNED,'completed_issues':[24],
               'root_visual_review':'Root explicitly reviewed final5-weapon matrices and mask comparisons and authorized this2-frame native apply.',
               'reviewed_inputs':inputs,'composition_report':rel(COMPOSITION),'composition_report_sha256':sha(COMPOSITION),
               'validation_report':rel(VALIDATION),'validation_report_sha256':sha(VALIDATION),
               'user_approved':False,'native_apply_time':stamp()}
    batches=prior.get('applied_batches',[prior.get('applied_batch')])
    batches=[b for b in batches if b and b.get('id')!='hit_closeup_local_repair_v03']+[hit_batch]
    fresh={**prior,'schema':1,'status':'ready_to_review','packaging_allowed':True,'created_at':stamp(),
           'selected_changed_frames':selected,'native_sha256':{i:r['sha256'] for i,r in after.items()},
           'completed_issues':completed,'remaining_issues':sorted(set(scope['open_issue_ids'])-set(completed)),
           'applied_batch':hit_batch,'applied_batches':batches,'inherited_native_count':136-len(selected),
           'snapshot_policy':'Current136-native snapshot only; later root-authorized batches may extend selected_changed_frames through a fresh report.11 is not a fixed final change count.',
           'user_approved':False,'active_config_changed':False,'issue_log_changed':False}
    save(REPORT,fresh)
    final=package.preflight(REPORT)[0]
    for name,path in [('active_config','design/gemini_fighter/patch.json'),('issue_log','design/gemini_fighter/workbench/issues.jsonl')]:
        if controls[name]!=sha(ROOT/path):raise ValueError(f'{name} changed during hit apply')
    receipt={'schema':1,'status':'hit_applied_preflight_passed','created_at':stamp(),'owned_frames':OWNED,'copied_this_run':copied,
             'selected_changed_frames_at_snapshot':selected,'unchanged_from_v02_count':136-len(selected),
             'non_owned_native_sha_and_mtime_unchanged':True,'protected9_sha_and_mtime_exact':True,
             'prior_report_sha256':old_report_sha,'repair_report_sha256':sha(REPORT),'controls':controls,
             'applied_batch':hit_batch,'preflight':{k:v for k,v in final.items() if k!='native_records'},
             'roundtrip_repeated':False,'roundtrip_note':'Final NPK build will decode and compare all136 RGBA and coordinates.',
             'build_run':False,'activated':False,'issue_log_changed':False,'game_writes':False}
    save(OUT/'integration/apply_hit_closeups_v03.json',receipt)
    print(json.dumps({k:receipt[k] for k in ['status','owned_frames','copied_this_run','selected_changed_frames_at_snapshot','unchanged_from_v02_count','repair_report_sha256','build_run','activated']}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['apply','preflight']);args=parser.parse_args()
    if args.action=='apply':apply()
    else:
        result=package.preflight(REPORT)[0];print(json.dumps({k:v for k,v in result.items() if k!='native_records'}))
