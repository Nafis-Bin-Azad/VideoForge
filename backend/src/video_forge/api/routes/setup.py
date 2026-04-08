from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.api.deps import get_session
from video_forge.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter()


class ApiKeyUpdate(BaseModel):
    key_name: str
    value: str


class WanGPPathUpdate(BaseModel):
    path: str


class SettingsUpdate(BaseModel):
    updates: dict


class PromptImprovementRequest(BaseModel):
    text: str
    input_type: str = "prompt"


class SceneEngineBootstrapRequest(BaseModel):
    overwrite: bool = False


class WanGPModelSelectionUpdate(BaseModel):
    image_model_type: str | None = None
    video_model_type: str | None = None


# ── Dependency status ────────────────────────────────────────────────

@router.get("/dependencies")
async def check_dependencies():
    from video_forge.services.dependency_manager import get_dependency_manager
    mgr = get_dependency_manager()
    results = await mgr.check_all()
    return {k: v.to_dict() for k, v in results.items()}


@router.get("/dependencies/{name}")
async def check_single_dependency(name: str):
    from video_forge.services.dependency_manager import get_dependency_manager
    mgr = get_dependency_manager()
    all_deps = await mgr.check_all()
    dep = all_deps.get(name)
    if dep is None:
        raise HTTPException(404, f"Unknown dependency: {name}")
    return dep.to_dict()


@router.get("/scene-engine/status")
async def scene_engine_status(session: AsyncSession = Depends(get_session)):
    from video_forge.assets.character_manager import CharacterManager
    from video_forge.services.dependency_manager import get_dependency_manager
    from video_forge.services.wangp_service import get_wangp_service

    settings = get_settings()
    dep_mgr = get_dependency_manager()
    wangp = get_wangp_service()
    char_mgr = CharacterManager()
    builtins = await char_mgr.list_builtins(session)
    codex_dep = await dep_mgr.check_codex_auth()
    wangp_dep = await dep_mgr.check_wangp()
    image_dep = await dep_mgr.check_wan_models()
    ltx_dep = await dep_mgr.check_ltx_models()
    inventory = wangp.list_models()

    image_models = inventory.get("image_models", [])
    video_models = inventory.get("video_models", [])

    return {
        "built_in_characters": len(builtins),
        "built_in_characters_ready": len(builtins) >= 5,
        "codex": codex_dep.to_dict(),
        "generation_engine": {
            "name": "Wan2GP",
            "disclosure": settings.wangp.disclosure,
            "status": wangp_dep.to_dict(),
            "headless_boot": settings.wangp.headless_boot,
            "install_path": settings.wangp.install_path,
            "config_path": settings.wangp.config_path,
        },
        "image_model": {
            "recommended": "z_image_control2_1",
            "configured": settings.wangp.image_model_type,
            "status": image_dep.to_dict(),
        },
        "lora_base_model": {
            "recommended": "animagine-xl-4.0-zero.safetensors",
            "configured": "animagine-xl-4.0-zero.safetensors",
        },
        "video_backend": {
            "recommended": "ltx23",
            "configured": "ltx23",
            "ltx_status": ltx_dep.to_dict(),
        },
        "video_model": {
            "recommended": "ltx2_22B_distilled_gguf_q8_0",
            "configured": settings.wangp.video_model_type,
            "status": ltx_dep.to_dict(),
        },
        "wangp": wangp_dep.to_dict(),
        "wangp_models": {
            "selected": inventory.get("selected", {}),
            "image_models": image_models,
            "video_models": video_models,
            "downloaded_image_models": [model for model in image_models if model.get("installed")],
            "downloaded_video_models": [model for model in video_models if model.get("installed")],
        },
        "system_ready": (
            codex_dep.status.value in {"ok", "running"}
            and wangp_dep.status.value in {"ok", "running", "found_stopped"}
            and image_dep.status.value == "ok"
            and ltx_dep.status.value == "ok"
        ),
    }


@router.post("/scene-engine/bootstrap")
async def bootstrap_scene_engine_assets(
    body: SceneEngineBootstrapRequest,
    session: AsyncSession = Depends(get_session),
):
    from video_forge.assets.character_manager import CharacterManager

    char_mgr = CharacterManager()
    result = await char_mgr.bootstrap_defaults(session, overwrite=body.overwrite)
    return {
        "status": "bootstrapped",
        "created": result["created"],
        "updated": result["updated"],
        "skipped": result["skipped"],
        "characters": [
            {
                "character_id": card.character_id,
                "name": card.name,
                "builtin_slug": card.builtin_slug,
                "images": len(card.images),
            }
            for card in result["characters"]
        ],
    }


# ── API key management ───────────────────────────────────────────────

