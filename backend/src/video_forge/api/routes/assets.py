from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.api.deps import get_session
from video_forge.assets.background_manager import BackgroundManager
from video_forge.assets.character_factory import get_character_factory
from video_forge.assets.character_manager import CharacterManager
from video_forge.assets.lora_manager import LoRAManager
from video_forge.assets.prop_manager import PropManager
from video_forge.assets.registry import get_asset_registry
from video_forge.assets.style_manager import StyleManager
from video_forge.assets.voice_manager import VoiceManager
from video_forge.config import BACKEND_DIR
from video_forge.core.schemas.asset import (
    BackgroundAsset,
    BackgroundCreate,
    BackgroundVariant,
    CharacterCard,
    CharacterFactoryRequest,
    CharacterRefImage,
    LoRAEntry,
    PropAsset,
    PropCreate,
    StylePack,
    VoiceAsset,
    VoiceCreate,
)

_ALLOWED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_IMAGE_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif",
}


def _character_images_dir(character_id: str) -> Path:
    d = BACKEND_DIR / "data" / "characters" / character_id
    d.mkdir(parents=True, exist_ok=True)
    return d

logger = logging.getLogger(__name__)

router = APIRouter()

_char_mgr = CharacterManager()
_style_mgr = StyleManager()
_lora_mgr = LoRAManager()
_char_factory = get_character_factory()
_bg_mgr = BackgroundManager()
_voice_mgr = VoiceManager()
_prop_mgr = PropManager()


@router.get("/characters")
async def list_characters(session: AsyncSession = Depends(get_session)):
    await _char_factory.sync_ready_mentions(session)
    return await _char_mgr.list_all(session)


@router.get("/characters/builtins")
async def list_builtin_characters(session: AsyncSession = Depends(get_session)):
    return await _char_mgr.list_builtins(session)


@router.get("/characters/mentions")
async def mentionable_characters(
    q: str = "",
    limit: int = 12,
    session: AsyncSession = Depends(get_session),
):
    await _char_factory.sync_ready_mentions(session)
    cards = await _char_mgr.search_mentions(session, q, limit=max(1, min(limit, 25)))
    return {
        "items": [
            {
                "character_id": card.character_id,
                "name": card.name,
                "description": card.description,
                "mention_handle": card.mention_handle,
                "mention_token": f"@{card.mention_handle}",
                "ready_for_mentions": card.ready_for_mentions,
                "training_status": card.training_status,
                "is_builtin": card.is_builtin,
                "avatar_path": card.images[0].path if card.images else "",
            }
            for card in cards
        ]
    }


@router.post("/characters/factory")
async def create_character_from_factory(
    body: CharacterFactoryRequest,
    session: AsyncSession = Depends(get_session),
):
    result = await _char_factory.create_character(session, body)
    return result.model_dump()


@router.post("/characters")
async def create_character(card: CharacterCard, session: AsyncSession = Depends(get_session)):
    return await _char_mgr.create(session, card)


