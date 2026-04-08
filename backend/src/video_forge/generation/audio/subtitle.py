from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from video_forge.core.schemas.audio import SubtitleEntry, SubtitleTrack
from video_forge.core.schemas.project import ShotPlan

logger = logging.getLogger(__name__)


class SubtitleGenerator:
    def generate_from_scene_timeline(
        self, timeline: list[dict[str, Any]], scene_bible: Any
    ) -> SubtitleTrack:
        entries: list[SubtitleEntry] = []
        index = 1

        for entry in timeline:
            text = entry.get("dialogue_line") or entry.get("audio_line", "")
            if not text:
                continue

            start = entry.get("start_time", 0.0)
            end = entry.get("end_time", start + entry.get("duration", 5.0))
            speaker = entry.get("speaker", "")

            span = end - start
            pad = min(0.5, span * 0.1) if span > 1.0 else 0.0
            display = f"{speaker}: {text}" if speaker else text

            entries.append(SubtitleEntry(
                index=index,
                start_seconds=round(start + pad, 2),
                end_seconds=round(max(start + pad + 0.1, end - pad), 2),
                text=display,
                speaker=speaker,
            ))
            index += 1

        return SubtitleTrack(entries=entries)

    def generate_from_timeline(self, timeline: list[dict[str, Any]]) -> SubtitleTrack:
        entries: list[SubtitleEntry] = []
        index = 1

        for entry in timeline:
            text = entry.get("dialogue_line") or entry.get("audio_line", "")
            if not text:
                continue

            start = entry.get("start_time", 0.0)
            end = entry.get("end_time", start + entry.get("duration", 5.0))

            speaker = ""
            if text.startswith("[") and "]: " in text:
                bracket_end = text.index("]: ")
                speaker = text[1:bracket_end]
                display_text = text[bracket_end + 3:]
            else:
                display_text = text

            span = end - start
            pad = min(0.5, span * 0.1) if span > 1.0 else 0.0
            entries.append(SubtitleEntry(
                index=index,
                start_seconds=round(start + pad, 2),
                end_seconds=round(max(start + pad + 0.1, end - pad), 2),
                text=display_text,
                speaker=speaker,
            ))
            index += 1

        return SubtitleTrack(entries=entries)

    def generate_from_shots(self, shots: list[ShotPlan]) -> SubtitleTrack:
        entries: list[SubtitleEntry] = []
        current_time = 0.0
        index = 1

        for shot in shots:
            text = shot.subtitle_line or shot.dialogue_line or shot.audio_line
            if not text:
                current_time += shot.duration_seconds
                continue

            speaker = ""
            display_text = text
            if text.startswith("[") and "]: " in text:
                bracket_end = text.index("]: ")
                speaker = text[1:bracket_end]
                display_text = text[bracket_end + 3:]

            end_time = current_time + shot.duration_seconds
            span = shot.duration_seconds
            pad = min(0.3, span * 0.08) if span > 1.0 else 0.0

            entries.append(SubtitleEntry(
                index=index,
                start_seconds=round(current_time + pad, 2),
                end_seconds=round(max(current_time + pad + 0.1, end_time - pad), 2),
                text=display_text,
                speaker=speaker,
            ))
            index += 1
            current_time += shot.duration_seconds

        return SubtitleTrack(entries=entries)

    def save_srt(self, track: SubtitleTrack, output_path: str) -> str:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(track.to_srt(), encoding="utf-8")
        logger.info("Saved SRT subtitle: %s", path)
        return str(path)

    def save_vtt(self, track: SubtitleTrack, output_path: str) -> str:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(track.to_vtt(), encoding="utf-8")
        logger.info("Saved VTT subtitle: %s", path)
        return str(path)
