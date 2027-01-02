// Breathing cycle for the four actual idle slots. No synthesis or game access.
const fs = require('node:fs')
const path = require('node:path')
const crypto = require('node:crypto')
const assert = require('node:assert/strict')
const {createCanvas,loadImage} = require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const cfg = require('./patch.json')
const root = path.resolve(__dirname,'../..')
const out = path.join(root,'output',cfg.out)
const old = path.join(root,'output','rangiku_fslayer_pilot_v02','native_frames')
const frames = path.join(out,'native_frames')
const name = n=>String(n).padStart(4,'0')+'.png'
const slots = [9,10,11,12]
const get = c=>c.getContext('2d')
const bytes = c=>get(c).getImageData(0,0,c.width,c.height).data
const save = (c,f)=>fs.writeFileSync(f,c.toBuffer('image/png'))
const hash = f=>crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex')

// Free fabric hangs from the back of the upper sleeve. The fixed length
// links descend under gravity. Angular motion lags further down the ribbon.
// Use the actual 800/200/300/200 ms holds to sample a quiet pendulum cycle.
function drape(t,rise) {
  const chain=[]
  let x=235.5,y=296.5-rise
  for(let j=0;j<=55;j++){
    const s=j/55
    const angle=-.56*Math.exp(-(((s-.35)/.42)**2))-.075
               -.068*s*Math.sin(t+.60-.97*s)+.09*Math.sin(s*Math.PI*3.4)+.23*Math.sin(s*Math.PI*4.45+.8)
    const width=3.55+.42*Math.sin(s*15+1)-1.5*s**7
    chain.push({x,y,width,angle,s})
    x+=Math.sin(angle); y+=Math.cos(angle)
  }
  return chain
}

function drawFabric(g,chain){
  // Ribbon strips are rendered from the same cross sections, including
  // the shaded hem. This prevents extra tails appearing between frames.
  const p=createCanvas(48*6,66*6), c=get(p)
  c.scale(6,6);c.translate(-200,-290)
  function point(l,r){
    const a=r*l.width
    return [l.x+a*Math.cos(l.angle),l.y-a*Math.sin(l.angle)-Math.pow(l.s,15)*(1.8*r*r-1.9*r)]
  }
  function stripe(col,left,right){
    c.beginPath()
    for(const l of chain)c.lineTo(...point(l,left(l.s)))
    for(let j=chain.length-1;j>=0;j--)c.lineTo(...point(chain[j],right(chain[j].s)))
    c.closePath();c.fillStyle=col;c.fill()
  }
  stripe('#d87786',()=>-1,()=>1)
  stripe('#a54d63',s=>.38+.27*Math.cos(12*s),()=>1)
  stripe('#79364c',s=>.75+.13*Math.sin(13*s),()=>1)
  stripe('#f59ea5',()=>-.98,s=>.05+.32*Math.sin(13*s))
  stripe('#ffbec0',s=>-.85,s=>-.79+.3*(1+Math.cos(12*s)))
  stripe('#bc5f74',s=>-.72+.46*Math.cos(7*s),s=>-.69+.46*Math.cos(7*s)+.23*Math.pow(Math.sin(8*s),4))
  c.strokeStyle='#492537';c.lineWidth=1.05;c.lineJoin='round'
  c.beginPath()
  for(const l of chain)c.lineTo(...point(l,-1))
  for(let r=-1;r<=1;r+=.125)c.lineTo(...point(chain.at(-1),r))
  for(let j=chain.length-1;j>=0;j--)c.lineTo(...point(chain[j],1))
  c.stroke()
  const pixels=bytes(p)
  let bottom=0
  for(let y=0;y<66;y++)for(let x=0;x<48;x++){
    let alpha=0,r=0,b=0,v=0
    for(let u=0;u<6;u++)for(let w=0;w<6;w++){
      const i=((y*6+u)*p.width+x*6+w)*4, a=pixels[i+3]
      alpha+=a;r+=pixels[i]*a;v+=pixels[i+1]*a;b+=pixels[i+2]*a
    }
    if(alpha<36*255*.45)continue
    g.fillStyle=alpha<36*255*.88?'#492537':'rgb('+[r,v,b].map(q=>Math.round(q/alpha)).join(',')+')'
    g.fillRect(200+x,290+y,1,1)
    bottom=Math.max(bottom,290+y)
  }
  return [Math.round(chain.at(-1).x),bottom]
}
function stage(master,slot,t){
  const canvas=createCanvas(500,500),g=get(canvas)
  const {grip,delay_ms}=cfg.review_frames[slot], rise=cfg.review_frames[9].grip[1]-grip[1]
  const tip=drawFabric(g,drape(t,rise))
  // The face, planted feet and hem are held. The entire shoulder, sleeve,
  // hand and sash move as one cel between the collar and a plain robe fold.
  g.imageSmoothingEnabled=false
  g.drawImage(master,0,340,500,160,0,340,500,160)
  g.drawImage(master,0,289,500,53,0,289-rise,500,53)
  g.drawImage(master,0,0,500,289,0,0,500,289)
  return {canvas,slot,grip,tip,delay_ms}
}
async function main(){
  fs.mkdirSync(frames,{recursive:true})
  const master=await loadImage(path.join(old,name(9)))
  let elapsed=0
  const period=slots.reduce((a,i)=>a+cfg.review_frames[i].delay_ms,0)
  const cycle=slots.map(slot=>{
    const duration=cfg.review_frames[slot].delay_ms
    const sample=(elapsed+duration/2)/period
    elapsed+=duration
    return stage(master,slot,Math.PI*2*sample)
  })
  const motion=cycle.map(({canvas,...m})=>m)
  for(const axis of [0,1]){
    const range=motion.map(m=>m.tip[axis])
    assert.ok(Math.max(...range)-Math.min(...range)<=(axis?2:4),'Excess cloth travel')
  }
  const board=createCanvas(4*86*4,130*4),g=get(board)
  g.scale(4,4);g.imageSmoothingEnabled=false
  for(const [i,cel] of cycle.entries()){
    const {canvas,slot}=cel
    save(canvas,path.join(frames,name(slot)))
    g.fillStyle=i%2?'#677695':'#566580';g.fillRect(i*86,0,86,130)
    g.drawImage(canvas,198,266,86,130,i*86,0,86,130)
  }
  save(board,path.join(out,'idle-sheet.png'))
  const kept={}
  for(const slot of cfg.keep_frames.frames){
    const f=name(slot), from=path.join(root,cfg.keep_frames.from,f), dest=path.join(frames,f)
    if(!fs.existsSync(dest)){
      fs.copyFileSync(from,dest)
      const st=fs.statSync(from)
      fs.utimesSync(dest,st.atime,st.mtime)
    }
    assert.equal(hash(from),hash(dest),'Approved run frame differs: '+slot)
    kept[f]=hash(from)
  }
  fs.writeFileSync(path.join(out,'motion.json'),JSON.stringify({motion,kept},null,2))
  console.table(motion)
}
main().catch(err=>{console.error(err);process.exitCode=1})
