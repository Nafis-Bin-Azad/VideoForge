from __future__ import annotations

import logging
from typing import Any

from video_forge.config import LLMRoleConfig, get_settings
from video_forge.core.enums import LLMProviderType, ModelRole
from video_forge.providers.llm.base import LLMProvider, LLMSettings

logger = logging.getLogger(__name__)

# Preferred fallback order when the configured provider is unavailable.
# Codex (ChatGPT subscription, no extra cost) → Ollama (local, always free).
# To add a cloud provider back: append its LLMProviderType entry here and
# add a _register_<name> helper at the bottom of this file.
FALLBACK_ORDER = [
    LLMProviderType.CODEX,
    LLMProviderType.OLLAMA,
]


class LLMRegistry:
    def __init__(self):
        self._providers: dict[LLMProviderType, LLMProvider] = {}
        self._role_configs: dict[str, LLMRoleConfig] = {}

    def register_provider(self, provider_type: LLMProviderType, provider: LLMProvider) -> None:
        self._providers[provider_type] = provider
        logger.debug("Registered LLM provider: %s (%s)", provider_type.value, provider.provider_name)

    def unregister_provider(self, provider_type: LLMProviderType) -> None:
        self._providers.pop(provider_type, None)

    def set_role_config(self, role: str, config: LLMRoleConfig) -> None:
        self._role_configs[role] = config

    def has_role(self, role: str) -> bool:
        return role in self._role_configs

    def _get_role_config(self, role: str | ModelRole) -> tuple[str, LLMRoleConfig]:
        role_key = role.value if isinstance(role, ModelRole) else role
        config = self._role_configs.get(role_key)
        if config is None:
            raise ValueError(f"No LLM configuration for role: {role_key}")
        return role_key, config

    def _resolve_provider_for_role(
        self,
        config: LLMRoleConfig,
    ) -> tuple[LLMProviderType, LLMProvider, LLMSettings, bool]:
        provider_type = config.provider
        provider = self._providers.get(provider_type)
        is_fallback = False
        if provider is None:
            provider_type, provider = self._find_fallback(provider_type)
            is_fallback = True
            if provider is None:
                raise ValueError(
                    f"Provider '{config.provider.value}' not registered and no fallback available. "
                    f"Available: {[p.value for p in self._providers]}"
                )

        if is_fallback and provider.default_model:
            model = provider.default_model
        else:
            model = config.model

        settings = LLMSettings(
            model=model,
            temperature=config.temperature,
            max_tokens=config.max_tokens,
        )
        return provider_type, provider, settings, is_fallback

    def get_provider_for_role(self, role: str | ModelRole) -> tuple[LLMProvider, LLMSettings]:
        _role_key, config = self._get_role_config(role)
        _provider_type, provider, settings, _is_fallback = self._resolve_provider_for_role(config)
        return provider, settings

    def _runtime_fallback_candidates(self, preferred: LLMProviderType) -> list[LLMProviderType]:
        if preferred == LLMProviderType.CODEX:
            return [LLMProviderType.OLLAMA]
        return [pt for pt in FALLBACK_ORDER if pt != preferred]

    def _find_fallback(self, preferred: LLMProviderType) -> tuple[LLMProviderType, LLMProvider | None]:
        for pt in self._runtime_fallback_candidates(preferred):
            if pt in self._providers:
                logger.warning(
                    "Provider '%s' unavailable, falling back to '%s'",
                    preferred.value, pt.value,
                )
                return pt, self._providers[pt]
        return preferred, None

    async def generate_for_role(
        self,
        role: str | ModelRole,
        messages: list[Any],
        *,
        system_prompt: str = "",
        job_id: str = "",
        json_mode: bool = False,
    ) -> tuple[Any, dict[str, Any]]:
        role_key, config = self._get_role_config(role)
        resolved_provider_type, provider, settings, config_fallback = self._resolve_provider_for_role(config)
        if json_mode:
            settings = settings.model_copy(update={"json_mode": True})
        meta = {
            "role": role_key,
            "preferred_provider": config.provider.value,
            "preferred_model": config.model,
            "actual_provider": resolved_provider_type.value,
            "actual_model": settings.model,
            "fallback_used": config_fallback,
            "fallback_reason": "provider_unregistered" if config_fallback else "",
            "degraded": config_fallback,
        }
        try:
            response = await provider.generate(messages, settings, system_prompt=system_prompt)
            meta["actual_model"] = getattr(response, "model", "") or settings.model
            content = getattr(response, "content", "") or ""
            if not content.strip():
                # Primary provider returned empty content — treat this as a soft
                # failure and attempt the fallback provider so callers always get
                # a meaningful response.
                raise ValueError(f"Provider '{resolved_provider_type.value}' returned empty content")
            await self._emit_generation(job_id, meta, messages, system_prompt, response, fallback_used=meta["fallback_used"])
            return response, meta
        except Exception as exc:
            fallback_reason = f"provider_error:{type(exc).__name__}"
            fallback_provider_type, fallback_provider = self._find_fallback(config.provider)
            if fallback_provider is None or fallback_provider_type == resolved_provider_type:
                raise

            fallback_settings = settings.model_copy(
                update={"model": fallback_provider.default_model or settings.model, "json_mode": json_mode}
            )
            logger.warning(
                "Role '%s' failed on provider '%s' (%s); retrying with '%s'",
                role_key,
                resolved_provider_type.value,
                exc,
                fallback_provider_type.value,
            )
            response = await fallback_provider.generate(
                messages,
                fallback_settings,
                system_prompt=system_prompt,
            )
            meta.update({
                "actual_provider": fallback_provider_type.value,
                "actual_model": getattr(response, "model", "") or fallback_settings.model,
                "fallback_used": True,
                "fallback_reason": fallback_reason,
                "degraded": True,
            })
            await self._emit_generation(job_id, meta, messages, system_prompt, response, fallback_used=True)
            return response, meta

    @staticmethod
    async def _emit_generation(
        job_id: str,
        meta: dict[str, Any],
        messages: list[Any],
        system_prompt: str,
        response: Any,
        *,
        fallback_used: bool,
    ) -> None:
        if not job_id:
            return
        try:
            from video_forge.jobs.event_bus import get_event_bus
            input_msgs = [
                {"role": getattr(m, "role", "user"), "content": getattr(m, "content", str(m))}
                for m in messages
            ]
            usage: dict[str, int] = {}
            raw_usage = getattr(response, "usage", None)
            if isinstance(raw_usage, dict):
                usage = {k: int(v) for k, v in raw_usage.items() if isinstance(v, (int, float))}
            await get_event_bus().emit_llm_generation(
                job_id,
                role=meta.get("role", ""),
                model=meta.get("actual_model", ""),
                provider=meta.get("actual_provider", ""),
                system_prompt=system_prompt,
                input_messages=input_msgs,
                output=getattr(response, "content", ""),
                fallback_used=fallback_used,
                usage=usage,
            )
        except Exception as emit_exc:
            logger.debug("LLM generation event emit failed: %s", emit_exc)

    def get_provider(self, provider_type: LLMProviderType) -> LLMProvider:
        provider = self._providers.get(provider_type)
        if provider is None:
            raise ValueError(f"Provider '{provider_type.value}' not registered")
        return provider

    @property
    def available_providers(self) -> list[str]:
        return [p.value for p in self._providers]

    @property
    def configured_roles(self) -> list[str]:
        return list(self._role_configs.keys())

    @property
    def providers_map(self) -> dict[str, LLMProvider]:
        return {k.value: v for k, v in self._providers.items()}


