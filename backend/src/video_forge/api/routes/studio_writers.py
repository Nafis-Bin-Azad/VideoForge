"""Presets, script splitting, assistants and the file handoff for assistants without local access."""
import json

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from video_forge import studio_script, studio_store as store, studio_writers
from video_forge.api.routes.studio import StudioRoute
from video_forge.config import BACKEND_DIR
from video_forge.studio_store import Character, Cut, Shot

router=APIRouter(route_class=StudioRoute)
PRESETS=BACKEND_DIR/"presets"


@router.get("/assistants")
def assistants():
    return studio_writers.assistants()


@router.get("/presets")
def presets():
    """Partial cuts for a new project. The first one is the default."""
    out=[]
    for file in sorted(PRESETS.glob("*.json")):
        preset=json.loads(file.read_text(encoding="utf8"))
        Cut.model_validate({"title":preset["name"],**preset["cut"]})
        out.append(preset)
    return out


class Prose(BaseModel):
    text: str=Field(max_length=200000)


@router.post("/split")
def split(body:Prose):
    return {"lines":studio_script.split_script(body.text)}


SHAPE={"sources":"The complete source register as plain text. Keep every existing entry.",
       "evidence":[{"title":"Paper or page title","doi":"10.xxxx/xxxxx, or leave out","url":"Direct link","evidence":"What it says"}],
       "cast":[{"name":"Short name","look":"Hair, clothes, one signature colour"}],
       "shots":[{"id":"Keep the id of an existing shot. Leave it out for a new one.","line":"Spoken narration for one drawing",
                 "prompt":"What the drawing shows: who, action, place, camera distance. No writing in the picture.",
                 "chapter":"Chapter title"}]}


@router.get("/projects/{pid}/handoff")
def handoff(pid:str):
    data=store.read(pid)
    cut=Cut.model_validate(data["cut"])
    words=studio_script.words_per_shot(cut)
    return {"format":"videoforge-handoff-1","project":pid,"revision":data["revision"],
        "instructions":[
            "Complete this file and return only a JSON object with the keys shown in fill_in.",
            f"Write {cut.target_shots} shots of about {words:.0f} spoken words each, {cut.target_seconds} seconds in total.",
            "Open with a hook, build cause and effect chapter by chapter, and pay off the opening at the end with one short invitation.",
            "Every fact, number and name must come from a source you list. Mark open questions as open.",
            "Name cast members in the prompt whenever they appear. Do not write text into pictures.",
            "Shots marked locked are approved. Leave them out or return them unchanged.",
            "If current already has shots, return the ids of the shots you keep or change. To add a shot, first return the shot before it "
            "with its id and line, then the new one without an id."],
        "brief":cut.model_dump(include={"title","audience","instructions","target_seconds","target_shots","aspect","style","bible"}),
        "fill_in":SHAPE,
        "current":{"sources":cut.sources,"evidence":cut.evidence,
            "cast":[c.model_dump(include={"name","look"}) for c in cut.cast],
            "shots":[dict(id=s.id,line=s.line,prompt=s.prompt,chapter=s.chapter,locked=s.approved) for s in cut.shots]}}


class ReturnedShot(BaseModel):
    model_config=ConfigDict(extra="ignore")
    id: str=""
    line: str=Field(default="",max_length=4000)
    prompt: str=Field(default="",max_length=4000)
    chapter: str=Field(default="",max_length=200)


class ReturnedPerson(BaseModel):
    model_config=ConfigDict(extra="ignore")
    name: str=Field(min_length=1,max_length=60)
    look: str=Field(default="",max_length=600)


