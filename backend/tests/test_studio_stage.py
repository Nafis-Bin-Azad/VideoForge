import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import get_args

import pytest
from PIL import Image, ImageChops, ImageStat

from video_forge import studio_stage as stage, studio_store as store
from video_forge.studio_render import run
from video_forge.studio_store import Actor, Cut, Prop, Shot, Stage

PID="a"*32
SMALL=(320,180)


def options(model,field):
    return get_args(model.model_fields[field].annotation)


def difference(a,b):
    return sum(ImageStat.Stat(ImageChops.difference(a,b)).mean)


def feet(actor,t,duration=4,size=(960,540)):
    return stage.blocking(actor,0,1,t,duration,*size)


@pytest.fixture
def media(tmp_path,monkeypatch):
    monkeypatch.setattr(store,"MEDIA",tmp_path/"media")
    return tmp_path/"media"


@pytest.mark.parametrize("backdrop",options(Stage,"backdrop"))
def test_backdrops_live(backdrop):
    picture=Image.effect_mandelbrot((300,200),(-2,-1.5,1,1.5),60).convert("RGB")
    spec=Stage(backdrop=backdrop)
    early,late=(stage.frame(spec,t,4,SMALL,picture) for t in (0,2))
    assert early.size==SMALL and early.mode=="RGB"
    assert difference(early,late)>.05
    assert early.tobytes()==stage.frame(spec,0,4,SMALL,picture).tobytes()


@pytest.mark.parametrize("field",["action","mood","facing","outfit","rig"])
def test_every_actor_option_reads_differently(field):
    pictures=[stage.frame(Stage(actors=[Actor(**{field:value,"x":.3,"to_x":.6 if value in ("walk","run") else .3})]),1,4,SMALL)
              for value in options(Actor,field)]
    for i,a in enumerate(pictures):
        for b in pictures[i+1:]:
            assert a.tobytes()!=b.tobytes()


@pytest.mark.parametrize("kind",options(Prop,"kind"))
def test_props_pop_in_and_stay_in_frame(kind):
    prop=Prop(kind=kind,text="A very long caption, unbreakablewordsthatneverend"[:60],values=[3,-1,1200],x=1,y=0,size=4,at=.5)
    empty=stage.frame(Stage(backdrop="paper"),1,4,SMALL)
    assert stage.frame(Stage(props=[prop]),1,4,SMALL).tobytes()==empty.tobytes()
    assert difference(stage.frame(Stage(props=[prop]),3,4,SMALL),stage.frame(Stage(),3,4,SMALL))>.5
    for w,h in ((960,540),(540,960)):
        x,y,s,*_=stage.placed(prop,w,h,None,[])
        assert 0<x<w and 0<y<h and s<=4


DIAGRAMS={"bars":("a, b, c",[3,-1,1200]),"linechart":("1900, 1950, 2000",[3,18,64]),"timeline":("Fire, Farming, Steam",[-400000,-9000,1712]),
          "route":("London, Cairo, Mumbai",[]),"versus":("Lion, House cat",[190,4.5]),"counter":("people",[8100])}


@pytest.mark.parametrize("kind",DIAGRAMS)
def test_diagrams_build_up_and_then_hold(kind):
    """Plain objects stand in for Prop, so this also runs before the project format knows a new kind."""
    text,values=DIAGRAMS[kind]
    def at(t,**k):
        prop=SimpleNamespace(**(dict(kind=kind,x=.5,y=.48,size=2,at=0,text=text,values=values)|k))
        # Paper has little else going on, so what changes is the diagram.
        return stage.frame(SimpleNamespace(backdrop="paper",background="",actors=[],props=[prop]),t,4,SMALL)
    empty=stage.frame(Stage(),3.8,4,SMALL)
    assert difference(at(3.8),empty)>8
    build,rest=difference(at(.5),at(1.6)),difference(at(3.3),at(3.5))
    assert build>2*rest
    # Later text and values make a different picture.
    if values:
        assert difference(at(3.8),at(3.8,values=[v*2+7 for v in values[::-1]]))>.2
    assert difference(at(3.8),at(3.8,text="x, y, z"))>.1
    for size in ((960,540),(540,960)):
        x,y,s,*_=stage.placed(SimpleNamespace(kind=kind,x=1,y=0,size=4,text=text),*size,None,[])
        half,up,down=stage.PROPS[kind][1:]
        assert x+half*s<=size[0] and x-half*s>=0 and y-up*s>=0 and y+down*s<=size[1]


