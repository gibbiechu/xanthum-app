"""
smc.py — Smart Money Concepts: market structure (BOS/CHoCH) and Fair Value
Gaps, as a 4th independent lens for confluence.py.

Genuinely different mechanism from the other three lenses (TradingAgents'
LLM debate, Kronos' learned price-pattern forecast, and the 11 backtested
indicator strategies): this reasons purely about swing-point sequence and
raw candle geometry — no indicators, no learned model, no text reasoning.

  - Market structure (BOS/CHoCH): tracks the sequence of swing highs/lows.
    A trend is "higher highs + higher lows" (up) or "lower highs + lower
    lows" (down). A BOS (Break of Structure) is price breaking the most
    recent swing level IN THE SAME DIRECTION as the existing trend —
    continuation. A CHoCH (Change of Character) is breaking it AGAINST the
    existing trend — the first sign of a possible reversal.
  - Fair Value Gap (FVG): a 3-candle imbalance where candle 1's high is
    below candle 3's low (bullish gap) or candle 1's low is above candle
    3's high (bearish gap) — price moved fast enough to leave a "gap" in
    the order book that often gets revisited.

No new data source, no new API key — runs on the same OHLCV bars every
other module here already has. Pure Python, same style as strategies.py.

Like every other lens in this project: this is a real technique some
traders use, not a guarantee — it's just one more independent opinion to
cross-check against, shown honestly whether it agrees or not.
"""
from __future__ import annotations


def _pivots(bars: list[dict], window: int = 3) -> list[dict]:
    """Swing highs/lows WITH position, so structure can be walked in order
    (unlike analysis.swing_points, which only returns values)."""
    out = []
    for i in range(window, len(bars) - window):
        seg = bars[i - window:i + window + 1]
        highs = [b["h"] for b in seg]
        lows = [b["l"] for b in seg]
        if bars[i]["h"] == max(highs) and highs.count(max(highs)) == 1:
            out.append({"i": i, "type": "H", "price": bars[i]["h"]})
        if bars[i]["l"] == min(lows) and lows.count(min(lows)) == 1:
            out.append({"i": i, "type": "L", "price": bars[i]["l"]})
    out.sort(key=lambda p: p["i"])
    return out


def market_structure(bars: list[dict]) -> dict:
    """Returns {"trend", "event", "direction", "detail"}. trend/event/
    direction can be None if there's not enough clean structure yet —
    that's a real "no opinion", not an error."""
    if len(bars) < 20:
        return {"trend": None, "event": None, "direction": None, "detail": "Not enough bars."}

    pivots = _pivots(bars)
    highs = [p for p in pivots if p["type"] == "H"]
    lows = [p for p in pivots if p["type"] == "L"]
    if len(highs) < 2 or len(lows) < 2:
        return {"trend": None, "event": None, "direction": None, "detail": "Not enough swing points yet."}

    # Trend from the last two swing highs and last two swing lows.
    hh = highs[-1]["price"] > highs[-2]["price"]
    hl = lows[-1]["price"] > lows[-2]["price"]
    lh = highs[-1]["price"] < highs[-2]["price"]
    ll = lows[-1]["price"] < lows[-2]["price"]
    trend = "UP" if (hh and hl) else "DOWN" if (lh and ll) else None

    px = bars[-1]["c"]
    last_high, last_low = highs[-1]["price"], lows[-1]["price"]

    event = direction = None
    detail = "Structure is mixed — no clean higher-highs/higher-lows or lower-highs/lower-lows sequence."
    if trend == "UP":
        if px < last_low:
            event, direction = "CHoCH", "SHORT"
            detail = (f"Uptrend (higher highs/higher lows) just broke — price ({px:,.2f}) closed below "
                      f"the last swing low ({last_low:,.2f}). First sign of a possible reversal down.")
        elif px > last_high:
            event, direction = "BOS", "LONG"
            detail = (f"Uptrend continuing — price ({px:,.2f}) broke above the last swing high "
                      f"({last_high:,.2f}), same direction as the existing trend.")
        else:
            detail = f"Uptrend intact, price ({px:,.2f}) still inside the last swing range — no break yet."
    elif trend == "DOWN":
        if px > last_high:
            event, direction = "CHoCH", "LONG"
            detail = (f"Downtrend (lower highs/lower lows) just broke — price ({px:,.2f}) closed above "
                      f"the last swing high ({last_high:,.2f}). First sign of a possible reversal up.")
        elif px < last_low:
            event, direction = "BOS", "SHORT"
            detail = (f"Downtrend continuing — price ({px:,.2f}) broke below the last swing low "
                      f"({last_low:,.2f}), same direction as the existing trend.")
        else:
            detail = f"Downtrend intact, price ({px:,.2f}) still inside the last swing range — no break yet."

    return {"trend": trend, "event": event, "direction": direction, "detail": detail}


def fair_value_gaps(bars: list[dict], lookback: int = 40) -> list[dict]:
    """Unfilled 3-candle imbalances in the last `lookback` bars, most recent
    first. "Unfilled" = price hasn't traded back through the gap since."""
    out = []
    start = max(2, len(bars) - lookback)
    for i in range(start, len(bars)):
        c1, c3 = bars[i - 2], bars[i]
        if c1["h"] < c3["l"]:  # bullish gap
            gap_lo, gap_hi = c1["h"], c3["l"]
            filled = any(bars[j]["l"] <= gap_lo for j in range(i + 1, len(bars)))
            if not filled:
                out.append({"type": "bullish", "low": round(gap_lo, 2), "high": round(gap_hi, 2), "bar_index": i})
        elif c1["l"] > c3["h"]:  # bearish gap
            gap_lo, gap_hi = c3["h"], c1["l"]
            filled = any(bars[j]["h"] >= gap_hi for j in range(i + 1, len(bars)))
            if not filled:
                out.append({"type": "bearish", "low": round(gap_lo, 2), "high": round(gap_hi, 2), "bar_index": i})
    out.sort(key=lambda g: g["bar_index"], reverse=True)
    return out


def vote(bars: list[dict]) -> tuple[str | None, dict]:
    """Combines market structure + nearest unfilled FVG into a single vote
    for confluence.py. Structure leads (it's the primary SMC signal); the
    nearest FVG is attached as supporting detail, not a second vote — two
    votes from the same lens would double-count in the confluence tally."""
    ms = market_structure(bars)
    fvgs = fair_value_gaps(bars)
    nearest_fvg = fvgs[0] if fvgs else None

    detail = {"market_structure": ms, "nearest_fvg": nearest_fvg}
    return ms.get("direction"), detail
