// node design/rangiku_fslayer_v04/reel.cjs
// Uses the 37 side-by-side QA GIFs. To refresh all of them first, run
// node design/rangiku_fslayer_v04/qa.cjs --slots=0,4,9,13,23,29,37,45,53,61,66,75,84,92,97,100,109,115,123,132,140,146,151,159,165,174,182,185,189,194,201,209,217,225,232,236,241
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const {execFileSync,spawn} = require('node:child_process')
const {once} = require('node:events')
const {createCanvas} = require('../rangiku_fslayer_pilot/node_modules/@napi-rs/canvas')
const config = require('./patch.json')
const out = path.resolve(__dirname,'../../output',config.out)
const report = require(path.join(out,'qa/report.json'))
const target = path.join(out,'全动作对照.mp4')
const W=1280,H=720,FPS=50,top=85,bottom=644,half=638
const blue='#afe0ff', pink='#ffadc1', ink='#f4f7ff', muted='#a5b4cf'
const pad=n=>String(n).padStart(2,'0')
const ffmpeg=process.env.FFMPEG || 'ffmpeg'
const groups=report.actions

function plan() {
  assert.equal(report.project,config.out)
  assert.equal(groups.length,37)
  assert.deepEqual(groups.flatMap(a=>a.frames.map(f=>f.slot)),Array.from({length:config.frames},(_,k)=>k))
  let time=0, chapters=';FFMETADATA1\n'
  for(const [i,a] of groups.entries()){
    a.file=path.join(out,'qa','compare-'+String(a.frames[0].slot).padStart(3,'0')+'.gif')
    assert(fs.existsSync(a.file),'缺少对照图 '+a.file)
    if(!a.gif)console.warn('当前 QA 未更新 '+path.basename(a.file)+'，复用已有文件')
    const ms=a.frames.reduce((sum,f)=>sum+f.delay,0)
    const loops=Math.max(1,Math.min(4,Math.round(2050/ms)))
    // Slow down very short actions slightly. Always end on a complete cycle.
    const ticks=Math.round(FPS*Math.max(1.8,Math.min(2.9,ms*loops/1000)))
    let elapsed=0, last=0
    a.steps=[]
    for(let n=0;n<loops;n++)for(const [k,f] of a.frames.entries()){
      elapsed+=f.delay
      const until=Math.round(elapsed*ticks/(ms*loops))
      assert(until>last,'帧时长太短 '+f.slot)
      a.steps.push([k,until-last])
      last=until
    }
    a.title=pad(i+1)+' '+a.name
    a.start=time
    chapters+='[CHAPTER]\nTIMEBASE=1/'+FPS+'\nSTART='+time+'\nEND='+(time+ticks)+'\ntitle='+a.title+'\n'
    time+=ticks
  }
  return {time,chapters}
}

function decode(a) {
  const data=fs.readFileSync(a.file)
  const w=data.readUInt16LE(6), h=data.readUInt16LE(8), stride=w*h*4
  const rgba=execFileSync(ffmpeg,['-v','error','-ignore_loop','1','-i',a.file,'-fps_mode','passthrough',
    '-pix_fmt','rgba','-f','rawvideo','pipe:1'],{windowsHide:true,maxBuffer:stride*(a.frames.length+1)})
  assert.equal(rgba.length,stride*a.frames.length,'GIF 帧数不符 '+a.file)
  // qa.cjs puts a two-pixel divider between the cels, with 39px header and 41px footer.
  const cw=(w-2)/2, ch=h-80
  const scene=createCanvas(w,h),g=scene.getContext('2d'),image=g.createImageData(w,h)
  const bg=rgba.readUInt32LE(w*39*4)
  const fill='#'+rgba.subarray(w*39*4,w*39*4+3).toString('hex')
  // Find the original pixel grid from the rows replicated by nearest-neighbor sampling.
  // The common crop must stay fixed through both halves and the entire action.
  let l=cw,r=0,t=ch,b=0, by3=ch%3===0,by2=ch%2===0
  for(let k=0;k<a.frames.length;k++){
    const pixels=new Uint32Array(rgba.buffer,rgba.byteOffset+k*stride,stride/4)
    for(let j=0;j<2;j++)for(let y=0;y<ch;y++){
      const row=(39+y)*w+j*(cw+2)
      for(let x=0;x<cw;x++) {
        const v=pixels[row+x]
        if(y && v!==pixels[row+x-w]) {
          if(y%3)by3=false
          if(y%2)by2=false
        }
        if(v===bg)continue
        if(x<l)l=x
        if(x>=r)r=x+1
        if(y<t)t=y
        if(y>=b)b=y+1
      }
    }
  }
  assert(l<r && t<b,'空画面 '+a.name)
  const grid=by3?3:by2?2:1
  const px=Math.min(5,Math.floor((half-24)*grid/(r-l)),Math.floor((bottom-top-24)*grid/(b-t)))
  const scale=px>0?px/grid:Math.min((half-24)/(r-l),(bottom-top-24)/(b-t))
  const dw=Math.round((r-l)*scale),dh=Math.round((b-t)*scale)
  function draw(ctx,k) {
    image.data.set(rgba.subarray(k*stride,(k+1)*stride))
    g.putImageData(image,0,0)
    ctx.fillStyle=fill
    ctx.imageSmoothingEnabled=false
    for(let j=0;j<2;j++){
      const dx=j*(W-half)
      ctx.fillRect(dx,top,half,bottom-top)
      ctx.drawImage(scene,j*(cw+2)+l,39+t,r-l,b-t,dx+Math.floor((half-dw)/2),top+Math.floor((bottom-top-dh)/2),dw,dh)
    }
  }
  return draw
}

