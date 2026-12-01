#!/usr/bin/env python3
"""
OpenBB bridge — the data layer for XANTHUM.

Replaces direct yfinance/requests-scraping calls with the OpenBB Platform
SDK (github.com/OpenBB-finance/OpenBB), a real open-source data platform
used across the rest of the finance/quant industry. OpenBB is a *router*,
not a data source itself — under the free tier it routes most equity calls
through its own "yfinance" provider plugin, so on day one the underlying
numbers are the same Yahoo Finance data the project already used. What
changes is the interface: one standardized `obb.*` call instead of hand
-rolled `yf.Ticker(...)` calls scattered across scanner.py / intel.py /
atlas_bridge.py, and a straight path to swapping in a paid provider
(FMP, Polygon, Intrinio, Benzinga...) later just by changing `provider=`
or adding a PAT — no code changes needed elsewhere.

INSTALL:
    pip install openbb --pre

Optional (only if you add a paid data provider later):
    obb.account.login(pat="YOUR_OPENBB_HUB_PAT")   # or set OPENBB_PAT in .env

Every function here returns plain dicts/lists (already `.to_dict()`'d out of
OpenBB's OBBject wrapper) so call sites don't need to know anything about
OpenBB's internals. Every function degrades to `None` / `[]` on failure
rather than raising, matching the fail-soft style used everywhere else in
this project — a bad ticker or a rate-limited provider should never crash
the scan.

This module is data-only. It never places or suggests placing an order.
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).parent

# Free, no-API-key congressional trades feed (Senate eFD + House Clerk PTRs),
# added 2026-09-24 to replace the paid-FMP-only OpenBB path — see
# congressional_trades() below. 100 req/day free tier, no signup needed.
CONGRESSINVESTS_BASE = "https://congressinfor-production.up.railway.app"

# Load .env if present (same simple parser used elsewhere in this project)
_env_file = ROOT / ".env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip())

_obb = None
_obb_import_error: str | None = None


def _get_obb():
    """Lazy singleton import — OpenBB's first import builds a local provider
    registry and is noticeably slower than a normal import, so only pay that
    cost if something actually calls into this module."""
    global _obb, _obb_import_error
    if _obb is not None:
        return _obb
    try:
        from openbb import obb as _obb_module
        pat = os.environ.get("OPENBB_PAT")
        if pat:
            try:
                _obb_module.account.login(pat=pat)
            except Exception:
                pass  # PAT login is optional; free providers still work without it
        _obb = _obb_module
        return _obb
    except Exception as e:  # ImportError if not installed, or init failure
        _obb_import_error = str(e)
        return None


def openbb_available() -> bool:
    return _get_obb() is not None


DEFAULT_PROVIDER = os.environ.get("OPENBB_PROVIDER", "yfinance")


# ---------------------------------------------------------------------------
# Quotes / price history
# ---------------------------------------------------------------------------

_QCACHE: dict = {}
QUOTE_TTL = 15.0          # 2026-10-19: /api/quotes polls every ~2 s → 5 holdings × .info (quoteSummary + crumb + v7)
QUOTE_FAIL_TTL = 60.0     # = ~950 Yahoo calls per holding in 30 min → 401 crumb storm. One cached answer per ticker.


def get_quote(ticker: str, provider: str = DEFAULT_PROVIDER) -> dict | None:
    import time as _t
    k = (ticker or "").upper()
    hit = _QCACHE.get(k)
    if hit and _t.time() - hit[0] < (QUOTE_TTL if hit[1] else QUOTE_FAIL_TTL):
        return dict(hit[1]) if hit[1] else None
    q = _get_quote_uncached(ticker, provider)
    _QCACHE[k] = (_t.time(), q)
    return q


def _get_quote_uncached(ticker: str, provider: str = DEFAULT_PROVIDER) -> dict | None:
    """Live-ish quote: last price, volume, day range. Free/yfinance provider
    is delayed like the rest of this project's data.

    Same OpenBB-routing fragility as screen()/get_fundamentals() below — a
    full system check found this silently returning None for real tickers
    too, so it gets the same direct-yfinance-first treatment."""
    direct = _quote_yfinance_direct(ticker)
    if direct:
        return direct

    obb = _get_obb()
    if obb is None:
        return None
    try:
        result = obb.equity.price.quote(symbol=ticker, provider=provider)
        rows = result.to_dict().get("results") if hasattr(result, "to_dict") else None
        if not rows:
            return None
        row = rows[0] if isinstance(rows, list) else rows
        return {
            "ticker": ticker.upper(),
            "price": row.get("last_price") or row.get("close") or row.get("price"),
            "volume": row.get("volume"),
            "day_low": row.get("low"),
            "day_high": row.get("high"),
            "prev_close": row.get("prev_close"),
        }
    except Exception:
        return None


def _quote_yfinance_direct(ticker: str) -> dict | None:
    try:
        import yfinance as yf
        info = yf.Ticker(ticker).info or {}
        price = info.get("currentPrice") or info.get("regularMarketPrice")
        if not price:
            return None
        return {
            "ticker": ticker.upper(),
            "price": price,
            "volume": info.get("volume") or info.get("regularMarketVolume"),
            "day_low": info.get("dayLow") or info.get("regularMarketDayLow"),
            "day_high": info.get("dayHigh") or info.get("regularMarketDayHigh"),
            "prev_close": info.get("previousClose"),
        }
    except Exception:
        return None


def get_price_history(ticker: str, interval: str = "1d", period_days: int = 365,
                       provider: str = DEFAULT_PROVIDER) -> list[dict]:
    """OHLCV bars, most-recent-last. interval: '1m'|'5m'|'15m'|'1h'|'1d'."""
    direct = _history_yfinance_direct(ticker, interval, period_days)
    if direct:
        return direct

    obb = _get_obb()
    if obb is None:
        return []
    try:
        result = obb.equity.price.historical(
            symbol=ticker, interval=interval, provider=provider,
        )
        data = result.to_dict().get("results") if hasattr(result, "to_dict") else []
        return data[-period_days:] if data else []
    except Exception:
        return []


_YF_INTERVAL_MAP = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "60m", "1d": "1d"}
_YF_PERIOD_FOR_INTERVAL = {"1m": "7d", "5m": "60d", "15m": "60d", "1h": "1y", "1d": "2y"}  # 2026-10-23: "730d" now fails on Yahoo (range check) → 1h charts were EMPTY for every holding


def _history_yfinance_direct(ticker: str, interval: str, period_days: int) -> list[dict]:
    try:
        import yfinance as yf
        yf_interval = _YF_INTERVAL_MAP.get(interval, "1d")
        yf_period = _YF_PERIOD_FOR_INTERVAL.get(interval, "1y")
        hist = yf.Ticker(ticker).history(period=yf_period, interval=yf_interval)
        if hist is None or hist.empty:
            return []
        out = []
        for idx, row in hist.iterrows():
            out.append({
                "date": str(idx), "open": float(row["Open"]), "high": float(row["High"]),
                "low": float(row["Low"]), "close": float(row["Close"]),
                "volume": float(row.get("Volume", 0) or 0),
            })
        return out[-period_days:] if out else []
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Fundamentals
# ---------------------------------------------------------------------------

def get_fundamentals(ticker: str, provider: str = DEFAULT_PROVIDER) -> dict | None:
    """Market cap, sector, and profile info — used for the ETF/index/market
    -cap filters in scanner.py.

    Same issue as screen(): OpenBB's equity.profile() route was traced to
    silently returning nothing for real, valid tickers (AAPL/NVDA both came
    back None), which meant scanner.py's market-cap filter rejected every
    single candidate regardless of quality — the actual cause of the morning
    scan returning "0 tickers scanned" even once the screener fix above was
    in. Direct yfinance .info is tried first for the same reason: fewer
    layers between us and the real Yahoo data."""
    direct = _fundamentals_yfinance_direct(ticker)
    if direct:
        return direct

    obb = _get_obb()
    if obb is None:
        return None
    try:
        result = obb.equity.profile(symbol=ticker, provider=provider)
        rows = result.to_dict().get("results") if hasattr(result, "to_dict") else None
        if not rows:
            return None
        row = rows[0] if isinstance(rows, list) else rows
        return {
            "ticker": ticker.upper(),
            "market_cap": row.get("market_cap"),
            "name": row.get("name") or row.get("long_name"),
            "sector": row.get("sector"),
            "industry": row.get("industry"),
            "type": row.get("asset_type") or row.get("type"),
        }
    except Exception:
        return None


def _fundamentals_yfinance_direct(ticker: str) -> dict | None:
    try:
        import yfinance as yf
        info = yf.Ticker(ticker).info or {}
        cap = info.get("marketCap")
        name = info.get("longName") or info.get("shortName")
        if not cap and not name:
            return None  # empty/delisted ticker — let caller fall through
        return {
            "ticker": ticker.upper(),
            "market_cap": cap,
            "name": name,
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "type": info.get("quoteType"),
        }
    except Exception:
        return None


def insider_institutional_summary(ticker: str) -> dict | None:
    """Insider transactions + institutional ownership, direct from yfinance
    (free, no paid provider needed — same 'direct yfinance first' pattern
    as _fundamentals_yfinance_direct above). Added 2026-09-13 as a new
    signal input: a cluster of insiders buying, or a rising institutional
    ownership stake, is real information the existing 4 analysts (market/
    technical, fundamentals, news, sentiment) don't look at at all.

    Returns None on any failure or if yfinance has nothing for this ticker
    — never raises, matching this module's fail-soft style. Net insider
    shares is signed: positive = net buying, negative = net selling."""
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)

        insider_buys = insider_sells = 0
        net_shares = 0.0
        recent_insiders: list[str] = []
        try:
            df = t.insider_transactions
            if df is not None and not df.empty:
                # yfinance column names have shifted across versions —
                # match loosely rather than hardcoding one exact name.
                text_col = next((c for c in df.columns if "Text" in c or "Transaction" in c), None)
                shares_col = next((c for c in df.columns if "Shares" in c), None)
                name_col = next((c for c in df.columns if "Insider" in c), None)
                for _, row in df.head(20).iterrows():
                    txt = str(row.get(text_col, "")) if text_col else ""
                    shares = row.get(shares_col, 0) if shares_col else 0
                    try:
                        shares = float(shares or 0)
                    except Exception:
                        shares = 0.0
                    is_buy = "buy" in txt.lower() or "purchase" in txt.lower()
                    is_sell = "sale" in txt.lower() or "sell" in txt.lower()
                    if is_buy:
                        insider_buys += 1
                        net_shares += abs(shares)
                        if name_col:
                            recent_insiders.append(str(row.get(name_col, "")))
                    elif is_sell:
                        insider_sells += 1
                        net_shares -= abs(shares)
        except Exception:
            pass

        pct_institutions_held = None
        try:
            mh = t.major_holders
            if mh is not None and not mh.empty:
                # Current yfinance shape: index = label (e.g.
                # 'institutionsPercentHeld'), single 'Value' column holding
                # a fraction (0.6634, not 66.34) — matched by index label
                # rather than a fixed row position, and converted to a
                # plain percentage for display.
                value_col = "Value" if "Value" in mh.columns else mh.columns[0]
                for label in mh.index:
                    if "institutionspercentheld" in str(label).lower().replace(" ", ""):
                        try:
                            pct_institutions_held = round(float(mh.loc[label, value_col]) * 100, 2)
                        except Exception:
                            pass
                        break
        except Exception:
            pass

        if insider_buys == 0 and insider_sells == 0 and pct_institutions_held is None:
            return None

        return {
            "ticker": ticker.upper(),
            "insider_buys": insider_buys,
            "insider_sells": insider_sells,
            "net_insider_shares": round(net_shares, 0),
            "recent_insiders": recent_insiders[:5],
            "pct_institutions_held": pct_institutions_held,
        }
    except Exception as e:
        # Was a silent `except: return None` — indistinguishable from "this
        # ticker legitimately has no insider data" from the outside. Found
        # 2026-09-22 via a real user report: a DELL card was missing
        # insider/options data entirely with no way to tell whether that was
        # legit or a swallowed fetch error. Logged (not raised — this stays
        # fail-soft, one ticker's data gap never blocks a scan) so a real
        # failure is at least diagnosable in the server console instead of
        # permanently invisible.
        print(f"[openbb_bridge] insider_institutional_summary({ticker}) failed: {e!r}")
        return None


def options_flow_summary(ticker: str, unusual_vol_oi_ratio: float = 3.0) -> dict | None:
    """Nearest-expiry options activity, direct from yfinance (free, no paid
    provider). Added 2026-09-13 as a new signal input — unusual options
    activity (a strike trading many times its existing open interest in a
    single session) often front-runs a price move, and none of the existing
    analysts look at the options market at all.

    'Unusual' here is a plain, checkable rule — volume >= unusual_vol_oi_ratio
    times open interest on a strike — not a proprietary/black-box flag.
    Returns None on failure, no options chain, or an illiquid/ETF-only
    ticker with nothing meaningful to report."""
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        expiries = t.options
        if not expiries:
            return None
        nearest = expiries[0]
        chain = t.option_chain(nearest)
        calls, puts = chain.calls, chain.puts
        if calls is None or puts is None or (calls.empty and puts.empty):
            return None

        call_vol = int(calls["volume"].fillna(0).sum())
        put_vol = int(puts["volume"].fillna(0).sum())
        put_call_ratio = round(put_vol / call_vol, 2) if call_vol else None

        unusual = []
        for df, side in ((calls, "CALL"), (puts, "PUT")):
            for _, row in df.iterrows():
                vol = row.get("volume") or 0
                oi = row.get("openInterest") or 0
                if oi > 0 and vol >= unusual_vol_oi_ratio * oi and vol >= 100:
                    unusual.append({
                        "side": side,
                        "strike": float(row.get("strike")),
                        "volume": int(vol),
                        "open_interest": int(oi),
                        "ratio": round(vol / oi, 1),
                    })
        unusual.sort(key=lambda r: -r["ratio"])

        return {
            "ticker": ticker.upper(),
            "expiry": nearest,
            "call_volume": call_vol,
            "put_volume": put_vol,
            "put_call_ratio": put_call_ratio,
            "unusual_activity": unusual[:5],
        }
    except Exception as e:
        # Same fix as insider_institutional_summary above — logged instead
        # of silently swallowed, still fail-soft (returns None, never raises).
        print(f"[openbb_bridge] options_flow_summary({ticker}) failed: {e!r}")
        return None


def earnings_calendar(ticker: str, provider: str = DEFAULT_PROVIDER) -> str | None:
    """ISO date string of next earnings, or None."""
    direct = _earnings_yfinance_direct(ticker)
    if direct:
        return direct

    obb = _get_obb()
    if obb is None:
        return None
    try:
        result = obb.equity.calendar.earnings(symbol=ticker, provider=provider)
        rows = result.to_dict().get("results") if hasattr(result, "to_dict") else []
        if not rows:
            return None
        row = rows[0] if isinstance(rows, list) else rows
        return row.get("report_date") or row.get("date")
    except Exception:
        return None


def _earnings_yfinance_direct(ticker: str) -> str | None:
    try:
        import yfinance as yf
        cal = yf.Ticker(ticker).calendar
        if not cal:
            return None
        # yfinance returns either a dict {'Earnings Date': [date, ...]} or a
        # DataFrame depending on version — handle both without caring which.
        dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
        if dates:
            d = dates[0] if isinstance(dates, list) else dates
            return str(d)[:10]
        return None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# News
# ---------------------------------------------------------------------------

def get_news(ticker: str, limit: int = 6, provider: str = DEFAULT_PROVIDER) -> list[dict]:
    """[{title, url, publisher}] — same shape intel.py already expects, so
    call sites don't need to change their formatting logic."""
    direct = _news_yfinance_direct(ticker, limit)
    if direct:
        return direct

    obb = _get_obb()
    if obb is None:
        return []
    try:
        result = obb.news.company(symbol=ticker, limit=limit, provider=provider)
        rows = result.to_dict().get("results") if hasattr(result, "to_dict") else []
        out = []
        for row in rows[:limit]:
            title = row.get("title")
            if not title:
                continue
            out.append({
                "title": title,
                "url": row.get("url") or "",
                "publisher": row.get("provider") or row.get("publisher") or "",
            })
        return out
    except Exception:
        return []


