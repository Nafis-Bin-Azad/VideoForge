from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession
    from video_forge.assets.voice_manager import VoiceManager
    from video_forge.core.schemas.asset import CharacterCard
    from video_forge.core.schemas.scene import DialogueLine

from video_forge.core.schemas.audio import SpeakerSlot, SpeakerSlotMap
from video_forge.generation.audio.tts import DEFAULT_VOICES

logger = logging.getLogger(__name__)

_WORDS_PER_SECOND = 2.5


def _estimate_duration(text: str) -> float:
    """Estimate spoken duration from word count."""
    words = len(text.split())
    return max(0.5, words / _WORDS_PER_SECOND)


def _resolve_tts_preset(
    voice_asset: Any | None,
    character_card: "CharacterCard | None",
    slot: SpeakerSlot,
) -> str:
    """Return an edge-tts voice name, falling back through a layered priority chain."""
    if voice_asset is not None:
        edge_voice = (voice_asset.model_preferences or {}).get("edge_tts_voice", "")
        if edge_voice:
            return edge_voice

    if character_card is not None and character_card.default_voice_style:
        style = character_card.default_voice_style.strip()
        if style in DEFAULT_VOICES:
            return DEFAULT_VOICES[style]
        if style:
            return style

    return DEFAULT_VOICES.get(
        "female" if slot.slot_index % 2 == 1 else "male",
        DEFAULT_VOICES["default"],
    )


@dataclass
class CompiledLine:
    """A single dialogue line enriched with voice routing information."""
    speaker: str
    character_id: str
    voice_id: str
    tts_backend: str
    tts_preset: str
    text: str
    emotion: str
    voice_direction: str
    expected_duration_seconds: float
    slot_index: int
    original_line_index: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass
class DialogueCompileResult:
    """Output of a full dialogue compilation pass."""
    lines: list[CompiledLine]
    speaker_slot_map: SpeakerSlotMap
    warnings: list[str]


class DialogueCompiler:
    """Compiles a list of DialogueLine objects into fully-routed CompiledLine records.

    Resolution priority for each speaker:
    1. CharacterCard.voice_id -> VoiceAsset record in DB
    2. VoiceManager.get_primary_for_character() by character_id
    3. CharacterCard.default_voice_style (edge-tts preset key or direct voice name)
    4. Slot-index fallback (odd slots = female, even = male)
    """

    async def compile(
        self,
        dialogue_lines: "list[DialogueLine]",
        speaker_slot_map: SpeakerSlotMap,
        character_cards: "dict[str, CharacterCard]",
        voice_manager: "VoiceManager",
        session: "AsyncSession",
    ) -> DialogueCompileResult:
        compiled: list[CompiledLine] = []
        global_warnings: list[str] = []

        for idx, line in enumerate(dialogue_lines):
            speaker_name = line.speaker.strip()
            if not speaker_name:
                global_warnings.append(f"Line {idx}: missing speaker, skipping")
                continue

            card = self._find_card(character_cards, speaker_name)
            char_id = card.character_id if card else ""

            slot = speaker_slot_map.get_or_assign(
                character_name=speaker_name,
                character_id=char_id,
            )

            voice_asset = await self._resolve_voice_asset(
                session, voice_manager, card, slot
            )

            tts_backend = "edge_tts"
            if voice_asset:
                tts_backend = voice_asset.tts_backend or "edge_tts"
                if not slot.voice_id and voice_asset.voice_id:
                    slot.voice_id = voice_asset.voice_id

            tts_preset = _resolve_tts_preset(voice_asset, card, slot)
            if not slot.tts_preset:
                slot.tts_preset = tts_preset
            if not slot.tts_backend:
                slot.tts_backend = tts_backend

            line_warnings: list[str] = []
            if voice_asset is None:
                line_warnings.append(
                    f"No VoiceAsset found for '{speaker_name}'; using TTS fallback preset '{tts_preset}'"
                )

            compiled.append(CompiledLine(
                speaker=speaker_name,
                character_id=char_id,
                voice_id=slot.voice_id,
                tts_backend=tts_backend,
                tts_preset=tts_preset,
                text=line.text,
                emotion=line.emotion or "neutral",
                voice_direction=line.voice_direction or "",
                expected_duration_seconds=_estimate_duration(line.text),
                slot_index=slot.slot_index,
                original_line_index=idx,
                warnings=line_warnings,
            ))

        return DialogueCompileResult(
            lines=compiled,
            speaker_slot_map=speaker_slot_map,
            warnings=global_warnings,
        )

    def _find_card(
        self, character_cards: "dict[str, CharacterCard]", speaker_name: str
    ) -> "CharacterCard | None":
        needle = speaker_name.strip().lower()
        for key, card in character_cards.items():
            if key.lower() == needle or card.name.lower() == needle:
                return card
            if card.mention_handle and card.mention_handle.lower() == needle:
                return card
        return None

    async def _resolve_voice_asset(
        self,
        session: "AsyncSession",
        voice_manager: "VoiceManager",
        card: "CharacterCard | None",
        slot: SpeakerSlot,
    ) -> Any | None:
        if card and card.voice_id:
            asset = await voice_manager.get(session, card.voice_id)
            if asset:
                return asset
            logger.debug(
                "CharacterCard.voice_id '%s' not found in DB — falling back to primary lookup",
                card.voice_id,
            )

        if card and card.character_id:
            asset = await voice_manager.get_primary_for_character(session, card.character_id)
            if asset:
                return asset

        if slot.voice_id:
            asset = await voice_manager.get(session, slot.voice_id)
            if asset:
                return asset

        return None
