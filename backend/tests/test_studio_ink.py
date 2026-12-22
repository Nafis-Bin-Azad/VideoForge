"""Cast, library, writers, visuals and standalone tools with no GPU."""
import subprocess

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from video_forge import studio_catalog as catalog, studio_jobs as jobs, studio_library as library, studio_providers as providers, studio_script as script
from video_forge import studio_settings as settings, studio_store as store, studio_tools as tools, studio_writers as writers
from video_forge.app import create_app
from video_forge.config import get_settings
from video_forge.core.models.base import Base
import video_forge.core.models  # noqa: F401
from video_forge.studio_store import Character, Cut, Shot


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings().storage, "db_path", str(tmp_path / "db.sqlite"))
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(store, "MEDIA", tmp_path / "media")
    Base.metadata.create_all(store.engine())
    store.setup()
    return TestClient(create_app(), base_url="http://127.0.0.1:8003/api/studio")


def test_propose_cast_follows_the_story(monkeypatch):
    seen = {}
    def ask(prompt, schema, writer="ollama", temperature=.7):
        seen["prompt"] = prompt
        seen["schema"] = schema
        return {"people": []}
    monkeypatch.setattr(script, "ask", ask)
    cut = Cut(title="Crowd", sources="Everyone jumped.")
    assert script.propose_cast(cut, "The narration: everyone jumped") == []
    assert seen["schema"]["properties"]["people"]["maxItems"] == 12
    assert seen["schema"]["properties"]["people"]["minItems"] == 0
    assert "Choose 2 characters" not in seen["prompt"]
    assert "Never invent two mascots" in seen["prompt"]


def test_crowd_narration_drops_unused_invented_cast(monkeypatch):
    def ask(prompt, schema, writer="ollama", temperature=.7):
        return {"people": [
            {"name": "Zipp", "hair": "red beret", "clothes": "blue jeans", "colour": "blue"},
            {"name": "Bink", "hair": "yellow scarf", "clothes": "green coat", "colour": "green"},
        ]}
    monkeypatch.setattr(script, "ask", ask)
    cut = Cut(title="Jump")
    assert script.propose_cast(cut, "The narration: Everyone on Earth jumped. Streets fill with people.") == []
    named = script.propose_cast(cut, "The narration: Zipp watches the crowd jump.")
    assert [p.name for p in named] == ["Zipp"]


def test_illustrate_does_not_force_two_mascots(monkeypatch):
    seen = {}
    def ask(prompt, schema, writer="ollama", temperature=.7):
        seen["prompt"] = prompt
        return {"shots": [{"shot": 1, "idea": "everyone jumps", "scene": "A wide street packed with small stick figures jumping together",
                           "kind": "picture", "moving": True}]}
    monkeypatch.setattr(script, "ask", ask)
    cut = Cut(title="Jump", cast=[Character(name="Ori", look="red"), Character(name="Una", look="teal")])
    script.illustrate(cut, cut.cast, [("Everyone on Earth jumped at the same time.", "Start")], lambda *a: None)
    assert "Ori and Una" not in seen["prompt"]
    assert "crowd" in seen["prompt"].lower()


def test_headcount_keeps_people_when_cast_is_empty():
    crowd = Shot(line="Everyone jumped.", prompt="A packed street of people jumping", cast=[])
    empty = Shot(line="The stone sat still.", prompt="A stone on warm paper", cast=[])
    named = Shot(line="Nia waits.", prompt="Nia waits by a door", cast=[])
    cut = Cut(title="T", cast=[Character(name="Nia", look="blue hat")])
    assert providers.headcount(cut, crowd) is None
    assert providers.headcount(cut, named) == 1
    assert providers.headcount(cut, empty) == 0
    lone = Cut(title="T", cast=[])
    assert providers.headcount(lone, crowd) is None


def test_video_prompt_keeps_character_looks():
    person = Character(name="Nia", look="blue hat, ochre coat")
    shot = Shot(line="Nia lifts the shoe.", prompt="Nia lifts a shoe", cast=[person.id], visual="a"*32+".png")
    text = providers.motion_prompt(Cut(title="T", cast=[person]), shot)
    assert "Nia" in text and "blue hat" in text and "identical" in text


