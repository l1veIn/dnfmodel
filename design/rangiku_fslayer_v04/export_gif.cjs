// Export the two workbench views on one shared camera, clock and GIF palette.
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const {createHash} = require('node:crypto')
const {GlobalFonts} = require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const {GIFEncoder,quantize,applyPalette} = require('../rangiku_fslayer_pilot/node_modules/gifenc')
const {out,fn,mk,ctx,load,read,bounds,save,clamp,rnd} = require('./atlas.cjs')
const qa = require(path.join(out,'qa/report.json'))
const filename = '女鬼剑_松本乱菊_v04_全动作对比.gif'
const sha = data => createHash('sha256').update(data).digest('hex')
const api = 'http://127.0.0.1:'+Number(process.env.REVIEW_PORT||8800)+'/api/p/'+path.basename(__dirname)+'/'
async function get(uri) {
  const res=await fetch(api+uri,{signal:AbortSignal.timeout(60000)})
  if(!res.ok)throw Error(res.status+' '+uri)
  return res
}
async function sheet(u,a,side){
  const weapon = side==='new' && a.split ? 'katana:split' : 'katana'
  const v = side==='new' ? u.version : u.reference_version ?? u.version
  const q=new URLSearchParams({asset:'character',unit:u.id,box:u.box.join(','),side,weapon,v})
  const img=await load(Buffer.from(await (await get('atlas?'+q)).arrayBuffer()))
  const {cw,ch,cols,rows}=u.atlas
  assert.equal(img.width,cw*cols)
  assert.equal(img.height,ch*rows)
  return u.frames.map((slot,k)=>{
    const sx=k%cols*cw,sy=Math.floor(k/cols)*ch
    const pixels=ctx(img).getImageData(sx,sy,cw,ch)
    const b=bounds(pixels.data,cw,ch)
    assert(b.n>0,side+' '+slot)
    return {slot,img,sx:sx+b.x,sy:sy+b.y,w:b.w,h:b.h,x:b.x+u.box[0],y:b.y+u.box[1]}
  })
}
async function collect(){
  assert.equal(qa.errors.length,0)
  const state=await (await get('state')).json()
  const units=state.assets.find(a=>a.id==='character').units
  const scenes=[]
  for (const u of units){
    const a=qa.actions.find(a=>a.name===u.id)
    assert.deepEqual(a.frames.map(f=>f.slot),u.frames)
    for (const f of a.frames) assert.equal(sha(fs.readFileSync(path.join(out,'native_frames',fn(f.slot)))),f.sha256)
    const sheets=await Promise.all(['native','new'].map(side=>sheet(u,a,side)))
    const pairs=sheets.flat()
    const left=Math.min(...pairs.map(p=>p.x)),top=Math.min(...pairs.map(p=>p.y))
    const right=Math.max(...pairs.map(p=>p.x+p.w)),bottom=Math.max(...pairs.map(p=>p.y+p.h))
    scenes.push({a,sheets,left,top,right,bottom})
    if(process.argv.includes('--measure'))console.log(a.name,left,top,right,bottom,right-left,bottom-top)
  }
  assert.equal(scenes.length,37)
  assert.deepEqual(scenes.flatMap(s=>s.a.frames.map(f=>f.slot)),Array.from({length:246},(_,i)=>i))
  return scenes
}
if(process.argv.includes('--measure'))collect()