class Returned(BaseModel):
    """Untrusted text from another assistant. Only these fields are read."""
    model_config=ConfigDict(extra="ignore")
    sources: str=Field(default="",max_length=100000)
    evidence: list[dict]=Field(default_factory=list,max_length=50)
    shots: list[ReturnedShot]=Field(default_factory=list,max_length=1000)
    cast: list[ReturnedPerson]=Field(default_factory=list,max_length=12)

    @model_validator(mode="before")
    @classmethod
    def unwrap(cls,data):
        """Assistants often return the whole file with their work inside fill_in or current."""
        if not isinstance(data,dict) or set(SHAPE)&set(data):
            return data
        filled=data.get("fill_in")
        filled={k:v for k,v in filled.items() if k in SHAPE and v!=SHAPE[k]} if isinstance(filled,dict) else {}
        return filled or data.get("current") or data


def merge(cut,data):
    """Fill a cut from a handoff. Approved shots and finished media are never replaced."""
    if data.sources.strip():
        old=cut.sources.strip()
        cut.sources=data.sources if not old or old in data.sources else old+"\n\n"+data.sources
        if len(cut.sources)>100000:
            raise ValueError("The combined sources are too long. Shorten the returned register.")
    seen={e.get("doi") or e.get("title") for e in cut.evidence}
    for row in data.evidence:
        row={str(k)[:40]:str(v)[:4000] for k,v in row.items() if v not in (None,"")}
        key=row.get("doi") or row.get("title")
        if key and key not in seen and len(cut.evidence)<50:
            seen.add(key)
            cut.evidence.append(row)
    known={c.name.lower():c for c in cut.cast}
    for person in data.cast:
        found=known.get(person.name.lower())
        if found is None and len(cut.cast)<12:
            known[person.name.lower()]=person=Character(name=person.name,look=person.look)
            cut.cast.append(person)
        elif found and not found.look:
            found.look=person.look
    rows=[r for r in data.shots if r.line.strip()]
    if not rows:
        return
    existing={s.id:s for s in cut.shots}
    ids=[r.id for r in rows if r.id]
    if not existing:
        ids=[]
    if len(set(ids))!=len(ids) or set(ids)-set(existing):
        raise ValueError("The file has unknown or repeated shot ids. Export a fresh handoff.")
    if existing and not ids:
        raise ValueError("This project already has shots. Return the shot ids from the handoff file, also when you only add a shot.")
    result=[]
    changed=[]
    for row in rows:
        shot=existing.get(row.id)
        if shot is None:
            shot=Shot(line=row.line.strip(),prompt=row.prompt.strip(),chapter=row.chapter.strip(),seed=42+len(result))
            changed.append(shot)
        elif not shot.approved:
            if row.line.strip()!=shot.line:
                shot.line,shot.audio=row.line.strip(),""
            if row.prompt.strip() and row.prompt.strip()!=shot.prompt:
                shot.prompt=row.prompt.strip()
                changed.append(shot)
            shot.chapter=row.chapter.strip() or shot.chapter
        result.append(shot)
    if existing:
        # Shots the assistant left out stay where they were.
        given=[s.id for s in result]
        order=[s.id for s in cut.shots]
        for sid in order:
            if sid not in given:
                before=[g for g in given if g in order and order.index(g)<order.index(sid)]
                at=given.index(before[-1])+1 if before else 0
                # New shots stay with the shot they were returned after.
                while before and at<len(given) and given[at] not in order:
                    at+=1
                given.insert(at,sid)
                result.insert(at,existing[sid])
    for shot in changed:
        shot.cast=studio_script.named(cut.cast,shot.prompt)
    cut.shots=result
    fresh=[s for s in changed if s.id not in existing]
    if fresh:
        studio_script.time_shots(cut,fresh)
        studio_script.treat(cut,{s.id for s in fresh})


@router.post("/projects/{pid}/handoff")
def accept(pid:str,revision:int,body:Returned):
    if not (body.sources.strip() or body.evidence or body.cast or body.shots):
        raise ValueError("The file has no sources, evidence, cast or shots.")
    data=store.read(pid)
    if data["revision"]!=revision:
        raise ValueError("Project changed. Export a fresh handoff first.")
    cut=Cut.model_validate(data["cut"])
    merge(cut,body)
    return store.save(cut,pid,revision,note="handoff")
