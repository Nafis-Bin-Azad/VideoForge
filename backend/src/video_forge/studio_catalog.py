"""What is installed, what it may be used for, how fast it is here, and everything that was made with it."""
import hashlib
import json
import logging
import os
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from sqlalchemy import text

from video_forge import studio_providers as providers, studio_store as store
from video_forge.services.wangp_service import get_wangp_service
from video_forge.studio_models import BY_ID, HF, MODELS, PRESETS

logger=logging.getLogger(__name__)
RESERVE=5*2**30       # space that has to stay free after an install
CHUNK=4*2**20
known_tables=set()
cache=dict(at=float("-inf"),rows={},lock=threading.Lock())
scanned={}            # media folder -> change time at the last scan
scan_lock=threading.Lock()
MOVING=(".mp4",".webm",".mov")


def tables():
    """Create the tables on first use, once per database file."""
    from video_forge.config import get_settings
    here=str(get_settings().storage.db_path)
    if here in known_tables:
        return
    with store.session(True) as db:
        for sql in ("CREATE TABLE IF NOT EXISTS studio_licenses(model TEXT PRIMARY KEY,license TEXT,accepted TEXT DEFAULT CURRENT_TIMESTAMP)",
            """CREATE TABLE IF NOT EXISTS studio_benchmarks(id TEXT PRIMARY KEY,job TEXT,model TEXT,run INTEGER,seconds REAL,ok INTEGER,
               error TEXT DEFAULT '',peak_gpu_mib INTEGER,peak_ram_mib INTEGER,temperature INTEGER,settings TEXT DEFAULT '{}',
               at TEXT DEFAULT CURRENT_TIMESTAMP)""",
            """CREATE TABLE IF NOT EXISTS studio_generations(id TEXT PRIMARY KEY,project TEXT,asset TEXT,kind TEXT,model TEXT,prompt TEXT,
               seed INTEGER,seconds REAL,width INTEGER,height INTEGER,created TEXT,favorite INTEGER DEFAULT 0,hidden INTEGER DEFAULT 0,
               reason TEXT DEFAULT '',parent TEXT DEFAULT '',name TEXT DEFAULT '')""",
            "CREATE INDEX IF NOT EXISTS studio_generations_created ON studio_generations(created)",
            "CREATE INDEX IF NOT EXISTS studio_benchmarks_model ON studio_benchmarks(model)"):
            db.execute(text(sql))
    known_tables.add(here)


# Licences

def accepted(model_id):
    """True when the model may be used. Only a few licences need a yes from the owner first."""
    model=BY_ID.get(model_id)
    if model is None or not model.gate:
        return True
    tables()
    with store.session() as db:
        # A new licence text needs a new yes.
        return db.execute(text("SELECT license FROM studio_licenses WHERE model=:m"),dict(m=model_id)).scalar()==model.license["name"]


def find(model_id):
    if model_id not in BY_ID:
        raise KeyError("Unknown model")
    return BY_ID[model_id]


def accept(model_id,yes):
    model=find(model_id)
    tables()
    with store.session(True) as db:
        db.execute(text("DELETE FROM studio_licenses WHERE model=:m"),dict(m=model_id))
        if yes:
            db.execute(text("INSERT INTO studio_licenses(model,license) VALUES(:m,:l)"),dict(m=model_id,l=model.license["name"]))
    forget()
    return row(model)


# Installed state

def comfy():
    try:
        from video_forge import studio_comfy
        return studio_comfy
    except ImportError:
        return None


def forget():
    with cache["lock"]:
        cache["at"]=float("-inf")


def has(model,file,folders):
    if model.engine=="comfyui":
        engine=comfy()
        return bool(engine and engine.has(file))
    return any((folder/file.name).is_file() and (folder/file.name).stat().st_size==file.bytes for folder in folders)


