"""Models, engines, install, benchmark, standalone jobs and the asset list. Every engine and download here is a stand-in."""
import hashlib
import json
import sys
import time
import types
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

import video_forge
from video_forge import studio_catalog as catalog, studio_jobs as jobs, studio_models as models, studio_providers as providers
from video_forge import studio_settings as settings, studio_store as store, studio_tools as tools, studio_writers as writers
from video_forge.app import create_app
from video_forge.config import get_settings
from video_forge.core.models.base import Base
from video_forge.services.wangp_service import NO_FILE, WanGPService
from video_forge.studio_store import Character, Cut, Shot

READY={"flux2_klein_4b","z_image","z_image_base","z_image_control2_1","ltx2_22B_distilled_gguf_q4_k_m","kokoro"}
CARD=dict(name="Test card",used=1000,total=16303,temperature=40)


class Engine:
    """Both engines have the same contract, so one stand-in is enough."""
    def __init__(self,folder):
        self.folder,self.calls,self.plan,self.stopped=folder,[],[],0
        self.files=set()
        self.problem=""
        self.picture=folder/"picture.png"
        Image.new("RGB",(64,36),"teal").save(self.picture)

    def ensure_model_ready(self,model,usage_label):
        self.calls.append(("ready",model))

    def run_batch(self,tasks,work,*,profile="4",on_step=None,on_file=None,on_poll=None):
        self.calls.append(("batch",[t["model_type"] for t in tasks],profile))
        assert not any(k.startswith("_") for t in tasks for k in t)
        step=self.plan.pop(0) if self.plan else None
        if step:
            return step(self,tasks,on_file,on_poll)
        for i,_ in enumerate(tasks):
            on_poll()
            on_step(i,1,4)
            on_file(i,self.picture)
        return {},{},["ok"]

    def batches(self):
        return [c[1:] for c in self.calls if c[0]=="batch"]

    def ready(self):
        return self.problem

    def has(self,file):
        return file.name in self.files

    def model_folder(self):
        return self.folder

    def stop(self):
        self.stopped+=1


@pytest.fixture
def studio(tmp_path,monkeypatch):
    monkeypatch.setattr(get_settings().storage,"db_path",str(tmp_path/"db.sqlite"))
    monkeypatch.setattr(store,"ROOT",tmp_path)
    monkeypatch.setattr(store,"MEDIA",tmp_path/"media")
    monkeypatch.setattr(jobs,"ROOT",tmp_path)
    monkeypatch.setattr(providers,"ROOT",tmp_path)
    monkeypatch.setattr(providers,"gpu",lambda age=2:dict(CARD))
    monkeypatch.setattr(providers,"release",lambda:None)
    monkeypatch.setattr(providers,"enough_disk",lambda *a:None)
    monkeypatch.setattr(providers,"tell",lambda m:None)
    monkeypatch.setattr(catalog,"usable",lambda:set(READY))
    wan,comfy=Engine(tmp_path),Engine(tmp_path)
    monkeypatch.setattr(providers,"get_wangp_service",lambda:wan)
    module=types.SimpleNamespace(run_batch=comfy.run_batch,ready=comfy.ready,has=comfy.has,stop=comfy.stop,folder=lambda:tmp_path/"comfy")
    monkeypatch.setitem(sys.modules,"video_forge.studio_comfy",module)
    monkeypatch.setattr(video_forge,"studio_comfy",module,raising=False)
    catalog.forget()
    Base.metadata.create_all(store.engine())
    jobs.recover()
    client=TestClient(create_app(),base_url="http://127.0.0.1:8003/api/studio")
    yield types.SimpleNamespace(client=client,wan=wan,comfy=comfy,folder=tmp_path)
    catalog.forget()


def turn():
    """One turn of the worker."""
    row=jobs.next_job()
    try:
        jobs.finish(row["id"],"completed","Complete",jobs.execute(row))
    except InterruptedError:
        jobs.finish(row["id"],"paused","Paused")
    except Exception as exc:
        jobs.finish(row["id"],"failed",jobs.plain(exc))
    return jobs.view(jobs.get(row["id"]))


def draw(studio,tasks,poll=lambda:None):
    """wan_batch with everything recorded."""
    made=[]
    errors=providers.wan_batch("a"*32,tasks,studio.folder/"work"/store.uid(),lambda *a:None,lambda i,key:made.append((i,key)),poll)
    return made,errors


def task(model="flux2_klein_4b",**more):
    return dict(model_type=model,prompt="x",seed=1,resolution="64x64",output_filename=store.uid(),image_mode=1)|more


def source(pid,key):
    return json.loads(store.media(pid,key).with_suffix(".json").read_text(encoding="utf8"))["source"]


# Choosing a model

def test_model_choice_order_and_reasons(studio):
    pid="a"*32
    cut=Cut(title="T",shots=[Shot(line="A stone")])
    shot=cut.shots[0]
    found=providers.image_task(pid,cut,shot)
    assert found["model_type"]=="flux2_klein_4b" and found["_reason"] and found["resolution"]=="1344x768"
    cut.performance="draft"
    assert providers.image_task(pid,cut,shot)["resolution"]=="1024x576"
    cut.image_size="1536x864"
    assert providers.image_task(pid,cut,shot)["resolution"]=="1536x864"
    cut.aspect="9:16"
    assert providers.image_task(pid,cut,shot)["resolution"]=="864x1536"
    cut.image_model="z_image"
    found=providers.image_task(pid,cut,shot)
    assert (found["model_type"],found["_reason"],found["num_inference_steps"])==("z_image","Your choice",8)
    shot.image_model="z_image_base"
    shot.negative="blue sky"
    cut.style_bible.avoid="gradients"
    found=providers.image_task(pid,cut,shot)
    assert found["model_type"]=="z_image_base" and found["negative_prompt"]=="blue sky, gradients"
    shot.image_model="flux3_klein"
    with pytest.raises(ValueError,match="not ready"):
        providers.image_task(pid,cut,shot)


def test_a_model_is_never_swapped_without_saying_so(studio,tmp_path):
    pid=store.save(Cut(title="T"))["id"]
    key=providers.import_asset(pid,studio.wan.picture,"visual")
    ori=Character(name="Ori",look="red scarf",sheet=key)
    cut=Cut(title="T",cast=[ori],image_model="z_image",shots=[Shot(line="Ori waits",cast=[ori.id])])
    shot=cut.shots[0]
    found=providers.image_task(pid,cut,shot)
    assert found["model_type"]=="z_image" and "image_refs" not in found
    assert "red scarf" in found["prompt"] and "described in words" in found["_reason"]
    shot.reference=key
    found=providers.image_task(pid,cut,shot)
    assert found["model_type"]=="flux2_klein_4b" and "Z-Image Turbo cannot follow a guide picture" in found["_reason"]
    shot.image_model="z_image"
    with pytest.raises(ValueError,match="cannot follow a guide picture"):
        providers.image_task(pid,cut,shot)
    shot.image_model=shot.reference=""
    cut.image_model="z_image_control2_1"
    found=providers.image_task(pid,cut,shot)
    assert found["model_type"]=="flux2_klein_4b" and "needs a guide picture" in found["_reason"]
    shot.visual=key
    cut.image_model="z_image"
    found=providers.image_task(pid,cut,shot,"make it night")
    assert found["model_type"]=="flux2_klein_4b" and "cannot change a finished picture" in found["_reason"]
    assert found["image_refs"][0]==str(store.media(pid,key)) and found["_parent"]==Path(key).stem


