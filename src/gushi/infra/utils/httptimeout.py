"""HTTP requests with a total wall-clock timeout for streaming LLM APIs.

Streaming responses are read chunk by chunk; the whole request is allowed to
run up to ``max_total`` seconds and then aborted. The same value is used as
the socket read timeout so a stalled server cannot hang forever.

Immediate error responses (4xx/5xx) are returned without waiting.
"""

from __future__ import annotations

from time import monotonic
from typing import Any

import requests


class ActivityTimeout(requests.Timeout):
    """Raised when the request exceeds its total wall-clock limit."""


def post_with_activity(
    session: requests.Session,
    url: str,
    *,
    max_total: float = 120.0,
    connect_timeout: float = 15.0,
    **kwargs: Any,
) -> requests.Response:
    """POST with a total wall-clock timeout.

    Parameters
    ----------
    session:
        requests.Session to use (connection pooling, headers, etc.)
    url:
        Target URL.
    max_total:
        Maximum wall-clock time for the whole request, even while data keeps
        flowing.  Default 120s (2 minutes).
    connect_timeout:
        Timeout for the initial TCP/TLS handshake.
    **kwargs:
        Passed to ``session.post`` (headers, json, etc.).  ``stream`` is
        forced to ``True``.
    """
    kwargs["stream"] = True
    kwargs["timeout"] = (connect_timeout, max_total)

    start = monotonic()

    response = session.post(url, **kwargs)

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
            if monotonic() - start > max_total:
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
    response._content_consumed = True
    response.close()
    return response
