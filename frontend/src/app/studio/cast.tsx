"use client";
import {useState} from "react";
import {Plus,Trash2} from "lucide-react";
import {api,Character,Cut,LibraryPerson,uid} from "./studio";
import {Studio,useLoad} from "./store";
import {FileButton,Name,PICTURES,Select} from "./ui";
import {Dialog} from "./ui";

export default function Cast({cut,studio,media,working}:{cut:Cut;studio:Studio;media:(k:string)=>string;working:boolean}){
  const put=(id:string,p:Partial<Character>)=>studio.patch({people:{[id]:p}},id+Object.keys(p).join());
  // The whole list is only sent to add or remove someone, and at once, so it is never an old copy.
  const list=(cast:Character[])=>{studio.edit({cast});void studio.flush()};
  const add=()=>{
    let n=cut.cast.length+1;
    while(cut.cast.some(c=>c.name.toLowerCase()==="character "+n))n++;
    list([...cut.cast,{id:uid(),name:"Character "+n,look:"",rig:"",sheet:""}]);
  };
  const design=(targets?:string[])=>studio.attempt(studio.run("cast",targets?{targets}:{}));
  const todo=cut.cast.filter(c=>!c.sheet).length;
  const taken=(id:string,name:string)=>cut.cast.some(c=>c.id!==id&&c.name.toLowerCase()===name.trim().toLowerCase());
  const [library,setLibrary]=useState(false);
  const cards=useLoad(()=>library?api<LibraryPerson[]>("/characters"):Promise.resolve([]),[library]);
  const bring=async(ids:string[])=>{
    try{await studio.flush();await api(studio.path+"/library","POST",{ids});await studio.refresh();studio.tell("Copied from the library.",true)}
    catch(e){studio.tell(String(e instanceof Error?e.message:e))}
    setLibrary(false);
  };
  return <div><div className="bar"><h2>Characters</h2><div className="spacer"/>{todo>1&&<button disabled={working} onClick={()=>design()}>Design all {todo}</button>}
      <button disabled={working||cut.cast.length>=12} onClick={()=>setLibrary(true)}>Add from library</button>
      <button disabled={working||!cut.cast.length} onClick={()=>studio.attempt(studio.run("cast"))}>Design characters</button>
      <button disabled={cut.cast.length>=12} onClick={add}><Plus size={13}/>Add</button></div>
    <p>Every picture is drawn from the design below, so a character looks the same through the whole film. Choose who appears in each shot on the Shot tab.</p>
    {!cut.cast.length&&<p className="none">No characters yet. Invent them from the story, add your own, or copy someone from the library.</p>}
    {library&&<Dialog title="Add from library" close={()=>setLibrary(false)}>{cards.error&&<p>{cards.error}</p>}
      {!cards.value?.length&&<p>The library is empty.</p>}
      {cards.value?.map(c=><button className="row" key={c.id} disabled={taken("",c.name)} onClick={()=>void bring([c.id])}><b>{c.name}</b><span>{c.look}</span></button>)}</Dialog>}
    {cut.cast.map(c=>{const used=cut.shots.filter(s=>s.cast.includes(c.id)).length;return <fieldset className="item character" key={c.id}><legend>{c.name}</legend>
      <div className="sheet">{c.sheet?<img src={media(c.sheet)} alt={"Design of "+c.name}/>:<span>No design yet</span>}</div>
      <div><Name label="Name" value={c.name} onChange={name=>{if(!taken(c.id,name))put(c.id,{name})}}/>
        <Select label="Drawn as" value={c.rig} items={[["","AI drawing from the description"],["scout","Built-in figure: Scout"],["friend","Built-in figure: Friend"]]} onChange={rig=>put(c.id,{rig})}/></div>
      <label className="full">Look<textarea rows={3} maxLength={600} value={c.look} placeholder="Round head, messy black hair, ochre tunic, teal belt." onChange={e=>put(c.id,{look:e.target.value})}/></label>
      <div className="bar full"><button className={c.sheet?"":"primary"} disabled={working||!c.rig&&!c.look.trim()} onClick={()=>design([c.id])}>{c.sheet?"New design":"Design"}</button>
        <FileButton label="Use my picture" accept={PICTURES} onFile={file=>studio.upload("visual",file).then(r=>put(c.id,{sheet:r.key}),e=>studio.tell(String(e.message||e)))}/>
        <span>In {used} shot{used===1?"":"s"}</span><div className="spacer"/>
        <button disabled={working} onClick={()=>studio.attempt(api(studio.path+"/characters/"+c.id+"/library","POST").then(()=>studio.tell("Saved to the library.",true)))}>Save to library</button>
        <button className="ghost" aria-label={"Remove "+c.name} onClick={()=>list(cut.cast.filter(x=>x.id!==c.id))}><Trash2 size={13}/></button></div></fieldset>})}
  </div>;
}
