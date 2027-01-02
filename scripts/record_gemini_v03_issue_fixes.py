"""Append maker repairs against the actual v03 workbench frame versions."""
from pathlib import Path
import hashlib,json,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts/workbench'))
import issues
IDENT='gemini_fighter';OUT=ROOT/'output/gemini_fighter_v03'
def read(p):return json.loads(p.read_text('utf-8'))
cfg=read(ROOT/'design/gemini_fighter/patch.json')
assert cfg['version']==3 and cfg['out']=='gemini_fighter_v03','Activate verified v03 first'
release=read(OUT/'revision_package_manifest.json')
assert release['all136_rgba_and_geometry_exact'] and release['user_aesthetic_approved'] is False
assert hashlib.sha256((OUT/'A_Gemini_FFighter_v03.NPK').read_bytes()).hexdigest()==release['sha256']
notes={
4:'v03战斗待机已改为4幅真正重画的身体关键帧，映射现有5槽；脚踝到鞋底共享固定层，原生像素差0。整组统一人体尺度还原，未做局部头颈拉伸。五武器25组合静态检查，待用户复核。',
29:'按本次要求重画4幅战斗待机，踝以上保留新绘身体变化。5槽映射[0,1,2,3,0]，不是复制一张图挪像素做动画；双脚固定。10fps审核预览，原生ANI与动态审美尚待复核。',
18:'v03加buff换为4幅实际新画稿，身体与双脚按原版静止部分共享；保留分别绘制的发丝和宽袖衣料变化，收敛第三帧头发幅度。无程序微动或局部变形，待用户复核。',
28:'v03加buff4幅新原画，手腕/前臂/袖口按核对后的原版握点与东方棍透视修正；四帧乘五武器20静态组合检查未见明显断腕、多手或握柄漂离。用户尚未复核。',
23:'v03走路9–16工具帧逐帧修复手/前臂/袖口，11右臂独立近景重画；40个武器组合检查。只合成手工局部mask，头身腿与其他mask外RGBA逐像素不变。裙下腿保留；待用户复核。',
24:'v03受击25–26工具帧仅重画并局部合成手/前臂/袖口：25双拳下移至握位，26外侧拳向内收回；五武器10组合静态检查。头身腿和mask外RGBA不变，待用户复核。'
}
state=issues.replay(IDENT)
lookup={i['issue']:i for i in state['issues']}
# Resolve every actual rendered version before appending even one event.
versions={}
for number in notes:
    i=lookup[number]
    v=issues._unit_version(IDENT,i['asset'],i['unit'])
    if v is None:raise ValueError(f'Cannot bind actual v03 frame version for issue{number}')
    versions[number]=v
events=[]
for number,note in notes.items():
    i=lookup[number]
    if i['status']=='fixed' and i.get('fixed_version')==versions[number]:continue
    events.append(issues.append(IDENT,dict(op='fixed',by='claude',issue=number,note=note,frames_version=versions[number])))
after=issues.replay(IDENT)
receipt={'schema':1,'event_count':len(events),'fixed_issues':list(notes),'frame_versions':versions,
         'user_approval_added':False,'package_sha256':release['sha256'],
         'open_issue_count':sum(i['status']=='open' for i in after['issues']),
         'fixed_pending_review_count':sum(i['status']=='fixed' for i in after['issues'])}
(OUT/'issue_fix_receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n','utf-8')
print(json.dumps(receipt,ensure_ascii=False))
