"use client";
import {useEffect,useState,useSyncExternalStore} from "react";
import {api,ApiError,busy,Character,Cut,Dossier,Job,newVisual,Project,Publish,Receipt,Shot,StyleBible,Thing,words} from "./studio";

/** Settings with fields of their own. A worker may fill some while others are being typed, so they merge one by one. */
export type Parts={publish?:Partial<Publish>;dossier?:Partial<Dossier>;style_bible?:Partial<StyleBible>};
const PARTS=["publish","dossier","style_bible"] as const;
export type Patch={cut?:Partial<Cut>;shots?:Record<string,Partial<Shot>>;people?:Record<string,Partial<Character>>;things?:Record<string,Partial<Thing>>;parts?:Parts};
/** One unsent change. Fields go through /edits, a rebuilt shot list goes through a full save. */
type Op={patch?:Patch;build?:(cut:Cut)=>Cut;solo?:boolean};
type Step={from:Cut;to:Cut;key:string;time:number};
export type Notice={text:string;good?:boolean};
export type View={
  project:Project;cut:Cut;job?:Job;jobs:Job[];qc:string[];notice?:Notice;film:string;
  saving:boolean;dirty:boolean;offline:boolean;refused:number;working:boolean;canUndo:boolean;canRedo:boolean;
};

const same=(a:unknown,b:unknown)=>a===b||JSON.stringify(a)===JSON.stringify(b);

function merge(a:Patch,b:Patch):Patch{
  const join=<T,>(x:Record<string,T>={},y:Record<string,T>={})=>({...x,...Object.fromEntries(Object.entries(y).map(([id,change])=>[id,{...x[id],...change}]))});
  return {cut:{...a.cut,...b.cut},shots:join(a.shots,b.shots),people:join(a.people,b.people),things:join(a.things,b.things),
    parts:Object.fromEntries(PARTS.filter(k=>a.parts?.[k]||b.parts?.[k]).map(k=>[k,{...a.parts?.[k],...b.parts?.[k]}]))};
}
export function applyPatch(cut:Cut,p:Patch):Cut{
  const shots=p.shots&&cut.shots.map(s=>{
    const change=p.shots![s.id];
    if(!change)return s;
    // The server drops a recording when its words change. Show the same thing before the save returns.
    const stale="line" in change&&change.line!==s.line&&!("audio" in change);
    return {...s,...change,...(stale?{audio:""}:{})};
  });
  return {...cut,...p.cut,cast:list(cut.cast,p.cut?.cast,p.people),elements:list(cut.elements,p.cut?.elements,p.things),
    ...Object.fromEntries(PARTS.filter(k=>p.parts?.[k]).map(k=>[k,{...cut[k],...p.parts![k]}])),...(shots?{shots}:{})};
}
/** As on the server: a list sent from here never removes a design that was finished meanwhile. */
function list<T extends {id:string;sheet:string}>(now:T[],sent?:T[],fields?:Record<string,Partial<T>>):T[]{
  const all=sent?.map(c=>({...c,sheet:c.sheet||now.find(o=>o.id===c.id)?.sheet||""}))||now;
  return fields&&Object.keys(fields).length?all.map(c=>fields[c.id]?{...c,...fields[c.id]}:c):all;
}
/** What is sent. The route takes whole settings, so single fields are laid over the newest known copy. */
function wire(cut:Cut,p:Patch){
  const next=applyPatch(cut,p);
  return {cut:{...p.cut,...(p.cut?.elements||Object.keys(p.things||{}).length?{elements:next.elements}:{}),...Object.fromEntries(PARTS.filter(k=>p.parts?.[k]).map(k=>[k,next[k]]))},shots:p.shots||{},people:p.people||{}};
}

/** Fields that differ between two versions, but only where nobody has changed them again since. */
function diff<T extends object>(from:T,to:T,now:T,skip:string[]=[]):Partial<T>{
  const out:Partial<T>={};
  for(const k of Object.keys(to) as (keyof T)[])
    if(!skip.includes(k as string)&&!same(from[k],to[k])&&same(from[k],now[k]))out[k]=to[k];
  return out;
}

