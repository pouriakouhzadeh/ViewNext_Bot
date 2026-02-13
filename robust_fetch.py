"""Robust fetching helpers.

This module provides a single entry point `robust_get()` that:
- Uses the shared session from http_client (proxy-aware).
- Applies timeouts.
- Tries a small set of URL normalizations.

It intentionally returns a `requests.Response` (or raises) so callers can
inspect status codes, headers, etc.
"""

from __future__ import annotations

import logging
from typing import Optional, Dict, Any

import requests

from http_client import get_session, safe_request
from config import REQUEST_TIMEOUT

log = logging.getLogger(__name__)


def _candidates(url: str) -> list[str]:
    u = (url or "").strip()
    if not u:
        return []

    # Already has scheme
    if u.startswith("http://") or u.startswith("https://"):
        c = [u]
    else:
        c = [f"https://{u}", f"http://{u}"]

    # Also try adding www.
    out: list[str] = []
    for x in c:
        out.append(x)
        try:
            scheme, rest = x.split("://", 1)
        except ValueError:
            continue
        if not rest.startswith("www."):
            out.append(f"{scheme}://www.{rest}")
    # Dedup while preserving order
    seen = set()
    dedup: list[str] = []
    for x in out:
        if x not in seen:
            seen.add(x)
            dedup.append(x)
    return dedup


def robust_get(
    url: str,
    *,
    session: Optional[requests.Session] = None,
    timeout: Optional[float] = None,
    headers: Optional[Dict[str, str]] = None,
    allow_redirects: bool = True,
) -> requests.Response:
    """Fetch a URL robustly.

    Args:
        url: URL.
        session: Optional requests session (proxy-aware). If omitted, a shared session is created.
        timeout: Total timeout in seconds.
        headers: Optional extra headers.
        allow_redirects: Follow redirects.

    Returns:
        requests.Response

    Raises:
        The last encountered exception.
    """

    sess = session or get_session()
    t = timeout if timeout is not None else REQUEST_TIMEOUT

    last_err: Exception | None = None
    for cand in _candidates(url):
        try:
            r = safe_request(
                sess,
                "GET",
                cand,
                timeout=t,
                headers=headers,
                allow_redirects=allow_redirects,
            )
            return r
        except Exception as e:
            last_err = e
            continue

    assert last_err is not None
    raise last_err
