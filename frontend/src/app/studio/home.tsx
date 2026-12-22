"use client";
import {useEffect,useState} from "react";
import {Archive,Film,Plus} from "lucide-react";
import {ACTIONS,ago,api,base,busy,clock,Health,Job,Legacy,Project,STATUS,Summary} from "./studio";
import {useLoad} from "./store";
import {Dialog,FileButton} from "./ui";

const known=new Set(["running","queued","pausing","cancelling","paused","review"]);

function Engine({name,ok,good,bad}:{name:string;ok:boolean;good:string;bad:string}){
  return <li data-ok={ok}><b>{name}</b><span>{ok?good:bad}</span></li>;
}
export function EngineStatus({health}:{health?:Health}){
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

export default function Home({open,start,tell}:{open:(id:string)=>void;start:()=>void;tell:(e:unknown)=>void}){
  const list=useLoad(()=>api<Summary[]>("/projects"),[]);
  const health=useLoad(()=>api<Health>("/status"),[]);
  const [active,setActive]=useState<Job[]>([]);
  const [archive,setArchive]=useState(false);
  const [starting,setStarting]=useState(false);
  const ids=list.value?.slice(0,20).map(p=>p.id).join()||"";
  useEffect(()=>{
    const t=setInterval(()=>{list.again();health.again()},15000);
    return ()=>clearInterval(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[]);
  useEffect(()=>{
    let live=true;
    const load=()=>Promise.all(ids.split(",").filter(Boolean).map(id=>api<Job[]>(`/projects/${id}/jobs`).then(j=>j[0]?{...j[0],project:id}:undefined).catch(()=>undefined)))
      .then(all=>{if(live)setActive(all.filter((j):j is Job=>!!j&&known.has(j.status)))});
    void load();
    const t=setInterval(load,5000);
    return ()=>{live=false;clearInterval(t)};
  },[ids]);
  const title=(id:string)=>list.value?.find(p=>p.id===id)?.title;
  const wake=async()=>{
    setStarting(true);
    try{
      const r=await fetch("/api/start-backend",{method:"POST"});
      if(!r.ok)throw new Error("The engine did not start. Use Start_VideoForge.bat in the VideoForge folder.");
      list.again();health.again();
    }catch(e){tell(e)}finally{setStarting(false)}
  };
  return <div className="home">
    <header className="bar"><div><p className="kicker">Ink explainer studio</p><h1>Your films</h1></div><div className="spacer"/>
      <button onClick={()=>open("characters")}>Characters</button>
      <button onClick={()=>open("tools")}>Make a picture</button>
      <button onClick={()=>open("settings")}>Settings</button>
      <FileButton label="Import project file" accept=".json,.zip" onFile={async file=>{
        try{const data=new FormData();data.append("file",file);open((await api<Project>("/import","POST",data)).id)}catch(e){tell(e)}
      }}/>
      <button className="primary" onClick={start}><Plus size={16}/>New production</button></header>
    {list.error&&!list.value&&<div className="panel offline"><h2>The studio engine is not running</h2><p>Your films are safe on this computer. Start the engine to open them.</p>
      <button className="primary" disabled={starting} onClick={()=>void wake()}>{starting?"Starting…":"Start the engine"}</button></div>}
    {active.length>0&&<section className="panel"><h2>In progress</h2>{active.map(j=><button className="row" key={j.id} onClick={()=>open(j.project)}>
      <b>{title(j.project)}</b><span>{ACTIONS[j.action]||j.action} · {STATUS[j.status]}{j.message&&busy(j)?" · "+j.message:""}</span>{busy(j)&&<progress max={100} value={j.progress}/>}</button>)}</section>}
    <div className="homegrid"><section>
      {list.value?.length===0&&<div className="panel offline"><Film size={30}/><h2>Make your first film</h2><p>Give a topic or paste a script. Choose characters, then run each step yourself or let the studio continue. You can also generate a still or animate one.</p>
        <button className="primary" onClick={start}>New production</button></div>}
      <div className="cards">{list.value?.map(p=><button className="card" key={p.id} onClick={()=>open(p.id)}>
        <span className="cover">{p.cover?<img alt="" loading="lazy" src={`${base}/projects/${p.id}/media/${p.cover}`}/>:<Film size={24}/>}<b>{clock(p.seconds||0)}</b></span>
        <strong>{p.title}</strong><small>{p.shots} shots · changed {ago(p.modified||"")}</small>
        <span className="meters">{([["Voice",p.narrated],["Pictures",p.illustrated],["Approved",p.approved]] as const).map(([k,v])=><span key={k}><i style={{width:(p.shots?100*v/p.shots:0)+"%"}}/>{k} {v}/{p.shots}</span>)}</span>
      </button>)}</div></section>
      <aside className="panel"><h2>This computer</h2><EngineStatus health={health.error?undefined:health.value}/>
        <button className="link" onClick={()=>setArchive(true)}><Archive size={13}/>Open an old VideoForge2 project</button></aside></div>
    {archive&&<ArchiveList close={()=>setArchive(false)} open={open} tell={tell}/>}
  </div>;
}

function ArchiveList({close,open,tell}:{close:()=>void;open:(id:string)=>void;tell:(e:unknown)=>void}){
  const old=useLoad(()=>api<Legacy[]>("/legacy"),[]);
  return <Dialog title="VideoForge2 archive" close={close}><p>Opening one makes a working copy. The archive itself never changes.</p>
    {old.error&&<p>{old.error}</p>}{old.value?.length===0&&<p>No old projects were found.</p>}
    {old.value?.map(p=><button className="row" key={p.id} onClick={()=>api<Project>("/legacy?id="+encodeURIComponent(p.id),"POST").then(x=>open(x.id)).catch(e=>{close();tell(e)})}>
      <b>{p.title}</b><span>{p.shot_count} shots{p.unresolved_links?` · ${p.unresolved_links} missing files`:""}</span></button>)}</Dialog>;
}
