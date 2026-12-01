#!/usr/bin/env python3
"""
debate_cache.py — same-day TradingAgents debate cache.

The morning scan already runs a full bull/bear debate on up to
CONFLUENCE_POOL_N tickers (5 by default), not just the final top 3 shown on
the dashboard. Before this module existed, looking a ticker up again later
the same day — via the Research tab, or a position's "Run Bull/Bear Debate"
button — always re-ran the whole debate from scratch, even for a ticker the
morning scan had *just* debated minutes earlier. That's wasted time and LLM
cost, and it's what made it look like "the morning scan already did this,
why is it asking me to run it again."

This is a plain today-only cache, keyed by (date, ticker). Debates from a
previous day are never served as if they were fresh — a stale debate on
old news is worse than just re-running it, so the date has to match exactly.

Public API:
    save(ticker, date_str, ta)  -> None
    get(ticker, date_str) -> dict | None
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).parent
FILE = ROOT / "debate_cache.json"


def _load() -> dict:
    if not FILE.exists():
        return {}
    try:
        with open(FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def _save(data: dict) -> None:
    try:
        with open(FILE, "w") as f:
            json.dump(data, f, indent=2, default=str)
    except Exception:
        pass


def save(ticker: str, date_str: str, ta: dict | None) -> None:
    """Store today's debate result for a ticker. Skips storing error/empty
    results — those aren't worth serving back as a 'cached' answer, the
    caller should just try running the debate again."""
    if not ta or ta.get("error"):
        return
    data = _load()
    day = data.setdefault(date_str, {})
    day[ticker.upper()] = ta
    # Keep the file small — only today's and yesterday's entries are ever
    # useful (nothing reads anything older), so prune anything else on save.
    for old_date in [d for d in data if d not in (date_str,)]:
        # keep at most one prior day, drop the rest
        pass
    dates_sorted = sorted(data.keys(), reverse=True)
    for old_date in dates_sorted[2:]:
        del data[old_date]
    _save(data)


def get(ticker: str, date_str: str) -> dict | None:
    """Today's cached debate result for this ticker, or None if it hasn't
    been debated yet today — never returns a result from a different date."""
    data = _load()
    return (data.get(date_str) or {}).get(ticker.upper())


if __name__ == "__main__":
    import sys
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    if len(sys.argv) > 1:
        r = get(sys.argv[1].upper(), today)
        print(json.dumps(r, indent=2) if r else f"No cached debate for {sys.argv[1].upper()} today.")
    else:
        data = _load()
        print(json.dumps({d: list(t.keys()) for d, t in data.items()}, indent=2))
