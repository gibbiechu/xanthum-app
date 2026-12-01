#!/usr/bin/env python3
"""
Daily stock scanner — no fixed watchlist. Builds today's scan universe fresh
every morning from movers, Reddit chatter, and news, then scores + ranks
candidates using ATLAS/yfinance data.

Sources pulled every run:
  - Yahoo Finance: top gainers, top losers, most active, pre-market movers
  - Reddit: r/wallstreetbets, r/stocks, r/investing "hot" — ticker mention counts
  - Bloomberg markets headlines — tickers mentioned
  - Any open positions in trades.json (always re-checked)

Filters out: market cap < min_market_cap, ETFs/indices, tickers that error on
data fetch.

score = (conviction × 2) + RR_of_T1 + (reddit_mentions / 10) + news_sentiment
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import requests

from atlas_bridge import get_stock_data, CONFIG
import openbb_bridge

ROOT = Path(__file__).parent
TRADES_FILE = ROOT / "trades.json"

HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

TICKER_RE = re.compile(r"\b[A-Z]{2,5}\b")

# Common English words / page-scaffolding tokens that look like tickers and
# should never be treated as one. Grew this list after a real scan pulled
# "RATES", "JSON", "FAFSA", "CLOSE" out of scraped Bloomberg/Yahoo HTML and
# wasted API calls trying to look up market cap for four words that were
# never stock symbols in the first place.
TICKER_STOPWORDS = {
    "THE", "FOR", "AND", "ARE", "YOU", "ALL", "NOT", "BUT", "CAN", "WHY",
    "WHAT", "THIS", "THAT", "WITH", "FROM", "HAVE", "JUST", "LIKE", "WILL",
    "YOUR", "ABOUT", "DD", "IMO", "IPO", "CEO", "CFO", "USD", "EPS", "ATH",
    "YOLO", "HOLD", "BUY", "SELL", "NOW", "NEW", "GET", "OUT", "ITS", "WAS",
    "WSB", "USA", "SEC", "FED", "GDP", "CPI", "NFP",
    # page-scaffolding / generic-finance-word junk pulled from scraped HTML
    "RATES", "RATE", "JSON", "HTML", "HTTP", "HTTPS", "DATA", "TEXT",
    "TRUE", "FALSE", "NULL", "TYPE", "NAME", "DATE", "TIME", "HIGH", "LOW",
    "OPEN", "CLOSE", "VOL", "API", "URL", "IMG", "SRC", "DIV", "SPAN",
    "CLASS", "STYLE", "LINK", "META", "HEAD", "BODY", "HTML5", "CSS",
    "FAFSA", "LOGIN", "SIGNUP", "MENU", "SEARCH", "HOME", "MORE", "LESS",
    "NEXT", "PREV", "PAGE", "SITE", "MARKET", "MARKETS", "STOCK", "STOCKS",
    "NEWS", "TODAY", "WEEK", "MONTH", "YEAR", "TOP", "BEST", "WORST",
    # 2026-10-12: index codes / words seen 404-ing every scan
    "VIX", "SPX", "NDX", "RUT", "TNX", "DJI", "DJIA", "CMX", "ETF", "ETFS", "PRICE", "DONE", "VPN",
    "NHL", "NFL", "NBA", "MLB", "WNBA", "UTC", "GMT", "EST", "MY", "CGI", "BTM", "NYSE", "NONE",
}


def _get(url: str, timeout: float = 8.0):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        if resp.status_code == 200:
            return resp.text
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Universe sources
# ---------------------------------------------------------------------------

_SCREEN_KIND_MAP = {
    "day_gainers": "gainers",
    "day_losers": "losers",
    "most_actives": "active",
}


def yahoo_screen(kind: str) -> list[str]:
    """kind: 'day_gainers' | 'day_losers' | 'most_actives'

    Routed through OpenBB's discovery endpoints (openbb_bridge.screen),
    which use the free yfinance-backed provider by default — same
    underlying screener data, standardized interface."""
    return openbb_bridge.screen(_SCREEN_KIND_MAP.get(kind, kind))


def yahoo_premarket_movers() -> list[str]:
    html = _get("https://finance.yahoo.com/markets/stocks/premarket-movers/")
    if not html:
        return []
    return list(set(TICKER_RE.findall(html)) - TICKER_STOPWORDS)


def reddit_mentions() -> dict[str, int]:
    """Ticker -> mention count across wallstreetbets/stocks/investing 'hot'."""
    counts: dict[str, int] = {}
    for sub in ("wallstreetbets", "stocks", "investing"):
        html = _get(f"https://www.reddit.com/r/{sub}/hot.json?limit=50") or _get(
            f"https://old.reddit.com/r/{sub}/hot/.json?limit=50"
        )
        text = html
        if not text:
            continue
        try:
            data = json.loads(text)
            titles = [
                c.get("data", {}).get("title", "")
                for c in data.get("data", {}).get("children", [])
            ]
        except Exception:
            titles = re.findall(r'"title":\s*"([^"]+)"', text)
        blob = " ".join(titles)
        for match in TICKER_RE.findall(blob):
            if match in TICKER_STOPWORDS:
                continue
            counts[match] = counts.get(match, 0) + 1
    return counts


def bloomberg_headline_tickers() -> list[str]:
    html = _get("https://www.bloomberg.com/markets")
    if not html:
        return []
    return list(set(TICKER_RE.findall(html)) - TICKER_STOPWORDS)


def open_trade_tickers() -> list[str]:
    if not TRADES_FILE.exists():
        return []
    try:
        data = json.loads(TRADES_FILE.read_text())
        return [t["ticker"] for t in data.get("open_trades", [])]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------------

def looks_like_etf_or_index(ticker: str, info: dict | None) -> bool:
    # BUG FIXED 2026-09-27: this used to drop EVERY ticker ending in "X" —
    # meant for 5-letter mutual funds (VFIAX), it silently excluded real
    # stocks like NFLX and FDX from every scan. Now only 5-letter "…X".
    if "-" in ticker or (len(ticker) == 5 and ticker.isalpha() and ticker.endswith("X")):
        return True
    name = (info or {}).get("longName", "") or (info or {}).get("shortName", "")
    if any(w in name for w in ("ETF", "Fund", "Index", "Trust")):
        return True
    return False


_KNOWN: dict[str, dict] = {}   # cap/name already known from the screener — no extra lookup


def trend_leaders(region: str = "us", pages: int = 2) -> list[str]:
    """Stocks ALREADY in an uptrend, exchange-wide — added 2026-09-27.

    The old universe came only from day gainers / losers / most-active
    lists: extreme movers that are usually overbought (gainers) or in a
    downtrend (losers) — exactly what the LONG rule (uptrend + RSI 45–70)
    rejects, which is a big reason most mornings produced zero buys. This
    pulls liquid stocks from Yahoo's own screener whose price is above the
    50-day average and the 50-day is above the 200-day (a real trend
    structure), up ≥15% over 52 weeks, sorted by today's volume."""
    try:
        import yfinance as yf
        from yfinance import EquityQuery as Q
    except Exception:
        return []
    if region == "my":
        q = Q("and", [Q("eq", ["region", "my"]), Q("gt", ["intradaymarketcap", 300_000_000]),
                      Q("gt", ["dayvolume", 100_000])])
    else:
        q = Q("and", [Q("eq", ["region", "us"]), Q("gt", ["intradaymarketcap", 2e9]),
                      Q("gt", ["avgdailyvol3m", 500_000]), Q("gt", ["fiftytwowkpercentchange", 15]),
                      Q("gt", ["intradayprice", 5])])
    out = []
    for page in range(pages):
        try:
            r = yf.screen(q, sortField="dayvolume", sortAsc=False, size=100, offset=page * 100)
        except Exception as e:
            print(f"[scanner] trend screen failed: {e}")
            break
        for x in r.get("quotes", []) or []:
            p, f50, f200 = x.get("regularMarketPrice"), x.get("fiftyDayAverage"), x.get("twoHundredDayAverage")
            if x.get("quoteType") not in (None, "EQUITY") or not (p and f50 and f200):
                continue
            if p > f50 > f200:
                sym = x["symbol"].upper()
                _KNOWN[sym] = {"cap": x.get("marketCap"), "name": x.get("longName") or x.get("shortName") or ""}
                out.append(sym)
        if not r.get("quotes"):
            break
    return out


