// Rebuild from the local transparent cels, without loading or changing the game.
const fs = require('node:fs')
const path = require('node:path')
const {createCanvas, loadImage} = require('@napi-rs/canvas')
const {GIFEncoder, quantize} = require('gifenc')
const dir = path.resolve(__dirname, '../../output/rangiku_fslayer_pilot_v01')
const file = (...p) => path.join(dir, ...p)
const read = n => loadImage(file('parts', n+'.png'))
const name = n => n.toString().padStart(4,'0')+'.png'
const save = (p,c) => fs.writeFileSync(p,c.toBuffer('image/png'))
const ctx = c => c.getContext('2d')
const pixels = c => ctx(c).getImageData(0,0,c.width,c.height).data
const clamp = n => Math.min(255,Math.max(0,Math.round(n)))

// X positions use a common center in each cel. Do not trim from the left of a
// fixed grid, because the trailing sandal crosses it in two of the run frames.
const stand = [0,471,944,1416].map((x,i) => ({
  n:9+i, x, y:0, w:446, h:827, cx:251, cy:804, left:244, top:387, s:114/779
}))
const run = [0,443,887,1330,0,443,887,1330].map((x,i) => ({
  n:151+i, x:x-37, y:i<4?0:444, w:434, h:442, cx:343, cy:19,
  left:[272,273,272,271][i%4], top:i===2?293:292,
  s:[85/393,73/317,89/388,91/398,86/385,72/306,87/390,87/391][i]
}))
const ani = {stay:{frames:[9,10,11,12],delay:[800,200,300,200],offset:[-248,-379]},
             dash:{frames:run.map(a=>a.n),delay:Array(8).fill(100),offset:[-248,-376]}}
function phase(track,t) {
  let at=t%track.delay.reduce((a,b)=>a+b)
  for(let i=0;i<track.frames.length;i++) {
    if(at<track.delay[i]) return track.frames[i]
    at-=track.delay[i]
  }
}
// Articulated arm cels from parts/arms.png. Register the fist, not the sleeve,
// in world space. The reference equipment is never part of the character art.
function armLayer(c,cell,arms){
  const {n,cx,cy,left,top,s}=cell
  const [gx,gy]=reviewFrames[n].grip
  const idle=n<100
  const trace=pts=>{
    c.beginPath()
    pts.forEach(([u,v],i)=>i?c.lineTo(u,v):c.moveTo(u,v))
    c.closePath()
  }
  c.save()
  if(!idle)c.translate(37,0)
  const edge=idle?
    [[139,345],[158,324],[190,324],[191,343],[184,363],[180,381],[176,400],[170,420],[163,438],[136,438]]:
    [[174,94],[182,78],[209,86],[209,136],[194,145],[177,144]]
  trace(edge)
  c.clip()
  c.clearRect(0,0,500,500)
  c.restore()

  const arm=idle?
    [[176,646],[199,627],[221,626],[242,598],[263,558],[259,539],[272,510],
     [332,448],[372,435],[375,511],[385,536],[366,584],[349,605],[337,613],[318,610],
     [301,602],[274,628],[247,653],[242,674],[229,693],[207,700],[185,687],[175,672]]:
    [[1151,381],[1160,364],[1184,358],[1206,367],[1244,351],[1269,337],
     [1278,322],[1312,310],[1360,306],[1413,302],[1403,360],[1374,389],
     [1341,405],[1326,421],[1284,414],[1242,404],[1214,405],[1191,419],[1165,418],[1152,407]]
  c.save()
  c.translate(cx+(gx+.5-left)/s,cy+(gy+.5-top)/s)
  const factor=(idle ? .102 : .12)/s
  c.scale(factor,factor)
  c.translate(...(idle?[-210,-663]:[-1183,-389]))
  trace(arm)
  c.clip()
  c.drawImage(arms,0,0)
  c.restore()
  if(idle) hangingSleeve(c,cell,gy)
}

