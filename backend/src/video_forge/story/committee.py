from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from video_forge.core.enums import ModelRole, StoryGenerationMode
from video_forge.core.schemas.story import (
    ConceptCandidate,
    ConceptScores,
    InsightBrief,
    RoleEvaluation,
    StoryCommitteeRequest,
    StoryCommitteeResult,
    StoryEvaluationReport,
)
from video_forge.providers.llm.registry import get_llm_registry
from video_forge.story.roles.audience_judge import AudienceJudge
from video_forge.story.roles.critic import StoryCritic
from video_forge.story.roles.feasibility_judge import FeasibilityJudge
from video_forge.story.roles.selector import FinalSelector
from video_forge.story.roles.synthesizer import ResearchSynthesizer
from video_forge.story.roles.writer import CreativeWriter

logger = logging.getLogger(__name__)


class StoryCommittee:
    def __init__(self):
        self.synthesizer = ResearchSynthesizer()
        self.writer = CreativeWriter()
        self.critic = StoryCritic()
        self.audience_judge = AudienceJudge()
        self.feasibility_judge = FeasibilityJudge()
        self.selector = FinalSelector()

    async def run(self, request: StoryCommitteeRequest) -> StoryCommitteeResult:
        start = time.time()
        request_id = str(uuid.uuid4())
        registry = get_llm_registry()

        # Stage 1: Synthesize research into insight brief
        insight_brief_data: dict[str, Any] = {}
        if request.insight_brief:
            insight_brief_data = request.insight_brief.model_dump()
        elif request.mode in (StoryGenerationMode.TREND_TO_STORY, StoryGenerationMode.HYBRID):
            logger.info("Running research synthesizer...")
            provider, settings = registry.get_provider_for_role(self.synthesizer.model_role)
            result = await self.synthesizer.evaluate(
                {"clusters": [], "insights": []}, provider, settings,
            )
            insight_brief_data = result.get("insight_brief", {})

        # Stage 2: Generate concepts
        logger.info("Running creative writer (generating %d concepts)...", request.num_concepts)
        writer_provider, writer_settings = registry.get_provider_for_role(self.writer.model_role)
        writer_result = await self.writer.evaluate(
            {
                "insight_brief": insight_brief_data,
                "num_concepts": request.num_concepts,
                "user_idea": request.user_idea,
            },
            writer_provider,
            writer_settings,
        )
        raw_concepts = writer_result.get("concepts", [])
        logger.info("Generated %d concept candidates", len(raw_concepts))

        # Stage 3: Evaluate with critic
        logger.info("Running story critic...")
        critic_provider, critic_settings = registry.get_provider_for_role(self.critic.model_role)
        critic_result = await self.critic.evaluate(
            {"concepts": raw_concepts}, critic_provider, critic_settings,
        )

        # Stage 4: Evaluate with audience judge
        logger.info("Running audience judge...")
        aud_provider, aud_settings = registry.get_provider_for_role(self.audience_judge.model_role)
        audience_result = await self.audience_judge.evaluate(
            {"concepts": raw_concepts}, aud_provider, aud_settings,
        )

        # Stage 5: Evaluate with feasibility judge
        logger.info("Running feasibility judge...")
        feas_provider, feas_settings = registry.get_provider_for_role(self.feasibility_judge.model_role)
        feasibility_result = await self.feasibility_judge.evaluate(
            {"concepts": raw_concepts}, feas_provider, feas_settings,
        )

        # Stage 6: Final selection
        all_evaluations = {
            "critic": critic_result.get("evaluations", []),
            "audience": audience_result.get("evaluations", []),
            "feasibility": feasibility_result.get("evaluations", []),
        }

        selection_result: dict[str, Any] = {}
        if request.auto_select:
            logger.info("Running final selector...")
            sel_provider, sel_settings = registry.get_provider_for_role(self.selector.model_role)
            sel_result = await self.selector.evaluate(
                {"concepts": raw_concepts, "all_evaluations": all_evaluations},
                sel_provider, sel_settings,
            )
            selection_result = sel_result.get("selection", {})

        # Build structured result
        concepts = self._build_concepts(raw_concepts, request.mode, request.user_idea)
        evaluations = self._build_evaluations(concepts, all_evaluations)

        selected_concept = None
        selection_reasoning = ""
        if selection_result:
            idx = selection_result.get("selected_index", 0)
            if 0 <= idx < len(concepts):
                selected_concept = concepts[idx]
                final_scores = selection_result.get("final_scores", {})
                if final_scores:
                    selected_concept.scores = ConceptScores(**{
                        k: v for k, v in final_scores.items()
                        if hasattr(ConceptScores, k)
                    })
            selection_reasoning = selection_result.get("reasoning", "")

            for i, ev in enumerate(evaluations):
                ev.selected = (i == idx)
                if i == idx:
                    ev.selection_reasoning = selection_reasoning

        elapsed = time.time() - start
        logger.info("Story committee completed in %.1fs", elapsed)

        return StoryCommitteeResult(
            request_id=request_id,
            mode=request.mode,
            concepts=concepts,
            evaluations=evaluations,
            selected_concept=selected_concept,
            selection_reasoning=selection_reasoning,
            processing_time_seconds=round(elapsed, 2),
        )

    def _build_concepts(
        self, raw: list[dict], mode: StoryGenerationMode, user_idea: str | None
    ) -> list[ConceptCandidate]:
        concepts: list[ConceptCandidate] = []
        for i, c in enumerate(raw):
            concepts.append(ConceptCandidate(
                concept_id=str(uuid.uuid4()),
                title=c.get("title", f"Concept {i + 1}"),
                logline=c.get("logline", ""),
                hook=c.get("hook", ""),
                genre=c.get("genre", []),
                themes=c.get("themes", []),
                tone=c.get("tone", ""),
                setting=c.get("setting", ""),
                time_period=c.get("time_period", ""),
                main_characters=c.get("main_characters", []),
                conflict=c.get("conflict", ""),
                visual_style=c.get("visual_style", ""),
                key_visual_moments=c.get("key_visual_moments", []),
                story_outline=c.get("story_outline", ""),
                episode_potential=c.get("episode_potential", ""),
                generation_mode=mode,
                user_idea=user_idea,
            ))
        return concepts

    def _build_evaluations(
        self,
        concepts: list[ConceptCandidate],
        all_evaluations: dict[str, list[dict]],
    ) -> list[StoryEvaluationReport]:
        reports: list[StoryEvaluationReport] = []
        for i, concept in enumerate(concepts):
            role_evals: list[RoleEvaluation] = []
            for eval_type, evals in all_evaluations.items():
                for ev in evals:
                    if ev.get("concept_index") == i:
                        evaluation_data = ev.get("evaluation", {})
                        role_evals.append(RoleEvaluation(
                            role=ev.get("role", eval_type),
                            model_used=ev.get("model_used", ""),
                            scores={
                                k: v for k, v in evaluation_data.items()
                                if isinstance(v, (int, float))
                            },
                            reasoning=evaluation_data.get("reasoning", ""),
                            strengths=evaluation_data.get("strengths", []),
                            weaknesses=evaluation_data.get("weaknesses", []),
                            suggestions=evaluation_data.get("suggestions", []),
                            overall_score=float(
                                evaluation_data.get("overall_score",
                                evaluation_data.get("overall_feasibility", 5))
                            ),
                        ))

            reports.append(StoryEvaluationReport(
                concept_id=concept.concept_id,
                evaluations=role_evals,
                overall_rank=i + 1,
            ))
        return reports
