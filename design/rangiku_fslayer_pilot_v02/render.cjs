// Register whole, uncut animation cels. The hand is a landmark, never a layer.
const fs = require('node:fs')
const {createCanvas,loadImage} = require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const {poses,out} = require('./poses.cjs')
const name = s=>String(s).padStart(4,'0')+'.png'
const source = out.replace(/v02$/,'v01')
const dest = out+'/native_frames/'
const ctx = canvas=>canvas.getContext('2d')

// Find the opaque islands first, rather than cutting rectangles through extended feet.
function islands(data,w,h) {
  const seen=new Uint8Array(w*h), queue=new Int32Array(w*h), boxes=[]
  for(let i=0;i<seen.length;i++) {
    if(seen[i] || data[4*i+3]<128) continue
    let x0=w,y0=h,x1=0,y1=0,end=1
    queue[0]=i;seen[i]=1
    for(let n=0;n<end;n++) {
      const k=queue[n],x=k%w,y=Math.floor(k/w)
      x0=Math.min(x,x0);x1=Math.max(x,x1);y0=Math.min(y,y0);y1=Math.max(y,y1)
      for(let v=Math.max(0,y-1);v<=Math.min(h-1,y+1);v++)
        for(let u=Math.max(0,x-1);u<=Math.min(w-1,x+1);u++){
          const nd=v*w+u
          if(!seen[nd] && data[nd*4+3]>=128) {queue[end++]=nd;seen[nd]=1}
        }
    }
    boxes.push({x0,x1,y0,y1,count:end})
  }
  return boxes.sort((a,b)=>b.count-a.count)
}

// This sheet uses a bare hand on the left of the upper body. The pink cloth
// has B > G, unlike the skin. A small interior patch is enough to find the fist.
function locate(data,w,b,unit){
  const points=[]
  for(let y=b.y0;y<b.y0+.29*unit;y++)for(let x=b.x0;x<b.x1-.25*unit;x++){
    const i=(y*w+x)*4, r=data[i],g=data[i+1],blue=data[i+2]
    if(data[i+3]>155&&r>150&&g-blue>6&&r-blue>24&&g>.61*r) points.push([x,y])
  }
  const left=Math.min(...points.map(q=>q[0]))
  const hand=points.filter(q=>q[0]<left+unit*.057)
  if(hand.length<unit*unit*.001) throw Error('No reliable rear hand on cel at '+b.x0)
  // Move from the exposed fingers towards the centre of the palm.
  return [0,1].map(i=>Math.round(hand.reduce((a,q)=>a+q[i],0)/hand.length+unit*.007))
}

// Find the single similarity transform that best fits sole heights over a stride.
// The off-axis coefficient is capped so a bad drawing cannot rotate the cycle.
function fit(measured){
  let xx=0, yy=0, xy=0, xh=0, yh=0
  for(const {b,p,hand,base} of measured){
    const x=b.toe-hand[0],y=b.y1-hand[1],h=base-p.grip[1]
    xx+=x*x; yy+=y*y; xy+=x*y; xh+=x*h; yh+=y*h
  }
  const u=Math.max(-.012,Math.min(.012,(xh*yy-yh*xy)/(xx*yy-xy*xy)))
  const v=(yh-xy*u)/yy
  return {scale:Math.hypot(u,v),angle:Math.atan2(u,v)}
}

function ink(data){
  const src=data.slice()
  for(let i=4*121;i<data.length-4*121;i+=4){
    const ns=[-480,480,-4,4].map(n=>i+n).filter(j=>src[j+3])
    if(!ns.length)continue
    if(!src[i+3]){
      // Outside ink for the light bare skin that would disappear at game scale.
      if(ns.some(j=>src[j]>133 && src[j+1]>src[j+2]+6 && src[j]-src[j+2]>35))
        data.set([55,31,42,255],i)
    }else for(let k=0;k<3;k++){
      const avg=ns.reduce((s,j)=>s+src[j+k],0)/ns.length
      data[i+k]=src[i+k]+.62*(src[i+k]-avg)
    }
  }
}

// Find the blue iris before reducing the cel, where its colour still differs
// from the brown fringe. Preserve the upper lid and catchlight at game scale.
function face(data,raw,w,[x,y],{scale,angle,dy}){
  const unit=w/4
  let sx=0,sy=0,n=0
  for(let v=-Math.floor(unit*.13);v<-unit*.027;v++)for(let u=Math.floor(unit*.415);u<unit*.52;u++){
    const j=((v+y)*w+u+x)*4
    if(raw[j+3]>205 && raw[j+2]>raw[j]+16 && raw[j+2]>raw[j+1]+5){sx+=u;sy+=v;n++}
  }
  if(!n)throw Error('Could not locate the iris at '+x)
  const ex=Math.round(60-dy+scale*(sx*Math.cos(angle)-sy*Math.sin(angle))/n)
  const ey=Math.round(30+dy+scale*(sx*Math.sin(angle)+sy*Math.cos(angle))/n)
  const eye=(120*ey+ex)*4
  data.set([40,25,44],eye-480)
  data.set([62,34,43],eye-484)
  data.set([255,243,220],eye-4)
  data.set([48,71,107],eye)
}

function settle({scale,angle},{b,hand,base,p}){
  // Hold both scale and pitch. Only move the complete cel along the arm by a
  // fraction of a pixel, to minimise foot error without bobbing the head.
  const x=(b.toe-hand[0])*scale, y=(b.y1-hand[1])*scale
  const error=base-p.grip[1]-x*Math.sin(angle)-y*Math.cos(angle)
  return {scale,angle,dy:Math.min(.6,Math.max(-.6,error))}
}

