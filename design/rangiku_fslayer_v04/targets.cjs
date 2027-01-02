const {mk,ctx,save,out,fn,load}=require('./atlas.cjs')
const masks=require(out+'/contacts.json'),cfg=require(out+'/guide-patch.json')
const items=process.argv.slice(2).map(Number)
;(async()=>{
const board=mk(8*150,Math.ceil(items.length/8)*150),g=ctx(board)
for(const [i,n] of items.entries()){
 let [x,y]=cfg.review_frames[n].grip
 g.save();g.translate(i%8*150,Math.floor(i/8)*150)
 g.fillStyle='#727E91';g.fillRect(0,0,149,149)
 g.imageSmoothingEnabled=false
 g.drawImage(await load(out+'/native_frames/'+fn(n)),x-18,y-18,37,37,0,0,148,148)
 const idx=Number(process.env.W||0)
 g.fillStyle='#ffffa3';for(let k of masks[n][idx]){
   let px=k%49-24,py=Math.floor(k/49)-24;if(Math.abs(px)<=18&&Math.abs(py)<=18)g.fillRect(72+px*4,72+py*4,4,4)
 }
 g.fillStyle='#fff';g.font='bold 15px Arial';g.fillText(''+n,2,16)
 g.fillStyle='#0ff';g.fillRect(72,72,4,4)
 for(let d of [-10,-5,5,10]){
   g.fillRect(72+d*4,72,2,2);g.fillRect(72,72+d*4,2,2)
 }
 g.restore()
}
save(board,out+'/targets.png')
})()

