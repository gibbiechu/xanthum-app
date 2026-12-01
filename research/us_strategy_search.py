"""US swing strategy search 2026-10-13 (owner: "update all backtests, think of better strategies to improve overall").
Rules written BEFORE running; pass/fail judged on data the choice never saw.
  Data   : backtest_data_us/px_*.pkl — ~976 largest US stocks today (SEC size order) + SPY, Yahoo daily OHLCV 2015-06→now.
           SURVIVOR-BIASED (today's winners only) — flatters every long rule; compare variants with each other and with the
           "buy anything" baseline, never read the raw return as a promise.
  Fills  : signal on day-i close → enter day i+1 OPEN → exit day i+N CLOSE. 0.2% round trip. One position per stock at a time.
  Liquid : price ≥ $5 and median $ volume (20d) ≥ $20M.
  Edge   : trade return − average return of ALL liquid stock-days with the same holding period (same month).
  Bands  : clustered by month. PASS: IS (2016–2021) edge > 0 AND OOS (2022→) edge − 95% band > 0 AND OOS net > 0 AND
           ≥ 60% of years with positive edge AND ≥ 200 OOS trades. ~30 variants → 1–2 can pass by luck.
"""
from __future__ import annotations
import json, math, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bursa_strategy_search import dedupe   # same one-position-per-stock logic

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "backtest_data_us"
COST = 0.002
SPLIT = pd.Timestamp("2022-01-01")


def panel():
    px = {}
    for f in sorted(D.glob("px_*.pkl")):
        px.update(pd.read_pickle(f))
    cols = {k: pd.DataFrame({tk: df[k] for tk, df in px.items()}) for k in ("Open", "High", "Low", "Close", "Volume")}
    for k in cols:
        if getattr(cols[k].index, "tz", None) is not None:
            cols[k].index = cols[k].index.tz_localize(None)
    out = {k: v.sort_index().astype("float64") for k, v in cols.items()}
    try:                                  # 2026-11-14 sealed holdout: research never sees 2025→ unless LAB_UNSEAL=<setup>
        from lab.holdout import clip
        out = clip(out)
    except Exception as e:
        print("[lab] holdout not applied:", e, flush=True)
    return out


def evaluate(name, sig_df, R, hold, base_mask, dates):
    sig = dedupe((sig_df & base_mask).fillna(False).values, hold)
    rv = R.values
    ok = sig & np.isfinite(rv)
    ii, jj = np.nonzero(ok)
    if len(ii) == 0:
        return None
    t = pd.DataFrame({"d": dates[ii], "r": rv[ii, jj]})
    bmask = base_mask.values & np.isfinite(rv)
    bsum = pd.Series(np.where(bmask, rv, 0).sum(1), index=dates)
    bcnt = pd.Series(bmask.sum(1), index=dates)
    per = dates.to_period("M")
    bm = bsum.groupby(per).sum() / bcnt.groupby(per).sum()
    t["m"] = t.d.dt.to_period("M")
    t["y"] = t.d.dt.year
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
    passed = bool(ins.get("n") and oos.get("n", 0) >= 200 and ins["edge"] > 0 and oos["net"] > 0
                  and oos["edge"] - (oos["band"] if oos["band"] == oos["band"] else 99) > 0 and pos_years >= 0.6)
    return {"name": name, "hold": hold, "in": ins, "out": oos, "years": years, "pos_years": round(pos_years, 2), "PASS": passed}


