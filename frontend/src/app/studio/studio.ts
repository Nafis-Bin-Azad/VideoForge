export type Layer={asset:string;text:string;x:number;y:number;end_x:number;end_y:number;scale:number;rotation:number;opacity:number;start:number;end:number};
export type Character={id:string;name:string;look:string;rig:string;sheet:string};
export type Actor={rig:string;x:number;to_x:number;y:number;size:number;facing:string;action:string;mood:string;outfit:string;at:number};
export type Prop={kind:string;x:number;y:number;size:number;at:number;text:string;values:number[]};
export type Stage={backdrop:string;background:string;actors:Actor[];props:Prop[]};
export type Shot={
  id:string;line:string;prompt:string;chapter:string;duration:number;approved:boolean;
  audio_offset:number;audio_trimmed:boolean;layers:Layer[];effect:string;effect_gain:number;caption:string;clip:boolean;
  reference:string;end_zoom:number;visual:string;audio:string;offset:number;gain:number;zoom:number;x:number;y:number;
  motion:string;seed:number;provider:string;cast:string[];stage:Stage|null;pause:number;transition:string;
  end_x:number;end_y:number;takes:string[];concerns:string[];checked:string;attempts:number;
};
export type Cut={
  title:string;shots:Shot[];sources:string;online_research:boolean;evidence:Record<string,string>[];
  vision_review:string[];review:string[];bible:string;mode:string;voice:string;aspect:string;fps:number;music:string;
  target_shots:number;target_seconds:number;image_model:string;video_model:string;checkpoints:string[];music_gain:number;
  cast:Character[];captions:string;voice_speed:number;pronunciations:Record<string,string>;audience:string;instructions:string;
  writer:string;cast_plan:string;animation:string;height:number;duck:boolean;auto_review:boolean;cloud_budget:number;style:string;
};
export type Project={id:string;revision:number;cut:Cut};
export type Summary={id:string;title:string;revision:number;modified:string;shots:number;seconds:number;narrated:number;illustrated:number;approved:number;cover:string};
export type Legacy={id:string;title:string;shot_count:number;unresolved_links:number};
export type Job={id:string;project:string;revision:number;action:string;target:string;result:string;progress:number;status:string;message:string;created:string;updated:string;payload:string};
export type Health={gpu:{name?:string;used?:number;total?:number};free_gib:number;llms:string[];wan2gp:boolean;comfyui:boolean;voice_environment:boolean;higgsfield_cli:boolean;writer_model?:string;writer_note?:string;vision_model?:string};
export type Assistant={id:string;name:string;installed:boolean;version:string;writer:boolean;uses:string[];setup:string;config:unknown;note:string;models?:string[];model?:string};
export type LibraryPerson={id:string;name:string;look:string;rig:string;sheet:string;source:string};
export type StudioSettings={ollama_model:string;vision_model:string;openrouter_model:string;gemini_model:string;groq_model:string;has_openrouter:boolean;has_gemini:boolean;has_groq:boolean};
export type ToolStill={project:string;key:string;url:string};
export type Preset={id:string;name:string;description:string;cut:Partial<Cut>};
export type Revision={revision:number;created:string;note:string};
export type Receipt={probe:{format:{duration?:string};streams:{codec_type:string;width?:number;height?:number}[]};source:Record<string,unknown>};

export const base="/api/studio";
export class ApiError extends Error{
  constructor(message:string,readonly status:number){super(message)}
}
export async function api<T>(url:string,method="GET",body?:unknown):Promise<T>{
  const form=body instanceof FormData;
  let r:Response;
  try{
    r=await fetch(base+url,{method,headers:form||!body?{}:{"Content-Type":"application/json"},
      body:form?body:body===undefined?undefined:JSON.stringify(body),cache:"no-store"});
  }catch{throw new ApiError("The studio engine is not answering.",0)}
  if(!r.ok){
    const err=await r.json().catch(()=>({}));
    const text=Array.isArray(err.detail)?err.detail.map((e:{msg:string;loc?:string[]})=>`${e.loc?.at(-1)??"Value"}: ${e.msg}`).join(" · "):err.detail;
    throw new ApiError(text||(r.status>=500?"The studio engine is not answering.":r.statusText),r.status);
  }
  return r.json();
}
/** Endpoints that an older engine may not have yet return the fallback instead of an error. */
export const optional=<T,>(url:string,fallback:T)=>api<T>(url).catch(e=>{
  if(e instanceof ApiError&&e.status===404)return fallback;
  throw e;
});
export const words=(e:unknown)=>e instanceof Error?e.message:String(e);

