"""Drafting, planning, writers and handoff with a scripted writer. No model, network or GPU is used."""
import json
import random
import re
import sys

import pytest
from fastapi.testclient import TestClient

from video_forge import studio_assist, studio_jobs, studio_research, studio_script as script, studio_store as store, studio_writers as writers
from video_forge.app import create_app
from video_forge.config import get_settings
from video_forge.core.models.base import Base
from video_forge.studio_store import Character, Cut, Shot

RIGS=[Character(name="Ori",look="red scarf",rig="scout"),Character(name="Una",look="teal scarf",rig="friend")]
NOUNS="spear river mammoth ladder shell drum basket torch feather boulder canoe kettle rope mask whistle ember".split()
VERBS="drops lifts chases paints hides swaps breaks carries mends steals".split()


def scripted(prompt,schema,writer="ollama",temperature=.7):
    """Stands in for a model, including habits such as numbering, repeats and wrong counts."""
    keys=set(schema["properties"])
    scripted.n+=1
    n=scripted.n
    if "chapters" in keys and "hook" in keys:
        count=schema["properties"]["chapters"]["minItems"]
        return dict(question="Who spoke first?",answer="Everybody, with their hands.",hook="A lion yawns.",chapters=[
            dict(title=f"Chapter {i+1}: The {NOUNS[i]} trick",purpose="It changes what we believe about talking",story="A lost canoe",
                 facts=[f"The {NOUNS[i]} was found near water long ago",f"About 99{i} people were never counted"],importance=i%5+1) for i in range(count)])
    if "narration" in keys:
        target=int(re.search(r"Length: about (\d+)",prompt)[1])
        words=[f"1. Ori {VERBS[n%10]} a {NOUNS[n%16]} called number{n}."]
        dice=random.Random(n)
        while len(" ".join(words).split())<target:
            words.append(" ".join("".join(dice.choices("bcdfglmnprst",k=3))+"o" for _ in range(dice.randint(4,11))).capitalize()+".")
        return dict(narration=" ".join(words))
    if "shots" in keys:
        jobs=json.loads(re.search(r"^\[\{.*\}\]",prompt,re.S|re.M)[0])
        fields=schema["properties"]["shots"]["items"]["properties"]
        if "scene" in fields:
            out=[dict(shot=j["shot"],scene=f"{'Ori' if j['shot']%2 else 'Una'} "+" ".join("".join(random.Random(n*99+j['shot']*7+k).choices("bcdfglmnprst",k=5))+"o" for k in range(12))+(" beside the clay oven" if j["shot"]%3==0 else ""),
                      sound="wooden door creaks" if j["shot"]%2 else "sad music",kind=("gesture","picture","map")[j["shot"]%3],moving=j["shot"]%2==0) for j in jobs]
            if n%3==0:
                out[0]["scene"]="A sign that reads HELLO stands beside a very happy walking man"
            return dict(shots=out)
        return dict(shots=[dict(shot=j["shot"],backdrop="savanna",actors=[dict(name=a,action="wave",mood="happy") for a in [*j["actors"],"Stranger"]],
                                props=["idea","tree"]) for j in jobs])
    if "things" in keys:
        return dict(things=[dict(name="The Clay Oven",kind="object",look="a round brown oven of clay"),dict(name="sign",kind="prop",look="a sign that reads STOP"),
                            dict(name="moon gate",kind="place",look="a round stone gate"),"nonsense"])
    if "motions" in keys:
        jobs=json.loads(re.search(r"^\[\{.*\}\]",prompt,re.S|re.M)[0])
        return dict(motions=[dict(shot=j["shot"],motion="Ori runs from left to right while the smoke drifts and the camera holds still.") for j in jobs])
    if "people" in keys:
        return dict(people=[dict(name="Bo 2",hair="tall hair",clothes="green coat",colour="Green"),dict(name="Bo",hair="x",clothes="y",colour="blue"),
                            dict(name="Mina",hair="long braid",clothes="gold cape",colour="gold")])
    raise AssertionError(keys)


@pytest.fixture(autouse=True)
def writer(monkeypatch):
    scripted.n=0
    monkeypatch.setattr(script,"ask",scripted)


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(get_settings().storage,"db_path",str(tmp_path/"db.sqlite"))
    monkeypatch.setattr(store,"MEDIA",tmp_path/"assets")
    Base.metadata.create_all(store.engine())
    studio_jobs.recover()
    return TestClient(create_app(),base_url="http://127.0.0.1:8003/api/studio")


def test_split_never_changes_words():
    text=('You are standing in tall grass. Dr. Smith is ahead, humming, and he has not seen the lion! "Run," you whisper, '
          "because shouting would wake it. He turns around, annoyed, rubbing his shoulder, and then he sees your finger, which is "
          "pointing past him at two yellow eyes that have been watching both of you for quite some time now without blinking.\n\nHeading\n\nEnd.")
    lines=script.split_script(text)
    assert " ".join(lines).split()==text.split()
    assert "Heading" in lines and max(len(x.split()) for x in lines)<=24
    assert not any(x.endswith("Dr.") for x in lines)
    for n in (1,7,20,40):
        assert len(script.divide(text,n))==n and " ".join(script.divide(text,n)).split()==text.split()
    assert script.split_script("  ")==[]
    assert len(script.split_script(text*60))>200


