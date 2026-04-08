from __future__ import annotations

import asyncio
import logging
import subprocess
from pathlib import Path
from typing import Any

from video_forge.core.enums import QCCheckType

logger = logging.getLogger(__name__)


import re

_DURATION_RE = re.compile(r"Duration:\s*(\d{2}):(\d{2}):(\d{2})\.(\d+)")
_NB_FRAMES_RE = re.compile(r"nb_frames\s*[:=]\s*(\d+)")


def _run_ffcmd(cmd: list[str], timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return -1, "", "ffmpeg/ffprobe not found"
    except subprocess.TimeoutExpired:
        return -2, "", "timed out"
    except Exception as e:
        return -3, "", str(e) or type(e).__name__


def _parse_duration_from_ffmpeg(stderr: str) -> float:
    m = _DURATION_RE.search(stderr)
    if not m:
        return -1.0
    h, mn, s, frac = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
    return h * 3600 + mn * 60 + s + float(f"0.{frac}")


class QCIssue:
    def __init__(self, check_type: QCCheckType, path: str, message: str, severity: str = "warning"):
        self.check_type = check_type
        self.path = path
        self.message = message
        self.severity = severity

    def to_dict(self) -> dict[str, str]:
        return {
            "check_type": self.check_type.value,
            "path": self.path,
            "message": self.message,
            "severity": self.severity,
        }


class QualityChecker:
    async def check_image(self, path: str) -> list[QCIssue]:
        issues: list[QCIssue] = []
        file_path = Path(path)

        if not file_path.exists():
            issues.append(QCIssue(QCCheckType.MISSING_FILE, path, "Image file not found", "error"))
            return issues

        if file_path.stat().st_size < 1024:
            issues.append(QCIssue(QCCheckType.CORRUPT_FILE, path, "Image file suspiciously small (<1KB)", "error"))
            return issues

        try:
            from PIL import Image
            img = Image.open(path)
            w, h = img.size

            if w < 64 or h < 64:
                issues.append(QCIssue(QCCheckType.BAD_DIMENSIONS, path, f"Image too small: {w}x{h}"))

            if self._is_blank(img):
                issues.append(QCIssue(QCCheckType.BLANK_IMAGE, path, "Image appears blank or near-blank", "error"))

        except Exception as e:
            issues.append(QCIssue(QCCheckType.CORRUPT_FILE, path, f"Cannot open image: {e}", "error"))

        return issues

    async def check_video(self, path: str, expected_duration: float | None = None) -> list[QCIssue]:
        issues: list[QCIssue] = []
        file_path = Path(path)

        if not file_path.exists():
            issues.append(QCIssue(QCCheckType.MISSING_FILE, path, "Video file not found", "error"))
            return issues

        if file_path.stat().st_size < 4096:
            issues.append(QCIssue(QCCheckType.CORRUPT_FILE, path, "Video file suspiciously small", "error"))
            return issues

        duration = await self._probe_duration(path)
        if duration <= 0:
            issues.append(QCIssue(QCCheckType.BROKEN_VIDEO, path, "Cannot determine video duration"))

        if expected_duration and duration > 0:
            ratio = duration / expected_duration
            if ratio < 0.5 or ratio > 2.0:
                issues.append(QCIssue(
                    QCCheckType.BAD_DURATION, path,
                    f"Duration {duration:.1f}s vs expected {expected_duration:.1f}s",
                ))

        frame_count = await self._probe_frame_count(path)
        if frame_count is not None and frame_count < 2:
            issues.append(QCIssue(QCCheckType.FRAME_COUNT_ANOMALY, path, f"Only {frame_count} frame(s)"))

        return issues

    async def check_audio(self, path: str) -> list[QCIssue]:
        issues: list[QCIssue] = []
        file_path = Path(path)

        if not file_path.exists():
            issues.append(QCIssue(QCCheckType.MISSING_FILE, path, "Audio file not found", "error"))
            return issues

        duration = await self._probe_duration(path)
        if duration < 0.1:
            issues.append(QCIssue(QCCheckType.UNEXPECTED_SILENCE, path, "Audio appears silent or empty"))

        return issues

    async def check_last_frame(self, frame_path: str) -> list[QCIssue]:
        issues: list[QCIssue] = []
        if not Path(frame_path).exists():
            issues.append(QCIssue(
                QCCheckType.LAST_FRAME_EXTRACTION_FAILED, frame_path,
                "Last frame extraction failed",
            ))
        return issues

    async def run_full_qc(
        self,
        image_paths: list[str] | None = None,
        video_paths: list[str] | None = None,
        audio_paths: list[str] | None = None,
    ) -> list[QCIssue]:
        all_issues: list[QCIssue] = []

        for path in image_paths or []:
            all_issues.extend(await self.check_image(path))
        for path in video_paths or []:
            all_issues.extend(await self.check_video(path))
        for path in audio_paths or []:
            all_issues.extend(await self.check_audio(path))

        return all_issues

    def _is_blank(self, img) -> bool:
        try:
            extrema = img.convert("L").getextrema()
            return (extrema[1] - extrema[0]) < 10
        except Exception as exc:
            logger.warning("Blank image check failed: %s", exc)
            return False

    async def _probe_duration(self, path: str) -> float:
        try:
            _, _, stderr = await asyncio.to_thread(
                _run_ffcmd,
                ["ffmpeg", "-i", path, "-f", "null", "-"],
            )
            duration = _parse_duration_from_ffmpeg(stderr)
            if duration < 0:
                logger.warning("Could not parse duration for %s", path)
            return duration
        except Exception as exc:
            logger.warning("Duration probe failed for %s: %s", path, exc)
            return -1

    async def _probe_frame_count(self, path: str) -> int | None:
        try:
            _, _, stderr = await asyncio.to_thread(
                _run_ffcmd,
                ["ffmpeg", "-i", path, "-map", "0:v:0", "-c", "copy", "-f", "null", "-"],
            )
            for line in stderr.splitlines():
                if "frame=" in line:
                    parts = line.split("frame=")
                    if len(parts) > 1:
                        frame_str = parts[1].strip().split()[0]
                        try:
                            return int(frame_str)
                        except ValueError:
                            pass
            return None
        except Exception as exc:
            logger.warning("Frame count probe failed for %s: %s", path, exc)
            return None
