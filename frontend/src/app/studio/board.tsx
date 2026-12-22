"use client";
import {memo,useCallback,useEffect,useMemo,useRef,useState} from "react";
import {Check,Lock,Plus,Mic,Image as Pic,Star,TriangleAlert} from "lucide-react";
import {ACTIONS,Choice,Cut,MOTIONS,Shot,stage,video} from "./studio";
import {Studio} from "./store";
import {Clip} from "./results";

export type Filter="all"|"flagged"|"picture"|"voice"|"open"|"approved";
const FILTERS:[Filter,string,(s:Shot)=>boolean][]=[
  ["all","All",()=>true],["flagged","Flagged",s=>s.concerns.length>0],["picture","No picture",s=>!s.visual],
  ["voice","No voice",s=>!s.audio],["open","To approve",s=>!s.approved&&!!s.visual&&!!s.audio],["approved","Approved",s=>s.approved]];
const TREATMENTS:Choice[]=[["local","Drawn by AI"],["stage","Animated by code"],["clip","AI video clip"]];
export const treatment=(t:string,s:Shot):Partial<Shot>=>t==="stage"?{provider:"stage",clip:false,stage:s.stage||stage()}:{provider:"local",clip:t==="clip"};

type Act={click:(id:string,e:{shiftKey:boolean;ctrlKey:boolean;metaKey:boolean})=>void;toggle:(id:string,shift:boolean)=>void;open:(id:string)=>void};
const Card=memo(function Card({s,i,on,picked,media,act}:{s:Shot;i:number;on:boolean;picked:boolean;media:(k:string)=>string;act:Act}){
  return <div className="shotcard" data-on={on||undefined} data-picked={picked||undefined} data-id={s.id}>
    <button type="button" data-seek className="open" aria-label={`Shot ${i+1}. ${s.line}`} aria-current={on||undefined} onClick={e=>act.click(s.id,e)} onDoubleClick={()=>act.open(s.id)}>
      <span className="thumb">{s.visual?video(s.visual)?<Clip src={media(s.visual)+"#t="+(s.offset+.1)}/>:<img alt="" loading="lazy" decoding="async" src={media(s.visual)}/>:<em>{s.provider==="stage"?"Not animated yet":"No picture yet"}</em>}</span>
      <span className="line">{s.line||s.prompt||"Empty shot"}</span>
      <span className="marks"><b>{i+1}</b><span>{s.duration.toFixed(1)}s</span>
      <i data-ok={!!s.audio} title={s.audio?"Voice recorded":"No voice yet"}><Mic size={12}/></i>
      <i data-ok={!!s.visual} title={s.visual?"Picture ready":"No picture yet"}><Pic size={12}/></i>
      {s.concerns.length>0&&<i data-warn title={s.concerns.join("\n")}><TriangleAlert size={12}/>{s.concerns.length}</i>}
      {s.important&&<i data-star title="Important shot"><Star size={12}/></i>}
      {s.approved&&<i data-ok="true" title="Approved"><Lock size={12}/></i>}</span></button>
    <label className="tick" title="Select"><input type="checkbox" aria-label={`Select shot ${i+1}`} checked={picked} onChange={()=>{}} onClick={e=>act.toggle(s.id,e.shiftKey)}/></label>
  </div>;
});

/** Range from the last card clicked, as in a file manager. */
export function range(ids:string[],from:string|undefined,to:string){
  const a=from?ids.indexOf(from):-1,b=ids.indexOf(to);
  return a<0?[to]:ids.slice(Math.min(a,b),Math.max(a,b)+1);
}

