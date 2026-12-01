#!/usr/bin/env python3
"""
Position & level analysis for XANTHUM.

Computes support/resistance from real price structure and assembles a
"why hold / why trim / why exit" review for a position you actually hold,
combining:
  * price structure (swing highs/lows, moving averages)
  * the TradingAgents bull-vs-bear debate verdict
  * news / Reddit sentiment and event flags (earnings, macro)

This produces *analysis*, not instructions. Nothing here places an order,
and the output always carries the caveat that the decision is yours.
"""
from __future__ import annotations

import math


def _num(v) -> float | None:
    """Coerces a chart value to a real, usable float, or None — treats a NaN
    float the same as a missing one. Added 2026-09-22 after a real reported
    bug: this file's own `if price and s50:` truthy checks below don't catch
    NaN (bool(float('nan')) is True in Python), so a NaN price/SMA used to
    sail straight through into review text as literal "$nan" in a real
    Telegram alert. atlas_bridge.get_stock_data() now scrubs NaN to None at
    the source, so this should rarely trigger in practice — kept here as an
    explicit second layer directly at the point text gets generated, exactly
    where the reported bug's garbled string actually came from, rather than
    relying solely on every upstream caller having scrubbed first."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


# ---------------------------------------------------------------------------
# Support / resistance
# ---------------------------------------------------------------------------

def swing_points(series: list[float], window: int = 3) -> tuple[list[float], list[float]]:
    """Local maxima/minima: a bar higher (lower) than `window` bars either
    side. Simple, transparent, and good enough for daily structure."""
    highs, lows = [], []
    for i in range(window, len(series) - window):
        seg = series[i - window:i + window + 1]
        if series[i] == max(seg) and series[i] != min(seg):
            highs.append(series[i])
        if series[i] == min(seg) and series[i] != max(seg):
            lows.append(series[i])
    return highs, lows


def cluster(levels: list[float], tol: float = 0.02) -> list[dict]:
    """Groups nearby levels; more touches = stronger level."""
    if not levels:
        return []
    out: list[list[float]] = []
    for lv in sorted(levels):
        if out and abs(lv - out[-1][-1]) / max(out[-1][-1], 1e-9) <= tol:
            out[-1].append(lv)
        else:
            out.append([lv])
    return [{"price": round(sum(g) / len(g), 2), "touches": len(g)} for g in out]


def support_resistance(series: list[float], price: float | None = None,
                       max_each: int = 3) -> dict:
    """Nearest support levels below and resistance levels above current price."""
    # Real bug hit 2026-09-23: a chart with a gap/incomplete latest bar can
    # hand back a None in the middle of `series` (or as series[-1], which
    # then became the `price` default below) — max()/min() and the `>`/`<`
    # comparisons further down don't handle a None mixed with floats and
    # raised "'>' not supported between instances of 'NoneType' and
    # 'float'", which silently dropped a real held position (MDB) out of
    # Portfolio Manager's ratings entirely. Scrub None/NaN out up front,
    # same philosophy as _num() above.
    series = [s for s in series if s is not None
              and not (isinstance(s, float) and math.isnan(s))]
    if not series or len(series) < 12:
        return {"support": [], "resistance": [], "note": "Not enough price history."}
    price = price if price is not None else series[-1]
    highs, lows = swing_points(series)

    res = [c for c in cluster(highs) if c["price"] > price]
    sup = [c for c in cluster(lows) if c["price"] < price]

    # 52w-ish extremes are always worth showing
    hi, lo = max(series), min(series)
    if hi > price and all(abs(hi - r["price"]) / hi > 0.02 for r in res):
        res.append({"price": round(hi, 2), "touches": 1, "label": "period high"})
    if lo < price and all(abs(lo - s["price"]) / max(lo, 1e-9) > 0.02 for s in sup):
        sup.append({"price": round(lo, 2), "touches": 1, "label": "period low"})

    res.sort(key=lambda r: r["price"])
    sup.sort(key=lambda s: -s["price"])
    for r in res:
        r["dist_pct"] = round((r["price"] - price) / price * 100, 1)
    for s in sup:
        s["dist_pct"] = round((s["price"] - price) / price * 100, 1)
    return {"support": sup[:max_each], "resistance": res[:max_each], "note": ""}


# ---------------------------------------------------------------------------
# Position review
# ---------------------------------------------------------------------------

TA_DIRECTION = {"Buy": "bullish", "Overweight": "bullish", "Hold": "neutral",
                "Underweight": "bearish", "Sell": "bearish"}


def rating_from_score(score: int) -> str:
    """Maps the same keep-vs-concern evidence score used for `stance` onto a
    plain 5-tier rating (STRONG BUY / BUY / HOLD / SELL / STRONG SELL) — the
    thing an actual portfolio manager would say out loud, not just an
    internal HOLD/TRIM/EXIT-WATCH label. Same evidence, just labeled the way
    the dashboard's Portfolio Manager reads it: trend vs 50/200-day, RSI,
    distance to the nearest support/resistance level, P&L context, and the
    AI debate verdict when one exists — all already folded into `score`."""
    if score >= 4:
        return "STRONG BUY"
    if score >= 2:
        return "BUY"
    if score >= -1:
        return "HOLD"
    if score >= -3:
        return "SELL"
    return "STRONG SELL"


def position_review(position: dict, chart: dict | None = None,
                    ta: dict | None = None, intel: dict | None = None) -> dict:
    """Builds a structured review of a held position.

    Returns dict with: stance, headline, keep[], concern[], levels, and the
    debate/news material. `stance` is one of HOLD / TRIM / REVIEW / EXIT-WATCH
    — a summary of what the evidence leans toward, explicitly not an order.
    """
    chart = chart or {}
    price = _num(chart.get("price")) or _num(position.get("current_price"))
    series = chart.get("series") or []
    sma = chart.get("sma") or {}
    rsi = _num((chart.get("rsi") or {}).get("Daily"))
    pnl_pct = position.get("pnl_pct", 0)

    keep, concern = [], []

    # --- price structure -----------------------------------------------
    s10, s50, s200 = _num(sma.get("SMA10")), _num(sma.get("SMA50")), _num(sma.get("SMA200"))
    if price and s50:
        if price > s50:
            keep.append(f"Price ${price:.2f} still holds above the 50-day (${s50:.2f}) — "
                        "the medium-term uptrend structure is intact.")
        else:
            concern.append(f"Price ${price:.2f} is below the 50-day (${s50:.2f}) — "
                           "medium-term structure has broken down.")
    if price and s200:
        if price > s200:
            keep.append(f"Above the 200-day (${s200:.2f}); the long-term trend is still up.")
        else:
            concern.append(f"Below the 200-day (${s200:.2f}) — long-term trend is against this position.")
    if s10 and s50 and s10 < s50:
        concern.append("10-day has crossed below the 50-day — short-term momentum has rolled over.")

    # --- momentum -------------------------------------------------------
    if rsi is not None:
        if rsi >= 70:
            concern.append(f"Daily RSI {rsi:.0f} is overbought — poor spot to add, "
                           "reasonable spot to take something off.")
        elif rsi <= 30:
            keep.append(f"Daily RSI {rsi:.0f} is oversold — historically a poor place to "
                        "panic-sell, though oversold can stay oversold.")
        elif rsi < 45:
            concern.append(f"Daily RSI {rsi:.0f} — momentum is soft.")
        else:
            keep.append(f"Daily RSI {rsi:.0f} sits in a healthy range.")

    # --- P&L context ----------------------------------------------------
    if pnl_pct <= -8:
        concern.append(f"Down {abs(pnl_pct):.1f}% — past the point where most plans would have "
                       "cut. Worth asking what your original invalidation was.")
    elif pnl_pct <= -3:
        concern.append(f"Down {abs(pnl_pct):.1f}% and underwater.")
    elif pnl_pct >= 15:
        keep.append(f"Up {pnl_pct:.1f}% — trailing a stop protects the gain without capping it.")
    elif pnl_pct > 0:
        keep.append(f"Up {pnl_pct:.1f}%.")

    # --- levels ---------------------------------------------------------
    levels = support_resistance(series, price)
    sup, res = levels.get("support", []), levels.get("resistance", [])
    if sup:
        keep.append(f"Nearest support ${sup[0]['price']} ({sup[0]['dist_pct']}% away) — "
                    "a logical line for an invalidation stop.")
    if res:
        concern.append(f"Overhead resistance at ${res[0]['price']} "
                       f"({res[0]['dist_pct']}% away) may cap the recovery.")

    # --- AI debate ------------------------------------------------------
    ta_dir = None
    if ta and not ta.get("error"):
        ta_dir = TA_DIRECTION.get(ta.get("rating"), "neutral")
        if ta_dir == "bullish":
            keep.append(f"AI debate verdict: {ta.get('rating')} — the bull case carried the round.")
        elif ta_dir == "bearish":
            concern.append(f"AI debate verdict: {ta.get('rating')} — the bear case carried the round.")
        else:
            concern.append(f"AI debate verdict: {ta.get('rating')} — no strong edge either way.")

    # --- news / events --------------------------------------------------
    if intel:
        sent = intel.get("reddit_sentiment")
        if sent == "bullish":
            keep.append("Retail sentiment on Reddit is net bullish.")
        elif sent == "bearish":
            concern.append("Retail sentiment on Reddit is net bearish.")
        for f in intel.get("flags", []):
            concern.append(f"{f} — consider sizing around the event.")

    # --- stance ---------------------------------------------------------
    score = len(keep) - len(concern)
    if ta_dir == "bearish":
        score -= 1
    if score >= 2:
        stance, headline = "HOLD", "Evidence still supports holding this."
    elif score >= 0:
        stance, headline = "REVIEW", "Mixed picture — worth a decision rather than drift."
    elif score >= -2:
        stance, headline = "TRIM", "Weight of evidence has turned; trimming reduces exposure."
    else:
        stance, headline = "EXIT-WATCH", "Most signals are against this position now."

    rating = rating_from_score(score)

    try:
        import openbb_bridge
        name = position.get("name") or openbb_bridge.company_name(position.get("ticker", ""))
    except Exception:
        name = position.get("name") or position.get("ticker")

    return {
        "ticker": position.get("ticker"),
        "name": name,
        "stance": stance,
        "rating": rating,
        "headline": headline,
        "keep": keep,
        "concern": concern,
        "levels": levels,
        "price": price,
        "pnl_pct": pnl_pct,
        "pnl_dollar": position.get("pnl_dollar"),
        "qty": position.get("qty"),
        "cost_price": position.get("cost_price"),
        "ta": ta,
        "intel": intel,
        "series": series,
        "sma": sma,
        "rsi": chart.get("rsi") or {},
    }
