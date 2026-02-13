"""Project configuration.

Notes:
- This project is designed to run on an Ubuntu server via systemd.
- Default data directory is /opt/market_ai (same as the service unit files).
- Most values can be overridden with environment variables.
"""

from __future__ import annotations

import os

# ----------------------
# Paths / persistence
# ----------------------
DATA_DIR = os.environ.get("MARKET_AI_DATA_DIR", "/opt/market_ai")
STATE_DIR = os.environ.get("MARKET_AI_STATE_DIR", os.path.join(DATA_DIR, "state"))

# Put the DB under STATE_DIR by default to avoid readonly issues on /opt/market_ai
DB_PATH = os.environ.get("MARKET_AI_DB_PATH", os.path.join(STATE_DIR, "market_ai.sqlite"))
SOURCES_FILE = os.environ.get("MARKET_AI_SOURCES_FILE", os.path.join(DATA_DIR, "sources.txt"))


LOG_DIR = os.environ.get("MARKET_AI_LOG_DIR", os.path.join(DATA_DIR, "logs"))
LOG_FILE = os.environ.get("MARKET_AI_LOG_FILE", os.path.join(LOG_DIR, "market_ai.log"))
LOG_LEVEL = os.environ.get("MARKET_AI_LOG_LEVEL", "INFO")

# ----------------------
# Network / HTTP
# ----------------------
HTTP_USER_AGENT = os.environ.get(
    "MARKET_AI_UA",
    # A realistic UA reduces the chance that RSS endpoints return 403/999.
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
)

REQUEST_TIMEOUT = float(os.environ.get("MARKET_AI_REQUEST_TIMEOUT", "25"))
RSS_TIMEOUT = float(os.environ.get("MARKET_AI_RSS_TIMEOUT", "30"))
GDELT_TIMEOUT = float(os.environ.get("MARKET_AI_GDELT_TIMEOUT", "25"))
ARTICLE_TIMEOUT = float(os.environ.get("MARKET_AI_ARTICLE_TIMEOUT", "30"))

# Requests retry behavior (handled in http_client.py)
HTTP_MAX_RETRIES = int(os.environ.get("MARKET_AI_HTTP_MAX_RETRIES", "3"))
HTTP_BACKOFF_FACTOR = float(os.environ.get("MARKET_AI_HTTP_BACKOFF_FACTOR", "0.6"))

# ----------------------
# News / filtering
# ----------------------
# Keyword match used as a last filter for RSS/GDELT results.
KEYWORDS = [
    "gold",
    "xauusd",
    "xau/usd",
    "bullion",
    "precious metals",
    "fed",
    "inflation",
    "cpi",
    "pce",
    "rate cut",
    "rate hike",
    "dollar",
    "treasury",
    "yield",
    "geopolitical",
    "war",
    "sanction",
    "central bank",
    "goldman",
    "world gold council",
    "resistance",
    "support",
    "rsi",
    "macd",
    "طلا",
    "اونس",
    "انس",
    "سکه",
    "سکه امامی",
    "نرخ بهره",
    "تورم",
    "فدرال رزرو",
    "شاخص قیمت مصرف کننده",
    "تحلیل تکنیکال",
    "حمایت",
    "مقاومت",
]

# Kept for backward compatibility; the new implementation uses SOURCES_FILE.
RSS_FEEDS = [
    "https://www.fxstreet.com/rss/news/forex/gold",  # may be blocked; kept for reference
    "https://www.investing.com/rss/news_25.rss",
]

# GDELT search queries
GDELT_QUERY_FUND = os.environ.get(
    "MARKET_AI_GDELT_QUERY_FUND",
    "(gold OR xauusd OR \"xau/usd\" OR bullion OR \"precious metals\")",
)

# Technical-analysis flavored query (still about gold, but biased toward TA language)
GDELT_QUERY_TECH = os.environ.get(
    "MARKET_AI_GDELT_QUERY_TECH",
    "(gold OR xauusd OR \"xau/usd\") (\"technical analysis\" OR forecast OR outlook OR resistance OR support OR RSI OR MACD OR \"moving average\")",
)

