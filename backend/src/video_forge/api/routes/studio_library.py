"""Library of characters, places and objects, studio settings, and standalone image tools."""
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from video_forge import studio_library as library, studio_settings as settings, studio_store as store, studio_tools as tools
from video_forge.api.routes.studio import StudioRoute, receive
from video_forge.studio_store import Cut

router=APIRouter(route_class=StudioRoute)


class Structured(BaseModel):
    """Fields a card may set or change. None means: leave as it is."""
    model_config=ConfigDict(extra="forbid")
    kind: Literal["character","place","prop","map","object"]|None=None
    look: str|None=Field(default=None,max_length=600)
    rig: Literal["","scout","friend"]|None=None
    sheet: str|None=None
    hair: str|None=Field(default=None,max_length=160)
    face: str|None=Field(default=None,max_length=160)
    clothing: str|None=Field(default=None,max_length=240)
    body: str|None=Field(default=None,max_length=160)
    palette: list[str]|None=Field(default=None,max_length=8)
    views: list[store.View]|None=Field(default=None,max_length=16)


class Card(Structured):
    name: str=Field(min_length=1,max_length=60)


class Patch(Structured):
    name: str|None=Field(default=None,max_length=60)


class CardOut(library.Card):
    created: str=""
    updated: str=""
    deleted: str=""


class Joined(BaseModel):
    """The changed project. Cards that were left out come with a reason."""
    id: str
    revision: int
    cut: dict
    added: list[dict[str,str]]
    skipped: list[dict[str,str]]


class Keys(BaseModel):
    model_config=ConfigDict(extra="forbid")
    ids: list[str]=Field(default_factory=list,max_length=60)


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
    auto_resume: bool|None=None
    research_contact: str|None=Field(default=None,max_length=200)
    clear: bool=Field(default=False,description="Set this to remove the keys that are sent as an empty text")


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
    duration: float=Field(default=4,ge=2,le=10)


@router.get("/settings")
def read_settings():
    return settings.public()


@router.put("/settings")
def write_settings(body:SettingsIn):
    return settings.save({k:v for k,v in body.model_dump(exclude={"clear"}).items() if v is not None},body.clear)


@router.get("/characters",response_model=list[CardOut],summary="List the library, optionally one kind or the deleted cards")
def characters(kind:Literal["","character","place","prop","map","object"]="",deleted:bool=False):
    return library.listed(kind,deleted)


@router.post("/characters",response_model=CardOut,summary="Add a card to the library")
def add_character(card:Card):
    return library.create(**card.model_dump(exclude_none=True))


@router.put("/characters/{cid}",response_model=CardOut,summary="Change some fields of a library card")
def edit_character(cid:str,body:Patch):
    return library.update(cid,**body.model_dump(exclude_none=True))


@router.delete("/characters/{cid}",summary="Remove a card. It can be restored")
def remove_character(cid:str):
    return library.delete(cid)


@router.post("/characters/{cid}/restore",response_model=CardOut,summary="Bring a deleted card back")
def restore_character(cid:str):
    return library.restore(cid)


@router.post("/characters/sheet",summary="Upload a picture for a card or one of its views")
def upload_sheet(file:UploadFile):
    # One byte more than allowed is enough to know it is too large.
    data=file.file.read(library.MAX_BYTES+1)
    if len(data)>library.MAX_BYTES:
        raise HTTPException(413,f"The picture is larger than {library.MAX_BYTES//1024**2} MB")
    return {"key":library.save_picture(data)}


@router.get("/library/media/{key}",summary="A library picture")
def library_media(key:str):
    return FileResponse(library.media_path(key))


@router.post("/projects/{pid}/library",response_model=Joined,summary="Copy library cards into a film")
def add_from_library(pid:str,body:Keys):
    return library.add_to_film(pid,body.ids)


@router.post("/projects/{pid}/characters/{cid}/library",response_model=CardOut,summary="Save a film character to the library")
def save_to_library(pid:str,cid:str):
    return keep(pid,cid,"cast")


@router.post("/projects/{pid}/elements/{cid}/library",response_model=CardOut,summary="Save a place or object of a film to the library")
def save_element(pid:str,cid:str):
    return keep(pid,cid,"elements")


def keep(pid,cid,group):
    item=next((c for c in getattr(Cut.model_validate(store.read(pid)["cut"]),group) if c.id==cid),None)
    if not item:
        raise KeyError("Unknown character or object")
    return library.save_from_film(pid,item)


@router.post("/tools/image",summary="Queue one picture. Returns the job")
def generate_image(body:PictureIn):
    return tools.generate(body.prompt,body.style,body.character_ids)


@router.post("/tools/animate",summary="Queue one clip from a still. Returns the job")
def animate_image(body:AnimateIn):
    return tools.animate(body.project,body.image,body.prompt,body.duration)


@router.post("/tools/upload")
def upload_still(file:UploadFile):
    ext=Path(file.filename or "").suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{2,5}",ext):
        raise ValueError("Invalid media extension")
    pid=tools.project()
    with TemporaryDirectory() as tmp:
        dest=Path(tmp)/("upload"+ext)
        receive(file,dest,512*1024**2)
        from video_forge.studio_render import import_asset
        key=import_asset(pid,dest,"visual")
        return {"project":pid,"key":key,"url":f"/api/studio/projects/{pid}/media/{key}"}
