#!/usr/bin/env python3
"""
ATLAS Trading Agent — master entrypoint.

    python run.py           → morning scan, full signal cards, top 5
    python run.py journal   → open trade journal menu
    python run.py check     → quick position check only
    python run.py report    → performance summary only
    python run.py --dry-run → morning scan with mock data, no live fetches

This system never executes trades. All buys and sells are done manually by
you in MooMoo. This system only suggests, tracks, and logs.
"""
from __future__ import annotations

import sslfix  # noqa: F401  — must be first: fixes macOS SSL cert verification

import os
import sys
import time
from datetime import datetime
from pathlib import Path

from atlas_bridge import get_stock_data, atlas_health_check
from scanner import run_scan, score_candidate
from intel import get_intel, format_intel_block
from signal_engine import analyze_full, finalize_with_claude
import journal as journal_mod
import dashboard
import hermes_bridge

ROOT = Path(__file__).parent
SIGNALS_LOG = ROOT / "signals_log.md"

DISCLAIMER = "⚠ Analysis only — not financial advice. Equities and options carry substantial risk of loss."


def _rr(entry: float, stop: float, target: float) -> float | None:
    risk = abs(entry - stop)
    if risk == 0:
        return None
    return round(abs(target - entry) / risk, 2)


def _volatility_stop_pct(closes: list[float], lookback: int = 14,
                         floor_pct: float = 0.02, cap_pct: float = 0.08,
                         mult: float = 2.5) -> float:
    """Close-to-close realized-volatility stop distance, added 2026-09-05,
    replacing the old flat 4%/5%/10% used for EVERY stock regardless of how
    much it actually moves day to day. A flat % stop is the same distance
    whether the stock barely moves or swings hard — too tight for a
    volatile name (stopped out on ordinary noise — the "closes too early"
    complaint) and too loose for a calm one (rides a much bigger loss before
    it ever triggers — the "closes too late" complaint). This mirrors the
    ATR-based stop already used on the Gold/Crypto page (bias_read/Kronos);
    adapted to close-only data here since intraday high/low bars aren't
    fetched for stocks (only daily closes are) — daily-return standard
    deviation over the last `lookback` days is the standard proxy for ATR
    when only closes are available. Clamped to [floor_pct, cap_pct] so a
    dead-quiet stock still gets a meaningful stop and a meme-stock-level
    mover doesn't blow out to something unreasonable.
    """
    if not closes or len(closes) < lookback + 1:
        return 0.04  # not enough history yet — fall back to the old flat rate
    window = closes[-(lookback + 1):]
    rets = [(window[i] - window[i - 1]) / window[i - 1]
            for i in range(1, len(window)) if window[i - 1]]
    if not rets:
        return 0.04
    mean = sum(rets) / len(rets)
    daily_vol = (sum((r - mean) ** 2 for r in rets) / len(rets)) ** 0.5
    return max(floor_pct, min(cap_pct, daily_vol * mult))


def _graded_conviction(direction: str, price: float, sma: dict, rsi: dict, series: list,
                       vol_pct: float) -> tuple[int, list[str]]:
    """Graded pre-debate conviction, added 2026-09-27 — replaces the old
    binary 6-or-3. The old score meant every qualifying chart read was
    exactly 6, so after the debate a card could only ever be 8 (agreed) or
    ≤5 (disagreed): nothing in between, no real ranking, and on most days
    nothing cleared the bar. Now each setup starts at 5 and earns or loses
    points for things that measurably separate strong trends from weak
    ones. Capped at 7 so the AI debate still decides whether it reaches 8+
    (CLAUDE.md: ≥8 needs trend + momentum + debate agreement). Returns the
    score and the plain-English reasons for each point, shown on the card."""
    s, why = 5.0, []
    sign = 1 if direction == "LONG" else -1
    sma10, sma50, sma200 = sma.get("SMA10"), sma.get("SMA50"), sma.get("SMA200")
    d_rsi = rsi.get("Daily")
    if sma200:
        if sign * (price - sma200) > 0:
            s += 1; why.append(f"+1 price on the right side of the 200-day average (${sma200})")
        else:
            s -= 1; why.append(f"−1 fighting the long-term trend (200-day average ${sma200})")
    if sma50 and sma200 and sign * (sma50 - sma200) > 0:
        s += 0.5; why.append("+½ 50-day above the 200-day (long-term trend agrees)")
    # Multi-timeframe momentum agreement (4H / 1H RSI on the same side of 50).
    mtf = [rsi.get(k) for k in ("4H", "1H") if rsi.get(k) is not None]
    if mtf:
        agree = sum(1 for v in mtf if sign * (v - 50) > 0)
        if agree == len(mtf):
            s += 1; why.append("+1 4H and 1H momentum agree with the daily")
        elif agree == 0:
            s -= 1; why.append("−1 shorter timeframes (4H/1H) are pointing the other way")
    # Stretched vs. a pullback entry: buying right after a big run is worse
    # than buying a pullback toward the 10-day average.
    if sma10 and vol_pct:
        stretch = sign * (price - sma10) / price
        if stretch > 2 * vol_pct:
            s -= 1; why.append("−1 price already stretched far from its 10-day average (chasing)")
        elif stretch < 0.5 * vol_pct:
            s += 0.5; why.append("+½ entry close to the 10-day average (pullback, not a chase)")
    if d_rsi is not None:
        if (direction == "LONG" and d_rsi > 66) or (direction == "SHORT" and d_rsi < 34):
            s -= 0.5; why.append(f"−½ daily RSI {d_rsi} is near the extreme")
    # Fresh 20-day breakout in the trade's direction.
    closes = [c for c in (series or []) if c]
    if len(closes) >= 21:
        prior = closes[-21:-1]
        if direction == "LONG" and price >= max(prior):
            s += 1; why.append("+1 new 20-day high (breakout)")
        if direction == "SHORT" and price <= min(prior):
            s += 1; why.append("+1 new 20-day low (breakdown)")
    return int(max(4, min(7, round(s)))), why


def _forming_setup(price: float, sma: dict, rsi: dict, series: list, vol_pct: float) -> dict | None:
    """'Setups forming' tier, added 2026-09-27: for a NO TRADE chart, is it
    exactly ONE condition away from a LONG? If so, return the precise
    trigger to watch for, so there's a real watchlist every day even when
    nothing is a buy yet. Never a buy signal itself."""
    sma10, sma50, sma200 = sma.get("SMA10"), sma.get("SMA50"), sma.get("SMA200")
    d_rsi = rsi.get("Daily")
    if not (price and sma10 and sma50 and d_rsi):
        return None
    uptrend = sma10 > sma50 and price > sma10
    if uptrend and d_rsi > 70:
        entry = round(sma10 * 1.005, 2)
        return {"direction": "LONG", "kind": "wait_pullback",
                "trigger": f"Strong uptrend but overbought (RSI {d_rsi}). Buy zone: a pullback toward the "
                           f"10-day average ≈ ${entry} with RSI cooling below 65.",
                "level": entry}
    if uptrend and 40 <= d_rsi < 45:
        closes = [c for c in (series or []) if c]
        hi5 = round(max(closes[-6:-1]), 2) if len(closes) >= 6 else round(price * 1.02, 2)
        return {"direction": "LONG", "kind": "momentum_turn",
                "trigger": f"Uptrend intact but momentum is soft (RSI {d_rsi}). Becomes a buy if it closes "
                           f"above the recent 5-day high ${hi5} with RSI back over 45.",
                "level": hi5}
    if sma10 < sma50 and (sma50 - sma10) / sma50 < 0.01 and price > sma50 and (not sma200 or price > sma200):
        return {"direction": "LONG", "kind": "golden_cross",
                "trigger": f"10-day average (${sma10}) is within 1% of crossing above the 50-day (${sma50}) "
                           f"with price already above both. Becomes a buy once the 10-day closes above the 50-day.",
                "level": round(sma50, 2)}
    if price < sma10 and price > sma50 and sma10 > sma50 and 45 <= d_rsi <= 60:
        return {"direction": "LONG", "kind": "reclaim",
                "trigger": f"Uptrend dipped just under its 10-day average (${sma10}). Becomes a buy on a close "
                           f"back above ${sma10}.",
                "level": round(sma10, 2)}
    return None



_BO_CACHE: dict = {}
_HIST: dict = {}


def _hist_1y(k: str):
    """One shared 1-year daily history per ticker per hour (breakout_check + tested_setup_check both need it —
    fetching it twice doubled the Yahoo calls per scan)."""
    import time as _t
    c = _HIST.get(k)
    if c and _t.time() - c[0] < 3600:
        return c[1]
    import yfinance as yf
    h = yf.Ticker(k).history(period="1y", auto_adjust=True).dropna(subset=["Close"])
    _HIST[k] = (_t.time(), h)
    return h