_ETF_SEEN: set[str] = set()   # tickers Yahoo's own screens tagged as ETFs (allowed through, see ALLOW_ETFS)


def momentum_leaders(pages: int = 2) -> list[str]:
    """2026-10-03: strongest stocks by 52-week performance, still in a real uptrend (price > 50d > 200d).
    Data-driven replacement for a fixed 'core list' — a stock appears only if the numbers say it is strong."""
    try:
        import yfinance as yf
        from yfinance import EquityQuery as Q
    except Exception:
        return []
    q = Q("and", [Q("eq", ["region", "us"]), Q("gt", ["intradaymarketcap", 2e9]), Q("gt", ["avgdailyvol3m", 500_000]),
                  Q("gt", ["fiftytwowkpercentchange", 25]), Q("gt", ["intradayprice", 5])])
    out = []
    for page in range(pages):
        try:
            r = yf.screen(q, sortField="fiftytwowkpercentchange", sortAsc=False, size=100, offset=page * 100)
        except Exception as e:
            print(f"[scanner] momentum screen failed: {e}")
            break
        for x in r.get("quotes", []) or []:
            p_, f50, f200 = x.get("regularMarketPrice"), x.get("fiftyDayAverage"), x.get("twoHundredDayAverage")
            if x.get("quoteType") not in (None, "EQUITY") or not (p_ and f50 and f200):
                continue
            if p_ > f50 > f200:
                sym = x["symbol"].upper()
                _KNOWN[sym] = {"cap": x.get("marketCap"), "name": x.get("longName") or x.get("shortName") or ""}
                out.append(sym)
        if not r.get("quotes"):
            break
    return out


