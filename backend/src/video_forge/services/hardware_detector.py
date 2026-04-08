from __future__ import annotations

import asyncio
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

import psutil

from video_forge.config import LTX_SAFE_PROFILES, LtxSafeProfile

logger = logging.getLogger(__name__)

VRAM_SAFETY_MARGIN = 0.85

UNET_WEIGHT_GB = {
    "gguf_q3": 6.0,
    "gguf_q4": 7.0,
    "gguf_q6": 9.0,
    "fp8": 22.0,
    "bf16": 44.0,
}
TEXT_ENCODER_FP4_GB = 6.0
VAE_GB = 0.3
ACTIVATION_PER_MEGAPIXEL_FRAME_GB = 0.002


@dataclass
class HardwareInfo:
    gpu_name: str = "Unknown"
    vram_total_gb: float = 0.0
    vram_free_gb: float = 0.0
    system_ram_gb: float = 0.0
    cuda_version: str = ""
    driver_version: str = ""


@dataclass
class PreflightResult:
    safe: bool
    estimated_peak_vram_gb: float
    available_vram_gb: float
    message: str
    suggested_profile: str | None = None


async def detect_gpu() -> HardwareInfo:
    info = HardwareInfo(system_ram_gb=round(psutil.virtual_memory().total / (1024 ** 3), 2))

    smi_path = shutil.which("nvidia-smi")
    if smi_path:
        queried = await _detect_with_nvidia_smi(smi_path)
        if queried.gpu_name != "Unknown":
            queried.system_ram_gb = info.system_ram_gb
            return queried

    fallback = await _detect_with_torch()
    if fallback.gpu_name != "Unknown":
        fallback.system_ram_gb = info.system_ram_gb
        return fallback

    return info


async def _detect_with_nvidia_smi(smi_path: str) -> HardwareInfo:
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            [
                smi_path,
                "--query-gpu=name,memory.total,memory.free,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return HardwareInfo()

        first_line = result.stdout.strip().splitlines()[0]
        parts = [part.strip() for part in first_line.split(",")]
        if len(parts) < 4:
            return HardwareInfo()

        summary = await asyncio.to_thread(
            subprocess.run,
            [smi_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
        cuda_version = ""
        if summary.returncode == 0:
            match = re.search(r"CUDA Version:\s*([0-9.]+)", summary.stdout)
            if match:
                cuda_version = match.group(1)

        return HardwareInfo(
            gpu_name=parts[0],
            vram_total_gb=round(float(parts[1]) / 1024, 2),
            vram_free_gb=round(float(parts[2]) / 1024, 2),
            driver_version=parts[3],
            cuda_version=cuda_version,
        )
    except Exception as exc:
        logger.debug("nvidia-smi hardware detection failed: %s", exc)
        return HardwareInfo()


async def _detect_with_torch() -> HardwareInfo:
    try:
        import torch
    except Exception:
        return HardwareInfo()

    try:
        if not torch.cuda.is_available():
            return HardwareInfo()

        device = torch.cuda.current_device()
        props = torch.cuda.get_device_properties(device)
        total_gb = round(props.total_memory / (1024 ** 3), 2)
        free_bytes, _ = torch.cuda.mem_get_info(device)
        return HardwareInfo(
            gpu_name=torch.cuda.get_device_name(device),
            vram_total_gb=total_gb,
            vram_free_gb=round(free_bytes / (1024 ** 3), 2),
            cuda_version=getattr(torch.version, "cuda", "") or "",
        )
    except Exception as exc:
        logger.debug("torch CUDA hardware detection failed: %s", exc)
        return HardwareInfo()


def effective_available_vram_gb(hw: HardwareInfo) -> float:
    if hw.vram_free_gb > 0:
        return hw.vram_free_gb
    if hw.vram_total_gb > 0:
        return hw.vram_total_gb
    return 0.0


def recommend_profile(vram_gb: float, ram_gb: float = 0.0) -> str:
    usable = vram_gb * VRAM_SAFETY_MARGIN
    preference_order = [
        "safe_test",
        "gguf_balanced",
        "distilled_fp8",
        "quality",
        "experimental_audio",
    ]
    best = "safe_test"
    for profile_name in preference_order:
        profile = LTX_SAFE_PROFILES.get(profile_name)
        if profile and profile.expected_vram_gb <= usable:
            best = profile_name
    return best


def estimate_vram_usage(
    profile: LtxSafeProfile,
    width: int,
    height: int,
    num_frames: int,
) -> float:
    unet_gb = UNET_WEIGHT_GB.get(profile.quantization, 22.0)
    peak_model_gb = max(unet_gb, TEXT_ENCODER_FP4_GB)
    megapixels = (width * height) / 1_000_000
    activation_gb = megapixels * num_frames * ACTIVATION_PER_MEGAPIXEL_FRAME_GB
    return round(peak_model_gb + VAE_GB + activation_gb, 2)


def preflight_check(
    profile: LtxSafeProfile,
    width: int,
    height: int,
    num_frames: int,
    available_vram_gb: float,
) -> PreflightResult:
    estimated = estimate_vram_usage(profile, width, height, num_frames)
    safe_limit = available_vram_gb * VRAM_SAFETY_MARGIN

    if estimated <= safe_limit:
        return PreflightResult(
            safe=True,
            estimated_peak_vram_gb=estimated,
            available_vram_gb=available_vram_gb,
            message=f"Estimated {estimated:.1f} GB VRAM within safe limit of {safe_limit:.1f} GB.",
        )

    safer = _find_safer_profile(available_vram_gb)
    return PreflightResult(
        safe=False,
        estimated_peak_vram_gb=estimated,
        available_vram_gb=available_vram_gb,
        message=(
            f"UNSAFE: Estimated {estimated:.1f} GB peak VRAM exceeds safe limit of "
            f"{safe_limit:.1f} GB (total {available_vram_gb:.1f} GB). "
            "This configuration may crash or stall the render. Switch to a safer profile."
        ),
        suggested_profile=safer,
    )


def _find_safer_profile(available_vram_gb: float) -> str | None:
    usable = available_vram_gb * VRAM_SAFETY_MARGIN
    order = ["safe_test", "gguf_balanced", "distilled_fp8"]
    for name in reversed(order):
        profile = LTX_SAFE_PROFILES.get(name)
        if profile and profile.expected_vram_gb <= usable:
            return name
    return "safe_test"


def get_all_profiles_with_safety(vram_gb: float) -> list[dict[str, Any]]:
    recommended = recommend_profile(vram_gb)
    usable = vram_gb * VRAM_SAFETY_MARGIN
    result: list[dict[str, Any]] = []

    for name, profile in LTX_SAFE_PROFILES.items():
        result.append({
            "name": profile.name,
            "label": profile.label,
            "description": profile.description,
            "quantization": profile.quantization,
            "is_distilled": profile.is_distilled,
            "max_resolution": f"{profile.max_width}x{profile.max_height}",
            "max_frames": profile.max_frames,
            "default_steps": profile.default_steps,
            "audio_enabled": profile.audio_enabled,
            "expected_vram_gb": profile.expected_vram_gb,
            "safe_for_hardware": profile.expected_vram_gb <= usable,
            "is_recommended": name == recommended,
            "unet_file": profile.unet_file,
        })

    return result
