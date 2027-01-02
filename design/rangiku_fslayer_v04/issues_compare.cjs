// Freeze the reviewed poses and compile only changed frames for quick inspection.
const {mk,ctx,load,read,fn,out,world,components}=require('./atlas.cjs')
const fs=require('node:fs'),crypto=require('node:crypto'),assert=require('node:assert/strict')
const {GIFEncoder,quantize,applyPalette}=require('../rangiku_fslayer_pilot/node_modules/gifenc')
const dest=out+'/qa',old=out+'/before_issues',snap=require(old+'/checksums.json')
const report=require(dest+'/report.json'),reg=require(out+'/registration.json')
const ids=[132,133,134,135,136,137,138,139,185,186,187,188,110]
function label(g,s,x,y,pink=false,size=18){g.font='bold '+size+'px "Microsoft YaHei"';g.fillStyle=pink?'#ffb1c0':'#deecff';g.fillText(s,x,y)}
async function main(){
 assert.equal(snap.length,246)
 const changed=snap.filter(f=>f.Hash.toLowerCase()!==crypto.createHash('sha256').update(fs.readFileSync(out+'/native_frames/'+f.File)).digest('hex')).map(f=>parseInt(f.File))
 assert.deepEqual(changed,[...ids].sort((a,b)=>a-b))
 assert.equal(report.errors.length,0)
 const c=mk(676,501),g=ctx(c),pages=[]
 for(const [index,n] of ids.entries()){
    const action=report.actions.find(a=>a.frames.some(r=>r.slot===n)),row=action.frames.find(r=>r.slot===n)
    const file=out+'/native_frames/'+fn(n)
    assert.equal(crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex'),row.sha256)
    assert.equal(row.notes.length,0)
    assert.ok(Object.values(row.equipment).every(e=>e.dst.touch&&e.dst.skin<=1))
    const before=await load(old+'/native_frames/'+fn(n)),after=await load(file)
    const data=read(after).data
    assert.equal(components(data,500,500,128).boxes.length,1)
    if(n>=185){
      const {b}=await world(n)
      assert.deepEqual([reg[n].box[1],reg[n].box[3]],[b.y,b.b])
      // Head translation must leave every pixel of the upper 23 rows intact.
      const master=read(await load(out+'/native_frames/'+fn(185))).data
      assert.deepEqual(data.slice(b.y*2000,(b.y+23)*2000),master.slice(280*2000,303*2000))
    }
    g.fillStyle='#1a2132';g.fillRect(0,0,c.width,c.height)
    g.imageSmoothingEnabled=false
    for(const [i,cel] of [before,after].entries()){
       const x=i*340
       label(g,i?'修正后':'修正前',x+15,29,!!i)
       g.fillStyle=i?'#ffb1c0':'#c8e1ff';g.fillRect(x,41,336,3)
       g.fillStyle='#61718b';g.fillRect(x,44,336,411)
       g.drawImage(cel,n===110?193:188,n===110?247:256,112,137,x,44,336,411)
    }
    label(g,action.name,16,486)
    label(g,'第 '+(n+1)+' 帧',212,486,true)
    label(g,n===110?'翻转关键帧':'动作慢放',572,486,false,17)
    g.fillStyle='#ffb1c0';g.fillRect(0,498,Math.round((index+1)/ids.length*676),3)
    pages.push({data:read(c).data,delay:n===110?1900:n===139||n===188?850:row.delay*4})
 }
 const enc=GIFEncoder(),pal=quantize(new Uint8Array(Buffer.concat(pages.map(p=>Buffer.from(p.data)))),256)
 pages.forEach(({data,delay},i)=>enc.writeFrame(applyPalette(data,pal),c.width,c.height,{palette:i?undefined:pal,delay,repeat:0}))
 enc.finish()
 fs.writeFileSync(dest+'/issues-1-3.gif',enc.bytesView())
 console.log('Changed',changed.map(n=>n+1),'Unchanged',snap.length-changed.length,'Walk intact')
}
main()
