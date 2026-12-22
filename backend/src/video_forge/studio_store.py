"""Versioned cuts share the canonical project and shot tables."""
import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import create_engine, select, text, URL
from sqlalchemy.orm import Session

from video_forge.config import get_settings
from video_forge import studio_models
from video_forge.core.models.project import ProjectModel, SceneModel, ShotModel

ROOT = Path(os.environ.get("VIDEOFORGE_STUDIO", "C:/AI/VideoForgeStudio" if os.name=="nt" else Path.home() / "VideoForgeStudio")).resolve()
MEDIA = ROOT / "projects" / "media"
LEGACY = ROOT / "projects" / "legacy.sqlite3"


def uid():
    return uuid.uuid4().hex


class Layer(BaseModel):
    model_config=ConfigDict(extra="forbid")
    asset: str = ""
    text: str = Field("",max_length=140)
    mark: Literal["","circle","underline","spotlight","arrow"] = ""
    enter: Literal["none","fade","pop","slide"] = "none"
    leave: Literal["none","fade","pop","slide"] = "none"
    end_scale: float | None = Field(None,ge=.03,le=2)
    start: float = Field(0,ge=0,le=1)
    end: float = Field(1,ge=0,le=1)
    x: float = Field(.5,ge=0,le=1)
    y: float = Field(.75,ge=0,le=1)
    end_x: float = Field(.5,ge=0,le=1)
    end_y: float = Field(.75,ge=0,le=1)
    scale: float = Field(.4,ge=.03,le=2)
    rotation: float = Field(0,ge=-360,le=360)
    opacity: float = Field(1,ge=0,le=1)

    @model_validator(mode="after")
    def check_layer(self):
        if self.end<=self.start or sum(map(bool,(self.asset,self.text,self.mark)))!=1:
            raise ValueError("A layer requires one asset, text or mark and a positive time range")
        return self


class View(BaseModel):
    """One more picture of the same character, place or object."""
    model_config=ConfigDict(extra="forbid")
    asset: str
    view: Literal["front","side","three-quarter","back","other"] = "front"
    expression: str = Field("",max_length=60)
    pose: str = Field("",max_length=120)
    model: str = Field("",max_length=80)
    seed: int = Field(0,ge=0,le=4294967295)


class Element(BaseModel):
    """A recurring place, prop, map or object. Its picture is given to the model like a character sheet."""
    model_config=ConfigDict(extra="forbid")
    id: str = Field(default_factory=uid, pattern=r"^[a-f0-9]{32}$")
    kind: Literal["place","prop","map","object"] = "object"
    name: str = Field(min_length=1,max_length=60)
    look: str = Field("",max_length=600)
    sheet: str = ""


class StyleBible(BaseModel):
    model_config=ConfigDict(extra="forbid")
    line: str = Field("",max_length=300)
    palette: list[str] = Field(default_factory=list,max_length=12)
    lighting: str = Field("",max_length=300)
    avoid: str = Field("",max_length=400)
    refs: list[str] = Field(default_factory=list,max_length=6)


class Claim(BaseModel):
    model_config=ConfigDict(extra="forbid")
    text: str = Field(max_length=600)
    sources: list[int] = Field(default_factory=list,max_length=12)
    status: Literal["supported","doubtful","unchecked"] = "unchecked"
    note: str = Field("",max_length=400)


class Dossier(BaseModel):
    model_config=ConfigDict(extra="forbid")
    summary: str = Field("",max_length=4000)
    angles: list[str] = Field(default_factory=list,max_length=8)
    angle: str = Field("",max_length=600)
    claims: list[Claim] = Field(default_factory=list,max_length=60)


class Thumbnail(BaseModel):
    model_config=ConfigDict(extra="forbid")
    asset: str = ""
    picture: str = ""
    text: str = Field("",max_length=60)
    prompt: str = Field("",max_length=2000)


