"use client";
import {useEffect,useState} from "react";
import {Archive,Film,Plus} from "lucide-react";
import {ACTIONS,ago,api,base,busy,clock,Health,Legacy,Project,STATUS,Summary} from "./studio";
import {useJobs,useLoad} from "./store";
import {JobRow} from "./results";
import {Go,Page} from "./shell";
import {Dialog,FileButton} from "./ui";

function Engine({name,ok,good,bad}:{name:string;ok:boolean;good:string;bad:string}){
  return <li data-ok={ok}><b>{name}</b><span>{ok?good:bad}</span></li>;
}
export function EngineStatus({health,offline}:{health?:Health;offline?:boolean}){
  if(offline)return <p>The studio engine is not answering.</p>;
  if(!health)return <p>Checking the engines on this computer…</p>;
  const {gpu}=health;
  return <ul className="engines">
    <Engine name="Pictures" ok={health.wan2gp} good="Ready to draw" bad="Picture engine not found"/>
    <Engine name="Voice" ok={health.voice_environment} good="Ready to record" bad="Voice engine not found"/>
    <Engine name="Writing" ok={health.llms.length>0&&!health.writer_note} good={health.writer_model?`Ready · ${health.writer_model}`:"Ready to write"} bad={health.writer_note||"Ollama is not running"}/>
    <Engine name="Graphics card" ok={!!gpu.name} good={`${((gpu.used||0)/1024).toFixed(1)} of ${Math.round((gpu.total||0)/1024)} GB in use`} bad="Not detected"/>
    <Engine name="Disk" ok={health.free_gib>20} good={`${Math.round(health.free_gib)} GB free`} bad={`Only ${Math.round(health.free_gib)} GB free`}/>
  </ul>;
}

