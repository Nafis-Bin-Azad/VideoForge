"use client";
import {memo,useEffect,useRef,useState} from "react";
import {clamp,Layer,Shot,video} from "./studio";

export type Look={zoom:number;x:number;y:number};
/** Same camera rules as the film renderer: how close, and which part of the picture is in view. */
export function camera(s:Shot,part:number):Look{
  const t=clamp(part,0,1),p=t*t*(3-2*t);
  if(s.motion==="keyframes")return {zoom:s.zoom+(s.end_zoom-s.zoom)*p,x:s.x+(s.end_x-s.x)*p,y:s.y+(s.end_y-s.y)*p};
  if(s.motion==="push")return {zoom:s.zoom+.12*p,x:s.x,y:s.y};
  if(s.motion==="pull")return {zoom:s.zoom+.12*(1-p),x:s.x,y:s.y};
  if(s.motion==="pan")return {zoom:s.zoom+.15,x:p,y:s.y};
  return {zoom:s.zoom,x:s.x,y:s.y};
}
export const cameraStyle=(c:Look)=>`scale(${c.zoom.toFixed(5)}) translate(${(-100*(1-1/c.zoom)*c.x).toFixed(4)}%,${(-100*(1-1/c.zoom)*c.y).toFixed(4)}%)`;
export const layerAt=(l:Layer,part:number)=>{const p=clamp((part-l.start)/(l.end-l.start||1),0,1);return {x:l.x+(l.end_x-l.x)*p,y:l.y+(l.end_y-l.y)*p,on:part>=l.start&&part<=l.end}};
/** Frames a crossfade takes. Same as the renderer. */
export const FADE=9;
/** Opacity for the fade move and for a crossfade from the shot before. */
export function presence(s:Shot,local:number,fps:number,first:boolean){
  let v=1;
  if(s.motion==="fade")v=Math.min(1,local*fps/8,(s.duration-local)*fps/8);
  if(s.transition==="crossfade"&&!first)v=Math.min(v,local*fps/FADE);
  return clamp(v,0,1);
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
    {l.asset?<img src={media(l.asset)} alt="" draggable={false}/>:<Title text={l.text}/>}
  </div>;
}