class Publish(BaseModel):
    """Everything for the YouTube page. Nothing is uploaded from here."""
    model_config=ConfigDict(extra="forbid")
    titles: list[str] = Field(default_factory=list,max_length=5)
    title: str = Field("",max_length=100)
    description: str = Field("",max_length=5000)
    tags: list[str] = Field(default_factory=list,max_length=30)
    thumbnails: list[Thumbnail] = Field(default_factory=list,max_length=6)
    thumbnail: str = ""


class Sound(BaseModel):
    model_config=ConfigDict(extra="forbid")
    asset: str
    at: float = Field(0,ge=0,le=1200)
    gain: float = Field(.5,ge=0,le=3)
    name: str = Field("",max_length=60)


class Character(BaseModel):
    """A recurring person. The sheet is the reference image that keeps every drawing on model."""
    model_config=ConfigDict(extra="forbid")
    id: str = Field(default_factory=uid, pattern=r"^[a-f0-9]{32}$")
    name: str = Field(min_length=1,max_length=60)
    look: str = Field("",max_length=600)
    rig: Literal["","scout","friend"] = ""
    sheet: str = ""
    hair: str = Field("",max_length=160)
    face: str = Field("",max_length=160)
    clothing: str = Field("",max_length=240)
    body: str = Field("",max_length=160)
    palette: list[str] = Field(default_factory=list,max_length=8)
    views: list[View] = Field(default_factory=list,max_length=16)

    def describe(self):
        """The full description used in every prompt. Old characters only have look."""
        parts=[self.look,self.hair and f"hair: {self.hair}",self.face and f"face: {self.face}",
               self.clothing and f"wears {self.clothing}",self.body and f"body: {self.body}",
               self.palette and "colours: "+", ".join(self.palette)]
        return ". ".join(p.strip().rstrip(".") for p in parts if p and p.strip())


class Actor(BaseModel):
    model_config=ConfigDict(extra="forbid")
    rig: Literal["scout","friend"] = "scout"
    x: float = Field(.3,ge=-.3,le=1.3)
    to_x: float = Field(.3,ge=-.3,le=1.3)
    y: float = Field(.9,ge=.2,le=1.6)
    size: float = Field(1.6,ge=.3,le=5)
    facing: Literal["right","left"] = "right"
    action: Literal["idle","walk","run","point","wave","talk","stop","think","celebrate"] = "idle"
    mood: Literal["neutral","happy","worried","shocked","sad","angry"] = "neutral"
    outfit: Literal["tunic","modern"] = "tunic"
    at: float = Field(0,ge=0,le=1)

    @model_validator(mode="before")
    @classmethod
    def stand_still(cls,data):
        # Someone placed without a destination stays there.
        if isinstance(data,dict) and "x" in data and "to_x" not in data:
            return {**data,"to_x":data["x"]}
        return data


class Prop(BaseModel):
    model_config=ConfigDict(extra="forbid")
    kind: Literal["tree","bird","lion","fire","sun","moon","cloud","question","idea","alert","arrow","bubble","label","map","bars",
                  "linechart","timeline","route","versus","counter"]
    x: float = Field(.5,ge=0,le=1)
    y: float = Field(.3,ge=0,le=1)
    size: float = Field(1,ge=.2,le=4)
    at: float = Field(0,ge=0,le=1)
    text: str = Field("",max_length=60)
    values: list[float] = Field(default_factory=list,max_length=8)


class Stage(BaseModel):
    """A shot drawn and animated by code. Perfectly repeatable and free of GPU work."""
    model_config=ConfigDict(extra="forbid")
    backdrop: Literal["paper","savanna","city","night","cave","snow","sea","asset"] = "paper"
    background: str = ""
    actors: list[Actor] = Field(default_factory=list,max_length=4)
    props: list[Prop] = Field(default_factory=list,max_length=10)


