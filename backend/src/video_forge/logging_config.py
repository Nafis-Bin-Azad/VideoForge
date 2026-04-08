from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Resolve backend/data/logs as an absolute fallback regardless of CWD.
# logging_config.py lives at backend/src/video_forge/logging_config.py,
# so three .parent hops reach the backend/ directory.
_BACKEND_DATA_LOGS = Path(__file__).resolve().parent.parent.parent / "data" / "logs"

_FORMAT = "%(asctime)s [%(levelname)-8s] %(name)s: %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_HW_FORMAT = "%(asctime)s %(message)s"

_MAX_LOG_BYTES = 10 * 1024 * 1024  # 10 MB
_BACKUP_COUNT = 5


def setup_logging(
    level: str = "INFO",
    verbose: bool = False,
    log_file: str | None = None,
) -> None:
    effective_level = "DEBUG" if verbose else level.upper()
    numeric = getattr(logging, effective_level, logging.INFO)

    root = logging.getLogger()
    root.setLevel(numeric)

    if root.handlers:
        root.handlers.clear()

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(numeric)
    console.setFormatter(logging.Formatter(_FORMAT, datefmt=_DATE_FORMAT))
    root.addHandler(console)

    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            str(log_path), maxBytes=_MAX_LOG_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8",
        )
        file_handler.setLevel(numeric)
        file_handler.setFormatter(logging.Formatter(_FORMAT, datefmt=_DATE_FORMAT))
        root.addHandler(file_handler)

    _setup_hardware_logger(log_path.parent if log_file else _BACKEND_DATA_LOGS)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    # Keep uvicorn.access fully suppressed (we use --no-access-log, but belt-and-suspenders).
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    # Suppress low-level WebSocket protocol chatter (connection open/closed per client).
    logging.getLogger("uvicorn.protocols.websockets").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.protocols.http").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("watchfiles").setLevel(logging.WARNING)


def _setup_hardware_logger(log_dir: Path) -> None:
    hw_logger = logging.getLogger("hardware_monitor")
    hw_logger.setLevel(logging.INFO)
    # Prevent propagation to root so stats never appear in the main terminal.
    hw_logger.propagate = False

    if hw_logger.handlers:
        hw_logger.handlers.clear()

    log_dir.mkdir(parents=True, exist_ok=True)
    hw_handler = RotatingFileHandler(
        str(log_dir / "hardware_monitor.log"),
        maxBytes=_MAX_LOG_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8",
    )
    hw_handler.setFormatter(logging.Formatter(_HW_FORMAT, datefmt=_DATE_FORMAT))
    # File only — live stats are pushed to the frontend via the WebSocket event bus.
    hw_logger.addHandler(hw_handler)


def attach_scene_log(log_dir: str | Path) -> logging.FileHandler:
    """Attach a per-scene file handler to the root logger.

    Returns the handler so callers can remove it at pipeline end.
    """
    log_path = Path(log_dir) / "pipeline.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(str(log_path), encoding="utf-8")
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(logging.Formatter(_FORMAT, datefmt=_DATE_FORMAT))
    logging.getLogger().addHandler(handler)
    return handler


def detach_scene_log(handler: logging.FileHandler) -> None:
    logging.getLogger().removeHandler(handler)
    handler.close()
