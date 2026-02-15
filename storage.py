from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from config import DB_PATH

log = logging.getLogger(__name__)


# ----------------------------
# DB path hardening / fallback
# ----------------------------
_FALLBACK_DB_PATH = os.environ.get(
    "MARKET_AI_DB_FALLBACK",
    "/tmp/market_ai/market_ai.sqlite",
)


def _ensure_parent_dir(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)


def _is_writable_path(path: str) -> bool:
    """
    Check if parent dir is writable; if file exists, check file is writable too.
    """
    p = Path(path)
    parent = p.parent
    if not parent.exists():
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            return False
    if not os.access(str(parent), os.W_OK):
        return False
    if p.exists() and (not os.access(str(p), os.W_OK)):
        return False
    return True


def _effective_db_path() -> str:
    """
    Prefer configured DB_PATH, fallback to /tmp if readonly.
    """
    if _is_writable_path(DB_PATH):
        return DB_PATH

    # fallback
    if _is_writable_path(_FALLBACK_DB_PATH):
        log.warning(
            "DB_PATH is not writable; using fallback db path: %s (original=%s)",
            _FALLBACK_DB_PATH,
            DB_PATH,
        )
        return _FALLBACK_DB_PATH

    # If even fallback isn't writable, raise a clear error.
    raise PermissionError(
        f"Database path is not writable. DB_PATH={DB_PATH}, FALLBACK={_FALLBACK_DB_PATH}"
    )


def _connect() -> sqlite3.Connection:
    """
    SQLite connection with safe defaults for systemd jobs.
    """
    db_path = _effective_db_path()
    _ensure_parent_dir(db_path)

    con = sqlite3.connect(db_path, timeout=30)
    # Reduce "database is locked" issues
    con.execute("PRAGMA busy_timeout = 30000;")
    con.execute("PRAGMA journal_mode = WAL;")
    con.execute("PRAGMA synchronous = NORMAL;")
    return con


# ----------------------------
# JSON helpers
# ----------------------------
def _dumps(obj) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False)
    except Exception:
        return str(obj)


def _loads(s: str, default):
    if s is None:
        return default
    try:
        return json.loads(s)
    except Exception:
        # Backward compatible fallback for the old string(list/dict) format
        try:
            return eval(s)
        except Exception:
            return default


def _sha256(text: str) -> str:
    """Stable content fingerprint for deduplication."""
    try:
        import hashlib

        return hashlib.sha256((text or "").encode("utf-8", errors="ignore")).hexdigest()
    except Exception:
        return ""