_registry: LLMRegistry | None = None


def get_llm_registry() -> LLMRegistry:
    global _registry
    if _registry is None:
        _registry = LLMRegistry()
    return _registry


def reset_llm_registry() -> None:
    global _registry
    _registry = None


async def init_llm_registry() -> LLMRegistry:
    registry = get_llm_registry()
    settings = get_settings()

    # Active providers: Codex (ChatGPT subscription) + Ollama (local).
    # To add a new provider, create providers/llm/<name>.py implementing
    # LLMProvider, add its LLMProviderType enum value, and call
    # registry.register_provider(LLMProviderType.<NAME>, <Provider>()) here.
    _register_codex(registry)
    _register_ollama(registry)

    for role_name, role_config in settings.llm.roles.items():
        registry.set_role_config(role_name, role_config)

    logger.debug(
        "LLM registry initialized. Providers: %s, Roles: %s",
        registry.available_providers,
        registry.configured_roles,
    )
    return registry


def _register_codex(registry: LLMRegistry) -> None:
    try:
        from video_forge.providers.llm.codex_provider import CodexProvider
        if CodexProvider.is_authenticated():
            registry.register_provider(LLMProviderType.CODEX, CodexProvider())
        else:
            logger.debug("Codex: no cached auth – skipping (use /api/setup/codex-auth to log in)")
    except Exception as exc:
        logger.debug("Codex provider not available: %s", exc)


def _register_ollama(registry: LLMRegistry) -> None:
    try:
        from video_forge.providers.llm.ollama import OllamaProvider
        registry.register_provider(LLMProviderType.OLLAMA, OllamaProvider())
    except Exception as exc:
        logger.warning("Ollama provider registration failed: %s", exc)
