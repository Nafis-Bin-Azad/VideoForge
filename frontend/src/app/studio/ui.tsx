"use client";
import {ReactNode,useEffect,useRef,useState} from "react";
import {Check,ChevronLeft,ChevronRight,Copy,Upload,X} from "lucide-react";
import {Choice,words} from "./studio";

export function Select({label,value,items,onChange,hint}:{label:string;value:string|number;items:Choice[];onChange:(v:string)=>void;hint?:string}){
  const list=items.some(([v])=>v===String(value))?items:[...items,[String(value),String(value).replaceAll("_"," ")] as Choice];
  return <label>{label}<select value={value} onChange={e=>onChange(e.target.value)}>{list.map(([v,name])=><option key={v} value={v}>{name}</option>)}</select>{hint&&<small>{hint}</small>}</label>;
}
/** Lets a number be cleared and retyped. Only values in range are passed on. */
export function Num({label,value,onChange,min,max,step=1,hint}:{label:string;value:number;onChange:(v:number)=>void;min:number;max:number;step?:number;hint?:string}){
  const [text,set]=useState<string>();
  const send=(raw:string)=>{const n=step===1?Math.round(+raw):+raw;if(raw.trim()&&n>=min&&n<=max&&n!==value)onChange(n)};
  return <label>{label}<input type="number" min={min} max={max} step={step} value={text??+value.toFixed(3)}
    onChange={e=>{set(e.target.value);send(e.target.value)}} onBlur={()=>set(undefined)}/>{hint&&<small>{hint}</small>}</label>;
}
/** A required text field. It never sends an empty value and shows the old one again when left empty. */
export function Name({label,value,onChange,max=60}:{label:string;value:string;onChange:(v:string)=>void;max?:number}){
  const [text,set]=useState<string>();
  return <label>{label}<input maxLength={max} value={text??value} onChange={e=>{set(e.target.value);if(e.target.value.trim())onChange(e.target.value)}} onBlur={()=>set(undefined)}/></label>;
}
export function Slide({label,value,onChange,min,max,step=.01,show}:{label:string;value:number;onChange:(v:number)=>void;min:number;max:number;step?:number;show?:(v:number)=>string}){
  return <label className="slide"><span>{label}<b>{show?show(value):Math.round(value*100)+"%"}</b></span><input type="range" min={min} max={max} step={step} value={value} onChange={e=>onChange(+e.target.value)}/></label>;
}
export function Tick({label,value,onChange,hint}:{label:string;value:boolean;onChange:(v:boolean)=>void;hint?:string}){
  return <label className="inline"><input type="checkbox" checked={value} onChange={e=>onChange(e.target.checked)}/><span>{label}{hint&&<small>{hint}</small>}</span></label>;
}
export const PICTURES="image/png,image/jpeg,image/webp",CLIPS=PICTURES+",video/mp4,video/webm",SOUNDS=".wav,.mp3,.m4a,audio/*";
export function FileButton({label,accept,onFile,disabled}:{label:string;accept:string;onFile:(f:File)=>Promise<unknown>;disabled?:boolean}){
  const [wait,set]=useState(false);
  const input=useRef<HTMLInputElement>(null);
  return <><button type="button" disabled={disabled||wait} onClick={()=>input.current?.click()}><Upload size={13}/>{wait?"Adding…":label}</button>
    <input ref={input} type="file" hidden aria-label={label} accept={accept} onChange={e=>{
      const file=e.target.files?.[0];
      e.target.value="";
      if(file){set(true);void onFile(file).finally(()=>set(false))}
    }}/></>;
}
export function Dialog({title,close,children,wide,full}:{title:string;close:()=>void;children:ReactNode;wide?:boolean;full?:boolean}){
  const ref=useRef<HTMLDialogElement>(null);
  useEffect(()=>{
    const d=ref.current,back=document.activeElement as HTMLElement|null;
    if(d?.showModal)d.showModal();else d?.setAttribute("open","");
    return ()=>back?.focus?.();
  },[]);
  return <dialog ref={ref} className={"dialog"+(full?" full":wide?" wide":"")} aria-label={title} onCancel={e=>{e.preventDefault();close()}} onMouseDown={e=>{if(e.target===ref.current)close()}}>
    <section><div className="bar"><h2>{title}</h2><div className="spacer"/><button className="ghost" aria-label="Close" onClick={close}><X size={16}/></button></div>{children}</section></dialog>;
}
export function Alert({text,good,close,children}:{text:string;good?:boolean;close:()=>void;children?:ReactNode}){
  return <div role={good?"status":"alert"} className={"alert"+(good?" good":"")}><span>{text}</span>{children}<button className="ghost" onClick={close}>Dismiss</button></div>;
}

