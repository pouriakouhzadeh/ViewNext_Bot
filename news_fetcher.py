"""Fetch items from RSS and SITE sources.

Design:
- RSS sources are fetched directly.
- SITE sources are *not* scraped. We only probe them (to log reachability)
  and then query GDELT by domain.

Runtime guarantees:
- A hard per-run deadline prevents systemd oneshot from staying "activating".
- SITE sources are processed in batches (round-robin) to keep each run fast.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import List, Dict

import feedparser

from config import (
    KEYWORDS,
    MAX_ITEMS_TOTAL,
    MAX_RSS_ENTRIES_PER_FEED,
    MAX_GDELT_ITEMS_PER_QUERY,
    RSS_TIMEOUT,
    REQUEST_TIMEOUT,
    GDELT_QUERY_FUND,
    GDELT_QUERY_TECH,
    GDELT_TIMESPAN_FUND,
    GDELT_TIMESPAN_TECH,
    JOB_DEADLINE_SEC,
    MAX_SITE_SOURCES_PER_RUN,
    STATE_DIR,
)
from http_client import get_session, safe_get, safe_head
from sources_loader import load_sources, Source
from gdelt_client import artlist

log = logging.getLogger("news_fetcher")


def _match(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in KEYWORDS)


def _normalize_item(item: dict) -> dict:
    return {
        "title": (item.get("title") or "").strip(),
        "url": (item.get("url") or "").strip(),
        "source": item.get("source") or "",
        "category": item.get("category") or "FUNDAMENTAL",
        "domain": item.get("domain") or "",
        "published": item.get("published") or None,
        "fetched_at": datetime.utcnow().isoformat() + "Z",
    }


def _deadline_reached(t0: float) -> bool:
    return (time.time() - t0) >= max(10, JOB_DEADLINE_SEC)


def _state_file() -> Path:
    Path(STATE_DIR).mkdir(parents=True, exist_ok=True)
    return Path(STATE_DIR) / "news_fetcher_state.json"


def _load_site_cursor() -> int:
    try:
        p = _state_file()
        if not p.exists():
            return 0
        data = json.loads(p.read_text() or "{}")
        return int(data.get("site_cursor", 0))
    except Exception:
        return 0


def _save_site_cursor(cur: int) -> None:
    try:
        p = _state_file()
        p.write_text(json.dumps({"site_cursor": int(cur)}, ensure_ascii=False, indent=2))
    except Exception as e:
        log.warning("Could not save state file: %r", e)


def _fetch_rss(src: Source) -> List[dict]:
    sess = get_session()
    items: List[dict] = []

    try:
        resp = safe_get(src.url, timeout=RSS_TIMEOUT)
        resp.raise_for_status()

        parsed = feedparser.parse(resp.content)

        if getattr(parsed, "bozo", False):
            ex = getattr(parsed, "bozo_exception", None)
            log.warning("RSS parse warning (bozo) source=%s url=%s err=%r", src.name, src.url, ex)

        entries = getattr(parsed, "entries", []) or []
        for e in entries[:MAX_RSS_ENTRIES_PER_FEED]:
            title = (getattr(e, "title", "") or "").strip()
            link = (getattr(e, "link", "") or "").strip()
            summary = (getattr(e, "summary", "") or "").strip()
            published = getattr(e, "published", None) or getattr(e, "updated", None) or None

            if not link:
                continue
            if not (_match(title) or _match(summary)):
                continue

            items.append(
                _normalize_item(
                    {
                        "title": title,
                        "url": link,
                        "source": f"rss:{src.name}",
                        "category": src.category,
                        "domain": src.domain,
                        "published": published,
                    }
                )
            )

    except Exception as e:
        log.error("FAILED to fetch RSS | name=%s | url=%s | reason=%r", src.name, src.url, e)
        return []

    return items


def _check_site_reachable(src: Source) -> bool:
    """Try to open the site URL (HEAD/GET). Always logs the reason on failure."""

    sess = get_session()
    try:
        r = safe_head(src.url, timeout=min(REQUEST_TIMEOUT, 8))
        if r.status_code >= 400:
            # Some sites block HEAD; try GET.
            r = safe_get(src.url, timeout=min(REQUEST_TIMEOUT, 8))
        r.raise_for_status()
        return True
    except Exception as e:
        # Keep the reason readable in logs (status codes show as HTTPError(...)).
        reason = getattr(e, "args", [repr(e)])[0]
        log.error("FAILED to open SITE | name=%s | url=%s | reason=%s", src.name, src.url, reason)
        return False


def _fetch_via_gdelt_domain(src: Source, *, gdelt_ok: bool) -> List[dict]:
    """Fetch articles for a SITE source using GDELT domain search."""

    # Always try opening the site (user requirement) – do NOT block the run.
    _check_site_reachable(src)

    if (not gdelt_ok) or (not src.domain):
        return []

    if src.category == "TECHNICAL":
        base_query = GDELT_QUERY_TECH
        timespan = GDELT_TIMESPAN_TECH
    else:
        base_query = GDELT_QUERY_FUND
        timespan = GDELT_TIMESPAN_FUND

    q = f"({base_query}) domain:{src.domain} sourcelang:English"

    try:
        rows = artlist(q, timespan=timespan, maxrecords=MAX_GDELT_ITEMS_PER_QUERY)
    except Exception as e:
        log.warning("GDELT domain fetch failed | name=%s domain=%s err=%r", src.name, src.domain, e)
        raise

    items: List[dict] = []
    for r in rows:
        title = (r.get("title") or "").strip()
        url = (r.get("url") or "").strip()
        if not title or not url:
            continue
        if not _match(title):
            continue
        items.append(
            _normalize_item(
                {
                    "title": title,
                    "url": url,
                    "source": f"gdelt:{src.name}",
                    "category": src.category,
                    "domain": src.domain,
                    "published": r.get("seendate"),
                }
            )
        )

    return items


def _fetch_gdelt_global(category: str) -> List[dict]:
    if category == "TECHNICAL":
        q = f"{GDELT_QUERY_TECH} sourcelang:English"
        timespan = GDELT_TIMESPAN_TECH
    else:
        q = f"{GDELT_QUERY_FUND} sourcelang:English"
        timespan = GDELT_TIMESPAN_FUND

    rows = artlist(q, timespan=timespan, maxrecords=MAX_GDELT_ITEMS_PER_QUERY)

    items: List[dict] = []
    for r in rows:
        title = (r.get("title") or "").strip()
        url = (r.get("url") or "").strip()
        domain = (r.get("domain") or "").strip()
        if not title or not url:
            continue
        if not _match(title):
            continue
        items.append(
            _normalize_item(
                {
                    "title": title,
                    "url": url,
                    "source": "gdelt:global",
                    "category": category,
                    "domain": domain,
                    "published": r.get("seendate"),
                }
            )
        )

    return items


def fetch_items(sources=None) -> List[dict]:
    """Fetch and merge items from all sources.

    Returns unique items with keys:
      title, url, source, category, domain, published, fetched_at

    Notes:
    - Failures are logged with site/feed name + URL + reason.
    - Batching + deadline prevent long hangs.
    """

    t0 = time.time()
    if sources is None:
        sources = load_sources()
    else:
        # Accept sources as list[Source] or list[dict] for backward compatibility
        try:
            from sources_loader import Source  # type: ignore
        except Exception:  # pragma: no cover
            Source = None  # type: ignore
        if sources and isinstance(sources, list) and isinstance(sources[0], dict) and Source is not None:
            tmp = []
            for d in sources:
                try:
                    tmp.append(Source(**d))
                except Exception:
                    # If dict schema is unexpected, keep as-is
                    tmp.append(d)
            sources = tmp


    rss_sources = [s for s in sources if s.kind == "RSS"]
    site_sources = [s for s in sources if s.kind == "SITE"]

    all_items: List[dict] = []

    # 1) RSS (usually fast and reliable)
    for src in rss_sources:
        if _deadline_reached(t0):
            log.warning("Deadline reached while fetching RSS; stopping early")
            break
        all_items.extend(_fetch_rss(src))

    # 2) SITE sources in round-robin batches (each queries GDELT by domain)
    gdelt_ok = True
    if site_sources and (not _deadline_reached(t0)):
        cur = _load_site_cursor() % max(1, len(site_sources))
        batch_size = max(0, min(MAX_SITE_SOURCES_PER_RUN, len(site_sources)))

        batch = site_sources[cur : cur + batch_size]
        if len(batch) < batch_size:
            # wrap-around
            batch += site_sources[0 : (batch_size - len(batch))]

        next_cur = (cur + len(batch)) % max(1, len(site_sources))
        _save_site_cursor(next_cur)

        for src in batch:
            if _deadline_reached(t0):
                log.warning("Deadline reached while fetching SITE sources; stopping early")
                break
            try:
                all_items.extend(_fetch_via_gdelt_domain(src, gdelt_ok=gdelt_ok))
            except Exception:
                # If GDELT is blocked, stop trying for the rest of this run.
                gdelt_ok = False
                log.warning("Disabling GDELT for the rest of this run (first failure)")

    # 3) Global GDELT fallback (optional) to avoid empty datasets
    if gdelt_ok and (not _deadline_reached(t0)):
        try:
            all_items.extend(_fetch_gdelt_global("FUNDAMENTAL"))
            all_items.extend(_fetch_gdelt_global("TECHNICAL"))
        except Exception as e:
            log.warning("Global GDELT fallback failed: %r", e)

    # Deduplicate by URL
    seen = set()
    uniq: List[dict] = []
    for it in all_items:
        u = it.get("url")
        if not u or u in seen:
            continue
        seen.add(u)
        uniq.append(it)

    return uniq[:MAX_ITEMS_TOTAL]

# ---------------------------------------------------------------------------
# Backward compatibility: older runner.py expects a NewsFetcher class
# ---------------------------------------------------------------------------

class NewsFetcher:
    """Compatibility wrapper.

    Older versions of runner.py use:
        nf = NewsFetcher(sources)
        items = nf.fetch_items()

    The project now exposes fetch_items(sources) as a function. This class keeps
    that old interface working.
    """

    def __init__(self, sources: Optional[List[Dict[str, Any]]] = None):
        self.sources = sources or []

    def fetch_items(self) -> List[Dict[str, Any]]:
        return fetch_items(self.sources)

