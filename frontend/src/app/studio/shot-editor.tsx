"use client";
import {useEffect,useRef,useState} from "react";
import {Check,ChevronDown,Lock,Play,Plus,Scissors,Star,Trash2,X} from "lucide-react";
import {api,BuiltIn,Choice,Cut,Effect,Health,KINDS,Layer,layer,mark,MOTIONS,newVisual,optional,PROVIDERS,Receipt,Shot,stage,TRANSITIONS,video} from "./studio";
import {Studio,useLoad} from "./store";
import {CLIPS,FileButton,Num,PICTURES,Select,Slide,SOUNDS,Tick} from "./ui";
import StageEditor from "./stage-editor";
import {AssetPicker,Source,useCatalog} from "./results";
import {ModelSelect} from "./pictures";

const FIELDS:Record<string,string>={line:"Narration",prompt:"Picture",caption:"Caption",duration:"Length",motion:"Camera",zoom:"Zoom",end_zoom:"End zoom",gain:"Voice volume",seed:"Variation",clip:"AI clip",audio:"Recording",video_prompt:"Clip movement",negative:"Leave out",delivery:"Delivery",sound_note:"Sound wish"};

const ENGINES:Record<string,string>={import:"Your own file",stage:"Animated by code",Wan2GP:"Local AI (Wan2GP)","Kokoro-82M":"Local voice (Kokoro)"};

/** How a stored asset was made, in words. */
function Made({studio,name}:{studio:Studio;name:string}){
  const {value,error}=useLoad(()=>api<Receipt>(`${studio.path}/receipts/${name}`),[name]);
  if(error)return <p>{error}</p>;
  if(!value)return <p>Loading…</p>;
  const s=value.source as Record<string,unknown>&{settings?:Record<string,unknown>};
  const size=value.probe.streams.find(x=>x.width);
  const rows:[string,unknown][]=[["Made with",ENGINES[String(s.provider)]||s.provider],["Model",s.model],["Voice",s.voice],["Size",size&&`${size.width} × ${size.height}`],
    ["Time taken",typeof s.seconds==="number"?s.seconds.toFixed(1)+" s":undefined],["Variation number",s.seed??s.settings?.seed],["Cost",s.cost_credits===0?"Free":s.cost_credits??s.quoted_credits],["Instructions sent",s.prompt??s.settings?.prompt]];
  return <dl>{rows.filter(([,v])=>v!==undefined&&v!==null&&v!=="").map(([k,v])=><div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>)}</dl>;
}
function Section({title,note,open,children}:{title:string;note?:string;open?:boolean;children:React.ReactNode}){
  const [shown,show]=useState(!!open);
  return <details open={shown} onToggle={e=>show(e.currentTarget.open)}><summary><ChevronDown size={13}/>{title}{note&&<small>{note}</small>}</summary>{shown&&children}</details>;
}