def test_cleaning_and_checks():
    assert script.tidy("## Title\n1. Shot 3: **Run** now [2] (Smith et al. 2020).\n- Go \U0001f600")=="Run now. Go"
    assert script.numbers("In 75,000 and 3.5.")=={"75000","3.5"}
    assert any("not in the facts" in f for f in script.faults("There were 412 of them "*3,12,[],{"75000"},False))
    assert any("dive" in f for f in script.faults("Let's dive in to the river now",7,[],set(),False))
    kept,gone=script.fresh_only("He points at the lion in the grass. Then he runs.",["He pointed at the lion in the grass."])
    assert kept=="Then he runs." and gone
    speech='Your friend shouts "Stop!" You freeze. She whispers, "It is behind you." (It is a lion.) "Run (now.)" Ok.'
    assert script.fresh_only(speech,[])[0]==speech and len(script.sentences(speech))==6
    assert script.scene_faults("Ori holds a sign that reads danger near the river",[])
    assert sum(script.share([1,5,3],250,3))==250


def test_chapter_names_lose_only_their_numbering():
    for title in ("Action at Dawn","Acting Without Words","Partners in Crime","Part-time Hunters","Sections of a Wall",
                  "10,000 Years of Bread","1066 and the Arrow","1066: The Arrow","2.5 Million Years","Ivy Walls"):
        assert script.heading(title,set())==title
    for title,clean in {"Chapter 3: Fire":"Fire","Part II. Smoke":"Smoke","3. Bread":"Bread","5 - Fish":"Fish","I. Fire":"Fire",
                        "Chapter: Ash":"Ash","Chapter 4":"Chapter",'"Act 2 - Salt"':"Salt"}.items():
        assert script.heading(title,set())==clean


def test_long_registers_reach_the_writer(monkeypatch):
    notes="\n".join(f"Claim {i} is about a very old loaf of bread. [{i}]" for i in range(420))
    abstracts=[dict(title="Paper",doi="10.1/x",evidence="An abstract about ovens.")]
    cut=Cut(title="Bread",sources=notes,evidence=abstracts,shots=[Shot(line="Bread is old.")])
    assert 14000<len(notes)<22000
    assert "Claim 419 " in script.evidence(cut) and "ovens" in script.evidence(cut) and not script.unread(cut)
    seen=[]
    monkeypatch.setattr(studio_research,"ask",lambda prompt,*a,**k:seen.append(prompt) or dict(review=[]))
    studio_research.verify(cut,lambda n,m:None)
    assert "Claim 419 " in seen[0] and "ovens" in seen[0]
    cut.sources=notes*3
    assert len(script.evidence(cut))==22000 and "first 22,000 of" in script.unread(cut)
    cut.writer="claude"
    assert script.evidence(cut).startswith(cut.sources) and not script.unread(cut)


@pytest.mark.parametrize("count,seconds,mood",[(6,30,"light"),(24,70,"balanced"),(250,720,"rich"),(300,900,"balanced")])
def test_draft_is_exact_and_varied(count,seconds,mood):
    cut=Cut(title="Before words",sources="Notes 1. Something true.",target_shots=count,target_seconds=seconds,cast=RIGS,animation=mood)
    shots,cast=script.draft(cut,lambda n,m:None)
    assert len(shots)==count and cast==RIGS and not cut.shots
    done=Cut.model_validate(cut.model_dump()|dict(shots=[s.model_dump() for s in shots]))
    assert sum(s.duration for s in shots)<=seconds+.01
    words=sum(len(s.line.split()) for s in shots)
    assert abs(words/(seconds*2.4)-1)<.2
    assert not any(re.match(r"\W*\d+[.):]",s.line) for s in shots) and all(s.prompt and "reads" not in s.prompt for s in shots)
    titles=list(dict.fromkeys(s.chapter for s in shots))
    assert len(titles)==script.chapter_count(count) and not any(t.startswith("Chapter") for t in titles)
    assert not any("99" in f for f in titles)
    ids={c.name:c.id for c in cast}
    for i,s in enumerate(shots):
        if s.provider=="local":
            assert s.cast==[ids[n] for n in ids if re.search(rf"\b{n}\b",s.prompt)]
        else:
            assert s.stage.actors or any(p.kind=="map" for p in s.stage.props)
            assert {a.rig for a in s.stage.actors}<={c.rig for c in cast if c.id in s.cast}
        if i:
            a,b=shots[i-1],s
            assert (s.transition=="crossfade")==(a.chapter!=b.chapter)
            if not (a.clip or b.clip or a.stage or b.stage):
                assert script.camera(a)!=script.camera(b)
            assert not (a.clip and b.clip)
    if count>=24:
        assert any(s.provider=="stage" for s in shots) and any(s.clip for s in shots)
        assert sum(s.clip for s in shots)<=count*.16
    assert done.shots


