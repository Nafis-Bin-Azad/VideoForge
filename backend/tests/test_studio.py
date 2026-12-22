import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from PIL import Image


from video_forge import studio_store as store, studio_jobs as jobs, studio_cloud as cloud, studio_catalog as catalog
from video_forge.app import create_app
from video_forge.config import get_settings
from video_forge.core.models.base import Base


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(get_settings().storage,"db_path",str(tmp_path/"db.sqlite"))
    monkeypatch.setattr(store,"MEDIA",tmp_path/"assets")
    monkeypatch.setattr(store,"LEGACY",tmp_path/"empty")
    monkeypatch.setattr(catalog,"usable",lambda:{"flux2_klein_4b","z_image","ltx2_22B_distilled_gguf_q4_k_m"})
    Base.metadata.create_all(store.engine())
    jobs.recover()
    return TestClient(create_app(),base_url="http://127.0.0.1:8003/api/studio")


def create(client,n=2):
    r=client.post("projects",json=dict(title="Studio test",shots=[dict(line=f"Shot {i}") for i in range(n)]))
    assert r.status_code==200,r.text
    return r.json()


def test_large_cut_and_queue(client):
    a=create(client,250)
    b=create(client,250)
    assert a["id"]!=b["id"]
    path="projects/"+a["id"]
    assert client.get(path).json()==a
    job=client.post(path+"/jobs",json={"action":"images"}).json()
    key="jobs/"+job["id"]
    assert client.post(key+"/pause").json()["status"]=="paused"
    assert jobs.next_job() is None
    assert client.post(key+"/resume").json()["status"]=="queued"
    assert jobs.next_job()["id"]==job["id"]
    jobs.recover()
    assert client.get(key).json()["status"]=="paused"
    assert client.post(key+"/cancel").json()["status"]=="cancelled"
    assert len(client.get(path+"/qc").json())==500
    assert client.get("projects/"+b["id"]).json()==b


def test_edits_and_revisions(client):
    p=create(client)
    path="projects/"+p["id"]
    cut=p["cut"]
    cut["shots"][0]["approved"]=True
    assert client.put(path+"?revision=1",json=cut).status_code==200
    assert client.put(path+"?revision=1",json=cut).status_code==409
    cut["shots"][1]["line"]="new"
    assert client.put(path+"?revision=2",json=cut).status_code==200
    assert client.get(path+"?revision=2").json()["cut"]["shots"][1]["line"]=="Shot 1"
    cut["shots"][0]["line"]="forbidden"
    assert client.put(path+"?revision=3",json=cut).status_code==409
    assert client.post(path+"/jobs",json=dict(action="images",target=cut["shots"][0]["id"])).status_code==409
    assert client.post(path+"/jobs",json={"action":"images","grant":True}).status_code==422
    assert client.post("projects",json={"title":"Test","shots":[{"duration":1201,"line":"too long"}]}).status_code==422
    assert client.get(path+"/media/secret.txt").status_code==409
    assert client.get("projects",headers={"Origin":"https://unrelated.example"}).status_code==403


def test_cloud_interruption(client):
    p=create(client)
    path="projects/"+p["id"]
    cut=p["cut"]
    shot=cut["shots"][0]
    shot["provider"]="higgsfield"
    client.put(path+"?revision=1",json=cut).raise_for_status()
    grant=dict(target=shot["id"],revision=2,model="example",prompt=cut["style"]+"\n"+shot["line"],action="images",max_credits=1)
    assert client.post(path+"/higgsfield",json=grant).status_code==422
    job=client.post(path+"/higgsfield",json=dict(**grant,approved=True)).json()
    assert jobs.next_job()["id"]==job["id"]
    jobs.recover()
    assert jobs.get(job["id"])["status"]=="interrupted"
    assert client.post(f"jobs/{job['id']}/resume").status_code==409


def test_price_and_once_only(monkeypatch,tmp_path):
    mock=Mock(side_effect=[[{"type":"image","job_set_type":"m"}],{"credits":2}])
    monkeypatch.setattr(cloud,"_binary",lambda:Path("example"))
    monkeypatch.setattr(cloud,"_cli",mock)
    dest=tmp_path/"out.png"
    with pytest.raises(RuntimeError,match="exceeds"):
        cloud.generate("example","image",dest,"m",1)
    assert mock.call_count==2
    mock.side_effect=[[{"type":"image","job_set_type":"m"}],{"credits":0},TimeoutError()]
    with pytest.raises(RuntimeError,match="charged"):
        cloud.generate("example","image",dest,"m",0)
    with pytest.raises(RuntimeError,match="already"):
        cloud.generate("example","image",dest,"m",0)
    assert mock.call_count==5


