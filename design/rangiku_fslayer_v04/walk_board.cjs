// Arrange the four full cels as a 2x2 registration sheet for one retake.
const {mk,ctx,save,out,fn,load,world}=require('./atlas.cjs')
const fs=require('node:fs')
async function board() {
 const a=mk(720,912), b=mk(720,912),g=ctx(a),h=ctx(b)
 h.imageSmoothingEnabled=false
 h.fillStyle='#808080';h.fillRect(0,0,b.width,b.height)
 for(let i=0;i<4;i++){
   const n=i+18,src=await load(out+'/before_walk/cels/'+fn(n))
   const x=i%2*360+180,y=Math.floor(i/2)*456+430
   g.drawImage(src,x-Math.floor(src.width/2),y-src.height)
   const {a:ref,b:r,grip}=await world(n)
   const ox=x-Math.round(r.cx)*3.5,oy=y-r.b*3.5
   h.drawImage(ref,ox,oy,1750,1750)
   h.fillStyle='#f541aa';h.beginPath();h.arc(ox+grip[0]*3.5,oy+grip[1]*3.5,8,0,Math.PI*2);h.fill()
 }
 save(a,out+'/refs/walk_old.png')
 save(b,out+'/refs/walk_poses.png')
}
board()
