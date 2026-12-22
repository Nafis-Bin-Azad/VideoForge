export type Layer={asset:string;text:string;x:number;y:number;end_x:number;end_y:number;scale:number;rotation:number;opacity:number;start:number;end:number;
  mark:string;enter:string;leave:string;end_scale:number|null};
export type Pose={asset:string;view:string;expression:string;pose:string;model:string;seed:number};
export type Character={id:string;name:string;look:string;rig:string;sheet:string;hair:string;face:string;clothing:string;body:string;palette:string[];views:Pose[]};
export type Thing={id:string;kind:string;name:string;look:string;sheet:string};
export type StyleBible={line:string;palette:string[];lighting:string;avoid:string;refs:string[]};
export type Claim={text:string;sources:number[];status:string;note:string};
export type Dossier={summary:string;angles:string[];angle:string;claims:Claim[]};
export type Thumbnail={asset:string;picture:string;text:string;prompt:string};
export type Publish={titles:string[];title:string;description:string;tags:string[];thumbnails:Thumbnail[];thumbnail:string};
export type Effect={asset:string;at:number;gain:number;name:string};
export type Actor={rig:string;x:number;to_x:number;y:number;size:number;facing:string;action:string;mood:string;outfit:string;at:number};
export type Prop={kind:string;x:number;y:number;size:number;at:number;text:string;values:number[]};
export type Stage={backdrop:string;background:string;actors:Actor[];props:Prop[]};
export type Shot={
  id:string;line:string;prompt:string;chapter:string;duration:number;approved:boolean;
  audio_offset:number;audio_trimmed:boolean;layers:Layer[];effect:string;effect_gain:number;caption:string;clip:boolean;
  reference:string;end_zoom:number;visual:string;audio:string;offset:number;gain:number;zoom:number;x:number;y:number;
  motion:string;seed:number;provider:string;cast:string[];stage:Stage|null;pause:number;transition:string;
  end_x:number;end_y:number;takes:string[];concerns:string[];checked:string;attempts:number;
  references:string[];elements:string[];image_model:string;video_model:string;video_prompt:string;negative:string;important:boolean;lock_seed:boolean;
  sounds:Effect[];sound_note:string;delivery:string;clean_audio:boolean;
};
export type Cut={
  title:string;shots:Shot[];sources:string;online_research:boolean;evidence:Record<string,string>[];
  vision_review:string[];review:string[];bible:string;mode:string;voice:string;aspect:string;fps:number;music:string;
  target_shots:number;target_seconds:number;image_model:string;video_model:string;checkpoints:string[];music_gain:number;
  cast:Character[];captions:string;voice_speed:number;pronunciations:Record<string,string>;audience:string;instructions:string;
  writer:string;cast_plan:string;animation:string;height:number;duck:boolean;auto_review:boolean;cloud_budget:number;style:string;
  performance:string;image_size:string;upscale:boolean;encoder:string;voice_engine:string;delivery:string;subscribe:string;
  elements:Thing[];style_bible:StyleBible;dossier:Dossier;publish:Publish;
};
export type Project={id:string;revision:number;cut:Cut};
export type Summary={id:string;title:string;revision:number;modified:string;shots:number;seconds:number;narrated:number;illustrated:number;approved:number;cover:string};
export type Legacy={id:string;title:string;shot_count:number;unresolved_links:number};
export type Job={id:string;project:string;revision:number;action:string;target:string;result:string;progress:number;status:string;message:string;created:string;updated:string;payload:string;project_title?:string};
export type Health={gpu:{name?:string;used?:number;total?:number};free_gib:number;llms:string[];wan2gp:boolean;comfyui:boolean;voice_environment:boolean;higgsfield_cli:boolean;writer_model?:string;writer_note?:string;vision_model?:string};
export type Assistant={id:string;name:string;installed:boolean;version:string;writer:boolean;uses:string[];setup:string;config:unknown;note:string;models?:string[];model?:string;vision?:string;vision_models?:string[]};
export type LibraryPerson=Omit<Character,"rig"|"views">&{kind:string;rig:string;source:string;views:Pose[]};
export type StudioSettings={ollama_model:string;vision_model:string;openrouter_model:string;gemini_model:string;groq_model:string;has_openrouter:boolean;has_gemini:boolean;has_groq:boolean;auto_resume?:boolean};
export type Measured={runs:number;median_seconds:number;best_seconds:number;first_seconds:number|null;peak_gpu_mib:number|null;peak_ram_mib:number|null;at:string};
export type Model={id:string;name:string;version:string;kind:string;engine:string;quantization:string;variants:string[];license:{name:string;commercial:string;url:string};
  gate:boolean;accepted:boolean;installed:boolean;ready:boolean;reason:string;missing_bytes:number;total_bytes:number;vram_gib:number;fits:boolean;capabilities:string[];
  sizes:string[];steps:number;max_refs:number;max_seconds:number;negative:boolean;best_for:string;location:string;measured:Measured|null};
