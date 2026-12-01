"""Stress test of the only Bursa rule that passed (2026-10-13 strategy search): 52-WEEK-HIGH BREAKOUT ON VOLUME.
Signal: close ≥ highest close of the prior 252 days AND volume ≥ 1.5× 20-day average; price ≥ RM0.20, median value
≥ RM500k (or RM2M). Enter next open, exit after 20 trading days at the close (variants: −12% stop, 40 days).
Portfolio: RM100k, 10 slots of equal size, signals ranked by 6-month return when more than free slots, 0.5% round trip.
Compared with: equal-weight liquid Bursa universe (rebalanced daily) and KLCI (^KLSE)."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bursa_strategy_search import panel  # noqa: E402

COST = 0.005


def run(P, min_val=500_000, hold=20, stop=None, slots=10, start="2019-01-01", regime=False):
    O, H, L, C, V = P["Open"], P["High"], P["Low"], P["Close"], P["Volume"]
    val = (C * V).rolling(20).median().shift(1)
    liq = (C >= 0.20) & (val >= min_val)
    sig = (C >= C.rolling(252).max().shift(1)) & (V >= 1.5 * V.rolling(20).mean().shift(1)) & liq
    if regime:   # only open new trades while the equal-weight liquid Bursa index is above its own 200-day average
        ewr = C.pct_change().where(liq.shift(1)).mean(axis=1).fillna(0)
        idx = (1 + ewr).cumprod()
        ok = (idx > idx.rolling(200).mean()).values
        sig = sig & pd.DataFrame(np.repeat(ok[:, None], C.shape[1], 1), index=C.index, columns=C.columns)
    rank = C / C.shift(126) - 1
    dates = C.index
    cols = list(C.columns)
    o, h, l, c = O.values, H.values, L.values, C.values
    s, rk = sig.values, rank.values
    cash, pos, eq, trades = 100_000.0, [], [], []
    i0 = int(np.searchsorted(dates, pd.Timestamp(start)))
    for i in range(i0, len(dates) - 1):
        # exits at today's prices
        keep = []
        for p in pos:
            j = p["j"]
            px = c[i, j]
            if not np.isfinite(px):
                keep.append(p)
                continue
            hit = stop is not None and np.isfinite(l[i, j]) and l[i, j] <= p["stop"]
            if hit or i - p["i"] >= hold:
                ex = (min(o[i, j], p["stop"]) if hit and o[i, j] <= p["stop"] else p["stop"]) if hit else px
                cash += p["sh"] * ex * (1 - COST / 2)
                trades.append(ex / p["e"] - 1 - COST)
            else:
                keep.append(p)
        pos = keep
        # entries: today's signals → buy at tomorrow's open
        free = slots - len(pos)
        if free > 0:
            held = {p["j"] for p in pos}
            cand = [j for j in np.flatnonzero(s[i]) if j not in held and np.isfinite(o[i + 1, j]) and o[i + 1, j] > 0]
            cand.sort(key=lambda j: -(rk[i, j] if np.isfinite(rk[i, j]) else -9))
            nav = cash + sum(p["sh"] * (c[i, p["j"]] if np.isfinite(c[i, p["j"]]) else p["e"]) for p in pos)
            for j in cand[:free]:
                size = min(nav / slots, cash)
                if size < 1000:
                    break
                e = o[i + 1, j]
                sh = size * (1 - COST / 2) / e
                cash -= size
                pos.append({"j": j, "i": i + 1, "e": e, "sh": sh, "stop": e * (1 - stop) if stop else -1})
        nav = cash + sum(p["sh"] * (c[i, p["j"]] if np.isfinite(c[i, p["j"]]) else p["e"]) for p in pos)
        eq.append((dates[i], nav))
    e = pd.Series(dict(eq))
    return e, np.array(trades)


def stats(e: pd.Series, label: str, trades=None):
    yrs = (e.index[-1] - e.index[0]).days / 365.25
    cagr = (e.iloc[-1] / e.iloc[0]) ** (1 / yrs) - 1
    dd = (e / e.cummax() - 1).min()
    by = e.resample("YE").last().pct_change()
    by.iloc[0] = e.resample("YE").last().iloc[0] / e.iloc[0] - 1
    t = ""
    if trades is not None and len(trades):
        t = f" · {len(trades)} trades, win {100*(trades>0).mean():.0f}%, avg {100*trades.mean():+.2f}%"
    print(f"{label:46} CAGR {100*cagr:+6.1f}%  maxDD {100*dd:6.1f}%{t}")
    print(f"{'':46} by year: " + " | ".join(f"{d.year} {100*v:+.0f}%" for d, v in by.items()))
    return {"cagr": round(100 * cagr, 1), "maxdd": round(100 * dd, 1), "years": {d.year: round(100 * v, 1) for d, v in by.items()}}


if __name__ == "__main__":
    P = panel()
    out = {}
    for lab, kw in (("52w-high, RM500k, hold 20", {}), ("52w-high, RM500k, hold 20, stop -12%", {"stop": 0.12}),
                    ("52w-high, RM2M, hold 20", {"min_val": 2_000_000}), ("52w-high, RM2M, hold 40", {"min_val": 2_000_000, "hold": 40}),
                    ("52w-high, RM500k, hold 40", {"hold": 40}),
                    ("REGIME 52w-high, RM500k, hold 20", {"regime": True}),
                    ("REGIME 52w-high, RM500k, hold 20, stop -12%", {"regime": True, "stop": 0.12}),
                    ("REGIME 52w-high, RM2M, hold 20", {"regime": True, "min_val": 2_000_000})):
        e, t = run(P, **kw)
        out[lab] = stats(e, lab, t)
    C, V = P["Close"], P["Volume"]
    liq = (C >= 0.20) & ((C * V).rolling(20).median().shift(1) >= 500_000)
    ew = C.pct_change().where(liq.shift(1)).mean(axis=1).fillna(0)
    ew = (1 + ew[ew.index >= "2019-01-01"]).cumprod() * 100_000
    out["equal-weight liquid Bursa"] = stats(ew, "benchmark: equal-weight liquid Bursa")
    try:
        import yfinance as yf
        k = yf.download("^KLSE", start="2019-01-01", progress=False, auto_adjust=True)["Close"].squeeze().dropna()
        out["KLCI"] = stats(k / k.iloc[0] * 100_000, "benchmark: KLCI (price index)")
    except Exception as ex:
        print("KLCI download failed", ex)
    import json
    (Path(__file__).resolve().parent / "bursa_52w_portfolio_result.json").write_text(json.dumps(out, indent=1, default=str))
