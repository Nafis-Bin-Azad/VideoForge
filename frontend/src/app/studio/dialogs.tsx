"use client";
import {useEffect,useState} from "react";
import {Download} from "lucide-react";
import {base,cloudText,Cut,Shot} from "./studio";
import {Studio,View} from "./store";
import {Dialog,Num,Select} from "./ui";

/** One paid request, shown word for word. Nothing else in the studio can send one. */
export function CloudDialog({cut,s,action,studio,close}:{cut:Cut;s:Shot;action:"images"|"video";studio:Studio;close:()=>void}){
  const [model,setModel]=useState(""),[limit,setLimit]=useState(0),[wait,setWait]=useState(false);
  const prompt=cloudText(cut,s),valid=/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$/.test(model);
  return <Dialog title="Approve one Higgsfield request" close={close}><p>This sends the text below to Higgsfield, asks for the price, and makes one {action==="video"?"clip":"picture"} if it costs no more than your limit. It may use credits you paid for. No files are uploaded.</p>
    <h3>Exact text</h3><pre>{prompt}</pre>
    <label>Model name at Higgsfield<input value={model} onChange={e=>setModel(e.target.value.trim())}/></label>
    <Num label="Most credits to spend" value={limit} min={0} max={100000} step={.01} onChange={setLimit}/>
    <div className="bar"><div className="spacer"/><button onClick={close}>Cancel</button><button className="primary" disabled={!valid||wait} onClick={()=>{setWait(true);studio.attempt(studio.cloud({target:s.id,action,model,max_credits:limit,prompt}));close()}}>Approve this one request</button></div></Dialog>;
}

export function ExportDialog({cut,studio,view,close,watch}:{cut:Cut;studio:Studio;view:View;close:()=>void;watch:(key:string)=>void}){
  useEffect(()=>{void studio.flush().then(()=>studio.check())},[studio]);
  const missing=cut.shots.filter(s=>!s.visual||!s.audio).length;
  const last=view.jobs.find(j=>j.result&&["export","produce"].includes(j.action)&&j.status==="completed");
  return <Dialog title="Export film" close={close}>
    <Select label="Size" value={cut.height} items={[["1080","1080p Full HD"],["1440","1440p. Sharper on YouTube"],["2160","2160p 4K. Slowest"]]} onChange={v=>studio.edit({height:+v})}/>
    {missing>0?<p className="note">{missing} shot{missing>1?"s":""} still need{missing>1?"":"s"} a picture or voice. Finish them before exporting.</p>:
      view.qc.length>0?<div className="concerns"><b>Worth a look first</b><ul>{view.qc.slice(0,30).map((x,i)=><li key={i}>{x}</li>)}</ul></div>:cut.shots.length>0&&<p>Every shot has a picture and voice, and no timing problems were found.</p>}
    <div className="bar"><button className="primary" disabled={view.working||!cut.shots.length||missing>0} onClick={()=>{studio.attempt(studio.run("export"));close()}}>{view.working?"Wait for the current job":"Export now"}</button></div>
    {last&&<><h3>Last finished export{last.revision<view.project.revision?" (the project has changed since)":""}</h3><Downloads path={studio.path} film={last.result}/><button onClick={()=>{watch(last.result);close()}}>Watch it</button></>}</Dialog>;
}
export function Downloads({path,film,all=true}:{path:string;film:string;all?:boolean}){
  const at=`${base}${path}/exports/${film}/`;
  return <div className="bar downloads">{[["film.mp4","Film"],["captions.srt","Subtitles"],...(all?[["files/description.txt","YouTube description"],["files/timeline.otio","For other editors"],["package","Everything (zip)"]]:[])].map(([file,name])=><a key={file} href={at+file} download={file==="package"?"":file}><Download size={13}/>{name}</a>)}</div>;
}
