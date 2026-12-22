import io
import importlib.util
import json
import subprocess
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from video_forge import studio_package as package, studio_providers as providers, studio_render as render, studio_store as store
from video_forge.app import create_app
from video_forge.config import get_settings
from video_forge.core.models.base import Base
from video_forge.studio_store import Cut, Layer, Shot

quiet=lambda n,m:None


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(get_settings().storage,"db_path",str(tmp_path/"db.sqlite"))
    monkeypatch.setattr(store,"MEDIA",tmp_path/"media")
    monkeypatch.setattr(store,"ROOT",tmp_path)
    monkeypatch.setattr(render,"ROOT",tmp_path)
    Base.metadata.create_all(store.engine())
    store.setup()
    return TestClient(create_app(),base_url="http://127.0.0.1:8003/api/studio")


def ff(*args):
    subprocess.run(["ffmpeg","-v","error","-y",*map(str,args)],check=True)


@pytest.fixture
def kit(client,tmp_path):
    """A project with a jpg, a png, a 2 s clip and a 1 s tone."""
    pid=store.save(Cut(title="Kit"))["id"]
    files={}
    for name,color in (("a.jpg",(200,200,200)),("b.png",(40,40,40))):
        Image.new("RGB",(640,360),color).save(tmp_path/name,quality=95)
    ff("-f","lavfi","-i","testsrc2=s=320x180:r=25:d=2","-pix_fmt","yuv420p",tmp_path/"c.mp4")
    ff("-f","lavfi","-i","sine=frequency=300:duration=1",tmp_path/"d.wav")
    words=[["One",.1,.3],["two",.3,.5],["three",.5,.9]]
    for name in ("a.jpg","b.png","c.mp4","d.wav"):
        files[name[0]]=render.import_asset(pid,tmp_path/name,"audio" if name=="d.wav" else "visual",dict(provider="t",words=words) if name=="d.wav" else None)
    return pid,files


def frames(film,size=(32,18)):
    raw=subprocess.run(["ffmpeg","-v","error","-i",str(film),"-vf",f"scale={size[0]}:{size[1]},format=gray","-f","rawvideo","-"],
                       check=True,capture_output=True).stdout
    return np.frombuffer(raw,np.uint8).reshape(-1,size[1],size[0]).astype(float)


def test_exact_length_with_long_layers_and_late_seek(kit,tmp_path):
    pid,f=kit
    shots=[Shot(line="One two three",visual=f["a"],audio=f["d"],duration=1,layers=[Layer(asset=f["c"]),Layer(text="Hi",start=.5)]),
           Shot(line="late",visual=f["c"],offset=11,audio=f["d"],audio_offset=30,audio_trimmed=True,duration=.7),
           Shot(line="on the last frame",visual=f["c"],offset=1.99,audio=f["d"],duration=1.03,zoom=1.5),
           Shot(line="blend",visual=f["b"],audio=f["d"],duration=1,transition="crossfade",motion="push")]
    cut=Cut(title="T",shots=shots,captions="words")
    out=tmp_path/"outputs"/pid/render.render(pid,1,cut,True,quiet)
    assert len(frames(out/"film.mp4"))==round(3.73*24)
    # Unrelated fields reuse every segment.
    before=set((tmp_path/"cache"/pid).glob("*.*"))
    shots[0].prompt,shots[0].takes,shots[1].approved="new",[f["b"]],True
    render.render(pid,1,cut,True,quiet)
    assert set((tmp_path/"cache"/pid).glob("*.*"))==before
    out=tmp_path/"outputs"/pid/render.render(pid,1,cut,True,quiet,shots=(2,3))
    assert len(frames(out/"film.mp4"))==round(1.73*24)
    assert [s["number"] for s in json.loads((out/"storyboard.json").read_text())["shots"]]==[2,3]
    with pytest.raises(ValueError,match="range"):
        render.render(pid,1,cut,True,quiet,shots=(3,9))


