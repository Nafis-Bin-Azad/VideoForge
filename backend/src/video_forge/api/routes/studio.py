"""Local production cuts, assets, worker and legacy import endpoints."""
import json
import logging
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text

from video_forge import studio_store as store, studio_legacy, studio_jobs, studio_providers
from video_forge.studio_render import import_asset, qc
from video_forge.studio_store import Character, Cut, Shot

logger=logging.getLogger(__name__)

class StudioRoute(APIRoute):
    def get_route_handler(self):
        handler=super().get_route_handler()
        async def route(request):
            try:
                return await handler(request)
            except KeyError as exc:
                # Our own errors name what is missing. Any other key would mean nothing to the reader.
                said=str(exc.args[0]) if exc.args else ""
                raise HTTPException(404,said[:280] if said.startswith("Unknown ") else "Unknown project, revision, or job") from exc
            except ValueError as exc:
                raise HTTPException(409,str(exc)[:280]) from exc
            except httpx.HTTPError as exc:
                logger.warning("%s: %s",request.url.path,type(exc).__name__)
                raise HTTPException(503,"A local service is not answering. Check that the engine and Ollama are running.") from exc
            except RuntimeError as exc:
                # Engines report a missing install or model this way.
                logger.warning("%s: %s",request.url.path,exc)
                raise HTTPException(503,str(exc)[:280] or "The engine is not available") from exc
        return route


def receive(file:UploadFile,dest:Path,limit:int):
    """Write an upload to disk piece by piece and stop at the limit."""
    with dest.open("wb") as stream:
        while data:=file.file.read(1048576):
            if stream.tell()+len(data)>limit:
                raise HTTPException(413,f"The file is larger than {limit/1024**2:.0f} MB")
            stream.write(data)
    return dest


router=APIRouter(route_class=StudioRoute)


@router.get("/status")
def status():
    return studio_providers.local_info()


@router.get("/models")
def models():
    file=store.ROOT/"inventory/inventory.json"
    if not file.exists():
        return []
    return [{**i,"present":Path(i["path"]).is_file()} for i in
            json.loads(file.read_text(encoding="utf-8-sig"))["items"] if i["kind"] in {"model","manifest"}]


@router.get("/legacy")
def legacy():
    return studio_legacy.list_projects(store.LEGACY)


@router.post("/legacy")
def migrate(id:str):
    data=studio_legacy.load_project(store.LEGACY,id)
    return store.save(Cut(title=data["title"],aspect="9:16" if data["aspect_ratio"]=="9:16" else "16:9",
        shots=[Shot(line=(s["description"] or s["title"])[:4000],chapter=s["title"][:200],
                    duration=s["duration"] or 4,prompt=s["image_prompt"][:4000],approved=s["locked"] or s["approved"])
               for s in data["shots"]]))


@router.get("/projects")
def projects():
    return store.projects()


@router.post("/projects")
def create(cut:Cut):
    return store.save(cut)


@router.get("/projects/{pid}")
def get_cut(pid:str,revision:int|None=None):
    data=store.read(pid,revision)
    data["cut"]=Cut.model_validate(data["cut"]).model_dump()
    return data


def own_film(pid):
    """Standalone pictures live in a hidden project. Tools know its id from their results, but work put there would never be seen."""
    from video_forge.studio_tools import hidden
    if pid==hidden():
        raise ValueError("This id belongs to the standalone pictures, not to a film. Attach the picture to a film first.")


@router.put("/projects/{pid}")
def update(pid:str,revision:int,cut:Cut):
    own_film(pid)
    return store.save(cut,pid,revision)


@router.get("/projects/{pid}/revisions")
def revisions(pid:str):
    return store.revisions(pid)


class Edits(BaseModel):
    """Field-level edits. They merge into the newest cut, so they are safe while a job is running."""
    model_config=ConfigDict(extra="forbid")
    cut: dict=Field(default_factory=dict)
    shots: dict[str,dict]=Field(default_factory=dict,max_length=1000)
    people: dict[str,dict]=Field(default_factory=dict,max_length=12)


CUT_LOCKED={"shots"}
SHOT_LOCKED={"id"}


