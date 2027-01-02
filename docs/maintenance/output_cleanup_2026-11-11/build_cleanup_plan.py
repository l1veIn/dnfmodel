"""Read-only plan for retiring obsolete output while preserving current work and original media."""
from pathlib import Path
import os, re, json, hashlib
from collections import defaultdict

ROOT=Path('D:/dnfmodel'); OUT=ROOT/'output'; HERE=ROOT/'docs/maintenance/output_cleanup_2026-11-11'
TEXT={'.json','.jsonl','.md','.txt','.py','.cjs','.js','.ts','.html','.css','.ps1','.cmd','.bat','.csv','.yml','.yaml','.toml','.ini'}
VIDEO={'.mp4','.webm','.mov','.bik','.bk2','.mkv','.avi'}
CURRENT=['Claude_Gunner_v02','gpt_dragon_slayer_v07','fatfish_whale_maid_v06']
KEEP_ROOTS=[OUT/n for n in CURRENT]+[OUT/'claude_awakening_manga_sample_v01',OUT/'claude_awakening_v09',OUT/'awakening_manga_upgrade_v01',OUT/'stable_1_0',OUT/'claude_buff_v07',OUT/'dragon_buff_v05',OUT/'whale_buff_v02',OUT/'gunner_props',OUT/'gunner_cutin_video',OUT/'dragon_cutin_v07/selected',OUT/'dragon_cutin_v07/art',OUT/'interface_portraits_v01/art',OUT/'interface_portraits_v01/avatar_sources',OUT/'ani_workbench_v01',OUT/'ani_workbench_v02',OUT/'ani_workbench_v03',OUT/'share_awaken_manga_2026-11-11']
KEEP_FILES=[OUT/'claude_gunner_v14/A_Claude_FGunner_v14.NPK',OUT/'gpt_dragon_slayer_v07/A_GPTDragon_FSlayer_v07.NPK',OUT/'fatfish_whale_maid_v06/A_FatfishWhaleMaid_FMage_v06.NPK',OUT/'claude_gunner_v15/A_Claude_FGunner_v15.NPK',OUT/'gpt_dragon_slayer_v08/A_GPTDragon_FSlayer_v08.NPK',OUT/'fatfish_whale_maid_v07/A_FatfishWhaleMaid_FMage_v07.NPK',OUT/'interface_portraits_v01/package_v01/A_AI_InterfacePortraits_v01.NPK',OUT/'research/pvf_samples/beenee_86_fantasy_2026-11-11/Script.pvf']
SOURCE_PARTS={'raw','source','sources','source_videos','masters','master','sheets','seeds','video_seeds','prompts','frozen_code'}

def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(4*1024*1024),b''):h.update(b)
 return h.hexdigest()
def beneath(p,r):return p==r or p.is_relative_to(r)
def stats(p):
 s=p.stat();return s,(s.st_dev,s.st_ino)

