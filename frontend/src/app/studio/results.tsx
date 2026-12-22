"use client";
import {memo,ReactNode,useDeferredValue,useEffect,useMemo,useRef,useState} from "react";
import {Film,Heart,Loader2,Music2} from "lucide-react";
import {ACTIONS,ago,api,assetUrl,busy,Catalog,Generation,Job,Model,Project,Receipt,Ref,secs,STATUS,Summary,ToolStill,video,words} from "./studio";
import {controlJob,useJobs,useLoad} from "./store";
import {carry,Go} from "./shell";
import {Confirm,CopyButton,Dialog,FileButton,Pager,PICTURES} from "./ui";

export const PAGE=60;
export type Source=Ref&{url:string;name?:string};
/** What the Picture studio and Video studio can be opened with. */
export type Start={prompt?:string;style?:string;people?:string[];model?:string;seed?:number|null;steps?:number|null;negative?:string;aspect?:string;size?:string;edit?:boolean;references?:Source[];start?:Source};

/** Loads a clip only when it comes near the screen. Pictures use the browser's own lazy loading. */
export function Clip({src}:{src:string}){
  const ref=useRef<HTMLVideoElement>(null);
  const [on,set]=useState(typeof IntersectionObserver==="undefined");
  useEffect(()=>{
    if(on||!ref.current)return;
    const o=new IntersectionObserver(x=>{if(x[0].isIntersecting)set(true)},{rootMargin:"300px"});
    o.observe(ref.current);
    return ()=>o.disconnect();
  },[on]);
  return <video ref={ref} muted preload="metadata" src={on?src:undefined}/>;
}
export const useCatalog=()=>useLoad(()=>api<Catalog>("/catalog"),[]);
export const modelName=(models:Model[]|undefined,id:string)=>models?.find(m=>m.id===id)?.name||id.replaceAll("_"," ")||"Your own file";

export type Query={kind?:string;model?:string;project?:string;search?:string;favorite?:boolean;offset?:number;limit?:number};
/** One page of results. It loads again whenever a job that can add to it moves on. */
export function useGenerations(q:Query){
  const jobs=useJobs(),search=useDeferredValue(q.search||"");
  const [slow,settle]=useState(search);
  useEffect(()=>{const t=setTimeout(()=>settle(search),250);return ()=>clearTimeout(t)},[search]);
  const url="/generations?"+new URLSearchParams(Object.entries({limit:PAGE,...q,search:slow}).filter(([,v])=>v!==undefined&&v!==""&&v!==false).map(([k,v])=>[k,String(v)]));
  const moved=jobs.slice(0,8).map(j=>j.id+j.status+(j.status==="running"?j.progress:"")).join();
  return useLoad(()=>api<{total:number;items:Generation[]}>(url),[url,moved]);
}
export const favourite=(g:Generation)=>api<Generation>("/generations/"+g.id,"PATCH",{favorite:!g.favorite});
export const hide=(g:Generation)=>api("/generations/"+g.id,"DELETE");

/** Prompts from one film open with the same style. This gives each picture the words that tell it from the others. */
export function briefs(items:{prompt:string}[]=[]){
  const split=(p:string)=>p.replace(/^[\s\S]*?(?:The picture shows this scene|The one change): /,"").replace(/ Correct these problems: [\s\S]*$/,"").replace(/(\bthe \w+) from image \d+(?: \((?:[^()]|\([^()]*\))*\))?/g,"$1").split(/(?<=[.!?])\s+/).filter(Boolean);
  // A style is a list. The engine leaves words out of it when nobody is in the picture, so its start decides.
  const listed=(s:string)=>s.split(",").length>3,key=(s:string)=>listed(s)?s.split(",")[0]:s,seen=new Map<string,number>();
  for(const p of new Set(items.map(i=>split(i.prompt).join("\n"))))for(const k of new Set(p.split("\n").map(key)))seen.set(k,(seen.get(k)||0)+1);
  const shared=(s:string)=>(seen.get(key(s))||0)>1,count=(s:string)=>/^(?:Only one character in the whole picture|\d+ different characters), .*drawn once\.$/.test(s);
  return (prompt:string)=>{
    const all=split(prompt),own=all.findIndex(s=>!shared(s)&&!count(s));
    return all.slice(own>=0?own:Math.max(0,all.findIndex(s=>!(shared(s)&&listed(s))&&!count(s)))).join(" ");
  };
}

