"use client";
import {useState} from "react";
import {Plus,X} from "lucide-react";
import {clock,voiceFor,voicesOf} from "./studio";
import {ModelNote} from "./look";
import {useCatalog} from "./results";
import {Block,Props} from "./research";
import {FileButton,Pick,Select,Slide,SOUNDS,Tick} from "./ui";

export default function Audio({cut,studio,working,media,open}:Props&{open:(id:string)=>void}){
  const rows=Object.entries(cut.pronunciations),catalog=useCatalog(),models=catalog.value?.models;
  const [word,setWord]=useState(""),[say,setSay]=useState(""),[mood,setMood]=useState("");
  const free=cut.shots.filter(s=>s.audio&&!s.approved),missing=cut.shots.filter(s=>!s.audio&&s.line.trim()),recorded=cut.shots.length-missing.length;
  const add=()=>{if(word.trim()&&say.trim()){studio.edit({pronunciations:{...cut.pronunciations,[word.trim()]:say.trim()}});setWord("");setSay("")}};
  const run=(action:string,extra={})=>studio.attempt(studio.run(action,extra));
  const composer=models?.find(m=>m.kind==="music"),with_=cut.shots.map((s,i)=>({s,i})).filter(x=>x.s.sounds.length||x.s.effect);
  const acting=cut.voice_engine==="qwen3";
  return <div className="page"><div className="columns"><div>
    <Block title="Voice" note={cut.shots.length?`${recorded} of ${cut.shots.length} shots recorded`:"The voice is recorded shot by shot after the script is written."}>
      <Pick label="Voice engine" value={cut.voice_engine} items={[["kokoro","Kokoro: fast"],["qwen3","Qwen3: follows a mood"]]} onChange={voice_engine=>studio.edit({voice_engine,voice:voiceFor(voice_engine,cut.voice)})}/>
      <ModelNote m={models?.find(m=>m.id===(acting?"qwen3_tts_customvoice":"kokoro"))}/>
      <div className="pair"><Select label="Narrator" value={acting?voiceFor("qwen3",cut.voice):cut.voice} items={voicesOf(cut.voice_engine)} onChange={voice=>studio.edit({voice})}/><Slide label="Speaking speed" value={cut.voice_speed} min={.6} max={1.6} step={.05} show={v=>v.toFixed(2)+"x"} onChange={voice_speed=>studio.edit({voice_speed})}/></div>
      <label>Delivery for the whole film<input maxLength={300} value={cut.delivery} disabled={!acting} placeholder="Calm, warm, a little amused" onChange={e=>studio.edit({delivery:e.target.value})}/><small>{acting?"Single lines can differ. Set that next to the line in Script.":"Only Qwen3 follows a delivery."}</small></label>
      <div className="bar"><button className={missing.length?"primary":""} disabled={working||!missing.length} onClick={()=>run("narrate")}>{missing.length?`Record ${missing.length} missing`:"Everything is recorded"}</button>
        <button disabled={working||!free.length} title="Use this after changing the narrator, speed or a pronunciation" onClick={()=>run("narrate",{targets:free.map(s=>s.id)})}>Record all {free.length||""} again</button></div></Block>
    <Block title="How to say a word" note="Write the word as it is in the script, then as it sounds. Captions keep the correct spelling.">
      <table><thead><tr><th>Word</th><th>Sounds like</th><th/></tr></thead><tbody>{rows.map(([k,v])=><tr key={k}><td>{k}</td><td><input aria-label={"How to say "+k} maxLength={100} value={v} onChange={e=>studio.patch({cut:{pronunciations:{...cut.pronunciations,[k]:e.target.value}}},"say"+k)}/></td><td><button className="ghost" aria-label={"Remove "+k} onClick={()=>studio.edit({pronunciations:Object.fromEntries(rows.filter(([x])=>x!==k))})}><X size={13}/></button></td></tr>)}
        <tr><td><input data-local aria-label="Word" placeholder="Homo" value={word} onChange={e=>setWord(e.target.value)}/></td><td><input data-local aria-label="Sounds like" placeholder="hoh-moh" value={say} onChange={e=>setSay(e.target.value)} onKeyDown={e=>{if(e.key==="Enter")add()}}/></td><td><button aria-label="Add pronunciation" disabled={!word.trim()||!say.trim()||rows.length>=100} onClick={add}><Plus size={13}/></button></td></tr></tbody></table></Block>
  </div><div>
    <Block title="Music" note="One quiet piece under the whole film.">
      {cut.music&&<><audio controls preload="none" src={media(cut.music)}/><Slide label="Music volume" value={cut.music_gain} min={0} max={1} onChange={music_gain=>studio.edit({music_gain})}/></>}
      <Tick label="Lower the music while someone speaks" value={cut.duck} onChange={duck=>studio.edit({duck})}/>
      <form className="ask" onSubmit={e=>{e.preventDefault();run("music",{instruction:mood.trim()})}}><label>Mood of new music<input data-local maxLength={300} value={mood} placeholder="Curious, light piano and soft strings" onChange={e=>setMood(e.target.value)}/></label><button className={cut.music?"":"primary"} disabled={working||!cut.shots.length||composer&&!composer.ready}>{cut.music?"Make other music":"Make music"}</button></form>
      <ModelNote m={composer}/>
      <div className="bar"><FileButton label={cut.music?"Use my own instead":"Use my own music"} accept={SOUNDS} onFile={f=>studio.upload("audio",f).then(r=>studio.edit({music:r.key}),e=>studio.tell(String(e.message||e)))}/>{cut.music&&<button onClick={()=>studio.edit({music:""})}>Remove</button>}</div></Block>
    <Block title="Sound effects" note="A few well placed effects work better than many." actions={<button disabled={working||!cut.shots.length} title="Chooses built-in effects from the narration and your sound notes" onClick={()=>run("sounds")}>Place effects for me</button>}>
      {!with_.length&&<p className="none">No effects yet. Add one to a shot in the Storyboard, or let the studio place them.</p>}
      <div className="list">{with_.slice(0,200).map(({s,i})=><button type="button" className="row" key={s.id} onClick={()=>open(s.id)}><b>Shot {i+1}</b><span>{[...s.sounds.map(x=>`${x.name.replaceAll("_"," ")||"Your own sound"} at ${x.at.toFixed(1)} s`),s.effect&&"Your own sound at 0.0 s"].filter(Boolean).join(", ")}</span></button>)}</div></Block>
    <Block title="Captions in the picture"><Pick label="Style" value={cut.captions} items={[["off","None"],["line","One phrase"],["words","Highlight words"]]} onChange={captions=>studio.edit({captions})} hint={`A subtitle file is always included with the export. The film is ${clock(cut.shots.reduce((n,s)=>n+s.duration,0))} long.`}/></Block>
  </div></div></div>;
}
