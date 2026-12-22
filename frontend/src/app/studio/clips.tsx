"use client";
import {useEffect,useState} from "react";
import {Plus} from "lucide-react";
import {ClipSpec,secs} from "./studio";
import {submit} from "./store";
import {Go,Page,take} from "./shell";
import {AssetPicker,JobStrip,Results,Source,Start,useCatalog} from "./results";
import {ModelSelect,Seed,Thumb,useKept} from "./pictures";
import {Pick,Slide} from "./ui";

const FIRST={prompt:"",model:"auto",start:null as Source|null,end:null as Source|null,seconds:4,seed:null as number|null,aspect:"16:9"};
export default function Clips({go,tell}:{go:Go;tell:(e:unknown)=>void}){
  const catalog=useCatalog(),models=catalog.value?.models.filter(m=>m.kind==="video");
  const [f,change]=useKept("vf-clips",FIRST);
  const [picking,pick]=useState<"start"|"end">(),[wait,setWait]=useState(false),[error,setError]=useState(""),[offset,setOffset]=useState(0);
  const use=(s:Start)=>change({...(s.start?{start:s.start}:{}),...(s.prompt!==undefined?{prompt:s.prompt}:{}),...(s.model?{model:s.model}:{}),...(s.seed!==undefined?{seed:s.seed}:{}),...(s.aspect==="9:16"||s.aspect==="16:9"?{aspect:s.aspect}:{})});
  useEffect(()=>{const given=take<Start>();if(given)use(given)},[]); // eslint-disable-line react-hooks/exhaustive-deps
  const chosen=models?.find(m=>m.id===f.model),both=(chosen?[chosen]:models?.filter(m=>m.ready)||[]).some(m=>m.capabilities.includes("first and last frame"));
  const longest=Math.min(10,chosen?.max_seconds||10),time=(chosen||models?.find(m=>m.ready))?.measured?.median_seconds;
  const ref=(s:Source|null)=>s&&{project:s.project,asset:s.asset};
  const send=async()=>{
    setWait(true);setError("");
    const item:ClipSpec={prompt:f.prompt.trim(),model:f.model,start:ref(f.start),end:both?ref(f.end):null,seconds:Math.min(f.seconds,longest),seed:f.seed,aspect:f.aspect};
    try{await submit("/generate/clips",{items:[item]});setOffset(0)}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setWait(false)}
  };
  const slot=(key:"start"|"end",label:string,note:string)=><div className="field"><span>{label}</span><div className="refs">{f[key]?<Thumb s={f[key]!} label={label.toLowerCase()} remove={()=>change({[key]:null})}/>:
    <button type="button" className="add" aria-label={"Choose the "+label.toLowerCase()} onClick={()=>pick(key)}><Plus size={16}/></button>}</div><small>{note}</small></div>;
  return <Page wide title="Video studio" note="Bring one picture to life, or describe a short clip. Clips run through the same queue as everything else.">
    <div className="maker"><form className="panel controls" onSubmit={e=>{e.preventDefault();if(!wait)void send()}}>
      <div className="pair">{slot("start","Start picture","The clip begins with it.")}{both&&slot("end","End picture","Optional. The clip ends on it.")}</div>
      <label>Movement<textarea rows={4} maxLength={4000} value={f.prompt} placeholder="The figure lifts the shoe and looks surprised. The camera stays still." onChange={e=>change({prompt:e.target.value})}/><small>Describe what moves and how. The picture already shows the rest.</small></label>
      <ModelSelect label="Model" value={f.model} models={models} onChange={model=>change({model})}/>
      <Slide label="Length" value={Math.min(f.seconds,longest)} min={2} max={longest} step={.5} show={v=>v+" seconds"} onChange={seconds=>change({seconds})}/>
      <Pick label="Shape" value={f.aspect} items={[["16:9","Wide 16:9"],["9:16","Tall 9:16"]]} onChange={aspect=>change({aspect})}/>
      <Seed value={f.seed} onChange={seed=>change({seed})}/>
      {chosen&&chosen.license.commercial!=="Allowed"&&<p className="note">{chosen.license.commercial}</p>}
      {error&&<p className="note" role="alert">{error}</p>}
      <div className="submit"><button className="primary big" disabled={wait||!f.start&&!f.prompt.trim()}>{wait?"Sending…":"Make the clip"}</button><small>{time?`About ${secs(time)}, measured on this PC`:"No time measured yet"}</small></div>
    </form>
    <section className="made"><JobStrip actions={["clip"]} go={go} tell={tell}/><h2>Results</h2>
      <Results compare query={{kind:"clip",offset}} setOffset={setOffset} models={catalog.value?.models} go={go} tell={tell} use={use} empty={<p>Clips appear here when they are finished.</p>}/></section></div>
    {picking&&<AssetPicker title={picking==="start"?"Start picture":"End picture"} close={()=>pick(undefined)} tell={tell} pick={s=>change({[picking]:s})}/>}
  </Page>;
}
