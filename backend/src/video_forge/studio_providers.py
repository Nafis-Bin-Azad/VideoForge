"""Provider boundary. Local models use the studio registry, cloud calls require a separate grant."""
import json
import logging
import math
import os
import subprocess
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from video_forge.config import BACKEND_DIR
from video_forge.services.wangp_service import NO_FILE, get_wangp_service
from video_forge.studio_models import AUTO, BY_ID, PRESETS, choose
from video_forge.studio_store import ROOT, media, uid
from video_forge.studio_render import import_asset, probe  # noqa: F401

VOICE_PYTHON = Path(os.environ.get("VF_VOICE_PYTHON","C:/AI/LocalVideoStudio/backend/ComfyUI/.venv/Scripts/python.exe"))
OLLAMA="http://127.0.0.1:11434"
COMFY="http://127.0.0.1:8188"
HOT,COOL=87,78        # degrees: generation pauses above the first and goes on below the second
SPARE_GIB=5           # disk space that has to stay free, or finished pictures cannot be saved
logger=logging.getLogger(__name__)
# The queue has one worker, so one place for its status line is enough.
tell=lambda message:None  # noqa: E731
card=dict(at=float("-inf"),data={},lock=threading.Lock())


class Overheated(Exception):
    """Stops the engine. The tasks that are not finished run again when the card has cooled down."""


def gpu(age=2):
    """Name, memory in MiB and temperature. At most one nvidia-smi call every two seconds, whoever asks."""
    with card["lock"]:
        if time.monotonic()-card["at"]>=age:
            data={}
            try:
                name,used,total,heat=[x.strip() for x in subprocess.check_output(
                    ["nvidia-smi","--query-gpu=name,memory.used,memory.total,temperature.gpu","--format=csv,noheader,nounits"],
                    timeout=5,text=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).splitlines()[0].split(",")]
                data=dict(name=name,used=int(float(used)),total=int(float(total)))
                data["temperature"]=int(float(heat)) if heat.replace(".","").isdigit() else None
            except (OSError,ValueError,subprocess.SubprocessError,IndexError):
                pass
            card.update(at=time.monotonic(),data=data)
        return dict(card["data"])


def card_gib():
    """Size of the graphics card. The queue has it to itself, so memory in use right now does not matter."""
    return gpu(60).get("total",16*1024)/1024


