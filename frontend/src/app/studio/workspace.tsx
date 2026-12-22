"use client";
import {useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from "react";
import {ArrowLeft,Check,CloudOff,Film,Keyboard,LayoutGrid,Pause,Play,Plus,Redo2,Square,Undo2} from "lucide-react";
import {ACTIONS,api,base,busy,Health,Shot,shot,STATUS,video} from "./studio";
import {Studio,useLoad,useStudio,View} from "./store";
import {Playhead,shotAt,startTimes} from "./sound";
import Board from "./board";
import Player,{recorded,timedWords} from "./player";
import Timeline from "./timeline";
import ShotEditor from "./shot-editor";
import Cast from "./cast";
import {Assistants,History,Look,Script,Sound} from "./panels";
import {CloudDialog,Downloads,ExportDialog} from "./dialogs";
import {Alert,Dialog} from "./ui";

const TABS=["Shot","Script","Cast","Sound","Look","Assistants","History"] as const;
const STAGES=["research","script","plan","cast","narrate","images","vision","fix","video","preview","export"] as const;
type Tab=typeof TABS[number];
const KEYS=[["Space or K","Play or pause"],["J / L","Back 5 seconds / play, again for double speed"],["Left / Right","Previous / next shot"],["Shift + Left / Right","One second back / forward"],["A","Approve or unlock the shot"],["S","Split at the playhead"],["Ctrl + Z / Ctrl + Shift + Z","Undo / redo"],["Ctrl + S","Save now"],["Shift or Ctrl + click","Select several shots on the storyboard"],["Ctrl + A / Esc","Select all / none"]];

function JobBar({view,studio,watch}:{view:View;studio:Studio;watch:()=>void}){
  const j=view.job,[hidden,hide]=useState("");
  const old=useRef(j&&!busy(j)&&!["review","paused"].includes(j.status)?j.id:"");
  if(!j||old.current===j.id||hidden===j.id+j.status)return null;
  const on=busy(j),cloud=j.action.startsWith("cloud_");
  const act=(op:string)=>studio.attempt(studio.control(op));
  const stage=/^Review (\w+)/.exec(j.message)?.[1];
  return <div className="bar job" data-state={j.status} role="status"><b>{ACTIONS[j.action]||j.action}</b><span>{j.status==="review"?`${stage&&ACTIONS[stage]?ACTIONS[stage]+" is done. ":""}Look it over, change what you like, then continue.`:j.status==="completed"&&j.message==="Complete"?"Done":j.status==="queued"?STATUS.queued:(on&&j.status!=="running"||!j.message?STATUS[j.status]+" ":"")+j.message}</span>
    {on&&<progress aria-label="Progress" max={100} value={j.progress}/>}{on&&<span>{j.progress}%</span>}<div className="spacer"/>
    {on&&!cloud&&j.status!=="pausing"&&j.status!=="cancelling"&&<button onClick={()=>act("pause")}><Pause size={13}/>Pause</button>}
    {j.status==="paused"&&<button className="primary" onClick={()=>act("resume")}><Play size={13}/>Resume</button>}
    {(on&&j.status!=="cancelling"&&!cloud||j.status==="paused")&&<button onClick={()=>act("cancel")}><Square size={12}/>Stop</button>}
    {j.status==="review"&&<button className="primary" onClick={()=>studio.attempt(studio.run(stage==="preview"?"export":"produce"))}><Check size={13}/>Approve and continue</button>}
    {!on&&j.result&&<button onClick={watch}>Watch film</button>}
    {!on&&j.status!=="paused"&&<button className="ghost" onClick={()=>hide(j.id+j.status)}>Hide</button>}</div>;
}

export default function Workspace({studio,home}:{studio:Studio;home:()=>void}){
  const view=useStudio(studio);
  const {cut,working}=view,shots=cut.shots;
  const health=useLoad(()=>api<Health>("/status"),[]);
  const times=shots.map(s=>s.duration+s.id).join(),{starts,total}=useMemo(()=>startTimes(shots),[times]); // eslint-disable-line react-hooks/exhaustive-deps
  const [head]=useState(()=>new Playhead());
  const [current,setCurrent]=useState(shots[0]?.id||"");
  const [tab,setTab]=useState<Tab>(shots.length?"Shot":"Script");
  const [screen,setScreen]=useState<"board"|"player"|"film">("board");
  const [cloud,setCloud]=useState<"images"|"video">();
  const [exporting,setExporting]=useState(false);
  const [help,setHelp]=useState(false);
  const media=useCallback((k:string)=>base+studio.path+"/media/"+k,[studio]);
  const index=Math.max(0,shots.findIndex(s=>s.id===current)),s=shots[index] as Shot|undefined;
  const live=useRef({shots,starts,total,current});
  live.current={shots,starts,total,current};

  // The playhead decides which shot is current.
  useEffect(()=>{
    let raf=0;
    const read=()=>{const {shots,starts}=live.current,now=shots[shotAt(starts,head.t)];if(now)setCurrent(now.id)};
    const follow=()=>{read();if(head.playing)raf=requestAnimationFrame(follow)};
    const off=head.on(()=>{cancelAnimationFrame(raf);follow()});
    return ()=>{off();cancelAnimationFrame(raf)};
  },[head]);
  // When lengths or order change, stay at the same place inside the same shot.
  const before=useRef({starts,shots});
  useLayoutEffect(()=>{
    const old=before.current;
    before.current={starts,shots};
    if(old.starts===starts||head.playing)return;
    const was=old.shots.findIndex(x=>x.id===live.current.current),now=shots.findIndex(x=>x.id===live.current.current);
    if(now>=0)head.seek(starts[now]+Math.min(Math.max(0,head.t-(old.starts[was]??head.t)),shots[now].duration-.01));
    else if(shots.length){const i=Math.min(Math.max(0,was),shots.length-1);head.seek(starts[i])}
  },[starts,shots,head]);
  const pick=useCallback((id:string)=>{
    const {shots,starts}=live.current,i=shots.findIndex(x=>x.id===id);
    if(i>=0){setCurrent(id);head.seek(starts[i])}
  },[head]);
  const choose=useCallback((id:string)=>{pick(id);setTab(t=>t==="Script"&&document.activeElement?.closest(".scriptline")?t:"Shot")},[pick]);
  const open=useCallback((id:string)=>{pick(id);setScreen("player");setTab("Shot")},[pick]);
  const step=useCallback((n:number)=>{const {shots,current}=live.current,i=shots.findIndex(x=>x.id===current)+n;if(shots[i])pick(shots[i].id)},[pick]);
  const move=useCallback((from:number,to:number)=>{
    const id=live.current.shots[from]?.id,target=live.current.shots[to]?.id;
    if(!id||!target||id===target)return;
    setCurrent(id);live.current.current=id;
    studio.restructure(c=>{
      const list=[...c.shots],a=list.findIndex(x=>x.id===id),b=list.findIndex(x=>x.id===target);
      if(a<0||b<0)return c;
      const [one]=list.splice(a,1);
      // A moved shot joins the chapter it lands in.
      list.splice(b,0,one.approved?one:{...one,chapter:c.shots[b].chapter});
      return {...c,shots:list};
    });
  },[studio]);
  const act=useMemo(()=>({pick:choose,move,change:studio.change}),[choose,move,studio]);
  const add=()=>{
    const fresh=shot("",{chapter:s?.chapter||""});
    const after=s?.id;
    if(studio.restructure(c=>{const list=[...c.shots];list.splice(after?list.findIndex(x=>x.id===after)+1:list.length,0,fresh);return {...c,shots:list}})){setCurrent(fresh.id);live.current.current=fresh.id;setTab("Shot")}
  };
  const split=useCallback(async()=>{
    const {shots,starts,current}=live.current,i=shots.findIndex(x=>x.id===current),now=shots[i],at=+(head.t-starts[i]).toFixed(3);
    if(!now||now.approved)return;
    if(at<.12||at>now.duration-.12){studio.tell("Move the playhead to where the shot should be divided, then split.");return}
    const spoken=now.audio?await recorded(studio.path,now.audio).catch(()=>undefined):undefined;
    const later=studio.snapshot().cut.shots.find(x=>x.id===now.id);
    if(!later||later.approved||later.line!==now.line||later.audio!==now.audio||later.duration!==now.duration)return;
    // Each half keeps the words that are heard in it, so the captions stay complete.
    const list=now.line.split(/\s+/).filter(Boolean),n=timedWords({...now,caption:""},spoken,Math.max(.1,now.duration-now.pause)).filter(w=>(w[1]+w[2])/2<at).length,second=shot().id;
    studio.restructure(c=>({...c,shots:c.shots.flatMap(x=>x.id!==now.id?[x]:[
      {...x,duration:at,audio_trimmed:true,pause:0,line:list.slice(0,n).join(" "),caption:""},
      {...x,id:second,duration:+(x.duration-at).toFixed(3),line:list.slice(n).join(" "),caption:"",audio_offset:x.audio_offset+at,audio_trimmed:x.audio_trimmed,offset:x.offset+(video(x.visual)?at:0),effect:"",transition:"cut",takes:[]}])}));
  },[head,studio]);
  const remove=()=>{if(s){const id=s.id;studio.restructure(c=>({...c,shots:c.shots.filter(x=>x.id!==id)}))}};
  const run=(action:string)=>studio.attempt(studio.run(action));
  const watch=(key:string)=>{head.pause();studio.show(key);setScreen("film")};
  const place=useCallback((id:string,i:number,x:number,y:number)=>{
    const now=studio.snapshot().cut.shots.find(q=>q.id===id);
    if(!now)return;
    studio.change(id,{layers:now.layers.map((l,j)=>j!==i?l:{...l,x,y,end_x:l.end_x===l.x&&l.end_y===l.y?x:l.end_x,end_y:l.end_x===l.x&&l.end_y===l.y?y:l.end_y})});
  },[studio]);
  const play=useCallback(()=>{if(head.playing)head.pause();else if(live.current.shots.length){setScreen("player");head.play()}},[head]);

  useEffect(()=>{
    const keys=(e:KeyboardEvent)=>{
      const el=e.target as HTMLElement,ctrl=e.ctrlKey||e.metaKey,key=e.key.toLowerCase();
      if(ctrl&&key==="s"){e.preventDefault();void studio.flush();return}
      if(document.querySelector("dialog[open]"))return;
      const typing=el.closest?.("textarea,select,input:not([type=checkbox],[type=range])");
      // These boxes are not part of the film, so undo belongs to the browser there.
      if(ctrl&&(key==="z"||key==="y")&&el.closest?.("[data-local]"))return;
      if(ctrl&&(key==="z"||key==="y")&&(!typing||key==="z")){e.preventDefault();studio.travel(key==="z"&&!e.shiftKey);return}
      if(typing||ctrl||e.altKey)return;
      if(key===" "&&el.closest?.("button,a,summary,input,video,audio")&&!el.closest("[data-seek]"))return;
      if(key.startsWith("arrow")&&el.closest?.("input[type=range],video,audio,[role=radiogroup]"))return;
      const at=live.current.shots.find(x=>x.id===live.current.current);
      if(key===" "||key==="k")play();
      else if(key==="j")head.seek(head.t-5);
      else if(key==="l"){setScreen("player");head.play(head.playing?Math.min(2,head.rate*2):1)}
      else if(key==="arrowleft")e.shiftKey?head.seek(head.t-1):step(-1);
      else if(key==="arrowright")e.shiftKey?head.seek(Math.min(live.current.total-.01,head.t+1)):step(1);
      else if(key==="a"&&at)studio.change(at.id,{approved:!at.approved});
      else if(key==="s")void split();
      else if(e.key==="?")setHelp(true);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown",keys);
    return ()=>window.removeEventListener("keydown",keys);
  },[studio,head,play,step,split]);
  useEffect(()=>{
    if(!view.dirty&&!view.refused)return;
    const warn=(e:BeforeUnloadEvent)=>{e.preventDefault();e.returnValue=true};
    window.addEventListener("beforeunload",warn);
    return ()=>window.removeEventListener("beforeunload",warn);
  },[view.dirty,view.refused]);
  // A finished film opens by itself, once.
  const seen=useRef(view.job?.id+(view.job?.result||""));
  useEffect(()=>{
    const j=view.job,mark=j?.id+(j?.result||"");
    if(j?.result&&!busy(j)&&seen.current!==mark){head.pause();setScreen("film")}
    seen.current=mark;
  },[view.job,head]);
  useEffect(()=>{if(shots.length&&!current)setCurrent(shots[0].id)},[shots,current]);

  const done=shots.length>0&&shots.every(x=>x.visual&&x.audio);
  const shared={cut,studio,working,media};
  return <div className="work">
    <header className="bar top"><button className="ghost" onClick={home}><ArrowLeft size={15}/>Films</button><h1 title={cut.title}>{cut.title}</h1>
      <span className="saved" data-bad={view.offline||view.refused>0||undefined}>{view.offline?<><CloudOff size={12}/>Not saved yet</>:view.refused?"1 change not saved":view.saving?"Saving…":view.dirty?"Editing…":"Saved"}</span>
      <button className="ghost" aria-label="Undo" title="Undo (Ctrl+Z)" disabled={!view.canUndo} onClick={()=>studio.travel(true)}><Undo2 size={15}/></button><button className="ghost" aria-label="Redo" title="Redo (Ctrl+Shift+Z)" disabled={!view.canRedo} onClick={()=>studio.travel(false)}><Redo2 size={15}/></button>
      <button className="ghost" aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)" onClick={()=>setHelp(true)}><Keyboard size={15}/></button><div className="spacer"/>
      {cut.mode!=="manual"&&view.job?.status!=="review"&&!done&&<button className="primary" disabled={working} title="Runs every step that is not finished yet" onClick={()=>run("produce")}><Play size={14}/>{shots.length?"Continue production":"Start production"}</button>}
      <button disabled={working||!done} title={done?"A quick, small version of the whole film":"Every shot needs a picture and voice first"} onClick={()=>run("preview")}>Render preview</button>
      <button className={done||cut.mode==="manual"?"primary":""} disabled={!shots.length} onClick={()=>setExporting(true)}><Film size={14}/>Export</button></header>
    <JobBar view={view} studio={studio} watch={()=>watch(view.job!.result)}/>
    {view.notice&&<Alert text={view.notice.text} good={view.notice.good} close={()=>studio.tell("")}>{view.refused>0&&<button onClick={studio.dropRefused}>Drop that change</button>}</Alert>}
    <div className="middle"><section className="main"><div className="bar views" role="tablist" aria-label="View">
        <button role="tab" aria-selected={screen==="board"} onClick={()=>{head.pause();setScreen("board")}}><LayoutGrid size={14}/>Storyboard</button><button role="tab" aria-selected={screen==="player"} onClick={()=>setScreen("player")}><Play size={14}/>Player</button>
        {view.film&&<button role="tab" aria-selected={screen==="film"} onClick={()=>{head.pause();setScreen("film")}}><Film size={14}/>Rendered film</button>}
        <div className="spacer"/><button disabled={working} onClick={add}><Plus size={13}/>Shot</button></div>
      <div className="bar views stages" role="toolbar" aria-label="Production stages">{STAGES.map(a=><button key={a} disabled={working||(a==="script"?shots.length>0:a!=="research"&&a!=="cast"&&!shots.length)} onClick={()=>a==="export"?setExporting(true):run(a)}>{ACTIONS[a]}</button>)}</div>
      {screen==="film"&&view.film?<div className="player"><div className="screen"><video className="film" key={view.film} controls src={`${base}${studio.path}/exports/${view.film}/film.mp4`}/></div><div className="bar transport"><Downloads path={studio.path} film={view.film} all={view.jobs.find(j=>j.result===view.film)?.action!=="preview"}/></div></div>:
       screen==="player"?<Player cut={cut} starts={starts} total={total} head={head} media={media} place={place}/>:
       shots.length?<Board cut={cut} studio={studio} current={current} pick={choose} open={open} media={media} working={working}/>:
       <div className="blank start"><h2>{working?"Working on it":"No shots yet"}</h2><p>{working?"Shots appear here as soon as the script is written.":cut.mode==="manual"?"Write the script on the right, paste your own, or add a shot.":"Start production and the studio works through sources, script, voice and pictures. Or write the script yourself on the right."}</p>
        {!working&&cut.mode!=="manual"&&view.job?.status!=="review"&&<button className="primary" onClick={()=>run("produce")}><Play size={14}/>Start production</button>}</div>}
    </section>
    <section className="editor" onFocus={e=>{if((e.target as HTMLElement).matches("textarea,input,select"))head.pause()}}><div className="tabs" role="tablist" aria-label="Edit">{TABS.map(t=><button key={t} role="tab" aria-selected={tab===t} onClick={()=>setTab(t)}>{t}</button>)}</div>
      <div className="pane" role="tabpanel" aria-label={tab}>
        {tab==="Shot"&&(s?<ShotEditor cut={cut} s={s} index={index} studio={studio} media={media} working={working} health={health.value} split={split} remove={remove} cloud={a=>studio.attempt(studio.flush().then(ok=>{if(ok)setCloud(a)}))}/>:<p className="none">Select or add a shot.</p>)}
        {tab==="Script"&&<Script {...shared} pick={pick}/>}{tab==="Cast"&&<Cast {...shared}/>}{tab==="Sound"&&<Sound {...shared}/>}{tab==="Look"&&<Look {...shared} health={health.value}/>}
        {tab==="Assistants"&&<Assistants {...shared} health={health.value}/>}{tab==="History"&&<History {...shared} view={view} watch={watch}/>}</div></section></div>
    {shots.length>0&&<Timeline cut={cut} starts={starts} total={total} head={head} current={current} media={media} act={act} busy={working}/>}
    {cloud&&s&&<CloudDialog cut={cut} s={s} action={cloud} studio={studio} close={()=>setCloud(undefined)}/>}
    {exporting&&<ExportDialog cut={cut} studio={studio} view={view} close={()=>setExporting(false)} watch={watch}/>}
    {help&&<Dialog title="Keyboard shortcuts" close={()=>setHelp(false)}><dl className="keys">{KEYS.map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl></Dialog>}
  </div>;
}
