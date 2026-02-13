Market AI – Hardening Level 1 & 2
=================================

What is included:
- proxy_manager.py
  Controls xray.service safely (start/stop/status)

- robust_fetch.py
  Level-1:
    * 5 retries per URL
    * try with xray proxy
    * fallback to direct connection
  Level-2:
    * circuit breaker for proxy
    * if proxy fails 3 times -> disabled for 10 minutes

How to integrate:
-----------------
1. Copy both .py files into /opt/market_ai
2. In news_fetcher.py replace direct requests/feedparser fetch with:
      from robust_fetch import robust_get
3. Use robust_get(url) instead of requests.get(url)

Behavior summary:
-----------------
- Internet OK -> fastest path
- Site filtered -> proxy path
- Proxy broken -> auto-disabled temporarily
- Internet fully down -> safe NOT signal

This design is production-safe and self-healing.
