"use client";
import {useRef,useState} from "react";
import {Plus,Trash2,X} from "lucide-react";
import {api,Choice,KINDS,LibraryPerson,optional,Summary,words} from "./studio";
import {useLoad} from "./store";
import {Go,Page} from "./shell";
import {Colours,Confirm,Dialog,Draft,FileButton,PICTURES,Select} from "./ui";

export const CARDS:Choice[]=[["character","Character"],...KINDS];
const MANY:Record<string,string>={character:"Characters",place:"Places",prop:"Props",map:"Maps",object:"Objects"};
const pictureOf=(key:string)=>"/api/studio/library/media/"+key;
export const VIEWS:Record<string,string>={front:"Front",side:"Side","three-quarter":"Three-quarter",back:"Back",other:"Other"};

export default function Library({go,tell}:{go:Go;tell:(e:unknown)=>void}){
  const [kind,setKind]=useState("character"),[find,setFind]=useState(""),[open,setOpen]=useState("");
  const list=useLoad(()=>api<LibraryPerson[]>("/characters"),[]);
  const [busy,setBusy]=useState(false),[removed,setRemoved]=useState<LibraryPerson>();
  const all=(list.value||[]).map(c=>({...c,kind:c.kind||"character"})),shown=all.filter(c=>c.kind===kind&&(c.name+" "+c.look).toLowerCase().includes(find.toLowerCase()));
  const add=async()=>{
    setBusy(true);
    const name=CARDS.find(([k])=>k===kind)![1];
    let n=1;
    while(all.some(c=>c.name.toLowerCase()===`${name} ${n}`.toLowerCase()))n++;
    try{const made=await api<LibraryPerson>("/characters","POST",{name:`${name} ${n}`,look:"",...(kind==="character"?{}:{kind})});list.again();setOpen(made.id)}
    catch(e){tell(e)}finally{setBusy(false)}
  };
  const remove=(c:LibraryPerson)=>api("/characters/"+c.id,"DELETE").then(()=>{setRemoved(c);setOpen("");list.again()},tell);
  const back=(c:LibraryPerson)=>api(`/characters/${c.id}/restore`,"POST").then(()=>{setRemoved(undefined);list.again()},tell);
  const now=all.find(c=>c.id===open);
  return <Page wide title="Characters" note="People, places and things that can appear in any film. A film gets its own copy, so changing one never changes the other."
    actions={<button className="primary" disabled={busy} onClick={()=>void add()}><Plus size={16}/>Add {MANY[kind].toLowerCase().slice(0,-1)}</button>}>
    <div className="bar filterbar"><div className="pick" role="group" aria-label="Kind">{CARDS.map(([k])=><button type="button" key={k} aria-pressed={kind===k} onClick={()=>setKind(k)}>{MANY[k]}<b>{all.filter(c=>c.kind===k).length}</b></button>)}</div>
      <input type="search" aria-label="Find in the library" placeholder="Find" value={find} onChange={e=>setFind(e.target.value)}/></div>
    {removed&&<div role="status" className="alert good"><span>{removed.name} was removed.</span><button onClick={()=>void back(removed)}>Undo</button><button className="ghost" onClick={()=>setRemoved(undefined)}>Dismiss</button></div>}
    {list.error&&<p className="note">{list.error}</p>}
    {list.value&&!shown.length&&<div className="panel offline"><h2>{find?"Nothing found":`No ${MANY[kind].toLowerCase()} yet`}</h2><p>{find?"Try another word.":"Add one here, or save one from a film."}</p></div>}
    <div className="cards">{shown.map(c=><button className="card person" key={c.id} onClick={()=>setOpen(c.id)}><span className="cover">{c.sheet?<img alt="" loading="lazy" src={pictureOf(c.sheet)}/>:<span>No picture yet</span>}</span><strong>{c.name}</strong><small>{c.look||c.clothing||"No description yet"}</small></button>)}</div>
    {now&&<Edit key={now.id} c={now} close={()=>setOpen("")} changed={list.again} remove={()=>void remove(now)} tell={tell} go={go}/>}
  </Page>;
}

