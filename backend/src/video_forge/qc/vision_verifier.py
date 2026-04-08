from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

OLLAMA_BASE = "http://localhost:11434"
VISION_MODELS = ["llama3.2-vision", "llava", "moondream"]
DEFAULT_ADHERENCE_THRESHOLD = 5


@dataclass
class ReviewResult:
    passed: bool
    score: float
    rejection_reasons: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "score": self.score,
            "rejection_reasons": self.rejection_reasons,
            "suggestions": self.suggestions,
            "details": self.details,
        }


class VisionVerifier:
    """Semantic image and video verification using a vision-language model via Ollama."""

    def __init__(
        self,
        base_url: str = OLLAMA_BASE,
        threshold: int = DEFAULT_ADHERENCE_THRESHOLD,
    ):
        self._base_url = base_url.rstrip("/")
        self._threshold = threshold
        self._model: str | None = None

    async def is_available(self) -> bool:
        model = await self._find_vision_model()
        return model is not None

    async def _find_vision_model(self) -> str | None:
        if self._model is not None:
            return self._model

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self._base_url}/api/tags")
                if resp.status_code != 200:
                    return None
                data = resp.json()
                available = [m.get("name", "") for m in data.get("models", [])]
                for candidate in VISION_MODELS:
                    for avail in available:
                        if candidate in avail:
                            self._model = avail
                            logger.info("Vision verifier using model: %s", self._model)
                            return self._model
        except Exception as exc:
            logger.debug("Ollama vision model check failed: %s", exc)
        return None

    async def verify_image(
        self,
        image_path: str,
        intended_prompt: str,
    ) -> dict[str, Any]:
        """Legacy method — simple prompt-adherence check."""
        result = await self.review_image(image_path, intended_prompt=intended_prompt)
        return {
            "description": result.details.get("description", ""),
            "adherence_score": result.score,
            "issues": result.rejection_reasons,
            "passed": result.passed,
            "model": result.details.get("model", "none"),
        }

    async def review_image(
        self,
        image_path: str,
        intended_prompt: str = "",
        character_description: str = "",
        scene_location: str = "",
        intended_emotion: str = "",
        intended_shot_type: str = "",
    ) -> ReviewResult:
        """Full image review with structured criteria."""
        model = await self._find_vision_model()
        if model is None:
            return ReviewResult(
                passed=True, score=-1,
                details={"description": "No vision model available", "model": "none"},
            )

        path = Path(image_path)
        if not path.exists():
            return ReviewResult(
                passed=False, score=0,
                rejection_reasons=["Image file not found"],
                details={"model": model},
            )

        image_b64 = base64.b64encode(path.read_bytes()).decode("utf-8")

        criteria_parts = []
        if intended_prompt:
            criteria_parts.append(f'INTENDED PROMPT: "{intended_prompt}"')
        if character_description:
            criteria_parts.append(f'CHARACTER DESCRIPTION: "{character_description}"')
        if scene_location:
            criteria_parts.append(f'SCENE LOCATION: "{scene_location}"')
        if intended_emotion:
            criteria_parts.append(f'INTENDED EMOTION: "{intended_emotion}"')
        if intended_shot_type:
            criteria_parts.append(f'SHOT TYPE: "{intended_shot_type}"')

        criteria_text = "\n".join(criteria_parts) if criteria_parts else "General image quality check"

        prompt = (
            "You are a video image quality auditor. Analyze this generated image.\n\n"
            f"{criteria_text}\n\n"
            "Evaluate these criteria and respond with ONLY valid JSON (no markdown):\n"
            "{\n"
            '  "description": "What you see in the image (2-3 sentences)",\n'
            '  "prompt_match": <0-10 how well it matches the intended prompt>,\n'
            '  "character_match": <0-10 or -1 if no character criteria given>,\n'
            '  "scene_match": <0-10 or -1 if no scene criteria given>,\n'
            '  "emotion_match": <0-10 or -1 if no emotion criteria given>,\n'
            '  "art_quality": <0-10 overall visual art quality>,\n'
            '  "visual_quality": <0-10 overall visual fidelity — sharpness, coherence, no distortion>,\n'
            '  "sharpness": <0-10 how sharp and clean the image is vs blurry>,\n'
            '  "issues": ["list of specific problems found"],\n'
            '  "suggestions": ["list of improvement suggestions"]\n'
            "}\n\n"
            "IMPORTANT: Score visual_quality LOW if the image shows heavy distortion, anatomical errors, "
            "incoherent backgrounds, or obvious generation artifacts. Score HIGH for clean, sharp, "
            "visually coherent images."
        )

        raw = await self._call_vlm(model, prompt, image_b64)
        if raw is None:
            return self._fallback_review(model)

        return self._parse_review_response(raw, model)

    async def review_video_frames(
        self,
        frame_paths: list[str],
        intended_prompt: str = "",
        intended_action: str = "",
        scene_location: str = "",
    ) -> ReviewResult:
        """Review sampled video frames for semantic quality."""
        model = await self._find_vision_model()
        if model is None:
            return ReviewResult(
                passed=True, score=-1,
                details={"description": "No vision model available", "model": "none"},
            )

        valid_frames = [p for p in frame_paths if Path(p).exists()]
        if not valid_frames:
            return ReviewResult(
                passed=False, score=0,
                rejection_reasons=["No valid frame files found"],
                details={"model": model},
            )

        sample = valid_frames[:3]
        mid_idx = len(valid_frames) // 2
        if mid_idx not in range(len(sample)):
            sample.append(valid_frames[mid_idx])
        if valid_frames[-1] not in sample:
            sample.append(valid_frames[-1])
        sample = list(dict.fromkeys(sample))[:5]

        images_b64 = []
        for fp in sample:
            images_b64.append(base64.b64encode(Path(fp).read_bytes()).decode("utf-8"))

        criteria_parts = []
        if intended_prompt:
            criteria_parts.append(f'INTENDED VIDEO PROMPT: "{intended_prompt}"')
        if intended_action:
            criteria_parts.append(f'INTENDED ACTION: "{intended_action}"')
        if scene_location:
            criteria_parts.append(f'SCENE: "{scene_location}"')

        criteria_text = "\n".join(criteria_parts) if criteria_parts else "General video quality check"

        prompt = (
            f"You are reviewing {len(sample)} frames sampled from a generated video.\n\n"
            f"{criteria_text}\n\n"
            "Evaluate whether these frames show:\n"
            "- Real animation with meaningful motion\n"
            "- Consistent character identity across frames\n"
            "- Correct scene/background\n"
            "- Intended action/emotion\n"
            "- No degeneration (grey collapse, random noise, morphing)\n\n"
            "Respond with ONLY valid JSON (no markdown):\n"
            "{\n"
            '  "description": "What you see across the frames (2-3 sentences)",\n'
            '  "motion_quality": <0-10 how much real animation motion is present>,\n'
            '  "consistency": <0-10 visual consistency across frames>,\n'
            '  "action_match": <0-10 or -1 if no action criteria>,\n'
            '  "scene_match": <0-10 or -1 if no scene criteria>,\n'
            '  "degeneration_free": <0-10 where 10 means no degeneration at all>,\n'
            '  "issues": ["list of specific problems"],\n'
            '  "suggestions": ["list of improvement suggestions"]\n'
            "}"
        )

        raw = await self._call_vlm(model, prompt, images_b64[0], extra_images=images_b64[1:])
        if raw is None:
            return self._fallback_review(model)

        return self._parse_video_review_response(raw, model)

    async def _call_vlm(
        self, model: str, prompt: str, image_b64: str,
        extra_images: list[str] | None = None,
    ) -> str | None:
        images = [image_b64]
        if extra_images:
            images.extend(extra_images)

        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                resp = await client.post(
                    f"{self._base_url}/api/generate",
                    json={
                        "model": model,
                        "prompt": prompt,
                        "images": images,
                        "stream": False,
                    },
                )
                if resp.status_code != 200:
                    logger.warning("Vision model returned %d: %s", resp.status_code, resp.text[:200])
                    return None
                return resp.json().get("response", "")
        except Exception as exc:
            logger.warning("Vision verification request failed: %s", exc)
            return None

    def _parse_review_response(self, raw: str, model: str) -> ReviewResult:
        data = self._extract_json(raw)

        description = data.get("description", raw[:200] if raw else "Unable to parse")
        prompt_match = self._safe_int(data.get("prompt_match", -1))
        char_match = self._safe_int(data.get("character_match", -1))
        scene_match = self._safe_int(data.get("scene_match", -1))
        emotion_match = self._safe_int(data.get("emotion_match", -1))
        art_quality = self._safe_int(data.get("art_quality", -1))
        visual_quality = self._safe_int(data.get("visual_quality", -1))
        sharpness = self._safe_int(data.get("sharpness", -1))

        scores = [s for s in [prompt_match, char_match, scene_match, emotion_match, art_quality, visual_quality, sharpness] if s >= 0]
        avg_score = sum(scores) / len(scores) if scores else -1

        issues = data.get("issues", [])
        if not isinstance(issues, list):
            issues = [str(issues)] if issues else []

        suggestions_raw = data.get("suggestions", [])
        if not isinstance(suggestions_raw, list):
            suggestions_raw = [str(suggestions_raw)] if suggestions_raw else []

        rejection_reasons: list[str] = []
        review_suggestions: list[str] = list(suggestions_raw)

        if prompt_match >= 0 and prompt_match < self._threshold:
            rejection_reasons.append(f"Prompt match too low ({prompt_match}/10)")
        if char_match >= 0 and char_match < self._threshold:
            rejection_reasons.append(f"Character match too low ({char_match}/10)")
        if scene_match >= 0 and scene_match < self._threshold:
            rejection_reasons.append(f"Scene match too low ({scene_match}/10)")
        if art_quality >= 0 and art_quality < 3:
            rejection_reasons.append(f"Art quality too low ({art_quality}/10)")
        if visual_quality >= 0 and visual_quality < 3:
            rejection_reasons.append(f"Visual quality too low — heavy distortion or artifacts ({visual_quality}/10)")
        if sharpness >= 0 and sharpness < 3:
            rejection_reasons.append(f"Image too blurry ({sharpness}/10)")

        rejection_reasons.extend(issues)

        passed = avg_score >= self._threshold if avg_score >= 0 else True

        return ReviewResult(
            passed=passed,
            score=avg_score,
            rejection_reasons=rejection_reasons,
            suggestions=review_suggestions,
            details={
                "description": description,
                "prompt_match": prompt_match,
                "character_match": char_match,
                "scene_match": scene_match,
                "emotion_match": emotion_match,
                "art_quality": art_quality,
                "model": model,
            },
        )

    def _parse_video_review_response(self, raw: str, model: str) -> ReviewResult:
        data = self._extract_json(raw)

        description = data.get("description", raw[:200] if raw else "Unable to parse")
        motion = self._safe_int(data.get("motion_quality", -1))
        consistency = self._safe_int(data.get("consistency", -1))
        action_match = self._safe_int(data.get("action_match", -1))
        scene_match = self._safe_int(data.get("scene_match", -1))
        degen_free = self._safe_int(data.get("degeneration_free", -1))

        scores = [s for s in [motion, consistency, action_match, scene_match, degen_free] if s >= 0]
        avg_score = sum(scores) / len(scores) if scores else -1

        issues = data.get("issues", [])
        if not isinstance(issues, list):
            issues = [str(issues)] if issues else []

        suggestions_raw = data.get("suggestions", [])
        if not isinstance(suggestions_raw, list):
            suggestions_raw = [str(suggestions_raw)] if suggestions_raw else []

        rejection_reasons: list[str] = []
        if motion >= 0 and motion < 4:
            rejection_reasons.append(f"Insufficient motion ({motion}/10)")
        if consistency >= 0 and consistency < 4:
            rejection_reasons.append(f"Poor visual consistency ({consistency}/10)")
        if degen_free >= 0 and degen_free < 4:
            rejection_reasons.append(f"Degeneration detected ({degen_free}/10)")

        rejection_reasons.extend(issues)

        passed = avg_score >= self._threshold if avg_score >= 0 else True

        return ReviewResult(
            passed=passed,
            score=avg_score,
            rejection_reasons=rejection_reasons,
            suggestions=list(suggestions_raw),
            details={
                "description": description,
                "motion_quality": motion,
                "consistency": consistency,
                "action_match": action_match,
                "scene_match": scene_match,
                "degeneration_free": degen_free,
                "model": model,
            },
        )

    @staticmethod
    def _extract_json(raw: str) -> dict[str, Any]:
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            start = raw.find("{")
            end = raw.rfind("}") + 1
            if start >= 0 and end > start:
                try:
                    return json.loads(raw[start:end])
                except json.JSONDecodeError:
                    pass
            return {}

    @staticmethod
    def _safe_int(val: Any) -> int:
        try:
            return int(val)
        except (ValueError, TypeError):
            return -1

    @staticmethod
    def _fallback_review(model: str) -> ReviewResult:
        return ReviewResult(
            passed=True, score=-1,
            details={"description": "Vision verification unavailable — passing by default", "model": model},
        )
