"""Sound made in code is measured here. The music and voice models never run in these tests: a stand-in hands back
synthetic audio, so only the work around the models is covered, not how they sound."""
from pathlib import Path

import numpy as np
import pytest

from video_forge import studio_audio as audio, studio_providers as providers, studio_render as render, studio_store as store
from video_forge.config import get_settings
from video_forge.core.models.base import Base
from video_forge.studio_store import Cut, Shot, Sound

RATE=48000


@pytest.fixture
def pid(tmp_path,monkeypatch):
    monkeypatch.setattr(get_settings().storage,"db_path",str(tmp_path/"db.sqlite"))
    monkeypatch.setattr(store,"MEDIA",tmp_path/"media")
    monkeypatch.setattr(store,"ROOT",tmp_path)
    monkeypatch.setattr(render,"ROOT",tmp_path)
    Base.metadata.create_all(store.engine())
    store.setup()
    return store.save(Cut(title="Sound"))["id"]


class Run:
    """The part of studio_jobs.Run that the audio functions use."""
    def __init__(self,pid,cut,work):
        self.pid,self.cut,self.work=pid,cut,work
    def progress(self,n,text):
        pass
    def poll(self):
        pass
    def workdir(self):
        self.work.mkdir(exist_ok=True)
        return self.work
    def change(self,fn,note=""):
        fn(self.cut)


def beats(seconds,bpm=100,seed=1):
    """A drum on every beat over a soft chord, stereo."""
    n=int(seconds*RATE)
    t=np.arange(n)/RATE
    phase=t%(60/bpm)
    x=.4*np.exp(-phase*25)*np.sin(2*np.pi*90*phase)+.06*np.sin(2*np.pi*220*t)+.04*np.sin(2*np.pi*330*t)
    return np.stack([x,x*.9])+np.random.default_rng(seed).normal(0,.001,(2,n))


