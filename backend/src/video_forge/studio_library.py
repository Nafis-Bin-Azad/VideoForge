"""Saved characters, places, props, maps and objects that films can copy. Editing a film never rewrites the library."""
import hashlib
import io
import json
import logging
import re
from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import ValidationError
from sqlalchemy import text

from video_forge.config import BACKEND_DIR
from video_forge.studio_render import import_asset
from video_forge import studio_store as store
from video_forge.studio_store import Character, Element, uid

logger = logging.getLogger(__name__)
LIBRARY = "library"
IMPORTED = "imported.json"
KINDS = ("character", "place", "prop", "map", "object")
PICTURES = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
MAX_BYTES = 25 * 1024**2
MAX_SIDE = 12000
MAX_CAST, MAX_ELEMENTS = 12, 40
FIELDS = ("look", "hair", "face", "clothing", "body")


class Card(Character):
    kind: Literal["character", "place", "prop", "map", "object"] = "character"
    source: str = "studio"


def folder():
    path = store.ROOT / LIBRARY
    (path / "media").mkdir(parents=True, exist_ok=True)
    return path


def cards_file():
    """The library file of earlier versions. It is read once and then stays as a backup."""
    return folder() / "characters.json"


# ---------------------------------------------------------------- pictures

def media_path(key):
    if not re.fullmatch(r"[a-f0-9]{32}\.(?:jpg|jpeg|png|webp)", key):
        raise ValueError("Invalid library picture")
    path = folder() / "media" / key
    if not path.is_file() or not path.resolve().is_relative_to((folder() / "media").resolve()):
        raise ValueError("Missing library picture")
    return path


def picture_type(data):
    """File ending for a real, readable picture. The name of an upload proves nothing."""
    if len(data) > MAX_BYTES:
        raise ValueError(f"The picture is larger than {MAX_BYTES // 1024**2} MB")
    try:
        with Image.open(io.BytesIO(data)) as image:
            kind, size = image.format, image.size
            if kind in PICTURES and max(size) <= MAX_SIDE:
                image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("This file is not a readable picture") from None
    if kind not in PICTURES:
        raise ValueError("Library sheets must be JPG, PNG or WebP pictures")
    if min(size) < 16 or max(size) > MAX_SIDE:
        raise ValueError(f"The picture must be between 16 and {MAX_SIDE} pixels on each side")
    return PICTURES[kind]


def save_picture(data):
    # Named after the content, so saving a card twice keeps one file.
    key = hashlib.sha256(data).hexdigest()[:32] + picture_type(data)
    path = folder() / "media" / key
    if not path.is_file():
        part = path.with_name(uid() + ".part")
        part.write_bytes(data)
        part.replace(path)
    return key


def save_sheet(source):
    source = Path(source)
    if source.stat().st_size > MAX_BYTES:
        raise ValueError(f"The picture is larger than {MAX_BYTES // 1024**2} MB")
    return save_picture(source.read_bytes())


# ---------------------------------------------------------------- the table

def tables(db):
    db.execute(text("""CREATE TABLE IF NOT EXISTS studio_library(
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, content TEXT NOT NULL, deleted TEXT DEFAULT '',
        created TEXT DEFAULT CURRENT_TIMESTAMP, updated TEXT DEFAULT CURRENT_TIMESTAMP)"""))
    db.execute(text("CREATE TABLE IF NOT EXISTS studio_library_imports(name TEXT PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP)"))


def imports(db):
    if not db.execute(text("SELECT 1 FROM sqlite_master WHERE name='studio_library_imports'")).first():
        return set()
    return {row[0] for row in db.execute(text("SELECT name FROM studio_library_imports"))}


def ready():
    """Create the table and bring older libraries over, once. A source that cannot be read is tried again later."""
    with store.session() as db:
        if {"file", "characters"} <= imports(db):
            return
    with store.session(True) as db:
        tables(db)
        done = imports(db)
        for name, bring in (("file", import_file), ("characters", import_legacy)):
            if name not in done and bring(db):
                db.execute(text("INSERT INTO studio_library_imports(name) VALUES(:n)"), dict(n=name))


def shown(row):
    # Cards from before a field existed get its default here.
    return dict(Card.model_validate(json.loads(row["content"])).model_dump(), created=row["created"], updated=row["updated"], deleted=row["deleted"])


def find(db, cid, deleted=False):
    row = db.execute(text("SELECT * FROM studio_library WHERE id=:i"), dict(i=cid)).mappings().first()
    if not row or bool(row["deleted"]) != deleted:
        raise KeyError("Unknown library card")
    return shown(row)