def test_jpeg_and_png_share_one_colour_range(kit,tmp_path):
    pid,f=kit
    gray=tmp_path/"same.jpg"
    Image.new("RGB",(640,360),(40,40,40)).save(gray,quality=100)
    twin=render.import_asset(pid,gray,"visual")
    shots=[Shot(line="x",visual=v,audio=f["d"],duration=1) for v in (twin,f["b"])]
    out=tmp_path/"outputs"/pid/render.render(pid,1,Cut(title="T",shots=shots),True,quiet)
    seen=frames(out/"film.mp4")
    assert abs(seen[5].mean()-seen[-5].mean())<1.5
    stream=json.loads(render.run("ffprobe","-v","error","-select_streams","v","-show_entries","stream=pix_fmt,color_range,color_space","-of","json",str(out/"film.mp4")))["streams"][0]
    assert stream==dict(pix_fmt="yuv420p",color_range="tv",color_space="bt709")


def test_crossfade_starts_from_previous_picture(kit,tmp_path):
    pid,f=kit
    shots=[Shot(line="x",visual=f["a"],audio=f["d"],duration=1),Shot(line="y",visual=f["b"],audio=f["d"],duration=1,transition="crossfade")]
    out=tmp_path/"outputs"/pid/render.render(pid,1,Cut(title="T",shots=shots),True,quiet)
    level=[x.mean() for x in frames(out/"film.mp4")]
    assert len(level)==48 and 0<level[23]-level[24]<20
    assert all(a>b for a,b in zip(level[24:32],level[25:33])) and abs(level[34]-level[47])<1


def test_equal_shots_share_one_crossfade_frame(kit):
    pid,f=kit
    shots=[Shot(line="x",visual=f["a"],audio=f["d"],duration=1,transition="crossfade") for _ in range(6)]
    render.render(pid,1,Cut(title="T",shots=shots),True,quiet)


def test_cached_file_is_built_once(tmp_path):
    built=[]
    def make(path):
        built.append(path)
        time.sleep(.1)
        path.write_text("x")
    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(lambda _:render.keep(tmp_path/"a.nut",make),range(4)))=={tmp_path/"a.nut"}
    assert len(built)==1


def test_transparent_picture_lies_on_paper(kit,tmp_path):
    pid,f=kit
    clear=Image.new("RGBA",(640,360),(0,0,0,0))
    clear.save(tmp_path/"clear.png")
    clear.quantize().save(tmp_path/"palette.png")
    clear.save(tmp_path/"clear.webp",lossless=True)
    Image.new("RGB",(640,360),"#fff3d4").save(tmp_path/"paper.png")
    shots=[Shot(line="x",visual=render.import_asset(pid,tmp_path/name,"visual"),audio=f["d"],duration=.5,motion=motion,audio_trimmed=True)
           for name,motion in (("paper.png","still"),("clear.png","push"),("palette.png","still"),("clear.webp","still"))]
    out=tmp_path/"outputs"/pid/render.render(pid,1,Cut(title="T",shots=shots),True,quiet)
    levels=[x.mean() for x in frames(out/"film.mp4")]
    assert min(levels)>200 and max(levels)-min(levels)<1.5
    assert not list((tmp_path/"cache"/pid).glob("*.png"))


def test_errors_name_the_shot_and_cancel_is_quick(kit,tmp_path):
    pid,f=kit
    good=Shot(line="x",visual=f["a"],audio=f["d"],duration=1)
    bad=good.model_copy(update=dict(id=store.uid(),visual=f["b"]))
    key=tmp_path/"media"/pid/f["b"]
    data=key.read_bytes()
    key.write_bytes(b"broken")
    with pytest.raises(ValueError,match="Shot 2 "):
        render.render(pid,1,Cut(title="T",shots=[good,bad]),True,quiet)
    key.write_bytes(data)
    many=[good.model_copy(update=dict(id=store.uid(),duration=9+i/10,motion="pan",audio_trimmed=True)) for i in range(40)]
    began=[]
    def stop(n,m):
        began.append(time.monotonic())
        if len(began)>2:
            raise InterruptedError()
    with pytest.raises(InterruptedError):
        render.render(pid,1,Cut(title="T",shots=many),True,stop)
    assert time.monotonic()-began[-1]<4
    assert not (tmp_path/"outputs"/pid).exists() or not any((tmp_path/"outputs"/pid).iterdir())


