from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from video_forge.core.schemas.research import RawTrendRecord

logger = logging.getLogger(__name__)


class TrendSource(ABC):
    @property
    @abstractmethod
    def source_name(self) -> str:
        ...

    @abstractmethod
    async def fetch_trends(
        self,
        max_results: int = 50,
        region: str = "global",
        language: str = "en",
    ) -> list[RawTrendRecord]:
        ...

    async def health_check(self) -> bool:
        try:
            await self.fetch_trends(max_results=1)
            return True
        except Exception as exc:
            logger.debug("Health check failed for source %s: %s", self.source_name, exc)
            return False
