"""Edits, pauses and failures that happen while a job is running."""
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from video_forge import studio_jobs as jobs, studio_providers as providers, studio_script as script, studio_store as store
from video_forge.app import create_app
from video_forge.config import get_settings
from video_forge.core.models.base import Base
from video_forge.studio_store import Character, Cut, Shot


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(get_settings().storage,"db_path",str(tmp_path/"db.sqlite"))
    monkeypatch.setattr(store,"MEDIA",tmp_path/"assets")
    monkeypatch.setattr(store,"LEGACY",tmp_path/"empty")
    monkeypatch.setattr(store,"check_asset",lambda *a:None)
    monkeypatch.setattr(store,"media",lambda pid,key:tmp_path/key)
    monkeypatch.setattr(jobs,"ROOT",tmp_path)
    Base.metadata.create_all(store.engine())
    jobs.recover()
    return TestClient(create_app(),base_url="http://127.0.0.1:8003/api/studio")


def make(client,**fields):
    r=client.post("projects",json=dict(title="T")|fields)
    assert r.status_code==200,r.text
    return r.json()["id"]


def edit(client,pid,**body):
    r=client.post(f"projects/{pid}/edits",json=body)
    return r


def start(client,pid,action,**more):
    r=client.post(f"projects/{pid}/jobs",json=dict(action=action,**more))
    assert r.status_code==200,r.text
    return jobs.next_job()


def cut_of(pid):
    return Cut.model_validate(store.read(pid)["cut"])


def run(row):
    """One turn of the worker."""
    try:
        jobs.finish(row["id"],"completed","Complete",jobs.execute(row))
    except InterruptedError:
        jobs.finish(row["id"],"paused","Paused")
    except ValueError as exc:
        jobs.finish(row["id"],"failed",str(exc))
    return jobs.get(row["id"])


def test_research_joins_notes_typed_meanwhile(client,monkeypatch):
    pid=make(client,sources="Old. [1]\n[1] Book")
    def research(cut,progress):
        assert edit(client,pid,cut=dict(sources="Old. [1]\n[1] Book\nMine [2]\n[2] My book")).status_code==200
        cut.sources+="\n\nFound [2]\n[2] Paper"
        cut.evidence=[dict(doi="10/x",title="Paper")]
    monkeypatch.setattr(jobs.studio_research,"research",research)
    assert run(start(client,pid,"research"))["status"]=="completed"
    now=cut_of(pid)
    assert now.sources=="Old. [1]\n[1] Book\nMine [2]\n[2] My book\n\nFound [3]\n[3] Paper" and len(now.evidence)==1


def test_script_keeps_characters_added_meanwhile(client,monkeypatch):
    pid=make(client,sources="x")
    def draft(cut,progress,*_):
        assert edit(client,pid,cut=dict(cast=[dict(id="a"*32,name="Mine"),dict(id="b"*32,name="Ori",look="mine")])).status_code==200
        return [Shot(line="Hi",cast=["c"*32,"d"*32])],[Character(id="c"*32,name="ori"),Character(id="d"*32,name="New")]
    monkeypatch.setattr(script,"draft",draft)
    run(start(client,pid,"script"))
    now=cut_of(pid)
    assert [c.name for c in now.cast]==["Mine","Ori","New"] and now.shots[0].cast==["b"*32,"d"*32]


def test_plan_keeps_user_changes_and_replans_rewritten_lines(client,monkeypatch):
    pid=make(client,cast=[dict(name="Ori")],shots=[dict(line=f"Line {i}") for i in range(4)])
    ids=[s.id for s in cut_of(pid).shots]
    seen=[]
    def plan(cut,targets,progress,*_):
        todo=[s for s in cut.shots if not s.prompt]
        seen.append([s.line for s in todo])
        if len(seen)==1:
            edit(client,pid,shots={ids[0]:dict(prompt="MINE"),ids[1]:dict(motion="pan"),ids[2]:dict(line="Rewritten")})
        return {s.id:dict(prompt="model: "+s.line,motion="push") for s in todo}
    monkeypatch.setattr(script,"plan",plan)
    run(start(client,pid,"plan"))
    shots=cut_of(pid).shots
    assert [s.prompt for s in shots]==["MINE","model: Line 1","model: Rewritten","model: Line 3"]
    assert [s.motion for s in shots]==["still","pan","push","push"] and seen[1]==["Rewritten"]


