"""统一读取环境变量，避免分散的 os.getenv + .strip()。"""

import os


def get_env(key: str, default: str = "", required: bool = False) -> str:
    """读取环境变量并去除首尾空白。

    Args:
        key: 环境变量名。
        default: 缺省值。
        required: 若为 True 且未设置，则抛出 RuntimeError。

    Returns:
        去除首尾空白后的字符串，缺省时返回 default。
    """
    raw = os.getenv(key, default)
    if raw is None:
        if required:
            raise RuntimeError(f"Required environment variable {key} is not set")
        return ""
    return raw.strip()


def parse_models(value: str, separator: str = r"[\s,，;；]+") -> list[str]:
    """解析模型 ID 字符串，返回去重后的非空列表，保留原始顺序。"""
    import re

    models = [m for m in re.split(separator, value.strip()) if m]
    return list(dict.fromkeys(models))
