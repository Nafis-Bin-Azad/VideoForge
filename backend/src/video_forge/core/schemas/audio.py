from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from video_forge.core.enums import AudioStrategy


class VoicePreset(BaseModel):
    voice_id: str
    name: str
    language: str = "en"
    gender: str = ""
    age_range: str = ""
    style: str = ""
    speed: float = 1.0
    pitch: float = 1.0
    provider: str = "default"
    metadata: dict[str, Any] = Field(default_factory=dict)


class AudioRequest(BaseModel):
    text: str
    voice_preset: str = "default"
    language: str = "en"
    speed: float = 1.0
    pitch: float = 1.0
    sample_rate: int = 44100
    output_format: str = "wav"
    pronunciation_overrides: dict[str, str] = Field(default_factory=dict)
    pause_after_ms: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class AudioResult(BaseModel):
    request_id: str = ""
    output_path: str = ""
    duration_seconds: float = 0.0
    sample_rate: int = 44100
    text_spoken: str = ""
    voice_used: str = ""
    generation_time_seconds: float = 0.0
    error: str | None = None


class SubtitleEntry(BaseModel):
    index: int
    start_seconds: float
    end_seconds: float
    text: str
    speaker: str = ""
    style: str = ""


class SubtitleTrack(BaseModel):
    entries: list[SubtitleEntry] = Field(default_factory=list)
    language: str = "en"
    format: str = "srt"

    def to_srt(self) -> str:
        lines: list[str] = []
        for entry in self.entries:
            start = _format_srt_time(entry.start_seconds)
            end = _format_srt_time(entry.end_seconds)
            lines.append(f"{entry.index}")
            lines.append(f"{start} --> {end}")
            lines.append(entry.text)
            lines.append("")
        return "\n".join(lines)

    def to_vtt(self) -> str:
        lines: list[str] = ["WEBVTT", ""]
        for entry in self.entries:
            start = _format_vtt_time(entry.start_seconds)
            end = _format_vtt_time(entry.end_seconds)
            lines.append(f"{start} --> {end}")
            lines.append(entry.text)
            lines.append("")
        return "\n".join(lines)


class MuxRequest(BaseModel):
    video_path: str
    audio_path: str | None = None
    subtitle_path: str | None = None
    output_path: str
    output_format: str = "mkv"
    audio_strategy: AudioStrategy = AudioStrategy.SEPARATE_PIPELINE
    metadata: dict[str, Any] = Field(default_factory=dict)


class MuxResult(BaseModel):
    output_path: str = ""
    duration_seconds: float = 0.0
    file_size_bytes: int = 0
    has_audio: bool = False
    has_subtitles: bool = False
    error: str | None = None


class TimelineEntry(BaseModel):
    shot_id: str
    start_seconds: float
    end_seconds: float
    audio_path: str | None = None
    video_path: str | None = None
    subtitle_entries: list[SubtitleEntry] = Field(default_factory=list)


class SoundtrackMetadata(BaseModel):
    title: str = ""
    mood: str = ""
    genre: str = ""
    bpm: int | None = None
    duration_seconds: float = 0.0
    prompt: str = ""
    path: str | None = None


class SpeakerSlot(BaseModel):
    """Stable mapping of a slot index to a character and their resolved voice."""
    slot_index: int
    character_id: str
    character_name: str
    voice_id: str = ""
    tts_preset: str = ""
    tts_backend: str = "edge_tts"


class SpeakerSlotMap(BaseModel):
    """Deterministic, project-wide speaker-to-character mapping.

    Once a character occupies a slot index it keeps that slot for the entire
    project, even across scenes where the character is absent.
    """
    slots: list[SpeakerSlot] = Field(default_factory=list)

    def resolve(self, character_name: str) -> SpeakerSlot | None:
        needle = character_name.strip().lower()
        for slot in self.slots:
            if slot.character_name.lower() == needle:
                return slot
        return None

    def resolve_by_id(self, character_id: str) -> SpeakerSlot | None:
        for slot in self.slots:
            if slot.character_id == character_id:
                return slot
        return None

    def get_or_assign(
        self,
        character_name: str,
        character_id: str = "",
        voice_id: str = "",
        tts_preset: str = "",
        tts_backend: str = "edge_tts",
    ) -> SpeakerSlot:
        existing = self.resolve(character_name)
        if existing:
            if voice_id and not existing.voice_id:
                existing.voice_id = voice_id
            if tts_preset and not existing.tts_preset:
                existing.tts_preset = tts_preset
            return existing
        slot = SpeakerSlot(
            slot_index=len(self.slots) + 1,
            character_id=character_id,
            character_name=character_name,
            voice_id=voice_id,
            tts_preset=tts_preset,
            tts_backend=tts_backend,
        )
        self.slots.append(slot)
        return slot


def _format_srt_time(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int((seconds % 1) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _format_vtt_time(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int((seconds % 1) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"