def taken(db, kind, name, cid=""):
    rows = db.execute(text("SELECT id,name FROM studio_library WHERE kind=:k AND deleted=''"), dict(k=kind))
    return any(row[0] != cid and row[1].casefold() == name.casefold() for row in rows)


def check(values):
    """A valid card, with a message people can act on when it is not."""
    values = {**values, "name": str(values.get("name", "")).strip()[:60]}
    if not values["name"]:
        raise ValueError("A library card needs a name")
    for field in FIELDS:
        if field in values:
            values[field] = str(values[field]).strip()
    try:
        card = Card.model_validate(values)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ValueError(f"The library card is not valid: {'.'.join(map(str, first['loc']))}: {first['msg']}") from None
    for key in (card.sheet, *(v.asset for v in card.views)):
        if key:
            media_path(key)
    return card


def write(db, card, fresh=False):
    if taken(db, card.kind, card.name, card.id):
        raise ValueError("The library already has a card with that name")
    values = dict(i=card.id, k=card.kind, n=card.name, c=card.model_dump_json())
    db.execute(text("INSERT INTO studio_library(id,kind,name,content) VALUES(:i,:k,:n,:c)" if fresh else
                    "UPDATE studio_library SET kind=:k,name=:n,content=:c,updated=CURRENT_TIMESTAMP WHERE id=:i"), values)


def listed(kind="", deleted=False):
    if kind and kind not in KINDS:
        raise ValueError("Choose character, place, prop, map or object")
    ready()
    with store.session() as db:
        rows = db.execute(text("SELECT * FROM studio_library WHERE (deleted!='')=:d AND (:k='' OR kind=:k) ORDER BY rowid"),
                          dict(d=int(deleted), k=kind)).mappings().all()
    return [shown(row) for row in rows]


def get(cid):
    ready()
    with store.session() as db:
        return find(db, cid)


def create(name, look="", rig="", sheet="", **fields):
    card = check(dict(fields, name=name, look=look, rig=rig, sheet=sheet))
    ready()
    with store.session(True) as db:
        write(db, card, fresh=True)
        return find(db, card.id)


def update(cid, **fields):
    ready()
    with store.session(True) as db:
        # Read inside the write transaction, so two quick edits never undo each other.
        before = {k: v for k, v in find(db, cid).items() if k in Card.model_fields}
        write(db, check({**before, **fields, "id": cid}))
        return find(db, cid)


def delete(cid):
    """Hide a card. The pictures stay, so it can come back."""
    ready()
    with store.session(True) as db:
        find(db, cid)
        db.execute(text("UPDATE studio_library SET deleted=CURRENT_TIMESTAMP WHERE id=:i"), dict(i=cid))
    return {"ok": True, "id": cid}


def restore(cid):
    ready()
    with store.session(True) as db:
        row = find(db, cid, deleted=True)
        if taken(db, row["kind"], row["name"], cid):
            raise ValueError("Another card uses that name now. Rename it first, then restore this one.")
        db.execute(text("UPDATE studio_library SET deleted='',updated=CURRENT_TIMESTAMP WHERE id=:i"), dict(i=cid))
        return find(db, cid)


# ---------------------------------------------------------------- films

def copy_card(pid, row):
    """One library card as a member of a film, with its own id and picture files."""
    def bring(key):
        return import_asset(pid, media_path(key), "visual", dict(provider="library", character=row["id"])) if key else ""
    if row["kind"] != "character":
        look = Character(name=row["name"], **{k: row[k] for k in (*FIELDS, "palette")}).describe()
        return Element(kind=row["kind"], name=row["name"], look=look[:600], sheet=bring(row["sheet"]))
    return Character(**{k: row[k] for k in ("name", "rig", *FIELDS, "palette")}, sheet=bring(row["sheet"]),
                     views=[{**view, "asset": bring(view["asset"])} for view in row["views"]])


def copy_into(pid, ids):
    """Copy library cards for a film. Nothing is added to the film yet."""
    known = {row["id"]: row for row in listed()}
    if any(cid not in known for cid in ids):
        raise KeyError("Unknown library card")
    return [copy_card(pid, known[cid]) for cid in ids]


def refusal(cut, kind, name):
    """Why a card cannot join this film, or an empty string."""
    people = kind == "character"
    group, limit = (cut.cast, MAX_CAST) if people else (cut.elements, MAX_ELEMENTS)
    if name.lower() in {item.name.lower() for item in group}:
        return "The film already has this name"
    if len(group) >= limit:
        return f"A film can hold {limit} {'characters' if people else 'places and objects'}"
    return ""


