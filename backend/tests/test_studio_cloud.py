"""No provider processes, credentials or network. Local media checks use Pillow and FFmpeg."""

import io
import json
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from video_forge import studio_cloud as cloud
from video_forge import studio_jobs as jobs
from video_forge import studio_store as store
from video_forge.api.routes.studio import router
from video_forge.config import get_settings
from video_forge.core.models.base import Base

MODEL = "test_model"
URL = "https://cdn.higgsfield.ai/video?signature=do-not-log"
JOB = {"status": "completed", "id": "id-1", "result_url": URL}
MODELS = [{"type": "image", "job_set_type": MODEL}]


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.setattr(cloud, "_binary", lambda: tmp_path / "mock.exe")
    cli = Mock(side_effect=[MODELS, {"credits_exact": "0.5"}, {"jobs": [JOB]}])
    monkeypatch.setattr(cloud, "_cli", cli)
    http = Mock(side_effect=AssertionError("Unexpected download"))
    monkeypatch.setattr(httpx, "HTTPTransport", lambda *, retries: httpx.MockTransport(http))
    return cli, http


def image_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (37, 23), "teal").save(buffer, "JPEG")
    return buffer.getvalue()


def test_approved_shot_through_queue(tmp_path, monkeypatch, offline, caplog):
    cli, http = offline
    caplog.set_level("INFO")
    http.side_effect = lambda request: httpx.Response(200, content=image_bytes())
    monkeypatch.setenv("ATF_ENV_FILE", str(tmp_path / "absent"))
    monkeypatch.setattr(get_settings().storage, "db_path", str(tmp_path / "db.sqlite"))
    monkeypatch.setattr(store, "MEDIA", tmp_path / "media")
    monkeypatch.setattr(jobs, "ROOT", tmp_path)
    Base.metadata.create_all(store.engine())
    jobs.recover()
    app = FastAPI()
    app.include_router(router, prefix="/api/studio")
    client = TestClient(app, base_url="http://127.0.0.1/api/studio")
    project = client.post(
        "projects",
        json={
            "title": "Test",
            "style": "Ink",
            "bible": "Character notes",
            "shots": [{"line": "A", "provider": "higgsfield", "prompt": "First"}, {"line": "B", "approved": True}],
        },
    ).json()
    pid = project["id"]
    target, other = project["cut"]["shots"]
    endpoint = "projects/" + pid + "/higgsfield"
    grant = dict(
        target=target["id"],
        revision=project["revision"],
        action="images",
        model=MODEL,
        prompt="Ink\nCharacter notes\nFirst",
        max_credits=0.5,
        approved=True,
    )
    for change in ({"approved": 1}, {"approved": "true"}, {"max_credits": True}, {"max_credits": "2"}):
        assert client.post(endpoint, json=grant | change).status_code == 422
    for change in ({"prompt": "First"}, {"revision": 0}, {"target": other["id"]}, {"approved": False}):
        assert client.post(endpoint, json=grant | change).status_code == 409
    assert jobs.next_job() is None
    assert not cli.called
    submitted = client.post(endpoint, json=grant)
    submitted.raise_for_status()
    assert client.post(endpoint, json=grant).status_code == 409
    queued = jobs.next_job()
    assert submitted.json()["id"] == queued["id"]
    jobs.execute(queued)
    current = store.read(pid)
    shot, preserved = current["cut"]["shots"]
    assert preserved == other
    assert current["revision"] == project["revision"] + 1
    asset = store.media(pid, shot["visual"])
    with Image.open(asset) as image:
        assert image.format == "PNG" and image.size == (37, 23)
    receipt = json.loads(asset.with_suffix(".json").read_text())["source"]
    assert receipt == dict(provider="higgsfield", model=MODEL, kind="image", quoted_credits=0.5, generation_id="id-1")
    assert http.call_count == 1
    assert "do-not-log" not in caplog.text
    assert cli.call_count == 3
    quote, create = [call.args[1] for call in cli.call_args_list[1:]]
    assert quote == ["generate", "cost", MODEL, "--prompt", grant["prompt"]]
    assert create[:5] == ["generate", "create", *quote[2:]]


