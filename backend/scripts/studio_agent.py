"""VideoForge CLI and stdio MCP. Only named local studio operations are exposed."""
import argparse
import inspect
import logging
import json
import os
import re
import sys
from typing import Literal

import httpx
from mcp.server.fastmcp import FastMCP

server=FastMCP("VideoForge")
logging.getLogger("httpx").setLevel(logging.WARNING)
TOOLS={}
BASE=os.environ.get("VIDEOFORGE_API","http://127.0.0.1:8003").rstrip("/").removesuffix("/api/studio")+"/api/studio"


def tool(fn):
    TOOLS[fn.__name__]=fn
    server.tool(structured_output=False)(fn)
    return fn


def check(value):
    if not re.fullmatch(r"[a-f0-9]{32}",value):
        raise ValueError("Invalid local identifier")
    return value


def call(path,method="GET",body=None,timeout=60):
    with httpx.Client(base_url=BASE,timeout=timeout,trust_env=False) as client:
        r=client.request(method,path,json=body)
    if not r.is_success:
        raise ValueError(f"{r.status_code}: {r.text[:320]}")
    return r.json()


def project(pid):
    return "projects/"+check(pid)


@tool
def get_system_status():
    """Inspect local engines, GPU memory, model registry and CLI availability."""
    return call("status")


@tool
def list_projects():
    """List local working cuts and revision numbers."""
    return call("projects")


@tool
def list_local_models(query:str="",offset:int=0):
    """Filter the registry by name and family. Returns up to 25 records."""
    return [{k:m[k] for k in ("name","family","license","present","health","bytes")}
            for m in call("models") if query.lower() in (m["name"]+" "+m["family"]).lower()][offset:offset+25]


@tool
def list_providers():
    """Report detected local engines and whether the Higgsfield CLI is installed."""
    s=get_system_status()
    return {k:s[k] for k in ("wan2gp","comfyui","voice_environment","higgsfield_cli","llms")}


@tool
def list_assistants():
    """Show which writers and assistants are installed, how each can take part, and its setup command."""
    return call("assistants")


@tool
def list_presets():
    """List film formats with length, shot count, style and cast. Use an id with create_project."""
    return [{"id":p["id"],"name":p["name"],"description":p["description"],
             **{k:p["cut"].get(k) for k in ("target_seconds","target_shots","aspect") if k in p["cut"]},
             "cast":[c["name"] for c in p["cut"].get("cast",[])]} for p in call("presets")]


@tool
def create_project(title:str,preset:str="ink-explainer",script:str="",sources:str="",instructions:str="",audience:str="",
                   mode:Literal["","automatic","guided","manual"]="",target_seconds:int=0,target_shots:int=0,bible:str="",
                   online_research:bool=False):
    """Create a project from a preset. The default is a short ink explainer with an empty cast.
    A script has one narrated shot per line. Without a script, add sources or allow online_research, which sends search phrases
    made from the title to Crossref, Europe PMC and OpenAlex. Empty values keep the preset. If you set only one of length and shot count, the other follows its pace."""
    chosen=next((p for p in call("presets") if p["id"]==preset),None)
    if chosen is None:
        raise ValueError("Unknown preset. Call list_presets.")
    cut=dict(chosen["cut"])
    pace=cut.get("target_seconds",45)/cut.get("target_shots",12)
    lines=[line.strip() for line in script.splitlines() if line.strip()]
    if lines:
        target_shots=len(lines)
        # 2.4 spoken words a second until the narration is recorded.
        target_seconds=target_seconds or max(1,round(sum(len(x.split()) for x in lines)/2.4))
    if target_seconds and not target_shots:
        target_shots=max(1,round(target_seconds/pace))
    if target_shots and not target_seconds:
        target_seconds=round(target_shots*pace)
    given=dict(sources=sources,instructions=instructions,audience=audience,mode=mode,target_seconds=target_seconds,
               target_shots=target_shots,bible=bible,online_research=online_research)
    cut.update({k:v for k,v in given.items() if v})
    sizes=[len(line.split()) for line in lines]
    cut.update(title=title,shots=[{"line":line,"seed":42+i,"duration":max(.1,target_seconds*n/sum(sizes))}
                                  for i,(line,n) in enumerate(zip(lines,sizes))])
    return summary(call("projects","POST",cut))


def summary(p):
    return dict(id=p["id"],revision=p["revision"],title=p["cut"]["title"],shots=len(p["cut"]["shots"]))


