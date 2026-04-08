from __future__ import annotations

import logging
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from video_forge.config import Settings, get_settings
from video_forge.database import get_db_session

logger = logging.getLogger(__name__)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with get_db_session() as session:
        yield session


def get_app_settings() -> Settings:
    return get_settings()