export const uid=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("");
export const clock=(sec:number)=>Math.floor(sec/60)+":"+String(Math.floor(sec%60)).padStart(2,"0");
export const video=(name:string)=>/\.(mov|mp4|webm)$/.test(name);
export const busy=(j?:Job)=>!!j&&["running","queued","pausing","cancelling"].includes(j.status);
export const clamp=(v:number,lo:number,hi:number)=>Math.min(hi,Math.max(lo,v));
export function layer(asset="",text="Title"):Layer{return {asset,text:asset?"":text,x:.5,y:.75,end_x:.5,end_y:.75,scale:.4,rotation:0,opacity:1,start:0,end:1}}
export const actor=(x=.3):Actor=>({rig:"scout",x,to_x:x,y:.9,size:1.6,facing:"right",action:"idle",mood:"neutral",outfit:"tunic",at:0});
export const prop=(kind="tree"):Prop=>({kind,x:.7,y:kind==="tree"||kind==="fire"||kind==="lion"?.75:.3,size:1,at:0,text:kind==="label"||kind==="bubble"?"Text":"",values:kind==="bars"?[3,5,8]:[]});
export const stage=():Stage=>({backdrop:"paper",background:"",actors:[actor()],props:[]});
export function shot(line="",extra:Partial<Shot>={}):Shot{
  return {id:uid(),line,prompt:"",chapter:"",duration:Math.max(2,Math.round(line.split(/\s+/).length/2.5)),approved:false,
    audio_offset:0,audio_trimmed:false,layers:[],effect:"",effect_gain:.5,caption:"",clip:false,reference:"",end_zoom:1,visual:"",audio:"",
    offset:0,gain:1,zoom:1,x:.5,y:.5,motion:"still",seed:Math.floor(Math.random()*1e8),provider:"local",cast:[],stage:null,pause:0,
    transition:"cut",end_x:.5,end_y:.5,takes:[],concerns:[],checked:"",attempts:0,...extra};
}
/** The exact text of a cloud request. The backend compares it character by character. */
export const cloudText=(cut:Cut,s:Shot)=>[cut.style,cut.bible,s.prompt||s.line].filter(Boolean).join("\n");
/** Swap the picture and keep the old one as an earlier take. */
export const newVisual=(s:Shot,key:string):Partial<Shot>=>({visual:key,offset:0,concerns:[],checked:"",
  takes:[s.visual,...s.takes].filter((t,i,all)=>t&&t!==key&&all.indexOf(t)===i).slice(0,12)});

export type Choice=[value:string,label:string];
export const PROVIDERS:Choice[]=[["local","Drawn by AI"],["stage","Animated by code"],["comfyui","ComfyUI"],["higgsfield","Higgsfield (paid, asks first)"]];
export const MOTIONS:Choice[]=[["still","Hold still"],["push","Slow push in"],["pull","Slow pull out"],["pan","Pan across"],["fade","Fade in and out"],["keyframes","From one framing to another"]];
export const MODES:Choice[]=[["automatic","Automatic, start to finish"],["guided","Pause at checkpoints"],["manual","I run each step"]];
export const ACTIONS:Record<string,string>={research:"Find sources",verify:"Check claims",script:"Write script",plan:"Plan pictures",cast:"Design characters",
  narrate:"Record voice",images:"Draw pictures",edit:"Change picture",fix:"Fix flagged pictures",vision:"Check pictures",video:"Make AI clips",
  preview:"Preview film",export:"Export film",produce:"Full production",cloud_images:"Higgsfield picture",cloud_video:"Higgsfield clip"};
export const STATUS:Record<string,string>={queued:"Waiting to start",running:"Working",pausing:"Pausing after this step",paused:"Paused",cancelling:"Stopping",
  cancelled:"Stopped",completed:"Done",review:"Ready for your review",failed:"Did not finish",interrupted:"Interrupted"};
export const CHECKPOINTS:Choice[]=[["research","Sources"],["script","Script"],["cast","Characters"],["narrate","Voice"],["images","Pictures"],["video","AI clips"],["preview","Preview film"]];
export const VOICES:Choice[]=["am_michael","am_onyx","bf_emma","bm_daniel","bm_fable","bm_george","bm_lewis"].map(v=>[v,
  v[3].toUpperCase()+v.slice(4)+" · "+(v[0]==="a"?"American":"British")+(v[1]==="m"?" man":" woman")]);
export const ASPECTS:Choice[]=[["16:9","Wide 16:9 (YouTube)"],["9:16","Tall 9:16 (Shorts)"]];
export function ago(stamp:string){
  const t=Date.parse(stamp.includes("T")?stamp:stamp.replace(" ","T")+"Z");
  const m=Math.round((Date.now()-t)/60000);
  if(Number.isNaN(t))return stamp;
  if(m<1)return "just now";
  if(m<60)return m+" min ago";
  if(m<1440)return Math.round(m/60)+" h ago";
  return new Date(t).toLocaleDateString(undefined,{day:"numeric",month:"short",year:"numeric"});
}
