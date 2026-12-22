"use client";
import {memo,useCallback,useEffect,useLayoutEffect,useRef,useState} from "react";
import {Check,TriangleAlert} from "lucide-react";
import {clamp,clock,Cut,Shot,video} from "./studio";
import {known,Peaks,PEAK_RATE,peaks,Playhead} from "./sound";

const Wave=memo(function Wave({src,offset,seconds,width}:{src:string;offset:number;seconds:number;width:number}){
  const [data,set]=useState<Peaks>();
  useEffect(()=>{
    let live=true;
    // Skip recordings that are only passing by during a fast scroll.
    const t=setTimeout(()=>peaks(src).then(p=>live&&set(p)).catch(()=>{}),120);
    return ()=>{live=false;clearTimeout(t)};
  },[src]);
  if(!data)return null;
  const n=clamp(Math.round(width/3),8,160);
  let d="";
  for(let i=0;i<n;i++){
    let max=0;
    for(let j=Math.floor((offset+seconds*i/n)*PEAK_RATE);j<(offset+seconds*(i+1)/n)*PEAK_RATE;j++)max=Math.max(max,data.values[j]||0);
    const h=Math.max(.5,Math.min(15,max*24));
    d+=`M${i} ${16-h}V${16+h}`;
  }
  return <svg className="wave" viewBox={`-.5 0 ${n} 32`} preserveAspectRatio="none" aria-hidden><path d={d}/></svg>;
});

/** Shortest length that still fits the recorded words. */
export const floorFor=(s:Shot,src:string)=>s.audio&&!s.audio_trimmed?Math.max(.5,(known(src)??0)-s.audio_offset):.5;

type Act={pick:(id:string)=>void;move:(from:number,to:number)=>void;change:(id:string,p:Partial<Shot>)=>void};
const Segment=memo(function Segment({s,i,start,scale,on,media,act,fixed,music}:{s:Shot;i:number;start:number;scale:number;on:boolean;media:(k:string)=>string;act:Act;fixed:boolean;music:boolean}){
  const [drag,setDrag]=useState<{x:number;length:number}>();
  const length=drag?.length??s.duration;
  const width=Math.max(3,length*scale);
  const wide=width>46;
  return <div className="segment" data-on={on||undefined} data-dragging={!!drag||undefined} style={{left:start*scale,width}}
    onDragOver={e=>{if(!fixed)e.preventDefault()}} onDrop={e=>{e.preventDefault();const from=e.dataTransfer.getData("text/shot");if(from)act.move(+from,i)}}>
    <button type="button" data-seek className="pick" aria-label={`Shot ${i+1}, ${s.duration.toFixed(1)} seconds`} aria-current={on||undefined}
      draggable={!fixed} onDragStart={e=>{e.dataTransfer.setData("text/shot",String(i));e.dataTransfer.effectAllowed="move"}} onClick={()=>act.pick(s.id)}>
      <span className="thumb">{s.visual&&(video(s.visual)?<video muted preload="metadata" src={media(s.visual)+"#t="+s.offset}/>:<img alt="" loading="lazy" src={media(s.visual)}/>)}
        {wide&&<b>{s.approved&&<Check size={10}/>}{s.concerns.length>0&&<TriangleAlert size={10}/>}{i+1}</b>}</span>
      <span className="voice" data-has={!!s.audio||undefined}>{s.audio&&<Wave src={media(s.audio)} offset={s.audio_offset} seconds={length} width={width}/>}</span>
      <span className="words">{wide&&(s.caption||s.line)}</span>
      <span className="extras" data-has={!!(s.layers.length||s.effect)||undefined} data-music={music||undefined}>{wide&&[...s.layers.map(l=>l.text||"Image"),s.effect&&"Sound effect"].filter(Boolean).join(" · ")}</span>
    </button>
    {!s.approved&&<i className="edge" title="Drag to change the length" aria-hidden
      onPointerDown={e=>{e.preventDefault();e.stopPropagation();e.currentTarget.setPointerCapture(e.pointerId);setDrag({x:e.clientX,length:s.duration})}}
      onPointerMove={e=>{if(drag)setDrag({x:drag.x,length:clamp(s.duration+(e.clientX-drag.x)/scale,floorFor(s,media(s.audio)),1200)})}}
      onPointerUp={()=>{if(!drag)return;setDrag(undefined);const d=+drag.length.toFixed(2);if(d!==s.duration)act.change(s.id,{duration:d})}}
      onPointerCancel={()=>setDrag(undefined)}/>}
    {drag&&<em className="length">{length.toFixed(1)}s</em>}
  </div>;
});