def test_draft_proposes_cast_without_rigs():
    cut=Cut(title="Tea",sources="True notes here.",target_shots=8,target_seconds=30)
    shots,cast=script.draft(cut,lambda n,m:None)
    assert [c.name for c in cast]==["Bo","Mina"] and all("Signature colour" in c.look and not c.rig for c in cast)
    assert not any(s.stage and s.stage.actors for s in shots)
    for bad in (dict(sources=""),dict(target_shots=300),dict(shots=[Shot(line="x")])):
        with pytest.raises(ValueError):
            script.draft(cut.model_copy(update=bad),lambda n,m:None)


def test_plan_leaves_narration_and_locked_shots(monkeypatch):
    shots=[Shot(line=f"Line {i} is spoken here.",chapter="One",prompt="Kept" if i==2 else "",approved=i==1,
                provider="higgsfield" if i==3 else "local") for i in range(12)]
    cut=Cut(title="Mine",shots=shots,cast=RIGS)
    out=script.plan(cut,set(),lambda n,m:None)
    assert set(out)=={s.id for i,s in enumerate(shots) if i not in (1,2)}
    assert all("line" not in v and v["prompt"] for v in out.values())
    assert "provider" not in out[shots[3].id]
    assert set(script.plan(cut,{shots[2].id},lambda n,m:None))=={shots[2].id}
    assert cut.shots[0].prompt==""
    def direct(now):
        for s in now.shots:
            for k,v in out.get(s.id,{}).items():
                setattr(s,k,v)
        return Cut.model_validate(now.model_dump())
    assert len(direct(cut).shots)==12


STUB='''import sys,json,os,pathlib
text=sys.stdin.buffer.read().decode("utf8")
args=sys.argv[1:]
assert not os.listdir(".") and not any(k in os.environ for k in ("MY_API_KEY","ANTHROPIC_API_KEY"))
mode="login" if "LOGIN" in text else "slow" if "SLOW" in text else "bad" if "BAD" in text else "ok"
if mode=="slow":
    import time; time.sleep(60)
body="Sure!\\n```json\\n"+json.dumps({"x":"caf\\u00e9"} if mode=="ok" else {"y":1})+"\\n```"
if args and args[0]=="exec":
    if mode=="login": sys.exit("Not logged in")
    pathlib.Path(args[args.index("-o")+1]).write_text(body,encoding="utf8")
else:
    print(json.dumps({"is_error":mode=="login","result":"Please run /login" if mode=="login" else body}))
'''


@pytest.mark.parametrize("name",["claude","codex"])
def test_assistant_command_is_isolated(name,tmp_path,monkeypatch):
    (tmp_path/"stub.py").write_text(STUB,encoding="utf8")
    monkeypatch.setenv("MY_API_KEY","x")
    monkeypatch.setenv("ANTHROPIC_API_KEY","x")
    monkeypatch.setattr(writers,"binary",lambda n:sys.executable)
    real=writers.command
    seen=[]
    def command(n,path,folder):
        seen.append(real(n,path,folder))
        return [path,str(tmp_path/"stub.py"),*seen[-1][1:]]
    monkeypatch.setattr(writers,"command",command)
    schema=script.record(x=script.TEXT)
    assert writers.ask("Hello \u2603",schema,name)=={"x":"caf\u00e9"}
    assert "Hello" not in " ".join(seen[0])
    assert ("--tools" in seen[0] and seen[0][seen[0].index("--tools")+1]=="") if name=="claude" else "read-only" in seen[0]
    with pytest.raises(ValueError,match="signed in"):
        writers.ask("LOGIN",schema,name)
    with pytest.raises(ValueError,match="left out"):
        writers.ask("BAD",schema,name)
    with pytest.raises(ValueError,match="did not answer"):
        writers.assistant(name,"SLOW",schema,timeout=1)
    monkeypatch.setattr(writers,"binary",lambda n:"")
    with pytest.raises(ValueError,match="not installed"):
        writers.ask("Hi",schema,name)


def test_presets_split_and_assistants(client,monkeypatch):
    presets=client.get("presets").json()
    assert presets[0]["id"]=="ink-explainer" and len(presets)==8 and len({p["id"] for p in presets})==8
    first=presets[0]["cut"]
    assert (first["target_seconds"],first["target_shots"])==(90,24) and first.get("cast",[])==[]
    allowed={"am_michael","am_onyx","bf_emma","bm_daniel","bm_fable","bm_george","bm_lewis"}
    assert all(p["cut"].get("voice","am_michael") in allowed for p in presets)
    made=[client.post("projects",json=dict(p["cut"],title="T")).json() for p in presets]
    ids=[c["id"] for m in made for c in m["cut"]["cast"]]
    assert len(ids)==len(set(ids))
    assert client.post("split",json={"text":"One day a fox came. It was hungry and very tired of winter."}).json()["lines"]
    rows={a["id"]:a for a in client.get("assistants").json()}
    assert "handoff" in " ".join(rows["muse"]["uses"]).lower() and not rows["chatgpt"]["config"]
    assert "studio_agent.py" in rows["claude"]["setup"]


