"""Download a finished production package and import one as a new project."""
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse

from video_forge import studio_package, studio_store as store
from video_forge.api.routes.studio import StudioRoute

router=APIRouter(route_class=StudioRoute)


def check(*ids):
    if not all(re.fullmatch(r"[a-f0-9]{32}",x) for x in ids):
        raise HTTPException(404)


@router.get("/projects/{pid}/exports/{key}/package")
def package(pid:str,key:str):
    check(pid,key)
    path,name=studio_package.package(pid,key)
    return FileResponse(path,media_type="application/zip",filename=name)


@router.get("/projects/{pid}/exports/{key}/files/{name}")
def file(pid:str,key:str,name:Literal["timeline.otio","captions.srt","captions.vtt","chapters.txt","description.txt",
                                      "README.txt","script.txt","sources.txt"]):
    check(pid,key)
    path=store.ROOT/"outputs"/pid/key/name
    if not path.is_file():
        raise HTTPException(404)
    kind={"otio":"application/json","vtt":"text/vtt"}.get(name.rpartition(".")[2],"text/plain")
    return FileResponse(path,media_type=kind,filename=name)


@router.post("/import")
def bring_in(file:UploadFile):
    return studio_package.bring_in(file.file)
