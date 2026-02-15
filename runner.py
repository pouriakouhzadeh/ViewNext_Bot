from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from article_parser import ArticleParser
from config import (
    INDICATOR_SAFETY_MIN_BARS,
    JOB_DEADLINE_SEC,
    LOG_LEVEL,
    MAX_ARTICLES_TO_SUMMARIZE,
    MAX_IMPORTANT_HEADLINES,
    PARSE_MAX_ARTICLES,
    VPN_MODE,
    VPN_RESTART_PAUSE_SEC,
    VPN_START_GRACE_SEC,
    VPN_STOP_GRACE_SEC,
    VPN_VERIFY_TIMEOUT_SEC,
)
from decision import decide
from logging_setup import get_logger
from market_ai_engine import analyze_market
from news_fetcher import NewsFetcher
from sources_manager import ensure_sources_state, load_sources
from storage import get_last_timestamp, get_previous_run_context, save_dashboard
from technical_indicators import compute_indicators
from vpn_manager import VPNManager

log = get_logger(__name__, LOG_LEVEL)


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _time_left(deadline_ts: float) -> float:
    return max(0.0, deadline_ts - time.monotonic())


def _merge_items(primary: List[dict], secondary: List[dict]) -> List[dict]:
    """Merge two item lists by URL.

    If the same URL appears in both lists, we prefer the one that has a longer
    snippet and a published timestamp.
    """
    by_url: Dict[str, dict] = {}

    def _score(it: dict) -> Tuple[int, int]:
        snippet_len = len((it.get("snippet") or ""))
        pub_ts = int(it.get("published_ts") or 0)
        return (pub_ts, snippet_len)

    for it in primary + secondary:
        url = (it.get("url") or "").strip()
        if not url:
            continue
        existing = by_url.get(url)
        if existing is None or _score(it) > _score(existing):
            by_url[url] = it

    merged = list(by_url.values())
    merged.sort(key=lambda x: int(x.get("published_ts") or 0), reverse=True)
    return merged


def _collect_articles(
    items: List[dict],
    max_articles: int,
    *,
    deadline_ts: float,
    skip_urls: Optional[set] = None,
) -> Tuple[List[dict], List[str]]:
    """Fetch & extract article bodies for a subset of URLs.

    Returns:
      - articles: list of dicts (url/title/text/snippet/...)
      - failed_urls: list of URLs that failed extraction
    """
    skip_urls = skip_urls or set()

    def _parse_one(it: dict) -> Optional[dict]:
        url = (it.get("url") or "").strip()
        if not url:
            return None
        if url in skip_urls:
            return None
        try:
            text = ArticleParser.extract_text(url)
            if not text:
                return None
            # Keep a short excerpt for LLM context (avoid huge prompts)
            excerpt = text.strip().replace("\u200c", " ")
            excerpt = " ".join(excerpt.split())
            if len(excerpt) > 1400:
                excerpt = excerpt[:1400] + "…"

            snippet = excerpt[:280] + ("…" if len(excerpt) > 280 else "")
            return {
                "title": it.get("title") or "",
                "url": url,
                "domain": it.get("domain") or "",
                "source": it.get("source") or "",
                "category": it.get("category") or "",
                "snippet": snippet,
                "excerpt": excerpt,
            }
        except Exception as e:
            log.warning("Article parse failed", extra={"url": url, "err": str(e)})
            return None

    selected: List[dict] = []
    for it in items:
        if len(selected) >= max_articles:
            break
        url = (it.get("url") or "").strip()
        if not url or url in skip_urls:
            continue
        selected.append(it)

    if not selected or _time_left(deadline_ts) < 10:
        return [], []

    articles: List[dict] = []
    failed: List[str] = []

    workers = min(8, max(1, len(selected)))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_parse_one, it): it for it in selected}
        for fut in as_completed(futs):
            if _time_left(deadline_ts) < 3:
                break
            it = futs[fut]
            url = (it.get("url") or "").strip()
            try:
                res = fut.result()
            except Exception as e:
                log.warning("Article parse task crashed", extra={"url": url, "err": str(e)})
                res = None

            if res:
                articles.append(res)
            else:
                if url:
                    failed.append(url)

    # Keep deterministic ordering
    articles.sort(key=lambda a: (a.get("title") or ""))
    return articles, failed