def test_references_elements_and_limits(studio):
    pid=store.save(Cut(title="T"))["id"]
    keys=[providers.import_asset(pid,studio.wan.picture,"visual") for _ in range(6)]
    cast=[Character(name=n,hair="black hair",clothing="red coat",sheet=k) for n,k in zip(("Ori","Una","Pim"),keys)]
    cave=store.Element(kind="place",name="Cave",look="low and wide",sheet=keys[3])
    cut=Cut(title="T",cast=cast,elements=[cave],style_bible=dict(line="thick ink",palette=["ochre","teal"],lighting="warm fire light"),
            shots=[Shot(line="x",prompt="Ori and Una sit in the Cave",cast=[c.id for c in cast[:2]],elements=[cave.id],references=[keys[4]])])
    shot=cut.shots[0]
    found=providers.image_task(pid,cut,shot)
    assert [Path(p).stem for p in found["image_refs"]]==[Path(k).stem for k in (keys[0],keys[1],keys[3],keys[4])]
    for part in ("the character from image 1 (hair: black hair. wears red coat)","the place from image 3 (low and wide)","Use image 4",
                 "Lines: thick ink.","Colours: ochre, teal.","Light: warm fire light."):
        assert part in found["prompt"],part
    cut.cast[0].views=[store.View(asset=keys[5],view="side")]
    shot.prompt="Ori walks to the left"
    assert Path(providers.image_task(pid,cut,shot)["image_refs"][0]).stem==Path(keys[5]).stem
    shot.prompt="Ori and Una sit in the Cave"
    # The guide stays when there are too many references, and the ones left out are described.
    shot.reference=keys[5]
    found=providers.image_task(pid,cut,shot)
    assert len(found["image_refs"])==4 and found["image_refs"][-1]==str(store.media(pid,keys[5]))
    assert "Follow the composition of image 4" in found["prompt"] and "Only the first 4" in found["_reason"]


def test_flux3_gets_a_complete_description(studio,monkeypatch):
    monkeypatch.setattr(catalog,"usable",lambda:READY|{"flux3_klein"})
    pid=store.save(Cut(title="T"))["id"]
    key=providers.import_asset(pid,studio.wan.picture,"visual")
    ori=Character(name="Ori",look="red scarf",sheet=key)
    cut=Cut(title="T",cast=[ori],shots=[Shot(line="x",prompt="Ori holds a lamp",cast=[ori.id],important=True,negative="rain")])
    found=providers.image_task(pid,cut,cut.shots[0])
    text_=found["prompt"]
    assert found["model_type"]=="flux3_klein" and found["num_inference_steps"]==16 and found["_reason"]=="Important picture"
    assert "video_prompt_type" not in found and "negative_prompt" not in found
    for part in ("the character from image 1 (red scarf) holds a lamp","Image 1 is the reference sheet of Ori","composition fills a wide","The light is",
                 "The colours are","Not in the picture","rain","exactly one character"):
        assert part in text_,part
    assert len(text_.split())>120 and text_==providers.image_task(pid,cut,cut.shots[0])["prompt"]
    cut.shots[0].visual=key
    cut.shots[0].image_model="flux3_klein"
    edited=providers.image_task(pid,cut,cut.shots[0],"Make it night")["prompt"]
    assert "The one change: Make it night" in edited and "Image 2 is the reference sheet of Ori" in edited


def test_still_task(studio):
    cut=Cut(title="T",style="Ink")
    found=providers.still_task(cut,"A tree",seed=7)
    assert found["seed"]==7 and found["resolution"]=="1344x768" and found["prompt"].startswith("Ink") and found["_reason"]
    assert providers.still_task(cut,"A tree",size="1024x1024")["resolution"]=="1024x1024"
    assert providers.still_task(cut,"A tree",aspect="1:1")["resolution"]=="1008x1008"
    found=providers.still_task(cut,"Make it blue",refs=[studio.wan.picture],edit=True)
    assert found["video_prompt_type"]=="KI" and found["image_refs"]==[str(studio.wan.picture)] and "image 1" in found["prompt"]
    with pytest.raises(ValueError,match="picture to change"):
        providers.still_task(cut,"Make it blue",edit=True)


def test_clip_lengths_and_sizes_follow_the_model(studio,monkeypatch):
    for seconds in (.5,2,4.3,7,10,40):
        a,b=providers.clip_frames("ltx25",seconds),providers.clip_frames("minimax_h3",seconds)
        assert a%8==1 and 17<=a<=241 and (b-5)%17==0 and 107<=b<=243
    assert providers.clip_frames("minimax_h3",5)==124
    for aspect in providers.SHAPES:
        for model,step in (("ltx25",32),("minimax_h3",16),("ltx2_22B_distilled_gguf_q4_k_m",32)):
            w,h=map(int,providers.clip_size(model,aspect).split("x"))
            assert w%step==0 and h%step==0
    assert providers.clip_size("minimax_h3","16:9")=="896x512" and providers.clip_size("ltx25","9:16")=="576x1024"
    cut=Cut(title="T",shots=[Shot(line="A",prompt="A tree",video_prompt="Leaves move",duration=4)])
    found=providers.video_task("a"*32,cut,cut.shots[0])
    assert "Leaves move" in found["prompt"] and "A tree" not in found["prompt"] and found["model_type"]=="ltx2_22B_distilled_gguf_q4_k_m"
    with pytest.raises(ValueError,match="end on a given picture"):
        providers.pick_video("",end=True)
    monkeypatch.setattr(catalog,"usable",lambda:READY|{"ltx25"})
    assert providers.pick_video("",end=True)[0]=="ltx25"
    with pytest.raises(ValueError,match="cannot end"):
        providers.pick_video("ltx2_22B_distilled_gguf_q4_k_m",end=True)


# Engines

def test_batches_are_split_by_engine_and_receipts_name_it(studio,monkeypatch):
    monkeypatch.setattr(catalog,"accepted",lambda m:True)
    order=[task("flux3_klein",_reason="Important picture"),task(_reason="Fast"),task("flux3_klein")]
    made,errors=draw(studio,order)
    assert not errors and sorted(i for i,_ in made)==[0,1,2]
    assert studio.comfy.batches()[0][0]==["flux3_klein"]*2 and studio.wan.batches()[0][0]==["flux2_klein_4b"]
    # The ComfyUI engine gives its memory back before Wan2GP starts.
    assert studio.comfy.stopped==1
    receipts={i:source("a"*32,key) for i,key in made}
    assert [receipts[i]["provider"] for i in range(3)]==["ComfyUI","Wan2GP","ComfyUI"]
    one=receipts[0]
    assert one["reason"]=="Important picture" and one["model"]=="flux3_klein" and one["seconds"]>=0
    assert one["peak_gpu_mib"]==1000 and one["temperature"]==40 and "_reason" not in one["settings"]
    studio.comfy.problem="ComfyUI is missing"
    made,errors=draw(studio,order)
    assert [i for i,_ in made]==[1] and errors=={0:"ComfyUI is missing",2:"ComfyUI is missing"}
    with pytest.raises(ValueError,match="missing"):
        draw(studio,order[:1])


def test_licence_memory_and_disk_are_checked_first(studio,monkeypatch):
    with pytest.raises(ValueError,match="Accept the licence"):
        draw(studio,[task("flux3_klein")])
    monkeypatch.setattr(providers,"gpu",lambda age=2:CARD|dict(used=13000))
    with pytest.raises(ValueError,match="Close other programs"):
        draw(studio,[task()])
    monkeypatch.undo()
    with pytest.raises(ValueError,match="are needed"):
        providers.enough_disk(Path.cwd(),2**60)
    assert not studio.wan.batches()