def test_video_and_ffprobe(tmp_path, offline):
    cli, http = offline
    cli.side_effect = [[{"type": "video", "job_set_type": MODEL}], {"credits": 0}, [JOB]]
    fixture = tmp_path / "fixture.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            "color=size=48x32:duration=0.4",
            "-c:v",
            "mpeg4",
            str(fixture),
        ],
        check=True,
        timeout=10,
    )
    http.side_effect = lambda request: httpx.Response(200, content=fixture.read_bytes())
    dest = tmp_path / "video.mp4"
    receipt = cloud.generate("Pan slowly", "video", dest, MODEL, 0)
    assert Path(receipt["path"]) == dest and dest.read_bytes() == fixture.read_bytes()
    assert cli.call_count == 3 and http.call_count == 1


@pytest.mark.parametrize(
    "quote",
    [
        {},
        {"credits": None},
        {"credits": "nan"},
        {"credits": "-1"},
        {"credits": True},
        {"credits_exact": "Infinity"},
        {"credits_exact": "1.00000000000000001", "credits": 1},
        {"credits": 0, "error": "private"},
        {"credits": 2, "credits_exact": 0},
    ],
)
def test_invalid_or_inconsistent_price(tmp_path, offline, quote):
    cli, http = offline
    cli.side_effect = [MODELS, quote]
    with pytest.raises(RuntimeError, match="No generation submitted"):
        cloud.generate("Test", "image", tmp_path / "image.png", MODEL, 1)
    assert cli.call_count == 2 and not http.called
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("cap", [True, None, -1, float("inf"), float("nan")])
def test_invalid_grant(tmp_path, offline, cap):
    with pytest.raises(ValueError):
        cloud.generate("Test", "image", tmp_path / "image.png", MODEL, cap)
    assert not offline[0].called


def test_wrong_media_kind_does_not_send_prompt(tmp_path, offline):
    offline[0].side_effect = [[{"type": "video", "job_set_type": MODEL}]]
    with pytest.raises(RuntimeError, match="No generation submitted"):
        cloud.generate("Test", "image", tmp_path / "image.png", MODEL, 0)
    assert offline[0].call_count == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/x",
        "https://higgsfield.ai.invalid/x",
        "http://cdn.higgsfield.ai/x",
        "https://name:secret@cdn.higgsfield.ai/x",
        "https://cdn.higgsfield.ai:999/x",
        "file:///tmp/other",
    ],
)
def test_reject_untrusted_delivery_urls(tmp_path, offline, url):
    with pytest.raises(ValueError):
        cloud._download(url, tmp_path / "file", "image")
    assert not offline[1].called


@pytest.mark.parametrize("status", [200, 302, 500])
def test_bad_delivery_keeps_only_the_attempt_record(tmp_path, offline, status):
    cli, http = offline
    http.side_effect = lambda request: httpx.Response(status, content=b"invalid", headers={"location": URL})
    dest = tmp_path / "image.png"
    with pytest.raises(RuntimeError, match="charged") as error:
        cloud.generate("Test", "image", dest, MODEL, 1)
    assert "do-not-log" not in str(error.value)
    assert http.call_count == 1 and cli.call_count == 3
    assert list(tmp_path.iterdir()) == [tmp_path / "image.png.submitted"]


def test_shell_free_cli_arguments(tmp_path, monkeypatch):
    invoke = Mock(return_value=subprocess.CompletedProcess([], 0, b"{}"))
    monkeypatch.setattr(subprocess, "run", invoke)
    exe = tmp_path / "higgsfield.exe"
    prompt = 'A & B | "quoted"  100% complete'
    args = ["generate", "cost", MODEL, "--prompt", prompt]
    _real_cli(exe, args)
    assert invoke.call_args.args[0] == [str(exe), *args, "--json", "--no-color"]
    assert invoke.call_args.kwargs["shell"] is False


_real_cli = cloud._cli
_real_binary = cloud._binary


@pytest.mark.skipif(os.name != "nt", reason="Windows npm wrapper")
def test_only_native_windows_executable(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(cloud.shutil, "which", lambda _: str(tmp_path / "higgsfield.cmd"))
    with pytest.raises(RuntimeError):
        _real_binary()
    vendor = tmp_path / "npm/node_modules/@higgsfield/cli/vendor/hf.exe"
    vendor.parent.mkdir(parents=True)
    vendor.touch()
    assert _real_binary() == vendor