export type Card={name?:string;used?:number;total?:number;temperature?:number|null};
export type Catalog={gpu:Card;free_disk_gib:number;presets:Record<string,{name:string;note:string;animation?:string;review?:boolean}>;models:Model[]};
export type Hardware={gpu:Card;ram:{used:number;total:number};disk_free_gib:number;job:Job|null};
export type Ref={project:string;asset:string};
export type Generation=Ref&{id:string;url:string;kind:string;model:string;prompt:string;seed:number|null;seconds:number|null;width:number;height:number;created:string;favorite:boolean;reason:string;parent:string};
export type BuiltIn={name:string;label:string;seconds:number;url?:string};
export type PictureSpec={prompt:string;model:string;negative?:string;style?:string;aspect:string;size:string;seed:number|null;steps:number|null;references?:Ref[];character_ids?:string[];edit?:boolean;name?:string};
export type ClipSpec={prompt:string;model:string;start:Ref|null;end:Ref|null;seconds:number;seed:number|null;aspect:string};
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
/** Approving a review starts a new job and leaves the old one as it was, so only the newest job of a film still waits. */
export const waiting=(j:Job,i:number,all:Job[])=>j.status==="paused"||j.status==="review"&&all.findIndex(x=>x.project===j.project)===i;
export const clamp=(v:number,lo:number,hi:number)=>Math.min(hi,Math.max(lo,v));
export function layer(asset="",text="Title"):Layer{return {asset,text:asset?"":text,x:.5,y:.75,end_x:.5,end_y:.75,scale:.4,rotation:0,opacity:1,start:0,end:1,mark:"",enter:"none",leave:"none",end_scale:null}}
export const mark=(kind="circle"):Layer=>({...layer(),text:"",mark:kind,y:.5,end_y:.5,scale:.25,enter:"fade"});
export const person=(name:string,extra:Partial<Character>={}):Character=>({id:uid(),name,look:"",rig:"",sheet:"",hair:"",face:"",clothing:"",body:"",palette:[],views:[],...extra});
export const thing=(kind:string,name:string):Thing=>({id:uid(),kind,name,look:"",sheet:""});
export const actor=(x=.3):Actor=>({rig:"scout",x,to_x:x,y:.9,size:1.6,facing:"right",action:"idle",mood:"neutral",outfit:"tunic",at:0});
export const prop=(kind="tree"):Prop=>({kind,x:.7,y:kind==="tree"||kind==="fire"||kind==="lion"?.75:.3,size:1,at:0,text:({label:"Text",bubble:"Text",timeline:"First, Then, Now",route:"Start, Goal",versus:"This, That"} as Record<string,string>)[kind]||"",values:({bars:[3,5,8],linechart:[3,5,8],counter:[100]} as Record<string,number[]>)[kind]||[]});
export const stage=():Stage=>({backdrop:"paper",background:"",actors:[actor()],props:[]});
export function shot(line="",extra:Partial<Shot>={}):Shot{
  return {id:uid(),line,prompt:"",chapter:"",duration:Math.max(2,Math.round(line.split(/\s+/).length/2.5)),approved:false,
    audio_offset:0,audio_trimmed:false,layers:[],effect:"",effect_gain:.5,caption:"",clip:false,reference:"",end_zoom:1,visual:"",audio:"",
    offset:0,gain:1,zoom:1,x:.5,y:.5,motion:"still",seed:Math.floor(Math.random()*1e8),provider:"local",cast:[],stage:null,pause:0,
    transition:"cut",end_x:.5,end_y:.5,takes:[],concerns:[],checked:"",attempts:0,
    references:[],elements:[],image_model:"",video_model:"",video_prompt:"",negative:"",important:false,lock_seed:false,sounds:[],sound_note:"",delivery:"",clean_audio:false,...extra};
}
/** The exact text of a cloud request. The backend compares it character by character. */
export const cloudText=(cut:Cut,s:Shot)=>[cut.style,cut.bible,s.prompt||s.line].filter(Boolean).join("\n");
/** Swap the picture and keep the old one as an earlier take. */
export const newVisual=(s:Shot,key:string):Partial<Shot>=>({visual:key,offset:0,concerns:[],checked:"",
  takes:[s.visual,...s.takes].filter((t,i,all)=>t&&t!==key&&all.indexOf(t)===i).slice(0,12)});

