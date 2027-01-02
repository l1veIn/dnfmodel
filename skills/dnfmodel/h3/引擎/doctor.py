"""检查环境. 逐项列出; 缺什么用一句话说怎么补. 只读, 不下载"""
from paths import *
import mem,shutil,importlib.util,subprocess
S=jload(ENG/'安装/来源.json'); FIX='运行 新工艺.cmd 安装'
def main(a):
    B=[0,0]
    def say(ok,name,text,fix=''):
        t={1:'✓',0:'✗',-1:'！'}[ok]; B[0]+=ok==0; B[1]+=ok==-1; print(f'{t} {name}：{text}'+(f'\n    → {fix}' if fix and ok!=1 else ''))
    sys.path.insert(0,str(ENG/'安装')); import 安装 as I
    R=mem.report(); v,c,T=R['结论'],R['卡'],R['档']; print(f'【结论】{v}。{R["文字"]}\n'); q=I.plan(); d=I.state()
    if d['真的'] in('running','error','broken','stopped') and q['下载']: print(I.told(d)+'\n')
    say(1 if v=='够' else -1 if v=='未实测' else 0,'显卡',f'{mem.short(c.名)}，显存 {c.显存:.0f}GB，现在已用 {c.已用:.1f}GB，驱动 {c.驱动 or "未知"}' if c else '没有能用的 NVIDIA 显卡','本机显卡未达到本地录制要求，可使用【布丁云】云端 H3 渲染（免下载模型）')
    for x in mem.gpu() if len(mem.gpu())>1 else []: print(f'  {"→" if x.编号==c.编号 and x.序==c.序 else " "} {mem.short(x.名)} {x.显存:.0f}GB'+('（录制用这张；想换就在 配置.json 的“显卡”里写名字）' if x.编号==c.编号 and x.序==c.序 else ''))
    if T and v!='不够': print(f'  档位：{T["名"]}（{"实测过" if R["实测"] else "这种显卡没实测过"}）。录之前要空出内存 {T["启动要求"][0]}GB、虚拟内存 {T["启动要求"][1]}GB，录的时候低于 {T["看门狗下限"][0]:g}GB / {T["看门狗下限"][1]:g}GB 会自动停下，保护电脑')
    f,n=mem.free(),mem.total(); need=T['启动要求'] if T else [11,10]; say(1 if f[0]>=need[0] and f[1]>=need[1] else -1,'内存',f'共 {n[0]:.0f}GB，空闲 {f[0]:.1f}GB；虚拟内存上限 {n[1]:.0f}GB，还能用 {f[1]:.1f}GB','录制前关掉浏览器、游戏、直播等占内存的程序')
    for x in R['能修']: say(0 if x['先修'] else -1,'要处理',x['问题'],x['怎么修'])
    if q['差']: say(0,'硬盘',I.lacking(q),'清出空间，或换到别的盘：dnfmodel craft --set 新的文件夹')
    else: b,g=I.room(WORK); say(1 if g>=20e9 else 0 if g<5e9 else -1,'硬盘',f'数据放在 {HOME}，{I.disk(b)}剩 {g/1e9:.0f}GB','至少留 20GB 放录像和成品；或换到别的盘：dnfmodel craft --set 新的文件夹')
    c=core(False); ver=''
    if c:
        try: ver=(c/'comfyui_version.py').read_text('utf-8').split('"')[1]
        except (OSError,IndexError): pass
        have=(c/'comfy_extras/nodes_minimax_h3.py').is_file(); say(1 if ver==S['ComfyUI']['版本'] and have else -1 if have else 0,'ComfyUI',f'{"复用已有" if val("ComfyUI") else "工具自带"}，版本 {ver or "未知"}，MiniMax H3 节点{"有" if have else "没有"}',f'测过的版本是 {S["ComfyUI"]["版本"]}。把 配置.json 的“ComfyUI”改回“自动”再{FIX}，会另装一份独立的，不影响你现有的')
        att='ModelAttentionBackend' in (c/'comfy_extras/nodes_model_advanced.py').read_text('utf-8','ignore') if (c/'comfy_extras/nodes_model_advanced.py').is_file() else False; say(1 if att else 0,'加速节点','ModelAttentionBackend 有' if att else '没有 ModelAttentionBackend','升级到测过的 ComfyUI 版本')
    else: say(0,'ComfyUI','没找到',FIX+'（先演练，列出下载量）；已经有的话在 配置.json 填“ComfyUI”')
    say(1 if (ENG/'节点/h3_stage/__init__.py').is_file() else 0,'自带节点 h3_stage','有' if (ENG/'节点/h3_stage/__init__.py').is_file() else '缺','重新安装 dnfmodel')
    y=comfy_python(False)
    if y:
        code="import json,sys\nfrom importlib.metadata import version,PackageNotFoundError\no={'py':sys.version.split()[0]}\nfor n in('torch','numpy','scipy','scikit-learn','pillow','av','psutil','comfy-kitchen','comfy-aimdo'):\n try:o[n]=version(n)\n except PackageNotFoundError:o[n]=None\nprint(json.dumps(o))"
        try: o=json.loads(subprocess.run([str(y),'-X','utf8','-c',code],stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=60,creationflags=0x08000000).stdout)
        except (OSError,ValueError,subprocess.TimeoutExpired): o={}
        lack=[k for k,x in o.items() if not x]; say(1 if o and not lack else 0,'Python 和依赖','，'.join(f'{k} {x}' for k,x in o.items()) if o else '运行不起来',('缺 '+'、'.join(lack)+('，不影响画定妆图' if I.sheet_ok() else '')+'；' if lack else '')+FIX)
        if o and not lack and v!='不够':
            if mem.holder(): print('  正在录制，这次不试显卡')
            else: ok,t=I.try_card(); say(1 if ok else 0,'显卡能不能用',t,'更新显卡驱动，重启后再检查')
    else: say(0,'Python 和依赖','没找到 ComfyUI 用的 Python',FIX)
    deep='--校验模型' in a
    for f_,q,s in I.model_plan():
        x=''
        if s=='齐' and deep: ok=I.sha(q,'核对 '+q.name[:24])==f_['SHA256']; s='齐' if ok else '校验不对'; x='，SHA256 一致' if ok else ''
        say(1 if s=='齐' else 0,'模型 '+f_['用途'],f'{q.name} '+(f'{f_["字节"]} 字节，大小一致{x}' if s=='齐' else s),f'{FIX}；应为 {f_["字节"]} 字节')
    if any(s!='齐' for _,_,s in I.model_plan()): print('\n'+(ENG/'安装/许可提示.txt').read_text('utf-8'))
    else: print('  许可：MiniMax H3 Community License，美国、欧盟、英国、韩国不在授权范围，做出的内容也不能在这些地区使用或分发；要点见 引擎/安装/许可提示.txt'); print('' if deep else '  （模型只核对了大小；要核对内容加 --校验模型，约 1–2 分钟）')
    if '--找' in a:
        use_dnf(); os.environ.pop('DNF_IMAGEPACKS2',None); import dnf_paths; L=dnf_paths.discover_games(); print('  找到的 DNF：','；'.join(map(str,L)) or '没有')
    try:
        g_=game(); say(1,'DNF 客户端',str(g_)+'（只读）')
        miss=[]
        for j in sorted((ROOT/'职业库').glob('*/资料.json')):
            J=jload(j); miss+=[J['职业']] if not (g_/f"sprite_character_{J['class']}_{J['equipment']}_avatar_skin.NPK").is_file() else []
        if miss: say(-1,'DNF 资源','缺这些职业的外观包：'+'、'.join(miss),'在 WeGame 里把游戏更新完整')
    except 人话 as e: say(0,'DNF 客户端',str(e).lstrip('✗ '),'在 配置.json 的“游戏ImagePacks2”填游戏目录里的 ImagePacks2')
    import backend; say(1 if backend.port_free() else -1,'端口',f'{PORT} '+('空闲' if backend.port_free() else '被占用'),'录制时会自动换一个空的，不用管')
    try:
        b=Path(os.environ.get('LOCALAPPDATA','.'))/'OpenAI/Codex/bin'; x=list(b.glob('*/codex.exe')) or shutil.which('codex')
    except OSError: x=None
    say(1 if x else -1,'定妆图生图','找到 Codex（登录状态和生图权限要实际出图才知道）' if x else '没有 Codex 桌面版','只影响自动画定妆图：可以装 Codex 桌面版并登录，或由用户自己提供定妆图')
    print(f'\n{"可以开工" if not B[0] else f"有 {B[0]} 项必须先处理"}'+(f'，{B[1]} 项要留意' if B[1] else '')); return 1 if B[0] else 0
