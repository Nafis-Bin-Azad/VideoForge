from __future__ import annotations

import asyncio
import logging
import subprocess
import tempfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)


class ReviewMode(str, Enum):
    FAST = "fast"
    BALANCED = "balanced"
    STRICT = "strict"


@dataclass
class VideoAnalysisResult:
    passed: bool
    score: float
    rejection_reasons: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)


_MOTION_THRESHOLD_LOW = 2.0
_MOTION_THRESHOLD_HIGH = 80.0
_GREY_COLLAPSE_ENTROPY_MIN = 3.0
_COHERENCE_MIN = 0.15
_COHERENCE_MAX = 0.998
_EDGE_DROP_RATIO = 0.4
_DURATION_TOLERANCE = 0.5


def _run_ffcmd(cmd: list[str], timeout: int = 30) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return -1, "", "FFmpeg not found"
    except subprocess.TimeoutExpired:
        return -2, "", "FFmpeg timed out"
    except Exception as e:
        return -3, "", str(e) or type(e).__name__


def _frame_timestamps(duration: float, mode: ReviewMode) -> list[float]:
    if duration <= 0:
        return [0.0]

    if mode == ReviewMode.FAST:
        return [0.0, duration / 2, max(duration - 0.04, 0.0)]

    if mode == ReviewMode.BALANCED:
        count = max(3, int(duration) + 1)
        interval = duration / count
        return [round(i * interval, 3) for i in range(count + 1) if i * interval < duration]

    count = max(5, int(duration * 2) + 1)
    interval = duration / count
    return [round(i * interval, 3) for i in range(count + 1) if i * interval < duration]


