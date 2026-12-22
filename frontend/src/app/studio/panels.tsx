"use client";
import {memo,useRef,useState} from "react";
import {Plus,X} from "lucide-react";
import {ACTIONS,ago,api,ApiError,ASPECTS,Assistant,base,CHECKPOINTS,clock,Cut,Health,MODES,Shot,optional,Revision,STATUS,VOICES} from "./studio";
import {Studio,useLoad,View} from "./store";
import {FileButton,Name,Num,Select,Slide,SOUNDS,Tick} from "./ui";
import {EngineStatus} from "./home";
import {splitScript,writerName,writers} from "./wizard";
import {shot} from "./studio";

type Props={cut:Cut;studio:Studio;working:boolean;media:(k:string)=>string};

const Line=memo(function Line({s,i,studio,pick}:{s:Shot;i:number;studio:Studio;pick:(id:string)=>void}){
  return <label className="scriptline"><span>{i+1}</span><textarea aria-label={`Narration of shot ${i+1}`} rows={Math.min(6,Math.ceil(s.line.length/52)||1)} maxLength={4000} disabled={s.approved} title={s.approved?"Approved. Unlock the shot to edit it.":undefined} value={s.line} onFocus={()=>pick(s.id)} onChange={e=>studio.change(s.id,{line:e.target.value})}/></label>;
});
/** The name is applied once, when it is finished. Half a name would split the chapter or join it to another. */
function Chapter({name,number,shots,studio}:{name:string;number:number;shots:Shot[];studio:Studio}){
  const [text,set]=useState<string>(),ids=useRef<string[]>([]);
  const locked=shots.some(s=>s.approved);
  return <input data-local aria-label={`Chapter ${number} name`} maxLength={200} value={text??name} placeholder="Chapter name" disabled={locked} title={locked?"Unlock the approved shots to rename this chapter.":undefined}
    onChange={e=>{if(text===undefined)ids.current=shots.map(s=>s.id);set(e.target.value)}} onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur();else if(e.key==="Escape")set(undefined)}}
    onBlur={()=>{set(undefined);if(text!==undefined&&text!==name)studio.patch({shots:Object.fromEntries(ids.current.map(id=>[id,{chapter:text}]))})}}/>;
}
export function Script({cut,studio,working,pick}:Props&{pick:(id:string)=>void}){
  const [paste,setPaste]=useState("");
  const list=useLoad(()=>optional<Assistant[]>("/assistants",[]),[]);
  const groups:{name:string;at:number;shots:Shot[]}[]=[];
  cut.shots.forEach((s,i)=>{const last=groups.at(-1);if(last&&last.name===s.chapter)last.shots.push(s);else groups.push({name:s.chapter,at:i,shots:[s]})});
  const run=(a:string)=>studio.attempt(studio.run(a));
  const spoken=cut.shots.reduce((n,s)=>n+s.line.split(/\s+/).filter(Boolean).length,0);
  return <div><h2>Script</h2>
    <Name label="Title" max={250} value={cut.title} onChange={title=>studio.edit({title})}/>
    <Select label="Who writes" value={cut.writer} items={writers(list.value).filter(w=>w.id==="ollama"||w.info?.installed||w.id===cut.writer).map(w=>[w.id,w.name])} onChange={writer=>studio.edit({writer})} hint={cut.writer==="ollama"?"Private. Nothing leaves this computer.":`Your topic, notes and script are sent to ${writerName(cut.writer)}.`}/>
    <div className="pair"><label>Made for<input maxLength={300} value={cut.audience} onChange={e=>studio.edit({audience:e.target.value})}/></label>
      <label>Wishes for the writer<input maxLength={4000} value={cut.instructions} placeholder="Light humour, no hype." onChange={e=>studio.edit({instructions:e.target.value})}/></label></div>
    <label>Facts, notes and sources<textarea rows={cut.sources?6:3} maxLength={100000} value={cut.sources} onChange={e=>studio.edit({sources:e.target.value})}/></label>
    <Tick label="Allow looking for sources online" value={cut.online_research} onChange={online_research=>studio.edit({online_research})} hint="Sends the topic to Crossref and Europe PMC."/>
    <div className="bar"><button disabled={working||!cut.online_research} onClick={()=>run("research")}>Find sources</button>{cut.shots.length>0&&<><button disabled={working||!cut.sources.trim()} onClick={()=>run("verify")}>Check claims</button><button disabled={working} onClick={()=>run("plan")} title="Writes what each picture shows, and picks camera moves">Plan pictures</button></>}</div>
    {cut.review.length>0&&<div className="concerns"><b>Claims to check</b><ul>{cut.review.map((x,i)=><li key={i}>{x}</li>)}</ul></div>}
    {cut.evidence.length>0&&<details><summary>Sources found · {cut.evidence.length}</summary>{cut.evidence.map((e,i)=><details className="item" key={e.doi||i}><summary>{e.title}</summary><p>{e.evidence}</p>{(e.doi||/^https?:/.test(e.url||""))&&<a href={e.doi?"https://doi.org/"+e.doi.replace(/^https?:\/\/doi\.org\//,""):e.url} target="_blank" rel="noreferrer">{e.doi||e.url}</a>}</details>)}</details>}
    {!cut.shots.length?<><div className="pair"><Num label="Length in minutes" value={+(cut.target_seconds/60).toFixed(2)} min={.25} max={20} step={.25} onChange={m=>studio.edit({target_seconds:Math.round(m*60)})}/><Num label="Number of pictures" value={cut.target_shots} min={1} max={500} onChange={target_shots=>studio.edit({target_shots})}/></div>
      <button className="primary" disabled={working} onClick={()=>run("script")}>Write the script</button>
      <label>Or paste your own<textarea data-local rows={6} value={paste} onChange={e=>setPaste(e.target.value)}/></label>
      <button disabled={working||!paste.trim()} onClick={()=>studio.attempt(splitScript(paste).then(lines=>{const fresh=lines.map(l=>shot(l));if(studio.restructure(c=>({...c,shots:[...c.shots,...fresh]})))setPaste("")}))}>Divide into shots</button></>:
      <><h3>{spoken} words · about {clock(spoken/2.5)} spoken</h3>
      {groups.map((g,k)=><section className="chapter" key={g.shots[0].id}><Chapter name={g.name} number={k+1} shots={g.shots} studio={studio}/>
        {g.shots.map((s,i)=><Line key={s.id} s={s} i={g.at+i} studio={studio} pick={pick}/>)}</section>)}</>}
  </div>;
}

export function Sound({cut,studio,working,media}:Props){
  const rows=Object.entries(cut.pronunciations);
  const [word,setWord]=useState(""),[say,setSay]=useState("");
  const open=cut.shots.filter(s=>s.audio&&!s.approved);
  const add=()=>{if(word.trim()&&say.trim()){studio.edit({pronunciations:{...cut.pronunciations,[word.trim()]:say.trim()}});setWord("");setSay("")}};
  return <div><h2>Voice</h2>
    <div className="pair"><Select label="Narrator" value={cut.voice} items={VOICES} onChange={voice=>studio.edit({voice})}/><Slide label="Speaking speed" value={cut.voice_speed} min={.6} max={1.6} step={.05} show={v=>v.toFixed(2)+"x"} onChange={voice_speed=>studio.edit({voice_speed})}/></div>
    <div className="bar"><button className="primary" disabled={working||!cut.shots.some(s=>!s.audio&&s.line.trim())} onClick={()=>studio.attempt(studio.run("narrate"))}>Record missing voice</button>
      <button disabled={working||!open.length} title="Use this after changing the narrator, speed or a pronunciation" onClick={()=>studio.attempt(studio.run("narrate",{targets:open.map(s=>s.id)}))}>Record all {open.length||""} again</button></div>
    <h3>How to say a word</h3><p>Write the word as it is in the script, then as it sounds. Captions keep the correct spelling.</p>
    <table><tbody>{rows.map(([k,v])=><tr key={k}><td>{k}</td><td><input aria-label={"How to say "+k} maxLength={100} value={v} onChange={e=>studio.patch({cut:{pronunciations:{...cut.pronunciations,[k]:e.target.value}}},"say"+k)}/></td><td><button className="ghost" aria-label={"Remove "+k} onClick={()=>studio.edit({pronunciations:Object.fromEntries(rows.filter(([x])=>x!==k))})}><X size={13}/></button></td></tr>)}
      <tr><td><input data-local aria-label="Word" placeholder="Homo" value={word} onChange={e=>setWord(e.target.value)}/></td><td><input data-local aria-label="Sounds like" placeholder="hoh-moh" value={say} onChange={e=>setSay(e.target.value)} onKeyDown={e=>{if(e.key==="Enter")add()}}/></td><td><button aria-label="Add pronunciation" disabled={!word.trim()||!say.trim()||rows.length>=100} onClick={add}><Plus size={13}/></button></td></tr></tbody></table>
    <h2>Music</h2><div className="bar"><FileButton label={cut.music?"Replace music":"Add music"} accept={SOUNDS} onFile={f=>studio.upload("audio",f).then(r=>studio.edit({music:r.key}),e=>studio.tell(String(e.message||e)))}/>{cut.music&&<button onClick={()=>studio.edit({music:""})}>Remove</button>}</div>
    {cut.music&&<><audio controls preload="none" src={media(cut.music)}/><Slide label="Music volume" value={cut.music_gain} min={0} max={1} onChange={music_gain=>studio.edit({music_gain})}/></>}
    <Tick label="Lower the music while someone speaks" value={cut.duck} onChange={duck=>studio.edit({duck})}/>
    <h2>Captions in the picture</h2><Select label="Style" value={cut.captions} items={[["off","None. A subtitle file is always included."],["line","One phrase at a time"],["words","Highlight each spoken word"]]} onChange={captions=>studio.edit({captions})}/></div>;
}

export function Look({cut,studio,health}:Props&{health?:Health}){
  return <div><h2>Look of the film</h2>
    <label>Drawing style<textarea rows={4} maxLength={2000} value={cut.style} onChange={e=>studio.edit({style:e.target.value})}/></label>
    <label>World and story notes<textarea rows={4} maxLength={16000} value={cut.bible} placeholder="Places, time period, things that must stay the same." onChange={e=>studio.edit({bible:e.target.value})}/></label>
    <div className="pair"><Select label="Shape" value={cut.aspect} items={ASPECTS} onChange={aspect=>studio.edit({aspect})} hint="Existing pictures are cropped to fit."/><Select label="Frames per second" value={cut.fps} items={[["24","24 (film)"],["30","30"]]} onChange={v=>studio.edit({fps:+v})}/>
      <Select label="Movement" value={cut.animation} items={[["light","Light: mostly still pictures"],["balanced","Balanced"],["rich","Rich: more animated shots"]]} onChange={animation=>studio.edit({animation})} hint="Used when planning pictures."/></div>
    <h2>How it runs</h2>
    <Select label="Approval" value={cut.mode} items={MODES} onChange={mode=>studio.edit({mode})}/>
    {cut.mode==="guided"&&<div className="checks" role="group" aria-label="Stop for review after">{CHECKPOINTS.map(([id,name])=><Tick key={id} label={name} value={cut.checkpoints.includes(id)} onChange={on=>studio.edit({checkpoints:on?[...cut.checkpoints,id]:cut.checkpoints.filter(x=>x!==id)})}/>)}</div>}
    <Tick label="Check every picture and fix problems" value={cut.auto_review} onChange={auto_review=>studio.edit({auto_review})} hint="The local AI looks at each picture and redraws faulty ones, at most twice."/>
    <h2>Engines</h2>
    <Select label="Pictures" value={cut.image_model} items={[["flux2_klein_4b","Flux Klein: fast, keeps characters the same"],["z_image","Z-Image Turbo: detailed single pictures"],["z_image_base","Z-Image Base: slower, closer to the text"],["z_image_control2_1","Z-Image with a guide picture"]]} onChange={image_model=>studio.edit({image_model})}/>
    <Select label="AI clips" value={cut.video_model} items={[["ltx2_22B_distilled_gguf_q4_k_m","LTX-2 compact: fits this graphics card"],["ltx2_22B_distilled_1_1","LTX-2 full: slower, needs more memory"]]} onChange={video_model=>studio.edit({video_model})}/>
    {health?.higgsfield_cli&&<Num label="Higgsfield credit limit for this film" value={cut.cloud_budget} min={0} max={100000} step={.01} onChange={cloud_budget=>studio.edit({cloud_budget})} hint="0 means no overall limit. Every paid request still asks first."/>}</div>;
}

type Model={name:string;path:string;bytes:number;license:string;present:boolean;health:string};
export function Assistants({studio,health,working}:Props&{health?:Health}){
  const list=useLoad(()=>optional<Assistant[]|undefined>("/assistants",undefined),[]);
  const [show,setShow]=useState(false),[find,setFind]=useState("");
  const models=useLoad(()=>show?api<Model[]>("/models"):Promise.resolve([]),[show]);
  const found=models.value?.filter(m=>(m.name+m.path).toLowerCase().includes(find.toLowerCase()))||[];
  return <div><h2>Assistants</h2><p>Programs that can write for you, or work on this project from outside the studio.</p>
    {list.error&&<p>{list.error}</p>}{!list.value&&!list.error&&<p>This engine version does not list assistants yet.</p>}
    {list.value?.map(a=><div className="item" key={a.id}><div className="bar"><b>{a.name}</b><span className="chip" data-ok={a.installed}>{a.installed?"Installed":"Not installed"}</span><span>{a.version}</span></div><p>{a.uses.join(". ")}. {a.note}</p>
      {(a.setup||!!a.config)&&<details><summary>Let {a.name} open and edit projects</summary><p>{a.setup?"Run this once in a terminal:":"Add this to its settings:"}</p><pre>{a.setup||JSON.stringify(a.config,null,2)}</pre><button onClick={()=>void navigator.clipboard.writeText(a.setup||JSON.stringify(a.config,null,2)).then(()=>studio.tell("Copied.",true),()=>studio.tell("Select the text and copy it by hand."))}>Copy</button></details>}</div>)}
    <h2>Work with any chat assistant</h2><p>Download the handoff file, give it to an assistant you trust, then bring back the file it returns. Your pictures and recordings are not included.</p>
    <div className="bar"><button onClick={()=>studio.attempt(handoff(studio))}>Download handoff</button><FileButton disabled={working} label="Bring back result" accept=".json,.md,.txt" onFile={async file=>{
      try{await studio.accepted(returned(await file.text()));studio.tell("The result was added. The version before it is in History.",true)}catch(e){studio.tell(e instanceof Error?e.message:String(e))}
    }}/></div>
    <h2>This computer</h2><EngineStatus health={health}/>
    <details onToggle={e=>setShow(e.currentTarget.open)}><summary>All AI model files</summary><input data-local aria-label="Find a model" placeholder="Find a model" value={find} onChange={e=>setFind(e.target.value)}/>
      {models.error&&<p>{models.error}</p>}{found.slice(0,100).map(m=><div className="item" key={m.path}><b>{m.name}</b><p>{m.present?"On disk":"Missing"} · {(m.bytes/2**30).toFixed(1)} GB · licence: {m.license}</p><small>{m.path}</small></div>)}</details></div>;
}
/** Assistants often wrap the answer in text. The server finds the filled-in part. */
export function returned(text:string):Record<string,unknown>{
  const from=text.indexOf("{"),to=text.lastIndexOf("}");
  let data:Record<string,unknown>;
  try{data=JSON.parse(text.slice(from,to+1))}catch{throw new Error("This file does not contain a complete answer. Ask the assistant for one JSON object only.")}
  return data;
}
async function handoff(studio:Studio){
  await studio.flush();
  const r=await fetch(base+studio.path+"/handoff");
  if(!r.ok)throw new ApiError(r.status===404?"This engine version cannot make a handoff yet.":"The handoff could not be made.",r.status);
  const link=document.createElement("a"),name=/filename="?([^";]+)/.exec(r.headers.get("content-disposition")||"")?.[1];
  link.href=URL.createObjectURL(await r.blob());
  link.download=name||"handoff."+(/zip/.test(r.headers.get("content-type")||"")?"zip":"json");
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),5000);
}

/** Autosave writes a version every few seconds. Show one for every two minutes of typing, and the first one. */
export function milestones(all:Revision[]){
  const at=(r:Revision)=>Date.parse(r.created.replace(" ","T")),rows:Revision[]=[];
  all.forEach((r,i)=>{const last=rows.at(-1);if(!last||r.note!=="edit"||last.note!=="edit"||at(last)-at(r)>120000||i===all.length-1)rows.push(r)});
  return rows;
}
const NOTES:Record<string,string>={...ACTIONS,edit:"Your edits",import:"Imported",handoff:"Result from an assistant",higgsfield:"Higgsfield result"};
export function History({studio,view,working,watch}:Props&{view:View;watch:(key:string)=>void}){
  const revision=view.project.revision;
  const list=useLoad(()=>optional<Revision[]>(studio.path+"/revisions",[]),[revision]);
  const rows=milestones(list.value||[]);
  return <div><h2>Versions</h2><p>Bringing back a version never deletes the current one.</p>
    {list.error&&<p>{list.error}</p>}
    {rows.map(r=><div className="row" key={r.revision}><b>{NOTES[r.note]||r.note||"Saved"}</b><span>{ago(r.created)} · version {r.revision}</span>{r.revision===revision?<em>Current</em>:<button disabled={working} onClick={()=>studio.attempt(studio.restore(r.revision))}>Bring back</button>}</div>)}
    <h2>Work done</h2>{!view.jobs.length&&<p>Nothing has run yet.</p>}
    {view.jobs.map(j=><div className="row" key={j.id}><b>{ACTIONS[j.action]||j.action}</b><span>{STATUS[j.status]||j.status} · {ago(j.updated||j.created)}{j.message&&j.message!=="Complete"?" · "+j.message:""}</span>{j.result&&<button onClick={()=>watch(j.result)}>Watch</button>}</div>)}</div>;
}