def reason(p):
 r=p.relative_to(OUT);parts=r.parts; top=parts[0]; low=[x.lower() for x in parts];ext=p.suffix.lower()
 if p in KEEP_FILES:return None
 # Current body data remain; their generated package staging can be rebuilt from the preserved full NPK.
 if top=='gpt_dragon_slayer_v07' and len(parts)>1 and parts[1]=='stage':
  return ('packaging_stage','Current stable NPK retained; staging IMG payloads/previews are reconstructible build products.') if ext not in TEXT|VIDEO else None
 if any(beneath(p,q) for q in KEEP_ROOTS):return None
 if ext in TEXT:return None
 if ext in VIDEO:return None
 if top=='claude_gunner_v14' and p.name=='A_Claude_FGunner_v14.zip':return ('redundant_stable_zip','All 11 ZIP members were audited against retained same-SHA files; stable v14 NPK is retained.')
 if top=='interface_portraits_v01':
  if len(parts)>2 and parts[1]=='package_v01' and parts[2] in {'stage','static_stage','frozen_inputs'}:return ('interface_build_snapshots','Runtime addons reads final NPK and manifest only; historical staging/snapshots retired, final art/keyframes retained.')
  if len(parts)>1 and parts[1] in {'reference','staging','workbench_logs'}:return ('interface_reference_cache','Official extraction/preview proposal cache; final artwork, avatar keyframes, package and mapping retained.')
 if top=='dragon_illustrations_v04':
  if len(parts)>2 and parts[1]=='completion_2026-11-10' and parts[2] in {'frames','partial_review','review'}:return ('cutin_derived_frames','Sampled/review frames of preserved original paid video; accepted full NPK retained.')
  if len(parts)>2 and parts[1]=='video' and ('frames' in parts[2:] or p.name in {'contact.jpg','preview.webp'}):return ('cutin_derived_frames','Video sampling/preview cache; original MP4 and first frame retained.')
 if top=='whale_illustrations_v02':
  if len(parts)>1 and parts[1] in {'animated','animated_specials_v01','animated_specials_v02_closeup','closeup_review','keyed','specials_qa'}:return ('cutin_derived_frames','Derived masks/frames/previews superseded by final NPK; original raw art and video retained.')
  if len(parts)>2 and parts[1]=='completion_2026-11-10' and parts[2] in {'frames','partial_review','review'}:return ('cutin_derived_frames','Historical completion frame/review cache; original media retained.')
  if len(parts)>2 and parts[1]=='video' and ('frames' in parts[2:] or p.name in {'contact.jpg','preview.webp'}):return ('cutin_derived_frames','Sampled output derived from preserved video/first frame.')
 if top=='dragon_cutin_v07' and len(parts)>1 and parts[1] in {'candidate01','candidate02','reference','freeze'}:return ('cutin_rejected_and_snapshot','Rejected candidate frames/official comparison/frozen copies; final selected frames, art and current NPK retained.')
 # Outdated character builds: protect original paid sheets/masters/videos; retire fitted sprites, reference cuts and package staging.
 old_body=bool(re.fullmatch(r'gpt_dragon_slayer_v0[1-6](?:_preview)?',top) or re.fullmatch(r'fatfish_whale_maid_v0[1-5](?:_before_regrade|_preview\d*)?',top) or re.fullmatch(r'claude_gunner_v(?:0[3-9]|1[0-3])',top))
 if old_body:
  if any(x in SOURCE_PARTS for x in low[1:]):return None
  return ('obsolete_body_outputs','Retired body build output; the three current native/clips/parts trees and unique original sheets/videos retained.')
 if top.startswith('Fatfish_') and top!='Fatfish_Action_Dashboard' or top=='Fatfish_Action_Dashboard':
  if any(x in SOURCE_PARTS|{'references','refs'} for x in low[1:]):return None
  return ('retired_fatfish_prototype','Early fatfish prototypes are archived in project registry; retain original sheets/masters/source videos, retire derived sprites/products/previews.')
 if len(parts)==1 and (re.fullmatch(r'A_Fatfish_.*\.NPK',p.name,re.I) or re.fullmatch(r'fatfish_.*\.zip',p.name,re.I)):return ('retired_fatfish_prototype','Loose obsolete prototype product; current whale replacement and source inputs retained.')
 if top=='research' and len(parts)>2:
  if parts[1]=='pvf_samples' and ext in {'.tgz','.zip'}:return ('research_download_archives','Downloaded archive already extracted; extracted source sample and probe result retained.')
  if parts[1]=='pvf_ai_agent_workbench' and ext in {'.exe','.dll','.node'}:return ('research_unused_binaries','Downloaded research tool bundled runtime is unused; current catalog imports audited TypeScript with system Node.')
 return None

def main():
 HERE.mkdir(parents=True,exist_ok=True)
 allfiles=[]; by_id=defaultdict(list)
 for base,dirs,files in os.walk(OUT):
  dirs[:]=[d for d in dirs if not Path(base,d).is_symlink()]
  for name in files:
   p=Path(base,name)
   if p.is_symlink():continue
   s,k=stats(p);allfiles.append((p,s,k));by_id[k].append(p)
 selected=[];preserved=[]
 for p,s,k in allfiles:
  why=reason(p)
  if why:selected.append((p,s,k,why))
 selected_paths={x[0] for x in selected}; memo={};rows=[];totals=defaultdict(lambda:{'files':0,'logical_bytes':0,'releasable_file_data_bytes':0});freed_ids=set()
 for p,s,k,(category,why) in selected:
  if k not in memo:memo[k]=digest(p)
  fully_removed=(s.st_nlink==len(by_id[k]) and all(q in selected_paths for q in by_id[k]))
  freed=s.st_size if fully_removed and k not in freed_ids else 0
  if freed:freed_ids.add(k)
  rows.append({'path':str(p),'bytes':s.st_size,'sha256':memo[k],'reason':why,'category':category,'file_id':list(k),'nlink':s.st_nlink,'releasable_file_data_bytes':freed})
  t=totals[category];t['files']+=1;t['logical_bytes']+=s.st_size;t['releasable_file_data_bytes']+=freed
 plan={'status':'read_only_plan_pending_root_execution','delete_files':rows,'preserve_files':[str(p) for p in KEEP_FILES],'preserve_roots':[str(p) for p in KEEP_ROOTS],'totals':dict(totals),'delete_file_count':len(rows),'logical_bytes':sum(r['bytes'] for r in rows),'releasable_file_data_bytes':sum(r['releasable_file_data_bytes'] for r in rows),'historical_freezes_are_records_not_live_protection':True,'game_modified':False,'notes':['No mutation performed by this audit.','Original media extensions retained globally; original raw/master/sheet/source trees retained in retired character bodies/prototypes.','All current body production data retained; only gpt_dragon_slayer_v07/stage is retired.','Some unique frozen copies of already-retained UI/art design are retired; accepted UI artwork and keyframes remain.']}
 (HERE/'retirement_plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({k:v for k,v in plan.items() if k not in {'delete_files','preserve_roots','preserve_files'}},ensure_ascii=True,indent=2))
if __name__=='__main__':main()