def test_one_crash_is_survived_and_finished_files_are_kept(studio):
    def crash(engine,tasks,on_file,on_poll):
        on_file(0,engine.picture)
        raise RuntimeError("engine gone")
    def early(engine,tasks,on_file,on_poll):
        on_file(0,engine.picture)
        return {},{1:NO_FILE,2:"refused"},["Traceback"]
    studio.wan.plan=[crash]
    made,errors=draw(studio,[task(),task(),task()])
    assert sorted(i for i,_ in made)==[0,1,2] and not errors and [len(b[0]) for b in studio.wan.batches()]==[3,2]
    studio.wan.calls.clear()
    studio.wan.plan=[early]
    made,errors=draw(studio,[task(),task(),task()])
    assert sorted(i for i,_ in made)==[0,1] and errors=={2:"refused"} and [len(b[0]) for b in studio.wan.batches()]==[3,1]
    def dead(engine,tasks,on_file,on_poll):
        raise RuntimeError("engine gone")
    studio.wan.plan=[dead,dead]
    with pytest.raises(RuntimeError,match="stopped twice"):
        draw(studio,[task()])


def test_heat_stops_the_engine_until_the_card_is_cool(studio,monkeypatch):
    heat=[40]
    said=[]
    monkeypatch.setattr(providers,"gpu",lambda age=2:CARD|dict(temperature=heat[0]))
    monkeypatch.setattr(providers,"tell",said.append)
    def sleep(seconds):
        heat[0]-=3
    monkeypatch.setattr(providers,"time",types.SimpleNamespace(monotonic=time.monotonic,sleep=sleep))
    monkeypatch.setattr(providers.Watch,"loop",lambda self:None)
    def hot(engine,tasks,on_file,on_poll):
        on_file(0,engine.picture)
        heat[0]=91
        watch=[w for w in watches][-1]
        watch.sample()
        on_poll()               # one high reading may be a glitch
        watch.sample()
        on_poll()
        raise AssertionError("the engine was not stopped")
    watches=[]
    enter=providers.Watch.__enter__
    monkeypatch.setattr(providers.Watch,"__enter__",lambda self:(watches.append(self),enter(self))[1])
    studio.wan.plan=[hot]
    made,errors=draw(studio,[task(),task()])
    assert [i for i,_ in made]==[0,1] and not errors and heat[0]<78
    assert "91 °C" in said[0] and "78" in said[0] and "cooled" in said[-1]
    heat[0]=95
    def cancelled():
        raise InterruptedError()
    with pytest.raises(InterruptedError):
        providers.cool(cancelled)


def test_gpu_is_asked_at_most_every_two_seconds(monkeypatch):
    calls=[]
    monkeypatch.setattr(providers.subprocess,"check_output",lambda *a,**k:calls.append(1) or "Card, 512, 16303, 41\n")
    monkeypatch.setitem(providers.card,"at",float("-inf"))
    assert [providers.gpu() for _ in range(5)][-1]==dict(name="Card",used=512,total=16303,temperature=41) and len(calls)==1
    monkeypatch.setitem(providers.card,"at",float("-inf"))
    monkeypatch.setattr(providers.subprocess,"check_output",lambda *a,**k:"Card, [N/A], x\n")
    assert providers.gpu()=={}
    monkeypatch.setitem(providers.card,"at",float("-inf"))


def test_profile_is_passed_once(tmp_path,monkeypatch):
    service=WanGPService()
    seen=[]
    monkeypatch.setattr(service,"resolve_install_path",lambda:tmp_path)
    monkeypatch.setattr(service,"_require_launcher",lambda root:None)
    monkeypatch.setattr(service,"_build_wgp_command",lambda **k:["python","wgp.py","--attention","sdpa","--profile","4",*k["extra_args"]])
    monkeypatch.setattr(service,"_run_command",lambda command,**k:seen.append(command) or (0,[]))
    service.run_batch([task()],tmp_path/"o",profile="3")
    assert seen[0].count("--profile")==1 and seen[0][-1]=="3" and "--attention" in seen[0]


# Catalogue, licences, install

def test_catalog_lists_every_model(studio,monkeypatch):
    service=types.SimpleNamespace(model_folders=lambda:[studio.folder/"ckpts"],download_folder=lambda:studio.folder/"ckpts",forget_files=lambda:None,
        list_models=lambda:dict(all_models=[dict(model_type="z_image",installed=True),dict(model_type="z_image_base",installed=False,missing_requirements=["encoder"])]))
    monkeypatch.setattr(catalog,"get_wangp_service",lambda:service)
    small=models.File("small.bin",3)
    monkeypatch.setattr(catalog,"MODELS",[models.Model(**{**m.__dict__,"files":(small,)}) if m.id in ("z_image","z_image_base") else m for m in models.MODELS])
    (studio.folder/"ckpts").mkdir()
    (studio.folder/"ckpts/small.bin").write_bytes(b"abc")
    data=studio.client.get("catalog").json()
    rows={r["id"]:r for r in data["models"]}
    assert set(rows)=={m.id for m in models.MODELS}|{"higgsfield"} and rows["higgsfield"]["location"]=="cloud"
    assert rows["z_image"]["ready"] and rows["z_image"]["measured"] is None
    assert rows["z_image_base"]["installed"] and not rows["z_image_base"]["ready"] and "encoder" in rows["z_image_base"]["reason"]
    assert not rows["flux2_klein_4b"]["installed"] and rows["flux2_klein_4b"]["missing_bytes"]==rows["flux2_klein_4b"]["total_bytes"]
    assert data["gpu"]["temperature"]==40 and "balanced" in data["presets"]
    assert studio.client.get("hardware").json()["job"] is None


def test_licence_gate(studio):
    client=studio.client
    studio.comfy.files={f.name for f in models.BY_ID["flux3_klein"].files}
    assert not catalog.accepted("flux3_klein") and catalog.accepted("z_image")
    assert client.post("catalog/flux3_klein/install").status_code==409
    row=client.post("catalog/flux3_klein/license",json={"accept":True}).json()
    assert row["accepted"] and row["ready"] and catalog.accepted("flux3_klein")
    with store.session() as db:
        saved=db.execute(text("SELECT license,accepted FROM studio_licenses")).one()
    assert saved[0]=="FLUX Kommunity License 1.0" and saved[1].startswith("20")
    assert not client.post("catalog/flux3_klein/license",json={"accept":False}).json()["ready"]
    assert client.post("catalog/nothing/license",json={"accept":True}).status_code==404


class Host:
    """A download host with byte ranges that can break off in the middle."""
    def __init__(self,data,breaks=0,ranges=True):
        self.data,self.breaks,self.ranges,self.asked=data,breaks,ranges,[]

    def __call__(self,request):
        self.asked.append(request.headers.get("range"))
        start=int(request.headers["range"][6:-1]) if "range" in request.headers and self.ranges else 0
        rest=self.data[start:]
        def body():
            for i in range(0,len(rest),1000):
                if self.breaks and i>=2000:
                    self.breaks-=1
                    raise httpx.ReadError("gone")
                yield rest[i:i+1000]
        return httpx.Response(206 if start else 200,headers={"content-length":str(len(rest))},content=body())