def test_handoff_round_trip(client):
    pid=client.post("projects",json=dict(title="Empty",cast=[dict(name="Ori",look="red scarf")],sources="Old note")).json()["id"]
    path=f"projects/{pid}/handoff"
    sheet=client.get(path).json()
    assert sheet["revision"]==1 and sheet["brief"]["title"]=="Empty"
    sheet.update(sources="New note",evidence=[dict(title="Paper",doi="10.1/x",year=2020)],cast=[dict(name="ORI",look="blue"),dict(name="Una",look="teal")],
                 shots=[dict(line="Ori looks up.",prompt="Ori looks at Una on a hill",chapter="Start",approved=True,visual="x"),dict(line="They run away.")])
    done=client.post(path+"?revision=1",json=sheet).json()
    a,b=done["cut"]["shots"]
    assert done["cut"]["sources"]=="Old note\n\nNew note" and done["cut"]["evidence"][0]["year"]=="2020"
    assert [c["look"] for c in done["cut"]["cast"]]==["red scarf","teal"]
    assert len(a["cast"])==2 and not a["approved"] and not a["visual"]
    assert client.post(path+"?revision=1",json=sheet).status_code==409
    client.post(f"projects/{pid}/edits",json={"shots":{a["id"]:{"approved":True}}}).raise_for_status()
    assert client.post(path+"?revision=3",json=dict(shots=[dict(line="Replace all")])).status_code==409
    assert client.post(path+"?revision=3",json=dict(shots=[dict(id="f"*32,line="Who")])).status_code==409
    after=client.post(path+"?revision=3",json=dict(shots=[dict(id=b["id"],line="They hide."),dict(id=a["id"],line="Changed")])).json()
    lines={s["id"]:s["line"] for s in after["cut"]["shots"]}
    assert lines=={a["id"]:"Ori looks up.",b["id"]:"They hide."}
    kept=client.post(path+"?revision=4",json=dict(shots=[dict(id=b["id"],line="They wait."),dict(line="A new end.")])).json()["cut"]["shots"]
    assert len(kept)==3 and {a["id"],b["id"]}<{s["id"] for s in kept}


def test_handoff_never_drops_a_script_or_ignores_an_answer(client):
    shots=[dict(line=f"Line {i}.",prompt=f"Hill {i}") for i in range(5)]
    pid=client.post("projects",json=dict(title="Plain",shots=shots)).json()["id"]
    path=f"projects/{pid}/handoff"
    lone=client.post(path+"?revision=1",json=dict(shots=[dict(line="One extra closing line.")]))
    assert lone.status_code==409 and "shot ids" in lone.text and store.read(pid)["revision"]==1
    for empty in ({},{"fill_in":{}},{"shots":[]},{"notes":"hi"}):
        assert "no sources" in client.post(path+"?revision=1",json=empty).text
    sheet=client.get(path).json()
    rows=sheet["current"]["shots"]
    # Only `current` was edited, so fill_in still holds the placeholders.
    rows[4]["line"]="Changed."
    done=client.post(path+"?revision=1",json=sheet).json()["cut"]
    assert [s["line"] for s in done["shots"]]==["Line 0.","Line 1.","Line 2.","Line 3.","Changed."] and not done["cast"] and not done["sources"]
    # A new shot lands after the one returned with it, and the untouched placeholders are not imported.
    sheet["fill_in"]["shots"]=[rows[1],dict(line="Inserted.")]
    done=client.post(path+"?revision=2",json=sheet).json()["cut"]
    assert [s["line"] for s in done["shots"]][1:3]==["Line 1.","Inserted."] and len(done["shots"])==6 and not done["evidence"]


def test_research_appends_and_renumbers(monkeypatch):
    papers=[dict(title=f"Paper {i}",doi=f"10.1000/p{i}",evidence="Long abstract",provider="Crossref") for i in range(3)]
    asked=[]
    monkeypatch.setattr(studio_research,"search",lambda p,q:asked.append(q) or (papers if p=="Crossref" else []))
    prompts=[]
    monkeypatch.setattr(studio_research,"local",lambda prompt,schema,**k:prompts.append(prompt) or dict(subject="infant",queries=["infant pointing","eye gaze!"]))
    monkeypatch.setattr(studio_research,"ask",lambda *a,**k:dict(claims=[dict(claim="Babies point before they talk [9]",sources=[1,7]),
                                                                    dict(claim="Eyes show direction to friends",sources=[2])]))
    cut=Cut(title="First words",online_research=True,sources="My note [4]\n[4] Paper 0 · https://doi.org/10.1000/p0",instructions="A long private instruction that must stay here on this machine")
    studio_research.research(cut,lambda n,m:None)
    assert cut.sources.startswith("My note [4]") and "Babies point before they talk [5]" in cut.sources and "[6] Paper 2" in cut.sources
    assert [e["doi"] for e in cut.evidence]==["10.1000/p1","10.1000/p2"]
    assert not any("private" in q for q in asked+prompts) and {"infant pointing","infant eye gaze"}<=set(asked)
    with pytest.raises(ValueError,match="No new"):
        monkeypatch.setattr(studio_research,"search",lambda p,q:papers)
        studio_research.research(cut,lambda n,m:None)
    assert studio_research.topic(Cut(title="Fire",instructions="cooking teeth"))=="Fire cooking teeth"


