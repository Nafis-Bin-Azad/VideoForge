"""videoforge: the command line of the running studio, for people, scripts and AI agents.

It talks to the same local API as the interface, so there is one engine and one queue.
Results go to stdout as JSON with --json, progress and messages to stderr.
Exit codes: 0 done, 1 not possible, 2 wrong usage, 3 studio not running, 4 job failed or cancelled, 5 job waits for you."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Annotated, Any

import httpx
import typer

BASE = os.environ.get("VIDEOFORGE_API", "http://127.0.0.1:8003").rstrip("/").removesuffix("/api/studio") + "/api/studio"
ROOT = Path(__file__).resolve().parents[3]
FINISHED = {"completed", "failed", "cancelled", "paused", "interrupted", "review"}
CONFIG = "videoforge.json"
state: dict[str, Any] = {"json": False}

app = typer.Typer(name="videoforge", no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False,
                  help="Local AI video studio. Add --json before the command for machine-readable output.",
                  epilog="Exit codes: 0 done, 1 not possible, 2 wrong usage, 3 studio not running, 4 job failed, 5 job is waiting for you.")
groups = {name: typer.Typer(no_args_is_help=True, help=text) for name, text in dict(
    models="Models: list, install, licences and real benchmarks.", image="Pictures outside a film, one or many.",
    video="Clips outside a film.", project="Films from idea to export.", scene="One shot of a film.",
    jobs="The queue.").items()}
for name, group in groups.items():
    app.add_typer(group, name=name)

Wait = Annotated[bool, typer.Option("--wait/--no-wait", help="Wait until the job ends")]
Shots = Annotated[str, typer.Option("--shots", help="Shot ids or numbers, separated by commas")]


class Stop(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def offline(exc):
    return Stop(f"The studio is not running at {BASE}. Start it with Start_VideoForge.bat. ({type(exc).__name__})", 3)


def call(path, method="GET", body=None, timeout=60, **params):
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            reply = client.request(method, f"{BASE}/{path}", json=body, params={k: v for k, v in params.items() if v not in (None, "")})
    except httpx.TransportError as exc:
        raise offline(exc) from None
    if not reply.is_success:
        try:
            detail = reply.json()["detail"]
        except (ValueError, KeyError, TypeError):
            detail = reply.text[:300]
        if isinstance(detail, list):
            detail = "; ".join(f"{'.'.join(map(str, e.get('loc', [])[1:]))}: {e.get('msg')}" for e in detail[:5])
        raise Stop(str(detail))
    return reply.json() if "json" in reply.headers.get("content-type", "") else reply.text


def say(text):
    print(text, file=sys.stderr, flush=True)


def show(data, table=None):
    """JSON for programs. For people a short table when one is given."""
    if state["json"] or table is None:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    rows = [[str(c) for c in row] for row in table]
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))] if rows else []
    for row in rows:
        print("  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip())


def follow(job, wait=True):
    """Print progress until the job ends. Ctrl+C leaves it running in the studio."""
    if not wait:
        return show(job)
    said = None
    while job["status"] not in FINISHED:
        now = (job["progress"], job["message"])
        if now != said:
            said = now
            say(json.dumps(dict(job=job["id"], status=job["status"], progress=now[0], message=now[1])) if state["json"]
                else f"{now[0]:>3}%  {now[1]}")
        time.sleep(1)
        job = call(f"jobs/{job['id']}")
    show(job)
    if job["status"] in ("failed", "cancelled"):
        raise Stop(f"Job {job['id']}: {job['message']}", 4)
    if job["status"] != "completed":
        raise Stop(f"Job {job['id']} is {job['status']}: {job['message']}", 5)
    return None


def project_id(text):
    """An id, the start of one, or an exact title."""
    if re.fullmatch(r"[a-f0-9]{32}", text):
        return text
    found = [p for p in call("projects") if p["id"].startswith(text) and len(text) > 5 or p["title"].lower() == text.lower()]
    if len(found) != 1:
        raise Stop(f"{'Several films match' if found else 'No film matches'} '{text}'. Run: videoforge project list")
    return found[0]["id"]


def shot_ids(cut, text):
    out = []
    for part in filter(None, (x.strip() for x in text.split(","))):
        if part.isdigit() and len(part) < 4:
            if not 1 <= int(part) <= len(cut["shots"]):
                raise Stop(f"There is no shot {part}. The film has {len(cut['shots'])}.")
            out.append(cut["shots"][int(part) - 1]["id"])
        elif any(s["id"] == part for s in cut["shots"]):
            out.append(part)
        else:
            raise Stop(f"There is no shot {part}")
    return out


def queue(film, action, targets="", instruction=""):
    pid = project_id(film)
    found = call(f"projects/{pid}")
    return call(f"projects/{pid}/jobs", "POST", dict(action=action, targets=shot_ids(found["cut"], targets), instruction=instruction,
                                                     revision=found["revision"]))


def read_text(path):
    try:
        return sys.stdin.buffer.read().decode("utf-8-sig") if path == "-" else Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise Stop(f"Cannot read {path}: {exc.strerror}", 2) from None
    except UnicodeDecodeError:
        raise Stop(f"{path} is not a UTF-8 text file", 2) from None


def read_json(path):
    text = read_text(path)
    try:
        return json.loads(text)
    except ValueError as exc:
        raise Stop(f"{path} is not valid JSON: {exc}", 2) from None


def defaults():
    """Optional videoforge.json in the current folder: {"preset": "...", "settings": {...}, "image": {...}, "clip": {...}}."""
    return read_json(CONFIG) if Path(CONFIG).is_file() else {}


def upload(path):
    """Copy a local picture into the studio, so it can be a reference or a first frame."""
    source = Path(path)
    if not source.is_file():
        raise Stop(f"No such file: {path}", 2)
    try:
        with source.open("rb") as data, httpx.Client(timeout=60, trust_env=False) as client:
            reply = client.post(f"{BASE}/tools/upload", files={"file": (source.name, data)})
    except httpx.TransportError as exc:
        raise offline(exc) from None
    if not reply.is_success:
        raise Stop(reply.json().get("detail", reply.text) if "json" in reply.headers.get("content-type", "") else reply.text[:300])
    found = reply.json()
    return dict(project=found["project"], asset=found["key"])


def save_files(job, out):
    """Copy finished files of a job without a film to a folder of your choice."""
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    for a in call(f"jobs/{job}").get("assets", []):
        with httpx.stream("GET", BASE.removesuffix("/api/studio") + a["url"], trust_env=False) as reply:
            reply.raise_for_status()
            target = folder / f"{a['index'] + 1:03}{Path(a['key']).suffix}"
            with target.open("wb") as f:
                for chunk in reply.iter_bytes():
                    f.write(chunk)
        say(f"Saved {target}")


def generate(path, items, wait, out):
    job = call(path, "POST", dict(items=items))
    try:
        follow(job, wait)
    finally:
        if wait and out:
            save_files(job["id"], out)


@app.callback()
def main(as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output")] = False):
    state["json"] = as_json


@app.command()
def doctor():
    """Check the studio, engines, models, disk and graphics card."""
    checks = []

    def add(name, ok, note):
        checks.append(dict(name=name, ok=bool(ok), note=note))
    try:
        status, catalog, hardware = call("status"), call("catalog"), call("hardware")
    except Stop as exc:
        add("studio", False, str(exc))
        show(dict(ok=False, checks=checks), [["FAIL", "studio", str(exc)]])
        raise Stop("The studio is not running", 3) from None
    add("studio", True, BASE)
    gpu = hardware["gpu"] or {}
    add("graphics card", gpu, f"{gpu['name']}, {gpu['used']} of {gpu['total']} MiB used, {gpu.get('temperature')} C" if gpu else "not found")
    add("disk", hardware["disk_free_gib"] > 40, f"{hardware['disk_free_gib']:.0f} GiB free")
    add("ffmpeg", status.get("ffmpeg", True), "found" if status.get("ffmpeg", True) else "missing")
    for kind in ("image", "video", "voice"):
        good = [m["name"] for m in catalog["models"] if m["kind"] == kind and m["ready"] and m["location"] == "local"]
        add(f"{kind} models", good, ", ".join(good) or "none is ready")
    writers = [a["name"] for a in call("assistants") if a["writer"] and a["installed"]]
    add("writer", writers, ", ".join(writers) or "none")
    ok = all(c["ok"] for c in checks)
    show(dict(ok=ok, checks=checks), [["ok" if c["ok"] else "FAIL", c["name"], c["note"]] for c in checks])
    if not ok:
        raise Stop("Some checks failed")


@app.command()
def start(minutes: float = 2):
    """Start the studio when it is not running."""
    try:
        return show(dict(running=True, started=False, projects=len(call("projects"))))
    except Stop:
        pass
    subprocess.Popen(["cmd", "/c", "start", "", str(ROOT / "Start_VideoForge.bat")], cwd=ROOT)
    limit = time.monotonic() + minutes * 60
    while time.monotonic() < limit:
        time.sleep(2)
        try:
            return show(dict(running=True, started=True, projects=len(call("projects"))))
        except Stop:
            continue
    raise Stop("The studio did not start in time", 3)


@app.command()
def mcp():
    """Run the MCP server on stdin and stdout, for Claude Code, Codex, Cursor and others."""
    raise SystemExit(subprocess.call([sys.executable, str(ROOT / "backend/scripts/studio_agent.py"), "mcp"]))


def minutes(seconds):
    return "not measured" if not seconds else f"{seconds:.1f} s"


@groups["models"].command("list")
def models_list(kind: str = ""):
    """All models with state, size, memory and measured time."""
    rows = [m for m in call("catalog")["models"] if kind in ("", m["kind"])]
    show(rows, [["ID", "KIND", "STATE", "GB", "VRAM", "TIME", "LICENCE"],
                *([m["id"], m["kind"], "ready" if m["ready"] else m["reason"][:44] or "not installed", f"{m['total_bytes'] / 1e9:.1f}",
                   f"{m['vram_gib']:g}", minutes((m["measured"] or {}).get("median_seconds")), m["license"]["name"]] for m in rows)])


@groups["models"].command("show")
def models_show(model: str):
    """Everything about one model."""
    found = next((m for m in call("catalog")["models"] if m["id"] == model), None)
    if not found:
        raise Stop(f"Unknown model {model}")
    show(found)


@groups["models"].command("install")
def models_install(model: str, accept_license: Annotated[bool, typer.Option(help="You have read and accept the licence")] = False, wait: Wait = True):
    """Download the missing files. Models with special terms need --accept-license."""
    if accept_license:
        call(f"catalog/{model}/license", "POST", dict(accept=True))
    follow(call(f"catalog/{model}/install", "POST", {}), wait)


@groups["models"].command("benchmark")
def models_benchmark(models: Annotated[list[str] | None, typer.Argument()] = None, all_installed: bool = False, repeats: int = 2, wait: Wait = True):
    """Time real generations on this computer."""
    chosen = models or [m["id"] for m in call("catalog")["models"] if all_installed and m["ready"] and m["location"] == "local"]
    if not chosen:
        raise Stop("Name a model or use --all-installed", 2)
    follow(call("benchmark", "POST", dict(models=chosen, repeats=repeats)), wait)


def image_item(prompt, shared=None, **more):
    return defaults().get("image", {}) | (shared or {}) | {"prompt": prompt} | {k: v for k, v in more.items() if v not in (None, "", [])}


@groups["image"].command("generate")
def image_generate(prompt: str, model: str = "", aspect: str = "", size: str = "", seed: int | None = None, steps: int | None = None,
                   negative: str = "", style: str = "", reference: Annotated[list[str] | None, typer.Option(help="Local picture, may be repeated")] = None,
                   edit: Annotated[bool, typer.Option(help="Change the first reference instead of drawing a new scene")] = False,
                   count: Annotated[int, typer.Option(min=1, max=20)] = 1, out: Annotated[str, typer.Option(help="Folder for copies")] = "", wait: Wait = True):
    """Draw one picture, or several variants with --count."""
    item = image_item(prompt, model=model, aspect=aspect, size=size, seed=seed, steps=steps, negative=negative, style=style,
                      references=[upload(p) for p in reference or []], edit=edit or None)
    generate("generate/pictures", [item | ({"seed": seed + i} if seed is not None else {}) for i in range(count)], wait, out)


@groups["image"].command("batch")
def image_batch(input: Annotated[str, typer.Option("--input", "-i", help="JSON list, {items:[...]}, or a storyboard with shots. - reads stdin")],
                out: str = "", wait: Wait = True):
    """Draw many pictures from a JSON file. See examples/storyboard.json."""
    data = read_json(input)
    items = data if isinstance(data, list) else data.get("items") or data.get("shots") or []
    shared = {} if isinstance(data, list) else {k: data[k] for k in ("model", "style", "aspect", "size", "negative") if k in data}
    allowed = {"prompt", "model", "negative", "style", "aspect", "size", "seed", "steps", "references", "character_ids", "edit", "name"}
    built = []
    for i, item in enumerate(items):
        item = {"prompt": item} if isinstance(item, str) else dict(item)
        if not item.get("prompt"):
            raise Stop(f"Entry {i + 1} has no prompt", 2)
        item["references"] = [upload(r) if isinstance(r, str) else r for r in item.get("references", [])]
        built.append(image_item(item["prompt"], shared, **{k: v for k, v in item.items() if k in allowed - {"prompt"}}))
    if not built:
        raise Stop("The file has no pictures to draw", 2)
    generate("generate/pictures", built, wait, out)


@groups["video"].command("generate")
def video_generate(prompt: str, image: Annotated[str, typer.Option(help="Local picture for the first frame")] = "", end_image: str = "", model: str = "",
                   seconds: float = 4, seed: int | None = None, aspect: str = "", out: str = "", wait: Wait = True):
    """Make one clip from text or from a picture."""
    item = defaults().get("clip", {}) | {"prompt": prompt, "seconds": seconds}
    item |= {k: v for k, v in dict(model=model, seed=seed, aspect=aspect, start=image and upload(image), end=end_image and upload(end_image)).items()
             if v not in (None, "")}
    generate("generate/clips", [item], wait, out)


def brief(p):
    cut = p["cut"]
    return dict(id=p["id"], revision=p["revision"], title=cut["title"], shots=len(cut["shots"]),
                seconds=round(sum(s["duration"] for s in cut["shots"]), 1))


@groups["project"].command("list")
def project_list():
    """All films."""
    rows = call("projects")
    show(rows, [["ID", "SHOTS", "PICTURES", "VOICE", "SECONDS", "TITLE"],
                *([p["id"], p["shots"], p["illustrated"], p["narrated"], p["seconds"], p["title"]] for p in rows)])


def cast_shots(cut, shots):
    """Characters named in a picture description take part in that shot. A missing length is estimated from the words."""
    for person in cut.get("cast", []):
        person.setdefault("id", uuid.uuid4().hex)
    out = []
    for i, shot in enumerate(shots):
        found = [(m.start(), c["id"]) for c in cut.get("cast", []) if (m := re.search(rf"\b{re.escape(c['name'])}\b", shot.get("prompt") or ""))]
        words = len((shot.get("line") or "").split())
        out.append({"cast": [key for _, key in sorted(found)][:4], "duration": max(.5, words / 2.4) if words else 4, "seed": 42 + i} | shot)
    return out


@groups["project"].command("create")
def project_create(topic: Annotated[str, typer.Argument(help="Title or topic, the same as --title")] = "", title: str = "", preset: str = "", minutes: float = 0, shots: int = 0, sources: Annotated[str, typer.Option(help="Text file with notes")] = "",
                   script: Annotated[str, typer.Option(help="Text file, one narrated shot per line")] = "", online_research: bool = False,
                   mode: Annotated[str, typer.Option(help="automatic, guided or manual")] = "", performance: str = "",
                   spec: Annotated[str, typer.Option(help="JSON file, see examples/project.json")] = "",
                   run: Annotated[bool, typer.Option(help="Make the whole film right away")] = False, wait: Wait = True):
    """Create a film from options or a JSON file."""
    title = title or topic
    given = read_json(spec) if spec else {}
    if unknown := set(given) - {"title", "preset", "target_seconds", "target_shots", "mode", "performance", "sources", "online_research",
                                "script", "shots", "settings"}:
        raise Stop(f"{spec} has unknown entries: {', '.join(sorted(unknown))}. Film settings belong in \"settings\"", 2)
    data = defaults() | given
    wanted = preset or data.get("preset") or "ink-explainer"
    presets = {p["id"]: p for p in call("presets")}
    if wanted not in presets:
        raise Stop(f"Unknown preset {wanted}. Choose one of: {', '.join(presets)}", 2)
    cut = presets[wanted]["cut"] | data.get("settings", {})
    pace = cut.get("target_seconds", 90) / cut.get("target_shots", 24)
    lines = read_text(script) if script else data.get("script") or []
    lines = [x.strip() for x in (lines.splitlines() if isinstance(lines, str) else lines) if x.strip()]
    spoken = round(sum(len(x.split()) for x in lines) / 2.4)
    seconds = round(minutes * 60) or data.get("target_seconds") or spoken or cut.get("target_seconds", 90)
    given = dict(title=title or data.get("title"), target_seconds=seconds,
                 target_shots=len(lines) or shots or data.get("target_shots") or min(300, max(1, round(seconds / pace))),
                 sources=read_text(sources) if sources else data.get("sources"), mode=mode or data.get("mode"),
                 performance=performance or data.get("performance"), online_research=online_research or data.get("online_research"))
    cut |= {k: v for k, v in given.items() if v}
    if not given["title"]:
        raise Stop("A film needs --title", 2)
    if lines:
        cut["shots"] = [dict(line=x, seed=42 + i, duration=max(.5, len(x.split()) / 2.4)) for i, x in enumerate(lines)]
    elif data.get("shots"):
        cut["shots"] = cast_shots(cut, data["shots"])
    made = call("projects", "POST", cut)
    if run:
        say(f"Created {made['id']}")
        return follow(queue(made["id"], "produce"), wait)
    return show(brief(made))


@groups["project"].command("show")
def project_show(film: str, full: bool = False):
    """A film's settings, or everything with --full."""
    found = call(f"projects/{project_id(film)}")
    show(found if full else brief(found) | {"settings": {k: v for k, v in found["cut"].items() if k not in ("shots", "sources")}})


