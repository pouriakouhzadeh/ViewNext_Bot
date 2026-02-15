"""Article text extraction.

Primary path: use Jina AI proxy (r.jina.ai) which returns readable text.
Fallback: fetch raw HTML and extract paragraph text.

This module is hardened and should never raise to the caller.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from bs4 import BeautifulSoup

from config import REQUEST_TIMEOUT
from http_client import get_session, safe_get

log = logging.getLogger("article_parser")

_USER_AGENT_HINT = "Mozilla/5.0"


def _jina_url(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return u
    if not re.match(r"^https?://", u, flags=re.I):
        u = "https://" + u
    # r.jina.ai expects the target URL after the prefix.
    return "https://r.jina.ai/" + u


def _extract_text_from_html(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    # remove scripts/styles
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    # prefer <article>
    root = soup.find("article") or soup.body or soup

    paras = []
    for p in root.find_all(["p", "li"]):
        t = (p.get_text(" ", strip=True) or "").strip()
        if len(t) >= 40:
            paras.append(t)
        if len(paras) >= 20:
            break

    txt = "\n".join(paras).strip()
    # collapse whitespace
    txt = re.sub(r"\s+", " ", txt)
    return txt


def fetch_article_text(
    url: str,
    *,
    session=None,
    timeout: Optional[float] = None,
) -> str:
    """Return a best-effort plain-text article body."""

    timeout = float(timeout or REQUEST_TIMEOUT)
    sess = session or get_session()

    # 1) Jina
    try:
        r = safe_get(sess, _jina_url(url), timeout=timeout)
        if r.ok and r.text and len(r.text) > 200:
            return r.text.strip()
    except Exception as e:
        log.debug("Jina fetch failed url=%s err=%r", url, e)

    # 2) Direct HTML
    try:
        r = safe_get(sess, url, timeout=timeout)
        if r.ok and r.text:
            t = _extract_text_from_html(r.text)
            if t:
                return t
    except Exception as e:
        log.debug("Direct HTML fetch failed url=%s err=%r", url, e)

    return ""

# Backward compatible alias
extract_text = fetch_article_text


# ---------------------------------------------------------------------------
# Backward compatibility: older runner.py expects an ArticleParser class
# ---------------------------------------------------------------------------

class ArticleParser:
    """Compatibility wrapper.

    Older runner versions do:
        parser = ArticleParser()
        text = parser.extract_text(url)

    We keep the underlying implementation in fetch_article_text().
    """

    def __init__(self, session=None):
        self.session = session

    # Many callers historically used ArticleParser.extract_text(url) as a static call.
    # Keep that working.
    @staticmethod
    def extract_text_static(url: str, *, timeout: float = None) -> str:
        return fetch_article_text(url, session=None, timeout=timeout)

    @staticmethod
    def extract_text(url: str, *, timeout: float = None) -> str:
        """Compatibility: allow ArticleParser.extract_text(url) and parser.extract_text(url)."""
        return fetch_article_text(url, session=None, timeout=timeout)