ENV_KEY_MAP = {
    "anthropic": "ATF_ANTHROPIC_API_KEY",
    "openai": "ATF_OPENAI_API_KEY",
    "google": "ATF_GOOGLE_API_KEY",
    "tavily": "ATF_TAVILY_API_KEY",
    "news_api": "ATF_NEWS_API_KEY",
    "youtube": "ATF_YOUTUBE_API_KEY",
}


@router.post("/api-key")
async def save_api_key(body: ApiKeyUpdate):
    env_var = ENV_KEY_MAP.get(body.key_name)
    if not env_var:
        raise HTTPException(400, f"Unknown key name: {body.key_name}. Valid: {list(ENV_KEY_MAP.keys())}")

    _update_env_file({env_var: body.value})

    os.environ[env_var] = body.value

    from video_forge.config import reset_settings
    reset_settings()

    return {"status": "saved", "key_name": body.key_name, "env_var": env_var}


@router.delete("/api-key/{key_name}")
async def delete_api_key(key_name: str):
    env_var = ENV_KEY_MAP.get(key_name)
    if not env_var:
        raise HTTPException(400, f"Unknown key name: {key_name}")

    _update_env_file({env_var: ""})
    os.environ.pop(env_var, None)

    from video_forge.config import reset_settings
    reset_settings()

    return {"status": "removed", "key_name": key_name}


@router.get("/api-keys")
async def list_api_keys():
    result = {}
    for name, env_var in ENV_KEY_MAP.items():
        val = os.environ.get(env_var, "")
        result[name] = {
            "configured": bool(val),
            "env_var": env_var,
            "masked": f"{val[:4]}...{val[-4:]}" if len(val) > 8 else ("****" if val else ""),
        }
    return result


# ── Codex / ChatGPT auth ────────────────────────────────────────────

@router.post("/codex-auth")
async def trigger_codex_auth():
    try:
        from video_forge.providers.llm.codex_provider import CodexProvider
        status = CodexProvider.trigger_auth()
        if status == "authenticated":
            from video_forge.providers.llm.registry import get_llm_registry
            registry = get_llm_registry()
            from video_forge.core.enums import LLMProviderType
            if LLMProviderType.CODEX not in registry.providers_map:
                registry.register_provider(LLMProviderType.CODEX, CodexProvider())
        return {"status": status}
    except ImportError:
        raise HTTPException(400, "codex-auth package not installed. Run: pip install codex-auth")


@router.get("/codex-status")
async def codex_status():
    try:
        from video_forge.providers.llm.codex_provider import CodexProvider, CODEX_AUTH_PATH
        return {
            "package_installed": True,
            "authenticated": CodexProvider.is_authenticated(),
            "auth_path": str(CODEX_AUTH_PATH),
            "default_model": CodexProvider().default_model,
            "available_models": CodexProvider.available_models(),
        }
    except ImportError:
        return {"package_installed": False, "authenticated": False}


# ── Ollama model management ─────────────────────────────────────────

@router.post("/wangp/set-path")
async def wangp_set_path(body: WanGPPathUpdate):
    from video_forge.config import reset_settings
    from video_forge.services.wangp_service import get_wangp_service

    path = Path(body.path).expanduser()
    if not path.is_dir():
        raise HTTPException(400, f"Path does not exist: {body.path}")

    service = get_wangp_service()
    resolved = path.resolve()
    if not service.is_valid_install(resolved):
        raise HTTPException(400, f"Not a valid Wan2GP install folder: {body.path}")

    try:
        service.stop_headless()
    except Exception:
        pass

    _update_env_file({"ATF_WANGP__INSTALL_PATH": str(resolved)})
    os.environ["ATF_WANGP__INSTALL_PATH"] = str(resolved)
    reset_settings()
    return {"status": "saved", "path": str(resolved)}


@router.post("/wangp/detect")
async def wangp_detect():
    from video_forge.services.dependency_manager import get_dependency_manager
    from video_forge.services.wangp_service import get_wangp_service

    mgr = get_dependency_manager()
    info = await mgr.check_wangp()
    payload = info.to_dict()
    payload.update(payload.get("extras", {}))
    payload["models"] = get_wangp_service().list_models()
    return payload


@router.post("/wangp/boot")
async def wangp_boot():
    from video_forge.services.wangp_service import get_wangp_service

    try:
        return get_wangp_service().boot_headless()
    except Exception as exc:
        raise HTTPException(502, f"Failed to boot Wan2GP headless runtime: {exc}")


@router.post("/wangp/stop")
async def wangp_stop():
    from video_forge.services.wangp_service import get_wangp_service

    return get_wangp_service().stop_headless()


