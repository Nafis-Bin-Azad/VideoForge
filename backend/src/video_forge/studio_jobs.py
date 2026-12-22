"""Persistent single-worker dispatch with project revisions and per-shot checkpoints."""
import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from video_forge.config import get_settings
from video_forge import studio_providers as providers, studio_research, studio_assist
from video_forge.studio_render import render, import_asset, receipt
from video_forge.studio_models import PRESETS
from video_forge.studio_store import Cut, ROOT, View, media, read, mutate, session, uid, setup

logger=logging.getLogger(__name__)
wake=threading.Event()
stop=threading.Event()
thread=None
claim=None            # open file while this process owns the queue


class Request(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action: Literal["research","verify","vision","script","plan","cast","narrate","images","edit","fix","video",
                    "preview","export","produce","views","elements","music","sounds","upscale","publish","thumbnails"]
    targets: list[str]=Field(default_factory=list,max_length=1000)
    instruction: str=Field(default="",max_length=1000)
    target: str=Field(default="",pattern=r"^([a-f0-9]{32})?$")
    revision: int|None=None


# Jobs without a film live in the hidden tools project, which may hold any number of them.
LOOSE=("picture","clip","benchmark","install")
BUSY=("queued","running","pausing","cancelling")
MAX_RESTARTS=3


def get(job,db=None):
    if db is None:
        with session() as conn:
            return get(job,conn)
    row=db.execute(text("SELECT * FROM studio_queue WHERE id=:j"),dict(j=job)).mappings().first()
    if not row:
        raise KeyError("Unknown job")
    return dict(row)


def enqueue(pid,request,cloud=None):
    with session(True) as db:
        data=read(pid,db=db)
        rev=data["revision"]
        if request.revision is not None and request.revision!=rev:
            raise ValueError("Stale revision")
        cut=Cut.model_validate(data["cut"])
        chosen=list(dict.fromkeys(([request.target] if request.target else [])+request.targets))
        if chosen:
            shots={s.id for s in cut.shots if request.action=="preview" or not s.approved}
            known={"cast":{c.id for c in cut.cast},"views":{c.id for c in cut.cast},"elements":{e.id for e in cut.elements}}.get(request.action,shots)
            if request.action not in {"preview","images","video","narrate","edit","fix","vision","plan","cast","views","elements","sounds","upscale"} \
                    or not set(chosen)<=known:
                raise ValueError("Choose unlocked shots for this operation" if known is shots else "Choose characters or elements of this film")
            shot=next((s for s in cut.shots if s.id==chosen[0]),None)
        if request.action=="edit" and (len(chosen)!=1 or not request.instruction.strip()):
            raise ValueError("Pick one shot and describe the change")
        if db.execute(text("""SELECT 1 FROM studio_queue WHERE project=:p
            AND status IN ('queued','running','pausing','cancelling')"""),dict(p=pid)).first():
            raise ValueError("Wait for the current project job to finish")
        job=uid()
        action=request.action
        seen=None
        # A new job answers the review that was waiting.
        for old in db.execute(text("SELECT id,payload FROM studio_queue WHERE project=:p AND status='review' ORDER BY rowid"),dict(p=pid)).mappings().all():
            stage,at=json.loads(old["payload"] or "{}").get("reviewed") or ("",0)
            seen=at if stage=="preview" else None
            db.execute(text("UPDATE studio_queue SET status='completed',message=:m WHERE id=:j"),dict(j=old["id"],m=f"Reviewed {stage}".strip()))
        if cloud:
            if cloud.get("approved") is not True:
                raise ValueError("Confirm the exact prompt and credit limit")
            if len(chosen)!=1 or action not in ("images","video") or shot.provider!="higgsfield":
                raise ValueError("Choose Higgsfield on one shot")
            if cloud["prompt"]!=providers.describe(cut,shot):
                raise ValueError("Prompt has changed. Check the exact text again.")
            action="cloud_"+action
            db.execute(text("INSERT INTO studio_grants(job,model,credits) VALUES(:j,:m,:c)"),
                       dict(j=job,m=cloud["model"],c=cloud["max_credits"]))
            spent=db.execute(text("""SELECT COALESCE(SUM(g.credits),0) FROM studio_grants g JOIN studio_queue q
                ON q.id=g.job WHERE q.project=:p AND q.status!='cancelled'"""),dict(p=pid)).scalar()
            if cut.cloud_budget and spent>cut.cloud_budget:
                raise ValueError(f"This would pass the project limit of {cut.cloud_budget:g} credits")
        db.execute(text("""INSERT INTO studio_queue(id,project,revision,action,target,status,payload)
                   VALUES(:j,:p,:r,:a,:t,'queued',:d)"""),dict(j=job,p=pid,r=rev,a=action,
                   t=chosen[0] if len(chosen)==1 else "",
                   d=json.dumps(dict(targets=chosen,instruction=request.instruction.strip(),**({"seen":seen} if seen else {})))))
    wake.set()
    return get(job)


def submit(action,payload):
    """Queue work that belongs to no film."""
    from video_forge.studio_tools import project
    pid=project()
    job=uid()
    with session(True) as db:
        db.execute(text("""INSERT INTO studio_queue(id,project,revision,action,target,status,payload)
                   VALUES(:j,:p,0,:a,'','queued',:d)"""),dict(j=job,p=pid,a=action,d=json.dumps(payload)))
    wake.set()
    return view(get(job))


def waiting(action):
    """Payloads of the jobs of one kind that are not finished."""
    with session() as db:
        rows=db.execute(text("SELECT payload FROM studio_queue WHERE action=:a AND status IN ('queued','running','pausing','paused')"),dict(a=action))
        return [json.loads(r[0] or "{}") for r in rows]


def view(row,title=None):
    """A job as the pages and tools see it, with the files that it made."""
    row=dict(row)
    payload=json.loads(row.get("payload") or "{}")
    if title is None:
        with session() as db:
            title=db.execute(text("SELECT title FROM projects WHERE id=:p"),dict(p=row["project"])).scalar()
    row["project_title"]=title or ""
    row["assets"]=[]
    if row["action"] in LOOSE:
        made=payload.get("made",{})
        row["assets"]=[dict(index=int(i),project=row["project"],asset=made[i],key=made[i],
                            url=f"/api/studio/projects/{row['project']}/media/{made[i]}") for i in sorted(made,key=int)]
    return row


def listed(status="",limit=100):
    """Jobs of every film, newest first."""
    wanted=[s for s in status.replace(" ","").split(",") if s]
    if "active" in wanted:
        wanted+=[*BUSY,"paused"]
    names={f"s{i}":s for i,s in enumerate(wanted)}
    with session() as db:
        rows=db.execute(text("SELECT q.*,p.title AS title FROM studio_queue q LEFT JOIN projects p ON p.id=q.project"
            +(f" WHERE q.status IN ({','.join(':'+n for n in names)})" if names else "")+" ORDER BY q.rowid DESC LIMIT :limit"),
            names|dict(limit=limit)).mappings().all()
    out=[]
    for r in rows:
        r=dict(r)
        out.append(view(r,r.pop("title") or ""))
    return out


def retry(job):
    """A new job with whatever the old one did not finish."""
    row=get(job)
    if row["action"].startswith("cloud_"):
        raise ValueError("Cloud submissions are never repeated. Approve a new one if you want another result.")
    if row["status"] in (*BUSY,"paused"):
        raise ValueError("This job is not finished yet. Resume or cancel it instead.")
    payload=json.loads(row["payload"] or "{}")
    if row["action"] not in LOOSE:
        targets=payload.get("targets") or ([row["target"]] if row["target"] else [])
        left=[t for t in targets if t not in payload.get("done",[])]
        if targets and not left and row["action"]!="preview":
            raise ValueError("Everything in this job was finished.")
        # Shots that were approved or removed since then must not block the others.
        cut=Cut.model_validate(read(row["project"])["cut"])
        open_=[x.id for x in (*cut.shots,*cut.cast,*cut.elements) if not getattr(x,"approved",False) or row["action"]=="preview"]
        left=[t for t in left or targets if t in open_]
        if targets and not left:
            raise ValueError("Everything in this job was approved or removed since then.")
        return view(enqueue(row["project"],Request(action=row["action"],targets=left,instruction=payload.get("instruction",""))))
    fresh={k:v for k,v in payload.items() if k not in ("made","errors","done","restarts")}
    if "items" in fresh:
        made=payload.get("made",{})
        fresh["items"]=[item for i,item in enumerate(fresh["items"]) if str(i) not in made]
    elif row["status"]!="completed" or payload.get("errors"):
        done=[m for m in payload.get("done",[]) if m not in payload.get("errors",{})]
        fresh["models"]=[m for m in fresh["models"] if m not in done]
    if not (fresh.get("items") or fresh.get("models")) or row["action"]=="install" and row["status"]=="completed":
        raise ValueError("Everything in this job was finished.")
    return submit(row["action"],fresh)


def control(job,operation):
    if operation=="retry":
        return retry(job)
    with session(True) as db:
        row=get(job,db)
        status=row["status"]
        if row["action"].startswith("cloud_") and (status!="queued" or operation!="cancel"):
            raise ValueError("Cloud submissions cannot be retried or paused")
        transitions={"pause":{"queued":"paused","running":"pausing"},
                     "cancel":{"running":"cancelling","pausing":"cancelling","queued":"cancelled","paused":"cancelled"},
                     "resume":{"paused":"queued"}}
        new=transitions.get(operation,{}).get(status)
        if not new:
            raise ValueError("This job cannot make that transition")
        db.execute(text("UPDATE studio_queue SET status=:s,updated=CURRENT_TIMESTAMP WHERE id=:j"),dict(s=new,j=job))
    wake.set()
    return get(job)


def check(job):
    row=get(job)
    if row["status"]!="running" or stop.is_set():
        raise InterruptedError()
    return row


def update(job,status,message,progress,result=""):
    with session(True) as db:
        state=get(job,db)["status"]
        # A review stop is already a safe place to wait, and it must not be skipped by a pause.
        # A job that is finished stays finished. Resuming it would render the whole film again.
        if state=="pausing" and status not in ("review","completed"):
            status,message="paused","Paused at a safe boundary"
        if state=="cancelling":
            status,message="cancelled","Cancelled"
        db.execute(text("""UPDATE studio_queue SET status=:s,message=:m,progress=:n,
                   result=:r,updated=CURRENT_TIMESTAMP WHERE id=:j"""),
                   dict(s=status,m=message,n=progress,r=result,j=job))


MOVING=(".mp4",".webm",".mov")
MAX_FIXES=2


def select_shots(cut,stage,targets):
    """What a stage still has to do. An explicit choice always wins over 'only what is missing'."""
    shots=[s for s in cut.shots if not s.approved and (not targets or s.id in targets)]
    if targets and stage!="fix":
        return shots
    if stage=="narrate":
        return [s for s in shots if not s.audio and s.line.strip()]
    if stage=="images":
        return [s for s in shots if not s.visual and s.provider!="higgsfield"]
    if stage=="fix":
        return [s for s in shots if s.concerns and s.attempts<MAX_FIXES and s.provider in ("local","stage")
                and not s.visual.endswith(MOVING)]
    return [s for s in shots if s.clip and s.provider=="local" and not s.visual.endswith(MOVING)]


class Run:
    """One job's view of the project. All writes merge into the newest cut."""
    def __init__(self,row):
        self.pid,self.job,self.action=row["project"],row["id"],row["action"]
        payload=self.payload=json.loads(row["payload"] or "{}")
        self.asked=set(payload.get("targets") or ([row["target"]] if row["target"] else []))
        self.targets=self.asked-set(payload.get("done",[]))
        self.open=payload.get("open","")
        self.instruction=payload.get("instruction","")
        self.skipped=[]
        self.notes=[]

    def cut(self):
        return Cut.model_validate(read(self.pid)["cut"])

    def progress(self,n,msg):
        check(self.job)
        with session(True) as db:
            db.execute(text("""UPDATE studio_queue SET progress=:n,message=:m,updated=CURRENT_TIMESTAMP
                           WHERE id=:j AND status='running'"""),dict(j=self.job,n=min(99,int(n)),m=msg[:280]))

    def note(self,msg):
        """Change only the text, for example while the graphics card cools down."""
        check(self.job)
        with session(True) as db:
            db.execute(text("UPDATE studio_queue SET message=:m,updated=CURRENT_TIMESTAMP WHERE id=:j AND status='running'"),
                       dict(j=self.job,m=msg[:280]))

    def remember(self,change):
        """Update the job's own checkpoint. Loose jobs have no film that could hold it."""
        with session(True) as db:
            payload=json.loads(get(self.job,db)["payload"] or "{}")
            change(payload)
            db.execute(text("UPDATE studio_queue SET payload=:p WHERE id=:j"),dict(p=json.dumps(payload),j=self.job))
            self.payload=payload

    def poll(self):
        check(self.job)

    def workdir(self):
        return ROOT/"outputs"/"jobs"/self.job/uid()

    def change(self,fn,note,done=""):
        return mutate(self.pid,fn,worker=self.job,note=note,done=done)

    def expect(self,stage):
        """Remember a stage that needs approval, in case the job is paused right after it finishes."""
        with session(True) as db:
            payload=json.loads(get(self.job,db)["payload"] or "{}")
            payload["open"]=stage
            db.execute(text("UPDATE studio_queue SET payload=:p WHERE id=:j"),dict(p=json.dumps(payload),j=self.job))

    def place(self,shot,patch,note):
        """Attach finished media unless the shot was approved, removed or rewritten meanwhile."""
        def fn(cut):
            now=next((s for s in cut.shots if s.id==shot.id),None)
            if now is None or now.approved:
                if self.action.startswith("cloud_"):
                    raise ValueError(f"The shot was approved meanwhile. The paid result is kept as {patch['visual']}")
                return
            if "visual" in patch:
                same=now.prompt==shot.prompt and now.line==shot.line and now.visual==shot.visual
                if not same:
                    now.takes=[patch["visual"],*now.takes][:12]
                    return
                if now.visual:
                    now.takes=[now.visual,*[t for t in now.takes if t!=now.visual]][:12]
                now.concerns,now.checked=[],""
            elif "audio" in patch and now.line!=shot.line:
                return
            for key,value in patch.items():
                setattr(now,key,value)
        self.change(fn,note,done=shot.id)


def pictures(run,stage,shots):
    """Draw every selected shot. One bad picture never stops the batch."""
    total=len(shots)
    finished=[0]
    failures={}
    def step(name):
        run.progress(100*finished[0]/total,name)
    def store(shot,key):
        finished[0]+=1
        run.place(shot,dict(visual=key,offset=0,attempts=shot.attempts+1 if stage=="fix" else 0),stage)
        run.progress(100*finished[0]/total,f"{finished[0]} of {total} done")
    engine=[]
    for shot in shots:
        run.poll()
        try:
            if shot.provider=="higgsfield":
                raise ValueError("Authorize this shot in the Higgsfield dialog first")
            if shot.provider=="local" or stage=="edit":
                engine.append(shot)
            elif shot.provider=="stage" and stage!="video":
                from video_forge.studio_stage import perform
                step(f"Animating shot {finished[0]+1} of {total}")
                store(shot,perform(run.pid,run.cut(),shot,run.workdir(),run.poll))
            else:
                store(shot,providers.comfy(run.pid,run.cut(),shot,stage=="video",run.workdir(),lambda n,m:step(m)))
        except InterruptedError:
            raise
        except Exception as exc:
            logger.warning("Shot %s failed: %s",shot.id,exc)
            failures[shot.id]=str(exc)[:200]
    # Smaller groups pick up prompt edits made during a long run and keep pause responsive.
    size=8 if stage=="video" else 40
    queue=[(s,0) for s in engine]
    empty=0
    while queue:
        group,queue=queue[:size],queue[size:]
        cut=run.cut()
        fresh={s.id:s for s in cut.shots if not s.approved}
        group=[(fresh[s.id],n) for s,n in group if s.id in fresh]
        tasks,owners=[],[]
        for shot,tries in group:
            try:
                if stage=="fix":
                    shot.attempts+=1
                task=providers.video_task(run.pid,cut,shot) if stage=="video" else \
                    providers.image_task(run.pid,cut,shot,run.instruction if stage=="edit" else "")
                if stage=="fix":
                    shot.attempts-=1
                # Asking again for a finished picture or clip means a different one.
                again=int(shot.visual[:7],16) if shot.visual and (stage in ("images","fix","edit") or shot.visual.endswith(MOVING)) else 0
                if not getattr(shot,"lock_seed",False):
                    task["seed"]=(task["seed"]+again+1000003*tries)%4294967295
                tasks.append(task)
                owners.append((shot,tries))
            except ValueError as exc:
                failures[shot.id]=str(exc)[:200]
        # Alternating models would reload each time, so run each model once per group.
        order=sorted(range(len(tasks)),key=lambda i:tasks[i]["model_type"])
        tasks,owners=[tasks[i] for i in order],[owners[i] for i in order]
        if not tasks:
            continue
        label="Loading the video model" if stage=="video" else "Loading the image model"
        step(f"{label} · {finished[0]} of {total} done")
        errors=providers.wan_batch(run.pid,tasks,run.workdir(),
            lambda i,n,m:run.progress(100*(finished[0]+n/max(1,m))/total,f"{finished[0]+1} of {total} · step {n}/{m}"),
            lambda i,key:store(owners[i][0],key),run.poll)
        empty=empty+1 if len(errors)==len(tasks) else 0
        for i,message in errors.items():
            shot,tries=owners[i]
            if tries==0 and empty<2:
                queue.append((shot,1))
            else:
                failures[shot.id]=message
        if empty>=2:
            for shot,_ in queue:
                failures[shot.id]="Skipped after repeated engine failures"
            break
    if failures:
        if not finished[0]:
            raise ValueError(next(iter(failures.values())))
        order={s.id:i for i,s in enumerate(run.cut().shots,1)}
        run.skipped.append(f"{len(failures)} failed: shot "+", ".join(str(order.get(k,"?")) for k in list(failures)[:8])
                           +" · "+next(iter(failures.values()))[:120])


def narrate(run,shots):
    size=40
    for i in range(0,len(shots),size):
        group=shots[i:i+size]
        saved=[i]
        def keep(shot,patch):
            run.place(shot,patch,"narrate")
            saved[0]+=1
        def tick():
            run.progress(100*saved[0]/len(shots),f"Recorded {saved[0]} of {len(shots)}")
        tick()
        cut=run.cut()
        record=providers.narrate
        if cut.voice_engine=="qwen3":
            from video_forge.studio_audio import narrate_qwen as record
        record(run.pid,cut,group,run.workdir(),keep,tick)


UPSCALE_SIDE=3840


def enlarge(run,cut,shots):
    """Twice the size with a sharp resampling filter. Fast and faithful, but it cannot add detail that was never drawn."""
    from PIL import Image, ImageFilter
    work=run.workdir()
    work.mkdir(parents=True,exist_ok=True)
    count=0
    for n,shot in enumerate(shots):
        run.progress(100*n/len(shots),f"Enlarging picture {n+1} of {len(shots)}")
        with Image.open(media(run.pid,shot.visual)) as image:
            image=image.convert("RGB")
            factor=min(2,UPSCALE_SIDE/max(image.size))
            if factor<=1.05:
                continue
            size=tuple(2*round(x*factor/2) for x in image.size)
            image=image.resize(size,Image.Resampling.LANCZOS).filter(ImageFilter.UnsharpMask(radius=1.6,percent=70,threshold=2))
            path=work/f"{shot.id}.png"
            image.save(path)
        key=import_asset(run.pid,path,"visual",dict(provider="VideoForge",model="lanczos",reason="Enlarged with a filter, without a model",
                                                    parent=Path(shot.visual).stem,prompt=shot.prompt or shot.line,cost_credits=0))
        def swap(now,shot=shot,key=key):
            for s in now.shots:
                # Only the same picture is replaced. Its review stays valid because nothing in it changed.
                if s.id==shot.id and s.visual==shot.visual and not s.approved:
                    s.takes=[shot.visual,*[t for t in s.takes if t!=shot.visual]][:12]
                    s.checked=key if s.checked==shot.visual else s.checked
                    s.visual=key
        run.change(swap,"upscale",done=shot.id)
        count+=1
    return count


def small_pictures(run,cut,targets):
    """Stills that are not enlarged yet."""
    from PIL import Image
    out=[]
    for shot in cut.shots:
        if shot.approved or not shot.visual or shot.visual.endswith(MOVING) or targets and shot.id not in targets:
            continue
        # Twice a small picture is still below the limit. Without this, every new run would enlarge it again.
        if not targets and receipt(run.pid,shot.visual)["source"].get("model")=="lanczos":
            continue
        with Image.open(media(run.pid,shot.visual)) as image:
            if max(image.size)<(UPSCALE_SIDE if targets else 2560):
                out.append(shot)
    return out


def all_views(views):
    from video_forge.studio_cast import ANGLES
    return {(view,expression) for view,expression,_ in ANGLES}<={(v.view,v.expression) for v in views}


def with_views(person,found):
    """New views replace older ones of the same side and expression."""
    fresh=[v if isinstance(v,View) else View(asset=v) if isinstance(v,str) else View.model_validate(v) for v in
           (found if isinstance(found,(list,tuple)) else [found])]
    names={(v.view,v.expression) for v in fresh}
    return [*[v for v in person.views if (v.view,v.expression) not in names],*fresh][-16:]


def add_sources(now,old,found):
    """Research results join whatever the notes say by now. New citation numbers continue after the latest one."""
    start=shift=0
    if now.sources.strip()==old.sources.strip():
        now.sources=found.sources
    else:
        def last(notes):
            return max(map(int,re.findall(r"\[(\d{1,4})\]",notes)),default=0)
        start,shift=last(old.sources),max(0,last(now.sources)-last(old.sources))
        block=re.sub(r"\[(\d{1,4})\]",lambda m:f"[{int(m[1])+shift}]" if int(m[1])>start else m[0],
                     found.sources[len(old.sources.strip()):].strip())
        now.sources=now.sources.rstrip()+"\n\n"+block
    known={(e.get("doi") or json.dumps(e,sort_keys=True)) for e in now.evidence}
    now.evidence=[*now.evidence,*(e for e in found.evidence if (e.get("doi") or json.dumps(e,sort_keys=True)) not in known)][:50]
    now.dossier=studio_research.join_dossier(now.dossier,old.dossier,found.dossier,start,shift)


def add_script(now,old,shots,people,things=()):
    """Fill the storyboard and keep characters the user added, changed or removed while the script was written."""
    if now.shots:
        raise ValueError("Shots were added while the script was being written. Nothing was replaced.")
    before={c.id for c in old.cast}
    names={c.name.lower():c.id for c in now.cast}
    ids={c.id for c in now.cast}
    same={}
    for person in people:
        if person.id in ids or person.id in before:
            continue
        if person.name.lower() in names:
            same[person.id]=names[person.name.lower()]
        elif len(now.cast)<12:
            now.cast=[*now.cast,person]
    from video_forge.studio_script import join_elements
    known=join_elements(now,things)
    for shot in shots:
        shot.cast=[same.get(c,c) for c in shot.cast]
        shot.elements=[known.get(e,e) for e in shot.elements]
    now.shots=shots


def add_plan(now,old,updates):
    """Use planned values only where the user has not changed the shot since. Returns whether a line changed."""
    before={s.id:s for s in old.shots}
    stale=False
    for shot in now.shots:
        was=before.get(shot.id)
        if shot.approved or shot.id not in updates or was is None or shot.prompt!=was.prompt:
            continue
        if shot.line!=was.line:
            stale=True
            continue
        for key,value in updates[shot.id].items():
            if getattr(shot,key)==getattr(was,key):
                setattr(shot,key,value)
    return stale


def gaps(cut):
    """Shots that cannot be rendered yet, in words."""
    out=[]
    for field,what in (("visual","picture"),("audio","voice")):
        numbers=[str(i) for i,s in enumerate(cut.shots,1) if not getattr(s,field)]
        if numbers:
            out.append(f"Shot {', '.join(numbers[:8])}{' and more' if len(numbers)>8 else ''} "
                       f"need{'s' if len(numbers)==1 else ''} a {what}")
    return out


def paced(cut):
    """The performance preset only fills in what the user left at the normal setting. The saved project stays as it is."""
    if cut.animation=="balanced":
        cut.animation=PRESETS[cut.performance]["animation"]
    return cut


def stage_step(run,stage):
    """Run one stage. Returns (export key, whether anything new needs review)."""
    from video_forge import studio_script
    cut=run.cut()
    paced(cut)
    if stage in ("research","script","verify","plan","vision","publish","thumbnails"):
        # The writer needs the card that an earlier picture batch may still hold.
        providers.stop_comfy()
    if run.asked and not run.targets and stage!="preview":
        return "",False
    if stage=="research":
        old=cut.model_copy(deep=True)
        studio_research.research(cut,run.progress)
        run.change(lambda now:add_sources(now,old,cut),"research")
    elif stage=="verify":
        if note:=studio_script.unread(cut):
            run.notes.append(note)
        found=studio_research.verify(cut,run.progress)
        run.change(lambda now:setattr(now,"review",found),"verify")
    elif stage=="script":
        if cut.shots:
            raise ValueError("Script drafting needs an empty storyboard. Create another project to keep this cut.")
        if note:=studio_script.unread(cut):
            run.notes.append(note)
        extras={}
        shots,people=studio_script.draft(cut,run.progress,extras)
        run.change(lambda now:add_script(now,cut,shots,people,extras.get("elements",())),"script")
        if run.action=="produce":
            # Show doubtful claims together with the script, before anything is recorded or drawn.
            try:
                found=studio_research.verify(run.cut(),run.progress)
                run.change(lambda now:setattr(now,"review",found),"verify")
            except ValueError as exc:
                run.notes.append(f"Claims were not checked: {exc}")
    elif stage=="plan":
        if cut.cast_plan=="invent" and not cut.cast and any(s.line.strip() and not s.prompt.strip() and not s.approved for s in cut.shots):
            run.progress(1,"Designing the characters")
            people=studio_script.propose_cast(cut,"The narration: "+" ".join(s.line for s in cut.shots)[:3000])
            def join(now):
                now.cast=now.cast or people
            cut=paced(Cut.model_validate(run.change(join,"plan")["cut"]))
        for _ in range(3):
            extras={}
            updates=studio_script.plan(cut,run.targets,run.progress,extras)
            stale=[]
            def join_plan(now):
                known=studio_script.join_elements(now,extras.get("elements",()))  # noqa: B023
                for patch in updates.values():  # noqa: B023
                    if "elements" in patch:
                        patch["elements"]=[known.get(e,e) for e in patch["elements"]]
                stale.append(add_plan(now,cut,updates))  # noqa: B023
            run.change(join_plan,"plan")
            # Lines rewritten during a long plan get a picture for the new words.
            if not stale[0]:
                break
            cut=paced(run.cut())
    elif stage=="cast":
        from video_forge.studio_cast import design
        todo=[c for c in cut.cast if (c.id in run.targets if run.targets else not c.sheet)]
        if not todo:
            return "",False
        def pin(person,key):
            def fn(now):
                for c in now.cast:
                    if c.id==person.id:
                        c.sheet=key
            run.change(fn,"cast",done=person.id)
        design(run,cut,todo,pin)
    elif stage=="views":
        from video_forge.studio_cast import views
        todo=[c for c in cut.cast if (c.id in run.targets if run.targets else c.sheet and not all_views(c.views))]
        if not todo:
            return "",False
        if bare:=[c.name for c in todo if not c.sheet]:
            raise ValueError(f"Design the reference sheet first for {', '.join(bare)}")
        def keep_views(person,found):
            joined=with_views(person,found)
            def fn(now):
                for c in now.cast:
                    if c.id==person.id:
                        c.views=with_views(c,found)
            # A failed view leaves a gap. Only a complete set finishes the character.
            run.change(fn,"views",done=person.id if all_views(joined) else "")
        views(run,cut,todo,keep_views)
    elif stage=="elements":
        from video_forge.studio_cast import elements
        todo=[e for e in cut.elements if (e.id in run.targets if run.targets else not e.sheet)]
        if not todo:
            return "",False
        def keep_sheet(item,key):
            def fn(now):
                for e in now.elements:
                    if e.id==item.id:
                        e.sheet=key
            run.change(fn,"elements",done=item.id)
        elements(run,cut,todo,keep_sheet)
    elif stage=="music":
        if run.action=="produce" and cut.music:
            return "",False
        if not cut.shots:
            raise ValueError("Add shots to the storyboard")
        from video_forge.studio_audio import make_music
        make_music(run,cut,run.instruction)
    elif stage=="sounds":
        todo=[s.id for s in cut.shots if not s.approved and (s.id in run.targets if run.targets else not s.sounds)]
        if not todo:
            return "",False
        from video_forge.studio_audio import place_sounds
        place_sounds(run,cut,todo)
    elif stage=="upscale":
        todo=small_pictures(run,cut,run.targets)
        if not todo:
            if run.action=="produce":
                return "",False
            raise ValueError("There is no still that can be enlarged. Clips and pictures that are already large stay as they are.")
        enlarge(run,cut,todo)
    elif stage=="publish":
        if run.action=="produce" and cut.publish.description:
            return "",False
        from video_forge.studio_publish import write
        write(run,cut)
    elif stage=="thumbnails":
        if run.action=="produce" and cut.publish.thumbnails:
            return "",False
        from video_forge.studio_publish import thumbnails
        thumbnails(run,cut)
    elif stage=="vision":
        shots=[s for s in cut.shots if s.visual and (s.id in run.targets if run.targets else s.checked!=s.visual)]
        def record(shot,concerns):
            def fn(now):
                for s in now.shots:
                    if s.id==shot.id and s.visual==shot.visual and not s.approved:
                        s.concerns,s.checked=concerns[:8],s.visual
            run.change(fn,"vision",done=shot.id)
        studio_assist.inspect(run.pid,cut,shots,run.progress,record)
        providers.release()
    elif stage in ("preview","export"):
        data=read(run.pid)
        cut=Cut.model_validate(data["cut"])
        # A preview of chosen shots plays everything between the first and the last of them.
        spots=[i for i,s in enumerate(cut.shots,1) if s.id in run.asked] if stage=="preview" else []
        return render(run.pid,data["revision"],cut,stage=="preview",run.progress,
                      shots=(spots[0],spots[-1]) if spots else None),True
    else:
        if not cut.shots:
            raise ValueError("Add shots to the storyboard")
        shots=select_shots(cut,stage,run.targets)
        if not shots:
            return "",False
        if stage=="narrate":
            narrate(run,shots)
        else:
            pictures(run,stage,shots)
    return "",True


def loose(run):
    """Work without a film. Finished parts are written to the job, so resuming never repeats them."""
    if run.action in ("picture","clip"):
        from video_forge.studio_tools import task_for
        items=run.payload["items"]
        made=run.payload.get("made",{})
        left=[i for i in range(len(items)) if str(i) not in made]
        errors,finished=dict(run.payload.get("errors",{})),[len(items)-len(left)]
        size=8 if run.action=="clip" else 40
        for start in range(0,len(left),size):
            tasks,owners=[],[]
            for i in left[start:start+size]:
                try:
                    tasks.append(task_for(run.action,items[i]))
                    owners.append(i)
                except (KeyError,ValueError) as exc:
                    errors[str(i)]=str(exc).strip("'\"")[:200]
            order=sorted(range(len(tasks)),key=lambda k:tasks[k]["model_type"])
            tasks,owners=[tasks[k] for k in order],[owners[k] for k in order]
            if not tasks:
                continue
            what="clip" if run.action=="clip" else "picture"
            run.progress(100*finished[0]/len(items),f"Loading the {'video' if what=='clip' else 'image'} model · {finished[0]} of {len(items)} done")
            def keep(k,key,owners=owners):
                run.remember(lambda p:p.setdefault("made",{}).update({str(owners[k]):key}))
                finished[0]+=1
                run.progress(100*finished[0]/len(items),f"{finished[0]} of {len(items)} done")
            failed=providers.wan_batch(run.pid,tasks,run.workdir(),
                lambda k,n,m:run.progress(100*(finished[0]+n/max(1,m))/len(items),f"{what.title()} {finished[0]+1} of {len(items)} · step {n}/{m}"),
                keep,run.poll)
            errors|={str(owners[k]):message for k,message in failed.items()}
        errors={i:e for i,e in errors.items() if i not in run.payload.get("made",{})}
        if errors:
            run.remember(lambda p:p.update(errors=errors))
            if not finished[0]:
                raise ValueError(next(iter(errors.values())))
            run.skipped.append(f"{len(errors)} of {len(items)} failed: {next(iter(errors.values()))[:160]}")
        return
    from video_forge import studio_catalog
    models=run.payload["models"]
    errors={}
    for n,model in enumerate(models):
        if model in run.payload.get("done",[]):
            continue
        run.poll()
        if run.action=="install":
            studio_catalog.run_install(run,model)
        else:
            run.progress(100*n/len(models),f"Benchmark {n+1} of {len(models)}")
            if message:=studio_catalog.run_benchmark(run,model,run.payload.get("repeats",1)):
                errors[model]=message
        run.remember(lambda p,model=model:p.update(done=[*p.get("done",[]),model],errors={**p.get("errors",{}),**({model:errors[model]} if model in errors else {})}))
    errors=run.payload.get("errors",{})
    if errors:
        text_=next(iter(errors.values()))[:160]
        if len(errors)==len(models):
            raise ValueError(text_)
        run.skipped.append(f"{len(errors)} of {len(models)} models failed: {text_}")


BONUS={"elements":"Places and objects have no reference picture","vision":"Pictures were not checked","fix":"Flagged pictures were not redrawn","sounds":"No sound effects","music":"No music","upscale":"Pictures were not enlarged",
       "publish":"No page texts","thumbnails":"No thumbnails"}


def execute(row):
    run=Run(row)
    providers.tell=run.note
    if run.action in LOOSE:
        loose(run)
        if run.skipped:
            update(run.job,"completed"," · ".join(["Finished with gaps",*run.skipped])[:280],100)
        return ""
    project=read(run.pid)
    cut=Cut.model_validate(project["cut"])
    if run.action.startswith("cloud_"):
        if row["revision"]!=project["revision"]:
            raise ValueError("A newer cut exists. Job stopped to protect edits.")
        from video_forge.studio_cloud import generate
        with session() as db:
            model,credits=db.execute(text("SELECT model,credits FROM studio_grants WHERE job=:j"),dict(j=run.job)).one()
        shot=next(s for s in cut.shots if s.id==row["target"] and not s.approved)
        video=run.action=="cloud_video"
        path=ROOT/"outputs"/"jobs"/run.job/("submission.mp4" if video else "submission.png")
        receipt=generate(providers.describe(cut,shot),"video" if video else "image",path,model,credits)
        receipt.pop("path",None)
        run.place(shot,dict(visual=import_asset(run.pid,path,"visual",receipt),offset=0),"higgsfield")
        return ""
    steps=[run.action]
    if run.action=="produce":
        if cut.mode=="manual":
            raise ValueError("Choose a single stage in manual mode")
        steps=[]
        if not cut.shots:
            if not cut.sources.strip() and cut.online_research:
                steps.append("research")
            steps.append("script")
        elif any(s.line.strip() and not s.prompt.strip() and not s.approved for s in cut.shots):
            steps.append("plan")
        steps.append("cast")
        if any(not e.sheet for e in cut.elements):
            steps.append("elements")
        steps+=["narrate","images"]
        if cut.auto_review and PRESETS[cut.performance]["review"]:
            steps+=["vision","fix","vision","fix","vision"]
        if cut.upscale:
            steps.append("upscale")
        steps.append("video")
        if cut.performance!="draft":
            steps+=["sounds"]+([] if cut.music else ["music"])
        # The person has just seen this very preview, so go on to the finished film.
        if run.payload.get("seen")!=project["revision"]:
            steps.append("preview")
        # Before the export, so that the package holds the page text and the thumbnails.
        steps+=["publish","thumbnails","export"]
    guided=run.action=="produce" and cut.mode=="guided"
    def ask(stage):
        run.remember(lambda p:p.update(reviewed=[stage,read(run.pid)["revision"]]))
        update(run.job,"review"," · ".join([f"Review {stage} before continuing",*run.skipped,*run.notes])[:280],100,last)
    last=""
    if guided and run.open and run.open not in steps:
        # The stage was finished and saved just before a pause.
        ask(run.open)
        return last
    for stage in steps:
        check(run.job)
        if run.action=="produce" and stage in ("video","sounds","preview"):
            missing=gaps(run.cut())
            if missing:
                run.skipped=[*run.skipped,*missing]
                break
        stops=guided and stage in cut.checkpoints
        if stops:
            run.expect(stage)
        try:
            key,fresh=stage_step(run,stage)
        except InterruptedError:
            raise
        except (ValueError,RuntimeError,ImportError,OSError,httpx.HTTPError) as exc:
            if run.action!="produce" or stage not in BONUS:
                raise
            # These are extras. A missing vision or music model must not cost the user the film.
            run.notes.append(f"{BONUS[stage]}: {plain(exc)}")
            continue
        last=key or last
        # Stages that had nothing left to do don't ask for approval a second time.
        if stops and (fresh or stage==run.open):
            ask(stage)
            return last
        if stops:
            run.expect("")
    if run.skipped or run.notes:
        parts=["Finished with gaps" if run.skipped else "Finished",*dict.fromkeys(run.skipped+run.notes)]
        update(run.job,"completed"," · ".join(parts)[:280],100,last)
    return last


def plain(exc):
    """An error in words for the job list."""
    if isinstance(exc,httpx.HTTPError):
        return "A local service stopped answering. Check that the engine and Ollama are running, then try again."
    if isinstance(exc,(ValueError,RuntimeError)):
        return str(exc)[:280]
    if isinstance(exc,OSError) and exc.strerror:
        return f"A file could not be read or written: {exc.strerror}"[:280]
    return type(exc).__name__


def restart(db):
    """Continue interrupted local jobs, when the user switched that on. A job that keeps dying is left alone."""
    for row in db.execute(text("SELECT id,payload FROM studio_queue WHERE status='running' AND action NOT LIKE 'cloud_%'")).mappings().all():
        payload=json.loads(row["payload"] or "{}")
        payload["restarts"]=payload.get("restarts",0)+1
        if payload["restarts"]<=MAX_RESTARTS:
            db.execute(text("UPDATE studio_queue SET status='queued',message=:m,payload=:p WHERE id=:j"),dict(j=row["id"],p=json.dumps(payload),
                m=f"Continues after a restart, attempt {payload['restarts']} of {MAX_RESTARTS}"))


def recover():
    from video_forge import studio_settings
    setup()
    with session(True) as db:
        if studio_settings.load()["auto_resume"]:
            restart(db)
        db.execute(text("CREATE TABLE IF NOT EXISTS studio_grants(job TEXT PRIMARY KEY,model TEXT,credits REAL)"))
        db.execute(text("""UPDATE studio_queue SET
          status=CASE WHEN action LIKE 'cloud_%' THEN 'interrupted' WHEN status='cancelling' THEN 'cancelled'
                      ELSE 'paused' END,
          message=CASE WHEN action LIKE 'cloud_%' THEN 'Check provider history. Never auto-retry.'
                       ELSE 'Interrupted at restart. Review the saved cut before resuming.' END
          WHERE status IN ('running','pausing','cancelling') OR (action LIKE 'cloud_%' AND status='queued')"""))


def next_job():
    with session(True) as db:
        job=db.execute(text("SELECT id FROM studio_queue WHERE status='queued' ORDER BY rowid LIMIT 1")).scalar()
        if job:
            db.execute(text("UPDATE studio_queue SET status='running' WHERE id=:j"),dict(j=job))
            return get(job,db)


def finish(job,status,message,result=""):
    """Record how a job ended. A busy or full database is retried, or the project would stay blocked."""
    while True:
        try:
            now=get(job)
            if now["status"] in ("running","pausing","cancelling"):
                update(job,status,message,100 if status=="completed" else now["progress"],result)
            return
        except Exception as exc:
            logger.warning("Could not save the state of job %s: %s",job,type(exc).__name__)
            if stop.wait(3):
                return


def rest():
    """Give the card back when nothing else is waiting."""
    try:
        with session() as db:
            if db.execute(text("SELECT 1 FROM studio_queue WHERE status='queued'")).first():
                return
        providers.stop_comfy()
    except Exception as exc:
        logger.warning("The engine was not put to rest: %s",type(exc).__name__)


def work():
    while not stop.is_set():
        try:
            row=next_job()
        except Exception as exc:
            logger.warning("Studio queue is not readable: %s",type(exc).__name__)
            stop.wait(3)
            continue
        if not row:
            wake.wait(2)
            wake.clear()
            continue
        job=row["id"]
        try:
            finish(job,"completed","Complete",execute(row))
        except InterruptedError:
            finish(job,"paused","Paused")
        except Exception as exc:
            logger.warning("Studio job %s ended with %s",job,type(exc).__name__,exc_info=not isinstance(exc,(ValueError,RuntimeError)))
            finish(job,"failed",plain(exc))
        finally:
            providers.tell=lambda message:None
            rest()


def own():
    """One process works on a queue. A second server runs its start-up code before it notices that the port is taken,
    and would pause the running job of the first one or load a second model. The system frees the lock when a process dies."""
    global claim
    file=Path(get_settings().storage.db_path).with_suffix(".worker.lock").open("a+b")
    try:
        if os.name=="nt":
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        file.close()
        return False
    claim=file
    return True


def take_over():
    recover()
    try:
        from video_forge.studio_comfy import clear_orphan
        clear_orphan()
    except Exception as exc:
        logger.warning("A leftover engine could not be stopped: %s",exc)


def wait_turn():
    while not stop.wait(3):
        if own():
            take_over()
            return work()


def start():
    global thread
    if thread and thread.is_alive():
        return
    stop.clear()
    first=bool(claim) or own()
    if first:
        take_over()
    else:
        logger.warning("Another VideoForge server works on this queue. This one waits until it ends.")
    thread=threading.Thread(target=work if first else wait_turn,daemon=True,name="studio-worker")
    thread.start()


def shutdown():
    global claim
    stop.set()
    wake.set()
    if thread:
        thread.join(timeout=3)
    if claim and not (thread and thread.is_alive()):
        claim.close()
        claim=None

