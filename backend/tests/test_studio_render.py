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

from video_forge import studio_layers as layers, studio_package as package, studio_providers as providers, studio_render as render, studio_store as store
from video_forge.app import create_app
from video_forge.config import get_settings
from video_forge.core.models.base import Base
from video_forge.studio_store import Cut, Layer, Shot, Sound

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


def render_cut(tmp_path,pid,cut,preview=True):
    return tmp_path/"outputs"/pid/render.render(pid,1,cut,preview,quiet)


def test_very_short_shots_leave_no_holes(kit,tmp_path):
    pid,f=kit
    shots=[Shot(line="x",visual=v,audio=f["d"],duration=d,audio_trimmed=True) for v,d in ((f["a"],1),(f["b"],.1),(f["a"],.1),(f["b"],1.05),(f["a"],.1))]
    out=render_cut(tmp_path,pid,Cut(title="T",shots=shots))
    stream=json.loads(render.run("ffprobe","-v","error","-select_streams","v","-show_entries","packet=pts_time,duration_time","-of","json",str(out/"film.mp4")))
    times=sorted(float(p["pts_time"]) for p in stream["packets"])
    assert times==pytest.approx([i/24 for i in range(len(times))],abs=1e-4)
    assert all(float(p["duration_time"])==pytest.approx(1/24,abs=1e-3) for p in stream["packets"])
    assert len(frames(out/"film.mp4"))==len(times)==round(2.35*24)


@pytest.mark.parametrize("kind",["black","white","wipe","slide"])
def test_transitions_replace_no_time(kit,tmp_path,kind):
    pid,f=kit
    shots=[Shot(line="x",visual=f["a"],audio=f["d"],duration=1),Shot(line="y",visual=f["b"],audio=f["d"],duration=1,transition=kind)]
    seen=frames(render_cut(tmp_path,pid,Cut(title="T",shots=shots))/"film.mp4")
    level=[x.mean() for x in seen]
    old,new=level[20],level[44]
    assert len(seen)==48 and abs(level[23]-old)<1 and abs(level[24+render.JOINS[kind]]-new)<1.5
    middle=seen[24:24+render.JOINS[kind]]
    if kind in ("black","white"):
        # Through the colour and out again.
        assert min(x.mean() for x in middle)<12 if kind=="black" else max(x.mean() for x in middle)>243
    else:
        half=min(middle,key=lambda x:abs(x.mean()-(old+new)/2))
        left,right=half[:,:4].mean(),half[:,-4:].mean()
        # A wipe uncovers from the left, a slide pulls the old picture out to the left.
        assert (left<right-80) if kind=="wipe" else (left>right+80)


def test_first_shot_can_start_from_black(kit,tmp_path):
    pid,f=kit
    cut=Cut(title="T",shots=[Shot(line="x",visual=f["a"],audio=f["d"],duration=1,transition="black")])
    level=[x.mean() for x in frames(render_cut(tmp_path,pid,cut)/"film.mp4")]
    assert len(level)==24 and level[0]<30 and level[20]>190


def test_layers_enter_leave_and_grow(kit,tmp_path):
    pid,f=kit
    Image.new("RGB",(400,400),"white").save(tmp_path/"w.png")
    white=render.import_asset(pid,tmp_path/"w.png","visual")
    def film(**k):
        layer=Layer(asset=white,x=.5,y=.5,end_x=.5,end_y=.5,scale=.2,**k)
        cut=Cut(title="T",shots=[Shot(line="x",visual=f["b"],audio=f["d"],duration=2,layers=[layer])])
        seen=frames(render_cut(tmp_path,pid,cut)/"film.mp4",(96,54))
        assert len(seen)==48
        return seen
    size=lambda x:(x>150).sum()
    still=film()
    full=size(still[24])
    for kind in ("fade","pop"):
        seen=film(enter=kind,leave=kind)
        assert size(seen[0])<.3*full and abs(size(seen[24])-full)<.12*full and size(seen[47])<.5*full
    assert max(size(x) for x in film(enter="pop"))>1.02*full
    slid=film(enter="slide")
    middle=[np.flatnonzero((x>150).any(0)).mean() if size(x) else 99 for x in slid]
    assert middle[2]>60 and abs(middle[24]-47.5)<1.5
    grown=film(end_scale=.4)
    assert 3.2*full<size(grown[47])<4.4*full and all(size(b)>=size(a)-3 for a,b in zip(grown,grown[1:]))


