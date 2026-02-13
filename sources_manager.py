"""Source maintenance for ViewNext.

Goal
----
Keep `sources.txt` healthy over time:

1) Detect broken RSS/SITE links (temporary or permanent).
2) After repeated failures, automatically disable them (comment out instead of hard delete).
3) Optionally discover new gold-related sources using GDELT and let Ollama rank candidates.

This script is designed to run on a *separate* systemd timer (daily/weekly)
so it never slows the 5-minute analysis job.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

from config import (
    DB_PATH,
    SOURCES_FILE,
    GDELT_QUERY_FUND,
    OLLAMA_RECONCILE_MODEL,
)

# ---------------------------------------------------------------------------
# Compatibility layer
#
# The project went through a few refactors where `runner.py` imported
# `ensure_sources_state` and `load_sources` from `sources_manager`.
#
# Newer code may place the loader in `sources_loader.py`. To keep manual runs
# and systemd jobs stable, we provide these symbols here too.
# ---------------------------------------------------------------------------

try:
    from config import STATE_DIR  # type: ignore
except Exception:
    # Fallback: keep state artifacts in a local folder.
    STATE_DIR = "state"


DEFAULT_SOURCES_TXT = """\
fundamental|rss|Kitco News|https://news.kitco.com/rss/kitconewsfeed.xml
technical|rss|ActionForex Technical Analysis|https://www.actionforex.com/category/technical-analysis/feed/
fundamental|rss|ActionForex Action Insight|https://www.actionforex.com/category/action-insight/feed/
technical|rss|DailyForex Technical Analysis|https://www.dailyforex.com/rss/technicalanalysis.xml
"""


def ensure_sources_state() -> None:
    """Ensure required source/state files exist.

    This function is intentionally conservative: it only creates missing files
    and directories and never overwrites user-provided sources.
    """
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
    except Exception:
        # If STATE_DIR is invalid, do not fail the whole run.
        pass

    # Ensure the sources file exists (runner relies on it).
    try:
        if not os.path.exists(SOURCES_FILE):
            with open(SOURCES_FILE, "w", encoding="utf-8") as f:
                f.write(DEFAULT_SOURCES_TXT)
        else:
            # If present but empty (or whitespace), seed defaults.
            try:
                if os.path.getsize(SOURCES_FILE) == 0:
                    with open(SOURCES_FILE, "w", encoding="utf-8") as f:
                        f.write(DEFAULT_SOURCES_TXT)
            except Exception:
                pass
    except Exception:
        # Do not break the whole pipeline because of file permissions.
        pass


from gdelt_client import artlist
from http_client import safe_get, safe_head
from ollama_client import generate_json
from sources_loader import load_sources

log = logging.getLogger(__name__)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _domain(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower().strip()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def _db() -> sqlite3.Connection:
    Path(os.path.dirname(DB_PATH)).mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _health_get(conn: sqlite3.Connection, url: str) -> dict:
    cur = conn.cursor()
    cur.execute(
        "SELECT url, consecutive_failures, last_ok_ts, last_fail_ts, last_status FROM sources_health WHERE url=?",
        (url,),
    )
    row = cur.fetchone()
    if not row:
        return {
            "url": url,
            "consecutive_failures": 0,
            "last_ok_ts": None,
            "last_fail_ts": None,
            "last_status": None,
        }
    return dict(row)


def _health_set(conn: sqlite3.Connection, url: str, ok: bool) -> None:
    h = _health_get(conn, url)
    now = _utcnow()
    if ok:
        h["consecutive_failures"] = 0
        h["last_ok_ts"] = now
        h["last_status"] = "ok"
    else:
        h["consecutive_failures"] = int(h.get("consecutive_failures") or 0) + 1
        h["last_fail_ts"] = now
        h["last_status"] = "fail"

    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO sources_health(url, consecutive_failures, last_ok_ts, last_fail_ts, last_status)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(url) DO UPDATE SET
          consecutive_failures=excluded.consecutive_failures,
          last_ok_ts=excluded.last_ok_ts,
          last_fail_ts=excluded.last_fail_ts,
          last_status=excluded.last_status
        """,
        (
            url,
            int(h["consecutive_failures"]),
            h.get("last_ok_ts"),
            h.get("last_fail_ts"),
            h.get("last_status"),
        ),
    )
    conn.commit()


def _check_url(url: str, *, timeout: int = 10) -> bool:
    """Fast reachability check.

    - First try HEAD.
    - If blocked, try a light GET.
    """
    try:
        r = safe_head(url, timeout=timeout)
        if r and getattr(r, "status_code", 599) < 400:
            return True
    except Exception:
        pass

    try:
        r = safe_get(url, timeout=timeout)
        if r and getattr(r, "status_code", 599) < 400:
            return True
    except Exception:
        pass
    return False


