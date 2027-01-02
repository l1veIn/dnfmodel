"""Prepare Gemini v03 beside the reviewed v02; activate only as a separate step.

Existing refs/raw/staged/boards and any existing native art are never replaced.
Only the latest three accepted actions (nine PNGs) are protected. A prepared
baseline is not a repair, an approval, an installation, or an active version.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
DESIGN=ROOT/'design/gemini_fighter'
SCOPE=DESIGN/'revision_v03/review_scope.json'
STATE=DESIGN/'revision_v03/integration'
OLD=ROOT/'output/gemini_fighter_v02'
OUT=ROOT/'output/gemini_fighter_v03'
BASE=OLD/'A_Gemini_FFighter_v02.NPK'
BASE_SHA='5e8a691b82705812b5eef7759a26f6b853808344e0c651c59e30bf11978ad203'


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def read(path): return json.loads(Path(path).read_text('utf-8-sig'))


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n','utf-8')


def rel(path): return Path(path).resolve().relative_to(ROOT).as_posix()


def scope_check():
    scope=read(SCOPE)
    protected={r['frame']:r for r in scope['protected_frames']}
    if set(protected)!={0,1,2,3,32,33,71,72,73} or scope['accepted_unit_count']!=3:
        raise ValueError('Expected the latest three accepted actions and nine protected frames')
    if set(scope['pending_frames'])!=set(range(136))-set(protected):
        raise ValueError('The current scope must account for all136 frames')
    for i,row in protected.items():
        p=OLD/'native_frames'/f'{i:04d}.png'
        if sha(p)!=row['sha256'] or p.stat().st_mtime_ns!=row['mtime_ns']:
            raise ValueError(f'Protected source frame{i} differs from the user review')
    return scope,protected


def copy_missing(source,target):
    target.parent.mkdir(parents=True,exist_ok=True)
    copied=not target.exists()
    if copied: shutil.copy2(source,target)
    return {'source':rel(source),'target':rel(target),'source_sha256':sha(source),
            'source_mtime_ns':source.stat().st_mtime_ns,'target_sha256_at_prepare':sha(target),
            'target_mtime_ns_at_prepare':target.stat().st_mtime_ns,'copied':copied}


def prepare():
    if sha(BASE)!=BASE_SHA: raise ValueError('The complete v02 base package changed')
    scope,protected=scope_check()
    STATE.mkdir(parents=True,exist_ok=True)
    backup=STATE/'v02_config_backup'
    active=DESIGN/'patch.json'
    if not (backup/'patch.json').exists():
        cfg=read(active)
        if cfg.get('version')!=2 or cfg.get('out')!='gemini_fighter_v02':
            raise ValueError('The initial v03 backup requires the active v02 configuration')
        for p in DESIGN.glob('*.json'): copy_missing(p,backup/p.name)
        for name in ('issues.jsonl','assets.json','buff.json','character_preview.json'):
            p=DESIGN/'workbench'/name
            if p.exists(): copy_missing(p,backup/'workbench'/name)
    baseline_cfg=read(backup/'patch.json')
    proposed=dict(baseline_cfg,version=3,out='gemini_fighter_v03')
    proposed.update(revision_base='output/gemini_fighter_v02',native_frames_authoritative=True,
                    revision_note='v03 real redraws; latest three accepted actions protected; no legacy area/head-warp or procedural idle micro pass.')
    save(STATE/'patch_v03.proposed.json',proposed)
    receipt=OUT/'revision_baseline.json'
    if receipt.exists():
        old=read(receipt)
        if old.get('source_version')!=2 or old.get('target_version')!=3 or old.get('base_package_sha256')!=BASE_SHA:
            raise ValueError('Existing v03 baseline has unexpected provenance')
        print(json.dumps({'prepared':True,'already_prepared':True,'activated':False,'baseline':rel(receipt)},ensure_ascii=False))
        return
    copies=[]
    for directory in ('native_frames','clips','parts'):
        for source in sorted((OLD/directory).rglob('*')):
            if source.is_file(): copies.append(copy_missing(source,OUT/directory/source.relative_to(OLD/directory)))
    expected={f'{i:04d}.png' for i in range(136)}
    if {p.name for p in (OUT/'native_frames').glob('*.png')}!=expected:
        raise ValueError('Prepared native folder must contain exactly136 frames')
    for i,row in protected.items():
        p=OUT/'native_frames'/f'{i:04d}.png'
        if sha(p)!=row['sha256'] or p.stat().st_mtime_ns!=row['mtime_ns']:
            raise ValueError(f'Existing v03 art modified a protected frame{i}')
    inherited=read(OLD/'revision_package_manifest.json')['inherited_unchanged']
    inherited=[{'path':rel(BASE),'sha256':BASE_SHA},*inherited]
    for row in inherited:
        if sha(ROOT/row['path'])!=row['sha256']: raise ValueError(f'Inherited source changed:{row["path"]}')
    save(receipt,{'schema':1,'status':'prepared_baseline_not_repaired_or_approved',
         'created_at':datetime.now().astimezone().isoformat(),'source_version':2,'target_version':3,
         'base_package':rel(BASE),'base_package_sha256':BASE_SHA,'config_activated':False,
         'scope_at_prepare':rel(SCOPE),'scope_sha256_at_prepare':sha(SCOPE),
         'accepted_actions_to_preserve':scope['accepted_units'],'protected_frames':scope['protected_frames'],
         'copies':copies,'inherited_unchanged':inherited,'game_writes':False})
    print(json.dumps({'prepared':True,'files':len(copies),'native_frames':136,'accepted_actions':3,
                      'protected_frames':9,'activated':False,'new_art_not_claimed':True},ensure_ascii=False))


def activate():
    # This entry point is intentionally never called by prepare/build.
    import package_gemini_v03 as package
    publication=OUT/'revision_package_manifest.json'
    if not publication.exists(): raise ValueError('Build and verify a ready v03 candidate before activation')
    report=read(publication)
    if report.get('status')!='ready_to_review' or sha(package.TARGET)!=report['sha256']:
        raise ValueError('The current v03 package is not a verified ready-to-review candidate')
    ready,rows,_,records=package.preflight(ROOT/report['repair_report'])
    body,_,_=package.body_img(records)
    package.verify_package(package.TARGET,rows,body,records)
    if ready['repair_report_sha256']!=report['repair_report_sha256']:
        raise ValueError('The repair report changed after packaging')
    active=DESIGN/'patch.json'; current=read(active)
    if current.get('version')==3 and current.get('out')=='gemini_fighter_v03':
        print('Gemini v03 already active');return
    original=STATE/'v02_config_backup/patch.json'
    proposed=STATE/'patch_v03.proposed.json'
    if sha(active)!=sha(original):
        raise ValueError('Active v02 settings changed since prepare; merge before activation')
    shutil.copy2(proposed,active)
    save(OUT/'activation_receipt.json',{'schema':1,'activated_at':datetime.now().astimezone().isoformat(),
         'active_patch_sha256':sha(active),'package_sha256':sha(package.TARGET),'game_writes':False,
         'renderer_restart_required':True})
    print('Activated v03 configuration only; restart only the Gemini review renderer separately. No game files touched.')


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','activate'))
    args=parser.parse_args()
    prepare() if args.action=='prepare' else activate()
