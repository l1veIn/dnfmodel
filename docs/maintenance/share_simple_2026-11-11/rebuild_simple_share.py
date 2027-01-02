"""Build plain copy-to-game ZIPs; validate internally; remove obsolete share tooling."""
from __future__ import annotations
import hashlib
import json
import os
import stat
import time
import zipfile
from pathlib import Path

ROOT = Path('D:/dnfmodel')
SHARE = ROOT/'output/share_awaken_manga_2026-11-11'
DIST = SHARE/'dist'
HERE = Path(__file__).resolve().parent
GAME = Path('C:/WeGameApps/地下城与勇士：创新世纪')
NAMES = ['Claude_Gunner_v15','GPTDragon_FSlayer_v08','WhaleMaid_FMage_v07','Shared_Interface_v01']
SOURCE_NPK = {
    'claude': ROOT/'output/claude_gunner_v15/A_Claude_FGunner_v15.NPK',
    'dragon': ROOT/'output/gpt_dragon_slayer_v08/A_GPTDragon_FSlayer_v08.NPK',
    'whale': ROOT/'output/fatfish_whale_maid_v07/A_FatfishWhaleMaid_FMage_v07.NPK',
    'interface': ROOT/'output/interface_portraits_v01/package_v01/A_AI_InterfacePortraits_v01.NPK',
}
SOURCE_BUFF = {
    'claude':ROOT/'output/claude_buff_v07/preview/portrait.bik',
    'dragon':ROOT/'output/dragon_buff_v05/preview/portrait.bik',
    'whale':ROOT/'output/whale_buff_v02/preview/portrait.bik',
}

