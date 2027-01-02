// Layout front, back, and gesture pose guides without changing the game drawings.
const {mk,ctx,load,save,world,out,fn}=require('./atlas.cjs')
const fs=require('node:fs')
async function board(name,ids,columns,width,height,left,top,z,marked=false,side='ref'){
 const a=mk(width*columns*z,height*z*Math.ceil(ids.length/columns)),g=ctx(a)
 g.imageSmoothingEnabled=false
 for(const [i,n] of ids.entries()){
   const {a:ref,grip}=await world(n),x=i%columns*width*z,y=Math.floor(i/columns)*height*z
   const cel=side==='ref'?ref:await load(out+'/'+side+'/'+fn(n))
   g.fillStyle=i%2?'#6c798c':'#62728c';g.fillRect(x,y,width*z,height*z)
   g.drawImage(cel,left,top,width,height,x,y,width*z,height*z)
   if(marked&&grip){
     g.fillStyle='#ff16ad';g.beginPath();g.arc(x+(grip[0]+.5-left)*z,y+(grip[1]+.5-top)*z,2.8*z,0,Math.PI*2);g.fill()
   }
 }
 save(a,out+'/refs/'+name+'.png')
}
async function main(){
 const poses=[132,133,134,135,136,137,138]
 await board('salute',poses.slice(0,4),4,88,136,205,257,4,true)
 await board('open_hand',poses.slice(4),3,100,136,198,257,4,true)
 await board('chest',[185,186,187,188],4,92,124,199,270,4)
 await board('flip_111',[110],1,104,122,193,252,7,true)
 await board('flip_compare',[109,110,111],3,136,226,177,171,3)
 await board('flip_old',[109,110,111],3,136,226,177,171,3,false,'before_issues/native_frames')
 await board('chest_old',[185,186,187,188],4,92,124,199,270,4,false,'before_issues/native_frames')
 await board('gesture_old',poses,4,100,136,198,257,3,false,'before_issues/native_frames')
}
main()
