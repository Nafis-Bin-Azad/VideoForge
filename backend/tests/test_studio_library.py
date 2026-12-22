"""The library: storage, pictures, films and undo. No model or network."""
import io
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from video_forge import studio_library as library, studio_store as store
from video_forge.app import create_app
from video_forge.config import get_settings
from video_forge.core.models.base import Base
import video_forge.core.models  # noqa: F401


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(get_settings().storage,"db_path",str(tmp_path/"db.sqlite"))
    monkeypatch.setattr(store,"ROOT",tmp_path)
    monkeypatch.setattr(store,"MEDIA",tmp_path/"media")
    Base.metadata.create_all(store.engine())
    store.setup()
    return TestClient(create_app(),base_url="http://127.0.0.1:8003/api/studio")


def png(colour="red",size=(64,64),kind="PNG"):
    out=io.BytesIO()
    Image.new("RGB",size,colour).save(out,kind)
    return out.getvalue()


def upload(client,data,name="a.png"):
    return client.post("characters/sheet",files={"file":(name,data)})


def test_parallel_saves_all_survive(client):
    with ThreadPoolExecutor(8) as pool:
        rows=list(pool.map(lambda i:library.create(f"Person {i}","look"),range(16)))
    assert len({r["id"] for r in client.get("characters").json()})==16
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i:library.update(rows[0]["id"],**{("look","hair","face","body")[i]:f"v{i}"}),range(4)))
    card=library.get(rows[0]["id"])
    assert (card["look"],card["hair"],card["face"],card["body"])==("v0","v1","v2","v3")


def test_old_file_is_imported_once_and_kept(client):
    sheet=library.save_picture(png())
    old=[dict(id="a"*32,name="Ori",look="red scarf",rig="scout",sheet=sheet,source="studio"),dict(id="odd",name="Una",look="x"*900,sheet="gone.png"),dict(name="")]
    file=library.cards_file()
    file.write_text(json.dumps(old),encoding="utf8")
    before=file.read_bytes()
    rows=client.get("characters").json()
    assert [r["name"] for r in rows]==["Ori","Una"] and rows[0]["id"]=="a"*32 and rows[0]["sheet"]==sheet and rows[0]["rig"]=="scout"
    assert len(rows[1]["look"])==600 and rows[1]["sheet"]==""
    client.delete("characters/"+"a"*32).raise_for_status()
    assert [r["name"] for r in client.get("characters").json()]==["Una"] and file.read_bytes()==before


def test_a_damaged_file_is_never_overwritten(client):
    file=library.cards_file()
    file.write_text('[{"name": "Ori"',encoding="utf8")
    client.post("characters",json={"name":"New"}).raise_for_status()
    assert file.read_text(encoding="utf8")=='[{"name": "Ori"'
    file.write_text('[{"name": "Ori"}]',encoding="utf8")
    assert {r["name"] for r in client.get("characters").json()}=={"New","Ori"}


def test_a_busy_database_does_not_skip_the_old_characters(client,monkeypatch):
    real=library.import_legacy
    monkeypatch.setattr(library,"import_legacy",lambda db:(_ for _ in ()).throw(OSError("locked")))
    with pytest.raises(OSError):
        library.listed()
    from video_forge.core.models.asset import CharacterRefModel
    with store.session(True) as db:
        db.add(CharacterRefModel(id="nia",name="Nia",description="blue hat",images_json="[]"))
    monkeypatch.setattr(library,"import_legacy",real)
    assert [r["name"] for r in library.listed()]==["Nia"]


def test_only_real_pictures_are_accepted(client,monkeypatch):
    assert upload(client,b"<html>no</html>").status_code==409
    assert upload(client,png()[:60]).status_code==409
    assert upload(client,png(size=(8,8))).status_code==409
    key=upload(client,png(kind="JPEG"),"wrong.png").json()["key"]
    assert key.endswith(".jpg") and client.get("library/media/"+key).status_code==200
    assert upload(client,png(kind="JPEG")).json()["key"]==key
    monkeypatch.setattr(library,"MAX_BYTES",50)
    assert upload(client,png()).status_code==413
    assert client.post("characters",json={"name":"X","sheet":"b"*32+".png"}).status_code==409


def test_kinds_fields_views_and_undo(client):
    a,b=(upload(client,png(c)).json()["key"] for c in ("red","blue"))
    ori=client.post("characters",json=dict(name="Ori",hair="two loose hairs",clothing="hide tunic",palette=["red"],sheet=a,views=[dict(asset=b,view="side")])).json()
    place=client.post("characters",json=dict(name="Ori",kind="place",look="A cave by the sea")).json()
    assert [r["id"] for r in client.get("characters?kind=place").json()]==[place["id"]] and len(client.get("characters").json())==2
    assert client.get("characters?kind=car").status_code==422
    assert client.post("characters",json={"name":"ORI"}).status_code==409
    client.delete("characters/"+ori["id"]).raise_for_status()
    assert [r["id"] for r in client.get("characters?deleted=true").json()]==[ori["id"]] and client.get("library/media/"+a).status_code==200
    again=client.post("characters",json={"name":"Ori"}).json()
    assert "another card" in client.post(f"characters/{ori['id']}/restore").text.lower()
    client.delete("characters/"+again["id"])
    back=client.post(f"characters/{ori['id']}/restore").json()
    assert back["views"][0]["asset"]==b and back["hair"]=="two loose hairs" and not back["deleted"]
    assert client.delete("characters/"+"f"*32).status_code==404


def test_films_say_which_cards_were_left_out(client):
    key=upload(client,png()).json()["key"]
    ids=[client.post("characters",json=dict(name=f"P{i}",sheet=key,views=[dict(asset=key,view="side",expression="happy")])).json()["id"] for i in range(13)]
    cave=client.post("characters",json=dict(name="Cave",kind="place",look="dark",clothing="moss",sheet=key)).json()["id"]
    pid=client.post("projects",json=dict(title="Film",cast=[dict(name="p0",look="mine")])).json()["id"]
    done=client.post(f"projects/{pid}/library",json={"ids":[*ids,cave]}).json()
    assert len(done["cut"]["cast"])==12 and len(done["added"])==12 and done["cut"]["cast"][0]["look"]=="mine"
    assert {(s["name"],s["reason"]) for s in done["skipped"]}=={("P0","The film already has this name"),("P12","A film can hold 12 characters")}
    person,thing=done["cut"]["cast"][1],done["cut"]["elements"][0]
    assert person["views"][0]["view"]=="side" and store.media(pid,person["views"][0]["asset"]).is_file() and store.media(pid,thing["sheet"]).is_file()
    assert thing["kind"]=="place" and "moss" in thing["look"]
    before=done["revision"]
    again=client.post(f"projects/{pid}/library",json={"ids":[cave]}).json()
    assert again["revision"]==before and again["skipped"][0]["name"]=="Cave"
    client.delete("characters/"+cave)
    saved=client.post(f"projects/{pid}/elements/{thing['id']}/library").json()
    assert saved["kind"]=="place" and saved["sheet"]==key
    changed=client.post(f"projects/{pid}/characters/{person['id']}/library").json()
    assert changed["id"]==ids[1] and changed["views"][0]["expression"]=="happy"
