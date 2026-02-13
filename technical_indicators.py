from __future__ import annotations

import csv
import io
import logging
from typing import Any, Dict, List, Optional

from config import REQUEST_TIMEOUT, STOOQ_HISTORY_URL
from http_client import get_session, safe_get

log = logging.getLogger(__name__)

OHLC = Dict[str, Any]


def fetch_xauusd_history(max_rows: int = 300) -> List[OHLC]:
    """Fetch historical daily XAUUSD bars from Stooq.

    Returns a list of dicts: {date, open, high, low, close}

    Notes:
    - Stooq CSV is sorted descending by date; we return ascending.
    - We keep only the most recent `max_rows`.
    """
    sess = get_session()
    r = safe_get(sess, STOOQ_HISTORY_URL, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()

    f = io.StringIO(r.text)
    reader = csv.DictReader(f)
    rows = list(reader)
    if not rows:
        return []

    out: List[OHLC] = []
    # Stooq returns most recent first. Reverse into ascending order.
    for row in reversed(rows[:max_rows]):
        try:
            out.append(
                {
                    "date": row.get("Date"),
                    "open": float(row.get("Open")),
                    "high": float(row.get("High")),
                    "low": float(row.get("Low")),
                    "close": float(row.get("Close")),
                }
            )
        except Exception:
            # Skip malformed rows
            continue

    return out


def _ema_series(values: List[float], period: int) -> List[Optional[float]]:
    """Compute EMA series. Returns list same length as `values`."""
    if not values:
        return []
    if period <= 1:
        return [float(v) for v in values]
    k = 2 / (period + 1)
    ema = float(values[0])
    out: List[Optional[float]] = [ema]
    for v in values[1:]:
        v = float(v)
        ema = (v * k) + (ema * (1 - k))
        out.append(ema)
    return out


def _ema_last(values: List[float], period: int) -> Optional[float]:
    s = _ema_series(values, period)
    return s[-1] if s else None


def _rsi_series(closes: List[float], period: int = 14) -> List[Optional[float]]:
    """RSI (Wilder) series. Returns list same length as closes."""
    n = len(closes)
    if n == 0:
        return []
    if period <= 0:
        return [None] * n

    # Deltas
    deltas = [0.0]
    for i in range(1, n):
        deltas.append(float(closes[i]) - float(closes[i - 1]))

    gains = [max(d, 0.0) for d in deltas]
    losses = [max(-d, 0.0) for d in deltas]

    out: List[Optional[float]] = [None] * n

    if n <= period:
        return out

    # Initial average gain/loss (exclude the first delta at index 0)
    avg_gain = sum(gains[1 : period + 1]) / period
    avg_loss = sum(losses[1 : period + 1]) / period

    def _rsi_from_avgs(ag: float, al: float) -> float:
        if al == 0:
            return 100.0
        rs = ag / al
        return 100.0 - (100.0 / (1.0 + rs))

    out[period] = _rsi_from_avgs(avg_gain, avg_loss)

    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i] = _rsi_from_avgs(avg_gain, avg_loss)

    return out


def _rsi_last(closes: List[float], period: int = 14) -> Optional[float]:
    s = _rsi_series(closes, period)
    for v in reversed(s):
        if v is not None:
            return v
    return None


def _macd_series(
    closes: List[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> Dict[str, List[Optional[float]]]:
    """MACD series: line, signal, hist. Lists are same length as `closes`."""
    if not closes:
        return {"line": [], "signal": [], "hist": []}

    ema_fast = _ema_series(closes, fast)
    ema_slow = _ema_series(closes, slow)

    macd_line: List[Optional[float]] = []
    for f, s in zip(ema_fast, ema_slow):
        if f is None or s is None:
            macd_line.append(None)
        else:
            macd_line.append(float(f) - float(s))

    # Signal EMA over macd_line, but skip Nones by forward-filling.
    # For simplicity, we treat missing as 0 until values exist.
    macd_filled = [0.0 if v is None else float(v) for v in macd_line]
    signal_line = _ema_series(macd_filled, signal)

    hist: List[Optional[float]] = []
    for m, sig in zip(macd_line, signal_line):
        if m is None or sig is None:
            hist.append(None)
        else:
            hist.append(float(m) - float(sig))

    return {"line": macd_line, "signal": signal_line, "hist": hist}


def _macd_last(closes: List[float]) -> tuple[Optional[float], Optional[float], Optional[float]]:
    s = _macd_series(closes)
    line = s["line"][-1] if s["line"] else None
    sig = s["signal"][-1] if s["signal"] else None
    hist = s["hist"][-1] if s["hist"] else None
    return line, sig, hist


def _atr_last(highs: List[float], lows: List[float], closes: List[float], period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    trs: List[float] = []
    for i in range(1, len(closes)):
        h = highs[i]
        l = lows[i]
        pc = closes[i - 1]
        tr = max(h - l, abs(h - pc), abs(l - pc))
        trs.append(tr)
    if len(trs) < period:
        return None
    return sum(trs[-period:]) / period


def compute_indicators(
    bars: Optional[List[OHLC]] = None,
    lookback: int = 60,
) -> Dict[str, Any]:
    """Compute indicators for XAUUSD.

    If `bars` is None, fetches bars from Stooq.

    Returns a dict compatible with the dashboard.
    """
    try:
        if bars is None:
            bars = fetch_xauusd_history()
        if not bars:
            return {"ok": False, "reason": "no_price_bars"}

        closes = [float(b["close"]) for b in bars]
        highs = [float(b["high"]) for b in bars]
        lows = [float(b["low"]) for b in bars]

        ema9 = _ema_last(closes, 9)
        ema21 = _ema_last(closes, 21)
        rsi14 = _rsi_last(closes, 14)
        macd_line, macd_signal, macd_hist = _macd_last(closes)
        atr14 = _atr_last(highs, lows, closes, 14)

        # Trend + momentum heuristics
        trend = "BULLISH" if (ema9 is not None and ema21 is not None and ema9 > ema21) else "BEARISH"
        momentum = "BULLISH" if (macd_hist is not None and macd_hist > 0) else "BEARISH"
        signal = "WAIT"
        if trend == "BULLISH" and momentum == "BULLISH":
            signal = "BUY"
        elif trend == "BEARISH" and momentum == "BEARISH":
            signal = "SELL"

        # Series for sparklines
        lb = max(10, int(lookback))
        close_series = closes[-lb:]
        rsi_series_full = _rsi_series(closes, 14)
        rsi_series = rsi_series_full[-lb:] if rsi_series_full else []
        macd_series_full = _macd_series(closes)
        macd_hist_series = macd_series_full["hist"][-lb:] if macd_series_full.get("hist") else []

        return {
            "ok": True,
            "bars": bars[-lb:],
            "lookback": lb,
            "ema9": ema9,
            "ema21": ema21,
            "rsi14": rsi14,
            "macd_line": macd_line,
            "macd_signal": macd_signal,
            "macd_hist": macd_hist,
            "atr14": atr14,
            "trend": trend,
            "momentum": momentum,
            "signal": signal,
            "close_series": close_series,
            "rsi_series": rsi_series,
            "macd_hist_series": macd_hist_series,
        }

    except Exception as e:
        log.warning("Failed to compute indicators | reason=%s", repr(e))
        return {"ok": False, "reason": repr(e)}
