"""这台电脑录不录得动(显卡、驱动、内存、虚拟内存), 以及内存看门狗、重活锁. 只用标准库. 下限只许调高不许调低"""
from paths import *
import ctypes,threading,time,subprocess,atexit,re,shutil,winreg
from typing import NamedTuple
# ---------- 录动作的最低要求 ----------
# 依赖锁定的是 PyTorch 2.12.1+cu130(CUDA 13.0).
# 驱动: CUDA 13.x 要 580 或更新, 见 https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html
# 架构: CUDA 13.0 去掉了 Maxwell、Pascal、Volta, 见 https://docs.nvidia.com/cuda/archive/13.0.2/cuda-toolkit-release-notes/index.html ;
#       这一版 PyTorch 在 Windows 上编进去的是 sm_75 80 86 90 100 120(torch.cuda.get_arch_list()), 最低 7.5 = RTX 20 / GTX 16
# 系统: 省显存用的 comfy-aimdo 只写了支持 Windows 11(内部版本 22000 起), Windows 10 一律算没实测
DRIVER,ARCH,WIN11=580,7.5,22000
NEED='录动作至少要 12GB 显存的 NVIDIA 显卡（RTX 20 系或更新）和 32GB 内存。'; CLOUD='推荐使用【布丁云】云端 H3 渲染（无需本地高配显卡，也不用下载约 37GB 模型），请先查询布丁点余额与预估点数，确认后再开始。'
OLD=re.compile(r'(?i)\b(GTX ?(TITAN|[4-9]\d\d|10\d\d)|GT ?\d{3,4}|MX ?[123]\d\d|TITAN (?!RTX)\w|Tesla [CKMPV]\d|Quadro ([KMP]\d|G[PV]100|\d{3,4})|NVS)')      # 老架构的名字, 驱动太老报不出架构时用
class _M(ctypes.Structure): _fields_=[('l',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in('tp','ap','tc','ac','tv','av','ax')]
def _mem(): m=_M(); m.l=ctypes.sizeof(_M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)); return m
def _sim():
    """只给测试用. XGY_模拟显卡 = 名字,显存GB,内存GB(显存 0 = 没有 N 卡), 或 JSON:
    {"显卡":[{"名","显存","驱动","架构","编号"}],"别的显卡":["AMD …"],"没驱动":"NVIDIA …","内存":32,"虚拟":48,"硬盘":200,"系统":26100}"""
    s=os.environ.get('XGY_模拟显卡','').strip()
    if not s or s[0]=='{': return json.loads(s) if s else None
    n,v,r=s.split(','); return dict(显卡=[dict(名=n,显存=float(v))] if float(v) else [],内存=float(r))
def free(): m=_mem(); return m.ap/2**30,m.ac/2**30      # 可用物理, 可用提交
def installed():
    """装了多少内存(GB). Windows 显示的会少一点(核显和硬件留走一部分), 按装的算, 32GB 的电脑才不会被当成 31"""
    m=_sim()
    if m: return float(m['内存'])
    q=ctypes.c_ulonglong(); v=_mem().tp/2**30; ok=ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(q)); return max(v,q.value/2**20) if ok else v
def total(): m=_mem(); return installed(),m.tc/2**30      # 内存, 虚拟内存上限(含物理内存)
def commit_max():
    """虚拟内存上限最多能长到多少 GB. “系统管理的大小”会自己长大, 手动设死或关掉的不会"""
    m=_sim()
    if m: return float(m.get('虚拟',m['内存']+16))
    a=_mem(); ram,now=a.tp/2**30,a.tc/2**30; pf=0
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management') as h: L=winreg.QueryValueEx(h,'PagingFiles')[0]
    except OSError: return now
    for x in L:      # 如 c:\pagefile.sys 1024 8192(MB); 没有数字或是 0 0 就是系统管理
        q=x.split(); n=int(q[-1]) if len(q)>2 and q[-1].isdigit() else 0
        if n: pf+=n/1024; continue
        d=shutil.disk_usage((os.environ.get('SystemDrive','') if x[:1]=='?' else x[:2])+'\\'); pf+=min(ram*3,d.total/8/2**30,max(0,now-ram)+d.free/2**30-2)      # 系统管理的上限: 内存的 3 倍, 且不超过盘的 1/8
    return max(now,ram+pf)
# ---------- 显卡 ----------
class 卡(NamedTuple):
    名:str; 显存:float; 已用:float; 驱动:str; 架构:float|None=None; 编号:str=''; 序:int=0      # 显存 GB; 编号 = UUID; 序 = nvidia-smi 的顺序
