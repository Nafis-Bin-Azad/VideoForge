"""Standalone pictures and clips that do not need a film. Everything runs through the one queue."""
import json
import random
import threading
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from video_forge import studio_library as library, studio_models, studio_providers as providers
from video_forge import studio_store as store
from video_forge.studio_store import Character, Cut

TITLE = "Studio tools"
SIZES = {"draft": "1024x576", "standard": "1344x768", "large": "1920x1088"}
Aspect = Literal["16:9", "9:16", "1:1", "4:3"]
lock = threading.Lock()


class AssetRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str = Field(pattern=r"^[a-f0-9]{32}$")
    asset: str = Field(max_length=60)

    def path(self):
        return store.media(self.project, self.asset)


class ImageSpec(BaseModel):
    """One picture. With edit the first reference is the picture to change."""
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=8000)
    model: str = "auto"
    negative: str = Field("", max_length=1000)
    style: str = Field("", max_length=2000)
    aspect: Aspect = "16:9"
    size: Literal["draft", "standard", "large"] = "standard"
    seed: int | None = Field(None, ge=0, le=4294967295)
    steps: int | None = Field(None, ge=1, le=60)
    references: list[AssetRef] = Field(default_factory=list, max_length=10)
    character_ids: list[str] = Field(default_factory=list, max_length=10)
    edit: bool = False
    name: str = Field("", max_length=120)

    @model_validator(mode="after")
    def check_spec(self):
        studio_models.known("image", self.model)
        if not self.prompt.strip():
            raise ValueError("Describe the picture first")
        if self.edit and not self.references:
            raise ValueError("Choose the picture to change first")
        return self


class ClipSpec(BaseModel):
    """One short clip, from a start picture, between two pictures or from text alone."""
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field("", max_length=8000)
    model: str = "auto"
    start: AssetRef | None = None
    end: AssetRef | None = None
    seconds: float = Field(4, ge=2, le=10)
    seed: int | None = Field(None, ge=0, le=4294967295)
    aspect: Aspect = "16:9"

    @model_validator(mode="after")
    def check_spec(self):
        studio_models.known("video", self.model)
        if not self.prompt.strip() and not self.start:
            raise ValueError("Describe the clip or choose a start picture")
        return self


def hidden():
    """Id of the tools project, or an empty text before its first use."""
    with store.session() as db:
        if not db.execute(text("SELECT 1 FROM sqlite_master WHERE name='studio_meta'")).first():
            return ""
        return db.execute(text("SELECT value FROM studio_meta WHERE key='tools_project'")).scalar() or ""


def adopt():
    """The project that older versions found by its title. A film of the same name has shots or its own settings."""
    with store.session() as db:
        rows = db.execute(text(
            "SELECT h.project,h.content FROM studio_history h JOIN projects p ON p.id=h.project WHERE p.title=:t AND h.revision="
            "(SELECT MAX(revision) FROM studio_history WHERE project=h.project) ORDER BY h.rowid"), dict(t=TITLE)).all()
    for pid, content in rows:
        cut = json.loads(content)
        if not cut.get("shots") and not cut.get("cast") and cut.get("mode") == "manual" and cut.get("cast_plan") == "none" \
                and not cut.get("sources") and not cut.get("instructions"):
            return pid
    return ""


def project():
    """The hidden project that holds the files. Its id is stored, so a film may have any title."""
    store.setup()
    if pid := hidden():
        return pid
    with lock:
        if pid := hidden():
            return pid
        pid = adopt() or store.save(Cut(title=TITLE, mode="manual", cast=[], cast_plan="none"))["id"]
        with store.session(True) as db:
            db.execute(text("CREATE TABLE IF NOT EXISTS studio_meta(key TEXT PRIMARY KEY,value TEXT)"))
            db.execute(text("INSERT OR IGNORE INTO studio_meta(key,value) VALUES('tools_project',:v)"), dict(v=pid))
        return hidden()


def characters(ids):
    """Library cards as reference pictures and words. The card's own file is used, nothing is copied."""
    known = {row["id"]: row for row in library.listed()} if ids else {}
    out = []
    for cid in dict.fromkeys(ids):
        row = known.get(cid)
        if not row:
            raise KeyError("Unknown library character")
        look = row.get("look", "")
        try:
            look = Character.model_validate({k: row[k] for k in ("name", "look", "hair", "face", "clothing", "body", "palette") if row.get(k)}).describe()
        except ValueError:
            pass
        kind = row.get("kind") or "character"
        out.append(providers.Ref(str(library.media_path(row["sheet"])) if row.get("sheet") else "", row["name"], look, kind))
    return out


def picture_task(spec):
    if any(not r.asset.endswith(providers.IMAGES) for r in spec.references):
        raise ValueError("References have to be pictures")
    cards = characters(spec.character_ids)
    given = [providers.Ref(str(r.path())) for r in spec.references]
    drawn = [c for c in cards if c.path]
    refs = [given[0], *drawn, *given[1:]] if spec.edit else [*drawn, *given]
    words = [f"{c.name}: {c.look.strip().rstrip('.')}." for c in cards if not c.path and c.look.strip()]
    cut = Cut(title=TITLE, style=spec.style, aspect="16:9", image_model="auto")
    task = providers.still_task(cut, " ".join([spec.prompt.strip(), *words]), model="" if spec.model == "auto" else spec.model, refs=refs,
                                size=SIZES[spec.size], seed=spec.seed or 0, edit=spec.edit, aspect=spec.aspect, negative=spec.negative)
    if spec.steps:
        task["num_inference_steps"] = spec.steps
    if spec.references and spec.edit:
        task["_parent"] = spec.references[0].asset.split(".")[0]
    return task | dict(_name=spec.name)


def clip_task(spec):
    for frame in (spec.start, spec.end):
        if frame and not frame.asset.endswith(providers.IMAGES):
            raise ValueError("The start and the end of a clip have to be pictures")
    model, reason = providers.pick_video("" if spec.model == "auto" else spec.model, end=bool(spec.end))
    task = providers.clip(model, spec.prompt.strip() or "Subtle natural motion, keep the same characters and drawing style.",
                          seconds=spec.seconds, seed=spec.seed or 0, aspect=spec.aspect,
                          start=str(spec.start.path()) if spec.start else "", end=str(spec.end.path()) if spec.end else "")
    return task | dict(_reason=reason, _parent=spec.start.asset.split(".")[0] if spec.start else "")


def task_for(action, item):
    return clip_task(ClipSpec.model_validate(item)) if action == "clip" else picture_task(ImageSpec.model_validate(item))


def queue(action, specs):
    """Check everything now, so a wrong model or a missing file is reported at once and not an hour later."""
    from video_forge import studio_jobs
    items = []
    for spec in specs:
        # The seed is fixed here. A resumed or repeated job then makes the same thing.
        item = spec.model_copy(update=dict(seed=random.randrange(2**32) if spec.seed is None else spec.seed)).model_dump()
        task_for(action, item)
        items.append(item)
    return studio_jobs.submit(action, dict(items=items))


def generate(prompt, style="", character_ids=None):
    """The simple picture tool. Without a style it draws in the studio's own one."""
    if not (prompt or "").strip():
        raise ValueError("Describe the picture first")
    return queue("picture", [ImageSpec(prompt=prompt.strip()[:4000], style=(style or "").strip() or Cut.model_fields["style"].default,
                                       character_ids=character_ids or [])])


def animate(pid, image, prompt="", duration=4):
    return queue("clip", [ClipSpec(prompt=prompt or "", start=AssetRef(project=pid, asset=image), seconds=max(2, min(10, float(duration) or 4)))])
