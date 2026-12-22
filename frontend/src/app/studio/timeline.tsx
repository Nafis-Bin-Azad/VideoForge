"use client";
import {memo,useCallback,useEffect,useLayoutEffect,useRef,useState} from "react";
import {Check,Music2,TriangleAlert,Type} from "lucide-react";
import {clamp,clock,Cut,Effect,Shot,TRANSITIONS,video} from "./studio";
import {Patch} from "./store";
import {known,Peaks,PEAK_RATE,peaks,Playhead,shotAt} from "./sound";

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

/** How far the front of a shot can move: back to where the recording or clip begins, and forward until half a second is left. */
export const frontRange=(s:Shot):[number,number]=>[-Math.min(s.audio?s.audio_offset:1200-s.duration,video(s.visual)?s.offset:1200-s.duration,1200-s.duration),Math.max(0,s.duration-.5)];
/** Take d seconds away from the front. What is heard and seen after the cut stays in step. */
export function trimFront(s:Shot,d:number):Partial<Shot>{
  const near=(n:number)=>+Math.max(0,n).toFixed(3);
  return {duration:near(s.duration-d),...(s.audio?{audio_offset:near(s.audio_offset+d)}:{}),...(video(s.visual)?{offset:near(s.offset+d)}:{}),...(s.sounds.length?{sounds:s.sounds.map(x=>({...x,at:near(x.at-d)}))}:{})};
}
/** Put an effect at a moment of the film. It belongs to the shot that is on screen then. */
export function moveEffect(shots:Shot[],starts:number[],id:string,i:number,time:number):Patch|undefined{
  const from=shots.find(s=>s.id===id),n=shotAt(starts,Math.max(0,time)),to=shots[n];
  if(!from||from.approved||!to)return;
  // The older single effect of a shot always starts at zero. Moved, it becomes an ordinary one.
  const old=i<0,x:Effect=old?{asset:from.effect,at:0,gain:from.effect_gain,name:""}:from.sounds[i],rest=old?from.sounds:from.sounds.filter((_,j)=>j!==i),target=to.approved||to!==from&&to.sounds.length>=6?from:to;
  const start=starts[shots.indexOf(target)],at=+clamp(time-start,0,Math.max(0,target.duration-.1)).toFixed(2),gone=old?{effect:""}:{};
  if(target===from)return old&&rest.length>=6?undefined:{shots:{[id]:{...gone,sounds:old?[...rest,{...x,at}]:from.sounds.map((y,j)=>j===i?{...y,at}:y)}}};
  return {shots:{[id]:{...gone,sounds:rest},[target.id]:{sounds:[...target.sounds,{...x,at}]}}};
}