const Tile=memo(function Tile({g,text,name,picked,toggle,open,like}:{g:Generation;text:string;name:string;picked?:boolean;toggle?:(g:Generation)=>void;open:(g:Generation)=>void;like:(g:Generation)=>void}){
  const sound=["voice","music","sound"].includes(g.kind);
  return <div className="tile" data-picked={picked||undefined}>
    <button type="button" className="open" aria-label={`Open ${g.kind}. ${text||name}`} title={g.prompt||undefined} onClick={()=>open(g)}>
      <span className="thumb">{sound?<Music2 size={26}/>:video(g.asset)?<><Clip src={g.url+"#t=0.1"}/><i className="badge"><Film size={11}/>Clip</i></>:<img alt="" loading="lazy" decoding="async" src={g.url}/>}</span>
      <span className="line">{text||"No description"}</span><small>{name} · {ago(g.created)}</small></button>
    {toggle&&<label className="tick" title="Choose for comparison"><input type="checkbox" aria-label="Choose for comparison" checked={!!picked} onChange={()=>toggle(g)}/></label>}
    <button type="button" className="like ghost" aria-pressed={g.favorite} aria-label="Favourite" title="Favourite" onClick={()=>like(g)}><Heart size={14} fill={g.favorite?"currentColor":"none"}/></button>
  </div>;
});

/** A page of results with opening, favourites, comparison and paging. */
export function Results({query,setOffset,models,go,tell,use,compare,empty}:{query:Query;setOffset:(n:number)=>void;models?:Model[];go:Go;tell:(e:unknown)=>void;use?:(s:Start)=>void;compare?:boolean;empty:ReactNode}){
  const list=useGenerations(query);
  const [openId,open]=useState<Generation>();
  const [chosen,choose]=useState<Generation[]>([]);
  const [side,setSide]=useState(false);
  const act=useMemo(()=>({
    toggle:(g:Generation)=>choose(l=>l.some(x=>x.id===g.id)?l.filter(x=>x.id!==g.id):[...l,g].slice(-4)),
    like:(g:Generation)=>void favourite(g).then(()=>again.current(),tell),
    open:(g:Generation)=>open(g),
  }),[tell]);
  const items=list.value?.items,brief=useMemo(()=>briefs(items),[items]);
  const again=useRef(list.again);
  again.current=list.again;
  const now=openId&&(list.value?.items.find(g=>g.id===openId.id)||openId);
  if(list.error&&!list.value)return <p className="none">{list.error}</p>;
  if(!list.value)return <p className="none">Loading…</p>;
  return <>
    {compare&&chosen.length>0&&<div className="bar choice" role="toolbar" aria-label="Comparison"><strong>{chosen.length} chosen</strong><span>{chosen.length<2?"Choose one more to compare.":"Up to four can be compared."}</span><div className="spacer"/>
      <button type="button" onClick={()=>choose([])}>Clear</button><button type="button" className="primary" disabled={chosen.length<2} onClick={()=>setSide(true)}>Compare side by side</button></div>}
    {!list.value.items.length&&<div className="none">{empty}</div>}
    <div className="tiles">{list.value.items.map(g=><Tile key={g.id} g={g} text={brief(g.prompt)} name={modelName(models,g.model)} picked={chosen.some(x=>x.id===g.id)} toggle={compare?act.toggle:undefined} open={act.open} like={act.like}/>)}</div>
    <Pager at={query.offset||0} size={query.limit||PAGE} total={list.value.total} go={setOffset}/>
    {now&&<Detail g={now} name={brief(now.prompt)} models={models} go={go} tell={tell} use={use} close={()=>open(undefined)} changed={list.again}/>}
    {side&&<Compare items={chosen} models={models} close={()=>setSide(false)}/>}
  </>;
}

const SKIP=new Set(["prompt","output_filename","seed","resolution","image_mode"]);
/** The settings a result was made with, from its receipt. */
function useMade(g:Ref){
  return useLoad(()=>api<Receipt>(`/projects/${g.project}/receipts/${g.asset}`).then(r=>r.source as Record<string,unknown>&{settings?:Record<string,unknown>}),[g.asset]);
}
export const shape=(w:number,h:number)=>([["16:9",16/9],["9:16",9/16],["1:1",1],["4:3",4/3]] as [string,number][]).reduce((a,b)=>Math.abs(b[1]-w/(h||1))<Math.abs(a[1]-w/(h||1))?b:a)[0];
const sizeOf=(w:number,h:number)=>w*h<650000?"draft":w*h<1.25e6?"standard":"large";