def test_proposals_cover_camera_cast_and_stage(monkeypatch):
    cut=Cut(title="T",cast=[*RIGS,Character(name="Zed")])
    shot=Shot(line="Hello there",cast=[RIGS[0].id],audio="",duration=4)
    reply={}
    monkeypatch.setattr(studio_assist,"ask",lambda *a,**k:dict(reply))
    reply.update(pause=.5,end_x=.9,transition="crossfade",cast=["Una","Nobody"],line="Hello there")
    assert studio_assist.propose(cut,shot,"x")=={"pause":.5,"end_x":.9,"transition":"crossfade","cast":[RIGS[1].id]}
    reply.clear()
    reply.update(provider="stage")
    out=studio_assist.propose(cut,shot,"wave")
    assert out["provider"]=="stage" and [a["rig"] for a in out["stage"]["actors"]]==["scout"]
    reply.update(cast=["Zed"])
    with pytest.raises(ValueError,match="rig"):
        studio_assist.propose(cut,shot,"wave")
    reply.clear()
    with pytest.raises(ValueError,match="No edit"):
        studio_assist.propose(cut,shot,"nothing")


def test_a_new_picture_text_also_redirects_a_coded_scene(monkeypatch):
    cut=Cut(title="T",cast=[*RIGS,Character(name="Zed")])
    monkeypatch.setattr(studio_assist,"ask",lambda *a,**k:dict(prompt="Somebody waves with both arms on a hill"))
    shot=Shot(line="Hello there",cast=[RIGS[0].id],provider="stage",stage=store.Stage(actors=[store.Actor()]))
    assert studio_assist.propose(cut,shot,"make Ori wave")["stage"]["actors"][0]["action"]=="wave"
    # A person without a rig keeps the shot's own scene, and the text edit still goes through.
    shot.cast=[cut.cast[2].id]
    assert set(studio_assist.propose(cut,shot,"wave"))=={"prompt"}


def test_inspection_flags_defects_and_duplicates(tmp_path,monkeypatch):
    from PIL import Image, ImageDraw
    from video_forge.studio_render import import_asset
    monkeypatch.setattr(store,"MEDIA",tmp_path)
    pid="a"*32
    keys=[]
    for i,box in enumerate([(10,10,60,60),(11,10,61,60),(200,40,300,170)]):
        img=Image.new("RGB",(320,180),"white")
        ImageDraw.Draw(img).rectangle(box,fill="black")
        img.save(tmp_path/f"{i}.png")
        keys.append(import_asset(pid,tmp_path/f"{i}.png","visual"))
    person=Character(name="Ori",sheet=keys[2])
    cut=Cut(title="T",cast=[person],shots=[Shot(line=str(i),visual=k,cast=[person.id] if i else []) for i,k in enumerate(keys)])
    sent=[]
    def look(prompt,schema,images,temperature,**_):
        if "verdicts" in schema["properties"]:
            return dict(verdicts=[{"look":"x","true":True,"severity":2}])
        sent.append(len(images))
        if len(sent)==3:
            raise ValueError("busy")
        return dict(facts=[],odd=["None"],wrong_character=True,broken_drawing=False,writing=False,detail="Make the scarf red")
    monkeypatch.setattr(studio_assist,"local",look)
    seen={}
    studio_assist.inspect(pid,cut,cut.shots,lambda n,m:None,lambda s,c:seen.update({s.line:c}))
    assert sent==[1,2,2] and set(seen)=={"0","1"} and seen["0"]==[]
    assert "shot 1" in seen["1"][0] and "Match the reference sheet exactly for Ori" in seen["1"][1]


def test_narration_does_not_copy_what_was_already_told(monkeypatch):
    told=["You trip over a rock and everyone laughs; even apes pant and play with the same sound."]
    monkeypatch.setattr(script,"ask",lambda *a,**k:{"narration":told[0]+" Your hand draws a fish in the air while you talk."})
    cut=store.Cut(title="Why do hands talk?",sources="Notes",target_shots=24,target_seconds=60)
    chapter=dict(title="Hands",purpose="Hands help us talk.",story="A cook shows the size of a fish.")
    plan=dict(question="Why?",answer="Because.",hook="A hook.",chapters=[chapter])
    text=script.narrate(cut,plan,chapter,[],12,["Something else."],told,(False,False,True,True))
    assert "trip over a rock" not in text and "fish" in text


