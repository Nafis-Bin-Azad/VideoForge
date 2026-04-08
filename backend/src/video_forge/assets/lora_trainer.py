from __future__ import annotations

import asyncio
import json
import logging
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from video_forge.config import get_settings
from video_forge.core.schemas.asset import LoRATrainingRequest, LoRATrainingStatus

logger = logging.getLogger(__name__)


class LoRATrainer:
    """LoRA training pipeline manager.
    Launches kohya-ss sd-scripts as a subprocess and monitors progress."""

    def __init__(self, lora_manager: Any = None):
        self._queue: list[LoRATrainingStatus] = []
        self._processes: dict[str, asyncio.subprocess.Process] = {}
        self._lora_manager = lora_manager

    async def validate_dataset(self, dataset_path: str) -> dict[str, Any]:
        path = Path(dataset_path)
        if not path.exists():
            return {"valid": False, "error": f"Dataset path not found: {dataset_path}"}

        images = list(path.glob("*.png")) + list(path.glob("*.jpg")) + list(path.glob("*.webp"))
        captions = list(path.glob("*.txt"))

        issues: list[str] = []
        if len(images) < 5:
            issues.append(f"Too few images ({len(images)}). Recommend at least 10-20.")
        if len(captions) < len(images):
            issues.append(f"Missing captions: {len(images)} images but {len(captions)} caption files.")

        resolutions: set[tuple[int, int]] = set()
        for img_path in images[:20]:
            try:
                from PIL import Image
                with Image.open(img_path) as img:
                    resolutions.add(img.size)
            except Exception:
                issues.append(f"Cannot read image: {img_path.name}")

        if len(resolutions) > 3:
            issues.append(f"Inconsistent image sizes ({len(resolutions)} different resolutions). Consider standardizing.")

        return {
            "valid": len(issues) == 0,
            "image_count": len(images),
            "caption_count": len(captions),
            "resolutions": [f"{w}x{h}" for w, h in resolutions],
            "issues": issues,
            "path": str(path),
        }

    def _build_training_config(self, request: LoRATrainingRequest, output_dir: Path) -> dict[str, Any]:
        return {
            "pretrained_model_name_or_path": request.base_model,
            "train_data_dir": request.dataset_path,
            "output_dir": str(output_dir),
            "output_name": request.name,
            "resolution": str(request.resolution),
            "train_batch_size": request.batch_size,
            "max_train_steps": request.training_steps,
            "learning_rate": request.learning_rate,
            "network_module": "networks.lora",
            "network_dim": request.network_rank,
            "network_alpha": request.network_alpha,
            "caption_extension": request.caption_extension,
            "mixed_precision": "fp16",
            "save_precision": "fp16",
            "save_every_n_steps": max(request.training_steps // 5, 100),
            "seed": 42,
            "optimizer_type": "AdamW8bit",
            "lr_scheduler": "cosine",
            "cache_latents": True,
            "enable_bucket": True,
        }

    def _find_trainer_script(self) -> str | None:
        settings = get_settings()
        explicit_path = getattr(settings, "trainer_script_path", "")
        if explicit_path and Path(explicit_path).exists():
            return explicit_path

        sd_scripts = shutil.which("accelerate")
        if sd_scripts:
            return sd_scripts

        candidate_paths = [
            Path.home() / "sd-scripts" / "train_network.py",
            Path("sd-scripts") / "train_network.py",
            Path("/opt/sd-scripts/train_network.py"),
        ]
        for p in candidate_paths:
            if p.exists():
                return str(p)

        return None

    async def submit_training(self, request: LoRATrainingRequest) -> LoRATrainingStatus:
        validation = await self.validate_dataset(request.dataset_path)
        if not validation.get("valid"):
            return LoRATrainingStatus(
                job_id=str(uuid.uuid4()),
                name=request.name,
                status="failed",
                error=f"Dataset validation failed: {validation.get('issues', [])}",
            )

        job_id = str(uuid.uuid4())
        settings = get_settings()
        output_dir = Path(settings.storage.lora_dir) / "training" / job_id
        output_dir.mkdir(parents=True, exist_ok=True)

        status = LoRATrainingStatus(
            job_id=job_id,
            name=request.name,
            status="queued",
            total_steps=request.training_steps,
        )
        self._queue.append(status)
        logger.info("Queued LoRA training job: %s (%s)", request.name, job_id)

        asyncio.create_task(self._run_training(job_id, request, output_dir))
        return status

    async def _run_training(
        self, job_id: str, request: LoRATrainingRequest, output_dir: Path
    ) -> None:
        status = await self.get_status(job_id)
        if status is None:
            return

        trainer_script = self._find_trainer_script()

        config = self._build_training_config(request, output_dir)
        config_path = output_dir / "training_config.json"
        config_path.write_text(json.dumps(config, indent=2))

        status.status = "running"
        status.started_at = datetime.utcnow()

        if trainer_script is None:
            logger.warning(
                "No training script found. Install kohya-ss/sd-scripts and ensure "
                "'accelerate' is in PATH, or set trainer_script_path in config."
            )
            status.status = "failed"
            status.error = "Training script not found. Install kohya-ss/sd-scripts."
            return

        cmd = self._build_command(trainer_script, config, output_dir)
        logger.info("Starting LoRA training: %s", " ".join(cmd))

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(output_dir),
            )
            self._processes[job_id] = process

            await self._monitor_process(job_id, process, status, request, output_dir)
        except Exception as exc:
            logger.error("Training process failed: %s", exc)
            status.status = "failed"
            status.error = str(exc)

    def _build_command(
        self, trainer_script: str, config: dict[str, Any], output_dir: Path
    ) -> list[str]:
        if trainer_script.endswith("accelerate"):
            train_script = str(Path(trainer_script).parent.parent / "sd-scripts" / "train_network.py")
            if not Path(train_script).exists():
                train_script = "train_network.py"

            cmd = [
                trainer_script, "launch", "--num_cpu_threads_per_process=1",
                train_script,
            ]
        else:
            cmd = ["python", trainer_script]

        for key, value in config.items():
            if isinstance(value, bool):
                if value:
                    cmd.append(f"--{key}")
            else:
                cmd.extend([f"--{key}", str(value)])

        return cmd

    async def _monitor_process(
        self,
        job_id: str,
        process: asyncio.subprocess.Process,
        status: LoRATrainingStatus,
        request: LoRATrainingRequest,
        output_dir: Path,
    ) -> None:
        assert process.stdout is not None
        assert process.stderr is not None

        async for line in process.stdout:
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue

            if "steps:" in text.lower() or "step " in text.lower():
                try:
                    for token in text.split():
                        if "/" in token:
                            parts = token.split("/")
                            current = int(parts[0])
                            total = int(parts[1])
                            status.current_step = current
                            status.total_steps = total
                            status.progress = current / max(total, 1)
                            break
                except (ValueError, IndexError):
                    pass

            if "loss:" in text.lower() or "loss=" in text.lower():
                try:
                    for token in text.split():
                        if token.startswith("loss:") or token.startswith("loss="):
                            loss_val = token.split(":" if ":" in token else "=")[1]
                            status.loss = float(loss_val.rstrip(","))
                            break
                except (ValueError, IndexError):
                    pass

        stderr_data = await process.stderr.read()
        exit_code = await process.wait()
        self._processes.pop(job_id, None)

        if exit_code == 0:
            output_file = output_dir / f"{request.name}.safetensors"
            if not output_file.exists():
                safetensors = list(output_dir.glob("*.safetensors"))
                output_file = safetensors[0] if safetensors else output_file

            status.status = "completed"
            status.progress = 1.0
            status.current_step = status.total_steps
            status.output_path = str(output_file)
            status.completed_at = datetime.utcnow()
            logger.info("LoRA training completed: %s -> %s", request.name, output_file)

            if self._lora_manager and output_file.exists():
                try:
                    await self._lora_manager.register(
                        name=request.name,
                        path=str(output_file),
                        model_family=request.base_model,
                        tags=request.tags,
                        trained_locally=True,
                        training_job_id=job_id,
                    )
                except Exception as exc:
                    logger.warning("Failed to auto-register trained LoRA: %s", exc)
        else:
            error_text = stderr_data.decode("utf-8", errors="replace")[-2000:]
            status.status = "failed"
            status.error = f"Training exited with code {exit_code}: {error_text}"
            logger.error("LoRA training failed for %s: exit_code=%d", request.name, exit_code)

    async def get_status(self, job_id: str) -> LoRATrainingStatus | None:
        for status in self._queue:
            if status.job_id == job_id:
                return status
        return None

    async def list_jobs(self) -> list[LoRATrainingStatus]:
        return list(self._queue)

    async def cancel(self, job_id: str) -> bool:
        for status in self._queue:
            if status.job_id == job_id and status.status in ("queued", "running"):
                process = self._processes.get(job_id)
                if process:
                    try:
                        process.terminate()
                    except ProcessLookupError:
                        pass
                    self._processes.pop(job_id, None)
                status.status = "cancelled"
                return True
        return False


_trainer: LoRATrainer | None = None


def get_lora_trainer() -> LoRATrainer:
    global _trainer
    if _trainer is None:
        _trainer = LoRATrainer()
    return _trainer
