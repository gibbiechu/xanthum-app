"""market_regime.py — a plain, checkable read on whether the broad market is
currently "trending" (calm, directional) or "choppy" (high-volatility,
whipsawy), so auto_tune.py can learn separate stop/target rules for each
instead of blending both into one global number that fights itself.

Rule, deliberately simple and inspectable rather than a black-box model:
VIX (CBOE Volatility Index) at or above CHOPPY_VIX_THRESHOLD = choppy,
below it = trending. VIX is a real, free, widely-understood market-wide
fear gauge — using it beats inventing a proprietary "regime score" nobody
can check against a public number.

Cached for CACHE_TTL_S since VIX doesn't need second-by-second precision
for this purpose, and it means a burst of card-building calls during one
scan doesn't re-fetch VIX per ticker.
"""
from __future__ import annotations

import time

CHOPPY_VIX_THRESHOLD = 20.0
CACHE_TTL_S = 3600  # 1 hour

_cache: dict | None = None
_cache_at: float = 0.0


def _fetch_vix() -> float | None:
    try:
        import yfinance as yf
        hist = yf.Ticker("^VIX").history(period="5d").dropna(subset=["Close"])
        if hist is None or hist.empty:
            return None
        return float(hist["Close"].iloc[-1])
    except Exception:
        return None


def current_regime() -> str:
    """Returns 'choppy', 'trending', or 'unknown' (VIX unavailable — treated
    as its own bucket rather than silently defaulting to one regime, since
    guessing which regime it "probably" is would undermine the whole point
    of this being a checkable, evidence-based split)."""
    global _cache, _cache_at
    now = time.time()
    if _cache is not None and (now - _cache_at) < CACHE_TTL_S:
        return _cache["regime"]
    vix = _fetch_vix()
    regime = "unknown" if vix is None else ("choppy" if vix >= CHOPPY_VIX_THRESHOLD else "trending")
    _cache = {"regime": regime, "vix": vix}
    _cache_at = now
    return regime


def current_regime_detail() -> dict:
    """Same as current_regime() but also returns the raw VIX value, for the
    UI to show its work instead of just a label."""
    current_regime()  # ensure cache is populated/fresh
    return dict(_cache or {"regime": "unknown", "vix": None})
