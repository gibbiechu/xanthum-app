"""Bursa strategy search 2026-10-13 (owner: "no edge = doesn't work; keep making strategies and testing, find which to apply").

Same discipline as the US strategy_search: rules decided BEFORE looking at results, pass/fail judged on data the choice
never saw.
  Data   : backtest_data/px_*.pkl — ~690 Bursa stocks, Yahoo daily OHLCV ~8y (to 2026-10-02). Survivor-biased: delisted
           stocks are missing, which flatters dip-buying the most. Treat any pass as "worth paper-trading", not proof.
  Fills  : signal on day-i close → enter day i+1 OPEN → exit day i+N CLOSE (fixed holding period, no stop: fewer knobs).
           0.5% round-trip cost. One position per stock at a time.
  Liquid : price ≥ RM0.20 and median traded value over the prior 20 days ≥ RM500k (variants also ≥ RM2M).
  Edge   : trade return − average return of ALL liquid stock-days with the same holding period (the "buy anything" baseline).
  Bands  : clustered by calendar month (signals bunch in sell-offs; per-trade bands would be far too optimistic).
  PASS   : in-sample 2018–2022 edge > 0 AND out-of-sample 2023→ edge − 95% band > 0 AND OOS net return > 0
           AND ≥ 60% of years with positive edge AND ≥ 100 OOS trades.
  With ~40 variants, about 2 can pass by luck at 95% — a pass must ALSO make economic sense and then survive live paper.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "backtest_data"
COST = 0.005
SPLIT = pd.Timestamp("2023-01-01")


def panel():
    px = {}
    for f in sorted(D.glob("px_*.pkl")):
        px.update(pd.read_pickle(f))
    cols = {}
    for k in ("Open", "High", "Low", "Close", "Volume"):
        cols[k] = pd.DataFrame({tk: df[k] for tk, df in px.items()})
    idx = cols["Close"].index
    if getattr(idx, "tz", None) is not None:
        for k in cols:
            cols[k].index = cols[k].index.tz_localize(None)
    return {k: v.sort_index().astype(float) for k, v in cols.items()}


def dedupe(sig: np.ndarray, hold: int) -> np.ndarray:
    """One position per stock at a time: drop signals while a previous trade (entry i+1 .. exit i+hold) is still open."""
    out = np.zeros_like(sig)
    for j in range(sig.shape[1]):
        nxt = -1
        for i in np.flatnonzero(sig[:, j]):
            if i > nxt:
                out[i, j] = True
                nxt = i + hold
    return out


def evaluate(name, sig_df, fwd, base_mask, dates):
    hold = fwd["hold"]
    R = fwd["R"]
    sig = dedupe((sig_df & base_mask).fillna(False).values, hold)
    rv = R.values
    ok = sig & np.isfinite(rv)
    ii, jj = np.nonzero(ok)
    rets = rv[ii, jj]
    tdates = dates[ii]
    bmask = base_mask.values & np.isfinite(rv)
    # baseline per month (average of all liquid stock-days in that month)
    bdf = pd.Series(np.where(bmask, rv, np.nan).sum(1) / np.maximum(bmask.sum(1), 1), index=dates)
    bcnt = pd.Series(bmask.sum(1), index=dates)
    if len(rets) == 0:
        return None
    t = pd.DataFrame({"d": tdates, "r": rets})
    t["m"] = t.d.dt.to_period("M")
    t["y"] = t.d.dt.year
    bm = (bdf * bcnt).groupby(dates.to_period("M")).sum() / bcnt.groupby(dates.to_period("M")).sum()
    t["edge"] = t.r - t.m.map(bm)

    def block(x):
        if len(x) == 0:
            return {"n": 0}
        mon = x.groupby("m")["edge"].mean()
        se = mon.std(ddof=1) / math.sqrt(len(mon)) if len(mon) > 2 else float("nan")
        return {"n": int(len(x)), "net": round(100 * x.r.mean(), 2), "win": round(100 * (x.r > 0).mean(), 1),
                "edge": round(100 * x.edge.mean(), 2), "band": round(196 * se, 2), "months": int(len(mon))}
    ins, oos = block(t[t.d < SPLIT]), block(t[t.d >= SPLIT])
    years = {int(y): round(100 * g.edge.mean(), 2) for y, g in t.groupby("y")}
    pos_years = sum(v > 0 for v in years.values()) / max(1, len(years))
    passed = bool(ins.get("n") and oos.get("n", 0) >= 100 and ins["edge"] > 0 and oos["net"] > 0
                  and oos["edge"] - (oos["band"] if oos["band"] == oos["band"] else 99) > 0 and pos_years >= 0.6)
    return {"name": name, "hold": hold, "in": ins, "out": oos, "years": years, "pos_years": round(pos_years, 2), "PASS": passed}


def main():
    P = panel()
    O, H, L, C, V = P["Open"], P["High"], P["Low"], P["Close"], P["Volume"]
    dates = C.index
    val = (C * V).rolling(20).median().shift(1)
    liq = (C >= 0.20) & (val >= 500_000)
    liq2 = (C >= 0.20) & (val >= 2_000_000)
    s20, s50, s200 = C.rolling(20).mean(), C.rolling(50).mean(), C.rolling(200).mean()
    up = (C > s200) & (s50 > s200)
    r1, r3, r5 = C.pct_change(1), C.pct_change(3), C.pct_change(5)
    v20 = V.rolling(20).mean().shift(1)
    d = C.diff()
    g2 = d.clip(lower=0).ewm(alpha=1 / 2, adjust=False).mean()
    l2 = (-d.clip(upper=0)).ewm(alpha=1 / 2, adjust=False).mean()
    rsi2 = 100 - 100 / (1 + g2 / l2.replace(0, np.nan))
    hi252 = C.rolling(252).max().shift(1)
    hi20 = C.rolling(20).max().shift(1)
    v60 = V.rolling(60).mean().shift(5)
    v5 = V.rolling(5).mean()
    gap = O / C.shift(1) - 1

    fwds = {}
    for n in (3, 5, 10, 20, 40):
        fwds[n] = {"hold": n, "R": C.shift(-n) / O.shift(-1) - 1 - COST}

    V_ = []   # (name, signal, hold, base)
    for x in (0.06, 0.10):
        for n in (3, 5, 10):
            V_.append((f"A dip {int(x*100)}% in 3d, uptrend, hold {n}", (r3 <= -x) & up, n, liq))
    for th in (5, 10):
        for n in (3, 5):
            V_.append((f"B RSI2<{th}, uptrend, hold {n}", (rsi2 < th) & up, n, liq))
    for n in (3, 5, 10):
        V_.append((f"C 1-day crash ≤-7% on 2x vol, hold {n}", (r1 <= -0.07) & (V >= 2 * v20), n, liq))
    for n in (10, 20):
        V_.append((f"D gap-up ≥4% green on 3x vol, hold {n}", (gap >= 0.04) & (C > O) & (V >= 3 * v20), n, liq))
        V_.append((f"D2 gap-up ≥4% green on 3x vol, liquid RM2M, hold {n}", (gap >= 0.04) & (C > O) & (V >= 3 * v20), n, liq2))
    for n in (20, 40):
        V_.append((f"E 52w-high on 1.5x vol, hold {n}", (C >= hi252) & (V >= 1.5 * v20), n, liq))
        V_.append((f"E2 52w-high on 1.5x vol, liquid RM2M, hold {n}", (C >= hi252) & (V >= 1.5 * v20), n, liq2))
    for n in (10, 20):
        V_.append((f"F quiet accumulation (5d vol ≥2x 60d, |5d ret|<3%), hold {n}", (v5 >= 2 * v60) & (r5.abs() < 0.03), n, liq))
        V_.append((f"G pullback to 20d in strong uptrend, hold {n}",
                   (C > s50) & (s50 > s200) & (L <= s20) & (C > s20) & (r5 < 0), n, liq))
        V_.append((f"H 20d breakout on 2x vol, uptrend, hold {n}", (C > hi20) & (V >= 2 * v20) & up, n, liq))
    for n in (5, 10):
        V_.append((f"I down 5 days in a row, uptrend, hold {n}",
                   (d < 0).rolling(5).sum().eq(5) & up, n, liq))
        V_.append((f"J weak close after big up day (fade) — LONG next day, hold {n}",
                   (r1 >= 0.08) & ((C - L) / (H - L).replace(0, np.nan) < 0.3), n, liq))

    # cross-sectional monthly portfolios (rebalance on the last trading day of each month, hold ~20 days)
    month_end = pd.Series(dates, index=dates).groupby(dates.to_period("M")).transform("max").eq(pd.Series(dates, index=dates)).values
    me = pd.DataFrame(np.repeat(month_end[:, None], C.shape[1], 1), index=dates, columns=C.columns)
    mom = C.shift(21) / C.shift(126) - 1
    vol60 = r1.rolling(60).std()
    rev1m = C.pct_change(21)

    def top_decile(score, high=True):
        sc = score.where(liq)
        rk = sc.rank(axis=1, pct=True)
        return (rk >= 0.9) if high else (rk <= 0.1)
    V_.append(("K momentum 6m (skip 1m) top 10%, monthly", top_decile(mom) & me, 20, liq))
    V_.append(("L low-volatility 60d bottom 10%, monthly", top_decile(-vol60) & me, 20, liq))
    V_.append(("M 1-month losers bottom 10% (reversal), monthly", top_decile(rev1m, high=False) & me, 20, liq))
    V_.append(("N momentum 6m top 10% AND low-vol half, monthly",
               top_decile(mom) & (vol60.where(liq).rank(axis=1, pct=True) <= 0.5) & me, 20, liq))

    # post-earnings drift on the 52 stocks with real report dates: day after the report gaps up ≥3% → hold 20
    real = json.load(open(D / "earnings_dates.json"))
    pe = pd.DataFrame(False, index=dates, columns=C.columns)
    for tk, ds in real.items():
        if tk not in pe.columns:
            continue
        for s in ds:
            k = int(np.searchsorted(dates, pd.Timestamp(s)))
            if k + 1 < len(dates):
                pe.iat[k + 1, pe.columns.get_loc(tk)] = True
    for n in (10, 20):
        V_.append((f"O post-earnings gap ≥3% up (real dates, 52 stocks), hold {n}", pe & (gap >= 0.03), n, liq))

    res = []
    for name, sig, n, base in V_:
        r = evaluate(name, sig, fwds[n], base, dates)
        if r:
            res.append(r)
            o, i = r["out"], r["in"]
            print(f"{'PASS' if r['PASS'] else '    '} {name:62} IS n={i.get('n',0):5} edge {i.get('edge',0):+.2f} | "
                  f"OOS n={o.get('n',0):5} net {o.get('net',0):+.2f}% win {o.get('win',0):.0f}% edge {o.get('edge',0):+.2f} "
                  f"(±{o.get('band',0):.2f}) | yrs+ {r['pos_years']:.0%}", flush=True)
    (ROOT / "research" / "bursa_strategy_search_result.json").write_text(json.dumps(res, indent=1, default=str))
    print("PASSED:", [r["name"] for r in res if r["PASS"]])


if __name__ == "__main__":
    main()