export default function Board({cut,studio,current,pick,open,media,working,add}:{add:()=>void;cut:Cut;studio:Studio;current:string;pick:(id:string)=>void;open:(id:string)=>void;media:(k:string)=>string;working:boolean}){
  const [filter,setFilter]=useState<Filter>("all");
  const [selected,select]=useState<ReadonlySet<string>>(new Set());
  const anchor=useRef<string>(undefined);
  const test=FILTERS.find(f=>f[0]===filter)![2];
  const shown=useMemo(()=>cut.shots.map((s,i)=>({s,i})).filter(x=>test(x.s)),[cut.shots,test]);
  const ids=useRef<string[]>([]);
  ids.current=shown.map(x=>x.s.id);
  const act=useMemo<Act>(()=>({
    click:(id,e)=>{
      if(e.shiftKey)select(old=>new Set([...old,...range(ids.current,anchor.current,id)]));
      else if(e.ctrlKey||e.metaKey)select(old=>{const n=new Set(old);if(!n.delete(id))n.add(id);return n});
      else{select(new Set());pick(id)}
      if(!e.shiftKey)anchor.current=id;
    },
    toggle:(id,shift)=>{
      select(old=>{const n=new Set(old);if(shift)range(ids.current,anchor.current,id).forEach(x=>n.add(x));else if(!n.delete(id))n.add(id);return n});
      if(!shift)anchor.current=id;
    },
    open,
  }),[pick,open]);
  const box=useRef<HTMLDivElement>(null);
  useEffect(()=>{box.current?.querySelector(`[data-id="${current}"]`)?.scrollIntoView?.({block:"nearest"})},[current]);
  const all=useCallback(()=>select(new Set(ids.current)),[]);
  useEffect(()=>{
    const keys=(e:KeyboardEvent)=>{
      if((e.target as HTMLElement).closest?.("textarea,select,dialog,input:not([type=checkbox])"))return;
      if((e.ctrlKey||e.metaKey)&&e.key==="a"){e.preventDefault();all()}
      else if(e.key==="Escape")select(new Set());
    };
    window.addEventListener("keydown",keys);
    return ()=>window.removeEventListener("keydown",keys);
  },[all]);

  const chosen=cut.shots.filter(s=>selected.has(s.id)),open_=chosen.filter(s=>!s.approved);
  const patch=(list:Shot[],f:(s:Shot)=>Partial<Shot>)=>{if(list.length)studio.patch({shots:Object.fromEntries(list.map(s=>[s.id,f(s)]))})};
  /** Paid shots are left out of every group action. They need their own approval one by one. */
  const run=(action:string,list=open_)=>{
    const free=["images","video","upscale"].includes(action)?list.filter(s=>s.provider!=="higgsfield"):list;
    if(!free.length){studio.tell("None of the selected shots can do this. Approved shots are locked, and Higgsfield shots are requested one at a time.");return}
    studio.attempt(studio.run(action,{targets:free.map(s=>s.id)}));
  };
  const job=(action:string,label=ACTIONS[action],list=open_)=><button type="button" disabled={working||!list.length} title={working?"Wait for the current job, or pause it":undefined} onClick={()=>run(action,list)}>{label}</button>;
  const groups:{name:string;items:typeof shown}[]=[];
  for(const x of shown){
    const last=groups.at(-1);
    if(last&&last.name===x.s.chapter)last.items.push(x);else groups.push({name:x.s.chapter,items:[x]});
  }
  return <div className="board">
    <div className="bar filters">{FILTERS.map(([id,name,f])=>{const n=cut.shots.filter(f).length;return <button type="button" key={id} aria-pressed={filter===id} onClick={()=>setFilter(id)}>{name}<b>{n}</b></button>})}
      <div className="spacer"/>
      <select aria-label="Select shots" value="" onChange={e=>{const f=FILTERS.find(x=>x[0]===e.target.value);if(f)select(new Set(cut.shots.filter(f[2]).map(s=>s.id)));else select(new Set())}}>
        <option value="">Select…</option><option value="all">Everything</option><option value="flagged">All flagged</option><option value="picture">All without a picture</option><option value="voice">All without voice</option><option value="open">All ready to approve</option></select>
      <button type="button" disabled={working} onClick={add}><Plus size={13}/>Shot</button></div>
    <div className="cardscroll" ref={box}>
      {groups.map((g,k)=><section key={k+g.name}><h3>{g.name||"No chapter"}<span>{g.items.length} shot{g.items.length===1?"":"s"}</span>
        <button type="button" className="link" onClick={()=>select(old=>new Set([...old,...g.items.map(x=>x.s.id)]))}>Select chapter</button></h3>
        <div className="grid">{g.items.map(({s,i})=><Card key={s.id} s={s} i={i} on={s.id===current} picked={selected.has(s.id)} media={media} act={act}/>)}</div></section>)}
      {!shown.length&&<p className="none">No shots match this filter.</p>}
    </div>
    {chosen.length>0&&<div className="bar bulk" role="toolbar" aria-label="Actions for selected shots"><strong>{chosen.length} selected</strong>
      <button type="button" disabled={!open_.length} onClick={()=>patch(open_,()=>({approved:true}))}><Check size={13}/>Approve</button>
      <button type="button" disabled={open_.length===chosen.length} onClick={()=>patch(chosen.filter(s=>s.approved),()=>({approved:false}))}>Unlock</button>
      {job("images","Draw again")}{job("narrate")}{job("vision","Check again",open_.filter(s=>s.visual))}{job("fix","Fix flagged",open_.filter(s=>s.concerns.length))}{job("plan")}{job("sounds","Place sounds")}{job("upscale","Sharpen",open_.filter(s=>s.visual&&!video(s.visual)))}
      <select aria-label="Set how the shots are made" value="" disabled={!open_.length} onChange={e=>patch(open_,s=>treatment(e.target.value,s))}><option value="">How it is made…</option>{TREATMENTS.map(([v,n])=><option key={v} value={v}>{n}</option>)}</select>
      <select aria-label="Set camera move" value="" disabled={!open_.length} onChange={e=>patch(open_,()=>({motion:e.target.value}))}><option value="">Camera…</option>{MOTIONS.map(([v,n])=><option key={v} value={v}>{n}</option>)}</select>
      <button type="button" disabled={!open_.length} onClick={()=>patch(open_,()=>({important:!open_.every(s=>s.important)}))}><Star size={13}/>{open_.length&&open_.every(s=>s.important)?"Not important":"Important"}</button>
      <div className="spacer"/><button type="button" className="ghost" onClick={()=>select(new Set())}>Clear</button></div>}
  </div>;
}
