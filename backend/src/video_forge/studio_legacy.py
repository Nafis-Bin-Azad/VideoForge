"""Stage verified VideoForge2 backups locally. Never enqueue historical jobs."""

import argparse
import hashlib
import json
import math
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

TABLES = {
    "jobs",
    "events",
    "trend_topics",
    "video_joins",
    "projects",
    "story_bibles",
    "scenes",
    "shots",
    "prompt_artifacts",
    "media_artifacts",
    "generation_jobs",
    "prompt_guides",
    "prompt_guide_sources",
}
ID_COLUMNS = {"jobs": "job_id", "video_joins": "join_id"}
APP_ID = 0x56464C31  # VFL1
SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    source TEXT PRIMARY KEY, digest TEXT NOT NULL, report TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES sources(source),
    project TEXT NOT NULL, kind TEXT NOT NULL, raw_row TEXT NOT NULL, warnings TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS by_project ON records(project, kind);
"""


def _key(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _read(path: Path, *, snapshot: bool = False) -> sqlite3.Connection:
    # SQLite's ordinary read-only mode can still create WAL sidecars. Use
    # immutable only for closed snapshots that passed the journal check.
    options = "?mode=ro&immutable=1" if snapshot else "?mode=ro"
    db = sqlite3.connect(path.resolve().as_uri() + options, uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema = OFF")
    return db


def _payload(raw: dict) -> dict | None:
    try:
        body = json.loads(raw["payload"])
    except (ValueError, TypeError):
        return None
    return body if isinstance(body, dict) else None


def _warnings(kind: str, raw: dict, body: dict | None, owner: str, keys: set[tuple]) -> list[str]:
    problems = []
    if owner and (owner, "projects", owner) not in keys:
        problems.append("missing_project")
    if kind == "events" and ("", "jobs", raw["job_id"]) not in keys:
        problems.append("missing_job")
    if body is None:
        return problems + ["invalid_payload"]
    if owner and body.get("projectId", body.get("project_id", owner)) != owner:
        problems.append("conflicting_project")
    for field, table in (("shot", "shots"), ("scene", "scenes")):
        ref = body.get(field + "Id", body.get(field + "_id"))
        if ref and (owner, table, str(ref)) not in keys:
            problems.append("missing_" + field)
    artifacts = ("prompt_artifacts", "media_artifacts", "story_bibles")
    refs = body.get("sourceArtifactIds") or []
    if not isinstance(refs, list):
        return problems + ["invalid_source_artifacts"]
    for ref in refs:
        if not any((owner, table, str(ref)) in keys for table in artifacts):
            problems.append("missing_source_artifact")
    return problems


def _stage_one(dest: sqlite3.Connection, path: Path, entry: dict) -> dict:
    source = _key(entry["original"])
    for suffix in ("-wal", "-journal"):
        journal = Path(str(path) + suffix)
        if journal.exists() and journal.stat().st_size:
            raise ValueError("Use a closed, standalone SQLite backup with no pending journal")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    counts = {name: n for name, n in entry["counts"].items() if name != "sqlite_sequence"}
    existing = dest.execute("SELECT digest, report FROM sources WHERE source=?", (source,)).fetchone()
    if existing:
        if existing[0] != digest:
            raise ValueError("Source changed. Stage the newer snapshot in a separate database.")
        report = json.loads(existing[1])
        actual = dict(dest.execute("SELECT kind, count(*) FROM records WHERE source=? GROUP BY kind", (source,)))
        if report["counts"] != counts or actual != {t: n for t, n in counts.items() if n}:
            raise ValueError("Existing staging counts do not match the manifest")
        return report

    with closing(_read(path, snapshot=True)) as src:
        if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Snapshot integrity check failed")
        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        tables.discard("sqlite_sequence")
        if not tables or not tables <= TABLES or tables != set(counts):
            raise ValueError("Unexpected snapshot schema or manifest table mismatch")

        # Index every ID first. Some artifacts refer to records in later tables.
        keys = set()
        for kind in sorted(tables):
            key = ID_COLUMNS.get(kind, "id")
            columns = {r[1] for r in src.execute(f'PRAGMA table_info("{kind}")')}
            required = {key, "payload"}
            if kind == "events":
                required.add("job_id")
            if kind in {"shots", "scenes", "media_artifacts", "prompt_artifacts", "story_bibles"}:
                required.add("project_id")
            if not required <= columns:
                raise ValueError("Unsupported columns in " + kind)
            owner = "id" if kind == "projects" else ("project_id" if "project_id" in columns else "''")
            rows = src.execute(f'SELECT {owner}, {key} FROM "{kind}"')
            before = len(keys)
            for project_id, original_id in rows:
                identity = (project_id or "", kind, str(original_id))
                if original_id in ("", None) or identity in keys:
                    raise ValueError("Missing or repeated identifier within project in " + kind)
                keys.add(identity)
            if len(keys) - before != counts[kind]:
                raise ValueError("Backup row count mismatch in " + kind)

        dest.execute("INSERT INTO sources VALUES (?,?,?)", (source, digest, "{}"))
        warnings = Counter()
        for kind in sorted(tables):
            for row in src.execute(f'SELECT * FROM "{kind}"'):
                raw = dict(row)
                original_id = str(raw[ID_COLUMNS.get(kind, "id")])
                owner = original_id if kind == "projects" else raw.get("project_id") or ""
                project = _key(source, "projects", owner) if owner else ""
                item = project if kind == "projects" else _key(source, project, kind, original_id)
                issues = _warnings(kind, raw, _payload(raw), owner, keys)
                warnings.update(f"{kind}.{issue}" for issue in issues)
                dest.execute(
                    "INSERT INTO records VALUES (?,?,?,?,?,?)",
                    (item, source, project, kind, json.dumps(raw), json.dumps(issues)),
                )
    imported = dest.execute("SELECT count(*) FROM records WHERE source=?", (source,)).fetchone()[0]
    if imported != sum(counts.values()):
        raise ValueError("Incomplete import")
    report = {"source": source, "rows": imported, "counts": counts, "warnings": dict(warnings)}
    dest.execute("UPDATE sources SET report=? WHERE source=?", (json.dumps(report), source))
    return report


def stage_snapshots(index: Path, db: Path) -> list[dict]:
    """Stage an entire backup index in one transaction. Return aggregate diagnostics only."""
    entries = json.loads(index.read_text(encoding="utf-8-sig"))
    if not entries or len({e["original"] for e in entries}) != len(entries):
        raise ValueError("Empty manifest or repeated source")
    paths = [Path(e["snapshot"]).resolve(strict=True) for e in entries]
    if any(path.parent != index.resolve().parent for path in paths):
        raise ValueError("Expected standalone snapshots next to the index")
    protected = [index, *paths, *(Path(e["original"]) for e in entries)]
    for path in protected:
        if db.resolve() == path.resolve() or (db.exists() and path.exists() and db.samefile(path)):
            raise ValueError("Choose a separate staging file")
    db.parent.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(db)) as dest, dest:
        dest.execute("PRAGMA trusted_schema = OFF")
        dest.execute("PRAGMA foreign_keys = ON")
        app_id = dest.execute("PRAGMA application_id").fetchone()[0]
        if app_id != APP_ID and (app_id or dest.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()):
            raise ValueError("Refusing to modify a non-staging database")
        dest.executescript(f"BEGIN IMMEDIATE; PRAGMA application_id={APP_ID};" + SCHEMA)
        return [_stage_one(dest, path, entry) for path, entry in zip(paths, entries, strict=True)]


def _text(value: object, limit: int = 4096) -> str:
    return value[:limit] if isinstance(value, str) else ""


def list_projects(db: Path) -> list[dict]:
    """Read only allowlisted metadata for local display."""
    if not db.is_file():
        return []
    projects = []
    with closing(_read(db)) as conn:
        for row in conn.execute("""
            SELECT p.id, p.raw_row, SUM(r.kind='shots') AS shot_count,
                   SUM(json_array_length(r.warnings)) AS unresolved_links
            FROM records p JOIN records r ON r.project=p.id
            WHERE p.kind='projects' GROUP BY p.id
        """):
            raw = json.loads(row["raw_row"])
            body = _payload(raw) or {}
            projects.append(
                {
                    "id": row["id"],
                    "title": _text(body.get("title"), 250) or "Untitled project",
                    "aspect_ratio": _text(body.get("aspectRatio"), 16),
                    "updated_at": _text(raw.get("updated_at"), 40),
                    "shot_count": row["shot_count"],
                    "unresolved_links": row["unresolved_links"],
                }
            )
    return sorted(projects, key=lambda p: p["updated_at"], reverse=True)


def load_project(db: Path, project_id: str) -> dict:
    """Return local shot drafts only. Never return paths, settings, job requests, or provider data."""
    project = next((p for p in list_projects(db) if p["id"] == project_id), None)
    if project is None:
        raise KeyError("Unknown legacy project")
    shots = []
    with closing(_read(db)) as conn:
        for row in conn.execute("SELECT * FROM records WHERE kind='shots' AND project=?", (project_id,)):
            body = _payload(json.loads(row["raw_row"]))
            if body is None or "conflicting_project" in json.loads(row["warnings"]):
                continue
            duration = body.get("duration")
            if type(duration) not in (int, float) or not 0 < duration <= 1200 or not math.isfinite(duration):
                duration = None
            shots.append(
                {
                    "id": row["id"],
                    "title": _text(body.get("title"), 250),
                    "description": _text(body.get("description")),
                    "duration": duration,
                    "order": body["order"] if type(body.get("order")) is int else 0,
                    "approved": body.get("approved") is True,
                    "locked": body.get("locked") is True,
                    "image_prompt": _text(body.get("imagePrompt")),
                    "video_prompt": _text(body.get("videoPrompt")),
                }
            )
    return {**project, "shots": sorted(shots, key=lambda shot: (shot["order"], shot["id"]))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    print(json.dumps(stage_snapshots(args.index, args.database), indent=2))
