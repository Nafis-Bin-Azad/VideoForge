"use client";
import {Plus,X} from "lucide-react";
import {actor,Actor,Choice,prop,Prop,Stage} from "./studio";
import {FileButton,PICTURES,Select,Slide} from "./ui";

const name=(list:string[]):Choice[]=>list.map(v=>[v,v[0].toUpperCase()+v.slice(1)]);
const BACKDROPS:Choice[]=[["paper","Plain paper"],["savanna","Savanna"],["city","City"],["night","Night"],["cave","Cave"],["snow","Snow"],["sea","Sea"],["asset","My own picture"]];
const RIGS:Choice[]=[["scout","Scout"],["friend","Friend"]];
const ACTIONS_=name(["idle","walk","run","point","wave","talk","stop","think","celebrate"]);
const MOODS=name(["neutral","happy","worried","shocked","sad","angry"]);
const PROPS=name(["tree","bird","lion","fire","sun","moon","cloud","question","idea","alert","arrow","bubble","label","map","bars","linechart","timeline","route","versus","counter"]).map(([v,n])=>[v,({linechart:"Line chart",versus:"Comparison"} as Record<string,string>)[v]||n] as [string,string]);
/** Several names go into one text, separated by commas. */
const NAMES=["linechart","timeline","route","versus"],NUMBERS:Record<string,string>={bars:"Bar heights",linechart:"Values",timeline:"Years",versus:"Two numbers to compare",counter:"Number to count to"};

export default function StageEditor({value,change,background,media}:{value:Stage;change:(v:Stage)=>void;background:(f:File)=>Promise<unknown>;media:(k:string)=>string}){
  const who=(i:number,p:Partial<Actor>)=>change({...value,actors:value.actors.map((a,j)=>j===i?{...a,...p}:a)});
  const thing=(i:number,p:Partial<Prop>)=>change({...value,props:value.props.map((a,j)=>j===i?{...a,...p}:a)});
  return <div className="stageedit">
    <Select label="Setting" value={value.backdrop} items={value.background?BACKDROPS:BACKDROPS.filter(b=>b[0]!=="asset")} onChange={backdrop=>change({...value,backdrop})}/>
    <div className="bar">{value.background&&<img className="mini" src={media(value.background)} alt="Background"/>}<FileButton label={value.background?"Replace background picture":"Use my own background"} accept={PICTURES} onFile={background}/></div>
    <div className="bar"><h3>People</h3><div className="spacer"/><button type="button" disabled={value.actors.length>=4} onClick={()=>change({...value,actors:[...value.actors,{...actor(.7),rig:value.actors.some(a=>a.rig==="scout")?"friend":"scout",facing:"left"}]})}><Plus size={13}/>Person</button></div>
    {value.actors.map((a,i)=><fieldset className="item" key={i}><legend>Person {i+1}</legend><button type="button" className="ghost remove" aria-label={`Remove person ${i+1}`} onClick={()=>change({...value,actors:value.actors.filter((_,j)=>j!==i)})}><X size={13}/></button>
      <div className="trio"><Select label="Who" value={a.rig} items={RIGS} onChange={rig=>who(i,{rig})}/><Select label="Does" value={a.action} items={ACTIONS_} onChange={action=>who(i,{action})}/><Select label="Feels" value={a.mood} items={MOODS} onChange={mood=>who(i,{mood})}/>
        <Select label="Looks" value={a.facing} items={[["right","To the right"],["left","To the left"]]} onChange={facing=>who(i,{facing})}/><Select label="Wears" value={a.outfit} items={name(["tunic","modern"])} onChange={outfit=>who(i,{outfit})}/></div>
      <div className="pair"><Slide label="Starts at" value={a.x} min={-.3} max={1.3} onChange={x=>who(i,{x,...(a.to_x===a.x?{to_x:x}:{})})}/><Slide label="Moves to" value={a.to_x} min={-.3} max={1.3} onChange={to_x=>who(i,{to_x})}/>
        <Slide label="Size" value={a.size} min={.3} max={5} show={v=>v.toFixed(1)+"x"} onChange={size=>who(i,{size})}/><Slide label="Height on screen" value={a.y} min={.2} max={1.6} onChange={y=>who(i,{y})}/><Slide label="Enters after" value={a.at} min={0} max={1} onChange={at=>who(i,{at})}/></div></fieldset>)}
    <div className="bar"><h3>Objects</h3><div className="spacer"/><select aria-label="Add an object" value="" disabled={value.props.length>=10} onChange={e=>change({...value,props:[...value.props,prop(e.target.value)]})}><option value="">Add an object…</option>{PROPS.map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></div>
    {value.props.map((p,i)=><fieldset className="item" key={i}><legend>{PROPS.find(x=>x[0]===p.kind)?.[1]}</legend><button type="button" className="ghost remove" aria-label={`Remove ${p.kind}`} onClick={()=>change({...value,props:value.props.filter((_,j)=>j!==i)})}><X size={13}/></button>
      {["label","bubble","bars","map","counter",...NAMES].includes(p.kind)&&<label>{NAMES.includes(p.kind)?"Names, separated by commas":"Text"}<input maxLength={60} value={p.text} onChange={e=>thing(i,{text:e.target.value})}/></label>}
      {NUMBERS[p.kind]&&<Values label={NUMBERS[p.kind]} value={p.values} change={values=>thing(i,{values})}/>}
      <div className="pair"><Slide label="Across" value={p.x} min={0} max={1} onChange={x=>thing(i,{x})}/><Slide label="Down" value={p.y} min={0} max={1} onChange={y=>thing(i,{y})}/><Slide label="Size" value={p.size} min={.2} max={4} show={v=>v.toFixed(1)+"x"} onChange={size=>thing(i,{size})}/><Slide label="Appears after" value={p.at} min={0} max={1} onChange={at=>thing(i,{at})}/></div></fieldset>)}
  </div>;
}
function Values({label,value,change}:{label:string;value:number[];change:(v:number[])=>void}){
  return <label>{label}, separated by commas<input defaultValue={value.join(", ")} onChange={e=>{const list=e.target.value.split(/[,;\s]+/).filter(Boolean).map(Number);if(list.length<=8&&list.every(Number.isFinite))change(list)}}/></label>;
}