def test_library_import_and_copy(client, tmp_path, monkeypatch):
    from video_forge.core.models.asset import CharacterRefModel
    picture = tmp_path / "nia.png"
    Image.new("RGB", (32, 32), "orange").save(picture)
    with store.session(True) as db:
        db.add(CharacterRefModel(id="legacy-nia", name="Nia", description="blue hat", images_json="[]"))
    monkeypatch.setattr(library, "_legacy_image", lambda cid, images: picture)
    rows = client.get("characters").json()
    assert any(r["name"] == "Nia" and r["look"] == "blue hat" for r in rows)
    card = client.post("characters", json={"name": "Pim", "look": "green scarf"}).json()
    assert card["name"] == "Pim"
    film = client.post("projects", json={"title": "Film", "cast_plan": "none"}).json()
    copied = client.post(f"projects/{film['id']}/library", json={"ids": [card["id"]]}).json()
    assert copied["cut"]["cast"][0]["name"] == "Pim"
    client.put("characters/" + card["id"], json={"look": "changed"})
    again = client.get("projects/" + film["id"]).json()
    assert again["cut"]["cast"][0]["look"] == "green scarf"


def test_vision_falls_back_when_writer_cannot_see(monkeypatch):
    monkeypatch.delenv("VF_OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("VF_OLLAMA_VISION", raising=False)
    monkeypatch.setattr(writers, "installed", lambda: ["qwen3:14b", "gemma4:26b", "qwen3.5:9b"])
    monkeypatch.setattr(writers, "sees", lambda name: name != "qwen3:14b")
    monkeypatch.setattr(writers, "ollama_json", lambda path: {"models": [
        {"name": "qwen3:14b", "size": 9}, {"name": "gemma4:26b", "size": 17}, {"name": "qwen3.5:9b", "size": 6}
    ]} if path == "/api/tags" else {})
    monkeypatch.setattr(writers.settings, "load", lambda: {"ollama_model": "", "vision_model": ""})
    assert writers.model() == "qwen3:14b"
    assert writers.vision_model() == "gemma4:26b"
    monkeypatch.setattr(writers, "installed", lambda: ["qwen3:14b", "qwen3.5:9b"])
    monkeypatch.setattr(writers, "ollama_json", lambda path: {"models": [{"name": "qwen3:14b", "size": 9}, {"name": "qwen3.5:9b", "size": 6}]})
    assert writers.vision_model() == "qwen3.5:9b"


def test_writer_defaults_and_missing_frontier_key(client, monkeypatch):
    monkeypatch.delenv("VF_OLLAMA_MODEL", raising=False)
    assert writers.model() == "qwen3:14b"
    saved = client.put("settings", json={"openrouter_key": "secret-key", "ollama_model": "qwen3:8b"}).json()
    assert saved["has_openrouter"] is True and "secret-key" not in str(saved)
    assert writers.model() == "qwen3:8b"
    rows = {a["id"]: a for a in client.get("assistants").json()}
    assert rows["openrouter"]["installed"] is True
    assert rows["gemini"]["installed"] is False
    with pytest.raises(ValueError, match="API key"):
        writers.ask("Hi", {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}, "gemini")


def test_generate_and_animate_tools(client, tmp_path, monkeypatch):
    still = tmp_path / "still.png"
    clip = tmp_path / "clip.mp4"
    Image.new("RGB", (64, 36), "white").save(still)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=64x36:d=1", str(clip)], check=True)
    seen = []

    def fake_batch(pid, tasks, work, on_step, on_asset, poll):
        seen.append(tasks[0])
        on_asset(0, providers.import_asset(pid, still if tasks[0].get("image_mode") else clip, "visual"))
        return {}

    monkeypatch.setattr(providers, "wan_batch", fake_batch)
    monkeypatch.setattr(catalog, "usable", lambda: {"flux2_klein_4b", "ltx2_22B_distilled_gguf_q4_k_m"})
    monkeypatch.setattr(jobs, "ROOT", tmp_path)

    def finished(answer):
        assert answer.status_code == 200, answer.text
        jobs.execute(jobs.next_job())
        return client.get("jobs/" + answer.json()["id"]).json()["assets"][0]

    drawn = finished(client.post("tools/image", json={"prompt": "A stick figure holds a shoe"}))
    assert drawn["key"].endswith(".png") and "ink cartoon" in seen[0]["prompt"]
    moved = finished(client.post("tools/animate", json={"project": drawn["project"], "image": drawn["key"], "prompt": "The figure lifts the shoe"}))
    assert moved["key"].endswith(".mp4") and seen[1]["image_start"].endswith(drawn["key"])
    names = {p["title"] for p in client.get("projects").json()}
    assert "Studio tools" not in names
