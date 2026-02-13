from __future__ import annotations

import csv
import io
import logging

from config import STOOQ_LATEST_URL, REQUEST_TIMEOUT
from http_client import get_session, safe_get

log = logging.getLogger(__name__)


def fetch_xauusd_stooq_latest() -> dict | None:
    """Fetch latest XAUUSD bar from Stooq.

    Returns dict: {date,time,open,high,low,close} or None.

    Important:
    Stooq is a key dependency for the dashboard. In some environments, the SOCKS
    proxy can break TLS handshakes; safe_get() will transparently retry direct.
    """

    sess = get_session()
    try:
        r = safe_get(sess, STOOQ_LATEST_URL, timeout=REQUEST_TIMEOUT)
        r.raise_for_status()

        f = io.StringIO(r.text)
        reader = csv.DictReader(f)
        rows = list(reader)
        if not rows:
            return None

        row = rows[0]
        # Stooq returns strings; keep numeric values as floats where possible
        out = {
            "date": row.get("Date"),
            "time": row.get("Time"),
        }
        for k in ["Open", "High", "Low", "Close"]:
            try:
                out[k.lower()] = float(row.get(k))
            except Exception:
                out[k.lower()] = row.get(k)
        return out

    except Exception as e:
        log.warning("Failed to fetch XAUUSD price | url=%s | reason=%s", STOOQ_LATEST_URL, repr(e))
        return None
