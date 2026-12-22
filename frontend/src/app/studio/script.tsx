"use client";
import {memo,useMemo,useRef,useState} from "react";
import {TriangleAlert,X} from "lucide-react";
import {ApiError,base,clock,reading,Shot,shot} from "./studio";
import {Studio} from "./store";
import {FileButton,Name,Num} from "./ui";
import {splitScript} from "./wizard";
import {Block,Props,Writer} from "./research";

/** Findings of the last check, by shot. They are stored as "Shot 3 · reason". */
export function doubts(review:string[]){
  const by=new Map<number,{text:string;at:number}[]>(),rest:{text:string;at:number}[]=[];
  review.forEach((x,at)=>{
    const m=/^Shot (\d+)\s*[·:.-]\s*([\s\S]+)$/.exec(x);
    if(m)by.set(+m[1]-1,[...by.get(+m[1]-1)||[],{text:m[2],at}]);else rest.push({text:x,at});
  });
  return {by,rest};
}
type Found={text:string;at:number}[];
const NONE:Found=[];
const Line=memo(function Line({s,i,studio,pick,found,drop}:{s:Shot;i:number;studio:Studio;pick:(id:string)=>void;found:Found;drop:(at:number)=>void}){
  const [mood,setMood]=useState(false);
  return <div className="scriptline" data-doubt={found.length>0||undefined}><span>{i+1}</span><div>
    <textarea aria-label={`Narration of shot ${i+1}`} rows={Math.min(6,Math.ceil(s.line.length/82)||1)} maxLength={4000} disabled={s.approved} title={s.approved?"Approved. Unlock the shot to edit it.":undefined} value={s.line} onFocus={()=>pick(s.id)} onChange={e=>studio.change(s.id,{line:e.target.value})}/>
    {found.map(f=><p className="doubt" key={f.at}><TriangleAlert size={12} aria-label="Doubtful"/>{f.text}<button type="button" className="link" onClick={()=>drop(f.at)}>It is fine</button></p>)}
    {(mood||s.delivery)&&<input autoFocus={mood} className="mood" aria-label={`Delivery of shot ${i+1}`} maxLength={200} disabled={s.approved} placeholder="How it is spoken: quiet, amazed, slower…" value={s.delivery} onChange={e=>studio.change(s.id,{delivery:e.target.value})}/>}</div>
    <small>{(reading(s.line)/2.5).toFixed(0)} s{!s.delivery&&!mood&&!s.approved&&<button type="button" className="link" aria-label={`Add a delivery note to shot ${i+1}`} onClick={()=>setMood(true)}>Delivery</button>}</small></div>;
});
/** The name is applied once, when it is finished. Half a name would split the chapter or join it to another. */
function Chapter({name,number,shots,studio}:{name:string;number:number;shots:Shot[];studio:Studio}){
  const [text,set]=useState<string>(),ids=useRef<string[]>([]);
  const locked=shots.some(s=>s.approved);
  return <input data-local aria-label={`Chapter ${number} name`} maxLength={200} value={text??name} placeholder="Chapter name" disabled={locked} title={locked?"Unlock the approved shots to rename this chapter.":undefined}
    onChange={e=>{if(text===undefined)ids.current=shots.map(s=>s.id);set(e.target.value)}} onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur();else if(e.key==="Escape")set(undefined)}}
    onBlur={()=>{set(undefined);if(text!==undefined&&text!==name)studio.patch({shots:Object.fromEntries(ids.current.map(id=>[id,{chapter:text}]))})}}/>;
}
export default function Script({cut,studio,working,pick}:Props&{pick:(id:string)=>void}){
  const [paste,setPaste]=useState(""),{by,rest}=useMemo(()=>doubts(cut.review),[cut.review]);
  const latest=useRef(cut.review);latest.current=cut.review;
  const drop=useMemo(()=>(at:number)=>studio.edit({review:latest.current.filter((_,i)=>i!==at)}),[studio]);
  const groups:{name:string;at:number;shots:Shot[]}[]=[];
  cut.shots.forEach((s,i)=>{const last=groups.at(-1);if(last&&last.name===s.chapter)last.shots.push(s);else groups.push({name:s.chapter,at:i,shots:[s]})});
  const run=(a:string)=>studio.attempt(studio.run(a));
  const spoken=cut.shots.reduce((n,s)=>n+reading(s.line),0),length=cut.shots.reduce((n,s)=>n+s.duration,0);
  return <div className="page"><div className="columns aside"><div>
    {!cut.shots.length?<Block title="The script" note="Write it here with the studio, or bring your own.">
      {cut.dossier.angle&&<p className="note">Angle: {cut.dossier.angle}</p>}
      <div className="pair"><Num label="Length in minutes" value={+(cut.target_seconds/60).toFixed(2)} min={.25} max={20} step={.25} onChange={m=>studio.edit({target_seconds:Math.round(m*60)})}/><Num label="Number of pictures" value={cut.target_shots} min={1} max={500} onChange={target_shots=>studio.edit({target_shots})}/></div>
      <div className="bar"><button className="primary" disabled={working} onClick={()=>run("script")}>Write the script</button></div>
      <label>Or paste your own<textarea data-local rows={8} value={paste} onChange={e=>setPaste(e.target.value)}/></label>
      <div className="bar"><button disabled={working||!paste.trim()} onClick={()=>studio.attempt(splitScript(paste).then(lines=>{const fresh=lines.map(l=>shot(l));if(studio.restructure(c=>({...c,shots:[...c.shots,...fresh]})))setPaste("")}))}>Divide into shots</button></div></Block>:
      <section className="panel block"><div className="bar"><div><h2>Script</h2><p>{spoken.toLocaleString("en")} words · about {clock(spoken/2.5)} spoken · film is {clock(length)}</p></div><div className="spacer"/>
        <button disabled={working||!cut.sources.trim()} title={cut.sources.trim()?"Compares every line with your sources":"Add sources in Research first"} onClick={()=>run("verify")}>Check claims</button><button disabled={working} onClick={()=>run("plan")} title="Writes what each picture shows, and picks camera moves">Plan pictures</button></div>
        {cut.review.length>0&&<div className="concerns"><b>{cut.review.length} doubtful claim{cut.review.length>1?"s":""}</b>{by.size>0&&<p>Each one is marked next to its line below.</p>}{rest.length>0&&<ul>{rest.map(x=><li key={x.at}>{x.text} <button className="ghost" aria-label="Dismiss" onClick={()=>drop(x.at)}><X size={12}/></button></li>)}</ul>}</div>}
        {groups.map((g,k)=><section className="chapter" key={g.shots[0].id}><div className="bar"><Chapter name={g.name} number={k+1} shots={g.shots} studio={studio}/><span>{clock(g.shots.reduce((n,s)=>n+reading(s.line),0)/2.5)}</span></div>
          {g.shots.map((s,i)=><Line key={s.id} s={s} i={g.at+i} studio={studio} pick={pick} found={by.get(g.at+i)||NONE} drop={drop}/>)}</section>)}</section>}
  </div><div>
    <Block title="About the film"><Name label="Title" max={250} value={cut.title} onChange={title=>studio.edit({title})}/><Writer cut={cut} studio={studio}/>
      <label>Made for<input maxLength={300} value={cut.audience} onChange={e=>studio.edit({audience:e.target.value})}/></label>
      <label>Wishes for the writer<textarea rows={3} maxLength={4000} value={cut.instructions} placeholder="Light humour, no hype." onChange={e=>studio.edit({instructions:e.target.value})}/></label></Block>
    <Handoff studio={studio} working={working}/>
  </div></div></div>;
}

