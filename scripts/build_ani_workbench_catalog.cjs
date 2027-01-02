"use strict";
// Read audited public TypeScript only. Never loads native-backend.js or writes a PVF/NPK.
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "output/ani_workbench_v01");
const FALLBACK = path.join(ROOT, "output/research/pvf_ai_agent_workbench/tools/pvf-bridge/fallback");
const HASHES = {
  "ani.ts":"074df0a4a004e6ade5caa6e330c8e778ef1202b252c5b814b514a6a2b70b7851",
  "codec.ts":"3c2762e93ae0b3fec9a3d447a03e975f170d01c7128cd174667a071d964e35b7",
  "path-safety.ts":"3cabb33526dfd104e2db66f0c946ddb5b2ac31081f9b87b349a1d97a748c602a",
  "pvf-readonly-backend.ts":"d3f0dec693b24b0f54518380e875cfb69c9a99ffd5b705e1fb1f8c309c7d7270",
  "script.ts":"63f2553e1fc4989ce9d3b20e31f88839223ac2d8e747697a7c021bcc9d44df44",
};
const hash = (b) => crypto.createHash("sha256").update(b).digest("hex");
for (const [file, expected] of Object.entries(HASHES)) {
  if (hash(fs.readFileSync(path.join(FALLBACK,file))) !== expected) throw new Error(`Audited source changed: ${file}`);
}
const api = require(path.join(FALLBACK,"pvf-readonly-backend.ts"));
const { inspectBinaryAni } = require(path.join(FALLBACK,"ani.ts"));
const { textEncodingRisk } = require(path.join(FALLBACK,"codec.ts"));
const SOURCE = {
  id:"beenee_86_fantasy_b0fa6c23", label:"86幻境社区PVF（历史参考）",
  path:path.join(ROOT,"output/research/pvf_samples/beenee_86_fantasy_2026-11-11/Script.pvf"),
  sha256:"b0fa6c23f771824c755785534e4ed623b0fd9279afe6f35ba09445c5d6a370bc",
  pvfVersion:66282,encoding:"Tw",url:"https://been.ee/p/0-0-0-76/",official:false,
  notice:"社区修改版，非现代国服基线；路径/帧号匹配不代表当前版本时序或像素相同。",
};
const ROLES = [
  {id:"gunner_at",name:"Claude · 女枪手",className:"女枪手",chr:"character/gunner/atgunner.chr",registry:"skill/atgunnerskill.lst",skillPrefix:"skill/atgunner/",bodyPrefix:"character/gunner/atanimation/",family:"gunner",nutPrefix:"sqr/character/atgunner"},
  {id:"swordman_at",name:"龙娘 · 女鬼剑",className:"女鬼剑",chr:"character/swordman/atswordman.chr",registry:"skill/atswordmanskill.lst",skillPrefix:"skill/atswordman/",bodyPrefix:"character/swordman/atanimation/",family:"swordman",nutPrefix:"sqr/character/atswordman"},
  {id:"mage",name:"鲸鱼 · 女法师",className:"女法师",chr:"character/mage/mage.chr",registry:"skill/mageskill.lst",skillPrefix:"skill/mage/",bodyPrefix:"character/mage/animation/",family:"mage",nutPrefix:"sqr/character/mage"},
];
const stable = (kind,role,p) => kind+"_"+hash(SOURCE.id+"|"+role+"|"+p).slice(0,24);
const norm = (p) => String(p||"").replace(/\\/g,"/").replace(/^\/+/,"").toLowerCase();
const unique = (a) => [...new Set(a)];
const write = (p,v) => {const temporary=p+".building";fs.writeFileSync(temporary,JSON.stringify(v));fs.renameSync(temporary,p);};
const sections = (text) => {
  const out=[];let current=null;
  for(const line of text.split(/\r?\n/)){
    const tag=/^\s*\[([^\]]+)\]\s*$/.exec(line);
    if(tag){current={tag:tag[1].toUpperCase(),lines:[]};out.push(current);}
    else if(current && line.trim())current.lines.push(line.trim());
  }
  return out;
};
const mapSections = (ss) => {const out={};for(const s of ss){if(!out[s.tag])out[s.tag]=[];out[s.tag].push(...s.lines);}return out;};
const numbers = (lines) => (String((lines||[]).join(" ")).match(/(?<![\w.])-?\d+(?:\.\d+)?(?:e[+-]?\d+)?(?![\w.])/gi)||[]).map(Number);
const quoted = (text) => [...String(text).matchAll(/`([^`]*)`|"((?:\\.|[^"\\])*)"|'((?:\\.|[^'\\])*)'/g)].map(m=>m[1]??m[2]??m[3]);
const decodeUnicodeEscapes=(s)=>s.replace(/\\u([a-fA-F0-9]{4})/g,(_,x)=>String.fromCharCode(parseInt(x,16)));
const nameField = (fields,key) => decodeUnicodeEscapes(quoted((fields[key]||[]).join("\n"))[0]||"");
const scalar = (fields,key,fallback=null) => {const n=numbers(fields[key]);return n.length?n[0]:fallback;};
const KNOWN_FRAME = new Set(["IMAGE","IMAGE POS","DELAY","IMAGE RATE","IMAGE ROTATE","RGBA","GRAPHIC EFFECT","FLIP TYPE","LOOP START","LOOP END","COORD","SHADOW","LOOP","INTERPOLATION","PRELOAD","DAMAGE TYPE","DAMAGE BOX","ATTACK BOX","PLAY SOUND","SET FLAG","CLIP"]);

function normalizeAni(id,role,p,text,inspection,bytes){
  const split=text.split(/(?=^\s*\[FRAME\d+\]\s*$)/im);
  const globalFields=mapSections(sections(split.shift()||""));
  const frames=[];const issues=[];const unsupported=new Set();
  const ranges=[];let search=0;
  for(const part of split){const hit=/\[FRAME(\d+)\]/i.exec(part);if(!hit)continue;const start=text.indexOf(part,search);ranges.push({start,end:start+part.length,index:frames.length});search=start+part.length;
    const fields=mapSections(sections(part));delete fields[hit[0].slice(1,-1).toUpperCase()];
    for(const k of Object.keys(fields))if(!KNOWN_FRAME.has(k))unsupported.add(k);
    const imageLines=fields.IMAGE||[];const image=quoted(imageLines.join(" "))[0]||null;
    const imageNo=numbers(imageLines.map(x=>x.replace(/`[^`]*`/g,"")))[0]??0;
    const pos=numbers(fields["IMAGE POS"]);const rate=numbers(fields["IMAGE RATE"]);const color=numbers(fields.RGBA);
    const flip=nameField(fields,"FLIP TYPE");const blend=nameField(fields,"GRAPHIC EFFECT")||"NONE";
    const frame={index:Number(hit[1]),imagePath:image,imageIndex:imageNo,x:pos[0]??0,y:pos[1]??0,
      delayMs:scalar(fields,"DELAY"),scaleX:rate[0]??1,scaleY:rate[1]??1,rotation:scalar(fields,"IMAGE ROTATE",0),
      rgba:color.length===4?color:[255,255,255,255],blend,flipX:flip==="HORIZON"||flip==="ALL",flipY:flip==="VERTICAL"||flip==="ALL",interpolation:scalar(fields,"INTERPOLATION",0),rawFields:fields};
    if(frame.delayMs===null)issues.push("frame-delay-missing:"+frame.index);
    if(frame.delayMs!==null && (!Number.isFinite(frame.delayMs)||frame.delayMs<0))issues.push("frame-delay-invalid:"+frame.index);
    if(!["NONE","LINEARDODGE","DODGE","DARK","XOR","MONOCHROME","SPACEDISTORT"].includes(blend))unsupported.add("GRAPHIC EFFECT:"+blend);
    if(["DARK","XOR","MONOCHROME","SPACEDISTORT","DODGE"].includes(blend))issues.push("blend-requires-engine-semantics:"+blend);
    if(fields.CLIP)issues.push("clip-field-not-reproduced");
    if(scalar(fields,"COORD",scalar(globalFields,"COORD",0))!==0)issues.push("nondefault-coordinate-mode");
    frames.push(frame);
  }
  // Restore exact binary floats/integers: the public text decompiler rounds floats to two decimals.
  if(inspection && bytes){let ri=0;for(const field of inspection.fields){while(ri<ranges.length && field.start>=ranges[ri].end)ri++;if(ri>=ranges.length||field.start<ranges[ri].start)continue;
      const frame=frames[ri];let v;try{v=field.kind==="f32"?bytes.readFloatLE(field.offset):field.kind==="i32"?bytes.readInt32LE(field.offset):field.kind==="i16"?bytes.readInt16LE(field.offset):field.kind==="u16"?bytes.readUInt16LE(field.offset):bytes[field.offset];}catch{continue;}
      if(!frame._exact)frame._exact={};(frame._exact[field.tag]??=[]).push(v);
    }
    for(const f of frames){const ex=f._exact||{};if(ex["IMAGE RATE"]){[f.scaleX,f.scaleY]=ex["IMAGE RATE"];}if(ex["IMAGE ROTATE"])f.rotation=ex["IMAGE ROTATE"][0];delete f._exact;}
  }
  let loopStart=null,loopEnd=null;
  for(const f of frames){if("LOOP START"in f.rawFields)loopStart=f.index;if("LOOP END"in f.rawFields)loopEnd=f.index;}
  const declaredLoop=scalar(globalFields,"LOOP");
  if(globalFields.SPECTRUM)issues.push("spectrum-trail-not-reproduced");
  if(unsupported.size)issues.push("unhandled-tags");
  const frameMax=scalar(globalFields,"FRAME MAX");if(frameMax!==null&&frameMax!==frames.length)issues.push("frame-count-mismatch");
  return {id,path:p,sourceId:SOURCE.id,role,loop:declaredLoop!==null?Boolean(declaredLoop):loopStart!==null,loopDeclared:declaredLoop,
    loopStart,loopEnd,loopRepeatRaw:loopEnd===null?null:scalar(frames.find(f=>f.index===loopEnd)?.rawFields||{},"LOOP END"),
    frames,globalFields,unsupportedTags:[...unsupported],fullyConsumed:inspection?inspection.fullyConsumed:true,
    issues:unique([...issues,...(loopStart!==null||loopEnd!==null?["finite-or-nested-loop-semantics-unverified"]:[])]),rotationUnit:"radians",timingUnit:"milliseconds",templates:unique(frames.filter(f=>f.imagePath&&/%0?\d*d/.test(f.imagePath)).map(f=>f.imagePath))};
}

