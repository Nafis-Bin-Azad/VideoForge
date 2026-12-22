"""Standalone stills and image-to-video clips that do not need a full film."""
from pathlib import Path

from sqlalchemy import text

from video_forge import studio_library as library, studio_providers as providers
from video_forge.studio_render import import_asset
from video_forge import studio_store as store
from video_forge.studio_store import Character, Cut, Shot

TITLE = "Studio tools"


def busy():
    store.setup()
    with store.session() as db:
        if db.execute(text("SELECT 1 FROM studio_queue WHERE status IN ('running','queued','pausing','cancelling')")).first():
            raise ValueError("Wait for the current studio job to finish.")


def project():
    from video_forge.studio_store import session as store_session
    from sqlalchemy import text as sql
    store.setup()
    with store_session() as db:
        row = db.execute(sql(
            "SELECT h.project FROM studio_history h JOIN projects p ON p.id=h.project "
            "WHERE p.title=:t ORDER BY h.revision DESC LIMIT 1"), dict(t=TITLE)).first()
    if row:
        return row[0]
    return store.save(Cut(title=TITLE, mode="manual", cast=[], cast_plan="none"))["id"]


def workdir(pid):
    path = store.MEDIA / pid / "work"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cast_from(pid, character_ids):
    people = []
    known = {row["id"]: row for row in library.listed()}
    for cid in character_ids:
        row = known.get(cid)
        if not row:
            raise KeyError("Unknown library character")
        sheet = import_asset(pid, library.media_path(row["sheet"]), "visual") if row.get("sheet") else ""
        people.append(Character(name=row["name"], look=row["look"], rig="", sheet=sheet))
    return people[:4]


def generate(prompt, style="", character_ids=None):
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("Describe the picture first")
    busy()
    pid = project()
    cast = cast_from(pid, character_ids or [])
    shot = Shot(line=prompt[:4000], prompt=prompt[:4000], cast=[c.id for c in cast])
    cut = Cut(title=TITLE, style=(style or "").strip() or Cut.model_fields["style"].default,
              cast=cast, shots=[shot], mode="manual", cast_plan="none")
    keys = []
    errors = providers.wan_batch(pid, [providers.image_task(pid, cut, shot)], workdir(pid),
                                 lambda *a: None, lambda i, key: keys.append(key), lambda: None)
    if errors or not keys:
        raise ValueError(next(iter(errors.values()), "The picture engine did not return a still"))
    return dict(project=pid, key=keys[0], url=f"/api/studio/projects/{pid}/media/{keys[0]}")


def animate(image, prompt="", duration=4):
    prompt = (prompt or "").strip() or "Subtle natural motion, keep the same characters and drawing style."
    busy()
    pid = project()
    source = Path(str(image))
    key = import_asset(pid, source, "visual") if source.is_file() else str(image)
    store.media(pid, key)
    shot = Shot(line=prompt[:4000], prompt=prompt[:4000], visual=key, duration=max(2, min(9, float(duration) or 4)))
    cut = Cut(title=TITLE, shots=[shot], mode="manual", cast_plan="none")
    keys = []
    errors = providers.wan_batch(pid, [providers.video_task(pid, cut, shot)], workdir(pid),
                                 lambda *a: None, lambda i, key: keys.append(key), lambda: None)
    if errors or not keys:
        raise ValueError(next(iter(errors.values()), "The video engine did not return a clip"))
    return dict(project=pid, key=keys[0], url=f"/api/studio/projects/{pid}/media/{keys[0]}")