def short(n): return re.sub(r'^(NVIDIA )?(GeForce )?','',n)
def _num(x):
    try: return float(x)
    except ValueError: return 0.
def _pci():
    """插着的显卡 [(是不是 N 卡, 名字, 驱动装没装好, 显存GB, 驱动版本)], 从系统登记里读. 不要管理员权限"""
    G='{4d36e968-e325-11ce-bfc1-08002be10318}'; c=ctypes.windll.cfgmgr32; n=ctypes.c_ulong(); o=[]; K=winreg.HKEY_LOCAL_MACHINE; B='SYSTEM\\CurrentControlSet\\'
    if c.CM_Get_Device_ID_List_SizeW(ctypes.byref(n),G,0x300): return o      # 0x300 = 只要这一类、只要现在插着的
    b=ctypes.create_unicode_buffer(n.value); c.CM_Get_Device_ID_ListW(G,b,n.value,0x300)
    def q(k,v):
        try:
            with winreg.OpenKey(K,k) as h: return winreg.QueryValueEx(h,v)[0]
        except OSError: return ''
    for i in b[:n.value].split('\0'):
        if not i.upper().startswith('PCI\\'): continue      # 远程桌面之类的虚拟显示器不算
        e=B+'Enum\\'+i; k=B+'Control\\Class\\'+str(q(e,'Driver')); v=str(q(k,'DriverVersion')).replace('.',''); nv='VEN_10DE' in i.upper(); g=q(k,'HardwareInformation.qwMemorySize'); o.append((nv,str(q(e,'DeviceDesc')).split(';')[-1],q(e,'Service')=='nvlddmkm',g/2**30 if isinstance(g,int) else 0,f'{v[-5:-2]}.{v[-2:]}'))
    return o
FIELD=['index','uuid','name','memory.total','memory.used','driver_version','compute_cap']
def _smi():
    a=[shutil.which('nvidia-smi'),Path(os.environ.get('SystemRoot',''))/'System32/nvidia-smi.exe',Path(os.environ.get('ProgramFiles',''))/'NVIDIA Corporation/NVSMI/nvidia-smi.exe']      # 老驱动放在 NVSMI 里
    return next((str(x) for x in a if x and Path(x).is_file()),None)
def gpu():
    """所有 N 卡 [卡]"""
    m=_sim()
    if m: return [卡(x['名'],float(x['显存']),0.,str(x.get('驱动','')),x.get('架构'),x.get('编号',''),i) for i,x in enumerate(m['显卡'])]
    s=_smi(); o=[]
    for f in(FIELD,FIELD[:-1]) if s else []:      # 老驱动不认识 compute_cap, 问了会整个报错, 去掉再问一次
        try: t=subprocess.run([s,'--query-gpu='+','.join(f),'--format=csv,noheader,nounits'],capture_output=True,text=True,errors='replace',timeout=20,creationflags=0x08000000).stdout
        except (OSError,subprocess.TimeoutExpired): break
        for l in t.splitlines():
            x=[y.strip() for y in l.split(',')]
            if len(x)==len(f) and x[0].isdigit(): d=dict(zip(f,x)); o.append(卡(d['name'],_num(d['memory.total'])/1024,_num(d['memory.used'])/1024,d['driver_version'],_num(d.get('compute_cap','')) or None,d['uuid'],int(d['index'])))
        if o: return o
    return [卡(n,g,0.,d,None,'',i) for i,(nv,n,ok,g,d) in enumerate(x for x in _pci() if x[0]) if ok and g]      # nvidia-smi 用不了时按系统登记的算
def modern(c): return c.架构>=ARCH if c.架构 else not OLD.search(c.名)
def tiers(): return jload(ENG/'模板/档位.json')['档位']
def pick():
    """多张卡时用哪一张: 先看架构还支不支持, 再看显存够哪一档, 同一档选架构新的. 配置.json 的“显卡”可以点名(名字的一部分或编号)"""
    L=gpu(); w=val('显卡'); T=tiers()
    if w: L=[c for c in L if w.lower() in c.名.lower() or c.编号.lower()==w.lower()] or L
    return max(L,key=lambda c:(modern(c),sum(c.显存>=t['显存至少'] for t in T),c.架构 or 0,c.显存),default=None)
def card_env():
    """起后端时要带上的环境变量, 只让它看见选中的那张卡. 用 UUID 认: nvidia-smi 按插槽排, CUDA 默认把快的排前面, 两边的编号对不上.
    出处 https://docs.nvidia.com/cuda/cuda-programming-guide/05-appendices/environment-variables.html . 不要再给 ComfyUI 传 --cuda-device, 它会盖掉这里"""
    c=pick(); return dict(CUDA_DEVICE_ORDER='PCI_BUS_ID',CUDA_VISIBLE_DEVICES=c.编号 or str(c.序)) if c else {}
