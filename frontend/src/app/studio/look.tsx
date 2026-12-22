"use client";
import {useMemo} from "react";
import {Check} from "lucide-react";
import {ASPECTS,Catalog,CHECKPOINTS,Health,Model,MODES} from "./studio";
import {ModelSelect} from "./pictures";
import {useCatalog} from "./results";
import {Block,Props} from "./research";
import {Num,Pick,Select,Tick} from "./ui";

const PRESETS:Catalog["presets"]={draft:{name:"Draft",note:"Quick storyboard and concepts"},fast:{name:"Fast production",note:"Most pictures per hour"},balanced:{name:"Balanced",note:"Recommended for everyday films"},
  high:{name:"High quality",note:"Best pictures and important animation"},low_vram:{name:"Low VRAM",note:"Slower, but safest with little graphics memory"},cloud_hybrid:{name:"Cloud hybrid",note:"Local, and you approve single shots for Higgsfield"}};
/** One plain line when a model still needs something before it can be used. */
export function ModelNote({m}:{m?:Model}){
  if(!m||m.ready)return null;
  return <p className="note">{m.name} is not ready. {m.reason&&m.reason.replace(/\.?$/,". ")}<a href="/studio?p=models">Open Models</a></p>;
}
export default function Look({cut,studio,health}:Props&{health?:Health}){
  const catalog=useCatalog(),models=catalog.value?.models,presets=catalog.value?.presets||PRESETS;
  const images=useMemo(()=>models?.filter(m=>m.kind==="image"),[models]),videos=useMemo(()=>models?.filter(m=>m.kind==="video"),[models]);
  const sizes=useMemo(()=>[...new Set(images?.filter(m=>m.ready&&(cut.image_model==="auto"||m.id===cut.image_model)).flatMap(m=>m.sizes)||[])].filter(s=>cut.image_model!=="auto"||images!.filter(m=>m.ready).every(m=>m.sizes.includes(s))),[images,cut.image_model]);
  return <div className="page"><Block title="Speed or quality" note="Sets the picture size, how much is checked and how much moves, and which models Automatic picks. You can change every part of it below.">
      <div className="presets" role="radiogroup" aria-label="Performance">{Object.entries(presets).map(([id,p])=><button type="button" role="radio" key={id} aria-checked={cut.performance===id} onClick={()=>studio.edit({performance:id,...(p.animation?{animation:p.animation}:{}),...(p.review!==undefined?{auto_review:p.review}:{})})}><b>{cut.performance===id&&<Check size={13}/>}{p.name}</b><span>{p.note}</span></button>)}</div></Block>
    <div className="columns"><div>
    <Block title="Pictures"><label>Drawing style<textarea rows={4} maxLength={2000} value={cut.style} onChange={e=>studio.edit({style:e.target.value})}/><small>Colours, light and things to avoid are in the Style Bible under Characters.</small></label>
      <ModelSelect label="Picture model" value={cut.image_model} models={images} onChange={image_model=>studio.edit({image_model})}/>
      <Select label="Picture size" value={cut.image_size} items={[["","From the setting above"],...sizes.map(s=>[s,s.replace("x"," × ")] as [string,string])]} onChange={image_size=>studio.edit({image_size})} hint="Larger pictures take longer and stay sharper when the camera moves in."/>
      <Tick label="Check every picture and fix problems" value={cut.auto_review} onChange={auto_review=>studio.edit({auto_review})} hint="The local AI looks at each picture and redraws faulty ones, at most twice."/></Block>
    <Block title="Movement"><Select label="How much moves" value={cut.animation} items={[["light","Light: mostly still pictures"],["balanced","Balanced"],["rich","Rich: more animated shots"]]} onChange={animation=>studio.edit({animation})} hint="Used when planning pictures."/>
      <ModelSelect label="Clip model" value={cut.video_model} models={videos} onChange={video_model=>studio.edit({video_model})}/></Block>
  </div><div>
    <Block title="The finished film"><Pick label="Shape" value={cut.aspect} items={ASPECTS} onChange={aspect=>studio.edit({aspect})} hint="Pictures that exist already are cropped to fit."/>
      <div className="pair"><Select label="Resolution" value={cut.height} items={[["1080","1080p Full HD"],["1440","1440p. Sharper on YouTube"],["2160","2160p 4K. Slowest"]]} onChange={v=>studio.edit({height:+v})}/>
        <Select label="Frames per second" value={cut.fps} items={[["24","24 (film)"],["30","30"]]} onChange={v=>studio.edit({fps:+v})}/></div>
      <Tick label="Sharpen pictures for films above 1080p" value={cut.upscale} onChange={upscale=>studio.edit({upscale})} hint="Draws a larger version of every picture before the export. Adds time per picture, and only helps at 1440p or 4K."/>
      <Select label="Video encoder" value={cut.encoder} items={[["auto","Automatic"],["x264","Processor: smallest file"],["nvenc","Graphics card: fastest"]]} onChange={encoder=>studio.edit({encoder})}/>
      <Pick label="Subscribe reminder" value={cut.subscribe} items={[["off","None"],["subtle","Small and short"]]} onChange={subscribe=>studio.edit({subscribe})}/></Block>
    <Block title="How it runs"><Select label="Approval" value={cut.mode} items={MODES} onChange={mode=>studio.edit({mode})}/>
      {cut.mode==="guided"&&<div className="field"><span>Stop for review after</span><div className="checks" role="group" aria-label="Stop for review after">{CHECKPOINTS.map(([id,name])=><Tick key={id} label={name} value={cut.checkpoints.includes(id)} onChange={on=>studio.edit({checkpoints:on?[...cut.checkpoints,id]:cut.checkpoints.filter(x=>x!==id)})}/>)}</div></div>}
      {health?.higgsfield_cli&&<Num label="Higgsfield credit limit for this film" value={cut.cloud_budget} min={0} max={100000} step={.01} onChange={cloud_budget=>studio.edit({cloud_budget})} hint="0 means no overall limit. Every paid request still asks first."/>}</Block>
  </div></div></div>;
}
