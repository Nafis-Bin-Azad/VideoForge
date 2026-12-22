"use client";
import {useEffect,useMemo,useRef,useState} from "react";
import {Dices,Lock,LockOpen,Plus,X} from "lucide-react";
import {Choice,LibraryPerson,Model,optional,PictureSpec,secs} from "./studio";
import {submit,useLoad} from "./store";
import {Go,Page,take} from "./shell";
import {AssetPicker,JobStrip,Results,Source,Start,useCatalog} from "./results";
import {Pick,Tick} from "./ui";

const ASPECT:Choice[]=[["16:9","Wide 16:9"],["9:16","Tall 9:16"],["1:1","Square"],["4:3","4:3"]],SIZE:Choice[]=[["draft","Draft"],["standard","Standard"],["large","Large"]];
const WAYS:Choice[]=[["one","One"],["many","Several"],["json","JSON list"]];
export const LIMIT=200;
/** Values kept for this browser tab, so leaving the page loses nothing. */
export function useKept<T extends object>(key:string,first:T){
  const [value,set]=useState<T>(first),[ready,go]=useState(false);
  useEffect(()=>{try{const old=sessionStorage.getItem(key);if(old)set(v=>({...v,...JSON.parse(old)}))}catch{/* A damaged note is not worth a message. */}go(true)},[key]);
  useEffect(()=>{if(ready)try{sessionStorage.setItem(key,JSON.stringify(value))}catch{/* Private windows may refuse. */}},[key,value,ready]);
  return [value,(p:Partial<T>)=>set(v=>({...v,...p}))] as const;
}
/** A pasted list: plain texts or objects with a prompt. Every problem names its line. */
export function readList(text:string):Partial<PictureSpec>[]{
  let data:unknown;
  try{data=JSON.parse(text)}catch(e){throw new Error("This is not valid JSON. "+(e instanceof Error?e.message:""))}
  const list=Array.isArray(data)?data:(data as {items?:unknown[]})?.items;
  if(!Array.isArray(list)||!list.length)throw new Error("Paste a list, for example [{\"prompt\":\"A red umbrella\"}].");
  if(list.length>LIMIT)throw new Error(`This list has ${list.length} pictures. Send at most ${LIMIT} at once.`);
  return list.map((x,i)=>{
    const item=typeof x==="string"?{prompt:x}:x as Partial<PictureSpec>;
    if(!item||typeof item!=="object"||typeof item.prompt!=="string"||!item.prompt.trim())throw new Error(`Entry ${i+1} has no prompt.`);
    return item;
  });
}
export function ModelSelect({label,value,models,onChange,none}:{label:string;value:string;models?:Model[];onChange:(v:string)=>void;none?:Choice}){
  const found=models?.find(m=>m.id===value);
  return <label>{label}<select value={value} onChange={e=>onChange(e.target.value)}>{none&&<option value={none[0]}>{none[1]}</option>}<option value="auto">Automatic: best model for each {models?.[0]?.kind==="video"?"clip":"picture"}</option>
      {models?.map(m=><option key={m.id} value={m.id} disabled={!m.ready}>{m.name}{m.ready?"":" (not ready)"}</option>)}{value&&value!=="auto"&&!found&&<option value={value}>{value.replaceAll("_"," ")}</option>}</select>
    {found&&<small>{found.best_for}{!found.ready&&found.reason?" "+found.reason:""}</small>}</label>;
}
/** The number that decides the variation. Locked, the same settings give the same result. */
export function Seed({value,onChange}:{value:number|null;onChange:(v:number|null)=>void}){
  const locked=value!==null;
  return <div className="field"><span>Variation number</span><div className="bar tight"><input type="number" aria-label="Variation number" min={0} max={4294967295} disabled={!locked} value={value??""} placeholder="New every time" onChange={e=>{const n=Math.round(+e.target.value);if(e.target.value&&n>=0&&n<=4294967295)onChange(n)}}/>
    <button type="button" aria-pressed={locked} title={locked?"Use a new number every time":"Keep the same number"} onClick={()=>onChange(locked?null:Math.floor(Math.random()*1e8))}>{locked?<Lock size={13}/>:<LockOpen size={13}/>}{locked?"Locked":"Lock"}</button>
    {locked&&<button type="button" aria-label="Another number" title="Another number" onClick={()=>onChange(Math.floor(Math.random()*1e8))}><Dices size={13}/></button>}</div></div>;
}
export function Thumb({s,remove,label}:{s:Source;remove:()=>void;label:string}){
  return <span className="ref"><img src={s.url} alt={s.name||label}/><button type="button" aria-label={"Remove "+label} onClick={remove}><X size={11}/></button></span>;
}
const FIRST={prompt:"",many:"",json:"",way:"one",model:"auto",also:[] as string[],aspect:"16:9",size:"standard",seed:null as number|null,steps:null as number|null,negative:"",style:"",count:1,edit:false,references:[] as Source[],people:[] as string[]};
type Form=typeof FIRST;
/** The model Automatic takes, in the engine's own order, so the time shown belongs to it. */
export function automatic(i:PictureSpec,models:Model[]){
  const has=(id:string)=>models.some(m=>m.id===id&&m.ready&&m.fits);
  return i.negative&&!i.references?.length&&!i.character_ids?.length&&has("z_image_base")?"z_image_base":has("flux3_klein")?"flux3_klein":"flux2_klein_4b";
}

