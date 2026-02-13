from __future__ import annotations

import json
import logging
from typing import Any

import requests

from config import OLLAMA_URL, OLLAMA_MODEL, REQUEST_TIMEOUT

log = logging.getLogger(__name__)


def _safe_list(x):
    return x if isinstance(x, list) else []


def _pack(items: list[dict], max_with_snippet: int = 40, max_titles_only: int = 120) -> list[dict]:
    """Pack items for LLM:
    - First N items include title+snippet+source
    - Remaining items (up to M) include only title+source to keep the prompt small
    """
    items = _safe_list(items)
    packed: list[dict] = []
    for i, it in enumerate(items):
        if i < max_with_snippet:
            packed.append(
                {
                    "title": (it.get("title") or "")[:220],
                    "source": it.get("source") or it.get("domain") or "",
                    "snippet": (it.get("snippet") or "")[:600],
                    "url": (it.get("url") or "")[:1000],
                }
            )
        elif i < max_titles_only:
            packed.append(
                {
                    "title": (it.get("title") or "")[:220],
                    "source": it.get("source") or it.get("domain") or "",
                    "url": (it.get("url") or "")[:1000],
                }
            )
        else:
            break
    return packed


def _heuristic_fundamental(fundamental_items: list[dict]) -> str:
    fund = _safe_list(fundamental_items)
    titles = [x.get("title", "") for x in fund if x.get("title")]
    if not titles:
        return "خبر قابل‌اعتمادی از منابع تعریف‌شده دریافت نشد."
    return " ".join(["خلاصه فاندامنتال:"] + [("؛ ".join(titles[:6]) + ".")])


def _heuristic_technical(technical_items: list[dict], indicators: dict | None) -> str:
    tech = _safe_list(technical_items)
    titles = [x.get("title", "") for x in tech if x.get("title")]
    if titles:
        return " ".join(["خلاصه تکنیکال:"] + [("؛ ".join(titles[:6]) + ".")])

    ind = indicators if isinstance(indicators, dict) else {}
    sig = (ind.get("signal") or "WAIT")
    trend = (ind.get("trend") or "NEUTRAL")
    rsi = ind.get("rsi14")
    macd = ind.get("macd")
    parts = [f"سیگنال شاخص‌ها: {sig}", f"روند: {trend}"]
    if rsi is not None:
        parts.append(f"RSI(14): {rsi}")
    if macd is not None:
        parts.append(f"MACD: {macd}")
    return "خلاصه تکنیکال (بدون خبر تکنیکال قابل‌دریافت): " + " | ".join(parts) + "."


def summarize_dashboard(
    fundamental_items: list[dict],
    technical_items: list[dict],
    indicators: dict | None,
) -> dict[str, Any]:
    """Return:
    {
      "fundamental_summary": "...",
      "technical_summary": "...",
      "important_headlines": [{"title": "...", "url": "...", "category":"FUND|TECH", ...}]
    }
    """

    prompt = f"""
You are a financial news analyst. Summarize gold (XAUUSD) news for a dashboard in Persian (fa).

Rules:
- Write exactly ONE paragraph for fundamental summary (fa).
- Write exactly ONE paragraph for technical summary (fa).
- Use ALL provided items (they are already packed); do not say 'not enough data' unless lists are empty.
- If technical_items is empty, base the technical paragraph on the provided indicators.
- Output MUST be a single JSON object with keys:
  fundamental_summary (string),
  technical_summary (string),
  important_headlines (list of up to 8 objects with: title, url, category(FUND/TECH), importance(HIGH/LOW), direction(POS/NEG/NEU), why)
- No markdown.
"""

    body = {
        "model": OLLAMA_MODEL,
        "prompt": json.dumps(
            {
                "prompt": prompt,
                "fundamental_items": _pack(fundamental_items),
                "technical_items": _pack(technical_items),
                "indicators": indicators if isinstance(indicators, dict) else {},
            },
            ensure_ascii=False,
        ),
        "stream": False,
        "options": {"temperature": 0.2},
    }

    try:
        r = requests.post(OLLAMA_URL, json=body, timeout=REQUEST_TIMEOUT * 10)
        r.raise_for_status()
        out = (r.json().get("response", "") or "").strip()

        s = out.find("{")
        e = out.rfind("}")
        if s == -1 or e == -1:
            raise ValueError("Dashboard LLM output is not JSON")

        data = json.loads(out[s : e + 1])

        data["fundamental_summary"] = str(data.get("fundamental_summary") or "").strip()
        data["technical_summary"] = str(data.get("technical_summary") or "").strip()

        ih = data.get("important_headlines") or []
        if not isinstance(ih, list):
            ih = []
        cleaned = []
        for x in ih[:8]:
            if not isinstance(x, dict):
                continue
            cat = str(x.get("category") or "FUND").upper()
            cleaned.append(
                {
                    "title": str(x.get("title") or "")[:240],
                    "url": str(x.get("url") or "")[:1000],
                    "category": "TECH" if cat.startswith("TECH") else "FUND",
                    "importance": "HIGH" if str(x.get("importance") or "LOW").upper() == "HIGH" else "LOW",
                    "direction": (str(x.get("direction") or "NEU").upper() if str(x.get("direction") or "NEU").upper() in {"POS", "NEG", "NEU"} else "NEU"),
                    "why": str(x.get("why") or "")[:280],
                }
            )

        data["important_headlines"] = cleaned

        # Fallback if model returns empty
        if not data["fundamental_summary"]:
            data["fundamental_summary"] = _heuristic_fundamental(fundamental_items)
        if not data["technical_summary"]:
            data["technical_summary"] = _heuristic_technical(technical_items, indicators)

        return data

    except Exception as e:
        log.warning("Dashboard LLM unavailable; using heuristic summary | err=%r", e)
        return {
            "fundamental_summary": _heuristic_fundamental(fundamental_items),
            "technical_summary": _heuristic_technical(technical_items, indicators),
            "important_headlines": [],
        }
