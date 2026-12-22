"use client";
import {ReactNode} from "react";
import {Boxes,Clapperboard,Cpu,Home,ImagePlus,ListVideo,Settings,Users} from "lucide-react";
import {busy,waiting as waits} from "./studio";
import {useJobs} from "./store";

export const PLACES=[["","Dashboard",Home],["pictures","Picture studio",ImagePlus],["videos","Video studio",Clapperboard],["characters","Characters",Users],
  ["assets","Asset library",Boxes],["models","Models",Cpu],["queue","Queue",ListVideo],["settings","Settings",Settings]] as const;
export type Go=(to:string)=>void;
/** Something handed from one place to the next, for example a picture that should start a clip. */
export const carry:{value?:unknown}={};
export function take<T>():T|undefined{const v=carry.value as T|undefined;carry.value=undefined;return v}

/** The places that are always there. Real links, so they open in a new tab too. */
export function Rail({place,go}:{place:string;go:Go}){
  const jobs=useJobs(),running=jobs.filter(busy).length,waiting=jobs.filter(waits).length;
  return <nav className="rail-nav" aria-label="Studio">{PLACES.map(([id,name,Icon])=>{
    const count=id==="queue"?running+waiting:0;
    return <a key={id} href={id?"/studio?p="+id:"/studio"} aria-current={place===id?"page":undefined} aria-label={name+(count?`, ${count} open`:"")} title={name}
      onClick={e=>{if(e.ctrlKey||e.metaKey||e.shiftKey||e.button)return;e.preventDefault();go(id)}}><Icon size={18} aria-hidden/><span>{name}</span>{count>0&&<b data-on={running>0||undefined}>{count}</b>}</a>;
  })}</nav>;
}
export function Page({title,note,actions,children,wide}:{title:string;note?:string;actions?:ReactNode;children:ReactNode;wide?:boolean}){
  return <main className={"place"+(wide?" wide":"")}><header className="bar"><div><h1>{title}</h1>{note&&<p>{note}</p>}</div><div className="spacer"/>{actions}</header>{children}</main>;
}
