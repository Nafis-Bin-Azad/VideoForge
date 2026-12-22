"use client";
import {memo,useEffect,useRef,useState} from "react";
import {clamp,Layer,Shot,video} from "./studio";

export type Look={zoom:number;x:number;y:number};
const smooth=(v:number)=>{const t=clamp(v,0,1);return t*t*(3-2*t)};
/** Same camera rules as the film renderer: how close, and which part of the picture is in view. */
export function camera(s:Shot,part:number,flip=false):Look{
  const p=smooth(part);
  if(s.motion==="keyframes")return {zoom:s.zoom+(s.end_zoom-s.zoom)*p,x:s.x+(s.end_x-s.x)*p,y:s.y+(s.end_y-s.y)*p};
  if(s.motion==="push")return {zoom:s.zoom+.12*p,x:flip?.66:s.x,y:flip?.38:s.y};
  if(s.motion==="pull")return {zoom:s.zoom+.12*(1-p),x:flip?.34:s.x,y:flip?.38:s.y};
  // The film moves near things faster than far ones. This page only shows the drift of the whole picture.
  if(s.motion==="parallax")return {zoom:s.zoom+.0494+.03*p,x:clamp(s.x+(flip?-1:1)*.35*(2*p-1),0,1),y:s.y};
  if(s.motion==="pan")return {zoom:s.zoom+.15,x:flip?1-p:p,y:s.y};
  return {zoom:s.zoom,x:s.x,y:s.y};
}
/** Which shots mirror their camera move, because the shot before makes the same one. Same as the renderer. */
export function vary(shots:Shot[]){
  const out:boolean[]=[];
  shots.forEach((s,i)=>out.push(["push","pull","pan","parallax"].includes(s.motion)&&s.x===.5&&s.y===.5&&s.zoom===1&&i>0&&shots[i-1].motion===s.motion&&!out[i-1]));
  return out;
}
export const cameraStyle=(c:Look)=>`scale(${c.zoom.toFixed(5)}) translate(${(-100*(1-1/c.zoom)*c.x).toFixed(4)}%,${(-100*(1-1/c.zoom)*c.y).toFixed(4)}%)`;
/** Seconds a layer takes to come and to go. Same as the renderer. */
export const MOVE=.35;
/** Where a layer is, how large and how visible. Same as the renderer. */
export function layerAt(l:Layer,part:number,span=4){
  const length=(l.end-l.start)*span,room=Math.max(.05,Math.min(MOVE,length*.4)),p=clamp((part-l.start)/(l.end-l.start||1),0,1);
  const spot=l.mark==="spotlight",enter=spot?"fade":l.enter,leave=spot?l.leave&&l.leave!=="none"?"fade":"none":l.leave;
  const come=clamp((part-l.start)*span/room,0,1),go=clamp((l.end-part)*span/room,0,1),last=l.end_scale??l.scale,big=Math.max(l.scale,last);
  const pop=(v:number)=>Math.max(.03,1+2.70158*(v-1)**3+1.70158*(v-1)**2),away=(x:number,v:number)=>(x<.5?-(x+big/2+.05):1-x+big/2+.05)*(1-v)**3;
  let x=l.x+(l.end_x-l.x)*p,scale=l.scale+(last-l.scale)*smooth(p),opacity=1;
  if(enter==="pop")scale*=pop(come);
  if(leave==="pop")scale*=pop(go);
  if(enter==="slide")x+=away(l.x,come);
  if(leave==="slide")x+=away(l.end_x,go);
  if(enter==="fade")opacity*=come;
  if(leave==="fade")opacity*=go;
  return {x,y:l.y+(l.end_y-l.y)*p,scale:spot?l.scale:scale,opacity,on:part>=l.start&&part<=l.end};
}
/** Frames each transition takes from the start of the new shot. Same as the renderer. */
export const JOINS:Record<string,number>={crossfade:9,black:12,white:12,wipe:12,slide:12};
/** Opacity for the fade move and for a crossfade from the shot before. */
export function presence(s:Shot,local:number,fps:number,first:boolean){
  let v=1;
  if(s.motion==="fade")v=Math.min(1,local*fps/8,(s.duration-local)*fps/8);
  if(s.transition==="crossfade"&&!first)v=Math.min(v,local*fps/JOINS.crossfade);
  return clamp(v,0,1);
}
/** How far the change from the shot before has come. Undefined outside of it. The first shot can only come out of a colour. */
export function change(s:Shot,local:number,fps:number,first:boolean){
  const p=local*fps/(JOINS[s.transition]||1);
  return s.transition==="cut"||p>=1||first&&s.transition!=="black"&&s.transition!=="white"?undefined:clamp(p,0,1);
}
type Pass={now:{clipPath?:string;hidden?:boolean};under:boolean;old?:string;veil?:[string,number]};
/** Styles for the new and the old picture, and a colour laid over both, while one follows the other. */
export function passing(kind:string,p:number|undefined,first=false):Pass{
  if(p===undefined)return {now:{},under:false};
  if(kind==="black"||kind==="white"){
    const colour=kind==="black"?"#000":"#fff";
    return first?{now:{},under:false,veil:[colour,1-p]}:{now:{hidden:p<.5},under:p<.5,veil:[colour,1-Math.abs(2*p-1)]};
  }
  const done=100*smooth(p);
  if(kind==="wipe")return {now:{clipPath:`inset(0 ${(100-done).toFixed(2)}% 0 0)`},under:true};
  // The old picture is pulled away to the left and uncovers the new one.
  if(kind==="slide")return {now:{clipPath:`inset(0 0 0 ${(100-done).toFixed(2)}%)`},under:true,old:`translateX(-${done.toFixed(2)}%)`};
  return {now:{},under:true};
}

