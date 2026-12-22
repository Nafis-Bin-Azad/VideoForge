"""Character library, studio settings, and standalone image tools."""
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from video_forge import studio_library as library, studio_settings as settings, studio_store as store, studio_tools as tools
from video_forge.api.routes.studio import StudioRoute
from video_forge.studio_store import Cut

router=APIRouter(route_class=StudioRoute)


class Card(BaseModel):
    model_config=ConfigDict(extra="forbid")
    name: str=Field(min_length=1,max_length=60)
    look: str=Field(default="",max_length=600)
    rig: Literal["","scout","friend"]=""
    sheet: str=""


class Patch(BaseModel):
    model_config=ConfigDict(extra="forbid")
    name: str|None=Field(default=None,max_length=60)
    look: str|None=Field(default=None,max_length=600)
    rig: Literal["","scout","friend"]|None=None
    sheet: str|None=None


class Keys(BaseModel):
    model_config=ConfigDict(extra="forbid")
    ids: list[str]=Field(default_factory=list,max_length=12)


class SettingsIn(BaseModel):
    model_config=ConfigDict(extra="forbid")
    ollama_model: str|None=None
    vision_model: str|None=None
    openrouter_key: str|None=None
    gemini_key: str|None=None
    groq_key: str|None=None
    openrouter_model: str|None=None
    gemini_model: str|None=None
    groq_model: str|None=None


class PictureIn(BaseModel):
    model_config=ConfigDict(extra="forbid")
    prompt: str=Field(min_length=1,max_length=4000)
    style: str=Field(default="",max_length=2000)
    character_ids: list[str]=Field(default_factory=list,max_length=4)


class AnimateIn(BaseModel):
    model_config=ConfigDict(extra="forbid")
    project: str=Field(pattern=r"^[a-f0-9]{32}$")
    image: str
    prompt: str=Field(default="",max_length=4000)
    duration: float=Field(default=4,ge=2,le=9)


@router.get("/settings")
def read_settings():
    return settings.public()


@router.put("/settings")
def write_settings(body:SettingsIn):
    return settings.save({k:v for k,v in body.model_dump().items() if v is not None})


@router.get("/characters")
def characters():
    return library.listed()


@router.post("/characters")
def add_character(card:Card):
    return library.create(card.name,card.look,card.rig,card.sheet)


@router.put("/characters/{cid}")
def edit_character(cid:str,body:Patch):
    return library.update(cid,**{k:v for k,v in body.model_dump().items() if v is not None})


@router.delete("/characters/{cid}")
def remove_character(cid:str):
    return library.delete(cid)


@router.post("/characters/sheet")
def upload_sheet(file:UploadFile):
    ext=Path(file.filename or "").suffix.lower()
    if ext not in (".jpg",".jpeg",".png",".webp"):
        raise ValueError("Library sheets must be pictures")
    with TemporaryDirectory() as tmp:
        dest=Path(tmp)/("sheet"+ext)
        dest.write_bytes(file.file.read())
        return {"key":library.save_sheet(dest)}


@router.get("/library/media/{key}")
def library_media(key:str):
    return FileResponse(library.media_path(key))


@router.post("/projects/{pid}/library")
def add_from_library(pid:str,body:Keys):
    store.read(pid)
    people=library.copy_into(pid,body.ids)
    def apply(cut):
        names={c.name.lower() for c in cut.cast}
        for person in people:
            if person.name.lower() in names or len(cut.cast)>=12:
                continue
            cut.cast.append(person)
            names.add(person.name.lower())
        cut.cast_plan="manual"
    return store.mutate(pid,apply)


@router.post("/projects/{pid}/characters/{cid}/library")
def save_to_library(pid:str,cid:str):
    cut=Cut.model_validate(store.read(pid)["cut"])
    person=next((c for c in cut.cast if c.id==cid),None)
    if not person:
        raise KeyError("Unknown character")
    return library.save_from_film(pid,person)


@router.post("/tools/image")
def generate_image(body:PictureIn):
    return tools.generate(body.prompt,body.style,body.character_ids)


@router.post("/tools/animate")
def animate_image(body:AnimateIn):
    return tools.animate(store.media(body.project,body.image),body.prompt,body.duration)


@router.post("/tools/upload")
def upload_still(file:UploadFile):
    ext=Path(file.filename or "").suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{2,5}",ext):
        raise ValueError("Invalid media extension")
    pid=tools.project()
    with TemporaryDirectory() as tmp:
        dest=Path(tmp)/("upload"+ext)
        dest.write_bytes(file.file.read())
        from video_forge.studio_render import import_asset
        key=import_asset(pid,dest,"visual")
        return {"project":pid,"key":key,"url":f"/api/studio/projects/{pid}/media/{key}"}
