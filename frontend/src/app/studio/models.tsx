"use client";
import {useEffect,useState} from "react";
import {api,busy,Card,Catalog,Choice,gb,Hardware,Model,secs} from "./studio";
import {submit,useJobs,useLoad} from "./store";
import {Go,Page} from "./shell";
import {JobStrip} from "./results";
import {Confirm,Dialog,Meter,Select,Tick} from "./ui";

const KINDS:Choice[]=[["image","Pictures"],["video","Clips"],["voice","Voice"],["music","Music"],["cloud","Online"]];
/** Engine and file words that people outside the project do not know. */
const ENGINE:Record<string,string>={wan2gp:"Wan2GP",comfyui:"ComfyUI",kokoro:"Processor",higgsfield:"Higgsfield"};
export function state(m:Model):{text:string;ok:boolean}{
  if(m.location==="cloud")return m.ready?{text:"Online. Asks before every use",ok:true}:{text:"Not set up",ok:false};
  if(m.ready&&!m.fits)return {text:"Ready, but too large for this graphics card",ok:false};
  if(m.ready)return {text:"Ready",ok:true};
  if(m.gate&&!m.accepted)return {text:"Licence not accepted",ok:false};
  if(!m.installed)return {text:"Not installed",ok:false};
  return {text:"Not ready",ok:false};
}
export function Machine({hardware}:{hardware?:Hardware}){
  if(!hardware)return <p>Reading the graphics card…</p>;
  const g:Card=hardware.gpu,heat=g.temperature,ram=hardware.ram;
  return <div className="machine">
    {g.name?<Meter label={g.name.replace(/^NVIDIA /,"")} value={g.used||0} max={g.total||1} text={`${((g.used||0)/1024).toFixed(1)} of ${Math.round((g.total||0)/1024)} GB`} warn={(g.used||0)>.93*(g.total||1)}/>:<p>No graphics card was found.</p>}
    {heat!==null&&heat!==undefined&&<Meter label="Temperature" value={heat} max={100} text={heat+" °C"} warn={heat>=83}/>}
    {!!ram?.total&&<Meter label="Memory" value={ram.used} max={ram.total} text={`${memory(ram.used,ram.total)} of ${Math.round(memory(ram.total,ram.total))} GB`}/>}
    <div className="meter" data-warn={hardware.disk_free_gib<20||undefined}><span>Free disk space<b>{Math.round(hardware.disk_free_gib).toLocaleString("en")} GB</b></span></div></div>;
}
/** Memory may arrive in megabytes or gigabytes. No desktop has a thousand gigabytes. */
const memory=(n:number,total:number)=>+(total>1024?n/1024:n).toFixed(1);
export function useHardware(){
  const now=useLoad(()=>api<Hardware>("/hardware"),[]);
  useEffect(()=>{const t=setInterval(()=>{if(!document.hidden)now.again()},4000);return ()=>clearInterval(t)},[]); // eslint-disable-line react-hooks/exhaustive-deps
  return now;
}

export default function Models({go,tell}:{go:Go;tell:(e:unknown)=>void}){
  const jobs=useJobs(),moved=jobs.filter(j=>["install","benchmark"].includes(j.action)).map(j=>j.id+j.status).join();
  const list=useLoad(()=>api<Catalog>("/catalog"),[moved]),hardware=useHardware();
  const [install,setInstall]=useState<Model>(),[license,setLicense]=useState<Model>(),[testing,setTesting]=useState<string[]>();
  const working=jobs.some(j=>["install","benchmark"].includes(j.action)&&busy(j));
  const free=list.value?.free_disk_gib??0,models=list.value?.models||[];
  const accept=(m:Model,yes:boolean)=>api(`/catalog/${m.id}/license`,"POST",{accept:yes}).then(()=>list.again(),tell);
  const can=(m:Model)=>m.ready&&m.location!=="cloud";
  return <Page title="Models" note="What can draw, animate and speak on this computer, what each one needs, and what its licence allows."
    actions={<button disabled={!models.some(can)||working} onClick={()=>setTesting(models.filter(m=>can(m)&&m.kind==="image").map(m=>m.id))}>Measure speed</button>}>
    <section className="panel">{hardware.error&&!hardware.value?<p>{hardware.error}</p>:<Machine hardware={hardware.value}/>}</section>
    <JobStrip actions={["install","benchmark"]} go={go} tell={tell}/>
    {list.error&&<p className="note">{list.error}</p>}{!list.value&&!list.error&&<p>Loading the models…</p>}
    {KINDS.map(([kind,name])=>{
      const rows=models.filter(m=>kind==="cloud"?m.location==="cloud":m.kind===kind&&m.location!=="cloud");
      return rows.length>0&&<section className="modelgroup" key={kind}><h2>{name}</h2>{rows.map(m=><Row key={m.id} m={m} busy={working} install={()=>setInstall(m)} license={()=>setLicense(m)} measure={()=>setTesting([m.id])} withdraw={()=>void accept(m,false)}/>)}</section>;
    })}
    {install&&<Confirm title={"Install "+install.name+"?"} close={()=>setInstall(undefined)} yes={`Download ${gb(install.missing_bytes)}`} go={()=>void submit(`/catalog/${install.id}/install`,{}).catch(tell)}
      text={<>This downloads <b>{gb(install.missing_bytes)}</b> to this computer. {Math.round(free).toLocaleString("en")} GB is free now, so about {Math.max(0,Math.round(free-install.missing_bytes/2**30)).toLocaleString("en")} GB stays free. It runs in the queue and can be stopped.</>}/>}
    {license&&<Licence m={license} close={()=>setLicense(undefined)} accept={()=>void accept(license,true)}/>}
    {testing&&<Measure models={models.filter(can)} first={testing} close={()=>setTesting(undefined)} go={(ids,repeats)=>void submit("/benchmark",{models:ids,repeats}).catch(tell)}/>}
  </Page>;
}

