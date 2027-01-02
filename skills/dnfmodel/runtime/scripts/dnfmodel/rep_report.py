"""Self-contained frame coverage explorer. The report never fetches files or opens the client."""
from __future__ import annotations

import json


def write_report(stage, report):
    # Keep the full resource index in index.json only. Inlining thousands of IMG paths makes
    # the viewer expensive on machines with limited RAM and adds no frame-level information.
    fields = ("role", "body", "shared_with", "frame_count", "recordings", "readable", "with_pose",
              "placeholders", "placeholder_paths", "errors", "observed", "automatic", "fallback", "unassigned")
    roles = [{k: r[k] for k in fields if k in r} for r in report["roles"]]
    data = json.dumps(roles, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    # The JSON is a script data block. Keep filenames and error messages from closing the element.
    data = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    path = stage / "index.html"
    path.write_text(_PAGE.replace("__ROLES__", data), encoding="utf-8")
    return path


_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>DNFModel · 角色动作覆盖图</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f8;color:#19283a;font:14px/1.6 system-ui,"Microsoft YaHei",sans-serif;
font-variant-numeric:tabular-nums;--blue:#1955bb;--auto:#087258;--old:#875312;--gap:#b93545}
main{max-width:1350px;padding:28px;margin:auto}header,.line{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,.spread{justify-content:space-between}.muted,small,p{color:#5a687a}small{font-size:12px}
h1,h2,h3,p{margin:0}h1{font-size:27px}h2{font-size:23px}h3{font-size:16px}
.brand{font-weight:700;letter-spacing:2px;color:var(--blue);font-size:12px}
#totals{display:flex;flex-wrap:wrap;gap:8px 30px}b.big{font-size:23px;display:block;line-height:1.3}
.layout{display:grid;grid-template-columns:204px minmax(0,1fr);gap:18px;margin:20px 0}
aside,section{background:white;border:1px solid #dfe5ed;border-radius:14px;padding:18px;min-width:0}
section+section{margin-top:16px}aside{align-self:start;padding:12px}
button,input,select{font:inherit;color:inherit;background:white;border:1px solid #d5dfeb;border-radius:7px;padding:6px 10px}
button,summary,select{cursor:pointer}button:hover,button:focus-visible,input:focus,select:focus{outline:2px solid var(--blue)}
nav button{text-align:left;width:100%;border-color:transparent;padding:6px 9px;margin-top:2px}
button[aria-pressed=true]{background:#eaf1ff;border-color:#aec9fd;color:#123d86}
nav .line{gap:3px}nav small{font-size:11px}.bar{display:flex;height:4px;overflow:hidden;border-radius:6px;margin:4px 0 1px}
.bar i{background:var(--auto)}.bar i.old{background:#e0a33e}.bar i.gap{background:#e75e70}
.label{font-size:12px;display:inline-block;padding:2px 7px;border-radius:5px;background:#edf1f8;color:#506078}
.auto{color:var(--auto);background:#d9f3e9}.old{color:var(--old);background:#fff0d2}.gap{color:var(--gap);background:#ffe3e6}
#legend{gap:6px}#legend span{font-size:13px;padding:4px 8px;border-radius:5px;font-weight:600}
#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(30px,1fr));gap:3px;margin:14px 0}
#grid button{border:0;padding:5px 0;border-radius:4px;font:12px/1.3 ui-monospace,monospace}
#grid button:hover,#grid button:focus-visible,#grid button.on{outline:2px solid var(--blue);outline-offset:-1px}
#grid button.on{background:var(--blue);color:white}
#inspect{overflow-wrap:anywhere;background:#f2f6fd;padding:10px 12px;border-radius:7px;min-height:46px}
#inspect strong{color:var(--blue)}#stats{margin:6px 0 12px}details{margin-top:10px}#errors{overflow-wrap:anywhere;color:var(--gap)}
.tools{margin:12px 0;gap:8px}.tools input{min-width:120px;flex:1}
#rows{overflow:auto;max-height:525px}table{border-collapse:collapse;width:100%;text-align:left;font-size:13px}
th{position:sticky;top:0;background:#f4f6fa;color:#53627a;white-space:nowrap}th,td{padding:9px;border-bottom:1px solid #e8edf3}
td{vertical-align:top;overflow-wrap:anywhere}td:first-child{width:33%}td:nth-child(2){width:16%}
td small{display:block}td button{padding:1px 5px;min-width:29px;margin:1px;font-size:12px}
td button.fresh{color:var(--auto);background:#edfaf5;border-color:#afe4cf}
.hint{font-size:12px;margin:8px 0}.empty{padding:16px;color:#63728a}
@media(max-width:820px){main{padding:12px}.layout{display:block}aside{margin-bottom:12px}nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));max-height:170px;overflow:auto}
section{padding:12px}#totals{gap:12px}table{min-width:600px}h1{font-size:23px}}
</style>
<main>
<header><div><div class="brand">DNFMODEL　/　REP</div><h1>角色动作覆盖图</h1></div><div id="totals"></div></header>
<p class="hint">同一骨架的已见帧取并集，切换职业后单独查看各自的录像。单帧定格等仅供参考的片段计入已见帧，不参与自动选段。完整技能演出和装备贴合度仍需复核。</p>
<div class="layout">
<aside><div class="line spread"><b>职业</b><small>录像已见 / 原版</small></div><nav id="roles" aria-label="职业"></nav></aside>
<div><section>
<div class="line spread"><div class="line"><h2 id="role"></h2><span id="body" class="label"></span></div><div id="legend" class="line"></div></div>
<p id="stats"></p>
<div class="line spread"><h3>原版帧位</h3><small>从 0 编号 · 悬停预览，点击筛出包含该帧的动作段</small></div>
<div id="grid"></div>
<div id="inspect"></div>
<details id="issues"><summary id="summary"></summary><div id="errors"></div></details>
</section>
<section>
<div class="line spread"><h3>参考片选段</h3><span id="shown" class="muted"></span></div>
<div class="line tools">
<input id="search" type="search" placeholder="查技能名、录像文件或手标段名" aria-label="搜索动作段">
<select id="filter" aria-label="过滤来源">
<option value="">全部来源</option><option value="auto">录像选段</option><option value="base">普通版</option>
<option value="vp1">VP1</option><option value="vp2">VP2</option><option value="old">手标补位</option><option value="gap">待补</option>
</select><button id="reset">清除筛选</button>
</div>
<p class="hint">同一帧可在多个段落出现。浅绿色数字标记该录像段新覆盖的帧，时间为录像原始毫秒。手标仅列需要补齐的帧位。</p>
<div id="rows"><table><thead><tr><th>来源 / 选段</th><th>原始区间</th><th>动作顺序与复核提示</th></tr></thead><tbody id="list"></tbody></table></div>
</section></div></div>
<p class="hint">同一职业、技能和版本优先使用国服专属录像。占位文件、缺失资源与解析失败均不可用作动作证据。此页只读，未上传或提交录制。</p>
</main>
<script id="data" type="application/json">__ROLES__</script>
<script>
"use strict";
const roles=JSON.parse(document.getElementById('data').textContent);
const el=id=>document.getElementById(id);
function add(parent,tag,text,cls=''){
  const n=document.createElement(tag); n.className=cls; n.textContent=text; parent.append(n); return n;
}
const kinds={auto:'录像选段',old:'手标补位',gap:'待补'};
const versions={base:'普通版',vp1:'VP1',vp2:'VP2'};
const bodies=new Map();
for(const r of roles){
  if(!bodies.has(r.body)) bodies.set(r.body,{n:0,seen:new Set()});
  const b=bodies.get(r.body); b.n=Math.max(b.n,r.frame_count);
  r.observed.forEach(f=>b.seen.add(f));
}
let seen=0, total=0;
for(const b of bodies.values()){seen+=b.seen.size; total+=b.n}
const stats=[
  ['职业 / 骨架',roles.length+' / '+bodies.size],
  ['优选后录像条目',roles.reduce((n,r)=>n+r.recordings,0)],
  ['含本体姿势',roles.reduce((n,r)=>n+r.with_pose,0)],
  ['骨架已见帧 / 总帧',seen+' / '+total]
];
for(const [label,n] of stats){
  const span=add(el('totals'),'div','');add(span,'b',n,'big');add(span,'small',label);
}
function sources(r){
  const result=Array(r.frame_count).fill('gap');
  for(const s of r.fallback) for(const f of s.frames) result[f]='old';
  for(const s of r.automatic) for(const f of s.frames) result[f]='auto';
  return result;
}
let segments=[], picked=null, colors=[];
const count=(arr,k)=>arr.filter(x=>x===k).length;
function name(s){
  return s.kind==='auto'?(s.title||s.stem)+' · '+versions[s.variant]+(s.cn?' CN':'')+' · 段 '+s.index:s.name;
}
function range(s){return s.kind==='auto'?s.start_ms+'–'+s.end_ms:'—'}
function inspect(f){
  const box=el('inspect');box.replaceChildren();
  if(f===null){box.textContent='选择帧格，查看录像来源与原始时间。';return}
  const parts=segments.filter(s=>s.frames.includes(f));
  add(box,'strong','#'+f+' · '+kinds[colors[f]]);
  if(colors[f]==='gap'){add(box,'span','　暂无可复用的动作段，请回查本职业原版。');return}
  for(const s of parts.slice(0,3)){
    add(box,'div',name(s)+(s.kind==='auto'?'　'+range(s)+' ms　'+s.path:''));
  }
  if(parts.length>3)add(box,'small','另有 '+(parts.length-3)+' 个动作段，点击帧格查看。');
}
function pick(f){
  el('search').value='';el('filter').value='';picked=f;inspect(f);
  Array.from(el('grid').children).forEach((b,i)=>b.classList.toggle('on',i===f));
  show();
}
function show(){
  const q=el('search').value.trim().toLowerCase(), kind=el('filter').value;
  const list=el('list');list.replaceChildren();el('rows').scrollTop=0;
  let n=0;
  for(const s of segments){
    if(picked!==null&&!s.frames.includes(picked))continue;
    if(kind&&s.kind!==kind&&s.variant!==kind)continue;
    if(q&&!(name(s)+' '+(s.path||'')).toLowerCase().includes(q))continue;
    const tr=add(list,'tr',''), title=add(tr,'td','');n++;
    add(title,'span',name(s),'label '+s.kind);
    if(s.path)add(title,'small',s.path);
    add(tr,'td',range(s));
    const poses=add(tr,'td','');
    for(const f of s.frames){
      const b=add(poses,'button',f,s.new_frames?.includes(f)?'fresh':'');
      b.onclick=()=>pick(f===picked?null:f);
    }
    if(s.flags?.length)add(poses,'small',s.flags.join(' · '));
  }
  el('shown').textContent=(picked!==null?'已选 #'+picked+'　':'')+n+' / '+segments.length+' 项';
  if(!n)add(add(list,'tr',''),'td','没有匹配项，请清除筛选。','empty').colSpan=3;
}
function choose(index){
  const r=roles[index];
  Array.from(el('roles').children).forEach((b,i)=>b.setAttribute('aria-pressed',String(index===i)));
  el('role').textContent=r.role;
  el('body').textContent='骨架 '+r.body+(r.shared_with.length?' · 与'+r.shared_with.join('、')+'共用':'');
  el('stats').textContent='共 '+r.recordings+' 条录像条目，'+r.readable+' 条可读，'+r.with_pose+' 条含本体姿势，'+r.placeholders+' 条占位。'+
    '　本职业已见 '+r.observed.length+' / '+r.frame_count+' 帧。';
  segments=[...r.automatic.map(s=>({...s,kind:'auto'})),...r.fallback.map(s=>({...s,kind:'old'}))];
  if(r.unassigned.length)segments.push({kind:'gap',name:'待补帧位',frames:r.unassigned});
  colors=sources(r);
  const grid=el('grid'), legend=el('legend');grid.replaceChildren();legend.replaceChildren();
  for(const [k,v] of Object.entries(kinds))add(legend,'span',v+' '+count(colors,k)+' 帧',k);
  colors.forEach((k,f)=>{
    const b=add(grid,'button',f,k);b.setAttribute('aria-label','#'+f+' '+kinds[k]);
    b.onmouseenter=b.onfocus=()=>inspect(f);b.onmouseleave=b.onblur=()=>inspect(picked);
    b.onclick=()=>pick(f===picked?null:f);
  });
  const blanks=r.placeholder_paths||[];
  el('issues').hidden=!r.errors.length&&!blanks.length;el('issues').open=false;
  el('summary').textContent='查看占位与读取异常（'+(blanks.length+r.errors.length)+'）';
  el('errors').replaceChildren();
  for(const p of blanks)add(el('errors'),'div',p+'　占位文件');
  for(const e of r.errors)add(el('errors'),'div',e.path+'　'+e.error);
  pick(null);
}
roles.forEach((r,i)=>{
  const btn=add(el('roles'),'button',''), line=add(btn,'div','','line spread');
  add(line,'b',r.role);add(line,'small',r.observed.length+' / '+r.frame_count);
  const bar=add(btn,'div','','bar'), src=sources(r);
  for(const k of Object.keys(kinds))add(bar,'i','',k).style.flex=String(count(src,k));
  btn.onclick=()=>choose(i);
});
el('search').oninput=el('filter').onchange=show;
el('reset').onclick=()=>pick(null);
if(roles.length)choose(0);else el('stats').textContent='没有可分析的录像，请核对客户端。';
</script>
</html>"""
