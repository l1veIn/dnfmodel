// node design/rangiku_fslayer_v04/qa.cjs [--port=8800] [--slots=9,37,84,151]
// --project=rangiku_fslayer_pilot_v03 checks the pilot into a separate test folder.
// Read-only workbench GETs. Only the QA folder of v04 receives files.
const fs = require('node:fs')
const path = require('node:path')
const crypto = require('node:crypto')
const assert = require('node:assert/strict')
const {createCanvas, loadImage} = require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const {GIFEncoder, quantize, applyPalette} = require('../rangiku_fslayer_pilot/node_modules/gifenc')

const option = (key, fallback) => process.argv.slice(2).find(a => a.startsWith('--'+key+'='))?.split('=')[1] ?? fallback
const mainID = 'rangiku_fslayer_v04', project = option('project',mainID)
assert([mainID,'rangiku_fslayer_pilot_v02','rangiku_fslayer_pilot_v03'].includes(project), 'Unsupported project')
const base = 'http://127.0.0.1:'+Number(option('port',8800))+'/api/p/'+project+'/'
const highlights = option('slots','all')==='all'?null:option('slots','').split(',').map(Number)
const root = path.resolve(__dirname,'../..'), design = path.join(root,'design',project)
const output = path.join(root,'output',mainID,'qa',project === mainID ? '' : 'test-'+project)
const config = require(path.join(design,'patch.json'))
const clips = require(path.join(design,'clips.json')).clips
const size = config.canvas || 500
const slots = clips.flatMap(c => Array.from({length:c.end-c.start+1},(_,k)=>c.start+k)).sort((a,b)=>a-b)
const save = (name,data) => fs.writeFileSync(path.join(output,name),data)
const sha = data => crypto.createHash('sha256').update(data).digest('hex')
const pad = n => String(n).padStart(3,'0')
const context = canvas => canvas.getContext('2d')
const report = {project, title:config.title, rig:config.frames, slots, errors:[], review:[], boards:[], gifs:[], actions:[]}
const error = s => report.errors.push(s)

async function api(endpoint) {
  const response = await fetch(base+endpoint, {signal:AbortSignal.timeout(120000)})
  if (!response.ok) throw Error(endpoint+' HTTP '+response.status+' '+(await response.text()).slice(0,250))
  return response
}
async function atlas(u,side,weapon) {
  const v = side==='native' ? u.reference_version ?? u.version : u.version
  const q = new URLSearchParams({asset:'character',unit:u.id,side,weapon,v,box:u.box.join(',')})
  const image = await loadImage(Buffer.from(await (await api('atlas?'+q)).arrayBuffer()))
  const {cw,ch,cols,rows} = u.atlas
  assert.equal(image.width,cw*cols)
  assert.equal(image.height,ch*rows)
  const g = context(createCanvas(image.width,image.height))
  g.drawImage(image,0,0)
  return u.frames.map((_,k)=>g.getImageData(k%cols*cw,Math.floor(k/cols)*ch,cw,ch))
}
function bounds({width:w,height:h,data:d}) {
  let l=w,t=h,r=0,b=0
  for(let y=0,i=3;y<h;y++) for(let x=0;x<w;x++,i+=4) if(d[i]){
    if(x<l)l=x
    if(y<t)t=y
    if(x>=r)r=x+1
    if(y>=b)b=y+1
  }
  return r ? [l,t,r,b] : null
}
function world(box,u) {
  return box?.map((n,i)=>n+u.box[i%2]) ?? null
}