def inspect():
    """Installed files and readiness of every model. The disk is looked at again after twenty seconds."""
    with cache["lock"]:
        if time.monotonic()-cache["at"]<20:
            return cache["rows"]
        service=get_wangp_service()
        folders=service.model_folders()
        try:
            engine={m["model_type"]:m for m in service.list_models().get("all_models",[])}
        except (OSError,RuntimeError) as exc:
            logger.warning("Wan2GP models could not be listed: %s",exc)
            engine={}
        problem=None
        rows={}
        for model in MODELS:
            if model.engine=="kokoro":
                there=providers.VOICE_PYTHON.is_file()
                rows[model.id]=dict(installed=there,missing=[],problem="" if there else "The Kokoro voice environment was not found.")
                continue
            missing=[f for f in model.files if not has(model,f,folders)]
            reason=""
            if model.engine=="wan2gp":
                if not folders:
                    reason="Wan2GP was not found on this computer."
                elif not missing and not engine.get(model.id,{}).get("installed"):
                    parts=engine.get(model.id,{}).get("missing_requirements") or ["this version does not know the model"]
                    reason="Wan2GP cannot use it yet: "+", ".join(parts)[:160]
            else:
                if problem is None:
                    problem="" if (module:=comfy()) else "The ComfyUI engine is not installed."
                    if module:
                        try:
                            problem=module.ready()
                        except Exception as exc:
                            problem=str(exc)[:200] or "The ComfyUI engine is not answering."
                reason=problem
            rows[model.id]=dict(installed=not missing,missing=missing,problem=reason)
        cache.update(at=time.monotonic(),rows=rows)
        return rows


def usable():
    """Ids of the models that can work right now."""
    return {key for key,state in inspect().items() if state["installed"] and not state["problem"] and accepted(key)}


def measured():
    """Real runs on this computer. Failed ones are kept in the table and never count as a time."""
    tables()
    out={}
    with store.session() as db:
        for r in db.execute(text("SELECT * FROM studio_benchmarks WHERE ok=1 ORDER BY at,rowid")).mappings():
            out.setdefault(r["model"],[]).append(dict(r))
    def top(rows,key):
        return max((r[key] for r in rows if r[key] is not None),default=None)
    result={}
    for model,rows in out.items():
        first=[r["seconds"] for r in rows if r["run"]==1]
        # The first run of a batch includes loading, so it only stands in when there is nothing else.
        warm=[r["seconds"] for r in rows if r["run"]!=1] or first
        result[model]=dict(runs=len(rows),median_seconds=round(statistics.median(warm),2),best_seconds=min(warm),
            first_seconds=first[-1] if first else None,peak_gpu_mib=top(rows,"peak_gpu_mib"),
            peak_ram_mib=top(rows,"peak_ram_mib"),at=rows[-1]["at"])
    return result


def row(model,state=None,times=None):
    state=state or inspect()[model.id]
    yes=accepted(model.id)
    missing=state["missing"]
    size=sum(f.bytes for f in missing)
    ready=state["installed"] and not state["problem"] and yes
    reason=""
    if not yes:
        reason=f"Accept the {model.license['name']} first."
    elif missing:
        reason=f"Not installed. {size/1e9:.1f} GB to download." if all(f.repo for f in missing) else \
            "Not installed. VideoForge cannot download it, so install it in its own engine."
    elif state["problem"]:
        reason=state["problem"]
    return dict(id=model.id,name=model.name,version=model.version,kind=model.kind,engine=model.engine,quantization=model.quantization,
        variants=list(model.variants),license=model.license,gate=model.gate,accepted=yes,installed=state["installed"],ready=ready,
        reason=reason,missing_bytes=size,total_bytes=sum(f.bytes for f in model.files),vram_gib=model.vram_gib,
        fits=model.vram_gib<=providers.card_gib()+.5,capabilities=list(model.capabilities),sizes=list(model.sizes),steps=model.steps,
        max_refs=model.max_refs,max_seconds=model.max_seconds,negative=model.negative,best_for=model.best_for,location="local",
        measured=(measured() if times is None else times).get(model.id))


def cloud_row():
    from video_forge.studio_cloud import _binary
    try:
        there,reason=bool(_binary()),""
    except RuntimeError as exc:
        there,reason=False,str(exc)[:200]
    return dict(id="higgsfield",name="Higgsfield",version="",kind="cloud",engine="higgsfield",quantization="",variants=[],
        license=dict(name="Higgsfield terms",commercial="Depends on your plan and the model",url="https://higgsfield.ai"),
        gate=False,accepted=True,installed=there,ready=there,reason=reason,missing_bytes=0,total_bytes=0,vram_gib=0,fits=True,
        capabilities=["text to image","text to video"],sizes=[],steps=0,max_refs=0,max_seconds=0,negative=False,
        best_for="Single shots that you approve one by one. Costs credits and sends the prompt to the service.",
        location="cloud",measured=None)


