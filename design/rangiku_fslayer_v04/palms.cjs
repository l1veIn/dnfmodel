const {mk,ctx,calc,load,fn,world,out,save}=require('./atlas.cjs'),a=require('./anchors.json')
const nums=Object.keys(a).map(Number)
;(async()=>{
const c=mk(12*98,Math.ceil(nums.length/12)*88),g=ctx(c)
for(const [i,n]of nums.entries()){
 const cel=await load(out+'/cels/'+fn(n)),{b}=await world(n),{w,h}=calc(cel,b,n)
 g.save();g.translate((i%12)*98-101,Math.floor(i/12)*88-66)
 g.fillStyle='#687594';g.fillRect(101,66,97,87)
 const [px,py]=a[n],x=150-4*px,y=110-4*py
 g.save();g.beginPath();g.rect(101,66,97,87);g.clip()
 g.drawImage(cel,x+(80-w/2)*4,y+(80-h/2)*4,w*4,h*4)
 g.strokeStyle='#29f5bf';g.beginPath();g.arc(150,110,10,0,Math.PI*2);g.stroke()
 g.fillStyle='#29f5bf';g.fillRect(149,109,2,2)
 g.fillStyle='#fff';g.font='14px Arial';g.fillText(n,103,80)
 g.restore();g.restore()
}
save(c,out+'/detail.png')
})()