def test_real_media_edit(client,tmp_path,monkeypatch):
    from video_forge import studio_render as render
    monkeypatch.setattr(render,"ROOT",tmp_path)
    p=create(client,1)
    path="projects/"+p["id"]
    shot=p["cut"]["shots"][0]
    shot.update(duration=1,motion="keyframes",end_zoom=1.3,caption="Caption",layers=[dict(text="Signal",x=.25,end_x=.75,rotation=12)])
    pic=tmp_path/"image.png"
    Image.new("RGB",(640,360),"teal").save(pic)
    sound=tmp_path/"test.wav"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=300:duration=1",str(sound)],check=True)
    for name,file in (("visual",pic),("audio",sound),("effect",sound)):
        r=client.post(path+"/assets?kind="+("visual" if name=="visual" else "audio"),files={"file":(file.name,file.read_bytes())})
        r.raise_for_status()
        shot[name]=r.json()["key"]
    client.put(path+"?revision=1",json=p["cut"]).raise_for_status()
    row=client.post(path+"/jobs",json={"action":"preview"}).json()
    key=jobs.execute(jobs.next_job())
    result=tmp_path/"outputs"/p["id"]/key
    assert abs(float(render.probe(result/"film.mp4")["format"]["duration"])-1)<.1
    assert "Caption" in (result/"captions.srt").read_text()
    assert row["action"]=="preview"



def test_batch_merges_edits_and_survives_failures(client,tmp_path,monkeypatch):
    from video_forge import studio_providers as providers
    p=create(client,5)
    pid,path=p["id"],"projects/"+p["id"]
    ids=[s["id"] for s in p["cut"]["shots"]]
    picture=tmp_path/"p.png"
    Image.new("RGB",(64,36),"teal").save(picture)
    calls=[]
    def batch(pid,tasks,work,on_step,on_asset,poll):
        calls.append(len(tasks))
        errors={}
        for i,t in enumerate(tasks):
            if "Shot 2" in t["prompt"]:
                errors[i]="engine said no"
                continue
            if i==0 and len(calls)==1:
                # Someone edits and approves while the engine is busy.
                client.post(path+"/edits",json={"cut":{"title":"Renamed"},"shots":{ids[3]:{"line":"New words"},ids[4]:{"approved":True}}}).raise_for_status()
            on_asset(i,providers.import_asset(pid,picture,"visual",{}))
        return errors
    monkeypatch.setattr(providers,"wan_batch",batch)
    monkeypatch.setattr(jobs,"ROOT",tmp_path)
    job=client.post(path+"/jobs",json={"action":"images"}).json()
    jobs.execute(jobs.next_job())
    cut=client.get(path).json()["cut"]
    a,b,c,d,e=cut["shots"]
    assert cut["title"]=="Renamed" and a["visual"] and b["visual"]
    assert not c["visual"] and calls==[5,1]
    assert d["line"]=="New words" and not d["visual"] and len(d["takes"])==1
    assert e["approved"] and not e["visual"]
    state=client.get("jobs/"+job["id"]).json()
    assert state["status"]=="completed" and "shot 3" in state["message"]
    notes=[r["note"] for r in client.get(path+"/revisions").json()]
    assert notes.count("images")<=2 and "edit" in notes


def test_reference_prompts(client,tmp_path):
    from video_forge import studio_providers as providers
    p=create(client,1)
    pid=p["id"]
    picture=tmp_path/"p.png"
    Image.new("RGB",(64,64),"teal").save(picture)
    key=providers.import_asset(pid,picture,"visual",{})
    cut=store.Cut.model_validate(p["cut"]|{"cast":[dict(name="Ori",look="red scarf, two hairs",sheet=key),dict(name="Una",look="teal scarf")]})
    shot=cut.shots[0]
    shot.cast=[c.id for c in cut.cast]
    task=providers.image_task(pid,cut,shot)
    assert task["model_type"]=="flux2_klein_4b" and task["video_prompt_type"]=="I" and len(task["image_refs"])==1
    assert "the character from image 1 (red scarf, two hairs)" in task["prompt"] and "Una: teal scarf" in task["prompt"]
    with pytest.raises(ValueError,match="illustration"):
        providers.image_task(pid,cut,shot,"make it night")
    shot.cast=[]
    for scene,empty in (("A fish over a fire.",True),("A pile of human teeth.",True),("A crowd cheers.",False),("Someone's hands hold a bowl.",False)):
        shot.prompt=scene
        words=providers.compose(cut,shot,[])
        assert ("nobody" in words)==empty and ("stick figures" in words)!=empty
    shot.cast=[cut.cast[0].id]
    for scene,alone in (("Ori drops a fish.",True),("Ori waves at a crowd.",False)):
        shot.prompt=scene
        assert ("Only one character" in providers.compose(cut,shot,cut.cast[:1]))==alone
    shot.cast=[c.id for c in cut.cast]
    shot.visual=key
    task=providers.image_task(pid,cut,shot,"make it night")
    assert task["video_prompt_type"]=="KI" and len(task["image_refs"])==2
    with pytest.raises(ValueError,match="unique names"):
        store.Cut.model_validate(p["cut"]|{"cast":[dict(name="Ori"),dict(name="ori")]})


