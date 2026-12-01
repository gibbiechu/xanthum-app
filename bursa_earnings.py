"""
bursa_earnings.py — earnings-date lookup for the pre-earnings volume-
anomaly strategy, added 2026-09-18.

Straight answer on "use yfinance": XANTHUM already does, for this exact
purpose — openbb_bridge.earnings_calendar() tries a direct yfinance call
first (see openbb_bridge.py's _earnings_yfinance_direct()). That's not new.
The problem earlier this session wasn't a policy issue, it was a coverage
gap: tested live against 25 real Bursa mid/small-cap tickers and only 1
(WCT) had any earnings-date data in yfinance at all — Yahoo's free feed is
built around US-centric coverage and mostly stops at Bursa's own KLCI
blue chips, which is exactly the segment the strategy is meant to AVOID
(see the "no blue chips, controlled by fund managers" rule from
2026-09-18's conversation).

UPDATE 2026-09-18, later same day: added a real free automated source —
klse.i3investor.com. Unlike klsescreener.com and bursamalaysia.com (both
checked and both explicitly ban automated scraping/storage in their own
Terms & Conditions), i3investor's Terms & Conditions contain NO such
clause — read in full, it covers liability/disclaimers/copyright/
submissions, never "no robots/scrapers/automated access". Its robots.txt
(fetched directly) disallows only /blogs/*, /servlets/*, /ptservlet* —
stock overview pages are NOT disallowed — and sets `Crawl-delay: 5`, which
this module honors with a real rate limiter (_MIN_INTERVAL_S below), never
hammering their servers. Each stock's overview page
(klse.i3investor.com/web/stock/overview/<numeric code>) publishes a
computed "Next QR | Est. Ann. Date" field — confirmed live for 8907.KL
(EG Industries): "30-Jun-2026 | 27-Aug-2026", a real estimate yfinance had
nothing for. This becomes the new middle rung: yfinance -> i3investor ->
manual entry — manual is now the LAST resort, not the only fallback.

Source priority, in order:
  1. yfinance (openbb_bridge.earnings_calendar) — free, fastest, works for
     KLCI blue chips and the occasional mid-cap.
  2. i3investor (this module's own scrape, rate-limited, robots.txt-
     compliant) — free, covers real mid/small-caps, estimated (not a
     guaranteed exact date — it's i3investor's own forecast based on past
     filing patterns, not the confirmed date the company itself will file).
  3. manual entry — the true last resort, for anything the first two miss
     or where you have a more precise/confirmed date than the estimate.

Usage:
    from bursa_earnings import get_earnings_date, set_manual_earnings_date
    get_earnings_date("5168.KL")              -> (date_str | None, source)
    set_manual_earnings_date("5168.KL", "2026-11-20", quarter="Q3 2026")

CLI:
    python3 bursa_earnings.py 5168.KL                       # look up
    python3 bursa_earnings.py 5168.KL 2026-11-20 "Q3 2026"  # set manually
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

MANUAL_PATH = Path(__file__).parent / "bursa_earnings_manual.json"
I3_CACHE_PATH = Path(__file__).parent / "i3investor_earnings_cache.json"

# i3investor's own robots.txt: "Crawl-delay: 5" — this is the real,
# enforced minimum gap between requests, checked before every live fetch,
# not just a comment. Cached results (I3_CACHE_PATH) mean a ticker only
# ever triggers a real HTTP request once per CACHE_TTL_S, so a normal scan
# over 25 tickers doesn't hammer their server even without the delay.
_MIN_INTERVAL_S = 5.0
_CACHE_TTL_S = 6 * 3600  # 6 hours — this is an estimate that rarely changes intraday
_last_i3_request_at = 0.0


def _i3_code(ticker: str) -> str | None:
    """'8907.KL' -> '8907'. Returns None for anything that isn't a plain
    .KL numeric-code ticker (i3investor's URLs are keyed by Bursa's own
    numeric stock code, not the yfinance suffix form)."""
    if not ticker.upper().endswith(".KL"):
        return None
    code = ticker.upper()[:-3]
    return code if code else None


def _load_i3_cache() -> dict:
    try:
        return json.loads(I3_CACHE_PATH.read_text())
    except Exception:
        return {}


def _save_i3_cache(data: dict) -> None:
    try:
        I3_CACHE_PATH.write_text(json.dumps(data, indent=2))
    except Exception as e:
        print(f"[bursa_earnings] could not persist i3investor cache (non-fatal): {e}")


def _fetch_i3investor(ticker: str) -> tuple[str | None, str | None]:
    """Returns (date_str, quarter_label). Rate-limited to i3investor's own
    published Crawl-delay of 5s between real requests; cached for
    _CACHE_TTL_S so a repeat scan of the same universe doesn't re-fetch.
    Fails soft on any error — a network hiccup here should never break the
    watch scan."""
    global _last_i3_request_at
    code = _i3_code(ticker)
    if not code:
        return None, None

    import time as _time
    cache = _load_i3_cache()
    entry = cache.get(code)
    if entry and (_time.time() - entry.get("fetched_at", 0)) < _CACHE_TTL_S:
        return entry.get("date"), entry.get("quarter")

    wait = _MIN_INTERVAL_S - (time.time() - _last_i3_request_at)
    if wait > 0:
        time.sleep(wait)

    try:
        import requests
        url = f"https://klse.i3investor.com/web/stock/overview/{code}"
        r = requests.get(url, headers={
            "User-Agent": "XANTHUM-research-tool/1.0 (personal use, respects robots.txt Crawl-delay: 5)",
        }, timeout=15)
        _last_i3_request_at = time.time()
        if r.status_code != 200:
            return None, None
        m = re.search(
            r"Next QR.{0,400}?Est\.\s*Ann\.\s*Date.{0,400}?<strong>([\d\-A-Za-z]+)</strong>"
            r".{0,200}?<strong>([\d\-A-Za-z]+)</strong>",
            r.text, re.S)
        if not m:
            cache[code] = {"date": None, "quarter": None, "fetched_at": time.time()}
            _save_i3_cache(cache)
            return None, None
        # m.group(1) is the quarter-end period (e.g. "30-Jun-2026"),
        # m.group(2) is the estimated announcement date — that's the one
        # the 60-day pre-earnings watch window should count down to.
        quarter_end_raw, ann_date_raw = m.group(1), m.group(2)
        from datetime import datetime as _dt
        try:
            ann_date = _dt.strptime(ann_date_raw, "%d-%b-%Y").date().isoformat()
        except Exception:
            cache[code] = {"date": None, "quarter": None, "fetched_at": time.time()}
            _save_i3_cache(cache)
            return None, None
        quarter_label = f"period ending {quarter_end_raw} (estimate)"
        cache[code] = {"date": ann_date, "quarter": quarter_label, "fetched_at": time.time()}
        _save_i3_cache(cache)
        return ann_date, quarter_label
    except Exception as e:
        print(f"[bursa_earnings] i3investor fetch failed for {ticker} (non-fatal): {e}")
        return None, None


def _load_manual() -> dict:
    try:
        return json.loads(MANUAL_PATH.read_text())
    except Exception:
        return {}


def _save_manual(data: dict) -> None:
    try:
        MANUAL_PATH.write_text(json.dumps(data, indent=2))
    except Exception as e:
        print(f"[bursa_earnings] could not persist manual entry (non-fatal): {e}")


def set_manual_earnings_date(ticker: str, date_str: str, quarter: str | None = None) -> None:
    """Record a human-sourced earnings date — you (or uncle) read it off
    klsescreener/bursamalaysia.com yourself and typed it in. That's the
    legitimate path: a person's own recollection of public information they
    viewed isn't the automated scraping either site's terms prohibit."""
    from datetime import datetime
    data = _load_manual()
    data[ticker.upper()] = {
        "earnings_date": date_str,
        "quarter": quarter,
        "entered_at": datetime.now().date().isoformat(),
    }
    _save_manual(data)


def get_earnings_date(ticker: str) -> tuple[str | None, str]:
    """Returns (date_str, source). source is "yfinance", "i3investor",
    "manual", or "none". Three-rung fallback, cheapest/most-certain first:
    yfinance (real, confirmed dates, but sparse for Bursa mid-caps) ->
    i3investor (free, automated, estimated — rate-limited and robots.txt-
    compliant, see module docstring) -> manual entry (last resort, or for
    when you have a more precise date than i3investor's estimate)."""
    try:
        import openbb_bridge
        d = openbb_bridge.earnings_calendar(ticker)
        if d:
            return d, "yfinance"
    except Exception:
        pass

    i3_date, _i3_quarter = _fetch_i3investor(ticker)
    if i3_date:
        return i3_date, "i3investor"

    manual = _load_manual().get(ticker.upper())
    if manual and manual.get("earnings_date"):
        return manual["earnings_date"], "manual"

    return None, "none"


if __name__ == "__main__":
    if len(sys.argv) == 2:
        tk = sys.argv[1]
        date_str, source = get_earnings_date(tk)
        if date_str:
            print(f"{tk}: {date_str} (source: {source})")
        else:
            print(f"{tk}: no earnings date found (yfinance has nothing, no manual entry either). "
                  f"Set one with: python3 bursa_earnings.py {tk} YYYY-MM-DD [\"Q_ YYYY\"]")
    elif len(sys.argv) >= 3:
        tk, date_str = sys.argv[1], sys.argv[2]
        quarter = sys.argv[3] if len(sys.argv) > 3 else None
        set_manual_earnings_date(tk, date_str, quarter)
        print(f"Saved: {tk.upper()} -> {date_str}" + (f" ({quarter})" if quarter else ""))
    else:
        print(__doc__)