def test_running_numbers_end_exactly():
    assert stage.count_text(12.5,12.5)=="12.5" and stage.count_text(3,12.5)=="3.0" and stage.count_text(1234567,1234567)=="1,234,567"
    assert stage.along([(0,0),(10,0),(10,10)],.75)==[(0,0),(10,0),(10,5)] and stage.along([(0,0),(4,4)],1)[-1]==(4,4)


def test_diagrams_say_what_they_miss(tmp_path):
    for kind,text,values,message in (("linechart","",[1],"two values"),("timeline","Fire",[],"two moments"),("route","London",[],"two places"),
                                     ("versus","Lion",[1,2],"two names"),("counter","people",[],"count to")):
        prop=SimpleNamespace(kind=kind,text=text,values=values)
        shot=SimpleNamespace(stage=SimpleNamespace(backdrop="paper",background="",props=[prop]))
        with pytest.raises(ValueError,match=message):
            stage.perform(PID,Cut(title="x"),shot,tmp_path,lambda: None)


def test_people_can_pop_in_at_any_size():
    image=Image.new("RGB",(400,400))
    for size in (1,1.6,3.55):
        for i in range(40,201):
            for side in (1,.12,-1):
                stage.actor(stage.Pen(image,200,380,size*i/1000,side),.5,outfit="modern")
    stage.frame(Stage(actors=[Actor(outfit="modern",x=.5,size=1.6,at=.31)]),.31*5.3+.02,5.3,(1920,1080))


def test_transparent_background_shows_paper(tmp_path):
    Image.new("RGBA",(64,36),(0,0,0,0)).save(tmp_path/"clear.png")
    try:
        stage._load("{}",1,SMALL,str(tmp_path/"clear.png"))
        assert stage._scene["background"].getpixel((5,5))==(255,243,212)
    finally:
        stage._scene.clear()


def test_movement_is_eased_and_steps_only_while_moving():
    walker=Actor(x=.1,to_x=.7,action="walk",facing="left")
    states=[feet(walker,i/24,8) for i in range(193)]
    x=[s.x for s in states]
    steps=[b-a for a,b in zip(x,x[1:])]
    assert min(steps)>=0 and steps[0]<max(steps)*.2
    assert states[0].stride==0 and max(s.stride for s in states)==1 and states[-1].stride==0
    assert states[40].side==1 and states[-1].side==-1
    assert abs(x[-1]-.7*960)<1
    still=[feet(Actor(x=.4,to_x=.4,action="run"),t) for t in (0,1,3)]
    assert all(s.stride==0 and s.cycle==0 for s in still)
    assert feet(Actor(at=.5),1) is None and feet(Actor(at=.5),3).pop==pytest.approx(1,abs=.01)


@pytest.mark.parametrize("gait",["walk","run"])
def test_planted_foot_does_not_slide(gait):
    class Tracks:
        def line(self,pts,width):
            tracks.append(pts[2])
    planted=[]
    for i in range(10):
        tracks=[]
        cycle=stage.GAITS[gait][0]*i/10
        stage.legs(Tracks(),(0,-64),cycle,gait,1,0)
        assert tracks[0][1]==-3
        planted.append(cycle*stage.cycle_length(gait)+tracks[0][0])
    assert max(planted)-min(planted)<1e-6


@pytest.mark.parametrize("size",[(960,540),(540,960)])
def test_faces_stay_in_frame(size):
    for x in (0,.3,1):
        for y in (.2,.9,1.6):
            for scale in (.3,1.6,5):
                s=feet(Actor(x=x,to_x=x,y=y,size=scale),1,size=size)
                assert 0<s.x<size[0] and 0<s.foot-163*s.size<size[1]


