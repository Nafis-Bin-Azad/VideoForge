"""The second local engine: VideoForge's own ComfyUI for FLUX 3 Klein, LTX 2.5 and MiniMax H3.

It lives in its own folder with its own Python, listens on this computer only, and runs only while the queue needs it.
Same contract as WanGPService.run_batch, so the rest of the studio does not care which engine drew something."""
import atexit
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
import psutil

from video_forge.child_process import tie
from video_forge.services.wangp_service import NO_FILE
from video_forge.studio_models import BY_ID
from video_forge.studio_store import ROOT, uid

HOME=Path(os.environ.get("VIDEOFORGE_COMFY","C:/AI/VideoForgeStudio/engines/ComfyUI"))
# Weights another local app already has are read from there, never copied.
SHARED=[Path(p) for p in os.environ.get("VIDEOFORGE_SHARED_MODELS","C:/AI/LocalVideoStudio/models").split(os.pathsep) if p]
KINDS=("diffusion_models","text_encoders","vae","loras","upscale_models")
STEP=re.compile(r"(\d+)/(\d+) \[")
LTX_SIGMAS="1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"
START_LIMIT=240
TASK_LIMIT=1800
lock=threading.RLock()
engine={"process":None,"url":"","log":[],"step":None}


def python():
    return HOME/".venv/Scripts/python.exe"


def work():
    return ROOT/"cache/comfy"


def folder():
    """Where new downloads for this engine go."""
    return HOME/"models"


def find(file):
    """Path of an installed weight file, or None. The size has to match, so half a download never counts."""
    for base in (folder(),*SHARED):
        path=base/file.name
        try:
            if path.stat().st_size==file.bytes:
                return path
        except OSError:
            continue
    return None


def has(file):
    return find(file) is not None


def ready():
    if not (HOME/"main.py").is_file() or not python().is_file():
        return "The ComfyUI engine is not installed. See docs/models.md for the one-time setup."
    return ""


def model_paths():
    """ComfyUI reads the shared folders through this file."""
    path=work()/"model_paths.yaml"
    text=""
    for i,base in enumerate(p for p in SHARED if p.is_dir()):
        text+=f"shared{i}:\n  base_path: {json.dumps(base.as_posix())}\n"+"".join(f"  {k}: {k}/\n" for k in KINDS)
    path.write_text(text or "{}\n",encoding="utf8")
    return path


def clear_orphan():
    """After a crash the engine may still hold the card. Only a process running from our own folder is ever stopped,
    and only when the server that started it is gone."""
    note=work()/"engine.pid"
    try:
        process=psutil.Process(int(note.read_text()))
        if process.parent() and process.parent().pid!=os.getpid():
            return
        if any(str(HOME/"main.py").lower()==a.lower() for a in process.cmdline()):
            end(process)
    except (OSError,ValueError,psutil.Error):
        pass
    note.unlink(missing_ok=True)


def end(process):
    try:
        family=[*process.children(recursive=True),process]
    except psutil.Error:
        return
    for p in family:
        try:
            p.kill()
        except psutil.Error:
            continue
    psutil.wait_procs(family,timeout=15)


def running():
    process=engine["process"]
    return process is not None and process.poll() is None


def stop():
    """Cheap and safe when nothing runs."""
    with lock:
        process,engine["process"]=engine["process"],None
        if process is not None:
            end(psutil.Process(process.pid)) if process.poll() is None else None
            (work()/"engine.pid").unlink(missing_ok=True)


atexit.register(stop)


def listen(process):
    """Progress bars end in carriage returns, so read pieces instead of lines."""
    piece=b""
    while chunk:=process.stdout.read1(4096):
        *done,piece=re.split(rb"[\r\n]+",piece+chunk)
        for raw in done:
            line=raw.decode("utf8","replace").strip()
            if not line:
                continue
            if step:=STEP.search(line):
                engine["step"]=(int(step[1]),int(step[2]))
            else:
                engine["log"]=[*engine["log"][-79:],line[:400]]