def test_download_resumes_and_checks(studio,monkeypatch):
    monkeypatch.setattr(catalog,"CHUNK",1000)
    monkeypatch.setattr(catalog,"time",types.SimpleNamespace(monotonic=time.monotonic,sleep=lambda s:None))
    data=bytes(range(256))*40
    good=models.File("sub/model.bin",len(data),"owner/repo",sha256=hashlib.sha256(data).hexdigest())
    target=studio.folder/"d"/good.name
    host=Host(data,breaks=1)
    catalog.download(good,target,lambda n:None,lambda:None,httpx.MockTransport(host))
    assert target.read_bytes()==data and host.asked==[None,"bytes=2000-"] and not target.with_name("model.bin.part").exists()
    # A pause keeps the part, the next run goes on from there.
    target.unlink()
    def pause():
        if seen and seen[-1]>=3000:
            raise InterruptedError()
    seen=[]
    with pytest.raises(InterruptedError):
        catalog.download(good,target,seen.append,pause,httpx.MockTransport(Host(data)))
    assert target.with_name("model.bin.part").stat().st_size==3000 and not target.exists()
    host=Host(data)
    catalog.download(good,target,lambda n:None,lambda:None,httpx.MockTransport(host))
    assert host.asked==["bytes=3000-"] and target.read_bytes()==data
    # A host without ranges starts again, a wrong file never gets its final name.
    target.unlink()
    target.with_name("model.bin.part").write_bytes(b"x"*500)
    catalog.download(good,target,lambda n:None,lambda:None,httpx.MockTransport(Host(data,ranges=False)))
    assert target.read_bytes()==data
    target.unlink()
    with pytest.raises(ValueError,match="damaged"):
        catalog.download(good,target,lambda n:None,lambda:None,httpx.MockTransport(Host(data[::-1])))
    with pytest.raises(ValueError,match="different size"):
        catalog.download(good,target,lambda n:None,lambda:None,httpx.MockTransport(Host(data+b"x")))
    with pytest.raises(ValueError,match="no longer available"):
        catalog.download(good,target,lambda n:None,lambda:None,httpx.MockTransport(lambda r:httpx.Response(404)))
    assert not target.exists()


def test_install_job(studio,monkeypatch):
    client=studio.client
    folder=studio.folder/"comfy"
    model=models.Model("tiny","Tiny","1","image","comfyui",models.APACHE,("text to image",),
                       (models.File("vae/a.bin",10,"o/r"),models.File("b.bin",5,"o/r")))
    monkeypatch.setitem(models.BY_ID,"tiny",model)
    monkeypatch.setattr(catalog,"MODELS",[*models.MODELS,model])
    monkeypatch.setattr(sys.modules["video_forge.studio_comfy"],"has",lambda f:(folder/f.name).is_file())
    fetched=[]
    def download(file,target,progress,poll):
        fetched.append(file.name)
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(b"x"*file.bytes)
        if len(fetched)==1:
            jobs.control(job["id"],"pause")
        poll()
    monkeypatch.setattr(catalog,"download",download)
    job=client.post("catalog/tiny/install").json()
    assert job["action"]=="install" and job["project_title"]=="Studio tools"
    assert client.post("catalog/tiny/install").status_code==409
    assert turn()["status"]=="paused"
    client.post(f"jobs/{job['id']}/resume").raise_for_status()
    assert turn()["status"]=="completed" and fetched==["vae/a.bin","b.bin"]
    answer=client.post("catalog/tiny/install")
    assert answer.status_code==409 and "already installed" in answer.text
    assert client.post("catalog/ltx25/install").status_code==409
    (folder/"b.bin").unlink()
    catalog.forget()
    monkeypatch.setattr(providers,"enough_disk",lambda *a:(_ for _ in ()).throw(ValueError("Only 1 GB are free")))
    assert "1 GB" in client.post("catalog/tiny/install").text


# Benchmark

def test_benchmark_records_real_runs_and_failures(studio):
    client=studio.client
    assert client.post("benchmark",json={"models":["higgsfield"]}).status_code==409
    assert client.post("benchmark",json={"models":["flux3_klein"]}).status_code==409
    assert client.post("benchmark",json={"models":["z_image"],"repeats":4}).status_code==422
    client.post("benchmark",json={"models":["z_image","flux2_klein_4b"],"repeats":3}).raise_for_status()
    def broken(engine,tasks,on_file,on_poll):
        raise RuntimeError("out of memory")
    done=turn()
    assert done["status"]=="completed" and len(studio.wan.batches()[0][0])==3
    got=catalog.measured()["z_image"]
    assert got["runs"]==3 and got["first_seconds"] is not None and got["peak_gpu_mib"]==1000 and got["peak_ram_mib"]>0
    client.post("benchmark",json={"models":["z_image_base","z_image"]}).raise_for_status()
    studio.wan.plan=[broken,broken]
    done=turn()
    assert done["status"]=="completed" and "1 of 2 models failed" in done["message"] and "out of memory" in done["message"]
    assert "z_image_base" not in catalog.measured() and catalog.measured()["z_image"]["runs"]==4
    with store.session() as db:
        assert db.execute(text("SELECT ok,seconds,error FROM studio_benchmarks WHERE model='z_image_base'")).all()[0][:2]==(0,None)
    again=client.post(f"jobs/{done['id']}/retry").json()
    assert json.loads(again["payload"])["models"]==["z_image_base"]


def test_measured_separates_loading_from_later_runs(studio):
    catalog.tables()
    for number,seconds in ((1,60),(2,10),(3,12)):
        catalog.record_run("j","z_image",number,True,seconds)
    catalog.record_run("j","z_image",1,False,error="x")
    got=catalog.measured()["z_image"]
    assert (got["runs"],got["median_seconds"],got["best_seconds"],got["first_seconds"])==(3,11,10,60)


# Standalone jobs

def test_pictures_run_through_the_queue_and_resume(studio):
    client=studio.client
    items=[dict(prompt=f"Picture {i}",aspect="1:1",size="draft",seed=i,name=f"n{i}") for i in range(3)]
    job=client.post("generate/pictures",json={"items":items}).json()
    second=client.post("generate/pictures",json={"items":[dict(prompt="Other")]}).json()
    assert job["status"]==second["status"]=="queued"
    def half(engine,tasks,on_file,on_poll):
        on_file(0,engine.picture)
        jobs.control(job["id"],"pause")
        on_poll()
    studio.wan.plan=[half]
    paused=turn()
    assert paused["status"]=="paused" and [a["index"] for a in paused["assets"]]==[0]
    client.post(f"jobs/{job['id']}/resume").raise_for_status()
    done=turn()
    assert done["status"]=="completed" and [a["index"] for a in done["assets"]]==[0,1,2]
    assert [len(b[0]) for b in studio.wan.batches()]==[3,2]
    assert client.get(done["assets"][0]["url"].replace("/api/studio/","")).status_code==200
    # Loose jobs never show up as a film, and every item got a seed that is kept.
    assert client.get("projects").json()==[]
    assert isinstance(json.loads(second["payload"])["items"][0]["seed"],int)
    assert turn()["status"]=="completed"
    rows=client.get("generations").json()
    assert rows["total"]==4 and {r["name"] for r in rows["items"]}=={"n0","n1","n2",""}


def test_wrong_specs_are_refused_at_once(studio):
    client=studio.client
    post=lambda **k:client.post("generate/pictures",json={"items":[dict(prompt="x")|k]}).status_code  # noqa: E731
    assert post(model="nothing")==422 and post(model="ltx25")==422 and post(edit=True)==422 and post(prompt=" ")==422
    assert post(model="flux3_klein")==409 and post(references=[dict(project="a"*32,asset="b"*32+".png")])==409 and post(character_ids=["x"])==404
    assert client.post("generate/clips",json={"items":[{}]}).status_code==422
    assert client.post("generate/clips",json={"items":[dict(prompt="x",seconds=11)]}).status_code==422
    assert client.post("generate/pictures",json={"items":[]}).status_code==422
    assert jobs.next_job() is None