// The original pose rests the hand against the hip. Hang the back of the
// loose cuff behind the new extended arm, with a slight lag at its hem.
function hangingSleeve(c,{n,cx,cy,left,top,s},gy){
  const sway=[0,-.9,-1.4,-.4][n-9]
  c.save()
  c.translate(cx-left/s,cy+(gy-324-top)/s)
  c.scale(1/s,1/s)
  const panel=createCanvas(240,300), p=ctx(panel)
  p.scale(8,8)
  p.translate(-215,-306)
  function fold(color,points){
    p.fillStyle=color
    p.beginPath()
    for(const [x,y] of points)p.lineTo(x+Math.max(0,(y-321)/18)*sway,y)
    p.closePath()
    p.fill()
  }
  fold('#180f23',[[233,308],[241,304],[240,331],[231,336],[224,339],[220,340],[221,334],[221,324],[225,320],[230,311]])
  fold('#363047',[[233,311],[237,314],[233,331],[229,335],[222,338],[222,324]])
  fold('#241f30',[[224,322],[235,311],[240,329],[231,334],[223,337],[225,328]])
  fold('#494559',[[227,320],[233,314],[224,334]])
  fold('#171522',[[234,316],[239,330],[226,336],[231,331]])
  fold('#665868',[[222,337],[232,333],[228,336],[221.5,338.6]])
  c.globalCompositeOperation='destination-over'
  c.drawImage(panel,215,306,30,37.5)
  c.restore()
}
const reviewFrames=require('./patch.json').review_frames
function sample(img,cell,arms) {
  const {x,y,w,h,cx,cy,left,top,s}=cell
  const cel=createCanvas(w,h), c=ctx(cel)
  c.drawImage(img,-x,-y)
  armLayer(c,cell,arms)
  const tex=c.getImageData(0,0,w,h)
  const a=tex.data
  for(let i=3;i<a.length;i+=4) a[i]=clamp((a[i]-95)*1.72)
  c.putImageData(tex,0,0)
  const ox=left-cx*s,oy=top-cy*s
  const surface=createCanvas(500,500)
  const data=ctx(surface).createImageData(500,500)
  const rgb=data.data
  // Integrate in premultiplied alpha. A little weight on the darkest sample
  // keeps the ink of the generated sheet visible on the native sprite.
  for(let v=Math.floor(oy);v<oy+h*s;v++)for(let u=Math.floor(ox);u<ox+w*s;u++){
    const x0=(u-ox)/s,y0=(v-oy)/s,x1=x0+1/s,y1=y0+1/s
    let r=0,g=0,b=0,total=0,dark=255
    for(let py=Math.max(0,Math.floor(y0));py<Math.min(y1,h);py++){
      const dy=Math.min(py+1,y1)-Math.max(py,y0)
      for(let px=Math.max(0,Math.floor(x0));px<Math.min(x1,w);px++){
        const id=(py*w+px)*4
        const weight=dy*(Math.min(px+1,x1)-Math.max(px,x0))*a[id+3]/255
        r+=a[id]*weight; g+=a[id+1]*weight; b+=a[id+2]*weight
        total+=weight
        if(weight>.26) dark=Math.min(dark,(a[id]+a[id+1]+a[id+2])/3)
      }
    }
    if(total*s*s<.40) continue
    const i=(v*500+u)*4
    const l=(r+g+b)/3/total
    const line=1-.15*Math.max(0,l-dark)/Math.max(1,l)
    for(const [ch,val] of [r,g,b].entries()){
      const col=l+(val/total-l)*1.32
      rgb[i+ch]=clamp((col*line-44)*1.10+46)
    }
    rgb[i+3]=255
  }
  // One-pixel selective contour and sharpening at game scale.
  const ref=rgb.slice(),neighbors=[4,-4,2000,-2000]
  for(let y=230;y<410;y++)for(let x=140;x<345;x++){
    const i=(500*y+x)*4
    if(!ref[i+3])continue
    const full=neighbors.filter(n=>ref[i+n+3])
    if(full.length===0){rgb.fill(0,i,i+4);continue}
    for(let k=0;k<3;k++){
      const avg=full.reduce((a,n)=>a+ref[i+n+k],0)/full.length
      const col=ref[i+k]+.55*(ref[i+k]-avg)
      rgb[i+k]=full.length===4?clamp(col):clamp(.38*col+.62*[32,21,39][k])
    }
  }
  ctx(surface).putImageData(data,0,0)
  return {surface,cel,ox,oy,s}
}

