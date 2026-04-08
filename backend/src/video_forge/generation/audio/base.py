from __future__ import annotations

from abc import ABC, abstractmethod

from video_forge.core.schemas.audio import AudioRequest, AudioResult


class AudioGenerator(ABC):
    @property
    @abstractmethod
    def backend_name(self) -> str:
        ...

    @abstractmethod
    async def generate(self, request: AudioRequest) -> AudioResult:
        ...

    async def health_check(self) -> bool:
        return True