def test_failed_items_are_reported_and_retried(studio):
    client=studio.client
    def one_bad(engine,tasks,on_file,on_poll):
        on_file(0,engine.picture)
        return {},{1:"refused"},[]
    studio.wan.plan=[one_bad]
    client.post("generate/pictures",json={"items":[dict(prompt="a",steps=9),dict(prompt="b")]})
    done=turn()
    assert done["status"]=="completed" and "1 of 2 failed: refused" in done["message"]
    again=client.post(f"jobs/{done['id']}/retry").json()
    assert [i["prompt"] for i in json.loads(again["payload"])["items"]]==["b"]
    done=turn()
    assert done["status"]=="completed" and client.post(f"jobs/{done['id']}/retry").status_code==409


def test_clips_and_references(studio):
    client=studio.client
    pid=client.post("projects",json=dict(title="Film",shots=[dict(line="a")])).json()["id"]
    key=providers.import_asset(pid,studio.wan.picture,"visual")
    ref=dict(project=pid,asset=key)
    client.post("generate/clips",json={"items":[dict(prompt="Move",start=ref,seconds=3,aspect="9:16")]}).raise_for_status()
    item=json.loads(jobs.next_job()["payload"])["items"][0]
    made=tools.task_for("clip",item)
    assert made["image_start"]==str(store.media(pid,key)) and made["video_length"]==73 and made["resolution"]=="448x768"
    assert client.post("generate/clips",json={"items":[dict(prompt="Move",start=ref,end=ref)]}).status_code==409
    card=client.post("characters",json=dict(name="Pim",look="green scarf")).json()
    spec=tools.ImageSpec(prompt="Pim waves",references=[ref],character_ids=[card["id"]],negative="rain",model="flux2_klein_4b")
    made=tools.picture_task(spec)
    assert "green scarf" in made["prompt"] and len(made["image_refs"])==1 and "no negative prompt" in made["_reason"]


# Asset list

def test_generations_are_found_filtered_and_attached(studio):
    client=studio.client
    pid=client.post("projects",json=dict(title="Film",shots=[dict(line="a"),dict(line="b",approved=True)])).json()["id"]
    other=store.uid()
    a=providers.import_asset(other,studio.wan.picture,"visual",dict(provider="Wan2GP",model="z_image",seconds=4.5,reason="Fast",
        settings=dict(prompt="A red 100% cat",seed=5)))
    providers.import_asset(pid,studio.wan.picture,"visual")
    broken=store.MEDIA/pid/("c"*32+".json")
    broken.write_text("{")
    (store.MEDIA/pid/("c"*32+".png")).write_bytes(b"x")
    data=client.get("generations").json()
    assert data["total"]==2
    row=client.get("generations",params=dict(search="100% cat",kind="picture",model="z_image")).json()["items"][0]
    assert (row["seed"],row["seconds"],row["width"],row["reason"],row["asset"])==(5,4.5,64,"Fast",a)
    assert client.get("generations",params=dict(search="100_ cat")).json()["total"]==0
    # A receipt that was still being written is picked up later.
    broken.write_text(json.dumps(dict(probe=dict(streams=[]),source={})))
    (store.MEDIA/pid/"touch").write_text("")
    assert client.get("generations").json()["total"]==3
    assert client.patch(f"generations/{row['id']}",json=dict(favorite=True)).json()["favorite"]
    assert client.get("generations",params=dict(favorite=True)).json()["total"]==1
    shots=client.get(f"projects/{pid}").json()["cut"]["shots"]
    body=dict(project=other,asset=a,shot=shots[0]["id"])
    after=client.post(f"projects/{pid}/attach",json=body).json()
    key=after["cut"]["shots"][0]["visual"]
    assert key and key!=a and source(pid,key)["parent"]==Path(a).stem
    assert client.post(f"projects/{pid}/attach",json=body|dict(shot=shots[1]["id"])).status_code==409
    assert client.post(f"projects/{pid}/attach",json=body|dict(shot="d"*32)).status_code==404
    assert client.delete(f"generations/{row['id']}").json()=={"ok":True}
    assert client.get("generations",params=dict(favorite=True)).json()["total"]==0 and store.media(other,a).is_file()
    assert client.delete(f"generations/{row['id']}").status_code==404


def test_backfill_is_quick(studio):
    folder=store.MEDIA/store.uid()
    folder.mkdir(parents=True)
    for i in range(1500):
        name=store.uid()
        (folder/f"{name}.png").write_bytes(b"x")
        (folder/f"{name}.json").write_text(json.dumps(dict(probe=dict(streams=[]),source=dict(model="z_image",settings=dict(prompt=f"p{i}")))))
    start=time.monotonic()
    assert catalog.generations()["total"]==1500
    first=time.monotonic()-start
    start=time.monotonic()
    catalog.generations()
    assert first<20 and time.monotonic()-start<1


# Queue

def test_global_jobs_and_retry(studio):
    client=studio.client
    pid=client.post("projects",json=dict(title="Film",shots=[dict(line="a"),dict(line="b")])).json()["id"]
    ids=[s["id"] for s in client.get(f"projects/{pid}").json()["cut"]["shots"]]
    job=client.post(f"projects/{pid}/jobs",json=dict(action="images",targets=ids)).json()
    client.post("generate/pictures",json={"items":[dict(prompt="x")]}).raise_for_status()
    rows=client.get("jobs").json()
    assert [(r["action"],r["project_title"]) for r in rows]==[("picture","Studio tools"),("images","Film")]
    assert len(client.get("jobs?status=queued&limit=1").json())==1 and client.get("jobs?status=failed").json()==[]
    assert client.post(f"jobs/{job['id']}/retry").status_code==409
    with store.session(True) as db:
        db.execute(text("UPDATE studio_queue SET status='failed',payload=:p WHERE id=:j"),dict(j=job["id"],p=json.dumps(dict(targets=ids,done=ids[:1]))))
    again=client.post(f"jobs/{job['id']}/retry").json()
    assert again["id"]!=job["id"] and json.loads(again["payload"])["targets"]==ids[1:]
    with store.session(True) as db:
        db.execute(text("UPDATE studio_queue SET status='failed',action='cloud_images' WHERE id=:j"),dict(j=again["id"]))
    assert "never repeated" in client.post(f"jobs/{again['id']}/retry").text


def test_restart_continues_only_when_asked_and_not_forever(studio):
    client=studio.client
    client.post("generate/pictures",json={"items":[dict(prompt="x")]}).raise_for_status()
    row=jobs.next_job()
    jobs.recover()
    assert jobs.get(row["id"])["status"]=="paused"
    client.put("settings",json=dict(auto_resume=True)).raise_for_status()
    client.post(f"jobs/{row['id']}/resume").raise_for_status()
    for _ in range(3):
        assert jobs.next_job()["id"]==row["id"]
        jobs.recover()
        assert jobs.get(row["id"])["status"]=="queued"
    jobs.next_job()
    jobs.recover()
    assert jobs.get(row["id"])["status"]=="paused"
    with store.session(True) as db:
        db.execute(text("UPDATE studio_queue SET status='running',action='cloud_images',payload='{}'"))
    jobs.recover()
    assert jobs.get(row["id"])["status"]=="interrupted"


def fake(monkeypatch,name,**functions):
    module=types.SimpleNamespace(**functions)
    monkeypatch.setitem(sys.modules,"video_forge."+name,module)
    monkeypatch.setattr(video_forge,name,module,raising=False)