// Catch missing or empty PNGs before the review worker tries computing its crop.
async function preflight() {
  assert(slots.length && new Set(slots).size===slots.length && slots.every(s=>Number.isInteger(s)&&s>=0&&s<config.frames),
         'clips.json 缺少动作，或槽号重复、越界')
  if(project===mainID) {
    const missing=Array.from({length:config.frames},(_,k)=>k).filter(s=>!slots.includes(s))
    if(missing.length)error('动作未覆盖槽 '+missing.join(','))
  }
  const g=context(createCanvas(size,size)), hashes=new Map()
  for(const slot of slots){
    const filename=String(slot).padStart(4,'0')+'.png'
    const file=path.join(root,'output',config.out,'native_frames',filename)
    try {
      const png=fs.readFileSync(file), image=await loadImage(png)
      assert(image.width===size && image.height===size,'画布尺寸异常')
      g.clearRect(0,0,size,size)
      g.drawImage(image,0,0)
      const img=g.getImageData(0,0,size,size), box=bounds(img)
      assert(box,'全透明空帧')
      if(box.includes(0)||box.includes(size))report.review.push('#'+slot+' 轮廓触边')
      if(config.keep_frames?.frames.includes(slot)){
        const frozen=fs.readFileSync(path.join(root,config.keep_frames.from,filename))
        if(!png.equals(frozen))error('#'+slot+' 已通过帧与快照字节不同')
      }
      hashes.set(slot,{png:sha(png),pixels:sha(img.data)})
    } catch(e) {error('#'+slot+' '+e.message)}
  }
  return hashes
}

// Distances in native pixels. Skin colour is a hint, not proof of a hand.
function measure(bare,armed,point,checkHand) {
  const {width:w,height:h,data:a}=bare,b=armed.data
  let body=Infinity,skin=Infinity,equip=Infinity,changed=0,touch=false
  const [gx,gy]=point || [0,0]
  for(let y=0,i=0;y<h;y++)for(let x=0;x<w;x++,i+=4){
    const dist=(x-gx)**2+(y-gy)**2
    if(point && checkHand && a[i+3]>=96) {
      body=Math.min(body,dist)
      if(a[i]>110 && a[i]>a[i+2]+14 && a[i+1]>=a[i+2]-2)skin=Math.min(skin,dist)
    }
    if(a[i+3]===b[i+3] && Math.abs(a[i]-b[i])+Math.abs(a[i+1]-b[i+1])+Math.abs(a[i+2]-b[i+2])<12)continue
    changed++
    if(point)equip=Math.min(equip,dist)
    if(a[i+3] || (x>0&&a[i-1]) || (x+1<w&&a[i+7]) || (y>0&&a[i-4*w+3]) || (y+1<h&&a[i+4*w+3]))touch=true
  }
  const px = n=>Number.isFinite(n)?Math.round(Math.sqrt(n)*10)/10:null
  return {changed,touch,equip:px(equip),...(checkHand&&point?{body:px(body),skin:px(skin)}:{})}
}

