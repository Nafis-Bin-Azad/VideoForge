"""Provider boundary. Local models use the studio registry, cloud calls require a separate grant."""
import json
import os
import subprocess
import re
import time
from pathlib import Path

import httpx

from video_forge.config import BACKEND_DIR
from video_forge.services.wangp_service import get_wangp_service
from video_forge.studio_store import ROOT, media, uid
from video_forge.studio_render import import_asset, probe  # noqa: F401

VOICE_PYTHON = Path(os.environ.get("VF_VOICE_PYTHON","C:/AI/LocalVideoStudio/backend/ComfyUI/.venv/Scripts/python.exe"))
OLLAMA="http://127.0.0.1:11434"
COMFY="http://127.0.0.1:8188"


def local_info():
    from video_forge.studio_cloud import _binary
    import psutil
    try:
        _binary()
        cloud=True
    except RuntimeError:
        cloud=False
    def check(url):
        try:
            return httpx.get(url,timeout=1,trust_env=False).raise_for_status().json()
        except (httpx.HTTPError,ValueError):
            return {}
    gpu={}
    try:
        name,used,total=subprocess.check_output(
            ["nvidia-smi","--query-gpu=name,memory.used,memory.total","--format=csv,noheader,nounits"],
            timeout=3,text=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)
        ).splitlines()[0].split(",")
        gpu=dict(name=name,used=int(used),total=int(total))
    except (OSError,ValueError,subprocess.SubprocessError,IndexError):
        pass
    from video_forge.studio_writers import gpu_note, model as writer_model, vision_model
    llms=[m["name"] for m in check(OLLAMA+"/api/tags").get("models",[])]
    return dict(gpu=gpu,free_gib=round(psutil.disk_usage(ROOT.anchor).free/2**30,1),
                wan2gp=bool(get_wangp_service().resolve_install_path()),
                voice_environment=VOICE_PYTHON.exists(),higgsfield_cli=cloud,
                comfyui=bool(check(COMFY+"/system_stats")),
                llms=llms,writer_model=writer_model(),writer_note=gpu_note(),
                vision_model=vision_model(),
                registry=(ROOT/"inventory/inventory.json").exists())


