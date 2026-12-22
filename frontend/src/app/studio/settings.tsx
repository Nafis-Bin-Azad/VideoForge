"use client";
import {useState} from "react";
import {api,Assistant,Health,StudioSettings} from "./studio";
import {useLoad} from "./store";
import {Select} from "./ui";
import {EngineStatus} from "./home";

export default function Settings({back,tell}:{back:()=>void;tell:(e:unknown)=>void}){
  const saved=useLoad(()=>api<StudioSettings>("/settings"),[]);
  const health=useLoad(()=>api<Health>("/status"),[]);
  const assistants=useLoad(()=>api<Assistant[]>("/assistants"),[]);
  const [keys,setKeys]=useState({openrouter_key:"",gemini_key:"",groq_key:""});
  const [starting,setStarting]=useState(false);
  const models=(assistants.value?.find(a=>a.id==="ollama")?.models||health.value?.llms||[]).map(v=>[v,v] as [string,string]);
  const put=async(patch:Record<string,string>)=>{
    try{await api("/settings","PUT",patch);saved.again();assistants.again();health.again()}catch(e){tell(e)}
  };
  const wake=async(path:string)=>{
    setStarting(true);
    try{const r=await fetch(path,{method:"POST"});if(!r.ok)throw new Error("The engine did not respond.");health.again()}
    catch(e){tell(e)}finally{setStarting(false)}
  };
  return <div className="home">
    <header className="bar"><div><p className="kicker">Studio</p><h1>Settings</h1></div><div className="spacer"/><button onClick={back}>Films</button></header>
    <section className="panel"><h2>This computer</h2><EngineStatus health={health.error?undefined:health.value}/>
      {health.value?.writer_note&&<p className="note">{health.value.writer_note}</p>}
      <div className="bar"><button disabled={starting} onClick={()=>void wake("/api/start-backend")}>Start engine</button>
        <button disabled={starting} onClick={()=>void wake("/api/restart-backend")}>Restart engine</button>
        <button disabled={starting} onClick={()=>void wake("/api/shutdown-backend")}>Stop engine</button></div></section>
    <section className="panel"><h2>Local writer</h2>
      {!!models.length&&<Select label="Ollama model" value={saved.value?.ollama_model||health.value?.writer_model||"qwen3:14b"} items={models} onChange={ollama_model=>void put({ollama_model})}
        hint="qwen3:14b with thinking is the default when it is installed."/>}
      {!!models.length&&<Select label="Picture checker" value={saved.value?.vision_model||health.value?.vision_model||models[0][0]} items={models} onChange={vision_model=>void put({vision_model})}
        hint="Must be a model that can look at pictures. qwen3:14b writes, then a vision model checks the drawings."/>}
      {!health.value?.llms.includes("qwen3:14b")&&!!health.value?.llms.length&&<p className="note">qwen3:14b is not installed. Choose one of the models already on this computer.</p>}</section>
    <section className="panel"><h2>Optional online writers</h2>
      <p>A writer appears in the film only after its key is saved. Keys stay on this computer.</p>
      {([["openrouter","OpenRouter"],["gemini","Gemini"],["groq","Groq"]] as const).map(([id,name])=><label key={id}>{name} API key
        <input type="password" autoComplete="off" placeholder={saved.value?.[`has_${id}` as const]?"Saved":"Not set"} value={keys[`${id}_key`]} onChange={e=>setKeys(s=>({...s,[`${id}_key`]:e.target.value}))}/>
        <button type="button" disabled={!keys[`${id}_key`].trim()} onClick={()=>void put({[`${id}_key`]:keys[`${id}_key`]}).then(()=>setKeys(s=>({...s,[`${id}_key`]:""})))}>Save {name} key</button></label>)}</section>
  </div>;
}