class Shot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(default_factory=uid, pattern=r"^[a-f0-9]{32}$")
    line: str = Field(max_length=4000)
    prompt: str = Field(default="", max_length=4000)
    chapter: str = Field(default="", max_length=200)
    duration: float = Field(default=4, ge=0.1, le=1200)
    approved: bool = False
    audio_offset: float = Field(default=0,ge=0,le=1200)
    audio_trimmed: bool = False
    layers: list[Layer]=Field(default_factory=list,max_length=12)
    effect: str = ""
    effect_gain: float = Field(default=.5,ge=0,le=3)
    caption: str = Field(default="",max_length=300)
    clip: bool = False
    reference: str = ""
    references: list[str] = Field(default_factory=list,max_length=6)
    elements: list[str] = Field(default_factory=list,max_length=4)
    image_model: str = ""
    video_model: str = ""
    video_prompt: str = Field(default="",max_length=2000)
    negative: str = Field(default="",max_length=1000)
    important: bool = False
    lock_seed: bool = False
    sounds: list[Sound] = Field(default_factory=list,max_length=6)
    sound_note: str = Field(default="",max_length=200)
    delivery: str = Field(default="",max_length=200)
    clean_audio: bool = False
    end_zoom: float = Field(default=1, ge=1, le=3)
    visual: str = ""
    audio: str = ""
    offset: float = Field(default=0, ge=0, le=1200)
    gain: float = Field(default=1, ge=0, le=3)
    zoom: float = Field(default=1, ge=1, le=3)
    x: float = Field(default=.5, ge=0, le=1)
    y: float = Field(default=.5, ge=0, le=1)
    motion: Literal["still", "push", "pull", "pan", "fade", "keyframes", "parallax"] = "still"
    seed: int = Field(default=42, ge=0, le=4294967295)
    provider: Literal["local","stage","higgsfield","comfyui"] = "local"
    cast: list[str] = Field(default_factory=list,max_length=4)
    stage: Stage | None = None
    pause: float = Field(default=0,ge=0,le=5)
    transition: Literal["cut","crossfade","black","white","wipe","slide"] = "cut"
    end_x: float = Field(default=.5,ge=0,le=1)
    end_y: float = Field(default=.5,ge=0,le=1)
    takes: list[str] = Field(default_factory=list,max_length=12)
    concerns: list[str] = Field(default_factory=list,max_length=8)
    checked: str = ""
    attempts: int = Field(default=0,ge=0,le=99)

    @model_validator(mode="after")
    def check_models(self):
        studio_models.known("image",self.image_model)
        studio_models.known("video",self.video_model)
        return self