export type Choice=[value:string,label:string];
export const PROVIDERS:Choice[]=[["local","Drawn by AI"],["stage","Animated by code"],["comfyui","ComfyUI"],["higgsfield","Higgsfield (paid, asks first)"]];
export const MOTIONS:Choice[]=[["still","Hold still"],["push","Slow push in"],["pull","Slow pull out"],["pan","Pan across"],["parallax","Depth: near and far move apart"],["fade","Fade in and out"],["keyframes","From one framing to another"]];
export const TRANSITIONS:Choice[]=[["cut","Straight cut"],["crossfade","Crossfade"],["black","Through black"],["white","Through white"],["wipe","Wipe"],["slide","Slide"]];
export const KINDS:Choice[]=[["place","Place"],["prop","Prop"],["map","Map"],["object","Object"]];
export const MODES:Choice[]=[["automatic","Automatic, start to finish"],["guided","Pause at checkpoints"],["manual","I run each step"]];
export const ACTIONS:Record<string,string>={research:"Find sources",verify:"Check claims",script:"Write script",plan:"Plan pictures",cast:"Design characters",
  narrate:"Record voice",images:"Draw pictures",edit:"Change picture",fix:"Fix flagged pictures",vision:"Check pictures",video:"Make AI clips",
  views:"Make character views",elements:"Draw places and objects",music:"Make music",sounds:"Place sound effects",upscale:"Sharpen pictures",publish:"Write YouTube texts",thumbnails:"Make thumbnails",
  picture:"Pictures",clip:"Clips",benchmark:"Measure speed",install:"Install a model",preview:"Preview film",export:"Export film",produce:"Full production",cloud_images:"Higgsfield picture",cloud_video:"Higgsfield clip"};
export const STATUS:Record<string,string>={queued:"Waiting to start",running:"Working",pausing:"Pausing after this step",paused:"Paused",cancelling:"Stopping",
  cancelled:"Stopped",completed:"Done",review:"Ready for your review",failed:"Did not finish",interrupted:"Interrupted"};
export const CHECKPOINTS:Choice[]=[["research","Sources"],["script","Script"],["cast","Characters"],["narrate","Voice"],["images","Pictures"],["video","AI clips"],["preview","Preview film"]];
export const VOICES:Choice[]=["am_michael","am_onyx","bf_emma","bm_daniel","bm_fable","bm_george","bm_lewis"].map(v=>[v,
  v[3].toUpperCase()+v.slice(4)+" · "+(v[0]==="a"?"American":"British")+(v[1]==="m"?" man":" woman")]);
/** Qwen3 speaks with its own voices and Kokoro does not know them, so every engine offers only what it has. */
export const QWEN_VOICES:Choice[]=[["am_aiden","Aiden · American man"],["am_ryan","Ryan · American man"]];
export const voicesOf=(engine="kokoro")=>engine==="qwen3"?QWEN_VOICES:VOICES;
export const voiceFor=(engine:string|undefined,...wanted:(string|undefined)[])=>wanted.find(w=>voicesOf(engine).some(([v])=>v===w))||voicesOf(engine)[0][0];
export const ASPECTS:Choice[]=[["16:9","Wide 16:9 (YouTube)"],["9:16","Tall 9:16 (Shorts)"]];
export const gb=(bytes:number)=>bytes>=1e9?(bytes/1e9).toFixed(1)+" GB":Math.max(1,Math.round(bytes/1e6))+" MB";
export const secs=(n:number)=>n<10?n.toFixed(1)+" s":n<90?Math.round(n)+" s":n<5400?Math.round(n/60)+" min":(n/3600).toFixed(1)+" h";
export const assetUrl=(r:Ref)=>`${base}/projects/${r.project}/media/${r.asset}`;
export const reading=(text:string)=>text.split(/\s+/).filter(Boolean).length;
export function ago(stamp:string){
  const t=Date.parse(stamp.includes("T")?stamp:stamp.replace(" ","T")+"Z");
  const m=Math.round((Date.now()-t)/60000);
  if(Number.isNaN(t))return stamp;
  if(m<1)return "just now";
  if(m<60)return m+" min ago";
  if(m<1440)return Math.round(m/60)+" h ago";
  return new Date(t).toLocaleDateString(undefined,{day:"numeric",month:"short",year:"numeric"});
}