// One scale across the entire take. Sample in coverage space to preserve narrow
// outlines at client size. No change of perspective or local limb deformation.
function render(cel,box,hand,{scale,angle,dy},p,original) {
  const frame=createCanvas(500,500),g=ctx(frame)
  const [gx,gy]=p.grip
  const b=box, w=b.x1-b.x0+1,h=b.y1-b.y0+1
  const aa=6, sample=createCanvas(120*aa,120*aa),c=ctx(sample)
  c.scale(aa,aa)
  // A subpixel adjustment along the forearm keeps the two sides of the grip
  // equally covered by the hand, even on the lowest part of a step.
  c.translate(60.5-dy,30.5+dy)
  c.rotate(angle)
  c.scale(scale,scale)
  c.drawImage(cel,b.x0,b.y0,w,h,b.x0-hand[0],b.y0-hand[1],w,h)
  const raw=c.getImageData(0,0,sample.width,sample.height).data, small=g.createImageData(120,120),rgba=small.data
  for(let y=0;y<120;y++)for(let x=0;x<120;x++){
    let r=0,v=0,b=0,a=0,dark=255
    for(let dy=0;dy<aa;dy++)for(let dx=0;dx<aa;dx++){
      const j=((y*aa+dy)*sample.width+(x*aa+dx))*4
      const alpha=raw[j+3]/255
      if(alpha<.5)continue
      a+=alpha;r+=alpha*raw[j];v+=alpha*raw[j+1];b+=alpha*raw[j+2]
      dark=Math.min(dark,(raw[j]+raw[j+1]+raw[j+2])/3)
    }
    if(a<aa*aa*.3)continue
    const j=4*(y*120+x),l=(r+v+b)/(3*a)
    const edge=a<aa*aa*.74
    for(const [k,value] of [r,v,b].entries()){
      // Roll off highlights so bright fingers retain their skin colour.
      const tone=(l-52)*1.12+52-Math.max(0,l-155)*.32+(value/a-l)*1.28-.14*(l-dark)
      rgba[j+k]=edge ? .48*tone+.52*[37,24,44][k] : tone
    }
    rgba[j+3]=255
  }
  ink(rgba)
  face(rgba,original,cel.width,hand,{scale,angle,dy})
  // Remove single diagonal-only pixels on the tips of the flying scarf.
  for(let j=4*121;j<rgba.length-4*121;j+=4)
    if(rgba[j+3] && ![-480,480,-4,4].some(k=>rgba[j+k+3]))rgba.fill(0,j,j+4)
  const actual=islands(rgba,120,120)
  if(actual.length!==1||rgba[4*(30*120+60)+3]!==255) throw Error('Disconnected cel or missing grip '+p.slot)
  g.putImageData(small,gx-60,gy-30)
  return {frame,foot:gy-30+actual[0].y1,top:gy-30+actual[0].y0}
}
async function main(){
  const img=await loadImage(out+'/parts/run.png')
  const {width:w,height:h}=img, unit=w/4
  const sheet=createCanvas(w,h);ctx(sheet).drawImage(img,0,0)
  const data=ctx(sheet).getImageData(0,0,w,h).data
  const cells=islands(data,w,h).filter(b=>b.count>unit*unit*.04)
  if(cells.length!==8)throw Error('Expected eight distinct figures, got '+cells.length)
  cells.sort((a,b)=>Math.floor(a.y0/(h/2))-Math.floor(b.y0/(h/2))||a.x0-b.x0)
  const refs=await Promise.all(poses.map(p=>loadImage(out+'/../../materials/rangiku_fslayer_source/reference_composite/frames/'+name(p.slot))))
  const measured=cells.map((b,i)=>{
    const ref=createCanvas(500,500);ctx(ref).drawImage(refs[i],0,0)
    const rb=islands(ctx(ref).getImageData(0,0,500,500).data,500,500)[0]
    const foot=[]
    for(let x=b.x0;x<=b.x1;x++)if(data[(b.y1*w+x)*4+3]>127)foot.push(x)
    b.toe=foot[Math.floor(foot.length/2)]
    return {b,hand:locate(data,w,b,unit),p:poses[i],base:rb.y1}
  })
  const transform=fit(measured)
  const board=createCanvas(4*112*3,2*110*3),c=ctx(board)
  c.imageSmoothingEnabled=false
  const stats=[],frames=[]
  for(const [i,{b,hand,p,base}] of measured.entries()){
    const fit=settle(transform,measured[i])
    const {frame,foot,top}=render(sheet,b,hand,fit,p,data)
    frames.push(frame)
    stats.push({slot:p.slot,phase:p.phase,hand,grip:p.grip,pitch:+(fit.angle*180/Math.PI).toFixed(2),dy:+fit.dy.toFixed(2),top,foot,base,delta:foot-base})
    const x=i%4*336,y=(i>>2)*330
    c.fillStyle=(i+(i>>2))%2?'#59677f':'#677695';c.fillRect(x,y,336,330)
    c.drawImage(frame,182,280,112,110,x,y,336,330)
  }
  fs.mkdirSync(dest,{recursive:true})
  for(const slot of [9,10,11,12])fs.copyFileSync(source+'/native_frames/'+name(slot),dest+name(slot))
  poses.forEach((p,i)=>fs.writeFileSync(dest+name(p.slot),frames[i].toBuffer('image/png')))
  fs.writeFileSync(out+'/review.png',board.toBuffer('image/png'))
  fs.writeFileSync(out+'/registration.json',JSON.stringify({transform,stats},null,2))
  console.log(transform);console.table(stats)
}
main().catch(e=>{console.error(e);process.exitCode=1})