function Row({m,busy:working,install,license,measure,withdraw}:{m:Model;busy:boolean;install:()=>void;license:()=>void;measure:()=>void;withdraw:()=>void}){
  const s=state(m),cloud=m.location==="cloud",t=m.measured,locked=m.gate&&!m.accepted;
  return <article className="panel model" aria-label={m.name}><header><div><h3>{m.name}</h3><small>{m.version}</small></div><span className="chip" data-ok={s.ok}>{s.text}</span></header>
    <p>{m.best_for}{!m.ready&&m.reason&&m.reason!==s.text&&!locked?" "+m.reason:""}</p>
    <dl className="specs"><div><dt>Speed</dt><dd>{cloud?"Not measured, runs online":t?`${secs(t.median_seconds)} each (${t.runs} run${t.runs===1?"":"s"})`:"Not measured on this PC yet"}</dd></div>
      <div><dt>Graphics memory</dt><dd>{cloud||!m.vram_gib?"None":`About ${m.vram_gib} GB`}{!cloud&&!m.fits&&" · more than this card has"}</dd></div>
      <div><dt>Size on disk</dt><dd>{cloud?"None":m.total_bytes?gb(m.total_bytes)+(m.missing_bytes&&m.missing_bytes<m.total_bytes?`, ${gb(m.missing_bytes)} missing`:""):"Included"}</dd></div>
      <div><dt>Selling your films</dt><dd>{m.license.commercial}</dd></div></dl>
    <div className="bar">{locked&&!cloud&&<button className="primary" onClick={license}>Read and accept the licence</button>}
      {!locked&&!cloud&&!m.installed&&m.missing_bytes>0&&!/cannot download/.test(m.reason)&&<button className="primary" disabled={working} onClick={install}>Install ({gb(m.missing_bytes)})</button>}
      {m.ready&&!cloud&&<button disabled={working} onClick={measure}>{t?"Measure again":"Measure speed"}</button>}
      <details><summary>Details</summary><dl><div><dt>Can do</dt><dd>{m.capabilities.join(", ")||"–"}</dd></div>
        <div><dt>Licence</dt><dd><a href={m.license.url} target="_blank" rel="noreferrer">{m.license.name}</a>{m.gate&&m.accepted&&<> · accepted <button className="link" onClick={withdraw}>Withdraw</button></>}</dd></div>
        {m.sizes.length>0&&<div><dt>Picture sizes</dt><dd>{m.sizes.join(", ").replaceAll("x"," × ")}</dd></div>}{m.max_refs>0&&<div><dt>References</dt><dd>Up to {m.max_refs}</dd></div>}{m.max_seconds>0&&<div><dt>Longest result</dt><dd>{m.max_seconds} seconds</dd></div>}
        <div><dt>Runs in</dt><dd>{ENGINE[m.engine]||m.engine}{m.quantization&&` · ${m.quantization}`}{m.variants.length>0&&` · variants: ${m.variants.join(", ")}`}</dd></div>
        {t&&<div><dt>Measured</dt><dd>Best {secs(t.best_seconds)}. {t.first_seconds?`First after a pause ${secs(t.first_seconds)}, because the model has to load.`:""}{t.peak_gpu_mib?` Used up to ${(t.peak_gpu_mib/1024).toFixed(1)} GB of graphics memory.`:""}</dd></div>}</dl></details></div>
  </article>;
}
export function Licence({m,close,accept}:{m:Model;close:()=>void;accept:()=>void}){
  const [read,setRead]=useState(false);
  return <Dialog title={"Licence of "+m.name} close={close}><p>{m.name} uses the <b>{m.license.name}</b>. Its rule for commercial use:</p>
    <blockquote>{m.license.commercial}</blockquote><p>This is a summary, not legal advice. <a href={m.license.url} target="_blank" rel="noreferrer">Read the full licence</a></p>
    <Tick label="I have read the licence and it fits how I use my films." value={read} onChange={setRead}/>
    <div className="bar"><div className="spacer"/><button onClick={close}>Not now</button><button className="primary" disabled={!read} onClick={()=>{accept();close()}}>Accept</button></div></Dialog>;
}
function Measure({models,first,close,go}:{models:Model[];first:string[];close:()=>void;go:(ids:string[],repeats:number)=>void}){
  const [ids,setIds]=useState(first),[repeats,setRepeats]=useState(2);
  return <Dialog title="Measure speed" close={close}><p>Each model makes the same test on this computer. Other jobs wait until it is done.</p>
    <div className="checks">{models.map(m=><Tick key={m.id} label={m.name} value={ids.includes(m.id)} onChange={on=>setIds(on?[...ids,m.id]:ids.filter(x=>x!==m.id))}/>)}</div>
    <Select label="Repeat each" value={repeats} items={[["1","Once"],["2","Twice"],["3","Three times, most reliable"]]} onChange={v=>setRepeats(+v)}/>
    <div className="bar"><div className="spacer"/><button onClick={close}>Cancel</button><button className="primary" disabled={!ids.length} onClick={()=>{go(ids,repeats);close()}}>Start measuring</button></div></Dialog>;
}
