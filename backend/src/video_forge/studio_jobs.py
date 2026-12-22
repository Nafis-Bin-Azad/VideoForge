"""Persistent single-worker dispatch with project revisions and per-shot checkpoints."""
import json
import logging
import re
import threading
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from video_forge import studio_providers as providers, studio_research, studio_assist
from video_forge.studio_render import render, import_asset
from video_forge.studio_store import Cut, ROOT, read, mutate, session, uid, setup

logger=logging.getLogger(__name__)
wake=threading.Event()
stop=threading.Event()
thread=None


class Request(BaseModel):
    model_config=ConfigDict(extra="forbid")
    action: Literal["research","verify","vision","script","plan","cast","narrate","images","edit","fix","video",
                    "preview","export","produce"]
    targets: list[str]=Field(default_factory=list,max_length=1000)
    instruction: str=Field(default="",max_length=1000)
    target: str=Field(default="",pattern=r"^([a-f0-9]{32})?$")
    revision: int|None=None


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
            known={c.id for c in cut.cast} if request.action=="cast" else {s.id for s in cut.shots
                   if request.action=="preview" or not s.approved}
            if request.action not in {"preview","images","video","narrate","edit","fix","vision","plan","cast"} or not set(chosen)<=known:
                raise ValueError("Choose unlocked shots for this operation")
            shot=next((s for s in cut.shots if s.id==chosen[0]),None)
        if request.action=="edit" and (len(chosen)!=1 or not request.instruction.strip()):
            raise ValueError("Pick one shot and describe the change")
        if db.execute(text("""SELECT 1 FROM studio_queue WHERE project=:p
            AND status IN ('queued','running','pausing','cancelling')"""),dict(p=pid)).first():
            raise ValueError("Wait for the current project job to finish")
        job=uid()
        action=request.action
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
                   d=json.dumps(dict(targets=chosen,instruction=request.instruction.strip()))))
    wake.set()
    return get(job)


def control(job,operation):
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
        if state=="pausing" and status!="review":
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
        payload=json.loads(row["payload"] or "{}")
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
                # Asking again for a finished picture means a different picture.
                again=int(shot.visual[:7],16) if shot.visual and stage in ("images","fix","edit") else 0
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
        providers.narrate(run.pid,run.cut(),group,run.workdir(),keep,tick)


def add_sources(now,old,found):
    """Research results join whatever the notes say by now. New citation numbers continue after the latest one."""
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


def add_script(now,old,shots,people):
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
    for shot in shots:
        shot.cast=[same.get(c,c) for c in shot.cast]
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


def stage_step(run,stage):
    """Run one stage. Returns (export key, whether anything new needs review)."""
    from video_forge import studio_script
    cut=run.cut()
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
        shots,people=studio_script.draft(cut,run.progress)
        run.change(lambda now:add_script(now,cut,shots,people),"script")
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
            cut=Cut.model_validate(run.change(join,"plan")["cut"])
        for _ in range(3):
            updates=studio_script.plan(cut,run.targets,run.progress)
            stale=[]
            run.change(lambda now:stale.append(add_plan(now,cut,updates)),"plan")  # noqa: B023
            # Lines rewritten during a long plan get a picture for the new words.
            if not stale[0]:
                break
            cut=run.cut()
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


def execute(row):
    run=Run(row)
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
        steps+=["cast","narrate","images"]
        if cut.auto_review:
            steps+=["vision","fix","vision","fix","vision"]
        steps+=["video","preview","export"]
    guided=run.action=="produce" and cut.mode=="guided"
    def ask(stage):
        update(run.job,"review"," · ".join([f"Review {stage} before continuing",*run.skipped,*run.notes])[:280],100,last)
    last=""
    if guided and run.open and run.open not in steps:
        # The stage was finished and saved just before a pause.
        ask(run.open)
        return last
    for stage in steps:
        check(run.job)
        if run.action=="produce" and stage in ("video","preview"):
            missing=gaps(run.cut())
            if missing:
                run.skipped=[*run.skipped,*missing]
                break
        stops=guided and stage in cut.checkpoints
        if stops:
            run.expect(stage)
        try:
            key,fresh=stage_step(run,stage)
        except ValueError as exc:
            if run.action!="produce" or stage!="vision":
                raise
            # Checking is a bonus. A missing vision model must not cost the user the film.
            run.notes.append(f"Pictures were not checked: {exc}")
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


def recover():
    setup()
    with session(True) as db:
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
            logger.warning("Studio job %s ended with %s",job,type(exc).__name__)
            finish(job,"failed",str(exc)[:280] if isinstance(exc,(ValueError,RuntimeError)) else type(exc).__name__)


def start():
    global thread
    if thread and thread.is_alive():
        return
    recover()
    stop.clear()
    thread=threading.Thread(target=work,daemon=True,name="studio-worker")
    thread.start()


def shutdown():
    stop.set()
    wake.set()
    if thread:
        thread.join(timeout=3)