def test_new_project_actions(studio,monkeypatch):
    client=studio.client
    made=client.post("projects",json=dict(title="Film",cast=[dict(name="Ori")],elements=[dict(name="Cave",kind="place")],shots=[dict(line="a"),dict(line="b")])).json()
    pid,cut=made["id"],made["cut"]
    key=providers.import_asset(pid,studio.wan.picture,"visual")
    def views(run,cut,people,pin):
        for person in people:
            pin(person,[store.View(asset=key,view="front"),dict(asset=key,view="side")])
    def elements(run,cut,items,pin):
        for item in items:
            pin(item,key)
    seen=[]
    fake(monkeypatch,"studio_cast",views=views,elements=elements,design=None,ANGLES=[("front","",""),("side","","")])
    fake(monkeypatch,"studio_audio",make_music=lambda run,cut,mood:seen.append(mood),place_sounds=lambda run,cut,targets:seen.append(targets))
    fake(monkeypatch,"studio_publish",write=lambda run,cut:seen.append("write"),thumbnails=lambda run,cut:seen.append("thumbs"))
    def go(action,**more):
        client.post(f"projects/{pid}/jobs",json=dict(action=action,**more)).raise_for_status()
        return turn()
    person,item=cut["cast"][0]["id"],cut["elements"][0]["id"]
    assert client.post(f"projects/{pid}/jobs",json=dict(action="views",targets=[item])).status_code==409
    assert client.post(f"projects/{pid}/jobs",json=dict(action="music",targets=[person])).status_code==409
    assert "Design the reference sheet first" in go("views",targets=[person])["message"]
    store.mutate(pid,lambda c:setattr(c.cast[0],"sheet",key))
    for _ in range(2):
        assert go("views",targets=[person])["status"]=="completed"
    assert go("elements",targets=[item])["status"]=="completed"
    go("music",instruction="calm")
    go("sounds")
    go("publish")
    go("thumbnails")
    now=client.get(f"projects/{pid}").json()["cut"]
    assert [v["view"] for v in now["cast"][0]["views"]]==["front","side"] and now["elements"][0]["sheet"]==key
    assert seen==["calm",[s["id"] for s in cut["shots"]],"write","thumbs"]


def test_upscale_keeps_the_old_picture(studio):
    client=studio.client
    made=client.post("projects",json=dict(title="Film",shots=[dict(line="a"),dict(line="b")])).json()
    pid,sid=made["id"],made["cut"]["shots"][0]["id"]
    key=providers.import_asset(pid,studio.wan.picture,"visual")
    store.mutate(pid,lambda c:(setattr(c.shots[0],"visual",key),setattr(c.shots[0],"checked",key)))
    client.post(f"projects/{pid}/jobs",json=dict(action="upscale",targets=[sid])).raise_for_status()
    assert turn()["status"]=="completed"
    shot=client.get(f"projects/{pid}").json()["cut"]["shots"][0]
    assert shot["takes"]==[key] and shot["checked"]==shot["visual"]!=key
    with Image.open(store.media(pid,shot["visual"])) as image:
        assert image.size==(128,72)
    assert "without a model" in source(pid,shot["visual"])["reason"]


def test_automatic_production_adds_sound_and_page(studio,monkeypatch):
    client=studio.client
    ran=[]
    def step(run,stage):
        ran.append(stage)
        if stage=="music":
            raise ValueError("Music model missing")
        return "",True
    monkeypatch.setattr(jobs,"stage_step",step)
    monkeypatch.setattr(jobs,"gaps",lambda cut:[])
    def produce(**fields):
        ran.clear()
        pid=client.post("projects",json=dict(title="Film",shots=[dict(line="a",prompt="p")])|fields).json()["id"]
        client.post(f"projects/{pid}/jobs",json=dict(action="produce")).raise_for_status()
        return turn()
    end=produce(mode="automatic")
    assert ran[-7:]==["video","sounds","music","preview","publish","thumbnails","export"] and "vision" in ran
    assert end["status"]=="completed" and "No music: Music model missing" in end["message"]
    produce(mode="automatic",performance="draft",upscale=True)
    assert not {"music","sounds","vision","fix"}&set(ran) and "upscale" in ran
    produce(mode="guided",checkpoints=[])
    assert ran[-1]=="export" and "music" in ran


def test_a_reviewed_preview_leads_to_the_export(studio,monkeypatch):
    client=studio.client
    ran=[]
    monkeypatch.setattr(jobs,"stage_step",lambda run,stage:(ran.append(stage),("",True))[1])
    monkeypatch.setattr(jobs,"gaps",lambda cut:[])
    made=client.post("projects",json=dict(title="Film",mode="guided",checkpoints=["preview"],shots=[dict(line="a",prompt="p")])).json()
    def produce():
        ran.clear()
        client.post(f"projects/{made['id']}/jobs",json=dict(action="produce")).raise_for_status()
        return turn()
    first=produce()
    assert first["status"]=="review" and ran[-1]=="preview"
    assert produce()["status"]=="completed" and "preview" not in ran and ran[-1]=="export"
    assert client.get("jobs/"+first["id"]).json()["status"]=="completed"
    produce()
    client.post(f"projects/{made['id']}/edits",json=dict(cut=dict(title="Changed"))).raise_for_status()
    assert produce()["status"]=="review" and ran[-1]=="preview"


def test_locked_seed_is_not_changed(studio):
    client=studio.client
    made=client.post("projects",json=dict(title="Film",shots=[dict(line="a",seed=9,lock_seed=True),dict(line="b",seed=9)])).json()
    pid=made["id"]
    for _ in range(2):
        client.post(f"projects/{pid}/jobs",json=dict(action="images",targets=[s["id"] for s in made["cut"]["shots"]])).raise_for_status()
        assert turn()["status"]=="completed"
    shots=client.get(f"projects/{pid}").json()["cut"]["shots"]
    seeds=[source(pid,s["visual"])["settings"]["seed"] for s in shots]
    assert seeds[0]==9 and seeds[1]!=9


# Tools project, settings, writers, errors

def test_a_film_may_be_called_like_the_tools_project(studio):
    old=store.save(Cut(title=tools.TITLE,mode="manual",cast=[],cast_plan="none"))["id"]
    film=store.save(Cut(title=tools.TITLE,shots=[Shot(line="a")]))["id"]
    assert tools.project()==old==tools.project()!=film and tools.hidden()==old
    store.mutate(old,lambda c:setattr(c,"title","Renamed"))
    assert tools.project()==old


def test_settings_keys_are_removed_only_on_purpose(studio,monkeypatch):
    for name in settings.KEYS:
        monkeypatch.delenv(f"{name.upper()}_API_KEY",raising=False)
        monkeypatch.delenv(f"VF_{name.upper()}_API_KEY",raising=False)
    client=studio.client
    assert client.put("settings",json=dict(groq_key="secret-1")).json()["has_groq"]
    assert client.put("settings",json=dict(groq_key="")).json()["has_groq"]
    answer=client.put("settings",json=dict(groq_key="",clear=True))
    assert not answer.json()["has_groq"] and "secret" not in answer.text
    assert client.get("settings").json()["auto_resume"] is False
    # A crash while writing leaves the old file, a damaged file is kept aside.
    client.put("settings",json=dict(groq_key="secret-2"))
    with monkeypatch.context() as patch:
        patch.setattr(settings.os,"replace",lambda *a:(_ for _ in ()).throw(OSError("disk")))
        with pytest.raises(OSError):
            settings.save(dict(ollama_model="x"))
    assert settings.key("groq")=="secret-2" and not list(studio.folder.glob("*.tmp"))
    settings.path().write_text('{"groq_key": "secret-2"')
    client.put("settings",json=dict(ollama_model="x"))
    assert "secret-2" in (studio.folder/"settings.damaged.json").read_text()
    settings.path().write_text(json.dumps(dict(groq_model="llama-3.3-70b-versatile",gemini_model="mine")))
    assert settings.load()["groq_model"]==settings.DEFAULTS["groq_model"] and settings.load()["gemini_model"]=="mine"


SCHEMA={"type":"object","properties":{"x":{"type":"string"}},"required":["x"]}


