import {vi} from "vitest";
import {applyPatch} from "./store";
import {Cut,Job,Shot} from "./studio";

export const pid="a".repeat(32);
export function newCut(shots:Shot[]):Cut{
  return {title:"T",shots,sources:"",online_research:false,evidence:[],vision_review:[],review:[],bible:"",mode:"guided",voice:"am_michael",aspect:"16:9",fps:24,music:"",
    target_shots:1,target_seconds:4,image_model:"flux2_klein_4b",video_model:"v",checkpoints:[],music_gain:.1,cast:[],captions:"off",voice_speed:1,pronunciations:{},audience:"",
    instructions:"",writer:"ollama",cast_plan:"invent",animation:"balanced",height:1080,duck:true,auto_review:true,cloud_budget:0,style:"s"};
}
/** Behaves like the real routes: revisions, locked shots and per-field edits. */
export function server(shots:Shot[]){
  const db={rev:1,cut:newCut(shots),receipt:{} as Record<string,unknown>,idea:async()=>({}) as Partial<Shot>,bodies:[] as {action:string;targets?:string[]}[],calls:[] as string[],job:undefined as Job|undefined,down:false,delay:0};
  const reply=(status:number,data:unknown)=>({ok:status<400,status,statusText:"",json:async()=>structuredClone(data)});
  const whole=()=>reply(200,{id:pid,revision:db.rev,cut:db.cut});
  const store=(next:Cut)=>{
    for(const old of db.cut.shots)if(old.approved&&JSON.stringify({...next.shots.find(s=>s.id===old.id),approved:true})!==JSON.stringify(old))
      return reply(409,{detail:"Unlock approved shots in a separate edit first."});
    db.cut=structuredClone(next);db.rev++;return whole();
  };
  vi.stubGlobal("fetch",vi.fn(async(url:string,o:{method?:string;body?:string|FormData}={})=>{
    await new Promise(r=>setTimeout(r,5));
    if(db.down)throw new TypeError("offline");
    const p=url.replace("/api/studio",""),m=o.method||"GET";
    db.calls.push(m+" "+p.replace("/projects/"+pid,""));
    const body=typeof o.body==="string"?JSON.parse(o.body):undefined;
    if(p.endsWith("/edits")){
      if(Object.values(body.shots as Record<string,Partial<Shot>>).some(s=>(s.duration??1)>1200))return reply(422,{detail:[{loc:["duration"],msg:"too long"}]});
      if(Object.keys(body.shots).some(id=>!db.cut.shots.some(s=>s.id===id)))return reply(404,{detail:"Unknown project, revision, or job"});
      if(Object.values((body.people||{}) as Record<string,{name?:string}>).some(c=>c.name===""))return reply(422,{detail:[{loc:["name"],msg:"too short"}]});
      return store(applyPatch(db.cut,body));
    }
    if(p.includes("/assets")){await new Promise(r=>setTimeout(r,db.delay));return reply(200,{key:"b".repeat(32)+".png",probe:{format:{duration:"3"},streams:[]},source:{}})}
    if(/assistants|revisions|split/.test(p))return reply(404,{});
    if(p.includes("/receipts/"))return reply(200,{probe:{format:{},streams:[]},source:db.receipt});
    if(p.endsWith("/suggest"))return reply(200,await db.idea());
    if(m==="POST"&&p.endsWith("/jobs"))db.bodies.push(body);
    if(p.endsWith("/qc"))return reply(200,[]);
    if(p.startsWith("/jobs/"))return reply(200,db.job);
    if(p.endsWith("/jobs"))return m==="POST"?(body.revision===db.rev?reply(200,db.job={id:"j",project:pid,revision:db.rev,action:body.action,target:"",status:"running",progress:0,message:"",result:"",created:"",updated:"",payload:""}):reply(409,{detail:"Stale revision"})):reply(200,db.job?[db.job]:[]);
    if(m==="PUT")return Number(p.split("revision=")[1])===db.rev?store(body):reply(409,{detail:"Project changed. Reload before editing."});
    return whole();
  }));
  return db;
}