@tool
def get_project(project_id:str):
    """Read the settings, cast, sources and review notes of a project without its shots."""
    p=call(project(project_id))
    return summary(p)|{"settings":{k:v for k,v in p["cut"].items() if k!="shots"}}


@tool
def list_revisions(project_id:str):
    """List saved revisions with time and reason, newest first."""
    return call(project(project_id)+"/revisions")


CLOSED={"id","approved","provider","visual","audio","takes","checked","attempts"}


@tool
def edit_project(project_id:str,changes:dict):
    """Change project settings such as title, audience, instructions, style, cast, voice, voice_speed, pronunciations, captions,
    animation, mode, checkpoints, writer, target_seconds or target_shots. Merges into the newest revision. Cloud budget stays in the studio.
    Send the whole cast only to add or remove members. A new member is {name, look}; existing ones keep their id.
    Use edit_characters to change one."""
    if set(changes)&{"shots","cloud_budget"}:
        raise ValueError("Use edit_shots for shots. The cloud budget can only be set in the studio.")
    return summary(call(project(project_id)+"/edits","POST",{"cut":changes}))


@tool
def edit_characters(project_id:str,changes:dict):
    """Change existing cast members and leave the others alone: {character_id: {field: value}}. Fields are name, look, rig and sheet.
    Merges into the newest revision, so it is safe while a job runs. A new look needs a new sheet from create_character_reference."""
    known={c["id"] for c in call(project(project_id))["cut"]["cast"]}
    if not set(changes)<=known:
        raise ValueError("Character does not belong to this project")
    return summary(call(project(project_id)+"/edits","POST",{"people":changes}))


@tool
def edit_shots(project_id:str,changes:dict):
    """Edit many unlocked shots at once: {shot_id: {field: value}}. Fields include line, prompt, chapter, duration, pause, motion, zoom,
    transition, cast, caption, clip and layers. To use a coded stick-figure scene give provider "stage" and a stage object.
    Merges into the newest revision, so it is safe while a job runs. A changed line clears its narration."""
    known={s["id"]:s for s in call(project(project_id))["cut"]["shots"]}
    for sid,patch in changes.items():
        if check(sid) not in known:
            raise ValueError("Shot does not belong to this cut")
        if known[sid]["approved"]:
            raise ValueError("Approved shots stay locked. Unlock them in the studio first.")
        if set(patch)&(CLOSED-{"provider"}) or patch.get("provider","local") not in ("local","stage"):
            raise ValueError("Cannot change IDs, approval, media keys or paid providers from this tool.")
    return summary(call(project(project_id)+"/edits","POST",{"shots":changes}))


@tool
def revise_script(project_id:str,lines:dict[str,str]):
    """Replace narration on unlocked shots: {shot_id: new spoken text}. Clears their recorded narration and keeps the pictures."""
    return edit_shots(project_id,{sid:{"line":line} for sid,line in lines.items()})


@tool
def suggest_edit(project_id:str,revision:int,shot_id:str,instruction:str):
    """Ask the project's writer to translate a request into field changes for one shot. Nothing is saved. Apply with edit_shots."""
    out=call(project(project_id)+"/suggest","POST",dict(shot_id=check(shot_id),revision=revision,instruction=instruction),timeout=900)
    # Saving a changed line clears its narration anyway, and edit_shots refuses media keys.
    out.pop("audio",None)
    return out


@tool
def split_script(text:str):
    """Turn pasted prose into narration beats of 8 to 22 words without changing a word."""
    return call("split","POST",{"text":text})["lines"]


@tool
def export_handoff(project_id:str):
    """One JSON file that an assistant without local access can complete: brief, instructions, empty shape and the current script."""
    return call(project(project_id)+"/handoff")


@tool
def import_handoff(project_id:str,revision:int,result:dict):
    """Merge a completed handoff {sources, evidence, shots:[{id,line,prompt,chapter}], cast}. Approved shots and finished media are kept.
    If the project has shots, return the ids of the ones you change, and of the shot before each new one."""
    return summary(call(project(project_id)+"/handoff?revision="+str(revision),"POST",result))


def current(project_id,revision):
    p=call(project(project_id))
    if p["revision"]!=revision:
        raise ValueError("Project changed. Read the current revision first.")
    return p["cut"]


def save(pid,revision,cut):
    return summary(call(project(pid)+"?revision="+str(revision),"PUT",cut))


@tool
def import_research(project_id:str,revision:int,sources:str):
    """Replace the whole source register at a specific revision. Does not contact a website."""
    cut=current(project_id,revision)
    cut["sources"]=sources
    return save(project_id,revision,cut)


