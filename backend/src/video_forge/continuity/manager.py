from __future__ import annotations

import logging
from typing import Any

from video_forge.config import get_settings
from video_forge.continuity.drift import DriftDetector
from video_forge.continuity.state import ContinuityState
from video_forge.core.enums import ContinuityMode
from video_forge.core.schemas.project import ShotPlan

logger = logging.getLogger(__name__)


class ContinuityManager:
    def __init__(self, mode: ContinuityMode | None = None):
        settings = get_settings()
        self.mode = mode or settings.continuity.mode
        self.refresh_interval = settings.continuity.keyframe_refresh_interval
        self.drift_detector = DriftDetector(threshold=settings.continuity.drift_threshold)
        self._states: dict[str, ContinuityState] = {}

    def get_state(self, project_id: str) -> ContinuityState:
        if project_id not in self._states:
            self._states[project_id] = ContinuityState(project_id=project_id)
        return self._states[project_id]

    def update_after_generation(
        self,
        project_id: str,
        shot: ShotPlan | dict[str, Any],
        output_frame_path: str,
        seed_used: int,
    ) -> ContinuityState:
        state = self.get_state(project_id)

        previous_frame = state.last_frame_path

        prompt = shot.prompt if hasattr(shot, "prompt") else shot.get("prompt", "")
        state.prompt_history.append(prompt)
        state.last_seed = seed_used
        state.segment_count += 1
        state.shots_since_refresh += 1

        if state.segment_count <= 3 or state.segment_count % 5 == 0:
            state.best_keyframes.append(output_frame_path)
            if len(state.best_keyframes) > 10:
                state.best_keyframes = state.best_keyframes[-10:]

        if previous_frame and output_frame_path and previous_frame != output_frame_path:
            drift_scores = self.drift_detector.detect_drift(
                output_frame_path, previous_frame,
            )
            state.drift_score = drift_scores.get("overall_drift", 0)
            warnings = self.drift_detector.get_warnings(drift_scores)
            state.review_flags = warnings

        state.last_frame_path = output_frame_path
        return state

    def should_continue_from_previous(
        self,
        current_shot: dict[str, Any],
        previous_shot: dict[str, Any] | None,
    ) -> bool:
        """Decide whether the current shot should use last-frame continuation.

        Uses timeline segment data (continuation_from_previous flag) when
        available, otherwise falls back to heuristic comparison of shot
        metadata (same location, same characters, no explicit location change).
        """
        if current_shot.get("continuation_from_previous") is not None:
            return bool(current_shot["continuation_from_previous"])

        if current_shot.get("location_change"):
            return False

        if current_shot.get("shot_type") == "establishing":
            return False

        if previous_shot is None:
            return False

        return True

    def prepare_shot_inputs(
        self,
        project_id: str,
        shot: ShotPlan | dict[str, Any],
    ) -> dict[str, Any]:
        state = self.get_state(project_id)
        inputs: dict[str, Any] = {}

        if self.mode == ContinuityMode.STRICT_LAST_FRAME_CHAIN:
            if state.last_frame_path:
                inputs["reference_image_paths"] = [state.last_frame_path]
                inputs["reference_strength"] = 0.7

        elif self.mode == ContinuityMode.LAST_FRAME_PLUS_CHARACTER_REFS:
            refs: list[str] = []
            if state.last_frame_path:
                refs.append(state.last_frame_path)
            inputs["reference_image_paths"] = refs
            inputs["character_ref_ids"] = state.character_pack_ids
            inputs["reference_strength"] = 0.6

        elif self.mode == ContinuityMode.LAST_FRAME_PLUS_STYLE_PACK:
            refs = []
            if state.last_frame_path:
                refs.append(state.last_frame_path)
            inputs["reference_image_paths"] = refs
            inputs["style_pack_id"] = state.style_pack_id
            inputs["reference_strength"] = 0.5

        elif self.mode == ContinuityMode.KEYFRAME_REFRESH_EVERY_N:
            if state.shots_since_refresh >= self.refresh_interval:
                inputs["force_refresh"] = True
                inputs["reference_image_paths"] = state.best_keyframes[-3:]
                inputs["character_ref_ids"] = state.character_pack_ids
                inputs["style_pack_id"] = state.style_pack_id
                state.shots_since_refresh = 0
            elif state.last_frame_path:
                inputs["reference_image_paths"] = [state.last_frame_path]
                inputs["reference_strength"] = 0.6

        if state.seed_strategy == "increment" and state.last_seed >= 0:
            inputs["seed"] = state.last_seed + 1

        inputs["active_lora_ids"] = state.active_lora_ids
        inputs["active_lora_strengths"] = state.active_lora_strengths

        return inputs

    def needs_refresh(self, project_id: str) -> bool:
        state = self.get_state(project_id)
        if self.mode == ContinuityMode.KEYFRAME_REFRESH_EVERY_N:
            return state.shots_since_refresh >= self.refresh_interval
        return self.drift_detector.needs_refresh({"overall_drift": state.drift_score})

    def reset_state(self, project_id: str) -> None:
        self._states.pop(project_id, None)