def main():
    P = panel()
    O, H, L, C, V = P["Open"], P["High"], P["Low"], P["Close"], P["Volume"]
    dates = C.index
    spy = C["SPY"]
    stocks = [c for c in C.columns if c != "SPY"]
    O, H, L, C, V = O[stocks], H[stocks], L[stocks], C[stocks], V[stocks]
    dv = (C * V).rolling(20).median().shift(1)
    liq = (C >= 5) & (dv >= 20e6)
    s50, s200 = C.rolling(50).mean(), C.rolling(200).mean()
    up = (C > s200) & (s50 > s200)
    r1, r5 = C.pct_change(1, fill_method=None), C.pct_change(5, fill_method=None)
    v20 = V.rolling(20).mean().shift(1)
    d = C.diff()
    g14 = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(); l14 = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rsi14 = 100 - 100 / (1 + g14 / l14.replace(0, np.nan))
    g2 = d.clip(lower=0).ewm(alpha=1 / 2, adjust=False).mean(); l2 = (-d.clip(upper=0)).ewm(alpha=1 / 2, adjust=False).mean()
    rsi2 = 100 - 100 / (1 + g2 / l2.replace(0, np.nan))
    hi252, hi20 = C.rolling(252).max().shift(1), C.rolling(20).max().shift(1)
    gap = O / C.shift(1) - 1
    pos_in_day = (C - L) / (H - L).replace(0, np.nan)
    mkt_up = pd.DataFrame(np.repeat((spy > spy.rolling(200).mean()).values[:, None], C.shape[1], 1), index=dates, columns=C.columns)
    no_chase = r5 < 0.15
    R = {n: C.shift(-n) / O.shift(-1) - 1 - COST for n in (5, 10, 20, 40)}

    V_ = []
    for n in (10, 20):
        V_.append((f"A trend rule (C>50>200, RSI 45-70), hold {n}", (C > s50) & up & (rsi14 >= 45) & (rsi14 <= 70), n))
        V_.append((f"B 20d breakout 1.5x vol, uptrend, hold {n}", (C > hi20) & (V >= 1.5 * v20) & up, n))
        V_.append((f"B2 20d breakout 2x vol, uptrend + SPY>200d, hold {n}", (C > hi20) & (V >= 2 * v20) & up & mkt_up, n))
    for n in (20, 40):
        V_.append((f"C 52w-high 1.5x vol, hold {n}", (C >= hi252) & (V >= 1.5 * v20), n))
        V_.append((f"C2 52w-high 1.5x vol + SPY>200d, hold {n}", (C >= hi252) & (V >= 1.5 * v20) & mkt_up, n))
        V_.append((f"D power gap ≥5% on 3x vol, closes top half, hold {n}", (gap >= 0.05) & (V >= 3 * v20) & (pos_in_day >= 0.5), n))
        V_.append((f"D2 power gap + above 200d, hold {n}", (gap >= 0.05) & (V >= 3 * v20) & (pos_in_day >= 0.5) & (C > s200), n))
        V_.append((f"E shock up ≥8% on 2x vol, hold {n}", (r1 >= 0.08) & (V >= 2 * v20), n))
        V_.append((f"J 52w-high 1.5x vol + no chase + SPY>200d, hold {n}", (C >= hi252) & (V >= 1.5 * v20) & no_chase & mkt_up, n))
    for n in (5, 10):
        V_.append((f"E2 shock up ≥8% but closed bottom 30% (fade), hold {n}", (r1 >= 0.08) & (V >= 2 * v20) & (pos_in_day < 0.3), n))
        V_.append((f"F chase: +15% in 5d & above 50d, hold {n}", (r5 >= 0.15) & (C > s50), n))
        V_.append((f"G RSI2<10 in uptrend (dip), hold {n}", (rsi2 < 10) & up, n))
        V_.append((f"I drop ≤-8% on 2x vol in uptrend (overreaction), hold {n}", (r1 <= -0.08) & (V >= 2 * v20) & up, n))
    me = pd.Series(dates, index=dates).groupby(dates.to_period("M")).transform("max").eq(pd.Series(dates, index=dates)).values
    ME = pd.DataFrame(np.repeat(me[:, None], C.shape[1], 1), index=dates, columns=C.columns)
    mom = C.shift(21) / C.shift(126) - 1
    rk = mom.where(liq).rank(axis=1, pct=True)
    V_.append(("H momentum 6m (skip 1m) top 10%, monthly, hold 20", (rk >= 0.9) & ME, 20))
    V_.append(("H2 momentum top 10% + SPY>200d, monthly, hold 20", (rk >= 0.9) & ME & mkt_up, 20))

    res = []
    for name, sig, n in V_:
        r = evaluate(name, sig, R[n], n, liq, dates)
        if r:
            res.append(r)
            o, i = r["out"], r["in"]
            print(f"{'PASS' if r['PASS'] else '    '} {name:58} IS n={i.get('n',0):6} edge {i.get('edge',0):+.2f} | "
                  f"OOS n={o.get('n',0):6} net {o.get('net',0):+.2f}% win {o.get('win',0):.0f}% edge {o.get('edge',0):+.2f} "
                  f"(±{o.get('band',0):.2f}) | yrs+ {r['pos_years']:.0%}", flush=True)
    (ROOT / "research" / "us_strategy_search_result.json").write_text(json.dumps(res, indent=1, default=str))
    print("PASSED:", [r["name"] for r in res if r["PASS"]])


if __name__ == "__main__":
    main()