def free_disk():
    import psutil
    return psutil.disk_usage(store.ROOT.anchor).free


def catalog():
    states,times=inspect(),measured()
    return dict(gpu=providers.gpu(),free_disk_gib=round(free_disk()/2**30,1),presets=PRESETS,
                models=[*(row(m,states[m.id],times) for m in MODELS),cloud_row()])


def hardware():
    import psutil
    from video_forge import studio_jobs
    memory=psutil.virtual_memory()
    return dict(gpu=providers.gpu(),ram=dict(used=memory.used//2**20,total=memory.total//2**20),
                disk_free_gib=round(free_disk()/2**30,1),
                job=next(iter(studio_jobs.listed("running,pausing,cancelling",1)),None))


# Install

def target_folder(model):
    if model.engine=="wan2gp":
        return get_wangp_service().download_folder()
    engine=comfy()
    if model.engine!="comfyui" or engine is None:
        raise ValueError(f"{model.name} cannot be installed from here.")
    return Path(engine.folder())


def check_install(model_id):
    """Every reason not to start, before anything is downloaded."""
    model=find(model_id)
    if not accepted(model_id):
        raise ValueError(f"Accept the {model.license['name']} before installing {model.name}.")
    forget()
    missing=inspect()[model_id]["missing"]
    if not missing:
        raise ValueError(inspect()[model_id]["problem"] or f"{model.name} is already installed.")
    if closed:=[f.name for f in missing if not f.repo]:
        raise ValueError(f"VideoForge cannot download {', '.join(closed)[:160]}. Install it in its own engine first.")
    folder=target_folder(model)
    for file in missing:
        if (folder/file.name).exists():
            raise ValueError(f"{folder/file.name} exists but has another size than expected. Move it away first, it was not changed.")
    # Only what is still to come needs space, a half finished download already has its part.
    size=sum(f.bytes-min(f.bytes,part(folder,f).stat().st_size if part(folder,f).is_file() else 0) for f in missing)
    space=folder
    while not space.exists():
        space=space.parent
    providers.enough_disk(space,size+RESERVE)
    return model,missing,folder,size


def install(model_id):
    from video_forge import studio_jobs
    check_install(model_id)
    if any(model_id in j["models"] for j in studio_jobs.waiting("install")):
        raise ValueError("This model is already being installed.")
    return studio_jobs.submit("install",dict(models=[model_id]))


def part(folder,file):
    return folder/(file.name+".part")


def download(file,target,progress,poll,transport=None):
    """One catalogue file. A stopped download continues where it ended and is only renamed when it is complete and genuine."""
    half=target.with_name(target.name+".part")
    half.parent.mkdir(parents=True,exist_ok=True)
    url=f"{HF}{file.repo}/resolve/main/{file.source or file.name}"
    wanted=file.sha256
    misses=0
    with httpx.Client(follow_redirects=True,timeout=httpx.Timeout(60,connect=15),transport=transport) as client:
        while (have:=half.stat().st_size if half.is_file() else 0)<file.bytes:
            poll()
            try:
                with client.stream("GET",url,headers={"Accept-Encoding":"identity",**({"Range":f"bytes={have}-"} if have else {})}) as reply:
                    if reply.status_code in (401,403,404,410):
                        raise ValueError(f"{file.name} is no longer available for download (answer {reply.status_code}).")
                    reply.raise_for_status()
                    if have and reply.status_code!=206:
                        have=0
                    total=int(reply.headers.get("content-length") or 0)
                    if total and have+total!=file.bytes:
                        raise ValueError(f"{file.name} has a different size than the one VideoForge was tested with. Nothing was installed.")
                    # The host states the checksum of large files in the first answer.
                    tag=next((r.headers["x-linked-etag"].strip('"') for r in (*reply.history,reply) if "x-linked-etag" in r.headers),"")
                    wanted=wanted or (tag if len(tag)==64 else "")
                    with half.open("ab" if have else "wb") as out:
                        for data in reply.iter_bytes(CHUNK):
                            out.write(data)
                            have+=len(data)
                            if have>file.bytes:
                                break
                            progress(have)
                            poll()
                misses=0
            except httpx.HTTPError as exc:
                misses+=1
                if misses>4:
                    raise ValueError(f"The download of {file.name} stopped. Check the internet connection, then resume. "
                                     "What is already here is kept.") from exc
                for _ in range(3*misses):
                    poll()
                    time.sleep(1)
    if half.stat().st_size!=file.bytes:
        half.unlink()
        raise ValueError(f"{file.name} arrived with the wrong size and was removed. Try again.")
    if wanted:
        digest=hashlib.sha256()
        with half.open("rb") as stream:
            while data:=stream.read(CHUNK):
                digest.update(data)
                poll()
        if digest.hexdigest()!=wanted:
            half.unlink()
            raise ValueError(f"{file.name} is damaged or was changed and was removed. Try again.")
    if target.exists():
        raise ValueError(f"{target} appeared during the download and was not replaced.")
    half.rename(target)


def run_install(run,model_id):
    """The queue job. Pausing keeps the partial file, resuming continues it."""
    if not accepted(model_id):
        raise ValueError(f"Accept the licence of {find(model_id).name} first.")
    forget()
    if not inspect()[model_id]["missing"]:
        # Everything arrived just before a pause.
        return
    model,missing,folder,_=check_install(model_id)
    total=sum(f.bytes for f in missing)
    before=0
    shown=[0.0]
    for file in missing:
        def progress(have,before=before,file=file):
            if time.monotonic()-shown[0]>1:
                shown[0]=time.monotonic()
                run.progress(100*(before+have)/total,f"{model.name}: {(before+have)/1e9:.1f} of {total/1e9:.1f} GB")
        run.progress(100*before/total,f"{model.name}: {before/1e9:.1f} of {total/1e9:.1f} GB")
        download(file,folder/file.name,progress,run.poll)
        before+=file.bytes
    get_wangp_service().forget_files()
    forget()


# Benchmark

BENCH_PICTURE=("Flat ink cartoon with thick black outlines and flat colours. A round-headed stick figure in a red scarf holds a small lamp "
               "in front of a cave at night. Warm paper background, clear silhouettes, no lettering.")
BENCH_CLIP="Flat ink cartoon. The stick figure slowly raises the lamp. The camera stays still."
BENCH_LINE="Every night, for thousands of years, people sat around a fire and told each other the same story."
SEEDS=(1234,2345,3456)


def bench_picture(path):
    """A fixed start picture made by code, so clip times never depend on another model."""
    from PIL import Image, ImageDraw
    image=Image.new("RGB",(1344,768),"#f4ead5")
    draw=ImageDraw.Draw(image)
    draw.rectangle((0,600,1344,768),fill="#d8a657",outline="black",width=8)
    draw.ellipse((590,170,750,330),fill="white",outline="black",width=10)
    for line in ((670,330,670,540),(670,540,600,680),(670,540,740,680),(670,400,790,360),(670,400,570,470)):
        draw.line(line,fill="black",width=12)
    draw.rectangle((640,330,700,356),fill="#c0392b",outline="black",width=5)
    draw.ellipse((780,320,840,380),fill="#f9d65c",outline="black",width=6)
    image.save(path)
    return str(path)


def bench_tasks(model,repeats,work):
    """The same work for every run of a model. Only the seed changes, so no result can come from a cache."""
    tasks=[]
    for seed in SEEDS[:repeats]:
        if model.kind=="image":
            tasks.append(providers.still(model.id,BENCH_PICTURE,size="1344x768",seed=seed,
                guide=bench_picture(work/"start.png") if "follow a guide picture" in model.capabilities else ""))
        elif model.kind=="video":
            tasks.append(providers.clip(model.id,BENCH_CLIP,seconds=4,seed=seed,aspect="16:9",start=bench_picture(work/"start.png")))
        elif model.kind=="music":
            tasks.append(dict(model_type=model.id,prompt="[Instrumental]",alt_prompt="calm documentary underscore, soft piano, no drums",
                duration_seconds=30,num_inference_steps=8,guidance_scale=1.0,seed=seed,output_filename=store.uid()))
        else:
            tasks.append(dict(model_type=model.id,prompt=BENCH_LINE,alt_prompt="calm documentary narrator, measured pace",
                model_mode="ryan",duration_seconds=30,seed=seed,output_filename=store.uid()))
    return [t|dict(_name="Benchmark") for t in tasks]


def record_run(job,model,number,ok,seconds=None,error="",found=None,settings=None):
    found=found or {}
    with store.session(True) as db:
        db.execute(text("""INSERT INTO studio_benchmarks(id,job,model,run,seconds,ok,error,peak_gpu_mib,peak_ram_mib,temperature,settings)
            VALUES(:id,:job,:m,:n,:s,:ok,:e,:g,:r,:t,:c)"""),dict(id=store.uid(),job=job,m=model,n=number,s=seconds,ok=int(ok),
            e=error[:400],g=found.get("peak_gpu_mib"),r=found.get("peak_ram_mib"),t=found.get("temperature"),
            c=json.dumps({k:v for k,v in (settings or {}).items() if k in ("resolution","video_length","num_inference_steps","seed","prompt","duration_seconds")})))


def benchmark(models,repeats):
    from video_forge import studio_jobs
    chosen=list(dict.fromkeys(models))
    ready=usable()
    for model_id in chosen:
        if model_id=="higgsfield":
            raise ValueError("Paid cloud services are never benchmarked.")
        model=find(model_id)
        if model_id not in ready:
            raise ValueError(f"{model.name} is not ready. {row(model)['reason']}".strip())
    return studio_jobs.submit("benchmark",dict(models=chosen,repeats=repeats))


def run_benchmark(run,model_id,repeats):
    """Time one model with the real engine. Returns an error text, or an empty one."""
    model=find(model_id)
    if not accepted(model_id):
        raise ValueError(f"Accept the licence of {model.name} first.")
    tables()
    done=set()
    work=run.workdir()
    work.mkdir(parents=True,exist_ok=True)
    def keep(number,key,task):
        source=json.loads(store.media(run.pid,key).with_suffix(".json").read_text(encoding="utf8"))["source"]
        record_run(run.job,model_id,number,True,source["seconds"],found=source,settings=task)
        done.add(number)
        run.note(f"{model.name}: run {number} took {source['seconds']:.1f} s")
    run.note(f"{model.name}: loading")
    if model.engine=="kokoro":
        # It runs on the processor. An engine that is still loaded would be counted as its graphics memory.
        providers.stop_comfy()
        error=bench_kokoro(run,model_id,repeats,work,done)
        errors={i:error for i in range(repeats) if error and i+1 not in done}
    else:
        tasks=bench_tasks(model,repeats,work)
        try:
            errors=providers.wan_batch(run.pid,tasks,work,lambda i,n,m:run.poll(),lambda i,key:keep(i+1,key,tasks[i]),run.poll)
        except InterruptedError:
            raise
        except (ValueError,RuntimeError,OSError,httpx.HTTPError) as exc:
            errors={i:str(exc)[:300] or type(exc).__name__ for i in range(repeats) if i+1 not in done}
    for i,message in errors.items():
        record_run(run.job,model_id,i+1,False,error=message)
    return next(iter(errors.values()),"")


def bench_kokoro(run,model_id,repeats,work,done):
    cut=store.Cut(title="Benchmark",shots=[store.Shot(line=BENCH_LINE) for _ in range(repeats)])
    with providers.Watch() as watch:
        mark=[time.monotonic()]
        def keep(shot,patch):
            now=time.monotonic()
            number=len(done)+1
            record_run(run.job,model_id,number,True,round(now-mark[0],2),found=watch.take(),settings=dict(prompt=BENCH_LINE))
            done.add(number)
            mark[0]=now
        try:
            providers.narrate(run.pid,cut,cut.shots,work,keep,run.poll)
        except InterruptedError:
            raise
        except (ValueError,RuntimeError,OSError) as exc:
            return str(exc)[:300] or type(exc).__name__
    return ""


# Everything that was made or imported

def kind_of(asset,source):
    if source.get("kind") in ("picture","clip","voice","music","sound"):
        return source["kind"]
    if asset.endswith(MOVING):
        return "clip"
    if asset.endswith((".jpg",".jpeg",".png",".webp")):
        return "picture"
    model=BY_ID.get(source.get("model",""))
    if model and model.kind in ("voice","music"):
        return model.kind
    return "voice" if "Kokoro" in str(source.get("provider")) else "other"


def described(project,receipt,asset,changed):
    """One table row from the receipt file beside an asset."""
    data=json.loads(receipt.read_text(encoding="utf8"))
    source=data.get("source") or {}
    settings=source.get("settings") if isinstance(source.get("settings"),dict) else {}
    video=next((s for s in data.get("probe",{}).get("streams",[]) if s.get("width")),{})
    number=lambda value,kind:kind(value) if isinstance(value,(int,float)) and not isinstance(value,bool) else None  # noqa: E731
    return dict(id=receipt.stem,project=project,asset=asset,kind=kind_of(asset,source),model=str(source.get("model") or source.get("provider") or ""),
        prompt=str(settings.get("prompt") or source.get("prompt") or source.get("text") or "")[:8000],
        seed=number(settings.get("seed",source.get("seed")),int),seconds=number(source.get("seconds"),float),
        width=video.get("width"),height=video.get("height"),
        created=time.strftime("%Y-%m-%d %H:%M:%S",time.gmtime(changed)),
        reason=str(source.get("reason") or ""),parent=str(source.get("parent") or ""),name=str(source.get("name") or ""))


def sync():
    """Add receipts that are not in the table yet. This is the only place that fills it, whoever made the file.
    Folders that did not change since the last look are skipped, so it costs next to nothing."""
    tables()
    with scan_lock:
        if not store.MEDIA.is_dir():
            return
        fresh=[]
        for folder in store.MEDIA.iterdir():
            if folder.is_dir() and len(folder.name)==32 and scanned.get(folder)!=folder.stat().st_mtime_ns:
                fresh.append((folder,folder.stat().st_mtime_ns))
        if not fresh:
            return
        with store.session() as db:
            known=dict(db.execute(text("SELECT id,project FROM studio_generations")).all())
        rows,whole,gone=[],[],[]
        for folder,stamp in fresh:
            with os.scandir(folder) as entries:
                everything={Path(e.path):e for e in entries if len(os.path.splitext(e.name)[0])==32}
            # Workers remove raw recordings once the finished file is stored.
            here={p.stem for p in everything}
            gone+=[dict(i=i) for i,project in known.items() if project==folder.name and i not in here]
            files=[p for p in everything if p.stem not in known]
            assets={p.stem:p.name for p in files if p.suffix!=".json"}
            def one(receipt,project=folder.name,assets=assets,everything=everything):
                try:
                    return described(project,receipt,assets[receipt.stem],everything[receipt].stat().st_mtime)
                except (OSError,ValueError,AttributeError,TypeError) as exc:
                    # A file that is being written right now is read next time.
                    logger.info("Receipt %s was not readable: %s",receipt.name,type(exc).__name__)
            todo=[p for p in files if p.suffix==".json" and p.stem in assets]
            # Opening files is the slow part. Several at once make the first look at a big library quick.
            with ThreadPoolExecutor(16) as pool:
                found=list(pool.map(one,todo))
            rows+=[r for r in found if r]
            complete=all(found)
            if complete:
                whole.append((folder,stamp))
        if rows or gone:
            with store.session(True) as db:
                if gone:
                    db.execute(text("DELETE FROM studio_generations WHERE id=:i"),gone)
                if rows:
                    db.execute(text("""INSERT OR IGNORE INTO studio_generations(id,project,asset,kind,model,prompt,seed,seconds,width,height,created,reason,parent,name)
                    VALUES(:id,:project,:asset,:kind,:model,:prompt,:seed,:seconds,:width,:height,:created,:reason,:parent,:name)"""),rows)
        scanned.update(whole)


def shown(r):
    return dict(id=r["id"],project=r["project"],asset=r["asset"],url=f"/api/studio/projects/{r['project']}/media/{r['asset']}",
        **{k:r[k] for k in ("kind","model","prompt","seed","seconds","width","height","created")},favorite=bool(r["favorite"]),
        reason=r["reason"],parent=r["parent"],name=r["name"])


def generations(kind="",model="",project="",search="",favorite=None,offset=0,limit=60):
    sync()
    where,values=["hidden=0"],{}
    for key,value in (("kind",kind),("model",model),("project",project)):
        if value:
            where.append(f"{key}=:{key}")
            values[key]=value
    if favorite is not None:
        where.append("favorite=:favorite")
        values["favorite"]=int(favorite)
    for i,word in enumerate(search.split()[:8]):
        where.append(f"(prompt LIKE :w{i} ESCAPE '\\' OR name LIKE :w{i} ESCAPE '\\' OR model LIKE :w{i} ESCAPE '\\')")
        values[f"w{i}"]="%"+word.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
    sql=" FROM studio_generations WHERE "+" AND ".join(where)
    with store.session() as db:
        total=db.execute(text("SELECT COUNT(*)"+sql),values).scalar()
        rows=db.execute(text("SELECT *"+sql+" ORDER BY created DESC,rowid DESC LIMIT :limit OFFSET :offset"),
                        values|dict(limit=limit,offset=offset)).mappings().all()
    return dict(total=total,items=[shown(r) for r in rows])


def mark(generation,*,favorite=None,hidden=None):
    sync()
    with store.session(True) as db:
        found=db.execute(text("SELECT * FROM studio_generations WHERE id=:i AND hidden=0"),dict(i=generation)).mappings().first()
        if not found:
            raise KeyError("Unknown generation")
        for key,value in (("favorite",favorite),("hidden",hidden)):
            if value is not None:
                db.execute(text(f"UPDATE studio_generations SET {key}=:v WHERE id=:i"),dict(v=int(value),i=generation))
        return shown({**found,**({} if favorite is None else dict(favorite=favorite))})


def add_sound(pid,name,shot="",at=0,gain=.5):
    """File a built-in effect in the film and place it on a shot."""
    from video_forge.studio_audio import make_sound, sounds
    label=next((s["label"] for s in sounds() if s["name"]==name),None)
    if label is None:
        raise KeyError("Unknown sound")
    chosen=next((s for s in store.Cut.model_validate(store.read(pid)["cut"]).shots if s.id==shot),None)
    if shot and chosen is None:
        raise KeyError("Unknown shot")
    if chosen and chosen.approved:
        raise ValueError("Unlock the shot first.")
    if chosen and len(chosen.sounds)>=6:
        raise ValueError("A shot can hold six sounds. Remove one first.")
    key=make_sound(pid,name)
    if not shot:
        return dict(store.read(pid),asset=key)
    def fn(now):
        for s in now.shots:
            if s.id==shot:
                s.sounds=[*s.sounds,store.Sound(asset=key,at=at,gain=gain,name=label[:60])]
    return dict(store.mutate(pid,fn),asset=key)


def attach(pid,project,asset,shot=""):
    """Copy an asset into a film. Pictures and clips become the visual of the shot, sound goes where it belongs."""
    source=store.media(project,asset)
    cut=store.Cut.model_validate(store.read(pid)["cut"])
    chosen=next((s for s in cut.shots if s.id==shot),None)
    if shot and chosen is None:
        raise KeyError("Unknown shot")
    if chosen and chosen.approved:
        raise ValueError("Unlock the shot first.")
    receipt=json.loads(source.with_suffix(".json").read_text(encoding="utf8"))
    origin=receipt.get("source") or {}
    audio=source.suffix in (".wav",".mp3",".m4a")
    kind=kind_of(asset,origin)
    key=asset if project==pid else providers.import_asset(pid,source,"audio" if audio else "visual",
        {**origin,"kind":kind,"parent":source.stem,"seconds":None})
    def fn(now):
        target=next((s for s in now.shots if s.id==shot),None)
        if target is None:
            if kind=="music" and not shot:
                now.music=key
            return
        if target.approved:
            raise ValueError("Unlock the shot first.")
        if kind=="voice":
            length=float(receipt["probe"]["format"]["duration"])
            target.audio,target.audio_offset,target.audio_trimmed,target.duration=key,0,False,max(.1,length+target.pause)
        elif audio:
            target.sounds=[*target.sounds,store.Sound(asset=key,name=str(origin.get("name") or "")[:60])]
        elif target.visual!=key:
            if target.visual:
                target.takes=[target.visual,*[t for t in target.takes if t not in (target.visual,key)]][:12]
            target.visual,target.offset,target.concerns,target.checked,target.attempts=key,0,[],"",0
            if target.provider in ("stage","comfyui"):
                target.provider="local"
    return dict(store.mutate(pid,fn),asset=key)


