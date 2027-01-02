"""Apply the frozen root-reviewed walk8 and refresh the19-frame review set.

Requires caller-supplied final report hashes. No rendering, activation, issue
events or game writes. Does not build: use package_gemini_v03 separately.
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
MANIFEST=OUT/'prepared_walk/manifest.json'
COMPOSITION=OUT/'walk_closeup_reports/composition.json'
OWNED=list(range(9,17))

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text('utf-8-sig'))
def rel(p):return Path(p).relative_to(ROOT).as_posix()
def stamp():return datetime.now().astimezone().isoformat()
def save(p,data):
    p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix(p.suffix+'.writing')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf-8');tmp.replace(p)


def local_mask_checks(manifest):
    result={}
    for row in manifest['frames']:
        frame=row['frame'];path=ROOT/row['path'];mp=ROOT/row['mask'];bp=ROOT/f'output/gemini_fighter_v02/native_frames/{frame:04d}.png'
        if sha(path)!=row['sha256'] or sha(mp)!=row['mask_sha256']:raise ValueError(f'{frame}: final PNG/mask changed')
        a=np.asarray(Image.open(bp).convert('RGBA'));b=np.asarray(Image.open(path).convert('RGBA'));mask=np.asarray(Image.open(mp))>0
        changed=int(np.any(a[~mask]!=b[~mask],axis=-1).sum())
        if changed:raise ValueError(f'{frame}: non-arm pixels changed')
        result[str(frame)]={'path':rel(path),'sha256':sha(path),'baseline_sha256':sha(bp),'mask':rel(mp),
                            'mask_sha256':sha(mp),'outside_mask_changed_pixels':changed,'full_rgba_comparison':True,
                            'outside_mask_rgba_exact':True,'manual_mask':True}
    return result


def apply(manifest_sha,composition_sha):
    if sha(MANIFEST)!=manifest_sha or sha(COMPOSITION)!=composition_sha:raise ValueError('Walk reports changed since final reviewer freeze')
    manifest,composition=read(MANIFEST),read(COMPOSITION)
    rows={r['frame']:r for r in manifest['frames']};reviews={r['frame']:r for r in composition['frames']}
    if set(rows)!=set(OWNED) or set(reviews)!=set(OWNED):raise ValueError('Expected final complete walk9..16')
    for frame in OWNED:
        if rows[frame].get('all_hands_repaired') is not True:raise ValueError(f'{frame}: hand chain not ready')
        if not reviews[frame]['accepted_for_composition'] or not reviews[frame]['review_matches_raw']:raise ValueError(f'{frame}: raw review not bound')
    inputs=local_mask_checks(manifest)
    # Recheck the two hit masks too, so the final report directly binds all10
    # local hand repairs and their exact outside-mask preservation evidence.
    hit_inputs=local_mask_checks(read(OUT/'prepared_hit/manifest.json'))
    prior=read(REPORT);ready,_,_,before=package.preflight(REPORT)
    if ready['status']!='ready_to_review':raise ValueError('Prior native snapshot not ready')
    originals=package.baseline_records()[1];scope=read(package.SCOPE);prior_sha=sha(REPORT)
    for frame in OWNED:
        if before[str(frame)]['sha256'] not in {originals[str(frame)]['source_sha256'],inputs[str(frame)]['sha256']}:
            raise ValueError(f'{frame}: refuse to overwrite other native artwork')
    controls={name:sha(ROOT/path) for name,path in [('active_config','design/gemini_fighter/patch.json'),('issue_log','design/gemini_fighter/workbench/issues.jsonl')]}
    if package.native_records()!=before or sha(MANIFEST)!=manifest_sha or sha(COMPOSITION)!=composition_sha:
        raise ValueError('Native/review snapshot changed during precheck')
    copied=[]
    for frame in OWNED:
        path=OUT/f'native_frames/{frame:04d}.png'
        if sha(path)==inputs[str(frame)]['sha256']:continue
        backup=OUT/f'integration/walk_before_apply/{frame:04d}.png';backup.parent.mkdir(parents=True,exist_ok=True)
        if backup.exists():
            if sha(backup)!=before[str(frame)]['sha256']:raise ValueError(f'{frame}: existing backup differs')
        else:shutil.copy2(path,backup)
        tmp=path.with_suffix('.png.applying')
        if tmp.exists():raise ValueError(f'{frame}: unresolved temporary copy')
        shutil.copy2(ROOT/inputs[str(frame)]['path'],tmp)
        if sha(tmp)!=inputs[str(frame)]['sha256']:raise ValueError(f'{frame}: candidate changed during copy')
        tmp.replace(path);copied.append(frame)
    after=package.native_records()
    for i,r in after.items():
        if int(i) not in OWNED and r!=before[i]:raise ValueError(f'{i}: non-owned native changed during apply')
    if sha(MANIFEST)!=manifest_sha or sha(COMPOSITION)!=composition_sha:raise ValueError('Walk source reports changed during apply')
    selected=sorted(int(i) for i,r in after.items() if r['sha256']!=originals[i]['source_sha256'])
    completed=sorted(set(prior['completed_issues'])|{23})
    batch={'id':'walk_closeup_local_repair_v03','frames':OWNED,'completed_issues':[23],
           'prepared_manifest':rel(MANIFEST),'prepared_manifest_sha256':manifest_sha,
           'composition_report':rel(COMPOSITION),'composition_report_sha256':composition_sha,
           'reviewed_inputs':inputs,'static_weapon_combinations':40,
           'root_visual_review':'Root accepted final key matrices after worker complete40-combination review; input freeze confirmed before apply.',
           'user_approved':False,'native_apply_time':stamp()}
    batches=[b for b in prior.get('applied_batches',[prior.get('applied_batch')]) if b and b.get('id')!=batch['id']]+[batch]
    fresh={**prior,'schema':1,'status':'ready_to_review','review_status':'pending_user_review','packaging_allowed':True,'created_at':stamp(),
           'selected_changed_frames':selected,'native_sha256':{i:r['sha256'] for i,r in after.items()},
           'completed_issues':completed,'remaining_issues':sorted(set(scope['open_issue_ids'])-set(completed)),
           'applied_batch':batch,'applied_batches':batches,'local_mask_validation':{**hit_inputs,**inputs},
           'inherited_native_count':136-len(selected),'user_approved':False,
           'snapshot_policy':'Complete current136-native review snapshot, including19 changed frames. User approval remains pending for all4 newly repaired action groups; previously accepted3 groups/9frames are unchanged.'}
    save(REPORT,fresh);final=package.preflight(REPORT)[0]
    for name,path in [('active_config','design/gemini_fighter/patch.json'),('issue_log','design/gemini_fighter/workbench/issues.jsonl')]:
        if controls[name]!=sha(ROOT/path):raise ValueError(f'{name} changed during apply')
    receipt={'schema':1,'status':'walk_applied_preflight_passed_pending_user_review','created_at':stamp(),
             'owned_frames':OWNED,'copied_this_run':copied,'selected_changed_frames_at_snapshot':selected,
             'unchanged_from_v02_count':136-len(selected),'non_owned_native_sha_and_mtime_unchanged':True,
             'protected9_sha_and_mtime_exact':True,'prior_report_sha256':prior_sha,'repair_report_sha256':sha(REPORT),
             'applied_batch':batch,'controls':controls,'preflight':{k:v for k,v in final.items() if k!='native_records'},
             'roundtrip_repeated':False,'build_run':False,'activated':False,'game_writes':False}
    save(OUT/'integration/apply_walk_closeups_v03.json',receipt)
    print(json.dumps({k:receipt[k] for k in ['status','owned_frames','copied_this_run','selected_changed_frames_at_snapshot','unchanged_from_v02_count','repair_report_sha256','build_run','activated']}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--manifest-sha256',required=True);p.add_argument('--composition-sha256',required=True)
    args=p.parse_args();apply(args.manifest_sha256,args.composition_sha256)