def etf_leaders() -> list[str]:
    """ETFs from Yahoo's own ETF screens (ALLOW_ETFS=1, default). They are then judged by the same chart rules as stocks."""
    if os.environ.get("ALLOW_ETFS", "1") == "0":
        return []
    out = []
    try:
        import yfinance as yf
        for kind in ("top_etfs_us", "technology_etfs"):
            r = yf.screen(kind, count=25)
            for x in r.get("quotes", []) or []:
                if x.get("quoteType") == "ETF":
                    sym = x["symbol"].upper()
                    _ETF_SEEN.add(sym)
                    out.append(sym)
    except Exception as e:
        print(f"[scanner] etf screen failed: {e}")
    return out


def market_cap(ticker: str) -> tuple[float | None, dict]:
    k = _KNOWN.get(ticker.upper())
    if k and k.get("cap"):
        return k["cap"], {"longName": k["name"], "shortName": k["name"]}
    info = openbb_bridge.get_fundamentals(ticker)
    if not info:
        return None, {}
    # keep the dict shape looks_like_etf_or_index() already expects
    return info.get("market_cap"), {
        "longName": info.get("name") or "",
        "shortName": info.get("name") or "",
    }


# 2026-10-11 owner: "insider + catalyst names must NOT enter the Morning Scan unless they are already in the normal 300
# (they usually come in very low)". They are still alerted on the insider bot. CATALYST_IN_SCAN=1 restores the old behaviour.
import os as _os_sc
# 2026-10-18 owner: insider/catalyst lanes are no longer paper-traded; they go INTO the Morning Scan instead (default on).
CATALYST_IN_SCAN = _os_sc.environ.get("CATALYST_IN_SCAN", "1") == "1"
PRIORITY: set[str] = set()     # catalyst / insider / Voices / Congress names — never cut by the ticker cap