@router.post("/projects/{pid}/edits")
def edits(pid:str,body:Edits):
    own_film(pid)
    if set(body.cut)&CUT_LOCKED or set(body.cut)-set(Cut.model_fields):
        raise ValueError("Unknown project field")
    if any(set(patch)-(set(Character.model_fields)-{"id"}) for patch in body.people.values()):
        raise ValueError("Unknown character field")
    def apply(cut):
        before={"cast":{c.id:c.model_dump() for c in cut.cast},"elements":{e.id:e.model_dump() for e in cut.elements}}
        for key,value in body.cut.items():
            if key in before and isinstance(value,list):
                # A page that has not seen a finished design yet must not erase it. One design is removed through people.
                value=[{**c,**{f:c.get(f) or old[f] for f in ("sheet","views") if f in old}} if isinstance(c,dict) and
                       (old:=before[key].get(str(c.get("id")))) else c for c in value]
            setattr(cut,key,Cut.model_validate({**cut.model_dump(),key:value}).__dict__[key])
        cut.cast=[Character.model_validate(c.model_dump()|body.people.get(c.id,{})) for c in cut.cast]
        known={s.id:i for i,s in enumerate(cut.shots)}
        for sid,patch in body.shots.items():
            if sid not in known:
                raise KeyError("Unknown shot")
            if set(patch)&SHOT_LOCKED or set(patch)-set(Shot.model_fields):
                raise ValueError("Unknown shot field")
            before=cut.shots[known[sid]]
            values=before.model_dump()|patch
            if "line" in patch and patch["line"]!=before.line and "audio" not in patch:
                values["audio"]=""
            cut.shots[known[sid]]=Shot.model_validate(values)
    return store.mutate(pid,apply)


class EditInstruction(BaseModel):
    shot_id:str
    revision:int
    instruction:str=Field(min_length=1,max_length=2000)


@router.post("/projects/{pid}/suggest")
def suggest(pid:str,edit:EditInstruction):
    from video_forge.studio_assist import propose
    project=store.read(pid)
    if project["revision"]!=edit.revision:
        raise ValueError("Reload current cut first")
    cut=Cut.model_validate(project["cut"])
    shot=next((s for s in cut.shots if s.id==edit.shot_id),None)
    if not shot:
        raise KeyError("Unknown shot")
    with store.session() as db:
        if db.execute(text("SELECT 1 FROM studio_queue WHERE status='running'")).first():
            raise ValueError("Wait for GPU jobs to finish before asking for suggestions.")
    return propose(cut,shot,edit.instruction)


@router.get("/projects/{pid}/qc")
def check(pid:str):
    return qc(pid,Cut.model_validate(store.read(pid)["cut"]))


@router.get("/projects/{pid}/media/{asset}")
def asset_file(pid:str,asset:str):
    return FileResponse(store.media(pid,asset))


@router.get("/projects/{pid}/receipts/{asset}")
def receipt(pid:str,asset:str):
    return json.loads(store.media(pid,asset).with_suffix(".json").read_text(encoding="utf8"))


@router.post("/projects/{pid}/assets")
def upload(pid:str,kind:Literal["visual","audio"],file:UploadFile):
    store.read(pid)
    with TemporaryDirectory() as tmp:
        ext=Path(file.filename or "").suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{2,5}",ext):
            raise ValueError("Invalid media extension")
        dest=Path(tmp)/("upload"+ext)
        key=import_asset(pid,receive(file,dest,1024**3),kind)
        return {"key":key,**receipt(pid,key)}


@router.get("/projects/{pid}/jobs")
def jobs(pid:str):
    with store.session() as db:
        return [dict(row) for row in db.execute(text(
            "SELECT * FROM studio_queue WHERE project=:p ORDER BY rowid DESC LIMIT 50"),dict(p=pid)).mappings()]


@router.post("/projects/{pid}/jobs")
def enqueue(pid:str,request:studio_jobs.Request):
    own_film(pid)
    return studio_jobs.enqueue(pid,request)


class Grant(BaseModel):
    model_config=ConfigDict(extra="forbid")
    target: str
    revision: int
    prompt: str
    model: str=Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
    max_credits: float=Field(strict=True,ge=0,allow_inf_nan=False)
    action: Literal["images","video"]
    approved: StrictBool


@router.post("/projects/{pid}/higgsfield")
def cloud(pid:str,grant:Grant):
    return studio_jobs.enqueue(pid,studio_jobs.Request(target=grant.target,revision=grant.revision,
        action=grant.action),cloud=grant.model_dump())


@router.get("/jobs/{job}")
def get_job(job:str):
    return studio_jobs.view(studio_jobs.get(job))


@router.post("/jobs/{job}/{operation}")
def control(job:str,operation:Literal["pause","cancel","resume","retry"]):
    return studio_jobs.control(job,operation)


@router.get("/projects/{pid}/exports/{key}/{name}")
def export(pid:str,key:str,name:str):
    if not all(re.fullmatch(r"[a-f0-9]{32}",x) for x in (pid,key)) or \
            not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,60}\.(?:mp4|json|srt|vtt|wav|txt|png|jpg|otio)",name):
        raise HTTPException(404)
    path=store.ROOT/"outputs"/pid/key/name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)

