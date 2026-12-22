/** A stand-in for the studio engine. Unit tests and browser tests use the same answers. Nothing here generates anything. */
import {applyPatch} from "./store";
import {Catalog,Cut,Generation,Job,LibraryPerson,Model,Shot,Summary,video} from "./studio";

export const pid="a".repeat(32),toolsId="e".repeat(32);
export function newCut(shots:Shot[]):Cut{
  return {title:"T",shots,sources:"",online_research:false,evidence:[],vision_review:[],review:[],bible:"",mode:"guided",voice:"am_michael",aspect:"16:9",fps:24,music:"",
    target_shots:1,target_seconds:4,image_model:"auto",video_model:"auto",checkpoints:[],music_gain:.1,cast:[],captions:"off",voice_speed:1,pronunciations:{},audience:"",
    instructions:"",writer:"ollama",cast_plan:"invent",animation:"balanced",height:1080,duck:true,auto_review:true,cloud_budget:0,style:"s",
    performance:"balanced",image_size:"",upscale:false,encoder:"auto",voice_engine:"kokoro",delivery:"",subscribe:"off",elements:[],
    style_bible:{line:"",palette:[],lighting:"",avoid:"",refs:[]},dossier:{summary:"",angles:[],angle:"",claims:[]},
    publish:{titles:[],title:"",description:"",tags:[],thumbnails:[],thumbnail:""}};
}
const APACHE={name:"Apache-2.0",commercial:"Allowed",url:"https://www.apache.org/licenses/LICENSE-2.0"};
const model=(id:string,name:string,kind:string,extra:Partial<Model>={}):Model=>({id,name,version:"1.0",kind,engine:"wan2gp",quantization:"INT8",variants:[],license:APACHE,gate:false,accepted:false,
  installed:true,ready:true,reason:"",missing_bytes:0,total_bytes:4408757118,vram_gib:10,fits:true,capabilities:[],sizes:[],steps:4,max_refs:0,max_seconds:0,negative:false,best_for:"",location:"local",measured:null,...extra});
export const catalog=():Catalog=>({gpu:{name:"NVIDIA GeForce RTX 5080",used:1640,total:16303,temperature:41},free_disk_gib:812.4,
  presets:{draft:{name:"Draft",note:"Quick storyboard and concepts"},fast:{name:"Fast production",note:"Most pictures per hour"},balanced:{name:"Balanced",note:"Recommended for everyday films"},
    high:{name:"High quality",note:"Best pictures and important animation"},low_vram:{name:"Low VRAM",note:"Slower, but safest with little graphics memory"},cloud_hybrid:{name:"Cloud hybrid",note:"Local, and you approve single shots for Higgsfield"}},
  models:[
    model("flux2_klein_4b","FLUX.2 Klein 4B","image",{version:"FLUX.2",capabilities:["text to image","edit","references","several references","batch"],sizes:["768x432","1024x576","1344x768"],max_refs:4,best_for:"Most illustrations. Fast, and keeps a character like the reference sheet.",
      measured:{runs:3,median_seconds:8.4,best_seconds:7.9,first_seconds:31.2,peak_gpu_mib:10120,peak_ram_mib:18200,at:"2026-12-20 10:00:00"}}),
    model("z_image_base","Z-Image Base","image",{negative:true,steps:30,capabilities:["text to image","negative prompt"],best_for:"When a negative prompt is needed. Slow."}),
    model("flux3_klein","FLUX 3 Image Klein","image",{version:"FLUX 3, 5.6B distilled",engine:"comfyui",gate:true,installed:false,ready:false,reason:"The licence has not been accepted yet",missing_bytes:11022645311,total_bytes:11022645311,vram_gib:12,max_refs:10,steps:16,
      capabilities:["text to image","edit","references","several references"],variants:["INT8 ConvRot","NVFP4"],best_for:"Thumbnails, character sheets and crowded scenes.",
      license:{name:"FLUX Kommunity License 1.0",url:"https://bfl.ai/licensing",commercial:"Allowed while yearly revenue, together with affiliates, is under US$5 million."}}),
    model("ltx25","LTX 2.5 22B","video",{engine:"comfyui",max_seconds:10,vram_gib:15,negative:true,total_bytes:38329273320,capabilities:["picture to video","text to video","first and last frame"],best_for:"Picture to video. The licence allows worldwide use.",
      license:{name:"LTX-2.x Community License",url:"https://github.com/Lightricks/LTX-2",commercial:"Allowed under US$10 million yearly revenue. Clips must be disclosed as AI-made."}}),
    model("ltx2_22B_distilled_gguf_q4_k_m","LTX-2.3 22B","video",{max_seconds:10,vram_gib:12,total_bytes:12971904032,quantization:"GGUF Q4_K_M",capabilities:["picture to video","text to video"],best_for:"Clips when LTX 2.5 is not available."}),
    model("kokoro","Kokoro","voice",{engine:"kokoro",quantization:"FP32",vram_gib:0,total_bytes:0,capabilities:["narration","word times","speed"],best_for:"Fast narration on the processor."}),
    model("ace_step_v1_5","ACE-Step 1.5 Turbo","music",{installed:false,ready:false,reason:"Not installed",missing_bytes:3930702998,total_bytes:3930702998,vram_gib:8,max_seconds:240,capabilities:["instrumental music"],best_for:"Quiet background music."}),
    model("higgsfield","Higgsfield","cloud",{engine:"higgsfield",location:"cloud",quantization:"",total_bytes:0,vram_gib:0,best_for:"Single pictures and clips you approve one by one.",license:{name:"Higgsfield terms",commercial:"Set by your plan. Uses paid credits.",url:"https://higgsfield.ai"}}),
  ]});