def test_engine_batch_reports_files_and_stops(tmp_path,monkeypatch):
    import sys,time
    from video_forge.services.wangp_service import WanGPService
    fake=tmp_path/"fake.py"
    fake.write_text("""import sys,time,json,pathlib
out=pathlib.Path(sys.argv[sys.argv.index('--output-dir')+1])
for i,t in enumerate(json.load(open(sys.argv[sys.argv.index('--process')+1])),1):
    print(f"[Task {i}/9] x",flush=True)
    if t["prompt"]=="bad": print("  [ERROR] broken",flush=True); continue
    if t["prompt"]=="slow": time.sleep(60)
    if t["prompt"] in ("long","broken"):
        for n in ("","(2)"):
            f=out/(t["output_filename"]+n+".mp4"); f.write_bytes(b"x"); print(f"  [3/3] VAE | 5s New video saved to Path: {f}",flush=True)
            if t["prompt"]=="broken": print("  [ERROR] out of memory",flush=True); break
            time.sleep(.2)
        else: print(f"  Task {i} completed",flush=True)
        continue
    f=out/(t["output_filename"]+".jpg"); f.write_bytes(b"x"); print(f"  [4/4] Prompt - VAE | 1sNew image saved to Path: {f}",flush=True)
""")
    service=WanGPService()
    monkeypatch.setattr(service,"resolve_install_path",lambda:tmp_path)
    monkeypatch.setattr(service,"_require_launcher",lambda root:None)
    monkeypatch.setattr(service,"_build_wgp_command",lambda **k:[sys.executable,str(fake),*k["extra_args"]])
    task=lambda name,prompt:dict(output_filename=name,prompt=prompt,image_mode=0 if prompt in ("long","broken") else 1)
    seen=[]
    done,errors,_=service.run_batch([task("a","ok"),task("b","bad"),task("c","ok")],tmp_path/"o",on_file=lambda i,p:seen.append(i))
    assert seen==[0,2] and sorted(done)==[0,2] and errors=={1:"broken"}
    seen.clear()
    done,errors,_=service.run_batch([task("a","long"),task("b","broken"),task("c","long")],tmp_path/"w",
                                    on_file=lambda i,p:seen.append((i,p.name)))
    assert seen==[(0,"a(2).mp4"),(2,"c(2).mp4")] and errors=={1:"out of memory"}
    def cancel():
        if time.monotonic()-start>1:
            raise InterruptedError()
    start=time.monotonic()
    with pytest.raises(InterruptedError):
        service.run_batch([task("a","slow")],tmp_path/"p",on_poll=cancel)
    assert time.monotonic()-start<10


def test_pasted_script_gets_characters_pictures_and_partial_preview(client,monkeypatch):
    from video_forge import studio_script as script
    p=client.post("projects",json=dict(title="Pasted",shots=[dict(line="Ori waits by the fire tonight.") for _ in range(3)])).json()
    monkeypatch.setattr(script,"propose_cast",lambda cut,context:[store.Character(name="Ori",look="red scarf")])
    seen=[]
    def plan(cut,targets,progress,*_):
        seen.append([c.name for c in cut.cast])
        return {s.id:dict(prompt="Ori waits by a fire",cast=[cut.cast[0].id]) for s in cut.shots}
    monkeypatch.setattr(script,"plan",plan)
    ran=[]
    real=jobs.stage_step
    monkeypatch.setattr(jobs,"stage_step",lambda run,stage:ran.append(stage) or (real(run,stage) if stage=="plan" else ("",False)))
    client.post(f"projects/{p['id']}/edits",json=dict(cut=dict(mode="automatic")))
    client.post(f"projects/{p['id']}/jobs",json=dict(action="produce"))
    jobs.execute(jobs.next_job())
    now=client.get("projects/"+p["id"]).json()["cut"]
    assert ran[:2]==["plan","cast"] and seen==[["Ori"]]
    assert all(s["cast"]==[now["cast"][0]["id"]] for s in now["shots"])

    monkeypatch.setattr(jobs,"stage_step",real)
    spans=[]
    monkeypatch.setattr(jobs,"render",lambda *a,shots=None:spans.append(shots) or "key")
    ids=[s["id"] for s in now["shots"]]
    for targets in ([],[ids[1]],[ids[2],ids[1]]):
        run=jobs.Run(dict(project=p["id"],id="0"*32,action="preview",target="",payload=json.dumps(dict(targets=targets))))
        jobs.stage_step(run,"preview")
    assert spans==[None,(2,2),(2,3)]


def test_actor_stands_where_placed():
    assert store.Actor(x=.7).to_x==.7
    assert store.Actor(x=.7,to_x=.2).to_x==.2
    assert store.Actor().to_x==.3