const dark='#181f30', ink='#eaf0fc', pink='#ffb2c5', blue='#afd6ff'
function fill(g,color,x,y,w,h) {g.fillStyle=color;g.fillRect(x,y,w,h)}
function text(g,s,x,y,color=ink,px=15,max=900) {
  g.fillStyle=color; g.font='bold '+px+'px "Microsoft YaHei"'; g.fillText(s,x,y,max)
}
function drawCell(g,data,box,x,y,z) {
  const c=createCanvas(data.width,data.height)
  context(c).putImageData(data,0,0)
  const [l,t,r,b]=box
  g.imageSmoothingEnabled=false
  g.drawImage(c,l,t,r-l,b-t,x,y,(r-l)*z,(b-t)*z)
}
const columns=5, rows=5, tw=248, th=278, cap=columns*rows
let board, nTiles=0
function thumbnail(data,row) {
  const k=nTiles%cap, x=k%columns*tw, y=56+Math.floor(k/columns)*th
  if(!k) {
    board=createCanvas(tw*columns,56+th*Math.ceil(Math.min(cap,slots.length-nTiles)/columns))
    const g=context(board)
    fill(g,dark,0,0,board.width,board.height)
    text(g,config.title,16,35,pink,21,620)
    text(g,report.equipment+'   /   按帧适配   ·   # 槽号   ·   黄字待复核',665,34,ink,16)
    text(g,String(1+Math.floor(nTiles/cap))+' / '+Math.ceil(slots.length/cap),1140,34,blue,17)
  }
  const g=context(board), box=bounds(data)
  fill(g,k%2?'#53617a':'#62718b',x+1,y,tw-2,th-34)
  if(box) {
    const w=box[2]-box[0],h=box[3]-box[1]
    const fit=Math.min((tw-12)/w,(th-46)/h)
    const z=fit>=2 ? Math.min(3,Math.floor(fit)) : fit
    drawCell(g,data,box,x+Math.round((tw-w*z)/2),y+Math.round((th-34-h*z)/2),z)
  }
  text(g,row.action,x+8,y+th-12,row.notes.length?'#ffd379':ink,15,109)
  text(g,'#'+pad(row.slot)+'   第 '+(row.slot+1)+' 帧',x+122,y+th-12,blue,14,115)
  nTiles++
  if(nTiles%cap===0 || nTiles===slots.length) {
    const name='overview-'+String(Math.ceil(nTiles/cap)).padStart(2,'0')+'.png'
    save(name,board.toBuffer('image/png'))
    report.boards.push(name)
  }
}
function compare(u,original,revised,action) {
  const boxes=[...original,...revised].map(bounds).filter(Boolean)
  if(!boxes.length)return
  const {cw,ch}=u.atlas
  const box=Array.from({length:4},(_,i)=>i<2 ? Math.max(0,Math.min(...boxes.map(b=>b[i]))-5) :
    Math.min(i===2?cw:ch,Math.max(...boxes.map(b=>b[i]))+5))
  const w=box[2]-box[0],h=box[3]-box[1]
  const z=Math.max(1,Math.min(3,Math.floor(490/w),Math.floor(470/h)))
  const half=Math.max(282,w*z), W=half*2+2, H=h*z+80
  const pages=action.frames.map((row,k)=>{
    const g=context(createCanvas(W,H))
    fill(g,dark,0,0,W,H)
    ;[original[k],revised[k]].forEach((data,j)=>{
      const x=j*(half+2),tone=j?pink:blue
      text(g,j?config.character.name+'   /   v'+String(config.version).padStart(2,'0'):'女鬼剑   /   原版',x+13,26,tone,18)
      fill(g,tone,x,36,half,3)
      fill(g,'#5c6a82',x,39,half,h*z)
      drawCell(g,data,box,x+Math.floor((half-w*z)/2),39,z)
    })
    text(g,u.label+'   ·   '+report.equipment,13,H-15,ink,16,half-20)
    text(g,'第 '+(row.slot+1)+' 帧   /   #'+pad(row.slot)+'   ·   参考 '+row.delay+' ms',half+15,H-15,blue,15,half-20)
    fill(g,pink,0,H-3,Math.round(W*(k+1)/action.frames.length),3)
    return g.getImageData(0,0,W,H).data
  })
  const gif=GIFEncoder(), pal=quantize(new Uint8Array(Buffer.concat(pages.map(p=>Buffer.from(p)))),256)
  pages.forEach((p,k)=>gif.writeFrame(applyPalette(p,pal),W,H,{palette:k?undefined:pal,repeat:0,delay:action.frames[k].delay}))
  gif.finish()
  action.gif='compare-'+pad(u.frames[0])+'.gif'
  save(action.gif,gif.bytesView())
  report.gifs.push(action.gif)
}