class Cut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=250)
    shots: list[Shot] = Field(default_factory=list, max_length=1000)
    sources: str = Field(default="", max_length=100000)
    online_research: bool = False
    evidence: list[dict[str,str]] = Field(default_factory=list,max_length=50)
    vision_review: list[str] = Field(default_factory=list,max_length=6000)
    review: list[str] = Field(default_factory=list,max_length=1000)
    bible: str = Field(default="", max_length=16000)
    mode: Literal["guided", "manual", "automatic"] = "guided"
    voice: str = Field(default="am_michael", pattern=r"^[ab][fm]_[a-z0-9_]+$")
    aspect: Literal["16:9","9:16"] = "16:9"
    fps: Literal[24,30] = 24
    music: str = ""
    target_shots: int = Field(default=12,ge=1,le=500)
    target_seconds: int = Field(default=45,ge=1,le=1200)
    image_model: str = "auto"
    video_model: str = "auto"
    performance: Literal["draft","fast","balanced","high","low_vram","cloud_hybrid"] = "balanced"
    image_size: str = Field(default="",pattern=r"^(\d{3,4}x\d{3,4})?$")
    checkpoints: list[Literal["research","script","cast","narrate","images","video","preview"]]=Field(default_factory=lambda:["research","script","images","preview"])
    music_gain: float = Field(default=.07,ge=0,le=1)
    cast: list[Character] = Field(default_factory=list,max_length=12)
    captions: Literal["off","line","words"] = "off"
    voice_speed: float = Field(default=1,ge=.6,le=1.6)
    pronunciations: dict[str,str] = Field(default_factory=dict,max_length=100)
    audience: str = Field(default="Curious general viewers",max_length=300)
    instructions: str = Field(default="",max_length=4000)
    writer: Literal["ollama","claude","codex","openrouter","gemini","groq"] = "ollama"
    cast_plan: Literal["invent","none","manual"] = "invent"
    animation: Literal["light","balanced","rich"] = "balanced"
    height: Literal[1080,1440,2160] = 1080
    duck: bool = True
    auto_review: bool = True
    upscale: bool = False
    encoder: Literal["auto","x264","nvenc"] = "auto"
    voice_engine: Literal["kokoro","qwen3"] = "kokoro"
    delivery: str = Field(default="",max_length=300)
    subscribe: Literal["off","subtle"] = "off"
    elements: list[Element] = Field(default_factory=list,max_length=40)
    style_bible: StyleBible = Field(default_factory=StyleBible)
    dossier: Dossier = Field(default_factory=Dossier)
    publish: Publish = Field(default_factory=Publish)
    cloud_budget: float = Field(default=0,ge=0,le=100000)
    style: str = Field(default="Minimal ink cartoon, expressive stick figures, warm paper, ochre and teal.", max_length=2000)

    @model_validator(mode="after")
    def check_cut(self):
        if len(set(s.id for s in self.shots)) != len(self.shots):
            raise ValueError("Shot IDs must be unique")
        people={c.id for c in self.cast}
        if len(people)!=len(self.cast) or len({c.name.lower() for c in self.cast})!=len(self.cast):
            raise ValueError("Cast members need unique names")
        things={e.id for e in self.elements}
        if len(things)!=len(self.elements) or len({e.name.lower() for e in self.elements})!=len(self.elements):
            raise ValueError("Places and objects need unique names")
        studio_models.known("image",self.image_model)
        studio_models.known("video",self.video_model)
        for s in self.shots:
            if not s.approved:
                s.cast=[c for c in dict.fromkeys(s.cast) if c in people]
                s.elements=[e for e in dict.fromkeys(s.elements) if e in things]
        if sum(s.duration for s in self.shots)>1200.00001:
            raise ValueError("Total duration exceeds 20 minutes")
        return self


def engine():
    db=Path(get_settings().storage.db_path)
    return create_engine(URL.create("sqlite",database=str(db)),connect_args={"timeout":20})


@contextmanager
def session(write=False):
    eng=engine()
    try:
        with Session(eng,expire_on_commit=False) as db:
            if write:
                db.execute(text("BEGIN IMMEDIATE"))
            yield db
            if write:
                db.commit()
    finally:
        eng.dispose()


def setup():
    with session(True) as db:
        db.execute(text("""CREATE TABLE IF NOT EXISTS studio_history(
            project TEXT, revision INTEGER, content TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(project,revision))"""))
        db.execute(text("""CREATE TABLE IF NOT EXISTS studio_queue(
            id TEXT PRIMARY KEY, project TEXT, revision INTEGER, action TEXT, target TEXT,
            status TEXT, progress INTEGER DEFAULT 0, message TEXT DEFAULT '', result TEXT DEFAULT '',
            created TEXT DEFAULT CURRENT_TIMESTAMP, updated TEXT DEFAULT CURRENT_TIMESTAMP)"""))
        for table,column in (("studio_history","note"),("studio_history","worker"),("studio_queue","payload")):
            if column not in {row[1] for row in db.execute(text(f"PRAGMA table_info({table})"))}:
                db.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} TEXT DEFAULT ''"))


def read(pid,rev=None,db=None):
    if db is None:
        with session() as conn:
            return read(pid,rev,conn)
    sql="SELECT revision,content FROM studio_history WHERE project=:p"
    if rev is not None:
        sql+=" AND revision=:rev"
    row=db.execute(text(sql+" ORDER BY revision DESC LIMIT 1"),dict(p=pid,rev=rev)).first()
    if not row:
        raise KeyError("Unknown studio project or revision")
    return {"id":pid,"revision":row[0],"cut":json.loads(row[1])}