/** The same for the settings and, field by field, for the cast and the places and objects. */
function settings(from:Cut,to:Cut,now:Cut):Patch{
  const cast=roster(from.cast,to.cast,now.cast),things=roster(from.elements,to.elements,now.elements),parts:Parts={};
  for(const k of PARTS){
    const change=diff<object>(from[k]||{},to[k]||{},now[k]||{});
    if(Object.keys(change).length)parts[k]=change;
  }
  return {cut:{...diff(from,to,now,["shots","cast","elements",...PARTS]),...(cast.list?{cast:cast.list}:{}),...(things.list?{elements:things.list}:{})},
    people:cast.fields,things:things.fields,parts};
}
function roster<T extends {id:string}>(from:T[]=[],to:T[]=[],now:T[]=[]):{list?:T[];fields:Record<string,Partial<T>>}{
  const fields:Record<string,Partial<T>>={},ids=(l:T[])=>l.map(x=>x.id);
  for(const c of to){
    const was=from.find(x=>x.id===c.id),live=now.find(x=>x.id===c.id),change=was&&live?diff(was,c,live,["id"]):{};
    if(Object.keys(change).length)fields[c.id]=change;
  }
  return {fields,list:same(ids(from),ids(to))?undefined:[...to.map(c=>now.find(x=>x.id===c.id)||c),...now.filter(c=>!ids(from).includes(c.id)&&!ids(to).includes(c.id))]};
}

/** Move from one version to another on top of the current cut, keeping anything else that changed. */
export function rebase(from:Cut,to:Cut,now:Cut):Op{
  const before=new Map(from.shots.map(s=>[s.id,s]));
  const current=new Map(now.shots.map(s=>[s.id,s]));
  if(same(from.shots.map(s=>s.id),to.shots.map(s=>s.id))){
    const shots:Record<string,Partial<Shot>>={};
    for(const s of to.shots){
      const was=before.get(s.id)!,live=current.get(s.id);
      const change=live&&was!==s?diff(was,s,live,["id"]):{};
      if(Object.keys(change).length)shots[s.id]=change;
    }
    return {patch:{...settings(from,to,now),shots},solo:true};
  }
  return {build:live=>{
    const mine=new Map(live.shots.map(s=>[s.id,s]));
    const kept=to.shots.map(s=>{
      const was=before.get(s.id),l=mine.get(s.id);
      return l&&was?{...l,...diff(was,s,l,["id"])}:l||s;
    });
    return {...applyPatch(live,settings(from,to,live)),shots:[...kept,...live.shots.filter(s=>!before.has(s.id)&&!to.shots.some(t=>t.id===s.id))]};
  }};
}

export class Studio{
  readonly path:string;
  private server:Project;
  private ops:Op[]=[];
  private refused:Op[]=[];
  private sending?:Op;
  private flushing?:Promise<boolean>;
  private undos:Step[]=[];
  private redos:Step[]=[];
  private job?:Job;
  private jobs:Job[]=[];
  private qc:string[]=[];
  private notice?:Notice;
  private film="";
  private offline=false;
  private listeners=new Set<()=>void>();
  private saveTimer?:ReturnType<typeof setTimeout>;
  private pollTimer?:ReturnType<typeof setTimeout>;
  private closed=false;
  private view:View;

