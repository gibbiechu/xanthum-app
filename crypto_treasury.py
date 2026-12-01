"""
crypto_treasury.py — NAV premium/discount check for "crypto-treasury"
companies (MicroStrategy/Strategy being the flagship example), added
2026-09-22 per a direct, repeated user complaint across three separate card
reviews (MSTR, MRNA, DELL): the standard fundamentals analyst (financials &
valuation via OpenBB) has no concept of a stock whose actual driver is its
balance-sheet crypto holdings marked against a NAV premium/discount, funded
by convertible debt — for a name like MSTR/Strategy that IS the investment
case, and a generic P/E-style fundamentals read misses it entirely.

What this is NOT: a general crypto-holdings scraper or a live SEC-filing
monitor. Real-time, ticker-agnostic BTC-holdings discovery isn't something
any free data source exposes — building that honestly would mean parsing
8-K filings or a paid data feed, out of scope here. What this IS: a small,
explicit, manually-maintained registry (CRYPTO_TREASURY_HOLDINGS below) of
known crypto-treasury tickers and their last-disclosed holdings, each dated
and sourced, combined with LIVE market cap and LIVE BTC price (both fetched
fresh every call) to compute a real, current premium/discount-to-NAV number.

The registry WILL go stale between updates — Strategy alone adds Bitcoin
most weeks. Every output from this module carries the holdings' "as_of"
date front and center specifically so a stale number is never presented as
current without a visible caveat. Update CRYPTO_TREASURY_HOLDINGS by hand
periodically (the company's own investor-relations page or its weekly
purchase disclosures are the primary sources) — there is no automated
refresh for this specific number, and this module will never pretend
otherwise.
"""
from __future__ import annotations

from datetime import datetime

# ---------------------------------------------------------------------------
# Manually-maintained registry. Add a ticker here only when you have a real,
# dated, sourced holdings figure — never a guess or an estimate.
# ---------------------------------------------------------------------------
CRYPTO_TREASURY_HOLDINGS: dict[str, dict] = {
    "MSTR": {
        "asset": "BTC",
        "holdings": 846_000,
        "as_of": "2026-09-20",
        "source": "Public weekly Bitcoin purchase disclosures (e.g. coindesk.com, cryptotimes.io "
                   "reporting Strategy's own filings) — average cost basis ~$75,416/BTC, "
                   "total cost basis ~$63.80B as of this date.",
    },
}


def _btc_price() -> float | None:
    """Live BTC-USD spot price via yfinance — same 'BTC-USD' symbol already
    used elsewhere in this project (kronos_bridge.py's crypto handling).
    Fails soft to None; never raises."""
    try:
        import yfinance as yf
        hist = yf.Ticker("BTC-USD").history(period="1d", interval="1m")
        hist = hist.dropna(subset=["Close"]) if hist is not None and "Close" in hist else hist
        if hist is not None and not hist.empty:
            return float(hist["Close"].iloc[-1])
        info = yf.Ticker("BTC-USD").fast_info
        return float(info.get("last_price")) if info else None
    except Exception as e:
        print(f"[crypto_treasury] BTC price fetch failed: {e!r}")
        return None


def nav_check(ticker: str) -> dict | None:
    """Returns a NAV premium/discount read for a registered crypto-treasury
    ticker, or None if the ticker isn't in the registry (deliberately never
    guesses for an unregistered ticker) or if a live fetch fails.

    premium_pct > 0 means the market is paying MORE than the treasury's
    current mark-to-market value implies — i.e. pricing in something beyond
    the coins themselves (the operating business, leverage/optionality on
    further accumulation, index inclusion, etc.). A large premium is a real
    risk factor (it can compress fast if sentiment turns) but is NOT by
    itself evidence the stock is mispriced — that's a judgment call left to
    you, this just gives you the real number to make it with."""
    reg = CRYPTO_TREASURY_HOLDINGS.get(ticker.upper())
    if not reg:
        return None

    btc_price = _btc_price()
    if btc_price is None:
        return None

    try:
        import yfinance as yf
        info = yf.Ticker(ticker).fast_info
        market_cap = info.get("market_cap") or info.get("marketCap")
        if not market_cap:
            t = yf.Ticker(ticker)
            market_cap = (t.info or {}).get("marketCap")
    except Exception as e:
        print(f"[crypto_treasury] market cap fetch failed for {ticker}: {e!r}")
        market_cap = None
    if not market_cap:
        return None

    holdings_value = reg["holdings"] * btc_price
    premium_pct = round((market_cap / holdings_value - 1) * 100, 1) if holdings_value else None

    days_stale = (datetime.now().date() - datetime.fromisoformat(reg["as_of"]).date()).days

    return {
        "ticker": ticker.upper(),
        "asset": reg["asset"],
        "holdings": reg["holdings"],
        "holdings_as_of": reg["as_of"],
        "holdings_stale_days": days_stale,
        "asset_price": round(btc_price, 2),
        "holdings_value": round(holdings_value, 0),
        "market_cap": round(market_cap, 0),
        "premium_pct": premium_pct,
        "source": reg["source"],
        "detail": (
            f"{ticker.upper()} holds {reg['holdings']:,} {reg['asset']} as of {reg['as_of']} "
            f"({days_stale}d ago — {reg['source']}). At the current {reg['asset']} price of "
            f"${btc_price:,.0f}, that treasury is worth ${holdings_value/1e9:.2f}B, against a "
            f"market cap of ${market_cap/1e9:.2f}B — the stock trades at a "
            f"{'premium' if (premium_pct or 0) >= 0 else 'discount'} of {abs(premium_pct or 0):.1f}% "
            f"to its own disclosed treasury value. This is a real risk factor (premiums compress "
            f"when sentiment turns) but not on its own evidence of mispricing."
        ),
    }


if __name__ == "__main__":
    import json
    import sys
    tk = sys.argv[1].upper() if len(sys.argv) > 1 else "MSTR"
    print(json.dumps(nav_check(tk), indent=2))