@tool
def import_script(project_id:str,revision:int,script:str):
    """Create the storyboard of an empty project from one narrated beat per line."""
    return create_storyboard(project_id,revision,[dict(line=s,seed=42+i) for i,s in enumerate(script.splitlines()) if s.strip()])


@tool
def create_storyboard(project_id:str,revision:int,shots:list[dict]):
    """Import shot records including line, prompt, chapter, cast and duration. Requires an empty storyboard.
    A missing cast is filled with the members named in the prompt, and a missing duration is estimated from the line."""
    cut=current(project_id,revision)
    if cut["shots"]:
        raise ValueError("Use scoped edits on an existing cut.")
    def complete(shot):
        places=[(m.start(),c["id"]) for c in cut["cast"] if (m:=re.search(rf"\b{re.escape(c['name'])}\b",shot.get("prompt") or ""))]
        words=len((shot.get("line") or "").split())
        return {"cast":[sid for _,sid in sorted(places)][:4],"duration":max(.5,words/2.4) if words else 4}|shot
    cut["shots"]=[complete(shot) for shot in shots]
    return save(project_id,revision,cut)


@tool
def list_shots(project_id:str,offset:int=0,limit:int=20):
    """List up to 50 shots with start and end times. Use offset to page."""
    p=call(project(project_id))
    out=summary(p)
    shots=p["cut"]["shots"]
    t=sum(s["duration"] for s in shots[:offset])
    out["items"]=[]
    for s in shots[offset:offset+min(50,max(limit,1))]:
        out["items"].append({k:s[k] for k in ("id","line","chapter","prompt","provider","clip","approved","visual","audio","concerns")}|dict(start=t,end=t+s["duration"]))
        t+=s["duration"]
    return out


def find(cut,sid):
    for s in cut["shots"]:
        if s["id"]==check(sid):
            return s
    raise ValueError("Shot does not belong to this cut")


@tool
def inspect_scene(project_id:str,shot_id:str):
    """Return one shot's edit settings, media keys, narration and prompt."""
    p=call(project(project_id))
    return dict(revision=p["revision"],shot=find(p["cut"],shot_id))


@tool
def edit_timeline(project_id:str,revision:int,shot_id:str,changes:dict):
    """Edit a single unlocked shot. Fields include line, duration, prompt, motion, gain, caption and media keys."""
    cut=current(project_id,revision)
    shot=find(cut,shot_id)
    if shot["approved"] or not set(changes)<=set(shot)-{"id","approved","provider"}:
        raise ValueError("Cannot change an approved shot, ID, approval or provider from this tool.")
    if "line" in changes and changes["line"]!=shot["line"]:
        shot["audio"]=""
    shot.update(changes)
    return save(project_id,revision,cut)


@tool
def replace_asset(project_id:str,revision:int,shot_id:str,asset:str,track:Literal["visual","audio","reference","effect"]="visual"):
    """Reference existing media from this project. Does not accept file paths. A replaced picture is kept as a take."""
    changes={track:asset}
    if track=="visual":
        old=find(current(project_id,revision),shot_id)
        # Saved concerns describe the old picture. Left in place, fix_flagged would redraw the new one.
        changes|=dict(offset=0,concerns=[],checked="",takes=[t for t in dict.fromkeys([old["visual"],*old["takes"]]) if t and t!=asset][:12])
    return edit_timeline(project_id,revision,shot_id,changes)


@tool
def run_quality_control(project_id:str):
    """List missing assets, time mismatches and repeated visuals."""
    return call(project(project_id)+"/qc")


def enqueue(project_id,action,shot_id="",revision=None,targets=(),instruction=""):
    if type(revision) is not int or revision<1:
        raise ValueError("A positive revision is required")
    return call(project(project_id)+"/jobs","POST",{"action":action,"target":check(shot_id) if shot_id else "",
                "targets":[check(t) for t in targets],"instruction":instruction,"revision":revision})


def stage(name,action,description,scope="project"):
    def single(project_id:str,shot_id:str,revision:int):
        return enqueue(project_id,action,check(shot_id),revision)
    def batch(project_id:str,revision:int):
        return enqueue(project_id,action,revision=revision)
    def optional(project_id:str,revision:int,shot_id:str=""):
        return enqueue(project_id,action,shot_id,revision)
    def several(project_id:str,revision:int,shot_ids:list[str]|None=None):
        return enqueue(project_id,action,revision=revision,targets=shot_ids or [])
    def wished(project_id:str,revision:int,wish:str=""):
        return enqueue(project_id,action,revision=revision,instruction=wish)
    fn={"shot":single,"project":batch,"optional":optional,"several":several,"wish":wished}[scope]
    fn.__name__=name
    fn.__doc__=description+" Returns a persistent job ID. Never uses a cloud service."
    tool(fn)


