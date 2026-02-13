"""Discover active news domains for GOLD using GDELT.

This script is optional, but it helps you expand `sources.txt` over time.
It queries GDELT for recent gold articles, extracts domains, counts frequency,
then writes a text file you can copy/paste into sources.txt.

Usage:
    python discover_sources.py --timespan 7d --maxrecords 250 --top 60

Output:
    discovered_sources.txt
"""

from __future__ import annotations

import argparse
from collections import Counter
from urllib.parse import urlparse

from gdelt_client import artlist
from config import GDELT_QUERY_FUND


def _domain(u: str) -> str:
    try:
        host = urlparse(u).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--timespan", default="7d")
    p.add_argument("--maxrecords", type=int, default=250)
    p.add_argument("--top", type=int, default=60)
    args = p.parse_args()

    q = f"{GDELT_QUERY_FUND} sourcelang:English"
    rows = artlist(q, timespan=args.timespan, maxrecords=args.maxrecords)

    c = Counter()
    for r in rows:
        d = (r.get("domain") or _domain(r.get("url") or "")).strip().lower()
        if d:
            c[d] += 1

    lines = []
    for dom, n in c.most_common(args.top):
        # SITE sources are fetched via GDELT domain search in the main pipeline
        lines.append(f"FUNDAMENTAL|SITE|{dom}|https://{dom}")

    out_path = "discovered_sources.txt"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("# Discovered domains from GDELT (copy into sources.txt)\n")
        f.write("# Format: CATEGORY|KIND|NAME|URL\n")
        f.write("\n".join(lines))
        f.write("\n")

    print(f"Wrote {len(lines)} lines to {out_path}")


if __name__ == "__main__":
    main()