def breakout_check(ticker: str, price: float | None) -> dict:
    """2026-10-03 swing-setup test (swing_setups_result.json, 140 stocks, Jul 2021 -> Oct 2026, next-open fills,
    stop-first, costs, top-5/day by RS): a VOLUME-CONFIRMED 20-day breakout in an uptrend was the best swing entry —
    +0.25R/trade, PF 1.43, 8/11 half-years positive (current trend rule +0.11R, pullback-to-20d +0.09R, RSI(2) dip
    +0.07R, tight flag -0.01R). The volume filter is what makes it work: same breakout without it +0.13R.
    Rule: close > prior 20-day high, today's volume >= 1.5x its 20-day average, price > 200-day, 50-day > 200-day."""
    import time as _t
    k = ticker.upper()
    c = _BO_CACHE.get(k)
    if c and _t.time() - c[0] < 3600:
        return c[1]
    out = {"breakout": False}
    try:
        h = _hist_1y(k)
        if h is not None and 30 <= len(h) < 210:
            # IPO mode (2026-10-05 CBRS: listed May 14, only 99 days → never eligible): breakout above the prior
            # 20-day high on ≥1.5x volume, above its 50-day (or above its first-day close if <50 days), liquid.
            px = float(price or h["Close"].iloc[-1])
            hi20 = float(h["High"].iloc[-21:-1].max())
            vr = float(h["Volume"].iloc[-1] / max(1.0, h["Volume"].iloc[-21:-1].mean()))
            base = float(h["Close"].tail(50).mean()) if len(h) >= 50 else float(h["Close"].iloc[0])
            dv = float((h["Close"] * h["Volume"]).iloc[-21:-1].mean())
            min_dv = float(os.environ.get("BREAKOUT_MIN_DOLLAR_VOL", "20000000"))
            out = {"breakout": px > hi20 and vr >= 1.5 and px > base and dv >= min_dv, "ipo_mode": True,
                   "days_listed": len(h), "hi20": round(hi20, 2), "vol_ratio": round(vr, 2), "sma200": None,
                   "base": round(base, 2), "dollar_vol": round(dv), "thin": dv < min_dv}
        elif h is not None and len(h) >= 210:
            px = float(price or h["Close"].iloc[-1])
            hi20 = float(h["High"].iloc[-21:-1].max())
            vr = float(h["Volume"].iloc[-1] / max(1.0, h["Volume"].iloc[-21:-1].mean()))
            s50, s200 = float(h["Close"].tail(50).mean()), float(h["Close"].tail(200).mean())
            dv = float((h["Close"] * h["Volume"]).iloc[-21:-1].mean())          # avg $ traded per day
            min_dv = float(os.environ.get("BREAKOUT_MIN_DOLLAR_VOL", "20000000"))
            out = {"breakout": px > hi20 and vr >= 1.5 and px > s200 and s50 > s200 and dv >= min_dv,
                   "hi20": round(hi20, 2), "vol_ratio": round(vr, 2), "sma200": round(s200, 2),
                   "dollar_vol": round(dv), "thin": dv < min_dv}
            # 2026-10-05 GXPT: a $139M ETF trading ~$0.9M/day — "2.2x volume" was 51k shares, not a real breakout.
    except Exception as e:
        out["error"] = repr(e)
    _BO_CACHE[k] = (_t.time(), out)
    return out

_TS_CACHE: dict = {}
_SPY_CACHE: dict = {}


def _spy_ctx() -> dict:
    import time as _t
    c = _SPY_CACHE.get("x")
    if c and _t.time() - c[0] < 3600:
        return c[1]
    out = {}
    try:
        import yfinance as yf
        s = yf.Ticker("SPY").history(period="1y", auto_adjust=True)["Close"].dropna()
        out = {"r5": float(s.iloc[-1] / s.iloc[-6] - 1), "r60": float(s.iloc[-1] / s.iloc[-61] - 1)}
    except Exception:
        pass
    _SPY_CACHE["x"] = (_t.time(), out)
    return out


def tested_setup_check(ticker: str, price: float | None) -> dict:
    """2026-10-18 swing refinement (research/us_swing_refine_20261018.py, 976 largest US stocks 2016→2026, next-open fill,
    0.2% cost, edge vs same-month liquid baseline). The Morning Scan's own trend/breakout rules showed NO edge on this
    universe (10-13 search); these two did, every year or nearly:
      LEADER DIP : RSI(2) < 10, price > 200d, 50d > 200d, the stock beat SPY by >= 10% over 60 days, and the whole market
                   pulled back (SPY 5d < -1%) → hold 10 sessions. OOS 2022→ 4,097 trades, +1.14%/trade, edge +1.47% (±0.78)
                   vs the average stock, 56% win, positive in 11/11 years.
      SHOCK      : close >= +8% on >= 2x 20-day volume → hold 20 sessions. OOS 3,033 trades, +2.64%/trade, edge +1.16 (±0.99).
    US only (Bursa tested separately — these failed there)."""
    import time as _t
    k = ticker.upper()
    if k.endswith((".KL", ".HK")) or os.environ.get("TESTED_SETUPS", "1") == "0":
        return {"setup": None}
    c = _TS_CACHE.get(k)
    if c and _t.time() - c[0] < 3600:
        return c[1]
    out = {"setup": None}
    try:
        h = _hist_1y(k)
        if h is not None and len(h) >= 210:
            C, V = h["Close"], h["Volume"]
            px = float(price or C.iloc[-1])
            dv = float((C * V).iloc[-21:-1].median())
            if px >= 5 and dv >= 20e6:
                v20 = float(V.iloc[-21:-1].mean())
                r1 = float(C.iloc[-1] / C.iloc[-2] - 1)
                s50, s200 = float(C.tail(50).mean()), float(C.tail(200).mean())
                d = C.diff()
                g = d.clip(lower=0).ewm(alpha=0.5, adjust=False).mean()
                l = (-d.clip(upper=0)).ewm(alpha=0.5, adjust=False).mean()
                rsi2 = float((100 - 100 / (1 + g / l.replace(0, float("nan")))).iloc[-1])
                spy = _spy_ctx()
                rs60 = (float(C.iloc[-1] / C.iloc[-61] - 1) - spy["r60"]) if spy.get("r60") is not None else None
                import etf_universe
                if etf_universe.is_etf(k):
                    # 2026-10-18 ETF test: only the market-pullback DIP passed for ETFs (shock/breakout/momentum did not)
                    if rsi2 < 10 and px > s200 and s50 > s200 and spy.get("r5") is not None and spy["r5"] < -0.01:
                        lead = rs60 is not None and rs60 >= 0.05
                        out = {"setup": "etf_dip", "hold_days": 10, "rsi2": round(rsi2, 1),
                               "rs60": round(rs60 * 100, 1) if rs60 is not None else None, "spy5": round(spy["r5"] * 100, 1),
                               "base_rate": ("tested 2022→ (ETFs): leader ETF dip beat the average ETF by +1.13% in 10 days, 55% win"
                                             if lead else "tested 2022→ (ETFs): ETF dip while the market pulled back beat the average ETF by +0.66% in 10 days, 55% win")}
                elif os.environ.get("POWER_SETUPS", "1") != "0" and (_pw := __import__("power_setup").check(C, V)):
                    import power_setup
                    out = {"setup": "power", "hold_days": power_setup.HOLD_SESSIONS, "power_kind": _pw["kind"],
                           "power_label": power_setup.LABEL[_pw["kind"]], "power_why": _pw["why"],
                           "base_rate": power_setup.BASE_RATE}
                elif r1 >= 0.08 and V.iloc[-1] >= 2 * v20:
                    out = {"setup": "shock", "hold_days": 20, "chg": round(r1 * 100, 1), "vol_x": round(float(V.iloc[-1] / v20), 1),
                           "base_rate": "tested 2022→: +2.64% per trade, beat the average stock by +1.16% over 20 days, 56% win"}
                elif (rsi2 < 10 and px > s200 and s50 > s200 and rs60 is not None and rs60 >= 0.10
                      and spy.get("r5") is not None and spy["r5"] < -0.01):
                    out = {"setup": "leader_dip", "hold_days": 10, "rsi2": round(rsi2, 1), "rs60": round(rs60 * 100, 1),
                           "spy5": round(spy["r5"] * 100, 1),
                           "base_rate": "tested 2022→: +1.14% per trade in 10 days, beat the average stock by +1.47%, 56% win, 11/11 years positive"}
    except Exception as e:
        out["error"] = repr(e)
    _TS_CACHE[k] = (_t.time(), out)
    return out