@router.get("/wangp/status")
async def wangp_status():
    from video_forge.services.wangp_service import get_wangp_service

    service = get_wangp_service()
    status = service.get_status()
    status["models"] = service.list_models()
    return status


@router.get("/wangp/models")
async def wangp_models(force_refresh: bool = False):
    from video_forge.services.wangp_service import get_wangp_service

    return get_wangp_service().list_models(force_refresh=force_refresh)


@router.post("/wangp/models/select")
async def wangp_select_models(body: WanGPModelSelectionUpdate):
    from video_forge.config import reset_settings
    from video_forge.services.wangp_service import get_wangp_service

    service = get_wangp_service()
    inventory = service.list_models(force_refresh=True)
    known_models = {
        model["model_type"]: model
        for model in inventory.get("all_models", [])
    }

    updates: dict[str, str] = {}
    if body.image_model_type is not None:
        if body.image_model_type not in known_models:
            raise HTTPException(404, f"Unknown Wan2GP image model: {body.image_model_type}")
        updates["ATF_WANGP__IMAGE_MODEL_TYPE"] = body.image_model_type
        os.environ["ATF_WANGP__IMAGE_MODEL_TYPE"] = body.image_model_type
    if body.video_model_type is not None:
        if body.video_model_type not in known_models:
            raise HTTPException(404, f"Unknown Wan2GP video model: {body.video_model_type}")
        updates["ATF_WANGP__VIDEO_MODEL_TYPE"] = body.video_model_type
        os.environ["ATF_WANGP__VIDEO_MODEL_TYPE"] = body.video_model_type
    if not updates:
        raise HTTPException(400, "Provide image_model_type and/or video_model_type")

    _update_env_file(updates)
    reset_settings()
    return {
        "status": "saved",
        "selected": get_wangp_service().list_models(force_refresh=True).get("selected", {}),
    }


# ── Wan2GP runtime management ───────────────────────────────────────

# ── FFmpeg ───────────────────────────────────────────────────────────

@router.get("/ffmpeg/status")
async def ffmpeg_status():
    from video_forge.services.dependency_manager import get_dependency_manager
    mgr = get_dependency_manager()
    info = await mgr.check_ffmpeg()
    return info.to_dict()


# ── Prompt improvement ───────────────────────────────────────────────

@router.post("/prompt/review")
async def review_prompt(body: PromptImprovementRequest):
    from video_forge.services.prompt_improver import get_prompt_improver
    improver = get_prompt_improver()
    result = await improver.review(body.text)
    return result


@router.post("/prompt/improve")
async def improve_prompt(body: PromptImprovementRequest):
    from video_forge.services.prompt_improver import get_prompt_improver
    improver = get_prompt_improver()
    result = await improver.improve(body.text, input_type=body.input_type)
    return result.to_dict()


# ── Settings persistence ────────────────────────────────────────────

@router.patch("/settings")
async def update_settings(body: SettingsUpdate):
    env_updates = {}
    for key, value in body.updates.items():
        env_key = f"ATF_{key.upper()}"
        env_updates[env_key] = str(value)
        os.environ[env_key] = str(value)

    _update_env_file(env_updates)

    from video_forge.config import reset_settings
    reset_settings()

    return {"status": "saved", "updated_keys": list(body.updates.keys())}


@router.get("/settings/writable")
async def get_writable_settings():
    s = get_settings()
    return {
        "performance_profile": s.performance_profile.value,
        "wangp_install_path": s.wangp.install_path,
        "wangp_config_path": s.wangp.config_path,
        "wangp_headless_boot": s.wangp.headless_boot,
        "wangp_image_model_type": s.wangp.image_model_type,
        "wangp_video_model_type": s.wangp.video_model_type,
        "wangp_cli_args": list(s.wangp.cli_args),
        "prompt_improvement_mode": s.prompt_improvement_mode,
        "debug": s.debug,
    }


# ── LLM provider info ───────────────────────────────────────────────

@router.get("/llm/providers")
async def llm_provider_status():
    from video_forge.providers.llm.registry import get_llm_registry
    registry = get_llm_registry()
    providers = [provider for provider in registry.available_providers if provider == "codex"]
    roles = {}
    for role_name in registry.configured_roles:
        cfg = registry._role_configs.get(role_name)
        if cfg:
            roles[role_name] = {
                "provider": cfg.provider.value,
                "model": cfg.model,
                "temperature": cfg.temperature,
                "max_tokens": cfg.max_tokens,
                "provider_available": cfg.provider.value in providers,
            }
    return {"available_providers": providers, "roles": roles}


