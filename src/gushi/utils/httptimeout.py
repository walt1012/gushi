"""HTTP requests with activity-aware timeout for LLM APIs.

Instead of a fixed read timeout, this tracks whether data is still flowing
from the server.  If chunks keep arriving, the request is allowed to run up
to ``max_total`` seconds.  If no chunk arrives for ``idle_timeout`` seconds,
the request is considered hung and fails early.

Immediate error responses (4xx/5xx) are returned without waiting.
"""

from __future__ import annotations

from time import monotonic
from typing import Any

import requests


class ActivityTimeout(requests.Timeout):
    """Raised when no data arrives within the idle window."""


def post_with_activity(
    session: requests.Session,
    url: str,
    *,
    max_total: float = 300.0,
    idle_timeout: float = 30.0,
    connect_timeout: float = 15.0,
    **kwargs: Any,
) -> requests.Response:
    """POST with activity-aware read timeout.

    Parameters
    ----------
    session:
        requests.Session to use (connection pooling, headers, etc.)
    url:
        Target URL.
    max_total:
        Maximum wall-clock time for the whole request, even if data keeps
        flowing.  Default 300s (5 minutes).
    idle_timeout:
        Maximum seconds to wait for the next chunk after the previous one.
        Default 30s.
    connect_timeout:
        Timeout for the initial TCP/TLS handshake.
    **kwargs:
        Passed to ``session.post`` (headers, json, etc.).  ``stream`` is
        forced to ``True``.
    """
    kwargs["stream"] = True
    kwargs["timeout"] = (connect_timeout, max_total)

    start = monotonic()
    last_activity = start

    try:
        response = session.post(url, **kwargs)
    except requests.Timeout:
        raise
    except requests.RequestException:
        raise

    # Immediate error responses: don't wait for a body.
    if response.status_code >= 400:
        return response

    chunks: list[bytes] = []
    try:
        for chunk in response.iter_content(chunk_size=8192):
            if chunk:
                chunks.append(chunk)
                last_activity = monotonic()

            now = monotonic()
            if now - last_activity > idle_timeout:
                raise ActivityTimeout(f"idle for {idle_timeout}s")
            if now - start > max_total:
                raise ActivityTimeout(f"total limit {max_total}s")
    except ActivityTimeout:
        response.close()
        raise
    except Exception:
        response.close()
        raise

    # Reconstruct a non-streaming response so callers can use .json(), .text, etc.
    response._content = b"".join(chunks)
    response.close()
    return response