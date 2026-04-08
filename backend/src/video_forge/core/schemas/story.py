from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from video_forge.core.enums import StoryGenerationMode, StoryRole


class ConceptScores(BaseModel):
    hook_strength: float = 0.0
    emotional_resonance: float = 0.0
    originality: float = 0.0
    trend_relevance: float = 0.0
    story_coherence: float = 0.0
    visual_potential: float = 0.0
    video_fit: float = 0.0
    short_form_appeal: float = 0.0
    long_form_expansion_potential: float = 0.0
    production_complexity: float = 0.0
    continuity_difficulty: float = 0.0
    monetizable_potential: float = 0.0
    audience_growth_potential: float = 0.0
    risk_sensitivity: float = 0.0

    @property
    def weighted_total(self) -> float:
        weights = {
            "hook_strength": 1.5,
            "emotional_resonance": 1.3,
            "originality": 1.2,
            "trend_relevance": 1.0,
            "story_coherence": 1.2,
            "visual_potential": 1.4,
            "video_fit": 1.3,
            "short_form_appeal": 1.1,
            "long_form_expansion_potential": 0.8,
            "production_complexity": -0.5,
            "continuity_difficulty": -0.3,
            "monetizable_potential": 0.7,
            "audience_growth_potential": 0.8,
            "risk_sensitivity": -0.6,
        }
        total = sum(
            getattr(self, field) * weight
            for field, weight in weights.items()
        )
        return round(total, 3)


class ConceptCandidate(BaseModel):
    concept_id: str = ""
    title: str
    logline: str = ""
    hook: str = ""
    genre: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    tone: str = ""
    setting: str = ""
    time_period: str = ""
    main_characters: list[dict[str, str]] = Field(default_factory=list)
    conflict: str = ""
    visual_style: str = ""
    key_visual_moments: list[str] = Field(default_factory=list)
    story_outline: str = ""
    episode_potential: str = ""
    source_cluster_ids: list[str] = Field(default_factory=list)
    generation_mode: StoryGenerationMode = StoryGenerationMode.TREND_TO_STORY
    user_idea: str | None = None
    scores: ConceptScores = Field(default_factory=ConceptScores)


class RoleEvaluation(BaseModel):
    role: StoryRole
    model_used: str = ""
    scores: dict[str, float] = Field(default_factory=dict)
    reasoning: str = ""
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    overall_score: float = 0.0
    passed: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class StoryEvaluationReport(BaseModel):
    concept_id: str
    evaluations: list[RoleEvaluation] = Field(default_factory=list)
    final_scores: ConceptScores = Field(default_factory=ConceptScores)
    overall_rank: int = 0
    selected: bool = False
    selection_reasoning: str = ""
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class InsightBrief(BaseModel):
    cluster_ids: list[str] = Field(default_factory=list)
    summary: str = ""
    key_themes: list[str] = Field(default_factory=list)
    emotional_hooks: list[str] = Field(default_factory=list)
    visual_opportunities: list[str] = Field(default_factory=list)
    audience_profile: str = ""
    constraints: list[str] = Field(default_factory=list)
    suggested_genres: list[str] = Field(default_factory=list)
    recommended_tone: str = ""


class StoryCommitteeRequest(BaseModel):
    insight_brief: InsightBrief | None = None
    user_idea: str | None = None
    mode: StoryGenerationMode = StoryGenerationMode.TREND_TO_STORY
    num_concepts: int = 3
    auto_select: bool = True


class StoryCommitteeResult(BaseModel):
    request_id: str = ""
    mode: StoryGenerationMode = StoryGenerationMode.TREND_TO_STORY
    concepts: list[ConceptCandidate] = Field(default_factory=list)
    evaluations: list[StoryEvaluationReport] = Field(default_factory=list)
    selected_concept: ConceptCandidate | None = None
    selection_reasoning: str = ""
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    processing_time_seconds: float = 0.0