export default function ShotEditor({cut,s,index,studio,media,working,health,split,remove,cloud}:{cut:Cut;s:Shot;index:number;studio:Studio;media:(k:string)=>string;working:boolean;health?:Health;split:()=>void;remove:()=>void;cloud:(action:"images"|"video")=>void}){
  const [ask,setAsk]=useState("");
  const [idea,setIdea]=useState<{id:string;p:Partial<Shot>}>();
  const [thinking,think]=useState(false),[picking,pick]=useState<"reference"|"visual">();
  const catalog=useCatalog(),models=catalog.value?.models;
  useEffect(()=>setAsk(""),[s.id]);
  const change=(p:Partial<Shot>)=>studio.change(s.id,p);
  const run=(action:string,extra={})=>studio.attempt(studio.run(action,{targets:[s.id],...extra}));
  const make=(action:"images"|"video")=>s.provider==="higgsfield"?cloud(action):run(action);
  const safe=(work:Promise<unknown>)=>work.catch(e=>studio.tell(String(e instanceof Error?e.message:e)));
  const providers=PROVIDERS.filter(([id])=>id===s.provider||(id!=="comfyui"||health?.comfyui)&&(id!=="higgsfield"||health?.higgsfield_cli));
  const moving=video(s.visual),drawn=s.provider==="local"||s.provider==="higgsfield"||s.provider==="comfyui";
  // The model that will draw this shot, when it is certain. Automatic decides at drawing time.
  const wanted=s.image_model||cut.image_model,painter=models?.find(m=>m.id===wanted),negative=painter?painter.negative:!!models?.some(m=>m.kind==="image"&&m.ready&&m.negative);
  const chosen=async(from:Source)=>{
    if(picking==="visual"){
      if(from.project===studio.snapshot().project.id)change(newVisual(s,from.asset));
      else await studio.request("/attach",{project:from.project,asset:from.asset,shot:s.id});
    }else{const id=s.id,key=await studio.bring(from),now=studio.snapshot().cut.shots.find(x=>x.id===id);if(now)studio.change(id,{references:[...now.references.filter(x=>x!==key),key].slice(0,6)})}
  };
  const layers=(i:number,p:Partial<Layer>)=>change({layers:s.layers.map((l,j)=>j===i?{...l,...p}:l)});
  const locked=s.approved;
  const part=cut.shots.slice(Math.max(0,index-1),index+2),ready=part.every(x=>x.visual&&x.audio);
  const suggest=async()=>{
    think(true);
    // The answer can take minutes, and another shot may be open by then.
    try{await studio.flush();const p=await api<Partial<Shot>>(studio.path+"/suggest","POST",{shot_id:s.id,revision:studio.snapshot().project.revision,instruction:ask});setIdea({id:s.id,p})}
    finally{think(false)}
  };
  return <div className="shotedit">
    <div className="bar"><h2>Shot {index+1}</h2><span>{s.duration.toFixed(1)}s</span><button className="ghost star" aria-pressed={s.important} disabled={locked} aria-label="Important shot" title="Important: drawn with the best model that is ready" onClick={()=>change({important:!s.important})}><Star size={14} fill={s.important?"currentColor":"none"}/></button><div className="spacer"/>
      <button className={locked?"":"primary"} title="Approve (A)" onClick={()=>change({approved:!locked})}>{locked?<Lock size={13}/>:<Check size={13}/>}{locked?"Unlock to edit":"Approve"}</button>
      <button disabled={working||!ready} title={ready?"A quick, small version of this shot and the ones beside it":"This shot and the ones beside it need a picture and voice first"} onClick={()=>run("preview",{targets:part.map(x=>x.id)})}>Preview this part</button></div>
    {locked&&<p className="note">Approved. Nothing will change this shot until you unlock it.</p>}
    {s.concerns.length>0&&<div className="concerns"><b>Picture check found</b><ul>{s.concerns.map((c,i)=><li key={i}>{c}</li>)}</ul>
      {!locked&&<div className="bar"><button disabled={working||s.attempts>1||moving||!["local","stage"].includes(s.provider)} onClick={()=>run("fix")}>Fix it</button><button className="ghost" onClick={()=>change({concerns:[]})}>It is fine</button>{s.attempts>1&&<span>Already fixed twice. Try describing the change below.</span>}</div>}</div>}
    <fieldset disabled={locked}>
      <label>Narration<textarea rows={3} maxLength={4000} value={s.line} onChange={e=>change({line:e.target.value})}/></label>
      <div className="bar"><button disabled={working||!s.line.trim()} onClick={()=>run("narrate")}>{s.audio?"Record again":"Record voice"}</button><FileButton label="Use my recording" accept={SOUNDS} onFile={f=>safe(studio.attach(s.id,f,"audio",(now,audio,seconds)=>({audio,duration:Math.max(.1,+(seconds+now.pause).toFixed(3)),audio_offset:0,audio_trimmed:false})))}/>
        {!s.audio&&<span>No recording for these words yet</span>}</div>
      {s.audio&&<audio controls preload="metadata" src={media(s.audio)+"#t="+s.audio_offset}/>}
      <Select label="How the picture is made" value={s.provider} items={providers} onChange={provider=>change({provider,...(provider==="stage"&&!s.stage?{stage:stage()}:{})})}/>
      {s.provider==="stage"?<StageEditor key={s.id} value={s.stage||stage()} change={v=>change({stage:v})} media={media}
        background={f=>safe(studio.attach(s.id,f,"visual",(now,background)=>({stage:{...(now.stage||stage()),background,backdrop:"asset"}})))}/>:
        <label>What the picture shows<textarea rows={3} maxLength={4000} value={s.prompt} placeholder="Leave empty to draw straight from the narration." onChange={e=>change({prompt:e.target.value})}/></label>}
      {cut.cast.length>0&&s.provider!=="stage"&&<div className="chips" role="group" aria-label="Who is in this shot"><span>In this shot</span>{cut.cast.map(c=>{const on=s.cast.includes(c.id);
        return <button type="button" key={c.id} aria-pressed={on} disabled={!on&&s.cast.length>=4} onClick={()=>change({cast:on?s.cast.filter(x=>x!==c.id):[...s.cast,c.id]})}>{c.sheet&&<img src={media(c.sheet)} alt=""/>}{c.name}</button>})}</div>}
      {cut.elements.length>0&&s.provider!=="stage"&&<div className="chips" role="group" aria-label="Places and objects in this shot"><span>With</span>{cut.elements.map(e=>{const on=s.elements.includes(e.id);
        return <button type="button" key={e.id} aria-pressed={on} title={KINDS.find(k=>k[0]===e.kind)?.[1]} disabled={!on&&s.elements.length>=4} onClick={()=>change({elements:on?s.elements.filter(x=>x!==e.id):[...s.elements,e.id]})}>{e.sheet&&<img src={media(e.sheet)} alt=""/>}{e.name}</button>})}</div>}
      <div className="bar"><button className="primary" disabled={working} onClick={()=>make("images")}>{s.provider==="stage"?s.visual?"Animate again":"Animate":s.visual?"Draw again":"Draw picture"}</button>
        {s.provider!=="stage"&&<button disabled={working||moving||!s.visual&&s.provider==="local"} title="Turns the picture into a moving clip. Takes a few minutes." onClick={()=>make("video")}>Turn into AI clip</button>}
        <FileButton label="Use my file" accept={CLIPS} onFile={f=>safe(studio.picture(s.id,f))}/><button type="button" onClick={()=>pick("visual")}>From the library</button></div>
      {working&&<p className="hint">Another job is running. You can keep editing, and start this when it ends.</p>}
      {s.visual&&!moving&&<form className="ask" onSubmit={e=>{e.preventDefault();if(ask.trim())run("edit",{instruction:ask.trim()})}}><label>Change this picture<input data-local maxLength={1000} value={ask} placeholder="Make him look worried. Add a red umbrella." onChange={e=>setAsk(e.target.value)}/></label><button disabled={working||!ask.trim()}>Change</button></form>}
      {s.takes.length>0&&<div className="takes"><span>Earlier versions</span><div>{s.takes.map((t,i)=><button type="button" key={t} aria-label={`Use earlier version ${i+1}`} title="Use this version" onClick={()=>change(newVisual(s,t))}>{video(t)?<video muted preload="metadata" src={media(t)+"#t=0.1"}/>:<img loading="lazy" src={media(t)} alt=""/>}</button>)}</div></div>}

      {drawn&&<Section key={"p"+s.id} title="Model and references" note={[s.image_model&&"own model",s.references.length&&`${s.references.length} reference${s.references.length>1?"s":""}`].filter(Boolean).join(", ")||undefined}>
        {s.provider==="local"&&<ModelSelect label="Picture model for this shot" value={s.image_model} models={models?.filter(m=>m.kind==="image")} none={["","As set for the film"]} onChange={image_model=>change({image_model})}/>}
        <div className="field"><span>Extra references</span><div className="refs">{s.references.map((k,i)=><span className="ref" key={k}><img src={media(k)} alt={`Reference ${i+1}`}/><button type="button" aria-label={`Remove reference ${i+1}`} onClick={()=>change({references:s.references.filter(x=>x!==k)})}><X size={11}/></button></span>)}
          <button type="button" className="add" aria-label="Add a reference" disabled={s.references.length>=6} onClick={()=>pick("reference")}><Plus size={16}/></button></div><small>Characters, places and objects chosen above are always sent along.</small></div>
        {s.provider==="local"&&<div className="field"><span>Guide picture</span><div className="bar"><FileButton label={s.reference?"Replace":"Add guide picture"} accept={PICTURES} onFile={f=>safe(studio.attach(s.id,f,"visual",(_,reference)=>({reference})))}/>{s.reference&&<><img className="mini" src={media(s.reference)} alt="Guide"/><button type="button" onClick={()=>change({reference:""})}>Remove</button></>}</div><small>The drawing follows its composition.</small></div>}
        {(negative||s.negative)&&<label>Leave out of the picture<input maxLength={1000} value={s.negative} placeholder="text, watermark" onChange={e=>change({negative:e.target.value})}/>{!painter&&<small>Automatic then picks a model that supports this. It is slower.</small>}</label>}
        <div className="pair"><Num label="Variation number" value={s.seed} min={0} max={4294967295} onChange={seed=>change({seed})}/><Tick label="Keep this number" value={s.lock_seed} onChange={lock_seed=>change({lock_seed})} hint="Drawing again then repeats the same drawing."/></div></Section>}
      {s.provider==="local"&&<Section key={"c"+s.id} title="AI clip" note={s.clip?"on":s.video_prompt?"written":undefined}>
        <Tick label="Make this an AI clip during full production" value={s.clip} onChange={clip=>change({clip})}/>
        <label>What moves<textarea rows={2} maxLength={2000} value={s.video_prompt} placeholder="She lifts the lamp. The camera stays still." onChange={e=>change({video_prompt:e.target.value})}/><small>Leave empty to let the studio describe the movement.</small></label>
        <ModelSelect label="Clip model for this shot" value={s.video_model} models={models?.filter(m=>m.kind==="video")} none={["","As set for the film"]} onChange={video_model=>change({video_model})}/></Section>}

      <h3>Timing and camera</h3>
      <div className="trio"><Num label="Length (seconds)" value={s.duration} min={.1} max={1200} step={.1} onChange={duration=>change({duration})}/>
        <Num label="Pause after (seconds)" value={s.pause} min={0} max={5} step={.1} onChange={pause=>change({pause,duration:Math.max(.1,+(s.duration+pause-s.pause).toFixed(3))})}/>
        <Select label="From the shot before" value={s.transition} items={TRANSITIONS} onChange={transition=>change({transition})}/></div>
      <Select label="Camera" value={s.motion} items={MOTIONS} onChange={motion=>change({motion,...(motion==="keyframes"&&s.end_zoom===1&&s.zoom===1?{end_zoom:1.3}:{})})}/>
      <Section key={"f"+s.id+(s.motion==="keyframes")} title={s.motion==="keyframes"?"Start and end framing":"Framing"} open={s.motion==="keyframes"||s.zoom!==1}>
        <div className="pair"><Slide label={s.motion==="keyframes"?"Start zoom":"Zoom"} value={s.zoom} min={1} max={3} show={v=>v.toFixed(2)+"x"} onChange={zoom=>change({zoom})}/><Slide label="Left to right" value={s.x} min={0} max={1} onChange={x=>change({x})}/><Slide label="Top to bottom" value={s.y} min={0} max={1} onChange={y=>change({y})}/></div>
        {s.motion==="keyframes"&&<div className="pair"><Slide label="End zoom" value={s.end_zoom} min={1} max={3} show={v=>v.toFixed(2)+"x"} onChange={end_zoom=>change({end_zoom})}/><Slide label="End left to right" value={s.end_x} min={0} max={1} onChange={end_x=>change({end_x})}/><Slide label="End top to bottom" value={s.end_y} min={0} max={1} onChange={end_y=>change({end_y})}/></div>}
        {moving&&<Num label="Start the clip at (seconds)" value={s.offset} min={0} max={1200} step={.1} onChange={offset=>change({offset})}/>}</Section>
      <Section key={"l"+s.id} title="Titles, marks and pictures on top" note={s.layers.length?String(s.layers.length):undefined} open={s.layers.length>0}>
        <p>Drag them on the player to place them.</p>
        <div className="bar"><button type="button" disabled={s.layers.length>=12} onClick={()=>change({layers:[...s.layers,layer()]})}>Add title</button><select aria-label="Add a mark" value="" disabled={s.layers.length>=12} onChange={e=>change({layers:[...s.layers,mark(e.target.value)]})}><option value="">Add a mark…</option>{MARKS.map(([v,n])=><option key={v} value={v}>{n}</option>)}</select><FileButton label="Add picture" disabled={s.layers.length>=12} accept={PICTURES} onFile={f=>safe(studio.attach(s.id,f,"visual",(now,key)=>({layers:[...now.layers,layer(key)]})))}/></div>
        {s.layers.map((l,i)=><LayerItem key={i} l={l} i={i} media={media} change={p=>layers(i,p)} remove={()=>change({layers:s.layers.filter((_,j)=>j!==i)})}/>)}</Section>
      <Section key={"s"+s.id} title="Sound effects" note={s.sounds.length+(s.effect?1:0)?String(s.sounds.length+(s.effect?1:0)):undefined} open={s.sounds.length>0||!!s.effect}>
        <Sounds s={s} studio={studio} media={media} change={change} safe={safe}/></Section>
      <Section key={"v"+s.id} title="Voice and caption" note={s.caption||s.delivery||s.clean_audio||s.gain!==1?"changed":undefined}>
        <Slide label="Voice volume" value={s.gain} min={0} max={3} onChange={gain=>change({gain})}/>
        <label>Delivery of this line<input maxLength={200} value={s.delivery} disabled={cut.voice_engine!=="qwen3"} placeholder={cut.delivery||"Quiet, amazed"} onChange={e=>change({delivery:e.target.value})}/>{cut.voice_engine!=="qwen3"&&<small>Only the Qwen3 voice follows this. Choose it under Audio.</small>}</label>
        <Tick label="Clean the recording" value={s.clean_audio} onChange={clean_audio=>change({clean_audio})} hint="Lowers hiss and rumble. Meant for your own recordings."/>
        <label>Caption text, when it should differ from the narration<textarea rows={2} maxLength={300} value={s.caption} placeholder={s.line} onChange={e=>change({caption:e.target.value})}/></label></Section>
      <Section key={"m"+s.id} title="More">
        <label>Chapter<input maxLength={200} value={s.chapter} onChange={e=>change({chapter:e.target.value})}/></label>
        <label>Ask for other changes to this shot<textarea data-local rows={2} maxLength={1000} value={ask} placeholder="Shorter narration, slower camera." onChange={e=>setAsk(e.target.value)}/></label>
        <button type="button" disabled={thinking||working||!ask.trim()} onClick={()=>studio.attempt(suggest())}>{thinking?"Thinking…":"Suggest changes"}</button>
        {idea?.id===s.id&&<div className="item"><dl>{Object.entries(idea.p).filter(([k])=>k!=="audio").map(([k,v])=><div key={k}><dt>{FIELDS[k]||k}</dt><dd>{String(v)||"Cleared"}</dd></div>)}</dl><div className="bar"><button type="button" onClick={()=>{change(idea.p);setIdea(undefined)}}>Use these</button><button type="button" className="ghost" onClick={()=>setIdea(undefined)}>No thanks</button></div></div>}
        <div className="bar"><button type="button" disabled={working} onClick={split}><Scissors size={13}/>Split at the playhead</button><button type="button" className="danger" disabled={working} onClick={remove}><Trash2 size={13}/>Remove shot</button></div></Section>
    </fieldset>
    {picking&&<AssetPicker title={picking==="visual"?"Choose a picture for this shot":"Add a reference"} close={()=>pick(undefined)} tell={e=>studio.tell(e instanceof Error?e.message:String(e))} pick={from=>studio.attempt(chosen(from))}/>}
    {(s.visual||s.audio)&&<Section key={"h"+s.id} title="How it was made">{s.visual&&<><h3>Picture</h3><Made studio={studio} name={s.visual}/></>}{s.audio&&<><h3>Voice</h3><Made studio={studio} name={s.audio}/></>}</Section>}
  </div>;
}

