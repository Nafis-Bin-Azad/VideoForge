from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _sanitize_folder_label(text: str, max_len: int = 72) -> str:
    """Safe single path segment: Date_Time_Prompt style (no subfolders)."""
    raw = (text or "").strip() or "scene"
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", raw)
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"_+", "_", s).strip("._")
    if not s:
        s = "scene"
    return s[:max_len]


class SceneOutputLayout:
    """Structured output folder tree for a single scene pipeline run.

    Creates a human-readable folder hierarchy under a timestamped scene root
    so every artifact produced by the pipeline is organized and inspectable.
    """

    SUBFOLDERS = (
        "scripts",
        "characters",
        "location-pack",
        "stills",
        "composites",
        "shots",
        "short-scenes",
        "audio",
        "subtitles",
        "json-flow",
        "reviews",
        "logs",
        "diagnostics",
        "final-output",
    )

    def __init__(
        self,
        base_output_dir: str | Path,
        scene_slug: str,
        *,
        concept: str | None = None,
    ) -> None:
        """One folder per run: ``YYYY-MM-DD_HH-MM-SS_<sanitized prompt>``."""
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        label = _sanitize_folder_label(concept or scene_slug or "scene")
        folder_name = f"{ts}_{label}"
        self.root = Path(base_output_dir) / folder_name

    @classmethod
    def from_existing(cls, root: str | Path) -> "SceneOutputLayout":
        layout = cls.__new__(cls)
        layout.root = Path(root)
        return layout

    @property
    def scripts_dir(self) -> Path:
        return self.root / "scripts"

    @property
    def characters_dir(self) -> Path:
        return self.root / "characters"

    @property
    def stills_dir(self) -> Path:
        return self.root / "stills"

    @property
    def location_pack_dir(self) -> Path:
        return self.root / "location-pack"

    @property
    def composites_dir(self) -> Path:
        return self.root / "composites"

    @property
    def shots_dir(self) -> Path:
        return self.root / "shots"

    @property
    def videos_dir(self) -> Path:
        return self.root / "short-scenes"

    @property
    def audio_dir(self) -> Path:
        return self.root / "audio"

    @property
    def subtitles_dir(self) -> Path:
        return self.root / "subtitles"

    @property
    def json_flow_dir(self) -> Path:
        return self.root / "json-flow"

    @property
    def reviews_dir(self) -> Path:
        return self.root / "reviews"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def diagnostics_dir(self) -> Path:
        return self.root / "diagnostics"

    @property
    def final_dir(self) -> Path:
        return self.root / "final-output"

    def save_json(self, subdir: str, filename: str, data: Any) -> Path:
        target = self.root / subdir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        return target

    def artifact_path(self, subdir: str, filename: str) -> Path:
        target = self.root / subdir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        return target