def test_online_writers_explain_every_failure(monkeypatch):
    monkeypatch.setattr(settings,"key",lambda name:"SECRET")
    monkeypatch.setattr(settings,"load",lambda:dict(settings.DEFAULTS))
    seen=[]
    def answer(status=200,body=None,error=None):
        def post(url,**k):
            seen.append((url,k))
            if error:
                raise error
            return httpx.Response(status,json=body)
        monkeypatch.setattr(writers.httpx,"post",post)
    chat=lambda text_:dict(choices=[dict(message=dict(content=text_,reasoning='{"x":"draft"}'))])  # noqa: E731
    for name in writers.FRONTIER:
        for error,word in ((httpx.ConnectError("x"),"cannot be reached"),(httpx.ReadTimeout("x"),"did not answer")):
            answer(error=error)
            with pytest.raises(ValueError,match=word):
                writers.ask("Hi",SCHEMA,name)
        for body in ({},[],dict(choices=[]),dict(candidates=[{}]),chat(None),chat("")):
            answer(body=body)
            with pytest.raises(ValueError,match="empty or unknown"):
                writers.ask("Hi",SCHEMA,name)
        answer(404,{})
        with pytest.raises(ValueError,match="does not offer the model"):
            writers.ask("Hi",SCHEMA,name)
        answer(500,dict(error="bad SECRET"))
        with pytest.raises(ValueError) as told:
            writers.ask("Hi",SCHEMA,name)
        assert "SECRET" not in str(told.value)
    assert not any("SECRET" in url or "params" in k for url,k in seen)
    answer(body=dict(candidates=[dict(content=dict(parts=[dict(text='{"x":"draft"}',thought=True),dict(text='{"x":"final"}')]))]))
    assert writers.ask("Hi",SCHEMA,"gemini")=={"x":"final"} and seen[-1][1]["headers"]["x-goog-api-key"]=="SECRET"
    answer(body=chat('<think>{"x":"draft"}</think>{"x":"final"}'))
    assert writers.ask("Hi",SCHEMA,"groq")=={"x":"final"}


def test_thinking_is_never_the_answer(monkeypatch):
    replies=[dict(content="",thinking='{"x":"draft"}'),dict(content='{"x":"final"}')]
    asked=[]
    def post(url,json,**k):
        asked.append(json["think"])
        return httpx.Response(200,json=dict(message=replies.pop(0)))
    monkeypatch.setattr(writers.httpx,"post",post)
    monkeypatch.setattr(writers,"model",lambda:"m")
    assert writers.local("Hi",SCHEMA)=={"x":"final"} and asked==[True,False]
    replies[:]=[dict(content='<think>{"x":"draft"}'),dict(content="",thinking='{"x":"draft"}')]
    with pytest.raises(ValueError,match="readable JSON"):
        writers.local("Hi",SCHEMA)


def test_engine_errors_reach_the_page_in_words(studio,monkeypatch):
    def fail(error):
        def status():
            raise error
        monkeypatch.setattr(providers,"local_info",status)
        return studio.client.get("status")
    assert (fail(RuntimeError("Wan2GP was not found")).status_code,fail(RuntimeError("Wan2GP was not found")).json()["detail"])==(503,"Wan2GP was not found")
    answer=fail(httpx.ConnectError("[Errno 111]"))
    assert answer.status_code==503 and "Errno" not in answer.text
    assert fail(KeyError("x")).status_code==404


def test_upload_limit(tmp_path):
    import io
    from fastapi import HTTPException, UploadFile
    from video_forge.api.routes.studio import receive
    with pytest.raises(HTTPException) as told:
        receive(UploadFile(io.BytesIO(b"x"*3000000)),tmp_path/"a",2*1024**2)
    assert told.value.status_code==413
    assert receive(UploadFile(io.BytesIO(b"abc")),tmp_path/"b",10).read_bytes()==b"abc"


def test_built_in_sounds(studio):
    pytest.importorskip("video_forge.studio_audio")
    client=studio.client
    made=client.post("projects",json=dict(title="Film",shots=[dict(line="a")])).json()
    name=client.get("sounds").json()[0]["name"]
    body=dict(name=name,shot=made["cut"]["shots"][0]["id"],at=.5)
    after=client.post(f"projects/{made['id']}/sounds",json=body)
    assert after.status_code==200,after.text
    assert after.json()["cut"]["shots"][0]["sounds"][0]["at"]==.5
    assert client.post(f"projects/{made['id']}/sounds",json=body|dict(name="nothing")).status_code==404


# Things that went wrong in a review

def film(studio,**fields):
    return studio.client.post("projects",json=dict(title="Film")|fields).json()


def test_missing_views_are_drawn_by_a_retry(studio):
    made=film(studio,cast=[dict(name="Ori")])
    pid,person=made["id"],made["cut"]["cast"][0]["id"]
    key=providers.import_asset(pid,studio.wan.picture,"visual")
    store.mutate(pid,lambda c:setattr(c.cast[0],"sheet",key))
    def one_fails(engine,tasks,on_file,on_poll):
        for i in range(len(tasks)-1):
            on_file(i,engine.picture)
        return {},{len(tasks)-1:"Out of memory"},[]
    for targets in ([],[person]):
        store.mutate(pid,lambda c:setattr(c.cast[0],"views",[]))
        studio.wan.plan=[one_fails]
        studio.client.post(f"projects/{pid}/jobs",json=dict(action="views",targets=targets)).raise_for_status()
        ended=turn()
        assert ended["status"]=="failed" and len(store.read(pid)["cut"]["cast"][0]["views"])==5
        jobs.retry(ended["id"])
        assert turn()["status"]=="completed"
        assert len(store.read(pid)["cut"]["cast"][0]["views"])==6


def test_a_picture_is_enlarged_only_once(studio):
    made=film(studio,shots=[dict(line="a")])
    pid=made["id"]
    key=providers.import_asset(pid,studio.wan.picture,"visual")
    store.mutate(pid,lambda c:setattr(c.shots[0],"visual",key))
    for _ in range(2):
        studio.client.post(f"projects/{pid}/jobs",json=dict(action="upscale")).raise_for_status()
        turn()
    shot=store.read(pid)["cut"]["shots"][0]
    assert shot["takes"]==[key]
    with Image.open(store.media(pid,shot["visual"])) as image:
        assert image.size==(128,72)


def test_the_writer_gets_the_card_before_it_is_asked(studio,monkeypatch):
    made=film(studio,shots=[dict(line="a")])
    order=[]
    fake(monkeypatch,"studio_publish",thumbnails=lambda run,cut:order.append(studio.comfy.stopped))
    studio.client.post(f"projects/{made['id']}/jobs",json=dict(action="thumbnails")).raise_for_status()
    turn()
    assert order==[1]


def test_a_failed_redraw_does_not_cost_the_film(studio,monkeypatch):
    def step(run,stage):
        if stage=="fix":
            raise ValueError("Out of memory")
        return "",True
    monkeypatch.setattr(jobs,"stage_step",step)
    monkeypatch.setattr(jobs,"gaps",lambda cut:[])
    made=film(studio,mode="automatic",shots=[dict(line="a",prompt="p")])
    studio.client.post(f"projects/{made['id']}/jobs",json=dict(action="produce")).raise_for_status()
    ended=turn()
    assert ended["status"]=="completed" and "Out of memory" in ended["message"]


def test_one_broken_engine_does_not_stop_the_other(studio,monkeypatch):
    monkeypatch.setattr(catalog,"accepted",lambda m:True)
    def dies(*_):
        raise RuntimeError("gone")
    studio.comfy.plan=[dies,dies]
    made,errors=draw(studio,[task("flux3_klein"),task()])
    assert [i for i,_ in made]==[1] and "twice" in errors[0]


