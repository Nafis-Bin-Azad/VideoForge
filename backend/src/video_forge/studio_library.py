"""Saved characters that films can copy. Editing a film never rewrites the library."""
import json
import re
import shutil
from pathlib import Path

from sqlalchemy import text

from video_forge.config import BACKEND_DIR
from video_forge.studio_render import import_asset
from video_forge import studio_store as store
from video_forge.studio_store import Character, uid

LIBRARY = "library"
IMPORTED = "imported.json"


def folder():
    path = store.ROOT / LIBRARY
    path.mkdir(parents=True, exist_ok=True)
    (path / "media").mkdir(exist_ok=True)
    return path


def cards_file():
    return folder() / "characters.json"


def load():
    file = cards_file()
    if not file.is_file():
        return []
    try:
        rows = json.loads(file.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return []
    return [row for row in rows if isinstance(row, dict) and row.get("id") and row.get("name")]


def dump(rows):
    cards_file().write_text(json.dumps(rows, indent=2), encoding="utf8")
    return rows


def media_path(key):
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:jpg|jpeg|png|webp)", key):
        raise ValueError("Invalid library picture")
    path = folder() / "media" / key
    if not path.is_file() or not path.resolve().is_relative_to((folder() / "media").resolve()):
        raise ValueError("Missing library picture")
    return path


def save_sheet(source):
    source = Path(source)
    ext = source.suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        raise ValueError("Library sheets must be pictures")
    key = uid() + ext
    shutil.copyfile(source, folder() / "media" / key)
    return key


def public(row):
    return {k: row.get(k, "") for k in ("id", "name", "look", "rig", "sheet", "source")}


def listed():
    import_legacy()
    return [public(row) for row in load()]


def get(cid):
    row = next((item for item in load() if item["id"] == cid), None)
    if not row:
        raise KeyError("Unknown library character")
    return public(row)


def create(name, look="", rig="", sheet=""):
    name = name.strip()
    if not name:
        raise ValueError("A character needs a name")
    rows = load()
    if any(row["name"].lower() == name.lower() for row in rows):
        raise ValueError("A library character already has that name")
    if sheet:
        media_path(sheet)
    row = dict(id=uid(), name=name[:60], look=look[:600], rig=rig if rig in ("", "scout", "friend") else "", sheet=sheet, source="studio")
    dump([*rows, row])
    return public(row)


def update(cid, **fields):
    rows = load()
    found = next((row for row in rows if row["id"] == cid), None)
    if not found:
        raise KeyError("Unknown library character")
    if "name" in fields:
        name = str(fields["name"]).strip()
        if not name:
            raise ValueError("A character needs a name")
        if any(row["id"] != cid and row["name"].lower() == name.lower() for row in rows):
            raise ValueError("A library character already has that name")
        found["name"] = name[:60]
    if "look" in fields:
        found["look"] = str(fields["look"])[:600]
    if "rig" in fields:
        found["rig"] = fields["rig"] if fields["rig"] in ("", "scout", "friend") else ""
    if "sheet" in fields:
        if fields["sheet"]:
            media_path(fields["sheet"])
        found["sheet"] = fields["sheet"]
    dump(rows)
    return public(found)


def delete(cid):
    rows = load()
    kept = [row for row in rows if row["id"] != cid]
    if len(kept) == len(rows):
        raise KeyError("Unknown library character")
    dump(kept)
    return {"ok": True}


def copy_into(pid, ids):
    """Copy library cards into a film. The film gets its own ids and sheet files."""
    people = []
    known = {row["id"]: row for row in listed()}
    for cid in ids:
        row = known.get(cid)
        if not row:
            raise KeyError("Unknown library character")
        sheet = ""
        if row["sheet"]:
            sheet = import_asset(pid, media_path(row["sheet"]), "visual", dict(provider="library", character=row["id"]))
        people.append(Character(name=row["name"], look=row["look"], rig=row["rig"], sheet=sheet))
    return people


def save_from_film(pid, person):
    """Save a film character into the library without changing the film."""
    sheet = ""
    if person.sheet:
        sheet = save_sheet(store.media(pid, person.sheet))
    existing = next((row for row in load() if row["name"].lower() == person.name.lower()), None)
    if existing:
        return update(existing["id"], look=person.look, rig=person.rig, sheet=sheet or existing["sheet"])
    return create(person.name, person.look, person.rig, sheet)


def _legacy_image(character_id, images):
    root = BACKEND_DIR / "data" / "characters" / character_id
    for item in images:
        if not isinstance(item, dict):
            continue
        name = Path(str(item.get("path") or "")).name
        path = root / name
        if path.is_file() and path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            return path
        nested = root / "images" / name
        if nested.is_file() and nested.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            return nested
    for path in sorted(root.glob("*")):
        if path.is_file() and path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            return path
    return None


def import_legacy():
    """Bring usable cards over from the old character table, once."""
    mark = folder() / IMPORTED
    if mark.is_file():
        return listed_raw()
    rows = load()
    names = {row["name"].lower() for row in rows}
    try:
        with store.session() as db:
            found = db.execute(text("SELECT id,name,description,images_json FROM character_refs")).mappings().all()
    except Exception:
        found = []
    for card in found:
        name = str(card["name"] or "").strip()[:60]
        if not name or name.lower() in names:
            continue
        try:
            images = json.loads(card["images_json"] or "[]")
        except ValueError:
            images = []
        sheet = ""
        picture = _legacy_image(card["id"], images if isinstance(images, list) else [])
        if picture:
            sheet = save_sheet(picture)
        look = str(card["description"] or "")[:600]
        if not look and not sheet:
            continue
        rows.append(dict(id=uid(), name=name, look=look, rig="", sheet=sheet, source="legacy"))
        names.add(name.lower())
    dump(rows)
    mark.write_text("1", encoding="utf8")
    return rows


def listed_raw():
    return load()
