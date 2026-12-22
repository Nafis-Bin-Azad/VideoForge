"use client";
import {useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from "react";
import {Pause,Play,SkipBack,SkipForward} from "lucide-react";
import {api,base,clock,Cut,Receipt,Shot,video} from "./studio";
import {audio as context,known,Mixer,Playhead,shotAt} from "./sound";
import {camera,cameraStyle,change,layerAt,passing,Picture,presence,vary} from "./frame";

type Word=[text:string,start:number,end:number];
const receipts=new Map<string,Word[]|undefined>();
const loading=new Map<string,Promise<unknown>>();
/** When each word of a recording is spoken, if known. path is the project's, as in Studio. */
export async function recorded(path:string,audio:string){
  if(!receipts.has(audio)){
    if(!loading.has(audio))loading.set(audio,api<Receipt>(path+"/receipts/"+audio).then(r=>receipts.set(audio,r.source.words as Word[]|undefined)).finally(()=>loading.delete(audio)));
    await loading.get(audio);
  }
  return receipts.get(audio);
}
const plain=(w:string)=>w.replace(/[^\p{L}\p{N}_]/gu,"").toLowerCase();
/** Word times inside a shot: the recorded times when they match the text, otherwise by word length. */
export function timedWords(s:Shot,spoken:Word[]|undefined,seconds:number):Word[]{
  const text=(s.caption||s.line).split(/\s+/).filter(Boolean);
  const names=(spoken||[]).map(w=>plain(w[0])),wanted=text.map(plain);
  let found=-1;
  for(let i=0;wanted.length&&i+wanted.length<=names.length;i++)
    if(wanted.every((w,j)=>w===names[i+j])&&(found<0||Math.abs(spoken![i][1]-s.audio_offset)<Math.abs(spoken![found][1]-s.audio_offset)))found=i;
  if(found>=0)return text.map((w,j)=>[w,spoken![found+j][1]-s.audio_offset,spoken![found+j][2]-s.audio_offset]);
  const weight=(w:string)=>w.length+(/[.?!,;:]$/.test(w)?4:1),all=text.reduce((n,w)=>n+weight(w),0);
  let t=0;
  return text.map(w=>{const from=t;t+=seconds*weight(w)/all;return [w,from,t]});
}
/** The phrase on screen at a moment, and which of its words is being spoken. */
export function captionAt(words:Word[],local:number,room:number){
  const groups:Word[][]=[];
  let size=0;
  for(const w of words){
    const last=groups.at(-1);
    if(!last||size+w[0].length>room||/[.?!]["'”’)]*$/.test(last.at(-1)![0])&&last.length>2){groups.push([w]);size=w[0].length+1}
    else{last.push(w);size+=w[0].length+1}
  }
  const i=groups.findLastIndex(g=>g[0][1]<=local);
  if(i<0||local>groups[i].at(-1)![2]+.5)return {text:[] as string[],now:-1};
  return {text:groups[i].map(w=>w[0]),now:groups[i].findLastIndex(w=>w[1]<=local)};
}

export default function Player({cut,starts,total,head,media,place}:{
  cut:Cut;starts:number[];total:number;head:Playhead;media:(k:string)=>string;
  place:(id:string,i:number,x:number,y:number)=>void;
}){
  const [at,setAt]=useState(()=>shotAt(starts,head.t));
  const [,redraw]=useState(0);
  const [caption,setCaption]=useState<{text:string[];now:number}>({text:[],now:-1});
  const [live,setLive]=useState(true);
  const frame=useRef<HTMLDivElement>(null);
  const veil=useRef<HTMLDivElement>(null);
  const time=useRef<HTMLSpanElement>(null);
  const bar=useRef<HTMLInputElement>(null);
  const mixer=useRef<Mixer>(null);
  const flips=useMemo(()=>vary(cut.shots),[cut.shots]);
  const data=useRef({cut,starts,total,live,flips});
  data.current={cut,starts,total,live,flips};
  const style=cut.captions==="words"?"words":"line";
  const shots=cut.shots;
  const near=shots.slice(Math.max(0,at-1),at+4);

  const paint=useCallback(()=>{
    const {cut,starts,total,live,flips}=data.current,root=frame.current;
    if(!root||!cut.shots.length)return;
    const i=shotAt(starts,head.t),s=cut.shots[i],local=Math.min(head.t-starts[i],s.duration),part=local/s.duration;
    setAt(i);
    const pass=passing(s.transition,change(s,local,cut.fps,i===0),i===0);
    if(veil.current){veil.current.style.background=pass.veil?.[0]||"none";veil.current.style.opacity=String(pass.veil?.[1]||0)}
    root.querySelectorAll<HTMLElement>(".picture").forEach(node=>{
      const n=cut.shots.findIndex(x=>x.id===node.dataset.shot),shown=cut.shots[n];
      const now=n===i&&!pass.now.hidden,under=n===i-1&&pass.under;
      node.style.visibility=now||under?"visible":"hidden";
      node.style.zIndex=now?"1":"0";
      node.style.clipPath=now&&pass.now.clipPath||"";node.style.transform=under&&pass.old||"";
      const film=node.querySelector("video");
      if(!shown||!now){
        if(film){film.pause();if(shown&&n>i&&film.readyState&&Math.abs(film.currentTime-shown.offset)>.05)film.currentTime=shown.offset}
        node.style.opacity="1";
        const lens=node.querySelector<HTMLElement>(".camera");
        if(under&&lens)lens.style.transform=cameraStyle(camera(shown,1,flips[n]));
        return;
      }
      node.style.opacity=String(presence(s,local,cut.fps,i===0));
      const lens=node.querySelector<HTMLElement>(".camera");
      if(lens)lens.style.transform=cameraStyle(camera(s,part,flips[i]));
      node.querySelectorAll<HTMLElement>(".layer").forEach(el=>{
        const l=s.layers[Number(el.dataset.layer)];
        if(!l||el.dataset.held)return;
        const spot=layerAt(l,part,s.duration);
        el.style.left=spot.x*100+"%";el.style.top=spot.y*100+"%";el.style.width=spot.scale*100+"%";
        el.style.visibility=spot.on||!head.playing?"inherit":"hidden";
        el.style.opacity=String(!head.playing?spot.on?l.opacity:l.opacity*.35:l.opacity*spot.opacity);
      });
      if(film){
        const want=Math.min(s.offset+local,Math.max(0,(film.duration||1e9)-.04));
        film.playbackRate=head.rate;
        if(!head.playing){film.pause();if(Math.abs(film.currentTime-want)>.03)film.currentTime=want}
        else{
          if(Math.abs(film.currentTime-want)>.3)film.currentTime=want;
          if(film.paused&&want<(film.duration||0)-.05)film.play().catch(()=>{});
        }
      }
    });
    const spoken=Math.min(s.duration,s.audio&&known(media(s.audio))||s.duration);
    const next=live&&s.line?captionAt(timedWords(s,receipts.get(s.audio),spoken),local,cut.captions==="words"?26:cut.aspect==="9:16"?44:64):{text:[],now:-1};
    setCaption(old=>old.text.join(" ")===next.text.join(" ")&&(old.now===next.now||cut.captions!=="words")?old:next);
    if(time.current)time.current.textContent=clock(head.t)+" / "+clock(total);
    if(bar.current)bar.current.value=String(head.t);
  },[head,media]);

  // Position changes from the timeline, keys or selection.
  useEffect(()=>head.on(()=>{if(mixer.current)mixer.current.jumped=true;paint();redraw(n=>n+1)}),[head,paint]);
  useLayoutEffect(paint);
  useEffect(()=>{
    const m=mixer.current=new Mixer();
    return ()=>{m.stop();head.pause()};
  },[head]);
  const primed=near.map(s=>s.id+s.audio+s.effect+s.sounds.map(x=>x.asset)).join()+cut.music;
  useEffect(()=>{
    const list=near.flatMap(s=>[s.audio&&{id:s.id+s.audio,src:media(s.audio)},s.effect&&{id:s.id+s.effect,src:media(s.effect)},...s.sounds.map((x,i)=>({id:s.id+i+x.asset,src:media(x.asset)}))]);
    if(cut.music)list.push({id:"music"+cut.music,src:media(cut.music)});
    mixer.current?.prime(list.filter(x=>!!x));
    near.forEach(s=>{
      if(s.audio)recorded(media("").slice(base.length,-"/media/".length),s.audio).catch(()=>{});
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[primed,media]);

  const playing=head.playing;
  useEffect(()=>{
    if(!playing)return;
    if(head.t>=data.current.total-.05)head.seek(0);
    let last=performance.now(),raf=0;
    const step=(now:number)=>{
      const {cut,starts,total}=data.current,m=mixer.current;
      const passed=Math.min(1,(now-last)/1000);
      last=now;
      if(!m||!cut.shots.length)return;
      const i=shotAt(starts,head.t),s=cut.shots[i],local=head.t-starts[i];
      const spoken=s.audio?Math.max(0,(known(media(s.audio))??s.duration)-s.audio_offset):0;
      const {wait,lead}=m.frame([
        ...(s.audio?[{id:s.id+s.audio,src:media(s.audio),time:s.audio_offset+local,gain:s.gain,rate:head.rate,lead:true}]:[]),
        ...(s.effect?[{id:s.id+s.effect,src:media(s.effect),time:local,gain:s.effect_gain,rate:head.rate}]:[]),
        ...s.sounds.flatMap((x,j)=>local>=x.at?[{id:s.id+j+x.asset,src:media(x.asset),time:local-x.at,gain:x.gain,rate:head.rate}]:[]),
        ...(cut.music?[{id:"music"+cut.music,src:media(cut.music),time:head.t,gain:cut.music_gain*(cut.duck&&local<spoken?.4:1),rate:1,loop:true}]:[]),
      ],true);
      if(lead!==undefined)head.t=Math.max(starts[i],starts[i]+lead-s.audio_offset);
      else if(!wait)head.t+=passed*head.rate;
      if(head.t>=total){head.t=Math.max(0,total-.01);head.pause();m.frame([],false);return}
      paint();
      raf=requestAnimationFrame(step);
    };
    raf=requestAnimationFrame(step);
    const m=mixer.current;
    return ()=>{cancelAnimationFrame(raf);m?.frame([],false)};
  },[playing,head,media,paint]);

  const s=shots[at];
  const go=(i:number)=>head.seek(starts[i]);
  const move=useCallback((i:number,x:number,y:number)=>{const id=data.current.cut.shots[shotAt(data.current.starts,head.t)]?.id;if(id)place(id,i,x,y)},[head,place]);
  return <div className="player">
    <div className="screen"><div className="frame" data-tall={cut.aspect==="9:16"||undefined} ref={frame} onClick={e=>{if(!(e.target as HTMLElement).closest(".layer"))head.toggle()}}>
      {near.map(x=><Picture key={x.id} s={x} media={media} edit={!playing&&x.id===s?.id&&!x.approved} place={move}/>)}
      <div className="veil" ref={veil}/>
      {!shots.length&&<div className="blank"><b>Nothing to play yet</b><span>Write a script or add a shot first.</span></div>}
      {caption.text.length>0&&<div className="subtitle" data-big={style==="words"||undefined}><span>{caption.text.map((w,i)=><i key={i} data-now={style==="words"&&i===caption.now||undefined}>{w} </i>)}</span></div>}
    </div></div>
    <div className="bar transport">
      <button aria-label="Previous shot" title="Previous shot (Left)" disabled={!at} onClick={()=>go(at-1)}><SkipBack size={15}/></button>
      <button className="primary round" aria-label={playing?"Pause":"Play"} title="Play or pause (Space)" disabled={!shots.length} onClick={head.toggle}>{playing?<Pause size={16}/>:<Play size={16}/>}</button>
      <button aria-label="Next shot" title="Next shot (Right)" disabled={at+1>=shots.length} onClick={()=>go(at+1)}><SkipForward size={15}/></button>
      <span className="time" ref={time}/>
      <input ref={bar} aria-label="Position in the film" type="range" min={0} max={total||1} step=".01" defaultValue={head.t} onChange={e=>{void context();head.seek(Math.min(+e.target.value,total-.01))}}/>
      {head.rate!==1&&<span>{head.rate}x</span>}
      <label className="inline"><input type="checkbox" checked={live} onChange={e=>setLive(e.target.checked)}/>Captions</label>
    </div>
  </div>;
}