def test_one_unreadable_file_does_not_stop_the_batch(studio):
    def broken(engine,tasks,on_file,on_poll):
        bad=engine.folder/"bad.png"
        bad.write_bytes(b"not a picture")
        on_file(0,bad)
        on_file(1,engine.picture)
        return {},{},[]
    studio.wan.plan=[broken]
    made,errors=draw(studio,[task(),task()])
    assert [i for i,_ in made]==[1] and set(errors)=={0}


def test_a_clip_cannot_be_a_picture_reference(studio):
    pid=tools.project()
    folder=store.MEDIA/pid
    folder.mkdir(parents=True,exist_ok=True)
    key=store.uid()+".mp4"
    (folder/key).write_bytes(b"x")
    reply=studio.client.post("generate/pictures",json=dict(items=[dict(prompt="x",references=[dict(project=pid,asset=key)])]))
    assert reply.status_code==409 and "picture" in reply.json()["detail"]


def test_retry_leaves_out_what_was_locked_or_removed(studio):
    made=film(studio,shots=[dict(line="a"),dict(line="b"),dict(line="c")])
    pid,ids=made["id"],[s["id"] for s in made["cut"]["shots"]]
    job=studio.client.post(f"projects/{pid}/jobs",json=dict(action="narrate",targets=ids)).json()["id"]
    jobs.next_job()
    jobs.finish(job,"failed","x")
    def change(cut):
        cut.shots[0].approved=True
        cut.shots=cut.shots[:2]
    store.mutate(pid,change)
    reply=studio.client.post(f"jobs/{job}/retry")
    assert reply.status_code==200,reply.text
    assert json.loads(reply.json()["payload"])["targets"]==[ids[1]]


def test_unknown_things_are_named(studio):
    assert studio.client.post("catalog/nope/install").json()["detail"]=="Unknown model"
    assert studio.client.get("jobs/nope").json()["detail"]=="Unknown job"


def test_a_second_server_leaves_a_running_job_alone(studio,monkeypatch):
    """uvicorn runs the start-up code before it finds out that the port is taken."""
    import subprocess
    monkeypatch.setattr(jobs,"work",lambda:None)
    row=tools.queue("picture",[tools.ImageSpec(prompt="x")])
    code="import sys; from video_forge.config import get_settings; get_settings().storage.db_path=sys.argv[1]; " \
         "from video_forge import studio_jobs as j; j.work=lambda:None; j.start(); print('worker' if j.claim else 'waits')"
    second=lambda:subprocess.run([sys.executable,"-c",code,str(studio.folder/"db.sqlite")],capture_output=True,text=True,timeout=60)  # noqa: E731
    jobs.start()
    try:
        assert jobs.next_job()["id"]==row["id"]
        reply=second()
        assert reply.stdout.strip()=="waits",reply.stderr
        assert jobs.get(row["id"])["status"]=="running"
    finally:
        jobs.shutdown()
        jobs.stop.clear()
    assert second().stdout.strip()=="worker"
    assert jobs.get(row["id"])["status"]=="paused"


def test_an_engine_left_by_a_crash_is_stopped_at_the_next_start(studio,monkeypatch):
    seen=[]
    monkeypatch.setattr(jobs,"work",lambda:None)
    video_forge.studio_comfy.clear_orphan=lambda:seen.append(1)
    jobs.start()
    jobs.shutdown()
    jobs.stop.clear()
    assert seen==[1]


def test_the_hidden_project_cannot_be_used_as_a_film(studio):
    pid=tools.project()
    cut=studio.client.get(f"projects/{pid}").json()["cut"]
    for reply in (studio.client.post(f"projects/{pid}/jobs",json=dict(action="produce")),studio.client.put(f"projects/{pid}?revision=1",json=cut),
                  studio.client.post(f"projects/{pid}/edits",json=dict(cut=dict(performance="low_vram")))):
        assert reply.status_code==409 and "standalone" in reply.json()["detail"]
    assert store.read(pid)["revision"]==1


def test_only_an_engine_without_its_server_counts_as_left_over(tmp_path,monkeypatch):
    import subprocess
    import psutil
    from video_forge import studio_comfy as comfy
    monkeypatch.setattr(comfy,"HOME",tmp_path)
    monkeypatch.setattr(comfy,"work",lambda:tmp_path)
    main=str(tmp_path/"main.py")
    (tmp_path/"main.py").write_text("import time; time.sleep(60)")
    note=tmp_path/"engine.pid"
    # The first process starts the engine. It keeps running, or it ends like a crashed server.
    starter="import subprocess,sys,time; p=subprocess.Popen([sys._base_executable,sys.argv[1]],stdin=-3,stdout=-3,stderr=-3); print(p.pid,flush=True); time.sleep(float(sys.argv[2]))"
    server=subprocess.Popen([sys.executable,"-c",starter,main,"60"],stdout=subprocess.PIPE,text=True)
    pid=int(server.stdout.readline())
    try:
        note.write_text(str(pid))
        comfy.clear_orphan()
        assert psutil.pid_exists(pid) and note.exists()
        for p in (*psutil.Process(server.pid).children(recursive=True),server):
            if p.pid!=pid:
                p.kill()
        server.wait()
        time.sleep(.5)
        comfy.clear_orphan()
        assert not psutil.pid_exists(pid) and not note.exists()
    finally:
        if psutil.pid_exists(pid):
            psutil.Process(pid).kill()


def test_a_pause_in_the_last_moment_does_not_repeat_the_export(studio,monkeypatch):
    ran=[]
    def step(run,stage):
        ran.append(stage)
        jobs.control(run.job,"pause")
        return "k"*32,True
    monkeypatch.setattr(jobs,"stage_step",step)
    made=film(studio,shots=[dict(line="a")])
    studio.client.post(f"projects/{made['id']}/jobs",json=dict(action="export")).raise_for_status()
    ended=turn()
    assert (ended["status"],ended["result"],ran)==("completed","k"*32,["export"])


def test_a_wrong_id_in_an_edit_is_refused(studio):
    made=film(studio)
    assert studio.client.post(f"projects/{made['id']}/edits",json=dict(cut=dict(cast=[dict(id=["x"],name="a")]))).status_code==409


@pytest.mark.parametrize("kind",["image","video","audio file"])
def test_every_kind_of_saved_line_is_seen_at_once(kind):
    from video_forge.services.wangp_service import _SAVED_LINE
    found=_SAVED_LINE.search(f"  [8/8] VAE Decoding | 2s  New {kind} saved to Path: C:\\out\\a.wav")
    assert found and found[1]=="C:\\out\\a.wav"


def test_a_clip_can_be_made_again_from_its_own_picture(studio,monkeypatch,tmp_path):
    from video_forge import studio_providers as providers
    pid="b"*32
    folder=store.MEDIA/pid
    folder.mkdir(parents=True,exist_ok=True)
    first,later,clip="1"*32,"2"*32,"3"*32
    for name in (first+".png",later+".png",clip+".mp4"):
        (folder/name).write_bytes(b"x")
    (folder/(clip+".json")).write_text(json.dumps(dict(source=dict(parent=first))),encoding="utf8")
    shot=store.Shot(line="a",visual=clip+".mp4",takes=[later+".png",first+".png"])
    assert providers.first_frame(pid,shot)==first+".png"
    shot.takes=[later+".png"]
    assert providers.first_frame(pid,shot)==first+".png"
    (folder/(first+".png")).unlink()
    assert providers.first_frame(pid,shot)==later+".png"
    shot.takes=[]
    with pytest.raises(ValueError,match="Draw its picture first"):
        providers.first_frame(pid,shot)
    assert providers.first_frame(pid,store.Shot(line="a"))==""
