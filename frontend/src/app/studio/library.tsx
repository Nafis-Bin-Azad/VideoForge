"use client";
import {useState} from "react";
import {Plus,Trash2} from "lucide-react";
import {api,LibraryPerson} from "./studio";
import {useLoad} from "./store";
import {FileButton,Name,PICTURES} from "./ui";

export default function Library({back,tell}:{back:()=>void;tell:(e:unknown)=>void}){
  const list=useLoad(()=>api<LibraryPerson[]>("/characters"),[]);
  const [busy,setBusy]=useState(false);
  const add=async()=>{
    setBusy(true);
    try{await api("/characters","POST",{name:"Character "+((list.value?.length||0)+1),look:""});list.again()}
    catch(e){tell(e)}finally{setBusy(false)}
  };
  const put=async(id:string,patch:Partial<LibraryPerson>)=>{
    try{await api("/characters/"+id,"PUT",patch);list.again()}catch(e){tell(e)}
  };
  return <div className="home">
    <header className="bar"><div><p className="kicker">Studio</p><h1>Characters</h1></div><div className="spacer"/>
      <button onClick={back}>Films</button><button className="primary" disabled={busy} onClick={()=>void add()}><Plus size={16}/>Add</button></header>
    <p>Saved people can be copied into any film. Changing a film does not rewrite this library unless you save that person back.</p>
    {list.error&&<p>{list.error}</p>}
    {!list.value?.length&&<div className="panel offline"><h2>No saved characters yet</h2><p>Add someone here, or save a person from a film cast.</p></div>}
    <div className="cards">{list.value?.map(c=><article className="panel item character" key={c.id}>
      <div className="sheet">{c.sheet?<img alt="" src={"/api/studio/library/media/"+c.sheet}/>:<span>No design yet</span>}</div>
      <div><Name label="Name" value={c.name} onChange={name=>void put(c.id,{name})}/>
        <label>Look<textarea rows={3} maxLength={600} value={c.look} onChange={e=>void put(c.id,{look:e.target.value})}/></label>
        <div className="bar"><FileButton label="Use my picture" accept={PICTURES} onFile={async file=>{
          try{const data=new FormData();data.append("file",file);const sheet=(await api<{key:string}>("/characters/sheet","POST",data)).key;await put(c.id,{sheet})}
          catch(e){tell(e)}
        }}/><button className="ghost" aria-label={"Remove "+c.name} onClick={()=>api("/characters/"+c.id,"DELETE").then(()=>list.again(),tell)}><Trash2 size={13}/></button></div>
      </div>
    </article>)}</div>
  </div>;
}
