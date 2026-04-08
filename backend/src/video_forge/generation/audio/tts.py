from __future__ import annotations

import asyncio
import logging
import subprocess
import time
import uuid
from pathlib import Path

from video_forge.config import get_settings
from video_forge.core.schemas.audio import AudioRequest, AudioResult
from video_forge.generation.audio.base import AudioGenerator

logger = logging.getLogger(__name__)

DEFAULT_VOICES = {
    "default": "en-US-AriaNeural",
    "male": "en-US-GuyNeural",
    "female": "en-US-JennyNeural",
    "narrator": "en-US-DavisNeural",
    "young_female": "en-US-AnaNeural",
    "british_male": "en-GB-RyanNeural",
    "british_female": "en-GB-SoniaNeural",
    "japanese_female": "ja-JP-NanamiNeural",
    "japanese_male": "ja-JP-KeitaNeural",
}


def _resolve_voice(preset: str) -> str:
    return DEFAULT_VOICES.get(preset, preset)


def _probe_duration(path: str) -> float:
    import re
    try:
        result = subprocess.run(
            ["ffmpeg", "-i", path, "-f", "null", "-"],
            capture_output=True, text=True, timeout=15,
        )
        m = re.search(r"Duration:\s*(\d{2}):(\d{2}):(\d{2})\.(\d+)", result.stderr)
        if not m:
            return 0.0
        h, mn, s, frac = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
        return h * 3600 + mn * 60 + s + float(f"0.{frac}")
    except Exception as exc:
        logger.warning("Duration probe failed for %s: %s", path, exc)
        return 0.0


class TTSAudioGenerator(AudioGenerator):
    """TTS generator backed by edge-tts (Microsoft Edge neural voices)."""

    @property
    def backend_name(self) -> str:
        return "tts"

    async def generate(self, request: AudioRequest) -> AudioResult:
        start = time.time()
        request_id = str(uuid.uuid4())
        settings = get_settings()

        try:
            import edge_tts
        except ImportError:
            logger.error("edge-tts not installed. Install with: pip install edge-tts")
            return AudioResult(
                request_id=request_id,
                output_path="",
                duration_seconds=0.0,
                text_spoken=request.text,
                voice_used=request.voice_preset,
                generation_time_seconds=round(time.time() - start, 2),
                error="edge-tts package not installed",
            )

        voice = _resolve_voice(request.voice_preset)
        default_audio = Path(settings.storage.output_dir) / "audio"
        override = request.metadata.get("tts_output_dir") or request.metadata.get("output_dir")
        output_dir = Path(str(override)) if override else default_audio
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{request_id}.mp3"

        rate_str = ""
        if request.speed != 1.0:
            pct = int((request.speed - 1.0) * 100)
            rate_str = f"{pct:+d}%"

        pitch_str = ""
        if request.pitch != 1.0:
            hz_offset = int((request.pitch - 1.0) * 50)
            pitch_str = f"{hz_offset:+d}Hz"

        try:
            communicate = edge_tts.Communicate(
                text=request.text,
                voice=voice,
                rate=rate_str or "+0%",
                pitch=pitch_str or "+0Hz",
            )
            await communicate.save(str(output_path))

            duration = _probe_duration(str(output_path))
            if duration == 0.0:
                duration = len(request.text.split()) * 0.4

            gen_time = round(time.time() - start, 2)
            logger.info(
                "TTS generated: voice=%s duration=%.1fs file=%s",
                voice, duration, output_path,
            )
            return AudioResult(
                request_id=request_id,
                output_path=str(output_path),
                duration_seconds=duration,
                text_spoken=request.text,
                voice_used=voice,
                generation_time_seconds=gen_time,
            )
        except Exception as exc:
            logger.error("TTS generation failed: %s", exc)
            return AudioResult(
                request_id=request_id,
                output_path="",
                duration_seconds=0.0,
                text_spoken=request.text,
                voice_used=voice,
                generation_time_seconds=round(time.time() - start, 2),
                error=str(exc),
            )

    async def list_voices(self, language: str | None = None) -> list[dict]:
        try:
            import edge_tts
            voices = await edge_tts.list_voices()
            if language:
                voices = [v for v in voices if v.get("Locale", "").startswith(language)]
            return voices
        except ImportError:
            logger.warning("edge-tts package not installed — cannot list voices")
            return []
        except Exception as exc:
            logger.error("Failed to list voices: %s", exc)
            return []