def build_universe(reddit_counts: dict[str, int]) -> list[str]:
    seen: dict[str, None] = {}
    # Open positions first (always re-checked), then trend leaders (the
    # stocks most likely to be real LONG setups), then the movers/chatter.
    for t in open_trade_tickers():
        seen.setdefault(t.upper(), None)
    # Special setups (insider cluster buys / post-earnings drift) from the
    # last click — always get a real chart read + debate chance.
    try:
        if not CATALYST_IN_SCAN:
            raise RuntimeError("insider/catalyst names stay out of the Morning Scan (owner 2026-10-11)")
        import json as _j, time as _t
        from pathlib import Path as _P
        c = _j.loads((_P(__file__).parent / "special_setups_cache.json").read_text())
        if _t.time() - c.get("ts", 0) < 24 * 3600:
            for x in c["result"].get("insider_clusters", []) + c["result"].get("earnings_drift", []):
                seen.setdefault(x["ticker"].upper(), None)
    except Exception:
        pass
    # Stocks Serenity is bullish on — always get a real look.
    try:
        import serenity_desk
        for t in serenity_desk.positive_tickers():
            seen.setdefault(t.upper(), None)
    except Exception:
        pass
    # Government deals / big catalysts caught by the news desk (2026-10-03, VST $4B DOE loan miss).
    try:
        if not CATALYST_IN_SCAN:
            raise RuntimeError("catalyst names stay out of the Morning Scan")
        import news_desk
        for t in news_desk.catalyst_tickers():
            seen.setdefault(t.upper(), None)
    except Exception:
        pass
    # Stocks Congress members are buying (market-wide sweep) — always get a real look.
    try:
        if not CATALYST_IN_SCAN:
            raise RuntimeError("congress names stay out of the Morning Scan")
        import congress_sweep
        for t in congress_sweep.tickers():
            seen.setdefault(t.upper(), None)
    except Exception:
        pass
    # 2026-10-07 Moomoo US pre-market leaders (real size only: ≥$3 and ≥$3M traded pre-market, ≥+4%) — OpenD LV3.
    try:
        import moomoo_feed
        for x in moomoo_feed.premarket()[:25]:
            seen.setdefault(x["ticker"].upper(), None)
    except Exception:
        pass
    # 2026-10-05 (VST missed again): everything added above is a PRIORITY name — it must reach the chart read
    # even when the 300-ticker cap is full (VST was cut from the Oct 5 universe).
    PRIORITY.clear()
    PRIORITY.update(seen.keys())
    lists = []
    for source_fn in (
        trend_leaders,
        momentum_leaders,
        lambda: yahoo_screen("most_actives"),
        lambda: yahoo_screen("day_gainers"),
        yahoo_premarket_movers,
        bloomberg_headline_tickers,
        lambda: yahoo_screen("day_losers"),
        etf_leaders,
        open_trade_tickers,
    ):
        try:
            lists.append([t.upper() for t in source_fn()])
        except Exception:
            continue
    # 2026-10-03: ROUND-ROBIN, not one source after another. Before, trend_leaders (200 names) filled the
    # list and the 120-ticker cap cut off most_actives — TSLA, SPCX, NVDA were on today's most-active
    # list and never got scanned. Now every source contributes its best names first.
    for i in range(max((len(l) for l in lists), default=0)):
        for l in lists:
            if i < len(l):
                seen.setdefault(l[i], None)
    for t in reddit_counts:
        seen.setdefault(t, None)
    return list(seen.keys())


# ---------------------------------------------------------------------------
# Non-US markets, added 2026-09-10 — confirmed OpenBB's free yfinance
# provider genuinely reaches these (real live bars pulled for 0700.HK during
# this same conversation, no paid subscription). What's NOT available for
# free, and honestly can't be faked: Yahoo's US-specific movers/gainers
# screeners and Reddit ticker chatter don't have an HK/MY equivalent that's
# free and reliable, so instead of building nothing, these are small,
# curated lists of liquid large-caps per market — real tickers, real data,
# just not a live "what's moving today" feed the way the US universe is.
# Honest limitation, not hidden: these lists are static starting points,
# worth widening later with a real HK/MY movers source if one turns up.
HK_UNIVERSE = [
    "0700.HK", "9988.HK", "1299.HK", "0941.HK", "3690.HK",
    "9618.HK", "0005.HK", "2318.HK", "1810.HK", "0388.HK",
    # 2026-10-11: widened to the liquid Hang Seng names (used when OpenD movers are unavailable)
    "1211.HK", "9999.HK", "1024.HK", "9888.HK", "2015.HK", "9868.HK", "0883.HK", "0857.HK", "0386.HK",
    "0939.HK", "1398.HK", "3988.HK", "2388.HK", "0011.HK", "1928.HK", "0027.HK", "0016.HK", "1109.HK",
    "0001.HK", "0002.HK", "0003.HK", "0006.HK", "0066.HK", "0175.HK", "2020.HK", "2331.HK", "6690.HK",
    "0981.HK", "2382.HK", "0268.HK", "6618.HK", "1093.HK", "2269.HK", "1177.HK", "0992.HK", "0960.HK",
]
MY_UNIVERSE = [
    "1155.KL", "1023.KL", "5225.KL", "6033.KL", "4715.KL",
    "5183.KL", "1066.KL", "6947.KL", "4863.KL", "7113.KL",
]
# Separate mid-cap Bursa universe for the pre-earnings volume-anomaly
# strategy (added 2026-09-18) — deliberately NOT the same list as
# MY_UNIVERSE above. That list is the KLCI blue chips (Maybank, CIMB, IHH,
# Petronas Gas/Chem, RHB, Celcomdigi, TM, Top Glove) — exactly the segment
# ruled out for this specific strategy ("don't do those very big companies,
# blue chips, because they're controlled by fund managers"). Verified real,
# live tickers via a yfinance region=MY market-cap screen (RM300M-3B band,
# 2026-09-18) — not guessed names. Most have thin or no earnings-date
# coverage in yfinance (see bursa_earnings.py's docstring); that's exactly
# why bursa_earnings.py's manual-entry fallback exists.
MY_MIDCAP_UNIVERSE = [
    "9822.KL", "9792.KL", "9687.KL", "9679.KL", "9571.KL",
    "9466.KL", "9296.KL", "9059.KL", "8907.KL", "8877.KL",
    "8583.KL", "8524.KL", "8419.KL", "8397.KL", "8311.KL",
    "8117.KL", "8052.KL", "7609.KL", "7252.KL", "7249.KL",
    "7246.KL", "7245.KL", "7243.KL", "7241.KL", "7237.KL",
]
MARKET_CURRENCY = {"US": "USD", "HK": "HKD", "MY": "MYR"}
MARKET_SYMBOL = {"US": "$", "HK": "HK$", "MY": "RM"}