export function Media({g}:{g:Generation}){
  if(["voice","music","sound"].includes(g.kind))return <audio controls src={g.url}/>;
  return video(g.asset)?<video controls loop src={g.url}/>:<img src={g.url} alt={g.prompt||"Result"}/>;
}
export function Detail({g,name,models,go,tell,use,close,changed}:{g:Generation;name:string;models?:Model[];go:Go;tell:(e:unknown)=>void;use?:(s:Start)=>void;close:()=>void;changed:()=>void}){
  const made=useMade(g);
  const [adding,add]=useState(false),[hiding,ask]=useState(false);
  const still=g.kind==="picture"&&!video(g.asset),clip=video(g.asset),self:Source={project:g.project,asset:g.asset,url:g.url,name:name.slice(0,40)};
  const settings=made.value?.settings||{};
  const send=(to:string,s:Start)=>{close();if(use&&to==="here")use(s);else{carry.value=s;go(to==="here"?clip?"videos":"pictures":to)}};
  const again=():Start=>({prompt:g.prompt,style:"",people:[],references:[],model:models?.some(m=>m.id===g.model&&m.ready)?g.model:"auto",seed:g.seed,steps:Number(settings.num_inference_steps)||null,negative:String(settings.negative_prompt||""),
    ...(g.width?{aspect:shape(g.width,g.height),size:sizeOf(g.width,g.height)}:{})});
  const rows:[string,ReactNode][]=[["Model",modelName(models,g.model)],["Why this model",g.reason],["Seed",g.seed],["Size",g.width?`${g.width} × ${g.height}`:""],["Time taken",g.seconds?secs(g.seconds):""],["Made",ago(g.created)]];
  return <Dialog title={{picture:"Picture",clip:"Clip",voice:"Voice",music:"Music",sound:"Sound"}[g.kind]||"File"} close={close} full>
    <div className="detail"><div className="stagebox"><Media g={g}/></div><div className="facts">
      <p className="prompt">{g.prompt||"No description"}</p>
      <div className="bar"><button type="button" className="primary" onClick={()=>add(true)}>Add to a film</button>
        <button type="button" aria-pressed={g.favorite} onClick={()=>void favourite(g).then(changed,tell)}><Heart size={13} fill={g.favorite?"currentColor":"none"}/>{g.favorite?"Favourite":"Add to favourites"}</button>
        {still&&<><button type="button" onClick={()=>send("here",{prompt:"",edit:true,references:[self]})}>Change this picture</button>
          <button type="button" onClick={()=>send("here",{references:[self]})}>Use as reference</button><button type="button" onClick={()=>send("videos",{start:self,prompt:""})}>Bring to life</button></>}
        {(still||clip)&&g.prompt&&<button type="button" onClick={()=>send("here",again())}>Use these settings again</button>}
        <a className="button" href={g.url} download={g.asset}>Download</a><CopyButton text={g.prompt} label="Copy text"/></div>
      <dl>{rows.filter(([,v])=>v!==""&&v!==null&&v!==undefined).map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <details><summary>Every setting</summary>{made.error?<p>{made.error}</p>:<dl>{Object.entries(settings).filter(([k,v])=>!SKIP.has(k)&&v!==""&&v!==null&&typeof v!=="object").map(([k,v])=><div key={k}><dt>{k.replaceAll("_"," ")}</dt><dd>{String(v)}</dd></div>)}</dl>}</details>
      <button type="button" className="link" onClick={()=>ask(true)}>Hide from the library</button></div></div>
    {adding&&<AddToFilm item={g} close={()=>add(false)} go={go} tell={tell}/>}
    {hiding&&<Confirm title="Hide this result?" text="It disappears from the lists and cannot be listed again from here. The file stays on this computer, and films that use it are not changed." yes="Hide" danger close={()=>ask(false)} go={()=>void hide(g).then(()=>{close();changed()},tell)}/>}
  </Dialog>;
}

/** Two to four results next to each other. Settings that are the same everywhere stay out of the way. */
export function Compare({items,models,close}:{items:Generation[];models?:Model[];close:()=>void}){
  const [all,setAll]=useState(false);
  const made=useLoad(()=>Promise.all(items.map(g=>api<Receipt>(`/projects/${g.project}/receipts/${g.asset}`).then(r=>(r.source as {settings?:Record<string,unknown>}).settings||{},()=>({})))),[items.map(g=>g.id).join()]);
  const base:[string,(g:Generation)=>unknown][]=[["Model",g=>modelName(models,g.model)],["Description",g=>g.prompt],["Seed",g=>g.seed],["Size",g=>g.width?`${g.width} × ${g.height}`:""],["Time taken",g=>g.seconds?secs(g.seconds):""]];
  const names=[...new Set((made.value||[]).flatMap(s=>Object.entries(s).filter(([k,v])=>!SKIP.has(k)&&typeof v!=="object").map(([k])=>k)))];
  const rows=[...base.map(([k,f])=>[k,items.map(g=>String(f(g)??""))] as const),...names.map(k=>[k.replaceAll("_"," "),(made.value as Record<string,unknown>[]).map(s=>String(s[k]??""))] as const)];
  const differs=(v:readonly string[])=>new Set(v).size>1,shown=rows.filter(([,v])=>all||differs(v));
  return <Dialog title="Side by side" close={close} full><div className="compare" style={{"--n":items.length} as React.CSSProperties}>
      {items.map((g,i)=><figure key={g.id}><Media g={g}/><figcaption>{i+1}. {modelName(models,g.model)}</figcaption></figure>)}</div>
    <label className="inline"><input type="checkbox" checked={all} onChange={e=>setAll(e.target.checked)}/>Also show settings that are the same</label>
    <div className="scrollx"><table className="difference"><thead><tr><th>Setting</th>{items.map((g,i)=><th key={g.id}>{i+1}</th>)}</tr></thead>
      <tbody>{shown.map(([k,v])=><tr key={k} data-differs={differs(v)||undefined}><th scope="row">{k}</th>{v.map((x,i)=><td key={i}>{x||"–"}</td>)}</tr>)}</tbody></table></div>
    {!shown.length&&<p>All settings are the same.</p>}</Dialog>;
}

/** Copies a result into a film, on its own or straight into a shot. */
export function AddToFilm({item,close,go,tell}:{item:Ref;close:()=>void;go:Go;tell:(e:unknown)=>void}){
  const films=useLoad(()=>api<Summary[]>("/projects"),[]);
  const [film,setFilm]=useState(""),[shot,setShot]=useState(""),[wait,setWait]=useState(false),[done,setDone]=useState(false),[error,setError]=useState("");
  const open=useLoad(()=>film?api<Project>("/projects/"+film):Promise.resolve(undefined),[film]);
  const sound=/\.(wav|mp3|m4a)$/.test(item.asset),shots=open.value?.id===film?open.value.cut.shots:[];
  const send=async()=>{
    setWait(true);setError("");
    try{await api(`/projects/${film}/attach`,"POST",{project:item.project,asset:item.asset,shot});setDone(true)}catch(e){setError(words(e))}finally{setWait(false)}
  };
  void tell;
  return <Dialog title="Add to a film" close={close}>
    {done?<><p>Added to {films.value?.find(f=>f.id===film)?.title}.</p><div className="bar"><div className="spacer"/><button type="button" onClick={close}>Stay here</button><button type="button" className="primary" onClick={()=>go(film)}>Open the film</button></div></>:
    <>{films.value?.length===0&&<p>There are no films yet. Make one on the Dashboard first.</p>}
      <label>Film<select value={film} onChange={e=>{setFilm(e.target.value);setShot("")}}><option value="">Choose a film…</option>{films.value?.map(f=><option key={f.id} value={f.id}>{f.title}</option>)}</select></label>
      {film&&!sound&&<label>Shot<select value={shot} onChange={e=>setShot(e.target.value)}><option value="">Only keep it with the film</option>{shots.map((s,i)=><option key={s.id} value={s.id} disabled={s.approved}>{i+1}. {(s.line||s.prompt||"Empty shot").slice(0,70)}{s.approved?" (approved)":""}</option>)}</select>
        <small>{shot?"It becomes the picture of this shot. The picture it has now is kept as an earlier version.":"You can choose it later in any shot of this film."}</small></label>}
      {sound&&<p>Music becomes the music of the film. Any other sound is kept with the film.</p>}
      {(error||films.error)&&<p role="alert" className="note">{error||films.error}</p>}
      <div className="bar"><div className="spacer"/><button type="button" onClick={close}>Cancel</button><button type="button" className="primary" disabled={!film||wait} onClick={()=>void send()}>{wait?"Adding…":"Add"}</button></div></>}</Dialog>;
}

/** Choose a picture from everything made so far, from one film, or from this computer. */
export function AssetPicker({title,close,pick,tell,kind="picture",film}:{title:string;close:()=>void;pick:(s:Source)=>void;tell:(e:unknown)=>void;kind?:string;film?:string}){
  const [search,setSearch]=useState(""),[project,setProject]=useState(film||""),[favorite,setFavorite]=useState(false),[offset,setOffset]=useState(0);
  const films=useLoad(()=>api<Summary[]>("/projects"),[]);
  const list=useGenerations({kind,search,project,favorite,offset,limit:24}),items=list.value?.items,brief=useMemo(()=>briefs(items),[items]);
  return <Dialog title={title} close={close} wide>
    <div className="bar"><input type="search" aria-label="Search" placeholder="Search descriptions" value={search} onChange={e=>{setSearch(e.target.value);setOffset(0)}}/>
      <select aria-label="Film" value={project} onChange={e=>{setProject(e.target.value);setOffset(0)}}><option value="">Everything</option>{films.value?.map(f=><option key={f.id} value={f.id}>{f.title}</option>)}</select>
      <label className="inline"><input type="checkbox" checked={favorite} onChange={e=>{setFavorite(e.target.checked);setOffset(0)}}/>Favourites</label><div className="spacer"/>
      {kind==="picture"&&<FileButton label="From this computer" accept={PICTURES} onFile={async f=>{try{pick(await uploadStill(f));close()}catch(e){tell(e);close()}}}/>}</div>
    {list.error&&<p>{list.error}</p>}{list.value?.items.length===0&&<p className="none">Nothing found.</p>}
    <div className="tiles small">{list.value?.items.map(g=><button type="button" className="choose" key={g.id} aria-label={brief(g.prompt)||"Picture"} title={g.prompt} onClick={()=>{pick({project:g.project,asset:g.asset,url:g.url,name:brief(g.prompt).slice(0,40)});close()}}>{video(g.asset)?<Clip src={g.url+"#t=0.1"}/>:<img alt="" loading="lazy" src={g.url}/>}</button>)}</div>
    <Pager at={offset} size={24} total={list.value?.total||0} go={setOffset}/></Dialog>;
}
export async function uploadStill(file:File):Promise<Source>{
  const data=new FormData();
  data.append("file",file);
  const r=await api<ToolStill>("/tools/upload","POST",data);
  return {project:r.project,asset:r.key,url:r.url||assetUrl({project:r.project,asset:r.key}),name:file.name};
}

/** The jobs of one kind that are still open, or that just failed. */
export function JobStrip({actions,go,tell}:{actions:string[];go:Go;tell:(e:unknown)=>void}){
  const jobs=useJobs(),[gone,drop]=useState<string[]>([]),since=useRef(new Set<string>());
  jobs.filter(busy).forEach(j=>since.current.add(j.id));
  const shown=jobs.filter(j=>actions.includes(j.action)&&!gone.includes(j.id)&&(busy(j)||j.status==="paused"||(j.status==="failed"||j.status==="completed"&&/gaps/.test(j.message))&&since.current.has(j.id)));
  if(!shown.length)return null;
  return <div className="strip" aria-live="polite">{shown.slice(0,4).map(j=><JobRow key={j.id} j={j} tell={tell}>{!busy(j)&&j.status!=="paused"&&<button type="button" className="ghost" onClick={()=>drop(l=>[...l,j.id])}>Hide</button>}</JobRow>)}
    {shown.length>4&&<button type="button" className="link" onClick={()=>go("queue")}>{shown.length-4} more in the queue</button>}</div>;
}
export function JobRow({j,tell,title,children}:{j:Job;tell:(e:unknown)=>void;title?:ReactNode;children?:ReactNode}){
  const on=busy(j),cloud=j.action.startsWith("cloud_");
  const [wait,setWait]=useState(false);
  const act=(op:string)=>{setWait(true);void controlJob(j.id,op).catch(tell).finally(()=>setWait(false))};
  return <div className="jobrow" data-state={j.status}>
    <div><b>{ACTIONS[j.action]||j.action}</b>{title}<span>{STATUS[j.status]||j.status}{j.message&&j.message!=="Complete"&&j.message!==STATUS[j.status]?" · "+j.message:""}</span></div>
    {on&&<span className="going"><progress aria-label="Progress" max={100} value={j.progress}/>{j.status==="running"?j.progress+"%":<Loader2 size={12} aria-hidden/>}</span>}
    <div className="bar">{["queued","running"].includes(j.status)&&!cloud&&<button type="button" disabled={wait} onClick={()=>act("pause")}>Pause</button>}
      {j.status==="paused"&&<button type="button" className="primary" disabled={wait} onClick={()=>act("resume")}>Resume</button>}
      {(["running","queued","pausing","paused"].includes(j.status)&&(!cloud||j.status==="queued"))&&<button type="button" disabled={wait} onClick={()=>act("cancel")}>Cancel</button>}
      {["failed","cancelled","interrupted"].includes(j.status)&&!cloud&&<button type="button" disabled={wait} onClick={()=>act("retry")}>Try again</button>}{children}</div></div>;
}