def test_character_edits_do_not_erase_designs_or_lock_shots(client):
    who="a"*32
    pid=make(client,cast=[dict(id=who,name="Ori")],shots=[dict(line="x",cast=[who])])
    sid=cut_of(pid).shots[0].id
    store.mutate(pid,lambda c:setattr(c.cast[0],"sheet","sheet.png"))
    assert edit(client,pid,people={who:dict(look="tall")}).status_code==200
    assert edit(client,pid,cut=dict(cast=[dict(id=who,name="Ori",look="tall"),dict(name="Una")])).status_code==200
    assert [(c.name,c.look,c.sheet) for c in cut_of(pid).cast]==[("Ori","tall","sheet.png"),("Una","","")]
    assert edit(client,pid,people={who:dict(id="b"*32)}).status_code==409
    edit(client,pid,shots={sid:dict(approved=True)})
    assert edit(client,pid,shots={sid:dict(cast=[])}).status_code==409
    assert edit(client,pid,cut=dict(cast=[])).status_code==200
    assert edit(client,pid,shots={sid:dict(approved=False)}).status_code==200


def drawing(monkeypatch,fail=(),pause=None):
    """An engine that draws at once, can refuse shots and can press Pause after a number of pictures."""
    drawn,seeds=[],[]
    def batch(pid,tasks,work,on_step,on_asset,poll):
        errors={}
        for i,t in enumerate(tasks):
            poll()
            if t["prompt"] in fail:
                errors[i]="CUDA out of memory"
                continue
            drawn.append(t["prompt"])
            seeds.append(t["seed"])
            if pause and len(drawn)==pause[0]:
                pause[1]()
            on_asset(i,store.uid()+".png")
        return errors
    monkeypatch.setattr(providers,"wan_batch",batch)
    monkeypatch.setattr(providers,"image_task",lambda pid,cut,s,i="":dict(model_type="m",seed=s.seed,prompt=s.prompt))
    return drawn,seeds


def test_resume_of_chosen_shots_skips_finished_ones(client,monkeypatch):
    pid=make(client,shots=[dict(line="x",prompt=str(i),visual=store.uid()+".png") for i in range(4)])
    job={}
    drawn,_=drawing(monkeypatch,pause=(3,lambda:jobs.control(job["id"],"pause")))
    row=start(client,pid,"images",targets=[s.id for s in cut_of(pid).shots])
    job.update(row)
    assert run(row)["status"]=="paused"
    jobs.control(row["id"],"resume")
    assert run(jobs.next_job())["status"]=="completed"
    assert sorted(drawn)==["0","1","2","3"]
    # Everything chosen is finished, so another resume must not fall back to the whole film.
    left=jobs.Run(jobs.get(row["id"]))
    assert left.asked and not left.targets and jobs.stage_step(left,"images")==("",False)


def test_redraws_never_repeat_a_seed(client,monkeypatch):
    pid=make(client,shots=[dict(line="x",prompt="p")])
    _,seeds=drawing(monkeypatch)
    for _ in range(18):
        run(start(client,pid,"images",target=cut_of(pid).shots[0].id))
    assert len(set(seeds))==18


def steps_only(monkeypatch,fresh=()):
    ran=[]
    real=jobs.stage_step
    def step(run,stage):
        ran.append(stage)
        return real(run,stage) if stage in fresh else ("",False)
    monkeypatch.setattr(jobs,"stage_step",step)
    return ran


def test_pause_does_not_skip_a_review_stop(client,monkeypatch):
    pid=make(client,sources="x",checkpoints=["script"])
    ran=steps_only(monkeypatch,("script","images"))
    monkeypatch.setattr(jobs.studio_research,"verify",lambda cut,progress:["Shot 1 · doubtful"])
    def draft(cut,progress,*_):
        jobs.control(row["id"],"pause")
        return [Shot(line="Hi")],[]
    monkeypatch.setattr(script,"draft",draft)
    row=start(client,pid,"produce")
    assert run(row)["status"]=="review" and cut_of(pid).review==["Shot 1 · doubtful"]

    pid=make(client,checkpoints=["images"],shots=[dict(line="x",prompt="p",audio="a.wav")])
    drawing(monkeypatch,pause=(1,lambda:jobs.control(row["id"],"pause")))
    row=start(client,pid,"produce")
    assert run(row)["status"]=="paused" and cut_of(pid).shots[0].visual
    jobs.control(row["id"],"resume")
    assert run(jobs.next_job())["status"]=="review" and "preview" not in ran


def test_failed_picture_is_reported_and_production_stops_before_export(client,monkeypatch):
    shots=[dict(line="x",prompt=str(i),audio="a.wav") for i in range(3)]
    drawing(monkeypatch,fail=("1",))
    ran=steps_only(monkeypatch,("images",))
    end=run(start(client,make(client,mode="automatic",shots=shots),"produce"))
    assert end["status"]=="completed" and "Shot 2 needs a picture" in end["message"] and "CUDA" in end["message"]
    assert "export" not in ran
    end=run(start(client,make(client,checkpoints=["images"],shots=shots),"produce"))
    assert end["status"]=="review" and "shot 2" in end["message"]