def test_caption_timing(kit):
    pid,f=kit
    shot=Shot(line="One two three",visual=f["a"],audio=f["d"],duration=1)
    assert render.timed_words(pid,shot,1)[1]==("two",.3,.5)
    # The second half of a split shot.
    half=shot.model_copy(update=dict(line="two three",audio_offset=.25))
    assert render.timed_words(pid,half,.75)[0][1]==pytest.approx(.05)
    other=render.timed_words(pid,shot.model_copy(update=dict(caption="Completely different text here")),1)
    assert len(other)==4 and other[0][1]==0 and other[-1][2]==pytest.approx(1)
    # Splits made by the share of the shot put words in the wrong half. Every heard word is still captioned once.
    note=store.media(pid,f["d"]).with_suffix(".json")
    data=json.loads(note.read_text(encoding="utf8"))
    data["source"]["words"]=[["One",.1,.35],["two",.4,.6],["three",.65,.8],["four",.85,1],["five",1.05,1.2],["six",1.6,1.9]]
    note.write_text(json.dumps(data),encoding="utf8")
    for at,first,second in ((1.55,"One two three","four five six"),(1.55,"One two three four five","six"),(1.1,"","One two three four five six"),
                            (.5,"One two three four five six",""),(2.5,"One two","three four five six")):
        a=shot.model_copy(update=dict(line=first,duration=at,audio_trimmed=True))
        b=shot.model_copy(update=dict(line=second,duration=3.5-at,audio_offset=at))
        halves=[[w[0] for w in render.timed_words(pid,s,s.duration)] for s in (a,b)]
        assert sum(halves,[])=="One two three four five six".split()
        assert len(halves[0])=={1.55:5,1.1:4,.5:1,2.5:6}[at]
    words=[(w,i,i+1) for i,w in enumerate("People looked up, saw the storm and ran for the cave before the first drops fell on them.".split())]
    groups=render.phrases(words,40)
    assert [w for g in groups for w in g]==words and all(len(" ".join(w[0] for w in g))<=40 for g in groups)
    assert min(len(g) for g in groups)>2


def test_chapters_follow_youtube_rules():
    def rows(*items):
        t=0
        out=[]
        for name,seconds in items:
            out.append(dict(start=t,frames=seconds*24,shot=Shot(line="x",chapter=name)))
            t+=seconds
        return out
    assert package.chapters(rows(("",12),("A",4),("A",9),("B",5),("C",3700),("D",12)),24)==["0:00 Intro","0:12 A","0:30 C","1:02:10 D"]
    assert package.chapters(rows(("A",5),("B",20),("C",4)),24)==["0:00 B"]
    assert package.chapters(rows(("",5)),24)==[]