class VideoAnalyzer:
    def __init__(self, review_mode: ReviewMode = ReviewMode.BALANCED):
        self.review_mode = review_mode

    async def analyze(
        self,
        video_path: str,
        expected_duration: float | None = None,
    ) -> VideoAnalysisResult:
        path = Path(video_path)
        if not path.exists():
            return VideoAnalysisResult(
                passed=False, score=0.0,
                rejection_reasons=["Video file does not exist"],
                checks={"file_exists": False},
            )

        if path.stat().st_size < 4096:
            return VideoAnalysisResult(
                passed=False, score=0.0,
                rejection_reasons=["Video file too small (< 4 KB), likely corrupt"],
                checks={"file_exists": True, "file_size": False},
            )

        duration = await self._probe_duration(video_path)
        if duration <= 0:
            return VideoAnalysisResult(
                passed=False, score=0.0,
                rejection_reasons=["Cannot determine video duration"],
                checks={"file_exists": True, "duration_valid": False},
            )

        timestamps = _frame_timestamps(duration, self.review_mode)
        frames = await self._extract_frames(video_path, timestamps)
        if len(frames) < 2:
            return VideoAnalysisResult(
                passed=False, score=1.0,
                rejection_reasons=["Could not extract enough frames for analysis"],
                suggestions=["Check if the video file is valid"],
                checks={"file_exists": True, "frames_extracted": False},
            )

        checks: dict[str, bool] = {"file_exists": True, "frames_extracted": True}
        reasons: list[str] = []
        suggestions: list[str] = []
        details: dict[str, Any] = {
            "duration": round(duration, 2),
            "frames_analyzed": len(frames),
            "review_mode": self.review_mode.value,
        }

        grey_ok, grey_detail = self._check_grey_collapse(frames)
        checks["no_grey_collapse"] = grey_ok
        details["grey_collapse"] = grey_detail
        if not grey_ok:
            reasons.append(f"Grey/color collapse detected: {grey_detail}")
            suggestions.append("Increase inference steps or guidance scale")

        motion_ok, motion_detail = self._check_motion(frames)
        checks["has_motion"] = motion_ok
        details["motion"] = motion_detail
        if not motion_ok:
            reasons.append(f"Insufficient motion: {motion_detail}")
            suggestions.append("Strengthen motion keywords in prompt or increase frame count")

        coherence_ok, coherence_detail = self._check_coherence(frames)
        checks["visual_coherence"] = coherence_ok
        details["coherence"] = coherence_detail
        if not coherence_ok:
            reasons.append(f"Visual coherence issue: {coherence_detail}")
            suggestions.append("Reduce step count or strengthen image conditioning")

        degen_ok, degen_detail = self._check_degeneration(frames)
        checks["no_degeneration"] = degen_ok
        details["degeneration"] = degen_detail
        if not degen_ok:
            reasons.append(f"Visual degeneration: {degen_detail}")
            suggestions.append("Increase guidance, reduce frame count, or use stronger conditioning image")

        if expected_duration is not None and expected_duration > 0:
            dur_ok, dur_detail = self._check_duration(duration, expected_duration)
            checks["duration_match"] = dur_ok
            details["duration_check"] = dur_detail
            if not dur_ok:
                reasons.append(f"Duration mismatch: {dur_detail}")
                suggestions.append("Adjust frame count to match target duration")

        blur_ok, blur_detail = self._check_blurriness(frames)
        checks["not_blurry"] = blur_ok
        details["blurriness"] = blur_detail
        if not blur_ok:
            reasons.append(f"Video is blurry: {blur_detail}")
            suggestions.append("Increase inference steps or add anti-blur negative prompt terms")

        pass_count = sum(1 for v in checks.values() if v)
        total = len(checks)
        score = round((pass_count / total) * 10, 1) if total > 0 else 0.0
        passed = len(reasons) == 0

        return VideoAnalysisResult(
            passed=passed,
            score=score,
            rejection_reasons=reasons,
            suggestions=suggestions,
            details=details,
            checks=checks,
        )

    def _check_grey_collapse(self, frames: list[np.ndarray]) -> tuple[bool, dict[str, Any]]:
        entropies: list[float] = []
        mean_colors: list[list[float]] = []

        for arr in frames:
            grey = np.mean(arr, axis=2).astype(np.uint8) if arr.ndim == 3 else arr
            hist, _ = np.histogram(grey.ravel(), bins=256, range=(0, 256))
            hist_norm = hist / hist.sum()
            nonzero = hist_norm[hist_norm > 0]
            entropy = float(-np.sum(nonzero * np.log2(nonzero)))
            entropies.append(entropy)
            mean_colors.append([float(np.mean(arr[:, :, c])) for c in range(min(arr.shape[2], 3))] if arr.ndim == 3 else [float(np.mean(arr))])

        min_entropy = min(entropies)
        last_quarter = entropies[len(entropies) * 3 // 4:]
        avg_late_entropy = sum(last_quarter) / len(last_quarter) if last_quarter else min_entropy

        if len(mean_colors) >= 2:
            first_mean = np.array(mean_colors[0])
            last_mean = np.array(mean_colors[-1])
            color_drift = float(np.linalg.norm(first_mean - last_mean))
        else:
            color_drift = 0.0

        detail = {
            "min_entropy": round(min_entropy, 2),
            "avg_late_entropy": round(avg_late_entropy, 2),
            "color_drift": round(color_drift, 2),
            "threshold": _GREY_COLLAPSE_ENTROPY_MIN,
        }

        if avg_late_entropy < _GREY_COLLAPSE_ENTROPY_MIN:
            return False, detail
        if min_entropy < _GREY_COLLAPSE_ENTROPY_MIN * 0.6:
            return False, detail
        if color_drift > 60 and avg_late_entropy < _GREY_COLLAPSE_ENTROPY_MIN * 1.5:
            return False, detail

        return True, detail

    def _check_motion(self, frames: list[np.ndarray]) -> tuple[bool, dict[str, Any]]:
        diffs: list[float] = []
        for i in range(1, len(frames)):
            diff = np.abs(frames[i].astype(float) - frames[i - 1].astype(float))
            mean_diff = float(np.mean(diff))
            diffs.append(mean_diff)

        if not diffs:
            return False, {"mean_diff": 0, "reason": "not enough frames"}

        avg_diff = sum(diffs) / len(diffs)
        max_diff = max(diffs)

        detail = {
            "avg_pixel_diff": round(avg_diff, 2),
            "max_pixel_diff": round(max_diff, 2),
            "threshold_low": _MOTION_THRESHOLD_LOW,
            "threshold_high": _MOTION_THRESHOLD_HIGH,
        }

        if avg_diff < _MOTION_THRESHOLD_LOW:
            detail["reason"] = "near-static or slideshow"
            return False, detail
        if avg_diff > _MOTION_THRESHOLD_HIGH:
            detail["reason"] = "excessive frame-to-frame change (possible random noise)"
            return False, detail

        return True, detail

    def _check_coherence(self, frames: list[np.ndarray]) -> tuple[bool, dict[str, Any]]:
        sims: list[float] = []
        for i in range(1, len(frames)):
            sim = self._structural_similarity(frames[i - 1], frames[i])
            sims.append(sim)

        if not sims:
            return True, {"reason": "not enough frames"}

        avg_sim = sum(sims) / len(sims)
        min_sim = min(sims)
        sorted_sims = sorted(sims)
        p10_idx = max(0, len(sorted_sims) // 10)
        p10_sim = sorted_sims[p10_idx]

        detail = {
            "avg_similarity": round(avg_sim, 4),
            "min_similarity": round(min_sim, 4),
            "p10_similarity": round(p10_sim, 4),
            "threshold_min": _COHERENCE_MIN,
            "threshold_max": _COHERENCE_MAX,
        }

        if avg_sim > _COHERENCE_MAX:
            detail["reason"] = "frames nearly identical (frozen / no animation)"
            return False, detail
        if avg_sim < _COHERENCE_MIN:
            detail["reason"] = "average coherence too low — widespread visual degradation"
            return False, detail

        return True, detail

    def _check_degeneration(self, frames: list[np.ndarray]) -> tuple[bool, dict[str, Any]]:
        edge_counts: list[int] = []
        for arr in frames:
            grey = np.mean(arr, axis=2).astype(np.uint8) if arr.ndim == 3 else arr
            edge_count = self._count_edges(grey)
            edge_counts.append(edge_count)

        if len(edge_counts) < 2:
            return True, {"reason": "not enough frames"}

        first_edges = max(edge_counts[0], 1)
        last_quarter_idx = len(edge_counts) * 3 // 4
        late_edges = edge_counts[last_quarter_idx:]
        avg_late_edges = sum(late_edges) / len(late_edges) if late_edges else first_edges

        ratio = avg_late_edges / first_edges

        detail = {
            "first_frame_edges": first_edges,
            "avg_late_edges": round(avg_late_edges, 0),
            "edge_retention_ratio": round(ratio, 3),
            "threshold": _EDGE_DROP_RATIO,
        }

        if ratio < _EDGE_DROP_RATIO:
            detail["reason"] = "significant loss of visual detail over time"
            return False, detail

        return True, detail

    def _check_duration(self, actual: float, expected: float) -> tuple[bool, dict[str, Any]]:
        detail = {
            "actual": round(actual, 2),
            "expected": round(expected, 2),
            "difference": round(abs(actual - expected), 2),
            "tolerance": _DURATION_TOLERANCE,
        }
        # Only reject if the video is shorter than 40% of planned duration.
        # VRAM-constrained hardware (e.g. 16 GB) will always cap frame count below
        # the planner's ideal target — that is expected and should not count as a
        # failure.  We only catch truly broken generation (< 1 second, or file
        # truncated) by requiring actual >= max(1.0, expected * 0.4).
        if expected > 0 and actual < max(1.0, expected * 0.4):
            detail["reason"] = "generated video far too short relative to planned duration"
            return False, detail
        return True, detail

    @staticmethod
    def _check_blurriness(frames: list[np.ndarray]) -> tuple[bool, dict[str, Any]]:
        """Detect blurry video using Laplacian variance on sampled frames.

        A low Laplacian variance across frames indicates the video lacks
        sharp edges — typical of gaussian blur or soft-focus artifacts.
        Threshold is set low (25.0) to accommodate animation-style LTX video which has
        inherently smooth, flat-colour regions that yield lower Laplacian
        variance than photorealistic video.
        """
        _BLUR_THRESHOLD = 25.0
        variances: list[float] = []

        for arr in frames:
            grey = np.mean(arr, axis=2).astype(np.float64) if arr.ndim == 3 else arr.astype(np.float64)
            laplacian = (
                np.roll(grey, 1, axis=0) + np.roll(grey, -1, axis=0)
                + np.roll(grey, 1, axis=1) + np.roll(grey, -1, axis=1)
                - 4 * grey
            )
            variances.append(float(np.var(laplacian)))

        if not variances:
            return True, {"reason": "no frames to check"}

        avg_var = sum(variances) / len(variances)
        min_var = min(variances)

        detail: dict[str, Any] = {
            "avg_laplacian_variance": round(avg_var, 2),
            "min_laplacian_variance": round(min_var, 2),
            "threshold": _BLUR_THRESHOLD,
        }

        if avg_var < _BLUR_THRESHOLD:
            detail["reason"] = "average sharpness too low — video appears blurry"
            return False, detail

        return True, detail

    @staticmethod
    def _structural_similarity(a: np.ndarray, b: np.ndarray) -> float:
        a_f = a.astype(np.float64)
        b_f = b.astype(np.float64)
        mu_a = np.mean(a_f)
        mu_b = np.mean(b_f)
        sigma_a = np.std(a_f)
        sigma_b = np.std(b_f)
        cov = np.mean((a_f - mu_a) * (b_f - mu_b))
        c1 = (0.01 * 255) ** 2
        c2 = (0.03 * 255) ** 2
        num = (2 * mu_a * mu_b + c1) * (2 * cov + c2)
        den = (mu_a ** 2 + mu_b ** 2 + c1) * (sigma_a ** 2 + sigma_b ** 2 + c2)
        return float(num / den) if den != 0 else 0.0

    @staticmethod
    def _count_edges(grey: np.ndarray) -> int:
        g = grey.astype(np.float64)
        gx = np.diff(g, axis=1)
        gy = np.diff(g, axis=0)
        min_h = min(gx.shape[0], gy.shape[0])
        min_w = min(gx.shape[1], gy.shape[1])
        gx = gx[:min_h, :min_w]
        gy = gy[:min_h, :min_w]
        magnitude = np.sqrt(gx ** 2 + gy ** 2)
        threshold = np.mean(magnitude) + np.std(magnitude)
        return int(np.sum(magnitude > threshold))

    async def _extract_frames(
        self, video_path: str, timestamps: list[float],
    ) -> list[np.ndarray]:
        frames: list[np.ndarray] = []
        with tempfile.TemporaryDirectory() as tmpdir:
            tasks = []
            for i, ts in enumerate(timestamps):
                out_path = Path(tmpdir) / f"frame_{i:04d}.png"
                tasks.append(self._extract_single_frame(video_path, ts, str(out_path)))

            results = await asyncio.gather(*tasks, return_exceptions=True)

            for i, result in enumerate(results):
                if isinstance(result, Exception):
                    logger.debug("Frame extraction at t=%.2f failed: %s", timestamps[i], result)
                    continue
                frame_path = Path(tmpdir) / f"frame_{i:04d}.png"
                if frame_path.exists() and frame_path.stat().st_size > 0:
                    try:
                        img = Image.open(str(frame_path)).convert("RGB")
                        frames.append(np.array(img))
                    except Exception as exc:
                        logger.debug("Failed to open extracted frame: %s", exc)

        return frames

    @staticmethod
    async def _extract_single_frame(video_path: str, timestamp: float, output_path: str) -> None:
        cmd = [
            "ffmpeg", "-y", "-ss", f"{timestamp:.3f}",
            "-i", video_path, "-frames:v", "1", "-q:v", "2", output_path,
        ]
        rc, _, stderr = await asyncio.to_thread(_run_ffcmd, cmd, 15)
        if rc != 0:
            raise RuntimeError(f"FFmpeg frame extract failed (rc={rc}): {stderr[:200]}")

    @staticmethod
    async def _probe_duration(video_path: str) -> float:
        import re
        _, _, stderr = await asyncio.to_thread(
            _run_ffcmd, ["ffmpeg", "-i", video_path, "-f", "null", "-"], 15,
        )
        m = re.search(r"Duration:\s*(\d{2}):(\d{2}):(\d{2})\.(\d+)", stderr)
        if not m:
            return -1.0
        h, mn, s, frac = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
        return h * 3600 + mn * 60 + s + float(f"0.{frac}")