@groups["project"].command("edit")
def project_edit(film: str, changes: Annotated[str, typer.Option("--input", "-i", help='JSON {"cut":{...},"shots":{id:{...}}}, - reads stdin')]):
    """Change settings and shots. Approved shots stay locked."""
    show(brief(call(f"projects/{project_id(film)}/edits", "POST", read_json(changes))))


def stage(name, action, text):
    if action in ("music", "thumbnails"):
        def command(film: str, wish: Annotated[str, typer.Option(help="What you want to hear or see")] = "", wait: Wait = True):
            follow(queue(film, action, "", wish), wait)
    else:
        def command(film: str, shots: Shots = "", wait: Wait = True):
            follow(queue(film, action, shots), wait)
    command.__doc__ = text
    groups["project"].command(name)(command)


for _name, _action, _text in (
        ("research", "research", "Collect sources and write the research dossier. Needs online research switched on."),
        ("script", "script", "Write the script with pictures and motion for an empty film."),
        ("verify", "verify", "Compare the script with its sources."),
        ("storyboard", "plan", "Write picture prompts, cast, camera and sound notes for shots without one."),
        ("cast", "cast", "Draw missing character sheets."),
        ("views", "views", "Draw missing views and expressions of the characters."),
        ("elements", "elements", "Draw missing reference pictures of places and objects."),
        ("narrate", "narrate", "Record missing narration."),
        ("generate", "images", "Draw missing pictures, or the chosen shots again."),
        ("animate", "video", "Make the marked clips, or clips of the chosen shots."),
        ("music", "music", "Compose background music."),
        ("sounds", "sounds", "Place sound effects."),
        ("check", "vision", "Look at new pictures and note problems."),
        ("fix", "fix", "Redraw pictures with noted problems."),
        ("upscale", "upscale", "Enlarge finished pictures. The original stays as a take."),
        ("preview", "preview", "Small preview film."),
        ("render", "export", "Final film, stems, captions and editable package."),
        ("publish", "publish", "Titles, description and tags for YouTube. Nothing is uploaded."),
        ("thumbnails", "thumbnails", "Three thumbnails."),
        ("produce", "produce", "Everything that is still missing, from research to thumbnails."),
        ("resume", "produce", "Continue an interrupted film. Finished work is kept.")):
    stage(_name, _action, _text)


