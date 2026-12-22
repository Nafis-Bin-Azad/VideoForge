"use client";
import {useMemo,useState} from "react";
import {Check} from "lucide-react";
import {Assistant,Claim,Cut,optional} from "./studio";
import {Studio,useLoad} from "./store";
import {Select,Tick} from "./ui";
import {writerName,writers} from "./wizard";

export type Props={cut:Cut;studio:Studio;working:boolean;media:(k:string)=>string};
/** Settings of one section, laid out like a page. */
export function Block({title,note,actions,children}:{title:string;note?:string;actions?:React.ReactNode;children:React.ReactNode}){
  return <section className="panel block"><div className="bar"><div><h2>{title}</h2>{note&&<p>{note}</p>}</div><div className="spacer"/>{actions}</div>{children}</section>;
}
export const link=(e:Record<string,string>)=>e.doi?"https://doi.org/"+e.doi.replace(/^https?:\/\/doi\.org\//,""):/^https?:/.test(e.url||"")?e.url:"";
const STATE:Record<string,[string,string]>={supported:["Supported","good"],doubtful:["Doubtful","bad"],unchecked:["Not checked",""]};

/** Who writes, with a plain statement of what leaves this computer. */
export function Writer({cut,studio}:{cut:Cut;studio:Studio}){
  const list=useLoad(()=>optional<Assistant[]>("/assistants",[]),[]);
  return <Select label="Who writes" value={cut.writer} items={writers(list.value).filter(w=>w.id==="ollama"||w.info?.installed||w.id===cut.writer).map(w=>[w.id,w.name])} onChange={writer=>studio.edit({writer})}
    hint={cut.writer==="ollama"?"Private. Nothing leaves this computer.":`Your topic, notes and script are sent to ${writerName(cut.writer)}.`}/>;
}
export default function Research({cut,studio,working}:Props){
  const d=cut.dossier,[own,setOwn]=useState(""),[show,setShow]=useState("");
  const run=(a:string)=>studio.attempt(studio.run(a));
  const angles=useMemo(()=>d.angle&&!d.angles.includes(d.angle)?[...d.angles,d.angle]:d.angles,[d]);
  const count=(s:string)=>d.claims.filter(c=>c.status===s).length,claims=d.claims.map((c,i)=>({c,i})).filter(x=>!show||x.c.status===show);
  const change=(i:number,p:Partial<Claim>)=>studio.part("dossier",{claims:d.claims.map((c,j)=>j===i?{...c,...p}:c)});
  return <div className="page"><div className="columns"><div>
    <Block title="Your notes and sources" note="Facts, links and quotes the script must rest on. The writer uses only what is here."
      actions={<button className={cut.sources||d.claims.length?"":"primary"} disabled={working||!cut.online_research} title={cut.online_research?undefined:"Allow looking online first"} onClick={()=>run("research")}>Find sources</button>}>
      <textarea aria-label="Facts, notes and sources" rows={cut.sources?14:6} maxLength={100000} value={cut.sources} placeholder="Paste what you already know, with links." onChange={e=>studio.edit({sources:e.target.value})}/>
      <Tick label="Allow looking for sources online" value={cut.online_research} onChange={online_research=>studio.edit({online_research})} hint="Sends the topic to the research libraries Crossref, Europe PMC and OpenAlex. Nothing else."/></Block>
    {cut.evidence.length>0&&<Block title={`Sources found (${cut.evidence.length})`}><div className="list">{cut.evidence.map((e,i)=><details key={e.doi||i}><summary>{e.title}</summary><p>{e.evidence}</p>{link(e)&&<a href={link(e)} target="_blank" rel="noreferrer">{e.doi||e.url}</a>}</details>)}</div></Block>}
  </div><div>
    <Block title="Angle of the story" note="The one idea the script follows. Choose before the script is written.">
      {d.summary&&<p className="prose">{d.summary}</p>}
      {!angles.length&&<p className="none">Suggestions appear here after sources were found. You can also write your own.</p>}
      <div className="options" role="group" aria-label="Angles">{angles.map(a=><button type="button" key={a} aria-pressed={d.angle===a} onClick={()=>studio.part("dossier",{angle:d.angle===a?"":a})}>{d.angle===a&&<Check size={13}/>}<span>{a}</span></button>)}</div>
      <form className="ask" onSubmit={e=>{e.preventDefault();if(own.trim()){studio.part("dossier",{angle:own.trim()});setOwn("")}}}><label>Your own angle<input data-local maxLength={600} value={own} placeholder="Told through one family in one winter" onChange={e=>setOwn(e.target.value)}/></label><button disabled={!own.trim()}>Use</button></form></Block>
    <Block title="Claims" note="What the film may say as fact. Look at doubtful ones before you write or record." actions={<button disabled={working||!cut.sources.trim()||!cut.shots.length} title={cut.shots.length?undefined:"There is no script to check yet"} onClick={()=>run("verify")}>Check the script</button>}>
      {d.claims.length>0&&<div className="pick" role="group" aria-label="Show claims">{[["","All",d.claims.length],["doubtful","Doubtful",count("doubtful")],["unchecked","Not checked",count("unchecked")],["supported","Supported",count("supported")]].map(([v,n,k])=><button type="button" key={v} aria-pressed={show===v} onClick={()=>setShow(String(v))}>{n}<b>{k}</b></button>)}</div>}
      {!d.claims.length&&<p className="none">No claims yet. Find sources to collect them.</p>}
      <ul className="claims">{claims.map(({c,i})=><li key={i} data-state={STATE[c.status]?.[1]}><p>{c.text}{c.sources.length>0&&<small> [{c.sources.join(", ")}]</small>}</p>{c.note&&<small>{c.note}</small>}
        <div className="bar"><span className="chip" data-ok={c.status==="supported"} data-bad={c.status==="doubtful"||undefined}>{STATE[c.status]?.[0]||c.status}</span>
          {c.status!=="supported"&&<button type="button" className="link" onClick={()=>change(i,{status:"supported"})}>I checked it, it is right</button>}{c.status!=="doubtful"&&<button type="button" className="link" onClick={()=>change(i,{status:"doubtful"})}>Mark as doubtful</button>}
          <button type="button" className="link" onClick={()=>studio.part("dossier",{claims:d.claims.filter((_,j)=>j!==i)})}>Remove</button></div></li>)}</ul></Block>
  </div></div></div>;
}
