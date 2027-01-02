// Paired full-body views at a common origin, using the workbench equipment layers.
const {mk,ctx,load,save,out,fn,world}=require('./atlas.cjs')
const {loadImage}=require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const base='http://127.0.0.1:8800/api/p/rangiku_fslayer_v04/'
async function getUnit(u,n,side,weapon='katana'){
 const q=new URLSearchParams({asset:'character',unit:u.id,side,weapon,box:u.box.join(','),k:u.frames.indexOf(n),v:side==='native'?u.reference_version:u.version})
 const r=await fetch(base+'frame?'+q)
 if(!r.ok)throw Error(await r.text())
 const img=await loadImage(Buffer.from(await r.arrayBuffer())),a=mk(500,500)
 ctx(a).drawImage(img,u.box[0],u.box[1]);return a
}
async function sheet(u,name,ids,cols,left,top,width,height,z,mode){
 const types=mode==='before'?['before','after']:['native','new']
 const a=mk(width*z*cols,Math.ceil(ids.length/cols)*(height*z*2+28)),g=ctx(a)
 g.imageSmoothingEnabled=false
 g.fillStyle='#1a2235';g.fillRect(0,0,a.width,a.height)
 for(let [i,n] of ids.entries()){
   const x=i%cols*width*z,y=Math.floor(i/cols)*(height*z*2+28)
   for(let [k,side]of types.entries()){
     const v=y+height*z*k
     const cel=side==='before'?await load(out+'/before_issues/native_frames/'+fn(n)):side==='after'?await load(out+'/native_frames/'+fn(n)):await getUnit(u,n,side)
     g.fillStyle=k?'#596982':'#667994';g.fillRect(x,v,width*z-1,height*z-1)
     g.drawImage(cel,left,top,width,height,x,v,width*z,height*z)
     g.fillStyle='#e9f0ff';g.font='bold 14px "Microsoft YaHei"'
     g.fillText((mode==='before'?['修正前','修正后']:['原版','新版'])[k],x+6,v+18)
   }
   g.fillStyle='#ffbbce';g.font='bold 15px "Microsoft YaHei"';g.fillText('第 '+(n+1)+' 帧',x+8,y+height*z*2+20)
 }
 save(a,out+'/qa/'+name+(mode==='before'?'-fix':'-equip')+'.png')
}
async function main(){
 const u=(await(await fetch(base+'state')).json()).assets[0].units
 for(let x of ['before','equip']){
    await sheet(u.find(v=>v.frames.includes(110)),'flip111',[110],1,186,245,142,126,3,x)
    await sheet(u.find(v=>v.frames.includes(185)),'chest',[185,186,187,188],4,198,266,97,126,3,x)
    await sheet(u.find(v=>v.frames.includes(132)),'gesture',[132,133,134,135,136,137,138,139],4,192,253,100,138,3,x)
 }
}
main()
