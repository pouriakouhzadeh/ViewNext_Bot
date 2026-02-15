from __future__ import annotations

import csv
import io
import json
import logging
from datetime import datetime, timezone

from config import STOOQ_LATEST_URL, REQUEST_TIMEOUT
from http_client import get_session, safe_get

log = logging.getLogger(__name__)


def _try_float(x):
    try:
        if x is None:
            return None
        return float(x)
    except Exception:
        return None


def _year_from_date(s: str | None) -> int | None:
    if not s:
        return None
    s = str(s).strip()
    if len(s) >= 4 and s[:4].isdigit():
        try:
            return int(s[:4])
        except Exception:
            return None
    return None


def _stooq_latest_url(symbol: str) -> str:
    """Build Stooq latest URL for a given symbol.

    Keeps compatibility with MARKET_AI_STOOQ_LATEST_URL override.
    """
    if "stooq.com/q/l/?" in (STOOQ_LATEST_URL or "") and "s=" in (STOOQ_LATEST_URL or ""):
        parts = STOOQ_LATEST_URL.split("s=", 1)
        tail = parts[1]
        if "&" in tail:
            tail = "&" + tail.split("&", 1)[1]
        else:
            tail = ""
        return parts[0] + "s=" + symbol + tail

    return f"https://stooq.com/q/l/?s={symbol}&f=sd2t2ohlc&h&e=csv"


def _parse_stooq_latest_csv(text: str) -> dict | None:
    f = io.StringIO(text or "")
    reader = csv.DictReader(f)
    rows = list(reader)
    if not rows:
        return None
    row = rows[0]
    return {
        "date": (row.get("Date") or "").strip() or None,
        "time": (row.get("Time") or "").strip() or None,
        "open": _try_float(row.get("Open")),
        "high": _try_float(row.get("High")),
        "low": _try_float(row.get("Low")),
        "close": _try_float(row.get("Close")),
    }


def _is_plausible_gold_price(price: dict | None) -> bool:
    """Reject obviously wrong series (e.g., historical fixed $19.39 gold price)."""
    if not price:
        return False
    close = price.get("close")
    yr = _year_from_date(price.get("date"))
    if close is None:
        return False
    if close < 100.0 or close > 20000.0:
        return False
    if yr is not None and yr < 1990:
        return False
    return True


def _fetch_stooq_latest(symbol: str) -> dict | None:
    sess = get_session()
    url = _stooq_latest_url(symbol)
    r = safe_get(sess, url, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    parsed = _parse_stooq_latest_csv(r.text)
    if not parsed:
        return None
    parsed.update({"symbol": "XAUUSD", "source": "stooq", "raw_symbol": symbol})
    return parsed


def _fetch_yahoo_quote() -> dict | None:
    """Fallback: Yahoo Finance quote for XAUUSD (no API key)."""
    sess = get_session()
    url = "https://query1.finance.yahoo.com/v7/finance/quote?symbols=XAUUSD=X"
    r = safe_get(sess, url, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    data = json.loads(r.text or "{}")
    q = ((data.get("quoteResponse") or {}).get("result") or [None])[0] or {}

    price = _try_float(q.get("regularMarketPrice"))
    if price is None:
        return None

    # Convert market timestamp to UTC date/time for the UI.
    ts = q.get("regularMarketTime")
    dt = None
    try:
        if ts is not None:
            dt = datetime.fromtimestamp(int(ts), tz=timezone.utc)
    except Exception:
        dt = None
    if dt is None:
        dt = datetime.now(timezone.utc)

    return {
        "symbol": "XAUUSD",
        "source": "yahoo",
        "date": dt.date().isoformat(),
        "time": dt.strftime("%H:%M:%S"),
        "open": _try_float(q.get("regularMarketOpen")),
        "high": _try_float(q.get("regularMarketDayHigh")),
        "low": _try_float(q.get("regularMarketDayLow")),
        "close": price,
    }


def fetch_xauusd_stooq_latest() -> dict:
    """Fetch latest XAUUSD price for the dashboard.

    Always returns a dict with a stable schema:
      { ok, symbol, source, date, time, open, high, low, close, reason? }

    Never raises.
    """

    # Stooq can expose multiple namespaces. Try a few and pick a plausible one.
    stooq_candidates = ["xauusd", "xauusd.f", "xauusd.i", "xauusd=c"]

    last_err = None
    for sym in stooq_candidates:
        try:
            p = _fetch_stooq_latest(sym)
            if _is_plausible_gold_price(p):
                return {"ok": True, **p}
        except Exception as e:
            last_err = e
            continue

    # Fallback to Yahoo
    try:
        p = _fetch_yahoo_quote()
        if _is_plausible_gold_price(p):
            return {"ok": True, **p}
    except Exception as e:
        last_err = e

    reason = "price_unavailable"
    if last_err:
        reason = f"price_unavailable: {type(last_err).__name__}"
    return {
        "ok": False,
        "symbol": "XAUUSD",
        "source": "",
        "date": None,
        "time": None,
        "open": None,
        "high": None,
        "low": None,
        "close": None,
        "reason": reason,
    }
