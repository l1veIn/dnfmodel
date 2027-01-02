const {mk,ctx,save,read,out,components}=require('./atlas.cjs')
const {loadImage}=require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const base='http://127.0.0.1:8800/api/p/rangiku_fslayer_v04/'
async function compare(){
const u=(await(await fetch(base+'state')).json()).assets[0].units.find(u=>u.frames.includes(110))
const board=mk(5*240,2*480),g=ctx(board)
g.imageSmoothingEnabled=false
for(const [i,side] of ['native','new'].entries()){
 for (const [j,w] of ['0','katana','sswd','lswd','club'].entries()){
   const q=new URLSearchParams({asset:'character',unit:u.id,side,weapon:w,box:u.box.join(','),k:1,v:side==='native'?u.reference_version:u.version})
   const r=await fetch(base+'frame?'+q),a=mk(500,500)
   ctx(a).drawImage(await loadImage(Buffer.from(await r.arrayBuffer())),u.box[0],u.box[1])
   g.fillStyle='#61708b';g.fillRect(j*240,i*480,239,479)
   g.drawImage(a,267,272,24,48,j*240,i*480,240,480)
   console.log(side,w,components(read(a).data,500,500).boxes.filter(b=>b.n>=2).map(b=>[b.x,b.y,b.n]))
 }
}
save(board,out+'/qa/flip-grip.png')
}
compare()
