#!/usr/bin/env python3
"""
Macro Theme Tracker — added 2026-09-16, per direct request: "mapped against
my position and also like overall like hey u should not trade today."

Real data only, no invented "themes":
  - VIX regime (reuses market_regime.py — real, live)
  - FOMC calendar: the Fed's own PUBLISHED 2026 meeting dates (sourced from
    federalreserve.gov/monetarypolicy/fomccalendars.htm on 2026-09-16), not
    a day-of-month guess like intel.py's older macro_risk_flag() heuristic
  - Sector rotation: real 5-day and 20-day returns on the 11 SPDR sector
    ETFs (XLK/XLF/XLE/XLV/XLY/XLP/XLI/XLU/XLB/XLRE/XLC), ranked leader to
    laggard
  - Your positions mapped to their sector (reuses server.py's _sector_for
    logic pattern) so you see whether what you actually hold is in a
    leading or lagging sector RIGHT NOW, not just an abstract sector table

Plus one overall "should you trade today" flag combining VIX regime + FOMC
proximity — CLEARLY a heuristic nudge, not a directive: it says what
tends to make days choppier, not "don't trade."
"""
from __future__ import annotations

from datetime import datetime, timedelta

# Source: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
# (fetched 2026-09-16). Decision-announcement date = 2nd day of each meeting.
FOMC_2026_DATES = [
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17",
    "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
]

SECTOR_ETFS = {
    "XLK": "Technology", "XLF": "Financials", "XLE": "Energy", "XLV": "Healthcare",
    "XLY": "Consumer Discretionary", "XLP": "Consumer Staples", "XLI": "Industrials",
    "XLU": "Utilities", "XLB": "Materials", "XLRE": "Real Estate", "XLC": "Communication Services",
}


LOCAL_BACKDROP = {
    "MY": [("^KLSE", "FBM KLCI (Bursa)"), ("MYR=X", "USD/MYR (up = weaker ringgit)"), ("1155.KL", "Maybank (bank bellwether)"),
           ("5347.KL", "Tenaga (utility bellwether)"), ("BZ=F", "Brent oil (Petronas / fiscal)")],
    "HK": [("^HSI", "Hang Seng Index"), ("^HSCE", "Hang Seng China Enterprises"), ("HKD=X", "USD/HKD (peg)"),
           ("0700.HK", "Tencent (tech bellwether)"), ("2800.HK", "Tracker Fund of HK")],
}


def _next_fomc_days_out() -> dict | None:
    today = datetime.utcnow().date()
    for d_str in FOMC_2026_DATES:
        d = datetime.strptime(d_str, "%Y-%m-%d").date()
        days_out = (d - today).days
        if days_out >= 0:
            return {"date": d_str, "days_out": days_out}
    return None  # past the last known 2026 date — 2027 calendar not published yet


def _sector_etf_return(etf: str, days: int) -> float | None:
    try:
        import yfinance as yf
        hist = yf.Ticker(etf).history(period=f"{max(days * 2, 10)}d")
        if hist is None or len(hist) < days + 1:
            return None
        closes = hist["Close"]
        start, end = float(closes.iloc[-(days + 1)]), float(closes.iloc[-1])
        return round(100 * (end - start) / start, 2) if start else None
    except Exception:
        return None


def sector_rotation() -> list[dict]:
    """Real 5d/20d returns per sector ETF, ranked leader-to-laggard by 5d
    return (the more responsive of the two, for a 'what's moving THIS
    week' read; 20d is included alongside for a steadier confirmation)."""
    rows = []
    for etf, name in SECTOR_ETFS.items():
        r5 = _sector_etf_return(etf, 5)
        r20 = _sector_etf_return(etf, 20)
        if r5 is None and r20 is None:
            continue
        rows.append({"etf": etf, "sector": name, "return_5d_pct": r5, "return_20d_pct": r20})
    rows.sort(key=lambda r: r["return_5d_pct"] if r["return_5d_pct"] is not None else -999, reverse=True)
    return rows


def _position_sector(ticker: str, sector_for) -> str | None:
    try:
        return sector_for(ticker)
    except Exception:
        return None


def build(tickers: list[str], sector_for=None) -> dict:
    """tickers: your currently-held (paper or real MooMoo) tickers.
    sector_for: injected ticker->sector lookup (server.py's _sector_for),
    same dependency-injection pattern cross_listing.py uses to avoid a
    circular import with server.py. Fails soft on every sub-piece."""
    result: dict = {"generated_at": datetime.now().isoformat(timespec="seconds")}

    try:
        import market_regime
        result["vix"] = market_regime.current_regime_detail()
    except Exception:
        result["vix"] = {"regime": "unknown", "vix": None}

    result["next_fomc"] = _next_fomc_days_out()

    # 2026-10-11 market filter: the Malaysia / Hong Kong pages also get their OWN market backdrop (index + currency,
    # 5d / 20d). VIX + FOMC stay — US rates move every market.
    try:
        import market_cfg
        mk = market_cfg.MARKET
    except Exception:
        mk = ""
    result["market"] = mk or "US"
    if mk in LOCAL_BACKDROP:
        rows = []
        for sym, name in LOCAL_BACKDROP[mk]:
            r5, r20 = _sector_etf_return(sym, 5), _sector_etf_return(sym, 20)
            if r5 is not None or r20 is not None:
                rows.append({"symbol": sym, "name": name, "return_5d_pct": r5, "return_20d_pct": r20})
        result["local_backdrop"] = rows

    try:
        result["sector_rotation"] = sector_rotation()
    except Exception:
        result["sector_rotation"] = []

    # Map each held ticker to its sector's current rotation rank, so "you
    # hold NVDA, NVDA's sector (Technology) is #2 of 11 this week" is a
    # direct, real, checkable statement — not a generic sector table you
    # have to cross-reference yourself.
    positions_mapped = []
    if sector_for is not None:
        rotation_rank = {r["sector"]: i + 1 for i, r in enumerate(result["sector_rotation"])}
        rotation_by_sector = {r["sector"]: r for r in result["sector_rotation"]}
        for t in dict.fromkeys(tickers or []):
            sec = _position_sector(t, sector_for)
            if not sec:
                continue
            row = rotation_by_sector.get(sec)
            positions_mapped.append({
                "ticker": t, "sector": sec,
                "rotation_rank": rotation_rank.get(sec),
                "of": len(result["sector_rotation"]) or None,
                "return_5d_pct": row["return_5d_pct"] if row else None,
            })
    result["positions"] = positions_mapped

    # Overall "should you trade today" nudge — heuristic, explicitly labeled
    # as such, never phrased as a directive. Two real inputs only: VIX
    # regime and same-day/next-day FOMC proximity.
    vix_regime = result["vix"].get("regime")
    fomc = result["next_fomc"]
    reasons = []
    level = "normal"
    if vix_regime == "choppy":
        reasons.append(f"VIX is in choppy territory ({result['vix'].get('vix')}) — whipsaw risk is elevated.")
        level = "caution"
    if fomc and fomc["days_out"] <= 1:
        reasons.append(f"FOMC decision is {'today' if fomc['days_out'] == 0 else 'tomorrow'} "
                        f"({fomc['date']}) — expect a volatile reaction window.")
        level = "caution"
    result["day_flag"] = {
        "level": level,
        "detail": " ".join(reasons) if reasons else "No elevated-risk macro condition detected today.",
        "note": "A heuristic nudge from real VIX + the Fed's own published calendar — not a directive. "
                "You decide whether and how much to trade.",
    }
    return result
