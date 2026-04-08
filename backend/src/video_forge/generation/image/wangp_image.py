from __future__ import annotations

import logging
import random
import time
import uuid
from pathlib import Path

from video_forge.config import get_settings
from video_forge.core.schemas.generation import ImageRequest, ImageResult
from video_forge.generation.image.base import ImageGenerator
from video_forge.services.wangp_service import ProgressCallback, get_wangp_service

logger = logging.getLogger(__name__)

_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def _wangp_image_resolution(width: int, height: int) -> tuple[int, int]:
    aligned_width = max(256, (int(width) // 32) * 32)
    aligned_height = max(256, (int(height) // 32) * 32)
    return aligned_width, aligned_height


def _existing_paths(paths: list[str]) -> list[str]:
    seen: set[str] = set()
    existing: list[str] = []
    for raw_path in paths:
        path = str(raw_path or "").strip()
        if not path or path in seen or not Path(path).exists():
            continue
        seen.add(path)
        existing.append(path)
    return existing


class WanGPImageGenerator(ImageGenerator):
    @property
    def backend_name(self) -> str:
        return "wangp_zimage"

    async def generate(self, request: ImageRequest, *, progress_callback: ProgressCallback | None = None) -> ImageResult:
        start = time.time()
        settings = get_settings()
        request_id = str(uuid.uuid4())

        service = get_wangp_service()
        model_type = str(request.metadata.get("model_type") or settings.wangp.image_model_type)

        try:
            model_status = service.ensure_model_ready(model_type, usage_label="image")
            seed = request.seed if request.seed >= 0 else random.randint(0, 2**32 - 1)
            width, height = _wangp_image_resolution(request.width, request.height)
            default_out = Path(settings.storage.output_dir) / "images" / request_id
            override = request.metadata.get("wangp_output_dir") or request.metadata.get("output_dir")
            output_dir = Path(str(override)) if override else default_out
            output_dir.mkdir(parents=True, exist_ok=True)
            references = _existing_paths(request.reference_image_paths + request.style_reference_paths)

            task_settings: dict[str, object] = {
                "model_type": model_type,
                "prompt": request.prompt,
                "negative_prompt": request.negative_prompt,
                "resolution": f"{width}x{height}",
                "image_mode": 1,
                "num_inference_steps": max(4, int(request.steps)),
                "guidance_scale": max(1.0, float(request.cfg_scale or 7.0)),
                "seed": seed,
                "output_filename": f"atf_image_{request_id}_{seed}",
            }

            if references:
                control_weight = round(max(0.15, min(request.reference_strength or 0.65, 1.0)), 2)
                task_settings["image_refs"] = references
                task_settings["image_guide"] = references[0]
                task_settings["video_prompt_type"] = "IV"
                task_settings["control_net_weight"] = control_weight
                task_settings["control_net_weight_alt"] = control_weight

            lora_paths_map: dict[str, str] = dict(request.metadata.get("lora_paths") or {})
            if request.lora_ids and lora_paths_map:
                loras: list[dict[str, object]] = []
                for lora_id in request.lora_ids:
                    lora_path = lora_paths_map.get(lora_id, "")
                    strength = float(request.lora_strengths.get(lora_id, 0.8))
                    if lora_path and Path(lora_path).exists():
                        loras.append({"path": lora_path, "weight": strength})
                if loras:
                    task_settings["loras"] = loras
                    logger.info("Wan2GP image: applying %d LoRA(s) to task", len(loras))

            result = await service.run_task(task_settings, output_dir=output_dir, progress_callback=progress_callback)
            output_paths = sorted(
                str(Path(path).resolve())
                for path in result.generated_files
                if Path(path).suffix.lower() in _IMAGE_EXTENSIONS
            )

            if not result.success or not output_paths:
                message = "; ".join(error.message for error in result.errors) or "Wan2GP did not produce an image."
                return ImageResult(
                    request_id=request_id,
                    error=message,
                    generation_time_seconds=round(time.time() - start, 2),
                )

            return ImageResult(
                request_id=request_id,
                output_paths=output_paths,
                seeds_used=[seed],
                prompt_used=request.prompt,
                width=width,
                height=height,
                generation_time_seconds=round(time.time() - start, 2),
                backend_info={
                    "backend": "wangp",
                    "engine": "Wan2GP",
                    "model_type": model_type,
                    "model_label": model_status["label"],
                    "references_used": references,
                    "disclosure": settings.wangp.disclosure,
                },
            )
        except Exception as exc:
            logger.error("Wan2GP image generation failed: %s", exc, exc_info=True)
            return ImageResult(
                request_id=request_id,
                error=str(exc),
                generation_time_seconds=round(time.time() - start, 2),
            )

    async def health_check(self) -> bool:
        return bool(get_wangp_service().get_status()["available"])
