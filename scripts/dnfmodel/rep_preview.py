"""Local comparison of recorded pose timing and the retimed MiniMax reference."""
from __future__ import annotations

import json
import re
from html import escape
from pathlib import Path
from string import Template

from .common import UserError


def write_preview(stage, meta):
    """Write a standalone player next to its PNG/MP4. No server or browser storage needed."""
    board, motion = meta["board"], meta["motion"]
    for file, ext in ((board, "png"), (motion, "mp4")):
        if not re.fullmatch(r"[A-Za-z0-9_-]+\." + ext, file):
            raise UserError("动作预览只能读取本段生成的图板和视频。")
    frames, runs, spans = meta["frames"], meta["runs"], meta["spans"]
    first, fps = int(meta.get("first", 2)), int(meta["fps"])
    if not frames or len(runs) != len(frames) or first < 0 or len(spans) < first + len(runs) or fps <= 0:
        raise UserError("姿势数与本段时间表不一致。")
    rows = []
    for i, run in enumerate(runs):
        frame, start, end = map(int, spans[first+i])
        t0, t1 = int(run["start_ms"]), int(run["end_ms"])
        if frame != frames[i] or frame != run["frame"] or start >= end or t0 > t1:
            raise UserError("原版与控制片姿势不对应，请检查分段。")
        # Identical poses share a tile in boards made with early versions of control_pose.
        rows.append(dict(frame=frame, tile=frames.index(frame), t0=t0, t1=t1, start=start, end=end))

    rep = meta["replay"]
    title = " · ".join((meta["role"], rep.get("title") or rep["stem"],
                       "普通版" if rep["variant"] == "base" else rep["variant"].upper()))
    if rep.get("cn"):
        title += " · 国服"
    notes = "　".join(str(s) for s in meta.get("flags", []) if s)
    effects = []
    for row in rows:
        active = {}
        for call in meta.get("effect_calls", ()):
            if any(b >= row["t0"] and a < row["t1"] for a, b in call["intervals_ms"]):
                active.setdefault(call["img"], set()).add(call["frame"])
        effects.append("<br>".join(
            f'<span title="{escape(path)}">{escape(path.rsplit("/", 1)[-1])}　'
            + ", ".join(map(str, sorted(int(n) for n in slots))) + "</span>"
            for path, slots in sorted(active.items())) or "该区间暂无可确认的特效绘制记录。")
    # Only validated numbers reach JavaScript. Any text from the client stays in escaped HTML.
    cfg = dict(rows=rows, fps=fps, w=int(meta["w"])*int(meta["rz"]), h=int(meta["h"])*int(meta["rz"]))
    page = _PAGE.substitute(title=escape(title), path=escape(rep["path"]), name=escape(meta["name"]),
                            effects="".join(f"<div hidden>{s}</div>" for s in effects),
                            board=board, motion=motion, cfg=json.dumps(cfg, separators=(",", ":")),
                            count=len(rows), duration=sum(r["t1"]-r["t0"] for r in rows),
                            seconds=f"{int(meta['T'])/fps:.2f}", fps=fps, intro=rows[0]["start"],
                            note=f'<p class="note">{escape(notes)}</p>' if notes else "")
    target = Path(stage) / "preview.html"
    target.write_text(page, encoding="utf-8")
    return target