def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(4*1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def write_json(path,value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

def safe(path):
    p=Path(os.path.abspath(path))
    base=Path(os.path.abspath(SHARE))
    if p==base or not p.is_relative_to(base):raise ValueError(f'Outside share root: {p}')
    if p.resolve()!=p:raise ValueError(f'Nonliteral resolved path: {p}')
    cursor=p
    while cursor!=base.parent:
        if cursor.exists() or cursor.is_symlink():
            if cursor.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError(f'Reparse point is forbidden: {cursor}')
        if cursor==base:break
        cursor=cursor.parent
    return p

def snapshot():
    rows={}
    for path in SHARE.rglob('*'):
        safe(path)
        if path.is_file():
            s=path.stat()
            rows[str(path)]={'id':f'{s.st_dev}:{s.st_ino}','bytes':s.st_size,'nlink':s.st_nlink}
    return rows

def instructions(spec):
    npk=next(f['target'].split('/')[-1] for f in spec['files'] if f['kind']=='npk')
    if spec['component']=='interface':
        return (f"三角色公共界面 v01\r\n\r\n"
                "1. 先退出游戏。已有同系列旧版 A_AI_InterfacePortraits_v*.NPK 时，先备份并移出。\r\n"
                "2. 将解压后的 ImagePacks2 文件夹合并复制到游戏根目录的同名文件夹。\r\n"
                "3. 此包可选，三套共装只装一次；会同时更换女枪、女鬼剑、女法师相关界面立绘和头像。\r\n"
                f"卸载：退出游戏，移出游戏 ImagePacks2/{npk}；如有旧补丁，再恢复自己的备份。\r\n\r\n"
                "本次只做文件校验，未实机验收。民间二创、非官方，原设定图转载许可未完全核实。\r\n")
    prefix=npk.rsplit('_v',1)[0]
    return (f"{spec['label']}（{spec['profession']}）{spec['version']}｜一觉立绘升级版\r\n\r\n"
            "1. 先退出游戏。备份游戏 Video/Character/Cutscene_buf 中与本包同名的五个原视频。\r\n"
            f"2. 将游戏 ImagePacks2 中本系列旧版 {prefix}*.NPK 备份并移出，避免重复加载。\r\n"
            "3. 把解压后的 ImagePacks2、Video 两个文件夹合并复制到游戏根目录的同名文件夹；同名视频选择替换。\r\n"
            "   游戏根目录就是能看到 ImagePacks2 和 Video 的文件夹。五个视频已命名，直接复制即可。\r\n"
            f"卸载：退出游戏，移出 ImagePacks2/{npk}，再恢复自己备份的原视频和旧补丁。\r\n\r\n"
            "三个人物包可同时使用；Shared_Interface_v01.zip 为可选公共界面包，只装一次。\r\n"
            "本次只做文件校验，未实机验收。民间二创、非官方，原设定图转载许可未完全核实。\r\n")

def main():
    HERE.mkdir(parents=True,exist_ok=True)
    before=snapshot()
    write_json(HERE/'before_share_inventory.json',before)
    specs=[]
    for name in NAMES:
        spec=json.loads((SHARE/'packages'/name/'package.json').read_text('utf-8'))
        spec['archive']=name+'.zip'
        for item in spec['files']:
            item['canonical_source']=str(SOURCE_NPK[spec['component']] if item['kind']=='npk' else SOURCE_BUFF[spec['component']])
        specs.append(spec)
    write_json(HERE/'input_mappings.json',specs)
    cleanup=[]
    allowed_roots={'packages','tools','validation','tests','checksum_manifest_validation.json','delivery_manifest.json','installer_validation.json','README.md','share_manifest.json','source_audit.json','VALIDATION.md'}
    for child in SHARE.iterdir():
        if child.name=='dist':continue
        if child.name not in allowed_roots:raise ValueError(f'Unexpected item; cannot remove: {child}')
        safe(child)
        nodes=[child]+list(child.rglob('*')) if child.is_dir() else [child]
        for node in nodes:safe(node)
        cleanup.extend(nodes)
    cleanup.extend(safe(DIST/name) for name in ('README.md','SHA256SUMS.txt') if (DIST/name).exists())
    write_json(HERE/'planned_old_share_removals.json',[str(p) for p in cleanup])
    validated=[]
    digests={}
    def checked(path,expected):
        key=str(path)
        if key not in digests:digests[key]=sha(path)
        if digests[key]!=expected:raise ValueError(f'Source hash mismatch: {path}')
    for spec in specs:
        name=spec['archive']
        expected={item['target']:item['sha256'] for item in spec['files']}
        if len(expected)!=len(spec['files']):raise ValueError('Duplicate target')
        if len(expected)!=(1 if spec['component']=='interface' else 6):raise ValueError('Unexpected payload count')
        for item in spec['files']:
            checked(Path(item['canonical_source']),item['sha256'])
            checked(GAME/item['target'],item['sha256'])
        temp=safe(DIST/(name+'.pending'))
        if temp.exists():raise ValueError(f'Unexpected temporary ZIP: {temp}')
        text=instructions(spec).encode('utf-8-sig')
        expected['使用说明.txt']=hashlib.sha256(text).hexdigest()
        with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6,allowZip64=True) as out:
            for item in spec['files']:out.write(item['canonical_source'],item['target'])
            out.writestr('使用说明.txt',text)
        members=[]
        with zipfile.ZipFile(temp) as archive:
            if archive.namelist()!=[item['target'] for item in spec['files']]+['使用说明.txt']:
                raise ValueError('Unexpected ZIP layout')
            for member in archive.infolist():
                h=hashlib.sha256()
                with archive.open(member) as stream:
                    for chunk in iter(lambda:stream.read(4*1024*1024),b''):h.update(chunk)
                digest=h.hexdigest()
                if digest!=expected[member.filename]:raise ValueError(f'ZIP hash mismatch: {member.filename}')
                members.append({'path':member.filename,'bytes':member.file_size,'sha256':digest})
        target=safe(DIST/name)
        os.replace(temp,target)
        validated.append({'archive':name,'bytes':target.stat().st_size,'sha256':sha(target),'members':members})
        print(json.dumps({'completed':name,'members':len(members),'bytes':target.stat().st_size}),flush=True)
    overall=("三角色补丁｜复制使用说明\r\n\r\n"
             "女枪手：Claude_Gunner_v15.zip\r\n女鬼剑：GPTDragon_FSlayer_v08.zip\r\n女法师：WhaleMaid_FMage_v07.zip\r\n"
             "可选公共界面：Shared_Interface_v01.zip（三职业相关界面，只装一次）\r\n\r\n"
             "先退出游戏，备份原视频并移出同系列旧补丁。解压所选 ZIP，把其中 ImagePacks2、Video 文件夹合并复制到游戏根目录的同名文件夹即可。\r\n"
             "五个 buff 视频已按目标命名，无需改名。只装公共界面包时，仅需复制 ImagePacks2。详细路径见各包使用说明.txt。\r\n"
             "三个人物包可同时使用。卸载时移出本包自定义 NPK，并恢复自己备份的原视频。\r\n"
             "本次只做文件校验，未实机验收。民间二创、非官方，原设定图转载许可未完全核实。\r\n")
    (DIST/'使用说明.txt').write_text(overall,encoding='utf-8-sig',newline='')
    for path in sorted(set(cleanup),key=lambda p:len(p.parts),reverse=True):
        safe(path)
        if path.is_dir():path.rmdir()
        else:path.unlink()
    if set(p.name for p in SHARE.iterdir())!={'dist'}:raise ValueError('Share root still contains old materials')
    if set(p.name for p in DIST.iterdir())!={s['archive'] for s in specs}|{'使用说明.txt'}:
        raise ValueError('Distribution folder has unexpected files')
    after=snapshot()
    old_ids={}
    for path,row in before.items():
        entry=old_ids.setdefault(row['id'],{'bytes':row['bytes'],'nlink':row['nlink'],'removed':0})
        if path not in after or after[path]['id']!=row['id']:entry['removed']+=1
    released=sum(row['bytes'] for row in old_ids.values() if row['removed']==row['nlink'])
    new_ids={row['id']:row['bytes'] for row in after.values() if row['id'] not in old_ids}
    write_json(HERE/'validation.json',{'passed':True,'game_modified':False,'all_final_zip_payloads_match_installed_files':True,'archives':validated})
    report={'passed':True,'distribution_folder':str(DIST),'final_distribution_file_count':5,'final_distribution_files':[p.name for p in sorted(DIST.iterdir())],
            'final_zip_bytes':sum(a['bytes'] for a in validated),'obsolete_share_paths_removed':len(set(cleanup)),
            'replaced_or_deleted_independent_file_data_bytes':released,'new_share_independent_file_data_bytes':sum(new_ids.values()),
            'share_area_net_file_data_reduction_bytes':released-sum(new_ids.values()),
            'notes':['Existing hardlinked NPK/buff aliases removed without counting their file lengths as recovered space.','ZIPs now contain five explicitly named buff targets per character to permit direct folder copying.','No game, current NPK, buff source or stable source bytes were modified.']}
    write_json(HERE/'completion.json',report)
    print(json.dumps(report,ensure_ascii=True),flush=True)

if __name__=='__main__':main()