function Handoff({studio,working}:{studio:Studio;working:boolean}){
  return <Block title="Use any chat assistant" note="Download a handoff file, give it to an assistant you trust, then bring back the file it returns. Pictures and recordings are not included.">
    <div className="bar"><button onClick={()=>studio.attempt(handoff(studio))}>Download handoff</button><FileButton disabled={working} label="Bring back result" accept=".json,.md,.txt" onFile={async file=>{
      try{await studio.accepted(returned(await file.text()));studio.tell("The result was added. The version before it is in History.",true)}catch(e){studio.tell(e instanceof Error?e.message:String(e))}
    }}/></div></Block>;
}
/** Assistants often wrap the answer in text. The server finds the filled-in part. */
export function returned(text:string):Record<string,unknown>{
  const from=text.indexOf("{"),to=text.lastIndexOf("}");
  let data:Record<string,unknown>;
  try{data=JSON.parse(text.slice(from,to+1))}catch{throw new Error("This file does not contain a complete answer. Ask the assistant for one JSON object only.")}
  return data;
}
export function save(blob:Blob,name:string){
  const link=document.createElement("a");
  link.href=URL.createObjectURL(blob);
  link.download=name;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),5000);
}
async function handoff(studio:Studio){
  await studio.flush();
  const r=await fetch(base+studio.path+"/handoff");
  if(!r.ok)throw new ApiError(r.status===404?"This engine version cannot make a handoff yet.":"The handoff could not be made.",r.status);
  const name=/filename="?([^";]+)/.exec(r.headers.get("content-disposition")||"")?.[1];
  save(await r.blob(),name||"handoff."+(/zip/.test(r.headers.get("content-type")||"")?"zip":"json"));
}
