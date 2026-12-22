"use client";
import {useState} from "react";
import {ago,busy,Choice,Job,waiting} from "./studio";
import {useJobs} from "./store";
import {Go,Page} from "./shell";
import {JobRow} from "./results";

const SHOW:Choice[]=[["","Everything"],["open","Open"],["problem","Problems"],["done","Finished"]];
const problem=(j:Job)=>["failed","interrupted"].includes(j.status);
export default function Queue({go,tell}:{go:Go;tell:(e:unknown)=>void}){
  const jobs=useJobs(),[show,setShow]=useState("");
  // The engine takes the oldest waiting job next, so waiting jobs are shown in that order.
  const running=jobs.filter(j=>busy(j)&&j.status!=="queued"),queued=jobs.filter(j=>j.status==="queued").reverse();
  const groups:[string,string,Job[]][]=[["open","Working now",running],["open","Next",queued],["open","Waiting for you",jobs.filter(waiting)],
    ["problem","Did not finish",jobs.filter(problem)],["done","Finished",jobs.flatMap((j,i)=>["completed","cancelled"].includes(j.status)?[j]:j.status==="review"&&!waiting(j,i,jobs)?[{...j,status:"completed",message:"Reviewed"}]:[])]];
  const shown=groups.filter(([k,,list])=>list.length&&(!show||k===show));
  return <Page title="Queue" note="One job works at a time, so two large models never share the graphics card.">
    <div className="bar"><div className="pick" role="group" aria-label="Show">{SHOW.map(([v,n])=><button type="button" key={v} aria-pressed={show===v} onClick={()=>setShow(v)}>{n}</button>)}</div></div>
    {!shown.length&&<div className="panel offline"><h2>Nothing here</h2><p>{show?"No job matches this view.":"Jobs appear here when you draw, record, render or install something."}</p></div>}
    {shown.map(([,name,list])=><section className="panel queue" key={name}><h2>{name}<span>{list.length}</span></h2>{list.map(j=>{
      const film=!["picture","clip","benchmark","install"].includes(j.action);
      return <JobRow key={j.id} j={j} tell={tell} title={<span className="from">{film?<button type="button" className="link" onClick={()=>go(j.project)}>{j.project_title||"Open the film"}</button>:"No film"}{ago(j.updated||j.created)&&" · "+ago(j.updated||j.created)}</span>}>
        {j.status==="review"&&<button type="button" className="primary" onClick={()=>go(j.project)}>Review in the film</button>}</JobRow>})}</section>)}
  </Page>;
}