def test_animated_scene_suits_the_moment():
    ori=RIGS[0]
    cut=Cut(title="T",cast=RIGS)
    def shot(prompt):
        return Shot(line="x",prompt=prompt,cast=[ori.id])
    assert not script.stageable(cut,shot("Close-up. Ori's jaw hurts."),"reaction")
    assert script.stageable(cut,shot("Medium shot. Ori waves."),"gesture")
    def lay(mood,prompt="Wide shot. Ori thinks."):
        return script.lay_out(cut,shot(prompt),"reaction",dict(actors=[dict(name="Ori",mood=mood,action="think")],props=["idea"]))
    assert not lay("worried").props and lay("happy").props[0].kind=="idea"
    assert lay("happy","Medium shot. Ori thinks.").actors[0].size>lay("happy").actors[0].size


def test_picture_check_counts_people(monkeypatch):
    cut=Cut(title="T",cast=RIGS)
    monkeypatch.setattr(studio_assist,"sample",lambda *a:b"x")
    def look(people,prompt,cast=()):
        monkeypatch.setattr(studio_assist,"local",lambda *a,**k:dict(people=people,**dict.fromkeys(studio_assist.DEFECTS,False)))
        return studio_assist.review("p",cut,Shot(line="x",prompt=prompt,visual="v",cast=[c.id for c in cast]))
    assert "should have none" in look(2,"A lake at dawn.")[0] and look(0,"A lake at dawn.")==[]
    assert "2 people are drawn instead of 1" in look(2,"Ori drops a fish.",RIGS[:1])[0]
    assert look(1,"Ori drops a fish.",RIGS[:1])==look(5,"Ori waves at a crowd.",RIGS[:1])==look(3,"Hands hold a bowl.")==[]


def test_picture_check_keeps_only_confirmed_complaints(monkeypatch):
    cut=Cut(title="T",cast=RIGS)
    monkeypatch.setattr(studio_assist,"sample",lambda *a:b"x")
    verdicts=[]
    def local(prompt,schema,images,**_):
        if "verdicts" in schema["properties"]:
            return dict(verdicts=verdicts)
        return dict(facts=[dict(asked="a leopard",drawn="no leopard",match="no"),dict(asked="a tree",drawn="a tree",match="yes"),dict(asked="closed eyes",drawn="open eyes",match="no")],
                    odd=["None.","a face on a stone."],people=0,**dict.fromkeys(studio_assist.DEFECTS,False))
    monkeypatch.setattr(studio_assist,"local",local)
    def check():
        return studio_assist.review("p",cut,Shot(line="x",prompt="A leopard in a tree.",visual="v"))
    verdicts[:]=[{"true":True,"severity":3},{"true":True,"severity":1},{"true":True,"severity":2}]
    assert check()==["The picture does not show the intended scene: Show a leopard. Now it shows no leopard",
                     "Something does not belong in the picture: Remove a face on a stone"]
    verdicts[:]=[{"true":False,"severity":3},"odd answer"]
    assert check()==[]


def test_structure_reaches_the_narrator_and_the_angle_the_outline(monkeypatch):
    prompts=[]
    def ask(prompt,schema,writer="ollama",temperature=.7):
        prompts.append((prompt,schema))
        data=scripted(prompt,schema,writer,temperature)
        if "hook" in schema["properties"]:
            data["ending"]="The lion sleeps in 1822 alone"
            for i,c in enumerate(data["chapters"]):
                c.update(reveal=f"But the {NOUNS[i]} was a joke",opens="Who made it in 4711?" if i==0 else "Who came next?")
        return data
    monkeypatch.setattr(script,"ask",ask)
    dossier=store.Dossier(angles=["A tells B"],angle="Told by the lion who waited",claims=[store.Claim(text="Lions can read",status="doubtful",note="One study")])
    cut=Cut(title="Before words",sources="Notes 1. Something true.",target_shots=60,target_seconds=240,cast=RIGS,dossier=dossier)
    extras={}
    shots,_=script.draft(cut,lambda n,m:None,extras)
    assert "Told by the lion" in prompts[0][0] and "Lions can read (One study)" in prompts[0][0] and "A tells B" not in prompts[0][0]
    story=[p for p,s in prompts if "narration" in s["properties"]]
    assert any("the story turns: But the" in p for p in story) and any("left this open, so answer it early on: Who came next?" in p for p in story)
    # Figures the notes do not contain never reach the narrator.
    assert not any("4711" in p for p in story)
    marked=[i for i,s in enumerate(shots) if s.important]
    assert 0 in marked and 59 in marked and len(marked)<=60//8
    assert [e.name for e in extras["elements"]]==["clay oven"]
    oven=extras["elements"][0].id
    assert sum(oven in s.elements for s in shots)>1 and all(("clay oven" in s.prompt)==(oven in s.elements) for s in shots)
    sounds=[s.sound_note for s in shots]
    assert any(sounds) and set(sounds)<={"","wooden door creaks"} and not any(a and b for a,b in zip(sounds,sounds[1:]))
    assert all(bool(s.video_prompt)==s.clip for s in shots) and any(s.clip for s in shots) and not any(s.delivery for s in shots)