def _news_yfinance_direct(ticker: str, limit: int) -> list[dict]:
    try:
        import yfinance as yf
        items = yf.Ticker(ticker).news or []
        out = []
        for it in items[:limit]:
            # yfinance's news items nest the real fields under "content" in
            # newer versions, but keep the flat shape as a fallback so this
            # doesn't silently break again on the next yfinance update.
            c = it.get("content", it)
            title = c.get("title")
            if not title:
                continue
            url = (c.get("canonicalUrl") or {}).get("url") or c.get("link") or ""
            publisher = (c.get("provider") or {}).get("displayName") or c.get("publisher") or ""
            out.append({"title": title, "url": url, "publisher": publisher})
        return out
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Screeners / movers (replaces scanner.py's yahoo_screen)
# ---------------------------------------------------------------------------

def screen(kind: str, provider: str = DEFAULT_PROVIDER) -> list[str]:
    """kind: 'gainers' | 'losers' | 'active'

    OpenBB's equity.discovery.* endpoints go through several layers of
    provider routing and have been observed to silently return zero results
    even when the underlying data is fine — this was traced to exactly that
    (scanner.py's morning scan coming back with 0 tickers even on a normal
    trading day with a working connection). So this always tries the direct
    yfinance screener first (verified working, same real Yahoo data, just
    fewer layers to fail through) and only falls back to OpenBB's wrapper if
    that's unavailable for some reason."""
    direct = _screen_yfinance_direct(kind)
    if direct:
        return direct

    obb = _get_obb()
    if obb is None:
        return []
    fn_map = {
        "gainers": "gainers",
        "losers": "losers",
        "active": "active",
    }
    fn_name = fn_map.get(kind)
    if not fn_name:
        return []
    try:
        fn = getattr(obb.equity.discovery, fn_name)
        result = fn(provider=provider)
        rows = result.to_dict().get("results") if hasattr(result, "to_dict") else []
        return [r.get("symbol", "").upper() for r in rows if r.get("symbol")]
    except Exception:
        return []


_SCREEN_QUERY_MAP = {
    "gainers": "day_gainers",
    "losers": "day_losers",
    "active": "most_actives",
}


def _screen_yfinance_direct(kind: str, count: int = 30) -> list[str]:
    """Direct yfinance screener call, bypassing OpenBB's provider layer
    entirely — same pattern as atlas_bridge's yfinance-direct fallback."""
    query = _SCREEN_QUERY_MAP.get(kind)
    if not query:
        return []
    try:
        import yfinance as yf
        result = yf.screen(query, count=count)
        quotes = (result or {}).get("quotes", [])
        return [q["symbol"].upper() for q in quotes if q.get("symbol")]
    except Exception:
        return []


_name_cache: dict[str, str] = {}


def company_name(ticker: str) -> str:
    """Full company name for a ticker, e.g. 'W' -> 'Wayfair Inc.'. Cached in
    memory for the life of the process since this gets called once per card
    per scan and names don't change intraday. Falls back to yfinance
    directly (bypassing OpenBB) if OpenBB's profile call comes back empty,
    and finally just returns the ticker itself so callers never have to
    special-case a missing name."""
    ticker = ticker.upper()
    if ticker in _name_cache:
        return _name_cache[ticker]

    name = None
    fund = get_fundamentals(ticker)
    if fund and fund.get("name"):
        name = fund["name"]

    if not name:
        try:
            import yfinance as yf
            info = yf.Ticker(ticker).info or {}
            name = info.get("longName") or info.get("shortName")
        except Exception:
            name = None

    name = name or ticker
    _name_cache[ticker] = name
    return name


# ---------------------------------------------------------------------------
# Analyst consensus, 13F "super investor" holdings, congressional trades,
# earnings transcripts — added 2026-09-24 per direct request to match/exceed
# Barebone AI's feature set. Same rule as everywhere else in this project:
# real data or a clearly-labeled "not available" — never a fabricated number.
# Two of these (analyst consensus, 13F holdings) work today on OpenBB's free
# yfinance/sec providers, no paid key needed. The other two (congressional
# trades, earnings transcripts) genuinely require a paid FMP API key on
# OpenBB's current provider roster — confirmed by live-testing both against
# this project's actual installed OpenBB package, not assumed. They're wired
# up and will start returning real data the moment FMP_API_KEY is added to
# .env; until then they return an honest "not available" dict rather than
# silently omitting the feature or faking a plausible-looking number.
# ---------------------------------------------------------------------------

def analyst_consensus(ticker: str) -> dict | None:
    """Wall Street analyst price-target consensus — high/low/mean target,
    number of analysts, vs current price. Free on OpenBB's default provider
    roster (confirmed live), no paid key needed."""
    obb = _get_obb()
    if obb is None:
        return None
    try:
        result = obb.equity.estimates.consensus(symbol=ticker)
        rows = result.to_dict().get("results") if hasattr(result, "to_dict") else None
        if not rows:
            return None
        row = rows[0] if isinstance(rows, list) else rows
        target_mean = row.get("target_consensus") or row.get("target_mean")
        current = row.get("current_price")
        upside_pct = None
        if target_mean and current:
            try:
                upside_pct = round((float(target_mean) - float(current)) / float(current) * 100, 1)
            except Exception:
                upside_pct = None
        return {
            "ticker": ticker.upper(),
            "target_high": row.get("target_high"),
            "target_low": row.get("target_low"),
            "target_mean": target_mean,
            "current_price": current,
            "upside_pct": upside_pct,
            "number_of_analysts": row.get("number_of_analysts") or row.get("recommendations"),
        }
    except Exception as e:
        print(f"[openbb_bridge] analyst_consensus({ticker}) failed: {e!r}")
        return None


# A small, curated list of well-known institutional investors people actually
# ask about by name — CIK numbers are public SEC identifiers, not something
# that changes. Add more here as wanted; this is deliberately a short,
# maintained list rather than a full fund directory, so every name on it is
# one XANTHUM can actually label correctly on a card.
SUPER_INVESTORS: dict[str, str] = {
    "warren buffett": "0001067983",       # Berkshire Hathaway
    "berkshire hathaway": "0001067983",
    "michael burry": "0001649339",        # Scion Asset Management
    "scion asset management": "0001649339",
    "bill ackman": "0001336528",          # Pershing Square Capital Mgmt
    "pershing square": "0001336528",
    "ray dalio": "0001350694",            # Bridgewater Associates
    "bridgewater": "0001350694",
}


def super_investor_holdings(name_or_cik: str, limit: int = 15) -> dict | None:
    """Latest public 13F filing for a named 'super investor' fund — their
    quarterly-disclosed equity holdings, ranked by portfolio weight. Free on
    OpenBB's SEC provider (confirmed live), no paid key needed.

    Real, hard constraint worth keeping visible in the UI, not hidden: 13F
    filings are legally due up to 45 days after quarter-end, so this is
    always a snapshot of what a fund held weeks ago, never their current
    position — never label this as 'live' or 'today's holdings'."""
    obb = _get_obb()
    if obb is None:
        return None
    key = name_or_cik.strip().lower()
    cik = SUPER_INVESTORS.get(key, name_or_cik if name_or_cik.strip().isdigit() else None)
    if not cik:
        return {"error": f"Unknown investor '{name_or_cik}' — add their CIK to "
                          "openbb_bridge.SUPER_INVESTORS first."}
    try:
        result = obb.equity.ownership.form_13f(symbol=cik)
        df = result.to_df() if hasattr(result, "to_df") else None
        if df is None or df.empty:
            return None
        df = df.sort_values("weight", ascending=False).head(limit)
        holdings = [
            {
                "issuer": row.get("issuer"),
                "value": row.get("value"),
                "weight_pct": round(float(row.get("weight", 0)) * 100, 2),
                "period_ending": str(row.get("period_ending", "")),
            }
            for _, row in df.iterrows()
        ]
        return {
            "name": name_or_cik,
            "cik": cik,
            "as_of": holdings[0]["period_ending"] if holdings else None,
            "note": "13F filings are disclosed up to 45 days after quarter-end by law — "
                    "this is a snapshot of past holdings, not a live position.",
            "holdings": holdings,
        }
    except Exception as e:
        print(f"[openbb_bridge] super_investor_holdings({name_or_cik}) failed: {e!r}")
        return None


def congressional_trades(ticker: str) -> dict:
    """Member-of-Congress stock trades for a ticker. REWRITTEN 2026-09-24:
    the original OpenBB path needed a paid FMP key. Switched to
    CongressInvests (congressinvests.com) instead — a free, no-key REST API
    (100 req/day) that scrapes the same two official primary sources
    (Senate eFD + House Clerk PTR filings) FMP itself would have used, live-
    verified before writing this parser. Real field names from the live
    response: member, chamber, trade_type, amount, tx_date, disclosed,
    asset, link. Normalized below to the representative/transaction_type/
    transaction_date keys format_intel_block() in intel.py already reads,
    so no display-code changes were needed.

    Same hard legal-timing caveat as everything else congress-related in
    this project: STOCK Act filings are due up to 45 days after the trade —
    this is never same-day, no matter which provider it comes from."""
    try:
        resp = requests.get(
            f"{CONGRESSINVESTS_BASE}/trades/{ticker.upper()}",
            timeout=8.0,
        )
        if resp.status_code != 200:
            return {"available": False, "reason": f"CongressInvests HTTP {resp.status_code}"}
        data = resp.json() or {}
        raw_trades = data.get("trades") or []
        trades = [
            {
                "representative": t.get("member"),
                "chamber": t.get("chamber"),
                "transaction_type": t.get("trade_type"),
                "amount": t.get("amount"),
                "transaction_date": t.get("tx_date"),
                "disclosed_date": t.get("disclosed"),
                "asset": t.get("asset"),
                "link": t.get("link"),
            }
            for t in raw_trades
        ]
        return {
            "available": True,
            "ticker": ticker.upper(),
            "trades": trades[:20],
            "source": "CongressInvests (Senate eFD + House Clerk, free tier)",
            "note": "STOCK Act filings are legally due up to 45 days after the trade — "
                    "this is recent, never same-day.",
        }
    except Exception as e:
        print(f"[openbb_bridge] congressional_trades({ticker}) failed: {e!r}")
        return {"available": False, "reason": str(e)}


def earnings_transcript(ticker: str, year: int | None = None, quarter: int | None = None) -> dict:
    """Earnings call transcript for a ticker. REWRITTEN 2026-09-24: switched
    off the paid-FMP OpenBB path onto Alpha Vantage's EARNINGS_CALL_TRANSCRIPT
    endpoint instead — free tier, and this project already has
    ALPHA_VANTAGE_API_KEY set in .env for other features, so no new signup
    was needed. Live-verified against the real endpoint before writing this
    (real AAPL 2025Q1 transcript came back with speaker/title/content/
    sentiment fields per turn) before wiring it in.

    Alpha Vantage takes a specific quarter (e.g. "2025Q1"), not just a year,
    and not every quarter has a transcript on file yet. If `quarter` isn't
    given, walks backward from the most recently *completed* calendar
    quarter (today's date minus one quarter, to avoid asking for a quarter
    that hasn't reported yet) through up to 4 quarters looking for the first
    one with real data — capped at 4 to stay well inside Alpha Vantage's
    free-tier rate limit (25 requests/day)."""
    key = os.environ.get("ALPHA_VANTAGE_API_KEY", "").strip()
    if not key:
        return {"available": False, "reason": "Requires ALPHA_VANTAGE_API_KEY in .env."}
    try:
        if quarter:
            candidates = [f"{year}Q{quarter}"] if year else [quarter]
        else:
            today = date.today()
            # Most recently *completed* quarter: subtract one quarter from today's.
            q = (today.month - 1) // 3 + 1
            y = year or today.year
            q -= 1
            if q == 0:
                q, y = 4, y - 1
            candidates = []
            for _ in range(4):
                candidates.append(f"{y}Q{q}")
                q -= 1
                if q == 0:
                    q, y = 4, y - 1
        for q_str in candidates:
            resp = requests.get(
                "https://www.alphavantage.co/query",
                params={
                    "function": "EARNINGS_CALL_TRANSCRIPT",
                    "symbol": ticker.upper(),
                    "quarter": q_str,
                    "apikey": key,
                },
                timeout=10.0,
            )
            if resp.status_code != 200:
                continue
            payload = resp.json() or {}
            transcript = payload.get("transcript")
            if transcript:
                return {
                    "available": True,
                    "ticker": ticker.upper(),
                    "quarter": q_str,
                    "transcript": transcript,
                    "source": "Alpha Vantage (free tier)",
                }
        return {"available": True, "ticker": ticker.upper(), "transcript": None,
                "reason": f"No transcript on file for the last {len(candidates)} quarter(s) checked."}
    except Exception as e:
        print(f"[openbb_bridge] earnings_transcript({ticker}) failed: {e!r}")
        return {"available": False, "reason": str(e)}


def _print_status() -> None:
    print(f"OpenBB available: {openbb_available()}")
    if _obb_import_error:
        print(f"  import error: {_obb_import_error}")
        print("  install with: pip install openbb --pre")
        return
    print(f"  default provider: {DEFAULT_PROVIDER}")


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        _print_status()
        sys.exit(0)
    t = sys.argv[1].upper()
    print("Quote:", get_quote(t))
    print("Fundamentals:", get_fundamentals(t))
    print("News:", get_news(t, limit=3))
