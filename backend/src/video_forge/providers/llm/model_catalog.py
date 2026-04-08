from __future__ import annotations

from collections.abc import Iterable

from video_forge.core.enums import LLMProviderType

# GPT-5.4 is the default frontier model for VideoForge because planning, story generation,
# prompt refinement, review, and retry diagnosis should bias toward quality over latency.
LATEST_FRONTIER_MODEL = "gpt-5.4"

# Default model per active provider.
PROVIDER_DEFAULT_MODELS: dict[str, str] = {
    LLMProviderType.CODEX.value: LATEST_FRONTIER_MODEL,
    LLMProviderType.OLLAMA.value: "qwen3:14b",
}

BASE_PROVIDER_MODELS: dict[str, list[dict[str, object]]] = {
    LLMProviderType.CODEX.value: [
        {
            "id": "gpt-5.4-mini",
            "label": "GPT-5.4 Mini",
            "tier": "fast",
            "description": "Default. Lowest latency GPT-5.4 variant — best for most pipeline roles.",
            "recommended": True,
        },
        {
            "id": "gpt-5.4",
            "label": "GPT-5.4",
            "tier": "quality",
            "description": "Full GPT-5.4. Use for writer/planner roles when output quality matters more than speed.",
        },
        {
            "id": "gpt-5.4-nano",
            "label": "GPT-5.4 Nano",
            "tier": "cheap",
            "description": "Lowest-cost option. Use for metadata/summarizer utility roles.",
        },
    ],
    # Ollama models are dynamic — populated at runtime from installed models.
    # get_provider_model_options builds the list from installed_models at call time.
    LLMProviderType.OLLAMA.value: [],
}


def _provider_key(provider: str | LLMProviderType) -> str:
    if isinstance(provider, LLMProviderType):
        return provider.value
    return str(provider).strip().lower()


def get_provider_default_model(provider: str | LLMProviderType) -> str:
    return PROVIDER_DEFAULT_MODELS.get(_provider_key(provider), "")


def get_provider_model_options(
    provider: str | LLMProviderType,
    *,
    installed_models: Iterable[str] | None = None,
    suggested_models: Iterable[dict[str, object]] | None = None,
    configured_models: Iterable[str] | None = None,
) -> list[dict[str, object]]:
    provider_key = _provider_key(provider)
    options = [dict(option) for option in BASE_PROVIDER_MODELS.get(provider_key, [])]

    if provider_key == LLMProviderType.OLLAMA.value:
        default_model = get_provider_default_model(provider_key)
        installed_model_list = [
            str(model_id).strip()
            for model_id in (installed_models or [])
            if str(model_id).strip()
        ]
        installed_model_set = set(installed_model_list)
        seen_ids: set[str] = set()
        options = []

        for suggested in suggested_models or []:
            suggested_id = str(suggested.get("id", "")).strip()
            if not suggested_id or suggested_id in seen_ids:
                continue
            seen_ids.add(suggested_id)
            option = dict(suggested)
            option.setdefault("label", suggested_id)
            option["installed"] = suggested_id in installed_model_set
            options.append(option)

        for model_id in [default_model, *installed_model_list]:
            normalized = str(model_id).strip()
            if not normalized or normalized in seen_ids:
                continue
            seen_ids.add(normalized)
            options.append({
                "id": normalized,
                "label": f"{normalized}{' (recommended)' if normalized == default_model else ''}",
                "tier": "local",
                "description": "Installed Ollama model." if normalized != default_model else "Recommended local default.",
                "recommended": normalized == default_model,
                "installed": normalized in installed_model_set,
            })

    for model_id in configured_models or []:
        _ensure_model_option(options, str(model_id))

    default_model = get_provider_default_model(provider_key)
    if default_model:
        _ensure_model_option(options, default_model, preferred=True)

    return options


def get_provider_model_catalog(
    *,
    installed_ollama_models: Iterable[str] | None = None,
    suggested_ollama_models: Iterable[dict[str, object]] | None = None,
    configured_models_by_provider: dict[str, Iterable[str]] | None = None,
    providers: Iterable[str] | None = None,
) -> dict[str, list[dict[str, object]]]:
    provider_keys = list(providers or PROVIDER_DEFAULT_MODELS.keys())
    configured = configured_models_by_provider or {}
    return {
        provider_key: get_provider_model_options(
            provider_key,
            installed_models=installed_ollama_models if provider_key == LLMProviderType.OLLAMA.value else None,
            suggested_models=suggested_ollama_models if provider_key == LLMProviderType.OLLAMA.value else None,
            configured_models=configured.get(provider_key, []),
        )
        for provider_key in provider_keys
    }


def _ensure_model_option(
    options: list[dict[str, object]],
    model_id: str,
    *,
    preferred: bool = False,
) -> None:
    normalized_model = model_id.strip()
    if not normalized_model:
        return

    for option in options:
        if option.get("id") == normalized_model:
            if preferred:
                option["recommended"] = True
            return

    extra_option = {
        "id": normalized_model,
        "label": f"{normalized_model} (custom)",
        "tier": "custom",
        "description": "Saved in configuration but not in the built-in catalog.",
        "legacy": True,
    }
    if preferred:
        extra_option["recommended"] = True
    options.insert(0, extra_option)