def narrate(pid,cut,shots,work,on_voice=lambda shot,patch:None,poll=lambda:None):
    """Record the lines in order. Each one is handed over as soon as it is finished."""
    if not VOICE_PYTHON.is_file():
        raise ValueError("Set VF_VOICE_PYTHON to the Kokoro interpreter")
    if any(not s.line.strip() for s in shots):
        raise ValueError("Add narration to every selected shot first")
    work.mkdir(parents=True,exist_ok=True)
    lines=work/"lines.json"
    lines.write_text(json.dumps([s.line for s in shots]),encoding="utf8")
    said=work/"pronunciations.json"
    said.write_text(json.dumps(cut.pronunciations),encoding="utf8")
    patches={}
    def collect():
        # The voice script prints one JSON line after both files of a recording are complete.
        ready=sum(x.startswith('{"file"') and x.endswith("}") for x in
                  (work/"voice.log").read_text(encoding="utf8",errors="replace").splitlines())
        for i in range(len(patches),ready):
            path=work/f"{i:03}.wav"
            length=float(probe(path)["format"]["duration"])
            words=json.loads(path.with_suffix(".words.json").read_text(encoding="utf8"))
            key=import_asset(pid,path,"audio",dict(provider="Kokoro-82M",voice=cut.voice,speed=cut.voice_speed,words=words))
            shot=shots[i]
            patches[shot.id]=dict(audio=key,duration=max(.1,length+shot.pause),audio_offset=0,audio_trimmed=False)
            on_voice(shot,patches[shot.id])
    limit=time.monotonic()+300+60*len(shots)
    with (work/"voice.log").open("wb") as log:
        proc=subprocess.Popen([str(VOICE_PYTHON),str(BACKEND_DIR/"scripts/studio_voice.py"),
                               str(lines),str(work),"--voice",cut.voice,
                               "--speed",str(cut.voice_speed),"--pronunciations",str(said)],
                              stdout=log,stderr=log,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            while proc.poll() is None:
                time.sleep(.3)
                collect()
                poll()
                if time.monotonic()>limit:
                    raise ValueError("Recording took too long. Try again with fewer shots.")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    collect()
    if proc.returncode or len(patches)<len(shots):
        log=(work/"voice.log").read_text(encoding="utf8",errors="replace")
        reason=next((line.strip() for line in reversed(log.splitlines())
                     if line.strip() and not line[:1].isspace() and not line.startswith("C:\\")
                     and "Warning" not in line and "FutureWarning" not in line),"")
        raise ValueError(("Kokoro failed. "+reason)[:280] if reason else
                         "Kokoro failed. Check cached voice and local voice.log")
    return patches


def release():
    """Hand the GPU back before an image or video model loads."""
    from video_forge.studio_writers import model as writer_model, vision_model
    names={writer_model(),vision_model()}
    try:
        loaded={m["name"] for m in httpx.get(OLLAMA+"/api/ps",timeout=2,trust_env=False).json().get("models",[])}
        for model in names & loaded:
            httpx.post(OLLAMA+"/api/generate",json={"model":model,"keep_alive":0},timeout=30,trust_env=False)
        if names & loaded:
            time.sleep(1)
    except (httpx.HTTPError,ValueError):
        pass


def describe(cut,shot):
    """The exact text a cloud request may contain. The approval dialog shows the same string."""
    return "\n".join(filter(None,[cut.style,cut.bible,shot.prompt or shot.line]))


def people(cut,shot):
    """Cast members in the order the prompt names them. Swapped references swap identities."""
    known={c.id:c for c in cut.cast}
    scene=shot.prompt or shot.line
    def first(person):
        found=re.search(rf"\b{re.escape(person.name)}\b",scene,re.I)
        return found.start() if found else len(scene)
    return sorted((known[c] for c in shot.cast if c in known),key=first)


OTHERS=re.compile(r"\b(?:they|them|their|someone|somebody|everyone|everybody|another|others?|both|two|three|group|crowd|tribe|friends?|"
    r"man|men|woman|women|person|people|child|children|baby|babies|boys?|girls?|famil(?:y|ies)|figures?|characters?|humans|"
    r"hunters?|farmers?|king|queen|scientists?|soldiers?|villagers?|doctors?|teachers?|merchants?|sailors?|workers?)\b",re.I)
HINTS=re.compile(r"\b(?:he|she|his|her|who|nobody|hands?|fingers?|faces?)\b",re.I)


def headcount(cut,shot):
    """How many people the picture should show, or None when the description leaves it open."""
    scene=shot.prompt or shot.line
    if OTHERS.search(scene):
        return None
    if shot.cast:
        return len(shot.cast)
    named=[c for c in cut.cast if re.search(rf"\b{re.escape(c.name)}\b",scene,re.I)]
    if named:
        return len(named)
    if HINTS.search(scene) or not cut.cast:
        return None
    return 0


KLEIN="flux2_klein_4b"
IMAGES=(".jpg",".png",".jpeg",".webp")


def compose(cut,shot,numbered):
    """Local prompt. Each recurring person is tied to a numbered reference sheet."""
    scene=shot.prompt.strip() or shot.line.strip()
    style=cut.style.strip()
    empty=headcount(cut,shot)==0
    if empty:
        # A style that mentions people puts strangers into every object and landscape.
        style=", ".join(x.strip() for x in style.split(",") if not re.search(r"stick|people|person|characters?|faces?|heads?|limbs",x,re.I))
    alone=headcount(cut,shot)==1
    if alone:
        # "People" in the style is enough to draw the same person twice.
        style=re.sub(r"\bpeople\b","person",style,flags=re.I)
    lines=[style]
    # Klein mixes two people up unless the reference is named right where each one acts.
    for i,person in enumerate(numbered,1):
        tag=f"the character from image {i}"+(f" ({person.look.strip().rstrip('.')})" if person.look.strip() else "")
        scene,found=re.subn(rf"\b{re.escape(person.name)}\b",lambda m:tag,scene,count=1,flags=re.I)
        scene=re.sub(rf"\b{re.escape(person.name)}\b",f"the character from image {i}",scene,flags=re.I)
        if not found:
            scene+=f" Include {tag}."
    if alone:
        lines.append("Only one character in the whole picture, drawn once.")
    if len(numbered)>1:
        lines.append(f"{len(numbered)} different characters, each drawn once.")
    for person in people(cut,shot):
        if person not in numbered and person.look:
            lines.append(f"{person.name}: {person.look}.")
    if cut.bible.strip() and not cut.cast:
        lines.append(cut.bible.strip())
    lines.append(scene)
    if empty:
        lines.append("Still life or empty landscape, nobody is there.")
    if shot.concerns and shot.attempts:
        # Naming people in an empty picture would only bring them back.
        known=[c for c in shot.concerns if not empty or "people" not in c]
        if known:
            lines.append("Correct these problems: "+"; ".join(known[:3])+".")
    lines.append("One full-frame scene. No captions, no lettering, no borders, no split panels.")
    return " ".join(" ".join(lines).split())


def frame_size(cut,video=False):
    w,h=(768,448) if video else (1344,768)
    return (h,w) if cut.aspect=="9:16" else (w,h)


def reference(pid,key):
    """A smaller copy of a sheet. Every reference pixel costs time on every shot."""
    from PIL import Image
    source=media(pid,key)
    path=ROOT/"cache"/pid/"references"/(Path(key).stem+".png")
    if not path.exists():
        path.parent.mkdir(parents=True,exist_ok=True)
        with Image.open(source) as image:
            image=image.convert("RGB")
            image.thumbnail((640,640))
            image.save(path)
    return str(path)


def image_task(pid,cut,shot,instruction=""):
    """Build one engine task. Editing starts from the current picture, new shots start from cast sheets."""
    w,h=frame_size(cut)
    sheets=[p for p in people(cut,shot) if p.sheet]
    model=cut.image_model
    if instruction or sheets and not shot.reference and model!="z_image_control2_1":
        model=KLEIN
    elif shot.reference and model!=KLEIN:
        model="z_image_control2_1"
    task=dict(model_type=model,seed=shot.seed,resolution=f"{w}x{h}",output_filename=uid(),
              image_mode=1,batch_size=1)
    if model==KLEIN:
        task.update(num_inference_steps=4,guidance_scale=1,embedded_guidance_scale=1,remove_background_images_ref=0)
        if instruction:
            if not shot.visual.endswith(IMAGES):
                raise ValueError("Picture edits need an illustration on the shot")
            names=" ".join(f"{p.name} is the character in image {i}." for i,p in enumerate(sheets,2))
            task.update(prompt=f"{instruction.strip()} Change only that in image 1. Keep the drawing style, framing and everything else. {names}".strip(),
                        image_refs=[str(media(pid,shot.visual)),*[reference(pid,p.sheet) for p in sheets]],
                        video_prompt_type="KI")
        else:
            refs=[reference(pid,p.sheet) for p in sheets]
            prompt=compose(cut,shot,sheets)
            mode="I"
            if shot.reference:
                refs.append(str(media(pid,shot.reference)))
                prompt+=f" Follow the composition of image {len(refs)}."
            task.update(prompt=prompt)
            if refs:
                task.update(image_refs=refs,video_prompt_type=mode)
        return task
    task.update(prompt=compose(cut,shot,[]),guidance_scale=0,num_inference_steps=8)
    if model=="z_image_base":
        task.update(num_inference_steps=30,guidance_scale=4)
    if model=="z_image_control2_1":
        if not shot.reference:
            raise ValueError("Attach a guide image for ControlNet")
        task.update(image_guide=str(media(pid,shot.reference)),video_prompt_type="EV",
                    control_net_weight=.85,control_net_weight_alt=.65,num_inference_steps=9)
    return task


def motion_prompt(cut,shot):
    """Keep LTX on the still: same people, same looks, only the action the line needs."""
    who=people(cut,shot)
    looks=" ".join(f"{p.name} stays {p.look.rstrip('.')}." for p in who)
    action=(shot.prompt or shot.line).strip()
    return " ".join(filter(None,[
        cut.style.strip(), looks,
        f"Animate this still. {action}",
        "Keep every character identical to the first frame. Add only the motion the line needs. No new people, no writing."
    ]))


def video_task(pid,cut,shot):
    w,h=frame_size(cut,True)
    task=dict(model_type=cut.video_model,seed=shot.seed,prompt=" ".join(motion_prompt(cut,shot).split()),
              resolution=f"{w}x{h}",num_inference_steps=8,output_filename=uid(),force_fps="24",
              video_length=max(17,min(241,8*round(shot.duration*3)+1)))
    if shot.visual:
        path=media(pid,shot.visual)
        if path.suffix not in IMAGES:
            raise ValueError("Select an illustration as the first frame")
        task.update(image_start=str(path),image_prompt_type="S",start_image_strength=1.0)
    return task


def free_vram():
    try:
        return int(subprocess.check_output(["nvidia-smi","--query-gpu=memory.free","--format=csv,noheader,nounits"],
            timeout=5,text=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).splitlines()[0])
    except (OSError,ValueError,IndexError,subprocess.SubprocessError):
        return 0


def wan_batch(pid,tasks,work,on_step,on_asset,poll):
    """Generate many tasks with one model load. Returns errors by task index."""
    engine=get_wangp_service()
    for model in dict.fromkeys(t["model_type"] for t in tasks):
        engine.ensure_model_ready(model,usage_label="video" if model.startswith("ltx") else "image")
    images=all(t.get("image_mode") for t in tasks)
    release()
    # Keeping the image model resident nearly halves the time per picture but needs about 10 GB.
    profile="3" if images and free_vram()>11500 else "4"
    mark=time.monotonic()
    def finished(i,path):
        nonlocal mark
        now=time.monotonic()
        receipt=dict(provider="Wan2GP",model=tasks[i]["model_type"],settings=tasks[i],profile=profile,
                     seconds=round(now-mark,2),cost_credits=0)
        mark=now
        on_asset(i,import_asset(pid,path,"visual",receipt))
    _,errors,tail=engine.run_batch(tasks,work,profile=profile,on_step=on_step,on_file=finished,on_poll=poll)
    (work/"engine.log").write_text("\n".join(tail),encoding="utf8")
    return errors


def comfy(pid,cut,shot,video,work,progress):
    """Submit a locally reviewed ComfyUI API workflow. The client cannot supply nodes."""
    template=ROOT/"workflows"/("video" if video else "image")/"comfy-api.json"
    if not template.exists():
        raise ValueError("No reviewed ComfyUI API workflow in VideoForgeStudio/workflows")
    graph=json.loads(template.read_text(encoding="utf8"))
    values={"$prompt":describe(cut,shot),"$seed":shot.seed}
    bound=set()
    for node in graph.values():
        for key,value in node["inputs"].items():
            if isinstance(value,str) and value in values:
                node["inputs"][key]=values[value]
                bound.add(value)
    if "$prompt" not in bound:
        raise ValueError("Template requires a $prompt input")
    with httpx.Client(base_url=COMFY,trust_env=False,timeout=30) as client:
        job=client.post("/prompt",json={"prompt":graph}).raise_for_status().json()["prompt_id"]
        for _ in range(1800):
            time.sleep(2)
            result=client.get("/history/"+job).raise_for_status().json().get(job)
            if not result:
                continue
            if result["status"]["status_str"]!="success":
                raise ValueError("ComfyUI job failed")
            for output in result["outputs"].values():
                for group in ("images","gifs","videos"):
                    for asset in output.get(group,[]):
                        ext=Path(asset["filename"]).suffix.lower()
                        if asset.get("type")!="output" or ext not in ((".mp4",".webm") if video else (".jpg",".png",".webp")):
                            continue
                        work.mkdir(parents=True,exist_ok=True)
                        file=work/("result"+ext)
                        file.write_bytes(client.get("/view",params=asset).raise_for_status().content)
                        return import_asset(pid,file,"visual",dict(provider="ComfyUI",workflow=graph,seed=shot.seed))
            raise ValueError("No matching saved output from ComfyUI")
    raise ValueError("ComfyUI job timed out. Check its queue before retrying.")