def test_turns_come_about_once_a_minute():
    for part in (18,44,88):
        marks=[t for n in range(int(720/part)) for t in [n*part]*script.turns(n*part,(n+1)*part)]
        assert abs(len(marks)-720/60)<=1
    assert script.turns(0,30)==0


def test_a_poor_planner_never_breaks_a_film(monkeypatch):
    def ask(prompt,schema,writer="ollama",temperature=.7):
        keys=set(schema["properties"])
        if keys&{"things","motions"}:
            raise ValueError("The writer left out required fields. Try again.")
        data=scripted(prompt,schema,writer,temperature)
        for row in data.get("shots",[]):
            row.pop("sound",None)
        return data
    monkeypatch.setattr(script,"ask",ask)
    cut=Cut(title="Before words",sources="Notes.",target_shots=24,target_seconds=70,cast=RIGS)
    shots,_=script.draft(cut,lambda n,m:None)
    assert len(shots)==24 and not any(s.elements or s.video_prompt or s.sound_note for s in shots)
    online=script.wish(script.record(a=script.TEXT,b=script.TEXT),"claude","b")
    assert writers.fits(dict(a="x"),online) and not writers.fits(dict(a="x"),script.record(a=script.TEXT,b=script.TEXT))
    assert script.heard("Soft piano music")==script.heard(None)==script.heard("a b c d e f g h i")=="" and script.heard("Rain on a roof.")=="rain on a roof"