# Timespan format is per GDELT DOC API (e.g. 1h, 6h, 1day, 7d, 1week)
GDELT_TIMESPAN_FUND = os.environ.get("MARKET_AI_GDELT_TIMESPAN_FUND", "12h")
GDELT_TIMESPAN_TECH = os.environ.get("MARKET_AI_GDELT_TIMESPAN_TECH", "3d")

# Maximum items in the merged list passed to the article extractor / LLM.
MAX_ITEMS_TOTAL = int(os.environ.get("MARKET_AI_MAX_ITEMS_TOTAL", "40"))
MAX_ARTICLES_TO_PARSE = int(os.environ.get("MARKET_AI_MAX_ARTICLES_TO_PARSE", "16"))
MAX_ARTICLES_TO_SUMMARIZE = int(os.environ.get("MARKET_AI_MAX_ARTICLES_TO_SUMMARIZE", "24"))

# When fresh news is sparse/unavailable, we still feed the LLM a short "memory"
# window from sqlite so the dashboard doesn't go blank.
NEWS_CONTEXT_DAYS = int(os.environ.get("MARKET_AI_NEWS_CONTEXT_DAYS", "3"))
NEWS_CONTEXT_LIMIT = int(os.environ.get("MARKET_AI_NEWS_CONTEXT_LIMIT", "160"))

# Per-source limits
MAX_RSS_ENTRIES_PER_FEED = int(os.environ.get("MARKET_AI_MAX_RSS_ENTRIES_PER_FEED", "40"))
MAX_GDELT_ITEMS_PER_QUERY = int(os.environ.get("MARKET_AI_MAX_GDELT_ITEMS_PER_QUERY", "40"))

# ----------------------
# LLM (Ollama)
# ----------------------
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")

# Backward/forward compatible model variable names.
# - New code uses OLLAMA_MODEL
# - Older configs may use MODEL_NAME
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", os.environ.get("MODEL_NAME", "llama3"))
MODEL_NAME = OLLAMA_MODEL

# ----------------------
# LLM ensemble (ViewNext Ultra)
# ----------------------
# Base analyst models (comma-separated). Example: "qwen2.5:7b,llama3".
OLLAMA_ANALYST_MODELS = [
    x.strip()
    for x in os.environ.get("MARKET_AI_ANALYST_MODELS", "qwen2.5:7b,llama3").split(",")
    if x.strip()
]

# A "chief" model that reconciles outputs from base models.
OLLAMA_RECONCILE_MODEL = os.environ.get(
    "MARKET_AI_RECONCILE_MODEL",
    "deepseek-r1:7b",
)

# Translation model (English -> Persian).
#
# نکته: برای اینکه پروژه *بدون دانلود مدل اضافه* بلافاصله اجرا شود،
# پیش‌فرض را روی `persian-mistral` (مدلی که شما ساختید/نصب کرده‌اید) گذاشتیم.
# اگر `translategemma:4b` را نصب کردید، می‌توانید با متغیر محیطی زیر فعالش کنید:
#   MARKET_AI_TRANSLATE_MODEL=translategemma:4b
OLLAMA_TRANSLATE_MODEL = os.environ.get("MARKET_AI_TRANSLATE_MODEL", "persian-mistral")

# Fallback translation model if the primary translation model isn't available.
OLLAMA_TRANSLATE_FALLBACK = os.environ.get("MARKET_AI_TRANSLATE_FALLBACK", "llama3")

# Limit how many headline titles are translated per run.
HEADLINE_TRANSLATE_MAX = int(os.environ.get("MARKET_AI_HEADLINE_TRANSLATE_MAX", "16"))

# Prompt rotation count (must match prompt_bank.VARIANTS length if you change it).
PROMPT_VARIANTS = int(os.environ.get("MARKET_AI_PROMPT_VARIANTS", "6"))

# ----------------------
# Decision thresholds
# ----------------------
NOT_BAND = float(os.environ.get("MARKET_AI_NOT_BAND", "0.20"))
BUY_THRESHOLD = float(os.environ.get("MARKET_AI_BUY_THRESHOLD", "0.40"))
SELL_THRESHOLD = float(os.environ.get("MARKET_AI_SELL_THRESHOLD", "-0.40"))

# If risk_mode=True and risk_confidence >= this value => disable trading
RISK_TRIGGER_CONF = float(os.environ.get("MARKET_AI_RISK_TRIGGER_CONF", "0.70"))

