from __future__ import annotations

from abc import ABC, abstractmethod

from video_forge.core.schemas.generation import VideoRequest, VideoResult


class VideoGenerator(ABC):
    @property
    @abstractmethod
    def backend_name(self) -> str:
        ...

    @abstractmethod
    async def generate(self, request: VideoRequest) -> VideoResult:
        ...

    async def health_check(self) -> bool:
        return True
