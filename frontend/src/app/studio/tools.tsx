"use client";
import {useState} from "react";
import {api,LibraryPerson,ToolStill} from "./studio";
import {useLoad} from "./store";
import {FileButton,PICTURES} from "./ui";

export default function Tools({back,tell}:{back:()=>void;tell:(e:unknown)=>void}){
  const library=useLoad(()=>api<LibraryPerson[]>("/characters"),[]);
  const [prompt,setPrompt]=useState("");
  const [motion,setMotion]=useState("");
  const [picked,setPicked]=useState<string[]>([]);
  const [still,setStill]=useState<ToolStill>();
  const [clip,setClip]=useState<ToolStill>();
  const [busy,setBusy]=useState("");
  const run=async(label:string,work:()=>Promise<void>)=>{
    setBusy(label);
    try{await work()}catch(e){tell(e)}finally{setBusy("")}
  };
  return <div className="home">
    <header className="bar"><div><p className="kicker">Studio</p><h1>Make a picture</h1></div><div className="spacer"/><button onClick={back}>Films</button></header>
    <section className="panel"><h2>Generate image</h2>
      <label>What the picture shows<textarea rows={4} maxLength={4000} value={prompt} onChange={e=>setPrompt(e.target.value)} placeholder="A stick figure holds up one shoe on a warm paper street."/></label>
      {!!library.value?.length&&<div className="chips" role="group" aria-label="Library characters">{library.value.map(c=><button type="button" key={c.id} aria-pressed={picked.includes(c.id)} onClick={()=>setPicked(ids=>ids.includes(c.id)?ids.filter(x=>x!==c.id):[...ids,c.id].slice(0,4))}>{c.name}</button>)}</div>}
      <button className="primary" disabled={!prompt.trim()||!!busy} onClick={()=>void run("Drawing…",async()=>{setClip(undefined);setStill(await api<ToolStill>("/tools/image","POST",{prompt,character_ids:picked}))})}>{busy==="Drawing…"?"Drawing…":"Generate image"}</button>
      {still&&<img className="still" alt="Generated still" src={still.url}/>}</section>
    <section className="panel"><h2>Animate image</h2>
      <p>Start from the still above, or upload one. The clip plays here in the studio.</p>
      <FileButton label="Use my still" accept={PICTURES} onFile={file=>{void run("Uploading…",async()=>{const data=new FormData();data.append("file",file);setStill(await api<ToolStill>("/tools/upload","POST",data));setClip(undefined)});return Promise.resolve()}}/>
      <label>Motion<input maxLength={4000} value={motion} onChange={e=>setMotion(e.target.value)} placeholder="The figure lifts the shoe and looks surprised."/></label>
      <button className="primary" disabled={!still||!!busy} onClick={()=>void run("Animating…",async()=>setClip(await api<ToolStill>("/tools/animate","POST",{project:still!.project,image:still!.key,prompt:motion})))}>{busy==="Animating…"?"Animating…":"Animate image"}</button>
      {clip&&<video className="still" controls src={clip.url}/>}</section>
  </div>;
}
