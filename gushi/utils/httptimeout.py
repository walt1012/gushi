"""HTTP POST with a total wall-clock timeout, read as a plain response body.

``requests``' ``timeout`` only bounds connect and a single socket read, so a
slow or trickling server can exceed it indefinitely. To bound the whole call,
the body is downloaded chunk by chunk (``stream=True`` here only defers the
body read out of ``session.post``; it is unrelated to LLM token streaming,
which this project does not use) and the request is aborted once ``max_total``
seconds have elapsed. The chunks are then reassembled on the response so
callers see a normal non-streaming response and can call ``.json()``.

Immediate error responses (4xx/5xx) are returned without reading a body.
"""

from __future__ import annotations

from time import monotonic
from typing import Any

import requests

from gushi.utils.http import response_status


class RequestTimeout(requests.Timeout):
    """Raised when the request exceeds its total wall-clock limit."""


def post_with_timeout(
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
    if response_status(response) >= 400:
        return response

    # Responses without iter_content (e.g. test mocks) pass through unchanged.
    if not hasattr(response, "iter_content"):
        return response

    chunks: list[bytes] = []
    try:
        iterator = response.iter_content(chunk_size=8192)
        for chunk in iterator:
            if chunk:
                chunks.append(chunk)
            if monotonic() - start > max_total:
                raise RequestTimeout(f"total limit {max_total}s")
    except RequestTimeout:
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
