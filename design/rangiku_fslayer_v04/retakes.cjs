const {mk,ctx,save,load,world,out}=require('./atlas.cjs'),fs=require('node:fs')
async function retake(){
 const ids=[42,44,65,69,139,178,179,181,190]
 const a=mk(960,960),g=ctx(a);g.fillStyle='#82848a';g.fillRect(0,0,960,960)
 for(const [i,n] of ids.entries()){
  const {a,b}=await world(n),grip=require(out+'/guide-patch.json').review_frames[n].grip,s=Math.min(248/b.w,248/b.h)
  const x=(i%3+.5)*320-b.cx*s,y=(Math.floor(i/3)+.5)*320-b.cy*s
  g.drawImage(a,x,y,s*500,s*500)
  g.beginPath();g.arc(x+grip[0]*s,y+grip[1]*s,8,0,2*Math.PI);g.fillStyle='#ff00ff';g.fill()
 }
 save(a,out+'/refs/retakes.png')
 let prompt=require('./prompts.json').spread.prompt.split('\n')
 prompt[1]='Grid order. Top left: airborne, leaping right, knee high in front, other foot pointed down, raised bent forearm and fist behind the top of her head to screen LEFT, other hand under chin. Top middle: standing on the forward straight leg with the rear foot kicked up behind, arm stretched high in a diagonal, fist high at upper right. Top right: leaning right, legs spread, one fist down reaching BACK towards bottom left, other arm bent at shoulder. Middle left: very long stride to right, low, rear knee straight, one fist beside her cheek, second hand open. Center: wide stance bent forward, rear arm aimed to LEFT with clearly visible closed fist, front fist at waist. Middle right: see her BACK in a long horizontal leap to right, back leg kicks up, right arm stretched out horizontally above shoulder in front of her face, right fist high to right. Bottom left: see her BACK, legs bent, right elbow above shoulder with fist ABOVE HER HEAD to right, other hand open. Bottom middle: long lunge right, left fist reaching far back at chest height. Bottom right: see her back as she twists and stretches her arm straight out to the LEFT at shoulder height with clenched fist, her other leg bent behind and kicked up to right. Ignore small streaks. Exactly TWO arms, TWO hands and TWO legs per figure.'
 fs.writeFileSync(__dirname+'/retakes.json',JSON.stringify({retakes:{ids,c:3,r:3,prompt:prompt.join('\n')}},null,2))
}
retake()