def test_package_round_trip(client,kit,tmp_path):
    pid,f=kit
    person=dict(id="a"*32,name="Ori",sheet=f["b"])
    shots=[Shot(line="One two three",chapter="Start",visual=f["a"],audio=f["d"],duration=1.5,pause=.5,cast=["a"*32],approved=True,takes=[f["b"]]),
           Shot(line="<two>",visual=f["c"],offset=1.5,audio=f["d"],duration=1,transition="crossfade",effect=f["d"])]
    cut=Cut(title="My film: part 1",shots=shots,cast=[person],music=f["d"],sources="[1] Book")
    store.save(cut,pid,1)
    key=render.render(pid,2,cut,False,quiet)
    base=f"projects/{pid}/exports/{key}/"
    line=client.get(base+"files/timeline.otio").json()
    assert line["OTIO_SCHEMA"]=="Timeline.1"
    tracks=line["tracks"]["children"]
    assert [t["name"] for t in tracks]==["Pictures","Narration","Effects","Music"]
    for track in tracks:
        assert sum(c["source_range"]["duration"]["value"] for c in track["children"] if c["OTIO_SCHEMA"]!="Transition.1")==60
        for c in track["children"]:
            if c["OTIO_SCHEMA"]=="Clip.2":
                assert (tmp_path/"outputs"/pid/key/c["media_references"]["DEFAULT_MEDIA"]["target_url"]).is_file()
    text=client.get(base+"files/description.txt").text
    assert "AI-generated" in text and "0:00 Start" in text and "[1] Book" in text
    assert client.get(base+"files/captions.vtt").text.startswith("WEBVTT")
    assert "00:00:00,100 --> " in client.get(base+"files/captions.srt").text
    assert client.get(base+"files/secret.txt").status_code==422
    r=client.get(base+"package")
    assert r.status_code==200 and "My-film-part-1.zip" in r.headers["content-disposition"]
    names=zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "My-film-part-1/film.mp4" in names and f"My-film-part-1/assets/{f['b']}" in names
    assert client.get(base+"package").content==r.content
    new=client.post("import",files={"file":("x.zip",r.content)}).json()
    assert new["missing"]==[] and new["id"]!=pid
    a,b=new["cut"]["shots"]
    assert a["id"]!=shots[0].id and a["approved"] and a["cast"]==[new["cut"]["cast"][0]["id"]]!=["a"*32]
    assert a["visual"] not in ("",f["a"]) and new["cut"]["cast"][0]["sheet"] in a["takes"]
    receipt=client.get(f"projects/{new['id']}/receipts/{a['audio']}").json()
    assert receipt["source"]["words"][0]==["One",.1,.3]
    render.render(new["id"],2,Cut.model_validate(new["cut"]),True,quiet)


def test_import_json_and_hostile_zip(client):
    send=lambda data: client.post("import",files={"file":("x",data)})
    r=send(json.dumps(dict(title="Plan",script="First line.\n\nSecond line.",target_seconds=60)).encode())
    assert [s["line"] for s in r.json()["cut"]["shots"]]==["First line.","Second line."]
    long=send(json.dumps(dict(title="Long",script="A short line.\n"*301)).encode()).json()["cut"]["shots"]
    assert len(long)==301 and long[0]["duration"]==1.2
    long=send(json.dumps(dict(title="Long",script="one\n"*900+"word "*700+"\n"+("word "*700+"\n")*99)).encode()).json()["cut"]["shots"]
    assert len(long)==1000 and sum(s["duration"] for s in long)<1200
    ghost="b"*32+".jpg"
    r=send(json.dumps(dict(title="Old",project="x",revision=3,shots=[dict(id="c"*32,line="a",visual=ghost,approved=True,start=0,end=4,number=1)])).encode()).json()
    assert r["missing"]==[ghost] and r["cut"]["shots"][0]["visual"]=="" and not r["cut"]["shots"][0]["approved"]
    count=len(client.get("projects").json())
    for data in (b"nonsense",b"[]",b'{"title":"x","evil":1}',b'{"title":"x","shots":[1]}'):
        assert send(data).status_code==409
    def pack(files):
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,"w") as z:
            for name,data in files.items():
                z.writestr(name,data)
        return buffer.getvalue()
    project=json.dumps(dict(title="Z",shots=[dict(line="a",visual=ghost)]))
    for name in ("../evil.txt","/etc/x","C:/x.txt","assets\\..\\..\\x.jpg"):
        assert "unsafe" in send(pack({"project.json":project,name:"x"})).json()["detail"]
    assert send(pack({"readme.txt":"x"})).status_code==409
    assert len(client.get("projects").json())==count
    # A picture that is not one is left out, the rest still arrives.
    assert send(pack({"project.json":project,"assets/"+ghost:"not a picture","assets/run.exe":"x"})).json()["missing"]==[ghost]


