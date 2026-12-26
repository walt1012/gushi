"""Unified logging entry point.

All application logs go through this module. The format is
``<time> <level> <name> | <message>`` and the pipeline emits one line per
business stage. Log level is controlled by ``GUSHI_LOG_LEVEL`` (default INFO).
"""

from __future__ import annotations

import logging
import os

_DEFAULT_FORMAT = "%(asctime)s %(levelname)s %(name)s | %(message)s"


def get_logger(name: str) -> logging.Logger:
    """Return the ``gushi.<name>`` logger configured with the shared formatter."""
    logger = logging.getLogger(f"gushi.{name}")
    if not logger.handlers:
        level_name = os.getenv("GUSHI_LOG_LEVEL", "INFO").upper()
        level = getattr(logging, level_name, logging.INFO)
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_DEFAULT_FORMAT))
        logger.addHandler(handler)
        logger.setLevel(level)
        logger.propagate = False
    return logger