function wrap(text:string,width=28){
  const lines:string[]=[];
  for(const word of text.split(/\s+/).filter(Boolean)){
    const last=lines.at(-1);
    if(last!==undefined&&(last+" "+word).length<=width)lines[lines.length-1]=last+" "+word;
    else lines.push(word);
  }
  return lines.length?lines:[" "];
}
let ruler:CanvasRenderingContext2D|null|undefined;
function measure(text:string){
  if(ruler===undefined)ruler=typeof document==="undefined"||navigator.userAgent.includes("jsdom")?null:document.createElement("canvas").getContext("2d");
  if(!ruler)return text.length*40;
  ruler.font="bold 72px Arial";
  return ruler.measureText(text).width;
}
export function Title({text}:{text:string}){
  const lines=wrap(text);
  const w=Math.max(...lines.map(measure))+100,h=lines.length*83+56;
  return <svg viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label={text}><rect width={w} height={h} rx="28" fill="#1c191feb"/>
    {lines.map((l,i)=><text key={i} x={w/2} y={88+i*83} textAnchor="middle" fontFamily="Arial" fontWeight="700" fontSize="72" fill="#fff8e4">{l}</text>)}</svg>;
}

/** Drawn attention marks. The box is as wide as the layer's size. */
export function Mark({kind}:{kind:string}){
  const ink={fill:"none",stroke:"#d9482b",strokeWidth:5,strokeLinecap:"round" as const,strokeLinejoin:"round" as const};
  if(kind==="spotlight")return <span className="spotlight" role="img" aria-label="Spotlight"/>;
  if(kind==="underline")return <svg viewBox="0 0 100 14" role="img" aria-label="Underline"><path {...ink} d="M4 8C26 3 48 11 96 6"/></svg>;
  if(kind==="arrow")return <svg viewBox="0 0 100 50" role="img" aria-label="Arrow"><path {...ink} d="M5 25H92M72 8L93 25L72 42"/></svg>;
  return <svg viewBox="0 0 100 100" role="img" aria-label="Circle"><path {...ink} d="M52 5C22 3 4 26 6 52S30 96 54 94S97 72 94 46S74 6 44 8"/></svg>;
}

/** One picture on screen. The player moves it by writing styles directly to the marked elements. */
export const Picture=memo(function Picture({s,media,place,edit}:{s:Shot;media:(k:string)=>string;place?:(i:number,x:number,y:number)=>void;edit?:boolean}){
  return <div className="picture" data-shot={s.id}>
    {s.visual?<div className="camera">{video(s.visual)?<video muted playsInline preload="auto" src={media(s.visual)}/>:<img src={media(s.visual)} alt={s.prompt||s.line} draggable={false}/>}</div>
      :<div className="blank"><b>No picture yet</b><span>{s.prompt||s.line||"Describe this shot in the panel on the right."}</span></div>}
    {s.layers.map((l,i)=><LayerView key={i} l={l} i={i} media={media} place={edit?place:undefined}/>)}
  </div>;
});

function LayerView({l,i,media,place}:{l:Layer;i:number;media:(k:string)=>string;place?:(i:number,x:number,y:number)=>void}){
  const ref=useRef<HTMLDivElement>(null);
  const [held,hold]=useState(false);
  const spot=useRef({x:l.x,y:l.y});
  useEffect(()=>{spot.current={x:l.x,y:l.y}},[l.x,l.y]);
  return <div ref={ref} className="layer" data-layer={i} data-held={held||undefined} data-movable={!!place||undefined}
    style={{width:l.scale*100+"%",left:l.x*100+"%",top:l.y*100+"%",opacity:l.opacity,transform:`translate(-50%,-50%) rotate(${l.rotation}deg)`}}
    title={place?"Drag to place":undefined}
    onPointerDown={e=>{if(!place)return;e.preventDefault();e.currentTarget.setPointerCapture(e.pointerId);hold(true)}}
    onPointerMove={e=>{
      if(!held)return;
      const box=ref.current!.closest(".frame")!.getBoundingClientRect();
      spot.current={x:clamp((e.clientX-box.left)/box.width,0,1),y:clamp((e.clientY-box.top)/box.height,0,1)};
      ref.current!.style.left=spot.current.x*100+"%";
      ref.current!.style.top=spot.current.y*100+"%";
    }}
    onPointerUp={()=>{if(!held)return;hold(false);place?.(i,+spot.current.x.toFixed(3),+spot.current.y.toFixed(3))}}>
    {l.asset?<img src={media(l.asset)} alt="" draggable={false}/>:l.mark?<Mark kind={l.mark}/>:<Title text={l.text}/>}
  </div>;
}
