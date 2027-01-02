// Build a plate for choosing anatomical landmarks, then register whole transparent drawings.
// Coordinates recorded in anchors.json are local to each 160 x 160 proof, in game pixels.
const {createCanvas, loadImage} = require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const fs = require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')
const root=path.resolve(__dirname,'../..'),cfg=require('./patch.json'),out=path.join(root,'output',cfg.out)
const jobs=require('./prompts.json'),ref=path.join(root,'materials',cfg.materials,'reference_composite/frames')
const fn=n=>String(n).padStart(4,'0')+'.png', ctx=a=>a.getContext('2d')
const mk=(w,h)=>createCanvas(w,h), save=(a,f)=>fs.writeFileSync(f,a.toBuffer('image/png'))
const read=a=>ctx(a).getImageData(0,0,a.width,a.height)
const clamp=(n,l,h)=>Math.max(l,Math.min(h,n)), rnd=Math.round
function bounds(p,w,h,k=0){
 let x=w,y=h,r=-1,b=-1,n=0
 for(let i=0;i<w*h;i++)if(p[4*i+3]>k){const u=i%w,v=Math.floor(i/w)
   x=Math.min(x,u); y=Math.min(y,v); r=Math.max(r,u); b=Math.max(b,v); n++
 }
 return {x,y,r,b,w:r+1-x,h:b+1-y,cx:(x+r)/2,cy:(y+b)/2,n}
}
async function load(f){
 const src=await loadImage(f),a=mk(src.width,src.height)
 ctx(a).drawImage(src,0,0)
 return a
}
async function world(n){
 const a=await load(path.join(ref,fn(n))),b=bounds(read(a).data,500,500,50)
 return {a,b,grip:cfg.review_frames[n].grip}
}
function components(data,w,h,limit=128){
 const ids=new Int32Array(w*h),q=new Int32Array(w*h),boxes=[]
 let label=0
 for(let i=0;i<w*h;i++){
   if(ids[i]||data[i*4+3]<limit)continue
   let x=w,y=h,r=0,b=0,n=1;ids[i]=++label;q[0]=i
   for(let j=0;j<n;j++){
     const k=q[j],u=k%w,v=Math.floor(k/w)
     if(u<x)x=u;if(u>r)r=u;if(v<y)y=v;if(v>b)b=v
     for(let t=Math.max(v-1,0);t<=Math.min(v+1,h-1);t++)for(let a=Math.max(u-1,0);a<=Math.min(u+1,w-1);a++){
       const ix=t*w+a
       if(!ids[ix]&&data[ix*4+3]>=limit){q[n++]=ix;ids[ix]=label}
     }
   }
   if(n>=2)boxes.push({x,y,r,b,w:r+1-x,h:b+1-y,cx:(x+r)/2,cy:(y+b)/2,n,label})
 }
 return {boxes:boxes.sort((a,b)=>b.n-a.n),ids}
}
function cut(a,job,key) {
 const w=a.width,h=a.height,{data}=read(a),{c,r}=job,N=c*r
 const {boxes,ids}=components(data,w,h,139)
 const fig=boxes.slice(0,N)
 if(fig.length!==N||fig[N-1].n<fig[0].n*.17||boxes[N]?.n>fig[0].n*.2) {
   throw Error('Bad separation: '+key+' '+JSON.stringify(boxes.slice(0,N+1).map(b=>[b.x,b.y,b.w,b.h,b.n])))
 }
 fig.sort((a,b)=>a.cy-b.cy)
 return Array.from({length:r},(_,j)=>fig.slice(j*c,j*c+c).sort((a,b)=>a.cx-b.cx)).flat().map(b=>{
   const cel=mk(b.w,b.h),d=ctx(cel).createImageData(b.w,b.h)
   for(let y=b.y;y<=b.b;y++)for(let x=b.x;x<=b.r;x++){
     const i=y*w+x,j=(y-b.y)*b.w+x-b.x
     if(ids[i]===b.label){
       d.data[j*4]=data[i*4];d.data[j*4+1]=data[i*4+1];d.data[j*4+2]=data[i*4+2];d.data[j*4+3]=255
     }
   }
   ctx(cel).putImageData(d,0,0)
   return cel
 })
}
const base=80
function calc(cel,b,n){
 const w=cel.width,h=cel.height
 const flat=[141,142,143,111,112].includes(n)||b.w>b.h*1.55
 let f=flat?b.w/w:b.h/h
 if(!flat&&b.h<85)f=.7*f+.3*Math.min(f*1.19,b.w/w)
 if(Math.max(w,h)*f>152)f=152/Math.max(w,h)
 return {f,w:w*f,h:h*f}
}
function mark(g,cel,b,p,n){
 const {f,w,h}=calc(cel,b,n)
 g.fillStyle='#5c6b82';g.fillRect(0,0,159,159)
 g.drawImage(cel,base-w/2,base-h/2,w,h)
 g.fillStyle='rgba(206,241,255,.19)'
 for(let d=20;d<=140;d+=20){g.fillRect(0,d,159,1);g.fillRect(d,0,1,159)}
 g.fillStyle='#fdf4bc';g.font='bold 12px Arial';g.fillText(n,3,14)
 g.font='9px Arial'
 for(let d=20;d<=140;d+=20){
  g.fillStyle=d===80?'#fff':'#abcdde'
  g.fillText(d,d-5,158);g.fillText(d,1,d+3)
 }
 if(p){
   let x=rnd(p[0]-b.cx+base),y=rnd(p[1]-b.cy+base)
   g.strokeStyle='#32ffcb';g.lineWidth=1.2;g.beginPath();g.arc(x+.5,y+.5,5,0,2*Math.PI);g.stroke()
   g.fillStyle='#32ffcb';g.fillRect(x,y,1,1)
 }
}
async function extract(){
 fs.mkdirSync(out+'/cels',{recursive:true})
 const rows=[],missing=[],repairs=require('./retakes.json')
 const extra = []
 for(let [key,job] of Object.entries({...jobs,...repairs})){
   const amended=['thrust','rising','low_cut','back_thrust'].includes(key)
   const file=out+'/parts/'+key+(amended?'_fix':'')+'.png'
   if(!fs.existsSync(file)){missing.push(key);continue}
   let cells
   try{cells=cut(await load(file),job,key)}catch(e){console.log(e.message);continue}
   const revisions={
     walk:['walk_fix','walk_22_fix'],
     flip:['flip_fix'],
     gesture_b:['gesture_fix','gesture_out_fix','gesture_sweep'],
     idle:['chest_fix']
   }
   if(key in revisions){
     for(const name of revisions[key]){
       const fix=require('./'+name+'.json')
       const revised=cut(await load(out+'/parts/'+name+'.png'),fix,name)
       fix.ids.forEach((n,i)=>{
         const j=job.ids.indexOf(n)
         assert(j>=0)
         cells[j]=revised[i]
       })
     }
   }
   for(let [j,n] of job.ids.entries()){
     if(key==='retakes'&&n===139)continue // The last gesture now comes from gesture_out_fix.
     const cel=cells[j],{b,grip}=await world(n)
     if(!process.env.SLOTS||process.env.SLOTS.split(',').includes(String(n)))save(cel,out+'/cels/'+fn(n))
     if(amended||key==='retakes')extra.push({n,b,grip,cel})
     if(key==='retakes')rows.splice(rows.findIndex(o=>o.n===n),1)
     rows.push({n,b,grip,cel})
   }
 }
 for(let s=0;s<246;s+=48){
    const group=rows.filter(({n})=>n>=s&&n<s+48).sort((a,b)=>a.n-b.n)
    if(!group.length)continue
    const p=mk(1280,160*Math.ceil(group.length/8)),g=ctx(p)
    group.forEach(({cel,b,grip,n},i)=>{g.save();g.translate((i%8)*160,160*Math.floor(i/8));mark(g,cel,b,grip,n);g.restore()})
    save(p,out+'/proof'+s+'.png')
 }
 const ap=mk(1280,160*Math.ceil(extra.length/8)),ag=ctx(ap)
 extra.forEach(({cel,b,grip,n},i)=>{ag.save();ag.translate((i%8)*160,160*Math.floor(i/8));mark(ag,cel,b,grip,n);ag.restore()})
 save(ap,out+'/retakes-proof.png')
 console.log(rows.length+' drawings, waiting for '+missing.join(' '))
 assert(!missing.length && rows.length===211)
}
module.exports={mk,ctx,clamp,rnd,read,save,components,calc,bounds,load,world,root,out,fn,base}
if(require.main===module)extract()
