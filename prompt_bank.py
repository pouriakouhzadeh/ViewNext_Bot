"""Prompt bank for ViewNext Market AI.

We keep prompts in a single place so:
- it is easy to iterate on prompt quality
- we can rotate styles (small variations) to avoid repetitive dashboard text

All prompts are written in English because the workflow is:
1) collect news in English
2) produce analysis in English
3) translate the final dashboard text to Persian (fa)
"""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class PromptVariant:
    """A prompt "style"/"angle" rotation.

    The model output must still be consistent and structured, but the
    wording of summaries can vary slightly.
    """

    id: int
    name: str
    focus: str
    writing_style: str


VARIANTS: list[PromptVariant] = [
    PromptVariant(
        id=0,
        name="macro_rates_usd",
        focus="Prioritize macro drivers (Fed policy, yields, USD, inflation) and how they affect XAUUSD.",
        writing_style="Crisp, newsroom tone. No hype."
    ),
    PromptVariant(
        id=1,
        name="risk_geopolitics",
        focus="Prioritize geopolitical / risk-off headlines and safe-haven flows for gold.",
        writing_style="Analyst tone. Mention cause->effect explicitly."
    ),
    PromptVariant(
        id=2,
        name="central_banks_flows",
        focus="Prioritize central bank demand, ETF flows, physical demand/supply, and positioning.",
        writing_style="Concise, factual."
    ),
    PromptVariant(
        id=3,
        name="technical_levels",
        focus="Prioritize technical structure (trend, momentum, RSI/MACD, supports/resistances).", 
        writing_style="Technical analyst tone, but still one paragraph."
    ),
    PromptVariant(
        id=4,
        name="scenario_planning",
        focus="Write with a simple base-case and one alternative scenario (if/then).",
        writing_style="Clear scenario language."
    ),
    PromptVariant(
        id=5,
        name="mean_reversion",
        focus="Prioritize overextension/mean-reversion signals and near-term range expectations.",
        writing_style="Short sentences. No fluff."
    ),
]


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def build_analyst_prompt(*, payload: dict, variant: PromptVariant) -> str:
    """Prompt for base analyst models (qwen/llama/...)

    The payload is injected as compact JSON.
    """

    return f"""
You are a senior market analyst specialized in **gold (XAUUSD)**.

TASK
Given the input JSON (news + indicators + previous context), output ONE JSON object ONLY.

FOCUS ROTATION (to keep dashboard text fresh but consistent)
- Focus: {variant.focus}
- Writing style: {variant.writing_style}

IMPORTANT RULES
1) Output must be VALID JSON only (no markdown, no commentary).
2) Write summaries in ENGLISH.
3) Exactly ONE paragraph for each summary field.
4) Always produce a trade signal (BUY/SELL/WAIT) and numerical probabilities.
5) Be conservative: do not flip the market direction versus previous_score unless evidence is strong.
6) If there are **no new articles** (has_new=false), keep the same core view but paraphrase and add one small extra insight from lower-importance items.
7) Do NOT copy raw titles verbatim in the "important" insights; paraphrase the meaning.
8) Numbers must be realistic; keep any provided prices unchanged.
9) In your summaries, explicitly connect **(headline -> driver -> price)**.
   Example: "... lifted US yields and the USD, which is typically bearish for gold..." and
   tie it back to the current price/levels given in the input JSON.

OUTPUT JSON SCHEMA (required keys)
{{
  "signal": "BUY|SELL|WAIT",
  "score": -1..1,                      // positive=up, negative=down
  "p_up": 0..1,
  "p_down": 0..1,
  "p_range": 0..1,                     // p_up + p_down + p_range = 1
  "confidence": 0..1,                  // overall confidence
  "risk_mode": true|false,
  "risk_confidence": 0..1,
  "buy_pressure": 0..100,
  "sell_pressure": 0..100,
  "neutral_pressure": 0..100,          // three pressures must sum to 100
  "fundamental_summary_en": "...",     // ONE paragraph
  "technical_summary_en": "...",       // ONE paragraph
  "reasons_en": ["...", "..."],        // 3..6 short reasons
  "important": [                       // 1..6 (must not be empty)
    {{
      "url": "...",
      "importance": 0..100,
      "category": "FUND|TECH",
      "direction": "UP|DOWN|NEUTRAL",
      "insight_en": "..."              // ONE short sentence
    }}
  ],
  "levels": {{
      "support1": number|null,
      "support2": number|null,
      "resistance1": number|null,
      "resistance2": number|null,
      "bias": "bullish|bearish|range"
  }}
}}

INPUT JSON
{_json(payload)}
""".strip()


def build_reconcile_prompt(*, payload: dict, candidates: list[dict]) -> str:
    """Prompt for the reconcile model (deepseek-r1).

    It receives candidate JSONs and produces the final JSON.
    """

    return f"""
You are the chief analyst for ViewNext (gold XAUUSD).

You are given:
- Input JSON (ground truth context)
- Candidate analyses from multiple models

Your job:
1) Reconcile them into ONE final JSON that follows the SAME schema as the candidates.
2) Improve numeric calibration (probabilities sum to 1; pressures sum to 100).
3) Prefer consistency with previous_score unless strong new evidence exists.
4) Ensure "important" list is NOT empty (at least 1).
5) Keep summaries strictly ONE paragraph each.
6) Output JSON only.

INPUT JSON
{_json(payload)}

CANDIDATES
{_json(candidates)}
""".strip()


def build_translate_prompt(*, english: dict, max_titles: int = 14) -> str:
    """Prompt for translation model (English -> Persian).

    We translate only display fields; we keep numbers and URLs unchanged.
    """

    # Keep the translation payload small.
    important = english.get("important") or []
    if isinstance(important, list):
        important = important[:6]
    else:
        important = []

    titles = english.get("headline_titles") or {}
    if not isinstance(titles, dict):
        titles = {}
    fund_titles = titles.get("fund") or []
    tech_titles = titles.get("tech") or []
    if isinstance(fund_titles, list):
        fund_titles = fund_titles[:max_titles]
    else:
        fund_titles = []
    if isinstance(tech_titles, list):
        tech_titles = tech_titles[:max_titles]
    else:
        tech_titles = []

    payload = {
        "fundamental_summary_en": english.get("fundamental_summary_en") or "",
        "technical_summary_en": english.get("technical_summary_en") or "",
        "reasons_en": english.get("reasons_en") or [],
        "important": important,
        "fund_headlines_en": fund_titles,
        "tech_headlines_en": tech_titles,
        "levels": english.get("levels") or {},
    }

    return f"""
You are a professional English to Persian (Farsi, fa) translator.

Translate the provided fields to Persian.

STRICT RULES
1) Output MUST be valid JSON only.
2) Keep all numbers, percentages, tickers (XAUUSD), and URLs EXACTLY unchanged.
3) Do NOT add new analysis. Only translate.
4) Use simple Persian suitable for a non-technical audience.
5) Keep each summary as ONE paragraph.

OUTPUT JSON KEYS
{{
  "fundamental_summary_fa": "...",
  "technical_summary_fa": "...",
  "reasons_fa": ["..."],
  "important_fa": [{{"url":"...","importance":0..100,"category":"FUND|TECH","direction":"UP|DOWN|NEUTRAL","insight_fa":"..."}}],
  "fund_headlines_fa": ["..."],
  "tech_headlines_fa": ["..."],
  "levels_fa": {{"bias_fa":"...","note_fa":"..."}}
}}

INPUT JSON
{_json(payload)}
""".strip()
