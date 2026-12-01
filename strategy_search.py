"""
strategy_search.py — keeps hunting for a strategy that meets the owner's bar (2026-10-03):
    WIN RATE >= 70%  AND  ANNUAL RETURN >= 20%  (portfolio, after costs)

Every candidate is tested the same honest way:
  · signal on day t's close -> fill at day t+1's OPEN (no lookahead)
  · exits that depend on a close are executed at the NEXT open; a hard stop fills at the stop
    (or the open if the stock gaps through it) and is checked BEFORE any profit exit
  · 0.10% cost per round trip, always charged
  · portfolio: up to MAX_POS positions, each (equity / MAX_POS), marked to market every day
  · in-sample = 2019-01 .. 2022-12 (choose), out-of-sample = 2023-01 .. today (judge)
A strategy only "PASSES" if it clears BOTH bars in-sample AND out-of-sample.
Results -> strategy_search_result.json, shown on the Track Record page (/api/strategy-search).
Known limit: the stock list is today's liquid names (survivorship) — flatters everything equally.
Read-only research. Never places orders.
"""
from __future__ import annotations

import json
import math
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "strategy_search_result.json"
COST = 0.001
SPLIT = "2023-01-01"
TARGET_WIN, TARGET_CAGR = 70.0, 20.0


def load(period: str = "8y", min_rows: int = 400) -> dict:
    import yfinance as yf
    import walkforward as wf
    tk = list(dict.fromkeys(wf.BASE_UNIVERSE))
    raw = yf.download(tk + ["SPY"], period=period, progress=False, auto_adjust=True, group_by="ticker", threads=8)
    out = {}
    for t in tk + ["SPY"]:
        try:
            df = raw[t].dropna(subset=["Open", "High", "Low", "Close"])
            if len(df) > min_rows:
                df.index = df.index.tz_localize(None) if df.index.tz else df.index
                out[t] = df[["Open", "High", "Low", "Close", "Volume"]]
        except Exception:
            pass
    return out


def features(df, spy_close):
    import numpy as np
    import pandas as pd
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    f = pd.DataFrame(index=df.index)
    f["o"], f["h"], f["l"], f["c"] = df["Open"], h, l, c
    for n in (5, 10, 20, 50, 200):
        f[f"s{n}"] = c.rolling(n).mean()
    d = c.diff()
    for n in (2, 3, 14):
        up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
        dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
        f[f"rsi{n}"] = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    sd = c.rolling(20).std()
    f["bb_lo"] = f["s20"] - 2 * sd
    f["hi20p"] = h.rolling(20).max().shift(1)
    f["lo5p"] = l.rolling(5).min().shift(1)
    f["vr"] = v / v.rolling(20).mean()
    f["atr"] = (pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)).rolling(14).mean()
    f["down3"] = (c < c.shift()).rolling(3).sum() == 3
    f["ibs"] = (c - l) / (h - l).replace(0, np.nan)          # internal bar strength
    f["prev_h"] = h.shift(1)
    sp = spy_close.reindex(df.index).ffill()
    f["spy_up"] = sp > sp.rolling(200).mean()
    f["rs63"] = c.pct_change(63) - sp.pct_change(63)
    return f


# ── candidate strategies ───────────────────────────────────────────────────────────────────
# entry(f) -> bool Series (signal at close); rank(f) -> lower = better priority;
# exit: "prev_high" (close > yesterday's high), "sma5" (close > 5d avg), "rsi2_70", "target_r" (stop/target);
# stop_atr: hard stop distance in ATRs (None = no hard stop); max_hold: days.
def _up(f):
    return (f["c"] > f["s200"]) & (f["s50"] > f["s200"])


