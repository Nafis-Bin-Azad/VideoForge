from __future__ import annotations

from abc import ABC, abstractmethod

from video_forge.core.schemas.generation import ImageRequest, ImageResult


class ImageGenerator(ABC):
    @property
    @abstractmethod
    def backend_name(self) -> str:
        ...

    @abstractmethod
    async def generate(self, request: ImageRequest) -> ImageResult:
        ...

    async def health_check(self) -> bool:
        return True
