"""ViewNext Market AI (ensemble + translation).

Core idea
---------
We want stable + more reliable outputs than a single prompt/model call.

Pipeline per run:
1) Two base analyst models independently produce a structured *English* JSON.
2) A reconcile model merges them into a single calibrated JSON.
3) A dedicated translation model translates only display fields to Persian.

The output is used for:
- /signal (trading bot)
- /dashboard (web UI)

This module is hardened and must not raise.
"""

from __future__ import annotations

import hashlib
import logging
import math
import time
from typing import Any, Optional

from config import (
    HEADLINE_TRANSLATE_MAX,
    OLLAMA_ANALYST_MODELS,
    OLLAMA_RECONCILE_MODEL,
    OLLAMA_TRANSLATE_FALLBACK,
    OLLAMA_TRANSLATE_MODEL,
    REQUEST_TIMEOUT,
)

from ollama_client import generate_json, list_local_models
from prompt_bank import VARIANTS, build_analyst_prompt, build_reconcile_prompt, build_translate_prompt

log = logging.getLogger(__name__)


def _safe_list(x) -> list:
    return x if isinstance(x, list) else []


def _pack_items(items: list[dict], max_with_snippet: int = 28, max_titles_only: int = 90) -> list[dict]:
    """Pack items for LLM prompt size control."""
    items = _safe_list(items)
    packed: list[dict] = []
    for i, it in enumerate(items):
        if i < max_with_snippet:
            packed.append(
                {
                    "title": (it.get("title") or "")[:220],
                    "source": it.get("source") or it.get("domain") or "",
                    "snippet": (it.get("snippet") or "")[:520],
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


def _indicators_for_prompt(indicators: dict | None) -> dict:
    if not isinstance(indicators, dict):
        return {}
    # Keep only scalar fields; drop series to reduce token usage.
    drop_keys = {"bars", "series", "close_series", "rsi_series", "macd_series", "macd_signal_series", "macd_hist_series"}
    out = {}
    for k, v in indicators.items():
        if k in drop_keys:
            continue
        if isinstance(v, (int, float, str, bool)) or v is None:
            out[k] = v
    return out


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _as_float(x: Any, default: float = 0.0) -> float:
    try:
        if x is None:
            return float(default)
        return float(x)
    except Exception:
        return float(default)


def _normalize_probabilities(p_up: float, p_down: float, p_range: float) -> tuple[float, float, float]:
    p_up = _clamp(p_up, 0.0, 1.0)
    p_down = _clamp(p_down, 0.0, 1.0)
    p_range = _clamp(p_range, 0.0, 1.0)
    s = p_up + p_down + p_range
    if s <= 1e-9:
        return 0.34, 0.33, 0.33
    return p_up / s, p_down / s, p_range / s


def _normalize_pressures(buy: float, sell: float, neu: float) -> tuple[int, int, int]:
    buy = max(0.0, buy)
    sell = max(0.0, sell)
    neu = max(0.0, neu)
    s = buy + sell + neu
    if s <= 1e-9:
        return 34, 33, 33
    buy_i = int(round(buy * 100.0 / s))
    sell_i = int(round(sell * 100.0 / s))
    neu_i = 100 - buy_i - sell_i
    # Clamp after rounding
    buy_i = max(0, min(100, buy_i))
    sell_i = max(0, min(100, sell_i))
    neu_i = max(0, min(100, neu_i))
    # Fix rounding drift
    drift = 100 - (buy_i + sell_i + neu_i)
    if drift != 0:
        neu_i = max(0, min(100, neu_i + drift))
    return buy_i, sell_i, neu_i


def _derive_levels_from_indicators(ind: dict) -> dict:
    """Reasonable fallback levels using indicator values."""
    bb_u = _as_float(ind.get("bb_upper"), math.nan)
    bb_l = _as_float(ind.get("bb_lower"), math.nan)
    sma20 = _as_float(ind.get("sma20"), math.nan)
    sma50 = _as_float(ind.get("sma50"), math.nan)

    def nan_to_none(x: float) -> float | None:
        return None if (isinstance(x, float) and math.isnan(x)) else float(x)

    support1 = nan_to_none(bb_l)
    resistance1 = nan_to_none(bb_u)
    support2 = nan_to_none(min(sma20, sma50) if not (math.isnan(sma20) or math.isnan(sma50)) else sma50)
    resistance2 = nan_to_none(max(sma20, sma50) if not (math.isnan(sma20) or math.isnan(sma50)) else sma20)

    trend = str(ind.get("trend") or "NEUTRAL").upper()
    bias = "range"
    if "BULL" in trend:
        bias = "bullish"
    elif "BEAR" in trend:
        bias = "bearish"

    return {
        "support1": support1,
        "support2": support2,
        "resistance1": resistance1,
        "resistance2": resistance2,
        "bias": bias,
    }


def _normalize_analysis(obj: dict, *, indicators: dict, fund_items: list[dict], tech_items: list[dict]) -> dict:
    """Normalize/patch a model JSON into our strict schema."""

    signal = str(obj.get("signal") or "").upper().strip()
    score = _clamp(_as_float(obj.get("score"), 0.0), -1.0, 1.0)
    if signal not in {"BUY", "SELL", "WAIT"}:
        # derive from score
        if score >= 0.2:
            signal = "BUY"
        elif score <= -0.2:
            signal = "SELL"
        else:
            signal = "WAIT"

    p_up, p_down, p_range = _normalize_probabilities(
        _as_float(obj.get("p_up"), 0.34),
        _as_float(obj.get("p_down"), 0.33),
        _as_float(obj.get("p_range"), 0.33),
    )

    conf = _clamp(_as_float(obj.get("confidence"), 0.5), 0.0, 1.0)
    risk_mode = bool(obj.get("risk_mode", False))
    risk_conf = _clamp(_as_float(obj.get("risk_confidence"), 0.0), 0.0, 1.0)

    buy_p, sell_p, neu_p = _normalize_pressures(
        _as_float(obj.get("buy_pressure"), 34),
        _as_float(obj.get("sell_pressure"), 33),
        _as_float(obj.get("neutral_pressure"), 33),
    )

    fund_sum = str(obj.get("fundamental_summary_en") or "").strip()
    tech_sum = str(obj.get("technical_summary_en") or "").strip()
    reasons = obj.get("reasons_en") if isinstance(obj.get("reasons_en"), list) else []
    reasons = [str(x)[:240] for x in reasons if str(x).strip()][:6]

    important = obj.get("important") if isinstance(obj.get("important"), list) else []
    cleaned_imp: list[dict] = []
    for it in important[:6]:
        if not isinstance(it, dict):
            continue
        url = str(it.get("url") or "").strip()[:1000]
        if not url:
            continue
        cat = str(it.get("category") or "FUND").upper()
        if cat not in {"FUND", "TECH"}:
            cat = "FUND"
        direction = str(it.get("direction") or "NEUTRAL").upper()
        if direction not in {"UP", "DOWN", "NEUTRAL"}:
            direction = "NEUTRAL"
        importance = int(round(_clamp(_as_float(it.get("importance"), 50), 0.0, 100.0)))
        insight = str(it.get("insight_en") or "").strip()[:320]
        cleaned_imp.append(
            {
                "url": url,
                "importance": importance,
                "category": cat,
                "direction": direction,
                "insight_en": insight or "Key driver for gold price expectations.",
            }
        )

    # Ensure non-empty important list
    if not cleaned_imp:
        # Use first available item (fund preferred)
        first = (fund_items or tech_items or [{}])[0]
        cleaned_imp = [
            {
                "url": str(first.get("url") or "")[:1000] or "",
                "importance": 55,
                "category": "FUND" if (first.get("category") or "FUND").upper().startswith("FUND") else "TECH",
                "direction": "UP" if score > 0.15 else ("DOWN" if score < -0.15 else "NEUTRAL"),
                "insight_en": "No major new headline; market focus stays on existing drivers.",
            }
        ]

    levels = obj.get("levels") if isinstance(obj.get("levels"), dict) else {}
    fallback_levels = _derive_levels_from_indicators(indicators)
    out_levels = {
        "support1": levels.get("support1", fallback_levels.get("support1")),
        "support2": levels.get("support2", fallback_levels.get("support2")),
        "resistance1": levels.get("resistance1", fallback_levels.get("resistance1")),
        "resistance2": levels.get("resistance2", fallback_levels.get("resistance2")),
        "bias": str(levels.get("bias") or fallback_levels.get("bias") or "range"),
    }
    if out_levels["bias"] not in {"bullish", "bearish", "range"}:
        out_levels["bias"] = fallback_levels.get("bias") or "range"

    # Fallback summaries
    if not fund_sum:
        titles = [x.get("title") for x in fund_items if x.get("title")]
        if titles:
            fund_sum = "Key gold headlines: " + "; ".join([str(t)[:120] for t in titles[:5]]) + "."
        else:
            fund_sum = "No high-quality fundamental headline was fetched from the configured sources."
    if not tech_sum:
        sig = str(indicators.get("signal") or "WAIT")
        trend = str(indicators.get("trend") or "NEUTRAL")
        rsi = indicators.get("rsi14")
        tech_sum = f"Technical picture is {trend} with signal={sig}; RSI={rsi}."

    if not reasons:
        reasons = ["Balanced risk/reward", "Wait for confirmation", "Watch USD and yields"]

    return {
        "signal": signal,
        "score": score,
        "p_up": p_up,
        "p_down": p_down,
        "p_range": p_range,
        "confidence": conf,
        "risk_mode": risk_mode,
        "risk_confidence": risk_conf,
        "buy_pressure": buy_p,
        "sell_pressure": sell_p,
        "neutral_pressure": neu_p,
        "fundamental_summary_en": fund_sum,
        "technical_summary_en": tech_sum,
        "reasons_en": reasons,
        "important": cleaned_imp,
        "levels": out_levels,
    }


def _hash_text(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8", errors="ignore")).hexdigest()


def analyze_market(
    *,
    fund_items: list[dict],
    tech_items: list[dict],
    indicators: dict | None,
    price: dict | None,
    prev_context: dict | None = None,
    has_new: bool = True,
    variant_id: int = 0,
    time_budget_sec: float | None = None,
    time_budget: float | None = None,
    **kwargs,
) -> dict:
    """Main entry.

    Returns a dict with keys:
      - english: normalized analysis (English text fields)
      - persian: translated display fields (fa)
      - meta: debug/meta info (models used, timings)

    Never raises.
    """
    # Compatibility: some callers use time_budget instead of time_budget_sec
    if time_budget_sec is None and time_budget is not None:
        time_budget_sec = float(time_budget)

    t0 = time.time()
    ind_small = _indicators_for_prompt(indicators)
    indicators = indicators if isinstance(indicators, dict) else {}
    price = price if isinstance(price, dict) else {}

    fund_packed = _pack_items(fund_items)
    tech_packed = _pack_items(tech_items)

    prev_context = prev_context if isinstance(prev_context, dict) else {}

    # Keep only a small previous context to avoid prompt bloat.
    prev_small = {
        "prev_ts": prev_context.get("ts"),
        "previous_score": prev_context.get("score"),
        "previous_signal": prev_context.get("signal"),
        "previous_fundamental_summary_en": (prev_context.get("fundamental_summary_en") or "")[:800],
        "previous_technical_summary_en": (prev_context.get("technical_summary_en") or "")[:800],
    }

    variant = VARIANTS[variant_id % len(VARIANTS)]

    payload = {
        "instrument": "XAUUSD",
        "price": {
            "close": price.get("close"),
            "high": price.get("high"),
            "low": price.get("low"),
            "date": price.get("date"),
            "time": price.get("time"),
        },
        "indicators": ind_small,
        "fundamental_items": fund_packed,
        "technical_items": tech_packed,
        "prev": prev_small,
        "has_new": bool(has_new),
    }

    meta: dict[str, Any] = {
        "variant": {"id": variant.id, "name": variant.name},
        "models": [],
        "warnings": [],
        "elapsed_sec": None,
    }

    # --- stage 1: base analysts ---
    candidates: list[dict] = []
    used_models: list[str] = []

    per_call_timeout = None
    if time_budget_sec is not None:
        # keep a portion for translate
        per_call_timeout = max(8.0, min(28.0, float(time_budget_sec) / 3.0))

    for m in OLLAMA_ANALYST_MODELS[:3]:
        prompt = build_analyst_prompt(payload=payload, variant=variant)
        obj, res = generate_json(
            model=m,
            prompt=prompt,
            temperature=0.22,
            top_p=0.9,
            timeout=per_call_timeout,
        )
        meta["models"].append({"stage": "analyst", "model": m, "ok": bool(obj), "err": res.error, "sec": res.elapsed_sec})
        if obj and isinstance(obj, dict):
            candidates.append(obj)
            used_models.append(m)

    # --- stage 2: reconcile ---
    final_en: dict | None = None
    if candidates:
        if OLLAMA_RECONCILE_MODEL:
            prompt = build_reconcile_prompt(payload=payload, candidates=candidates)
            obj, res = generate_json(
                model=OLLAMA_RECONCILE_MODEL,
                prompt=prompt,
                temperature=0.12,
                top_p=0.9,
                timeout=(per_call_timeout or (REQUEST_TIMEOUT * 8)),
            )
            meta["models"].append({"stage": "reconcile", "model": OLLAMA_RECONCILE_MODEL, "ok": bool(obj), "err": res.error, "sec": res.elapsed_sec})
            if obj and isinstance(obj, dict):
                final_en = obj
                used_models.append(OLLAMA_RECONCILE_MODEL)
            else:
                meta["warnings"].append("reconcile_failed")
                final_en = candidates[0]
        else:
            final_en = candidates[0]
    else:
        meta["warnings"].append("no_llm_candidates")
        final_en = {}

    # --- normalize english output ---
    final_en_norm = _normalize_analysis(final_en or {}, indicators=indicators, fund_items=fund_items, tech_items=tech_items)

    # Include headlines (English titles) for translation
    final_en_norm["headline_titles"] = {
        "fund": [str(x.get("title") or "")[:220] for x in fund_items[:HEADLINE_TRANSLATE_MAX]],
        "tech": [str(x.get("title") or "")[:220] for x in tech_items[:HEADLINE_TRANSLATE_MAX]],
    }

    # --- stage 3: translate display fields ---
    # NOTE:
    # In real deployments the dedicated translate model may not be installed.
    # Ollama commonly returns HTTP 404 for "model not found".
    # We therefore try multiple models until one succeeds.

    local_models = list_local_models()
    primary_translate = (OLLAMA_TRANSLATE_MODEL or "").strip()
    fallback_translate = (OLLAMA_TRANSLATE_FALLBACK or "").strip()

    if primary_translate and local_models and primary_translate not in local_models:
        meta["warnings"].append("translate_model_not_found_locally")

    # Build a robust list of candidate translation models.
    # Order: primary translate model, then fallback, then models that responded in this run.
    cand_models: list[str] = []
    for m in [primary_translate, fallback_translate] + used_models + OLLAMA_ANALYST_MODELS:
        m = (m or "").strip()
        if not m:
            continue
        if m not in cand_models:
            cand_models.append(m)

    tr_prompt = build_translate_prompt(english=final_en_norm, max_titles=HEADLINE_TRANSLATE_MAX)

    tr_obj = None
    tr_used_model = ""
    tr_last_err = None
    for m in cand_models[:5]:
        obj, res = generate_json(
            model=m,
            prompt=tr_prompt,
            temperature=0.05,
            top_p=0.9,
            # give translate a bit more time than an analyst call (still bounded)
            timeout=max(12.0, float(per_call_timeout or 22.0)),
        )
        meta["models"].append({"stage": "translate", "model": m, "ok": bool(obj), "err": res.error, "sec": res.elapsed_sec})
        if obj and isinstance(obj, dict):
            tr_obj = obj
            tr_used_model = m
            break
        tr_last_err = res.error

    if not tr_obj:
        meta["translate_error"] = (str(tr_last_err) or "")[:240]

    persian: dict[str, Any] = {}
    if tr_obj and isinstance(tr_obj, dict):
        persian = tr_obj
    else:
        meta["warnings"].append("translate_failed")
        # IMPORTANT: even if translation fails, populate headline arrays so UI isn't empty.
        persian = {
            "fundamental_summary_fa": "".join(["خلاصه فاندامنتال: ", (final_en_norm.get("fundamental_summary_en") or "")[:600]]),
            "technical_summary_fa": "".join(["خلاصه تکنیکال: ", (final_en_norm.get("technical_summary_en") or "")[:600]]),
            "reasons_fa": [],
            "important_fa": [],
            "fund_headlines_fa": (final_en_norm.get("headline_titles") or {}).get("fund") or [],
            "tech_headlines_fa": (final_en_norm.get("headline_titles") or {}).get("tech") or [],
            "levels_fa": {"bias_fa": "", "note_fa": ""},
        }

    # post-normalize translation
    persian.setdefault("fundamental_summary_fa", "")
    persian.setdefault("technical_summary_fa", "")
    persian.setdefault("reasons_fa", [])
    persian.setdefault("important_fa", [])
    persian.setdefault("fund_headlines_fa", [])
    persian.setdefault("tech_headlines_fa", [])
    persian.setdefault("levels_fa", {"bias_fa": "", "note_fa": ""})

    if not isinstance(persian.get("reasons_fa"), list):
        persian["reasons_fa"] = []
    persian["reasons_fa"] = [str(x)[:240] for x in persian["reasons_fa"]][:6]

    # important list may be missing; build from english if needed
    if not isinstance(persian.get("important_fa"), list) or not persian.get("important_fa"):
        imp_fa = []
        for it in final_en_norm.get("important") or []:
            imp_fa.append(
                {
                    "url": it.get("url"),
                    "importance": it.get("importance"),
                    "category": it.get("category"),
                    "direction": it.get("direction"),
                    "insight_fa": "برداشت مدل: " + (it.get("insight_en") or "")[:220],
                }
            )
        persian["important_fa"] = imp_fa[:6]

    # Ensure at least 1 important item in Persian
    if not persian.get("important_fa"):
        persian["important_fa"] = [
            {
                "url": (fund_items[0].get("url") if fund_items else (tech_items[0].get("url") if tech_items else "")),
                "importance": 55,
                "category": "FUND" if fund_items else "TECH",
                "direction": "NEUTRAL",
                "insight_fa": "برداشت مدل: خبر قطعی جدیدی نیست؛ بازار روی محرک‌های قبلی متمرکز است.",
            }
        ]

    meta["elapsed_sec"] = time.time() - t0
    meta["models_used"] = used_models
    if tr_used_model:
        meta["translate_model"] = tr_used_model
    meta["fingerprint"] = _hash_text(str(final_en_norm.get("score")) + str(final_en_norm.get("fundamental_summary_en"))[:200])

    return {
        "english": final_en_norm,
        "persian": persian,
        "meta": meta,
    }