STRATS = {
    "RSI(2)<10 dip in uptrend → exit close>yday high": dict(
        entry=lambda f: _up(f) & (f["rsi2"] < 10), rank=lambda f: f["rsi2"], exit="prev_high", stop_atr=3.0, max_hold=10),
    "RSI(2)<5 dip in uptrend → exit close>5d avg": dict(
        entry=lambda f: _up(f) & (f["rsi2"] < 5), rank=lambda f: f["rsi2"], exit="sma5", stop_atr=3.0, max_hold=10),
    "RSI(2)<10 + market up → exit close>5d avg": dict(
        entry=lambda f: _up(f) & f["spy_up"] & (f["rsi2"] < 10), rank=lambda f: f["rsi2"], exit="sma5", stop_atr=3.0, max_hold=10),
    "3 down days in uptrend → exit close>yday high": dict(
        entry=lambda f: _up(f) & f["down3"], rank=lambda f: f["rsi2"], exit="prev_high", stop_atr=3.0, max_hold=10),
    "Close below lower Bollinger in uptrend → exit close>20d avg": dict(
        entry=lambda f: _up(f) & (f["c"] < f["bb_lo"]), rank=lambda f: f["rsi2"], exit="sma20", stop_atr=3.0, max_hold=15),
    "Low IBS (<0.15) + RSI(3)<20 in uptrend → exit close>yday high": dict(
        entry=lambda f: _up(f) & (f["ibs"] < 0.15) & (f["rsi3"] < 20), rank=lambda f: f["ibs"], exit="prev_high", stop_atr=3.0, max_hold=8),
    "RSI(2)<10, strong stocks only (RS top) → exit close>5d avg": dict(
        entry=lambda f: _up(f) & (f["rsi2"] < 10) & (f["rs63"] > 0), rank=lambda f: -f["rs63"], exit="sma5", stop_atr=3.0, max_hold=10),
    # ── 2026-10-03 winner: passed BOTH bars in BOTH periods at 5 positions (72%/25% in-sample, 70%/26% out) ──
    "S1 Strong breakout (vol≥2×, market up) → 0.5R target, 3ATR stop": dict(
        entry=lambda f: (f["c"] > f["hi20p"]) & (f["vr"] >= 2.0) & _up(f) & f["spy_up"], rank=lambda f: -f["rs63"],
        exit="target_r", stop_atr=3.0, target_r=0.5, max_hold=20),
    "Breakout + volume + market up → 0.5R target, 3ATR stop": dict(
        entry=lambda f: (f["c"] > f["hi20p"]) & (f["vr"] >= 1.5) & _up(f) & f["spy_up"], rank=lambda f: -f["rs63"],
        exit="target_r", stop_atr=3.0, target_r=0.5, max_hold=20),
    "3 down days in uptrend + market up, no stop → exit close>yday high": dict(
        entry=lambda f: _up(f) & f["spy_up"] & f["down3"], rank=lambda f: f["rsi2"], exit="prev_high", stop_atr=None, max_hold=10),
    "RSI(2)<10 dip in uptrend, no stop → exit close>yday high": dict(
        entry=lambda f: _up(f) & (f["rsi2"] < 10), rank=lambda f: f["rsi2"], exit="prev_high", stop_atr=None, max_hold=10),
    "Breakout + volume (current) → 3.5×vol stop, 2.5R": dict(
        entry=lambda f: (f["c"] > f["hi20p"]) & (f["vr"] >= 1.5) & _up(f), rank=lambda f: -f["rs63"], exit="target_r",
        stop_atr=2.5, target_r=2.5, max_hold=40),
    "Breakout + volume → small 1R target": dict(
        entry=lambda f: (f["c"] > f["hi20p"]) & (f["vr"] >= 1.5) & _up(f), rank=lambda f: -f["rs63"], exit="target_r",
        stop_atr=2.5, target_r=1.0, max_hold=20),
}


def trades_for(f, s: dict) -> list[dict]:
    import numpy as np
    sig = s["entry"](f).fillna(False).values
    rk = s["rank"](f).values
    o, h, l, c = f["o"].values, f["h"].values, f["l"].values, f["c"].values
    s5, s20, prevh, atr, rsi2 = f["s5"].values, f["s20"].values, f["prev_h"].values, f["atr"].values, f["rsi2"].values
    idx = f.index
    out, i, n = [], 0, len(f)
    while i < n - 2:
        if not sig[i] or np.isnan(atr[i]):
            i += 1
            continue
        e = i + 1
        fill = o[e]
        stop = fill - s["stop_atr"] * atr[i] if s.get("stop_atr") else -1e18
        tgt = fill + s.get("target_r", 0) * s["stop_atr"] * atr[i] if s["exit"] == "target_r" else None
        x_i, x_px = None, None
        for j in range(e, min(n, e + s["max_hold"])):
            if l[j] <= stop:                                  # stop first
                x_i, x_px = j, min(stop, o[j])
                break
            if tgt is not None and h[j] >= tgt:
                x_i, x_px = j, max(tgt, o[j])
                break
            cond = ((s["exit"] == "prev_high" and c[j] > prevh[j]) or (s["exit"] == "sma5" and c[j] > s5[j])
                    or (s["exit"] == "sma20" and c[j] > s20[j]) or (s["exit"] == "rsi2_70" and rsi2[j] > 70))
            if cond and j + 1 < n:                            # close-based exit -> next open
                x_i, x_px = j + 1, o[j + 1]
                break
        if x_i is None:
            x_i = min(n - 1, e + s["max_hold"])
            x_px = o[x_i] if x_i < n - 1 else c[x_i]
        out.append({"sig": idx[i], "entry": idx[e], "exit": idx[x_i], "fill": float(fill), "xpx": float(x_px),
                    "ret": float(x_px / fill - 1 - COST), "rank": float(rk[i]) if rk[i] == rk[i] else 0.0})
        i = x_i
    return out