def level(x,size=RATE//10):
    n=x.shape[-1]//size
    return np.sqrt((np.atleast_2d(x)[:,:n*size]**2).mean(0).reshape(n,size).mean(1))


def test_effects_are_clean_and_repeatable():
    rows=audio.sounds()
    assert len(rows)>=18 and len({r["name"] for r in rows})==len(rows)
    for r in rows:
        x=audio.samples(r["name"])
        peak=20*np.log10(np.abs(x).max())
        assert -12<peak<=-2.9,r["name"]
        assert abs(x[0])<.002 and abs(x[-1])<.002 and abs(x.mean())<.002,r["name"]
        assert np.isfinite(x).all() and .05<len(x)/RATE<=8,r["name"]
    audio.samples.cache_clear()
    again=audio.samples("thunder")
    audio.samples.cache_clear()
    assert np.array_equal(again,audio.samples("thunder"))


def test_an_effect_is_filed_once_with_its_receipt(pid):
    key=audio.make_sound(pid,"bell")
    assert audio.make_sound(pid,"bell")==key and len(list((store.MEDIA/pid).glob("*.wav")))==1
    note=render.receipt(pid,key)
    assert note["source"]["provider"]=="VideoForge" and note["probe"]["streams"][0]["sample_rate"]=="48000"
    with pytest.raises((KeyError,ValueError)):
        audio.make_sound(pid,"no such sound")


def test_effects_stay_sparse(pid):
    lines=["Thunder rolled over the plain.","Rain fell all night.","He thought for a while.","The fire kept burning.","A bell rang in the town."]
    shots=[Shot(line=lines[i%5]) for i in range(30)]
    plan=audio.pick(pid,shots)
    assert 5<=len(plan)<=10
    names=[{x[0] for x in plan.get(s.id,[])} for s in shots]
    assert not any(a&b for a,b in zip(names,names[1:]))
    assert all(.15<=gain<=.4 and len(row)<=2 for row in plan.values() for _,_,gain in row)
    # A note from the script is a wish and is met. Approved shots and own sounds are left alone.
    wish=[Shot(line="Quiet.",sound_note="distant thunder"),Shot(line="Thunder!",approved=True),
          Shot(line="Rain fell.",sounds=[Sound(asset="a"*32+".wav",name="rain")])]
    assert list(audio.pick(pid,wish))==[wish[0].id]
    assert audio.pick(pid,[Shot(line="Prices doubled in ten years.")])=={}


def test_place_sounds_fills_the_shots(pid,tmp_path):
    cut=Cut(title="T",shots=[Shot(line="Thunder rolled.",sound_note="thunder"),Shot(line="Nothing here.")])
    assert audio.place_sounds(Run(pid,cut,tmp_path/"w"),cut)==1
    sound=cut.shots[0].sounds[0]
    assert sound.name=="thunder" and store.media(pid,sound.asset).is_file() and not cut.shots[1].sounds


def test_loop_keeps_level_and_beat():
    # 21.37 s is no whole number of beats at 100 per minute.
    x=audio.loop(beats(21.37))
    twice=np.concatenate([x,x],1)
    at=x.shape[1]
    beat=int(.6*RATE)
    # The drum hits stay on the grid across the joint.
    hit=level(twice[:1],240)
    peaks=np.flatnonzero((hit[1:-1]>hit[:-2])&(hit[1:-1]>=hit[2:])&(hit[1:-1]>.6*hit.max()))*240
    near=np.diff(peaks[(peaks>at-3*RATE)&(peaks<at+3*RATE)])
    near=near[near>beat/2]
    assert len(near)>=7 and np.abs(near-beat).max()<=.02*RATE
    # No click and no hole at the joint or inside the blend.
    step=np.abs(np.diff(twice[0]))
    assert step[at-50:at+50].max()<=step.max() and step[at-1]<.03
    loud=level(twice,beat)[1:-1]
    assert loud.min()>.8*np.median(loud) and loud.max()<1.25*np.median(loud)


def test_bed_has_the_exact_length(tmp_path):
    piece=audio.write_wav(tmp_path/"m.wav",beats(12))
    for seconds,looped in ((5,False),(12,False),(41.5,False),(41.5,True)):
        out=audio.bed(piece,seconds,tmp_path/"bed.wav",looped)
        x=audio.decode(out)
        assert x.shape[1]==round(seconds*RATE)
        assert level(x,RATE)[:-1].min()>.02
    with pytest.raises(ValueError,match="empty"):
        audio.bed(audio.write_wav(tmp_path/"s.wav",np.zeros((2,100))),5,tmp_path/"bed.wav")


def test_music_with_a_stand_in_for_the_model(pid,tmp_path,monkeypatch):
    cut=Cut(title="Night",shots=[Shot(line="a",duration=40),Shot(line="b",duration=50)])
    task=audio.music_task(cut,"calm and mysterious, 80 bpm")
    assert task["duration_seconds"]>=90 and task["custom_settings"]["bpm"]==80 and "no vocals" in task["alt_prompt"]
    assert audio.music_task(cut,"calm")["seed"]==audio.music_task(cut,"calm")["seed"]
    cut.shots[1].duration=1100
    assert audio.music_task(cut)["duration_seconds"]<=audio.music_task(cut,seconds=5000)["duration_seconds"]<=360
    def stand_in(pid,tasks,work,on_step,on_asset,poll):
        file=audio.write_wav(tmp_path/"raw.wav",beats(30))
        on_step(0,1,8)
        on_asset(0,render.import_asset(pid,file,"audio",dict(provider="stand-in")))
        return {}
    monkeypatch.setattr(providers,"wan_batch",stand_in)
    key=audio.make_music(Run(pid,cut,tmp_path/"w"),cut,"calm")
    source=render.receipt(pid,key)["source"]
    assert cut.music==key and source["loop"] and source["license"] and source["prompt"] and source["seed"]>=0
    # The raw result does not stay behind.
    assert [p.name for p in (store.MEDIA/pid).glob("*.wav")]==[key]
    with pytest.raises(ValueError,match="silence"):
        audio.finish_music(pid,audio.write_wav(tmp_path/"q.wav",np.zeros((2,20*RATE))),90,task)
    monkeypatch.setattr(providers,"wan_batch",lambda *a:{0:"The card ran out of memory"})
    with pytest.raises(ValueError,match="out of memory"):
        audio.make_music(Run(pid,cut,tmp_path/"w"),cut)


def talk(answers):
    """A stand-in for the word timing helper. Each answer is how well a recording matches."""
    class Aligner:
        reason="stand-in"
        def __enter__(self):
            return self
        def __exit__(self,*_):
            pass
        def ask(self,path,words):
            match=answers.pop(0)
            return None if match is None else dict(match=match,heard="",words=[[i*.2,i*.2+.15,1] for i in range(len(words))])
    return Aligner


def test_second_narrator_with_a_stand_in_for_the_model(pid,tmp_path,monkeypatch):
    seen=[]
    def stand_in(pid,tasks,work,on_step,on_asset,poll):
        seen.append(tasks)
        for i,_ in enumerate(tasks):
            x=np.concatenate([np.zeros(RATE),.2*np.sin(np.arange(2*RATE)*.05),np.zeros(RATE)])
            on_asset(i,render.import_asset(pid,audio.write_wav(tmp_path/"v.wav",x),"audio"))
        return {}
    monkeypatch.setattr(providers,"wan_batch",stand_in)
    cut=Cut(title="T",voice="am_ryan",delivery="calm",pronunciations={"Ori":"Oh ree"},voice_speed=1.25,
            shots=[Shot(line="Ori saw a lion.",pause=.5,delivery="whispering"),Shot(line="It ran."),Shot(line="He hid.")])
    # The second line is made twice and gets better. The third stays poor, so the better try is kept.
    monkeypatch.setattr(audio,"Aligner",talk([1,.3,.5,.95,.4]))
    told=[]
    patches=audio.narrate_qwen(pid,cut,cut.shots,tmp_path/"w",lambda s,p:told.append(s.id))
    assert [len(t) for t in seen]==[3,2] and set(patches)=={s.id for s in cut.shots}==set(told)
    first=seen[0][0]
    assert first["prompt"]=="Oh ree saw a lion." and first["alt_prompt"]=="whispering" and first["model_mode"]=="ryan"
    assert seen[0][1]["alt_prompt"]=="calm" and seen[1][0]["seed"]!=seen[0][1]["seed"]
    notes=[render.receipt(pid,patches[s.id]["audio"]) for s in cut.shots]
    assert [n["source"]["match"] for n in notes]==[1,.95,.5]
    assert [w[0] for w in notes[0]["source"]["words"]]==["Ori","saw","a","lion."]
    seconds=float(notes[0]["probe"]["format"]["duration"])
    # Two seconds of voice, faster by a quarter, with short silences left at both ends.
    assert 1.6<seconds<2.2 and patches[cut.shots[0].id]["duration"]==pytest.approx(seconds+.5,abs=.01)
    shot=cut.shots[2].model_copy(update=dict(patches[cut.shots[2].id],visual=""))
    assert any("may not say" in w for w in render.qc(pid,Cut(title="T",shots=[shot])))


def test_poor_recordings_survive_an_engine_that_stops(pid,tmp_path,monkeypatch):
    calls=[]
    def stand_in(pid,tasks,work,on_step,on_asset,poll):
        calls.append(len(tasks))
        if len(calls)>1:
            raise RuntimeError("The engine stopped")
        for i,_ in enumerate(tasks):
            on_asset(i,render.import_asset(pid,audio.write_wav(tmp_path/"v.wav",.2*np.sin(np.arange(2*RATE)*.05)),"audio"))
        return {}
    monkeypatch.setattr(providers,"wan_batch",stand_in)
    monkeypatch.setattr(audio,"Aligner",talk([1,.5]))
    cut=Cut(title="T",shots=[Shot(line="It ran."),Shot(line="He hid.")])
    assert len(audio.narrate_qwen(pid,cut,cut.shots,tmp_path/"w"))==2 and calls==[2,1]


def test_word_times_are_marked_when_they_are_estimates(pid,tmp_path,monkeypatch):
    words,method,match=audio.word_times(talk([None])(),tmp_path/"x.wav","One two, three.",{},3)
    assert "estimated" in method and match is None
    assert [w[0] for w in words]==["One","two,","three."] and words[0][1]==0 and words[-1][2]==pytest.approx(3,abs=.01)
    assert audio.speaker("am_aiden")=="aiden" and audio.speaker("af_heart")=="aiden"


@pytest.mark.skipif(not providers.VOICE_PYTHON.is_file(),reason="Kokoro is not installed")
def test_aligner_finds_real_words(pid,tmp_path):
    """The real aligner on the processor against a real recording whose word times are known."""
    line="In 1969, two people walked on the moon."
    cut=Cut(title="T",shots=[Shot(line=line)])
    patch=providers.narrate(pid,cut,cut.shots,tmp_path/"voice")[cut.shots[0].id]
    known=render.receipt(pid,patch["audio"])["source"]["words"]
    path=store.media(pid,patch["audio"])
    with audio.Aligner() as aligner:
        if not aligner.proc:
            pytest.skip(aligner.reason)
        words,method,match=audio.word_times(aligner,path,line,{},patch["duration"])
        assert "aligned" in method and match>=audio.GOOD
        assert [w[0] for w in words]==line.split()
        assert max(abs(a[1]-b[1]) for a,b in zip(words,known))<.2
        # Another sentence is recognised as not being this one.
        assert audio.word_times(aligner,path,"Bread needs flour and a hot oven.",{},patch["duration"])[2]<.5


def test_clean_removes_rumble_and_hiss_but_not_the_voice(tmp_path):
    n=3*RATE
    t=np.arange(n)/RATE
    voice=np.where((t>1)&(t<2),.2*np.sin(2*np.pi*(200+400*t)*t),0)
    noisy=voice+.05*np.sin(2*np.pi*40*t)+np.random.default_rng(2).normal(0,.004,n)
    out=audio.clean(audio.write_wav(tmp_path/"in.wav",noisy),tmp_path/"out.wav")
    a,b=audio.decode(tmp_path/"in.wav").mean(0),audio.decode(out).mean(0)
    assert abs(len(a)-len(b))<=1
    quiet=slice(int(.4*RATE),int(.8*RATE))
    assert b[quiet].std()<.35*a[quiet].std()
    middle=slice(int(1.3*RATE),int(1.8*RATE))
    assert b[middle].std()==pytest.approx(a[middle].std(),rel=.12)
    # Nothing moves in time, otherwise word times and captions would be off.
    size=len(a)*2
    lag=int(np.fft.irfft(np.fft.rfft(b,size)*np.conj(np.fft.rfft(voice,size)),size).argmax())
    assert min(lag,size-lag)<=2


def test_align_script_spells_numbers():
    import importlib.util
    path=Path(audio.__file__).parents[2]/"scripts/studio_align.py"
    source=path.read_text(encoding="utf8")
    # torch lives in the engine's Python only, so just the spelling is loaded here.
    if "\nimport torch" in source:
        pytest.skip("The script loads torch at the top")
    spec=importlib.util.spec_from_file_location("studio_align",path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert "nineteen" in module.spell("1969",True).lower() and "percent" in module.spell("20%").lower()
