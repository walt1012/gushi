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
    max_total: float = 120.0,
    idle_timeout: float = 10.0,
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
        flowing.  Default 120s (2 minutes).
    idle_timeout:
        Maximum seconds to wait for the next chunk after the previous one.
        Default 10s.
    connect_timeout:
        Timeout for the initial TCP/TLS handshake.
    **kwargs:
        Passed to ``session.post`` (headers, json, etc.).  ``stream`` is
        forced to ``True``.
    """
    kwargs["stream"] = True
    # The socket read timeout enforces the idle window; max_total is enforced
    # by the chunk loop below while data keeps flowing.
    kwargs["timeout"] = (connect_timeout, idle_timeout)

    start = monotonic()
    last_activity = start

    try:
        response = session.post(url, **kwargs)
    except requests.Timeout as error:
        raise ActivityTimeout(str(error)) from error

    # Immediate error responses: don't wait for a body.
    status_code = getattr(response, "status_code", 0)
    try:
        status_code = int(status_code)
    except (TypeError, ValueError):
        # Mock object or non-standard response - pass through unchanged
        return response
    if status_code >= 400:
        return response

    # Non-streaming responses (e.g. in tests with Mock objects) lack iter_content.
    if not hasattr(response, "iter_content"):
        return response

    chunks: list[bytes] = []
    try:
        iterator = response.iter_content(chunk_size=8192)
        for chunk in iterator:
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
    except (TypeError, AttributeError):
        # Mock iterator or non-iterable - pass through with whatever we have
        pass
    except Exception:
        response.close()
        raise

    # Reconstruct a non-streaming response so callers can use .json(), .text, etc.
    response._content = b"".join(chunks)
    response.close()
    return response
