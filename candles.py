"""
candles.py — classic candlestick pattern detection, pure Python (no new
dependency, no cost — same "try dont touch api key cost" constraint as
everything else added this session).

These are the actual named patterns real gold/crypto traders look for
(confirmed via research: engulfing, hammer/shooting star, doji show up in
every serious XAUUSD/BTC technical-analysis source), not a rename of the
SMA/RSI/MACD signals XANTHUM's bias engine already computes. Detecting these
on top of the existing rules-based read is what was missing — "any github
candle trading anything can integrate" — this is that, implemented directly
rather than vendoring a library, since the patterns themselves are simple,
well-defined OHLC comparisons.

Each detector looks at the last 1-2 bars and returns a name or None. Never
raises — bad/short input just means no pattern detected.
"""
from __future__ import annotations


def _body(b):
    return abs(b["c"] - b["o"])


def _range(b):
    return b["h"] - b["l"] or 1e-9


def _is_bull(b):
    return b["c"] > b["o"]


def _is_bear(b):
    return b["c"] < b["o"]


def detect_last(bars: list[dict]) -> dict | None:
    """Checks the most recent 1-2 bars for a recognized pattern. Returns
    {"name", "direction", "note"} or None. Order matters — checked strongest/
    most specific signal first."""
    if not bars or len(bars) < 2:
        return None
    try:
        cur, prev = bars[-1], bars[-2]

        # Bullish/bearish engulfing — current body fully engulfs the prior
        # body and reverses direction. The single most cited reversal
        # pattern across every gold/crypto TA source checked.
        if _is_bull(cur) and _is_bear(prev) and cur["c"] >= prev["o"] and cur["o"] <= prev["c"]:
            return {"name": "Bullish Engulfing", "direction": "LONG",
                    "note": "Today's green candle fully engulfs yesterday's red one — buyers overwhelmed sellers."}
        if _is_bear(cur) and _is_bull(prev) and cur["o"] >= prev["c"] and cur["c"] <= prev["o"]:
            return {"name": "Bearish Engulfing", "direction": "SHORT",
                    "note": "Today's red candle fully engulfs yesterday's green one — sellers overwhelmed buyers."}

        # Hammer / shooting star — small body, long wick on one side, after
        # a directional move. Classic reversal-at-extreme signal.
        body, rng = _body(cur), _range(cur)
        upper_wick = cur["h"] - max(cur["o"], cur["c"])
        lower_wick = min(cur["o"], cur["c"]) - cur["l"]
        if body / rng < 0.35:
            if lower_wick > body * 2 and upper_wick < body:
                return {"name": "Hammer", "direction": "LONG",
                        "note": "Long lower wick, small body near the top of the range — "
                                "sellers pushed price down then buyers reclaimed it."}
            if upper_wick > body * 2 and lower_wick < body:
                return {"name": "Shooting Star", "direction": "SHORT",
                        "note": "Long upper wick, small body near the bottom of the range — "
                                "buyers pushed price up then sellers took it back."}

        # Doji — open ≈ close, indecision. Not directional on its own, but
        # worth flagging as "the trend may be pausing."
        if body / rng < 0.1:
            return {"name": "Doji", "direction": None,
                    "note": "Open and close are almost identical — indecision, watch for the next bar to confirm direction."}

        return None
    except Exception:
        return None