def test_important_shots_keep_the_choice_of_the_user():
    shots=[Shot(line=f"Line {i}",chapter=str(i//8),important=i in (3,4),approved=i==3) for i in range(24)]
    cut=Cut(title="T",shots=shots,voice_engine="qwen3")
    script.mark_important(cut)
    assert [i for i,s in enumerate(cut.shots) if s.important]==[0,3,4] and cut.shots[0].delivery and not cut.shots[3].delivery
    draft=Cut(title="T",performance="draft",animation="rich",shots=[Shot(line="x",prompt="Ori runs",duration=3) for _ in range(20)])
    script.treat(draft,ideas={s.id:("picture",True) for s in draft.shots})
    assert not any(s.clip for s in draft.shots)
    draft.performance="balanced"
    script.treat(draft,ideas={s.id:("picture",True) for s in draft.shots})
    assert sum(s.clip for s in draft.shots)==2


def test_dossier_flags_what_code_and_editor_doubt(monkeypatch):
    papers=[dict(title="Bread ovens",doi="10.1/a",evidence="Villagers baked bread in clay ovens near the river in 3000 BC.",provider="Crossref"),
            dict(title="Bread",url="https://en.wikipedia.org/wiki/Bread",evidence="Bread is baked from flour and water by bakers everywhere.",provider="Wikipedia")]
    monkeypatch.setattr(studio_research,"search",lambda p,q:papers if p=="Crossref" else [])
    monkeypatch.setattr(studio_research,"local",lambda *a,**k:dict(subject="bread",queries=["bread ovens"]))
    good="A tired village baker fights the river until her clay oven changes what everybody eats."
    def ask(prompt,schema,*a,**k):
        if "claims" in schema["properties"]:
            return dict(claims=[dict(claim="Villagers baked bread in clay ovens near the river",sources=[1]),dict(claim="Villagers baked 900 loaves of bread in clay ovens",sources=[1]),
                                dict(claim="Bakers make bread from flour and water",sources=[2])])
        return dict(summary="Villagers baked bread in clay ovens, and nobody knows who built the first one.",
                    angles=[good,good,"Too short","A baker in 1999 finds out that seven bakers were wrong about all of it."],doubts=[dict(claim=3,reason="Only an encyclopedia"),dict(claim=99,reason="x"),"odd"])
    monkeypatch.setattr(studio_research,"ask",ask)
    cut=Cut(title="Who baked first",online_research=True)
    studio_research.research(cut,lambda n,m:None)
    d=cut.dossier
    assert d.angles==[good] and d.summary.startswith("Villagers") and [c.status for c in d.claims]==["supported","doubtful","doubtful"]
    assert "900" in d.claims[1].note and d.claims[2].note=="Only an encyclopedia"
    number=d.claims[2].sources[0]
    assert f"[{number}] Bread · https://en.wikipedia.org/wiki/Bread · Wikipedia" in cut.sources
    # The user picked an angle and added a claim while the search ran.
    now=store.Dossier(angle="Mine",claims=[store.Claim(text="Own")])
    joined=studio_research.join_dossier(now,store.Dossier(),d,0,10)
    assert joined.angle=="Mine" and joined.claims[0].text=="Own" and joined.claims[3].sources==[number+10] and joined.angles==[good]
    # A second search that gets no usable review keeps what is there.
    monkeypatch.setattr(studio_research,"ask",lambda *a,**k:(_ for _ in ()).throw(ValueError("offline")))
    again=studio_research.dossier(cut,[store.Claim(text="New")])
    assert again.angles==d.angles and again.summary==d.summary and again.claims[-1].status=="unchecked"


def test_research_hosts(monkeypatch):
    monkeypatch.delenv("VF_RESEARCH_CONTACT",raising=False)
    monkeypatch.setattr(studio_research.settings,"load",dict)
    def hosts(title):
        return studio_research.hosts(Cut(title=title))
    assert hosts("Why do we dream")==("Crossref","Europe PMC") and "OpenAlex" in hosts("Ancient Rome") and "OpenAlex" in hosts("How banks make money")
    asked=[]
    words={"Bread":[0],"was":[1],"baked":[2]}|{f"word{i}":[i] for i in range(3,30)}
    page=dict(title="Bread",extract="Bread is old. "*20,canonicalurl="https://en.wikipedia.org/wiki/Bread",index=1)
    monkeypatch.setattr(studio_research,"fetch",lambda url,params,agent=studio_research.AGENT:asked.append((url,agent)) or (
        dict(results=[dict(title="Old <i>bread</i>",doi="https://doi.org/10.1/X",abstract_inverted_index=words)]) if "openalex" in url else
        dict(query=dict(pages=[page,page|dict(title="Bread (disambiguation)",pageprops=dict(disambiguation=""))]))))
    row=studio_research.search("OpenAlex","bread")[0]
    assert row["title"]=="Old bread" and row["doi"]=="10.1/x" and row["evidence"].startswith("Bread was baked word3")
    # Wikimedia wants a contact address. Without one from the owner it is not asked at all.
    assert studio_research.search("Wikipedia","bread")==[] and len(asked)==1
    monkeypatch.setenv("VF_RESEARCH_CONTACT","https://example.org/films")
    assert "Wikipedia" in hosts("Ancient Rome") and [r["url"] for r in studio_research.search("Wikipedia","bread")]==[page["canonicalurl"]]
    assert "example.org" in asked[-1][1] and "example.org" not in asked[0][1]


def test_check_covers_places_and_thumbnail_letters(tmp_path,monkeypatch):
    from PIL import Image
    oven=store.Element(name="clay oven",sheet="s.png")
    cut=Cut(title="T",elements=[oven])
    sent=[]
    monkeypatch.setattr(studio_assist,"sample",lambda pid,key,t,w:key.encode())
    monkeypatch.setattr(studio_assist,"local",lambda prompt,schema,images,**k:sent.append((prompt,images)) or dict(people=0,**dict.fromkeys(studio_assist.DEFECTS,False),
                        detail="") | dict(wrong_element=True,verdicts=[{"true":True,"severity":2}]))
    shot=Shot(line="x",prompt="A clay oven smokes at dawn",visual="v",elements=[oven.id])
    assert studio_assist.review("p",cut,shot)==["A recurring place or object looks different: Match the reference picture of clay oven"]
    assert len(sent[0][1])==2 and "clay oven" in sent[0][0]
    shot.elements=[]
    assert studio_assist.review("p",cut,shot)==[]
    Image.new("RGB",(64,36)).save(tmp_path/"a.png")
    say={}
    monkeypatch.setattr(studio_assist,"local",lambda *a,**k:dict(say))
    say.update(letters="WHO BAKED?",face_covered=False)
    assert studio_assist.check_thumbnail(tmp_path/"a.png","x","Who baked?")==[] and "stray writing" in studio_assist.check_thumbnail(tmp_path/"a.png","x")[0]
    say.update(letters="none",face_covered=True)
    assert len(studio_assist.check_thumbnail(tmp_path/"a.png","x","Who baked?"))==2 and studio_assist.check_thumbnail(tmp_path/"a.png","x")==[]


def test_proposals_know_elements_and_models(monkeypatch):
    oven=store.Element(name="Clay oven")
    cut=Cut(title="T",elements=[oven])
    monkeypatch.setattr(studio_assist,"ask",lambda *a,**k:dict(elements=["clay OVEN","ghost"],important=True,transition="black",sound_note="fire crackles",image_model="z_image"))
    assert studio_assist.propose(cut,Shot(line="x"),"y")==dict(elements=[oven.id],important=True,transition="black",sound_note="fire crackles",image_model="z_image")


def test_proposals_stay_inside_the_limits(monkeypatch):
    monkeypatch.setattr(studio_assist,"ask",lambda *a,**k:dict(motion="push",zoom=0,end_zoom=150,x=50,caption="a"*400,duration=-1))
    assert studio_assist.propose(Cut(title="T"),Shot(line="x"),"y")==dict(motion="push",end_zoom=3,x=1,caption="a"*300,duration=.1)


def test_planned_things_join_the_newest_film():
    mine,planned,fresh=store.Element(name="Clay Oven"),store.Element(name="clay oven"),store.Element(name="moon gate")
    now=Cut(title="T",elements=[mine])
    assert script.join_elements(now,[planned,fresh])=={planned.id:mine.id} and now.elements==[mine,fresh]
