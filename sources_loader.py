"""Load news sources from a simple text file.

The user requested a text file that can be updated easily to add/remove sources.

Format (pipe-separated):

    CATEGORY|KIND|NAME|URL

Where:
- CATEGORY: FUNDAMENTAL or TECHNICAL
- KIND: RSS or SITE
    - RSS: URL is an RSS/Atom feed
    - SITE: URL is a normal website; news is fetched via GDELT domain search
- Lines starting with # are comments.

Example:
    FUNDAMENTAL|RSS|World Gold Council|https://www.gold.org/rss.xml
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse
import logging

from config import SOURCES_FILE

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Source:
    category: str  # FUNDAMENTAL | TECHNICAL
    kind: str      # RSS | SITE
    name: str
    url: str
    domain: str


def _normalize_domain(url: str) -> str:
    try:
        parsed = urlparse(url)
        host = parsed.netloc or ""
        host = host.lower().strip()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def load_sources(path: str = SOURCES_FILE) -> list[Source]:
    sources: list[Source] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                parts = [p.strip() for p in line.split("|")]
                if len(parts) < 4:
                    log.warning("Invalid source line (expected 4 fields): %r", line)
                    continue

                category, kind, name, url = parts[:4]
                category = category.upper()
                kind = kind.upper()

                if category not in {"FUNDAMENTAL", "TECHNICAL"}:
                    log.warning("Unknown category %r in line: %r", category, line)
                    continue
                if kind not in {"RSS", "SITE"}:
                    log.warning("Unknown kind %r in line: %r", kind, line)
                    continue

                domain = _normalize_domain(url)
                sources.append(Source(category=category, kind=kind, name=name, url=url, domain=domain))
    except FileNotFoundError:
        log.error("Sources file not found: %s", path)
    except Exception:
        log.exception("Failed to load sources file: %s", path)

    return sources