/** Text that is kept here while it is typed and saved in one piece, so an answer from the engine never overwrites it. */
export function Draft({label,value,save,max,rows,required,placeholder,hint}:{label:string;value:string;save:(v:string)=>Promise<unknown>;max:number;rows?:number;required?:boolean;placeholder?:string;hint?:string}){
  const [text,set]=useState<string>(),[state,tell]=useState("");
  const latest=useRef<string>(undefined),timer=useRef<ReturnType<typeof setTimeout>>(undefined),keep=useRef({save,value});
  keep.current={save,value};
  const send=async()=>{
    clearTimeout(timer.current);
    const now=latest.current;
    if(now===undefined)return;
    if(required&&!now.trim()||now===keep.current.value){latest.current=undefined;set(undefined);tell("");return}
    tell("Saving…");
    try{await keep.current.save(now);if(latest.current===now){latest.current=undefined;tell("Saved")}}
    catch(e){tell(words(e))}
  };
  // The typed text stays visible until the saved one has arrived, so the old text never flashes back.
  useEffect(()=>{if(latest.current===undefined)set(undefined)},[value]);
  // Leaving the page saves what is still waiting.
  useEffect(()=>()=>{if(timer.current&&latest.current!==undefined&&(!required||latest.current.trim())&&latest.current!==keep.current.value)void keep.current.save(latest.current).catch(()=>{});clearTimeout(timer.current)},[required]);
  const box={value:text??value,maxLength:max,placeholder,onBlur:()=>void send(),onChange:(e:{target:{value:string}})=>{latest.current=e.target.value;set(e.target.value);tell("");clearTimeout(timer.current);timer.current=setTimeout(()=>void send(),1200)}};
  return <label>{label}{rows?<textarea rows={rows} {...box}/>:<input {...box}/>}{(state||hint)&&<small role={state?"status":undefined}>{state||hint}</small>}</label>;
}
export function Confirm({title,text,yes,close,go,danger}:{title:string;text:ReactNode;yes:string;close:()=>void;go:()=>void;danger?:boolean}){
  return <Dialog title={title} close={close}><p>{text}</p><div className="bar"><div className="spacer"/><button autoFocus onClick={close}>Cancel</button><button className={danger?"danger":"primary"} onClick={()=>{go();close()}}>{yes}</button></div></Dialog>;
}
export function CopyButton({text,label="Copy",name}:{text:string|(()=>Promise<string>);label?:string;name?:string}){
  const [state,set]=useState("");
  const copy=async()=>{try{await navigator.clipboard.writeText(typeof text==="string"?text:await text());set("Copied")}catch{set("Could not copy")}setTimeout(()=>set(""),1800)};
  return <button type="button" aria-label={name&&!state?`${label} ${name}`:undefined} disabled={text===""} onClick={()=>void copy()}>{state==="Copied"?<Check size={13}/>:<Copy size={13}/>}<span aria-live="polite">{state||label}</span></button>;
}
/** A few short choices side by side. */
export function Pick({label,value,items,onChange,hint}:{label:string;value:string;items:Choice[];onChange:(v:string)=>void;hint?:string}){
  return <div className="field"><span>{label}</span><div className="pick" role="group" aria-label={label}>{items.map(([v,name])=><button type="button" key={v} aria-pressed={value===v} onClick={()=>onChange(v)}>{name}</button>)}</div>{hint&&<small>{hint}</small>}</div>;
}
export function Meter({label,value,max,text,warn}:{label:string;value:number;max:number;text:string;warn?:boolean}){
  return <div className="meter" data-warn={warn||undefined}><span>{label}<b>{text}</b></span><div role="meter" aria-label={label} aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={Math.round(max)} aria-valuetext={text}><i style={{width:Math.min(100,max?100*value/max:0)+"%"}}/></div></div>;
}
export function Pager({at,size,total,go}:{at:number;size:number;total:number;go:(at:number)=>void}){
  if(total<=size)return null;
  return <nav className="bar pager" aria-label="Pages"><button type="button" aria-label="Previous page" disabled={!at} onClick={()=>go(Math.max(0,at-size))}><ChevronLeft size={14}/></button>
    <span>{at+1} to {Math.min(total,at+size)} of {total.toLocaleString("en")}</span><button type="button" aria-label="Next page" disabled={at+size>=total} onClick={()=>go(at+size)}><ChevronRight size={14}/></button></nav>;
}
/** A small list that opens under its button. It closes on Escape and when something else is used. */
export function Menu({label,children,title}:{label:ReactNode;children:ReactNode;title?:string}){
  const ref=useRef<HTMLDetailsElement>(null);
  useEffect(()=>{
    const close=(e:Event)=>{const d=ref.current;if(d?.open&&(e instanceof KeyboardEvent?e.key==="Escape":!d.contains(e.target as Node))){d.open=false;if(e instanceof KeyboardEvent)d.querySelector("summary")?.focus()}};
    document.addEventListener("pointerdown",close);document.addEventListener("keydown",close);
    return ()=>{document.removeEventListener("pointerdown",close);document.removeEventListener("keydown",close)};
  },[]);
  return <details className="menu" ref={ref} title={title}><summary>{label}</summary><div onClick={e=>{if((e.target as HTMLElement).closest("button:not([data-stay])"))ref.current!.open=false}}>{children}</div></details>;
}
/** Colour names or codes separated by commas. */
export function Colours({label,value,onChange,max}:{label:string;value:string[];onChange:(v:string[])=>void;max:number}){
  const [text,set]=useState<string>();
  const code=(c:string)=>/#[0-9a-f]{3,8}\b/i.exec(c)?.[0]||c;
  const send=()=>{if(text===undefined)return;const next=text.split(",").map(x=>x.trim()).filter(Boolean).slice(0,max);if(next.join()!==value.join())onChange(next);set(undefined)};
  return <label>{label}<input value={text??value.join(", ")} placeholder="ochre #c98a2b, teal #2f8f83" onChange={e=>set(e.target.value)} onBlur={send} onKeyDown={e=>{if(e.key==="Enter")send()}}/>
    {value.length>0&&<span className="swatches" aria-hidden>{value.map((c,i)=><i key={i} title={c} style={{background:code(c)}}/>)}</span>}</label>;
}
