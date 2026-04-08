from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _index_path(output_dir: str | Path) -> Path:
    """Single index file at the output root (no ``projects/`` subfolder)."""
    return Path(output_dir) / "artifact_index.json"


def _legacy_index_path(output_dir: str | Path) -> Path:
    return Path(output_dir) / "projects" / "artifact_index.json"


def _normalize_candidate(path_value: str, manifest_dir: Path) -> Path:
    candidate = Path(path_value)
    if not candidate.is_absolute():
        candidate = (manifest_dir / candidate).resolve()
    return candidate


def build_artifact_file_map(manifest: dict[str, Any], manifest_dir: Path) -> dict[str, str]:
    """Build a deterministic filename->absolute-path map for one job manifest."""
    file_map: dict[str, str] = {}

    def add_path(path_value: str) -> None:
        candidate = _normalize_candidate(path_value, manifest_dir)
        if candidate.is_file() and candidate.name not in file_map:
            file_map[candidate.name] = str(candidate)

    for value in manifest.get("images", {}).values():
        if isinstance(value, str):
            add_path(value)
    for values in manifest.get("character_stills", {}).values():
        if isinstance(values, list):
            for value in values:
                if isinstance(value, str):
                    add_path(value)
    for value in manifest.get("composites", {}).values():
        if isinstance(value, str):
            add_path(value)
    for value in manifest.get("location_pack", {}).values():
        if isinstance(value, str):
            add_path(value)
    for value in manifest.get("videos", {}).values():
        if isinstance(value, str):
            add_path(value)
    for value in manifest.get("audio", {}).values():
        if isinstance(value, str):
            add_path(value)

    subtitles = manifest.get("subtitles")
    if isinstance(subtitles, str):
        add_path(subtitles)

    final_output = manifest.get("final_output")
    if isinstance(final_output, str):
        add_path(final_output)

    for artifact in manifest.get("all_artifacts", []) or []:
        if isinstance(artifact, dict):
            path_value = artifact.get("path")
            if isinstance(path_value, str):
                add_path(path_value)

    return dict(sorted(file_map.items()))


def upsert_artifact_index(output_dir: str | Path, job_id: str, file_map: dict[str, str]) -> Path:
    path = _index_path(output_dir)
    path.parent.mkdir(parents=True, exist_ok=True)

    index_data: dict[str, dict[str, str]] = {}
    if path.exists():
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                index_data = {
                    str(k): dict(v)
                    for k, v in parsed.items()
                    if isinstance(k, str) and isinstance(v, dict)
                }
        except json.JSONDecodeError:
            index_data = {}

    index_data[job_id] = dict(sorted(file_map.items()))
    ordered = dict(sorted(index_data.items()))
    path.write_text(json.dumps(ordered, indent=2), encoding="utf-8")
    return path


def lookup_artifact_path(output_dir: str | Path, job_id: str, filename: str) -> Path | None:
    root = Path(output_dir)
    for path in (_index_path(root), _legacy_index_path(root)):
        if not path.exists():
            continue
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            continue
        job_map = parsed.get(job_id)
        if not isinstance(job_map, dict):
            continue
        resolved = job_map.get(filename)
        if not isinstance(resolved, str):
            continue
        candidate = Path(resolved)
        if candidate.is_file():
            return candidate
    return None