stage("research_topic","research","Search Crossref, Europe PMC and, for history or business, OpenAlex for the topic and append cited claims. Needs online_research.")
stage("verify_claims","verify","Compare script claims with the sources and save findings as review notes.")
stage("generate_script","script","Write the full script, cast, pictures and motion for an empty project from its sources.")
stage("plan_visuals","plan","Write picture prompts, cast, chapters and motion without changing narration. Without shot_ids it fills shots that have no prompt.","several")
stage("generate_narration","narrate","Render Kokoro narration for missing lines or one selected shot.","optional")
stage("generate_image","images","Draw one unlocked shot. The previous picture is kept as a take.","shot")
stage("regenerate_scene","images","Draw one shot again from its saved prompt.","shot")
stage("batch_generate_images","images","Draw every missing picture, excluding approved shots.")
stage("inspect_visuals","vision","Check new pictures with the local vision model and save concerns on the shots.","several")
stage("fix_flagged","fix","Redraw unlocked shots that have saved concerns, at most twice each.")
stage("generate_video","video","Animate the current picture, or the prompt if there is none, as a local video clip.","shot")
stage("animate_scene","video","Same as generate_video.","shot")
stage("batch_generate_video","video","Create the clips for every shot flagged clip.")
stage("render_preview","preview","Assemble a small preview film. With shot_ids it shows only the part from the first to the last of them.","several")
stage("assemble_video","preview","Same as render_preview.","several")
stage("export_video","export","Export the final film and the editable package.")
stage("produce","produce","Run all remaining stages under the saved mode and checkpoints.")


stage("create_views","views","Draw front, side, three-quarter and expression views from the approved character sheets.")
stage("create_elements","elements","Draw reference pictures for the recurring places, props, maps and objects of a film.")
stage("make_music","music","Compose quiet background music as long as the film with the local music model. wish describes the mood.","wish")
stage("place_sounds","sounds","Put built-in sound effects on shots, sparsely.","several")
stage("upscale_pictures","upscale","Enlarge finished pictures. The original stays as a take.","several")
stage("write_youtube_page","publish","Write three titles, a description with chapters and sources, and tags. Nothing is uploaded.")
stage("make_thumbnails","thumbnails","Draw three different 1280x720 thumbnails. wish says what they should show and which words they carry.","wish")


@tool
def list_characters(kind:Literal["","character","place","prop","map","object"]=""):
    """List library cards: characters, places, props, maps and objects."""
    return call("characters"+("?kind="+kind if kind else ""))


@tool
def save_character(name:str,look:str="",kind:Literal["character","place","prop","map","object"]="character",hair:str="",face:str="",
                   clothing:str="",body:str="",palette:list[str]|None=None,sheet:str=""):
    """Save a card in the library. Films copy from here; editing a film does not rewrite the library."""
    return call("characters","POST",dict(name=name,look=look,kind=kind,hair=hair,face=face,clothing=clothing,body=body,palette=palette or [],sheet=sheet))


@tool
def add_from_library(project_id:str,card_ids:list[str]):
    """Copy library cards into a film. The answer lists what was skipped and why."""
    out=call(project(project_id)+"/library","POST",{"ids":[check(c) for c in card_ids]})
    return summary(out)|{k:out.get(k) for k in ("added","skipped")}


@tool
def get_bible(project_id:str):
    """The Character Bible and Visual Style Bible that every picture of this film follows."""
    return call(project(project_id)+"/bible")


@tool
def list_models(kind:Literal["","image","video","voice","music"]=""):
    """Generation models with state, licence, size, graphics memory, capabilities and times measured on this computer.
    Use an id as image_model or video_model of a project or a shot, or "auto"."""
    return [m for m in call("catalog")["models"] if kind in ("",m["kind"])]


@tool
def get_hardware():
    """Graphics card use and temperature, memory, free disk space and the running job."""
    return call("hardware")


@tool
def install_model(model_id:str):
    """Download the missing files of a catalogue model as a job. The owner has to accept special licences in the studio first."""
    return call("catalog/"+model_id+"/install","POST",{})


@tool
def benchmark_models(model_ids:list[str],repeats:int=2):
    """Queue real timed runs. Results appear in list_models under measured."""
    return call("benchmark","POST",dict(models=model_ids,repeats=repeats))