def build_signal_card(ticker: str, chart: dict, dry_run: bool) -> dict:
    """Builds a NO-TRADE-by-default technical read from chart data. This is a
    conservative, rules-based first pass; `python signal_engine.py <TICKER>`
    layers the TradingAgents fundamentals/sentiment/news debate on top for
    the real synthesis Claude does in chat."""
    price = chart.get("price")
    sma = chart.get("sma", {})
    rsi = chart.get("rsi", {})

    if price is None:
        return {
            "ticker": ticker, "signal": "NO TRADE", "conviction": 0,
            "reason": "No chart data available.", "rr_t1": 0,
        }

    sma10, sma50 = sma.get("SMA10"), sma.get("SMA50")
    daily_rsi = rsi.get("Daily")

    trend_up = sma10 is not None and sma50 is not None and sma10 > sma50 and price > sma10
    trend_down = sma10 is not None and sma50 is not None and sma10 < sma50 and price < sma10

    # Structured trend/momentum reads, added 2026-09-13 for the card UI's
    # dedicated trend/momentum boxes — same underlying numbers the reason
    # string already uses, just split out so the frontend doesn't have to
    # parse free text to show them in their own box.
    # 2026-09-17: rewritten from terse shorthand ("Price $X above SMA10 ($Y),
    # SMA10 above SMA50 ($Z)") into full, precise sentences, per direct
    # feedback that the card text reads like "short form english... hard to
    # understand". Same real numbers, same underlying comparison — only the
    # writing changed, nothing here was previously invented and nothing is
    # invented now.
    if trend_up:
        trend_read = {"label": "Uptrend",
            "detail": (f"The price (${price}) is trading above its 10-day average (${sma10}), and that "
                       f"10-day average is itself above the 50-day average (${sma50}) — a clean, aligned "
                       f"uptrend structure across both timeframes.")}
    elif trend_down:
        trend_read = {"label": "Downtrend",
            "detail": (f"The price (${price}) is trading below its 10-day average (${sma10}), and that "
                       f"10-day average is itself below the 50-day average (${sma50}) — a clean, aligned "
                       f"downtrend structure across both timeframes.")}
    elif sma10 is not None and sma50 is not None:
        trend_read = {"label": "Sideways / mixed",
            "detail": (f"The price (${price}) sits between its 10-day average (${sma10}) and 50-day "
                       f"average (${sma50}) without lining up cleanly in either direction, so there is "
                       f"no clear trend to lean on right now.")}
    else:
        trend_read = {"label": "Unavailable",
            "detail": "There isn't enough moving-average history on this chart yet to read a trend."}

    if daily_rsi is None:
        momentum_read = {"label": "Unavailable", "detail": "There isn't a daily RSI reading available on this chart yet."}
    elif daily_rsi >= 70:
        momentum_read = {"label": "Overbought",
            "detail": (f"The daily RSI reads {daily_rsi}, which is in overbought territory — the stock "
                       f"has moved up quickly enough that a short-term pullback is a real risk.")}
    elif daily_rsi >= 55:
        momentum_read = {"label": "Bullish",
            "detail": f"The daily RSI reads {daily_rsi}, showing healthy upside momentum without being overbought."}
    elif daily_rsi <= 30:
        momentum_read = {"label": "Oversold",
            "detail": (f"The daily RSI reads {daily_rsi}, which is in oversold territory — the stock "
                       f"has dropped quickly enough that a short-term bounce is a real risk.")}
    elif daily_rsi <= 45:
        momentum_read = {"label": "Bearish",
            "detail": f"The daily RSI reads {daily_rsi}, showing soft downside momentum without being oversold."}
    else:
        momentum_read = {"label": "Neutral",
            "detail": f"The daily RSI reads {daily_rsi}, which doesn't lean clearly bullish or bearish right now."}

    # Technicals gauge, added 2026-09-14 — a single combined read for the
    # dial widget on the signal card, requested after being shown a
    # TradingView-style "Technicals" gauge screenshot. This is deliberately
    # NOT a claim to reproduce TradingView's own (proprietary, ~26-indicator)
    # algorithm — it's XANTHUM's own simple, inspectable combination of the
    # trend_read and momentum_read already computed above (same SMA10/50 +
    # Daily RSI this card's reason string already cites), just expressed as
    # one -3..+3 score for the needle instead of two separate text labels.
    _trend_score = {"Uptrend": 2, "Downtrend": -2}.get(trend_read["label"], 0)
    _momentum_score = {"Overbought": 1, "Bullish": 1, "Oversold": -1, "Bearish": -1}.get(momentum_read["label"], 0)
    _gauge_score = _trend_score + _momentum_score
    if _gauge_score <= -2:
        _gauge_verdict = "Strong sell"
    elif _gauge_score == -1:
        _gauge_verdict = "Sell"
    elif _gauge_score == 0:
        _gauge_verdict = "Neutral"
    elif _gauge_score == 1:
        _gauge_verdict = "Buy"
    else:
        _gauge_verdict = "Strong buy"
    technicals_gauge = {"score": _gauge_score, "min": -3, "max": 3, "verdict": _gauge_verdict}

    # Volatility-scaled stop distance (see _volatility_stop_pct above), used
    # for BOTH directions instead of a flat 4%. Targets are set at 1.5x and
    # 3x that same distance — not the old arbitrary 5%/10% — so the R:R on
    # T1 is exactly at the project's own 1.5 minimum by construction, not by
    # coincidence, and T2 is a genuine 2x stretch past T1 either way.
    # Walk-forward tuned settings (walkforward.py → scan_tuning.json,
    # 2026-09-29). Only adopted because they beat the old rules on 2 years of
    # data the settings were never fitted on. Old rules: −0.05R/trade.
    try:
        import walkforward
        tune = walkforward.tuning()
    except Exception:
        tune = {"stop_mult": 2.5, "target_r": 1.5, "need_200": 0, "no_chase": 0, "shorts": 1}
    # 2026-10-07 owner: "shut the rule" — MRVL/VST/CEG/AAOI/ASTS all flew while the 200-day / no-chase gates said no.
    # CHART_RULES=0 turns those two gates off (stop/target sizing stays). Backtests said they help on average; owner decides.
    if __import__("controls").get("CHART_RULES", "1") == "0":
        tune = {**tune, "need_200": 0, "no_chase": 0}
    try:
        import auto_tune
        vol_mult = auto_tune.get_vol_stop_mult()
    except Exception:
        vol_mult = 2.5
    if tune.get("stop_mult"):
        vol_mult = tune["stop_mult"]
    tgt_r = tune.get("target_r") or 1.5
    vol_pct = _volatility_stop_pct(chart.get("series") or [], mult=vol_mult)
    _ser = [x for x in (chart.get("series") or []) if isinstance(x, (int, float))]
    _sma200 = sma.get("SMA200")
    _last_move = (_ser[-1] / _ser[-2] - 1) if len(_ser) >= 2 and _ser[-2] else 0.0
    _daily_vol = vol_pct / vol_mult if vol_mult else 0.02
    _tuned_block = None

    # 2026-09-17: reason strings rewritten into full, precise sentences —
    # same reasoning and same real numbers as before, just written the way
    # you'd explain it to someone out loud instead of as clipped shorthand.
    if trend_up and daily_rsi and 45 <= daily_rsi <= 70 and tune.get("need_200") and _sma200 and price <= _sma200:
        _tuned_block = (f"a LONG setup on the short-term trend, but the price (${price}) is below its 200-day "
                        f"average (${_sma200}) — in the 2-year test these lost money, so it's skipped")
    elif trend_up and daily_rsi and 45 <= daily_rsi <= 70 and tune.get("no_chase") and _last_move > 2.5 * _daily_vol:
        _tuned_block = (f"a LONG setup, but the last day already moved {_last_move*100:+.1f}% (over 2.5× a normal "
                        f"day) — chasing; wait for a pullback")
    elif trend_down and daily_rsi and 30 <= daily_rsi <= 55 and not tune.get("shorts", 1):
        _tuned_block = ("a SHORT setup, but short setups lost money in the 2-year walk-forward test, "
                        "so the scan no longer issues them")
    # Volume-confirmed breakout = best tested swing entry (see breakout_check). It is taken even when the RSI is
    # above the 45-70 band (up to 80) or the day was a big move — breakouts ARE big-volume moves; the test included them.
    _bo = {"breakout": False}
    if os.environ.get("BREAKOUT_SETUP", "1") != "0" and not dry_run and price and (daily_rsi or 0) <= 80:
        try:
            _bo = breakout_check(ticker, price)
        except Exception:
            _bo = {"breakout": False}
    _ts = {"setup": None}
    if not dry_run and price:
        try:
            _ts = tested_setup_check(ticker, price)
        except Exception:
            _ts = {"setup": None}
    if _ts.get("setup"):
        _tuned_block = None
        direction = "LONG"
        stop = round(price * (1 - vol_pct), 2)
        t1 = round(price * (1 + vol_pct * tgt_r), 2)
        t2 = round(price * (1 + vol_pct * tgt_r * 2), 2)
        conviction, conv_why = _graded_conviction("LONG", price, sma, rsi, chart.get("series") or [], vol_pct)
        conviction = min(10, max(conviction, 6) + 1)
        if _ts["setup"] == "power":
            stop = round(price * 0.80, 2)          # tested rule has no stop; −20% disaster stop only
            t1 = round(price * 1.20, 2)
            t2 = round(price * 1.40, 2)
            conv_why = list(conv_why or []) + [f"+1 tested POWER setup ({_ts['power_label']}) — {_ts['base_rate']}"]
            reason = (f"This is a POWER LONG ({_ts['power_label']}): {_ts['power_why']}. These are the 'story' stocks — "
                      f"{_ts['base_rate']}. Plan: hold about 40 trading days and let it run; only a −20% disaster stop. "
                      f"Expect a bumpy ride: almost half of these trades lose.")
        elif _ts["setup"] == "shock":
            conv_why = list(conv_why or []) + [f"+1 tested SHOCK setup (+{_ts['chg']}% on {_ts['vol_x']}x volume) — {_ts['base_rate']}"]
            reason = (f"This is a SHOCK LONG. Yesterday the stock closed up {_ts['chg']}% on {_ts['vol_x']}x its normal volume — "
                      f"real buying, usually news. Stocks after a move like this kept drifting up: {_ts['base_rate']}. "
                      f"Plan: hold about 20 trading days; the stop is {vol_pct*100:.1f}% away.")
        elif _ts["setup"] == "etf_dip":
            conv_why = list(conv_why or []) + [f"+1 tested ETF DIP (RSI2 {_ts['rsi2']}, market {_ts['spy5']}% this week) — {_ts['base_rate']}"]
            reason = (f"This is an ETF DIP LONG. The ETF is still in an uptrend (above its 200-day) but got sold with the whole "
                      f"market (S&P {_ts['spy5']}% this week, RSI(2) {_ts['rsi2']}). Buying ETF dips on a market pullback has "
                      f"worked: {_ts['base_rate']}. Plan: hold about 10 trading days; the stop is {vol_pct*100:.1f}% away.")
        else:
            conv_why = list(conv_why or []) + [f"+1 tested LEADER DIP (RSI2 {_ts['rsi2']}, beat S&P by {_ts['rs60']}% over 60 days, "
                                               f"market {_ts['spy5']}% this week) — {_ts['base_rate']}"]
            reason = (f"This is a LEADER DIP LONG. A strong stock (it beat the S&P by {_ts['rs60']}% over 60 days, still above its "
                      f"200-day) got sold off with the whole market (S&P {_ts['spy5']}% this week, RSI(2) {_ts['rsi2']}). Buying "
                      f"leaders on a market pullback has worked: {_ts['base_rate']}. Plan: hold about 10 trading days; "
                      f"the stop is {vol_pct*100:.1f}% away.")
    elif _bo.get("breakout"):
        _tuned_block = None
        direction = "LONG"
        stop = round(price * (1 - vol_pct), 2)
        t1 = round(price * (1 + vol_pct * tgt_r), 2)
        t2 = round(price * (1 + vol_pct * tgt_r * 2), 2)
        conviction, conv_why = _graded_conviction("LONG", price, sma, rsi, chart.get("series") or [], vol_pct)
        conviction = min(10, conviction + 1)
        conv_why = list(conv_why or []) + [f"+1 volume-confirmed breakout (above the 20-day high ${_bo['hi20']} on "
                                           f"{_bo['vol_ratio']}x normal volume) — best tested swing setup"]
        reason = (f"This is a BREAKOUT LONG. The price (${price}) closed above its prior 20-day high (${_bo['hi20']}) "
                  f"on {_bo['vol_ratio']}x its normal volume, while above its 200-day average with the 50-day above "
                  f"the 200-day. In a 5-year test on 140 stocks this setup earned +0.25R per trade, about twice the "
                  f"plain trend rule. The stop is {vol_pct*100:.1f}% away, sized to this stock's own volatility.")
    elif _tuned_block:
        direction = "NO TRADE"
        stop = t1 = t2 = None
        conviction = 3
        conv_why = []
        reason = f"This was {_tuned_block}."
    elif trend_up and daily_rsi and 45 <= daily_rsi <= 70:
        direction = "LONG"
        stop = round(price * (1 - vol_pct), 2)
        t1 = round(price * (1 + vol_pct * tgt_r), 2)
        t2 = round(price * (1 + vol_pct * tgt_r * 2), 2)
        conviction, conv_why = _graded_conviction("LONG", price, sma, rsi, chart.get("series") or [], vol_pct)
        reason = (f"This is a LONG setup. The price (${price}) is trading above both its 10-day average "
                  f"(${sma10}) and its 50-day average (${sma50}), and the daily RSI ({daily_rsi}) shows "
                  f"healthy upside momentum without being overbought. The stop is placed {vol_pct*100:.1f}% "
                  f"away from entry, a distance sized to this specific ticker's own recent volatility "
                  f"rather than a flat percentage that would ignore how much this stock actually moves "
                  f"day to day.")
    elif trend_down and daily_rsi and 30 <= daily_rsi <= 55:
        direction = "SHORT"
        stop = round(price * (1 + vol_pct), 2)
        t1 = round(price * (1 - vol_pct * tgt_r), 2)
        t2 = round(price * (1 - vol_pct * min(tgt_r * 2, 3.0)), 2)
        conviction, conv_why = _graded_conviction("SHORT", price, sma, rsi, chart.get("series") or [], vol_pct)
        reason = (f"This is a SHORT setup. The price (${price}) is trading below both its 10-day average "
                  f"(${sma10}) and its 50-day average (${sma50}), and the daily RSI ({daily_rsi}) shows "
                  f"soft downside momentum without being oversold. The stop is placed {vol_pct*100:.1f}% "
                  f"away from entry, a distance sized to this specific ticker's own recent volatility "
                  f"rather than a flat percentage that would ignore how much this stock actually moves "
                  f"day to day.")
    else:
        direction = "NO TRADE"
        stop = t1 = t2 = None
        conviction = 3
        conv_why = []
        reason = ("The trend and momentum readings on this chart don't line up cleanly with each other "
                  "right now, so there isn't a clean setup here to justify a trade. This is shown as "
                  "NO TRADE rather than forcing a directional call on a mixed picture.")

    rr_t1 = _rr(price, stop, t1) if stop and t1 else 0

    # R:R floor, added 2026-09-05: CLAUDE.md's own rule ("minimum R:R of 1.5
    # to issue LONG/SHORT; otherwise NO TRADE") was already enforced on the
    # Gold/Crypto page but NEVER actually checked here for stocks — a stock
    # card could say LONG/SHORT with whatever R:R the flat-rate math
    # produced (it was always exactly 1.25, always below the rule) and
    # nothing dropped it to NO TRADE. The volatility-scaled targets above
    # already produce >=1.5 by construction, so this should rarely trigger
    # in practice — it's here as a real backstop, not decoration, for the
    # edge cases (extreme clamping at floor_pct/cap_pct) where it might not.
    if direction in ("LONG", "SHORT") and rr_t1 and rr_t1 < 1.5:
        reason = (f"This setup was rejected after sizing. The reward-to-risk on the nearest target came "
                  f"out to {rr_t1}, below the 1.5 minimum this project requires before calling a LONG "
                  f"or SHORT — the nearest target simply isn't far enough past the stop to justify the "
                  f"risk being taken. For reference, here is what the chart read looked like before "
                  f"that rejection: {reason}")
        direction, stop, t1, t2, conviction, rr_t1 = "NO TRADE", None, None, None, 3, 0

    try:
        import openbb_bridge
        name = openbb_bridge.company_name(ticker)
    except Exception:
        name = ticker

    return {
        "ticker": ticker,
        "name": name,
        "signal": direction,
        "conviction": conviction,
        "price": price,
        "stop": stop,
        "target_1": t1,
        "target_2": t2,
        "rr_t1": rr_t1 or 0,
        "reason": reason,
        "trend": trend_read,
        "momentum": momentum_read,
        "technicals_gauge": technicals_gauge,
        # Graded-conviction breakdown + 'setup forming' trigger, 2026-09-27.
        "conviction_why": conv_why if direction != "NO TRADE" else [],
        "setup": (_ts.get("setup") or ("breakout_volume" if _bo.get("breakout") else ("trend" if direction != "NO TRADE" else None))),
        "hold_days": _ts.get("hold_days"),
        "tested_setup": _ts if _ts.get("setup") else None,
        "breakout": _bo if _bo.get("breakout") else None,
        "forming": _forming_setup(price, sma, rsi, chart.get("series") or [], vol_pct)
                   if direction == "NO TRADE" else None,
        "chart": chart,
        # Signal lineage trace, added 2026-09-08 (inspired by qanat's lineage
        # view — github.com/fidetolabs/qanat): every stage a card passes
        # through appends one entry here, so "why did/didn't this become a
        # top card" is a visible trail instead of something only readable by
        # re-deriving it from the code. This first entry is the raw,
        # pre-debate chart read — the starting point everything else builds on.
        "lineage": [{
            "stage": "chart_read",
            "verdict": direction,
            "conviction": conviction,
            "detail": reason,
        }],
    }


