// Pose guide in the same 500 px coordinate system as the client animation.
const {createCanvas} = require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const {review_frames} = require('./patch.json')
const out = require('node:path').resolve(__dirname, '../../output/rangiku_fslayer_pilot_v02')
const fs = require('node:fs')
// knee, ankle, toe. The near and far legs change order at the half cycle.
const steps = [
  [[263,335,241,346,237,354],[225,346,204,366,208,376]],
  [[266,330,250,352,253,364],[222,344,198,353,192,364]],
  [[259,345,257,375,267,381],[238,351,215,337,207,345]],
  [[253,347,237,373,242,382],[250,350,229,341,221,348]],
  [[219,346,199,366,202,377],[267,331,245,342,238,351]],
  [[218,343,195,353,188,363],[272,330,254,352,261,363]],
  [[236,349,212,333,205,342],[261,342,259,371,269,378]],
  [[253,345,231,337,224,345],[255,346,242,373,252,380]]
]
function pose(i) {
  const k=i%4
  const dx=[0,1,0,-1][k],dy=k===2&&i<4?1:0
  const {grip,delay_ms}=review_frames[i+151]
  return {slot:i+151, phase:k, grip, delay_ms, head:[272+dx,300+dy], shoulder:[263+dx,307+dy],
    elbow:[ [250,298],[250,298],[249,297],[248,296] ][k].map((v,j)=>v-Number(i===6&&j===1)),
    front:[267+dx,321+dy], hip:[246+dx,321+dy], waist:[249+dx,316+dy], legs:steps[i]}
}
const poses=steps.map((_,i)=>pose(i))
function mannequin(c,p) {
  const ink='#282138', light='#fff5dd', skin='#efb984'
  c.lineCap=c.lineJoin='round'
  function line(color,w,a,...rest) {
    c.strokeStyle=color; c.lineWidth=w
    c.beginPath();c.moveTo(...a)
    for (const pt of rest)c.lineTo(...pt)
    c.stroke()
  }
  function dot(col,p,r){c.beginPath();c.ellipse(...p,r,r,0,0,2*Math.PI);c.fillStyle=col;c.fill()}
  function leg([x,y,u,v,tx,ty],col) {
    const knee=[x,y], ankle=[u,v], toe=[tx,ty]
    line(ink,5,ankle,toe);line(light,3.6,ankle,toe)
    const end=[.14*x+.86*u,.14*y+.86*v]
    line(ink,13,p.hip,knee,end);line(col,11,p.hip,knee,end)
    line(col,13,p.hip,knee)
  }
  const {hip,waist,grip,elbow,shoulder,front,head}=p
  const [sx,sy]=shoulder
  line(ink,10,shoulder,[sx+14,sy+13],front)
  line(skin,5,[sx+14,sy+13],front)
  leg(p.legs[1],'#1b1828')
  leg(p.legs[0],'#49465c')
  line('#292335',17,hip,shoulder)
  line(light,5,[waist[0]-5,waist[1]-2],[waist[0]+4,waist[1]+5])
  dot(light,waist,4)
  dot('#eab255',[waist[0]-5,waist[1]+5],2.5)
  dot(skin,head,6.8)
  dot('#e8a043',[head[0]-2,head[1]-1],7.1)
  line('#df8593',4,[sx,sy+4],[sx+1,sy-5],[sx-14,sy-10],[sx-35,sy-9],[sx-47,sy-13+p.phase])
  line(ink,11,shoulder,elbow);line('#39334c',9,shoulder,elbow)
  line(ink,6.5,elbow,grip);line(skin,5,elbow,grip)
  dot(ink,grip,4.1);dot('#fc713c',grip,3.4)
}
if(require.main===module) {
  const board=createCanvas(1920,960), c=board.getContext('2d')
  c.fillStyle='#9babb5';c.fillRect(0,0,1920,960)
  c.scale(4,4)
  poses.forEach((p,i)=>{c.save();c.translate(120*(i%4)-175,120*(i>>2)-277);mannequin(c,p);c.restore()})
  fs.writeFileSync(out+'/parts/guide.png',board.toBuffer('image/png'))
}
module.exports={poses,out}