  constructor(project:Project,jobs:Job[]=[]){
    this.server=project;
    this.path="/projects/"+project.id;
    this.jobs=jobs;
    this.job=jobs[0];
    this.film=jobs.find(j=>j.result)?.result||"";
    this.view=this.compute();
  }
  static async open(id:string){
    const [project,jobs]=await Promise.all([api<Project>("/projects/"+id),api<Job[]>("/projects/"+id+"/jobs")]);
    const studio=new Studio(project,jobs);
    void studio.check();
    return studio;
  }
  subscribe=(fn:()=>void)=>{
    this.listeners.add(fn);
    if(this.listeners.size===1){this.closed=false;this.poll()}
    return ()=>{
      this.listeners.delete(fn);
      if(!this.listeners.size){this.closed=true;clearTimeout(this.pollTimer);void this.flush()}
    };
  };
  snapshot=()=>this.view;
  private compute():View{
    const cut=[...this.ops,...this.refused].reduce((c,op)=>op.build?op.build(c):applyPatch(c,op.patch!),this.server.cut);
    const working=busy(this.job);
    return {project:this.server,cut,job:this.job,jobs:this.jobs,qc:this.qc,notice:this.notice,film:this.film,
      saving:!!this.sending,dirty:this.ops.length>0,offline:this.offline,refused:this.refused.length,working,
      canUndo:this.undos.length>0,canRedo:this.redos.length>0};
  }
  private emit(){this.view=this.compute();this.listeners.forEach(fn=>fn())}
  tell=(text:string,good=false)=>{this.notice=text?{text,good}:undefined;this.emit()};
  attempt=(work:Promise<unknown>)=>{work.catch(e=>this.tell(words(e)))};
  show=(film:string)=>{this.film=film;this.emit()};

  /** Take a newer server copy. Unchanged shots keep their identity so 300 cards do not redraw. */
  private accept(next:Project){
    if(next.revision<this.server.revision)return;
    const old=new Map(this.server.cut.shots.map(s=>[s.id,s]));
    this.server={...next,cut:{...next.cut,shots:next.cut.shots.map(s=>{const o=old.get(s.id);return o&&same(o,s)?o:s})}};
  }

  // Editing
  private record(key:string,from:Cut){
    const last=this.undos.at(-1),time=Date.now();
    if(last&&key&&last.key===key&&time-last.time<1500){last.to=this.view.cut;last.time=time}
    else this.undos=[...this.undos.slice(-99),{from,to:this.view.cut,key,time}];
    this.redos=[];
    this.view={...this.view,canUndo:true,canRedo:false};
  }
  private push(op:Op){
    // Editing a refused shot again is a fresh try with the new value.
    const again=this.refused.filter(r=>(["cut","shots","people","things","parts"] as const).some(k=>Object.keys(op.patch?.[k]||{}).some(id=>(r.patch?.[k] as Record<string,unknown>|undefined)?.[id]!==undefined)));
    if(again.length){
      this.refused=this.refused.filter(r=>!again.includes(r));
      op={...op,patch:[...again.map(r=>r.patch!),op.patch!].reduce(merge)};
    }
    const last=this.ops.at(-1);
    if(op.patch&&!op.solo&&last?.patch&&!last.solo&&last!==this.sending){
      last.patch=merge(last.patch,op.patch);
    }else this.ops.push(op);
    clearTimeout(this.saveTimer);
    if(op.solo||op.build)void this.flush();
    else this.saveTimer=setTimeout(()=>void this.flush(),800);
    this.emit();
  }
  patch=(p:Patch,key="")=>{
    const from=this.view.cut;
    const approval=Object.values(p.shots||{}).some(c=>"approved" in c);
    this.push({patch:p,solo:approval});
    this.record(key,from);
    this.listeners.forEach(fn=>fn());
  };
  edit=(change:Partial<Cut>)=>this.patch({cut:change},Object.keys(change).join());
  thing=(id:string,change:Partial<Thing>)=>this.patch({things:{[id]:change}},id+Object.keys(change).join());
  part=(name:keyof Parts,change:object)=>this.patch({parts:{[name]:change}},name+Object.keys(change).join());
  change=(id:string,change:Partial<Shot>)=>{
    const now=this.view.cut.shots.find(s=>s.id===id);
    if(!now||now.approved&&!("approved" in change))return;
    this.patch({shots:{[id]:change}},id+Object.keys(change).join());
  };
  /** Add, remove, move or split shots. Needs the whole list, so it waits until no job is running. */
  restructure=(build:(cut:Cut)=>Cut)=>{
    if(busy(this.job)){this.tell("Shots can be added, moved, split or removed when the current job is finished or paused. Text and settings can be edited now.");return false}
    const from=this.view.cut;
    this.push({build});
    this.record("",from);
    this.listeners.forEach(fn=>fn());
    return true;
  };
  travel=(back:boolean)=>{
    const [source,target]=back?[this.undos,this.redos]:[this.redos,this.undos];
    const step=source.at(-1);
    if(!step)return;
    const op=back?rebase(step.to,step.from,this.view.cut):rebase(step.from,step.to,this.view.cut);
    if(op.build&&busy(this.job)){this.tell("This step changes the shot list. It can be undone when the current job is finished.");return}
    source.pop();
    target.push({...step,key:"",time:0});
    this.push(op);
  };
  restore=async(revision:number)=>{
    const old=await api<Project>(this.path+"?revision="+revision);
    const kept=new Map(old.cut.shots.map(s=>[s.id,s]));
    const locked=this.view.cut.shots.filter(s=>s.approved&&!same({...kept.get(s.id),approved:true},s));
    if(locked.length){
      if(!window.confirm(`Version ${revision} differs in ${locked.length} approved shot${locked.length>1?"s":""}. Replace them too? The current version stays in History.`))return;
      if(!busy(this.job))this.patch({shots:Object.fromEntries(locked.map(s=>[s.id,{approved:false}]))});
    }
    if(this.restructure(()=>old.cut)&&await this.flush())this.tell(`Version ${revision} is back. Undo${locked.length?" twice":""} returns to where you were.`,true);
  };
  dropRefused=()=>{this.refused=[];this.tell("")};