TA_RATING_DIRECTION = {
    "Buy": "LONG", "Overweight": "LONG",
    "Sell": "SHORT", "Underweight": "SHORT",
    "Hold": "NEUTRAL",
}


# Cost-saver: run the debate on a cheap provider first, and only pay for a
# second, Claude-run debate on the tickers where it actually matters: the
# debate disagreeing with the chart read, landing on a neutral Hold against a
# directional card, or erroring outright. Clear-cut agreements — most calls,
# in practice — never touch the expensive model. This is the only honest way
# to claim "same quality, lower cost": it doesn't guess that the cheap model
# is close enough everywhere, it re-checks with Claude exactly where being
# wrong would matter (see the CLAUDE.md rule: disagreement already caps
# conviction at 5, so those are the cases worth a second, better-informed
# opinion on).
#
# Generalized 2026-09-07 from DeepSeek-only to a configurable cheap provider
# (COST_SAVER_PROVIDER, default "deepseek") — added "qwen" support, since
# Qwen (Alibaba, via DashScope) prices noticeably lower than DeepSeek on some
# model tiers and is worth testing. Switching is a ONE-LINE .env change with
# no code involved either direction:
#   COST_SAVER_PROVIDER=qwen       -> try Qwen first instead of DeepSeek
#   COST_SAVER_PROVIDER=deepseek   -> back to DeepSeek first (previous default)
#   COST_SAVER_MODE=false          -> off entirely, back to Claude-only
# The escalate-to-Claude-on-disagreement safety net is unchanged regardless
# of which cheap provider is selected — a bad cheap-model debate never
# becomes the final answer, it just gets a second, paid-for opinion.
_COST_SAVER_KEY_ENV = {
    "deepseek": "DEEPSEEK_API_KEY",
    "qwen": "DASHSCOPE_API_KEY",
}