function stripComments(code){return code.replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\/\/[^\r\n]*|\/\*[\s\S]*?\*\//g,m=>m.startsWith("//")||m.startsWith("/*")?m.replace(/[^\r\n]/g," "):m);}

async function main(){
  const started=Date.now();fs.mkdirSync(path.join(OUT,"animations"),{recursive:true});
  const statBefore=fs.statSync(SOURCE.path);
  const sourceDigest=await new Promise((resolve,reject)=>{const h=crypto.createHash("sha256");const stream=fs.createReadStream(SOURCE.path);stream.on("data",d=>h.update(d));stream.on("error",reject);stream.on("end",()=>resolve(h.digest("hex")));});
  if(sourceDigest!==SOURCE.sha256)throw new Error("Historical source SHA changed");
  const session=await api.openSession(SOURCE.path,SOURCE.encoding);let entries=await api.listFiles(session.sessionId);
  const files=new Map(entries.map(e=>[e.fileName,e]));entries=null;
  const catalog={schemaVersion:1,generatedAt:new Date().toISOString(),sources:[{...SOURCE,path:undefined,entryCount:session.fileCount,toolCommit:"277ff5c2b188d7a265c51a716766f86a5bead3f7"}],
    roles:ROLES.map(({id,name,className})=>({id,name,className})),entries:[],skills:[],scenes:[],coverage:{roles:{},limitations:["历史社区PVF，不是当前国服脚本。","目录资源候选与已确认技能绑定分开；没有资料的现代技能不声称覆盖。","缺省视觉字段采用显式记录的播放器约定；未知字段保留并警告。"]},
    semantics:{coordinates:"ANI IMAGE POS local; add current IMG x/y; parent origin/runtime transforms separate",timing:"DELAY in milliseconds; phase sum is not live whole-skill duration",rotationUnit:"radians",rotationDirection:"clockwise",scaleUnit:"raw binary float, default 1; textual percent conventions are not silently applied",defaultFrame:{scaleX:1,scaleY:1,rotation:0,rgba:[255,255,255,255],blend:"NONE",flipX:false,flipY:false},nativeExecuted:false}};
  const readErrors=[];const textCache=new Map();const animationJobs=new Map();const scriptJobs=new Map();const dependencyEdges=[];const skillByRole=new Map();const objRegistry=new Map();const mobRegistry=new Map();const roleMotions=new Map();const bindingEvidence=[];
  const resolveRef=(owner,ref)=>{const n=norm(ref);const candidates=[n,norm(path.posix.join(path.posix.dirname(owner),n))];if(owner.startsWith("sqr/"))candidates.push("sqr/"+n);if(owner.startsWith("character/")){const ps=owner.split("/");candidates.push(ps.slice(0,2).join("/")+"/"+n);}if(owner.startsWith("skill/"))candidates.push("skill/"+n);if(owner.startsWith("passiveobject/"))candidates.push("passiveobject/"+n);if(owner.startsWith("monster/"))candidates.push("monster/"+n);return unique(candidates).find(p=>files.has(p))||null;};
  const raw=async(p)=>{const meta=files.get(p);if(!meta||meta.dataLength>32*1024*1024)throw new Error("missing-or-oversized:"+p);const r=await api.readFile(session.sessionId,p,{rawContent:true});return {bytes:Buffer.from(r.base64Content,"base64"),isScript:r.isScriptFile};};
  const readText=async(p)=>{if(textCache.has(p))return textCache.get(p);try{let r=await api.readFile(session.sessionId,p,{pvfEncoding:SOURCE.encoding,autoConvertStringLink:true});let text=r.textContent;if(typeof text!=="string")return null;const risk=textEncodingRisk(text);let encoding=SOURCE.encoding;if(risk.privateUseCount||risk.replacementCount){const alt=await api.readFile(session.sessionId,p,{pvfEncoding:"Cn",autoConvertStringLink:true});if(typeof alt.textContent==="string"&&textEncodingRisk(alt.textContent).score<risk.score){text=alt.textContent;encoding="Cn";}}
      const result={text,encoding};if(textCache.size<3000)textCache.set(p,result);return result;}catch(e){readErrors.push({path:p,error:e.message});return null;}};
  const queueAni=(role,p,category,evidence,shared=false)=>{if(!p||!p.endsWith(".ani")||!files.has(p))return null;const key=role+"|"+p;let job=animationJobs.get(key);if(!job){job={role,p,category,evidence:[],shared,id:stable("ani",role,p)};animationJobs.set(key,job);}if(evidence&&!job.evidence.some(x=>JSON.stringify(x)===JSON.stringify(evidence)))job.evidence.push(evidence);return job.id;};
  const queueScript=(role,p,evidence)=>{if(!p||!files.has(p)||!/[.](chr|skl|nut|obj|mob|act|als)$/i.test(p))return;const key=role+"|"+p;let job=scriptJobs.get(key);if(!job){job={role,p,evidence:[],done:false};scriptJobs.set(key,job);}if(evidence)job.evidence.push(evidence);};
  const categoryFor=(p,fallback="effect")=>p.startsWith("monster/")?"summon":/\/weapon\//.test(p)?"weapon":fallback;
  try{
    console.log(JSON.stringify({phase:"source-open",entries:session.fileCount,source:SOURCE.id}));
    for(const [p,map] of [["passiveobject/passiveobject.lst",objRegistry],["monster/monster.lst",mobRegistry]]){const r=await readText(p);if(r)for(const m of r.text.matchAll(/^\s*(-?\d+)\s+`([^`]+)`/gm)){const resolved=resolveRef(p,m[2]);if(resolved)map.set(Number(m[1]),resolved);}}
    for(const role of ROLES){
      const reg=await readText(role.registry);const roleSkills=[];
      if(reg)for(const m of reg.text.matchAll(/^\s*(-?\d+)\s+`([^`]+)`/gm)){
        const skillId=Number(m[1]),p=resolveRef(role.registry,m[2]);const record={id:stable("skill",role.id,role.registry+"#"+skillId),role:role.id,skillId,name:null,name2:null,path:p||m[2],sourceId:SOURCE.id,skillClass:null,growtypes:[],status:"unresolved",animationIds:[],issues:[],registry:role.registry};
        if(p){const r=await readText(p);if(r){const f=mapSections(sections(r.text));record.name=nameField(f,"NAME")||nameField(f,"NAME2")||path.posix.basename(p,".skl");record.name2=nameField(f,"NAME2");record.skillClass=scalar(f,"SKILL CLASS");record.growtypes=numbers(f["SKILL FITNESS GROWTYPE"]);record.encoding=r.encoding;record.staticData=numbers(f["STATIC DATA"]);record.rawIdentityFields={name:f.NAME||[],name2:f.NAME2||[],skillClass:f["SKILL CLASS"]||[],growtype:f["SKILL FITNESS GROWTYPE"]||[]};queueScript(role.id,p,{path:role.registry,relation:"registered-skill",skillId,skillRecordId:record.id});}else record.issues.push("skill-read-failed");}else record.issues.push("registry-target-missing");
        record.name??=path.posix.basename(m[2]);roleSkills.push(record);catalog.skills.push(record);
      }
      skillByRole.set(role.id,roleSkills);
      queueScript(role.id,role.chr,{relation:"role-owner",path:role.chr});
      for(const p of files.keys()){
        if(p.startsWith(role.bodyPrefix)&&p.endsWith(".ani"))queueAni(role.id,p,"character",{relation:"role-animation-directory",path:role.chr},false);
        else if(p.startsWith(`character/${role.family}/effect/animation/`)&&p.endsWith(".ani"))queueAni(role.id,p,"effect",{relation:"shared-family-effect-directory",path:`character/${role.family}/effect/animation/`},true);
        else if(p.startsWith(`passiveobject/character/${role.family}/`)){
          if(p.endsWith(".ani"))queueAni(role.id,p,"effect",{relation:"shared-family-passive-directory",path:`passiveobject/character/${role.family}/`},true);
          else if(/\.(obj|nut|act)$/.test(p))queueScript(role.id,p,{relation:"shared-family-passive-directory",shared:true});
        }
        if(p.startsWith(role.nutPrefix)&&p.endsWith(".nut"))queueScript(role.id,p,{relation:"role-squirrel-directory",path:role.nutPrefix});
        if(role.id==="gunner_at"&&p.startsWith("monster/gunner/robot/")&&p.endsWith(".mob"))queueScript(role.id,p,{relation:"shared-gunner-family-MOB-owner",path:p,confidence:"candidate",shared:true});
      }
      const chr=await readText(role.chr);if(chr){const f=mapSections(sections(chr.text));catalog.roles.find(x=>x.id===role.id).growtypeNames=(f["GROWTYPE NAME"]||[]).flatMap(quoted).map(decodeUnicodeEscapes);roleMotions.set(role.id,quoted((f["ETC MOTION"]||[]).join("\n")).map(p=>resolveRef(role.chr,p)));}
    }
    console.log(JSON.stringify({phase:"seeded",animations:animationJobs.size,scripts:scriptJobs.size,skills:catalog.skills.length}));
    // Close literal source references and registry-verified spawn IDs. This is data-flow evidence, not runtime execution.
    let processed=0;
    for(const job of scriptJobs.values()){
      if(job.done)continue;job.done=true;const result=await readText(job.p);if(!result)continue;const text=result.text;const code=job.p.endsWith(".nut")?stripComments(text):text;
      const refs=unique(quoted(code).filter(x=>/\.(ani|ani\.als|act|nut|obj|mob)$/i.test(x)));
      const ownerFields=mapSections(sections(text));
      const entityOwner=job.p.endsWith(".mob")||(job.p.endsWith(".obj")&&quoted((ownerFields["ETC MOTION"]||[]).join("\n")).filter(x=>x.endsWith(".ani")).length>=2);
      const inheritedCandidate=job.evidence.some(e=>e.confidence==="candidate");
      for(const ref of refs){const target=resolveRef(job.p,ref);if(!target)continue;const edge={from:job.p,to:target,relation:entityOwner?"owner-motion-reference":"literal-resource-reference",role:job.role,...(inheritedCandidate?{confidence:"candidate"}:{})};dependencyEdges.push(edge);
        if(target.endsWith(".ani")){
          const animationId=queueAni(job.role,target,categoryFor(target,entityOwner?"summon":"effect"),edge,job.p.startsWith("monster/")||job.evidence.some(e=>e.shared));
          if(entityOwner){const queued=animationJobs.get(job.role+"|"+target);queued.category="summon";queued.ownerPath=job.p;queued.ownerName=nameField(ownerFields,"NAME");if(inheritedCandidate)queued.ownershipCandidate=true;}
        }
        else queueScript(job.role,target,edge);
      }
      // For SKL, only registry IDs in explicitly labelled monster/object blocks are promoted.
      for(const sec of sections(text)){if(/(?:summon monster|monster index|monster id|passive object index|passiveobject index)/i.test(sec.tag)){
        const map=/monster/i.test(sec.tag)?mobRegistry:objRegistry;
        for(const n of numbers(sec.lines)){const target=map.get(n);if(target){const edge={from:job.p,to:target,relation:"labelled-registry-id",tag:sec.tag,id:n,role:job.role};dependencyEdges.push(edge);queueScript(job.role,target,edge);}}
      }}
      if(job.p.endsWith(".skl")){
        // Many legacy native skills encode monster IDs in unlabelled static-data columns.
        // Keep exact registry overlaps only as candidates; never promote these to a confirmed skill binding.
        const f=mapSections(sections(text));
        for(const n of unique(numbers(f["STATIC DATA"]).filter(n=>Number.isInteger(n)&&n>=10000))){
          const target=mobRegistry.get(n);if(target){const edge={from:job.p,to:target,relation:"static-data-registry-overlap",tag:"STATIC DATA",id:n,role:job.role,confidence:"candidate",shared:true};dependencyEdges.push(edge);queueScript(job.role,target,edge);}
        }
      }
      if(job.p.endsWith(".nut")){
        for(const m of code.matchAll(/(?:([\w]+)\.)?(sq_SendCreatePassiveObjectPacket|sq_SendCreateMonsterPacket|sq_CreateMonster)\s*\(\s*([^;\n]*)/g)){
          const parts=m[3].split(",");const value=(m[1]?parts[0]:parts[1]||"").trim();if(!/^\d+$/.test(value))continue;const registry=m[2].includes("Passive")?objRegistry:mobRegistry;const target=registry.get(Number(value));if(!target)continue;
          const edge={from:job.p,to:target,relation:"literal-spawn-id",function:m[2],id:Number(value),role:job.role,line:code.slice(0,m.index).split("\n").length};dependencyEdges.push(edge);queueScript(job.role,target,edge);
        }
      }
      if(job.p.endsWith(".chr")||job.p.endsWith(".mob")||job.p.endsWith(".obj")){
        const components=[];
        for(const ref of refs){const target=resolveRef(job.p,ref);if(target?.endsWith(".ani")){const id=stable("ani",job.role,target);components.push({animationId:id,name:path.posix.basename(target,".ani"),path:target,evidence:{path:job.p,relation:"owner-motion-reference"}});}}
        if(components.length)catalog.scenes.push({id:stable("scene",job.role,job.p),role:job.role,name:path.posix.basename(job.p),type:"explicit",mode:"action-list",sourceId:SOURCE.id,ownerPath:job.p,components,evidence:job.evidence,issues:["owner-motion-list-not-whole-skill-timeline"],shared:job.p.startsWith("monster/")});
      }
      if(++processed%500===0)console.log(JSON.stringify({phase:"dependency-closure",processed,queued:scriptJobs.size,animations:animationJobs.size}));
      if(scriptJobs.size>18000)throw new Error("Unexpected script closure >18000; inspect before broadening scope");
    }
    // Registration supplies the actual skill index; state index is a separate field.
    // A -1 skill parameter never becomes a skill ID by copying the state number.
    for(const role of ROLES){
      const motion=roleMotions.get(role.id)||[];const skills=new Map((skillByRole.get(role.id)||[]).map(s=>[s.skillId,s]));
      for(const job of scriptJobs.values()){
        if(job.role!==role.id||!job.p.endsWith(".nut"))continue;
        const r=await readText(job.p);if(!r)continue;const code=stripComments(r.text);
        const reg=/\bpushState\s*\(\s*([^,]+)\s*,\s*["']([^"']+)["']\s*,\s*["']([^"']+)["']\s*,\s*([^,]+)\s*,\s*([^\)\r\n]+)\)/g;let m;
        while((m=reg.exec(code))){
          const expectedJob={gunner_at:["5","ENUM_CHARACTERJOB_AT_GUNNER"],swordman_at:["10","ENUM_CHARACTERJOB_AT_SWORDMAN","ENUM_CHARACTERJOB_ATSWORDMAN"],mage:["3","ENUM_CHARACTERJOB_MAGE"]}[role.id];
          if(!expectedJob.includes(m[1].trim()))continue;
          const skillRaw=m[5].trim();if(!/^\d+$/.test(skillRaw))continue;const skillId=Number(skillRaw),skill=skills.get(skillId);if(!skill)continue;
          const target=resolveRef(job.p,m[2]);if(!target)continue;const body=await readText(target);if(!body)continue;const targetCode=stripComments(body.text);
          const registration={role:role.id,skillId,skillPath:skill.path,registry:role.registry,registrationPath:job.p,registrationLine:code.slice(0,m.index).split("\n").length,jobIndexRaw:m[1].trim(),callback:m[3],stateIndexRaw:m[4].trim(),skillIndex:skillId,scriptPath:target,relation:"pushState-fifth-argument",animations:[],unresolvedIndices:[],literalDraws:[]};
          for(const call of targetCode.matchAll(/\.sq_SetCurrentAnimation\s*\(\s*([^\)\r\n]+)\)/g)){
            const expression=call[1].trim();const index=/^\d+$/.test(expression)?Number(expression):null;
            const animationPath=index===null?null:motion[index];
            const line=targetCode.slice(0,call.index).split("\n").length;
            if(!animationPath){registration.unresolvedIndices.push({line,expression,issue:index===null?"dynamic-animation-index":"CHR-etc-motion-index-missing-or-out-of-range"});continue;}
            const prior=targetCode.slice(0,call.index);const funcs=[...prior.matchAll(/\bfunction\s+([\w]+)\s*\(/g)];const near=targetCode.split(/\r?\n/).slice(Math.max(0,line-7),line+1).filter(x=>/\b(if|else|case|switch)\b/.test(x)).map(x=>x.trim()).slice(-4);
            const animationId=queueAni(role.id,animationPath,"character",{relation:"registered-state-CHR-motion",path:target,line,skillId,animationIndex:index,chr:role.chr},false);
            registration.animations.push({animationId,path:animationPath,animationIndex:index,scriptPath:target,line,functionName:funcs.at(-1)?.[1]||null,nearbyConditions:near,indexBase:0,chr:role.chr});
          }
          // Literal draw-only creation is an actual visual API; plain CreateAnimation queries remain resource candidates.
          for(const call of targetCode.matchAll(/\b(sq_AddDrawOnlyAniFromParent|sq_CreateDrawOnlyObject)\s*\(\s*[^,]+,\s*["']([^"']+\.ani)["']\s*,([^\r\n;]*)/gi)){
            const p=resolveRef(target,call[2]);if(!p)continue;const animationId=queueAni(role.id,p,categoryFor(p),{relation:"registered-state-literal-draw-only",path:target,skillId,line:targetCode.slice(0,call.index).split("\n").length},true);registration.literalDraws.push({animationId,path:p,function:call[1],argumentTail:call[3].slice(0,200),line:targetCode.slice(0,call.index).split("\n").length});
          }
          registration.skillLevelCrossCheck=new RegExp("(?:sq_GetSkillLevel|sq_GetLevelData)\\s*\\([^\\n;]{0,150}?\\b"+skillId+"\\b").test(targetCode);
          const animationIds=unique([...registration.animations,...registration.literalDraws].map(a=>a.animationId));
          skill.bindingEvidence??=[];skill.bindingEvidence.push(registration);bindingEvidence.push(registration);
          skill.animationIds.push(...animationIds);
          if(animationIds.length){skill.status="registered-state";skill.timelineStatus="partial-timeline";skill.issues=skill.issues.filter(x=>x!=="skill-animation-binding-unresolved");skill.issues.push("NUT-state-branches-not-whole-skill-sequence");
            catalog.scenes.push({id:stable("skillscene",role.id,skill.path+"|"+target),role:role.id,name:skill.name,type:"explicit",mode:"action-list",sourceId:SOURCE.id,skillRecordId:skill.id,skillId,components:unique(registration.animations.map(a=>a.path)).map(p=>{const a=registration.animations.find(x=>x.path===p);return {animationId:a.animationId,name:path.posix.basename(p,".ani"),path:p,evidence:{path:target,line:a.line,relation:"registered-state-CHR-motion"}};}),evidence:[{path:job.p,line:registration.registrationLine,relation:"pushState-fifth-argument",skillId}],issues:["partial-state-actions-not-fixed-skill-timeline"]});
          }
        }
      }
    }
    // Skill -> animation links only when an actual literal/registry path chain closes.
    const adjacency=new Map();for(const edge of dependencyEdges){if(edge.confidence==="candidate")continue;const k=edge.role+"|"+edge.from;if(!adjacency.has(k))adjacency.set(k,[]);adjacency.get(k).push(edge.to);}
    for(const skill of catalog.skills){const seen=new Set(),queue=[skill.path];while(queue.length&&seen.size<3000){const p=queue.pop();if(seen.has(p))continue;seen.add(p);if(p.endsWith(".ani")){skill.animationIds.push(stable("ani",skill.role,p));continue;}queue.push(...(adjacency.get(skill.role+"|"+p)||[]));}skill.animationIds=unique(skill.animationIds);if(skill.animationIds.length&&skill.status!=="registered-state")skill.status="explicit";if(!skill.animationIds.length)skill.issues.push("skill-animation-binding-unresolved");delete skill.staticData;}
    const entriesByKey=new Map();let aniDone=0;let outputBytes=0;
    for(const job of animationJobs.values()){
      let animation;try{
        const r=await raw(job.p);let inspection=null,text=null;
        if(r.isScript){const tr=await readText(job.p);text=tr?.text||null;}
        else{inspection=inspectBinaryAni(r.bytes);if(inspection?.fullyConsumed)text=inspection.text;}
        if(!text){animation={id:job.id,path:job.p,sourceId:SOURCE.id,role:job.role,loop:false,loopStart:null,loopEnd:null,frames:[],globalFields:{},unsupportedTags:[inspection?"trailing-binary-data":"unrecognized-binary-ANI"],fullyConsumed:false,issues:[inspection?"binary-not-fully-consumed":"binary-format-unsupported"],templates:[]};}
        else animation=normalizeAni(job.id,job.role,job.p,text,inspection,r.bytes);
        animation.rawSha256=hash(r.bytes);animation.byteLength=r.bytes.length;
      }catch(e){animation={id:job.id,path:job.p,sourceId:SOURCE.id,role:job.role,loop:false,frames:[],globalFields:{},unsupportedTags:[],fullyConsumed:false,issues:["read-failed:"+e.message],templates:[]};readErrors.push({path:job.p,error:e.message});}
      // Auto Layer Script: same-named .ani.als is an actual authored composition relation.
      const alsPath=job.p+".als";
      if(files.has(alsPath)){
        const als=await readText(alsPath);if(als){const defs=new Map(),events=[],unknown=[];const ss=sections(als.text);
          for(const sec of ss){if(sec.tag==="USE ANIMATION"){const q=quoted(sec.lines.join("\n"));for(let i=0;i+1<q.length;i+=2){const target=resolveRef(job.p,q[i]);if(target){const animationId=queueAni(job.role,target,categoryFor(target,job.category),{from:job.p,to:target,path:alsPath,relation:"auto-layer-use-animation",uniqueName:q[i+1]},job.shared);defs.set(q[i+1],{uniqueName:q[i+1],animationId,path:target});}else animation.issues.push("ALS-child-missing:"+q[i]);}}
            else if(sec.tag==="ADD"||sec.tag==="REMOVE"||sec.tag==="NONE EFFECT ADD"){
              const joined=sec.lines.join("\n");const re=/(-?\d+)\s+(-?\d+)\s+`([^`]+)`/g;let m;while((m=re.exec(joined))){const frame=Number(m[1]);const supported=frame>=0&&frame<animation.frames.length;const prior=animation.frames.filter(f=>f.index<frame);const timeMs=supported&&prior.every(f=>Number.isFinite(f.delayMs))?prior.reduce((s,f)=>s+f.delayMs,0):null;if(!supported)animation.issues.push("ALS-event-frame-out-of-range:"+frame);events.push({type:sec.tag==="REMOVE"?"remove":"add",frame,layer:Number(m[2]),uniqueName:m[3],animationId:defs.get(m[3])?.animationId||null,timeMs,supported,raw:m[0],originalTag:sec.tag,noneEffect:sec.tag==="NONE EFFECT ADD",inheritEffects:sec.tag!=="NONE EFFECT ADD"});}
            }else unknown.push(sec);
          }
          for(const e of events)e.animationId=defs.get(e.uniqueName)?.animationId||null;
          animation.layerAnimations=[...defs.values()];animation.layerEvents=events;animation.alsPath=alsPath;animation.alsFields=mapSections(ss);if(unknown.length)animation.issues.push("unknown-ALS-tags:"+unique(unknown.map(s=>s.tag)).join(","));if(events.some(e=>!e.animationId))animation.issues.push("ALS-event-instance-unresolved");
          if(defs.size)catalog.scenes.push({id:stable("als",job.role,alsPath),role:job.role,name:path.posix.basename(job.p,".ani")+" · 自动图层",type:"explicit",mode:"layer-events",parentAnimationId:job.id,sourceId:SOURCE.id,components:[...defs.values()].map(d=>({...d,instanceId:d.uniqueName})),events,evidence:[{path:alsPath,relation:"same-name-ALS"}],issues:unknown.length?["ALS-unknown-tags"]:[]});
        }
      }
      const images=unique(animation.frames.map(f=>f.imagePath).filter(Boolean));
      const duration=animation.frames.length&&animation.frames.every(f=>Number.isFinite(f.delayMs)&&f.delayMs>=0)?animation.frames.reduce((s,f)=>s+f.delayMs,0):null;
      if(job.ownershipCandidate)animation.issues.push("role-ownership-candidate-not-confirmed-skill-binding");
      const folder=path.posix.dirname(job.p);const group=job.ownerPath||folder;const entry={id:job.id,role:job.role,category:job.category,name:path.posix.basename(job.p,".ani"),path:job.p,frameCount:animation.frames.length||null,durationMs:duration,loop:animation.loop,supported:animation.fullyConsumed&&animation.frames.length>0,issues:animation.issues,images,sourceId:SOURCE.id,group,groupId:stable("group",job.role,group),groupName:job.ownerName||path.posix.basename(folder),ownerPath:job.ownerPath,ownershipStatus:job.ownershipCandidate?"candidate":job.shared?"shared-directory":"role-owner",shared:job.shared,evidence:job.evidence.slice(0,12),skillIds:[],sceneIds:[]};
      const serial=JSON.stringify(animation);const animationPath=path.join(OUT,"animations",job.id+".json");fs.writeFileSync(animationPath+".building",serial);fs.renameSync(animationPath+".building",animationPath);outputBytes+=Buffer.byteLength(serial);catalog.entries.push(entry);entriesByKey.set(job.role+"|"+job.p,entry);
      if(++aniDone%2000===0){console.log(JSON.stringify({phase:"animations",done:aniDone,queued:animationJobs.size,outputMiB:Math.round(outputBytes/1048576)}));await api.releaseMemory(session.sessionId);}
    }
    const byId=new Map(catalog.entries.map(e=>[e.id,e]));
    for(const skill of catalog.skills)for(const id of skill.animationIds){const e=byId.get(id);if(e)e.skillIds.push(skill.id);}
    for(const scene of catalog.scenes){const ids=unique([scene.parentAnimationId,...scene.components.map(c=>c.animationId)].filter(Boolean));for(const id of ids){const e=byId.get(id);if(e)e.sceneIds.push(scene.id);}}
    // Unbound native skills still get labelled navigation candidates; these never count as proven bindings.
    for(const skill of catalog.skills){if(skill.animationIds.length)continue;let stem=path.posix.basename(skill.path,".skl").replace(/^(?:atgunner|atswordman|mage)_/,"");const keys=unique([stem,stem.replace(/^robot/,"")]).filter(k=>k.length>=4&&!/^(?:attack|basic|master|weapon|common|skill|buff|guard|armor)/.test(k));
      if(!keys.length)continue;const candidates=catalog.entries.filter(e=>e.role===skill.role&&keys.some(k=>e.path.includes(k))).sort((a,b)=>(a.category==="character"?-1:0)-(b.category==="character"?-1:0)||a.path.localeCompare(b.path)).slice(0,40);
      if(candidates.length){skill.candidateAnimationIds=candidates.map(e=>e.id);skill.candidateEvidence={relation:"name-navigation-only",tokens:keys,warning:"仅同名资源导航候选，未证实技能绑定，不能作为完整技能合成。"};}
    }
    // Filename phase sets are navigation aids only, explicitly distinct from authored ALS scenes.
    const phaseGroups=new Map();for(const e of catalog.entries){const m=/(.*?)(?:[_-])(start|loop|end|ready|cast|attack|stay|move|damage)(\d*)$/i.exec(e.name);if(!m)continue;const key=e.role+"|"+e.group+"|"+m[1];if(!phaseGroups.has(key))phaseGroups.set(key,[]);phaseGroups.get(key).push({entry:e,phase:m[2].toLowerCase()});}
    for(const [key,group] of phaseGroups){if(group.length<2)continue;const e=group[0].entry;catalog.scenes.push({id:stable("phase",e.role,key),role:e.role,name:(e.groupName+" / "+key.split("|").pop()),type:"phase-set",mode:"component-selector",sourceId:SOURCE.id,components:group.map(g=>({animationId:g.entry.id,phase:g.phase})),evidence:[{relation:"filename-phase-navigation"}],issues:["filename-group-not-confirmed-whole-skill"]});}
    for(const role of ROLES){const es=catalog.entries.filter(e=>e.role===role.id),sk=catalog.skills.filter(s=>s.role===role.id);catalog.coverage.roles[role.id]={characterAnimations:es.filter(e=>e.category==="character").length,effectAnimations:es.filter(e=>e.category==="effect").length,summonAnimations:es.filter(e=>e.category==="summon").length,weaponAnimations:es.filter(e=>e.category==="weapon").length,totalAnimations:es.length,supportedAnimations:es.filter(e=>e.supported).length,unsupportedAnimations:es.filter(e=>!e.supported).length,registeredSkills:sk.length,explicitSkillBindings:sk.filter(s=>s.animationIds.length).length,registeredStateBindings:sk.filter(s=>s.status==="registered-state").length,unresolvedSkills:sk.filter(s=>!s.animationIds.length).length,modernCoverage:"unknown; old community registry is not complete current-CN skill inventory",sharedOwnershipUnconfirmed:es.filter(e=>e.shared).length};}
    catalog.coverage.readErrors=readErrors.length;catalog.coverage.animationBytes=outputBytes;catalog.coverage.elapsedSeconds=(Date.now()-started)/1000;catalog.coverage.sourceMetadataUnchanged=fs.statSync(SOURCE.path).mtimeMs===statBefore.mtimeMs&&fs.statSync(SOURCE.path).size===statBefore.size;
    catalog.entries.sort((a,b)=>a.role.localeCompare(b.role)||a.category.localeCompare(b.category)||a.path.localeCompare(b.path));
    write(path.join(OUT,"catalog.json"),catalog);write(path.join(OUT,"dependencies.json"),{sourceId:SOURCE.id,edges:dependencyEdges,readErrors});write(path.join(OUT,"binding_evidence.json"),{sourceId:SOURCE.id,registrations:bindingEvidence,rule:"pushState literal fifth argument must match real role registry; literal animation index maps to zero-based role CHR etc motion; runtime branches retained, not concatenated"});write(path.join(OUT,"build_report.json"),{source:SOURCE,sourceShaVerified:true,toolHashes:HASHES,entryCount:catalog.entries.length,skills:catalog.skills.length,scenes:catalog.scenes.length,coverage:catalog.coverage});
    console.log(JSON.stringify({phase:"complete",animations:catalog.entries.length,skills:catalog.skills.length,scenes:catalog.scenes.length,coverage:catalog.coverage}));
  }finally{await api.closeSession(session.sessionId);}
}
main().catch(e=>{console.error(e.stack);process.exitCode=1;});