@router.post("/llm/reinit")
async def reinit_llm():
    from video_forge.providers.llm.registry import reset_llm_registry, init_llm_registry
    reset_llm_registry()
    registry = await init_llm_registry()
    return {"status": "reinitialized", "providers": registry.available_providers}


class RoleUpdate(BaseModel):
    provider: str
    model: str
    temperature: float
    max_tokens: int


class RolesUpdateRequest(BaseModel):
    roles: dict[str, RoleUpdate]


@router.get("/llm/roles")
async def get_llm_roles():
    """Return current role assignments and the Codex-only provider catalog."""
    from video_forge.config import get_settings
    from video_forge.providers.llm.model_catalog import (
        get_provider_default_model,
        get_provider_model_catalog,
    )
    from video_forge.providers.llm.registry import get_llm_registry

    settings = get_settings()
    registry = get_llm_registry()
    available_providers = [provider for provider in registry.available_providers if provider == "codex"]

    roles = {
        role: {
            "provider": cfg.provider.value,
            "model": cfg.model,
            "temperature": cfg.temperature,
            "max_tokens": cfg.max_tokens,
            "provider_available": cfg.provider.value in available_providers,
        }
        for role, cfg in settings.llm.roles.items()
    }

    configured_models_by_provider: dict[str, set[str]] = {}
    for cfg in settings.llm.roles.values():
        configured_models_by_provider.setdefault(cfg.provider.value, set()).add(cfg.model)

    all_providers = ["codex"]
    provider_models = get_provider_model_catalog(
        installed_ollama_models=[],
        suggested_ollama_models=[],
        configured_models_by_provider={
            provider: sorted(models)
            for provider, models in configured_models_by_provider.items()
        },
        providers=all_providers,
    )

    return {
        "roles": roles,
        "available_providers": available_providers,
        "all_providers": all_providers,
        "ollama_models": [],
        "provider_defaults": {
            provider: get_provider_default_model(provider)
            for provider in all_providers
        },
        "provider_models": provider_models,
    }


@router.patch("/llm/roles")
async def update_llm_roles(body: RolesUpdateRequest):
    """Update LLM role assignments, persist to .env, and reinitialize the registry."""
    from video_forge.config import LLMRoleConfig, get_settings
    from video_forge.core.enums import LLMProviderType
    from video_forge.providers.llm.registry import get_llm_registry

    settings = get_settings()

    env_updates: dict[str, str] = {}
    for role_name, role_data in body.roles.items():
        if role_data.provider != LLMProviderType.CODEX.value:
            raise HTTPException(400, "VideoForge now exposes Codex as the scene reasoning provider.")
        role_name_upper = role_name.upper()
        env_updates[f"ATF_LLM__ROLES__{role_name_upper}__PROVIDER"] = role_data.provider
        env_updates[f"ATF_LLM__ROLES__{role_name_upper}__MODEL"] = role_data.model
        env_updates[f"ATF_LLM__ROLES__{role_name_upper}__TEMPERATURE"] = str(role_data.temperature)
        env_updates[f"ATF_LLM__ROLES__{role_name_upper}__MAX_TOKENS"] = str(role_data.max_tokens)

        try:
            provider_enum = LLMProviderType(role_data.provider)
        except ValueError:
            from fastapi import HTTPException
            raise HTTPException(400, f"Unknown provider: {role_data.provider}")

        new_cfg = LLMRoleConfig(
            provider=provider_enum,
            model=role_data.model,
            temperature=role_data.temperature,
            max_tokens=role_data.max_tokens,
        )
        settings.llm.roles[role_name] = new_cfg

    _update_env_file(env_updates)

    import os
    for key, val in env_updates.items():
        os.environ[key] = val

    registry = get_llm_registry()
    for role_name, role_data in body.roles.items():
        registry.set_role_config(role_name, settings.llm.roles[role_name])

    logger.info("LLM roles updated: %s", list(body.roles.keys()))
    return {
        "status": "updated",
        "roles": {
            role: {"provider": cfg.provider.value, "model": cfg.model}
            for role, cfg in settings.llm.roles.items()
        },
    }


# ── Helpers ──────────────────────────────────────────────────────────

def _get_env_path() -> Path:
    from video_forge.config import resolve_env_path
    return resolve_env_path()


def _update_env_file(updates: dict[str, str]) -> None:
    env_path = _get_env_path()
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()

    updated_keys: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            new_lines.append(line)
            continue
        if "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                val = updates[key]
                if val:
                    new_lines.append(f"{key}={val}")
                updated_keys.add(key)
                continue
        new_lines.append(line)

    for key, val in updates.items():
        if key not in updated_keys and val:
            new_lines.append(f"{key}={val}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    logger.info("Updated .env at %s with keys: %s", env_path, list(updates.keys()))
