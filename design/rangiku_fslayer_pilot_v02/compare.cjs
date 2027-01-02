// Both rows are actual workbench cells. Leave equipment off in the detail row.
const fs = require('node:fs')
const assert = require('node:assert/strict')
const {createCanvas, loadImage} = require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const {GIFEncoder,quantize,applyPalette} = require('../rangiku_fslayer_pilot/node_modules/gifenc')
const {out,poses} = require('./poses.cjs')
const ids = ['rangiku_fslayer_pilot','rangiku_fslayer_pilot_v02']
const W=972, H=748
async function api(id,endpoint) {
  const r=await fetch('http://127.0.0.1:8800/api/p/'+id+'/'+endpoint)
  if(!r.ok) throw Error(await r.text())
  return r
}
async function stack(id,side){
  const state=await (await api(id,'state')).json()
  const u=state.assets.find(a=>a.id==='character').units.find(u=>u.id==='跑步')
  assert.deepEqual(u.frames,poses.map(p=>p.slot))
  const {cw,ch,cols,scale}=u.atlas
  assert.equal(scale,1)
  const version=side==='native'?u.reference_version:u.version
  const layers={}
  for(const weapon of ['0','katana','lswd','sswd','club']){
    const q=new URLSearchParams({asset:'character',unit:u.id,side,weapon,v:version,box:u.box.join(',')})
    const img=await loadImage(Buffer.from(await (await api(id,'atlas?'+q)).arrayBuffer()))
    layers[weapon]=poses.map((_,k)=>{
      const cel=createCanvas(500,500), c=cel.getContext('2d')
      c.drawImage(img,(k%cols)*cw,Math.floor(k/cols)*ch,cw,ch,u.box[0],u.box[1],cw,ch)
      return cel
    })
  }
  return layers
}
function crop(data,x,y){
  return data.getContext('2d').getImageData(x-8,y-8,17,17).data
}
function verify(layers) {
  const contacts=[]
  poses.forEach(({slot,grip:[x,y]},k)=>{
    const bare=crop(layers['0'][k],x,y)
    const palm=i=>bare[i*4+3] && bare[i*4]>115 && bare[i*4]>bare[i*4+2]+10 && bare[i*4+1]>bare[i*4+2]
    assert.ok(palm(144),'Check palm '+slot)
    const near=i=>[i,i-1,i+1,i-17,i+17]
    for(const weapon of ['katana','lswd','sswd','club']){
      const equipped=crop(layers[weapon][k],x,y)
      const hits=[0,0]
      for(let i=0;i<289;i++){
        if(![0,1,2,3].some(j=>equipped[i*4+j]!==bare[i*4+j]))continue
        const dx=i%17-8,dy=Math.floor(i/17)-8
        if(Math.abs(dx)>6||Math.abs(dy)>6)continue
        if(near(i).some(j=>bare[j*4+3] && near(j).some(palm)))hits[Number(dx+dy>=0)]++
      }
      contacts.push({slot,weapon,hits})
      assert.ok(hits.every(Boolean),'Check contact '+slot+' '+weapon)
    }
  })
  fs.writeFileSync(out+'/contacts.json',JSON.stringify(contacts,null,2))
  console.log(contacts.length,'run/weapon pairs in the live workbench passed the contact check')
}
function draw(cols,k){
  const page=createCanvas(W,H),g=page.getContext('2d')
  const txt=(s,x,y,color,size)=>{
    g.font='bold '+size+'px "Microsoft YaHei"';g.fillStyle=color;g.fillText(s,x,y)
  }
  g.fillStyle='#191e2b';g.fillRect(0,0,W,H)
  g.imageSmoothingEnabled=false
  cols.forEach((col,n)=>{
    const x=n*324,tint=['#c4defd','#c6cad8','#ffb6bf'][n]
    txt(['女鬼剑原版','乱菊   /   v01','乱菊   /   v02'][n],x+17,32,tint,21)
    g.fillStyle=tint;g.fillRect(x,46,324,3)
    g.fillStyle='#5c6a82';g.fillRect(x,49,324,381)
    g.drawImage(col.katana[k],182,262,108,127,x,49,324,381)
    g.fillStyle='#47566f';g.fillRect(x,478,324,270)
    g.drawImage(col['0'][k],230,289,54,45,x,478,324,270)
    if(n){g.fillStyle='#191e2b';g.fillRect(x-1,0,2,H)}
  })
  txt('上方   太刀全身  ×3',16,460,'#d8dce9',17)
  txt('下方   空手看肩肘  ×6',340,460,'#d8dce9',17)
  txt('跑步    /    第 '+(poses[k].slot+1)+' 帧',665,460,'#d8dce9',17)
  if(k===0)fs.writeFileSync(out+'/compare.png',page.toBuffer('image/png'))
  return g.getImageData(0,0,W,H).data
}
async function main(){
  const cols=await Promise.all([stack(ids[1],'native'),stack(ids[0],'new'),stack(ids[1],'new')])
  verify(cols[2])
  const pages=poses.map((p,k)=>draw(cols,k))
  const pal=quantize(new Uint8Array(Buffer.concat(pages.map(a=>Buffer.from(a)))),256)
  const images=pages.map(p=>applyPalette(p,pal))
  function save(file,rate){
    const gif=GIFEncoder()
    images.forEach((img,i)=>gif.writeFrame(img,W,H,{palette:i?undefined:pal,repeat:0,delay:poses[i].delay_ms*rate}))
    gif.finish()
    fs.writeFileSync(out+'/'+file,gif.bytesView())
  }
  save('run.gif',1)
  save('run-slow.gif',3)
}
main().catch(e=>{console.error(e);process.exitCode=1})
