from __future__ import annotations

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageOps
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.assets.character_manager import CharacterManager
from video_forge.assets.lora_manager import LoRAManager
from video_forge.assets.lora_trainer import get_lora_trainer
from video_forge.config import get_settings
from video_forge.core.enums import ModelRole
from video_forge.core.schemas.asset import (
    CharacterCard,
    CharacterFactoryRequest,
    CharacterFactoryResult,
    CharacterInputImage,
    CharacterRefImage,
    ExpressionPreset,
    LoRAEntry,
    LoRATrainingRequest,
    OutfitVariant,
    PosePreset,
)
from video_forge.core.schemas.generation import ImageRequest
from video_forge.generation.image.wangp_image import WanGPImageGenerator
from video_forge.providers.llm.base import LLMMessage
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)

_DATASET_MIN_IMAGES = 5
_AI_VARIANT_SPECS: list[tuple[str, str]] = [
    ("front", "full body, front view, neutral stance"),
    ("three-quarter", "three quarter view, soft expression, full body"),
    ("profile", "profile view, clear silhouette, relaxed pose"),
    ("alternate-outfit", "full body, alternate outfit, natural stance"),
]
_TRANSFORM_SUFFIXES = [
    "mirror",
    "contrast",
    "close-crop",
    "soft-light",
]


CHARACTER_INFERENCE_SYSTEM_PROMPT = """\
You are a character architect and training-data planner.

Return exactly one JSON object with these fields:
{
  "description": "one paragraph character summary",
  "age_range": "age presentation",
  "gender_presentation": "gender presentation",
  "hairstyle": "specific hairstyle",
  "eye_color": "specific eye color",
  "default_prompt_tokens": ["token 1", "token 2"],
  "default_outfits": [{"name": "default outfit", "description": "outfit description", "tags": ["tag"]}],
  "alternate_outfits": [{"name": "alternate outfit", "description": "outfit description", "tags": ["tag"]}],
  "personality_tags": ["tag 1", "tag 2", "tag 3"],
  "expression_pack": [{"name": "expression", "description": "description", "prompt_tags": ["tag"]}],
  "pose_pack": [{"name": "pose", "description": "description", "prompt_tags": ["tag"]}],
  "default_voice_style": "voice style"
}

Rules:
- If the user leaves details out, infer them confidently.
- If reference images exist, assume they define the final visual identity and infer supporting metadata around them.
- Keep the character safe, original, and reusable across scenes.
- Outfit names, expression names, and pose names should be concise and production-friendly.
- All strings must be plain prose. No markdown.
"""


