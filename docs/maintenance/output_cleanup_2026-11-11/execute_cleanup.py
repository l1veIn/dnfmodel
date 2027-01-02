"""Retire explicitly listed obsolete output files; preserve current work and releases."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import stat
import time
from pathlib import Path

ROOT=Path('D:/dnfmodel')
OUT=ROOT/'output'
HERE=Path(__file__).resolve().parent
SHARE=OUT/'share_awaken_manga_2026-11-11'

def read(p): return json.loads(Path(p).read_text(encoding='utf-8'))
def write(p,data): Path(p).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(4*1024*1024),b''): h.update(block)
    return h.hexdigest()
def ident(p):
    s=p.stat();return (s.st_dev,s.st_ino)
def literal(p):
    p=Path(os.path.abspath(p))
    if not p.is_relative_to(OUT) or p==OUT or p.is_relative_to(SHARE):
        raise ValueError(f'Outside cleanup scope: {p}')
    cursor=p
    while cursor!=OUT.parent:
        if cursor.exists() or cursor.is_symlink():
            s=cursor.lstat()
            if getattr(s,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError(f'Reparse point: {cursor}')
        if cursor==OUT: break
        cursor=cursor.parent
    if p.resolve()!=p: raise ValueError(f'Changed resolved path: {p}')
    return p
def inventory():
    logical=0; unique={};count=0;dirs=0
    for base,children,files in os.walk(OUT,followlinks=False):
        for name in children:
            p=Path(base)/name
            if p.lstat().st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError(f'Inventory reparse point: {p}')
            dirs+=1
        for name in files:
            p=Path(base)/name;s=p.stat();logical+=s.st_size;count+=1
            unique[(s.st_dev,s.st_ino)]=s.st_size
    return dict(files=count,directories=dirs,logical_bytes=logical,independent_file_bytes=sum(unique.values()))
def protected(plan):
    files={Path(p) for p in plan['preserve_files']}
    roots=[Path(p) for p in plan['preserve_roots']]
    for root in roots:
        if not root.is_dir(): raise ValueError(f'Preserved directory missing: {root}')
        files.update(p for p in root.rglob('*') if p.is_file())
    # The new simple distribution is built independently, then becomes protected here.
    files.update(p for p in (SHARE/'dist').glob('*') if p.is_file())
    current=read(OUT/'awakening_manga_upgrade_v01/install/installation.json')
    for row in current['rows']:
        files.update(Path(row[k]) for k in ('source','destination','stable_source'))
    stable=read(OUT/'stable_1_0/manifest.json')
    for comp in stable['components']:
        if comp['kind']=='character': continue
        files.add(ROOT/comp['source'])
        targets=comp['installed'] if isinstance(comp['installed'],list) else [comp['installed']]
        files.update(Path(p) for p in targets)
    files.add(ROOT/'design/projects.json')
    memo={}; result={}
    for i,p in enumerate(sorted(files)):
        if not p.is_file(): raise ValueError(f'Preserved file missing: {p}')
        key=ident(p)
        if key not in memo: memo[key]=digest(p)
        result[str(p)]={'bytes':p.stat().st_size,'sha256':memo[key]}
        if i and i%1000==0: print(json.dumps({'phase':'protect','files':i}),flush=True)
    return result,roots
def verify(protection):
    memo={};bad=[]
    for name,e in protection.items():
        p=Path(name)
        if not p.is_file() or p.stat().st_size!=e['bytes']:
            bad.append(name);continue
        key=ident(p)
        if key not in memo:memo[key]=digest(p)
        if memo[key]!=e['sha256']:bad.append(name)
    if bad:raise ValueError(f'Protection mismatch: {bad[:8]}')
    return {'passed':True,'files':len(protection),'independent_files_hashed':len(memo)}
def main():
    a=argparse.ArgumentParser();a.add_argument('--plan',required=True);a.add_argument('--execute',action='store_true');args=a.parse_args()
    plan=read(args.plan)
    if not plan.get('root_approved'):raise ValueError('Root approval is required on the concrete plan')
    if (HERE/'execution_receipt.json').exists():raise ValueError('Already completed; refusing to repeat cleanup')
    before=inventory();protection,roots=protected(plan)
    write(HERE/'current_protected_baseline.json',protection)
    targets=[];seen=set()
    for i,e in enumerate(plan['delete_files']):
        p=literal(e['path'])
        if p in seen:raise ValueError(f'Duplicate target {p}')
        if str(p) in protection or any(p.is_relative_to(r) for r in roots):raise ValueError(f'Protected target {p}')
        if not e.get('reason'):raise ValueError(f'No retirement reason: {p}')
        if not p.is_file() or p.stat().st_size!=e['bytes'] or digest(p)!=e['sha256']:
            raise ValueError(f'Target changed: {p}')
        seen.add(p);targets.append((p,e,p.stat().st_mtime_ns,ident(p)))
        if i and i%2000==0:print(json.dumps({'phase':'preflight','files':i}),flush=True)
    preflight={'passed':True,'targets':len(targets),'before':before,'protected_files':len(protection)}
    write(HERE/'preflight.json',preflight);print(json.dumps({'phase':'preflight_complete',**preflight}),flush=True)
    if not args.execute:return
    freed=0;log=HERE/'deleted_files.jsonl'
    if log.exists():raise ValueError('Previous execution log exists; inspect it before resuming')
    parents=set()
    with log.open('w',encoding='utf-8') as f:
        for i,(p,e,mtime,fileid) in enumerate(targets):
            s=p.stat()
            if (s.st_size,s.st_mtime_ns,ident(p))!=(e['bytes'],mtime,fileid):
                raise ValueError(f'Target changed during execution: {p}')
            released=s.st_size if s.st_nlink==1 else 0
            p.unlink();freed+=released;parents.add(p.parent)
            f.write(json.dumps({'path':str(p),'bytes':e['bytes'],'sha256':e['sha256'],'independent_data_released':released,'category':e.get('category','obsolete_output')},ensure_ascii=False)+'\n')
            if i%1000==0:f.flush();print(json.dumps({'phase':'delete','files':i+1,'independent_bytes_released':freed}),flush=True)
    removed=[]
    for parent in sorted(parents,key=lambda p:len(p.parts),reverse=True):
        while parent!=OUT:
            if any(parent==r or r.is_relative_to(parent) for r in roots):break
            literal(parent)
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir();removed.append(str(parent));parent=parent.parent
            else:break
    validation=verify(protection);after=inventory()
    receipt={'passed':True,'deleted_files':len(targets),'removed_empty_directories':removed,'independent_data_bytes_released_by_last_link':freed,'before':before,'after':after,'output_logical_bytes_reduced':before['logical_bytes']-after['logical_bytes'],'output_independent_bytes_reduced':before['independent_file_bytes']-after['independent_file_bytes'],'current_protection':validation,'game_written':False,'retirement_plan':str(Path(args.plan).resolve()),'historical_freeze_files_not_rewritten':True}
    write(HERE/'execution_receipt.json',receipt)
    print(json.dumps({k:v for k,v in receipt.items() if k!='removed_empty_directories'}),flush=True)
if __name__=='__main__':main()