def _cost_saver_provider() -> str:
    return os.environ.get("COST_SAVER_PROVIDER", "deepseek").strip().lower()


def _cost_saver_enabled() -> bool:
    if os.environ.get("COST_SAVER_MODE", "").strip().lower() in ("0", "false", "no", "off"):
        return False
    key_env = _COST_SAVER_KEY_ENV.get(_cost_saver_provider())
    return bool(key_env and os.environ.get(key_env))


def _is_ambiguous(card: dict, ta: dict) -> bool:
    if not ta or ta.get("error"):
        return True
    ta_direction = TA_RATING_DIRECTION.get(ta.get("rating"), "NEUTRAL")
    if card["signal"] in ("LONG", "SHORT"):
        return ta_direction != card["signal"] or ta.get("rating") == "Hold"
    return False


def _hold_worth_claude(card: dict) -> bool:
    """Is a Qwen 'Hold' worth a paid Claude second look? Only if something else points the other way: the chart sees a
    strong trade (graded conviction >= 7), or the ticker is on Serenity's bullish list, the Voices+Prediction buy list,
    or an insider-cluster / earnings-drift setup. A plain boring Hold is never sent."""
    import json as _j
    tk = (card.get("ticker") or "").upper()
    try:
        if card.get("signal") in ("LONG", "SHORT") and (card.get("conviction") or 0) >= 7:
            return True
    except Exception:
        pass
    try:
        import serenity_desk
        if tk in serenity_desk.positive_tickers():
            return True
    except Exception:
        pass
    try:
        import voices_agent
        c = _j.loads(voices_agent.CACHE_FILE.read_text())
        buys = ((c.get("result") or {}).get("brief") or {}).get("buys") or []
        if tk in {(b.get("symbol") or "").upper() for b in buys}:
            return True
    except Exception:
        pass
    try:
        c = _j.loads((ROOT / "special_setups_cache.json").read_text()).get("result") or {}
        for v in c.values():
            if isinstance(v, list) and tk in {(x.get("ticker") or "").upper() for x in v if isinstance(x, dict)}:
                return True
    except Exception:
        pass
    return False


# 2026-10-19: every debate since 15 Oct failed with Alibaba "429 — exceeded your current request limit"
# (5 tickers debated at once x 4 analysts each = bursts over the per-minute limit) and qwen3.7 read
# timeouts, so cards and research PDFs had NO bull / bear / risk-manager text. Now: at most
# DEBATE_CONCURRENCY debates run at the same time, and a debate that fails on a rate limit / timeout /
# server error waits and retries — the last try on a different model (its own rate limit).
import threading as _threading
_DEBATE_SEM = _threading.BoundedSemaphore(max(1, int(os.environ.get("DEBATE_CONCURRENCY", "2") or 2)))


def _transient_debate_error(err: str) -> bool:
    e = (err or "").lower()
    return any(w in e for w in ("429", "rate limit", "request limit", "limit_requests", "throttl", "timed out",
                                "timeout", "temporarily", "502", "503", "504", "connection", "overloaded"))


def _debate_with_retry(ticker: str, on_date: str, provider: str | None) -> dict | None:
    waits = [float(x) for x in (os.environ.get("DEBATE_RETRY_WAITS", "30,75") or "30,75").split(",") if x.strip()]
    alt = {"deep_think_llm": os.environ.get("DEBATE_ALT_DEEP", "qwen3.7-plus"),
           "quick_think_llm": os.environ.get("DEBATE_ALT_QUICK", "qwen-plus")}
    ta = None
    for i in range(len(waits) + 1):
        models = alt if (i == len(waits) and i > 0 and (provider or os.environ.get("LLM_PROVIDER", "")) == "qwen") else None
        with _DEBATE_SEM:
            ta = analyze_full(ticker, on_date, provider_override=provider, models=models)
        err = (ta or {}).get("error") if ta else "no result"
        if ta and not err:
            if i:
                ta["retried"] = i
                print(f"[debate] {ticker} recovered on try {i + 1}{' (alt models)' if models else ''}")
            return ta
        if not _transient_debate_error(str(err)) or i == len(waits):
            break
        print(f"[debate] {ticker} try {i + 1} failed ({str(err)[:80]}) — waiting {waits[i]:.0f}s and retrying")
        time.sleep(waits[i])
    return ta