export const job=(extra:Partial<Job>={}):Job=>({id:"j",project:pid,revision:1,action:"images",target:"",status:"running",progress:0,message:"",result:"",created:"",updated:"",payload:"",...extra});
const SOUNDS=[{name:"pop",label:"Pop",seconds:.3},{name:"whoosh",label:"Whoosh",seconds:.6},{name:"page",label:"Page turn",seconds:.8}];
const REVIEW=new Set(["/edits","/jobs"]);

/** Behaves like the real routes: revisions, locked shots, per-field edits, one queue. */
export function fake(shots:Shot[]){
  const db={
    rev:1,cut:newCut(shots),receipt:{} as Record<string,unknown>,idea:async()=>({}) as Partial<Shot>,bodies:[] as {action:string;targets?:string[];instruction?:string}[],calls:[] as string[],
    job:undefined as Job|undefined,down:false,delay:0,old:false,
    catalog:catalog(),queue:[] as Job[],made:[] as Generation[],people:[] as LibraryPerson[],films:undefined as Summary[]|undefined,sent:[] as {path:string;body:Record<string,unknown>}[],
    settings:{ollama_model:"qwen3:14b",vision_model:"",openrouter_model:"openrouter/free",gemini_model:"gemini-2.0-flash",groq_model:"",has_openrouter:false,has_gemini:true,has_groq:false} as Record<string,unknown>,
    assistants:undefined as unknown[]|undefined,presets:undefined as unknown[]|undefined,
  };
  type Answer={status:number;data:unknown};
  const reply=(status:number,data:unknown):Answer=>({status,data});
  const whole=()=>reply(200,{id:pid,revision:db.rev,cut:db.cut});
  const store=(next:Cut)=>{
    for(const old of db.cut.shots)if(old.approved&&JSON.stringify({...next.shots.find(s=>s.id===old.id),approved:true})!==JSON.stringify(old))
      return reply(409,{detail:"Unlock approved shots in a separate edit first."});
    db.cut=structuredClone(next);db.rev++;return whole();
  };
  const start=(extra:Partial<Job>)=>{const j=job({id:"q"+(db.queue.length+1),project:toolsId,status:"queued",created:"2026-12-22 10:00:00",...extra});db.queue=[j,...db.queue];return reply(200,j)};
  const summary=():Summary=>{const s=db.cut.shots;return {id:pid,title:db.cut.title,revision:db.rev,modified:"2026-12-22 09:00:00",shots:s.length,seconds:s.reduce((n,x)=>n+x.duration,0),
    narrated:s.filter(x=>x.audio).length,illustrated:s.filter(x=>x.visual).length,approved:s.filter(x=>x.approved).length,cover:s.find(x=>x.visual&&!video(x.visual))?.visual||""}};
  // Every route is listed in the order the engine would match it.
  const answer=async(m:string,url:string,body?:any):Promise<Answer>=>{ // eslint-disable-line @typescript-eslint/no-explicit-any
    const p=url.replace("/api/studio",""),path=p.split("?")[0],query=new URLSearchParams(p.split("?")[1]||""),film="/projects/"+pid;
    db.calls.push(m+" "+p.replace(film,""));
    if(m!=="GET"&&!REVIEW.has(path.replace(film,"")))db.sent.push({path:p.replace(film,""),body:body||{}});
    if(!db.old&&!path.startsWith("/projects")){
      if(path==="/catalog")return reply(200,db.catalog);
      if(path==="/hardware")return reply(200,{gpu:db.catalog.gpu,ram:{used:21914,total:65229},disk_free_gib:db.catalog.free_disk_gib,job:db.queue.find(j=>j.status==="running")||null});
      const row=/^\/catalog\/([^/]+)\/(license|install)$/.exec(path);
      if(row){
        const found=db.catalog.models.find(x=>x.id===row[1]);
        if(!found)return reply(404,{detail:"Unknown project, revision, or job"});
        if(row[2]==="license"){found.accepted=body.accept;found.reason=found.accepted?found.installed?"":"Not installed":"The licence has not been accepted yet";found.ready=found.installed&&found.accepted;return reply(200,found)}
        if(found.gate&&!found.accepted)return reply(409,{detail:"Accept the licence first."});
        return start({action:"install",message:"Waiting to download "+found.name});
      }
      if(path==="/benchmark")return start({action:"benchmark"});
      if(path==="/generate/pictures"||path==="/generate/clips")return start({action:path.endsWith("clips")?"clip":"picture",payload:JSON.stringify({items:body.items})});
      if(path==="/generations"){
        const ask=(k:string)=>query.get(k)||"",at=+ask("offset"),n=+ask("limit")||60;
        const all=db.made.filter(g=>(!ask("kind")||g.kind===ask("kind"))&&(!ask("model")||g.model===ask("model"))&&(!ask("project")||g.project===ask("project"))&&(ask("favorite")!=="true"||g.favorite)&&g.prompt.toLowerCase().includes(ask("search").toLowerCase()));
        return reply(200,{total:all.length,items:all.slice(at,at+n)});
      }
      if(path.startsWith("/generations/")){
        const id=path.split("/")[2],found=db.made.find(g=>g.id===id);
        if(!found)return reply(404,{detail:"Unknown project, revision, or job"});
        if(m==="DELETE")db.made=db.made.filter(g=>g.id!==id);else found.favorite=body.favorite;
        return reply(200,m==="DELETE"?{ok:true}:found);
      }
      if(path==="/jobs")return reply(200,[...db.job?[{...db.job,project_title:db.cut.title}]:[],...db.queue].filter(j=>!query.get("status")||j.status===query.get("status")));
      const act=/^\/jobs\/([^/]+)\/(pause|resume|cancel|retry)$/.exec(path),mine=act&&db.queue.find(j=>j.id===act[1]);
      if(mine){
        if(act![2]==="retry")return start({...mine,id:mine.id+"r",status:"queued",progress:0,message:""});
        mine.status={pause:"paused",resume:"queued",cancel:"cancelled"}[act![2] as "pause"];
        return reply(200,mine);
      }
      if(path==="/sounds")return reply(200,SOUNDS);
      if(path.startsWith("/characters")){
        const id=path.split("/")[2],found=db.people.find(c=>c.id===id);
        if(m==="GET")return reply(200,db.people.filter(c=>!query.get("kind")||c.kind===query.get("kind")));
        if(m==="POST"){const c={id:String(db.people.length+1).repeat(32).slice(0,32),name:"",look:"",rig:"",sheet:"",hair:"",face:"",clothing:"",body:"",palette:[],views:[],kind:"character",source:"studio",...body};db.people=[...db.people,c];return reply(200,c)}
        if(!found)return reply(404,{detail:"Unknown project, revision, or job"});
        if(m==="DELETE"){db.people=db.people.filter(c=>c!==found);return reply(200,{ok:true})}
        if(db.people.some(c=>c!==found&&c.name===body.name))return reply(409,{detail:"A library character already has that name"});
        return reply(200,Object.assign(found,body));
      }
      if(path==="/settings"){
        const clear=!!body?.clear;delete body?.clear;
        for(const [k,v] of Object.entries(body||{}))if(k.endsWith("_key")){if(v||clear)db.settings["has_"+k.slice(0,-4)]=!!v}else db.settings[k]=v;
        return reply(200,db.settings);
      }
      if(path==="/status")return reply(200,{gpu:db.catalog.gpu,free_gib:db.catalog.free_disk_gib,llms:["qwen3:14b","gemma3:12b"],wan2gp:true,comfyui:true,voice_environment:true,higgsfield_cli:false,writer_model:"qwen3:14b",vision_model:"gemma3:12b"});
      if(path==="/tools/upload")return reply(200,{project:toolsId,key:"b".repeat(32)+".png",url:`/api/studio/projects/${toolsId}/media/${"b".repeat(32)}.png`});
    }
    if(path==="/projects"&&m==="GET")return reply(200,db.films||[summary()]);
    if(path===film+"/attach"){
      const shot=db.cut.shots.find(s=>s.id===body.shot);
      if(shot?.approved)return reply(409,{detail:"Unlock approved shots in a separate edit first."});
      return store({...db.cut,shots:db.cut.shots.map(s=>s===shot?{...s,visual:body.asset}:s)});
    }
    if(path===film+"/sounds"&&!db.old)return store({...db.cut,shots:db.cut.shots.map(s=>s.id===body.shot?{...s,sounds:[...s.sounds,{asset:"c".repeat(32)+".wav",at:body.at,gain:body.gain,name:SOUNDS.find(x=>x.name===body.name)?.label||body.name}]}:s)});
    if(path===film+"/bible"&&!db.old)return reply(200,{characters:db.cut.cast,elements:db.cut.elements,style:db.cut.style_bible,text:"Character Bible\n\n"+db.cut.cast.map(c=>c.name+": "+c.look).join("\n")+"\n\nVisual Style Bible\n\n"+db.cut.style});
    if(path.endsWith("/publish.txt"))return reply(200,db.cut.publish.title+"\n\n"+db.cut.publish.description);
    if(path.endsWith("/edits")){
      const values=Object.values(body.shots as Record<string,Partial<Shot>>);
      if(values.some(s=>(s.duration??1)>1200))return reply(422,{detail:[{loc:["duration"],msg:"too long"}]});
      if((body.cut.delivery||"").length>300)return reply(422,{detail:[{loc:["delivery"],msg:"too long"}]});
      if(Object.keys(body.shots).some(id=>!db.cut.shots.some(s=>s.id===id)))return reply(404,{detail:"Unknown project, revision, or job"});
      if(Object.values((body.people||{}) as Record<string,{name?:string}>).some(c=>c.name===""))return reply(422,{detail:[{loc:["name"],msg:"too short"}]});
      return store(applyPatch(db.cut,body));
    }
    if(path.includes("/assets")){await new Promise(r=>setTimeout(r,db.delay));return reply(200,{key:"b".repeat(32)+".png",probe:{format:{duration:"3"},streams:[]},source:{}})}
    const words=/\/thumbnails\/(\d+)$/.exec(path);
    if(words)return store({...db.cut,publish:{...db.cut.publish,thumbnails:db.cut.publish.thumbnails.map((t,i)=>i===+words[1]?{...t,text:body.text}:t)}});
    if(path==="/presets"&&db.presets)return reply(200,db.presets);
    if(path==="/assistants"&&db.assistants)return reply(200,db.assistants);
    if(path.endsWith("/revisions")&&db.assistants)return reply(200,[{revision:db.rev,created:"2026-12-22 09:00:00",note:"edit"}]);
    if(/assistants|revisions|split|presets|legacy|settings|status$|characters|catalog|generations|sounds|bible/.test(path))return reply(404,{});
    if(path.includes("/receipts/"))return reply(200,{probe:{format:{},streams:[]},source:db.receipt});
    if(path.endsWith("/suggest"))return reply(200,await db.idea());
    if(m==="POST"&&path.endsWith("/jobs"))db.bodies.push(body);
    if(path.endsWith("/qc"))return reply(200,[]);
    if(path==="/jobs")return reply(404,{});
    if(path.startsWith("/jobs/"))return reply(200,db.job);
    if(path.endsWith("/jobs"))return m==="POST"?(body.revision===db.rev?reply(200,db.job=job({revision:db.rev,action:body.action})):reply(409,{detail:"Stale revision"})):reply(200,db.job?[db.job]:[]);
    if(m==="PUT")return Number(p.split("revision=")[1])===db.rev?store(body):reply(409,{detail:"Project changed. Reload before editing."});
    return whole();
  };
  return Object.assign(db,{answer});
}
