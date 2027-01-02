// Register the full body, preserving the painted contour from shoulder to fingertips.
// No arm grafts or replacement with the old skin. Movement in held frames follows the rig.
const {mk,ctx,clamp,rnd,read,save,components,calc,bounds,load,world,root,out,fn,base}=require('./atlas.cjs')
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')
const cfg=require('./patch.json'),anchors=require('./anchors.json'),sheet=require('./prompts.json')
const dest=out+'/native_frames',old=root+'/output/rangiku_fslayer_pilot_v02/native_frames/'
const reuse={171:169,173:169,189:91,216:191,217:195,218:196,219:197,220:198,221:199,235:233}
const changed=require('./contact_shift.json')
const holds={1:0,2:0,3:0,10:9,11:9,12:9,147:146,148:146,149:146,186:185,187:185,188:185,233:232,234:232,239:238}
const phase={1:1,2:2,3:1,10:1,11:2,12:1,147:1,148:2,149:1,186:1,187:2,188:1,233:1,234:2,239:1}
function palm(cel,b,n){
 const {w,h,f}=calc(cel,b,n),[ax,ay]=anchors[n]||[base,base]
 const ox=base-w/2,oy=base-h/2
 const d=read(cel).data
 let sx=0,sy=0,wt=0,nearest=100
 for(let j=0;j<cel.height;j++)for(let i=0;i<cel.width;i++){
   if(Math.abs(ox+(i+.5)*f-ax)>6||Math.abs(oy+(j+.5)*f-ay)>6)continue;const k=(j*cel.width+i)*4
   if(!d[k+3]||d[k]<135||d[k]-d[k+2]<20||d[k+1]-d[k+2]<4||d[k+1]<d[k]*.53)continue
   const x=ox+(i+.5)*f,y=oy+(j+.5)*f,r=Math.hypot(x-ax,y-ay)
   if(Math.abs(x-ax)>6||Math.abs(y-ay)>6)continue; if(r<nearest)nearest=r
   if(r>5.5)continue
   let q=Math.exp(-r*r/10)
   sx+=x*q;sy+=y*q;wt+=q
 }
 const x=wt?sx/wt:ax,y=wt?sy/wt:ay
 return {f,w,h,x,y,px:x-ox,py:y-oy,nearest}
}
async function measure(n){
 const {b,grip}=await world(n),cel=await load(out+'/cels/'+fn(n))
 assert(!grip||anchors[n],'Unmarked '+n)
 const p=palm(cel,b,n)
 const dx=grip?grip[0]-b.cx+base-p.x:0, dy=grip?grip[1]-b.cy+base-p.y:0
 return {cel,n,b,grip,p,dx,dy}
}
async function inspect(){
 const rows=[]
 for(let n=0;n<246;n++){
   if(n in reuse||n in holds||n===7||n===8||n===9||cfg.keep_frames.frames.includes(n))continue
   const {p,b,dx,dy,grip}=await measure(n)
   rows.push({n,H:b.h,W:b.w,base:b.b,hand:grip,fit:[rnd(dx),rnd(dy)],near:grip?+p.nearest.toFixed(1):null,foot:grip?rnd(grip[1]+p.h-p.py-b.b):0})
 }
 fs.writeFileSync(out+'/fit.json',JSON.stringify(rows))
 console.log(rows.filter(r=>r.near>1.6||Math.abs(r.foot)>6||Math.abs(r.fit[0])>9||r.n<23).map(r=>[r.n,r.H,r.W,r.base,r.near,r.fit.join('/'),r.foot].join(' ')).join('\n'))
}
if(process.argv.includes('--measure'))inspect()


