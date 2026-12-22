"""Exercise the agent against the real studio router and a disposable SQLite database.

The router runs alone without the app lifespan, so no workers can execute jobs.
"""

import importlib.util
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI

pytest.importorskip("mcp", reason="Install the agents extra for CLI / MCP tests")

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from video_forge import studio_jobs, studio_store
from video_forge.api.routes.studio import router
from video_forge.api.routes.studio_writers import router as writers
from video_forge.api.routes.studio_library import router as library
from video_forge.api.routes.studio_catalog import router as catalog
from video_forge.api.routes.studio_publish import router as publish
from video_forge.config import get_settings
from video_forge.core.models.base import Base

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
# The subprocess talks to the private test port.
RUNNER = "import sys, studio_agent as a; a.BASE=sys.argv.pop(1); a.main()"


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings().storage, "db_path", str(tmp_path / "test.sqlite"))
    monkeypatch.setattr(studio_store, "ROOT", tmp_path)
    monkeypatch.setattr(studio_store, "MEDIA", tmp_path / "media")
    Base.metadata.create_all(studio_store.engine())
    studio_jobs.recover()
    app = FastAPI()
    app.include_router(router, prefix="/api/studio")
    app.include_router(writers, prefix="/api/studio")
    app.include_router(library, prefix="/api/studio")
    app.include_router(catalog, prefix="/api/studio")
    app.include_router(publish, prefix="/api/studio")
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error", ws="none"))
    spec = importlib.util.spec_from_file_location("studio_agent", SCRIPTS / "studio_agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        mod.BASE = f"http://127.0.0.1:{sock.getsockname()[1]}/api/studio"
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(500):
                if server.started:
                    break
                time.sleep(0.01)
            assert server.started
            yield mod
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


def test_cli_stdin_and_scoped_revision_edit(agent):
    result = subprocess.run(
        [sys.executable, "-B", "-c", RUNNER, agent.BASE, "create_project", "-"],
        cwd=SCRIPTS,
        capture_output=True,
        timeout=30,
        check=True,
        input=json.dumps({"title": "Café", "script": "One.\n\nDeux.", "mode": "manual"}, ensure_ascii=False).encode(
            "utf-8-sig"
        ),
    )
    project = json.loads(result.stdout)
    assert project["shots"] == 2 and project["title"] == "Café"
    pid = project["id"]
    first, second = agent.list_shots(pid)["items"]
    original = agent.inspect_scene(pid, second["id"])["shot"]
    update = agent.edit_timeline(pid, 1, first["id"], {"line": "Un.", "duration": 3.25, "motion": "push"})
    assert update["revision"] == 2
    assert agent.list_shots(pid, 1, 1)["items"][0]["start"] == 3.25
    assert agent.inspect_scene(pid, second["id"])["shot"] == original
    with pytest.raises(ValueError, match="changed"):
        agent.import_research(pid, 1, "stale")
    with pytest.raises(ValueError):
        agent.import_script(pid, 2, "Accidental replacement")
    assert len(agent.run_quality_control(pid)) == 4


def test_source_import_locks_and_pagination(agent):
    pid = agent.create_project("Language")["id"]
    rev = agent.import_research(pid, 1, "Evidence A")["revision"]
    shots = [dict(line=str(i), approved=i == 0, duration=2.5) for i in range(250)]
    assert agent.create_storyboard(pid, rev, shots)["shots"] == 250
    page = agent.list_shots(pid, limit=500)
    assert len(page["items"]) == 50
    assert agent.list_shots(pid, offset=249)["items"][0]["end"] == 625
    locked, free = [shot["id"] for shot in page["items"][:2]]
    for sid, changes in [(locked, {"line": "Edit"}), (free, {"approved": True}), (free, {"provider": "higgsfield"})]:
        with pytest.raises(ValueError):
            agent.edit_timeline(pid, 3, sid, changes)
    with pytest.raises(ValueError):
        agent.replace_asset(pid, 3, free, "../outside.wav", track="audio")
    assert studio_store.read(pid)["revision"] == 3
    assert studio_store.read(pid)["cut"]["sources"] == "Evidence A"


def test_queue_scope_and_controls_without_a_worker(agent):
    pid = agent.create_project("No worker")["id"]
    agent.import_script(pid, 1, "First shot.\nSecond shot.")
    sid = agent.list_shots(pid)["items"][1]["id"]
    for bad in ["", "../../status", "x" * 32, "0" * 32]:
        with pytest.raises(ValueError):
            agent.TOOLS["generate_image"](pid, bad, 2)
    for rev in [None, 0, 1]:
        with pytest.raises(ValueError):
            agent.TOOLS["generate_image"](pid, sid, rev)
    job = agent.TOOLS["generate_image"](pid, sid, 2)
    assert job["target"] == sid and job["action"] == "images" and job["status"] == "queued"
    jid = job["id"]
    assert agent.TOOLS["pause_job"](jid)["status"] == "paused"
    assert agent.TOOLS["resume_job"](jid)["status"] == "queued"
    assert agent.TOOLS["cancel_job"](jid)["status"] == "cancelled"
    assert agent.get_job_status(jid)["status"] == "cancelled"
    with pytest.raises(ValueError):
        agent.get_job_status("../projects")
    assert studio_jobs.next_job() is None


def test_presets_batches_and_new_jobs(agent):
    assert [p["id"] for p in agent.list_presets()][0] == "ink-explainer"
    made = agent.create_project("Before words")
    pid = made["id"]
    settings = agent.get_project(pid)["settings"]
    assert (settings["target_seconds"], settings["target_shots"]) == (90, 24)
    assert settings["cast"] == []
    origins = agent.create_project("Origins", preset="drawn-origins")
    origin_settings = agent.get_project(origins["id"])["settings"]
    assert [c["name"] for c in origin_settings["cast"]] == ["Ori", "Una"]
    shorter = agent.get_project(agent.create_project("Short", target_seconds=360)["id"])["settings"]
    assert shorter["target_shots"] == 96
    with pytest.raises(ValueError, match="preset"):
        agent.create_project("X", preset="nope")
    assert agent.split_script("One day a fox came. It was cold.")
    agent.import_script(pid, 1, "First.\nSecond.\nThird.")
    ids = [s["id"] for s in agent.list_shots(pid)["items"]]
    agent.edit_shots(pid, {ids[0]: {"prompt": "A hill", "provider": "stage"}, ids[1]: {"pause": 0.5}})
    agent.revise_script(pid, {ids[2]: "New third."})
    assert agent.edit_project(pid, {"audience": "Kids"})["revision"] == 5
    assert agent.inspect_scene(pid, ids[2])["shot"]["line"] == "New third."
    for bad in ({ids[0]: {"approved": True}}, {ids[0]: {"provider": "higgsfield"}}, {"0" * 32: {"line": "x"}}, {ids[0]: {"nope": 1}}):
        with pytest.raises(ValueError):
            agent.edit_shots(pid, bad)
    with pytest.raises(ValueError):
        agent.edit_project(pid, {"cloud_budget": 50})
    assert len(agent.list_revisions(pid)) == 5
    agent.edit_project(pid, {"cast": [{"name": "Ori", "look": "red scarf"}, {"name": "Una", "look": "teal scarf"}]})
    settings = agent.get_project(pid)["settings"]
    person = settings["cast"][0]["id"]
    rev = agent.get_project(pid)["revision"]
    for name, args, action in [
        ("create_character_reference", [[person]], "cast"),
        ("plan_visuals", [ids[:2]], "plan"),
        ("edit_picture", [ids[0], "redder scarf"], "edit"),
        ("regenerate_shots", [ids[:2]], "images"),
        ("fix_flagged", [], "fix"),
        ("research_topic", [], "research"),
    ]:
        job = agent.TOOLS[name](pid, rev, *args)
        assert job["action"] == action
        agent.TOOLS["cancel_job"](job["id"])
    sheet = agent.export_handoff(pid)
    sheet["shots"] = [dict(sheet["current"]["shots"][0], line="Returned.")]
    done = agent.import_handoff(pid, rev, sheet)
    assert done["shots"] == 3 and agent.list_shots(pid)["items"][0]["line"] == "Returned."


def test_long_scripts_get_real_durations(agent):
    script = "\n".join(["one two three four five six seven"] * 310)
    pid = agent.create_project("Long", script=script)["id"]
    cut = studio_store.read(pid)["cut"]
    assert cut["target_seconds"] == 904 and sum(s["duration"] for s in cut["shots"]) == pytest.approx(904)
    short = agent.create_project("Fitted", script="One.\nTwo three four.", target_seconds=20)["id"]
    assert [s["duration"] for s in studio_store.read(short)["cut"]["shots"]] == [5, 15]
    empty = agent.create_project("Later")["id"]
    assert agent.import_script(empty, 1, script)["shots"] == 310
    with pytest.raises(ValueError, match="20 minutes"):
        agent.import_script(agent.create_project("Too long")["id"], 1, "\n".join(["word " * 60] * 60))


def test_storyboard_finds_the_cast_in_the_prompts(agent):
    made = agent.create_project("Before words", preset="drawn-origins")["id"]
    ori, una = [c["id"] for c in agent.get_project(made)["settings"]["cast"]]
    shots = [
        dict(line="You point.", prompt="Una looks at Ori.", duration=1.5),
        dict(line="Nobody.", prompt="Ori is far away.", cast=[]),
        dict(line="Hills.", prompt="An Original hill."),
    ]
    agent.create_storyboard(made, 1, shots)
    saved = studio_store.read(made)["cut"]["shots"]
    assert [s["cast"] for s in saved] == [[una, ori], [], []] and saved[0]["duration"] == 1.5
    assert "cast" not in shots[0]


def test_edit_one_character(agent):
    pid = agent.create_project("Cast", preset="drawn-origins")["id"]
    ori, una = agent.get_project(pid)["settings"]["cast"]
    agent.edit_characters(pid, {ori["id"]: {"look": "Blue scarf"}})
    assert agent.get_project(pid)["settings"]["cast"] == [ori | {"look": "Blue scarf"}, una]
    for bad in ({"x": {"look": "a"}}, {ori["id"]: {"id": una["id"]}}, {"0" * 32: {"look": "a"}}):
        with pytest.raises(ValueError):
            agent.edit_characters(pid, bad)


def test_restored_take_swaps_and_drops_old_concerns(agent, tmp_path):
    from PIL import Image

    from video_forge.studio_render import import_asset

    pid = agent.create_project("Takes", script="Look.")["id"]
    keys = []
    for colour in ("red", "blue"):
        Image.new("RGB", (64, 36), colour).save(tmp_path / f"{colour}.png")
        keys.append(import_asset(pid, tmp_path / f"{colour}.png", "visual"))
    old, new = keys
    sid = agent.list_shots(pid)["items"][0]["id"]
    agent.edit_timeline(pid, 1, sid, dict(visual=new, takes=[old], concerns=["The drawing is broken"], checked=new, offset=2))
    agent.replace_asset(pid, 2, sid, old)
    shot = agent.inspect_scene(pid, sid)["shot"]
    assert (shot["visual"], shot["takes"], shot["concerns"], shot["checked"], shot["offset"]) == (old, [new], [], "", 0)


def test_suggestions_for_a_recorded_line_can_be_applied(agent, monkeypatch):
    from video_forge import studio_assist

    pid = agent.create_project("Suggest", script="Hello.")["id"]
    sid = agent.list_shots(pid)["items"][0]["id"]
    monkeypatch.setattr(studio_assist, "propose", lambda *a: {"line": "Hello, old friend", "audio": ""})
    changes = agent.suggest_edit(pid, 1, sid, "warmer")
    agent.edit_shots(pid, {sid: changes})
    assert agent.inspect_scene(pid, sid)["shot"]["line"] == "Hello, old friend"


def test_preview_of_chosen_shots(agent):
    pid = agent.create_project("Part", script="One.\nTwo.\nThree.")["id"]
    ids = [s["id"] for s in agent.list_shots(pid)["items"]]
    for name, args, targets in [("render_preview", [ids[1:]], ids[1:]), ("assemble_video", [], [])]:
        job = agent.TOOLS[name](pid, 1, *args)
        assert job["action"] == "preview" and json.loads(job["payload"])["targets"] == targets
        agent.TOOLS["cancel_job"](job["id"])


def test_base_address_can_be_overridden(monkeypatch):
    monkeypatch.setenv("VIDEOFORGE_API", "http://127.0.0.1:9001/")
    spec = importlib.util.spec_from_file_location("studio_agent_env", SCRIPTS / "studio_agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.BASE == "http://127.0.0.1:9001/api/studio"


@pytest.mark.asyncio
async def test_mcp_stdio_roundtrip(agent):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", "-c", RUNNER, agent.BASE, "mcp"],
        cwd=str(SCRIPTS),
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = {item.name: item for item in (await session.list_tools()).tools}
        assert set(tools) == set(agent.TOOLS)
        assert not {"call", "enqueue", "upload", "higgsfield", "shell"} & tools.keys()
        assert "shot_id" in tools["generate_image"].inputSchema["required"]
        created = await session.call_tool("create_project", {"title": "MCP test", "script": "Hello."})
        assert not created.isError
        pid = json.loads(created.content[0].text)["id"]
        shots = await session.call_tool("list_shots", {"project_id": pid})
        assert json.loads(shots.content[0].text)["items"][0]["line"] == "Hello."
        invalid = await session.call_tool("list_shots", {"project_id": "../status"})
        assert invalid.isError


def test_command_line_and_mcp_see_the_same_studio(agent, monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from video_forge import studio_cli as cli
    monkeypatch.setattr(cli, "BASE", agent.BASE)

    def run(*args, **kw):
        done = CliRunner().invoke(cli.app, ["--json", *args], **kw)
        assert done.exit_code == 0, (done.output, done.exception)
        return json.loads(done.stdout)
    script = tmp_path / "lines.txt"
    script.write_text("First line here.\nSecond line here.\n", encoding="utf8")
    made = run("project", "create", "--title", "From the shell", "--script", str(script))
    assert made["shots"] == 2 and agent.get_project(made["id"])["title"] == "From the shell"
    assert [p["id"] for p in run("project", "list")] == [made["id"]]
    assert run("scene", "show", "From the shell", "2")["line"] == "Second line here."
    edit = json.dumps({"shots": {run("scene", "show", made["id"], "1")["id"]: {"prompt": "A cave", "image_model": "z_image"}}})
    run("project", "edit", made["id"], "-i", "-", input=edit)
    assert run("project", "export-storyboard", made["id"])["shots"][0]["image_model"] == "z_image"
    job = run("project", "narrate", made["id"], "--shots", "1", "--no-wait")
    assert run("jobs", "list", "--status", "active")[0]["id"] == job["id"] == agent.list_jobs("active")[0]["id"]
    assert run("jobs", "cancel", job["id"])["status"] == "cancelled"
    batch = tmp_path / "board.json"
    batch.write_text(json.dumps({"style": "ink", "shots": ["A cave", {"prompt": "A fire", "seed": 4}]}))
    monkeypatch.setattr("video_forge.studio_catalog.usable", lambda: {"flux2_klein_4b"})
    queued = run("image", "batch", "-i", str(batch), "--no-wait")
    assert queued["action"] == "picture" and agent.get_job_status(queued["id"])["status"] == "queued"
    assert {m["id"] for m in run("models", "list", "--kind", "image")} == {m["id"] for m in agent.list_models("image")}