/** One request for every prompt, model and variation. */
export function build(f:Form,models:Model[]=[]):PictureSpec[]{
  const list:Partial<PictureSpec>[]=f.way==="json"&&!f.edit?readList(f.json):f.way==="many"&&!f.edit?f.many.split("\n").map(p=>p.trim()).filter(Boolean).map(prompt=>({prompt})):f.prompt.trim()?[{prompt:f.prompt.trim()}]:[];
  const use=[f.model,...f.also.filter(m=>m!==f.model)];
  return list.flatMap(item=>(item.model?[item.model]:use).flatMap(id=>Array.from({length:f.count},(_,i)=>{
    const m=models.find(x=>x.id===id);
    return {aspect:f.aspect,size:f.size,style:f.style,...item,prompt:item.prompt!,model:id,seed:item.seed??(f.seed===null?null:(f.seed+i)%4294967296),steps:item.steps??f.steps,
      negative:item.negative??(!m||m.negative?f.negative:""),references:item.references??f.references.map(({project,asset})=>({project,asset})),character_ids:item.character_ids??f.people,edit:item.edit??f.edit};
  })));
}

export default function Pictures({go,tell}:{go:Go;tell:(e:unknown)=>void}){
  const catalog=useCatalog(),library=useLoad(()=>optional<LibraryPerson[]>("/characters",[]),[]);
  const models=catalog.value?.models,images=useMemo(()=>models?.filter(m=>m.kind==="image"),[models]);
  const [f,change]=useKept("vf-pictures",FIRST);
  const [picking,pick]=useState(false),[wait,setWait]=useState(false),[error,setError]=useState(""),[offset,setOffset]=useState(0),[mine,setMine]=useState("");
  const box=useRef<HTMLTextAreaElement>(null);
  const use=(s:Start)=>{const {start,...rest}=s;void start;change({edit:false,...rest,way:"one",also:[],count:1});scrollTo?.({top:0,behavior:"smooth"});box.current?.focus()};
  // Runs once: a picture or settings sent here from another place.
  useEffect(()=>{const given=take<Start>();if(given)use(given)},[]); // eslint-disable-line react-hooks/exhaustive-deps
  const chosen=images?.find(m=>m.id===f.model),canNegative=chosen?chosen.negative:images?.some(m=>m.ready&&m.negative),most=chosen?.max_refs??10;
  const {items,problem}=useMemo(()=>{try{return {items:build(f,images),problem:""}}catch(e){return {items:[] as PictureSpec[],problem:f.json.trim()?(e as Error).message:""}}},[f,images]);
  const over=items.length>LIMIT,known=items.map(i=>images?.find(m=>m.id===(i.model==="auto"?automatic(i,images):i.model))?.measured?.median_seconds),time=known.length&&known.every(x=>x!==undefined)?known.reduce<number>((n,x)=>n+x!,0):0;
  const send=async()=>{
    setWait(true);setError("");
    try{await submit("/generate/pictures",{items});setOffset(0)}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setWait(false)}
  };
  const editing=f.edit;
  return <Page wide title="Picture studio" note="Make single pictures, try ideas on several models and reuse what works. Everything runs through the queue on this computer.">
    <div className="maker"><form className="panel controls" onSubmit={e=>{e.preventDefault();if(items.length&&!over&&!wait)void send()}}>
      <Pick label="What to do" value={editing?"edit":"new"} items={[["new","New picture"],["edit","Change a picture"]]} onChange={v=>change({edit:v==="edit"})}/>
      {editing&&!f.references.length&&<p className="note">Choose the picture to change first.</p>}
      {!editing&&<Pick label="How many ideas" value={f.way} items={WAYS} onChange={way=>change({way})}/>}
      {editing||f.way==="one"?<label>{editing?"What should change":"What the picture shows"}<textarea ref={box} rows={5} maxLength={4000} value={f.prompt} placeholder={editing?"Make the umbrella red. Keep everything else.":"A stick figure holds up one shoe on a warm paper street."} onChange={e=>change({prompt:e.target.value})}/></label>:
        f.way==="many"?<label>One idea per line<textarea rows={7} value={f.many} placeholder={"A fox under a lamp\nThe same street in the rain"} onChange={e=>change({many:e.target.value})}/></label>:
        <label>List of pictures<textarea className="code" rows={8} spellCheck={false} value={f.json} placeholder={'[{"prompt":"A fox under a lamp","aspect":"1:1"},\n {"prompt":"A quiet street","seed":7}]'} onChange={e=>change({json:e.target.value})}/><small>Anything left out uses the settings below.</small></label>}
      {problem&&<p className="note" role="alert">{problem}</p>}
      <div className="field"><span>{editing?"Picture to change, then references":"References"}</span><div className="refs">{f.references.map((r,i)=><Thumb key={r.asset+i} s={r} label={`reference ${i+1}`} remove={()=>change({references:f.references.filter((_,j)=>j!==i)})}/>)}
        <button type="button" className="add" aria-label={editing&&!f.references.length?"Choose the picture to change":"Add a reference"} disabled={f.references.length>=most} onClick={()=>pick(true)}><Plus size={16}/></button></div>
        <small>{most?`The picture follows their people, objects or style. ${chosen?`Up to ${most} with this model.`:""}`:"This model does not use references."}</small></div>
      {!!library.value?.length&&<div className="field"><span>From the character library</span><div className="chips" role="group" aria-label="From the character library">{library.value.map(c=><button type="button" key={c.id} aria-pressed={f.people.includes(c.id)} onClick={()=>change({people:f.people.includes(c.id)?f.people.filter(x=>x!==c.id):[...f.people,c.id].slice(0,10)})}>{c.sheet&&<img alt="" src={"/api/studio/library/media/"+c.sheet}/>}{c.name}</button>)}</div></div>}
      <ModelSelect label="Model" value={f.model} models={images} onChange={model=>change({model})}/>
      <Pick label="Shape" value={f.aspect} items={ASPECT} onChange={aspect=>change({aspect})}/>
      <Pick label="Size" value={f.size} items={SIZE} onChange={size=>change({size})}/>
      <Seed value={f.seed} onChange={seed=>change({seed})}/>
      <Pick label="Variations of each" value={String(f.count)} items={["1","2","4","8"].map(n=>[n,n])} onChange={n=>change({count:+n})}/>
      <details><summary>Try the same on other models</summary><div className="checks">{images?.filter(m=>m.ready&&m.id!==f.model).map(m=><Tick key={m.id} label={m.name} value={f.also.includes(m.id)} onChange={on=>change({also:on?[...f.also,m.id]:f.also.filter(x=>x!==m.id)})}/>)}</div>{!images?.some(m=>m.ready&&m.id!==f.model)&&<p>No other picture model is ready.</p>}</details>
      <details><summary>Advanced</summary>
        <label>Style<textarea rows={2} maxLength={2000} value={f.style} placeholder="Ink lines on warm paper, flat colours" onChange={e=>change({style:e.target.value})}/><small>Added to every description. Without it only your own words decide the look.</small></label>
        {canNegative&&<label>Leave out of the picture<input maxLength={1000} value={f.negative} placeholder="text, watermark" onChange={e=>change({negative:e.target.value})}/>{f.model==="auto"&&<small>Automatic then picks a model that supports this. It is slower.</small>}</label>}
        <label>Steps<input type="number" min={1} max={60} value={f.steps??""} placeholder={chosen?.steps?`${chosen.steps} (recommended)`:"Recommended"} onChange={e=>{const n=Math.round(+e.target.value);change({steps:n>=1&&n<=60?n:null})}}/></label></details>
      {error&&<p className="note" role="alert">{error}</p>}
      <div className="submit"><button className="primary big" disabled={wait||over||!items.length||editing&&!f.references.length}>{wait?"Sending…":items.length>1?`Make ${items.length} pictures`:editing?"Change the picture":"Make the picture"}</button>
        <small>{over?`At most ${LIMIT} at once.`:time?`About ${secs(time)}, measured on this PC`:items.length?"No time measured yet":""}</small></div>
    </form>
    <section className="made"><JobStrip actions={["picture"]} go={go} tell={tell}/>
      <div className="bar"><h2>Results</h2><div className="spacer"/><select aria-label="Which results" value={mine} onChange={e=>{setMine(e.target.value);setOffset(0)}}><option value="">All pictures</option><option value="fav">Favourites</option></select></div>
      <Results compare query={{kind:"picture",favorite:mine==="fav",offset}} setOffset={setOffset} models={models} go={go} tell={tell} use={use} empty={<p>Pictures appear here as soon as they are made. Tick two to four of them to compare.</p>}/></section></div>
    {picking&&<AssetPicker title={editing&&!f.references.length?"Picture to change":"Add a reference"} close={()=>pick(false)} tell={tell} pick={s=>change({references:[...f.references,s]})}/>}
  </Page>;
}