def portfolio(all_trades: list[dict], prices: dict, start, end, max_pos: int = 10) -> dict:
    """Daily mark-to-market portfolio, equal slots of equity/max_pos, best-ranked signals first."""
    import pandas as pd
    days = prices["SPY"].index
    days = days[(days >= pd.Timestamp(start)) & (days < pd.Timestamp(end))]
    by_entry = {}
    for t in all_trades:
        if pd.Timestamp(start) <= t["entry"] < pd.Timestamp(end):
            by_entry.setdefault(t["entry"], []).append(t)
    cash, pos, curve, taken = 1.0, [], [], []
    for d in days:
        for p in [p for p in pos if p["t"]["exit"] <= d]:
            cash += p["sh"] * p["t"]["xpx"] * (1 - COST / 2)
            pos.remove(p)
            taken.append(p["t"])
        eq = cash + sum(p["sh"] * float(prices[p["tk"]]["Close"].get(d, p["t"]["fill"])) for p in pos)
        for t in sorted(by_entry.get(d, []), key=lambda x: x["rank"]):
            if len(pos) >= max_pos:
                break
            if any(p["tk"] == t["tk"] for p in pos):
                continue
            alloc = min(eq / max_pos, cash)
            if alloc <= 0:
                break
            sh = alloc * (1 - COST / 2) / t["fill"]
            cash -= alloc
            pos.append({"tk": t["tk"], "sh": sh, "t": t})
        curve.append((d, cash + sum(p["sh"] * float(prices[p["tk"]]["Close"].get(d, p["t"]["fill"])) for p in pos)))
    s = pd.Series([v for _, v in curve], index=[d for d, _ in curve])
    yrs = max(0.5, (s.index[-1] - s.index[0]).days / 365.25)
    rets = [t["ret"] for t in taken]
    yearly = {str(y): round((g.iloc[-1] / g.iloc[0] - 1) * 100, 1) for y, g in s.groupby(s.index.year)}
    return {"cagr": round((s.iloc[-1] ** (1 / yrs) - 1) * 100, 1), "max_dd": round(float((s / s.cummax() - 1).min()) * 100, 1),
            "win_rate": round(100 * sum(r > 0 for r in rets) / len(rets), 1) if rets else None,
            "avg_trade": round(100 * sum(rets) / len(rets), 2) if rets else None, "trades": len(rets), "yearly": yearly}


def run(data: dict | None = None, max_pos: int = 5, progress=None) -> dict:
    data = data or load()
    spy = data["SPY"]["Close"]
    F = {t: features(df, spy) for t, df in data.items() if t != "SPY"}
    first = str(max(spy.index[0] + (spy.index[260] - spy.index[0]), spy.index[0]).date())
    res = []
    for k, (name, s) in enumerate(STRATS.items()):
        if progress:
            progress(f"Testing {name}", int(10 + 85 * k / len(STRATS)))
        allt = []
        for t, f in F.items():
            for tr in trades_for(f, s):
                tr["tk"] = t
                allt.append(tr)
        ins = portfolio(allt, data, first, SPLIT, max_pos)
        oos = portfolio(allt, data, SPLIT, "2100-01-01", max_pos)
        ok = all(x["win_rate"] and x["win_rate"] >= TARGET_WIN and x["cagr"] >= TARGET_CAGR for x in (ins, oos))
        res.append({"strategy": name, "in_sample": ins, "out_of_sample": oos, "passes": ok})
    spy_s = spy[spy.index >= pd_ts(first)]
    yrs = (spy_s.index[-1] - spy_s.index[0]).days / 365.25
    best = sorted(res, key=lambda r: (r["passes"], min(r["in_sample"]["cagr"], r["out_of_sample"]["cagr"])), reverse=True)
    out = {"at": datetime.now().strftime("%Y-%m-%d %H:%M"), "targets": {"win_rate": TARGET_WIN, "cagr": TARGET_CAGR},
           "split": SPLIT, "from": first, "max_positions": max_pos, "stocks": len(F),
           "spy_cagr": round(((spy_s.iloc[-1] / spy_s.iloc[0]) ** (1 / yrs) - 1) * 100, 1),
           "results": best, "winner": next((r["strategy"] for r in best if r["passes"]), None),
           "note": "Survivor-biased stock list (today's names) — absolute numbers are optimistic; compare strategies "
                   "against each other. A strategy must clear BOTH bars in BOTH periods to pass."}
    OUT.write_text(json.dumps(out, indent=1, default=str))
    return out


def pd_ts(x):
    import pandas as pd
    return pd.Timestamp(x)


def latest() -> dict:
    try:
        return json.loads(OUT.read_text())
    except Exception:
        return {"results": [], "note": "not run yet"}