@groups["project"].command("export-storyboard")
def export_storyboard(film: str):
    """The storyboard as JSON."""
    found = call(f"projects/{project_id(film)}")
    at, rows = 0, []
    names = {c["id"]: c["name"] for c in found["cut"]["cast"]}
    for s in found["cut"]["shots"]:
        rows.append({k: s[k] for k in ("id", "chapter", "line", "prompt", "video_prompt", "motion", "transition", "sound_note", "image_model", "clip")}
                    | dict(start=round(at, 2), end=round(at + s["duration"], 2), characters=[names.get(c, c) for c in s["cast"]]))
        at += s["duration"]
    print(json.dumps(dict(title=found["cut"]["title"], style=found["cut"]["style"], shots=rows), indent=2, ensure_ascii=False))


@groups["scene"].command("show")
def scene_show(film: str, shot: str):
    """All settings of one shot."""
    cut = call(f"projects/{project_id(film)}")["cut"]
    key = shot_ids(cut, shot)[0]
    show(next(s for s in cut["shots"] if s["id"] == key))


@groups["scene"].command("regenerate")
def scene_regenerate(film: str, shot: str, what: Annotated[str, typer.Option(help="picture, clip or voice")] = "picture", prompt: str = "", model: str = "",
                     change: Annotated[str, typer.Option(help="Change one thing in the current picture")] = "", wait: Wait = True):
    """Redraw, re-animate or re-record one shot. The old picture stays as a take."""
    action = {"picture": "images", "clip": "video", "voice": "narrate"}.get(what)
    if not action:
        raise Stop("--what is picture, clip or voice", 2)
    pid = project_id(film)
    key = shot_ids(call(f"projects/{pid}")["cut"], shot)[0]
    patch = {k: v for k, v in {"video_prompt" if what == "clip" else "prompt": prompt,
                               "video_model" if what == "clip" else "image_model": model}.items() if v}
    if patch:
        call(f"projects/{pid}/edits", "POST", {"shots": {key: patch}})
    follow(queue(pid, "edit" if change else action, key, change), wait)