def add_to_film(pid, ids):
    """Add cards to a film and say which ones were left out, and why."""
    ids = list(dict.fromkeys(ids))
    known = {row["id"]: row for row in listed()}
    if any(cid not in known for cid in ids):
        raise KeyError("Unknown library card")
    trial = store.Cut.model_validate(store.read(pid)["cut"])
    skipped, wanted = [], []
    for row in (known[cid] for cid in ids):
        reason = refusal(trial, row["kind"], row["name"])
        if reason:
            skipped.append(dict(id=row["id"], name=row["name"], reason=reason))
            continue
        item = Character(name=row["name"]) if row["kind"] == "character" else Element(name=row["name"])
        (trial.cast if row["kind"] == "character" else trial.elements).append(item)
        wanted.append(row)
    if not wanted:
        return dict(store.read(pid), added=[], skipped=skipped)
    copies = [(row, copy_card(pid, row)) for row in wanted]
    late, added = [], []

    def apply(cut):
        for row, item in copies:
            # The film may have changed while the pictures were copied.
            reason = refusal(cut, row["kind"], row["name"])
            if reason:
                late.append(dict(id=row["id"], name=row["name"], reason=reason))
                continue
            (cut.cast if row["kind"] == "character" else cut.elements).append(item)
            added.append(dict(id=item.id, name=item.name, kind=row["kind"]))
            if row["kind"] == "character":
                cut.cast_plan = "manual"
    return dict(store.mutate(pid, apply), added=added, skipped=skipped + late)


def save_from_film(pid, item):
    """Save a film character, place or object into the library without changing the film."""
    def bring(key):
        return save_sheet(store.media(pid, key)) if key else ""
    kind = getattr(item, "kind", "character")
    fields = item.model_dump(exclude={"id", "name", "kind", "sheet", "views"})
    sheet = bring(item.sheet)
    views = [{**view.model_dump(), "asset": bring(view.asset)} for view in getattr(item, "views", [])]
    existing = next((row for row in listed(kind) if row["name"].casefold() == item.name.casefold()), None)
    if existing:
        return update(existing["id"], **fields, sheet=sheet or existing["sheet"], views=views or existing["views"])
    return create(item.name, **fields, sheet=sheet, views=views, kind=kind)


# ---------------------------------------------------------------- older libraries

def join(db, row):
    """Store one imported card. A card that no longer fits is skipped, the others still arrive."""
    try:
        for field in FIELDS:
            row[field] = str(row.get(field) or "")[:Card.model_fields[field].metadata[0].max_length]
        if row.get("sheet"):
            try:
                media_path(row["sheet"])
            except ValueError:
                row["sheet"] = ""
        write(db, check(row), fresh=True)
    except ValueError as exc:
        logger.warning("Library card %s was not imported: %s", row.get("name"), exc)


def import_file(db):
    """characters.json of earlier versions. The file itself is never changed."""
    file = cards_file()
    if not file.is_file():
        return True
    try:
        rows = json.loads(file.read_text(encoding="utf8"))
        if not isinstance(rows, list):
            raise ValueError("not a list")
    except (OSError, ValueError) as exc:
        logger.warning("%s cannot be read and was left alone: %s", file, exc)
        return False
    for row in rows:
        if isinstance(row, dict) and row.get("name"):
            kept = {k: row[k] for k in ("name", "look", "rig", "sheet", "source") if row.get(k)}
            if kept.get("rig") not in (None, "scout", "friend"):
                kept.pop("rig")
            if re.fullmatch(r"[a-f0-9]{32}", str(row.get("id"))):
                kept["id"] = row["id"]
            join(db, kept)
    return True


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


def import_legacy(db):
    """Usable cards from the character table of the first VideoForge."""
    if (folder() / IMPORTED).is_file():
        return True
    if not db.execute(text("SELECT 1 FROM sqlite_master WHERE name='character_refs'")).first():
        return True
    # Any other database error is real. It stops here instead of being mistaken for an empty library.
    for card in db.execute(text("SELECT id,name,description,images_json FROM character_refs")).mappings().all():
        try:
            images = json.loads(card["images_json"] or "[]")
        except ValueError:
            images = []
        sheet = ""
        picture = _legacy_image(card["id"], images if isinstance(images, list) else [])
        if picture:
            try:
                sheet = save_sheet(picture)
            except (OSError, ValueError) as exc:
                logger.warning("The picture of %s was not imported: %s", card["name"], exc)
        look = str(card["description"] or "")
        if look or sheet:
            join(db, dict(name=card["name"] or "", look=look, sheet=sheet, source="legacy"))
    return True