@tool
def generate_pictures(items:list[dict]):
    """Queue 1 to 200 pictures that belong to no film. Each item: prompt, and optionally model, negative, style, aspect (16:9, 9:16, 1:1, 4:3),
    size (draft, standard, large), seed, steps, references [{project, asset}], character_ids, edit, name. Files are in assets of get_job_status."""
    return call("generate/pictures","POST",dict(items=items))


@tool
def generate_clips(items:list[dict]):
    """Queue 1 to 20 clips that belong to no film. Each item: prompt, and optionally model, start {project, asset}, end, seconds 2 to 10, seed, aspect."""
    return call("generate/clips","POST",dict(items=items))


@tool
def generate_still(prompt:str,style:str="",character_ids:list[str]|None=None):
    """Queue one picture in the studio's ink style. Returns the job."""
    return call("tools/image","POST",{"prompt":prompt,"style":style,"character_ids":character_ids or []})


@tool
def animate_still(project:str,image:str,prompt:str="",duration:float=4):
    """Queue one clip from a still. project and image come from assets of a finished picture job. Returns the job."""
    return call("tools/animate","POST",{"project":check(project),"image":image,"prompt":prompt,"duration":duration})


@tool
def search_assets(kind:Literal["","picture","clip","voice","music","sound"]="",text:str="",model:str="",project_id:str="",offset:int=0,limit:int=20):
    """Search everything that was generated or imported, newest first."""
    from urllib.parse import urlencode
    return call("generations?"+urlencode({k:v for k,v in dict(kind=kind,search=text,model=model,project=project_id,offset=offset,limit=min(limit,60)).items() if v}))


@tool
def attach_asset(project_id:str,source_project:str,asset:str,shot_id:str=""):
    """Copy an asset into a film. With a shot it becomes that shot's picture or sound."""
    out=call(project(project_id)+"/attach","POST",dict(project=check(source_project),asset=asset,shot=check(shot_id) if shot_id else ""))
    return summary(out)|{"asset":out.get("asset")}


@tool
def regenerate_shots(project_id:str,revision:int,shot_ids:list[str]):
    """Draw several chosen shots again in one job. Previous pictures are kept as takes."""
    if not shot_ids:
        raise ValueError("Choose at least one shot")
    return enqueue(project_id,"images",revision=revision,targets=shot_ids)


@tool
def edit_picture(project_id:str,revision:int,shot_id:str,instruction:str):
    """Change one thing in the current picture and keep the rest, for example 'make the scarf red'. The original is kept as a take."""
    return enqueue(project_id,"edit",shot_id,revision,instruction=instruction)


@tool
def edit_image(project_id:str,revision:int,shot_id:str,instruction:str):
    """Same as edit_picture."""
    return edit_picture(project_id,revision,shot_id,instruction)


@tool
def create_character_reference(project_id:str,revision:int,character_ids:list[str]|None=None):
    """Draw the reference sheets that keep cast members on model. Without ids it draws missing sheets, with ids it redraws them."""
    return enqueue(project_id,"cast",revision=revision,targets=character_ids or [])


@tool
def get_job_status(job_id:str):
    """Check status, progress, errors and the local playback URL if a render has finished."""
    job=call("jobs/"+check(job_id))
    if job["result"]:
        job["url"]=f"{BASE}/projects/{job['project']}/exports/{job['result']}/film.mp4"
    return job


def control(name):
    def command(job_id:str):
        return call("jobs/"+check(job_id)+"/"+name,"POST")
    command.__name__=name+"_job"
    command.__doc__=name.title()+" a local generation job at a safe boundary."
    tool(command)


@tool
def list_jobs(status:str="",limit:int=20):
    """Newest jobs of all films. status is active, or one or more statuses with commas."""
    return call("jobs?limit="+str(limit)+("&status="+status if status else ""))


for op in ("pause","resume","cancel","retry"):
    control(op)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["mcp","tools",*TOOLS])
    parser.add_argument("payload",nargs="?",default="{}",help="JSON object or - for stdin")
    args=parser.parse_args()
    if args.command=="mcp":
        server.run(transport="stdio")
        return
    if args.command=="tools":
        data={name:str(inspect.signature(f)) for name,f in TOOLS.items()}
    else:
        body=json.loads(sys.stdin.buffer.read().decode("utf-8-sig") if args.payload=="-" else args.payload)
        data=TOOLS[args.command](**body)
    print(json.dumps(data,indent=2))


if __name__=="__main__":
    try:
        main()
    except (ValueError,TypeError,httpx.HTTPError) as exc:
        sys.exit(str(exc))

