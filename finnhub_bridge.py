#!/usr/bin/env python3
"""
Finnhub bridge — insider-sentiment (MSPR) feed, added 2026-09-24.

Separate data provider from openbb_bridge.py on purpose: Finnhub isn't one
of OpenBB's installed provider extensions, so this hits Finnhub's REST API
directly with a plain `requests` call, same pattern intel.py already uses
for Yahoo/Reddit. Fails soft to None everywhere — a missing/invalid key or
a network hiccup degrades this one feature, it never breaks a signal card.

Live-verified against the real endpoint before writing the parser (real
response shape, 2026-09-24):
  {"data": [{"symbol": "AAPL", "year": 2026, "month": 2, "change": 6732,
             "mspr": 25.651577}, ...], "symbol": "AAPL"}

MSPR = Monthly Share Purchase Ratio, Finnhub's own normalized -100..+100
score derived from Form 4 insider buy/sell filings for that month:
  positive → net insider buying that month (bullish lean)
  negative → net insider selling that month (bearish lean)
Same hard legal-timing caveat as everything else insider-related in this
project: Form 4 filings are due within 2 business days of the trade, not
instant, and Finnhub's monthly bucket lags a bit further behind that as
filings trickle in — this is "recent," never "live."

Setup: set FINNHUB_API_KEY in .env (free tier, finnhub.io/register,
60 calls/min). Until it's set, insider_sentiment() returns None and
callers skip the feature entirely, exactly like every other optional
data source in this project.
"""
from __future__ import annotations

import os
from datetime import date, timedelta

import requests

FINNHUB_BASE = "https://finnhub.io/api/v1"

# Load .env ourselves (same parser as the other bridges) so the key is found
# even when this module is imported before anything else has loaded it.
from pathlib import Path as _P
_env = _P(__file__).parent / ".env"
if _env.exists():
    for _line in _env.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip())


def _api_key() -> str | None:
    key = os.environ.get("FINNHUB_API_KEY", "").strip()
    return key or None


def insider_sentiment(ticker: str, months: int = 6) -> dict | None:
    """Last `months` of Finnhub's monthly insider-sentiment (MSPR) data for
    `ticker`. Returns None if no FINNHUB_API_KEY is set, the ticker has no
    data on file, or the request fails for any reason (never raises).

    Returned shape:
      {
        "ticker": "AAPL",
        "months": [{"year": 2026, "month": 8, "change": -2878, "mspr": -100}, ...],  # oldest→newest
        "latest_mspr": -100,
        "latest_period": "2026-08",
        "trend": "bearish" | "bullish" | "mixed" | "neutral",
        "note": "...",
      }
    """
    key = _api_key()
    if not key:
        return None
    try:
        end = date.today()
        start = end - timedelta(days=31 * months)
        resp = requests.get(
            f"{FINNHUB_BASE}/stock/insider-sentiment",
            params={
                "symbol": ticker.upper(),
                "from": start.isoformat(),
                "to": end.isoformat(),
                "token": key,
            },
            timeout=8.0,
        )
        if resp.status_code != 200:
            print(f"[finnhub_bridge] insider_sentiment({ticker}) HTTP {resp.status_code}")
            return None
        rows = (resp.json() or {}).get("data") or []
        if not rows:
            return None
        rows.sort(key=lambda r: (r.get("year", 0), r.get("month", 0)))
        latest = rows[-1]
        # Trend read: compare the most recent month against the average of
        # the rest, rather than just eyeballing the single latest number —
        # one noisy month (a scheduled 10b5-1 sale, say) shouldn't flip the
        # read on its own the same way signal_conflict() elsewhere in this
        # project requires more than one signal before acting on it.
        scores = [r.get("mspr") for r in rows if r.get("mspr") is not None]
        avg = sum(scores) / len(scores) if scores else 0
        if avg >= 15:
            trend = "bullish"
        elif avg <= -15:
            trend = "bearish"
        elif scores and (max(scores) - min(scores) >= 40):
            trend = "mixed"
        else:
            trend = "neutral"
        return {
            "ticker": ticker.upper(),
            "months": rows,
            "latest_mspr": latest.get("mspr"),
            "latest_period": f"{latest.get('year')}-{latest.get('month'):02d}" if latest.get("month") else None,
            "avg_mspr": round(avg, 1),
            "trend": trend,
            "note": "MSPR from Finnhub, derived from SEC Form 4 filings (2-business-day legal "
                    "filing window, not live) — positive = net insider buying that month, "
                    "negative = net insider selling.",
        }
    except Exception as e:
        print(f"[finnhub_bridge] insider_sentiment({ticker}) failed: {e!r}")
        return None


if __name__ == "__main__":
    import sys
    import json as _json

    if len(sys.argv) < 2:
        sys.exit("Usage: python finnhub_bridge.py TICKER")
    print(_json.dumps(insider_sentiment(sys.argv[1].upper()), indent=2))
