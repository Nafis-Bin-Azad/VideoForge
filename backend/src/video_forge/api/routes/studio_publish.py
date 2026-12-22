"""Page text for YouTube, thumbnail words and the bibles of a film."""
from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from video_forge import studio_publish as publish, studio_store as store
from video_forge.api.routes.studio import StudioRoute
from video_forge.studio_store import Cut

router=APIRouter(route_class=StudioRoute)


class Bible(BaseModel):
    characters: list[dict]
    elements: list[dict]
    style: dict
    text: str


class Words(BaseModel):
    model_config=ConfigDict(extra="forbid")
    text: str=Field(max_length=60)


class Project(BaseModel):
    id: str
    revision: int
    cut: dict


def load(pid):
    return Cut.model_validate(store.read(pid)["cut"])


@router.get("/projects/{pid}/bible",response_model=Bible,summary="Character bible and visual style bible")
def bible(pid:str):
    return publish.bible(load(pid))


@router.get("/projects/{pid}/publish.txt",response_class=PlainTextResponse,summary="Title, description and tags, ready to paste")
def page(pid:str):
    return publish.page_text(pid,load(pid))


@router.post("/projects/{pid}/thumbnails/{index}",response_model=Project,summary="Set new words on a thumbnail. An empty text removes them")
def words(pid:str,index:int,body:Words):
    return publish.reletter(pid,index,body.text)