def test_marks_are_drawn_progressively(kit,tmp_path):
    pid,f=kit
    for mark in ("circle","underline","arrow","spotlight"):
        layer=Layer(mark=mark,x=.5,y=.5,end_x=.5,end_y=.5,scale=.4,start=.25)
        cut=Cut(title="T",shots=[Shot(line="x",visual=f["a"],audio=f["d"],duration=2,layers=[layer])])
        seen=frames(render_cut(tmp_path,pid,cut)/"film.mp4",(192,108))
        change=[np.abs(x-seen[0]).mean() for x in seen]
        assert len(seen)==48 and change[10]<.3 and change[13]<change[40] and change[18]<=change[40]+.2,mark
        assert abs(change[34]-change[46])<.25*change[40],mark
    # The spotlight darkens everything but its middle.
    assert seen[40][54,96]>195 and seen[40][5,5]<130


def drawing(path,night=False):
    """A simple ink cartoon: ground, sky and one outlined figure."""
    from PIL import ImageDraw
    image=Image.new("RGB",(1344,768),"#e9d6ae")
    d=ImageDraw.Draw(image)
    d.rectangle((0,500,1344,768),fill="#c79352")
    d.ellipse((560,160,780,380),"#fff9e9","#201c22",12)
    d.polygon([(620,380),(720,380),(760,600),(580,600)],fill="#e25036")
    d.line([(620,380),(720,380),(760,600),(580,600),(620,380)],"#201c22",12)
    d.line([(620,600),(620,690)],"#201c22",16)
    d.line([(720,600),(720,690)],"#201c22",16)
    if night:
        image=image.point(lambda v:v//6)
    image.save(path)
    return image


def test_parallax_moves_the_figure_against_the_sky(kit,tmp_path):
    pid,f=kit
    image=drawing(tmp_path/"p.png")
    back,cut=layers.split(image)
    assert len(cut)==1 and .8<cut[0][0]<1
    # The figure is whole in front and gone behind. The horizon continues where it stood.
    alpha=np.asarray(cut[0][1].getchannel("A"))
    assert alpha[270,670]>250 and alpha[650,620]>250 and alpha[60,60]==0
    assert np.abs(np.asarray(back,int)[270,670]-np.asarray(image,int)[270,400]).max()<30
    assert np.abs(np.asarray(back,int)[590,670]-np.asarray(image,int)[590,400]).max()<30
    key=render.import_asset(pid,tmp_path/"p.png","visual")
    shot=Shot(line="x",visual=key,audio=f["d"],duration=2,motion="parallax")
    seen=frames(render_cut(tmp_path,pid,Cut(title="T",shots=[shot]))/"film.mp4",(960,540))
    assert len(seen)==48
    def edge(x,row):
        ink=np.clip(150-x[row],0,None)
        return (ink*np.arange(len(ink))).sum()/ink.sum()
    # A flat push would keep the middle in place. Here the figure crosses it.
    assert abs(edge(seen[-1],190)-edge(seen[0],190))>8
    steps=np.diff([edge(x,190) for x in seen])
    assert np.abs(steps).max()<2.5
    # Dark pictures and photographs give no clear planes and get a gentle push.
    drawing(tmp_path/"n.png",True)
    assert layers.split(Image.open(tmp_path/"n.png")) is None
    dark=render.import_asset(pid,tmp_path/"n.png","visual")
    assert len(frames(render_cut(tmp_path,pid,Cut(title="T",shots=[shot.model_copy(update=dict(visual=dark))]))/"film.mp4"))==48


def test_neighbours_do_not_repeat_a_move():
    s=lambda motion,**k:Shot(line="x",motion=motion,**k)
    assert render.vary([s("push"),s("push"),s("push"),s("pan"),s("pan"),s("still"),s("still")])==[False,True,False,False,True,False,False]
    # Framing chosen by hand stays as it is.
    assert render.vary([s("push"),s("push",x=.2)])==[False,False]


def pcm(path):
    import wave
    with wave.open(str(path)) as w:
        assert (w.getframerate(),w.getnchannels())==(48000,2)
        return np.frombuffer(w.readframes(w.getnframes()),"<i2").reshape(-1,2).mean(1)/32768


def loud(x,a,b):
    return float(np.sqrt((x[int(a*48000):int(b*48000)]**2).mean()))


def test_stems_offsets_and_ducking(kit,tmp_path):
    pid,f=kit
    ff("-f","lavfi","-i","sine=frequency=900:duration=0.8",tmp_path/"e.wav")
    ff("-f","lavfi","-i","sine=frequency=200:duration=3",tmp_path/"m.wav")
    effect,music=(render.import_asset(pid,tmp_path/n,"audio") for n in ("e.wav","m.wav"))
    # The voice speaks in the first second only. Effects play later and once run over the cut.
    shots=[Shot(line="x",visual=f["a"],audio=f["d"],duration=5,sounds=[Sound(asset=effect,at=3,gain=1),Sound(asset=effect,at=4.6,gain=1)]),
           Shot(line="y",visual=f["b"],audio=f["d"],audio_offset=30,audio_trimmed=True,duration=5)]
    cut=Cut(title="T",shots=shots,music=music,music_gain=.8)
    out=render_cut(tmp_path,pid,cut,False)
    voice,effects,bed=(pcm(out/f"{n}.wav") for n in ("voice","effects","music"))
    assert len(voice)==len(effects)==len(bed)==480000
    assert loud(voice,.1,.9)>.05 and loud(voice,1.2,10)<1e-4
    assert loud(effects,0,2.95)<1e-4 and loud(effects,3.05,3.75)>.05 and loud(effects,4.7,5.1)>.03 and loud(effects,5.7,10)<1e-4
    # Only the voice turns the music down, and the three second piece goes on to the end without a hole.
    assert loud(bed,.4,.9)<.75*loud(bed,2.2,2.9)
    assert loud(bed,3.1,3.7)==pytest.approx(loud(bed,2.2,2.9),rel=.06)
    assert min(loud(bed,a/10,a/10+.1) for a in range(20,78))>.6*loud(bed,2.2,2.9)
    info=json.loads((out/"ffprobe.json").read_text())
    assert next(s for s in info["streams"] if s["codec_type"]=="video")["nb_frames"]=="240"
    tracks=json.loads((out/"timeline.otio").read_text(encoding="utf8"))["tracks"]["children"]
    assert [t["name"] for t in tracks]==["Pictures","Narration","Effects","Music"]
    assert all(sum(c["source_range"]["duration"]["value"] for c in t["children"])==240 for t in tracks)
    # A preview needs no stems.
    assert not list(render_cut(tmp_path,pid,cut).glob("*.wav"))


def test_clean_audio_keeps_its_place(kit,tmp_path):
    pid,f=kit
    shot=Shot(line="x",visual=f["a"],audio=f["d"],audio_offset=.4,audio_trimmed=True,duration=1)
    for clean in (False,True):
        out=render_cut(tmp_path,pid,Cut(title="T",shots=[shot.model_copy(update=dict(clean_audio=clean))]),False)
        x=pcm(out/"voice.wav")
        assert len(x)==48000 and loud(x,0,.5)>.03 and loud(x,.65,1)<.003


def test_subscribe_reminder_is_late_and_small(kit,tmp_path):
    pid,f=kit
    shots=[Shot(line="x",visual=f["a"],audio=f["d"],duration=5) for _ in range(6)]
    plain=frames(render_cut(tmp_path,pid,Cut(title="T",shots=shots))/"film.mp4",(96,54))
    seen=frames(render_cut(tmp_path,pid,Cut(title="T",shots=shots,subscribe="subtle"))/"film.mp4",(96,54))
    assert len(plain)==len(seen)==720
    differs=[i for i,(a,b) in enumerate(zip(plain,seen)) if np.abs(a-b).max()>12]
    assert differs and differs[0]>=.8*720 and differs[-1]<720-24 and 2.4*24<=len(differs)<=5*24
    where=np.abs(seen[differs[len(differs)//2]]-plain[0])>12
    assert where.mean()<.08 and np.argwhere(where)[:,0].max()<14
    # A very short film has no room for it.
    short=Cut(title="T",shots=shots[:1],subscribe="subtle")
    assert len(frames(render_cut(tmp_path,pid,short)/"film.mp4"))==120


@pytest.mark.skipif(not render.nvenc(),reason="No graphics card encoder")
def test_graphics_card_encoder_is_frame_exact(kit,tmp_path):
    pid,f=kit
    shots=[Shot(line="x",visual=f["a"],audio=f["d"],duration=.7,motion="push"),Shot(line="y",visual=f["c"],audio=f["d"],duration=1.03,transition="wipe"),
           Shot(line="z",visual=f["b"],audio=f["d"],duration=.1,audio_trimmed=True)]
    key=lambda:set(p.name for p in (tmp_path/"cache"/pid).glob("*.mp4"))
    seen=frames(render_cut(tmp_path,pid,Cut(title="T",shots=shots,encoder="nvenc"))/"film.mp4")
    assert len(seen)==round(1.83*24)
    first=key()
    other=frames(render_cut(tmp_path,pid,Cut(title="T",shots=shots,encoder="x264"))/"film.mp4")
    assert len(key()-first)==3 and len(other)==len(seen) and np.abs(other-seen).mean()<1.5


def test_a_failing_graphics_card_falls_back_for_the_whole_film(kit,tmp_path,monkeypatch):
    pid,f=kit
    monkeypatch.setattr(render,"encoder_for",lambda cut:cut.encoder)
    used=[]
    real=render.coder
    def coder(encoder,*a):
        used.append(encoder)
        return ["-c:v","h264_nvenc","-preset","nonsense"] if encoder=="nvenc" else real(encoder,*a)
    monkeypatch.setattr(render,"coder",coder)
    shots=[Shot(line="x",visual=v,audio=f["d"],duration=1) for v in (f["a"],f["b"])]
    out=render_cut(tmp_path,pid,Cut(title="T",shots=shots,encoder="nvenc"))
    assert len(frames(out/"film.mp4"))==48 and "nvenc" in used and used.count("x264")==2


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


def test_many_moving_layers_and_long_texts(kit,tmp_path):
    pid,f=kit
    way=dict(enter="pop",leave="slide",x=.123456789,y=.234567891,end_x=.876543211,end_y=.765432109,scale=.123456789,end_scale=.2345678,rotation=12.345)
    # Twelve of these make a command that Windows refuses, unless the graph travels in a file.
    shots=[Shot(line="x",visual=f["a"],audio=f["d"],duration=1,layers=[Layer(asset=f["b"],**way) for _ in range(12)]),
           Shot(line="x",visual=f["a"],audio=f["d"],duration=1,transition="crossfade",layers=[Layer(text="A title that is too long for one line of the card")])]
    seen=frames(render_cut(tmp_path,pid,Cut(title="T",shots=shots))/"film.mp4")
    assert len(seen)==48 and seen[12].min()<100 and seen[40].min()<100
    assert not list((tmp_path/"cache"/pid).glob("*.txt"))


def test_the_check_sees_the_held_frame_of_a_clip(kit):
    from video_forge import studio_assist
    pid,f=kit
    assert studio_assist.sample(pid,f["c"],30)==studio_assist.sample(pid,f["c"],1.99)


def test_a_silent_film_can_be_made(kit,tmp_path):
    pid,f=kit
    ff("-f","lavfi","-i","anullsrc=r=48000:d=1",tmp_path/"quiet.wav")
    shot=Shot(line="x",visual=f["a"],audio=render.import_asset(pid,tmp_path/"quiet.wav","audio"),duration=1)
    ff("-i",render_cut(tmp_path,pid,Cut(title="T",shots=[shot]))/"film.mp4",tmp_path/"film.wav")
    assert np.abs(pcm(tmp_path/"film.wav")).max()<.001


def test_a_turned_photo_stands_upright_in_every_move(kit,tmp_path):
    pid,f=kit
    image=Image.new("RGB",(1280,720),(250,240,220))
    from PIL import ImageDraw
    ImageDraw.Draw(image).ellipse((500,300,700,650),fill=(30,140,140),outline=(20,20,20),width=10)
    image.paste((200,60,0),(0,0,1280,60))
    turn=Image.Exif()
    turn[0x112]=3
    image.save(tmp_path/"phone.jpg",quality=95,exif=turn)
    key=render.import_asset(pid,tmp_path/"phone.jpg","visual")
    shots=[Shot(line="x",visual=key,audio=f["d"],duration=1,motion=m) for m in ("still","parallax")]
    seen=frames(render_cut(tmp_path,pid,Cut(title="T",shots=shots))/"film.mp4")
    assert len(render.depth(pid,shots[1],tmp_path/"cache"/pid))>1
    assert all(x[-1].mean()+60<x[0].mean() for x in (seen[12],seen[36]))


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


def test_a_package_does_not_name_the_folders_of_this_computer(kit,tmp_path):
    pid,f=kit
    task=dict(prompt="Left / right",image_refs=["C:\\Users\\somebody\\media\\a.png","/home/somebody/b.png"],seed=7)
    key=render.import_asset(pid,tmp_path/"a.jpg","visual",dict(provider="Wan2GP",settings=task))
    out=render_cut(tmp_path,pid,Cut(title="T",shots=[Shot(line="x",visual=key,audio=f["d"],duration=1)]),False)
    note=json.loads((out/"assets"/key).with_suffix(".json").read_text(encoding="utf8"))["source"]["settings"]
    assert note==dict(prompt="Left / right",image_refs=["a.png","b.png"],seed=7)
    assert render.receipt(pid,key)["source"]["settings"]==task


def test_new_fields_survive_a_package(client,kit,tmp_path):
    pid,f=kit
    pics=[]
    for i in range(7):
        Image.new("RGB",(320,180),(30*i,90,200-20*i)).save(tmp_path/f"x{i}.png")
        pics.append(render.import_asset(pid,tmp_path/f"x{i}.png","visual"))
    sheet,view,place,style,thumb,bare,ref=pics
    cut=Cut.model_validate(dict(title="New",cast=[dict(id="a"*32,name="Ori",sheet=sheet,views=[dict(asset=view,view="side")])],
        elements=[dict(id="b"*32,kind="place",name="Cave",sheet=place)],style_bible=dict(refs=[style]),
        publish=dict(title="Better title",description="My own words.",tags=["fire"],thumbnail=thumb,thumbnails=[dict(asset=thumb,picture=bare,text="Hot")]),
        shots=[dict(line="One two three",visual=f["a"],audio=f["d"],duration=1.5,cast=["a"*32],elements=["b"*32],references=[ref],
                    sounds=[dict(asset=f["d"],at=.5,name="bell")],layers=[dict(mark="circle",x=.5,y=.5,end_x=.5,end_y=.5)])]))
    store.save(cut,pid,1)
    key=render.render(pid,2,cut,False,quiet)
    out=tmp_path/"outputs"/pid/key
    data=client.get(f"projects/{pid}/exports/{key}/package").content
    names={n.partition("/")[2] for n in zipfile.ZipFile(io.BytesIO(data)).namelist()}
    assert {"voice.wav","effects.wav","music.wav","publish.txt","thumbnail.png","thumbnails/thumbnail-1.png"}<=names
    assert (out/"description.txt").read_text(encoding="utf8")=="Better title\n\nMy own words.\n"
    assert "fire" in (out/"publish.txt").read_text(encoding="utf8")
    r=client.post("import",files={"file":("x.zip",data)}).json()
    new=r["cut"]
    assert r["missing"]==[]
    keys=[new["cast"][0]["views"][0]["asset"],new["elements"][0]["sheet"],new["style_bible"]["refs"][0],new["publish"]["thumbnail"],
          new["publish"]["thumbnails"][0]["picture"],new["shots"][0]["references"][0],new["shots"][0]["sounds"][0]["asset"]]
    assert all(store.media(r["id"],k).is_file() for k in keys) and not set(keys)&{*pics,f["d"]}
    assert new["publish"]["thumbnail"]==new["publish"]["thumbnails"][0]["asset"] and new["shots"][0]["layers"][0]["mark"]=="circle"
    assert new["shots"][0]["elements"]==[new["elements"][0]["id"]]!=["b"*32]
    # The same project without its files: empty slots instead of broken links.
    bare=client.post("import",files={"file":("x.json",(out/"project.json").read_bytes())}).json()
    assert len(bare["missing"])==9 and bare["cut"]["shots"][0]["sounds"]==[] and bare["cut"]["publish"]["thumbnails"]==[]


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
    # Fields of a wrong type stay behind, because the film check and the export would stumble over them.
    odd=send("visual",json.dumps(dict(source=dict(match="yes",model=["x"],provider={},words="no",name="kept")))).json()
    assert odd["missing"]==[] and render.receipt(odd["id"],odd["cut"]["shots"][0]["visual"])["source"]=={"name":"kept"}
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
