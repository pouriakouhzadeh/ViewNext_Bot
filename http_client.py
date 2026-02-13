"""HTTP client helpers.

Supports:
- direct requests
- optional local SOCKS proxy (XRAY) in modes: auto/on
- PROXY_MODE=2: per-request dual try using system VPN service (xvpn.service)

The "mode 2" behavior (requested for Iran/filtered networks):
- For every URL, attempt once with VPN OFF, then once with VPN ON.
- VPN toggling includes a small pause and an optional connectivity test.
- Uses longer timeouts configurable via MARKET_AI_REQUEST_TIMEOUT.
"""

import logging
import time
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import (
    HTTP_BACKOFF,
    HTTP_MAX_RETRIES,
    PROXY_MODE,
    REQUEST_TIMEOUT,
    SOCKS_PROXY_URL,
    VPN_FORCE_DUAL_TRY,
    VPN_VERIFY,
)
from proxy_manager import is_xray_active

logger = logging.getLogger(__name__)

try:
    from vpn_manager import VPNManager

    _vpn_mgr: Optional[VPNManager] = VPNManager()
except Exception:
    VPNManager = None  # type: ignore
    _vpn_mgr = None

_session_direct: Optional[requests.Session] = None
_session_proxy: Optional[requests.Session] = None


def _build_session(use_proxy: bool) -> requests.Session:
    s = requests.Session()

    retry = Retry(
        total=HTTP_MAX_RETRIES,
        connect=HTTP_MAX_RETRIES,
        read=HTTP_MAX_RETRIES,
        status=HTTP_MAX_RETRIES,
        backoff_factor=HTTP_BACKOFF,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=None,  # retry on any method
        raise_on_status=False,
    )

    adapter = HTTPAdapter(max_retries=retry, pool_connections=50, pool_maxsize=50)
    s.mount("http://", adapter)
    s.mount("https://", adapter)

    if use_proxy:
        s.proxies.update({"http": SOCKS_PROXY_URL, "https": SOCKS_PROXY_URL})

    logger.info("HTTP session initialized (proxy=%s)", "on" if use_proxy else "off")
    return s


def get_session(force_proxy: Optional[bool] = None) -> requests.Session:
    """Get a cached requests.Session.

    If PROXY_MODE=2, always returns a direct session (VPN mode is handled in safe_request).
    """

    global _session_direct, _session_proxy

    if PROXY_MODE in ("2", "vpn", "xvpn"):
        if _session_direct is None:
            _session_direct = _build_session(use_proxy=False)
        return _session_direct

    use_proxy = False
    if force_proxy is True:
        use_proxy = True
    elif force_proxy is False:
        use_proxy = False
    else:
        # auto behavior
        if PROXY_MODE == "on":
            use_proxy = True
        elif PROXY_MODE == "off":
            use_proxy = False
        else:
            use_proxy = is_xray_active()

    if use_proxy:
        if _session_proxy is None:
            _session_proxy = _build_session(use_proxy=True)
        return _session_proxy

    if _session_direct is None:
        _session_direct = _build_session(use_proxy=False)
    return _session_direct


def _do_request(
    session: requests.Session,
    method: str,
    url: str,
    timeout: float,
    **kwargs,
) -> requests.Response:
    return session.request(method, url, timeout=timeout, **kwargs)


def _safe_request_mode2(method: str, url: str, timeout: float, **kwargs) -> requests.Response:
    """Mode 2: try per URL without VPN then with VPN.

    NOTE: We do NOT use SOCKS proxy here. We toggle the system VPN service instead.
    """

    if _vpn_mgr is None:
        raise RuntimeError("PROXY_MODE=2 requested, but vpn_manager.py could not be loaded")

    session = get_session(force_proxy=False)

    resp_direct: Optional[requests.Response] = None
    resp_vpn: Optional[requests.Response] = None
    err_direct: Optional[BaseException] = None
    err_vpn: Optional[BaseException] = None

    # 1) WITHOUT VPN
    try:
        _vpn_mgr.ensure_vpn(False, verify=False)
        resp_direct = _do_request(session, method, url, timeout=timeout, **kwargs)
    except BaseException as e:
        err_direct = e

    # 2) WITH VPN (always, if VPN_FORCE_DUAL_TRY; otherwise only when direct failed)
    if VPN_FORCE_DUAL_TRY or resp_direct is None:
        try:
            _vpn_mgr.ensure_vpn(True, verify=VPN_VERIFY)
            resp_vpn = _do_request(session, method, url, timeout=timeout, **kwargs)
        except BaseException as e:
            err_vpn = e

    # Choose best response
    candidates = [r for r in (resp_direct, resp_vpn) if r is not None]
    if candidates:
        def score(r: requests.Response) -> tuple:
            # Prefer HTTP 200, then larger body
            status = r.status_code
            ok = 1 if status == 200 else 0
            clen = 0
            try:
                clen = len(r.text or "")
            except Exception:
                clen = 0
            return (ok, status, clen)

        best = sorted(candidates, key=score, reverse=True)[0]
        return best

    # No response; raise most relevant error
    if err_vpn is not None:
        raise err_vpn
    if err_direct is not None:
        raise err_direct

    raise RuntimeError("request failed without exception")