async function inspect(u,weapons,hashes) {
  assert.equal(u.atlas.scale,1)
  assert.equal(u.atlas.n,u.frames.length)
  assert.equal(u.atlas.cw,u.box[2]-u.box[0])
  assert.equal(u.atlas.ch,u.box[3]-u.box[1])
  const split=u.meta.some(m=>m.foreground_default)
  const action={name:u.label, version:u.version, reference:u.reference_version, split, frames:[]}
  report.actions.push(action)
  const pair = key => Promise.all([atlas(u,'native',key),atlas(u,'new',key+(key!=='0'&&split?':split':''))])
  const [native,bare]=await pair('0')
  const g=context(createCanvas(size,size))
  u.frames.forEach((slot,k)=>{
    const meta=u.meta[k]
    assert.equal(meta.i,slot)
    const grip=meta.grip || config.review_frames?.[slot]?.grip || null
    const row={slot,action:u.label,grip,delay:Math.max(20,Math.round((meta.delay_ms||config.review_frames?.[slot]?.delay_ms||100)/10)*10),
      original:world(bounds(native[k]),u),revised:world(bounds(bare[k]),u),sha256:hashes.get(slot).png,equipment:{},notes:[]}
    if(!row.original||!row.revised)error('#'+slot+' 工作台空帧')
    g.clearRect(0,0,size,size)
    g.putImageData(bare[k],u.box[0],u.box[1])
    if(sha(g.getImageData(0,0,size,size).data)!==hashes.get(slot).pixels)error('#'+slot+' 工作台空手图与 native PNG 不同')
    if(k && row.sha256===action.frames[k-1].sha256 && sha(native[k].data)!==sha(native[k-1].data))row.notes.push('原版有变化，新版重复')
    action.frames.push(row)
  })
  let primary
  for(const weapon of weapons) {
    const [a,b]=await pair(weapon)
    if(weapon===weapons[0])primary=[a,b]
    action.frames.forEach((row,k)=>{
      const point=row.grip?.map((v,i)=>v-u.box[i])
      const src=measure(native[k],a[k],point,false), dst=measure(bare[k],b[k],point,true)
      row.equipment[weapon]={src,dst}
      if(point && weapon===weapons[0]){
        if(dst.body===null || dst.body>2)row.notes.push('握点距人物 '+dst.body+' px')
        else if(dst.skin===null || dst.skin>4)row.notes.push('握点附近肤色不明显')
      }
      if(src.changed && !dst.changed)row.notes.push(weapon+' 新版未见装备')
      else if(src.touch && dst.changed && !dst.touch)row.notes.push(weapon+' 装备悬空')
      else if(point && src.equip!==null && src.equip<=6 && dst.equip!==null && dst.equip>src.equip+4)
        row.notes.push(weapon+' 远离握点 '+dst.equip+' px')
    })
  }
  action.frames.forEach((row,k)=>{
    if(row.notes.length)report.review.push('#'+row.slot+' '+row.notes.join('，'))
    thumbnail(primary[1][k],row)
  })
  if(u.frames.length>1 && (!highlights||u.frames.some(s=>highlights.includes(s))))compare(u,...primary,action)
  console.log(u.label,u.frames.length,'frames',action.gif||'')
}

async function main() {
  fs.mkdirSync(output,{recursive:true})
  const hashes=await preflight()
  if(report.errors.length)return
  const state=await (await api('state')).json()
  const asset=state.assets.find(a=>a.kind==='character')
  assert(asset,'工作台无人物动作')
  assert.deepEqual(asset.units.flatMap(u=>u.frames).sort((a,b)=>a-b),slots,'工作台与 clips.json 帧槽不一致')
  const weapon=asset.weapon_default || '1'
  assert(asset.weapon,'未配置装备')
  report.equipment=asset.weapon_options?.find(w=>w.id===weapon)?.label || asset.weapon
  report.weapons=[...new Set([weapon,...(asset.weapon_options||[]).map(w=>w.id)])]
  for(const unit of asset.units)await inspect(unit,report.weapons,hashes)
}
function finish() {
  const frames=report.actions.flatMap(a=>a.frames)
  report.summary={expected:slots.length,checked:frames.length,withGrip:frames.filter(f=>f.grip).length,
    equipmentPairs:frames.reduce((n,f)=>n+Object.keys(f.equipment).length,0),errors:report.errors.length,review:report.review.length}
  const links=names=>names.map(n=>'['+n+']('+n+')').join(' · ')
  const lines=['# '+config.title+' 动作核对','',
    '已检查 '+frames.length+' / '+slots.length+' 帧，'+report.summary.withGrip+' 帧有握点。工程主骨架共 '+config.frames+' 帧。',
    '按工作台默认图层生成，# 为从 0 开始的槽号。缩略图按帧适配，对比动图固定取景。未配置时长的帧按 100 ms 预览。',
    '距离按原生像素计算。握点未标注时跳过测距。肤色、遮挡与相邻重复仅作复查线索，不能代替动作审核或实机验证。','',
    links(report.boards),'',...report.actions.filter(a=>a.gif).map(a=>'- ['+a.name+']('+a.gif+')'),'',
    '## 错误（'+report.errors.length+'）',...report.errors.map(s=>'- '+s),'','## 待复核（'+report.review.length+'）',...report.review.map(s=>'- '+s)]
  save('report.json',JSON.stringify(report,null,2))
  save('index.md',lines.join('\n')+'\n')
  console.log(output,report.summary)
  if(report.errors.length){console.error(report.errors.slice(0,8));process.exitCode=1}
}
main().catch(e=>{error(e.message);console.error(e.stack)}).finally(finish)