// Pixel-scale facial landmarks. A 3px eye at this zoom needs a fixed palette
// for the lash, iris and catchlight so it doesn't flash when its phase changes.
function faceKeys(sprites) {
  const colors=['#291c2b','#fff9ee','#49617e','#97554d','#f6b697','#874536']
  for(const [id,spr] of Object.entries(sprites)) {
    const d=ctx(spr.surface)
    const i=Number(id)
    const [x,y]=(i<100?[[249,279],[248,279],[248,279],[249,279]][i-9]:
      [[277,298],[278,299],[277,300],[276,299],[277,299],[278,299],[277,299],[276,299]][i-151])
    const dots=i<100?[
      [-2,0,5],[-1,0,0],[0,0,0],[-2,1,1],[-1,1,1],[0,1,2],[0,2,4],
      [0,4,3],[1,4,5],[0,5,4]
    ]:[
      [-1,-1,5],[-1,0,0],[0,0,0],[-1,1,1],[0,1,2],[-1,3,3]
    ]
    for(const [dx,dy,p] of dots) {
      d.fillStyle=colors[p]
      d.fillRect(x+dx,y+dy,1,1)
    }
  }
}

// For the quiet idle, keep the parts below the hanging sash perfectly planted.
function lock(sprites) {
  for (let n=10;n<=12;n++) {
    const panel=ctx(sprites[n].surface)
    panel.clearRect(0,342,500,158)
    panel.drawImage(sprites[9].surface,0,342,500,158,0,342,500,158)
  }
}
function paletteOf(sprites,slots,ncolors) {
  const samples=[]
  for (const n of slots) {
    const d=ctx(sprites[n].surface).getImageData(160,255,160,150).data
    for(let i=0;i<d.length;i+=4)if(d[i+3])samples.push(d[i],d[i+1],d[i+2],255)
  }
  return quantize(new Uint8Array(samples),ncolors)
}
function mapper(colors) {
  const map=new Map()
  return function(color){
    let answer=map.get(color)
    if(answer!==undefined)return answer
    const r=color&255,g=(color>>8)&255,b=(color>>16)&255
    let best=Infinity
    for(let i=0;i<colors.length;i++){
      const q=colors[i]
      const distance=(r-q[0])**2+1.25*(g-q[1])**2+(b-q[2])**2
      if(distance<best){best=distance;answer=i}
    }
    map.set(color,answer)
    return answer
  }
}
function applyShared(sprites,colors){
  const nearest=mapper(colors)
  for(const [n,{surface}] of Object.entries(sprites)){
    const c=ctx(surface)
    const area=c.getImageData(155,245,165,160)
    const a=new Uint32Array(area.data.buffer)
    for(let i=0;i<a.length;i++)if(a[i]>>>24){
      const [r,g,b]=colors[nearest(a[i])]
      a[i]=(255<<24)|(b<<16)|(g<<8)|r
    }
    c.putImageData(area,155,245)
    save(file('native_frames',name(n)),surface)
  }
}
function sheet(sprites) {
  const board=createCanvas(4*114*3,3*139*3)
  const d=ctx(board)
  d.imageSmoothingEnabled=false
  d.scale(3,3)
  for(const [i,n] of [...ani.stay.frames,...ani.dash.frames].entries()){
    const x=i%4*114,y=Math.floor(i/4)*139
    d.fillStyle=i%2?'#535f7a':'#677695'
    d.fillRect(x,y,114,139)
    d.drawImage(sprites[n].surface,188,259,114,139,x,y,114,139)
  }
  save(file('review.png'),board)
}
function shadow(c,x,y,r,a) {
  c.beginPath(); c.ellipse(x,y,r,3.1,0,0,Math.PI*2)
  c.fillStyle='rgba(15,14,38,'+a+')';c.fill()
  c.beginPath(); c.ellipse(x,y,r*.8,1.8,0,0,Math.PI*2)
  c.fillStyle='rgba(14,14,36,'+(a*.86)+')';c.fill()
}
function petals(c,t,w,h){
  for(let j=0;j<11;j++){
    const loop=t/12000,a=loop*Math.PI*2+j*2.068
    const y=Math.round(((loop+j*.382)%1)*(h-14)-5)
    const x=Math.floor((2*w+18+j*53-loop*w+6*Math.sin(4*a))%w)
    const spin=Math.sin(8*a)
    c.fillStyle=spin>0?'#ffdfeb':'#f7b5cd'
    c.fillRect(x,y,1,1)
    if(Math.abs(spin)>.4){
      c.fillStyle='#f2a3ca';c.fillRect(x-1,y+(spin>0?1:0),1,1)
    }
  }
}
const W=270,H=153
function stage(sprites,background,hd,t) {
  const m=hd?3:1
  const frame=createCanvas(W*m,H*m)
  const c=ctx(frame)
  c.scale(m,m)
  if(!hd) c.drawImage(background,0,0)
  else {
    c.fillStyle='#697996'; c.fillRect(0,0,W,H)
    c.fillStyle='#5f6c88'; c.fillRect(0,124,W,30)
  }
  const i=phase(ani.stay,t),r=phase(ani.dash,t)
  if(!hd)petals(c,t,W,H)
  const base=128
  shadow(c,74,base+7,29,.48)
  const contact=[.31,.21,.46,.48,.32,.21,.44,.45][r-151]
  shadow(c,196,base+6,32,contact)
  function actor(id,x,track){
    const spr=sprites[id]
    const dx=x+track.offset[0],dy=base+track.offset[1]
    if(hd) {
      c.imageSmoothingEnabled=true
      c.imageSmoothingQuality='high'
      c.drawImage(spr.cel,dx+spr.ox,dy+spr.oy,spr.cel.width*spr.s,spr.cel.height*spr.s)
    } else {
      c.imageSmoothingEnabled=false
      c.drawImage(spr.surface,dx,dy)
    }
  }
  actor(i,76,ani.stay);actor(r,196,ani.dash)
  return frame
}
function encode(pathname,frames,palette,scale) {
  const {width,height}=frames[0]
  const gif=GIFEncoder()
  const nearest=mapper(palette),trans=255
  let prev=new Uint8Array(width*height)
  for(let k=0;k<frames.length;k++){
    const a=new Uint32Array(pixels(frames[k]).buffer)
    const out=new Uint8Array(a.length*scale*scale)
    for(let i=0;i<a.length;i++) {
      const p=nearest(a[i])
      const next=k&&p===prev[i]?trans:p
      prev[i]=p
      const x=i%width*scale,y=Math.floor(i/width)*scale
      for(let dy=0;dy<scale;dy++) {
        const pos=(y+dy)*width*scale+x
        out.fill(next,pos,pos+scale)
      }
    }
    gif.writeFrame(out,width*scale,height*scale,{
      palette:k?undefined:palette.concat(Array(256-palette.length).fill([0,0,0])),
      delay:100,dispose:1,repeat:0,transparent:k>0,transparentIndex:trans})
  }
  gif.finish()
  fs.writeFileSync(file(pathname),gif.bytesView())
}
async function main(){
  fs.mkdirSync(file('native_frames'),{recursive:true})
  const [idle,dash,scenery,arms]=await Promise.all(['stay','dash','terrace','arms'].map(read))
  const sprites={}
  for(const p of [...stand,...run]) sprites[p.n]=sample(p.n<100?idle:dash,p,arms)
  lock(sprites)
  const palette=paletteOf(sprites,Object.keys(sprites),112)
  faceKeys(sprites)
  palette.push([41,28,43],[255,249,238],[73,97,126],[151,85,77],[246,182,151],[135,69,54])
  applyShared(sprites,palette)
  sheet(sprites)
  const bg=createCanvas(W,H)
  ctx(bg).imageSmoothingQuality='high'
  ctx(bg).drawImage(scenery,0,0,W,H)
  const env=quantize(pixels(bg),127)
  const extra=[[247,181,205],[242,163,202],[255,223,235],[35,39,67],[48,53,86],[63,71,105]]
  const cycle=Array.from({length:120},(_,i)=>stage(sprites,bg,false,100*i))
  const preview=createCanvas(W*4,H*4)
  ctx(preview).imageSmoothingEnabled=false
  ctx(preview).drawImage(cycle[0],0,0,W*4,H*4)
  save(file('first.png'),preview)
  fs.writeFileSync(file('motion.json'),JSON.stringify({ani,stand,run},null,2))
  if(process.argv.includes('--check'))return
  encode('Rangiku.gif',cycle,palette.concat(env,extra),4)
  const hdCache=new Map()
  const hd=cycle.map((_,i)=>{
    const t=i*100,key=phase(ani.stay,t)*1000+phase(ani.dash,t)
    if(!hdCache.has(key))hdCache.set(key,stage(sprites,bg,true,t))
    return hdCache.get(key)
  })
  const hdSamples=Buffer.concat([0,1,2,3,4,5,6,7,8,10,13,15].map(i=>Buffer.from(pixels(hd[i]))))
  const hdPal=quantize(Uint8Array.from(hdSamples),255)
  encode('Rangiku-detail.gif',hd,hdPal,1)
}
main().catch(err=>{console.error(err);process.exitCode=1})