  // Saving
  flush=():Promise<boolean>=>{
    clearTimeout(this.saveTimer);
    this.flushing??=this.drain().finally(()=>{this.flushing=undefined;this.sending=undefined;this.emit()});
    return this.flushing;
  };
  private async drain(){
    while(this.ops.length){
      const op=this.ops[0];
      this.sending=op;
      this.emit();
      try{
        // These go out whole. A job or an agent may have filled other fields a moment ago, so mine go on top of the newest.
        if(Object.keys(op.patch?.things||{}).length||Object.keys(op.patch?.parts||{}).length)this.accept(await api<Project>(this.path));
        // Single edits never erase a picture of a place or object, so taking one away needs a full save.
        const erases=Object.values(op.patch?.things||{}).some(c=>c.sheet==="");
        const next=op.build||erases?await this.put(op.build||(c=>applyPatch(c,op.patch!))):await api<Project>(this.path+"/edits","POST",wire(this.server.cut,op.patch!));
        this.accept(next);
        this.ops=this.ops.filter(o=>o!==op);
        this.sending=undefined;
        if(this.offline){this.offline=false;this.notice=undefined}
        this.emit();
      }catch(e){
        this.sending=undefined;
        const status=e instanceof ApiError?e.status:0;
        if(!status||status>=500){
          this.offline=true;
          this.saveTimer=setTimeout(()=>void this.flush(),4000);
          this.tell("The studio engine is not answering. Your changes are kept on this page and will be saved when it is back.");
          return false;
        }
        this.ops=this.ops.filter(o=>o!==op);
        if(!op.build){
          const now=await this.refresh().then(()=>this.server.cut).catch(()=>undefined);
          const {cut={},shots={},people={},things={},parts:own={}}=op.patch!;
          // A character added in this same change only exists together with the new list.
          const added=(id:string)=>!!cut.cast?.some(c=>c.id===id)&&!now?.cast.some(c=>c.id===id);
          const fresh=Object.fromEntries(Object.entries(people).filter(([id])=>added(id)));
          const cast=Object.entries(people).filter(([id])=>!added(id)),count=Object.keys(shots).length+cast.length;
          const parts:Op[]=[
            ...Object.entries(shots).filter(([id])=>!now||now.shots.some(s=>s.id===id)).map(([id,c])=>({patch:{shots:{[id]:c}}})),
            ...cast.filter(([id])=>!now||now.cast.some(c=>c.id===id)).map(([id,c])=>({patch:{people:{[id]:c}}})),
          ];
          const known=parts.length;
          for(const k of PARTS)if(own[k])parts.push({patch:{parts:{[k]:own[k]}}});
          const listed=(id:string)=>!!cut.elements?.some(c=>c.id===id);
          for(const [id,c] of Object.entries(things))if(!listed(id))parts.push({patch:{things:{[id]:c}}});
          // One by one, so a refused setting never holds back the others.
          for(const k of Object.keys(cut) as (keyof Cut)[])parts.push({patch:{cut:{[k]:cut[k]},...(k==="cast"?{people:fresh}:{}),...(k==="elements"?{things:Object.fromEntries(Object.entries(things).filter(([id])=>listed(id)))}:{})}});
          parts.forEach(p=>{p.solo=op.solo});
          // Find the one change that was refused, so the rest of the work is still saved.
          if(parts.length>1||known<count)this.ops.unshift(...parts);
          else this.refused.push(op);
        }
        this.tell(op.build?words(e):"One change was not accepted: "+words(e));
        if(op.build)return false;
      }
    }
    return !this.refused.length;
  }
  private async put(build:(cut:Cut)=>Cut,again=true):Promise<Project>{
    try{return await api<Project>(this.path+"?revision="+this.server.revision,"PUT",build(this.server.cut))}
    catch(e){
      if(!again||!(e instanceof ApiError)||e.status!==409||!/reload|changed/i.test(e.message))throw e;
      await this.refresh();
      return this.put(build,false);
    }
  }
  refresh=async()=>{this.accept(await api<Project>(this.path));this.emit()};
  check=async()=>{this.qc=await api<string[]>(this.path+"/qc").catch(()=>this.qc);this.emit();return this.qc};