def _rewrite_sources_file(disable_urls: set[str]) -> int:
    """Comment-out disabled URLs, keeping the file human-editable."""
    path = Path(SOURCES_FILE)
    if not path.exists():
        log.warning("sources file not found: %s", path)
        return 0

    raw = path.read_text(encoding="utf-8").splitlines()
    out_lines: list[str] = []
    changed = 0

    for line in raw:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            out_lines.append(line)
            continue

        parts = [p.strip() for p in stripped.split("|")]
        if len(parts) < 4:
            out_lines.append(line)
            continue

        url = parts[3]
        if url in disable_urls:
            out_lines.append(f"# DISABLED (auto) | {line}")
            changed += 1
        else:
            out_lines.append(line)

    if changed:
        path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return changed


def healthcheck(*, max_check: int = 30, fail_threshold: int = 8) -> dict:
    """Check some sources, update health table, and disable repeated failures."""
    sources = load_sources(SOURCES_FILE)
    conn = _db()

    checked = 0
    ok_n = 0
    bad_n = 0
    disable_urls: set[str] = set()

    for s in sources[: max_check]:
        checked += 1
        ok = _check_url(s.url)
        _health_set(conn, s.url, ok)
        if ok:
            ok_n += 1
        else:
            bad_n += 1
            h = _health_get(conn, s.url)
            if int(h.get("consecutive_failures") or 0) >= fail_threshold:
                disable_urls.add(s.url)

    changed = _rewrite_sources_file(disable_urls)
    conn.close()

    return {
        "checked": checked,
        "ok": ok_n,
        "bad": bad_n,
        "disabled": len(disable_urls),
        "file_changed": changed,
    }


def discover_and_add(*, top: int = 25, maxrecords: int = 250, timespan: str = "7d") -> dict:
    """Discover candidate domains via GDELT and ask Ollama to pick the best ones."""

    sources = load_sources(SOURCES_FILE)
    existing = {s.domain for s in sources if s.domain}

    q = f"{GDELT_QUERY_FUND} sourcelang:English"
    rows = artlist(q, timespan=timespan, maxrecords=maxrecords)
    c = Counter()
    for r in rows:
        d = (r.get("domain") or _domain(r.get("url") or "")).strip().lower()
        if d and d not in existing:
            c[d] += 1

    candidates = [{"domain": dom, "mentions": n} for dom, n in c.most_common(80)]
    if not candidates:
        return {"added": 0, "reason": "no candidates"}

    prompt = (
        "You are a strict curator of credible gold-market news sources.\n"
        "Given candidate domains with mention counts (from an aggregator), choose the best\n"
        "domains that are likely reputable and relevant to XAUUSD / gold macro news.\n"
        "Prefer mainstream financial publishers, central bank/economic outlets,\n"
        "high-quality commodity/forex analysis sites. Avoid spam.\n\n"
        "Return JSON only with this schema:\n"
        "{\"selected\":[{\"domain\":\"...\",\"category\":\"FUNDAMENTAL\"|\"TECHNICAL\",\"score\":0-100,\"reason\":\"...\"}],\"notes\":\"...\"}\n\n"
        "Candidates (JSON):\n"
        + json.dumps(candidates, ensure_ascii=False)
    )

    picked = generate_json(OLLAMA_RECONCILE_MODEL, prompt, timeout=120, temperature=0.2)
    selected = []
    if isinstance(picked, dict):
        selected = picked.get("selected") or []

    # sort by score and take top
    try:
        selected = sorted(selected, key=lambda x: float(x.get("score", 0)), reverse=True)[:top]
    except Exception:
        selected = selected[:top]

    added_lines: list[str] = []
    for it in selected:
        dom = (it.get("domain") or "").strip().lower()
        if not dom or dom in existing:
            continue
        cat = (it.get("category") or "FUNDAMENTAL").strip().upper()
        if cat not in {"FUNDAMENTAL", "TECHNICAL"}:
            cat = "FUNDAMENTAL"
        line = f"{cat}|SITE|{dom}|https://{dom}"
        added_lines.append(line)
        existing.add(dom)

    if not added_lines:
        return {"added": 0, "reason": "no new lines after ranking"}

    path = Path(SOURCES_FILE)
    with path.open("a", encoding="utf-8") as f:
        f.write("\n# -------------------------\n")
        f.write("# AUTO-ADDED (GDELT + Ollama ranking)\n")
        for line in added_lines:
            f.write(line + "\n")

    return {"added": len(added_lines)}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    p = argparse.ArgumentParser()
    p.add_argument("--healthcheck", action="store_true", help="check sources and disable repeated failures")
    p.add_argument("--discover", action="store_true", help="discover new sources via GDELT and rank with Ollama")
    p.add_argument("--max-check", type=int, default=30)
    p.add_argument("--fail-threshold", type=int, default=8)
    p.add_argument("--top-add", type=int, default=25)
    args = p.parse_args()

    out = {}
    if args.healthcheck:
        out["healthcheck"] = healthcheck(max_check=args.max_check, fail_threshold=args.fail_threshold)
    if args.discover:
        out["discover"] = discover_and_add(top=args.top_add)

    if not out:
        p.print_help()
        return

    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
