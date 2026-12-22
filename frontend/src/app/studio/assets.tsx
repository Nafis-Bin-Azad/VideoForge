"use client";
import {useState} from "react";
import {Heart} from "lucide-react";
import {api,Summary} from "./studio";
import {useLoad} from "./store";
import {Go,Page} from "./shell";
import {Results,useCatalog} from "./results";

const KIND=[["","Everything"],["picture","Pictures"],["clip","Clips"],["voice","Voice"],["music","Music"],["sound","Sounds"],["other","Other"]];
export default function Assets({go,tell}:{go:Go;tell:(e:unknown)=>void}){
  const catalog=useCatalog(),films=useLoad(()=>api<Summary[]>("/projects"),[]);
  const [q,set]=useState({kind:"",model:"",project:"",search:"",favorite:false,offset:0});
  // A new filter starts on the first page.
  const change=(p:Partial<typeof q>)=>set(old=>({...old,offset:0,...p}));
  const filtered=!!(q.kind||q.model||q.project||q.search||q.favorite);
  return <Page wide title="Asset library" note="Everything made or added on this computer, newest first.">
    <div className="bar filterbar"><input type="search" aria-label="Search descriptions" placeholder="Search descriptions" value={q.search} onChange={e=>change({search:e.target.value})}/>
      <div className="pick" role="group" aria-label="Kind">{KIND.map(([v,n])=><button type="button" key={v} aria-pressed={q.kind===v} onClick={()=>change({kind:v})}>{n}</button>)}</div>
      <select aria-label="Model" value={q.model} onChange={e=>change({model:e.target.value})}><option value="">Any model</option>{catalog.value?.models.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select>
      <select aria-label="Film" value={q.project} onChange={e=>change({project:e.target.value})}><option value="">Any film</option>{films.value?.map(f=><option key={f.id} value={f.id}>{f.title}</option>)}</select>
      <button type="button" aria-pressed={q.favorite} onClick={()=>change({favorite:!q.favorite})}><Heart size={13} fill={q.favorite?"currentColor":"none"}/>Favourites</button>
      {filtered&&<button type="button" className="ghost" onClick={()=>set({kind:"",model:"",project:"",search:"",favorite:false,offset:0})}>Clear</button>}</div>
    <Results compare query={q} setOffset={offset=>set(old=>({...old,offset}))} models={catalog.value?.models} go={go} tell={tell}
      empty={filtered?<p>Nothing matches these filters.</p>:<p>Nothing has been made yet. Start in the Picture studio or open a film.</p>}/>
  </Page>;
}