  // Jobs
  run=async(action:string,extra:{targets?:string[];instruction?:string}={})=>{
    if(!await this.flush())throw new Error("Save the open changes first. "+(this.notice?.text||""));
    const send=()=>api<Job>(this.path+"/jobs","POST",{action,...extra,revision:this.server.revision});
    let job:Job;
    try{job=await send()}
    catch(e){
      if(!(e instanceof ApiError)||!/stale/i.test(e.message))throw e;
      await this.refresh();
      job=await send();
    }
    this.begin(job);
  };
  /** Sends exactly one approved cloud request. It is never repeated automatically. */
  cloud=async(grant:Record<string,unknown>)=>{this.begin(await api<Job>(this.path+"/higgsfield","POST",{...grant,revision:this.server.revision,approved:true}))};
  private begin(job:Job){this.job=job;this.jobs=[job,...this.jobs.filter(j=>j.id!==job.id)];this.notice=undefined;this.emit();this.poll()}
  control=async(operation:string)=>{
    const id=this.job?.id;
    if(!id)return;
    this.begin(await api<Job>(`/jobs/${id}/${operation}`,"POST"));
  };
  private poll(){
    clearTimeout(this.pollTimer);
    if(!this.closed&&this.listeners.size)this.pollTimer=setTimeout(()=>void this.tick().catch(()=>{}).finally(()=>this.poll()),busy(this.job)?1200:8000);
  }
  /** Fetch results before announcing that a job ended, so its pictures and film are always on screen. */
  tick=async()=>{
    const was=this.job;
    if(!busy(was)){
      const jobs=await api<Job[]>(this.path+"/jobs");
      await this.refresh();
      if(this.job===was){this.jobs=jobs;this.job=jobs[0]}
      this.emit();
      return;
    }
    const job=await api<Job>("/jobs/"+was!.id);
    const ended=!busy(job);
    if(ended||job.revision!==this.server.revision)await this.refresh();
    if(ended){
      this.jobs=await api<Job[]>(this.path+"/jobs");
      this.qc=await api<string[]>(this.path+"/qc").catch(()=>this.qc);
      if(job.result)this.film=job.result;
    }
    if(this.job?.id===job.id)this.job=job;
    this.emit();
  };

  /** Add the script an outside assistant sent back. */
  accepted=async(body:unknown)=>{
    if(!await this.flush())throw new Error("The result was not added. Save the open changes first. "+(this.notice?.text||""));
    this.accept(await api<Project>(`${this.path}/handoff?revision=${this.server.revision}`,"POST",body));
    this.undos=this.redos=[];
    this.emit();
  };