def media(pid,key):
    import re
    if not re.fullmatch(r"[a-f0-9]{32}",pid) or not re.fullmatch(r"[a-f0-9]{32}\.(?:wav|jpg|webp|png|mp4|mp3|mov|webm|m4a|jpeg)",key):
        raise ValueError("Invalid asset")
    path=MEDIA/pid/key
    if not path.is_file() or not path.resolve().is_relative_to((MEDIA/pid).resolve()):
        raise ValueError("Missing asset")
    return path


def save(cut:Cut,pid=None,revision=0,*,note="edit"):
    """Replace a whole cut. A stale revision is rejected so nobody's edit is lost."""
    cut=Cut.model_validate(cut.model_dump())
    with session(True) as db:
        old=None
        if pid is not None:
            old=read(pid,db=db)
            if revision!=old["revision"]:
                raise ValueError("Project changed. Reload before editing.")
        pid=_store(db,pid,cut,old,note=note)
    return read(pid)


def mutate(pid,change,*,worker="",note="edit",done=""):
    """Apply a small change to whatever the newest cut is, inside one write transaction.
    Workers use this, so finished media never overwrites edits made while they were running."""
    with session(True) as db:
        old=read(pid,db=db)
        cut=Cut.model_validate(old["cut"])
        change(cut)
        _store(db,pid,Cut.model_validate(cut.model_dump()),old,worker=worker,note=note)
        if worker and done:
            # Saved together with the result, so a resumed job never repeats finished work.
            payload=json.loads(db.execute(text("SELECT payload FROM studio_queue WHERE id=:j"),dict(j=worker)).scalar() or "{}")
            payload["done"]=[*payload.get("done",[]),done]
            db.execute(text("UPDATE studio_queue SET payload=:p WHERE id=:j"),dict(p=json.dumps(payload),j=worker))
    return read(pid)