def safe_request(method: str, url: str, timeout: Optional[float] = None, **kwargs) -> requests.Response:
    """Robust request entry point used by the whole project."""

    # requests accepts either a single float/int or a (connect, read) tuple
    if timeout is None:
        timeout = REQUEST_TIMEOUT
    # Normalize strings -> float, and tuples/lists -> (float, float)
    if isinstance(timeout, (tuple, list)):
        if len(timeout) != 2:
            raise ValueError(f"timeout tuple must have 2 elements, got {len(timeout)}")
        timeout = (float(timeout[0]), float(timeout[1]))
    else:
        timeout = float(timeout)


    # VPN mode 2
    if PROXY_MODE in ("2", "vpn", "xvpn"):
        return _safe_request_mode2(method, url, timeout, **kwargs)

    # Existing behavior: direct + optional SOCKS proxy
    session = get_session(force_proxy=None)

    last_err: Optional[BaseException] = None
    for attempt in range(2):
        try:
            return _do_request(session, method, url, timeout=timeout, **kwargs)
        except BaseException as e:
            last_err = e
            # If first attempt was direct and proxy exists, retry with proxy
            if attempt == 0 and PROXY_MODE == "auto" and not is_xray_active():
                # no proxy to try
                break
            if attempt == 0 and PROXY_MODE == "auto" and is_xray_active():
                logger.warning("Direct request failed; retrying via SOCKS proxy (xray)")
                session = get_session(force_proxy=True)
                continue
            time.sleep(min(1.5, 0.2 + attempt * HTTP_BACKOFF))

    raise last_err if last_err is not None else RuntimeError("HTTP request failed")


def _normalize_url_timeout(url_or_session, args, timeout):
    """Backward-compatible argument normalization.

    Supports both:
      - safe_get(url, timeout=..., ...)
      - safe_get(url, timeout, ...)
      - safe_get(session, url, timeout=..., ...)
      - safe_get(session, url, timeout, ...)

    The *session* positional argument is accepted for compatibility but is
    currently ignored; safe_request manages its own session based on PROXY_MODE.
    """
    try:
        import requests  # local import to avoid circulars
        is_session = isinstance(url_or_session, requests.Session)
    except Exception:
        is_session = False

    if is_session:
        if not args:
            raise TypeError("safe_get(session, url, ...) missing url argument")
        url = args[0]
        remaining = args[1:]
    else:
        url = url_or_session
        remaining = args

    if remaining:
        if timeout is not None:
            raise TypeError("timeout provided both positionally and as keyword")
        if len(remaining) > 1:
            raise TypeError("too many positional arguments")
        timeout = remaining[0]

    return url, timeout


def safe_get(url_or_session, *args, timeout: Optional[float] = None, **kwargs) -> requests.Response:
    url, timeout = _normalize_url_timeout(url_or_session, args, timeout)
    return safe_request("GET", url, timeout=timeout, **kwargs)


def safe_post(url_or_session, *args, timeout: Optional[float] = None, **kwargs) -> requests.Response:
    url, timeout = _normalize_url_timeout(url_or_session, args, timeout)
    return safe_request("POST", url, timeout=timeout, **kwargs)


def safe_head(url_or_session, *args, timeout: Optional[float] = None, **kwargs) -> requests.Response:
    url, timeout = _normalize_url_timeout(url_or_session, args, timeout)
    return safe_request("HEAD", url, timeout=timeout, **kwargs)