class CharacterFactory:
    def __init__(
        self,
        character_manager: CharacterManager | None = None,
        lora_manager: LoRAManager | None = None,
    ) -> None:
        self._character_manager = character_manager or CharacterManager()
        self._lora_manager = lora_manager or LoRAManager()
        self._trainer = get_lora_trainer()

    async def create_character(
        self,
        session: AsyncSession,
        request: CharacterFactoryRequest,
    ) -> CharacterFactoryResult:
        settings = get_settings()
        name = request.name.strip()
        if not name:
            raise ValueError("Character name is required")

        slug = self._character_manager.make_mention_handle(name)
        work_root = Path(settings.storage.data_dir) / "character_factory" / slug
        source_dir = work_root / "sources"
        dataset_dir = work_root / "dataset"
        refs_dir = work_root / "refs"
        diagnostics_dir = work_root / "diagnostics"
        for directory in (source_dir, dataset_dir, refs_dir, diagnostics_dir):
            directory.mkdir(parents=True, exist_ok=True)

        degraded_reasons: list[str] = []
        copied_inputs = self._copy_input_images(request.images, source_dir)
        generated_paths: list[str] = []

        inferred = await self._infer_metadata(name, request.description, request.images)
        seed_references = list(copied_inputs)
        if not seed_references:
            generated_seed = await self._generate_seed_reference(
                name=name,
                description=inferred["description"],
                output_dir=source_dir,
            )
            if generated_seed is None:
                generated_seed = self._write_placeholder_seed(source_dir / f"{slug}_seed.png")
                degraded_reasons.append("seed_character_image_placeholder")
            seed_references.append(CharacterInputImage(path=str(generated_seed), role="main", label="generated seed"))
            generated_paths.append(str(generated_seed))

        reference_images = self._build_reference_images(seed_references, refs_dir)
        dataset_images = await self._build_training_dataset(
            name=name,
            description=inferred["description"],
            references=reference_images,
            dataset_dir=dataset_dir,
            generated_paths=generated_paths,
            degraded_reasons=degraded_reasons,
        )
        captions_created = self._caption_dataset(dataset_images, dataset_dir, inferred)

        card = self._build_character_card(
            name=name,
            inferred=inferred,
            reference_images=reference_images,
            metadata={
                **request.metadata,
                "factory_dataset_path": str(dataset_dir),
                "factory_source_dir": str(source_dir),
                "factory_diagnostics_dir": str(diagnostics_dir),
                "source_image_roles": [img.model_dump() for img in request.images],
            },
        )
        card.training_status = "training" if request.auto_train else "draft"
        card.ready_for_mentions = False
        card.mention_handle = slug

        card = await self._character_manager.create(session, card)

        if request.auto_train:
            training_request = LoRATrainingRequest(
                name=slug,
                dataset_path=str(dataset_dir),
                base_model=request.base_model or settings.image.lora_base_checkpoint,
                training_steps=request.training_steps,
                metadata={
                    "character_id": card.character_id,
                    "character_name": card.name,
                },
                tags=["character", "video", slug],
            )
            training_status = await self._trainer.submit_training(training_request)
            card.training_status = "ready" if training_status.status == "completed" else training_status.status
            card.training_job_id = training_status.job_id
            card.ready_for_mentions = training_status.status == "completed"

            if training_status.status == "completed" and training_status.output_path:
                await self._register_completed_lora(session, card, training_status.output_path)

            updated = await self._character_manager.update(session, card)
            if updated is not None:
                card = updated

            if request.wait_for_training and training_status.status not in {"completed", "failed"}:
                await self._wait_for_training(session, card.character_id)
                refreshed = await self._character_manager.get(session, card.character_id)
                if refreshed is not None:
                    card = refreshed

        diagnostics = {
            "request": request.model_dump(),
            "inferred": inferred,
            "dataset_images": [img.path for img in dataset_images],
            "degraded_reasons": degraded_reasons,
        }
        (diagnostics_dir / "character_factory.json").write_text(
            json.dumps(diagnostics, indent=2),
            encoding="utf-8",
        )

        return CharacterFactoryResult(
            character=card,
            dataset_path=str(dataset_dir),
            source_image_count=len(copied_inputs),
            generated_image_count=len(generated_paths),
            captions_created=captions_created,
            degraded_reasons=degraded_reasons,
        )

    async def sync_training_state(
        self,
        session: AsyncSession,
        character_id: str,
    ) -> CharacterCard | None:
        card = await self._character_manager.get(session, character_id)
        if card is None:
            return None
        if not card.training_job_id or card.training_status not in {"queued", "running", "training"}:
            return card

        status = await self._trainer.get_status(card.training_job_id)
        if status is None:
            return card

        if status.status == "completed":
            card.training_status = "ready"
            card.ready_for_mentions = True
            if status.output_path:
                await self._register_completed_lora(session, card, status.output_path)
        elif status.status == "failed":
            card.training_status = "failed"
            card.ready_for_mentions = False
            card.metadata["training_error"] = status.error or ""
        else:
            card.training_status = status.status
            card.ready_for_mentions = False

        updated = await self._character_manager.update(session, card)
        return updated or card

    async def sync_ready_mentions(self, session: AsyncSession) -> None:
        cards = await self._character_manager.list_all(session)
        for card in cards:
            if card.training_job_id and card.training_status in {"queued", "running", "training"}:
                await self.sync_training_state(session, card.character_id)

    async def _wait_for_training(self, session: AsyncSession, character_id: str) -> None:
        deadline = asyncio.get_event_loop().time() + 300.0
        while asyncio.get_event_loop().time() < deadline:
            card = await self.sync_training_state(session, character_id)
            if card is None or card.training_status in {"ready", "failed"}:
                return
            await asyncio.sleep(1.0)

    async def _register_completed_lora(
        self,
        session: AsyncSession,
        card: CharacterCard,
        output_path: str,
    ) -> None:
        path = Path(output_path)
        if not path.exists():
            return

        existing_loras = await self._lora_manager.list_all(session)
        for existing in existing_loras:
            if existing.path == str(path):
                card.lora_id = existing.lora_id
                card.lora_slot = card.lora_slot or existing.name
                return

        entry = LoRAEntry(
            name=card.name,
            filename=path.name,
            path=str(path),
            model_family="sdxl",
            trigger_words=[card.mention_handle or card.name.lower()],
            description=f"Character LoRA for {card.name}",
            tags=["character", "video", card.mention_handle or card.name.lower()],
            trained_locally=True,
            training_job_id=card.training_job_id,
            metadata={"character_id": card.character_id},
        )
        entry = await self._lora_manager.register(session, entry)
        card.lora_id = entry.lora_id
        card.lora_slot = card.lora_slot or entry.name

    async def _infer_metadata(
        self,
        name: str,
        description: str,
        images: list[CharacterInputImage],
    ) -> dict[str, Any]:
        visual_hints = ", ".join(
            f"{img.role or 'extra'}:{Path(img.path).name}"
            for img in images
        ) or "no direct image filenames provided"
        prompt = (
            f"Character name: {name}\n"
            f"Existing description: {description or 'none provided'}\n"
            f"Reference image hints: {visual_hints}\n\n"
            "Fill any missing metadata and design a reusable character card."
        )

        try:
            registry = get_llm_registry()
            response, meta = await registry.generate_for_role(
                ModelRole.WRITER,
                [LLMMessage(role='user', content=prompt)],
                system_prompt=CHARACTER_INFERENCE_SYSTEM_PROMPT,
            )
            data = self._extract_json(response.content)
            if meta.get("fallback_used"):
                logger.warning(
                    "Character metadata inference fell back from %s to %s",
                    meta.get("preferred_provider"),
                    meta.get("actual_provider"),
                )
            return self._merge_inferred_defaults(name, description, data)
        except Exception as exc:
            logger.warning("Character metadata inference failed for %s: %s", name, exc)
            return self._merge_inferred_defaults(name, description, {})

    def _merge_inferred_defaults(
        self,
        name: str,
        description: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        inferred_description = (
            str(data.get("description", "")).strip()
            or description.strip()
            or f"{name} is an original character with a clear silhouette, expressive features, and reusable wardrobe continuity."
        )
        return {
            "description": inferred_description,
            "age_range": str(data.get("age_range", "")).strip() or "late teen",
            "gender_presentation": str(data.get("gender_presentation", "")).strip() or "androgynous",
            "hairstyle": str(data.get("hairstyle", "")).strip() or "distinct hairstyle matched to the reference identity",
            "eye_color": str(data.get("eye_color", "")).strip() or "dark expressive eyes",
            "default_prompt_tokens": list(data.get("default_prompt_tokens", [])) or [name.lower(), "character"],
            "default_outfits": list(data.get("default_outfits", [])) or [
                {"name": "default outfit", "description": "signature outfit used for the main character identity", "tags": ["default"]}
            ],
            "alternate_outfits": list(data.get("alternate_outfits", [])) or [
                {"name": "casual variant", "description": "alternate casual clothing that preserves the character silhouette", "tags": ["alternate"]}
            ],
            "personality_tags": list(data.get("personality_tags", [])) or ["expressive", "versatile", "reusable"],
            "expression_pack": list(data.get("expression_pack", [])) or [
                {"name": "neutral focus", "description": "default calm expression", "prompt_tags": ["neutral", "focused"]},
                {"name": "bright smile", "description": "warm open smile", "prompt_tags": ["smile", "bright eyes"]},
                {"name": "determined glare", "description": "resolved intense stare", "prompt_tags": ["determined", "serious"]},
            ],
            "pose_pack": list(data.get("pose_pack", [])) or [
                {"name": "front stance", "description": "neutral front-facing stance", "prompt_tags": ["front view", "neutral pose"]},
                {"name": "three quarter turn", "description": "three quarter view for continuity", "prompt_tags": ["three quarter view"]},
                {"name": "seated pose", "description": "simple seated pose for dialogue scenes", "prompt_tags": ["seated", "relaxed"]},
            ],
            "default_voice_style": str(data.get("default_voice_style", "")).strip() or "natural voice",
        }

    def _copy_input_images(
        self,
        images: list[CharacterInputImage],
        output_dir: Path,
    ) -> list[CharacterInputImage]:
        copied: list[CharacterInputImage] = []
        for idx, image in enumerate(images):
            src = Path(image.path)
            if not src.exists():
                logger.warning("Skipping missing character input image: %s", src)
                continue
            filename = f"{idx + 1:02d}_{image.role or 'extra'}{src.suffix.lower() or '.png'}"
            dest = output_dir / filename
            shutil.copy2(src, dest)
            copied.append(
                CharacterInputImage(
                    path=str(dest),
                    role=image.role or "extra",
                    label=image.label or image.role or f"reference {idx + 1}",
                    notes=image.notes,
                )
            )
        return copied

    def _build_reference_images(
        self,
        seed_references: list[CharacterInputImage],
        refs_dir: Path,
    ) -> list[CharacterRefImage]:
        refs: list[CharacterRefImage] = []
        for idx, item in enumerate(seed_references):
            src = Path(item.path)
            suffix = src.suffix.lower() or ".png"
            dest = refs_dir / f"ref_{idx + 1:02d}_{item.role or 'extra'}{suffix}"
            if src != dest:
                shutil.copy2(src, dest)
            refs.append(
                CharacterRefImage(
                    path=str(dest),
                    label=item.label or item.role or f"reference {idx + 1}",
                    role=item.role or "extra",
                    view=item.role or "",
                    tags=[item.role or "extra"],
                )
            )
        return refs

    async def _build_training_dataset(
        self,
        *,
        name: str,
        description: str,
        references: list[CharacterRefImage],
        dataset_dir: Path,
        generated_paths: list[str],
        degraded_reasons: list[str],
    ) -> list[CharacterRefImage]:
        dataset_images: list[CharacterRefImage] = []
        for idx, ref in enumerate(references):
            src = Path(ref.path)
            ext = src.suffix.lower() or ".png"
            dest = dataset_dir / f"dataset_{idx + 1:02d}_{ref.role or 'ref'}{ext}"
            shutil.copy2(src, dest)
            dataset_images.append(ref.model_copy(update={"path": str(dest)}))

        if references:
            ai_variants = await self._generate_ai_variants(
                name=name,
                description=description,
                source_path=references[0].path,
                output_dir=dataset_dir,
            )
            if ai_variants:
                generated_paths.extend(ai_variants)
                for idx, path in enumerate(ai_variants, start=len(dataset_images) + 1):
                    dataset_images.append(CharacterRefImage(
                        path=path,
                        label=f"ai variant {idx}",
                        role="generated",
                        view="variant",
                        tags=["generated", "ai-variant"],
                    ))
            else:
                degraded_reasons.append("ai_character_augmentation_unavailable")

        if len(dataset_images) < _DATASET_MIN_IMAGES:
            transform_variants = self._create_transform_variants(dataset_images or references, dataset_dir)
            generated_paths.extend(transform_variants)
            for idx, path in enumerate(transform_variants, start=len(dataset_images) + 1):
                dataset_images.append(CharacterRefImage(
                    path=path,
                    label=f"augmented variant {idx}",
                    role="generated",
                    view="variant",
                    tags=["generated", "transform-variant"],
                ))

        while len(dataset_images) < _DATASET_MIN_IMAGES and dataset_images:
            clone_src = Path(dataset_images[-1].path)
            clone_dest = dataset_dir / f"dataset_fill_{len(dataset_images) + 1:02d}{clone_src.suffix.lower() or '.png'}"
            shutil.copy2(clone_src, clone_dest)
            dataset_images.append(dataset_images[-1].model_copy(update={"path": str(clone_dest)}))

        return dataset_images

    async def _generate_seed_reference(
        self,
        *,
        name: str,
        description: str,
        output_dir: Path,
    ) -> Path | None:
        settings = get_settings()
        generator = WanGPImageGenerator()
        prompt = (
            f"character reference, {name}, {description}, full body, front view, "
            "neutral pose, clean silhouette, consistent character design"
        )
        request = ImageRequest(
            prompt=prompt,
            negative_prompt="lowres, blurry, deformed anatomy, photorealistic, text, watermark",
            width=settings.image.char_still_width,
            height=settings.image.char_still_height,
            steps=settings.image.default_steps,
            cfg_scale=settings.image.default_cfg_scale,
            sampler=settings.image.default_sampler,
            scheduler=settings.image.default_scheduler,
            workflow_template=settings.image.reference_workflow_template,
        )
        result = await generator.generate(request)
        if result.error or not result.output_paths:
            logger.warning("Seed character image generation failed for %s: %s", name, result.error)
            return None
        src = Path(result.output_paths[0])
        dest = output_dir / f"{self._character_manager.make_mention_handle(name)}_seed{src.suffix.lower() or '.png'}"
        shutil.copy2(src, dest)
        return dest

    async def _generate_ai_variants(
        self,
        *,
        name: str,
        description: str,
        source_path: str,
        output_dir: Path,
    ) -> list[str]:
        settings = get_settings()
        generator = WanGPImageGenerator()
        outputs: list[str] = []
        for idx, (variant_name, variant_tags) in enumerate(_AI_VARIANT_SPECS, start=1):
            request = ImageRequest(
                prompt=(
                    f"character reference, {name}, {description}, {variant_tags}, "
                    "consistent character identity, full body, sharp detail"
                ),
                negative_prompt="lowres, blurry, deformed anatomy, photorealistic, text, watermark",
                width=settings.image.char_still_width,
                height=settings.image.char_still_height,
                steps=settings.image.default_steps,
                cfg_scale=settings.image.default_cfg_scale,
                sampler=settings.image.default_sampler,
                scheduler=settings.image.default_scheduler,
                reference_image_paths=[source_path],
                reference_strength=0.8,
                workflow_template=settings.image.reference_workflow_template,
            )
            result = await generator.generate(request)
            if result.error or not result.output_paths:
                logger.info("Character AI variant %s unavailable for %s: %s", variant_name, name, result.error)
                continue
            src = Path(result.output_paths[0])
            dest = output_dir / f"ai_variant_{idx:02d}_{variant_name}{src.suffix.lower() or '.png'}"
            shutil.copy2(src, dest)
            outputs.append(str(dest))
        return outputs

    def _create_transform_variants(
        self,
        references: list[CharacterRefImage],
        output_dir: Path,
    ) -> list[str]:
        outputs: list[str] = []
        base_paths = [Path(ref.path) for ref in references if Path(ref.path).exists()]
        for idx, src in enumerate(base_paths[:2], start=1):
            try:
                with Image.open(src) as img:
                    rgba = img.convert("RGBA")
                    variants = {
                        "mirror": ImageOps.mirror(rgba),
                        "contrast": ImageEnhance.Contrast(rgba).enhance(1.15),
                        "close-crop": ImageOps.fit(rgba, rgba.size, centering=(0.5, 0.2)),
                        "soft-light": ImageEnhance.Brightness(rgba).enhance(1.08),
                    }
                    for suffix in _TRANSFORM_SUFFIXES:
                        variant = variants[suffix]
                        dest = output_dir / f"aug_{idx:02d}_{suffix}.png"
                        variant.save(dest)
                        outputs.append(str(dest))
            except Exception as exc:
                logger.warning("Transform augmentation failed for %s: %s", src, exc)
        return outputs

    def _caption_dataset(
        self,
        dataset_images: list[CharacterRefImage],
        dataset_dir: Path,
        inferred: dict[str, Any],
    ) -> int:
        captions_created = 0
        default_outfit = inferred["default_outfits"][0]["description"] if inferred["default_outfits"] else "signature outfit"
        for image in dataset_images:
            img_path = Path(image.path)
            caption = ", ".join(
                part for part in [
                    inferred["description"],
                    inferred["hairstyle"],
                    inferred["eye_color"],
                    image.view or image.role or "character reference",
                    image.costume or default_outfit,
                ]
                if part
            )
            (dataset_dir / f"{img_path.stem}.txt").write_text(caption, encoding="utf-8")
            captions_created += 1
        return captions_created

    def _build_character_card(
        self,
        *,
        name: str,
        inferred: dict[str, Any],
        reference_images: list[CharacterRefImage],
        metadata: dict[str, Any],
    ) -> CharacterCard:
        return CharacterCard(
            name=name,
            description=inferred["description"],
            images=reference_images,
            default_prompt_tokens=list(inferred["default_prompt_tokens"]),
            age_range=inferred["age_range"],
            gender_presentation=inferred["gender_presentation"],
            hairstyle=inferred["hairstyle"],
            eye_color=inferred["eye_color"],
            default_outfits=[OutfitVariant(**entry) for entry in inferred["default_outfits"]],
            alternate_outfits=[OutfitVariant(**entry) for entry in inferred["alternate_outfits"]],
            personality_tags=list(inferred["personality_tags"]),
            expression_pack=[ExpressionPreset(**entry) for entry in inferred["expression_pack"]],
            pose_pack=[PosePreset(**entry) for entry in inferred["pose_pack"]],
            default_voice_style=inferred["default_voice_style"],
            source_type="custom_factory",
            registry_tags=["custom", "factory"],
            metadata=metadata,
        )

    def _extract_json(self, raw: str) -> dict[str, Any]:
        cleaned = (raw or "").strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            cleaned = "\n".join(lines[1:-1]).strip()
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            start = cleaned.find("{")
            end = cleaned.rfind("}") + 1
            if start >= 0 and end > start:
                return json.loads(cleaned[start:end])
        return {}

    def _write_placeholder_seed(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        image = Image.new("RGBA", (832, 1216), (242, 236, 230, 255))
        image.save(path)
        return path


_factory: CharacterFactory | None = None


def get_character_factory() -> CharacterFactory:
    global _factory
    if _factory is None:
        _factory = CharacterFactory()
    return _factory