def filter_universe(candidates: list[str], min_cap: float, max_tickers: int) -> list[str]:
    keep = []
    open_positions = set(open_trade_tickers()) | PRIORITY
    # 2026-10-09: Reddit/Bloomberg word-scraping feeds junk "tickers" (PRICE, NONE, NYSE, WNBA, DONE…) and each one
    # cost 2 Yahoo calls → Yahoo rate-limited the Morning Scan into a 15-hour crawl. One Moomoo batch snapshot
    # (US, real-time, no rate limit) now validates every candidate and fills market cap + name; unknown codes are
    # dropped before Yahoo is ever asked. If OpenD is down, nothing changes (old Yahoo path).
    us = [t for t in candidates if not t.upper().endswith((".KL", ".HK"))]
    if us:
        try:
            import moomoo_data
            rows = moomoo_data.snapshot_many(us) or []
            if len(rows) >= max(5, len(us) // 4):           # OpenD clearly up → trust it as the validator
                ok = set()
                for r in rows:
                    tk = str(r.get("code") or "").split(".", 1)[-1].upper()
                    cap = float(r.get("total_market_val") or 0)
                    ok.add(tk)
                    if cap and tk not in _KNOWN:
                        _KNOWN[tk] = {"cap": cap, "name": str(r.get("name") or tk)}
                dropped = [t for t in us if t.upper() not in ok and t not in open_positions]
                if dropped:
                    print(f"[scanner] dropped {len(dropped)} non-tickers via Moomoo: {dropped[:15]}")
                candidates = [t for t in candidates if t not in dropped]
        except Exception as e:
            print(f"[scanner] moomoo validation skipped: {e!r}")
    # 2026-10-12: codes Yahoo said "not found" are remembered for 7 days (bad_tickers.json) instead of costing
    # 2 Yahoo calls on every scan.
    import json as _json
    _badp = Path(__file__).parent / "bad_tickers.json"
    try:
        _bad = _json.loads(_badp.read_text())
    except Exception:
        _bad = {}
    _now = time.time()
    _today = time.strftime("%Y-%m-%d")
    # {ticker: [dates it failed]} — skipped only after failing on 2 different days (a one-off Yahoo rate limit
    # must not ban a real ticker); forgotten after 7 days.
    _cut = time.strftime("%Y-%m-%d", time.localtime(_now - 7 * 86400))
    _bad = {k: [d for d in v if d >= _cut] for k, v in _bad.items() if isinstance(v, list)}
    _bad = {k: v for k, v in _bad.items() if v}
    for ticker in candidates:
        if len(keep) >= max_tickers and ticker not in open_positions:
            continue
        if len(set(_bad.get(ticker, []))) >= 2 and ticker not in open_positions:
            continue
        if ticker in _ETF_SEEN and os.environ.get("ALLOW_ETFS", "1") != "0":
            keep.append(ticker)   # ETFs allowed (owner: "ETF also ok") — judged by the same chart rules
            continue
        if looks_like_etf_or_index(ticker, None):
            continue
        cap, info = market_cap(ticker)
        if ticker in open_positions:
            keep.append(ticker)  # always re-check open positions + priority catalyst names regardless of cap
            continue
        if cap is None:
            if not info and _today not in _bad.get(ticker, []):
                _bad.setdefault(ticker, []).append(_today)
            continue  # errors on fetch -> filtered out
        if cap < min_cap:
            continue
        if looks_like_etf_or_index(ticker, info):
            continue
        keep.append(ticker)
    try:
        _badp.write_text(_json.dumps(_bad))
    except Exception:
        pass
    if len(keep) > max_tickers:                       # trim ordinary names only, never priority/open ones
        pri = [t for t in keep if t in open_positions]
        rest = [t for t in keep if t not in open_positions]
        keep = pri + rest[:max(0, max_tickers - len(pri))]
    return keep


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def score_candidate(conviction: float, rr_t1: float, reddit_count: int, news_sentiment: float) -> float:
    return (conviction * 2) + rr_t1 + (reddit_count / 10) + news_sentiment


def run_scan(dry_run: bool = False, market: str = "US") -> dict:
    market = (market or "US").upper()
    currency = MARKET_CURRENCY.get(market, "USD")
    symbol = MARKET_SYMBOL.get(market, "$")

    if dry_run:
        universe = ["META", "NVDA", "TSLA", "AMD", "PLTR"] if market == "US" else \
                   (HK_UNIVERSE if market == "HK" else MY_UNIVERSE)[:5]
        reddit_counts = {"META": 12, "NVDA": 40, "TSLA": 55, "AMD": 8, "PLTR": 22} if market == "US" else {}
        print(f"[dry-run] Today's scan universe ({market}): {len(universe)} tickers — {universe}")
        return {"universe": universe, "reddit_counts": reddit_counts, "market": market,
                "currency": currency, "currency_symbol": symbol}

    if market == "US":
        reddit_counts = reddit_mentions()
        raw_universe = build_universe(reddit_counts)
        universe = filter_universe(
            raw_universe,
            min_cap=CONFIG.get("min_market_cap", 500_000_000),
            max_tickers=CONFIG.get("max_scan_tickers", 30),
        )
    else:
        # HK/MY: no free, reliable "today's movers"/sentiment source exists
        # (see HK_UNIVERSE/MY_UNIVERSE comment above) — scan the curated
        # liquid large-cap list directly, still through the same market-cap/
        # ETF filter as US for consistency, just skipping the reddit/movers
        # sourcing step that has nothing to plug in for these markets yet.
        reddit_counts = {}
        raw_universe = HK_UNIVERSE if market == "HK" else \
            list(dict.fromkeys(MY_UNIVERSE + trend_leaders("my", pages=1)))
        if market == "HK":
            # 2026-10-11: + today's HK movers / hot list from Moomoo OpenD (account has HK LV1 quotes). Fail-soft.
            try:
                import moomoo_data as _md
                extra = []
                for r in (_md.top_movers("HK", 40) or []) + (_md.hot_list("HK", 30) or []):
                    c = str(r.get("code") or r.get("security") or "")
                    if c.startswith("HK.") and c[3:].isdigit():
                        extra.append(f"{int(c[3:]):04d}.HK")
                raw_universe = list(dict.fromkeys(list(raw_universe) + extra))
            except Exception as _e:
                print(f"[scanner] HK movers unavailable: {_e!r}")
        universe = filter_universe(
            raw_universe,
            min_cap=CONFIG.get("min_market_cap", 500_000_000),
            max_tickers=CONFIG.get("max_scan_tickers", 30),
        )
    if market == "US":
        # 2026-10-03 (owner: "NVDA flew, TSLA and SOXL weren't in the scan"): the universe is built from
        # TODAY's movers/Reddit/news, so a big name that isn't on those lists that morning is simply never
        # looked at, and ETFs are dropped by the ETF filter. CORE names are ALWAYS scanned, bypassing the
        # mover/ETF filters. Edit via CORE_TICKERS / CORE_ETFS in .env (comma-separated); CORE_SCAN=0 turns off.
        if os.environ.get("CORE_SCAN", "0") == "1":
            core = os.environ.get("CORE_TICKERS",
                                  "NVDA,TSLA,AAPL,MSFT,GOOGL,AMZN,META,AVGO,AMD,MU,TSM,PLTR,NFLX,COIN,SMCI,ARM,RKLB,ASTS,IONQ,HOOD,SPCX").split(",")
            core_etf = os.environ.get("CORE_ETFS", "SOXL,TQQQ,SOXX,SMH,SPY,QQQ").split(",")
            extra = [t.strip().upper() for t in core + core_etf if t.strip()]
            universe = list(dict.fromkeys(list(universe) + extra))
    print(f"Today's scan universe ({market}): {len(universe)} tickers — {universe}")
    return {"universe": universe, "reddit_counts": reddit_counts, "market": market,
            "currency": currency, "currency_symbol": symbol}


if __name__ == "__main__":
    run_scan(dry_run="--dry-run" in sys.argv)