def test_failed_import_leaves_nothing_behind(client,tmp_path):
    image=io.BytesIO()
    Image.new("RGB",(64,36)).save(image,"PNG")
    key="b"*32+".png"
    def send(field,receipt="{}"):
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,"w") as z:
            z.writestr("project.json",json.dumps(dict(title="Z",shots=[{"line":"a",field:key}])))
            z.writestr("assets/"+key,image.getvalue())
            z.writestr("assets/"+key[:-3]+"json",receipt)
        return client.post("import",files={"file":("x.zip",buffer.getvalue())})
    r=send("audio")
    assert r.status_code==409 and "Expected audio" in r.json()["detail"]
    assert client.get("projects").json()==[] and not list((tmp_path/"media").iterdir())
    with store.session() as db:
        for table in ("projects","scenes","shots","studio_history"):
            assert db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()==0
    # One bad receipt costs one picture.
    assert send("visual","["*200000).json()["missing"]==[key]


def voice_script():
    spec=importlib.util.spec_from_file_location("studio_voice",Path(__file__).parents[1]/"scripts/studio_voice.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_voice_words_keep_original_spelling():
    v=voice_script()
    line="Homo erectus met homophones, OK?"
    spoken,origin=v.respell(line,{"homo ERECTUS":"hoe moe eerecktus","ok":"okay"," ":"x"})
    assert spoken=="hoe moe eerecktus met homophones, okay?" and len(spoken)==len(origin)
    tokens=[("hoe",.1,.2),("moe",.2,.4),("eerecktus",.4,.9),("met",None,None),("homophones",1.1,1.6),(",",1.6,1.7),("okay",1.8,2.1),("?",None,None)]
    words=v.time_words(line,spoken,origin,tokens,2.5)
    assert [w[0] for w in words]==line.split()
    assert words[0][1]==.1 and words[2][1:]==[.9,1.1] and words[4][1:]==[1.8,2.1]
    assert all(a[2]<=b[1] for a,b in zip(words,words[1:]))
    assert v.time_words("a bb",  "a bb",range(4),[],3)==[["a",0,1.0],["bb",1.0,3.0]]
    cached={"am_michael":"michael.pt","am_onyx":"onyx.pt","bf_emma":"emma.pt"}
    assert v.pick_voice("am_michael",cached)=="am_michael"
    assert v.pick_voice("af_heart",cached)=="bf_emma"
    assert v.pick_voice("bm_george",cached)=="am_michael"


@pytest.mark.skipif(not providers.VOICE_PYTHON.is_file(),reason="Kokoro is not installed")
def test_narrate_stores_words(kit,tmp_path):
    pid,_=kit
    cut=Cut(title="T",shots=[Shot(line="Ori saw a lion.",pause=.4)],voice_speed=1.4,pronunciations={"Ori":"Oh ree"})
    patch=providers.narrate(pid,cut,cut.shots,tmp_path/"voice")[cut.shots[0].id]
    info=json.loads(store.media(pid,patch["audio"]).with_suffix(".json").read_text(encoding="utf8"))
    assert [w[0] for w in info["source"]["words"]]==["Ori","saw","a","lion."] and info["source"]["speed"]==1.4
    assert patch["duration"]==pytest.approx(float(info["probe"]["format"]["duration"])+.4)


@pytest.mark.skipif(not providers.VOICE_PYTHON.is_file(),reason="Kokoro is not installed")
def test_narrate_falls_back_when_voice_is_not_cached(kit,tmp_path):
    pid,_=kit
    cut=Cut(title="T",shots=[Shot(line="The crowd jumps together.")],voice="af_heart")
    patch=providers.narrate(pid,cut,cut.shots,tmp_path/"voice")[cut.shots[0].id]
    assert store.media(pid,patch["audio"]).is_file()
    log=(tmp_path/"voice"/"voice.log").read_text(encoding="utf8",errors="replace")
    assert "af_heart" in log and "Using " in log