const W=1248,H=672,C=W/2,base=386
assert(GlobalFonts.registerFromPath('C:/Windows/Fonts/msyhbd.ttc','UIBold'))
const ink='#192538',subtle='#35455c',blue='#9fdbf4',pink='#ffb3be',gold='#efd199',white='#f8f6f1'
const colors=new Set()
function rect(g,x,y,w,h,c) {
  colors.add(c)
  g.fillStyle=c
  g.fillRect(x,y,w,h)
}
function label(g,x,y,value,size,c,align='center',family='UIBold'){
  colors.add(c)
  g.fillStyle=c
  g.font=size+'px "'+family+'"'
  g.textAlign=align
  const m=g.measureText(value)
  g.fillText(value,x,rnd(y+(m.actualBoundingBoxAscent-m.actualBoundingBoxDescent)/2))
}
function diamond(g,x,y,c,step=2){
  for(let j=-2;j<=2;j++){
    const dx=2-Math.abs(j)
    rect(g,x-dx*step,y+j*step,step*(2*dx+1),step,c)
  }
}
function stage(floor){
  // A subdued, stationary courtyard, drawn at the same pixel grid as the sprites.
  const bg=mk(W/3,H/3),g=ctx(bg),w=bg.width,Y=rnd(floor/3)-15
  const sky=['#acbfd6','#b2c5da','#bacadd','#c0cfe0','#c7d3e2','#cfd9e4','#d7dde6','#dfe1e7','#e6e5e9','#efe9e9','#f2eae9']
  sky.forEach((c,j)=>rect(g,0,Math.floor(Y*j/sky.length),w,Math.ceil(Y/sky.length)+1,c))
  function cloud(x,y,size,c){
    rect(g,x,y,size,1,c)
    rect(g,x+6,y-1,rnd(size*.67),1,c)
    rect(g,x+11,y-2,rnd(size*.37),1,c)
    rect(g,x+size-10,y+2,18,1,c)
    rect(g,x-12,y-1,8,1,c)
  }
  cloud(-9,45,55,'#cfd9e4');cloud(148,73,43,'#dfe1e7')
  cloud(230,65,24,'#d7dde6');cloud(368,40,58,'#cfd9e4')
  cloud(29,87,35,'#e6e5e9');cloud(325,91,41,'#e6e5e9')
  // Distant ridges taper to mist toward the middle of the stage.
  for(let i=0;i<w;i+=2){
    const h=rnd(23+5*Math.sin(i*.065)+3*Math.cos(i*.14)+Math.sin(.5*i)+9*Math.cos(i*.029))
    rect(g,i,Y-h,2,h,'#cfd9e4')
    const n=rnd(13+4*Math.cos(i*.052)+2*Math.sin(.25*i)+1.2*Math.cos(.45*i))
    rect(g,i,Y-n,2,n,'#bacadd')
  }
  function roof(x,y,r,c){
    for(let k=0;k<=7;k++){
      const half=rnd(r*(.23+.77*k*k/49))
      rect(g,x-half,y+k,half*2+1,1,c)
    }
    for(const s of [-1,1]){
      rect(g,x+s*(r-2)-2,y+6,5,1,c)
      rect(g,x+s*r,y+5,1,2,c)
    }
    rect(g,x-r+3,y+8,2*r-5,1,c)
    rect(g,x-rnd(.54*r),y+9,2*rnd(.54*r)+1,5,c)
  }
  for(const [x,h] of [[10,55],[w-14,52]]){
    const c='#a7b9ce'
    rect(g,x,Y-h,1,12,c)
    for(let j=0;j<3;j++)rect(g,x-1,Y-h+4+j*2,3,1,c)
    for(let j=0;j<4;j++)roof(x,Y-h+10+j*10,10+j*3,c)
  }
  for(const [x,r] of [[34,16],[65,9],[176,12],[235,14],[362,12],[388,13]])
    roof(x,Y-13,r,'#b2c5da')
  rect(g,0,Y-4,w,4,'#a7b9ce')
  rect(g,0,Y-3,w,1,'#cfd9e4')
  rect(g,0,Y,w,56,'#a7b9ce')
  rect(g,0,Y,w,1,'#e6e5e9')
  for(const k of [5,20,38]){
    rect(g,0,Y+k,w,1,'#97aac2')
    rect(g,0,Y+k+1,w,1,'#bacadd')
  }
  for(let j=-6;j<=6;j++){
    for(let k=0;k<48;k++){
      rect(g,rnd(w/2+j*(39+k*.55)),Y+k,1,1,'#97aac2')
    }
  }
  return bg
}
function camera(scene){
  const {left,top,right,bottom}=scene
  const z=(right-left<=196 && bottom-top<=158 && base-top<=150) ? 3 : 2
  const x=clamp(rnd(C/2-(.65*250+.35*(left+right)/2)*z),18-left*z,C-18-right*z)
  const floor=519
  const y=floor-base*z
  assert(x+left*z>=16 && x+right*z<=C-16 && top*z+y>=82 && bottom*z+y<588)
  return {x,y,z,floor}
}
function heading(g,c,isNew){
  const accent=isNew?pink:blue,title=isNew?'松本乱菊':'女鬼剑'
  const half=rnd((76+19+title.length*32)/2),l=c-half
  rect(g,l,16,76,36,accent)
  rect(g,l-3,19,82,30,accent)
  label(g,l+38,34,isNew?'补丁':'原版',23,ink)
  label(g,l+95,34,title,32,white,'left')
  rect(g,c-72,65,144,3,accent)
  for (const s of [-1,1]){
    const dx=c+s*(half+36)
    diamond(g,dx-1,33,accent)
    rect(g,dx+(s<0?-55:15),34,40,1,subtle)
  }
}
function backdrop(scene,idx){
  const {floor,x,z}=scene.cam
  const view=mk(W,H),g=ctx(view)
  g.imageSmoothingEnabled=false
  g.drawImage(stage(floor),0,0,W,H)
  for(const center of [x+250*z,C+x+250*z]){
    for(let j=-4;j<=4;j++){
      const r=rnd(32*Math.sqrt(1-j*j/21))*z
      rect(g,center-r,floor+(j-1)*z,2*r,z,Math.abs(j)>2?'#97aac2':'#889eb9')
    }
  }
  rect(g,0,0,W,68,ink)
  rect(g,0,65,W,3,subtle)
  heading(g,C/2,false);heading(g,C+C/2,true)
  rect(g,C-1,68,2,525,'#97aac2')
  rect(g,C+1,68,1,525,'#e6e5e9')
  rect(g,C-1,15,2,38,subtle)
  rect(g,0,593,W,H-593,ink)
  rect(g,0,593,W,3,subtle)
  const name=scene.a.name,r=name.length*15+32
  label(g,C,630,name,30,white)
  for(const s of [-1,1]){
    diamond(g,C+s*r-1,629,gold)
    rect(g,C+s*r+(s<0?-86:14),630,72,1,subtle)
  }
  label(g,34,630,'太刀',23,gold,'left')
  label(g,W-34,630,String(idx+1).padStart(2,'0')+'  /  37',23,gold,'right')
  for(let k=0;k<37;k++)rect(g,33+k*32,659,30,4,k<=idx?gold:subtle)
  return view
}
function draw(scene,k){
  const {x,y,z}=scene.cam
  const canvas=mk(W,H),g=ctx(canvas)
  g.drawImage(scene.bg,0,0)
  g.imageSmoothingEnabled=false
  for (const i of [0,1]){
    const p=scene.sheets[i][k]
    assert.equal(p.slot,scene.a.frames[k].slot)
    g.drawImage(p.img,p.sx,p.sy,p.w,p.h,C*i+x+p.x*z,y+p.y*z,p.w*z,p.h*z)
  }
  return canvas
}
function palette(scenes) {
  // Quantize both characters together. Fixed stage colors prevent flickering.
  const samples=[]
  for(const s of scenes){
    for(const side of s.sheets){
      const sheet=read(side[0].img).data
      for(let i=0;i<sheet.length;i+=12)
        if(sheet[i+3]>190)samples.push(sheet[i],sheet[i+1],sheet[i+2],255)
    }
  }
  const fixed=[...colors].map(c=>c.match(/[0-9a-f]{2}/gi).map(k=>parseInt(k,16)))
  const ui=read(scenes[0].bg).data
  for(let i=0;i<ui.length;i+=8)if(i<W*68*4||i>W*596*4){
    if(ui[i]!==25)samples.push(ui[i],ui[i+1],ui[i+2],255)
  }
  return [...fixed,...quantize(Uint8Array.from(samples),255-fixed.length)]
}
// Reserve 255 for transparent, unchanged pixels. Disposal 1 keeps the previous view.
function writeDelta(gif,pixels,previous,pal,delay){
  if(!previous){
    gif.writeFrame(pixels,W,H,{palette:pal,delay,repeat:0,dispose:1})
    return
  }
  let l=W,r=0,t=H,b=0
  for(let i=0;i<pixels.length;i++)if(previous[i]!==pixels[i]){
    const x=i%W,y=Math.floor(i/W)
    if(x<l)l=x
    if(x>=r)r=x+1
    if(y<t)t=y
    b=y+1
  }
  if(r===0){l=t=0;r=b=1}
  const w=r-l,h=b-t,chunk=new Uint8Array(w*h)
  for(let y=t,j=0;y<b;y++)for(let i=y*W+l;i<y*W+r;i++){
    chunk[j++]=previous[i]===pixels[i]?255:pixels[i]
  }
  const pos=gif.bytesView().length
  gif.writeFrame(chunk,w,h,{delay,transparent:true,transparentIndex:255,dispose:1})
  // gifenc writes image descriptors at (0,0). Set this rectangle's screen offset.
  const bytes=gif.bytesView()
  assert.equal(bytes[pos+8],0x2c)
  const view=new DataView(bytes.buffer,bytes.byteOffset+pos+9,8)
  assert.equal(view.getUint16(4,true),w)
  assert.equal(view.getUint16(6,true),h)
  view.setUint16(0,l,true)
  view.setUint16(2,t,true)
}
async function main(){
  const scenes=await collect()
  scenes.forEach((s,i)=>{s.cam=camera(s);s.bg=backdrop(s,i)})
  const pal=palette(scenes),gif=GIFEncoder(),frames=[]
  let total=0,previous=null
  const reference=createHash('sha256'),rgb=Buffer.alloc(W*H*3)
  for(const scene of scenes) {
    const a=scene.a,cycle=['走路','跑步'].includes(a.name)
    const ms=a.frames.reduce((n,f)=>n+f.delay,0)
    const scale=cycle ? 1 : Math.max(1,Math.min(1.5,1050/ms))
    for(let loop=0;loop<(cycle?2:1);loop++)for(const [k,f] of a.frames.entries()){
      const pic=draw(scene,k)
      if(!loop&&[0,10,20,110,134,154,183,244].includes(f.slot))save(pic,path.join(out,'qa','gif-proof-'+f.slot+'.png'))
      const delay=Math.max(50,rnd(f.delay*scale/10)*10)
      const pixels=applyPalette(read(pic).data,pal)
      writeDelta(gif,pixels,previous,pal,delay)
      previous=pixels
      for(let i=0,j=0;i<pixels.length;i++){
        const c=pal[pixels[i]]
        rgb[j++]=c[0];rgb[j++]=c[1];rgb[j++]=c[2]
      }
      reference.update(rgb)
      frames.push({name:a.name,slot:f.slot,delay,start:total})
      total+=delay
    }
  }
  gif.finish()
  const data=Buffer.from(gif.bytesView())
  assert(data.includes('NETSCAPE2.0'))
  assert.equal(new Set(frames.map(f=>f.slot)).size,246)
  const expected=reference.digest('hex')
  const {execFileSync}=require('node:child_process')
  const decoded=execFileSync('ffmpeg',['-v','error','-xerror','-ignore_loop','1','-i','pipe:0',
    '-fps_mode','passthrough','-pix_fmt','rgb24','-f','hash','-hash','sha256','-'],
    {input:data,windowsHide:true}).toString().trim()
  assert.equal(decoded,'SHA256='+expected)
  const report={filename,bytes:data.length,sha256:sha(data),decoded_rgb24_sha256:expected,width:W,height:H,actions:scenes.length,weapon:'katana',
    left:'原版女鬼剑',right:'松本乱菊',duration_ms:total,loop:true,frame_count:frames.length,frames}
  fs.writeFileSync(path.join(out,filename),data)
  fs.writeFileSync(path.join(out,'qa','gif-export.json'),JSON.stringify(report,null,2)+'\n')
  console.log(filename,frames.length,total+'ms',data.length,report.sha256)
}
if(!process.argv.includes('--measure'))main().catch(err=>{console.error(err);process.exitCode=1})
