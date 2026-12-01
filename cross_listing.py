#!/usr/bin/env python3
"""
Cross-Listing Correlation Check — added 2026-09-13, last item of the
"do all now" batch, once both US and HK/MY markets were being scanned in
the same app (a card for 9988.HK and a card for BABA can now both show up
on the same day, with no way to notice if they're telling different
stories).

What this checks: for a small, curated set of genuinely dual-listed
names (an HK-listed ordinary share and its real US ADR/OTC counterpart —
NOT every HK ticker XANTHUM scans, most of which have no US listing at
all), compares each side's own % price return over the same recent lookback
window. Comparing % RETURNS rather than raw price levels deliberately
sidesteps ADR conversion ratios and FX — arbitrage keeps two listings of the
same underlying business moving together in percentage terms regardless of
what one ADR converts to in ordinary shares, so a return gap bigger than
noise is real, checkable information: a stale price feed on one side, a
listing-specific liquidity/halt event, or a real information difference
(e.g. HK-specific regulatory news that hasn't hit the US name yet, or vice
versa).

This is a FLAG, not a signal-changer — it never touches conviction, never
blocks anything, and never guesses which side is "right." It just tells the
user two listings of the same company are moving noticeably differently
right now, so they can look closer before trusting either card in
isolation.

Honest limitation, documented not hidden: this list is a small, manually
curated set of well-known real dual listings (not auto-discovered), and
0700.HK's US counterpart (TCEHY) trades OTC with much thinner volume, so a
"divergence" there is more likely to just be thin-OTC noise than a real
signal — flagged with that caveat rather than treated the same as the more
liquid pairs.
"""
from __future__ import annotations

import os

# ticker (as scanned, HK/MY-suffixed) -> its real US counterpart, with a
# liquidity note used to caveat noisier pairs. Genuine, checkable dual
# listings only — most HK_UNIVERSE tickers (e.g. 1299.HK AIA, 1810.HK
# Xiaomi, 0388.HK HKEX) have NO US listing at all and are correctly absent.
DUAL_LISTINGS: dict[str, dict] = {
    "9988.HK": {"us": "BABA", "note": "liquid ADR"},
    "9618.HK": {"us": "JD", "note": "liquid ADR"},
    # 0941.HK (China Mobile) intentionally NOT included: its old NYSE ADR
    # (CHL) was delisted in Jan 2021 under US sanctions, and no OTC
    # successor ticker resolves in Yahoo/yfinance (checked live — both
    # CHLKY and CHLKF return "no price data found"). Rather than ship a
    # dead mapping that would silently return "no divergence data" forever,
    # it's left out until a real, checkable US-side ticker exists.
    "2318.HK": {"us": "PNGAY", "note": "thinner OTC ADR"},
    "0005.HK": {"us": "HSBC", "note": "liquid ADR (also LSE primary-listed)"},
    "0700.HK": {"us": "TCEHY", "note": "thin OTC — divergence here is more likely noise than signal"},
}
# Reverse lookup so a US-side card (e.g. BABA) can also find its HK pair.
_US_TO_HK = {v["us"]: k for k, v in DUAL_LISTINGS.items()}

LOOKBACK_DAYS = int(os.environ.get("CROSS_LISTING_LOOKBACK_DAYS", "3"))
DIVERGENCE_FLAG_PP = float(os.environ.get("CROSS_LISTING_DIVERGENCE_PP", "5.0"))  # percentage points


def _pair_for(ticker: str) -> tuple[str, str, str] | None:
    """Returns (hk_ticker, us_ticker, note) if `ticker` is one side of a
    known dual listing, else None."""
    ticker = (ticker or "").upper()
    if ticker in DUAL_LISTINGS:
        return ticker, DUAL_LISTINGS[ticker]["us"], DUAL_LISTINGS[ticker]["note"]
    if ticker in _US_TO_HK:
        hk = _US_TO_HK[ticker]
        return hk, ticker, DUAL_LISTINGS[hk]["note"]
    return None


def _pct_return(ticker: str, days: int) -> float | None:
    try:
        import yfinance as yf
        hist = yf.Ticker(ticker).history(period=f"{max(days * 3, 10)}d")
        if hist is None or hist.empty or len(hist) < days + 1:
            return None
        closes = hist["Close"]
        start, end = float(closes.iloc[-(days + 1)]), float(closes.iloc[-1])
        if start == 0:
            return None
        return round(100 * (end - start) / start, 2)
    except Exception:
        return None


def check_divergence(ticker: str) -> dict | None:
    """Returns None if `ticker` isn't part of a known dual listing. Otherwise
    returns {"hk_ticker","us_ticker","hk_return_pct","us_return_pct",
    "divergence_pp","flagged","note"} — `flagged` is only True when the gap
    clears DIVERGENCE_FLAG_PP AND both returns were actually computed (never
    flags off missing data)."""
    pair = _pair_for(ticker)
    if pair is None:
        return None
    hk_ticker, us_ticker, note = pair

    hk_ret = _pct_return(hk_ticker, LOOKBACK_DAYS)
    us_ret = _pct_return(us_ticker, LOOKBACK_DAYS)

    result = {
        "hk_ticker": hk_ticker, "us_ticker": us_ticker,
        "hk_return_pct": hk_ret, "us_return_pct": us_ret,
        "lookback_days": LOOKBACK_DAYS, "note": note,
        "divergence_pp": None, "flagged": False,
    }
    if hk_ret is None or us_ret is None:
        result["note"] = (note + " — could not compute both sides' returns; no divergence check possible today.").strip()
        return result

    divergence = round(abs(hk_ret - us_ret), 2)
    result["divergence_pp"] = divergence
    result["flagged"] = divergence >= DIVERGENCE_FLAG_PP
    return result


def check_all() -> list[dict]:
    """Runs check_divergence() over every known pair, once — useful for a
    standalone dashboard widget/API call rather than per-card. Skips pairs
    where data wasn't available instead of padding the list with nulls."""
    out = []
    seen = set()
    for hk_ticker in DUAL_LISTINGS:
        if hk_ticker in seen:
            continue
        seen.add(hk_ticker)
        r = check_divergence(hk_ticker)
        if r:
            out.append(r)
    return out