def merge_tradingagents(card: dict, on_date: str) -> dict:
    """Runs the full TradingAgents debate on this ticker and merges the
    result into the card: bumps conviction (capped at 8) when the debate
    agrees with the chart read, caps conviction at 5 and flags it when they
    disagree — per the CLAUDE.md rule. NO TRADE cards are left as NO TRADE
    (a skipped trade stays a valid signal) but still get the TA opinion
    attached for context."""
    used_cheap_provider = None
    if _cost_saver_enabled():
        cheap_provider = _cost_saver_provider()
        ta = _debate_with_retry(card["ticker"], on_date, cheap_provider)
        used_cheap_provider = cheap_provider
        # Claude-finalize-only mode, added 2026-09-21 per direct instruction
        # ("real money, must be quality signals, no hallucinating"): the four
        # analysts, the bull-vs-bear researcher round, and the risk-manager
        # round — the expensive, many-round parts of a debate — still run on
        # the cheap provider above. But the final synthesis step (reading
        # that finished debate and picking Buy/Overweight/Hold/Underweight/
        # Sell) is ALWAYS handed to Claude as one extra completion, not just
        # on disagreement/ambiguity. This replaces the old
        # escalate-only-when-ambiguous behavior: that scheme trusted the
        # cheap provider's rating whenever it happened to LOOK confident and
        # agreeable, which is exactly backwards for a system trading real
        # money — a wrong-but-confident cheap rating never got a second look.
        # Cost stays far below a full Claude debate (one completion vs. a
        # whole multi-agent graph), while every card's actual BUY/SELL/HOLD
        # call — the one number that sets direction and conviction — is
        # always Claude's.
        finalized = finalize_with_claude(ta, interesting=_hold_worth_claude(card))
        if finalized:
            ta = finalized
            used_cheap_provider = None
        elif ta and not ta.get("error"):
            # Claude finalize step failed/unavailable (e.g. no ANTHROPIC_API_KEY,
            # transient error) — fall back to the OLD ambiguity-gated escalation
            # as a safety net rather than silently trusting an unfinalized
            # cheap-provider rating on a real-money signal.
            no_escalate = os.environ.get("COST_SAVER_NO_ESCALATE", "").strip().lower() in ("1", "true", "yes", "on")
            if not no_escalate and _is_ambiguous(card, ta):
                escalated = analyze_full(card["ticker"], on_date)
                if escalated and not escalated.get("error"):
                    ta = escalated
                    used_cheap_provider = None
    else:
        ta = _debate_with_retry(card["ticker"], on_date, None)

    card["ta"] = ta
    card.setdefault("lineage", [])
    if ta:
        ta["cost_saver_model"] = used_cheap_provider or "claude"
    if not ta or ta.get("error"):
        card["lineage"].append({
            "stage": "debate",
            "verdict": "error",
            "conviction": card["conviction"],
            "detail": f"Debate failed or unavailable: {(ta or {}).get('error', 'no result')}. "
                       "Chart-only signal stands unchanged.",
        })
        return card

    ta_direction = TA_RATING_DIRECTION.get(ta.get("rating"), "NEUTRAL")
    if card["signal"] in ("LONG", "SHORT"):
        agree = ta_direction == card["signal"]
        ta["agree"] = agree
        before = card["conviction"]
        dissent = debate_dissent(ta, card["signal"]) if agree else []
        ta["dissent"] = dissent
        if agree and dissent and os.environ.get("DEBATE_DISSENT_GATE", "1") != "0":
            # split debate: headline agrees but its own agents said hold/sell — half bump, never above 7
            card["conviction"] = min(7, card["conviction"] + 1)
            card.setdefault("risk_flags", []).append("Split debate: " + "; ".join(dissent))
            detail = (f"Debate rated {ta.get('rating')} ({ta_direction}) but was SPLIT — {'; '.join(dissent)}. "
                      f"Only +1, capped at 7 — conviction {before}→{card['conviction']}.")
        elif agree:
            card["conviction"] = min(8, card["conviction"] + 2)
            detail = (f"Debate rated {ta.get('rating')} ({ta_direction}), agreeing with the "
                      f"chart's {card['signal']} — conviction {before}→{card['conviction']}.")
        else:
            card["conviction"] = min(card["conviction"], 5)
            detail = (f"Debate rated {ta.get('rating')} ({ta_direction}), disagreeing with the "
                      f"chart's {card['signal']} — conviction capped at {card['conviction']} (was {before}).")
        card["lineage"].append({
            "stage": "debate", "verdict": ta.get("rating"),
            "conviction": card["conviction"], "detail": detail,
        })
    else:
        ta["agree"] = None
        card["lineage"].append({
            "stage": "debate", "verdict": ta.get("rating"),
            "conviction": card["conviction"],
            "detail": f"Debate rated {ta.get('rating')} but chart read was NO TRADE — "
                       "left as NO TRADE, debate opinion attached for context only.",
        })
    return card



# 2026-10-03 post-mortem of MSTR / NEO / CAAP (all conviction 8, all stopped out within 2-5 days):
# the final one-word rating said Buy/Overweight, but INSIDE the debate the agents disagreed — NEO's
# fundamentals analyst and trader said "Final Transaction Proposal: HOLD", CAAP's research round ended
# "the bear wins", MSTR's debate ended "Final Verdict: Sell". The +2 agree-bump treated that split debate as a
# unanimous yes, so a 6 became an 8. This reads the sub-reports for that dissent.
_DISSENT_RX = [
    (r"final\s+transaction\s+proposal\s*:?\s*\**\s*(hold|sell|underweight)", "a sub-agent's final proposal was {0}"),
    (r"final\s+verdict\s*:?\s*\**\s*(hold|sell)", "the debate's final verdict was {0}"),
    (r"\b(the\s+bear\s+wins)", "the research round concluded '{0}'"),
    (r"\b(recommend(?:ation)?\s*:?\s*\**\s*(?:hold|sell))", "a report recommended {0}"),
]


def debate_dissent(ta: dict, side: str = "LONG") -> list[str]:
    """Reasons the debate disagreed with its own headline rating (LONG side). Empty = no internal dissent."""
    import re as _re
    if not isinstance(ta, dict) or side != "LONG":
        return []
    txt = " \n ".join(str(ta.get(k) or "") for k in ("fundamentals_report", "trader_investment_plan", "investment_plan",
                                                     "judge_decision", "risk_debate_history", "final_trade_decision"))
    out = []
    for rx, msg in _DISSENT_RX:
        m = _re.search(rx, txt, _re.I)
        if m:
            out.append(msg.format(m.group(1).strip().upper() if len(m.group(1)) < 12 else m.group(1).strip()))
    return out


def merge_quant_with_debate(card: dict, on_date: str) -> dict:
    """Second-opinion path for a quant-validated card (see strategy_rank.py):
    on request, runs the SAME live TradingAgents debate the Morning Scan uses
    on the other 3 tickers, then combines it with the quant evidence already
    on the card (pooled win rate / profit factor) into one final verdict.

    This is deliberately a different combination rule from
    merge_tradingagents() above, because the starting point is different:
    - merge_tradingagents starts from a single chart-read opinion and either
      confirms or contradicts it with one debate.
    - This starts from a card that already cleared a real, pooled backtest
      bar (evidence from history) and asks whether today's live AI read
      agrees. Two independent methods agreeing is stronger evidence than
      either one alone, so it's allowed to reach the true ceiling (10) that a
      solo debate can't (merge_tradingagents caps agreement at 8). Two
      independent methods DISAGREEING is also a stronger warning than a solo
      chart-read/debate conflict — capped lower (4, not 5) because it means
      the historical edge and the current live read are pointing different
      directions, not just noise in one number.
    """
    used_cheap_provider = None
    if _cost_saver_enabled():
        cheap_provider = _cost_saver_provider()
        ta = _debate_with_retry(card["ticker"], on_date, cheap_provider)
        used_cheap_provider = cheap_provider
        no_escalate = os.environ.get("COST_SAVER_NO_ESCALATE", "").strip().lower() in ("1", "true", "yes", "on")
        if not no_escalate and _is_ambiguous(card, ta):
            escalated = analyze_full(card["ticker"], on_date)
            if escalated and not escalated.get("error"):
                ta = escalated
                used_cheap_provider = None
    else:
        ta = _debate_with_retry(card["ticker"], on_date, None)

    card["ta"] = ta
    card.setdefault("lineage", [])
    if ta:
        ta["cost_saver_model"] = used_cheap_provider or "claude"
    if not ta or ta.get("error"):
        card["lineage"].append({
            "stage": "debate_on_quant",
            "verdict": "error",
            "conviction": card["conviction"],
            "detail": f"Debate failed or unavailable: {(ta or {}).get('error', 'no result')}. "
                       "Quant-only conviction stands unchanged.",
        })
        return card

    ta_direction = TA_RATING_DIRECTION.get(ta.get("rating"), "NEUTRAL")
    before = card["conviction"]
    agree = ta_direction == card["signal"]
    ta["agree"] = agree
    if agree:
        card["conviction"] = min(10, before + 2)
        card["tier"] = "quant_validated+debate_confirmed"
        detail = (f"Live AI debate rated {ta.get('rating')} ({ta_direction}), agreeing with the "
                  f"quant-validated {card['signal']} from {card.get('strategy_name')} "
                  f"(pooled profit factor {card.get('profit_factor')}) — both the historical "
                  f"backtest evidence AND today's live debate point the same way. "
                  f"Conviction {before}→{card['conviction']}.")
    else:
        card["conviction"] = min(before, 4)
        card["tier"] = "quant_validated+debate_conflict"
        detail = (f"Live AI debate rated {ta.get('rating')} ({ta_direction}), disagreeing with the "
                  f"quant-validated {card['signal']} from {card.get('strategy_name')} — the historical "
                  f"backtest evidence and today's live debate point different ways. Treat with real "
                  f"caution. Conviction capped at {card['conviction']} (was {before}).")
    card["lineage"].append({
        "stage": "debate_on_quant", "verdict": ta.get("rating"),
        "conviction": card["conviction"], "detail": detail,
    })
    return card