@router.get("/characters/{character_id}")
async def get_character(character_id: str, session: AsyncSession = Depends(get_session)):
    await _char_factory.sync_training_state(session, character_id)
    result = await _char_mgr.get(session, character_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Character not found")
    return result


@router.get("/characters/{character_id}/training-status")
async def get_character_training_status(
    character_id: str,
    session: AsyncSession = Depends(get_session),
):
    result = await _char_factory.sync_training_state(session, character_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Character not found")
    return {
        "character_id": result.character_id,
        "name": result.name,
        "training_status": result.training_status,
        "training_job_id": result.training_job_id,
        "ready_for_mentions": result.ready_for_mentions,
        "lora_id": result.lora_id,
    }


@router.delete("/characters/{character_id}")
async def delete_character(character_id: str, session: AsyncSession = Depends(get_session)):
    deleted = await _char_mgr.delete(session, character_id)
    return {"deleted": deleted}


@router.patch("/characters/{character_id}")
async def update_character(
    character_id: str,
    card: CharacterCard,
    session: AsyncSession = Depends(get_session),
):
    card.character_id = character_id
    updated = await _char_mgr.update(session, card)
    if updated is None:
        raise HTTPException(status_code=404, detail="Character not found")
    return updated


@router.post("/characters/{character_id}/images")
async def upload_character_image(
    character_id: str,
    file: UploadFile = File(...),
    label: str = Form(""),
    view: str = Form(""),
    role: str = Form("ref"),
    tags: str = Form(""),
    session: AsyncSession = Depends(get_session),
):
    card = await _char_mgr.get(session, character_id)
    if card is None:
        raise HTTPException(status_code=404, detail="Character not found")

    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in _ALLOWED_IMAGE_SUFFIXES:
        raise HTTPException(status_code=400, detail="Only image files are allowed (jpg, png, webp, gif)")

    images_dir = _character_images_dir(character_id)
    safe_name = f"{uuid.uuid4().hex}{suffix}"
    dest = images_dir / safe_name
    dest.write_bytes(await file.read())

    url_path = f"/api/assets/characters/{character_id}/images/{safe_name}"
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    image = CharacterRefImage(path=url_path, label=label, view=view, role=role or "ref", tags=tag_list)
    updated = await _char_mgr.add_image(session, character_id, image)
    return updated


@router.delete("/characters/{character_id}/images/{image_index}")
async def delete_character_image(
    character_id: str,
    image_index: int,
    session: AsyncSession = Depends(get_session),
):
    card = await _char_mgr.get(session, character_id)
    if card is None:
        raise HTTPException(status_code=404, detail="Character not found")
    if image_index < 0 or image_index >= len(card.images):
        raise HTTPException(status_code=400, detail=f"Image index {image_index} out of range")

    removed = card.images.pop(image_index)

    if "/api/assets/characters/" in removed.path:
        filename = removed.path.rsplit("/", 1)[-1]
        file_path = _character_images_dir(character_id) / filename
        if file_path.is_file():
            file_path.unlink()

    updated = await _char_mgr.update(session, card)
    return updated


@router.post("/characters/{character_id}/ltx-anchor")
async def set_ltx_anchor(
    character_id: str,
    image_index: int = Query(...),
    session: AsyncSession = Depends(get_session),
):
    card = await _char_mgr.get(session, character_id)
    if card is None:
        raise HTTPException(status_code=404, detail="Character not found")
    if image_index < 0 or image_index >= len(card.images):
        raise HTTPException(status_code=400, detail=f"Image index {image_index} out of range")

    for i, img in enumerate(card.images):
        img.ltx_anchor = (i == image_index)

    updated = await _char_mgr.update(session, card)
    return updated


@router.get("/characters/{character_id}/images/{filename}")
async def serve_character_image(character_id: str, filename: str):
    images_dir = _character_images_dir(character_id)
    file_path = images_dir / filename
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    suffix = file_path.suffix.lower()
    return FileResponse(
        path=str(file_path),
        media_type=_IMAGE_MIME.get(suffix, "image/jpeg"),
    )


@router.get("/styles")
async def list_styles(session: AsyncSession = Depends(get_session)):
    return await _style_mgr.list_all(session)


@router.post("/styles")
async def create_style(pack: StylePack, session: AsyncSession = Depends(get_session)):
    return await _style_mgr.create(session, pack)


@router.get("/styles/{pack_id}")
async def get_style(pack_id: str, session: AsyncSession = Depends(get_session)):
    result = await _style_mgr.get(session, pack_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Style pack not found")
    return result


@router.get("/loras")
async def list_loras(session: AsyncSession = Depends(get_session)):
    return await _lora_mgr.list_all(session)


@router.post("/loras/scan")
async def scan_loras(folder: str | None = None, session: AsyncSession = Depends(get_session)):
    discovered = await _lora_mgr.scan_folder(session, folder)
    return {"discovered": len(discovered), "loras": discovered}


@router.post("/loras")
async def register_lora(entry: LoRAEntry, session: AsyncSession = Depends(get_session)):
    return await _lora_mgr.register(session, entry)


@router.get("/characters/packs")
async def list_character_packs():
    packs = _char_mgr.list_packs()
    return [p.to_dict() for p in packs]


@router.get("/characters/packs/{name}")
async def get_character_pack(name: str):
    pack = _char_mgr.get_character_pack(name)
    if pack is None:
        raise HTTPException(status_code=404, detail="Character pack not found")
    return pack.to_dict()


@router.post("/characters/packs/{name}/upload")
async def upload_character_images(name: str, image_paths: list[str]):
    pack = _char_mgr.upload_character_images(name, image_paths)
    return pack.to_dict()


@router.post("/characters/packs/{name}/lora")
async def register_character_lora(name: str, lora_path: str):
    success = _char_mgr.register_character_lora(name, lora_path)
    if not success:
        raise HTTPException(status_code=404, detail="Character pack not found")
    return {"registered": True, "name": name, "lora_path": lora_path}


# ---------------------------------------------------------------------------
# Backgrounds
# ---------------------------------------------------------------------------

@router.get("/backgrounds")
async def list_backgrounds(
    q: str = "",
    tag: str = "",
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
):
    tags = [t.strip() for t in tag.split(",") if t.strip()] if tag else None
    return await _bg_mgr.search(session, query=q, tags=tags, limit=max(1, min(limit, 200)))


@router.post("/backgrounds")
async def create_background(
    body: BackgroundCreate,
    session: AsyncSession = Depends(get_session),
) -> BackgroundAsset:
    return await _bg_mgr.create(session, body)


@router.get("/backgrounds/{background_id}")
async def get_background(
    background_id: str,
    session: AsyncSession = Depends(get_session),
):
    asset = await _bg_mgr.get(session, background_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Background not found")
    return asset


@router.patch("/backgrounds/{background_id}")
async def update_background(
    background_id: str,
    body: dict[str, Any],
    session: AsyncSession = Depends(get_session),
):
    updated = await _bg_mgr.update(session, background_id, body)
    if updated is None:
        raise HTTPException(status_code=404, detail="Background not found")
    return updated


@router.delete("/backgrounds/{background_id}")
async def delete_background(
    background_id: str,
    session: AsyncSession = Depends(get_session),
):
    deleted = await _bg_mgr.delete(session, background_id)
    return {"deleted": deleted}


@router.post("/backgrounds/{background_id}/variants")
async def add_background_variant(
    background_id: str,
    variant: BackgroundVariant,
    session: AsyncSession = Depends(get_session),
):
    updated = await _bg_mgr.add_variant(session, background_id, variant)
    if updated is None:
        raise HTTPException(status_code=404, detail="Background not found")
    return updated


# ---------------------------------------------------------------------------
# Voices
# ---------------------------------------------------------------------------

@router.get("/voices")
async def list_voices(session: AsyncSession = Depends(get_session)):
    return await _voice_mgr.list_all(session)


@router.post("/voices")
async def create_voice(
    body: VoiceCreate,
    session: AsyncSession = Depends(get_session),
) -> VoiceAsset:
    return await _voice_mgr.create(session, body)


@router.get("/voices/{voice_id}")
async def get_voice(voice_id: str, session: AsyncSession = Depends(get_session)):
    asset = await _voice_mgr.get(session, voice_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Voice not found")
    return asset


@router.patch("/voices/{voice_id}")
async def update_voice(
    voice_id: str,
    body: dict[str, Any],
    session: AsyncSession = Depends(get_session),
):
    updated = await _voice_mgr.update(session, voice_id, body)
    if updated is None:
        raise HTTPException(status_code=404, detail="Voice not found")
    return updated


@router.delete("/voices/{voice_id}")
async def delete_voice(voice_id: str, session: AsyncSession = Depends(get_session)):
    deleted = await _voice_mgr.delete(session, voice_id)
    return {"deleted": deleted}


@router.post("/voices/{voice_id}/link/{character_id}")
async def link_voice_to_character(
    voice_id: str,
    character_id: str,
    session: AsyncSession = Depends(get_session),
):
    updated = await _voice_mgr.link_character(session, voice_id, character_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="Voice not found")
    return {"linked": True, "voice_id": voice_id, "character_id": character_id}


@router.get("/characters/{character_id}/voices")
async def list_character_voices(
    character_id: str,
    session: AsyncSession = Depends(get_session),
):
    return await _voice_mgr.list_for_character(session, character_id)


# ---------------------------------------------------------------------------
# Props
# ---------------------------------------------------------------------------

@router.get("/props")
async def list_props(
    q: str = "",
    tag: str = "",
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
):
    tags = [t.strip() for t in tag.split(",") if t.strip()] if tag else None
    return await _prop_mgr.search(session, query=q, tags=tags, limit=max(1, min(limit, 200)))


@router.post("/props")
async def create_prop(
    body: PropCreate,
    session: AsyncSession = Depends(get_session),
) -> PropAsset:
    return await _prop_mgr.create(session, body)


@router.get("/props/{prop_id}")
async def get_prop(prop_id: str, session: AsyncSession = Depends(get_session)):
    asset = await _prop_mgr.get(session, prop_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Prop not found")
    return asset


@router.patch("/props/{prop_id}")
async def update_prop(
    prop_id: str,
    body: dict[str, Any],
    session: AsyncSession = Depends(get_session),
):
    updated = await _prop_mgr.update(session, prop_id, body)
    if updated is None:
        raise HTTPException(status_code=404, detail="Prop not found")
    return updated


@router.delete("/props/{prop_id}")
async def delete_prop(prop_id: str, session: AsyncSession = Depends(get_session)):
    deleted = await _prop_mgr.delete(session, prop_id)
    return {"deleted": deleted}


# ---------------------------------------------------------------------------
# Registry: validation and token resolution
# ---------------------------------------------------------------------------

@router.get("/registry/validate")
async def validate_registry(session: AsyncSession = Depends(get_session)):
    registry = get_asset_registry()
    issues = await registry.validate_all(session)
    return {
        "total_issues": len(issues),
        "errors": [i.model_dump() for i in issues if i.severity == "error"],
        "warnings": [i.model_dump() for i in issues if i.severity == "warning"],
    }


@router.post("/registry/resolve")
async def resolve_tokens(
    body: dict[str, Any],
    session: AsyncSession = Depends(get_session),
):
    """Preview token resolution without running a job.

    Body: { "text": "shot text with @char(id) @bg(id) tokens" }
    Returns the fully resolved asset set and any warnings.
    """
    text = str(body.get("text", ""))
    from video_forge.assets.shot_compiler import get_shot_compiler
    compiler = get_shot_compiler()
    package = await compiler.compile(session, text)
    return {
        "suggested_model_route": package.suggested_model_route,
        "image_refs": package.image_refs,
        "lora_refs": package.lora_refs,
        "voice_refs": package.voice_refs,
        "prompt_fragments": package.prompt_fragments,
        "speaker_map": package.speaker_map,
        "characters": [
            {
                "character_id": rc.card.character_id,
                "name": rc.card.name,
                "ref_count": len(rc.selected_refs),
                "outfit": rc.selected_outfit.name if rc.selected_outfit else None,
                "expression": rc.selected_expression.name if rc.selected_expression else None,
                "has_lora": rc.lora is not None,
            }
            for rc in package.characters
        ],
        "background": {
            "background_id": package.background.asset.background_id,
            "name": package.background.asset.name,
            "plate_path": package.background.plate_path,
            "variant_used": package.background.variant_used,
        } if package.background else None,
        "warnings": package.warnings,
        "unresolved": package.unresolved,
        "fallback_choices": package.fallback_choices,
    }


@router.post("/tokens/parse")
async def parse_tokens(
    body: dict[str, Any],
    session: AsyncSession = Depends(get_session),
):
    """Parse token syntax and validate asset references.

    Body: { "text": "shot text with @char(id) tokens" }
    Returns parsed tokens plus validation issues.
    """
    text = str(body.get("text", ""))
    registry = get_asset_registry()
    from video_forge.assets.token_parser import TokenParser
    parse_result = TokenParser().parse(text)
    validation_issues = await registry.validate_token_usage(session, text)
    return {
        "tokens": [t.model_dump() for t in parse_result.tokens],
        "cleaned_text": parse_result.cleaned_text,
        "parse_errors": parse_result.errors,
        "validation_issues": [i.model_dump() for i in validation_issues],
    }
