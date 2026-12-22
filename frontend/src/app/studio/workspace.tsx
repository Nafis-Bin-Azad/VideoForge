"use client";
import {useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from "react";
import {Check,ChevronDown,CloudOff,Film,Keyboard,Pause,Play,Plus,Redo2,Square,Undo2} from "lucide-react";
import {ACTIONS,api,base,busy,Cut,Health,Job,Shot,shot,STATUS,video} from "./studio";
import {Studio,useLoad,useStudio,View} from "./store";
import {Playhead,shotAt,startTimes} from "./sound";
import Board from "./board";
import Player,{recorded,timedWords} from "./player";
import Timeline from "./timeline";
import ShotEditor from "./shot-editor";
import Cast from "./cast";
import Research from "./research";
import Script,{doubts} from "./script";
import Audio from "./audio";
import YouTube from "./youtube";
import History from "./history";
import Look from "./look";
import {CloudDialog,Downloads,ExportDialog} from "./dialogs";
import {Alert,Dialog,Menu} from "./ui";

export const SPACES=["Research","Script","Storyboard","Characters","Audio","Timeline","YouTube","History","Look"] as const;
export type Space=typeof SPACES[number];
const STAGES=["research","script","plan","cast","elements","narrate","images","vision","fix","video","music","sounds","preview","export","publish","thumbnails"] as const;
/** Where the result of a step is looked at. */
const WHERE:Record<string,Space>={research:"Research",verify:"Script",script:"Script",plan:"Storyboard",cast:"Characters",views:"Characters",elements:"Characters",narrate:"Audio",music:"Audio",sounds:"Audio",
  images:"Storyboard",vision:"Storyboard",fix:"Storyboard",edit:"Storyboard",video:"Storyboard",upscale:"Storyboard",preview:"Timeline",export:"Timeline",publish:"YouTube",thumbnails:"YouTube"};
const stageOf=(j?:Job)=>j?.status==="review"?/^Review (\w+)/.exec(j.message)?.[1]:undefined;
/** The workspace where the next decision waits. */
export function attention(cut:Cut,job?:Job):Space{
  const stage=stageOf(job)||(job?.status==="failed"?job.action:"");
  if(stage&&WHERE[stage])return WHERE[stage];
  if(!cut.shots.length)return cut.dossier.angles.length&&!cut.dossier.angle?"Research":"Script";
  if(cut.shots.every(s=>s.visual&&s.audio))return job?.action==="export"&&job.status==="completed"&&!cut.publish.title?"YouTube":cut.shots.some(s=>s.concerns.length&&!s.approved)?"Storyboard":"Timeline";
  return "Storyboard";
}
/** What is still open in a workspace, as a number beside its name. */
export function open_(cut:Cut):Partial<Record<Space,[number,string]>>{
  const n=(f:(s:Shot)=>boolean)=>cut.shots.filter(f).length;
  const list:Partial<Record<Space,[number,string]>>={Research:[cut.dossier.claims.filter(c=>c.status==="doubtful").length,"doubtful claims"],Script:[doubts(cut.review).by.size,"lines with a doubtful claim"],
    Storyboard:[n(s=>!s.visual||!s.approved&&s.concerns.length>0),"shots without a picture or with a finding"],Audio:[n(s=>!s.audio&&!!s.line.trim()),"shots without voice"],Characters:[cut.cast.filter(c=>!c.sheet).length,"characters without a design"]};
  return list;
}
const KEYS=[["Space or K","Play or pause"],["J / L","Back 5 seconds / play, again for double speed"],["Left / Right","Previous / next shot"],["Shift + Left / Right","One second back / forward"],["A","Approve or unlock the shot"],["S","Split at the playhead"],["Alt + 1 to 9","Open a workspace"],["Ctrl + Z / Ctrl + Shift + Z","Undo / redo"],["Ctrl + S","Save now"],["Shift or Ctrl + click","Select several shots on the storyboard"],["Ctrl + A / Esc","Select all / none"]];

function JobBar({view,studio,watch,look,at}:{view:View;studio:Studio;watch:()=>void;look:(s:Space)=>void;at:Space}){
  const j=view.job,[hidden,hide]=useState("");
  const old=useRef(j&&!busy(j)&&!["review","paused"].includes(j.status)?j.id:"");
  if(!j||old.current===j.id||hidden===j.id+j.status)return null;
  const on=busy(j),cloud=j.action.startsWith("cloud_");
  const act=(op:string)=>studio.attempt(studio.control(op));
  const stage=stageOf(j),there=stage?WHERE[stage]:undefined;
  return <div className="bar job" data-state={j.status} role="status"><b>{ACTIONS[j.action]||j.action}</b><span>{j.status==="review"?`${stage&&ACTIONS[stage]?ACTIONS[stage]+" is done. ":""}Look it over, change what you like, then continue.`:j.status==="completed"&&j.message==="Complete"?"Done":j.status==="queued"?STATUS.queued:(on&&j.status!=="running"||!j.message?STATUS[j.status]+" ":"")+j.message}</span>
    {on&&<progress aria-label="Progress" max={100} value={j.progress}/>}{on&&<span>{j.progress}%</span>}<div className="spacer"/>
    {on&&!cloud&&j.status!=="pausing"&&j.status!=="cancelling"&&<button onClick={()=>act("pause")}><Pause size={13}/>Pause</button>}
    {j.status==="paused"&&<button className="primary" onClick={()=>act("resume")}><Play size={13}/>Resume</button>}
    {(on&&j.status!=="cancelling"&&!cloud||j.status==="paused")&&<button onClick={()=>act("cancel")}><Square size={12}/>Stop</button>}
    {there&&there!==at&&<button onClick={()=>look(there)}>Look it over</button>}
    {j.status==="review"&&<button className="primary" onClick={()=>studio.attempt(studio.run(stage==="preview"?"export":"produce"))}><Check size={13}/>Approve and continue</button>}
    {!on&&j.result&&<button onClick={watch}>Watch film</button>}
    {!on&&j.status!=="paused"&&<button className="ghost" onClick={()=>hide(j.id+j.status)}>Hide</button>}</div>;
}

function remembered(id:string):Space|undefined{
  const q=new URLSearchParams(location.search),w=q.get("w");
  return q.get("p")===id?SPACES.find(s=>s===w):undefined;
}
export default function Workspace({studio}:{studio:Studio}){
  const view=useStudio(studio);
  const {cut,working}=view,shots=cut.shots;
  const health=useLoad(()=>api<Health>("/status"),[]);
  const times=shots.map(s=>s.duration+s.id).join(),{starts,total}=useMemo(()=>startTimes(shots),[times]); // eslint-disable-line react-hooks/exhaustive-deps
  const [head]=useState(()=>new Playhead());
  const [current,setCurrent]=useState(shots[0]?.id||"");
  const [space,setSpace]=useState<Space>(()=>remembered(view.project.id)||attention(cut,view.job));
  const [film,setFilm]=useState(false);
  const [cloud,setCloud]=useState<"images"|"video">();
  const [exporting,setExporting]=useState(false);
  const [help,setHelp]=useState(false);
  const media=useCallback((k:string)=>base+studio.path+"/media/"+k,[studio]);
  const index=Math.max(0,shots.findIndex(s=>s.id===current)),s=shots[index] as Shot|undefined;
  const live=useRef({shots,starts,total,current});
  live.current={shots,starts,total,current};

  const look=useCallback((to:Space)=>{
    // Some boxes save when they are left. A shortcut takes them away without leaving them.
    const box=document.activeElement as HTMLElement|null;
    if(box?.matches("input,textarea"))box.blur();
    setSpace(to);
    if(to!=="Timeline")head.pause();
    // The address keeps the workspace, so a reload returns to it.
    const q=new URLSearchParams(location.search);
    if(q.get("p")===studio.snapshot().project.id){q.set("w",to);history.replaceState(history.state,"","/studio?"+q)}
  },[head,studio]);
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
  const open=useCallback((id:string)=>{pick(id);setFilm(false);look("Timeline")},[pick,look]);
  const edit=useCallback((id:string)=>{pick(id);look("Storyboard")},[pick,look]);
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
  const act=useMemo(()=>({pick,move,change:studio.change,patch:studio.patch}),[pick,move,studio]);
  const add=()=>{
    const fresh=shot("",{chapter:s?.chapter||""});
    const after=s?.id;
    if(studio.restructure(c=>{const list=[...c.shots];list.splice(after?list.findIndex(x=>x.id===after)+1:list.length,0,fresh);return {...c,shots:list}})){setCurrent(fresh.id);live.current.current=fresh.id}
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
      {...x,duration:at,audio_trimmed:true,pause:0,line:list.slice(0,n).join(" "),caption:"",sounds:x.sounds.filter(q=>q.at<at)},
      {...x,id:second,duration:+(x.duration-at).toFixed(3),line:list.slice(n).join(" "),caption:"",audio_offset:x.audio_offset+at,audio_trimmed:x.audio_trimmed,offset:x.offset+(video(x.visual)?at:0),effect:"",sounds:x.sounds.filter(q=>q.at>=at).map(q=>({...q,at:+(q.at-at).toFixed(3)})),transition:"cut",takes:[]}])}));
  },[head,studio]);
  const remove=()=>{if(s){const id=s.id;studio.restructure(c=>({...c,shots:c.shots.filter(x=>x.id!==id)}))}};
  const run=(action:string)=>studio.attempt(studio.run(action));
  const watch=(key:string)=>{head.pause();studio.show(key);setFilm(true);look("Timeline")};
  const place=useCallback((id:string,i:number,x:number,y:number)=>{
    const now=studio.snapshot().cut.shots.find(q=>q.id===id);
    if(!now)return;
    studio.change(id,{layers:now.layers.map((l,j)=>j!==i?l:{...l,x,y,end_x:l.end_x===l.x&&l.end_y===l.y?x:l.end_x,end_y:l.end_x===l.x&&l.end_y===l.y?y:l.end_y})});
  },[studio]);
  const play=useCallback(()=>{if(head.playing)head.pause();else if(live.current.shots.length){setFilm(false);look("Timeline");head.play()}},[head,look]);

  useEffect(()=>{
    const keys=(e:KeyboardEvent)=>{
      const el=e.target as HTMLElement,ctrl=e.ctrlKey||e.metaKey,key=e.key.toLowerCase();
      if(ctrl&&key==="s"){e.preventDefault();void studio.flush();return}
      if(document.querySelector("dialog[open]"))return;
      const typing=el.closest?.("textarea,select,input:not([type=checkbox],[type=range])");
      // These boxes are not part of the film, so undo belongs to the browser there.
      if(ctrl&&(key==="z"||key==="y")&&el.closest?.("[data-local]"))return;
      if(ctrl&&(key==="z"||key==="y")&&(!typing||key==="z")){e.preventDefault();studio.travel(key==="z"&&!e.shiftKey);return}
      if(e.altKey&&!ctrl&&/^[1-9]$/.test(e.key)){e.preventDefault();look(SPACES[+e.key-1]);return}
      if(typing||ctrl||e.altKey)return;
      if(e.key==="?"){e.preventDefault();setHelp(true);return}
      // These keys act on the shot and the player, so they only work where both can be seen.
      if(space!=="Storyboard"&&space!=="Timeline")return;
      if(key===" "&&el.closest?.("button,a,summary,input,video,audio")&&!el.closest("[data-seek]"))return;
      if(key.startsWith("arrow")&&el.closest?.("input[type=range],video,audio,[role=radiogroup]"))return;
      const at=live.current.shots.find(x=>x.id===live.current.current);
      if(key===" "||key==="k")play();
      else if(key==="j")head.seek(head.t-5);
      else if(key==="l"){setFilm(false);look("Timeline");head.play(head.playing?Math.min(2,head.rate*2):1)}
      else if(key==="arrowleft")e.shiftKey?head.seek(head.t-1):step(-1);
      else if(key==="arrowright")e.shiftKey?head.seek(Math.min(live.current.total-.01,head.t+1)):step(1);
      else if(key==="a"&&at)studio.change(at.id,{approved:!at.approved});
      else if(key==="s")void split();
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown",keys);
    return ()=>window.removeEventListener("keydown",keys);
  },[studio,head,play,step,split,look,space]);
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
    if(j?.result&&!busy(j)&&seen.current!==mark){head.pause();setFilm(true);look("Timeline")}
    seen.current=mark;
  },[view.job,head,look]);
  useEffect(()=>{if(shots.length&&!current)setCurrent(shots[0].id)},[shots,current]);

  const done=shots.length>0&&shots.every(x=>x.visual&&x.audio),todo=useMemo(()=>open_(cut),[cut]);
  const shared={cut,studio,working,media};
  const editor=<section className="editor" aria-label="Shot" onFocus={e=>{if((e.target as HTMLElement).matches("textarea,input,select"))head.pause()}}><div className="pane">
    {s?<ShotEditor cut={cut} s={s} index={index} studio={studio} media={media} working={working} health={health.value} split={split} remove={remove} cloud={a=>studio.attempt(studio.flush().then(ok=>{if(ok)setCloud(a)}))}/>:<p className="none">Select or add a shot.</p>}</div></section>;
  const empty=<div className="blank start"><h2>{working?"Working on it":"No shots yet"}</h2><p>{working?"Shots appear here as soon as the script is written.":"Write the script first, or add a single shot."}</p>
    {!working&&<div className="bar"><button className="primary" onClick={()=>look("Script")}>Open the script</button><button onClick={add}><Plus size={13}/>Add a shot</button></div>}</div>;
  return <div className="work">
    <header className="bar top"><h1 title={cut.title}>{cut.title}</h1>
      <span className="saved" role="status" data-bad={view.offline||view.refused>0||undefined}>{view.offline?<><CloudOff size={12}/>Not saved yet</>:view.refused?"1 change not saved":view.saving?"Saving…":view.dirty?"Editing…":"Saved"}</span>
      <button className="ghost" aria-label="Undo" title="Undo (Ctrl+Z)" disabled={!view.canUndo} onClick={()=>studio.travel(true)}><Undo2 size={15}/></button><button className="ghost" aria-label="Redo" title="Redo (Ctrl+Shift+Z)" disabled={!view.canRedo} onClick={()=>studio.travel(false)}><Redo2 size={15}/></button>
      <button className="ghost keyshelp" aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)" onClick={()=>setHelp(true)}><Keyboard size={15}/></button><div className="spacer"/>
      <Menu label={<>Run a step<ChevronDown size={13}/></>} title="Every production step on its own"><div role="toolbar" aria-label="Production steps">{STAGES.map(a=><button key={a} disabled={working||(a==="script"?shots.length>0:a==="elements"?!cut.elements.length:a!=="research"&&a!=="cast"&&!shots.length)} onClick={()=>a==="export"?setExporting(true):run(a)}>{ACTIONS[a]}</button>)}</div></Menu>
      {cut.mode!=="manual"&&view.job?.status!=="review"&&!done&&<button className="primary" disabled={working} title="Runs every step that is not finished yet" onClick={()=>run("produce")}><Play size={14}/>{shots.length?"Continue production":"Start production"}</button>}
      <button className={done||cut.mode==="manual"?"primary":""} disabled={!shots.length} onClick={()=>setExporting(true)}><Film size={14}/>Export</button></header>
    <nav className="tabs" role="tablist" aria-label="Workspaces">{SPACES.map(t=>{const [n,what]=todo[t]||[0,""];return <button key={t} role="tab" aria-selected={space===t} aria-label={n?`${t}, ${n} ${what}`:t} title={n?`${n} ${what}`:undefined} onClick={()=>look(t)}>{t}{n>0&&<b>{n}</b>}</button>})}</nav>
    <JobBar view={view} studio={studio} watch={()=>watch(view.job!.result)} look={look} at={space}/>
    {view.notice&&<Alert text={view.notice.text} good={view.notice.good} close={()=>studio.tell("")}>{view.refused>0&&<button onClick={studio.dropRefused}>Drop that change</button>}</Alert>}
    {space==="Storyboard"?<div className="middle"><section className="main" role="tabpanel" aria-label="Storyboard">{shots.length?<Board cut={cut} studio={studio} current={current} pick={pick} open={open} media={media} working={working} add={add}/>:empty}</section>{editor}</div>:
     space==="Timeline"?<><div className="middle"><section className="main" role="tabpanel" aria-label="Timeline">
        {(view.film||shots.length>0)&&<div className="bar views"><div className="pick" role="group" aria-label="What to watch"><button aria-pressed={!film||!view.film} onClick={()=>setFilm(false)}>Live player</button><button aria-pressed={film&&!!view.film} disabled={!view.film} title={view.film?undefined:"Render a preview or an export first"} onClick={()=>{head.pause();setFilm(true)}}>Rendered film</button></div><div className="spacer"/>
          <button disabled={working||!done} title={done?"A quick, small version of the whole film":"Every shot needs a picture and voice first"} onClick={()=>run("preview")}>Render preview</button><button disabled={working} onClick={add}><Plus size={13}/>Shot</button></div>}
        {film&&view.film?<div className="player"><div className="screen"><video className="film" key={view.film} controls src={`${base}${studio.path}/exports/${view.film}/film.mp4`}/></div><div className="bar transport"><Downloads path={studio.path} film={view.film} all={view.jobs.find(j=>j.result===view.film)?.action!=="preview"}/></div></div>:
         shots.length?<Player cut={cut} starts={starts} total={total} head={head} media={media} place={place}/>:empty}</section>{editor}</div>
       {shots.length>0&&<Timeline cut={cut} starts={starts} total={total} head={head} current={current} media={media} act={act} busy={working}/>}</>:
     <div className="scrollpage" role="tabpanel" aria-label={space} key={space}>
       {space==="Research"&&<Research {...shared}/>}{space==="Script"&&<Script {...shared} pick={pick}/>}{space==="Characters"&&<Cast {...shared}/>}{space==="Audio"&&<Audio {...shared} open={edit}/>}
       {space==="YouTube"&&<YouTube {...shared}/>}{space==="Look"&&<Look {...shared} health={health.value}/>}{space==="History"&&<History {...shared} view={view} watch={watch}/>}</div>}
    {cloud&&s&&<CloudDialog cut={cut} s={s} action={cloud} studio={studio} close={()=>setCloud(undefined)}/>}
    {exporting&&<ExportDialog cut={cut} studio={studio} view={view} close={()=>setExporting(false)} watch={watch}/>}
    {help&&<Dialog title="Keyboard shortcuts" close={()=>setHelp(false)}><dl className="keys">{KEYS.map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl></Dialog>}
  </div>;
}