def test_wrapping_fits():
    for text in ("Wait, who invented talking to each other?","X"*60):
        rows,size,w,h=stage.fitted(text,30,200,90)
        assert (w<=200 and h<=90) or size<7
        assert "".join(rows.split())=="".join(text.split())


def test_portrait(tmp_path):
    sheets=[]
    for rig in ("scout","friend"):
        path=stage.portrait(rig,tmp_path/f"{rig}.png")
        with Image.open(path) as image:
            assert image.format=="PNG" and image.size==(1024,1024)
            paper=Image.new("RGB",image.size,stage.PAPER)
            l,t,r,b=ImageChops.difference(image,paper).getbbox()
            assert l>40 and t>40 and r<984 and b<1000 and b-t>800
            sheets.append(image.tobytes())
    assert sheets[0]!=sheets[1]
    with pytest.raises(ValueError,match="reference sheet"):
        stage.portrait("robot",tmp_path/"x.png")


def test_refuses_unfinished_stages(tmp_path):
    for spec,message in ((None,"no stage"),(Stage(backdrop="asset"),"background"),
                         (Stage(props=[Prop(kind="bars")]),"value"),(Stage(props=[Prop(kind="label",text=" ")]),"text")):
        with pytest.raises(ValueError,match=message):
            stage.perform(PID,Cut(title="x"),Shot(line="x",stage=spec),tmp_path,lambda: None)


def test_perform_from_a_thread(media,tmp_path):
    image=media/PID/("b"*32+".png")
    image.parent.mkdir(parents=True)
    Image.radial_gradient("L").convert("RGB").save(image)
    spec=Stage(backdrop="asset",background=image.name,actors=[Actor(x=.2,to_x=.6,action="walk")])
    polls=[]
    with ThreadPoolExecutor(1) as thread:
        key=thread.submit(stage.perform,PID,Cut(title="x",aspect="9:16",fps=30),Shot(line="x",duration=.5,stage=spec),
                          tmp_path/"work",lambda: polls.append(1)).result(60)
    path=store.media(PID,key)
    info=json.loads(run("ffprobe","-v","error","-count_frames","-show_streams","-of","json",str(path)))["streams"][0]
    assert (info["codec_name"],info["width"],info["height"],info["pix_fmt"],info["color_range"])==("h264",1080,1920,"yuv420p","tv")
    assert info["nb_read_frames"]=="15" and info["avg_frame_rate"]=="30/1"
    source=json.loads(path.with_suffix(".json").read_text(encoding="utf8"))["source"]
    assert source["provider"]=="stage" and source["cost_credits"]==0 and source["stage"]==spec.model_dump()
    assert polls and not list((tmp_path/"work").glob("*.mp4"))


def test_encoder_failure_is_reported(media,tmp_path,monkeypatch):
    real=stage.subprocess.Popen
    def broken(cmd,**options):
        return real([*cmd[:-1],"-c:v","no_such_codec",cmd[-1]],**options) if cmd[0]=="ffmpeg" else real(cmd,**options)
    monkeypatch.setattr(stage.subprocess,"Popen",broken)
    with pytest.raises(ValueError,match="no_such_codec"):
        stage.perform(PID,Cut(title="x"),Shot(line="x",duration=1,stage=Stage()),tmp_path,lambda: None)


def test_cancel_stops_everything(media,tmp_path):
    started=time.monotonic()
    calls=[]
    def poll():
        calls.append(1)
        if len(calls)>2:
            raise InterruptedError()
    with pytest.raises(InterruptedError):
        stage.perform(PID,Cut(title="x"),Shot(line="x",duration=600,stage=Stage()),tmp_path,poll)
    assert time.monotonic()-started<20
    assert not list(tmp_path.glob("*.mp4")) and not (media/PID).exists()
    assert threading.active_count()<20
