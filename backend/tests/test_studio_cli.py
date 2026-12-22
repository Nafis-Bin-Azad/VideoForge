"""The command line against the real API routes, without a running studio."""
import json

import pytest
from typer.testing import CliRunner

from video_forge import studio_cli as cli
from video_forge import studio_jobs


def run(*args, code=0, **kw):
    done = CliRunner().invoke(cli.app, ["--json", *args], **kw)
    if isinstance(done.exception, cli.Stop):
        assert done.exception.code == code, str(done.exception)
        return str(done.exception)
    assert done.exit_code == code, done.output
    return json.loads(done.stdout) if done.stdout.strip() else None


def test_a_stopped_studio_has_its_own_exit_code(monkeypatch):
    monkeypatch.setattr(cli, "BASE", "http://127.0.0.1:9/api/studio")
    assert "not running" in run("project", "list", code=3)


def test_statuses_that_end_waiting_match_the_queue():
    source = open(studio_jobs.__file__, encoding="utf8").read()
    for status in ("completed", "review"):
        assert f'update(run.job,"{status}"' in source and status in cli.FINISHED


def test_bad_files_are_usage_errors(tmp_path):
    broken = tmp_path / "x.json"
    broken.write_text("{")
    assert "not valid JSON" in run("image", "batch", "-i", str(broken), code=2)
    broken.write_text('{"shots":[{"seed":1}]}')
    assert "no prompt" in run("image", "batch", "-i", str(broken), code=2)


def test_shot_numbers_and_ids():
    cut = dict(shots=[dict(id="a" * 32), dict(id="b" * 32)])
    assert cli.shot_ids(cut, "2, " + "a" * 32) == ["b" * 32, "a" * 32]
    with pytest.raises(cli.Stop):
        cli.shot_ids(cut, "3")


def test_reference_upload_needs_the_studio_and_missing_files_are_usage_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "BASE", "http://127.0.0.1:9/api/studio")
    picture = tmp_path / "a.png"
    picture.write_bytes(b"x")
    assert "not running" in run("image", "generate", "x", "--reference", str(picture), code=3)
    monkeypatch.setattr(cli, "call", lambda path, *a, **k: [dict(id="ink-explainer", cut={})])
    assert "Cannot read" in run("project", "create", "--title", "T", "--script", str(tmp_path / "none.txt"), code=2)
    spec = tmp_path / "spec.json"
    spec.write_text('{"title":"T","style":"ink"}')
    assert "style" in run("project", "create", "--spec", str(spec), code=2)


def test_the_named_file_wins_over_folder_defaults(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "videoforge.json").write_text('{"image":{"model":"z_image","size":"draft"}}')
    (tmp_path / "board.json").write_text('{"model":"flux2_klein_4b","shots":["A cave",{"prompt":"b","model":"flux3_klein"}]}')
    seen = []
    monkeypatch.setattr(cli, "generate", lambda path, items, wait, out: seen.extend(items))
    run("image", "batch", "-i", "board.json")
    assert [(i["model"], i["size"]) for i in seen] == [("flux2_klein_4b", "draft"), ("flux3_klein", "draft")]


def test_a_script_text_becomes_lines(monkeypatch, tmp_path):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(dict(title="T", script="First line.\nSecond line.\n")))
    sent = []

    def call(path, method="GET", body=None, **_):
        if path == "presets":
            return [dict(id="ink-explainer", cut={})]
        sent.append(body)
        return dict(id="a" * 32, revision=1, cut=body)
    monkeypatch.setattr(cli, "call", call)
    run("project", "create", "--spec", str(spec))
    assert [s["line"] for s in sent[0]["shots"]] == ["First line.", "Second line."]


def test_every_queue_action_has_a_command():
    commands = {c.name for c in cli.groups["project"].registered_commands}
    assert {"views", "elements", "upscale"} <= commands
