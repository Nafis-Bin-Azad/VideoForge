from __future__ import annotations

import logging

from video_forge.providers.llm.base import LLMMessage, LLMProvider, LLMResponse, LLMSettings

logger = logging.getLogger(__name__)

# ── Local model: qwen3:14b via Ollama ────────────────────────────────────────
#
# INSTALL Ollama (once):
#   Windows : https://ollama.com/download  (installer, adds `ollama` to PATH)
#   Linux   : curl -fsSL https://ollama.com/install.sh | sh
#
# PULL the model (one-time download ~9 GB):
#   ollama pull qwen3:14b
#
# RUN a quick interactive chat to verify it works:
#   ollama run qwen3:14b
#   >>> Hello! What can you do?
#   (type /bye to exit)
#
# TEST via the REST API (Ollama must be running — `ollama serve`):
#   curl http://localhost:11434/api/generate -d "{\"model\":\"qwen3:14b\",\"prompt\":\"Say hello\",\"stream\":false}"
#
# LIST installed models:
#   ollama list
#
# The OllamaProvider auto-detects any installed model at runtime, so if qwen3:14b
# is not found it falls back to whatever is installed first in `ollama list`.
# ─────────────────────────────────────────────────────────────────────────────

QWEN3_DEFAULT_MODEL = "qwen3:14b"

# Qwen3 recommended parameters (per official docs):
# Non-thinking mode: temperature 0.7, top_p 0.8, top_k 20
# Thinking mode: temperature 0.6, top_p 0.95, top_k 20
QWEN3_OPTIONS: dict[str, float | int] = {
    "top_k": 20,
    "min_p": 0,
}


class OllamaProvider(LLMProvider):
    def __init__(self, host: str = "http://localhost:11434"):
        super().__init__()
        self.host = host
        self._resolved_model: str | None = None

    @property
    def provider_name(self) -> str:
        return "Ollama"

    @property
    def default_model(self) -> str:
        if self._resolved_model:
            return self._resolved_model
        return QWEN3_DEFAULT_MODEL

    def _get_client(self):
        import ollama
        return ollama.AsyncClient(host=self.host)

    def _is_qwen3(self, model: str) -> bool:
        return "qwen3" in model.lower()

    async def _resolve_model(self, requested: str) -> str:
        """Return the requested model if available, otherwise fall back to any installed model."""
        if self._resolved_model:
            return self._resolved_model
        try:
            import ollama
            client = ollama.Client(host=self.host)
            models = client.list()
            installed = [m.get("name", "") or m.get("model", "") for m in models.get("models", [])]
            if requested in installed:
                self._resolved_model = requested
                return requested
            if installed:
                fallback = installed[0]
                logger.warning(
                    "Ollama model %r not found; falling back to installed model %r",
                    requested,
                    fallback,
                )
                self._resolved_model = fallback
                return fallback
        except Exception as exc:
            logger.warning("Failed to probe Ollama models: %s", exc)
        return requested

    async def generate(
        self,
        messages: list[LLMMessage],
        settings: LLMSettings,
        system_prompt: str = "",
    ) -> LLMResponse:
        client = self._get_client()
        model = await self._resolve_model(settings.model or self.default_model)
        is_qwen3 = self._is_qwen3(model)

        api_messages: list[dict] = []
        if system_prompt:
            content = system_prompt
            if is_qwen3:
                content = "/no_think\n" + content
            api_messages.append({"role": "system", "content": content})
        for m in messages:
            api_messages.append({"role": m.role, "content": m.content})

        options: dict = {}
        if is_qwen3:
            options.update(QWEN3_OPTIONS)
            options["temperature"] = settings.temperature if settings.temperature is not None else 0.7
            options["top_p"] = settings.top_p if settings.top_p < 1.0 else 0.8
        else:
            if settings.temperature is not None:
                options["temperature"] = settings.temperature
            if settings.top_p < 1.0:
                options["top_p"] = settings.top_p

        if settings.max_tokens:
            options["num_predict"] = settings.max_tokens

        chat_kwargs: dict = {"model": model, "messages": api_messages, "options": options}
        if settings.json_mode:
            chat_kwargs["format"] = "json"

        response = await client.chat(**chat_kwargs)

        raw_content = response["message"]["content"]
        if is_qwen3:
            raw_content = self._strip_think_tags(raw_content)

        usage = {}
        if response.get("prompt_eval_count") is not None:
            usage["input_tokens"] = response.get("prompt_eval_count", 0)
            usage["output_tokens"] = response.get("eval_count", 0)

        return LLMResponse(
            content=raw_content,
            model=model,
            usage=usage,
            finish_reason=response.get("done_reason", "stop"),
        )

    @staticmethod
    def _strip_think_tags(text: str) -> str:
        """Remove <think>...</think> blocks that Qwen3 may emit even in /no_think mode."""
        while "<think>" in text:
            start = text.find("<think>")
            end = text.find("</think>")
            if end == -1:
                text = text[:start]
                break
            text = text[:start] + text[end + len("</think>"):]
        return text.strip()
