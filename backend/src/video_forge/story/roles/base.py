from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from video_forge.core.enums import ModelRole, StoryRole
from video_forge.providers.llm.base import LLMMessage, LLMProvider, LLMSettings


class CommitteeRole(ABC):
    @property
    @abstractmethod
    def role(self) -> StoryRole:
        ...

    @property
    @abstractmethod
    def model_role(self) -> ModelRole:
        ...

    @property
    @abstractmethod
    def system_prompt(self) -> str:
        ...

    @abstractmethod
    async def evaluate(
        self,
        input_data: dict[str, Any],
        provider: LLMProvider,
        settings: LLMSettings,
    ) -> dict[str, Any]:
        ...

    def _build_messages(self, user_content: str) -> list[LLMMessage]:
        return [LLMMessage(role="user", content=user_content)]
