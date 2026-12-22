"""Exercise the API and its SQLite store without starting any media services."""

import httpx
import pytest
import pytest_asyncio

from video_forge import database
from video_forge.app import create_app
from video_forge.core.models.project import SceneModel, ShotModel


@pytest_asyncio.fixture
async def client(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "_engine", None)
    monkeypatch.setattr(database, "_session_factory", None)
    monkeypatch.setattr(database, "_get_db_url", lambda: f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    try:
        await database.init_db()
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as session:
            yield session
    finally:
        await database.close_db()


@pytest.mark.asyncio
async def test_openapi_and_health(client):
    assert (await client.get("/api/health")).json()["status"] == "ok"
    paths = (await client.get("/openapi.json")).json()["paths"]
    upload = paths["/api/assets/characters/{character_id}/images"]["post"]
    assert "multipart/form-data" in upload["requestBody"]["content"]


@pytest.mark.asyncio
async def test_two_large_storyboards_survive_database_restart(client):
    project_ids = {}
    for title in ("First", "Second"):
        response = await client.post("/api/projects/", json={"title": title, "auto_plan": False})
        response.raise_for_status()
        project_id = response.json()["project_id"]
        project_ids[title] = project_id
        async with database.get_db_session() as session:
            scene = SceneModel(project_id=project_id, title="Opening")
            session.add(scene)
            await session.flush()
            session.add_all(
                ShotModel(
                    project_id=project_id,
                    scene_id=scene.id,
                    sequence_index=i,
                    prompt=f"{title} shot {i}",
                    duration_seconds=2.5,
                    status="approved" if i == 42 else "pending",
                )
                for i in reversed(range(250))
            )

    await database.close_db()
    await database.init_db()
    summaries = (await client.get("/api/projects/")).json()
    assert len(summaries) == 2
    seen = set()
    for summary in summaries:
        title = summary["title"]
        assert summary["total_shots"] == 250
        assert summary["total_duration"] == 625
        detail = (await client.get(f"/api/projects/{project_ids[title]}")).json()
        shots = detail["shots"]
        assert [shot["prompt"] for shot in shots] == [f"{title} shot {i}" for i in range(250)]
        assert shots[42]["status"] == "approved"
        seen.update(shot["id"] for shot in shots)
    assert len(seen) == 500
