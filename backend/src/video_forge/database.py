from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import video_forge.core.models  # noqa: F401 - register all ORM mappers on Base.metadata
from video_forge.config import get_settings
from video_forge.core.models.base import Base

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

_engine = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _get_db_url() -> str:
    settings = get_settings()
    db_path = Path(settings.storage.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+aiosqlite:///{db_path}"


async def get_engine():
    global _engine
    if _engine is None:
        url = _get_db_url()
        _engine = create_async_engine(
            url,
            echo=get_settings().debug,
            pool_pre_ping=True,
        )
        logger.debug("Database engine created: %s", url)
    return _engine


async def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        engine = await get_engine()
        _session_factory = async_sessionmaker(
            engine, class_=AsyncSession, expire_on_commit=False
        )
    return _session_factory


async def init_db() -> None:
    engine = await get_engine()
    async with engine.begin() as conn:
        # Enable WAL mode and foreign key enforcement before any DDL.
        # WAL mode dramatically reduces corruption risk on hard power-off
        # because readers and writers don't block each other and the WAL
        # file is checkpointed cleanly on normal shutdown.
        await conn.execute(text("PRAGMA journal_mode=WAL"))
        await conn.execute(text("PRAGMA foreign_keys=ON"))
        await conn.execute(text("PRAGMA synchronous=NORMAL"))

        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_apply_dynamic_schema_migrations)

    logger.info("Database initialized (WAL mode, dynamic migrations applied)")


# ── Dynamic schema migration ──────────────────────────────────────────────────

def _sqlalchemy_type_to_sqlite(col_type: Any) -> str:
    """Map a SQLAlchemy column type to its closest SQLite affinity."""
    from sqlalchemy import Boolean, DateTime, Float, Integer, Numeric, String, Text

    if isinstance(col_type, (String, Text)):
        return "TEXT"
    if isinstance(col_type, Boolean):
        # SQLite stores booleans as INTEGER 0/1
        return "INTEGER"
    if isinstance(col_type, Integer):
        return "INTEGER"
    if isinstance(col_type, (Float, Numeric)):
        return "REAL"
    if isinstance(col_type, DateTime):
        # SQLite stores datetimes as TEXT (ISO-8601 strings)
        return "TEXT"
    # Safe fallback — TEXT handles any Python str/repr value
    return "TEXT"


def _sqlite_default_clause(col: Any) -> str | None:
    """Return a SQL DEFAULT clause string for the given column, or None.

    Rules:
    - Explicit scalar default → quoted/unquoted value.
    - Nullable column with no default → DEFAULT NULL.
    - Non-nullable column with no usable default → return None (caller must skip).
    """
    from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
    from sqlalchemy.sql.schema import ColumnDefault

    col_default = col.default

    if col_default is not None and isinstance(col_default, ColumnDefault):
        if col_default.is_scalar:
            val = col_default.arg
            if val is None:
                return "DEFAULT NULL"
            if isinstance(val, bool):
                return f"DEFAULT {1 if val else 0}"
            if isinstance(val, (int, float)):
                return f"DEFAULT {val}"
            # Strings and anything else: single-quote and escape embedded quotes
            escaped = str(val).replace("'", "''")
            return f"DEFAULT '{escaped}'"
        # Callable / server-side default: skip — cannot replicate as a literal
        return None

    # No explicit default — fall back based on nullability
    if col.nullable:
        return "DEFAULT NULL"

    # Non-nullable with no usable default — SQLite would error without a value
    # for existing rows.  Return a type-appropriate empty default.
    sqlite_type = _sqlalchemy_type_to_sqlite(col.type)
    if sqlite_type == "INTEGER":
        return "DEFAULT 0"
    if sqlite_type == "REAL":
        return "DEFAULT 0.0"
    # TEXT — use empty string
    return "DEFAULT ''"


def _apply_dynamic_schema_migrations(connection: Any) -> None:
    """Idempotently add any ORM-defined columns that are missing from the DB.

    SQLite only supports ADD COLUMN (no DROP, no ALTER type).  We use
    PRAGMA table_info to enumerate existing columns and add anything
    the ORM declares that the live schema is missing.

    Primary-key columns are skipped — they cannot be added after table
    creation in SQLite.

    This replaces the old hard-coded voices-only migration list and will
    automatically pick up every new column added to any model going
    forward.
    """
    total_applied = 0

    for table_name, table in Base.metadata.tables.items():
        rows = connection.execute(
            text(f"PRAGMA table_info({table_name})")
        ).fetchall()
        # row format: (cid, name, type, notnull, dflt_value, pk)
        existing_columns: set[str] = {row[1] for row in rows}

        if not existing_columns:
            # Table does not exist yet — create_all will handle it
            continue

        for col in table.columns:
            if col.primary_key:
                continue
            if col.name in existing_columns:
                continue

            sqlite_type = _sqlalchemy_type_to_sqlite(col.type)
            default_clause = _sqlite_default_clause(col)

            if default_clause is None:
                logger.warning(
                    "Schema migration skipped: %s.%s is NOT NULL with no usable default — "
                    "cannot safely ADD COLUMN to existing rows. "
                    "Recreate the DB or add a default to the model.",
                    table_name, col.name,
                )
                continue

            sql = (
                f"ALTER TABLE {table_name} "
                f"ADD COLUMN {col.name} {sqlite_type} {default_clause}"
            )
            try:
                connection.execute(text(sql))
                logger.info(
                    "Schema migration applied: %s.%s (%s %s)",
                    table_name, col.name, sqlite_type, default_clause,
                )
                total_applied += 1
            except Exception as exc:
                logger.warning(
                    "Schema migration failed for %s.%s: %s",
                    table_name, col.name, exc,
                )

    if total_applied:
        logger.info("Dynamic schema migration complete: %d column(s) added", total_applied)
    else:
        logger.debug("Dynamic schema migration: schema is up to date")


# ── Health check ──────────────────────────────────────────────────────────────

async def check_db_health() -> bool:
    """Return True if the DB engine is reachable and responsive, False otherwise."""
    try:
        engine = await get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("DB health check failed: %s", exc)
        return False


# ── Session management ────────────────────────────────────────────────────────

async def close_db() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("Database connection closed")


@asynccontextmanager
async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    factory = await get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
