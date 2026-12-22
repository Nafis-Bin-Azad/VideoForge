"""Models, benchmark, standalone generation, the asset library and the queue of every film."""
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from video_forge import studio_catalog as catalog, studio_jobs as jobs, studio_tools as tools
from video_forge.api.routes.studio import StudioRoute

router=APIRouter(route_class=StudioRoute)
ID=r"^[a-f0-9]{32}$"


class Gpu(BaseModel):
    name: str=""
    used: int=Field(0,description="MiB in use by the whole computer")
    total: int=0
    temperature: int|None=None


class License(BaseModel):
    name: str
    commercial: str
    url: str


class Measured(BaseModel):
    """Times of real runs on this computer."""
    runs: int
    median_seconds: float
    best_seconds: float
    first_seconds: float|None=Field(description="Includes loading the model")
    peak_gpu_mib: int|None
    peak_ram_mib: int|None
    at: str


class ModelRow(BaseModel):
    id: str
    name: str
    version: str
    kind: str
    engine: str
    quantization: str
    variants: list[str]
    license: License
    gate: bool
    accepted: bool
    installed: bool
    ready: bool
    reason: str
    missing_bytes: int
    total_bytes: int
    vram_gib: float
    fits: bool
    capabilities: list[str]
    sizes: list[str]
    steps: int
    max_refs: int
    max_seconds: float
    negative: bool
    best_for: str
    location: Literal["local","cloud"]
    measured: Measured|None


class Catalog(BaseModel):
    gpu: Gpu
    free_disk_gib: float
    presets: dict[str,dict]
    models: list[ModelRow]


class JobAsset(BaseModel):
    index: int
    project: str
    asset: str
    key: str
    url: str


class Job(BaseModel):
    id: str
    project: str
    project_title: str=""
    revision: int|None
    action: str
    target: str|None
    status: str
    progress: int
    message: str
    result: str
    created: str
    updated: str
    payload: str
    assets: list[JobAsset]=Field(default_factory=list)


class Ram(BaseModel):
    used: int
    total: int


class Hardware(BaseModel):
    gpu: Gpu
    ram: Ram
    disk_free_gib: float
    job: Job|None


class Generation(BaseModel):
    id: str
    project: str
    asset: str
    url: str
    kind: Literal["picture","clip","voice","music","sound","other"]
    model: str
    prompt: str
    seed: int|None
    seconds: float|None
    width: int|None
    height: int|None
    created: str
    favorite: bool
    reason: str
    parent: str
    name: str=""


class Generations(BaseModel):
    total: int
    items: list[Generation]


class Body(BaseModel):
    model_config=ConfigDict(extra="forbid")


class Accept(Body):
    accept: bool


class Bench(Body):
    models: list[str]=Field(min_length=1,max_length=20)
    repeats: int=Field(1,ge=1,le=3)


class Pictures(Body):
    items: list[tools.ImageSpec]=Field(min_length=1,max_length=200)


class Clips(Body):
    items: list[tools.ClipSpec]=Field(min_length=1,max_length=20)


class Favorite(Body):
    favorite: bool


class Attach(Body):
    project: str=Field(pattern=ID)
    asset: str=Field(max_length=60)
    shot: str=Field("",pattern=r"^([a-f0-9]{32})?$")


@router.get("/catalog",response_model=Catalog,summary="Every generation model with its state, licence and measured times")
def models():
    return catalog.catalog()


@router.post("/catalog/{model}/license",response_model=ModelRow,summary="Accept or withdraw a model licence")
def license(model:str,body:Accept):
    return catalog.accept(model,body.accept)


@router.post("/catalog/{model}/install",response_model=Job,summary="Queue the download of the missing files of a model")
def install(model:str):
    return catalog.install(model)


@router.post("/benchmark",response_model=Job,summary="Queue timed runs with fixed prompts and seeds")
def benchmark(body:Bench):
    return catalog.benchmark(body.models,body.repeats)


@router.get("/hardware",response_model=Hardware,summary="Graphics card, memory, disk and the running job")
def hardware():
    return catalog.hardware()


@router.post("/generate/pictures",response_model=Job,summary="Queue pictures that belong to no film")
def pictures(body:Pictures):
    return tools.queue("picture",body.items)


@router.post("/generate/clips",response_model=Job,summary="Queue clips that belong to no film")
def clips(body:Clips):
    return tools.queue("clip",body.items)


@router.get("/generations",response_model=Generations,summary="Everything that was made or imported, newest first")
def generations(kind:Literal["","picture","clip","voice","music","sound","other"]="",model:str="",project:str="",search:str=Query("",max_length=200),
                favorite:bool|None=None,offset:int=Query(0,ge=0),limit:int=Query(60,ge=1,le=500)):
    return catalog.generations(kind,model,project,search,favorite,offset,limit)


@router.patch("/generations/{generation}",response_model=Generation,summary="Mark a favourite")
def favorite(generation:str,body:Favorite):
    return catalog.mark(generation,favorite=body.favorite)


@router.delete("/generations/{generation}",summary="Hide an entry from the lists. The file stays")
def hide(generation:str):
    catalog.mark(generation,hidden=True)
    return {"ok":True}


@router.post("/projects/{pid}/attach",summary="Copy an asset into a film, with a shot as its picture or sound")
def attach(pid:str,body:Attach):
    return catalog.attach(pid,body.project,body.asset,body.shot)


class SoundRow(BaseModel):
    name: str
    label: str
    seconds: float


class Place(Body):
    name: str=Field(max_length=60)
    shot: str=Field("",pattern=r"^([a-f0-9]{32})?$")
    at: float=Field(0,ge=0,le=1200,description="Seconds after the start of the shot")
    gain: float=Field(.5,ge=0,le=3)


@router.get("/sounds",response_model=list[SoundRow],summary="Built-in sound effects")
def sounds():
    from video_forge.studio_audio import sounds as effects
    return effects()


@router.post("/projects/{pid}/sounds",summary="Add a built-in effect to a film, with a shot at a moment in it")
def add_sound(pid:str,body:Place):
    return catalog.add_sound(pid,body.name,body.shot,body.at,body.gain)


@router.get("/jobs",response_model=list[Job],summary="Jobs of every film, newest first")
def listed(status:str=Query("",max_length=120,description="One or more statuses with commas, or active"),limit:int=Query(100,ge=1,le=500)):
    return jobs.listed(status,limit)