function Edit({c,close,changed,remove,tell,go}:{c:LibraryPerson;close:()=>void;changed:()=>void;remove:()=>void;tell:(e:unknown)=>void;go:Go}){
  const [sure,ask]=useState(false),[film,setFilm]=useState(""),[note,setNote]=useState("");
  const films=useLoad(()=>optional<Summary[]>("/projects",[]),[]);
  // One change at a time, so a slow answer never brings back an older text.
  const line=useRef<Promise<unknown>>(Promise.resolve());
  const put=(patch:Partial<LibraryPerson>)=>{
    const work=line.current.catch(()=>{}).then(()=>api("/characters/"+c.id,"PUT",patch));
    line.current=work;
    return work.then(changed);
  };
  const field=(key:"look"|"hair"|"face"|"clothing"|"body",label:string,max:number,placeholder:string,rows?:number)=><Draft label={label} value={c[key]||""} max={max} rows={rows} placeholder={placeholder} save={v=>put({[key]:v})}/>;
  const copy=async()=>{try{const r=await api<{skipped?:{name?:string;reason?:string}[]}>(`/projects/${film}/library`,"POST",{ids:[c.id]});setNote(r.skipped?.length?r.skipped[0].reason||"It was not added.":"Copied into the film.")}catch(e){setNote(words(e))}};
  return <Dialog title={c.name} close={close} full><div className="detail"><div className="gallery"><div className="sheet big">{c.sheet?<img alt={"Main picture of "+c.name} src={pictureOf(c.sheet)}/>:<span>No picture yet</span>}</div>
      <FileButton label={c.sheet?"Replace the main picture":"Use my picture"} accept={PICTURES} onFile={async file=>{
        try{const data=new FormData();data.append("file",file);await put({sheet:(await api<{key:string}>("/characters/sheet","POST",data)).key})}catch(e){tell(e);close()}
      }}/>
      {!!c.views?.length&&<div className="views-grid">{c.views.map((v,i)=><figure key={v.asset+i}><img alt="" loading="lazy" src={pictureOf(v.asset)}/><figcaption>{[VIEWS[v.view]||v.view,v.expression].filter(Boolean).join(", ")}</figcaption><button type="button" className="ghost" aria-label={`Remove view ${i+1}`} onClick={()=>void put({views:c.views.filter((_,j)=>j!==i)}).catch(tell)}><X size={12}/></button></figure>)}</div>}</div>
    <div className="facts"><Draft label="Name" value={c.name} max={60} required save={name=>put({name})}/>
      <Select label="Kind" value={c.kind} items={CARDS} onChange={kind=>void put({kind}).catch(tell)}/>
      {field("look",c.kind==="character"?"Overall look":"Description",600,c.kind==="character"?"Round head, big eyes, thin ink lines.":"A small harbour at dusk with three wooden boats.",3)}
      {c.kind==="character"&&<><div className="pair">{field("hair","Hair",160,"Messy black hair")}{field("face","Face",160,"Freckles, thick eyebrows")}</div>
        {field("clothing","Clothing",240,"Ochre tunic, teal belt")}{field("body","Body",160,"Tall and thin")}</>}
      <Colours label="Colours" value={c.palette||[]} max={8} onChange={palette=>void put({palette}).catch(tell)}/>
      <div className="bar"><select aria-label="Copy into a film" value={film} onChange={e=>{setFilm(e.target.value);setNote("")}}><option value="">Copy into a film…</option>{films.value?.map(f=><option key={f.id} value={f.id}>{f.title}</option>)}</select>
        <button disabled={!film} onClick={()=>void copy()}>Copy</button>{note&&<span role="status">{note}</span>}{note.startsWith("Copied")&&<button className="link" onClick={()=>go(film)}>Open the film</button>}</div>
      <button className="link danger" onClick={()=>ask(true)}><Trash2 size={13}/>Remove from the library</button></div></div>
    {sure&&<Confirm title={`Remove ${c.name}?`} text="Films that already have a copy keep it. You can undo this right after." yes="Remove" danger close={()=>ask(false)} go={remove}/>}
  </Dialog>;
}
