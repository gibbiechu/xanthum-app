#!/usr/bin/env python3
"""
Trading strategies in pure Python — the equivalent of Pine Script strategies,
but runnable outside TradingView.

Pine Script only executes inside TradingView, so these are re-implementations
of the classic strategy archetypes you'd write there. Each strategy takes a
list of OHLCV bars and returns a signal per bar:

    +1  long entry
    -1  short entry
     0  no action

`backtest.py` turns those signals into trades with stops/targets and scores
them. Nothing here places live orders — these produce analysis and historical
performance only.

Bars format (oldest → newest):
    {"t": "2026-07-27", "o": .., "h": .., "l": .., "c": .., "v": ..}
"""
from __future__ import annotations


# ---------------------------------------------------------------------------
# Indicator primitives
# ---------------------------------------------------------------------------

def sma(vals: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(vals)
    if len(vals) < n:
        return out
    run = sum(vals[:n])
    out[n - 1] = run / n
    for i in range(n, len(vals)):
        run += vals[i] - vals[i - n]
        out[i] = run / n
    return out


def ema(vals: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(vals)
    if len(vals) < n:
        return out
    k = 2 / (n + 1)
    prev = sum(vals[:n]) / n
    out[n - 1] = prev
    for i in range(n, len(vals)):
        prev = vals[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def rsi(vals: list[float], n: int = 14) -> list[float | None]:
    """Wilder's RSI — same smoothing TradingView's ta.rsi() uses."""
    out: list[float | None] = [None] * len(vals)
    if len(vals) <= n:
        return out
    gains = [max(0.0, vals[i] - vals[i - 1]) for i in range(1, len(vals))]
    losses = [max(0.0, vals[i - 1] - vals[i]) for i in range(1, len(vals))]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    for i in range(n, len(vals)):
        if i > n:
            ag = (ag * (n - 1) + gains[i - 1]) / n
            al = (al * (n - 1) + losses[i - 1]) / n
        rs = ag / al if al else 100.0
        out[i] = 100 - 100 / (1 + rs)
    return out


def stdev(vals: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(vals)
    for i in range(n - 1, len(vals)):
        w = vals[i - n + 1:i + 1]
        m = sum(w) / n
        out[i] = (sum((x - m) ** 2 for x in w) / n) ** 0.5
    return out


def atr(bars: list[dict], n: int = 14) -> list[float | None]:
    """Average True Range — used for volatility-scaled stops."""
    out: list[float | None] = [None] * len(bars)
    if len(bars) < n + 1:
        return out
    trs = []
    for i in range(1, len(bars)):
        h, l, pc = bars[i]["h"], bars[i]["l"], bars[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    prev = sum(trs[:n]) / n
    out[n] = prev
    for i in range(n, len(trs)):
        prev = (prev * (n - 1) + trs[i]) / n
        out[i + 1] = prev
    return out


def macd(vals: list[float], fast: int = 12, slow: int = 26, sig: int = 9):
    ef, es = ema(vals, fast), ema(vals, slow)
    line = [None if (ef[i] is None or es[i] is None) else ef[i] - es[i]
            for i in range(len(vals))]
    clean = [v for v in line if v is not None]
    sl = ema(clean, sig)
    signal: list[float | None] = [None] * len(vals)
    off = len(line) - len(clean)
    for i, v in enumerate(sl):
        if v is not None:
            signal[off + i] = v
    hist = [None if (line[i] is None or signal[i] is None) else line[i] - signal[i]
            for i in range(len(vals))]
    return line, signal, hist


def _cross_up(a, b, i) -> bool:
    return (a[i] is not None and b[i] is not None and a[i - 1] is not None
            and b[i - 1] is not None and a[i - 1] <= b[i - 1] and a[i] > b[i])


def _cross_dn(a, b, i) -> bool:
    return (a[i] is not None and b[i] is not None and a[i - 1] is not None
            and b[i - 1] is not None and a[i - 1] >= b[i - 1] and a[i] < b[i])


# ---------------------------------------------------------------------------
# Strategies — each returns (signals, plot_series, description)
# ---------------------------------------------------------------------------

def strat_ma_cross(bars, fast=20, slow=50, **kw):
    """Golden/death cross. Long when fast SMA crosses above slow, short below.
    The classic trend-following strategy — good in trends, chops in ranges."""
    c = [b["c"] for b in bars]
    f, s = sma(c, fast), sma(c, slow)
    sig = [0] * len(bars)
    for i in range(1, len(bars)):
        if _cross_up(f, s, i):
            sig[i] = 1
        elif _cross_dn(f, s, i):
            sig[i] = -1
    return sig, {f"SMA{fast}": f, f"SMA{slow}": s}, \
        f"Long when SMA{fast} crosses above SMA{slow}; short on the reverse cross."


def strat_rsi_reversion(bars, period=14, os=30, ob=70, **kw):
    """Mean reversion. Buy when RSI exits oversold, sell when it exits
    overbought. Works in ranges, gets run over in strong trends."""
    c = [b["c"] for b in bars]
    r = rsi(c, period)
    sig = [0] * len(bars)
    for i in range(1, len(bars)):
        if r[i] is None or r[i - 1] is None:
            continue
        if r[i - 1] <= os < r[i]:
            sig[i] = 1
        elif r[i - 1] >= ob > r[i]:
            sig[i] = -1
    return sig, {f"RSI{period}": r}, \
        f"Long when RSI({period}) crosses back above {os}; short when it drops below {ob}."


def strat_bollinger_breakout(bars, period=20, mult=2.0, **kw):
    """Volatility breakout. Long on a close above the upper band, short below
    the lower band — trades expansion rather than reversion."""
    c = [b["c"] for b in bars]
    m, sd = sma(c, period), stdev(c, period)
    up = [None if (m[i] is None or sd[i] is None) else m[i] + mult * sd[i] for i in range(len(c))]
    lo = [None if (m[i] is None or sd[i] is None) else m[i] - mult * sd[i] for i in range(len(c))]
    sig = [0] * len(bars)
    for i in range(1, len(bars)):
        # Guard the PREVIOUS bar too — the first valid band value has a None
        # behind it, which otherwise blows up on the comparison.
        if up[i] is None or up[i - 1] is None or lo[i] is None or lo[i - 1] is None:
            continue
        if c[i - 1] <= up[i - 1] and c[i] > up[i]:
            sig[i] = 1
        elif c[i - 1] >= lo[i - 1] and c[i] < lo[i]:
            sig[i] = -1
    return sig, {"BB upper": up, "BB mid": m, "BB lower": lo}, \
        f"Long on a close above the upper Bollinger({period},{mult}); short below the lower."


def strat_macd_momentum(bars, fast=12, slow=26, sig_n=9, **kw):
    """Momentum. Long when MACD crosses above its signal line, short below."""
    c = [b["c"] for b in bars]
    line, signal, hist = macd(c, fast, slow, sig_n)
    out = [0] * len(bars)
    for i in range(1, len(bars)):
        if _cross_up(line, signal, i):
            out[i] = 1
        elif _cross_dn(line, signal, i):
            out[i] = -1
    return out, {"MACD": line, "Signal": signal}, \
        f"Long when MACD({fast},{slow}) crosses above its {sig_n}-period signal; short on the reverse."


def strat_supertrend(bars, period=10, mult=3.0, **kw):
    """Supertrend — ATR-banded trend follower. Flips direction when price
    closes through the trailing band. One of the most-used Pine strategies."""
    a = atr(bars, period)
    sig = [0] * len(bars)
    trend: list[int | None] = [None] * len(bars)
    up_band: list[float | None] = [None] * len(bars)
    dn_band: list[float | None] = [None] * len(bars)
    for i in range(len(bars)):
        if a[i] is None:
            continue
        hl2 = (bars[i]["h"] + bars[i]["l"]) / 2
        bu, bd = hl2 - mult * a[i], hl2 + mult * a[i]
        if i > 0 and up_band[i - 1] is not None:
            bu = max(bu, up_band[i - 1]) if bars[i - 1]["c"] > up_band[i - 1] else bu
            bd = min(bd, dn_band[i - 1]) if bars[i - 1]["c"] < dn_band[i - 1] else bd
        up_band[i], dn_band[i] = bu, bd
        prev = trend[i - 1] if i > 0 else None
        if prev is None:
            trend[i] = 1 if bars[i]["c"] > bd else -1
        elif prev == 1 and bars[i]["c"] < bu:
            trend[i] = -1
        elif prev == -1 and bars[i]["c"] > bd:
            trend[i] = 1
        else:
            trend[i] = prev
        if i > 0 and trend[i] != trend[i - 1] and trend[i - 1] is not None:
            sig[i] = 1 if trend[i] == 1 else -1
    return sig, {"Supertrend up": up_band, "Supertrend dn": dn_band}, \
        f"Flips long/short when price closes through the ATR({period})×{mult} trailing band."


def strat_trend_pullback(bars, trend_n=200, pull_n=20, rsi_n=14, **kw):
    """Trend + pullback: only long above the 200SMA when a short-term dip
    (RSI < 45) recovers. Filters out counter-trend trades — usually the
    highest-quality of these on daily bars."""
    c = [b["c"] for b in bars]
    t, p, r = sma(c, trend_n), sma(c, pull_n), rsi(c, rsi_n)
    sig = [0] * len(bars)
    for i in range(1, len(bars)):
        if None in (t[i], p[i], r[i], r[i - 1]):
            continue
        up = c[i] > t[i]
        if up and r[i - 1] < 45 <= r[i]:
            sig[i] = 1
        elif not up and r[i - 1] > 55 >= r[i]:
            sig[i] = -1
    return sig, {f"SMA{trend_n}": t, f"SMA{pull_n}": p}, \
        (f"Long only above the {trend_n}SMA, entering when RSI recovers through 45; "
         "mirrored for shorts below it.")


def strat_fib_retracement(bars, lookback=50, golden_lo=0.618, golden_hi=0.786, **kw):
    """Fibonacci retracement pullback — the "fib triangle" tool most retail
    platforms draw between a swing high and swing low. Finds the most recent
    swing high/low over `lookback` bars, figures out which came more
    recently (that sets the trend direction), then enters when price pulls
    back into the 61.8%-78.6% retracement zone (the "golden pocket") of that
    swing and closes back through the 61.8% level — the classic pullback-
    entry a fib retracement is used for, not just a level to eyeball."""
    n = len(bars)
    highs = [b["h"] for b in bars]
    lows = [b["l"] for b in bars]
    closes = [b["c"] for b in bars]
    sig = [0] * n

    for i in range(lookback, n):
        window_hi = highs[i - lookback:i]
        window_lo = lows[i - lookback:i]
        swing_hi, swing_lo = max(window_hi), min(window_lo)
        hi_idx = window_hi.index(swing_hi)
        lo_idx = window_lo.index(swing_lo)
        span = swing_hi - swing_lo
        if span <= 0:
            continue

        uptrend = hi_idx > lo_idx  # the high printed AFTER the low -> swing is up
        if uptrend:
            # retracement measured DOWN from the high
            lvl_618 = swing_hi - golden_lo * span
            lvl_786 = swing_hi - golden_hi * span
            in_pocket = lvl_786 <= lows[i] <= lvl_618 or lvl_786 <= closes[i - 1] <= lvl_618
            if in_pocket and closes[i - 1] < lvl_618 <= closes[i]:
                sig[i] = 1
        else:
            # retracement measured UP from the low
            lvl_618 = swing_lo + golden_lo * span
            lvl_786 = swing_lo + golden_hi * span
            in_pocket = lvl_618 <= highs[i] <= lvl_786 or lvl_618 <= closes[i - 1] <= lvl_786
            if in_pocket and closes[i - 1] > lvl_618 >= closes[i]:
                sig[i] = -1

    return sig, {}, (
        f"Finds the swing high/low over the last {lookback} bars, then longs when price "
        f"pulls back into the {golden_lo*100:.1f}%-{golden_hi*100:.1f}% Fibonacci retracement "
        "(the \"golden pocket\") of an up-swing and closes back through the 61.8% level; "
        "mirrored for down-swings."
    )


def strat_liquidity_sweep(bars, lookback=20, **kw):
    """Liquidity sweep (a.k.a. stop hunt / SMC "sweep of highs/lows"). Retail
    stops tend to cluster just past a recent swing high/low. This looks for
    a bar that pokes ABOVE the prior `lookback`-bar high (sweeping the stops
    resting there) and then CLOSES back below it in the same bar — the
    rejection that signals the sweep was a trap, not a real breakout — and
    shorts it. Mirrored for a sweep below the prior low, which longs.
    Deliberately reactive/same-bar (unlike the other strategies' next-bar
    crosses) because a sweep is defined by intrabar wick behaviour, not a
    close-over-close cross — backtest.py still fills the actual trade on the
    NEXT bar's open, so there's no lookahead bias in the result."""
    n = len(bars)
    highs = [b["h"] for b in bars]
    lows = [b["l"] for b in bars]
    closes = [b["c"] for b in bars]
    sig = [0] * n

    for i in range(lookback, n):
        prior_hi = max(highs[i - lookback:i])
        prior_lo = min(lows[i - lookback:i])

        swept_high = highs[i] > prior_hi and closes[i] < prior_hi
        swept_low = lows[i] < prior_lo and closes[i] > prior_lo

        if swept_high and not swept_low:
            sig[i] = -1  # stop hunt above the highs -> fade it short
        elif swept_low and not swept_high:
            sig[i] = 1   # stop hunt below the lows -> fade it long

    return sig, {}, (
        f"Shorts when a bar pokes above the prior {lookback}-bar high then closes back "
        "below it (a swept-and-rejected liquidity grab above resistance); longs the "
        "mirror image below support. A classic \"stop hunt\" / smart-money-concepts read."
    )


def strat_52w_high(bars, lookback=252, band_pct=5.0, **kw):
    """52-Week High Effect (George & Hwang, 2004 — SSRN 1787378, Sharpe 0.153
    / 19% vol in the source study). The paper's finding: stocks trading near
    their 52-week high tend to keep outperforming — the market underreacts to
    good news that pushes a stock to a new high, so the drift continues.
    Longs when price is within `band_pct`% of its trailing `lookback`-bar
    (default ~252 trading days = 1 year) high; exits/avoids once price has
    fallen band_pct% below that high, since the "near the high" edge the
    paper documents no longer applies."""
    n = len(bars)
    closes = [b["c"] for b in bars]
    sig = [0] * n
    for i in range(lookback, n):
        hi_52w = max(closes[i - lookback:i + 1])
        dist_pct = (hi_52w - closes[i]) / hi_52w * 100 if hi_52w else 100
        was_near = False
        if i > lookback:
            prev_hi = max(closes[i - 1 - lookback:i])
            was_near = prev_hi and (prev_hi - closes[i - 1]) / prev_hi * 100 <= band_pct
        now_near = dist_pct <= band_pct
        if now_near and not was_near:
            sig[i] = 1
        elif not now_near and was_near:
            sig[i] = -1  # drifted away from the high -> the edge is gone, flatten
    return sig, {}, (
        f"George & Hwang (2004): stocks within {band_pct}% of their trailing "
        f"{lookback}-bar high tend to keep drifting up — the market underreacts to "
        "the good news behind a new high. Longs on entry into that zone, flattens on exit."
    )


def strat_time_series_momentum(bars, lookback=252, **kw):
    """Time Series Momentum (Moskowitz, Ooi & Pedersen, 2012 — the paper
    behind the AQR-style trend strategy; Sharpe 0.576 in the source study,
    the single best risk-adjusted result in the whole awesome-systematic-
    trading strategy list). Rule: go long if the trailing `lookback`-bar
    (default ~12 months) return is positive, short if negative — plain
    absolute momentum, re-evaluated every bar. Unlike cross-sectional
    momentum (which needs to rank many stocks against each other), this
    version only needs one instrument's own price history, so it works
    cleanly on a single ticker."""
    n = len(bars)
    closes = [b["c"] for b in bars]
    sig = [0] * n
    for i in range(lookback, n):
        past_ret = (closes[i] - closes[i - lookback]) / closes[i - lookback] if closes[i - lookback] else 0
        prev_ret = (closes[i - 1] - closes[i - 1 - lookback]) / closes[i - 1 - lookback] if closes[i - 1 - lookback] else 0
        was_up, now_up = prev_ret > 0, past_ret > 0
        if now_up and not was_up:
            sig[i] = 1
        elif not now_up and was_up:
            sig[i] = -1
    return sig, {}, (
        f"Moskowitz/Ooi/Pedersen (2012): if the trailing {lookback}-bar (~12mo) return is "
        "positive, stay long; if negative, go short. Pure absolute momentum on this one "
        "instrument's own history — no cross-sectional ranking needed."
    )


def strat_short_term_reversal(bars, lookback=5, thresh_pct=8.0, **kw):
    """Short-Term Reversal Effect (Jegadeesh & Titman lineage; e.g. SSRN
    1605049 in the strategy list, Sharpe 0.816 in the source study). The
    academic version ranks stocks by their worst/best week and goes long the
    losers, short the winners, rebalanced weekly across the whole market.
    Adapted here to one instrument: after a sharp `lookback`-bar move beyond
    `thresh_pct`%, bet on a snapback the other way — a real, different
    mechanism from the RSI mean-reversion strategy already in this file
    (RSI reacts to an oscillator level; this reacts to the raw magnitude of
    a recent price move)."""
    n = len(bars)
    closes = [b["c"] for b in bars]
    sig = [0] * n
    for i in range(lookback, n):
        move_pct = (closes[i] - closes[i - lookback]) / closes[i - lookback] * 100 if closes[i - lookback] else 0
        if move_pct <= -thresh_pct:
            sig[i] = 1   # sharp drop -> bet on a bounce
        elif move_pct >= thresh_pct:
            sig[i] = -1  # sharp spike -> bet on a pullback
    return sig, {}, (
        f"After a >{thresh_pct}% move in {lookback} bars, bets on a snapback the other way — "
        "the short-term-reversal anomaly: sharp recent moves tend to partially revert. "
        "Different trigger than RSI mean-reversion (raw price magnitude, not an oscillator level)."
    )


STRATEGIES = {
    "ma_cross": ("Moving Average Cross", strat_ma_cross),
    "rsi_reversion": ("RSI Mean Reversion", strat_rsi_reversion),
    "bollinger_breakout": ("Bollinger Breakout", strat_bollinger_breakout),
    "macd_momentum": ("MACD Momentum", strat_macd_momentum),
    "supertrend": ("Supertrend (ATR)", strat_supertrend),
    "trend_pullback": ("Trend + Pullback", strat_trend_pullback),
    "fib_retracement": ("Fibonacci Retracement", strat_fib_retracement),
    "liquidity_sweep": ("Liquidity Sweep", strat_liquidity_sweep),
    "52w_high": ("52-Week High Effect", strat_52w_high),
    "time_series_momentum": ("Time Series Momentum (12mo)", strat_time_series_momentum),
    "short_term_reversal": ("Short-Term Reversal", strat_short_term_reversal),
}


def list_strategies() -> list[dict]:
    return [{"id": k, "name": v[0]} for k, v in STRATEGIES.items()]


def run_strategy(strategy_id: str, bars: list[dict], **params):
    entry = STRATEGIES.get(strategy_id)
    if not entry:
        raise ValueError(f"Unknown strategy '{strategy_id}'")
    name, fn = entry
    signals, plots, desc = fn(bars, **params)
    return {"id": strategy_id, "name": name, "signals": signals,
            "plots": plots, "description": desc}


# ---------------------------------------------------------------------------
# Volume profile
# ---------------------------------------------------------------------------

def volume_profile(bars: list[dict], bins: int = 40, value_area: float = 0.70) -> dict:
    """Volume-by-price histogram.

    POC  Point of Control — the price level with the most traded volume
    VAH  Value Area High  — top of the band containing `value_area` of volume
    VAL  Value Area Low   — bottom of that band
    HVN/LVN  high/low volume nodes — shelves price tends to stall at vs slip through

    Volume is spread evenly across each bar's high-low range, which is the
    standard approximation when you don't have tick data.
    """
    bars = [b for b in bars if b.get("v")]
    if not bars:
        return {"error": "No volume data available for this symbol."}

    lo = min(b["l"] for b in bars)
    hi = max(b["h"] for b in bars)
    if hi <= lo:
        return {"error": "Degenerate price range."}

    step = (hi - lo) / bins
    hist = [0.0] * bins

    for b in bars:
        b_lo, b_hi, vol = b["l"], b["h"], float(b["v"])
        if b_hi <= b_lo:
            idx = min(bins - 1, max(0, int((b_lo - lo) / step)))
            hist[idx] += vol
            continue
        first = max(0, int((b_lo - lo) / step))
        last = min(bins - 1, int((b_hi - lo) / step))
        span = last - first + 1
        share = vol / span
        for i in range(first, last + 1):
            hist[i] += share

    total = sum(hist)
    if total <= 0:
        return {"error": "No volume to profile."}

    poc_idx = max(range(bins), key=lambda i: hist[i])
    # Grow outward from the POC until we've captured `value_area` of volume.
    lo_i = hi_i = poc_idx
    acc = hist[poc_idx]
    while acc < total * value_area and (lo_i > 0 or hi_i < bins - 1):
        down = hist[lo_i - 1] if lo_i > 0 else -1
        up = hist[hi_i + 1] if hi_i < bins - 1 else -1
        if up >= down:
            hi_i += 1
            acc += hist[hi_i]
        else:
            lo_i -= 1
            acc += hist[lo_i]

    price_at = lambda i: round(lo + step * (i + 0.5), 2)  # noqa: E731
    avg = total / bins
    levels = [{"price": price_at(i), "volume": round(hist[i], 2),
               "pct": round(hist[i] / total * 100, 2)} for i in range(bins)]

    return {
        "levels": levels,
        "poc": price_at(poc_idx),
        "vah": price_at(hi_i),
        "val": price_at(lo_i),
        "value_area_pct": round(acc / total * 100, 1),
        "hvn": [price_at(i) for i in range(bins) if hist[i] > avg * 1.5],
        "lvn": [price_at(i) for i in range(bins) if 0 < hist[i] < avg * 0.4],
        "bin_size": round(step, 4),
        "total_volume": round(total, 2),
        "price_low": round(lo, 2),
        "price_high": round(hi, 2),
    }
