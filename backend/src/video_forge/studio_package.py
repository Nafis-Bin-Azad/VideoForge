"""Everything that leaves the studio next to film.mp4, and the way back in."""
import json
import re
import shutil
import threading
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from sqlalchemy import text

from video_forge import studio_store as store
from video_forge.studio_render import JOINS, MOVING, TAIL, cues, import_asset, length, phrases, played, receipt, stamp, wrap
from video_forge.studio_store import Cut, media, uid

ASSET=re.compile(r"[a-f0-9]{32}\.(?:wav|jpg|webp|png|mp4|mp3|mov|webm|m4a|jpeg)")
MAX_JSON=32*1024**2
MAX_FILE=1024**3
MAX_TOTAL=20*1024**3
lock=threading.Lock()


def clock(seconds):
    m,s=divmod(int(seconds),60)
    h,m=divmod(m,60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def chapters(rows,fps):
    """YouTube needs the first chapter at 0:00 and at least 10 seconds in each."""
    total=sum(r["frames"] for r in rows)/fps
    found=[]
    name=""
    for r in rows:
        title=" ".join(r["shot"].chapter.split())
        if title and title!=name:
            name=title
            found.append((r["start"],title))
    if found and int(found[0][0]):
        found.insert(0,(0,"Intro"))
    out=[]
    for start,title in found:
        # A chapter that is too short gives way to the next one.
        if out and int(start)-int(out[-1][0])<10:
            before=out.pop()[0]
            start=start if out else before
        out.append((start,title))
    while len(out)>1 and total-out[-1][0]<10:
        out.pop()
    return [f"{clock(t)} {title}" for t,title in out]


def subtitles(rows,fps):
    """Subtitle entries of at most two lines with 42 characters."""
    out=[]
    for r in rows:
        for start,end,group in cues(phrases(r["words"],80),r["frames"]/fps):
            out.append((r["start"]+start,r["start"]+end,"\n".join(" ".join(w[0] for w in line) for line in wrap(group,42))))
    return out


def tools(pid,cut,shots):
    """Models that made the media in use, read from the asset receipts."""
    names=[]
    for key in dict.fromkeys(k for k in (*(k for s in shots for k in (s.visual,s.audio)),cut.music) if k):
        source=receipt(pid,key)["source"]
        name=source.get("model") or source.get("provider") or ""
        if name and name not in ("import",*names):
            names.append(name)
    return names


def description(cut,marks,made):
    page=cut.publish
    if page.description.strip():
        # Somebody wrote or approved this text, so it is used as it stands.
        return (page.title.strip() or cut.title)+"\n\n"+page.description.strip()+"\n"
    head=(page.title.strip() or cut.title)+"\n"
    if marks:
        head+="\nChapters\n"+"\n".join(marks)+"\n"
    tail=("\nThis video contains AI-generated content. Illustrations, animation and narration were created "
          "with the help of artificial intelligence.")
    if made:
        tail+="\nMade with: "+", ".join(made)
    # Research drafts put candidate claims before the register. Viewers need the register.
    sources=cut.sources.split("\nSource register\n")[-1].strip()
    room=5000-len(head)-len(tail)-20
    if len(sources)>room:
        sources=sources[:max(0,room)].rpartition("\n")[0]
    text=head+(f"\nSources\n{sources}\n" if sources else "")+tail+"\n"
    # YouTube rejects angle brackets.
    return text.replace("<","(").replace(">",")")


def otio(pid,cut,rows,revision):
    """An OpenTimelineIO timeline. Media paths are relative to the file."""
    fps=cut.fps
    def moment(n):
        return {"OTIO_SCHEMA":"RationalTime.1","rate":float(fps),"value":float(n)}
    def span(start,n):
        return {"OTIO_SCHEMA":"TimeRange.1","start_time":moment(start),"duration":moment(n)}
    def base(schema,name,**values):
        return {"OTIO_SCHEMA":schema,"metadata":{},"name":name,**values}
    def gap(n):
        return base("Gap.1","",source_range=span(0,n),effects=[],markers=[],enabled=True)
    def clip(key,name,start,n,available,note=None,effects=()):
        ref=base("ExternalReference.1",key,target_url="assets/"+key,available_image_bounds=None,
                 available_range=span(0,available) if available else None)
        return base("Clip.2",name,source_range=span(start,n),effects=list(effects),markers=[],enabled=True,
                    media_references={"DEFAULT_MEDIA":ref},active_media_reference_key="DEFAULT_MEDIA")|{"metadata":{"videoforge":note or {}}}
    def frames(key,kind):
        return int(length(receipt(pid,key)["probe"],kind)[0]*fps+.01)
    names=dict(crossfade="Crossfade",black="Fade through black",white="Fade through white",wipe="Wipe",slide="Slide")
    video,voice,music,effects=[],[],[],[]
    total=sum(r["frames"] for r in rows)
    chapter=""
    for r in rows:
        s,n=r["shot"],r["frames"]
        name=f"Shot {r['number']:03}"
        note=dict(shot=s.id,line=s.line,chapter=s.chapter,motion=s.motion)
        if s.transition!="cut" and video:
            video.append(base("Transition.1",names[s.transition],transition_type="SMPTE_Dissolve" if s.transition=="crossfade" else "Custom_Transition",
                              in_offset=moment(0),out_offset=moment(max(1,min(JOINS[s.transition],n-1)))))
        if s.visual.endswith(MOVING):
            size=max(1,frames(s.visual,"video"))
            start=min(round(s.offset*fps),size-1)
            run=min(n,size-start)
            first=clip(s.visual,name,start,run,size,note)
            video.append(first)
            if run<n:
                freeze=base("FreezeFrame.1","",effect_name="FreezeFrame",time_scalar=0.0,enabled=True)
                video.append(clip(s.visual,name+" hold",size-1,n-run,size,note,[freeze]))
        else:
            first=clip(s.visual,name,0,n,None,note)
            video.append(first)
        if s.chapter and s.chapter!=chapter:
            chapter=s.chapter
            first["markers"].append(base("Marker.2",chapter,color="GREEN",comment="",marked_range=span(first["source_range"]["start_time"]["value"],1)))
        start=round(s.audio_offset*fps)
        size=frames(s.audio,"audio") if s.audio else 0
        run=max(0,min(n,size-start))
        if run:
            voice.append(clip(s.audio,name,start,run,size,dict(gain=s.gain)))
        if run<n:
            voice.append(gap(n-run))
        # Effects may overlap and ring on into the next shot, so they are spread over as many tracks as they need.
        first=round(r["start"]*fps)
        for key,at,gain in sorted(played(s),key=lambda e:e[1]):
            begin=first+round(at*fps)
            size=frames(key,"audio")
            run=min(size,first+n+round(TAIL*fps)-begin,total-begin)
            if run<1 or begin>=first+n:
                continue
            track=next((x for x in effects if x[0]<=begin),None)
            if track is None:
                effects.append(track:=[0,[]])
            if begin>track[0]:
                track[1].append(gap(begin-track[0]))
            track[1].append(clip(key,name,0,run,size,dict(gain=gain)))
            track[0]=begin+run
    if cut.music:
        size=max(1,frames(cut.music,"audio"))
        for at in range(0,total,size):
            music.append(clip(cut.music,"Music",0,min(size,total-at),size,dict(gain=cut.music_gain)))
    tracks=[("Pictures","Video",video),("Narration","Audio",voice)]
    for i,(end,items) in enumerate(effects,1):
        tracks.append(("Effects" if i==1 else f"Effects {i}","Audio",items+([gap(total-end)] if end<total else [])))
    if music:
        tracks.append(("Music","Audio",music))
    children=[base("Track.1",name,kind=kind,children=items,source_range=None,effects=[],markers=[],enabled=True)
              for name,kind,items in tracks]
    stack=base("Stack.1","tracks",children=children,source_range=None,effects=[],markers=[],enabled=True)
    return base("Timeline.1",cut.title,global_start_time=None,tracks=stack)|{
        "metadata":{"videoforge":dict(project=pid,revision=revision,aspect=cut.aspect,height=cut.height)}}


README="""{title}

film.mp4            Finished film
description.txt     Title, chapters, sources and AI disclosure for the upload page
captions.srt, .vtt  Subtitles timed to the spoken words
chapters.txt        Chapters in YouTube format (YouTube shows them from three chapters on)
timeline.otio       OpenTimelineIO timeline for DaVinci Resolve and other editors
voice.wav           Narration only
effects.wav         Sound effects only
music.wav           Music only, already turned down under the voice
                    The three add up to the mix in film.mp4 before its final loudness step
publish.txt         Title, description and tags to paste into the upload page
thumbnail.*         The chosen thumbnail. All versions are in thumbnails/
assets/             Pictures, clips and sounds, each with a JSON receipt of how it was made
project.json        The VideoForge project
storyboard.json     The project with shot times
script.txt, sources.txt, quality.json, ffprobe.json

Keep timeline.otio next to assets/. Camera moves, layers and captions are part of film.mp4 only.
Import this package in VideoForge to get an editable copy of the project.
Generated content must stay disclosed as such. The LTX-2 licence and YouTube both require it.
"""


def shot_assets(s):
    return [k for k in (s.audio,s.visual,s.effect,s.reference,*s.references,*(x.asset for x in s.sounds),*(x.asset for x in s.layers),
                        s.stage.background if s.stage else "") if k]


def used(cut):
    """Assets needed to render or continue this cut. Earlier takes stay behind."""
    page=cut.publish
    keys=[cut.music,*(k for c in cut.cast for k in (c.sheet,*(v.asset for v in c.views))),*(e.sheet for e in cut.elements),*cut.style_bible.refs,
          page.thumbnail,*(k for t in page.thumbnails for k in (t.asset,t.picture)),*(k for s in cut.shots for k in shot_assets(s))]
    return [k for k in dict.fromkeys(keys) if k]


def thumbnails(out,pid,cut):
    """The pictures for the upload page under names people can find."""
    page=cut.publish
    ready=[t.asset for t in page.thumbnails if t.asset]
    if page.thumbnail:
        path=media(pid,page.thumbnail)
        shutil.copyfile(path,out/("thumbnail"+path.suffix))
    if ready:
        (out/"thumbnails").mkdir()
    for i,key in enumerate(ready,1):
        path=media(pid,key)
        shutil.copyfile(path,out/"thumbnails"/f"thumbnail-{i}{path.suffix}")


def portable(value):
    """A receipt without the folders of this computer. Packages are made to be handed on."""
    if isinstance(value,dict):
        return {k:portable(v) for k,v in value.items()}
    if isinstance(value,list):
        return [portable(v) for v in value]
    if isinstance(value,str) and len(value)<1000 and re.match(r"[A-Za-z]:[\\/]|/[^/\s]+/|\\\\",value):
        return re.split(r"[\\/]",value)[-1]
    return value


def write(out,pid,revision,cut,rows,checks,preview):
    """Write every file that belongs to an export. Rows come from render()."""
    for r in rows:
        r["start"]=r["first"]/cut.fps
    shots=[r["shot"] for r in rows]
    marks=chapters(rows,cut.fps)
    entries=subtitles(rows,cut.fps)
    manifest=cut.model_dump()
    manifest.update(project=pid,revision=revision)
    manifest["shots"]=[r["shot"].model_dump()|dict(number=r["number"],start=r["start"],end=r["start"]+r["frames"]/cut.fps) for r in rows]
    files={"storyboard.json":manifest,"ffprobe.json":checks["info"],"quality.json":checks["issues"]}
    text={"project.json":cut.model_dump_json(indent=2),
          "captions.srt":"\n".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{t}\n" for i,(a,b,t) in enumerate(entries,1)),
          "captions.vtt":"WEBVTT\n\n"+"\n".join(f"{stamp(a,'.')} --> {stamp(b,'.')}\n"
              +t.replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")+"\n" for a,b,t in entries),
          "chapters.txt":"\n".join(marks),"script.txt":"\n".join(s.line for s in shots),"sources.txt":cut.sources,
          "description.txt":description(cut,marks,tools(pid,cut,shots)),"README.txt":README.replace("{title}",cut.title)}
    if not preview:
        from video_forge.studio_publish import page_text
        files["timeline.otio"]=otio(pid,cut,rows,revision)
        text["publish.txt"]=page_text(pid,cut)
        thumbnails(out,pid,cut)
        (out/"assets").mkdir()
        for key in used(cut):
            path=media(pid,key)
            shutil.copyfile(path,out/"assets"/path.name)
            text["assets/"+path.stem+".json"]=json.dumps(portable(receipt(pid,key)),indent=2)
    for name,data in files.items():
        text[name]=json.dumps(data,indent=2,ensure_ascii=False)
    for name,data in text.items():
        (out/name).write_text(data,encoding="utf8",newline="\n")


def package(pid,key):
    """Zip a full export once and return (path, download name)."""
    out=store.ROOT/"outputs"/pid/key
    if not (out/"film.mp4").is_file():
        raise KeyError("Unknown export")
    if not (out/"assets").is_dir():
        raise ValueError("Previews have no package. Run a full export first.")
    title=json.loads((out/"project.json").read_text(encoding="utf8"))["title"]
    name=re.sub(r"[^\w-]+","-",title).strip("-")[:80] or "videoforge"
    target=out/"package.zip"
    with lock:
        if not target.is_file():
            temp=out/(uid()+".tmp")
            try:
                with zipfile.ZipFile(temp,"w") as archive:
                    for path in sorted(out.rglob("*")):
                        if path.is_file() and path.suffix not in (".tmp",".zip"):
                            plain=path.suffix in (".json",".txt",".srt",".vtt",".otio")
                            archive.write(path,f"{name}/{path.relative_to(out).as_posix()}",
                                          zipfile.ZIP_DEFLATED if plain else zipfile.ZIP_STORED)
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
    return target,name+".zip"


def parse(raw):
    """A cut from project.json, storyboard.json or a handoff with a script. IDs are always new."""
    try:
        data=json.loads(raw.decode("utf-8-sig"))
    except (ValueError,RecursionError) as exc:
        raise ValueError("The project file is not valid JSON") from exc
    if not isinstance(data,dict):
        raise ValueError("Expected one project object")
    data.pop("project",None)
    data.pop("revision",None)
    script=data.pop("script","")
    shots=data.setdefault("shots",[])
    if not isinstance(script,str) or not isinstance(shots,list) or not all(isinstance(s,dict) for s in shots):
        raise ValueError("Expected a script text or a list of shots")
    if script.strip() and shots:
        raise ValueError("Send a script or shots, not both")
    for s in shots:
        for extra in ("start","end","number"):
            s.pop(extra,None)
    if script.strip():
        lines=[(i,line.strip()) for i,line in enumerate(script.splitlines()) if line.strip()]
        # Estimates until the narration is recorded. 1100 leaves room for 1000 shots of at least .1 s under the 1200 s limit.
        spoken=[max(1,len(line.split())/2.5) for _,line in lines]
        fit=min(1,1100/sum(spoken))
        data["shots"]=[dict(line=line,seed=42+i,duration=round(max(.1,s*fit),3)) for (i,line),s in zip(lines,spoken)]
    cut=Cut.model_validate(data)
    people={c.id:uid() for c in cut.cast}
    for person in cut.cast:
        person.id=people[person.id]
    things={e.id:uid() for e in cut.elements}
    for thing in cut.elements:
        thing.id=things[thing.id]
    for s in cut.shots:
        s.id=uid()
        s.cast=[people[c] for c in s.cast if c in people]
        s.elements=[things[e] for e in s.elements if e in things]
    return cut


def relink(cut,known):
    """Point the cut at imported assets. Whatever is missing becomes an empty slot on an unlocked shot."""
    new=lambda key: known.get(key,"")
    cut.music=new(cut.music)
    for person in cut.cast:
        person.sheet=new(person.sheet)
        person.views=[v for v in person.views if v.asset in known]
        for view in person.views:
            view.asset=new(view.asset)
    for thing in cut.elements:
        thing.sheet=new(thing.sheet)
    cut.style_bible.refs=[known[k] for k in cut.style_bible.refs if k in known]
    page=cut.publish
    page.thumbnail=new(page.thumbnail)
    for thumb in page.thumbnails:
        thumb.asset,thumb.picture=new(thumb.asset),new(thumb.picture)
    page.thumbnails=[t for t in page.thumbnails if t.asset or t.picture]
    for s in cut.shots:
        if any(k not in known for k in shot_assets(s)):
            s.approved=False
        s.checked=new(s.checked)
        s.takes=[known[k] for k in s.takes if k in known]
        s.references=[known[k] for k in s.references if k in known]
        s.sounds=[x for x in s.sounds if x.asset in known]
        s.layers=[x for x in s.layers if x.text or x.mark or x.asset in known]
        for x in (*s.sounds,*s.layers):
            x.asset=new(x.asset)
        if s.stage:
            s.stage.background=new(s.stage.background)
        for field in ("audio","visual","effect","reference"):
            setattr(s,field,new(getattr(s,field)))


def bring_in(file):
    """Create a new project from an uploaded package or project JSON. Only known names are ever read."""
    if not zipfile.is_zipfile(file):
        file.seek(0)
        raw=file.read(MAX_JSON+1)
        if len(raw)>MAX_JSON:
            raise ValueError("The project file is too large")
        return create(parse(raw),{},None)
    file.seek(0)
    try:
        with zipfile.ZipFile(file) as archive:
            items=[i for i in archive.infolist() if not i.is_dir()]
            for item in items:
                path=PurePosixPath(item.filename.replace("\\","/"))
                if path.is_absolute() or ".." in path.parts or ":" in item.filename or "\0" in item.filename:
                    raise ValueError("The package contains an unsafe path")
            if len(items)>20000 or sum(i.file_size for i in items)>MAX_TOTAL:
                raise ValueError("The package is too large")
            projects=[i for i in items if PurePosixPath(i.filename).name=="project.json" and i.filename.count("/")<2]
            if len(projects)!=1 or projects[0].file_size>MAX_JSON:
                raise ValueError("The package needs exactly one project.json")
            root=projects[0].filename[:-len("project.json")]+"assets/"
            entries={i.filename[len(root):]:i for i in items if i.filename.startswith(root)}
            return create(parse(archive.read(projects[0])),entries,archive)
    except (zipfile.BadZipFile,NotImplementedError,RuntimeError,EOFError,zlib.error) as exc:
        raise ValueError("The package is damaged or encrypted") from exc


def timing(words):
    return isinstance(words,list) and all(isinstance(w,list) and len(w)==3 and isinstance(w[0],str) and w[0].strip()
        and all(isinstance(t,(int,float)) and 0<=t<=1200 for t in w[1:]) for w in words)


def origin(source):
    """The history of a packaged asset. A field of an unexpected type would stop the film check or the export later."""
    if not isinstance(source,dict):
        return {}
    kinds=dict(match=(int,float),provider=str,model=str,settings=dict)
    source={k:v for k,v in source.items() if k not in kinds or isinstance(v,kinds[k])}
    if not timing(source.get("words",[])):
        del source["words"]
    return source


def discard(pid):
    """Remove a project whose import failed."""
    with store.session(True) as db:
        for table,column in (("studio_history","project"),("shots","project_id"),("scenes","project_id"),("projects","id")):
            db.execute(text(f"DELETE FROM {table} WHERE {column}=:p"),dict(p=pid))
    shutil.rmtree(store.MEDIA/pid,ignore_errors=True)


def create(cut,entries,archive):
    pid=store.save(Cut(title=cut.title))["id"]
    try:
        return fill(pid,cut,entries,archive)
    except BaseException:
        discard(pid)
        raise


def fill(pid,cut,entries,archive):
    wanted=used(cut)
    with TemporaryDirectory() as tmp:
        def fetch(key):
            item=entries.get(key)
            if not item or not ASSET.fullmatch(key) or item.file_size>MAX_FILE:
                return ""
            path=Path(tmp)/key
            try:
                with archive.open(item) as packed,path.open("wb") as target:
                    shutil.copyfileobj(packed,target,1048576)
                note=entries.get(key.rpartition(".")[0]+".json")
                source={}
                if note and note.file_size<4*1024**2:
                    source=json.loads(archive.read(note)).get("source")
                return import_asset(pid,path,"audio" if path.suffix in (".wav",".mp3",".m4a") else "visual",origin(source))
            except (ValueError,AttributeError,RecursionError,zlib.error,zipfile.BadZipFile):
                return ""
            finally:
                path.unlink(missing_ok=True)
        with ThreadPoolExecutor(8) as pool:
            known={old:new for old,new in zip(wanted,pool.map(fetch,wanted)) if new}
    missing=[key for key in wanted if key not in known]
    relink(cut,known)
    return {**store.save(cut,pid,1,note="import"),"missing":missing}
