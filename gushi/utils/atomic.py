"""Atomic file write helper."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def atomic_write(
    path: Path, data: bytes | str, *, prefix: str = ".tmp-", suffix: str = ".tmp"
) -> None:
    """Write ``data`` to ``path`` atomically via a sibling temp file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=prefix, suffix=suffix)
    try:
        if isinstance(data, bytes):
            with os.fdopen(fd, "wb") as tmp:
                tmp.write(data)
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp:
                tmp.write(data)
        Path(tmp_name).replace(path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