# ----------------------
# Price data
# ----------------------
STOOQ_LATEST_URL = os.environ.get(
    "MARKET_AI_STOOQ_LATEST_URL",
    "https://stooq.com/q/l/?s=xauusd&f=sd2t2ohlc&h&e=csv",
)

STOOQ_HISTORY_URL = os.environ.get(
    "MARKET_AI_STOOQ_HISTORY_URL",
    "https://stooq.com/q/d/l/?s=xauusd&i=d",
)

# ----------------------
# Job runtime safety
# ----------------------
# Hard deadline for one run of market-ai-job.service (seconds).
# Keeping this low prevents systemd oneshot from staying "activating" for a long time.
# With multi-model analysis + translation, you likely want >=180 seconds.
JOB_DEADLINE_SEC = int(os.environ.get("MARKET_AI_JOB_DEADLINE_SEC", "240"))

# Process SITE sources in batches to keep each run fast.
MAX_SITE_SOURCES_PER_RUN = int(os.environ.get("MARKET_AI_MAX_SITE_SOURCES_PER_RUN", "25"))

# ----------------------

# ----------------------
# Proxy / VPN modes
# ----------------------
# IMPORTANT:
# - "auto"   : try direct; if local SOCKS proxy (XRAY) is active, use it.
# - "on"     : force using SOCKS proxy.
# - "off"    : force direct.
# - "2"      : per-request dual try: first WITHOUT VPN, then WITH VPN (xvpn.service)
PROXY_MODE = (os.environ.get("MARKET_AI_PROXY_MODE") or os.environ.get("PROXY_MODE") or "auto").strip().lower()

# SOCKS proxy (used when PROXY_MODE is on/auto and XRAY is running)
SOCKS_PROXY_URL = (os.environ.get("MARKET_AI_PROXY_URL") or os.environ.get("PROXY_URL") or "socks5h://127.0.0.1:10808").strip()

# XRAY control via systemd (optional)
XRAY_CONTROL_ENABLE = (os.environ.get("MARKET_AI_XRAY_CONTROL_ENABLE") or "0").strip() == "1"
XRAY_SERVICE_NAME = (os.environ.get("MARKET_AI_XRAY_SERVICE_NAME") or "xray.service").strip()

# VPN (xvpn) control for PROXY_MODE=2
VPN_SERVICE_NAME = (os.environ.get("MARKET_AI_VPN_SERVICE_NAME") or "xvpn.service").strip()
VPN_USE_SUDO = (os.environ.get("MARKET_AI_VPN_USE_SUDO") or "1").strip() == "1"
VPN_START_GRACE_SEC = float(os.environ.get("MARKET_AI_VPN_START_GRACE_SEC") or 7)
VPN_STOP_GRACE_SEC = float(os.environ.get("MARKET_AI_VPN_STOP_GRACE_SEC") or 4)
VPN_RESTART_PAUSE_SEC = float(os.environ.get("MARKET_AI_VPN_RESTART_PAUSE_SEC") or 3)
VPN_SWITCH_WAIT_SEC = float(os.environ.get("MARKET_AI_VPN_SWITCH_WAIT_SEC") or 3)
VPN_VERIFY_TOTAL_TIMEOUT_SEC = float(os.environ.get("MARKET_AI_VPN_VERIFY_TOTAL_TIMEOUT_SEC") or 25)
VPN_FORCE_DUAL_TRY = (os.environ.get("MARKET_AI_VPN_FORCE_DUAL_TRY") or "1").strip() == "1"
VPN_VERIFY = (os.environ.get("MARKET_AI_VPN_VERIFY") or "1").strip() == "1"

_default_vpn_tests = "https://www.google.com/generate_204,https://1.1.1.1,https://cloudflare.com/cdn-cgi/trace"
VPN_TEST_URLS = [u.strip() for u in (os.environ.get("MARKET_AI_VPN_TEST_URLS") or _default_vpn_tests).split(",") if u.strip()]

# ---------------------------------------------------------------------------
# Compatibility / extra knobs (patch)
# ---------------------------------------------------------------------------

def _env_bool(name: str, default: bool = False) -> bool:
    """Parse common truthy/falsey env var values."""
    v = os.getenv(name)
    if v is None:
        return default
    v = v.strip().lower()
    if v in ("1", "true", "t", "yes", "y", "on"):
        return True
    if v in ("0", "false", "f", "no", "n", "off"):
        return False
    return default


