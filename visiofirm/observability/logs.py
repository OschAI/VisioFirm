"""Logging, configured once per process.

JSON lines go to ``<cache>/logs/visiofirm.jsonl``, rotated at 10 MB with ten
files kept, for machines and support bundles; readable lines go to the
console, for people. Every record carries the request id. Nothing here runs at
import time: importing VisioFirm, or using the SDK, leaves the caller's logging
alone. Starting the app (its lifespan, ``visiofirm serve`` or ``worker``)
takes over the process's root logger.
"""

from __future__ import annotations

import json
import logging
import logging.config
import threading
from datetime import UTC, datetime
from pathlib import Path

from visiofirm.core.addresses import shown_in
from visiofirm.observability.context import current_request_id

LOG_FILE = "visiofirm.jsonl"
MAX_BYTES = 10 * 1024 * 1024
BACKUPS = 10
# Libraries that log every request or file they touch at INFO.
_QUIET = ("httpx", "httpx2", "httpcore", "urllib3", "PIL", "matplotlib", "multipart", "filelock", "asyncio")

_lock = threading.Lock()
_configured: Path | None = None


class ConsoleFormatter(logging.Formatter):
    """A readable line: time, level, logger, request id ("-" outside a request), message."""

    def format(self, record: logging.LogRecord) -> str:
        return shown_in(super().format(record))

    def formatMessage(self, record: logging.LogRecord) -> str:
        when = self.formatTime(record)
        return f"{when} {record.levelname:<7} {record.name} [{current_request_id() or '-'}] {record.message}"


class JsonFormatter(logging.Formatter):
    """One JSON object per line: time, level, logger, request id, message, and the traceback if any."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, str] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": current_request_id() or "-",
            "message": shown_in(record.getMessage()),
        }
        if record.exc_info:
            entry["traceback"] = shown_in(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(folder: Path, level: str = "INFO") -> Path:
    """Install the handlers on the root logger; later calls for the same folder do nothing.

    Returns the JSON log file's path.
    """
    global _configured
    with _lock:
        if _configured == folder / LOG_FILE:
            return _configured
        folder.mkdir(parents=True, exist_ok=True)
        logging.config.dictConfig(
            {
                "version": 1,
                "disable_existing_loggers": False,
                "formatters": {"json": {"()": JsonFormatter}, "console": {"()": ConsoleFormatter}},
                "handlers": {
                    "file": {
                        "class": "logging.handlers.RotatingFileHandler",
                        "filename": str(folder / LOG_FILE),
                        "maxBytes": MAX_BYTES,
                        "backupCount": BACKUPS,
                        "encoding": "utf-8",
                        "formatter": "json",
                    },
                    "console": {
                        "class": "logging.StreamHandler",
                        "formatter": "console",
                    },
                },
                "loggers": {name: {"level": "WARNING"} for name in _QUIET},
                "root": {"level": level.upper(), "handlers": ["file", "console"]},
            }
        )
        _configured = folder / LOG_FILE
        return _configured