export default function Timeline({cut,starts,total,head,current,media,act,busy}:{cut:Cut;starts:number[];total:number;head:Playhead;current:string;media:(k:string)=>string;act:Act;busy:boolean}){
  const [scale,zoom]=useState(26);
  const [window_,see]=useState([0,1600]);
  const scroll=useRef<HTMLDivElement>(null);
  const line=useRef<HTMLDivElement>(null);
  const measure=useCallback(()=>{
    const n=scroll.current;
    if(n)see(old=>{const next=[n.scrollLeft-400,n.scrollLeft+(n.clientWidth||1200)+400];return Math.abs(next[0]-old[0])<150&&Math.abs(next[1]-old[1])<150?old:next});
  },[]);
  useEffect(()=>{measure();window.addEventListener("resize",measure);return ()=>window.removeEventListener("resize",measure)},[measure,scale,total]);
  useLayoutEffect(()=>{
    const draw=()=>{
      const n=scroll.current,x=head.t*scale;
      if(line.current)line.current.style.transform=`translateX(${x}px)`;
      if(n&&n.clientWidth&&(x<n.scrollLeft||x>n.scrollLeft+n.clientWidth-30))n.scrollLeft=Math.max(0,x-(head.playing?60:n.clientWidth/3));
    };
    draw();
    // Playback writes the position without notifying, so follow it frame by frame only while it runs.
    let raf=0;
    const follow=()=>{draw();if(head.playing)raf=requestAnimationFrame(follow)};
    const off=head.on(()=>{cancelAnimationFrame(raf);follow()});
    if(head.playing)follow();
    return ()=>{off();cancelAnimationFrame(raf)};
  },[head,scale,total]);
  const scrub=(e:React.PointerEvent<HTMLElement>)=>{
    const box=e.currentTarget.getBoundingClientRect();
    head.seek(clamp((e.clientX-box.left)/scale,0,Math.max(0,total-.01)));
  };
  const every=[1,2,5,10,15,30,60,120,300].find(n=>n*scale>70)||600;
  const from=Math.max(0,Math.floor(window_[0]/scale/every));
  const marks=Array.from({length:Math.max(0,Math.min(Math.ceil(total/every),Math.ceil(window_[1]/scale/every))-from)},(_,i)=>(from+i)*every);
  return <section className="timeline" aria-label="Timeline">
    <div className="bar"><strong>Timeline</strong><span>{cut.shots.length} shots · {clock(total)}</span>
      {cut.music&&<span className="chip">Music under the whole film</span>}<div className="spacer"/>
      <button className="small" onClick={()=>zoom(clamp((scroll.current?.clientWidth||1000)/(total||1),1.2,120))}>Fit</button>
      <label className="inline">Zoom<input aria-label="Timeline zoom" type="range" min={Math.log(1.2)} max={Math.log(120)} step=".01" value={Math.log(scale)} onChange={e=>zoom(Math.exp(+e.target.value))}/></label></div>
    <div className="rail">
      <aside aria-hidden><span/><span>Picture</span><span>Voice</span><span>Words</span><span>Extras</span></aside>
      <div className="scroll" ref={scroll} onScroll={measure}>
        <div className="track" style={{width:Math.max(total*scale,1)}}>
          <div className="ticks" title="Click or drag to move through the film" onPointerDown={e=>{e.currentTarget.setPointerCapture(e.pointerId);head.pause();scrub(e)}} onPointerMove={e=>{if(e.buttons&1)scrub(e)}}>
            {marks.map(t=><span key={t} style={{left:t*scale}}>{clock(t)}</span>)}</div>
          {cut.shots.map((s,i)=>starts[i]*scale<window_[1]&&(starts[i]+s.duration)*scale>window_[0]&&
            <Segment key={s.id} s={s} i={i} start={starts[i]} scale={scale} on={s.id===current} media={media} act={act} fixed={busy} music={!!cut.music}/>)}
          {cut.shots.length>0&&<div className="playhead" ref={line}/>}
        </div>
      </div>
    </div>
  </section>;
}
