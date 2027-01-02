// Use the same cached, lossless cells the local workbench serves. No game writes.
const fs = require('node:fs')
const path = require('node:path')
const {createCanvas, loadImage, GlobalFonts} = require('@napi-rs/canvas')
const {GIFEncoder, quantize, applyPalette} = require('gifenc')
const base = 'http://127.0.0.1:8800/api/p/rangiku_fslayer_pilot/'
const out = path.resolve(__dirname, '../../output/rangiku_fslayer_pilot_v01')
const w = 810, h = 666
const font = 'Microsoft YaHei'
if (fs.existsSync('C:/Windows/Fonts/msyh.ttc')) GlobalFonts.registerFromPath('C:/Windows/Fonts/msyh.ttc', font)

async function get(endpoint) {
  const response = await fetch(base + endpoint)
  if (!response.ok) throw Error(await response.text())
  return response
}
async function atlas(u,side) {
  const split = side === 'new' && u.meta.some(m=>m.foreground_trial)
  const q = new URLSearchParams({asset:'character', unit:u.id, side, box:u.box.join(','),
    weapon:split?'katana:split':'katana', v:side==='native'?u.reference_version:u.version})
  const res = await get('atlas?'+q)
  return loadImage(Buffer.from(await res.arrayBuffer()))
}
function frame(u,k,sheets) {
  const board = createCanvas(w,h), g = board.getContext('2d')
  const {cw,ch,cols,scale} = u.atlas
  if (scale !== 1 || cw>135 || ch>130) throw Error('Check atlas size for '+u.id)
  const {grip:[gx,gy],delay_ms,foreground_trial} = u.meta[k]
  const x = k%cols*cw, y = Math.floor(k/cols)*ch
  g.imageSmoothingEnabled = false
  g.fillStyle='#1c2030'
  g.fillRect(0,0,w,h)
  function title(text,x,y,size,color,align='left') {
    g.fillStyle=color
    g.font='bold '+size+'px "'+font+'"'
    g.textAlign=align
    g.fillText(text,x,y)
  }
  sheets.forEach((sheet,i)=>{
    const l = i*w/2
    const tint = i?'#ffb7c3':'#b7d9ff'
    title(i?'松本乱菊':'原版女鬼剑',l+16,34,23,tint)
    title(i?(foreground_trial?'宽袴分层预览':'松本乱菊动作稿'):'默认装扮',l+387,33,15,'#d3d8e9','right')
    g.fillStyle='#596880'
    g.fillRect(l,50,405,390)
    g.drawImage(sheet,x,y,cw,ch,l+Math.floor((405-cw*3)/2),50+Math.floor((390-ch*3)/2),cw*3,ch*3)
    g.fillStyle='#475470'
    g.fillRect(l,477,405,189)
    g.drawImage(sheet,x+gx-u.box[0]-22,y+gy-u.box[1]-10,45,21,l,477,405,189)
    g.fillStyle=tint
    g.fillRect(l,47,405,3)
    g.fillRect(l+201,477,4,9)
    g.fillRect(l+201,657,4,9)
  })
  g.fillStyle='#1c2030'
  g.fillRect(404,0,2,h)
  title(u.label+'   /   太刀     ·     第 '+(u.frames[k]+1)+' 帧',16,464,16,'#f3f4fd')
  title('握点特写   9×     ·     ('+gx+', '+gy+')',794,464,16,'#e2e5f4','right')
  const rgba = g.getImageData(0,0,w,h).data
  if (!k) fs.writeFileSync(path.join(out,'grip_check',u.frames[0]<100?'idle.png':'run.png'),board.toBuffer('image/png'))
  return {rgba,delay:delay_ms}
}
async function main() {
  const assets = (await (await get('state')).json()).assets
  const units = assets.find(a=>a.id==='character').units
  const gif=GIFEncoder()
  fs.mkdirSync(path.join(out,'grip_check'),{recursive:true})
  for (const u of units) {
    const sheets = await Promise.all(['native','new'].map(side=>atlas(u,side)))
    const frames = u.frames.map((_,k)=>frame(u,k,sheets))
    const samples = Buffer.concat(frames.map(f=>Buffer.from(f.rgba)))
    const palette = quantize(new Uint8Array(samples),256)
    for (const f of frames) f.indexed = applyPalette(f.rgba,palette)
    const count = u.frames[0]===9 ? 2 : 4
    for(let n=0;n<count;n++)for(const f of frames)
      gif.writeFrame(f.indexed,w,h,{palette,delay:f.delay,repeat:0})
  }
  gif.finish()
  fs.writeFileSync(path.join(out,'Rangiku-compare.gif'),gif.bytesView())
}
main().catch(e=>{console.error(e);process.exitCode=1})
