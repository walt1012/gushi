"""Read environment settings consistently."""

import os
import re


def get_env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def parse_models(value: str) -> list[str]:
    """解析模型 ID 字符串，返回去重后的非空列表，保留原始顺序。"""
    models = [m for m in re.split(r"[\s,，;；]+", value.strip()) if m]
    return list(dict.fromkeys(models))