# ----------------------------
# DB schema
# ----------------------------
def init_db() -> None:
    """
    Initialize database schema.
    Safe to call repeatedly.
    """
    try:
        con = _connect()
        cur = con.cursor()

        # Existing table used by /signal (do not break the bot contract)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS signals(
              ts TEXT PRIMARY KEY,
              score REAL,
              label TEXT,
              disable_trading INTEGER,
              risk_mode INTEGER,
              risk_confidence REAL,
              reasons TEXT,
              sources TEXT,
              price TEXT
            )
            """
        )

        # New table used by the web dashboard
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS dashboard(
              ts TEXT PRIMARY KEY,
              payload TEXT
            )
            """
        )

        # ----------------------------
        # Long-term storage (for training / audit)
        # ----------------------------
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS runs(
              ts TEXT PRIMARY KEY,
              meta TEXT,
              price TEXT,
              indicators TEXT,
              has_new INTEGER,
              new_count INTEGER,
              total_news INTEGER,
              prompt_variant INTEGER,
              models TEXT
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS news_items(
              url TEXT PRIMARY KEY,
              title TEXT,
              title_fa TEXT,
              category TEXT,
              source TEXT,
              domain TEXT,
              published TEXT,
              fetched_at TEXT,
              content_hash TEXT
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS articles(
              url TEXT PRIMARY KEY,
              extracted_at TEXT,
              text TEXT,
              snippet TEXT,
              lang TEXT,
              text_hash TEXT
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS run_news(
              ts TEXT,
              url TEXT,
              is_new INTEGER,
              PRIMARY KEY (ts, url)
            )
            """
        )

        # Track source health for optional automated maintenance
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS sources_health(
              source TEXT PRIMARY KEY,
              last_ok_ts TEXT,
              last_fail_ts TEXT,
              consecutive_failures INTEGER DEFAULT 0,
              last_status INTEGER,
              notes TEXT
            )
            """
        )

        # Helpful indexes
        cur.execute("CREATE INDEX IF NOT EXISTS idx_news_published ON news_items(published)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_news_fetched_at ON news_items(fetched_at)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_run_news_ts ON run_news(ts)")

        con.commit()
        con.close()
    except Exception:
        log.exception("init_db failed")


# ----------------------------
# Writes
# ----------------------------
def save_signal(d: dict) -> str:
    """
    Save bot signal.
    Returns timestamp used as primary key.
    """
    ts = datetime.now(timezone.utc).isoformat()

    try:
        con = _connect()
        cur = con.cursor()

        cur.execute(
            """
            INSERT OR REPLACE INTO signals(
                ts, score, label, disable_trading, risk_mode, risk_confidence, reasons, sources, price
            )
            VALUES(?,?,?,?,?,?,?,?,?)
            """,
            (
                ts,
                float(d.get("score", 0.0)),
                d.get("label", "NOT"),
                1 if bool(d.get("disable_trading", False)) else 0,
                1 if bool(d.get("risk_mode", False)) else 0,
                float(d.get("risk_confidence", 0.0)),
                _dumps(d.get("reasons", [])),
                _dumps(d.get("top_sources", [])),
                _dumps(d.get("price", None)),
            ),
        )

        con.commit()
        con.close()
        return ts

    except sqlite3.OperationalError as e:
        # Key error: readonly / locked / permissions
        log.error("save_signal failed: %r | DB_PATH=%s", e, DB_PATH)
        raise

    except Exception:
        log.exception("save_signal failed")
        raise


def save_dashboard(payload, conn=None):
    """
    Save dashboard snapshot.
    If conn is not provided, a new sqlite connection will be created.
    """

    import sqlite3
    import json
    from config import DB_PATH  # اگر اسم متفاوت است همان را بگذار

    close_after = False

    if conn is None:
        conn = sqlite3.connect(DB_PATH)
        close_after = True

    try:
        cur = conn.cursor()

        # اگر جدول وجود نداشت بساز
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS dashboards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT,
                payload_json TEXT
            )
            """
        )

        cur.execute(
            """
            INSERT INTO dashboards (timestamp, payload_json)
            VALUES (?, ?)
            """,
            (
                payload.get("timestamp"),
                json.dumps(payload, ensure_ascii=False),
            ),
        )

        conn.commit()

    finally:
        if close_after:
            conn.close()


# ----------------------------
# Long-term storage (training / audit)
# ----------------------------
def save_run_meta(
    ts: str,
    *,
    meta: dict | None = None,
    price: dict | None = None,
    indicators: dict | None = None,
    has_new: bool | None = None,
    new_count: int | None = None,
    total_news: int | None = None,
    prompt_variant: int | None = None,
    models: list | None = None,
) -> None:
    """Persist run-level metadata.

    This table is designed for building datasets later.
    """

    try:
        con = _connect()
        cur = con.cursor()
        cur.execute(
            """
            INSERT OR REPLACE INTO runs(
              ts, meta, price, indicators, has_new, new_count, total_news, prompt_variant, models
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                ts,
                _dumps(meta or {}),
                _dumps(price),
                _dumps(indicators),
                1 if bool(has_new) else 0,
                int(new_count or 0),
                int(total_news or 0),
                int(prompt_variant or 0),
                _dumps(models or []),
            ),
        )
        con.commit()
        con.close()
    except Exception:
        log.exception("save_run_meta failed")