const LEFT=(p:Summary)=>!p.shots?"No script yet":p.narrated<p.shots?`${p.shots-p.narrated} without voice`:p.illustrated<p.shots?`${p.shots-p.illustrated} without a picture`:p.approved<p.shots?`${p.shots-p.approved} to approve`:"Everything approved";
export default function Home({go,tell}:{go:Go;tell:(e:unknown)=>void}){
  const jobs=useJobs();
  const moved=jobs.slice(0,6).map(j=>j.id+j.status).join();
  const list=useLoad(()=>api<Summary[]>("/projects"),[moved]);
  const health=useLoad(()=>api<Health>("/status"),[]);
  const [archive,setArchive]=useState(false);
  const [starting,setStarting]=useState(false);
  const [find,setFind]=useState("");
  useEffect(()=>{
    const t=setInterval(()=>{if(!document.hidden){list.again();health.again()}},15000);
    return ()=>clearInterval(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[]);
  const wake=async()=>{
    setStarting(true);
    try{
      const r=await fetch("/api/start-backend",{method:"POST"});
      if(!r.ok)throw new Error("The engine did not start. Use Start_VideoForge.bat in the VideoForge folder.");
      list.again();health.again();
    }catch(e){tell(e)}finally{setStarting(false)}
  };
  // Only the newest job of a film counts. An old failure that was repeated is not news.
  const newest=jobs.filter((j,i)=>jobs.findIndex(x=>x.project===j.project)===i),working=jobs.filter(busy),mine=newest.filter(j=>["review","paused","failed"].includes(j.status)&&list.value?.some(p=>p.id===j.project));
  const films=(list.value||[]).filter(p=>p.title.toLowerCase().includes(find.toLowerCase()));
  return <Page wide title="Dashboard" note="Your films and what is happening on this computer." actions={<>
      <FileButton label="Import project file" accept=".json,.zip" onFile={async file=>{
        try{const data=new FormData();data.append("file",file);go((await api<Project>("/import","POST",data)).id)}catch(e){tell(e)}
      }}/>
      <button className="primary" onClick={()=>go("new")}><Plus size={16}/>New production</button></>}>
    {list.error&&!list.value&&<div className="panel offline"><h2>The studio engine is not running</h2><p>Your films are safe on this computer. Start the engine to open them.</p>
      <button className="primary" disabled={starting} onClick={()=>void wake()}>{starting?"Starting…":"Start the engine"}</button></div>}
    <div className="homegrid"><div className="steps">
      {mine.length>0&&<section className="panel queue"><h2>Waiting for you</h2>{mine.slice(0,5).map(j=><div className="jobrow" data-state={j.status} key={j.id}><div><b>{j.project_title||"Film"}</b><span>{ACTIONS[j.action]||j.action} · {STATUS[j.status]}{j.message&&j.status==="failed"?" · "+j.message:""}</span></div>
        <div className="bar"><button className={j.status==="review"?"primary":""} onClick={()=>go(j.project)}>{j.status==="review"?"Review":"Open the film"}</button></div></div>)}</section>}
      {working.length>0&&<section className="panel queue"><div className="bar"><h2>Working now</h2><div className="spacer"/><button className="link" onClick={()=>go("queue")}>Open the queue</button></div>
        {working.slice(0,4).map(j=><JobRow key={j.id} j={j} tell={tell} title={<span className="from">{j.project_title&&list.value?.some(p=>p.id===j.project)?<button className="link" onClick={()=>go(j.project)}>{j.project_title}</button>:"No film"}</span>}/>)}</section>}
      <section aria-label="Films"><div className="bar"><h2>Your films</h2><div className="spacer"/>{(list.value?.length||0)>8&&<input type="search" aria-label="Find a film" placeholder="Find a film" value={find} onChange={e=>setFind(e.target.value)}/>}</div>
      {list.value?.length===0&&<div className="panel offline"><Film size={30}/><h2>Make your first film</h2><p>Give a topic or paste a script. Choose characters, then run each step yourself or let the studio continue. To try something small first, open the Picture studio.</p>
        <div className="bar"><button className="primary" onClick={()=>go("new")}>New production</button><button onClick={()=>go("pictures")}>Picture studio</button></div></div>}
      {!!list.value?.length&&!films.length&&<p className="none">No film has that name.</p>}
      <div className="cards">{films.map(p=><button className="card" key={p.id} onClick={()=>go(p.id)}>
        <span className="cover">{p.cover?<img alt="" loading="lazy" src={`${base}/projects/${p.id}/media/${p.cover}`}/>:<Film size={24}/>}<b>{clock(p.seconds||0)}</b></span>
        <strong>{p.title}</strong><small>{p.shots} shots · {LEFT(p)} · {ago(p.modified||"")}</small>
        <span className="meters">{([["Voice",p.narrated],["Pictures",p.illustrated],["Approved",p.approved]] as const).map(([k,v])=><span key={k}><i style={{width:(p.shots?100*v/p.shots:0)+"%"}}/>{k} {v}/{p.shots}</span>)}</span>
      </button>)}</div></section></div>
      <aside className="panel"><h2>This computer</h2><EngineStatus health={health.error?undefined:health.value} offline={!!health.error}/>
        <button className="link" onClick={()=>go("models")}>Models and speed</button>
        <button className="link" onClick={()=>setArchive(true)}><Archive size={13}/>Open an old VideoForge2 project</button></aside></div>
    {archive&&<ArchiveList close={()=>setArchive(false)} open={go} tell={tell}/>}
  </Page>;
}

function ArchiveList({close,open,tell}:{close:()=>void;open:(id:string)=>void;tell:(e:unknown)=>void}){
  const old=useLoad(()=>api<Legacy[]>("/legacy"),[]);
  return <Dialog title="VideoForge2 archive" close={close}><p>Opening one makes a working copy. The archive itself never changes.</p>
    {old.error&&<p>{old.error}</p>}{old.value?.length===0&&<p>No old projects were found.</p>}
    {old.value?.map(p=><button className="row" key={p.id} onClick={()=>api<Project>("/legacy?id="+encodeURIComponent(p.id),"POST").then(x=>open(x.id)).catch(e=>{close();tell(e)})}>
      <b>{p.title}</b><span>{p.shot_count} shots{p.unresolved_links?` · ${p.unresolved_links} missing files`:""}</span></button>)}</Dialog>;
}
