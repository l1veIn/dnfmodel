// Local side-by-side enlarged plates for irregular contact or pose review.
const {mk,ctx,save,load,out,world,fn,read}=require('./atlas.cjs')
const {loadImage}=require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const base='http://127.0.0.1:8800/api/p/rangiku_fslayer_v04/'
async function view(u,n,side,kind) {
 const q=new URLSearchParams({asset:'character',unit:u.id,side,weapon:kind,box:u.box.join(','),k:u.frames.indexOf(n)})
 const r=await fetch(base+'frame?'+q)
 if(!r.ok)throw Error(await r.text())
 const image=await loadImage(Buffer.from(await r.arrayBuffer()))
 const c=mk(500,500);ctx(c).drawImage(image,u.box[0],u.box[1]);return c
}
async function main(){
 const items=process.argv.slice(2).map(Number),cols=items.length<=3?1:2
 const a=mk(620*cols,Math.ceil(items.length/cols)*308),g=ctx(a)
 const units=(await(await fetch(base+'state')).json()).assets.find(q=>q.id==='character').units
 for(const [j,n]of items.entries()){
    const u=units.find(u=>u.frames.includes(n))
    const {b,grip}=await world(n)
    const x=620*(j%cols),y=308*Math.floor(j/cols)
    for(const [k,side]of ['native','new'].entries()){
      const c=await view(u,n,side,process.env.EQUIP||'katana')
      g.fillStyle=k?'#5c6986':'#697c96';g.fillRect(x+310*k,y,309,307)
      g.imageSmoothingEnabled=false
      let [cx,cy]=(n===143?[242,383]:grip||[b.cx,b.cy])
      let s=n<9||n===143?2:3
      g.drawImage(c,Math.round((b.cx+cx)/2)-Math.floor(153/s),Math.round((b.cy+cy)/2)-Math.floor(153/s),Math.floor(306/s),Math.floor(306/s),x+310*k,y,306,306)
      g.fillStyle='#fcf6d3';g.font='16px Arial';g.fillText(''+n,x+310*k+6,y+20)
      if(n===143){
        const plain=read(await view(u,n,side,'0')).data,d=read(c).data,pts=[]
        for(let r=0;r<d.length;r+=4)if(d[r+3]&&(!plain[r+3]||d[r]!==plain[r]))pts.push([r/4%500,Math.floor(r/2000)])
        console.log(side,[0,1].map(l=>[Math.min(...pts.map(p=>p[l])),Math.max(...pts.map(p=>p[l]))]))
      }
    }
 }
 save(a,out+'/check.png')
}
main()