const MARKS:Choice[]=[["circle","Circle"],["underline","Underline"],["spotlight","Spotlight"],["arrow","Arrow"]];
const COMING:Choice[]=[["none","At once"],["fade","Fade"],["pop","Pop"],["slide","Slide"]];
/** Effects of one shot, each with its own start and volume. */
function Sounds({s,studio,media,change,safe}:{s:Shot;studio:Studio;media:(k:string)=>string;change:(p:Partial<Shot>)=>void;safe:(w:Promise<unknown>)=>Promise<unknown>}){
  const list=useLoad(()=>optional<BuiltIn[]>("/sounds",[]),[]),player=useRef<HTMLAudioElement>(undefined);
  useEffect(()=>()=>player.current?.pause(),[]);
  const play=(url:string,gain:number)=>{player.current?.pause();const a=player.current=new Audio(url);a.volume=Math.min(1,gain);void a.play().catch(()=>studio.tell("This sound cannot be played here."))};
  const put=(i:number,p:Partial<Effect>)=>change({sounds:s.sounds.map((x,j)=>j===i?{...x,...p}:x)});
  // The engine files a built-in effect under its readable name.
  const known=(x:Effect)=>list.value?.find(b=>b.name===x.name||b.label===x.name);
  const full=s.sounds.length>=6,name=(x:Effect)=>known(x)?.label||x.name||"Your own sound",size=(x:Effect)=>known(x)?.seconds;
  return <><div className="bar"><select aria-label="Add a built-in effect" value="" disabled={full||!list.value?.length} onChange={e=>studio.attempt(studio.request("/sounds",{name:e.target.value,shot:s.id,at:0,gain:.5}))}><option value="">{list.value?.length===0?"No built-in effects":"Add an effect…"}</option>{list.value?.map(b=><option key={b.name} value={b.name}>{b.label} ({b.seconds.toFixed(1)} s)</option>)}</select>
      <FileButton label="Add my own" disabled={full} accept={SOUNDS} onFile={f=>safe(studio.attach(s.id,f,"audio",(now,asset)=>({sounds:[...now.sounds,{asset,at:0,gain:.5,name:""}].slice(0,6)})))}/></div>
    {s.sounds.map((x,i)=><fieldset className="item" key={i}><legend>{name(x)}</legend><button type="button" className="ghost remove" aria-label={`Remove effect ${i+1}`} onClick={()=>change({sounds:s.sounds.filter((_,j)=>j!==i)})}><X size={13}/></button>
      <div className="pair"><Slide label="Starts at" value={Math.min(x.at,s.duration)} min={0} max={Math.max(.1,+s.duration.toFixed(2))} step={.05} show={v=>v.toFixed(2)+" s"} onChange={at=>put(i,{at})}/><Slide label="Volume" value={x.gain} min={0} max={1.5} onChange={gain=>put(i,{gain})}/></div>
      <div className="bar"><button type="button" className="small" onClick={()=>play(media(x.asset),x.gain)}><Play size={12}/>Listen</button>{size(x)!==undefined&&x.at+size(x)!>s.duration+.05&&<span>Longer than what is left of the shot</span>}</div></fieldset>)}
    {s.effect&&<fieldset className="item"><legend>Your own sound, from the start</legend><button type="button" className="ghost remove" aria-label="Remove sound" onClick={()=>change({effect:""})}><X size={13}/></button><Slide label="Volume" value={s.effect_gain} min={0} max={3} onChange={effect_gain=>change({effect_gain})}/><div className="bar"><button type="button" className="small" onClick={()=>play(media(s.effect),s.effect_gain)}><Play size={12}/>Listen</button></div></fieldset>}
    <label>Wish for this shot<input maxLength={200} value={s.sound_note} placeholder="Wind and footsteps in snow" onChange={e=>change({sound_note:e.target.value})}/><small>Used when the studio places effects for you.</small></label></>;
}

