from __future__ import annotations

import json
import logging
from pathlib import Path

from video_forge.core.enums import LLMProviderType
from video_forge.providers.llm.base import LLMMessage, LLMProvider, LLMResponse, LLMSettings
from video_forge.providers.llm.model_catalog import (
    get_provider_default_model,
    get_provider_model_options,
)

logger = logging.getLogger(__name__)

CODEX_AUTH_PATH = Path.home() / ".codex-auth" / "auth.json"
# Latest ChatGPT models via codex-auth (ChatGPT Plus/Pro subscription).
# gpt-4o and gpt-4.1 are the most capable current models. o4-mini is the fast option.
# gpt-5.2 kept as legacy fallback — confirmed working as of March 2026.
CODEX_DEFAULT_MODEL = get_provider_default_model(LLMProviderType.CODEX)
CODEX_COMPATIBLE_MODELS = {
    str(option["id"])
    for option in get_provider_model_options(LLMProviderType.CODEX)
}
CODEX_COMPATIBLE_MODELS.update({
    "gpt-5.3-codex-spark",
    "gpt-5.2-2025-12-11",
})


class CodexProvider(LLMProvider):
    """LLM provider using ChatGPT/Codex subscription via codex-auth.

    Authenticates through browser-based OAuth so users can leverage their
    ChatGPT Plus/Pro subscription instead of paying for separate API keys.
    Tokens are cached in ~/.codex-auth/auth.json and refreshed automatically.
    """

    def __init__(self) -> None:
        super().__init__()
        self._client = None
        self._patched = False

    @property
    def provider_name(self) -> str:
        return "Codex (ChatGPT Subscription)"

    @property
    def default_model(self) -> str:
        return CODEX_DEFAULT_MODEL

    @staticmethod
    def is_authenticated() -> bool:
        return CODEX_AUTH_PATH.exists()

    @staticmethod
    def trigger_auth() -> str:
        """Trigger the browser-based OAuth flow.

        Returns a status message.  The actual browser window is opened by the
        codex_auth library on the *first* API call if no cached token exists.
        Calling this explicitly forces the flow up-front.
        """
        try:
            from codex_auth import CodexClient
            _client = CodexClient()
            return "authenticated"
        except ImportError:
            return "codex-auth package not installed – run: pip install codex-auth"
        except Exception as exc:
            logger.error("Codex auth failed: %s", exc)
            return f"auth_error: {exc}"

    def _get_client(self):
        try:
            from codex_auth import AsyncCodexClient
            if self._client is None:
                self._client = AsyncCodexClient()
            return self._client
        except ImportError:
            raise RuntimeError(
                "codex-auth package is required for ChatGPT subscription access. "
                "Install it with: pip install codex-auth"
            )

    async def generate(
        self,
        messages: list[LLMMessage],
        settings: LLMSettings,
        system_prompt: str = "",
    ) -> LLMResponse:
        client = self._get_client()

        model = settings.model or CODEX_DEFAULT_MODEL
        if model not in CODEX_COMPATIBLE_MODELS:
            logger.warning(
                "Model '%s' is not Codex-compatible, substituting '%s'",
                model, CODEX_DEFAULT_MODEL,
            )
            model = CODEX_DEFAULT_MODEL

        user_parts: list[str] = []
        for m in messages:
            if m.role == "user":
                user_parts.append(m.content)
            else:
                user_parts.append(f"[{m.role}]: {m.content}")
        combined_input = "\n\n".join(user_parts)

        logger.info("[CODEX-REQ] model=%s, input_len=%d, has_instructions=%s", model, len(combined_input), bool(system_prompt))
        logger.debug("[CODEX-REQ] instructions: %.500s", system_prompt)
        logger.debug("[CODEX-REQ] input: %.500s", combined_input)

        kwargs: dict = {
            "model": model,
            "input": combined_input,
        }
        if system_prompt:
            kwargs["instructions"] = system_prompt

        response = await client.responses.create(**kwargs)

        content = getattr(response, "output_text", "") or ""
        status = getattr(response, "status", "unknown")
        resp_model = getattr(response, "model", model)

        # output_text can be empty when the model emits reasoning/tool-call items
        # instead of a plain text block.  Walk the output list and collect text.
        if not content:
            output_items = getattr(response, "output", None) or []
            text_parts: list[str] = []
            for item in output_items:
                # Each item may be an object with a type + text, or a dict.
                item_type = (
                    item.get("type") if isinstance(item, dict)
                    else getattr(item, "type", "")
                ) or ""
                if item_type == "message":
                    # Nested content list inside a message item
                    content_list = (
                        item.get("content") if isinstance(item, dict)
                        else getattr(item, "content", None)
                    ) or []
                    for part in content_list:
                        part_type = (
                            part.get("type") if isinstance(part, dict)
                            else getattr(part, "type", "")
                        ) or ""
                        if part_type in ("output_text", "text"):
                            text = (
                                part.get("text") if isinstance(part, dict)
                                else getattr(part, "text", "")
                            ) or ""
                            if text:
                                text_parts.append(text)
                elif item_type in ("output_text", "text"):
                    text = (
                        item.get("text") if isinstance(item, dict)
                        else getattr(item, "text", "")
                    ) or ""
                    if text:
                        text_parts.append(text)
            if text_parts:
                content = "\n".join(text_parts)
                logger.debug("[CODEX-RES] Recovered %d chars from output items", len(content))

        usage: dict = {}
        if response.usage:
            usage = {
                "input_tokens": getattr(response.usage, "input_tokens", 0) or 0,
                "output_tokens": getattr(response.usage, "output_tokens", 0) or 0,
            }

        logger.info(
            "[CODEX-RES] model=%s, content_len=%d, status=%s, tokens_in=%s, tokens_out=%s",
            resp_model, len(content), status,
            usage.get("input_tokens", "?"), usage.get("output_tokens", "?"),
        )
        if not content:
            logger.warning(
                "Codex returned empty output_text (status=%r, model=%s). "
                "output items: %s",
                status, model,
                [getattr(i, "type", type(i).__name__) for i in (getattr(response, "output", None) or [])],
            )
        logger.debug("[CODEX-RES] content preview: %.500s", content)

        return LLMResponse(
            content=content,
            model=resp_model,
            usage=usage,
            finish_reason="stop" if status == "completed" else status,
        )

    async def health_check(self) -> bool:
        if not self.is_authenticated():
            logger.info("Codex: no cached auth token found")
            return False
        try:
            return await super().health_check()
        except Exception as e:
            logger.error("Codex health check failed: %s", e)
            return False

    @staticmethod
    def available_models() -> list[dict[str, object]]:
        return get_provider_model_options(LLMProviderType.CODEX)