def save_news_items(items: list[dict], *, fetched_at: str) -> None:
    """Insert (deduplicated) news items.

    Deduplication key: url.
    """

    items = items if isinstance(items, list) else []
    try:
        con = _connect()
        cur = con.cursor()
        for it in items:
            if not isinstance(it, dict):
                continue
            url = (it.get("url") or "").strip()
            if not url:
                continue
            title = (it.get("title") or "").strip()
            content_hash = _sha256(url + "|" + title)
            cur.execute(
                """
                INSERT OR IGNORE INTO news_items(
                  url, title, title_fa, category, source, domain, published, fetched_at, content_hash
                ) VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    url,
                    title[:500],
                    "",  # title_fa is filled later (after translation) when available
                    str(it.get("category") or "")[:30],
                    str(it.get("source") or "")[:120],
                    str(it.get("domain") or "")[:120],
                    str(it.get("published") or "")[:60],
                    fetched_at,
                    content_hash,
                ),
            )
        con.commit()
        con.close()
    except Exception:
        log.exception("save_news_items failed")


def update_news_titles_fa(url_to_title_fa: dict[str, str]) -> None:
    """Update Persian titles for already saved news items."""
    if not isinstance(url_to_title_fa, dict) or not url_to_title_fa:
        return
    try:
        con = _connect()
        cur = con.cursor()
        for url, title_fa in url_to_title_fa.items():
            url = (url or "").strip()
            if not url:
                continue
            cur.execute(
                "UPDATE news_items SET title_fa=? WHERE url=?",
                (str(title_fa or "")[:500], url),
            )
        con.commit()
        con.close()
    except Exception:
        log.exception("update_news_titles_fa failed")


def save_articles(articles: list[dict], *, extracted_at: str) -> None:
    """Save extracted article texts (deduplicated by url).

    To keep DB growth manageable, text is capped.
    """

    articles = articles if isinstance(articles, list) else []
    try:
        con = _connect()
        cur = con.cursor()
        for a in articles:
            if not isinstance(a, dict):
                continue
            url = (a.get("url") or "").strip()
            if not url:
                continue
            text = (a.get("text") or "").strip()
            snippet = (a.get("snippet") or "").strip()
            # cap the text to avoid unlimited growth (still large enough for training)
            text_cap = text[:30000]
            snippet_cap = snippet[:1200]
            text_hash = _sha256(text_cap)
            cur.execute(
                """
                INSERT OR IGNORE INTO articles(
                  url, extracted_at, text, snippet, lang, text_hash
                ) VALUES (?,?,?,?,?,?)
                """,
                (
                    url,
                    extracted_at,
                    text_cap,
                    snippet_cap,
                    str(a.get("lang") or "")[:12],
                    text_hash,
                ),
            )
        con.commit()
        con.close()
    except Exception:
        log.exception("save_articles failed")


def link_run_news(ts: str, items: list[dict], *, new_urls: set[str] | None = None) -> None:
    """Link a run timestamp to the list of URLs included in that run."""

    items = items if isinstance(items, list) else []
    new_urls = set(new_urls or set())
    try:
        con = _connect()
        cur = con.cursor()
        for it in items:
            if not isinstance(it, dict):
                continue
            url = (it.get("url") or "").strip()
            if not url:
                continue
            cur.execute(
                """
                INSERT OR IGNORE INTO run_news(ts, url, is_new)
                VALUES(?,?,?)
                """,
                (ts, url, 1 if url in new_urls else 0),
            )
        con.commit()
        con.close()
    except Exception:
        log.exception("link_run_news failed")


def get_previous_run_context(days: int = 3, lookback_hours: int | None = None) -> dict | None:
    """Return the latest run context (runs table) plus URLs list.

    Used to keep the next analysis coherent.
    """
    # Ensure DB schema exists before reading
    init_db()
    if lookback_hours is None:
        lookback_hours = max(1, int(days) * 24)

    try:
        con = _connect()
        cur = con.cursor()

        cur.execute(
            "SELECT ts, meta FROM runs ORDER BY ts DESC LIMIT 1"
        )
        row = cur.fetchone()
        if not row:
            con.close()
            return None
        ts = row[0]
        meta = _loads(row[1], {})

        cur.execute("SELECT url FROM run_news WHERE ts=?", (ts,))
        urls = [r[0] for r in (cur.fetchall() or []) if r and r[0]]
        con.close()

        if not isinstance(meta, dict):
            meta = {}
        meta["ts"] = ts
        meta["urls"] = urls
        return meta
    except Exception:
        log.exception("get_previous_run_context failed")
        return None


# ----------------------------
# Reads
# ----------------------------
def get_latest() -> Optional[dict]:
    """
    Return latest signal row as dict or None.
    """
    try:
        con = _connect()
        cur = con.cursor()
        cur.execute(
            """
            SELECT ts, score, label, disable_trading, risk_mode, risk_confidence, reasons, sources, price
            FROM signals ORDER BY ts DESC LIMIT 1
            """
        )
        row = cur.fetchone()
        con.close()
        if not row:
            return None

        price = _loads(row[8], None)

        return {
            "timestamp": row[0],
            "score": row[1],
            "label": row[2],
            "disable_trading": bool(row[3]),
            "risk_mode": bool(row[4]),
            "risk_confidence": row[5],
            "reasons": _loads(row[6], []),
            "top_sources": _loads(row[7], []),
            "price": price,
        }
    except Exception:
        log.exception("get_latest failed")
        return None


def get_latest_dashboard() -> Optional[dict]:
    """
    Return latest dashboard payload dict or None.
    """
    try:
        con = _connect()
        cur = con.cursor()
        cur.execute(
            """
            SELECT ts, payload FROM dashboard ORDER BY ts DESC LIMIT 1
            """
        )
        row = cur.fetchone()
        con.close()
        if not row:
            return None

        payload = _loads(row[1], None)
        if not isinstance(payload, dict):
            return None

        payload.setdefault("timestamp", row[0])
        return payload
    except Exception:
        log.exception("get_latest_dashboard failed")
        return None

# --- Compatibility helpers (runner.py expects these names) ---

def get_last_timestamp(db_path: str = DB_PATH):
    """Return the most recent run timestamp (string) or None.

    This project evolved over several patches; some runner versions expect
    get_last_timestamp() to exist.

    Preference order:
      1) run_meta.ts (ISO timestamp stored by runner)
      2) dashboard.timestamp
      3) signals.created_at

    The function is defensive: if a table is missing it will fall back.
    """
    import sqlite3

    try:
        con = sqlite3.connect(db_path)
    except Exception:
        return None

    try:
        cur = con.cursor()
        queries = [
            "SELECT ts FROM run_meta ORDER BY ts DESC LIMIT 1",
            "SELECT timestamp FROM dashboard ORDER BY timestamp DESC LIMIT 1",
            "SELECT created_at FROM signals ORDER BY created_at DESC LIMIT 1",
        ]
        for q in queries:
            try:
                cur.execute(q)
                row = cur.fetchone()
                if row and row[0]:
                    return str(row[0])
            except sqlite3.OperationalError:
                # table not found or column missing
                continue
    finally:
        try:
            con.close()
        except Exception:
            pass

    return None

