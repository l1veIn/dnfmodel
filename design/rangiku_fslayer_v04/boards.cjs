const fs=require('node:fs'),{createCanvas,loadImage}=require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const spec=require('../gpt_dragon_slayer_v03/pose_sheets.json'),motion=require('../gpt_dragon_slayer_v03/motions.json')
const path=require('node:path'),out=path.resolve(__dirname,'../../output/rangiku_fslayer_v04')
const table={}
async function main(){
for(const [name,s] of Object.entries(spec)){
 if(['idle_hold','run'].includes(name)||name.startsWith('repair'))continue
 let ids=[...s.frames]
 if(name=='idle')ids[3]=6
 if(name=='flurry')ids.push(173)
 const n=ids.length,c=n===9?3:n/2,r=n/c
 let source=await loadImage(out+'/../gpt_dragon_slayer_v07/parts/refs/poses_'+name+'_marked.png')
 const w=source.width/s.cols,h=source.height/2
 const cw=name==='walk'?212:name==='idle'?228:300,ch=name==='walk'||name==='idle'?308:284
 const canvas=createCanvas(c*cw,r*ch),g=canvas.getContext('2d')
 g.fillStyle='#808080';g.fillRect(0,0,canvas.width,canvas.height)
 for(let i=0;i<n;i++){
   let x=(i%c+.5)*cw,y=(Math.floor(i/c)+.5)*ch
   let j=name==='flurry'&&i===7?4:i
   let cut=20;let scale=Math.min((cw-6)/w,(ch-6)/(h-cut))
   g.drawImage(source,(j%s.cols)*w,Math.floor(j/s.cols)*h+cut,w,h-cut,x-w*scale/2,y-(h-cut)*scale/2,w*scale,(h-cut)*scale)
   if(name==='idle'&&i===3){
      const figure=await loadImage(out+'/../../materials/rangiku_fslayer_source/reference_composite/frames/0006.png')
      g.fillStyle='#808080';g.fillRect(x-cw/2,0,cw,ch)
      g.drawImage(figure,185,244,120,150,x-93,y-128,186,232)
   }
 }
 fs.writeFileSync(out+'/refs/'+name+'.png',canvas.toBuffer('image/png'))
 let m=motion[name].replaceAll('gown','hakama').replaceAll('wings','sleeves').replaceAll('wing','sleeve').replaceAll('drapes','scarf ends').replaceAll('tail','scarf').replaceAll('heels','sandals').replaceAll('skirt','trousers').replaceAll('opens at the slit','separates into two trouser legs').replaceAll('hair streaming','pink scarf streaming').replaceAll('hair, scarf ends','pink scarf ends').replaceAll('her hair falls','her scarf falls')
 if(name==='idle')m=m.replace(/Cell 4:.+?Cells 5/,'Cell 4: she lifts her front hand near her face, other fist stays at her left hip. Cells 5')
 // The source dress cycle assumes a fixed far hand. Both arms need their own phase here.
 if(name==='walk')m="Ten frames, one right-facing walk cycle. Her head and upright torso stay at the same height. Lock the nearer empty fist to the marked dot in every pose. Arms swing in opposition. In cells 1 to 4 the near arm trails left and the far fist swings forward to the right of her white belt. In cell 5 the far fist passes behind her torso. In cells 6 to 9 the near fist moves forward over her thigh while the far arm swings BACK to the LEFT, behind the hip and below her scarf. Show a connected sleeve, cuff and forearm. Rear fist close to her back hip in cell 6, farther back in 7, farthest back in 8, and closer to the back hip in 9. In cell 10 hide it behind her torso again. Exactly two hands. The near leg travels opposite the near arm. The near leg comes forward on the first row and trails behind on the second. Show the near trouser leg overlapping the far one, especially the lifted left heel and bent foreground knee in cells 9 and 10. Separate the wide hakama legs clearly at each stride. Keep each sandal exactly where the reference boot is. The hair and scarf sway gently behind her."
 if(name==='flurry')m+=' Cell 8 repeats cell 5.'
 const prompt="Use case: identity-preserve. Hand-drawn animation sheet for 2D game. EXACTLY "+n+" whole separate sprites, "+c+" columns across x "+r+" rows down, "+c+" characters per row, "+(c===3&&r===3?'square canvas':'landscape canvas')+". Image 1 is the pose guide, trace the pose and silhouette of each cell precisely. Replace every white haired figure with the SAME adult blonde woman from user Image 2. Image 3 is color, costume and art style ONLY. Every pink dot in 1 is a mandatory position for one small clenched EMPTY bare fist. No dots remain. Keep her hands clear of clothing and scarf, anatomically connected shoulders, elbows and wrists. Hands are always empty. Absolutely NO objects, rods, swords, scabbards or extra accessories. Copy the facing, body rotation, arm angles, height, knee bend and foot positions cell by cell.\n"+m+"\nSame adult woman in every pose, tall athletic curvy build, long legs, small head, short wavy honey-gold layered bob to her nape, sharp blue eyes. Black wrap kimono with white collar and cuffs, bare forearms, two short rose pink scarf ends draped over shoulders trailing BEHIND arms, white tied obi with bow at front, little gold plaque and white sash end at hip, FULL LENGTH loose, very wide black pleated hakama trousers with TWO distinct flowing trouser legs fully covering the legs to ankles, white tabi and straw sandals. Never any slits, bare legs, boots or long hair. Classic detailed anime arcade fighting game cels, crisp dark plum inks, clean bold shading, slate blue highlights on black pleats, even lighting. Keep the figures consistent in scale, ample transparent gaps all around each full figure, all heads and feet in frame. TRUE transparent alpha cutouts. No backdrop, no text, no border, no shadows on ground, no effects or trails. Preserve white clothing as fully opaque."
 table[name]={ids,c,r,prompt}
}
fs.writeFileSync(__dirname+'/prompts.json',JSON.stringify(table,null,2))
console.log(Object.keys(table),Object.values(table).reduce((s,q)=>s+q.ids.length,0))
}
main()