def _build_llm_items(items: List[dict], articles_by_url: Dict[str, dict]) -> List[dict]:
    """Attach parsed excerpts to items where available."""
    out: List[dict] = []
    for it in items:
        url = (it.get("url") or "").strip()
        if not url:
            continue
        merged = dict(it)
        art = articles_by_url.get(url)
        if art:
            merged["snippet"] = art.get("snippet") or merged.get("snippet") or ""
            merged["excerpt"] = art.get("excerpt") or ""
        out.append(merged)
    return out


def _compute_has_new(items: List[dict], last_ts: Optional[str]) -> bool:
    """Heuristic: if we have any item newer than last run timestamp."""
    if not items:
        return False
    if not last_ts:
        return True

    try:
        # last_ts stored as ISO string
        last_dt = datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
        last_epoch = int(last_dt.timestamp())
    except Exception:
        return True

    newest = max(int(it.get("published_ts") or 0) for it in items)
    # 60s slack
    return newest > (last_epoch + 60)


def _run_phase(
    sources: List[dict],
    *,
    phase_name: str,
    deadline_ts: float,
    prefer_parse_urls: Optional[List[str]] = None,
    skip_parse_urls: Optional[set] = None,
) -> dict:
    """Fetch news + indicators + parse a subset of articles in the current network state."""
    started_phase = time.monotonic()

    fetcher = NewsFetcher(sources)
    items = fetcher.fetch_items()

    # Price & indicators (Stooq history)
    ind = compute_indicators()  # uses current network

    # Build price dict from the most recent bar
    price = {"ok": False}
    if ind.get("ok") and ind.get("bars"):
        last_bar = ind["bars"][-1]
        price = {
            "ok": True,
            "symbol": "XAUUSD",
            "source": "stooq",
            **{k: last_bar.get(k) for k in ("date", "open", "high", "low", "close")},
        }

    # Choose items to parse: prefer the URLs that failed in the previous phase
    prefer_parse_urls = prefer_parse_urls or []
    prefer_items: List[dict] = []
    # Build a quick lookup from items list
    by_url = { (it.get("url") or "").strip(): it for it in items if (it.get("url") or "").strip() }
    for u in prefer_parse_urls:
        it = by_url.get(u)
        if it:
            prefer_items.append(it)
        else:
            # Create a stub so we can still try parsing it
            prefer_items.append({"title": "", "url": u, "category": "", "domain": "", "source": ""})

    # Fill remaining slots with newest items
    candidates: List[dict] = []
    seen = set()
    for it in prefer_items + items:
        url = (it.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        candidates.append(it)

    articles, failed_urls = _collect_articles(
        candidates,
        PARSE_MAX_ARTICLES,
        deadline_ts=deadline_ts,
        skip_urls=skip_parse_urls,
    )

    elapsed = time.monotonic() - started_phase
    log.info(
        "phase finished",
        extra={
            "phase": phase_name,
            "items": len(items),
            "parsed": len(articles),
            "failed": len(failed_urls),
            "price_ok": bool(price.get("ok")),
            "ind_ok": bool(ind.get("ok")),
            "elapsed_s": round(elapsed, 2),
        },
    )

    return {
        "phase": phase_name,
        "items": items,
        "articles": articles,
        "failed_urls": failed_urls,
        "price": price,
        "indicators": ind,
    }


def run_once(force: bool = False) -> dict:
    started = time.monotonic()
    deadline_ts = started + JOB_DEADLINE_SEC

    # 0) Ensure sources are up-to-date
    ensure_sources_state()
    sources = load_sources()

    # VPN orchestration
    vpn = VPNManager()
    initial_vpn_state: Optional[bool] = None
    try:
        initial_vpn_state = vpn.is_active()
    except Exception:
        initial_vpn_state = None

    phase1: dict = {}
    phase2: dict = {}

    try:
        if VPN_MODE == "dual":
            # Phase 1: without VPN
            vpn.ensure(
                False,
                reason="phase1:no_vpn",
                verify=False,
                timeout_sec=max(10, int(VPN_STOP_GRACE_SEC + 10)),
            )
            if VPN_STOP_GRACE_SEC:
                time.sleep(max(0.0, float(VPN_STOP_GRACE_SEC)))

            phase1 = _run_phase(
                sources,
                phase_name="no_vpn",
                deadline_ts=deadline_ts,
            )

            # Phase 2: with VPN (restart + pause + connectivity test)
            vpn.ensure(
                True,
                reason="phase2:vpn",
                verify=True,
                restart=True,
                timeout_sec=int(VPN_VERIFY_TIMEOUT_SEC),
            )
            if VPN_START_GRACE_SEC:
                time.sleep(max(0.0, float(VPN_START_GRACE_SEC)))

            phase2 = _run_phase(
                sources,
                phase_name="vpn",
                deadline_ts=deadline_ts,
                prefer_parse_urls=phase1.get("failed_urls") or [],
                skip_parse_urls={a.get("url") for a in (phase1.get("articles") or []) if a.get("url")},
            )

        elif VPN_MODE == "on":
            vpn.ensure(True, reason="vpn:on", verify=True, restart=True, timeout_sec=int(VPN_VERIFY_TIMEOUT_SEC))
            phase1 = _run_phase(sources, phase_name="vpn", deadline_ts=deadline_ts)

        else:
            # "off" or unknown -> no VPN control
            phase1 = _run_phase(sources, phase_name="direct", deadline_ts=deadline_ts)

    finally:
        # Restore the original VPN state in dual mode (do not surprise other services).
        if VPN_MODE == "dual" and initial_vpn_state is not None:
            try:
                vpn.ensure(initial_vpn_state, reason="restore", verify=False, timeout_sec=20)
            except Exception:
                pass

    # Merge phases
    items = _merge_items(phase1.get("items") or [], phase2.get("items") or [])

    # Articles: prefer the one with longer excerpt (often VPN parse is richer)
    articles_by_url: Dict[str, dict] = {}
    for a in (phase1.get("articles") or []):
        url = (a.get("url") or "").strip()
        if url:
            articles_by_url[url] = a
    for a in (phase2.get("articles") or []):
        url = (a.get("url") or "").strip()
        if not url:
            continue
        old = articles_by_url.get(url)
        if not old or len((a.get("excerpt") or "")) > len((old.get("excerpt") or "")):
            articles_by_url[url] = a

    # Choose best indicators/price (prefer VPN phase if ok)
    indicators = phase2.get("indicators") if (phase2.get("indicators") or {}).get("ok") else phase1.get("indicators")
    if not indicators:
        indicators = {"ok": False, "reason": "no_indicators"}

    price = phase2.get("price") if (phase2.get("price") or {}).get("ok") else phase1.get("price")
    if not price:
        price = {"ok": False, "reason": "no_price"}

    # Attach parsed excerpts to items for LLM
    items_for_llm = _build_llm_items(items, articles_by_url)

    # Split categories for LLM (use RSS items, not only parsed ones)
    fund_items = [it for it in items_for_llm if (it.get("category") or "").upper() == "FUNDAMENTAL"]
    tech_items = [it for it in items_for_llm if (it.get("category") or "").upper() == "TECHNICAL"]

    fund_items = fund_items[:MAX_ARTICLES_TO_SUMMARIZE]
    tech_items = tech_items[:MAX_ARTICLES_TO_SUMMARIZE]

    # Ensure we have enough bars before trusting indicators
    if (indicators.get("ok") and len(indicators.get("bars") or []) < INDICATOR_SAFETY_MIN_BARS):
        indicators = {"ok": False, "reason": "insufficient_bars", "bars": indicators.get("bars") or []}

    last_ts = get_last_timestamp()
    has_new = _compute_has_new(items, last_ts)

    # Previous context to stabilize LLM
    prev_context = get_previous_run_context()

    time_budget = max(15.0, _time_left(deadline_ts) - 10.0)

    analysis = analyze_market(
        fund_items=fund_items,
        tech_items=tech_items,
        indicators=indicators,
        price=price,
        prev_context=prev_context,
        has_new=has_new,
        time_budget_sec=time_budget,
    )

    en = analysis.get("english") or {}
    fa = analysis.get("persian") or {}
    meta = analysis.get("meta") or {}

    # Primary decision logic (heuristic + LLM)
    bot = decide(price=price if price.get("ok") else {}, indicators=indicators if indicators.get("ok") else {}, llm_json=en)

    # Build headlines lists with URLs. We pair by index so translated titles keep URLs.
    # If translation failed, fall back to English titles so the UI isn't empty.
    fund_titles_fa: List[str] = fa.get("fund_headlines_fa") or []
    tech_titles_fa: List[str] = fa.get("tech_headlines_fa") or []
    if not fund_titles_fa:
        fund_titles_fa = (en.get("headline_titles") or {}).get("fund") or []
    if not tech_titles_fa:
        tech_titles_fa = (en.get("headline_titles") or {}).get("tech") or []

    fund_headlines: List[dict] = []
    for i, t in enumerate(fund_titles_fa[:MAX_IMPORTANT_HEADLINES]):
        url = (fund_items[i].get("url") if i < len(fund_items) else "") or ""
        fund_headlines.append({"title": t, "url": url})

    tech_headlines: List[dict] = []
    for i, t in enumerate(tech_titles_fa[:MAX_IMPORTANT_HEADLINES]):
        url = (tech_items[i].get("url") if i < len(tech_items) else "") or ""
        tech_headlines.append({"title": t, "url": url})

    # Important headlines
    important_fa = fa.get("important_fa") or []
    important_headlines = []
    if important_fa:
        for it in important_fa[:MAX_IMPORTANT_HEADLINES]:
            important_headlines.append(
                {
                    "importance_pct": int(it.get("importance") or 50),
                    "category_fa": {
                        "FUND": "فاندامنتال",
                        "TECH": "تکنیکال",
                        "MACRO": "کلان",
                        "GEOPOL": "ژئوپلیتیک",
                        "FLOW": "جریان پول",
                    }.get(str(it.get("category") or "").upper(), "سایر"),
                    "direction_fa": {
                        "UP": "صعودی",
                        "DOWN": "نزولی",
                        "NEUTRAL": "خنثی",
                    }.get(str(it.get("direction") or "").upper(), "خنثی"),
                    "text_fa": (it.get("insight_fa") or it.get("insight") or "").strip(),
                    "url": (it.get("url") or "").strip(),
                }
            )
    else:
        important_headlines = [
            {
                "importance_pct": 50,
                "category_fa": "فاندامنتال",
                "direction_fa": "خنثی",
                "text_fa": "برداشت مدل: خبر مهم/جدیدِ قابل اتکا در داده‌های فعلی دیده نشد.",
                "url": "",
            }
        ]

    dash = {
        "timestamp": _now_utc_iso(),
        "pipeline": {
            "vpn_mode": VPN_MODE,
            "vpn_initial_active": initial_vpn_state,
            "phase1": {
                "items": len(phase1.get("items") or []),
                "parsed": len(phase1.get("articles") or []),
            },
            "phase2": {
                "items": len(phase2.get("items") or []),
                "parsed": len(phase2.get("articles") or []),
            },
        },
        "bot": bot,
        "price": price,
        "indicators": indicators,
        "fundamental_summary": (fa.get("fundamental_summary_fa") or "").strip(),
        "technical_summary": (fa.get("technical_summary_fa") or "").strip(),
        "fundamental_headlines": fund_headlines,
        "technical_headlines": tech_headlines,
        "important_headlines": important_headlines,
        "pressure": {
            "buy": int(en.get("buy_pressure") or 33),
            "sell": int(en.get("sell_pressure") or 33),
            "neutral": int(en.get("neutral_pressure") or 34),
        },
        "llm": {
            "signal": (en.get("signal") or "WAIT"),
            "confidence": float(en.get("confidence") or 0.35),
            "p_up": float(en.get("p_up") or 0.33),
            "p_down": float(en.get("p_down") or 0.33),
            "p_range": float(en.get("p_range") or 0.34),
            "rationale": (fa.get("rationale_fa") or "").strip(),
            "model": meta.get("analyst_model") or meta.get("model") or "",
            "translate_model": meta.get("translate_model") or "",
        },
        "action": (en.get("signal") or "WAIT"),
        "action_fa": {
            "BUY": "خرید",
            "SELL": "فروش",
            "WAIT": "صبر",
        }.get(str(en.get("signal") or "WAIT").upper(), "صبر"),
        "confidence": float(en.get("confidence") or 0.35),
        "risk": {
            "risk_mode": bool(bot.get("risk_mode")),
            "why": bot.get("risk_reason") or "",
        },
        "raw": {
            "english": en,
            "persian": fa,
            "meta": meta,
        },
    }

    # Ensure bot has translated reasons if provided by translation step
    reasons_fa = fa.get("reasons_fa") or []
    if isinstance(reasons_fa, list) and reasons_fa:
        dash["bot"]["reasons"] = reasons_fa

    elapsed = time.monotonic() - started
    log.info(
        "run_once finished",
        extra={
            "elapsed_s": round(elapsed, 2),
            "deadline_s": JOB_DEADLINE_SEC,
            "items": len(items),
            "fund": len(fund_items),
            "tech": len(tech_items),
            "has_new": has_new,
            "vpn_mode": VPN_MODE,
        },
    )

    save_dashboard(dash)
    return dash


if __name__ == "__main__":
    out = run_once()
    print(json.dumps(out, ensure_ascii=False, indent=2))