function LayerItem({l,i,media,change,remove}:{l:Layer;i:number;media:(k:string)=>string;change:(p:Partial<Layer>)=>void;remove:()=>void}){
  const moves=l.x!==l.end_x||l.y!==l.end_y;
  return <fieldset className="item"><legend>{l.asset?"Picture":l.mark?MARKS.find(m=>m[0]===l.mark)?.[1]:"Title"} {i+1}</legend><button type="button" className="ghost remove" aria-label="Remove layer" onClick={remove}><X size={13}/></button>
    {l.asset?<img className="mini" src={media(l.asset)} alt=""/>:l.mark?<Select label="Kind of mark" value={l.mark} items={MARKS} onChange={kind=>change({mark:kind})}/>:<LayerText value={l.text} change={text=>change({text})}/>}
    <div className="pair"><Select label="Appears" value={l.enter||"none"} items={COMING} onChange={enter=>change({enter})}/><Select label="Leaves" value={l.leave||"none"} items={COMING} onChange={leave=>change({leave})}/></div>
    <div className="pair"><Slide label="Across" value={l.x} min={0} max={1} onChange={x=>change({x,...(moves?{}:{end_x:x})})}/><Slide label="Down" value={l.y} min={0} max={1} onChange={y=>change({y,...(moves?{}:{end_y:y})})}/>
      <Slide label="Moves across to" value={l.end_x} min={0} max={1} onChange={end_x=>change({end_x})}/><Slide label="Moves down to" value={l.end_y} min={0} max={1} onChange={end_y=>change({end_y})}/>
      <Slide label="Appears at" value={l.start} min={0} max={.95} onChange={start=>change({start,end:Math.max(l.end,+(start+.05).toFixed(2))})}/><Slide label="Leaves at" value={l.end} min={.05} max={1} onChange={end=>change({end,start:Math.min(l.start,+(end-.05).toFixed(2))})}/>
      <Slide label="Size" value={l.scale} min={.03} max={2} onChange={scale=>change({scale})}/><Slide label="Size at the end" value={l.end_scale??l.scale} min={.03} max={2} onChange={v=>change({end_scale:v===l.scale?null:v})}/><Slide label="Turn" value={l.rotation} min={-180} max={180} step={1} show={v=>v+"°"} onChange={rotation=>change({rotation})}/><Slide label="See-through" value={1-l.opacity} min={0} max={1} onChange={v=>change({opacity:+(1-v).toFixed(2)})}/></div></fieldset>;
}
/** A title cannot be empty on the server, so an empty box keeps the last text until something is typed. */
function LayerText({value,change}:{value:string;change:(v:string)=>void}){
  const [text,set]=useState<string>();
  return <label>Text<input maxLength={140} value={text??value} onChange={e=>{set(e.target.value);if(e.target.value.trim())change(e.target.value)}} onBlur={()=>set(undefined)}/></label>;
}