def tier(c=None):
    """用哪一档设置; 不够跑返回 None"""
    T=tiers(); w=val('档位')
    if w:
        t=[x for x in T if x['名']==w]
        if not t: raise 人话('配置.json 的“档位”写错了，可选：自动、'+'、'.join(x['名'] for x in T))
        return t[0]
    c=c or pick(); r=installed(); return next((x for x in T if c and c.显存>=x['显存至少'] and r>=x['内存至少']),None)
# ---------- 结论 ----------
def logs():
    """这台电脑录成过的段, 每段实际几秒(三步加起来, 再加起停后端约 50 秒). 新的在前"""
    o=[]
    for f in sorted(WORK.glob('*/录制记录.jsonl'),key=lambda x:-x.stat().st_mtime)[:3]:
        S={}
        for l in f.read_text('utf-8').splitlines():
            try: d=json.loads(l); S.setdefault((d['段'],d['种子']),{})[d['步骤']]=d['秒']
            except (ValueError,KeyError): pass
        o+=[sum(x.values())+50 for x in S.values() if len(x)==3][::-1]
    return o
def pace(t=None,tested=None):
    """每段几秒 [少,多]: 这台电脑录过就用自己的; 同档实测过用实测的; 都没有返回 None"""
    q=sorted(logs()[:40])
    if q: return [q[len(q)//2]]*2
    if t is None: c=pick(); t=tier(c); tested=t and _tested(c,t)
    return list(t['每段秒']) if t and tested else None
def eta(n=None,s=None):
    """n 段大约多久, 给玩家看的一句话. 没把握就直说. 不知道是哪个职业(None)按 27 段算, 话里说明是一般情况"""
    s=s or pace()
    if not s: return '要多久还没测过，录完第一段就知道'
    r=lambda a,b,u:f'{a:g}{u}' if a==b else f'{a:g}–{b:g}{u}'; so='一共' if n else '一套一般'; n=n or 27; m=[max(1,round(x/60)) for x in s]; h=[n*x/60 for x in s]
    return f'每段约 {r(*m," 分钟")}，{so} {n} 段，约 '+(r(*(max(5,round(x/5)*5) for x in h),' 分钟') if h[1]<50 else r(*(max(.5,round(x/30)/2) for x in h),' 小时'))
def _tested(c,t): return bool(t['实测'] and any(re.search(re.escape(k)+r'[5-9]0(?!\d)',c.名) for k in t.get('实测系列',[])) and 'laptop' not in c.名.lower() and build()>=WIN11)
def build(): m=_sim(); return (m or {}).get('系统') or (WIN11 if m else sys.getwindowsversion().build)
def fixes(c=None,t=None):
    """能修的问题 [{问题, 怎么修, 先修}]. 先修=录动作之前必须处理. 这些都不算“不够”"""
    o=[]; r,v=installed(),commit_max(); d=re.match(r'\d+',c.驱动) if c else None
    if d and int(d[0])<DRIVER: o.append(dict(问题=f'显卡驱动太旧（{c.驱动}，要 {DRIVER} 或更新）',怎么修='用 NVIDIA App 或到 NVIDIA 官网更新显卡驱动，重启电脑',先修=True))
    if t and v<r+6: o.append(dict(问题=f'虚拟内存太小（和内存合计最多 {v:.0f}GB，要 {r+8:.0f}GB 以上）',怎么修='Windows 设置里搜“高级系统设置”→ 性能“设置”→ 高级 → 虚拟内存“更改”，勾选“自动管理所有驱动器的分页文件大小”，重启电脑',先修=v<40))
    return o
def report(n=None):
    """判断的全部内容: 结论 够/未实测/不够, 文字, 卡, 档, 内存, 实测, 每段秒, 能修. n: 这个职业有几段"""
    c=pick(); r=installed(); t=tier(c); o=dict(卡=c,档=t,内存=r,实测=False,每段秒=None,能修=[]); m=_sim(); say=lambda k,s:dict(o,结论=k,文字=s)
    if not c:
        P=[(False,a,False,0,'') for a in m.get('别的显卡',[])]+([(True,m['没驱动'],False,0,'')] if m.get('没驱动') else []) if m else _pci(); nv=[a for a in P if a[0]]; ot='、'.join(dict.fromkeys(a[1] for a in P if not a[0]))
        if nv: o['能修']=[dict(问题='NVIDIA 显卡的驱动没装好',怎么修='到 NVIDIA 官网下载安装显卡驱动，重启电脑后再判断一次',先修=True)]; return say('不够','电脑里有 NVIDIA 显卡，但驱动没装好，现在用不了它，本机录不了动作。'+CLOUD+'想本地录制就先装好显卡驱动，重启后再判断一次。')
        return say('不够','没有找到 NVIDIA 显卡'+(f'（这台电脑是 {ot}）' if ot else '')+'。'+NEED+CLOUD)
    s=short(c.名); g=f'{c.显存:.0f}GB'; o['实测']=ok=bool(t and _tested(c,t))
    if not modern(c): return say('不够',f'你的显卡是 {s}（显存 {g}），型号太老，本机录动作用的软件不支持它。{NEED}{CLOUD}')
    if not t: return say('不够',(f'你的显卡 {s}（显存 {g}）够用，但内存只有 {r:.0f}GB。' if c.显存>=min(y['显存至少'] for y in tiers()) else f'你的显卡是 {s}，显存 {g}。')+NEED+CLOUD)
    did=logs(); o['每段秒']=y=pace(t,ok); o['能修']=x=fixes(c,t); w=f'你的显卡是 {s}（显存 {g}），内存 {r:.0f}GB，'; end=''.join(f'录之前要先处理：{z["问题"]}。' for z in x if z['先修'])
    if ok: return say('够',w+f'可以录动作，同一档的电脑实测过。{eta(n,y)}。'+end)
    if did: return say('够',w+f'可以录动作，这台电脑已经录成过 {len(did)} 段。{eta(n,y)}。'+end)
    return say('未实测',w+'达到要求，但'+('没在 Windows 10 上实测过' if build()<WIN11 else '这种配置还没实测过')+'。先录一段试，成功再继续，不成功也可以改用【布丁云】云端渲染。'+end)
def verdict(): x=report(); return x['结论'],x['文字']
# ---------- 重活锁: 同一时间只有一个重活 ----------
LOCK=WORK/'重活.lock'; LOW=[99,99]; own=False
def alive(q):
    """这个进程还在不在"""
    k=ctypes.WinDLL('kernel32',use_last_error=True); k.OpenProcess.restype=ctypes.c_void_p; h=k.OpenProcess(0x1000,False,int(q)); n=ctypes.c_ulong()
    if not h: return ctypes.get_last_error()==5      # 5 = 在, 但不让看
    try: return bool(k.GetExitCodeProcess(ctypes.c_void_p(h),ctypes.byref(n))) and n.value==259
    finally: k.CloseHandle(ctypes.c_void_p(h))
def holder():
    try: d=json.loads(LOCK.read_text('utf-8')); return d if alive(d['pid']) else None
    except (OSError,ValueError,KeyError): return None
def take(name,pids):
    """内存够才拿锁, 拿到后起看门狗: 低于下限就结束 pids 里的后端和本进程(退出码 3)"""
    global own
    t=tier()
    if not t or not val('档位') and verdict()[0]=='不够': raise 人话(verdict()[1])
    if holder(): raise 人话(f'已经有一个重活在跑（{holder()["name"]}）。等它做完，或运行：新工艺.cmd 暂停')
    LOCK.unlink(missing_ok=True); f=free(); n=t['启动要求']
    if f[0]<n[0] or f[1]<n[1]: raise 人话(f'内存不够，没有启动：现在可用物理内存 {f[0]:.1f}GB、可提交 {f[1]:.1f}GB，需要 {n[0]} / {n[1]}GB。关掉一些程序（浏览器、游戏、直播软件）再试。')
    LOCK.parent.mkdir(parents=True,exist_ok=True)
    try: fd=os.open(LOCK,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError: raise 人话('另一个重活刚刚启动，等它做完。')
    os.write(fd,json.dumps(dict(pid=os.getpid(),name=name)).encode()); os.close(fd); own=True; atexit.register(release); lo=t['看门狗下限']
    def w():
        while own:
            a,c=free(); LOW[0]=min(LOW[0],a); LOW[1]=min(LOW[1],c)
            if a<lo[0] or c<lo[1]:
                print(f'看门狗：可用内存只剩 {a:.1f}/{c:.1f} GB，低于下限 {lo[0]}/{lo[1]}，已停下保护电脑',flush=True)
                for q in list(pids): subprocess.run(['taskkill','/F','/T','/PID',str(q)],capture_output=True,creationflags=0x08000000)
                release(); os._exit(3)
            time.sleep(.3)
    threading.Thread(target=w,daemon=True).start(); return t
def release():
    global own
    if own: own=False; LOCK.unlink(missing_ok=True)
