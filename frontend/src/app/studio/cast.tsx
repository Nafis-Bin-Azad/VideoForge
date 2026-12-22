"use client";
import {useState} from "react";
import {Plus,Trash2,X} from "lucide-react";
import {api,Character,KINDS,LibraryPerson,person,Pose,Project,Thing,thing} from "./studio";
import {useLoad} from "./store";
import {AssetPicker} from "./results";
import {CARDS,VIEWS} from "./library";
import {Block,Props} from "./research";
import {save} from "./script";
import {Colours,Confirm,CopyButton,Dialog,FileButton,Name,PICTURES,Select} from "./ui";

const RIGS=[["","AI drawing from the description"],["scout","Built-in figure: Scout"],["friend","Built-in figure: Friend"]] as [string,string][];
const described=(c:Character)=>!!(c.look||c.hair||c.face||c.clothing||c.body).trim();
type Joined=Project&{skipped?:{name?:string;reason?:string}[]};

export default function Cast(props:Props){
  const {cut,studio,working}=props,[page,setPage]=useState("people");
  const [library,setLibrary]=useState(false),[removing,remove]=useState<{name:string;used:number;go:()=>void}>();
  const bring=async(ids:string[])=>{
    try{const r=await studio.request<Joined>("/library",{ids});const s=r.skipped?.[0];studio.tell(s?`${s.name||"One card"} was not added. ${s.reason||""}`:"Copied from the library.",!s)}
    catch(e){studio.tell(String(e instanceof Error?e.message:e))}
    setLibrary(false);
  };
  return <div className="page"><div className="bar"><div className="pick" role="group" aria-label="Section">{[["people","People",cut.cast.length],["things","Places and objects",cut.elements.length],["bible","Style Bible",""]].map(([v,n,k])=><button type="button" key={v} aria-pressed={page===v} onClick={()=>setPage(String(v))}>{n}{k!==""&&<b>{k}</b>}</button>)}</div>
      <div className="spacer"/>{page!=="bible"&&<button disabled={working} onClick={()=>setLibrary(true)}>Add from library</button>}</div>
    {page==="people"&&<People {...props} ask={remove}/>}{page==="things"&&<Things {...props} ask={remove}/>}{page==="bible"&&<Bible {...props}/>}
    {library&&<FromLibrary close={()=>setLibrary(false)} taken={[...cut.cast,...cut.elements].map(c=>c.name.toLowerCase())} bring={ids=>void bring(ids)}/>}
    {removing&&<Confirm title={`Remove ${removing.name} from the film?`} text={removing.used?`It is used in ${removing.used} shot${removing.used>1?"s":""}. Finished pictures stay as they are. Undo brings it back.`:"Undo brings it back."} yes="Remove" danger close={()=>remove(undefined)} go={removing.go}/>}</div>;
}
type Ask={ask:(x:{name:string;used:number;go:()=>void})=>void};