def _env_int(name: str, default: int) -> int:
    """Parse int env var robustly; accepts values like '25' or '25.0'."""
    v = os.getenv(name)
    if v is None or str(v).strip() == "":
        return int(default)
    s = str(v).strip()
    try:
        return int(s)
    except ValueError:
        try:
            return int(float(s))
        except Exception:
            return int(default)

# Some code paths refer to VPN_MODE (string) instead of PROXY_MODE (int).
# Allowed: off | on | dual
VPN_MODE = os.getenv("MARKET_AI_VPN_MODE", "").strip().lower()
if not VPN_MODE:
    # Map PROXY_MODE (string) to VPN_MODE (string)
    if PROXY_MODE in ("off", "0"):
        VPN_MODE = "off"
    elif PROXY_MODE in ("on", "1"):
        VPN_MODE = "on"
    elif PROXY_MODE in ("2", "dual"):
        VPN_MODE = "dual"
    else:
        # auto => behave like dual in Iran (try direct then VPN when needed)
        VPN_MODE = "dual"
if VPN_MODE not in ("off", "on", "dual"):
    VPN_MODE = "dual"

# How long (seconds) we wait for the VPN connectivity check.
# (The VPN manager currently uses VPN_VERIFY_TOTAL_TIMEOUT_SEC too; keep both.)
VPN_VERIFY_TIMEOUT_SEC = _env_int("MARKET_AI_VPN_VERIFY_TIMEOUT_SEC", int(float(globals().get("VPN_VERIFY_TOTAL_TIMEOUT_SEC", 12))))

# Max items we expose on the dashboard (important headlines section).
MAX_IMPORTANT_HEADLINES = _env_int("MARKET_AI_MAX_IMPORTANT_HEADLINES", 10)

# Max articles we try to parse (HTML extraction) from discovered links.
PARSE_MAX_ARTICLES = int(os.getenv("MARKET_AI_PARSE_MAX_ARTICLES", "30"))

# Safety: minimum bars required for technical indicators.
INDICATOR_SAFETY_MIN_BARS = int(os.getenv("MARKET_AI_INDICATOR_SAFETY_MIN_BARS", "220"))

# Feature toggles (kept for compatibility with runner.py imports)
DISABLE_GDELT = _env_bool("MARKET_AI_DISABLE_GDELT", False)
TECHNICAL_DISABLED = _env_bool("MARKET_AI_TECHNICAL_DISABLED", False)
USE_TRANSLATEGEMMA = _env_bool("MARKET_AI_USE_TRANSLATEGEMMA", True)
USE_FINANCE_LLAMA = _env_bool("MARKET_AI_USE_FINANCE_LLAMA", True)

# Price symbol (for logging / UI; core fetchers use STOOQ_* URLs)
PRICE_SYMBOL = os.getenv("MARKET_AI_PRICE_SYMBOL", "xauusd")

# ---------------------------------------------------------------------------
# Backward-compatibility aliases
# برخی فایل‌های قدیمی ممکن است این نام‌ها را import کنند.
# ---------------------------------------------------------------------------

# http_client.py (نسخه‌های قدیمی) ممکن است HTTP_BACKOFF/HTTP_RETRIES/HTTP_TIMEOUT را بخواهد.
HTTP_BACKOFF = float(globals().get('HTTP_BACKOFF_FACTOR', 0.4))
HTTP_RETRIES = int(globals().get('HTTP_MAX_RETRIES', 2))
HTTP_TIMEOUT = float(globals().get('HTTP_TIMEOUT_SEC', 15.0))

# نام‌های رایج دیگر برای تایم‌اوت‌ها
HTTP_CONNECT_TIMEOUT = float(globals().get('HTTP_CONNECT_TIMEOUT_SEC', HTTP_TIMEOUT))
HTTP_READ_TIMEOUT = float(globals().get('HTTP_READ_TIMEOUT_SEC', HTTP_TIMEOUT))

# سازگاری با نام‌های قدیمی برای حداقل تعداد کندل‌ها
INDICATOR_MIN_BARS = INDICATOR_SAFETY_MIN_BARS
SAFETY_MIN_BARS = INDICATOR_SAFETY_MIN_BARS
