// Read-only comparison between two workbench projects with identical equipment.
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const {createCanvas,loadImage} = require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const {GIFEncoder,quantize,applyPalette} = require('../rangiku_fslayer_pilot/node_modules/gifenc')
const out=path.resolve(__dirname,'../../output',require('./patch.json').out)
async function get(url) {
  const response=await fetch(url)
  if(!response.ok)throw Error(await response.text())
  return response
}
async function load(v) {
  const base='http://127.0.0.1:8800/api/p/rangiku_fslayer_pilot_v0'+v+'/'
  const data=await (await get(base+'state')).json()
  const u=data.assets.find(a=>a.id==='character').units.find(a=>a.id==='叉腰待机')
  const q=new URLSearchParams({asset:'character',unit:u.id,side:'new',weapon:'katana:split',v:u.version,box:u.box.join(',')})
  const img=await loadImage(Buffer.from(await (await get(base+'atlas?'+q)).arrayBuffer()))
  assert.deepEqual(u.frames,[9,10,11,12])
  assert.equal(u.atlas.scale,1)
  return {img,u}
}

async function main() {
  const versions=await Promise.all([load(2),load(3)])
  const w=896,h=552
  const pages=versions[1].u.meta.map((m,i)=>{
    const page=createCanvas(w,h),g=page.getContext('2d')
    g.imageSmoothingEnabled=false
    g.fillStyle='#1a1d28';g.fillRect(0,0,w,h)
    versions.forEach(({img,u},j)=>{
      const x=j*448, {cols,cw,ch}=u.atlas
      assert.deepEqual(u.meta[i].grip,m.grip)
      g.fillStyle=j?'#ffb5c2':'#d1d9ec'
      g.font='bold 20px "Microsoft YaHei"'
      g.fillText(j?'v03   自然垂带':'v02   原待机',x+20,32)
      g.fillRect(x,48,448,3)
      g.fillStyle='#5c6a82';g.fillRect(x,51,448,501)
      g.drawImage(img,(i%cols)*cw+199-u.box[0],Math.floor(i/cols)*ch+267-u.box[1],112,125,x,51,448,500)
      g.fillStyle='#dadce7';g.font='16px "Microsoft YaHei"'
      g.fillText('第 '+(m.i+1)+' 帧',x+360,31)
    })
    g.fillStyle='#1a1d28';g.fillRect(447,0,2,h)
    return {rgba:g.getImageData(0,0,w,h).data,delay:m.delay_ms}
  })
  const gif=GIFEncoder()
  const palette=quantize(new Uint8Array(Buffer.concat(pages.map(p=>Buffer.from(p.rgba)))),256)
  pages.forEach(({rgba,delay},i)=>gif.writeFrame(applyPalette(rgba,palette),w,h,
    {palette:i?undefined:palette,repeat:0,delay}))
  gif.finish()
  fs.writeFileSync(path.join(out,'idle-compare.gif'),gif.bytesView())
}
main().catch(err=>{console.error(err);process.exitCode=1})