function People({cut,studio,media,working,ask}:Props&Ask){
  const put=(id:string,p:Partial<Character>)=>studio.patch({people:{[id]:p}},id+Object.keys(p).join());
  // The whole list is only sent to add or remove someone, and at once, so it is never an old copy.
  const list=(cast:Character[])=>{studio.edit({cast});void studio.flush()};
  const add=()=>{let n=cut.cast.length+1;while(cut.cast.some(c=>c.name.toLowerCase()==="character "+n))n++;list([...cut.cast,person("Character "+n)])};
  const run=(action:string,targets?:string[])=>studio.attempt(studio.run(action,targets?{targets}:{}));
  const todo=cut.cast.filter(c=>!c.sheet&&(c.rig||described(c))).length;
  const taken=(id:string,name:string)=>cut.cast.some(c=>c.id!==id&&c.name.toLowerCase()===name.trim().toLowerCase());
  const upload=(c:Character,file:File)=>studio.upload("visual",file).then(r=>put(c.id,{sheet:r.key}),e=>studio.tell(String(e.message||e)));
  return <><div className="bar"><p>Every picture is drawn from the design here, so a character looks the same through the whole film. Choose who appears in a shot in the Storyboard.</p><div className="spacer"/>
      <button disabled={working} title="Reads the story and proposes the people it needs" onClick={()=>run("cast")}>{cut.cast.length?todo>0?`Design ${todo} missing`:"Look for more people":"Invent from the story"}</button>
      <button className="primary" disabled={cut.cast.length>=12} onClick={add}><Plus size={13}/>Add person</button></div>
    {!cut.cast.length&&<div className="panel offline"><h2>No characters yet</h2><p>Invent them from the story, add your own, or copy someone from the library.</p></div>}
    {cut.cast.map(c=>{const used=cut.shots.filter(s=>s.cast.includes(c.id)).length,text=(key:"hair"|"face"|"clothing"|"body",label:string,max:number,hint:string)=><label>{label}<input maxLength={max} value={c[key]} placeholder={hint} onChange={e=>put(c.id,{[key]:e.target.value})}/></label>;
      return <fieldset className="panel cardrow" key={c.id}><legend>{c.name}</legend>
      <div className="gallery"><div className="sheet big">{c.sheet?<img src={media(c.sheet)} alt={"Design of "+c.name}/>:<span>No design yet</span>}</div>
        <div className="bar"><button className={c.sheet?"":"primary"} disabled={working||!c.rig&&!described(c)} onClick={()=>run("cast",[c.id])}>{c.sheet?"New design":"Design"}</button><FileButton label="Use my picture" accept={PICTURES} onFile={f=>upload(c,f)}/></div></div>
      <div className="facts"><div className="pair"><Name label="Name" value={c.name} onChange={name=>{if(!taken(c.id,name))put(c.id,{name})}}/>
          <Select label="Drawn as" value={c.rig} items={RIGS} onChange={rig=>put(c.id,{rig})}/></div>
        <label>Look<textarea rows={2} maxLength={600} value={c.look} placeholder="Round head, big eyes, thin ink lines." onChange={e=>put(c.id,{look:e.target.value})}/></label>
        <div className="pair">{text("hair","Hair",160,"Messy black hair")}{text("face","Face",160,"Freckles, thick eyebrows")}{text("clothing","Clothing",240,"Ochre tunic, teal belt")}{text("body","Body",160,"Tall and thin")}</div>
        <Colours label="Colours" value={c.palette} max={8} onChange={palette=>put(c.id,{palette})}/>
        <Views c={c} media={media} change={views=>put(c.id,{views})} make={<button disabled={working||!c.sheet} title={c.sheet?"Front, side, three-quarter and three expressions, drawn from the design":"Make the design first"} onClick={()=>run("views",[c.id])}>{c.views.length?"Make views again":"Make views"}</button>}/>
        <div className="bar"><span>In {used} shot{used===1?"":"s"}</span><div className="spacer"/>
          <button disabled={working} onClick={()=>studio.attempt(studio.flush().then(()=>api(studio.path+"/characters/"+c.id+"/library","POST")).then(()=>studio.tell("Saved to the library.",true)))}>Save to library</button>
          <button className="ghost" aria-label={"Remove "+c.name} onClick={()=>ask({name:c.name,used,go:()=>list(studio.snapshot().cut.cast.filter(x=>x.id!==c.id))})}><Trash2 size={13}/></button></div></div></fieldset>})}</>;
}
/** The same person from other sides. The engine picks the fitting one for every shot. */
function Views({c,media,change,make}:{c:Character;media:(k:string)=>string;change:(v:Pose[])=>void;make:React.ReactNode}){
  return <div className="field"><div className="bar"><span>More views</span><div className="spacer"/>{make}</div>
    {c.views.length>0&&<div className="views-grid">{c.views.map((v,i)=><figure key={v.asset+i}><img alt={[VIEWS[v.view]||v.view,v.expression].filter(Boolean).join(", ")} loading="lazy" src={media(v.asset)}/><figcaption>{[VIEWS[v.view]||v.view,v.expression].filter(Boolean).join(", ")}</figcaption>
      <button type="button" className="ghost" aria-label={`Remove view ${i+1} of ${c.name}`} onClick={()=>change(c.views.filter((_,j)=>j!==i))}><X size={12}/></button></figure>)}</div>}</div>;
}