def _store(db,pid,cut,old,*,worker="",note="edit"):
    revision=old["revision"] if old else 0
    if old is None:
        pid=uid()
        project=ProjectModel(id=pid,title=cut.title,output_format="long_form",status="draft")
        db.add(project)
        db.add(SceneModel(id=pid,project_id=pid,title="Studio timeline"))
    else:
        # Removing a character from the film may drop it from an approved shot. Nothing else may change there.
        people={c.id for c in cut.cast}
        things={e.id for e in cut.elements}
        def content(shot):
            return shot.model_dump()|dict(cast=[c for c in shot.cast if c in people],elements=[e for e in shot.elements if e in things])
        locked={s.id:content(s) for s in Cut.model_validate(old["cut"]).shots if s.approved}
        after={s.id:content(s) for s in cut.shots}
        if any(k not in after or {**after[k],"approved":True}!=v for k,v in locked.items()):
            raise ValueError("Unlock approved shots in a separate edit first.")
        project=db.get(ProjectModel,pid)
        if project is None:
            raise ValueError("Canonical project missing")
    incoming={s.id for s in cut.shots}
    if incoming and db.scalar(select(ShotModel.id).where(ShotModel.id.in_(incoming),ShotModel.project_id!=pid)):
        raise ValueError("Shot belongs to another project")
    if worker and db.execute(text("SELECT status FROM studio_queue WHERE id=:j"),{"j":worker}).scalar() not in ("running","pausing"):
        raise InterruptedError()
    if cut.music:
        check_asset(pid,cut.music,"audio")
    for person in cut.cast:
        for key in (person.sheet,*(v.asset for v in person.views)):
            if key:
                check_asset(pid,key,"video")
    for key in (*(e.sheet for e in cut.elements),*cut.style_bible.refs,cut.publish.thumbnail,
                *(k for t in cut.publish.thumbnails for k in (t.asset,t.picture))):
        if key:
            check_asset(pid,key,"video")
    project.title=cut.title
    project.synopsis="\n".join(s.line for s in cut.shots)
    project.metadata_json=json.dumps(dict(studio_revision=revision+1,source_register=cut.sources))
    existing={row.id:row for row in db.scalars(select(ShotModel).where(ShotModel.project_id==pid))}
    known={s["id"]:s for s in old["cut"]["shots"]} if old else {}
    for i,s in enumerate(cut.shots):
        row=existing.pop(s.id,None)
        if row is None:
            row=ShotModel(project_id=pid,id=s.id,scene_id=pid)
            db.add(row)
        row.sequence_index=i
        row.audio_line=row.subtitle_line=s.line
        row.duration_seconds=s.duration
        row.aspect_ratio=cut.aspect
        row.fps=cut.fps
        row.render_seed=s.seed
        row.prompt=s.prompt
        row.status="approved" if s.approved else "pending"
        before=known.get(s.id,{})
        for field,kind in (("audio","audio"),("effect","audio"),("visual","video"),("reference","video")):
            key=getattr(s,field)
            if key and key!=before.get(field):
                check_asset(pid,key,kind)
        for layer in s.layers:
            if layer.asset:
                check_asset(pid,layer.asset,"video")
        for key in s.references:
            if key not in before.get("references",[]):
                check_asset(pid,key,"video")
        for sound in s.sounds:
            check_asset(pid,sound.asset,"audio")
        if s.stage and s.stage.background:
            check_asset(pid,s.stage.background,"video")
        row.audio_path=str(media(pid,s.audio)) if s.audio else None
        row.video_path=row.image_path=None
        if s.visual:
            path=media(pid,s.visual)
            if path.suffix in (".mp4",".mov",".webm"):
                row.video_path=str(path)
            else:
                row.image_path=str(path)
    for row in existing.values():
        db.delete(row)
    if worker:
        # A 250 shot batch commits 250 times. Keep only the newest state of each job.
        db.execute(text("DELETE FROM studio_history WHERE project=:p AND revision=:r AND worker=:w"),
                   dict(p=pid,r=revision,w=worker))
        db.execute(text("UPDATE studio_queue SET revision=:r WHERE id=:j"),dict(j=worker,r=revision+1))
    db.execute(text("INSERT INTO studio_history(project,revision,content,note,worker) VALUES(:p,:r,:v,:n,:w)"),
               dict(p=pid,r=revision+1,v=cut.model_dump_json(),n=note,w=worker))
    # Long editing sessions autosave constantly. Job results and imports are never pruned.
    db.execute(text("DELETE FROM studio_history WHERE project=:p AND note='edit' AND revision<:r"),
               dict(p=pid,r=revision+1-300))
    return pid


def revisions(pid):
    with session() as db:
        read(pid,db=db)
        return [dict(row) for row in db.execute(text(
            "SELECT revision,created,note FROM studio_history WHERE project=:p ORDER BY revision DESC LIMIT 200"),
            dict(p=pid)).mappings()]


def check_asset(pid,key,kind):
    path=media(pid,key)
    info=json.loads(path.with_suffix(".json").read_text(encoding="utf8"))["probe"]
    if not any(s["codec_type"]==kind for s in info["streams"]):
        raise ValueError(f"Expected {kind} asset")


def projects():
    from video_forge.studio_tools import adopt, hidden
    tools=hidden() or adopt()
    with session() as db:
        rows=db.execute(text("""SELECT h.project AS id,p.title,h.revision,h.created AS modified,h.content
          FROM studio_history h JOIN projects p ON p.id=h.project
          WHERE h.revision=(SELECT MAX(revision) FROM studio_history WHERE project=h.project)
          ORDER BY h.created DESC,h.rowid DESC""")).mappings().all()
    out=[]
    for row in rows:
        cut=json.loads(row["content"])
        if row["id"]==tools:
            continue
        shots=cut["shots"]
        out.append(dict(id=row["id"],title=row["title"],revision=row["revision"],modified=row["modified"],
            shots=len(shots),seconds=round(sum(s["duration"] for s in shots),1),
            narrated=sum(bool(s["audio"]) for s in shots),illustrated=sum(bool(s["visual"]) for s in shots),
            approved=sum(bool(s["approved"]) for s in shots),
            cover=next((s["visual"] for s in shots if s["visual"].endswith((".jpg",".png",".webp",".jpeg"))),"")))
    return out