def run_debates(cards: list[dict], on_date: str) -> None:
    """Runs the TradingAgents debate across the top tickers.

    Two things make this much faster than the old sequential loop:
      * PARALLEL — tickers are debated concurrently (TA_PARALLEL, default 3).
        Each debate is mostly waiting on LLM/API calls, so running them
        side by side is close to an N-times speedup.
      * TIMEOUT  — any single ticker that stalls (rate-limited data source,
        hung request) is abandoned after TA_TIMEOUT seconds (default 420)
        instead of blocking the entire morning scan indefinitely.

    A ticker that times out or errors simply ends up without a debate
    attached; its chart-based signal still stands.
    """
    import os
    import concurrent.futures as cf

    workers = max(1, int(os.environ.get("TA_PARALLEL", "3")))
    timeout = int(os.environ.get("TA_TIMEOUT", "420"))

    print(f"\nRunning TradingAgents debate on top {len(cards)} tickers "
          f"({workers} in parallel, {timeout // 60}min cap total)...\n")
    for c in cards:
        print(f"  · queued {c['ticker']}")
    print()

    start = time.time()
    done = 0
    # NOTE: deliberately not using `with ThreadPoolExecutor(...)` — its
    # __exit__ calls shutdown(wait=True), which would block on a stalled
    # ticker and cancel out the whole point of the timeout. We shut down
    # with wait=False instead so the scan always moves on to the dashboard.
    pool = cf.ThreadPoolExecutor(max_workers=workers)
    futures = {pool.submit(merge_tradingagents, c, on_date): c for c in cards}
    try:
        # cf.TimeoutError is an alias of builtin TimeoutError on 3.11+ but a
        # separate class on <=3.10 — catch the module's version to be safe.
        for fut in cf.as_completed(futures, timeout=timeout):
            card = futures[fut]
            done += 1
            try:
                fut.result()
                ta = card.get("ta") or {}
                verdict = "failed" if ta.get("error") else ta.get("rating", "no rating")
                print(f"  ✓ [{done}/{len(cards)}] {card['ticker']} → {verdict}"
                      f"   ({time.time() - start:.0f}s elapsed)")
            except Exception as e:
                print(f"  ✗ [{done}/{len(cards)}] {card['ticker']} → error: {e}")
    except cf.TimeoutError:
        stalled = [c["ticker"] for f, c in futures.items() if not f.done()]
        print(f"\n  ⏱ Hit the {timeout}s cap. Still running: {', '.join(stalled)}")
        print("     Moving on without their debates — chart signals still stand.")
        print("     Raise it with TA_TIMEOUT=900 in .env if this keeps happening.")
    finally:
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except TypeError:  # cancel_futures is 3.9+
            pool.shutdown(wait=False)

    print(f"\nDebates finished in {time.time() - start:.0f}s.\n")


def _excerpt_debate_text(text: str, limit: int = 900) -> str:
    """Single, clean truncation point for bull/bear debate text shown on a
    signal card — added 2026-09-22 after a real user report of a garbled
    excerpt ("rything on Bitcoin...the fund", cut off mid-sentence right
    before the debate's own "Final Verdict"). Root cause was TWO stacked
    truncations: signal_engine.py used to keep only the LAST 800 chars at
    capture time (chopping the start mid-word), then this function's
    predecessor took the FIRST 500 of THAT already-cut text (chopping the
    end too) — the two together sliced out exactly the wrong middle chunk
    and lost the actual conclusion. signal_engine.py now keeps the full
    text; this is the only place it gets truncated, once, done properly.

    Biased toward the END of the debate text rather than the start: a
    Portfolio/Research Manager write-up almost always states its actual
    "Final Verdict" / conclusion in the closing paragraph, so if the full
    text has to be cut down to `limit` chars, showing the tail preserves
    the actual conclusion instead of losing it — the opposite of what the
    old [-800:] then [:500] combination did."""
    text = (text or "").strip()
    # The losing debater's own write-up often ends with its own rhetorical
    # "Final Verdict: Sell X" / "### Final Verdict" flourish — that phrase
    # reads as THE system's actual verdict when it's sitting on a card that
    # already states a different SIGNAL/conviction at the top, which is
    # exactly backwards: this text is the argument that LOST the debate.
    # Neutralized so "final verdict" can never appear twice with two
    # different meanings on the same card (found 2026-09-22, real user
    # confusion: "final verdict says sell but im receiving 8/10 conviction").
    import re as _re
    text = _re.sub(r"#{0,3}\s*final verdict\s*:?", "Their closing argument:", text, flags=_re.IGNORECASE)
    if len(text) <= limit:
        return text
    tail = text[-limit:]
    # Don't start mid-word: drop back to the next whitespace so the excerpt
    # opens cleanly, prefixed with an ellipsis to make clear it's a excerpt
    # from the middle of a longer debate, not the whole thing.
    cut = tail.find(" ")
    if 0 < cut < 80:  # only trim if the stray partial word is short/nearby
        tail = tail[cut + 1:]
    return "…" + tail