// Final alignment uses the planted sole as the baseline and a rigid 5px palm.
// The residual tapers over the surrounding cloth. The root and face stay stable
// during the two walking strides and the costume is never separated into limbs.
function render({cel,n,b,grip,p,dx,dy}){
 const {data}=read(cel),C=cel.width,H=cel.height
 const high=[143,141,142,111,112,113,110,109].includes(n)
 const walk=n>=13&&n<=22
 const ygoal=b.b+1,xgoal=b.cx+.5
 const dist=grip?ygoal-grip[1]-.5:p.h
 const gesture=n>=132&&n<=139
 const fixedHeight=gesture||walk||n===185||n===110
 // The single dark outline above the hair is part of the final height.
 const sy=n===185?(p.h-1)/p.h:n===143?1.28:n===174||n===175?1.095:n===42?1.085:n===144?1.17:grip&&dist>20&&!fixedHeight?clamp(dist/(p.h-p.py),.947,1.058):1
 const sx=n===143?1.065:walk?1:1+(sy-1)*.42
 let x0=xgoal-sx*p.w/2,y0=ygoal-sy*p.h
 const gx=grip?grip[0]+.5:0,gy=grip?grip[1]+.5:0
 if(grip)x0=gx-p.px*sx-clamp(dx*.19,-3.5,3.5)
 if(walk){
   let sum=0,points=0
   for(let y=0;y<H*.17;y++)for(let x=0;x<C;x++){
     const k=4*(y*C+x)
     if(data[k+3]&&data[k]>135&&data[k+1]>data[k+2]+25){sum+=x;points++}
   }
   if(points)x0=250-sum/points*p.f
 }
 if(gesture||n===110)x0=gx-p.px
 // Keep the planted heels stable when the sleeve opens. The scarf changes the
 // bounding box, so using the center of the ink here causes a sideways slide.
 if(n>=136&&n<=138)x0+=3.5
 if(n===185)x0=gx-p.px*sx+3.25
 if(n===174||n===175)x0+=8
 if(n===144)x0-=8
 if(n===39||n===40||n===42)x0+=5
 if(n===226)x0+=7; if(n===92)x0-=5
 if(high&&grip)y0=gy-p.py*sy
 // Use the upper palm for vertical placement, with only a short correction at
 // the lower wrist. Both hands must span the gaps in the original game layers.
 if(n===110)y0=285.6-(43.06-base+p.h/2)
 if(grip&&dist<12&&!high)y0=gy-p.py*sy
 let ax=grip?gx-x0-p.px*sx:0,ay=grip?gy-y0-p.py*sy:0
 if(walk&&Math.abs(ax)>10){x0+=ax-Math.sign(ax)*10;ax=Math.sign(ax)*10}
 if(Math.abs(ay)>12){y0+=ay-Math.sign(ay)*12;ay=Math.sign(ay)*12}
 // A second fist sits above the first in the flip. Register both with a
 // rigid rotation about the lower palm. No distortion near the hair.
 const theta=n===110?Math.atan2(p.x-108.17,p.y-43.06):0
 const co=Math.cos(theta),si=Math.sin(theta)
 const margin=theta?Math.ceil(Math.abs(si)*Math.max(p.w,p.h)):0
 const x1=Math.floor(x0+Math.min(0,ax))-3-margin,y1=Math.floor(y0+Math.min(0,ay))-3-margin
 const w=Math.ceil(p.w*sx+Math.abs(ax))+7+2*margin,h=Math.ceil(p.h*sy+Math.abs(ay))+7+2*margin
 const target=mk(500,500),g=ctx(target),small=g.createImageData(w,h),s=small.data
 const rad=n===110?10:Math.max(23,Math.abs(ay)*2.4,Math.abs(ax)*2.5)
 const emphasis=[92,93].includes(n)?.39:[30,34,39,40,67,122,212,225,227].includes(n)?.30:.22
 const fx=1/(p.f*sx),fy=1/(p.f*sy)
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
   let rr=0,gg=0,bb=0,num=0,dark=255
   for(let a=0;a<5;a++)for(let u=0;u<5;u++){
     const tx=x1+x+(u+.5)/5,ty=y1+y+(a+.5)/5
     const xx=theta?gx+co*(tx-gx)+si*(ty-gy):tx
     const yy=theta?gy-si*(tx-gx)+co*(ty-gy):ty
     const d=Math.sqrt((xx-gx)**2+(yy-gy)**2)
     const q=clamp((d-5)/rad,0,1),t=1-q*q*(3-2*q)
     const knuckle=changed[n] ? emphasis*Math.max(0,1-(d/10)**2)**2 : 0
     const v=Math.floor((yy-y0-ay*t-knuckle*(yy-gy))*fy),z=Math.floor((xx-x0-ax*t-knuckle*(xx-gx))*fx)
     if(v<0||v>=H||z<0||z>=C)continue
     const i=4*(v*C+z)
     if(!data[i+3])continue
     rr+=data[i];gg+=data[i+1];bb+=data[i+2];num++
     dark=Math.min(dark,(data[i]+data[i+1]+data[i+2])/3)
   }
   if(num<8)continue
   const j=4*(y*w+x),l=(rr+gg+bb)/(3*num),edge=num<18
   for(let k=0;k<3;k++){
     let value=k===0?rr:k===1?gg:bb
     const c=(l-52)*1.08+52-Math.max(0,l-159)*.20+(value/num-l)*1.32-.12*(l-dark)
     s[j+k]=edge?.5*c+.5*[42,23,45][k]:c
   }
   s[j+3]=255
 }
 const raw=s.slice(),{ids,boxes}=components(raw,w,h),main=boxes[0].label
 for(let i=w+1;i<w*h-w-1;i++){
   const j=4*i
   if(ids[i]!==main){s.fill(0,j,j+4);continue}
   const ns=[i-1,i+1,i-w,i+w].filter(v=>ids[v]===main)
   if(ns.length<4&&raw[j]>135&&raw[j+1]-raw[j+2]>2){
     for(const v of [i-1,i+1,i-w,i+w])if(!ids[v])s.set([56,30,40,255],v*4)
   }
   if(ns.length)for(let k=0;k<3;k++)s[j+k]=raw[j+k]+.53*(raw[j+k]-ns.reduce((a,v)=>a+raw[4*v+k],0)/ns.length)
 }
 g.putImageData(small,x1,y1)
 return {target,alignment:[ax,ay,sy].map(v=>+v.toFixed(2)),off:grip?+p.nearest.toFixed(1):null}
}
async function hold(n,src){
 const master=await load(dest+'/'+fn(src)),{b}=await world(src)
 const can=mk(500,500),g=ctx(can),p=phase[n]
 g.imageSmoothingEnabled=false
 const grip=cfg.review_frames[n].grip,initial=cfg.review_frames[src].grip
 const rise=grip&&initial?initial[1]-grip[1]:p
 const chest=b.y+rnd(.27*b.h),hem=b.y+rnd(.55*b.h)
 // Sample adjacent rows of the same master at each height, leaving soles fixed.
 const painted=bounds(read(master).data,master.width,master.height)
 const pad=Math.max(Math.abs(rise),3)+1
 for(let y=Math.max(0,painted.y-pad);y<=Math.min(master.height-1,painted.b+pad);y++){
   let dy=0,dx=0
   if(src===146)dx=-rnd(p*Math.max(0,1-Math.abs(y-chest)/12))
   else if(src===238){dx=-rnd(3*clamp((hem+26-y)/26,0,1));dy=-rnd(clamp((hem+26-y)/26,0,1))}
   else{
     const low=src===9?340:src===185?341:src===0?340:hem+4
     const top=src===9?289:b.y+17
     const weight=(src===185?1:clamp((y-top)/10,0,1))*clamp((low-y)/10,0,1)
     dy=-rnd(rise*weight)
     if(src===185){
       // The original head stays centered. Only the lower fist travels sideways.
       const shift=rnd((grip[0]-initial[0])*clamp(1-Math.abs(y-grip[1])/18,0,1))
       const seam=initial[0]+13
       g.drawImage(master,0,y-dy,seam,1,shift,y,seam,1)
       g.drawImage(master,seam,y-dy,500-seam,1,seam,y,500-seam,1)
       continue
     }
     if(src===0&&rise===0)dy=-rnd(p*Math.max(0,1-Math.abs(y-chest)/12))
   }
   g.drawImage(master,0,y-dy,500,1,dx,y,500,1)
 }
 return can
}
async function main(){
 fs.mkdirSync(dest,{recursive:true})
 const reg=[],overview=mk(1600,Math.ceil(246/10)*164),gg=ctx(overview)
 const partial=process.env.SLOTS && new Set(process.env.SLOTS.split(',').map(Number))
 const prior=partial&&fs.existsSync(out+'/registration.json')&&JSON.parse(fs.readFileSync(out+'/registration.json','utf8'))
 gg.imageSmoothingEnabled=false
 for(let n=0;n<246;n++){
   const file=dest+'/'+fn(n),grip=cfg.review_frames[n].grip
   let can,source='cel',alignment,off
   if(partial&&!partial.has(n)){
     if(!prior)continue
     assert.equal(prior[n].n,n)
     ;({source,alignment,off}=prior[n])
     can=await load(file)
   }else if(n===9||cfg.keep_frames.frames.includes(n)){
     source='v02';fs.copyFileSync(old+fn(n),file);can=await load(file)
   }else if(n===7||n===8){
     // Small settling gesture at the end of the idle raise. Keep the planted arm still.
     source='settle 6';const m=await load(dest+'/'+fn(6));can=mk(500,500)
     const g=ctx(can);g.drawImage(m,0,0);g.imageSmoothingEnabled=false
     for(let y=274;y<322;y++){
       const f=clamp((320-y)/20,0,1)
       g.clearRect(260,y,20,1)
       g.drawImage(m,260,y-rnd(f*(n===7?1:3)),18,1,260,y,18+rnd(f*(n===7?1:3)),1)
     }
     save(can,file)
   }else if(n in reuse){
     source='repeat '+reuse[n];can=await load(dest+'/'+fn(reuse[n]))
     const origin=cfg.review_frames[reuse[n]].grip
     if(grip&&origin&&(origin[0]!==grip[0]||origin[1]!==grip[1])){
       const a=mk(500,500);ctx(a).drawImage(can,grip[0]-origin[0],grip[1]-origin[1]);can=a
     }
     save(can,file)
   }else if(n in holds){
     source='held '+holds[n];can=await hold(n,holds[n]);save(can,file)
   }else{
     const res=render(await measure(n))
     can=res.target;alignment=res.alignment;off=res.off;save(can,file)
   }
   const {b}=await world(n),data=read(can).data,bb=bounds(data,500,500,128)
   const covered=grip?Boolean(data[(500*grip[1]+grip[0])*4+3]):null
   const row={n,source,grip,covered,box:[bb.x,bb.y,bb.r,bb.b],foot:bb.b-b.b,head:bb.y-b.y,alignment,off}
   reg.push(row)
   const x=n%10*160,y=Math.floor(n/10)*164
   gg.fillStyle=n%2?'#576984':'#637796';gg.fillRect(x,y,160,164)
   gg.fillStyle='#ffe7bb';gg.font='11px Arial';gg.fillText(''+n,x+3,y+14)
   gg.drawImage(can,rnd(bb.cx)-80,bb.b-157,160,164,x,y,160,164)
   if(!covered&&grip||Math.abs(row.foot)>3||off>1.3)console.log(n,bb.h+'px',row.foot,alignment,off,covered)
 }
 if(partial&&!prior)return
 fs.writeFileSync(out+'/registration.json',JSON.stringify(reg,null,2))
 save(overview,out+'/contact.png')
 console.log('Frames:',reg.length,'at grip:',reg.filter(r=>r.covered).length,'of',reg.filter(r=>r.grip).length)
}
if(!process.argv.includes('--measure'))main()