class Watch:
    """Samples the machine while an engine works. Values cover the whole computer, not one process."""
    def __enter__(self):
        self.halt=threading.Event()
        self.lock=threading.Lock()
        self.peaks,self.hot={},0
        self.thread=threading.Thread(target=self.loop,daemon=True,name="gpu-watch")
        self.thread.start()
        return self

    def __exit__(self,*_):
        self.halt.set()
        self.thread.join(timeout=6)

    def loop(self):
        while True:
            self.sample()
            if self.halt.wait(2):
                return

    def sample(self):
        import psutil
        now=gpu()
        heat=now.get("temperature")
        found=dict(peak_gpu_mib=now.get("used"),peak_ram_mib=psutil.virtual_memory().used//2**20,temperature=heat)
        with self.lock:
            # One high reading can be a glitch, two in a row are not.
            self.hot=self.hot+1 if heat is not None and heat>HOT else 0
            for key,value in found.items():
                if value is not None:
                    self.peaks[key]=max(value,self.peaks.get(key,0))

    def take(self):
        """Peaks since the last call, so every file gets its own."""
        with self.lock:
            found,self.peaks=self.peaks,{}
        if not found:
            self.sample()
            with self.lock:
                found,self.peaks=self.peaks,{}
        return found


def cool(poll,patience=1800):
    """Wait until the card has cooled down, when it is too hot to go on."""
    heat=gpu().get("temperature")
    if heat is None or heat<=HOT:
        return
    limit=time.monotonic()+patience
    while heat is not None and heat>=COOL:
        poll()
        if time.monotonic()>limit:
            raise ValueError(f"The graphics card is still at {heat} °C after half an hour. Check its fans, then resume.")
        tell(f"Paused: the graphics card is at {heat} °C. Goes on by itself below {COOL} °C.")
        time.sleep(2)
        heat=gpu().get("temperature")
    tell("The graphics card has cooled down")


def enough_disk(folder=ROOT,need=SPARE_GIB*2**30):
    import psutil
    drive=Path(folder).resolve().anchor
    free=psutil.disk_usage(drive).free
    if free<need:
        raise ValueError(f"Only {free/2**30:.1f} GB are free on {drive} and {need/2**30:.1f} GB are needed. Free some space first.")


def enough_memory(models):
    """Refuse early when another program holds the card. The engine would fail after minutes of loading."""
    now=gpu(0)
    if not now:
        return ""
    # The catalogue number includes some comfort. The engines move parts to normal memory when it gets tight.
    need=min(max(BY_ID[m].vram_gib if m in BY_ID else 8 for m in models)-4,.7*now["total"]/1024)
    free=(now["total"]-now["used"])/1024
    return "" if free>=need else (f"Only {free:.1f} of {now['total']/1024:.0f} GB graphics memory are free. "
                                  "Close other programs that use the graphics card, then try again.")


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
    from video_forge.studio_writers import gpu_note, model as writer_model, vision_model
    llms=[m["name"] for m in check(OLLAMA+"/api/tags").get("models",[])]
    return dict(gpu=gpu(),free_gib=round(psutil.disk_usage(ROOT.anchor).free/2**30,1),
                wan2gp=bool(get_wangp_service().resolve_install_path()),
                ffmpeg=bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),voice_environment=VOICE_PYTHON.exists(),higgsfield_cli=cloud,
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
            shot=shots[i]
            key=import_asset(pid,path,"audio",dict(provider="Kokoro-82M",model="kokoro",text=shot.line,voice=cut.voice,
                                                  speed=cut.voice_speed,words=words))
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
FLUX3="flux3_klein"
IMAGES=(".jpg",".png",".jpeg",".webp")
SHAPES={"16:9":16/9,"9:16":9/16,"1:1":1.0,"4:3":4/3}
CROWDED=re.compile(r"\b(?:crowds?|crowded|army|armies|battles?|busy|market|festival|parade|dozens|hundreds|thousands|packed|swarm|panorama)\b",re.I)
CLEAN="One full-frame scene. No captions, no lettering, no borders, no split panels."


@dataclass
class Ref:
    """One reference picture. Models know it as "image 1", "image 2" and so on, in the order given."""
    path: str
    name: str = ""
    look: str = ""
    kind: str = "picture"     # character, place, prop, map, object, guide, picture, target

    @property
    def noun(self):
        return {"prop":"object","picture":"subject"}.get(self.kind,self.kind)


def words(value):
    return " ".join(value.split())


def style_note(cut,avoid=True):
    """The style bible in one line."""
    bible=cut.style_bible
    return " ".join(filter(None,[bible.line and f"Lines: {bible.line.strip().rstrip('.')}.",
        bible.palette and f"Colours: {', '.join(bible.palette)}.",
        bible.lighting and f"Light: {bible.lighting.strip().rstrip('.')}.",
        avoid and bible.avoid and f"Avoid: {bible.avoid.strip().rstrip('.')}."]))


def tagged(scene,refs):
    """Put the picture number right where each name is used. Models mix subjects up otherwise."""
    for i,ref in enumerate(refs,1):
        if not ref.name or ref.kind in ("guide","target","picture"):
            continue
        short=f"the {ref.noun} from image {i}"
        look=ref.look.strip().rstrip(".")
        tag=short+(f" ({look})" if look else "")
        name=rf"\b{re.escape(ref.name)}\b"
        scene,found=re.subn(name,lambda m:"\0",scene,count=1,flags=re.I)
        scene=re.sub(name,lambda m:short,scene,flags=re.I)
        scene=scene.replace("\0",tag) if found else scene+f" Include {tag}."
    return scene


def loose_refs(refs):
    """What the unnamed pictures are for."""
    return " ".join(f"Follow the composition of image {i}." if r.kind=="guide" else f"Use image {i} as a visual reference."
                    for i,r in enumerate(refs,1) if r.kind in ("guide","picture"))


def film_style(cut,count):
    style=cut.style.strip()
    if count==0:
        # A style that mentions people puts strangers into every object and landscape.
        style=", ".join(x.strip() for x in style.split(",") if not re.search(r"stick|people|person|characters?|faces?|heads?|limbs",x,re.I))
    elif count==1:
        # "People" in the style is enough to draw the same person twice.
        style=re.sub(r"\bpeople\b","person",style,flags=re.I)
    return style


def corrections(shot,empty):
    if not (shot.concerns and shot.attempts):
        return ""
    # Naming people in an empty picture would only bring them back.
    known=[c for c in shot.concerns if not empty or "people" not in c]
    return "Correct these problems: "+"; ".join(known[:3])+"." if known else ""


def undrawn(cut,shot,refs):
    """People and things without a picture for the model, in words."""
    shown={r.name for r in refs}
    return [f"{x.name}: {look}." for x,look in
            [*((p,p.describe()) for p in people(cut,shot)),*((e,e.look.strip().rstrip(".")) for e in things(cut,shot))]
            if x.name not in shown and look]


def things(cut,shot):
    known={e.id:e for e in cut.elements}
    return [known[e] for e in shot.elements if e in known]


def compose(cut,shot,numbered):
    """Local prompt. Each recurring person or thing is tied to a numbered reference picture."""
    refs=[r if isinstance(r,Ref) else Ref("",r.name,r.describe(),"character") for r in numbered]
    count=headcount(cut,shot)
    cast=[r for r in refs if r.kind=="character"]
    lines=[film_style(cut,count),style_note(cut)]
    if count==1:
        lines.append("Only one character in the whole picture, drawn once.")
    if len(cast)>1:
        lines.append(f"{len(cast)} different characters, each drawn once.")
    lines+=undrawn(cut,shot,refs)
    if cut.bible.strip() and not cut.cast:
        lines.append(cut.bible.strip())
    lines.append(tagged(shot.prompt.strip() or shot.line.strip(),refs))
    if count==0:
        lines.append("Still life or empty landscape, nobody is there.")
    lines+=[corrections(shot,count==0),CLEAN,loose_refs(refs)]
    return words(" ".join(filter(None,lines)))


def full_caption(scene,refs=(),*,style="",line="",palette=(),lighting="",avoid="",aspect="16:9",extra=(),count=None,change=False):
    """FLUX 3 Klein was trained on complete descriptions and draws poorly from a short line.
    This writes one from what the project already knows, always in the same order and without a language model."""
    scene=tagged(scene.strip(),refs).rstrip(". ")
    style=style.strip().rstrip(". ")
    out=[]
    if change:
        out+=["This is an edited version of image 1.",f"The one change: {scene}.",
              "Everything else is the same as in image 1: the drawing style, the framing, the positions, the faces, the clothes, the colours and the background."]
    else:
        out+=[f"A single finished illustration in this style: {style}." if style else "A single finished picture.",f"The picture shows this scene: {scene}."]
    if line:
        out.append(f"The line work is {line.strip().rstrip('.')}.")
    for i,ref in enumerate(refs,1):
        look=ref.look.strip().rstrip(".")
        name=ref.name or "the subject"
        if ref.kind=="character":
            out.append(f"Image {i} is the reference sheet of {name}{': '+look if look else ''}. {name} appears in the picture once, with exactly the same hair, face, "
                       f"clothes, proportions and colours as in image {i}, but in the pose that the scene asks for.")
        elif ref.kind in ("place","prop","map","object"):
            out.append(f"Image {i} shows {name}{': '+look if look else ''}. The {ref.noun} in the picture has the same shapes, materials and colours as in image {i}.")
        elif ref.kind=="guide":
            out.append(f"The arrangement follows image {i}: the same positions, sizes and viewing angle, redrawn in the described style.")
        elif ref.kind=="picture":
            out.append(f"Image {i} is a visual reference for shapes, materials and colours.")
    out+=[e.strip().rstrip(".")+"." for e in extra if e.strip()]
    if count==1:
        out.append("There is exactly one character in the picture, drawn once.")
    elif count and count>1:
        out.append(f"There are exactly {count} characters in the picture, each drawn once and clearly apart.")
    if not change:
        frame={"9:16":"a tall upright frame","1:1":"a square frame","4:3":"a classic landscape frame"}.get(aspect,"a wide landscape frame")
        out.append(f"The composition fills {frame} from edge to edge. The main action is large and easy to read at first glance, "
                   "important parts stay clear of the edges, and foreground, middle ground and background are clearly separated.")
    if not change or lighting:
        out.append(f"The light is {lighting.strip().rstrip('.')}." if lighting else
                   "The light is soft and even, with simple shadows that fit the drawing style.")
    if not change or palette:
        out.append(f"The colours are {', '.join(palette)}, used consistently." if palette else
                   "The colours are limited, harmonious and consistent with the style, with the strongest contrast on the main action.")
    missing=["text, letters, captions, logos or watermarks","borders, frames or split panels"]
    if count==0:
        missing.insert(0,"people or human figures")
    if avoid.strip():
        missing.append(avoid.strip().rstrip("."))
    out.append(f"Not in the picture: {'; '.join(missing)}.")
    return words(" ".join(out))


def negative_text(cut,negative=""):
    return ", ".join(x.strip().rstrip(".") for x in (negative,cut.style_bible.avoid) if x.strip())


def shaped(model,size,aspect,step=16):
    """Fit a size to the model's largest one and to the aspect. Sizes that already fit stay as they are."""
    w,h=map(int,size.split("x"))
    biggest=max((tuple(map(int,s.split("x"))) for s in BY_ID[model].sizes),key=lambda s:s[0]*s[1],default=(w,h))
    ratio=SHAPES[aspect] if aspect else w/h
    if abs(h/w-ratio)<.07:
        w,h=h,w
    area=min(w*h,biggest[0]*biggest[1])
    if abs(w/h-ratio)<.07 and area==w*h and w%step==0 and h%step==0:
        return f"{w}x{h}"
    if w*h>area and abs(biggest[0]/biggest[1]-max(ratio,1/ratio))<.07:
        w,h=biggest if ratio>1 else biggest[::-1]
    else:
        w,h=(max(step,step*round(math.sqrt(x)/step)) for x in (area*ratio,area/ratio))
    return f"{w}x{h}"


def frame_size(cut,video=False,model=""):
    """Picture or clip size of a film as numbers."""
    if video:
        return tuple(map(int,clip_size(model or "ltx2_22B_distilled_gguf_q4_k_m",cut.aspect,cut.performance).split("x")))
    return tuple(map(int,shaped(model or KLEIN,cut.image_size or PRESETS[cut.performance]["size"],cut.aspect).split("x")))


def clip_size(model,aspect,performance="balanced"):
    sizes=BY_ID[model].sizes
    return shaped(model,sizes[-1 if performance=="high" else 0],aspect,16 if model.startswith("minimax") else 32)


def clip_frames(model,seconds):
    """Each model only accepts certain lengths at 24 frames a second."""
    if model.startswith("minimax"):
        return max(107,min(243,17*math.ceil((seconds*24-5)/17)+5))
    return max(17,min(241,8*round(seconds*3)+1))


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


def pick(cut,*,own="",refs=0,people=0,guide=False,edit=False,important=False,crowded=False,negative=False):
    """The picture model and the reason. The model set on a shot wins, then the project, the performance preset and the automatic choice.
    A project choice that cannot do one particular job is replaced for that job only, and the reason says so."""
    from video_forge.studio_catalog import usable
    ready=usable()
    able={m for m in ready if "edit" in BY_ID[m].capabilities} if edit else ready
    def automatic():
        if edit and not able:
            raise ValueError("No installed model can change a finished picture. Open Models to install one.")
        return choose("image","",usable=able,refs=max(refs,edit),people=people,important=important,crowded=crowded,
                      guide=guide,negative=negative,preset=cut.performance,free_gib=card_gib())
    wanted=own or cut.image_model
    if wanted in ("",AUTO):
        return automatic()
    model=BY_ID[wanted]
    can=model.capabilities
    problem=""
    if edit and "edit" not in can:
        problem=f"{model.name} cannot change a finished picture."
    elif guide and "follow a guide picture" not in can and "references" not in can:
        problem=f"{model.name} cannot follow a guide picture."
    elif not guide and "follow a guide picture" in can:
        problem=f"{model.name} needs a guide picture and there is none."
    if not problem:
        found,reason=choose("image",wanted,usable=ready)
        if refs and not model.max_refs:
            reason+=f". {model.name} draws without reference pictures, so characters and things are described in words"
        return found,reason
    if own and not edit:
        raise ValueError(problem+" Choose another model for this picture.")
    found,_=automatic()
    return found,f"{problem} {BY_ID[found].name} was used for this picture"


def still(model,prompt,*,size,seed,refs=(),negative="",edit=False,guide=""):
    """Engine settings for one picture."""
    entry=BY_ID[model]
    task=dict(model_type=model,seed=seed,resolution=size,output_filename=uid(),image_mode=1,batch_size=1,
              prompt=prompt,num_inference_steps=entry.steps)
    refs=[r.path if isinstance(r,Ref) else str(r) for r in refs]
    if model==KLEIN:
        task.update(guidance_scale=1,embedded_guidance_scale=1,remove_background_images_ref=0)
    elif entry.engine=="comfyui":
        task.update(guidance_scale=1)
    else:
        task.update(guidance_scale=4 if model=="z_image_base" else 0)
    if refs:
        task.update(image_refs=refs)
        if entry.engine=="wan2gp":
            task.update(video_prompt_type="KI" if edit else "I")
    if guide:
        task.update(image_guide=guide,video_prompt_type="EV",control_net_weight=.85,control_net_weight_alt=.65)
    if negative and entry.negative:
        task.update(negative_prompt=negative)
    return task


def fit_refs(model,refs):
    """Keep what the model can take. The guide and the picture to change are never the ones left out."""
    limit=BY_ID[model].max_refs
    if len(refs)<=limit:
        return refs,""
    must=[r for r in refs if r.kind in ("guide","target")]
    rest=[r for r in refs if r not in must][:max(0,limit-len(must))]
    kept=[r for r in refs if r in must or r in rest]
    return kept,f". Only the first {len(kept)} reference pictures fit this model" if limit else ""


def image_task(pid,cut,shot,instruction=""):
    """Build one engine task. Editing starts from the current picture, new shots start from the reference pictures."""
    from video_forge.studio_cast import pick_view
    # A walking shot is better served by the side view, when the character has one.
    sheets=[Ref(pick_view(p,shot) or p.sheet,p.name,p.describe(),"character") for p in people(cut,shot) if p.sheet]
    refs=[*sheets,*(Ref(e.sheet,e.name,e.look.strip(),e.kind) for e in things(cut,shot) if e.sheet),
          *(Ref(key) for key in shot.references)]
    guide=shot.reference if not instruction else ""
    if instruction and not shot.visual.endswith(IMAGES):
        raise ValueError("Picture edits need an illustration on the shot")
    scene=shot.prompt or shot.line
    model,reason=pick(cut,own=shot.image_model,refs=len(refs),people=len(shot.cast),guide=bool(guide),edit=bool(instruction),
                      important=shot.important,crowded=bool(CROWDED.search(scene)),negative=bool(shot.negative.strip()))
    size="x".join(map(str,frame_size(cut,model=model)))
    negative=negative_text(cut,shot.negative)
    if model=="z_image_control2_1":
        task=still(model,compose(cut,shot,[]),size=size,seed=shot.seed,negative=negative,guide=str(media(pid,guide)))
        return task|dict(_reason=reason)
    if instruction:
        refs=[Ref(shot.visual,kind="target"),*refs]
    elif guide:
        refs.append(Ref(guide,kind="guide"))
    refs,note=fit_refs(model,refs)
    # The picture to change and the guide keep their full size, sheets are shrunk.
    ready=[Ref(str(media(pid,r.path)) if r.kind in ("target","guide") else reference(pid,r.path),r.name,r.look,r.kind) for r in refs]
    if model==FLUX3:
        prompt=caption(cut,shot,ready,instruction)
    elif instruction:
        names=" ".join(f"{r.name} is the {r.noun} in image {i}." if r.name else f"Use image {i} as a visual reference."
                       for i,r in enumerate(ready,1) if r.kind!="target")
        prompt=words(f"{instruction.strip()} Change only that in image 1. Keep the drawing style, framing and everything else. {names}")
    else:
        prompt=compose(cut,shot,ready)
    task=still(model,prompt,size=size,seed=shot.seed,refs=ready,negative=negative,edit=bool(instruction))
    return task|dict(_reason=reason+note)|(dict(_parent=Path(shot.visual).stem) if instruction else {})


def caption(cut,shot,refs,instruction=""):
    bible=cut.style_bible
    count=None if instruction else headcount(cut,shot)
    extra=[] if instruction else [*undrawn(cut,shot,refs),*([cut.bible] if cut.bible.strip() and not cut.cast else []),corrections(shot,count==0)]
    return full_caption(instruction or shot.prompt or shot.line,refs,style=film_style(cut,count),line=bible.line,palette=bible.palette,
                        lighting=bible.lighting,avoid=negative_text(cut,shot.negative),aspect=cut.aspect,extra=extra,count=count,change=bool(instruction))


def still_task(cut,prompt,*,model="",refs=(),size="",seed=0,important=False,edit=False,aspect="",negative=""):
    """A picture that is not a shot: sheets, views, thumbnails, standalone pictures. refs are paths or Ref objects in order.
    With edit the first one is the picture to change. Without an aspect an explicit size is used as it is."""
    refs=[r if isinstance(r,Ref) else Ref(str(r)) for r in refs]
    if edit and not refs:
        raise ValueError("Choose the picture to change first")
    if edit:
        refs[0]=Ref(refs[0].path,kind="target")
    found,reason=pick(cut,own=model,refs=len(refs),people=sum(r.kind=="character" for r in refs),edit=edit,important=important,
                      negative=bool(negative.strip()))
    refs,note=fit_refs(found,refs)
    aspect=aspect or ("" if size else cut.aspect)
    size=shaped(found,size or cut.image_size or PRESETS[cut.performance]["size"],aspect)
    style="" if cut.style.strip() in prompt else cut.style.strip()
    if found==FLUX3:
        w,h=map(int,size.split("x"))
        shape=aspect or min(SHAPES,key=lambda a:abs(SHAPES[a]-w/h))
        bible=cut.style_bible
        # Whoever wrote a long description has already said everything.
        text=prompt if len(prompt.split())>=120 and not any(r.name for r in refs) else full_caption(
            prompt,refs,style=style,line=bible.line,palette=bible.palette,lighting=bible.lighting,avoid=negative_text(cut,negative),aspect=shape,change=edit)
    elif edit:
        text=f"{prompt.strip()} Change only that in image 1. Keep everything else."
    else:
        text=" ".join(filter(None,[style,style_note(cut),tagged(prompt.strip(),refs)]))
    if negative.strip() and found!=FLUX3 and not BY_ID[found].negative:
        note+=f". {BY_ID[found].name} has no negative prompt, so it was left out"
    task=still(found,words(text),size=size,seed=seed,refs=refs,negative=negative_text(cut,negative),edit=edit)
    return task|dict(_reason=reason+note)


def motion_prompt(cut,shot):
    """Keep the clip on the still: same people, same looks, only the action the line needs."""
    looks=" ".join(f"{p.name} stays {p.describe()}." for p in people(cut,shot) if p.describe())
    action=(shot.video_prompt or shot.prompt or shot.line).strip()
    return " ".join(filter(None,[
        cut.style.strip(), looks,
        f"Animate this still. {action}",
        # Clip models zoom until heads leave the frame. The renderer moves the camera instead.
        "" if re.search(r"\bcamera\b",action,re.I) else "Static camera, the framing never changes.",
        "Keep every character identical to the first frame. Add only the motion the line needs. No new people, no writing."
    ]))


def pick_video(wanted,*,preset="balanced",end=False):
    from video_forge.studio_catalog import usable
    ready=usable()
    model,reason=choose("video",wanted,usable=ready,preset=preset,free_gib=card_gib())
    if not end or "first and last frame" in BY_ID[model].capabilities:
        return model,reason
    if wanted and wanted!=AUTO:
        raise ValueError(f"{BY_ID[model].name} cannot end on a given picture. Choose another model or remove the end picture.")
    # MiniMax H3 can do this too, but its country limits make it a choice for the owner, never for the studio.
    if "ltx25" in ready:
        return "ltx25","Can end on a given picture"
    raise ValueError("No installed model can end on a given picture. Remove the end picture or install one in Models.")


def clip(model,prompt,*,seconds,seed,aspect,start="",end="",refs=(),negative="",performance="balanced"):
    """Engine settings for one clip."""
    entry=BY_ID[model]
    task=dict(model_type=model,seed=seed,prompt=words(prompt),resolution=clip_size(model,aspect,performance),
              num_inference_steps=entry.steps,output_filename=uid(),force_fps="24",video_length=clip_frames(model,seconds))
    if entry.engine=="comfyui":
        task.update(guidance_scale=1)
    if "references" in entry.capabilities:
        # This model has no first frame. The still becomes the first reference instead.
        refs=[p for p in (start,*refs) if p][:entry.max_refs]
        if refs:
            task.update(image_refs=refs)
    elif start:
        task.update(image_start=start)
        if entry.engine=="wan2gp":
            task.update(image_prompt_type="S",start_image_strength=1.0)
    if end:
        task.update(image_end=end)
    if negative and entry.negative:
        task.update(negative_prompt=negative)
    return task


def first_frame(pid,shot):
    """The illustration a clip starts from. A shot that already shows a clip goes back to the picture it was made from."""
    if not shot.visual:
        return ""
    if Path(shot.visual).suffix in IMAGES:
        return shot.visual
    receipt=media(pid,shot.visual).with_suffix(".json")
    parent=str((json.loads(receipt.read_text(encoding="utf8")).get("source") or {}).get("parent") or "") if receipt.exists() else ""
    stills=[t for t in shot.takes if Path(t).suffix in IMAGES]
    found=next((t for t in stills if parent and Path(t).stem==parent),None)
    if not found and re.fullmatch(r"[0-9a-f]{32}",parent):
        found=next((parent+x for x in IMAGES if media(pid,shot.visual).with_name(parent+x).exists()),None)
    if not (found or stills):
        raise ValueError("This shot has no illustration to start from. Draw its picture first.")
    return found or stills[0]


def video_task(pid,cut,shot):
    model,reason=pick_video(shot.video_model or cut.video_model,preset=cut.performance)
    still=first_frame(pid,shot)
    start=str(media(pid,still)) if still else ""
    refs=[]
    if "references" in BY_ID[model].capabilities:
        refs=[reference(pid,x.sheet) for x in (*people(cut,shot),*things(cut,shot)) if x.sheet]
    task=clip(model,motion_prompt(cut,shot),seconds=shot.duration,seed=shot.seed,aspect=cut.aspect,start=start,refs=refs,
              negative=negative_text(cut,shot.negative),performance=cut.performance)
    return task|dict(_reason=reason)|(dict(_parent=Path(still).stem) if still else {})


def free_vram():
    now=gpu(0)
    return now["total"]-now["used"] if now else 0


def stop_comfy():
    """Two engines never share the card."""
    try:
        from video_forge import studio_comfy
        studio_comfy.stop()
    except ImportError:
        pass
    except Exception as exc:
        # The memory check that follows gives the user a clear message when this mattered.
        logger.warning("The ComfyUI engine did not stop: %s",exc)


def ready_engine(name,models):
    """Everything that can go wrong before minutes of loading. Returns the engine's batch function."""
    if name=="comfyui":
        try:
            from video_forge import studio_comfy
        except ImportError:
            raise ValueError("The ComfyUI engine is not installed. Choose another model.") from None
        if problem:=studio_comfy.ready():
            raise ValueError(problem)
        release()
        if enough_memory(models):
            # The engine itself may still hold the last model.
            stop_comfy()
            time.sleep(1)
        batch=studio_comfy.run_batch
    else:
        engine=get_wangp_service()
        for model in models:
            engine.ensure_model_ready(model,usage_label=BY_ID[model].kind if model in BY_ID else "image")
        stop_comfy()
        release()
        batch=engine.run_batch
    if problem:=enough_memory(models):
        raise ValueError(problem)
    return batch


def careful(pid):
    """Projects set to Low VRAM never keep a whole model on the card."""
    from video_forge.studio_store import read
    try:
        return read(pid)["cut"].get("performance")=="low_vram"
    except KeyError:
        return False


def wan_batch(pid,tasks,work,on_step,on_asset,poll):
    """Generate many tasks with one model load per engine. Returns errors by task index."""
    from video_forge.studio_catalog import accepted
    groups={}
    for i,task in enumerate(tasks):
        model=task["model_type"]
        if not accepted(model):
            raise ValueError(f"Accept the licence of {BY_ID[model].name} in Models first.")
        groups.setdefault(BY_ID[model].engine if model in BY_ID else "wan2gp",[]).append(i)
    enough_disk()
    errors={}
    for name,indexes in groups.items():
        try:
            batch=ready_engine(name,list(dict.fromkeys(tasks[i]["model_type"] for i in indexes)))
        except (ValueError,RuntimeError) as exc:
            if len(groups)==1:
                raise
            # The other engine can still do its part.
            errors|={i:str(exc)[:240] for i in indexes}
            continue
        folder=work if len(groups)==1 else work/name
        try:
            errors|=engine_batch(pid,name,batch,tasks,indexes,folder,on_step,on_asset,poll)
        except RuntimeError as exc:
            if len(groups)==1:
                raise
            errors|={i:str(exc)[:240] for i in indexes}
    return errors


def engine_batch(pid,name,batch,tasks,indexes,work,on_step,on_asset,poll):
    """Run one engine until every task is finished or has failed. Heat and one crash are survived."""
    left,errors=list(indexes),{}
    turn=crashes=hot=0
    images=all(tasks[i].get("image_mode") for i in indexes)
    # Keeping the image model resident nearly halves the time per picture but needs about 10 GB.
    profile="3" if images and not careful(pid) and free_vram()>11500 else "4"
    while left:
        cool(poll)
        folder=work if not turn else work/f"again{turn}"
        folder.mkdir(parents=True,exist_ok=True)
        turn+=1
        now=list(left)
        clean=[{k:v for k,v in tasks[i].items() if not k.startswith("_")} for i in now]
        saved=set()
        tail=[]
        with Watch() as watch:
            mark=[time.monotonic()]
            def finished(k,path):  # noqa: B023
                task,done=tasks[now[k]],time.monotonic()
                receipt=dict(provider="ComfyUI" if name=="comfyui" else "Wan2GP",model=task["model_type"],settings=clean[k],
                             profile=profile,seconds=round(done-mark[0],2),cost_credits=0,
                             reason=task.get("_reason",""),parent=task.get("_parent",""),name=task.get("_name",""),**watch.take())
                kind="audio" if Path(path).suffix.lower() in (".wav",".mp3",".m4a",".flac") else "visual"
                saved.add(now[k])
                try:
                    key=import_asset(pid,path,kind,receipt)
                except (ValueError,RuntimeError,subprocess.CalledProcessError) as exc:
                    # One unreadable file must not cost the rest of the batch.
                    logger.warning("A finished file could not be read: %s",exc)
                    errors[now[k]]="The engine wrote a file that cannot be read. Try again."
                    return
                mark[0]=time.monotonic()
                on_asset(now[k],key)
            def tick():
                poll()
                if watch.hot>1:
                    raise Overheated()
            try:
                _,failed,tail=batch(clean,folder,profile=profile,on_step=lambda k,n,m:on_step(now[k],n,m),on_file=finished,on_poll=tick)
            except InterruptedError:
                raise
            except Overheated:
                left=[i for i in now if i not in saved]
                hot=0 if saved else hot+1
                if hot>3:
                    raise ValueError("The graphics card gets too hot before one file is finished. Check its fans, or choose the Low VRAM preset.") from None
                continue
            except (RuntimeError,OSError,httpx.HTTPError) as exc:
                left=[i for i in now if i not in saved]
                crashes+=1
                if crashes>1:
                    if len(left)==len(indexes):
                        raise RuntimeError(f"The engine stopped twice. {exc}"[:280]) from exc
                    return errors|{i:f"The engine stopped twice. {exc}"[:240] for i in left}
                logger.warning("Engine %s stopped, starting it once more: %s",name,exc)
                tell("The engine stopped. Starting it once more.")
                continue
        (folder/"engine.log").write_text("\n".join(map(str,tail)),encoding="utf8")
        failed={now[k]:message for k,message in failed.items() if now[k] not in saved}
        lost=[i for i,message in failed.items() if message==NO_FILE]
        errors|={i:message for i,message in failed.items() if i not in lost}
        if lost and not crashes:
            # The process ended in the middle of the list, usually after running out of memory.
            crashes+=1
            tell("The engine stopped early. Starting it once more.")
            left=lost
            continue
        errors|={i:NO_FILE for i in lost}
        left=[]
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


