import {clamp} from "./studio";

let shared:AudioContext|undefined;
/** One audio context for the whole page. Browsers only allow a handful. */
export function audio(){
  if(!shared&&typeof AudioContext!=="undefined")shared=new AudioContext();
  return shared;
}

export type Peaks={seconds:number;values:Float32Array};
export const PEAK_RATE=50;
const cache=new Map<string,Promise<Peaks>>();
const lengths=new Map<string,number>();
let active=0;
const queue:(()=>void)[]=[];
async function slot<T>(work:()=>Promise<T>){
  if(active>=3)await new Promise<void>(go=>queue.push(go));
  active++;
  try{return await work()}finally{active--;queue.shift()?.()}
}
/** Loudness of a recording, 50 values a second. Decoded once and kept, because assets never change. */
export function peaks(src:string){
  let found=cache.get(src);
  if(!found){
    found=slot(async()=>{
      const context=audio();
      if(!context)throw new Error("No audio support");
      const r=await fetch(src);
      if(!r.ok)throw new Error("Missing recording");
      const sound=await context.decodeAudioData(await r.arrayBuffer());
      const data=sound.getChannelData(0),step=sound.sampleRate/PEAK_RATE;
      const values=new Float32Array(Math.ceil(data.length/step));
      for(let i=0;i<values.length;i++)
        for(let j=Math.floor(i*step),end=Math.min(data.length,(i+1)*step);j<end;j+=4)values[i]=Math.max(values[i],Math.abs(data[j]));
      lengths.set(src,sound.duration);
      return {seconds:sound.duration,values};
    });
    cache.set(src,found);
    found.catch(()=>cache.delete(src));
  }
  return found;
}
export const known=(src:string)=>lengths.get(src);

export type Track={id:string;src:string;time:number;gain:number;rate:number;loop?:boolean;lead?:boolean};
type Voice={el:HTMLAudioElement;gain?:GainNode;born:number};
/** Keeps a few audio elements in step with the playhead. */
export class Mixer{
  private voices=new Map<string,Voice>();
  /** Set after a jump, so every sound moves to the new place. Otherwise the picture follows the narration. */
  jumped=true;
  private get(id:string,src:string){
    let v=this.voices.get(id);
    if(!v){
      const el=new Audio(src);
      el.preload="auto";
      v={el,born:0};
      const context=audio();
      if(context){
        v.gain=context.createGain();
        context.createMediaElementSource(el).connect(v.gain).connect(context.destination);
      }
      this.voices.set(id,v);
    }
    return v;
  }
  prime(list:{id:string;src:string}[]){
    const wanted=new Set(list.map(x=>x.id));
    for(const [id,v] of this.voices)if(!wanted.has(id)){v.el.pause();v.el.removeAttribute("src");v.gain?.disconnect();this.voices.delete(id)}
    list.forEach(x=>this.get(x.id,x.src));
  }
  /** Reports the narration's own position, or that the picture should wait for it to load. */
  frame(tracks:Track[],playing:boolean):{wait:boolean;lead?:number}{
    let wait=false,lead:number|undefined;
    const jump=this.jumped;
    const now=performance.now();
    const heard=new Set(tracks.map(t=>t.id));
    for(const [id,v] of this.voices)if(!heard.has(id)||!playing)if(!v.el.paused)v.el.pause();
    if(!playing){this.jumped=true;return {wait}}
    this.jumped=false;
    for(const t of tracks){
      const {el,gain,...v}=this.get(t.id,t.src);
      const length=el.duration||Infinity;
      const at=t.loop&&Number.isFinite(length)?t.time%length:t.time;
      el.loop=!!t.loop;
      el.playbackRate=t.rate;
      if(gain)gain.gain.setTargetAtTime(t.gain,audio()!.currentTime,.08);
      else el.volume=clamp(t.gain,0,1);
      if(at>=length-.02){if(!el.ended)el.pause();continue}
      if(el.paused){
        this.voices.get(t.id)!.born=now;
        el.currentTime=at;
        el.play().catch(()=>{});
      }else if(jump||!t.lead&&el.readyState>=3&&Math.abs(el.currentTime-at)>.3)el.currentTime=at;
      else if(t.lead&&el.readyState>=3&&!el.seeking)lead=el.currentTime;
      if(t.lead&&el.readyState<3&&!el.error&&now-(v.born||now)<3000)wait=true;
    }
    return {wait,lead};
  }
  stop(){this.prime([])}
}

/** The position in the film. Kept outside React so playback does not re-render the page 60 times a second. */
export class Playhead{
  t=0;playing=false;rate=1;
  private listeners=new Set<()=>void>();
  on=(fn:()=>void)=>{this.listeners.add(fn);return ()=>{this.listeners.delete(fn)}};
  private emit(){this.listeners.forEach(fn=>fn())}
  seek=(t:number)=>{this.t=Math.max(0,t);this.emit()};
  play=(rate=1)=>{void audio()?.resume();this.rate=rate;this.playing=true;this.emit()};
  pause=()=>{if(this.playing){this.playing=false;this.emit()}};
  toggle=()=>this.playing?this.pause():this.play();
}
export function startTimes(shots:{duration:number}[]){
  let t=0;
  const starts=shots.map(s=>{const at=t;t+=s.duration;return at});
  return {starts,total:t};
}
export function shotAt(starts:number[],t:number){
  let lo=0,hi=starts.length-1;
  while(lo<hi){const mid=(lo+hi+1)>>1;if(starts[mid]<=t+1e-6)lo=mid;else hi=mid-1}
  return lo;
}
