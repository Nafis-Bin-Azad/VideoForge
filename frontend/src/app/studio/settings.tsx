"use client";
import {useState} from "react";
import {api,Assistant,Health,StudioSettings} from "./studio";
import {useLoad} from "./store";
import {Go,Page} from "./shell";
import {Confirm,CopyButton,Draft,Select,Tick} from "./ui";
import {EngineStatus} from "./home";

const ONLINE=[["openrouter","OpenRouter"],["gemini","Gemini"],["groq","Groq"]] as const;
/** Models that can look at pictures. An older engine does not say, so then only its own choice is offered. */
export function seers(assistant:Assistant|undefined,health:Health|undefined,chosen:string){
  return [...new Set([...(assistant?.vision_models||[]),assistant?.vision||"",health?.vision_model||"",chosen].filter(Boolean))];
}
export default function Settings({tell}:{go:Go;tell:(e:unknown)=>void}){
  const saved=useLoad(()=>api<StudioSettings>("/settings"),[]);
  const health=useLoad(()=>api<Health>("/status"),[]);
  const assistants=useLoad(()=>api<Assistant[]>("/assistants"),[]);
  const [keys,setKeys]=useState<Record<string,string>>({});
  const [wait,setWait]=useState(""),[removing,remove]=useState<typeof ONLINE[number]>(),[stopping,stop]=useState(false);
  const local=assistants.value?.find(a=>a.id==="ollama");
  const models=(local?.models||health.value?.llms||[]).map(v=>[v,v] as [string,string]);
  const see=seers(local,health.value,saved.value?.vision_model||"").map(v=>[v,v] as [string,string]);
  const put=async(patch:Record<string,unknown>)=>{await api("/settings","PUT",patch);saved.again();assistants.again();health.again()};
  const wake=async(path:string)=>{
    setWait(path);
    try{const r=await fetch("/api/"+path,{method:"POST"});if(!r.ok)throw new Error("The engine did not respond.");health.again()}
    catch(e){tell(e)}finally{setWait("")}
  };
  return <Page title="Settings" note="Applies to every film. Choices for one film are in the film itself, under Look.">
    <section className="panel form"><h2>Studio engine</h2><EngineStatus health={health.error?undefined:health.value} offline={!!health.error}/>
      <div className="bar"><button disabled={!!wait} onClick={()=>void wake("start-backend")}>{wait==="start-backend"?"Starting…":"Start"}</button>
        <button disabled={!!wait} onClick={()=>void wake("restart-backend")}>{wait==="restart-backend"?"Restarting…":"Restart"}</button>
        <button disabled={!!wait} onClick={()=>stop(true)}>Stop</button></div>
      {saved.value&&"auto_resume" in saved.value&&<Tick label="Continue interrupted jobs after a restart" value={!!saved.value.auto_resume} onChange={auto_resume=>void put({auto_resume}).catch(tell)} hint="Off: they wait in the queue until you resume them. Paid requests are never repeated."/>}</section>
    <section className="panel form"><h2>Writer on this computer</h2>
      {models.length?<Select label="Writes scripts and plans" value={saved.value?.ollama_model||health.value?.writer_model||models[0][0]} items={models} onChange={ollama_model=>void put({ollama_model}).catch(tell)}/>:<p>No Ollama model was found. Start Ollama, or install a model with it.</p>}
      {see.length?<Select label="Checks pictures" value={saved.value?.vision_model||health.value?.vision_model||see[0][0]} items={see} onChange={vision_model=>void put({vision_model}).catch(tell)} hint="Only models that can look at pictures are listed."/>:<p className="note">No installed Ollama model can look at pictures, so pictures are not checked.</p>}
      {(health.value?.writer_note)&&<p className="note">{health.value.writer_note}</p>}</section>
    <section className="panel form"><h2>Online writers</h2><p>Optional. A writer can be chosen in a film once its key is saved. Your topic, notes and script are then sent to that company. Keys stay on this computer and are never shown again.</p>
      {ONLINE.map(([id,name])=>{const has=!!saved.value?.[`has_${id}`],text=keys[id]||"";return <fieldset className="item keybox" key={id}><legend>{name}</legend>
        <form className="bar" onSubmit={e=>{e.preventDefault();void put({[id+"_key"]:text.trim()}).then(()=>setKeys(k=>({...k,[id]:""})),tell)}}><span className="chip" data-ok={has}>{has?"Key saved":"No key"}</span>
          <input type="password" autoComplete="off" aria-label={name+" API key"} placeholder={has?"Replace the key":"Paste the key"} value={text} onChange={e=>setKeys(k=>({...k,[id]:e.target.value}))}/>
          <button disabled={!text.trim()}>Save key</button>{has&&<button type="button" onClick={()=>remove([id,name] as typeof ONLINE[number])}>Remove key</button>}</form>
        <Draft label="Model name" value={saved.value?.[`${id}_model`]||""} max={120} required save={v=>put({[id+"_model"]:v.trim()})} hint={`As ${name} writes it. Change it when the company retires a model.`}/></fieldset>})}</section>
    <section className="panel form"><h2>Assistants that can work on films</h2><p>Programs on this computer that can write for you or open and edit a film from outside the studio.</p>
      {assistants.error&&<p>{assistants.error}</p>}
      {assistants.value?.map(a=><div className="item" key={a.id}><div className="bar"><b>{a.name}</b><span className="chip" data-ok={a.installed}>{a.installed?"Ready":"Not set up"}</span><span>{a.version}</span></div><p>{a.uses.join(". ")}. {a.note}</p>
        {(a.setup||!!a.config)&&<details><summary>Let {a.name} open and edit films</summary><p>{a.setup?"Run this once in a terminal:":"Add this to its settings:"}</p><pre>{a.setup||JSON.stringify(a.config,null,2)}</pre><CopyButton text={a.setup||JSON.stringify(a.config,null,2)}/></details>}</div>)}</section>
    {removing&&<Confirm title={`Remove the ${removing[1]} key?`} text={`Films that write with ${removing[1]} need another writer until a new key is saved.`} yes="Remove key" danger close={()=>remove(undefined)} go={()=>void put({[removing[0]+"_key"]:"",clear:true}).catch(tell)}/>}
    {stopping&&<Confirm title="Stop the engine?" text="Running jobs are interrupted. Your films stay safe and can be continued after a start." yes="Stop the engine" close={()=>stop(false)} go={()=>void wake("shutdown-backend")}/>}
  </Page>;
}
