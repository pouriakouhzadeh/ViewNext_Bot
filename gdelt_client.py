"""Minimal GDELT client (DOC 2.0 API).

We keep it intentionally small and robust:
- Uses the shared proxy-aware session.
- Uses short connect timeouts to avoid long hangs.
"""

from __future__ import annotations

import logging
from typing import List, Dict, Any

from config import GDELT_TIMEOUT
from http_client import get_session, safe_get

log = logging.getLogger("gdelt_client")

GDELT_ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"


def artlist(query: str, *, timespan: str, maxrecords: int = 40) -> List[Dict[str, Any]]:
    """Return a list of articles for a query.

    Args:
        query: GDELT query string.
        timespan: e.g. "12h".
        maxrecords: max records.

    Returns:
        list of dicts (title, url, seendate, domain, ...)

    Raises:
        Exception on failure.
    """

    params = {
        "query": query,
        "mode": "artlist",
        "format": "json",
        "maxrecords": maxrecords,
        "timespan": timespan,
        "sort": "datedesc",
    }

    # Avoid long start delays: keep connect timeout shorter than read timeout.
    connect_t = min(8.0, float(GDELT_TIMEOUT))
    read_t = float(GDELT_TIMEOUT)

    sess = get_session()
    r = safe_get(sess, GDELT_ENDPOINT, params=params, timeout=(connect_t, read_t))

    try:
        js = r.json()
    except Exception as e:
        raise RuntimeError(f"GDELT invalid JSON: {e!r}") from e

    arts = js.get("articles") or []
    if not isinstance(arts, list):
        return []
    return arts
