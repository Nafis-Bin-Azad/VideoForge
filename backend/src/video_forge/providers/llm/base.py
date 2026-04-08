from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class LLMMessage(BaseModel):
    role: str = "user"
    content: str = ""


class LLMResponse(BaseModel):
    content: str = ""
    model: str = ""
    usage: dict[str, int] = Field(default_factory=dict)
    finish_reason: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)


class LLMSettings(BaseModel):
    model: str = ""
    temperature: float = 0.7
    max_tokens: int = 4096
    top_p: float = 1.0
    stop: list[str] | None = None
    response_format: str | None = None
    reasoning_effort: str | None = None
    json_mode: bool = False


class LLMProvider(ABC):
    def __init__(self, api_key: str = "", base_url: str | None = None):
        self.api_key = api_key
        self.base_url = base_url

    @property
    @abstractmethod
    def provider_name(self) -> str:
        ...

    @property
    def default_model(self) -> str:
        return ""

    @abstractmethod
    async def generate(
        self,
        messages: list[LLMMessage],
        settings: LLMSettings,
        system_prompt: str = "",
    ) -> LLMResponse:
        ...

    async def generate_structured(
        self,
        messages: list[LLMMessage],
        output_schema: type[BaseModel],
        settings: LLMSettings,
        system_prompt: str = "",
    ) -> dict[str, Any]:
        schema_json = json.dumps(output_schema.model_json_schema(), indent=2)
        structured_system = (
            f"{system_prompt}\n\n"
            f"You MUST respond with valid JSON matching this schema:\n{schema_json}\n"
            "Do NOT include any text outside the JSON object."
        )
        response = await self.generate(messages, settings, system_prompt=structured_system)
        text = response.content.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1]) if len(lines) > 2 else text
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            logger.warning("Failed to parse structured output from %s, returning raw text", self.provider_name)
            return {"raw_text": text, "_parse_error": True}

    async def health_check(self) -> bool:
        try:
            response = await self.generate(
                [LLMMessage(role="user", content="Say OK")],
                LLMSettings(max_tokens=10),
            )
            return bool(response.content)
        except Exception as e:
            logger.error("Health check failed for %s: %s", self.provider_name, e)
            return False
