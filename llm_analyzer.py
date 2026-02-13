"""Trade-signal analyzer using a local Ollama endpoint.

The job writes its output into the dashboard (action + confidence + reasons).
This module is hardened: it never throws to the caller.
"""

from __future__ import annotations

import json
import logging
from typing import List, Dict, Any

import requests

from config import OLLAMA_URL, OLLAMA_MODEL, REQUEST_TIMEOUT

log = logging.getLogger("llm_analyzer")

SYSTEM_PROMPT = """تو یک تحلیل‌گر اخبار بازار طلا هستی.
بر اساس اخبار ورودی، فقط یک JSON برگردان با این کلیدها:
- score: عدد بین 0..1 (شدت سیگنال)
- label: یکی از BUY, SELL, NOT
- risk_mode: بولین (اگر شرایط پرریسک است)
- risk_confidence: عدد بین 0..1
- reasons: لیستی از 2 تا 5 دلیل کوتاه
مهم: خروجی فقط JSON خالص باشد و هیچ متن اضافه‌ای نداشته باشد.
"""


def _fallback(reason: str = "LLM unavailable") -> Dict[str, Any]:
    return {
        "score": 0.0,
        "label": "NOT",
        "risk_mode": True,
        "risk_confidence": 0.2,
        "reasons": [reason],
        "summary": "تحلیل هوش مصنوعی در دسترس نیست",
    }


def _extract_json(text: str) -> Dict[str, Any] | None:
    if not text:
        return None
    t = text.strip()
    # Try direct parse
    try:
        obj = json.loads(t)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    # Try to find the first {...} block
    start = t.find("{")
    end = t.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            obj = json.loads(t[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            return None
    return None


def analyze(articles: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Analyze all articles and return a trade decision.

    Never raises: returns a safe fallback structure on any failure.
    """
    try:
        lines = []
        for a in (articles or [])[:30]:
            title = (a.get("title") or "").strip()
            src = (a.get("source") or "").strip()
            cat = (a.get("category") or "").strip()
            if not title:
                continue
            lines.append(f"- [{cat}] {title} ({src})")

        user_prompt = "\n".join(lines) if lines else "هیچ خبری موجود نیست."

        body = {
            "model": OLLAMA_MODEL,
            "stream": False,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "options": {
                "temperature": 0.2,
            },
        }

        r = requests.post(OLLAMA_URL, json=body, timeout=REQUEST_TIMEOUT * 6)
        r.raise_for_status()
        data = r.json()
        content = (
            data.get("message", {}).get("content")
            or data.get("response")
            or ""
        )

        obj = _extract_json(content)
        if not obj:
            log.warning("LLM returned non-JSON. content=%r", content[:200])
            return _fallback("LLM bad output")

        # Normalize fields
        label = str(obj.get("label") or "NOT").upper()
        if label not in {"BUY", "SELL", "NOT"}:
            label = "NOT"

        out = {
            "score": float(obj.get("score") or 0.0),
            "label": label,
            "risk_mode": bool(obj.get("risk_mode", False)),
            "risk_confidence": float(obj.get("risk_confidence") or 0.0),
            "reasons": obj.get("reasons") if isinstance(obj.get("reasons"), list) else [],
            "summary": obj.get("summary") or "",
        }
        # Basic clamps
        out["score"] = max(0.0, min(1.0, out["score"]))
        out["risk_confidence"] = max(0.0, min(1.0, out["risk_confidence"]))

        if not out["reasons"]:
            out["reasons"] = ["بدون دلیل کافی"]

        return out

    except Exception as e:
        log.error("LLM analyze failed: %r", e)
        return _fallback()


def safe_analyze(articles: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Backwards compatible alias."""
    return analyze(articles)
