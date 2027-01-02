from pathlib import Path
import json,re,os
from collections import defaultdict
ROOT=Path('D:/dnfmodel');HERE=ROOT/'docs/maintenance/output_cleanup_2026-11-11';OUT=ROOT/'output'
p=json.loads((HERE/'retirement_plan.json').read_text(encoding='utf-8'))
d=json.loads((HERE/'current_dependencies.json').read_text(encoding='utf-8'))
roots={str(Path(x)) for x in p['preserve_roots'] if Path(x) not in {OUT/'Claude_Gunner_v02',OUT/'gpt_dragon_slayer_v07',OUT/'fatfish_whale_maid_v06'}}
roots.update(str(ROOT/x) for x in d['preserve_roots'])
files=set(p['preserve_files']);files.update(str(ROOT/x) for x in d['preserve_files'])
root_paths=[Path(x) for x in roots];file_paths={Path(x) for x in files}
old=json.loads((OUT/'storage_cleanup_2026-11-11/protected_baseline.json').read_text(encoding='utf-8'))['files']
rows=[];skipped=[]
for row in p['delete_files']:
 f=Path(row['path']);category=row['category']
 protected=f in file_paths or any(f==r or f.is_relative_to(r) for r in root_paths)
 source_like=category in {'obsolete_body_outputs','retired_fatfish_prototype'} and f.suffix.lower() in {'.png','.webp','.jpg','.jpeg'} and re.search(r'master|three[_-]?view|reference|source|raw|seed|generated|sheet',f.stem,re.I)
 unknown_root_image=category in {'obsolete_body_outputs','retired_fatfish_prototype'} and len(f.relative_to(OUT).parts)==2 and f.suffix.lower() in {'.png','.jpg','.jpeg','.webp'} and not re.search(r'contact|preview|board|compare|evidence|qa',f.stem,re.I)
 if protected or source_like or unknown_root_image:
  skipped.append({'path':str(f),'reason':'Current dependency or potential original artwork/source retained conservatively.'});files.add(str(f));continue
 if row['path'] in old:row['retires_historical_protection']=True
 rows.append(row)
all_aliases=defaultdict(list)
for base,ds,fs in os.walk(OUT):
 ds[:]=[n for n in ds if not Path(base,n).is_symlink()]
 for n in fs:
  f=Path(base,n)
  if f.is_symlink():continue
  try:s=f.stat()
  except FileNotFoundError:continue
  all_aliases[(s.st_dev,s.st_ino)].append(str(f))
targets={r['path'] for r in rows};ids=set();totals=defaultdict(lambda:{'files':0,'logical_bytes':0,'releasable_file_data_bytes':0})
for r in rows:
 k=tuple(r['file_id']);s=Path(r['path']).stat();free=s.st_size if k not in ids and len(all_aliases[k])==s.st_nlink and all(x in targets for x in all_aliases[k]) else 0
 if free:ids.add(k)
 r['releasable_file_data_bytes']=free;t=totals[r['category']];t['files']+=1;t['logical_bytes']+=r['bytes'];t['releasable_file_data_bytes']+=free
p.update(delete_files=rows,preserve_roots=sorted(roots),preserve_files=sorted(files),totals=dict(totals),delete_file_count=len(rows),logical_bytes=sum(r['bytes'] for r in rows),releasable_file_data_bytes=sum(r['releasable_file_data_bytes'] for r in rows),retired_historical_paths=[r['path'] for r in rows if r.get('retires_historical_protection')],preservation_filter_skipped=skipped,dependencies_merged=True)
p['notes'].append('Current dependency whitelist merged; all retirement candidates with plausible original/source/master/sheet filenames or unknown root-level image roles retained.')
(HERE/'retirement_plan.json').write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:p[k] for k in ['delete_file_count','logical_bytes','releasable_file_data_bytes','totals']},indent=2));print('historical retired',len(p['retired_historical_paths']),'conservative source skips',len(skipped))
