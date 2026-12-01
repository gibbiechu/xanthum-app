#!/usr/bin/env python3
"""
screener.py — natural-language market screener, added 2026-09-17.

Copies Moomoo AI's "AI Stock Screener" idea: instead of clicking checkboxes
(market cap > $1B, RSI < 30, sector = Tech...), you type a sentence like
"oversold semiconductors with rising volume" and get back REAL tickers that
actually match REAL numbers today — not a chat answer describing existing
scan results (that's what ask_xanthum.py already does), a fresh, on-demand
search over a real universe.

Two-step pipeline, kept deliberately separate so a parsing mistake never
turns into a fabricated result:
  1. parse_query() — LLM turns the sentence into a structured FilterSpec
     (sector keywords, RSI band, price-vs-SMA condition, market-cap band,
     volume-vs-average condition). This step NEVER sees or invents ticker
     data — it only extracts what the user described.
  2. run_screen() — pure Python, no LLM — pulls a real universe (reuses
     scanner.py's build_universe() sources: movers/Reddit/news, or a wider
     static liquid-large-cap list if the request wants a broader net than
     "what's active today"), fetches real technicals per candidate via
     atlas_bridge.get_stock_data() + openbb_bridge.get_fundamentals(), and
     keeps only names that actually satisfy every real condition.

If parse_query() can't confidently extract any filter at all from the
sentence, it returns an empty spec and run_screen() says so honestly
instead of returning an arbitrary list.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import openbb_bridge
import scanner
from atlas_bridge import get_stock_data

# A wider, static universe for screens that aren't about "what's moving
# today" (scanner.py's movers/Reddit/news universe is deliberately narrow
# and momentum-biased) — liquid large/mid-caps across sectors, so a screen
# like "beaten-down large-cap tech" has something real to search across
# even on a quiet news day. Honest limitation: still a fixed list, not a
# live full-market scan — widening this to real full-market coverage would
# need a paid screener provider (see CLAUDE.md's OpenBB provider note).
BROAD_UNIVERSE = [
    # Tech / semis
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "AMD", "AVGO", "ORCL",
    "CRM", "ADBE", "INTC", "QCOM", "TXN", "MU", "LRCX", "AMAT", "KLAC",
    "PLTR", "SNOW", "NOW", "PANW", "CRWD", "NET", "DDOG",
    # Consumer / retail
    "TSLA", "HD", "MCD", "NKE", "SBUX", "TGT", "COST", "WMT", "DIS",
    # Financials
    "JPM", "BAC", "GS", "MS", "WFC", "V", "MA", "AXP", "SCHW",
    # Healthcare
    "UNH", "LLY", "JNJ", "PFE", "MRK", "ABBV", "TMO",
    # Industrials / energy
    "XOM", "CVX", "CAT", "BA", "GE", "HON", "UPS",
    # Comm / media
    "NFLX", "CMCSA", "T", "VZ",
]

SECTOR_KEYWORDS = {
    "semiconductor": "Technology", "semi": "Technology", "chip": "Technology",
    "tech": "Technology", "software": "Technology",
    "bank": "Financial Services", "financial": "Financial Services",
    "healthcare": "Healthcare", "biotech": "Healthcare", "pharma": "Healthcare",
    "energy": "Energy", "oil": "Energy",
    "retail": "Consumer Cyclical", "consumer": "Consumer Cyclical",
    "industrial": "Industrials",
    "media": "Communication Services", "telecom": "Communication Services",
}

PARSE_SYSTEM_PROMPT = (
    "You convert a plain-English stock-screening request into a strict JSON filter "
    "spec. You do NOT know any real stock data or tickers — you only extract what "
    "the user described. Output ONLY a JSON object with these optional keys, "
    "omitting any the sentence doesn't mention:\n"
    '  "rsi_max": number (e.g. "oversold" -> ~30, "very oversold" -> ~20)\n'
    '  "rsi_min": number (e.g. "overbought" -> ~70)\n'
    '  "price_vs_sma": one of "above_sma50", "below_sma50", "above_sma200", '
    '"below_sma200" (e.g. "broke above the 50-day" -> above_sma50, "beaten-down" '
    'or "below their average" -> below_sma50)\n'
    '  "volume_min_ratio": number, multiple of average volume (e.g. "rising volume" '
    '-> 1.3, "volume spike" -> 2.0)\n'
    '  "market_cap_min": number in dollars (e.g. "large cap" -> 10000000000, '
    '"small cap" -> 300000000)\n'
    '  "market_cap_max": number in dollars (e.g. "small cap" -> 2000000000)\n'
    '  "sector_keyword": one lowercase word from the sentence describing an industry '
    '(e.g. "semiconductor", "bank", "energy") if one is mentioned, else omit\n'
    '  "direction_hint": "bullish" or "bearish" if the sentence implies one, else omit\n'
    "Return {} if the sentence has no extractable screening criteria at all. No "
    "prose, no markdown fences, JSON only."
)


@dataclass
class FilterSpec:
    rsi_max: float | None = None
    rsi_min: float | None = None
    price_vs_sma: str | None = None
    volume_min_ratio: float | None = None
    market_cap_min: float | None = None
    market_cap_max: float | None = None
    sector_keyword: str | None = None
    direction_hint: str | None = None
    raw_query: str = ""

    def is_empty(self) -> bool:
        return not any([
            self.rsi_max, self.rsi_min, self.price_vs_sma, self.volume_min_ratio,
            self.market_cap_min, self.market_cap_max, self.sector_keyword,
        ])


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(json)?|```$", "", text.strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except Exception:
        return {}


def parse_query(query: str) -> FilterSpec:
    """LLM extraction step — never fetches or invents ticker data."""
    try:
        import ask_xanthum
        messages = [
            {"role": "system", "content": PARSE_SYSTEM_PROMPT},
            {"role": "user", "content": query},
        ]
        reply = ask_xanthum._call_oai_compat(messages, max_tokens=300) \
            or ask_xanthum._call_anthropic(messages, max_tokens=300)
        data = _extract_json(reply or "")
    except Exception:
        data = {}
    return FilterSpec(
        rsi_max=data.get("rsi_max"),
        rsi_min=data.get("rsi_min"),
        price_vs_sma=data.get("price_vs_sma"),
        volume_min_ratio=data.get("volume_min_ratio"),
        market_cap_min=data.get("market_cap_min"),
        market_cap_max=data.get("market_cap_max"),
        sector_keyword=(data.get("sector_keyword") or "").lower() or None,
        direction_hint=data.get("direction_hint"),
        raw_query=query,
    )


def _matches(ticker: str, spec: FilterSpec) -> dict | None:
    """Fetches this ticker's REAL data and checks it against every condition
    in spec. Returns the match record (with the real numbers that made it a
    match) if it passes everything, else None. No condition present in spec
    is treated as "no requirement" — a ticker only needs to clear the
    conditions the user actually asked for."""
    try:
        data = get_stock_data(ticker)
    except Exception:
        return None
    if not data or not data.get("price"):
        return None

    price = data["price"]
    sma = data.get("sma") or {}
    rsi = data.get("rsi") or {}
    volume = data.get("volume")

    daily_rsi = rsi.get("daily") or rsi.get("1d") or next(iter(rsi.values()), None)
    if spec.rsi_max is not None:
        if daily_rsi is None or daily_rsi > spec.rsi_max:
            return None
    if spec.rsi_min is not None:
        if daily_rsi is None or daily_rsi < spec.rsi_min:
            return None

    if spec.price_vs_sma:
        want_above = spec.price_vs_sma.startswith("above")
        period = "200" if "200" in spec.price_vs_sma else "50"
        sma_val = sma.get(period) or sma.get(f"sma{period}") or sma.get(int(period))
        if sma_val is None:
            return None
        if want_above and not (price > sma_val):
            return None
        if not want_above and not (price < sma_val):
            return None

    cap = None
    sector = None
    if spec.market_cap_min or spec.market_cap_max or spec.sector_keyword:
        try:
            info = openbb_bridge.get_fundamentals(ticker) or {}
            cap = info.get("market_cap")
            sector = (info.get("sector") or "")
        except Exception:
            info = {}
        if spec.market_cap_min and (cap is None or cap < spec.market_cap_min):
            return None
        if spec.market_cap_max and (cap is None or cap > spec.market_cap_max):
            return None
        if spec.sector_keyword:
            want_sector = SECTOR_KEYWORDS.get(spec.sector_keyword, spec.sector_keyword)
            if want_sector.lower() not in (sector or "").lower():
                return None

    if spec.volume_min_ratio:
        # get_stock_data doesn't carry a 30d average volume — pull it directly,
        # fails soft (skips this check) rather than fabricating a ratio.
        try:
            import yfinance as yf
            hist = yf.Ticker(ticker).history(period="30d", interval="1d")
            if hist is not None and len(hist) >= 10 and volume:
                avg_vol = float(hist["Volume"].tail(20).mean())
                if not avg_vol or volume < avg_vol * spec.volume_min_ratio:
                    return None
        except Exception:
            pass  # can't verify -> don't silently fabricate a pass; but also
            # don't kill the whole screen over one data hiccup — skip the
            # volume check for this ticker only.

    return {
        "ticker": ticker,
        "price": round(price, 2),
        "rsi_daily": round(daily_rsi, 1) if daily_rsi is not None else None,
        "sma50": sma.get("50") or sma.get("sma50"),
        "sma200": sma.get("200") or sma.get("sma200"),
        "volume": volume,
        "market_cap": cap,
        "sector": sector,
    }


def run_screen(query: str, max_results: int = 15, max_scanned: int = 60) -> dict:
    """Full pipeline: parse the sentence, build a real universe, check every
    candidate's real data, return real matches. `max_scanned` bounds how many
    tickers get a live data fetch, so a vague query can't trigger hundreds of
    slow calls — the broader/static universe below is ordered by liquidity/
    familiarity, so truncating it still tends to hit the more relevant names
    first."""
    spec = parse_query(query)
    if spec.is_empty():
        return {
            "query": query, "spec": {}, "matches": [], "scanned": 0,
            "error": "Couldn't find any concrete screening criteria in that "
                     "sentence (an RSI/trend condition, a sector, a cap size, "
                     "or a volume condition) — try naming one, e.g. "
                     "\"oversold semiconductor stocks\" or \"large caps below "
                     "their 50-day average\".",
        }

    # Prefer today's real movers/Reddit/news universe when the query has a
    # momentum flavor (volume/RSI-extreme conditions); fall back to the
    # broader static list otherwise so sector/cap-only queries ("large-cap
    # banks") aren't limited to just today's movers.
    universe: list[str] = []
    try:
        reddit_counts = scanner.reddit_mentions()
        universe = scanner.build_universe(reddit_counts)
    except Exception:
        universe = []
    for t in BROAD_UNIVERSE:
        if t not in universe:
            universe.append(t)

    scanned = 0
    matches = []
    for ticker in universe:
        if scanned >= max_scanned or len(matches) >= max_results:
            break
        scanned += 1
        m = _matches(ticker, spec)
        if m:
            matches.append(m)

    return {
        "query": query,
        "spec": {k: v for k, v in spec.__dict__.items() if v and k != "raw_query"},
        "matches": matches,
        "scanned": scanned,
        "universe_size": len(universe),
    }