def print_signal_card(card: dict, intel: dict | None) -> str:
    lines = ["━" * 33]
    lines.append(f"SIGNAL: {card['signal']}")
    name = card.get("name")
    symbol_line = f"Symbol: {card['ticker']}" + (f" — {name}" if name and name != card['ticker'] else "")
    lines.append(f"{symbol_line}   Timeframe: Daily/4H")
    lines.append(f"Conviction: {card['conviction']} ({card['reason']})")
    lines.append("")
    if card["signal"] in ("LONG", "SHORT"):
        lines.append(f"ENTRY ZONE: ~${card['price']}")
        lines.append(f"STOP: ${card['stop']} (structure/SMA break invalidation)")
        lines.append(f"TARGETS: T1 ${card['target_1']}, T2 ${card['target_2']}  (R:R = {card['rr_t1']})")
    else:
        lines.append("ENTRY ZONE: N/A — no trade")
        lines.append("STOP: N/A")
        lines.append("TARGETS: N/A")
    lines.append("")
    ta = card.get("ta")
    lines.append("TOP 3 REASONS:")
    lines.append(f"1. {card['reason']}")
    lines.append(f"2. Data source: {card['chart'].get('source', 'unknown')} (prices may be delayed ~10-15 min on free plans).")
    if ta and not ta.get("error"):
        lines.append(f"3. TradingAgents rating: {ta.get('rating')} — {'agrees' if ta.get('agree') else 'does not agree' if ta.get('agree') is False else 'no chart direction to compare'} with the chart read.")
    else:
        lines.append("3. No AI debate for this ticker today — outside today's debate pool, "
                      "or it timed out. Open it in Research to run one on demand.")
    lines.append("")
    if ta and not ta.get("error"):
        counter = (ta.get("bear_case") if card["signal"] == "LONG" else ta.get("bull_case") if card["signal"] == "SHORT" else ta.get("judge_decision")) or "No debate text captured."
        side = "BEAR" if card["signal"] == "LONG" else "BULL" if card["signal"] == "SHORT" else "DEBATE SUMMARY"
        # Relabeled 2026-09-22 after real user confusion: an 8/10 LONG card
        # showed a section that read like the system's own verdict was
        # "Sell," because the section was just labeled "WHAT THE BEAR CASE
        # SAYS" with no indication this is the argument the debate did NOT
        # go with. This card's SIGNAL/conviction at the top IS the system's
        # actual, final call — this section is the strongest opposing
        # argument that call already weighed and outweighed, shown for
        # transparency, not a second, competing verdict.
        if side in ("BEAR", "BULL"):
            lines.append(f"STRONGEST {side} ARGUMENT (considered, but outweighed — the SIGNAL above is the actual call): "
                         f"{_excerpt_debate_text(counter)}")
        else:
            lines.append(f"DEBATE SUMMARY: {_excerpt_debate_text(counter)}")
        if ta.get("agree") is False and card["signal"] in ("LONG", "SHORT"):
            lines.append("⚠ TradingAgents and the chart read disagree on direction — conviction capped at 5.")
        # Fundamentals, surfaced 2026-09-22 — this was ALREADY being
        # captured by analyze_full() (the debate's own fundamentals analyst
        # writes a real report covering valuation multiples, margins, debt,
        # etc.) but never actually printed on the card. Multiple real user
        # reviews of MSTR/MRNA/DELL cards independently flagged "lacks
        # fundamental valuation context" as the card's biggest gap — the
        # fundamentals WERE there in every one of those debates (the DELL
        # bear case even quoted a 0.70 PEG ratio and $95B backlog from it),
        # just sitting unused in `ta['fundamentals_report']` instead of on
        # the card itself. This does not replace a dedicated NAV/balance-
        # sheet-aware check for special cases like a crypto-treasury company
        # (that's still a separate, not-yet-built feature) — it surfaces
        # what the existing fundamentals analyst already produces every run.
        fundamentals = ta.get("fundamentals_report")
        if fundamentals:
            lines.append(f"FUNDAMENTALS: {_excerpt_debate_text(fundamentals)}")
    else:
        lines.append("STRONGEST OPPOSING ARGUMENT: No debate run for this ticker today — open it in Research for the full bull/bear case.")
    lines.append(f"INVALIDATION: Price closes back through the {card.get('stop', 'entry')} level on the daily.")
    if intel:
        lines.append("")
        lines.append(format_intel_block(intel))
    lines.append("━" * 33)
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def log_signal(card_text: str, ticker: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = f"\n---\n\n## {ts} — {ticker}\n\n```\n{card_text}\n```\n"
    with SIGNALS_LOG.open("a") as f:
        f.write(entry)


def morning_scan(dry_run: bool = False, open_dashboard: bool = True) -> list[dict]:
    print(f"\n{'#' * 60}\nATLAS MORNING SCAN — {datetime.now().strftime('%Y-%m-%d %H:%M')}\n{'#' * 60}\n")

    atlas_connected = False if dry_run else atlas_health_check()
    if not dry_run:
        print(
            "ATLAS Desk: connected — live CDP chart data" if atlas_connected
            else "ATLAS Desk: not running — falling back to yfinance for chart data"
        )
        try:
            from moomoo_bridge import moomoo_available
            if moomoo_available():
                print("MooMoo: connected (read-only) — positions will sync to the dashboard")
            else:
                print("MooMoo: not connected — start OpenD + set MOOMOO_* in .env to enable position sync")
        except Exception:
            print("MooMoo: not connected (moomoo-api not installed)")
        print(
            "Hermes: available — batch scan + live macro triage enabled" if hermes_bridge.hermes_available()
            else "Hermes: not connected — set OPENROUTER_API_KEY or ANTHROPIC_API_KEY and "
                 "`pip install git+https://github.com/NousResearch/hermes-agent.git` to enable"
        )

    scan = run_scan(dry_run=dry_run)
    universe = scan["universe"]
    reddit_counts = scan["reddit_counts"]

    # Chart data fetch runs as a bounded batch of concurrent jobs (Hermes
    # orchestration layer) instead of one ticker at a time — the same
    # job-queue/background-worker pattern used for the TradingAgents debate
    # below, applied to the cheaper data layer so a 30-ticker universe
    # doesn't fetch serially.
    if dry_run:
        charts = {
            ticker: {
                "ticker": ticker, "source": "mock",
                "price": 100 + hash(ticker) % 400,
                "sma": {"SMA10": 102, "SMA50": 98, "SMA200": 90},
                "rsi": {"Daily": 55, "1H": 58, "4H": 56, "15m": 60},
                "volume": 1_000_000,
            }
            for ticker in universe
        }
    elif hermes_bridge.hermes_available():
        charts = hermes_bridge.run_batch(universe, get_stock_data)
    else:
        charts = {ticker: get_stock_data(ticker) for ticker in universe}

    # One live macro/news triage call per scan (not per ticker) — a real
    # web-search-backed sanity check on top of intel.py's static
    # day-of-month macro heuristic.
    macro_note = None
    if not dry_run and universe:
        macro_note = hermes_bridge.macro_triage(universe[:10])
        if macro_note:
            print(f"\nHermes macro/news triage:\n{macro_note}\n")

    cards = []
    for ticker in universe:
        chart = charts.get(ticker) or {"ticker": ticker, "source": "unavailable", "price": None, "sma": {}, "rsi": {}, "volume": None}
        card = build_signal_card(ticker, chart, dry_run)
        news_sentiment_score = {"bullish": 1, "mixed": 0, "bearish": -1}.get("mixed", 0)
        card["score"] = score_candidate(
            card["conviction"], card["rr_t1"], reddit_counts.get(ticker, 0), news_sentiment_score
        )
        cards.append(card)

    cards.sort(key=lambda c: c["score"], reverse=True)
    # How many top tickers get the full TradingAgents debate. Default 5;
    # override with .env TA_TOP_N=3 to run fewer (faster/cheaper).
    import os
    top_n = int(os.environ.get("TA_TOP_N", "5"))
    top5, rest = cards[:top_n], cards[top_n:]

    on_date = datetime.now().strftime("%Y-%m-%d")
    if not dry_run and top5:
        run_debates(top5, on_date)
        # No fixed watchlist here, so a ticker's pending Track Record entry
        # otherwise only resolves if it happens to get re-scanned later —
        # sweep everything pending regardless of ticker on every real scan.
        try:
            import track_record
            track_record.resolve_all_pending()
        except Exception:
            pass

    for card in top5:
        intel = None
        if not dry_run:
            try:
                intel = get_intel(card["ticker"])
            except Exception:
                intel = None
        else:
            intel = {
                "ticker": card["ticker"], "reddit_top_posts": [f"{card['ticker']} looking interesting today"],
                "reddit_sentiment": "mixed", "news_headlines": [f"{card['ticker']} in the news (mock)"], "flags": [],
            }
        card["intel"] = intel
        card_text = print_signal_card(card, intel)
        print(card_text, "\n")
        if not dry_run:
            log_signal(card_text, card["ticker"])

    if rest:
        print("QUICK TABLE — remaining candidates:")
        print(f"{'TICKER':<8}{'SIGNAL':<10}{'CONVICTION':<12}{'SCORE':<8}")
        for c in rest:
            print(f"{c['ticker']:<8}{c['signal']:<10}{c['conviction']:<12}{c['score']:<8.1f}")
        print()

    positions = journal_mod.check_open_positions(print_output=False) if not dry_run else []
    performance = journal_mod.performance_summary(print_output=False) if not dry_run else {}
    dash_path = dashboard.write_and_open(
        top5, rest, atlas_connected, positions=positions, performance=performance, auto_open=open_dashboard,
    )
    print(f"Dashboard: {dash_path}\n")

    return top5


def prompt_log_trade(top5: list[dict]) -> None:
    if not top5:
        return
    ticker = input('Log a trade? Enter ticker or SKIP: ').strip().upper()
    if not ticker or ticker == "SKIP":
        return
    card = next((c for c in top5 if c["ticker"] == ticker), None)
    prefill = {}
    if card:
        prefill = {
            "ticker": ticker,
            "direction": card["signal"] if card["signal"] in ("LONG", "SHORT") else "LONG",
            "stop": card.get("stop"),
            "stop_reason": card.get("reason"),
            "target_1": card.get("target_1"),
            "target_1_reason": "Signal card T1",
            "target_2": card.get("target_2"),
            "target_2_reason": "Signal card T2",
            "conviction": card.get("conviction"),
            "thesis": card.get("reason"),
        }
    print("Auto-filled from signal card where available — just confirm entry price + shares.")
    journal_mod.log_new_trade(prefill=prefill)


def main() -> None:
    args = sys.argv[1:]

    if args and args[0] == "journal":
        journal_mod.main()
    elif args and args[0] == "check":
        journal_mod.check_open_positions()
    elif args and args[0] == "report":
        journal_mod.performance_summary()
    elif "--dry-run" in args:
        morning_scan(dry_run=True)
        print("[dry-run] Skipping trade-log prompt.")
    else:
        top5 = morning_scan(dry_run=False)
        try:
            prompt_log_trade(top5)
        except (EOFError, KeyboardInterrupt):
            print("\nSkipped.")


if __name__ == "__main__":
    main()
    # A debate thread that blew past TA_TIMEOUT is still alive here. Python
    # joins non-daemon threads at interpreter exit, which would leave your
    # terminal hanging with no prompt even though all work is done and the
    # dashboard is written. Everything is flushed to disk by this point, so
    # exit hard rather than wait on a stalled network call.
    import threading
    if any(t.is_alive() and not t.daemon for t in threading.enumerate()
           if t is not threading.current_thread()):
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)
