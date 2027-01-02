"""Unified logging entry point.

All application logs go through this module. Lines follow one contract:

``<time> <level> <name> | event=<name> k=v ...``

Values containing whitespace, ``|``, or ``=`` are JSON-quoted. Log level is
controlled by ``GUSHI_LOG_LEVEL`` (default INFO).
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

_DEFAULT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s | %(message)s"
_DEFAULT_DATEFMT = "%Y-%m-%dT%H:%M:%S%z"
_QUOTE_CHARS = set(" \t\r\n|=")
_LEVEL_MAP = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    text = str(value)
    if not text or any(char in _QUOTE_CHARS for char in text):
        return json.dumps(text, ensure_ascii=False)
    return text


def log_event(
    logger: logging.Logger,
    level: int,
    event: str,
    *,
    exc_info: bool = False,
    **fields: Any,
) -> None:
    """Emit a structured event line: ``event=<name> key=value ...``."""
    parts = [f"event={event}"]
    for key, value in fields.items():
        if value is None:
            continue
        parts.append(f"{key}={_format_value(value)}")
    logger.log(level, " ".join(parts), exc_info=exc_info)


def get_logger(name: str) -> logging.Logger:
    """Return the ``gushi.<name>`` logger configured with the shared formatter."""
    logger = logging.getLogger(f"gushi.{name}")
    if not logger.handlers:
        level = _LEVEL_MAP.get(os.getenv("GUSHI_LOG_LEVEL", "INFO").upper(), logging.INFO)
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_DEFAULT_FORMAT, datefmt=_DEFAULT_DATEFMT))
        logger.addHandler(handler)
        logger.setLevel(level)
        logger.propagate = False
    return logger
