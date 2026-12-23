"""统一日志入口，避免分散的 print 与 os.getenv 日志开关。

提供按环境变量 ``GUSHI_LOG_LEVEL`` 控制的结构化日志，默认 INFO。
所有模块应通过本模块获取 logger，统一输出格式：
``<level> <name> | <channel> | <event> | ...``
"""

from __future__ import annotations

import logging
import os

_DEFAULT_FORMAT = "%(asctime)s %(levelname)s %(name)s | %(message)s"


def get_logger(name: str) -> logging.Logger:
    """返回名为 ``gushi.<name>`` 的 logger，按环境变量设置级别。"""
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