function Things({cut,studio,media,working,ask}:Props&Ask){
  const list=(elements:Thing[])=>{studio.edit({elements});void studio.flush()};
  const add=(kind:string)=>{const name=KINDS.find(k=>k[0]===kind)![1];let n=1;while(cut.elements.some(c=>c.name.toLowerCase()===`${name} ${n}`.toLowerCase()))n++;list([...cut.elements,thing(kind,`${name} ${n}`)])};
  const taken=(id:string,name:string)=>cut.elements.some(c=>c.id!==id&&c.name.toLowerCase()===name.trim().toLowerCase());
  const run=(targets?:string[])=>studio.attempt(studio.run("elements",targets?{targets}:{}));
  const todo=cut.elements.filter(e=>!e.sheet&&e.look.trim());
  return <><div className="bar"><p>Places, props, maps and objects that return. Each one keeps one picture, and every shot that uses it follows that picture.</p><div className="spacer"/>
      {todo.length>1&&<button disabled={working} onClick={()=>run(todo.map(e=>e.id))}>Draw {todo.length} missing</button>}
      <select aria-label="Add a place or object" value="" disabled={cut.elements.length>=40} onChange={e=>add(e.target.value)}><option value="">Add…</option>{KINDS.map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></div>
    {!cut.elements.length&&<div className="panel offline"><h2>No places or objects yet</h2><p>Add the village, the map or the old radio that shows up more than once.</p></div>}
    <div className="thinggrid">{cut.elements.map(e=>{const used=cut.shots.filter(s=>s.elements.includes(e.id)).length;return <fieldset className="panel thing" key={e.id}><legend>{e.name}</legend>
      <div className="sheet wide">{e.sheet?<img alt={"Picture of "+e.name} src={media(e.sheet)}/>:<span>No picture yet</span>}</div>
      <div className="pair"><Name label="Name" value={e.name} onChange={name=>{if(!taken(e.id,name))studio.thing(e.id,{name})}}/><Select label="Kind" value={e.kind} items={KINDS} onChange={kind=>studio.thing(e.id,{kind})}/></div>
      <label>Look<textarea rows={3} maxLength={600} value={e.look} placeholder="A small harbour at dusk with three wooden boats." onChange={x=>studio.thing(e.id,{look:x.target.value})}/></label>
      <div className="bar"><button className={e.sheet?"":"primary"} disabled={working||!e.look.trim()} onClick={()=>run([e.id])}>{e.sheet?"Draw again":"Draw"}</button><FileButton label="Use my picture" accept={PICTURES} onFile={f=>studio.upload("visual",f).then(r=>studio.thing(e.id,{sheet:r.key}),x=>studio.tell(String(x.message||x)))}/></div>
      <div className="bar"><span>In {used} shot{used===1?"":"s"}</span><div className="spacer"/><button className="link" disabled={working} onClick={()=>studio.attempt(studio.flush().then(()=>api(studio.path+"/elements/"+e.id+"/library","POST")).then(()=>studio.tell("Saved to the library.",true)))}>Save to library</button>
        <button className="ghost" aria-label={"Remove "+e.name} onClick={()=>ask({name:e.name,used,go:()=>list(studio.snapshot().cut.elements.filter(x=>x.id!==e.id))})}><Trash2 size={13}/></button></div></fieldset>})}</div></>;
}

/** The rules every picture follows, and one readable page to give to somebody else. */
function Bible({cut,studio,media}:Props){
  const b=cut.style_bible,[picking,pick]=useState(false),revision=studio.snapshot().project.revision;
  const page=useLoad(()=>api<{text:string}>(studio.path+"/bible"),[revision]);
  const change=(p:Partial<typeof b>)=>studio.part("style_bible",p);
  return <div className="columns"><div><Block title="Rules for every picture" note="Short and concrete works best. These go along with every drawing.">
      <label>Drawing style<textarea rows={3} maxLength={2000} value={cut.style} onChange={e=>studio.edit({style:e.target.value})}/></label>
      <label>Lines and shapes<input maxLength={300} value={b.line} placeholder="Thick black outlines, flat colours" onChange={e=>change({line:e.target.value})}/></label>
      <Colours label="Colours of the film" value={b.palette} max={12} onChange={palette=>change({palette})}/>
      <label>Light<input maxLength={300} value={b.lighting} placeholder="Warm evening light from the left" onChange={e=>change({lighting:e.target.value})}/></label>
      <label>Never show<input maxLength={400} value={b.avoid} placeholder="Readable text, photo textures, modern objects" onChange={e=>change({avoid:e.target.value})}/></label>
      <div className="field"><span>Style examples</span><div className="refs">{b.refs.map((r,i)=><span className="ref" key={r}><img src={media(r)} alt={`Style example ${i+1}`}/><button type="button" aria-label={`Remove style example ${i+1}`} onClick={()=>change({refs:b.refs.filter(x=>x!==r)})}><X size={11}/></button></span>)}
        <button type="button" className="add" aria-label="Add a style example" disabled={b.refs.length>=6} onClick={()=>pick(true)}><Plus size={16}/></button></div><small>Up to six finished pictures that look right.</small></div>
      <label>World and story notes<textarea rows={4} maxLength={16000} value={cut.bible} placeholder="Places, time period, things that must stay the same." onChange={e=>studio.edit({bible:e.target.value})}/></label></Block></div>
    <div><Block title="Character and Style Bible" note="Everything above and every character as one readable page." actions={page.value&&<div className="bar"><CopyButton text={page.value.text}/><button onClick={()=>save(new Blob([page.value!.text],{type:"text/plain"}),"character-and-style-bible.txt")}>Download</button></div>}>
      {page.error?<p>{page.error}</p>:<pre className="biblepage">{page.value?.text||"Loading…"}</pre>}</Block></div>
    {picking&&<AssetPicker title="Add a style example" film={studio.snapshot().project.id} close={()=>pick(false)} tell={e=>studio.tell(String(e instanceof Error?e.message:e))} pick={s=>studio.attempt(studio.bring(s).then(key=>change({refs:[...studio.snapshot().cut.style_bible.refs.filter(x=>x!==key),key].slice(0,6)})))}/>}</div>;
}

function FromLibrary({close,taken,bring}:{close:()=>void;taken:string[];bring:(ids:string[])=>void}){
  const cards=useLoad(()=>api<LibraryPerson[]>("/characters"),[]),[chosen,choose]=useState<string[]>([]);
  return <Dialog title="Add from library" close={close} wide>{cards.error&&<p>{cards.error}</p>}{cards.value?.length===0&&<p>The library is empty. Save someone from a film, or add cards on the Characters page.</p>}
    <div className="cards">{cards.value?.map(c=>{const on=chosen.includes(c.id),used=taken.includes(c.name.toLowerCase());return <button className="card person" key={c.id} aria-pressed={on} disabled={used} title={used?"This film already has that name":undefined} onClick={()=>choose(on?chosen.filter(x=>x!==c.id):[...chosen,c.id])}>
      <span className="cover">{c.sheet?<img alt="" loading="lazy" src={"/api/studio/library/media/"+c.sheet}/>:<span>No picture yet</span>}</span><strong>{c.name}</strong><small>{used?"Already in this film":CARDS.find(k=>k[0]===(c.kind||"character"))?.[1]}</small></button>})}</div>
    <div className="bar"><div className="spacer"/><button onClick={close}>Cancel</button><button className="primary" disabled={!chosen.length} onClick={()=>bring(chosen)}>{chosen.length>1?`Add ${chosen.length}`:"Add"}</button></div></Dialog>;
}
