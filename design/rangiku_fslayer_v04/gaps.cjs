const {ctx,read,save,mk,out,components}=require('./atlas.cjs')
const {loadImage}=require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const base='http://127.0.0.1:8800/api/p/rangiku_fslayer_v04/'
const report=[],fs=require('node:fs')
async function atlas(u,side,weapon){
 const q=new URLSearchParams({asset:'character',unit:u.id,side,weapon,box:u.box.join(',')})
 const image=await loadImage(Buffer.from(await(await fetch(base+'atlas?'+q)).arrayBuffer()))
 const {cw,ch,cols,rows}=u.atlas
 const g=ctx(mk(image.width,image.height));g.drawImage(image,0,0)
 return u.frames.map((n,k)=>g.getImageData(k%cols*cw,Math.floor(k/cols)*ch,cw,ch))
}
async function main(){
 const units=(await(await fetch(base+'state')).json()).assets.find(q=>q.id==='character').units
 for(const u of units){
   for(const w of ['katana','sswd','lswd','club']){
    const pair=await Promise.all(['native','new'].map(side=>atlas(u,side,w+(side==='new'&&u.id==='叉腰待机'?':split':''))))
    for(const [k,n] of u.frames.entries()){
     const [before,after]=pair.map(cels=>{
       const {data,width,height}=cels[k]
       return components(data,width,height,50).boxes.filter(b=>b.n>=5).slice(1).map(b=>[b.n,b.x+u.box[0],b.y+u.box[1],b.w,b.h])
     })
     if(after.length)report.push({n,w,before,after})
    }
   }
 }
 fs.writeFileSync(out+'/islands.json',JSON.stringify(report,null,1))
 for(const n of [...new Set(report.map(r=>r.n))]){
    const items=report.filter(r=>r.n===n)
    console.log(n,items.map(r=>r.w+':'+r.before.map(b=>b[0])+'->'+r.after.map(b=>b[0])).join(' '),items[0].after[0])
 }
}
main()