def test_worker_survives_database_errors(client,monkeypatch):
    pid=make(client,shots=[dict(line="x")])
    client.post(f"projects/{pid}/jobs",json=dict(action="narrate"))
    job=client.get(f"projects/{pid}").json()
    assert job
    halt=threading.Event()
    monkeypatch.setattr(jobs,"stop",halt)
    monkeypatch.setattr(halt,"wait",lambda t=None:halt.is_set())
    calls=[]
    real_next,real_update=jobs.next_job,jobs.update
    def next_job():
        calls.append("next")
        if len(calls)==1:
            raise RuntimeError("database is locked")
        row=real_next()
        if not row:
            halt.set()
        return row
    def update(*a,**k):
        calls.append("update")
        if calls.count("update")==1:
            raise RuntimeError("disk full")
        return real_update(*a,**k)
    monkeypatch.setattr(jobs,"next_job",next_job)
    monkeypatch.setattr(jobs,"update",update)
    monkeypatch.setattr(jobs,"execute",lambda row:"")
    monkeypatch.setattr(jobs.wake,"wait",lambda t=None:None)
    jobs.work()
    with store.session() as db:
        assert db.execute(text("SELECT status FROM studio_queue")).scalars().all()==["completed"]


def test_cancelled_voice_stops_at_once_and_keeps_finished_lines(client,tmp_path,monkeypatch):
    fake=tmp_path/"scripts"
    fake.mkdir()
    (fake/"studio_voice.py").write_text('''import json,sys,time,pathlib
lines=json.loads(pathlib.Path(sys.argv[1]).read_text()); out=pathlib.Path(sys.argv[2])
for i,_ in enumerate(lines):
    (out/f"{i:03}.wav").write_bytes(b"x"); (out/f"{i:03}.words.json").write_text("[]")
    print(json.dumps({"file":str(i),"seconds":1}),flush=True)
    if i==1: time.sleep(60)
''',encoding="utf8")
    import sys
    monkeypatch.setattr(providers,"BACKEND_DIR",tmp_path)
    monkeypatch.setattr(providers,"VOICE_PYTHON",type(tmp_path)(sys.executable))
    monkeypatch.setattr(providers,"probe",lambda p:dict(format=dict(duration="2")))
    monkeypatch.setattr(providers,"import_asset",lambda *a:store.uid()+".wav")
    pid=make(client,shots=[dict(line="x") for _ in range(4)])
    row=start(client,pid,"narrate")
    timer=threading.Timer(3,lambda:jobs.control(row["id"],"cancel"))
    timer.start()
    assert run(row)["status"]=="cancelled"
    assert [bool(s.audio) for s in cut_of(pid).shots]==[True,True,False,False]


def test_forwarded_address_must_be_local(client):
    assert client.get("projects",headers={"X-Forwarded-Host":"127.0.0.1:3000"}).status_code==200
    assert client.get("projects",headers={"X-Forwarded-Host":"[::1]:3000"}).status_code==200
    for host in ("evil.example:3000","[bad",""):
        assert client.get("projects",headers={"X-Forwarded-Host":host}).status_code==403


def test_no_engine_starts_outside_the_queue(client):
    for path in ("generation/image","generation/video/","pipeline/run","pipeline/scene","pipeline/projects/x/regenerate-stage"):
        r=client.post("http://127.0.0.1:8003/api/"+path,json={})
        assert r.status_code==410 and "queue" in r.json()["detail"],path


def test_a_website_cannot_listen_to_jobs(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("ws://127.0.0.1:8003/api/pipeline/ws/x",headers={"origin":"https://evil.example"}):
            pass
    with client.websocket_connect("ws://127.0.0.1:8003/api/pipeline/ws/x",headers={"origin":"http://localhost:3000"}):
        pass


@pytest.mark.skipif(__import__("sys").platform!="win32",reason="Windows job objects")
def test_an_engine_dies_with_the_studio():
    import subprocess,sys,time
    import psutil
    code=("import subprocess,sys,time;from video_forge.child_process import tie;"
          "p=tie(subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']));print(p.pid,flush=True);time.sleep(60)")
    studio=subprocess.Popen([sys.executable,"-c",code],stdout=subprocess.PIPE,text=True)
    engine=psutil.Process(int(studio.stdout.readline()))
    # A hard end: no handler runs. The program itself may be the child of a launcher.
    engine.parent().kill()
    studio.kill()
    limit=time.monotonic()+10
    while engine.is_running() and time.monotonic()<limit:
        time.sleep(.1)
    assert not engine.is_running()