_PAGE = Template("""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; media-src 'self' file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>$title · 动作复核</title>
<style>
*{box-sizing:border-box}
body{margin:auto;max-width:1120px;padding:24px;color:#e8eff6;background:#10161f;
font:15px/1.55 system-ui,"Microsoft Yahei",sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
header,.bar,footer{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px}
small,footer,p{color:#afbece;font-size:14px}small{letter-spacing:.08em}h1{font-size:clamp(22px,3vw,32px);margin:6px 0}
h2{font-size:17px;margin:0}a{color:#b7cde5;text-underline-offset:4px}
p{margin:6px 0 14px}.note{color:#fbd089}section{display:grid;grid-template-columns:1fr 1fr;gap:16px}
article{border-radius:14px;background:#1a2432;padding:14px;min-width:0}
.rep{color:#75efcb}.model{color:#a7baff}.stage{margin:10px 0;background:#808080;display:grid;place-items:center;
height:clamp(220px,40vh,440px);border-radius:7px;overflow:hidden}
canvas,video{display:block;height:100%;width:100%;object-fit:contain;min-height:0;image-rendering:pixelated}
.stage>*{grid-area:1/1;max-height:inherit;min-width:0}.stage{grid-template-rows:100%;grid-template-columns:100%}
nav{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:18px 0 8px}
button{font:inherit;color:inherit;background:#212e41;border:1px solid #3c5067;border-radius:8px;padding:7px 15px;cursor:pointer}
button:hover{background:#304462}button:focus-visible{outline:3px solid #fff;outline-offset:2px}
#play{background:#75efcb;color:#10281f;font-weight:bold;min-width:94px}
#rail{display:grid;grid-template-columns:repeat($count,minmax(86px,1fr));gap:6px;overflow:auto;padding:5px}
#rail button{padding:5px 4px;font-size:13px;border-top:3px solid transparent;border-bottom:3px solid transparent}
#rail canvas{height:78px;border-radius:3px;background:#808080;margin:4px 0}
#rail .left{border-top-color:#75efcb}#rail .right{border-bottom-color:#a7baff}
#rail span{display:block}footer{margin-top:22px;padding-top:14px;border-top:1px solid #32445b}
@media(max-width:650px){body{padding:12px}section{gap:6px}article{padding:8px}.stage{height:28vh}h2{font-size:15px}.bar{font-size:13px}button{padding:6px 9px}}
</style></head><body>
<header><small>DNFMODEL　/　角色动作复核</small><small>$name　·　$count 个姿势</small></header>
<h1>$title</h1>
<p>左侧按录像停留时长重放默认装扮，不含场景、角色位移和技能特效。右侧按模型节拍播放，开头 $intro 帧用于待机和预热。</p>
<section>
<article><div class="bar rep"><h2>原版姿势</h2><span>$duration ms</span></div>
<div class="stage"><canvas id="original" aria-label="录像动作"></canvas></div>
<div class="bar"><b id="source"></b><span id="sourceTime"></span></div></article>
<article><div class="bar model"><h2>MiniMax 控制片</h2><span>$seconds s　·　$fps fps</span></div>
<div class="stage"><video id="video" muted loop playsinline preload="auto" src="$motion"></video></div>
<div class="bar"><b id="target"></b><span id="targetTime"></span></div></article>
</section>
<nav><button id="play">循环播放</button><button id="reset">从头播放</button>
<button id="prev">← 上一姿势</button><button id="next">下一姿势 →</button></nav>
<p>两侧独立循环。点选下方姿势可暂停对齐。<span class="rep">上沿对应原版</span>，<span class="model">下沿对应控制片</span>。时间范围不含结束点。</p>
<div id="rail" aria-label="逐姿势对照"></div>
<details><summary>查看左侧姿势期间的特效 IMG 和帧号</summary>
<p>只列已识别的绘制指令。悬停可看路径，点击姿势可暂停。是否被遮挡还需复核。</p>
<div id="fx">$effects</div></details>
<p id="status" role="status" class="note"></p>$note
<footer><span>$path</span><span><a href="$board">完整对照图</a>　<a href="$motion">单独看控制片</a></span></footer>
<img hidden id="board" src="$board" alt="">
<script>
'use strict';
const {rows,fps,w,h}=$cfg;
const el=id=>document.getElementById(id), video=el('video'), board=el('board'), items=[];
const offsets=rows.map(r=>r.t1-r.t0).reduce((a,t)=>[...a,a[a.length-1]+t],[0]);
const total=offsets[rows.length];
let start=0,elapsed=0,left=-1,right=-1,playing=false,animation;
function paint(canvas,r){
  canvas.width=w;canvas.height=h;
  canvas.getContext('2d').drawImage(board,r.tile*w,0,w,h,0,0,w,h);
}
function showLeft(i){
  if(left===i)return;
  left=i;
  const r=rows[i];
  paint(el('original'),r);
  Array.from(el('fx').children).forEach((item,n)=>item.hidden=n!==i);
  el('source').textContent='姿势 '+(i+1)+'　#'+r.frame;
  el('sourceTime').textContent=r.t0+' – '+r.t1+' ms';
  items.forEach((item,n)=>item.classList.toggle('left',i===n));
}
function showRight(i){
  if(right===i&&i>=0)return;
  right=i;
  const r=rows[i],intro=video.currentTime*fps<rows[0].start;
  el('target').textContent=r?'姿势 '+(i+1)+'　#'+r.frame:(intro?'待机与预热':'收尾');
  el('targetTime').textContent=r?r.start+' – '+r.end+' 帧':'';
  items.forEach((item,n)=>item.classList.toggle('right',i===n));
}
function tick(){
  if(!playing)return;
  if(total){
    elapsed=(performance.now()-start)%total;
    showLeft(rows.findIndex((_,i)=>elapsed<offsets[i+1]));
  }
  const f=video.currentTime*fps;
  showRight(rows.findIndex(r=>r.start<=f&&r.end>f));
  animation=requestAnimationFrame(tick);
}
function pause(){
  playing=false;cancelAnimationFrame(animation);video.pause();el('play').textContent='循环播放';
}
function play(){
  if(playing)return;
  playing=true;start=performance.now()-elapsed;el('play').textContent='暂停';el('status').textContent='';
  video.play().catch(error=>{
    if(error.name!=='AbortError'){
      pause();el('status').textContent='请点击循环播放，或用支持 MP4 的浏览器打开本页。';
    }
  });
  tick();
}
function jump(i){
  pause();i=(i+rows.length)%rows.length;
  elapsed=offsets[i];video.currentTime=(rows[i].start+.5)/fps;
  showLeft(i);showRight(i);
  items[i].scrollIntoView({block:'nearest',inline:'nearest'});
}
function init(){
  if(!board.naturalWidth||board.naturalWidth!==w*rows.length||board.naturalHeight!==2*h){
    el('status').textContent='对照图缺失或尺寸不符，请保留同目录中的原始图板。';return;
  }
  rows.forEach((r,i)=>{
    const item=document.createElement('button'),tile=document.createElement('canvas');
    item.textContent=(i+1)+' · #'+r.frame;
    paint(tile,r);item.append(tile);
    for(const [label,color] of [[(r.t1-r.t0)+' ms','rep'],[(r.end-r.start)+' 帧','model']]){
      const span=document.createElement('span');span.textContent=label;span.className=color;item.append(span);
    }
    item.onclick=()=>jump(i);el('rail').append(item);items.push(item);
  });
  el('play').onclick=()=>playing?pause():play();
  el('reset').onclick=()=>{elapsed=0;start=performance.now();video.currentTime=0;play()};
  el('prev').onclick=()=>jump(left-1);el('next').onclick=()=>jump(left+1);
  document.onkeydown=e=>{
    if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
    if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();jump(left+(e.key==='ArrowLeft'?-1:1))}
  };
  showLeft(0);showRight(-1);play();
}
if(board.complete)init();else board.onload=board.onerror=init;
</script></body></html>
""")
