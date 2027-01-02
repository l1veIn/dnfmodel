// Compare the same walking slots at a fixed world-space origin, no per-pose recentering.
const {mk,ctx,load,save,out,fn,read}=require('./atlas.cjs')
const {GIFEncoder, quantize, applyPalette}=require('../rangiku_fslayer_pilot/node_modules/gifenc')
const fs=require('node:fs'),crypto=require('node:crypto'), assert=require('node:assert/strict')
const old=out+'/before_walk', dest=out+'/qa', ids=Array.from({length:10},(_,i)=>i+13)
const pink='#ffb7c6',light='#cfe2fc',white='#f5f4ff',slate='#192134',base='#63738b'
function rect(g,c,x,y,w,h){g.fillStyle=c;g.fillRect(x,y,w,h)}
function type(g,s,x,y,c=white,size=17){g.fillStyle=c;g.font='bold '+size+'px "Microsoft YaHei"';g.fillText(s,x,y)}
async function main(){
 const snapshot=JSON.parse(fs.readFileSync(old+'/checksums.json','utf8')), changes=[]
 // Reproduce the walk review independently of later edits outside its 10 slots.
 const next=out+'/before_issues/checksums.json'
 const baseline=new Map(fs.existsSync(next)?require(next).map(f=>[f.File,f.Hash.toLowerCase()]):[])
 for(const f of snapshot){
   const slot=Number.parseInt(f.File)
   const hash=!ids.includes(slot)&&baseline.has(f.File)?baseline.get(f.File):crypto.createHash('sha256').update(fs.readFileSync(out+'/native_frames/'+f.File)).digest('hex')
   if(hash!==f.Hash.toLowerCase()) changes.push(slot+1)
 }
 assert.equal(snapshot.length,246)
 assert.deepEqual(changes,[19,20,21,22])
 const clip=JSON.parse(fs.readFileSync(dest+'/report.json','utf8')).actions.find(q=>q.name==='走路')
 const board=mk(5*300,2*436),b=ctx(board),sheet=mk(4*287,2*402),s=ctx(sheet)
 rect(b,slate,0,0,board.width,board.height);b.imageSmoothingEnabled=false
 rect(s,slate,0,0,sheet.width,sheet.height);s.imageSmoothingEnabled=false
 const pages=[],W=640,H=498
 for(const [i,n] of ids.entries()){
   const files=[old,out].map(p=>p+'/native_frames/'+fn(n))
   const png=fs.readFileSync(files[1])
   const row=clip.frames[i]
   assert.equal(row.slot,n)
   assert.equal(crypto.createHash('sha256').update(png).digest('hex'),row.sha256)
   const [a1,a2]=await Promise.all(files.map(load))
   const x=i%5*300,y=Math.floor(i/5)*436
   rect(b,base,x+1,y+1,298,400)
   b.drawImage(a2,196,263,99,133,x+1,y+1,297,399)
   type(b,'第 '+(n+1)+' 帧',x+14,y+425,changes.includes(n+1)?pink:light,16)
   const c=mk(W,H),g=ctx(c)
   g.imageSmoothingEnabled=false
   rect(g,slate,0,0,W,H)
   for(const [k,body] of [a1,a2].entries()){
     const l=k*321,accent=k?pink:light,title=k?'修正后':'修正前'
     type(g,title,l+19,30,accent,19)
     rect(g,accent,l,44,319,3)
     rect(g,base,l,47,319,396)
     g.drawImage(body,194,263,106,132,l,47,318,396)
     if(changes.includes(n+1)){
       const sx=(n-18)*287,sy=k*402
       rect(s,base,sx+1,sy+1,285,364)
       s.drawImage(body,199,269,95,121,sx+1,sy+1,285,363)
       type(s,title+'   ·   第 '+(n+1)+' 帧',sx+17,sy+390,accent)
     }
   }
   type(g,'第 '+(n+1)+' 帧',18,477,changes.includes(n+1)?pink:white,17)
   type(g,'走路    /    3 倍慢放',462,477,light,16)
   for(let t=0;t<10;t++)rect(g,t===i?white:(changes.includes(t+14)?'#bb798d':'#586e89'),138+28*t,t===i?460:464,23,t===i?14:6)
   pages.push(read(c).data)
 }
 const gif=GIFEncoder(),palette=quantize(new Uint8Array(Buffer.concat(pages.map(p=>Buffer.from(p)))),256)
 pages.forEach((p,i)=>gif.writeFrame(applyPalette(p,palette),W,H,{palette:i?undefined:palette,delay:clip.frames[i].delay*3,repeat:0}))
 gif.finish()
 fs.writeFileSync(dest+'/walk-slow.gif',gif.bytesView())
 save(board,dest+'/walk-poses.png')
 save(sheet,dest+'/walk-correction.png')
 console.log('Changed workbench frames',changes,'Unchanged',snapshot.length-changes.length)
}
main()
