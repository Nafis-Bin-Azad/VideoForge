"use client";
import {ReactNode,useEffect,useRef,useState} from "react";
import {Upload,X} from "lucide-react";
import {Choice} from "./studio";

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
export function Dialog({title,close,children,wide}:{title:string;close:()=>void;children:ReactNode;wide?:boolean}){
  const ref=useRef<HTMLDialogElement>(null);
  useEffect(()=>{
    const d=ref.current,back=document.activeElement as HTMLElement|null;
    if(d?.showModal)d.showModal();else d?.setAttribute("open","");
    return ()=>back?.focus?.();
  },[]);
  return <dialog ref={ref} className={"dialog"+(wide?" wide":"")} aria-label={title} onCancel={e=>{e.preventDefault();close()}} onMouseDown={e=>{if(e.target===ref.current)close()}}>
    <section><div className="bar"><h2>{title}</h2><div className="spacer"/><button className="ghost" aria-label="Close" onClick={close}><X size={16}/></button></div>{children}</section></dialog>;
}
export function Alert({text,good,close,children}:{text:string;good?:boolean;close:()=>void;children?:ReactNode}){
  return <div role={good?"status":"alert"} className={"alert"+(good?" good":"")}><span>{text}</span>{children}<button className="ghost" onClick={close}>Dismiss</button></div>;
}
