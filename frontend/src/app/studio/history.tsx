"use client";
import {ACTIONS,ago,optional,Revision,STATUS} from "./studio";
import {useLoad,View} from "./store";
import {Block,Props} from "./research";

/** Autosave writes a version every few seconds. Show one for every two minutes of typing, and the first one. */
export function milestones(all:Revision[]){
  const at=(r:Revision)=>Date.parse(r.created.replace(" ","T")),rows:Revision[]=[];
  all.forEach((r,i)=>{const last=rows.at(-1);if(!last||r.note!=="edit"||last.note!=="edit"||at(last)-at(r)>120000||i===all.length-1)rows.push(r)});
  return rows;
}
const NOTES:Record<string,string>={...ACTIONS,edit:"Your edits",import:"Imported",handoff:"Result from an assistant",higgsfield:"Higgsfield result"};
export default function History({studio,view,working,watch}:Omit<Props,"media">&{view:View;watch:(key:string)=>void}){
  const revision=view.project.revision;
  const list=useLoad(()=>optional<Revision[]>(studio.path+"/revisions",[]),[revision]);
  const rows=milestones(list.value||[]);
  return <div className="page"><div className="columns"><div><Block title="Versions" note="Bringing back a version never deletes the current one.">
    {list.error&&<p>{list.error}</p>}
    <div className="list">{rows.map(r=><div className="row" key={r.revision}><b>{NOTES[r.note]||r.note||"Saved"}</b><span>{ago(r.created)} · version {r.revision}</span>{r.revision===revision?<em>Current</em>:<button disabled={working} onClick={()=>studio.attempt(studio.restore(r.revision))}>Bring back</button>}</div>)}</div></Block></div>
    <div><Block title="Work done">{!view.jobs.length&&<p className="none">Nothing has run yet.</p>}
    <div className="list">{view.jobs.map(j=><div className="row" key={j.id}><b>{ACTIONS[j.action]||j.action}</b><span>{STATUS[j.status]||j.status} · {ago(j.updated||j.created)}{j.message&&j.message!=="Complete"?" · "+j.message:""}</span>{j.result&&<button onClick={()=>watch(j.result)}>Watch</button>}</div>)}</div></Block></div></div></div>;
}
