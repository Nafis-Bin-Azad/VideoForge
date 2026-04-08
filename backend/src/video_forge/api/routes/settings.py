from __future__ import annotations

import logging

from fastapi import APIRouter

from video_forge.config import (
    PERFORMANCE_PROFILES,
    get_active_config_path,
    get_active_env_path,
    get_settings,
)
from video_forge.providers.llm.registry import get_llm_registry

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/")
async def get_settings_summary():
    settings = get_settings()
    from video_forge.services.wangp_service import get_wangp_service

    wangp_service = get_wangp_service()
    wangp_status = wangp_service.get_status()
    wangp_models = wangp_service.list_models()

    return {
        "app_name": settings.app_name,
        "debug": settings.debug,
        "host": settings.host,
        "port": settings.port,
        "daemon_health_port": settings.daemon_health_port,
        "performance_profile": settings.performance_profile.value,
        "generation_engine": "Wan2GP",
        "wangp": {
            **wangp_status,
            "models": wangp_models,
        },
        "wangp_install_path": settings.wangp.install_path,
        "continuity_mode": settings.continuity.mode.value,
        "storage": settings.storage.model_dump(),
        "llm_roles": {
            role: cfg.model_dump(mode="json")
            for role, cfg in settings.llm.roles.items()
        },
        "prompt_improvement_mode": settings.prompt_improvement_mode,
        "active_env_path": str(get_active_env_path()),
        "active_config_path": str(get_active_config_path()) if get_active_config_path() else "",
    }


@router.get("/profiles")
async def list_profiles():
    return {
        name.value: config.model_dump()
        for name, config in PERFORMANCE_PROFILES.items()
    }


@router.get("/providers")
async def list_providers():
    llm_reg = get_llm_registry()
    return {
        "llm_providers": llm_reg.available_providers,
        "llm_roles": llm_reg.configured_roles,
    }


@router.get("/health-summary")
async def health_summary():
    """Quick health overview for the dashboard."""
    from video_forge.services.dependency_manager import get_dependency_manager
    mgr = get_dependency_manager()
    deps = await mgr.check_all()

    llm_reg = get_llm_registry()
    settings = get_settings()

    return {
        "dependencies": {k: {"status": v.status.value, "detail": v.detail} for k, v in deps.items()},
        "llm_providers": [provider for provider in llm_reg.available_providers if provider == "codex"],
        "performance_profile": settings.performance_profile.value,
        "first_run": not _has_any_api_key(),
    }


def _has_any_api_key() -> bool:
    try:
        from video_forge.providers.llm.codex_provider import CodexProvider
        if CodexProvider.is_authenticated():
            return True
    except ImportError:
        pass
    return False