def start(poll=None):
    with lock:
        if running():
            return
        if problem:=ready():
            raise RuntimeError(problem)
        for name in ("in","out","temp","user"):
            (work()/name).mkdir(parents=True,exist_ok=True)
        clear_orphan()
        with socket.socket() as s:
            s.bind(("127.0.0.1",0))
            port=s.getsockname()[1]
        main=HOME/"main.py"
        engine.update(log=[],step=None,url=f"http://127.0.0.1:{port}")
        process=subprocess.Popen(
            [str(python()),"-s",str(main),"--listen","127.0.0.1","--port",str(port),"--disable-auto-launch","--offline",
             "--disable-all-custom-nodes","--extra-model-paths-config",str(model_paths()),"--input-directory",str(work()/"in"),
             "--output-directory",str(work()/"out"),"--temp-directory",str(work()/"temp"),"--user-directory",str(work()/"user"),
             "--database-url","sqlite:///:memory:"],
            cwd=HOME,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
            env=os.environ|{"PYTHONIOENCODING":"utf-8","HF_HUB_OFFLINE":"1","DO_NOT_TRACK":"1"},
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        engine["process"]=tie(process)
        (work()/"engine.pid").write_text(str(process.pid))
        threading.Thread(target=listen,args=(process,),daemon=True).start()
        limit=time.monotonic()+START_LIMIT
        try:
            while True:
                if poll:
                    poll()
                if process.poll() is not None:
                    raise RuntimeError("ComfyUI stopped while starting: "+" ".join(engine["log"][-3:])[-300:])
                try:
                    if httpx.get(engine["url"]+"/system_stats",timeout=3,trust_env=False).status_code==200:
                        return
                except httpx.HTTPError:
                    pass
                if time.monotonic()>limit:
                    raise RuntimeError("ComfyUI did not start in time")
                time.sleep(.4)
        except BaseException:
            stop()
            raise


def bring(path):
    """ComfyUI only opens pictures from its input folder."""
    source=Path(path)
    name=uid()+source.suffix.lower()
    shutil.copyfile(source,work()/"in"/name)
    return name


class Graph(dict):
    def add(self,kind,**inputs):
        key=str(len(self)+1)
        self[key]=dict(class_type=kind,inputs=inputs)
        return key

    def picture(self,path):
        return [self.add("LoadImage",image=bring(path)),0]


def weights(model):
    names={}
    for f in BY_ID[model].files:
        kind,name=f.name.split("/",1)
        names.setdefault(kind,[]).append(name)
    return names


def flux3(task):
    g,w=Graph(),weights("flux3_klein")
    width,height=map(int,task["resolution"].split("x"))
    unet=g.add("UNETLoader",unet_name=w["diffusion_models"][0],weight_dtype="default")
    clip=g.add("CLIPLoader",clip_name=w["text_encoders"][0],type="flux3",device="default")
    vae=g.add("VAELoader",vae_name=w["vae"][0])
    positive=[g.add("CLIPTextEncode",clip=[clip,0],text=task["prompt"]),0]
    negative=[g.add("ConditioningZeroOut",conditioning=positive),0]
    refs=task.get("image_refs") or ([task["image_start"]] if task.get("image_start") else [])
    if refs:
        # The first is often the picture being changed, so it keeps its full detail. Long lists share the budget.
        inputs={f"images.image{i}":g.picture(p) for i,p in enumerate(refs)}
        node=g.add("ReferenceMultiLatent",positive=positive,negative=negative,vae=[vae,0],resolution="resize",
                   **{"resolution.megapixels":1.0 if len(refs)<3 else .6},**inputs)
        positive,negative=[node,0],[node,1]
    latent=g.add("EmptyFlux2LatentImage",width=width,height=height,batch_size=1)
    sampled=g.add("KSampler",model=[unet,0],seed=int(task["seed"]),steps=int(task.get("num_inference_steps") or 16),cfg=1.0,
                  sampler_name="euler",scheduler="simple",positive=positive,negative=negative,latent_image=[latent,0],denoise=1.0)
    image=g.add("VAEDecode",samples=[sampled,0],vae=[vae,0])
    g.add("SaveImage",images=[image,0],filename_prefix=task["output_filename"])
    return g


def film(g,images,task):
    video=g.add("CreateVideo",images=images,fps=float(task.get("force_fps") or 24))
    g.add("SaveVideo",video=[video,0],filename_prefix=task["output_filename"],format="mp4",codec="h264")
    return g


def ltx25(task):
    g,w=Graph(),weights("ltx25")
    width,height=map(int,task["resolution"].split("x"))
    unet=g.add("UNETLoader",unet_name=w["diffusion_models"][0],weight_dtype="default")
    clip=g.add("CLIPLoader",clip_name=w["text_encoders"][0],type="ltxv",device="default")
    vae=g.add("VAELoader",vae_name=w["vae"][0])
    positive=[g.add("CLIPTextEncode",clip=[clip,0],text=task["prompt"]),0]
    negative=[g.add("CLIPTextEncode",clip=[clip,0],text=task.get("negative_prompt") or "photo, blurry, flicker, writing"),0]
    latent=[g.add("EmptyLTXVLatentVideo",width=width,height=height,length=int(task["video_length"]),batch_size=1),0]
    if task.get("image_start"):
        latent=[g.add("LTXVImgToVideoInplace",vae=[vae,0],image=g.picture(task["image_start"]),latent=latent,strength=1.0,bypass=False),0]
    if task.get("image_end"):
        guide=g.add("LTXVAddGuide",positive=positive,negative=negative,vae=[vae,0],latent=latent,image=g.picture(task["image_end"]),
                    frame_idx=-1,strength=1.0)
        positive,negative,latent=[guide,0],[guide,1],[guide,2]
    cond=g.add("LTXVConditioning",positive=positive,negative=negative,frame_rate=float(task.get("force_fps") or 24))
    guider=g.add("CFGGuider",model=[unet,0],positive=[cond,0],negative=[cond,1],cfg=1.0)
    sampled=g.add("SamplerCustomAdvanced",noise=[g.add("RandomNoise",noise_seed=int(task["seed"])),0],guider=[guider,0],
                  sampler=[g.add("KSamplerSelect",sampler_name="euler_ancestral"),0],
                  sigmas=[g.add("ManualSigmas",sigmas=LTX_SIGMAS),0],latent_image=latent)
    out=[sampled,0]
    if task.get("image_end"):
        # The end picture was added as extra frames behind the clip.
        out=[g.add("LTXVCropGuides",positive=[cond,0],negative=[cond,1],latent=out),2]
    images=g.add("VAEDecodeTiled",samples=out,vae=[vae,0],tile_size=512,overlap=64,temporal_size=64,temporal_overlap=16)
    return film(g,[images,0],task)


def h3(task):
    g,w=Graph(),weights(task["model_type"])
    width,height=map(int,task["resolution"].split("x"))
    unet=g.add("UNETLoader",unet_name=w["diffusion_models"][0],weight_dtype="default")
    clip=g.add("CLIPLoader",clip_name=w["text_encoders"][0],type="minimax",device="default")
    vae=g.add("VAELoader",vae_name=w["vae"][0])
    common=dict(clip=[clip,0],vae=[vae,0],prompt=task["prompt"],width=width,height=height,length=int(task["video_length"]))
    if task["model_type"]=="minimax_h3_ref":
        sound=g.add("VAELoader",vae_name=w["vae"][1])
        refs={f"ref_images.ref_image_{i}":g.picture(p) for i,p in enumerate((task.get("image_refs") or [])[:9])}
        cond=g.add("MiniMaxH3ReferenceToVideo",audio_vae=[sound,0],ref_image_size="match",**common,**refs)
    else:
        ends={k:g.picture(task[v]) for k,v in (("first_frame","image_start"),("last_frame","image_end")) if task.get(v)}
        cond=g.add("MiniMaxH3ImageToVideo",**common,**ends)
    model=g.add("LoraLoaderModelOnly",model=[unet,0],lora_name=w["loras"][0],strength_model=1.0)
    model=g.add("MiniMaxH3SigmaShift",model=[model,0],shift_video=12.0,shift_audio=3.0)
    sampled=g.add("KSampler",model=[model,0],seed=int(task["seed"]),steps=int(task.get("num_inference_steps") or BY_ID[task["model_type"]].steps),
                  cfg=1.0,sampler_name="euler",scheduler="simple",positive=[cond,0],negative=[cond,0],latent_image=[cond,1],denoise=1.0)
    images=g.add("VAEDecode",samples=[sampled,0],vae=[vae,0])
    return film(g,[images,0],task)


GRAPHS={"flux3_klein":flux3,"ltx25":ltx25,"minimax_h3":h3,"minimax_h3_ref":h3}


def refusal(reply):
    """ComfyUI explains a rejected graph per node. Keep the first useful sentence."""
    try:
        data=reply.json()
        for node in (data.get("node_errors") or {}).values():
            for e in node.get("errors",[]):
                return f"{node.get('class_type','')}: {e.get('message','')} {e.get('details','')}".strip()[:300]
        return str(data["error"].get("message",data["error"]))[:300]
    except (ValueError,KeyError,AttributeError):
        return f"ComfyUI answered {reply.status_code}"


def failure(status):
    for kind,data in status.get("messages",[]):
        if kind=="execution_error":
            text=str(data.get("exception_message","")).strip()
            if "out of memory" in text.lower() or "OutOfMemory" in str(data.get("exception_type","")):
                return "The graphics card ran out of memory. Choose a smaller size or a shorter clip."
            return f"{data.get('node_type','')}: {text}"[:300]
    return NO_FILE


def result(record):
    for output in record.get("outputs",{}).values():
        for items in output.values():
            for item in items if isinstance(items,list) else ():
                if isinstance(item,dict) and item.get("type")=="output" and item.get("filename"):
                    return work()/"out"/item.get("subfolder","")/item["filename"]
    return None


def one(http,index,task,on_step,on_poll):
    """Run one task. Returns (path, error). A dead engine raises ConnectionError."""
    graph=GRAPHS[task["model_type"]](task)
    engine["step"]=None
    reply=http.post("/prompt",json=dict(prompt=graph,client_id="videoforge"))
    if reply.status_code!=200:
        return None,refusal(reply)
    key,seen=reply.json()["prompt_id"],None
    limit=time.monotonic()+TASK_LIMIT
    while True:
        if on_poll:
            on_poll()
        if not running():
            raise ConnectionError("ComfyUI stopped")
        if engine["step"]!=seen and engine["step"]:
            seen=engine["step"]
            if on_step:
                on_step(index,*seen)
        record=http.get(f"/history/{key}").json().get(key)
        if record:
            path=result(record)
            if path and path.is_file():
                return path,""
            return None,failure(record.get("status",{}))
        if time.monotonic()>limit:
            raise ConnectionError("ComfyUI took too long")
        time.sleep(.25)


def run_batch(tasks,output_dir,*,on_step=None,on_file=None,on_poll=None,profile=""):
    """Returns (done, errors, log tail). The models stay loaded between tasks and until stop()."""
    output_dir=Path(output_dir)
    output_dir.mkdir(parents=True,exist_ok=True)
    if len({t["output_filename"] for t in tasks})!=len(tasks):
        raise ValueError("Batch tasks need unique output filenames")
    done,errors={},{}
    start(on_poll)
    try:
        with httpx.Client(base_url=engine["url"],timeout=60,trust_env=False) as http:
            for index,task in enumerate(tasks):
                try:
                    path,error=one(http,index,task,on_step,on_poll)
                except (ConnectionError,httpx.TransportError):
                    # The caller restarts the engine once for everything that has this text.
                    errors.update({i:NO_FILE for i in range(index,len(tasks))})
                    stop()
                    break
                if error:
                    errors[index]=error
                    continue
                target=output_dir/(task["output_filename"]+path.suffix)
                shutil.move(path,target)
                done[index]=target
                if on_file:
                    on_file(index,target)
    except BaseException:
        stop()
        raise
    finally:
        for left in (work()/"in").glob("*.*"):
            left.unlink(missing_ok=True)
    return done,errors,engine["log"][-40:]