type Act={pick:(id:string)=>void;move:(from:number,to:number)=>void;change:(id:string,p:Partial<Shot>)=>void;patch:(p:Patch,key?:string)=>void};
type Pull={side:"front"|"back";x:number;by:number};
const Segment=memo(function Segment({s,i,start,scale,on,media,act,fixed}:{s:Shot;i:number;start:number;scale:number;on:boolean;media:(k:string)=>string;act:Act;fixed:boolean}){
  const [pull,setPull]=useState<Pull>();
  const front=pull?.side==="front"?pull.by:0,length=s.duration-front+(pull?.side==="back"?pull.by:0);
  const width=Math.max(3,length*scale);
  const wide=width>46;
  const edge=(side:Pull["side"])=><i className="edge" data-side={side} title={side==="front"?"Drag to cut the beginning":"Drag to change the length"} aria-hidden
    onPointerDown={e=>{e.preventDefault();e.stopPropagation();e.currentTarget.setPointerCapture(e.pointerId);setPull({side,x:e.clientX,by:0})}}
    onPointerMove={e=>{if(!pull)return;const by=(e.clientX-pull.x)/scale;setPull({...pull,by:side==="front"?clamp(by,...frontRange(s)):clamp(s.duration+by,floorFor(s,media(s.audio)),1200)-s.duration})}}
    onPointerUp={()=>{if(!pull)return;setPull(undefined);const by=+pull.by.toFixed(2);if(by)act.change(s.id,side==="front"?trimFront(s,by):{duration:+(s.duration+by).toFixed(3)})}}
    onPointerCancel={()=>setPull(undefined)}/>;
  return <div className="segment" data-on={on||undefined} data-dragging={!!pull||undefined} style={{left:(start+front)*scale,width}}
    onDragOver={e=>{if(!fixed)e.preventDefault()}} onDrop={e=>{e.preventDefault();const from=e.dataTransfer.getData("text/shot");if(from)act.move(+from,i)}}>
    <button type="button" data-seek className="pick-shot" aria-label={`Shot ${i+1}, ${s.duration.toFixed(1)} seconds`} aria-current={on||undefined}
      draggable={!fixed} onDragStart={e=>{e.dataTransfer.setData("text/shot",String(i));e.dataTransfer.effectAllowed="move"}} onClick={()=>act.pick(s.id)}>
      <span className="thumb">{s.visual&&(video(s.visual)?<video muted preload="metadata" src={media(s.visual)+"#t="+s.offset}/>:<img alt="" loading="lazy" src={media(s.visual)}/>)}
        {wide&&<b>{s.approved&&<Check size={10}/>}{s.concerns.length>0&&<TriangleAlert size={10}/>}{i+1}{s.layers.length>0&&<Type size={10}/>}</b>}</span>
      <span className="voice" data-has={!!s.audio||undefined}>{s.audio&&<Wave src={media(s.audio)} offset={s.audio_offset+front} seconds={length} width={width}/>}</span>
      <span className="words">{wide&&(s.caption||s.line)}</span>
    </button>
    {i>0&&!s.approved&&<label className="cutmark" data-kind={s.transition} title={`From shot ${i}: ${TRANSITIONS.find(t=>t[0]===s.transition)?.[1]||s.transition}`}><select aria-label={`Transition into shot ${i+1}`} value={s.transition} onChange={e=>act.change(s.id,{transition:e.target.value})}>{TRANSITIONS.map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></label>}
    {i>0&&s.approved&&s.transition!=="cut"&&<span className="cutmark" data-kind={s.transition}/>}
    {!s.approved&&edge("front")}{!s.approved&&edge("back")}
    {pull&&<em className="length">{length.toFixed(1)}s</em>}
  </div>;
});
/** One sound effect. Drag it, or move it with the arrow keys. */
function Chip({x,i,s,start,scale,act,place}:{x:Effect;i:number;s:Shot;start:number;scale:number;act:Act;place:(id:string,i:number,time:number)=>void}){
  const [pull,setPull]=useState<{x:number;by:number}>(),time=start+x.at,name=x.name.replaceAll("_"," ")||"Sound",moved=useRef(false);
  return <button type="button" className="effect" data-dragging={!!pull||undefined} disabled={s.approved} style={{left:(time+(pull?.by||0))*scale}} aria-label={`${name} at ${clock(time)}. Arrow keys move it.`} title={name}
    onClick={()=>{if(!moved.current)act.pick(s.id)}}
    onPointerDown={e=>{if(e.button)return;moved.current=false;e.currentTarget.setPointerCapture(e.pointerId);setPull({x:e.clientX,by:0})}}
    onPointerMove={e=>{if(!pull)return;const by=(e.clientX-pull.x)/scale;if(Math.abs(e.clientX-pull.x)>3)moved.current=true;setPull({...pull,by:Math.max(-time,by)})}}
    onPointerUp={()=>{if(!pull)return;setPull(undefined);if(moved.current)place(s.id,i,time+pull.by)}} onPointerCancel={()=>setPull(undefined)}
    onKeyDown={e=>{const step=e.key==="ArrowRight"?.1:e.key==="ArrowLeft"?-.1:0;if(step){e.preventDefault();e.stopPropagation();place(s.id,i,time+step)}}}>{name}</button>;
}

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
  const now=useRef({shots:cut.shots,starts});
  now.current={shots:cut.shots,starts};
  const place=useCallback((id:string,i:number,time:number)=>{const p=moveEffect(now.current.shots,now.current.starts,id,i,time);if(p)act.patch(p,"effect"+id+i)},[act]);
  // Ctrl and the wheel zoom. The browser only allows stopping its own page zoom from a listener like this.
  useEffect(()=>{
    const n=scroll.current;
    if(!n)return;
    const wheel=(e:WheelEvent)=>{if(e.ctrlKey){e.preventDefault();zoom(z=>clamp(z*Math.exp(-e.deltaY/400),1.2,120))}};
    n.addEventListener("wheel",wheel,{passive:false});
    return ()=>n.removeEventListener("wheel",wheel);
  },[]);
  const visible=(i:number)=>starts[i]*scale<window_[1]&&(starts[i]+cut.shots[i].duration)*scale>window_[0];
  const every=[1,2,5,10,15,30,60,120,300].find(n=>n*scale>70)||600;
  const from=Math.max(0,Math.floor(window_[0]/scale/every));
  const marks=Array.from({length:Math.max(0,Math.min(Math.ceil(total/every),Math.ceil(window_[1]/scale/every))-from)},(_,i)=>(from+i)*every);
  return <section className="timeline" aria-label="Timeline">
    <div className="bar"><strong>Timeline</strong><span>{cut.shots.length} shots · {clock(total)}</span>
<div className="spacer"/>
      <button className="small" onClick={()=>zoom(clamp((scroll.current?.clientWidth||1000)/(total||1),1.2,120))}>Fit</button>
      <label className="inline">Zoom<input aria-label="Timeline zoom" type="range" min={Math.log(1.2)} max={Math.log(120)} step=".01" value={Math.log(scale)} onChange={e=>zoom(Math.exp(+e.target.value))}/></label></div>
    <div className="rail">
      <aside aria-hidden><span/><span>Picture</span><span>Voice</span><span>Words</span><span>Effects</span><span>Music</span></aside>
      <div className="scroll" ref={scroll} onScroll={measure}>
        <div className="track" style={{width:Math.max(total*scale,1)}}>
          <div className="ticks" title="Click or drag to move through the film" onPointerDown={e=>{e.currentTarget.setPointerCapture(e.pointerId);head.pause();scrub(e)}} onPointerMove={e=>{if(e.buttons&1)scrub(e)}}>
            {marks.map(t=><span key={t} style={{left:t*scale}}>{clock(t)}</span>)}</div>
          {cut.shots.map((s,i)=>visible(i)&&<Segment key={s.id} s={s} i={i} start={starts[i]} scale={scale} on={s.id===current} media={media} act={act} fixed={busy}/>)}
          <div className="lane effects">{cut.shots.map((s,i)=>(s.sounds.length>0||s.effect)&&visible(i)?[...(s.effect?[<Chip key={s.id+"old"} x={{asset:s.effect,at:0,gain:s.effect_gain,name:""}} i={-1} s={s} start={starts[i]} scale={scale} act={act} place={place}/>]:[]),...s.sounds.map((x,j)=><Chip key={s.id+j} x={x} i={j} s={s} start={starts[i]} scale={scale} act={act} place={place}/>)]:null)}</div>
          <div className="lane music" data-has={!!cut.music||undefined}>{cut.music&&<span><Music2 size={10}/>Music under the whole film, {Math.round(cut.music_gain*100)}% loud{cut.duck?", lower while someone speaks":""}</span>}</div>
          {cut.shots.length>0&&<div className="playhead" ref={line}/>}
        </div>
      </div>
    </div>
  </section>;
}