@groups["jobs"].command("list")
def jobs_list(status: Annotated[str, typer.Option(help="active, queued, running, paused, review, completed, failed")] = "", limit: int = 30):
    """Newest jobs of all films."""
    rows = call("jobs", status=status, limit=limit)
    show(rows, [["ID", "ACTION", "STATUS", "%", "FILM", "MESSAGE"],
                *([j["id"], j["action"], j["status"], j["progress"], (j.get("project_title") or "")[:28], j["message"][:60]] for j in rows)])


@groups["jobs"].command("show")
def jobs_show(job: str, wait: Annotated[bool, typer.Option("--wait", help="Follow it until it ends")] = False):
    """State and files of one job."""
    follow(call(f"jobs/{job}"), wait)


def control(name, text):
    def command(job: str):
        show(call(f"jobs/{job}/{name}", "POST"))
    command.__doc__ = text
    groups["jobs"].command(name)(command)


for _name, _text in dict(pause="Pause at the next safe point.", resume="Continue a paused or interrupted job.", cancel="Stop a job. Finished files stay.",
                         retry="Queue the unfinished part of a job again.").items():
    control(_name, _text)


def run():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        app(standalone_mode=False)
    except typer.Exit as exc:
        sys.exit(exc.exit_code)
    except Stop as exc:
        say(json.dumps(dict(error=str(exc), code=exc.code)) if state["json"] else f"Error: {exc}")
        sys.exit(exc.code)
    except (KeyboardInterrupt, typer.Abort):
        say("Stopped watching. The job keeps running in the studio.")
        sys.exit(130)
    except Exception as exc:
        # Click reports wrong options through its own exception type, which knows how to print itself.
        if hasattr(exc, "format_message"):
            say(f"Error: {exc.format_message()}")
            sys.exit(2)
        raise


if __name__ == "__main__":
    run()
