"""Ollama client helpers (hardened).

Why this exists:
- The project uses Ollama locally and must not crash if the LLM is slow/unavailable.
- We need robust JSON extraction and model fallbacks.

We primarily use the *Generate* endpoint (POST /api/generate) with `stream=false`.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import ast

import requests

from config import OLLAMA_URL, REQUEST_TIMEOUT

log = logging.getLogger(__name__)


def _extract_json(text: str) -> Optional[dict]:
    """Best-effort JSON object extraction from a model response."""
    if not text:
        return None
    t = text.strip()

    # Strip common code-fences
    if t.startswith("```") and t.endswith("```"):
        # Remove the first fence line and the last fence
        lines = t.splitlines()
        if len(lines) >= 3:
            t = "\n".join(lines[1:-1]).strip()

    # 1) Direct parse
    try:
        obj = json.loads(t)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    # 1.5) Python literal (handles single quotes, True/False/None)
    try:
        obj = ast.literal_eval(t)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    # 2) Try to find first {...} block
    s = t.find("{")
    e = t.rfind("}")
    if s != -1 and e != -1 and e > s:
        chunk = t[s : e + 1]
        try:
            obj = json.loads(chunk)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

        # Try Python literal on the chunk
        try:
            obj = ast.literal_eval(chunk)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

    return None


@dataclass
class OllamaResult:
    model: str
    text: str
    elapsed_sec: float
    ok: bool
    error: str | None = None


def generate_text(
    *,
    model: str,
    prompt: str,
    temperature: float = 0.2,
    top_p: float = 0.9,
    timeout: float | None = None,
    format_json: bool = False,
) -> OllamaResult:
    """Call Ollama generate endpoint and return text.

    This function never raises.
    """

    t0 = time.time()
    try:
        body: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": float(temperature),
                "top_p": float(top_p),
            },
        }
        if format_json:
            # Ollama supports JSON mode / structured outputs via "format": "json".
            # If the server/model doesn't support it, we still fall back to parsing.
            body["format"] = "json"

        r = requests.post(
            OLLAMA_URL,
            json=body,
            timeout=float(timeout or (REQUEST_TIMEOUT * 12)),
        )
        r.raise_for_status()
        data = r.json() if isinstance(r.json(), dict) else {}
        text = (data.get("response") or "").strip()
        return OllamaResult(
            model=model,
            text=text,
            elapsed_sec=time.time() - t0,
            ok=True,
        )
    except Exception as e:
        return OllamaResult(
            model=model,
            text="",
            elapsed_sec=time.time() - t0,
            ok=False,
            error=repr(e),
        )


def generate_json(
    *,
    model: str,
    prompt: str,
    temperature: float = 0.2,
    top_p: float = 0.9,
    timeout: float | None = None,
) -> tuple[Optional[dict], OllamaResult]:
    """Generate and parse JSON (dict). Never raises."""

    res = generate_text(
        model=model,
        prompt=prompt,
        temperature=temperature,
        top_p=top_p,
        timeout=timeout,
        format_json=True,
    )
    if not res.ok:
        return None, res
    obj = _extract_json(res.text)
    if obj is None:
        return None, OllamaResult(
            model=res.model,
            text=res.text,
            elapsed_sec=res.elapsed_sec,
            ok=False,
            error="non-json output",
        )
    return obj, res


_MODELS_CACHE: tuple[float, set[str]] | None = None


def list_local_models(cache_sec: int = 60) -> set[str]:
    """Return local model names via GET /api/tags.

    Cached because it may be called by each run.
    """

    global _MODELS_CACHE
    now = time.time()
    if _MODELS_CACHE is not None:
        ts, models = _MODELS_CACHE
        if now - ts <= cache_sec:
            return set(models)

    try:
        base = OLLAMA_URL.replace("/api/generate", "")
        url = base.rstrip("/") + "/api/tags"
        r = requests.get(url, timeout=float(REQUEST_TIMEOUT * 4))
        r.raise_for_status()
        data = r.json() if isinstance(r.json(), dict) else {}
        out: set[str] = set()
        for m in (data.get("models") or []):
            if isinstance(m, dict) and m.get("name"):
                out.add(str(m["name"]))
        _MODELS_CACHE = (now, out)
        return set(out)
    except Exception as e:
        log.debug("list_local_models failed: %r", e)
        return set()