function pages(a,i) {
  const canvas=createCanvas(W,H),g=canvas.getContext('2d')
  function label(s,x,y,size,color,align='left'){
    g.fillStyle=color
    g.font='bold '+size+'px "Microsoft YaHei"'
    g.textAlign=align
    g.fillText(s,x,y)
  }
  g.fillStyle='#141d30'
  g.fillRect(0,0,W,H)
  label('女鬼剑  /  原版',36,51,26,blue)
  label(a.name,W/2,55,36,ink,'center')
  label(config.character.name+'  /  v'+pad(config.version),W-36,51,26,pink,'right')
  g.fillStyle=blue; g.fillRect(0,top-4,half,4)
  g.fillStyle=pink; g.fillRect(W-half,top-4,half,4)
  label(pad(i+1),36,693,30,ink)
  label('/  '+groups.length,85,692,23,muted)
  for(let n=0;n<groups.length;n++){
    g.fillStyle=n<i?blue:n===i?pink:'#394760'
    g.fillRect(166+n*21,n===i?674:677,17,n===i?14:8)
  }
  label(report.equipment+'   ·   第 '+(a.frames[0].slot+1)+'–'+(a.frames.at(-1).slot+1)+' 帧',W-36,691,23,ink,'right')
  const draw=decode(a)
  return a.frames.map((_,k)=>{
    draw(g,k)
    return canvas.toBuffer('image/png')
  })
}

async function main(){
  const {time,chapters}=plan()
  // Check and render every source before opening the destination for writing.
  const clips=groups.map(pages)
  const metadata='data:application/octet-stream;base64,'+Buffer.from(chapters).toString('base64')
  const encoder=spawn(ffmpeg,['-hide_banner','-loglevel','error','-y','-f','image2pipe','-framerate',String(FPS),'-c:v','png','-i','pipe:0',
    '-f','ffmetadata','-i',metadata,'-map','0:v:0','-map_chapters','1','-metadata','title=女鬼剑 · 松本乱菊 全动作对照',
    '-an','-vf','scale=out_color_matrix=bt709:out_range=tv,format=yuv420p','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709',
    '-c:v','libx264','-preset','veryfast','-crf','13','-force_key_frames','chapters','-movflags','+faststart',target],
    {windowsHide:true,stdio:['pipe','ignore','inherit']})
  const done=once(encoder,'close')
  let pipeError
  encoder.stdin.on('error',err=>{pipeError=err})
  try {
    for(const [i,a] of groups.entries()){
      const images=clips[i]
      for(const [k,n] of a.steps)for(let j=0;j<n;j++){
        if(pipeError)throw pipeError
        if(!encoder.stdin.write(images[k]))await once(encoder.stdin,'drain')
      }
    }
  } finally {encoder.stdin.end()}
  const [code]=await done
  assert.equal(code,0,'FFmpeg 编码失败')
  const info=JSON.parse(execFileSync(process.env.FFPROBE||'ffprobe',['-v','error','-select_streams','v:0',
    '-show_entries','stream=width,height,nb_frames:chapter=start_time,end_time:chapter_tags=title','-of','json',target],{windowsHide:true}))
  assert.deepEqual([info.streams[0].width,info.streams[0].height,Number(info.streams[0].nb_frames)],[W,H,time])
  assert.deepEqual(info.chapters.map(c=>[c.tags.title,Number(c.start_time)]),groups.map(a=>[a.title,a.start/FPS]))
  assert.equal(Number(info.chapters.at(-1).end_time),time/FPS)
  const slots=groups.reduce((n,a)=>n+a.frames.length,0)
  console.log(target,groups.length+' chapters',slots+' slots',time/FPS+' s',fs.statSync(target).size+' bytes')
}
main().catch(e=>{console.error(e.message);process.exitCode=1})
