// For iterating on the contact offsets after workbench_setup prepare.
const fs=require('node:fs'),file=__dirname+'/patch.json',data=require(file)
const old=require('../../output/rangiku_fslayer_v04/guide-patch.json')
const offsets=require('./contact_shift.json')
for(const [n,h] of Object.entries(old.review_frames)){
 if(h.grip)data.review_frames[n].grip=h.grip.map((x,i)=>x+(offsets[n]?.[i]||0))
}
fs.writeFileSync(file,JSON.stringify(data,null,2)+'\n')