  // Files
  upload=async(kind:"visual"|"audio",file:File)=>{
    const data=new FormData();
    data.append("file",file);
    return api<{key:string}&Receipt>(`${this.path}/assets?kind=${kind}`,"POST",data);
  };
  /** Attach an upload to the shot as it is when the upload ends, not as it was when it started. */
  attach=async(id:string,file:File,kind:"visual"|"audio",use:(s:Shot,key:string,seconds:number)=>Partial<Shot>)=>{
    const done=await this.upload(kind,file);
    const now=this.view.cut.shots.find(s=>s.id===id);
    if(!now||now.approved)throw new Error("The shot was "+(now?"approved":"removed")+" during the upload, so the file was not attached.");
    this.change(id,use(now,done.key,Number(done.probe.format.duration)||0));
  };
  /** Ask the engine for a change it makes itself, for example a copied picture or a built-in sound. */
  request=async<T extends Project>(path:string,body:unknown)=>{
    if(!await this.flush())throw new Error("Save the open changes first. "+(this.notice?.text||""));
    const next=await api<T>(this.path+path,"POST",body);
    this.accept(next);
    this.emit();
    return next;
  };
  /** The key of a picture inside this film. One from elsewhere is copied in first. */
  bring=async(from:{project:string;asset:string;url:string})=>{
    if(from.project===this.server.id)return from.asset;
    const r=await fetch(from.url);
    if(!r.ok)throw new Error("That picture could not be read.");
    return (await this.upload("visual",new File([await r.blob()],from.asset))).key;
  };
  picture=(id:string,file:File)=>this.attach(id,file,"visual",newVisual);
}

export function useStudio(studio:Studio){
  return useSyncExternalStore(studio.subscribe,studio.snapshot,studio.snapshot);
}

/** Every job in the studio, asked for once and shared by all pages. */
let everything:Job[]=[],known=false,jobTimer:ReturnType<typeof setTimeout>|undefined;
const watchers=new Set<()=>void>();
const NONE:Job[]=[];
export async function loadJobs(){
  const next=await api<Job[]>("/jobs?limit=100").catch(()=>undefined);
  if(next&&(!known||!same(next,everything))){everything=next;known=true;watchers.forEach(f=>f())}
}
function pollJobs(){
  clearTimeout(jobTimer);
  if(!watchers.size)return;
  jobTimer=setTimeout(()=>void (typeof document!=="undefined"&&document.hidden?Promise.resolve():loadJobs()).finally(pollJobs),everything.some(busy)?1500:6000);
}
const joinJobs=(fn:()=>void)=>{
  watchers.add(fn);
  if(watchers.size===1){void loadJobs();pollJobs()}
  return ()=>{watchers.delete(fn);if(!watchers.size){clearTimeout(jobTimer);known=false;everything=[]}};
};
export const useJobs=()=>useSyncExternalStore(joinJobs,()=>everything,()=>NONE);
/** Pause, resume, stop or repeat a job from any page. */
export async function controlJob(id:string,operation:string){
  const job=await api<Job>(`/jobs/${id}/${operation}`,"POST");
  await loadJobs();pollJobs();
  return job;
}
/** Start something that does not belong to a film, and show it in the queue at once. */
export async function submit(path:string,body:unknown){
  const job=await api<Job>(path,"POST",body);
  await loadJobs();pollJobs();
  return job;
}

/** Load a value once and keep it fresh on request. */
export function useLoad<T>(load:()=>Promise<T>,deps:unknown[]):{value?:T;error:string;again:()=>void}{
  const [state,set]=useState<{value?:T;error:string}>({error:""});
  const [turn,next]=useState(0);
  useEffect(()=>{
    let live=true;
    load().then(value=>live&&set({value,error:""}),e=>live&&set(s=>({...s,error:words(e)})));
    return ()=>{live=false};
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[...deps,turn]);
  return {...state,again:()=>next(n=>n+1)};
}
