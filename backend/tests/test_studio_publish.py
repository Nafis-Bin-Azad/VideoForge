"""Page text, thumbnails, bibles and reference views with stand-ins. No picture model is run or judged here."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from video_forge import studio_assist, studio_cast as cast, studio_providers as providers, studio_publish as publish, studio_store as store
from video_forge.api.routes.studio_publish import router
from video_forge.config import get_settings
from video_forge.core.models.base import Base
from video_forge.studio_render import import_asset
from video_forge.studio_store import Character, Cut, Element, Shot, View
import video_forge.core.models  # noqa: F401


class Run:
    """The parts of a queue job these steps use."""
    def __init__(self,pid,work):
        self.pid,self.work,self.notes,self.n=pid,work,[],0

    def cut(self):
        return Cut.model_validate(store.read(self.pid)["cut"])

    def progress(self,n,text):
        assert 0<=n<=100 and text

    def poll(self):
        pass

    def workdir(self):
        self.n+=1
        return self.work/str(self.n)

    def change(self,fn,note,done=""):
        return store.mutate(self.pid,fn,note=note)


def picture(path,box=(700,130,1180,610),bg="#e0a030"):
    image=Image.new("RGB",(1536,864),bg)
    ImageDraw.Draw(image).ellipse([v*1.2 for v in box],fill="white",outline="black",width=16)
    image.save(path)
    return path


@pytest.fixture
def film(tmp_path,monkeypatch):
    monkeypatch.setattr(get_settings().storage,"db_path",str(tmp_path/"db.sqlite"))
    monkeypatch.setattr(store,"MEDIA",tmp_path/"media")
    Base.metadata.create_all(store.engine())
    store.setup()
    lines=["The oven is cold and you are hungry.","But nobody knows who baked first."]*12
    shots=[Shot(line=x,duration=5,chapter="Cold morning" if i<12 else "The first loaf",prompt=f"Wide shot. Ori lifts stone number {'abcdefghijklmnopqrstuvwx'[i]} beside a clay oven") for i,x in enumerate(lines)]
    sources="Candidate claims for editorial review\nSecret draft claim [1]\n\nSource register\n[1] Bread <old> · https://doi.org/10.1/a · Crossref"
    pid=store.save(Cut(title="Who baked the first bread?",shots=shots,sources=sources,auto_review=False,elements=[Element(name="clay oven",look="round, brown")],
                       cast=[Character(name="Ori",look="two loose hairs",palette=["red"])]))["id"]
    sheet=import_asset(pid,picture(tmp_path/"sheet.png"),"visual")
    def fn(cut):
        cut.cast[0].sheet=sheet
        cut.elements[0].sheet=sheet
        for s in cut.shots:
            s.cast,s.elements=[cut.cast[0].id],[cut.elements[0].id]
    store.mutate(pid,fn)
    return Run(pid,tmp_path/"work")


@pytest.fixture
def engine(tmp_path,monkeypatch):
    """Records the tasks and returns a drawn circle for each. fails holds task numbers that give an error."""
    log=dict(tasks=[],calls=[],fails=set())
    def still(cut,prompt,**k):
        log["calls"].append(dict(k,prompt=prompt,style=cut.style))
        return dict(model_type="stand-in",prompt=prompt,seed=k["seed"])
    def batch(pid,tasks,work,on_step,on_asset,poll):
        assert work.is_dir()
        errors={}
        for i,task in enumerate(tasks):
            log["tasks"].append(task)
            on_step(i,1,2)
            if len(log["tasks"]) in log["fails"]:
                errors[i]="Engine error"
            else:
                on_asset(i,import_asset(pid,picture(tmp_path/"made.png"),"visual"))
        return errors
    monkeypatch.setattr(providers,"still_task",still)
    monkeypatch.setattr(providers,"wan_batch",batch)
    return log


def answer(**k):
    return lambda *a,**b:k


def test_page_text_is_honest_and_fits(film,monkeypatch):
    long="A very long title about bread that goes on and on until nobody can read it any more at all"
    monkeypatch.setattr(publish,"ask",answer(titles=["Bread will SHOCK you!!!","300 bakers were wrong about bread",long,"Who really baked first? <b>"],
        hook="The oven is cold. Who lit the first one?",tags=["bread","Bread","history of bread","x"*80,*(f"bread question {i}" for i in range(40))]))
    publish.write(film,film.cut())
    page=film.cut().publish
    assert len(page.titles)==3 and page.titles[0].startswith("Who really baked first") and "<" not in page.titles[0]
    assert all(len(t)<70 and "300" not in t and "SHOCK" not in t for t in page.titles) and page.title==page.titles[0]
    text=page.description
    assert text.startswith("The oven is cold. Who lit") and "0:00 Cold morning" in text and "1:00 The first loaf" in text
    assert "[1] Bread (old)" in text and "Secret draft" not in text and "AI-generated" in text and len(text.encode())<=5000
    assert publish.tag_size(page.tags)<500 and len(page.tags)==len(set(page.tags))<=30 and "bread" in page.tags
    store.mutate(film.pid,lambda cut:setattr(cut.publish,"title","Mine"))
    publish.write(film,film.cut())
    assert film.cut().publish.title=="Mine"


def test_page_text_without_a_writer_and_with_huge_sources(film,monkeypatch):
    monkeypatch.setattr(publish,"ask",lambda *a,**k:(_ for _ in ()).throw(ValueError("Ollama is not answering.")))
    store.mutate(film.pid,lambda cut:setattr(cut,"sources","Source register\n"+"\n".join(f"[{i}] Brötchen und Bäcker {i} · https://doi.org/10.1/{i}" for i in range(900))))
    publish.write(film,film.cut())
    page=film.cut().publish
    assert len(page.titles)==3 and page.titles[0]=="Who baked the first bread?" and film.notes
    assert len(page.description.encode("utf8"))<=5000 and "AI-generated" in page.description and page.description.startswith("The oven is cold")
    with pytest.raises(ValueError,match="script first"):
        publish.write(film,Cut(title="Empty"))


@pytest.mark.parametrize("face",[(700,130,1180,610),(80,130,560,610),(400,40,880,520)])
def test_words_never_cover_the_face(tmp_path,face):
    image=publish.fitted(picture(tmp_path/"a.png",face))
    out,box=publish.letter(image,"Who baked first?")
    assert out.size==(1280,720) and publish.heads(image) and not publish.overlap(box,face)
    assert min(box)>=0 and box[2]<=1280 and box[3]<=720 and not publish.overlap(box,(1050,620,1280,720))
    x0,y0,x1,y1=face
    assert image.crop((x0+30,y0+30,x1-30,y1-30)).tobytes()==out.crop((x0+30,y0+30,x1-30,y1-30)).tobytes() and image.tobytes()!=out.tobytes()


def test_three_different_thumbnails(film,engine,monkeypatch):
    monkeypatch.setattr(publish,"ask",answer(concepts=[dict(staging="face",scene="Ori stares at a burnt loaf with wide open eyes",words="Who burnt it?"),
        dict(staging="object",scene="A clay oven with a sign that reads BREAD on it",words="THE 900 LOAVES OF THE KING"),"odd"]))
    store.mutate(film.pid,lambda cut:cut.shots.append(Shot(line="Then the oven is cold.",prompt="A cold clay oven in a bare yard")))
    publish.thumbnails(film,film.cut())
    page=film.cut().publish
    assert len(page.thumbnails)==3 and page.thumbnail==page.thumbnails[0].asset and page.thumbnails[0].text=="Who burnt it?"
    assert len({t.text for t in page.thumbnails})==3 and all(2<=len(t.text.split())<=4 and "900" not in t.text for t in page.thumbnails)
    for t in page.thumbnails:
        for key in (t.picture,t.asset):
            with Image.open(store.media(film.pid,key)) as image:
                assert image.size==(1280,720)
        assert t.picture!=t.asset and store.media(film.pid,t.asset).stat().st_size<2_000_000
    face,thing,scene=engine["calls"]
    assert all(c["important"] and c["aspect"]=="16:9" for c in engine["calls"]) and len({c["prompt"] for c in engine["calls"]})==3
    assert [r.name for r in face["refs"]]==["Ori"] and not any(r.kind=="character" for r in thing["refs"]) and "Nobody is in the picture" in thing["prompt"]
    assert "stick" not in thing["style"] and "reads BREAD" not in thing["prompt"]
    assert len({"mustard yellow" in c["prompt"] for c in (face,thing)})==2 and "brick red" in scene["prompt"]


def test_thumbnails_get_one_more_try_and_keep_the_chosen_one(film,engine,monkeypatch):
    monkeypatch.setattr(publish,"ask",lambda *a,**k:(_ for _ in ()).throw(ValueError("busy")))
    engine["fails"]={2}
    publish.thumbnails(film,film.cut())
    first=film.cut().publish
    assert len(engine["tasks"])==4 and len(first.thumbnails)==3 and engine["tasks"][1]["seed"]!=engine["tasks"][3]["seed"]
    checked=[]
    monkeypatch.setattr(studio_assist,"check_thumbnail",lambda path,scene,text="":checked.append(scene) or (["stray"] if len(checked)==1 else []))
    store.mutate(film.pid,lambda cut:setattr(cut,"auto_review",True))
    publish.thumbnails(film,film.cut())
    page=film.cut().publish
    assert len(checked)==3 and len(engine["tasks"])==8 and len(page.thumbnails)==4 and page.thumbnail==first.thumbnail==page.thumbnails[3].asset
    engine["fails"]=set(range(9,99))
    with pytest.raises(ValueError,match="Engine error"):
        publish.thumbnails(film,film.cut())
    assert film.cut().publish==page


def test_first_thumbnails_survive_an_engine_that_stops(film,engine,monkeypatch):
    monkeypatch.setattr(publish,"ask",answer())
    engine["fails"]={2}
    first=providers.wan_batch
    def once(*a):
        if engine["tasks"]:
            raise RuntimeError("The engine stopped")
        return first(*a)
    monkeypatch.setattr(providers,"wan_batch",once)
    publish.thumbnails(film,film.cut())
    assert len(film.cut().publish.thumbnails)==2 and any("stopped" in n for n in film.notes)


def test_routes(film,engine,monkeypatch):
    app=FastAPI()
    app.include_router(router,prefix="/api")
    client=TestClient(app,base_url="http://127.0.0.1/api/projects/"+film.pid)
    page=client.get("publish.txt")
    assert page.headers["content-type"].startswith("text/plain") and "Who baked the first bread?" in page.text and "AI-generated" in page.text
    bible=client.get("bible").json()
    assert bible["characters"][0]["description"]=="two loose hairs. colours: red" and bible["elements"][0]["shots"][0]==1
    assert "Shots: 1-24" in bible["text"] and "CHARACTER BIBLE" in bible["text"] and "clay oven (object)" in bible["text"]
    monkeypatch.setattr(publish,"ask",lambda *a,**k:(_ for _ in ()).throw(ValueError("busy")))
    publish.thumbnails(film,film.cut())
    old=film.cut().publish
    done=client.post("thumbnails/0",json={"text":"Try again"}).json()["cut"]["publish"]
    assert done["thumbnails"][0]["text"]=="Try again" and done["thumbnail"]==done["thumbnails"][0]["asset"]!=old.thumbnail and done["thumbnails"][0]["picture"]==old.thumbnails[0].picture
    assert client.post("thumbnails/0",json={"text":"Extraordinarily incomprehensible internationalisation"}).status_code==409
    assert client.post("thumbnails/9",json={"text":"x"}).status_code==404


def test_views_start_from_the_sheet_and_keep_own_ones(film,engine):
    cut=film.cut()
    person=cut.cast[0]
    own=View(asset=person.sheet,view="side",pose="on a horse")
    person.views=[own,View(asset=person.sheet,view="side")]
    pinned=[]
    cast.views(film,cut,[person],lambda p,v:pinned.append((p.id,v)))
    assert len(pinned)==1 and len(engine["calls"])==6 and all(len(c["refs"])==1 and c["refs"][0].kind=="character" and not c["edit"] for c in engine["calls"])
    found=pinned[0][1]
    assert [(v.view,v.expression) for v in found[:6]]==[("front",""),("side",""),("three-quarter",""),("front","happy"),("front","worried"),("front","surprised")]
    assert found[6:]==[own] and len({c["seed"] for c in engine["calls"]})==6
    # What worked is kept when one view fails.
    engine["fails"]={8}
    with pytest.raises(ValueError,match="side view: Engine error"):
        cast.views(film,cut,[person],lambda p,v:pinned.append((p.id,v)))
    assert len(pinned)==2 and len(pinned[1][1])==7
    with pytest.raises(ValueError,match="needs a character sheet"):
        cast.views(film,cut,[Character(name="Una")],None)


def test_elements_are_drawn_without_people(film,engine):
    cut=film.cut()
    items=[Element(name="old mill",kind="place",look="stone walls"),Element(name="trade map",kind="map"),cut.elements[0]]
    pinned=[]
    cast.elements(film,cut,items,lambda e,key:pinned.append((e.name,key)))
    assert [n for n,_ in pinned]==["old mill","trade map","clay oven"]
    assert all("stick" not in c["style"] and "ochre" in c["style"] and "No people" in c["prompt"] and not c.get("refs") for c in engine["calls"])
    assert engine["calls"][0]["aspect"]=="16:9" and engine["calls"][2]["aspect"]=="1:1"


def test_pick_view_is_careful():
    person=Character(name="Ori",sheet="sheet",views=[View(asset="side",view="side"),View(asset="worried",expression="worried"),View(asset="glad",expression="big smile")])
    def pick(text,who=1):
        return cast.pick_view(person,Shot(line="x",prompt=text,cast=["a"*32,"b"*32][:who]))
    assert pick("Wide shot. Ori walks along the river.")=="side" and pick("Medium shot from the side. Ori lifts a stone.")=="side"
    assert pick("Close-up. Ori looks frightened.")=="worried" and pick("Close-up. Ori laughs.")=="glad"
    assert pick("Close-up. Ori looks surprised.")=="sheet"==pick("Close-up. Ori holds bread.")==pick("Wide shot. Ori is worried.")==pick("Ori drops the runner bean.")
    assert pick("Ori sits. Una walks off.",2)=="sheet"==pick("Una runs and Ori waves.",2) and pick("Ori runs off. Una sits.",2)=="side"
    assert cast.pick_view(Character(name="Ori",sheet="s"),Shot(line="Ori walks"))=="s"


def test_spare_thumbnail_pairs_a_picture_with_its_own_words():
    ann=store.Character(name="Ann")
    cut=store.Cut(title="Why do words leave nothing behind?",cast=[ann],shots=[
        store.Shot(line="Ann looks for a very old word.",prompt="Ann digs in the ground.",cast=[ann.id]),
        store.Shot(line="Fair enough. Words leave no bones.",prompt="Layers of earth with an empty hollow."),
        store.Shot(line="A long sentence about something else entirely.",prompt="A quiet lake at dawn.")])
    assert publish.spare_scene(cut,0,[]).startswith("Ann alone, with wide eyes")
    scene=publish.spare_scene(cut,1,[])
    assert scene=="Layers of earth with an empty hollow."
    assert publish.spare_words(cut,1,[],cut.shots[1])=="Words leave no bones"
    assert publish.sentences("a lion. you run! Why? because")=="A lion. You run! Why? Because"


def test_a_named_person_keeps_their_sheet_on_every_thumbnail(monkeypatch):
    ann=store.Character(name="Ann",sheet="a.png")
    cut=store.Cut(title="T",cast=[ann],shots=[store.Shot(line="Ann runs.",prompt="Ann runs.",cast=[ann.id])])
    monkeypatch.setattr(store,"media",lambda pid,key:key)
    monkeypatch.setattr(providers,"still_task",lambda film,prompt,**k:dict(prompt=prompt,refs=[r.name for r in k["refs"]]))
    class Run:
        pid="abcdef1"
    for staging in publish.STAGING:
        task=publish.picture_task(Run,cut,dict(staging=staging,scene="Ann hides in a cave"))
        assert task["refs"]==["Ann"] and "Nobody" not in task["prompt"]
    assert "Nobody is in" in publish.picture_task(Run,cut,dict(staging=publish.STAGING[1],scene="A stone axe"))["prompt"]
