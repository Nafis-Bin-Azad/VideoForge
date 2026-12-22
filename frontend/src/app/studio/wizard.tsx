"use client";
import {useEffect,useState} from "react";
import {Check} from "lucide-react";
import {api,ApiError,ASPECTS,Assistant,Catalog,Character,Cut,LibraryPerson,MODES,optional,person,Preset,Project,shot,uid,voiceFor,voicesOf,words} from "./studio";
import {useLoad} from "./store";
import {Num,Select,Tick} from "./ui";

/** Presets share their cast ids, and every project needs its own. */
export function fromPreset(cut:Partial<Cut>):Partial<Cut>{
  const cast=(cut.cast||[]).map(c=>({...c,id:uid()})),ids=new Map((cut.cast||[]).map((c,i)=>[c.id,cast[i].id]));
  return {...cut,cast,
    ...(cut.shots?{shots:cut.shots.map(s=>({...s,id:uid(),cast:(s.cast||[]).flatMap(c=>ids.get(c)??[])}))}:{})};
}
export const sentences=(text:string)=>text.split(/\n+/).flatMap(p=>p.match(/[^.!?]+(?:[.!?]+["'”’)]*|$)/g)||[]).map(x=>x.trim()).filter(Boolean);
export async function splitScript(text:string){
  try{return (await api<{lines:string[]}>("/split","POST",{text})).lines}
  catch(e){if(e instanceof ApiError&&(e.status===404||e.status===405))return sentences(text);throw e}
}
export function duration(seconds:number){
  const m=Math.max(1,Math.round(seconds/60));
  return m<60?`${m} min`:`${Math.floor(m/60)} h${m%60?` ${m%60} min`:""}`;
}
export const writerName=(id:string)=>({claude:"Claude",codex:"Codex",openrouter:"OpenRouter",gemini:"Gemini",groq:"Groq"}[id]||"This computer (Ollama)");
/** Writers that can actually run here. Ollama is always offered. */
export function writers(list:Assistant[]=[]){
  return ["ollama","openrouter","gemini","groq","claude","codex"].map(id=>({id,name:writerName(id),info:list.find(a=>a.id===id)}))
    .filter(w=>w.id==="ollama"||w.info?.installed);
}

const CASTS:[string,string,string][]=[
  ["invent","Invent from the story","The writer proposes only the people this film needs."],
  ["none","Start with none","Crowds, places and objects stay themselves."],
  ["manual","Add now","Type the people you already know."],
  ["library","Pick from the library","Copy saved characters into this film."],
];

export default function Wizard({cancel,created,tell}:{cancel:()=>void;created:(p:Project,start:boolean)=>void;tell:(e:unknown)=>void}){
  const presets=useLoad(()=>optional<Preset[]>("/presets",[]),[]);
  const assistants=useLoad(()=>optional<Assistant[]>("/assistants",[]),[]);
  const library=useLoad(()=>optional<LibraryPerson[]>("/characters",[]),[]);
  const catalog=useLoad(()=>optional<Catalog|undefined>("/catalog",undefined),[]);
  const timed=catalog.value?.models.find(m=>m.kind==="image"&&m.ready&&m.measured)?.measured?.median_seconds,each=timed||8;
  const [preset,setPreset]=useState<Preset>();
  const [title,setTitle]=useState("");
  const [script,setScript]=useState("");
  const [sources,setSources]=useState("");
  const [castPlan,setCastPlan]=useState("invent");
  const [people,setPeople]=useState<Character[]>([]);
  const [picked,setPicked]=useState<string[]>([]);
  const [set,put]=useState({minutes:1.5,pictures:24,voice:"am_michael",aspect:"16:9",writer:"ollama",mode:"guided",online_research:false,performance:"balanced"});
  const [wait,setWait]=useState(false);
  const change=(p:Partial<typeof set>)=>put(s=>({...s,...p}));
  const pick=(p:Preset)=>{
    setPreset(p);
    const c=p.cut;
    change({minutes:Math.max(.5,Math.round((c.target_seconds??set.minutes*60)/30)/2),pictures:c.target_shots??set.pictures,
      voice:voiceFor(c.voice_engine,c.voice,set.voice),aspect:c.aspect??set.aspect,
      writer:c.writer??set.writer,mode:c.mode??set.mode});
    setCastPlan(c.cast_plan||(c.cast?.length?"manual":"invent"));
    setPeople((c.cast||[]).map(x=>({...x,id:uid()})));
  };
  useEffect(()=>{if(presets.value?.[0])pick(presets.value[0])},[presets.value]); // eslint-disable-line react-hooks/exhaustive-deps
  const pictures=script.trim()?Math.max(1,sentences(script).length):set.pictures;
  const cloud=set.writer!=="ollama",empty=!sources.trim()&&!set.online_research&&!script.trim();
  const addPerson=()=>setPeople(list=>[...list,person("Character "+(list.length+1))]);
  const make=async(start:boolean)=>{
    setWait(true);
    try{
      const {minutes,pictures:count,performance,...rest}=set;
      const lines=script.trim()?await splitScript(script):[];
      const base=preset?fromPreset({...preset.cut,cast:[]}):{};
      const chosen=castPlan==="manual"?people.filter(c=>c.name.trim()):[];
      const project=await api<Project>("/projects","POST",{...base,...rest,...(catalog.value?{performance}:{}),title:title.trim(),sources,target_seconds:Math.round(minutes*60),target_shots:count,
        cast_plan:castPlan==="library"?"manual":castPlan,cast:chosen,
        ...(lines.length?{shots:lines.map(l=>shot(l))}:{})});
      if(castPlan==="library"&&picked.length){
        // The film exists now. A second try would make another one, so it opens either way and says what is missing.
        try{
          const {skipped=[]}=await api<{skipped?:{name:string;reason:string}[]}>("/projects/"+project.id+"/library","POST",{ids:picked});
          created(project,start);
          if(skipped.length)tell("Not copied into the film: "+skipped.map(x=>`${x.name} (${x.reason})`).join(", "));
        }catch(e){created(project,false);tell("The film was made, but its characters could not be copied. Add them under Characters. "+words(e))}
      }else created(project,start);
    }catch(e){tell(e)}finally{setWait(false)}
  };
  return <form className="wizard" onSubmit={e=>{e.preventDefault();void make(false)}}>
    <header className="bar"><div><p className="kicker">New production</p><h1>What is the film about?</h1></div><div className="spacer"/><button type="button" onClick={cancel}>Cancel</button></header>
    <div className="homegrid"><div className="steps">
      <section className="panel"><label className="big">Topic or title<input autoFocus maxLength={250} placeholder="Why did humans start wearing clothes?" value={title} onChange={e=>setTitle(e.target.value)}/></label>
        {!!presets.value?.length&&<><h3>Start from a format</h3><div className="presets" role="radiogroup" aria-label="Format">{presets.value.map(p=><button type="button" role="radio" aria-checked={preset?.id===p.id} key={p.id} onClick={()=>pick(p)}>
          <b>{preset?.id===p.id&&<Check size={13}/>}{p.name}</b><span>{p.description}</span></button>)}</div></>}</section>
      <section className="panel"><h2>Characters</h2>
        <div className="presets" role="radiogroup" aria-label="Characters">{CASTS.map(([id,name,note])=><button type="button" role="radio" key={id} aria-checked={castPlan===id} onClick={()=>setCastPlan(id)}>
          <b>{castPlan===id&&<Check size={13}/>}{name}</b><span>{note}</span></button>)}</div>
        {!!preset?.cut.cast?.length&&<button type="button" onClick={()=>{setCastPlan("manual");setPeople((preset.cut.cast||[]).map(c=>({...c,id:uid()})))}}>Use this format&apos;s characters</button>}
        {castPlan==="manual"&&<div className="steps">{people.map(c=><div className="pair" key={c.id}><label>Name<input maxLength={60} value={c.name} onChange={e=>setPeople(list=>list.map(x=>x.id===c.id?{...x,name:e.target.value}:x))}/></label>
          <label>Look<input maxLength={600} value={c.look} onChange={e=>setPeople(list=>list.map(x=>x.id===c.id?{...x,look:e.target.value}:x))}/></label></div>)}
          <button type="button" disabled={people.length>=12} onClick={addPerson}>Add a character</button></div>}
        {castPlan==="library"&&<div className="presets">{(library.value||[]).map(c=><button type="button" key={c.id} aria-pressed={picked.includes(c.id)} onClick={()=>setPicked(ids=>ids.includes(c.id)?ids.filter(x=>x!==c.id):[...ids,c.id].slice(0,12))}>
          <b>{picked.includes(c.id)&&<Check size={13}/>}{c.name}</b><span>{c.look||"No look written yet"}</span></button>)}
          {!library.value?.length&&<p className="note">The library is empty. Save characters from a film, or add them on the Characters page.</p>}</div>}
      </section>
      <section className="panel"><h2>Length and look</h2>
        <div className="trio"><Num label="Length in minutes" value={set.minutes} min={.25} max={20} step={.25} onChange={minutes=>change({minutes,pictures:Math.min(500,Math.max(1,Math.round(minutes*20)))})}/>
          <Num label="Number of pictures" value={set.pictures} min={1} max={500} onChange={v=>change({pictures:v})} hint={`A new picture about every ${(set.minutes*60/set.pictures).toFixed(1)} s`}/>
          <Select label="Shape" value={set.aspect} items={ASPECTS} onChange={aspect=>change({aspect})}/>
          {catalog.value&&<Select label="Speed or quality" value={set.performance} items={Object.entries(catalog.value.presets).map(([id,x])=>[id,`${x.name}: ${x.note.toLowerCase()}`])} onChange={performance=>change({performance})}/>}
          <Select label="Narrator" value={set.voice} items={voicesOf(preset?.cut.voice_engine)} onChange={voice=>change({voice})}/></div></section>
      <section className="panel"><h2>Writing</h2>
        <div className="presets" role="radiogroup" aria-label="Who writes">{writers(assistants.value).map(w=><button type="button" role="radio" key={w.id} aria-checked={set.writer===w.id} disabled={w.info&&!w.info.installed&&w.id!=="ollama"} onClick={()=>change({writer:w.id})}>
          <b>{set.writer===w.id&&<Check size={13}/>}{w.name}</b><span>{w.id==="ollama"?w.info?.note||"Free and private. Nothing leaves this computer.":w.info?.note||"Uses your own account."}</span></button>)}</div>
        {cloud&&<p className="note">Your topic, notes and script are sent to {writerName(set.writer)} for writing.</p>}
        <Tick label="Look for sources online" value={set.online_research} onChange={online_research=>change({online_research})} hint="Sends the topic to the research libraries Crossref, Europe PMC and OpenAlex."/>
        <label>Notes, facts and links (optional)<textarea rows={3} maxLength={100000} value={sources} onChange={e=>setSources(e.target.value)} placeholder="Anything the script must use or avoid."/></label>
        <details><summary>I already have a script</summary><label>Script<textarea rows={7} value={script} onChange={e=>setScript(e.target.value)} placeholder="Paste it here. It is divided into one picture per sentence or beat."/></label></details></section>
      <section className="panel"><h2>How much do you want to approve?</h2>
        <div className="presets" role="radiogroup" aria-label="Approval">{MODES.map(([id,name])=><button type="button" role="radio" key={id} aria-checked={set.mode===id} onClick={()=>change({mode:id})}><b>{set.mode===id&&<Check size={13}/>}{name}</b>
          <span>{id==="automatic"?"Comes back with a finished film.":id==="guided"?"Stops so you can check sources, script, pictures and preview.":"Nothing runs until you press its button."}</span></button>)}</div></section>
    </div>
    <aside className="panel summary"><h2>{title.trim()||"Untitled film"}</h2>
      <dl><dt>Pictures</dt><dd>{pictures}</dd><dt>Drawing time</dt><dd>about {duration(pictures*each)}</dd><dt>Cost</dt><dd>{cloud?"Uses your "+writerName(set.writer)+" account for writing. Drawing is free.":"Free, all on this computer"}</dd></dl>
      <p>{timed?`Based on ${each.toFixed(0)} seconds per picture, measured on this computer.`:"Based on a rough 8 seconds per picture. Measure your computer under Models for a better estimate."} Writing, voice, clips and the final film take extra time. Checking can add 30 seconds per picture if Ollama runs without the graphics card. You can switch it off in Look.</p>
      {set.mode!=="manual"&&<button type="button" className="primary" disabled={!title.trim()||wait||empty} onClick={()=>void make(true)}>{wait?"Creating…":"Create and start"}</button>}
      <button className={set.mode==="manual"?"primary":""} disabled={!title.trim()||wait}>Create and look first</button>
      {empty&&set.mode!=="manual"&&<p className="note">To start right away, the writer needs facts. Allow looking for sources online, add notes, or paste a script.</p>}
    </aside></div>
  </form>;
}
