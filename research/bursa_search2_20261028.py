"""Bursa strategy search #2 (2026-10-28, owner: "I hand all Bursa decisions to you; find the most suitable strategy").
Data: backtest_data_my2 (1,047 Bursa stocks incl. listings since 2016, Yahoo daily to 2026-10-27; delisted names still
missing = survivor bias). Same harness/rules as bursa_strategy_search.py (fixed before running): signal at close i ->
enter open i+1 -> exit close i+N, 0.5% round trip, liquid = price >= RM0.20 & median 20d traded value >= RM500k,
edge vs all liquid stock-days same month & hold, month-clustered 95% bands, IS 2017-2022 / OOS 2023->.
PASS = IS edge > 0, OOS edge - band > 0, OOS net > 0, >= 60% of years positive, >= 100 OOS trades."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "research"))
import bursa_strategy_search as B
B.SPLIT = pd.Timestamp("2023-01-01")

def panel():
    px = {}
    for f in sorted((ROOT / "backtest_data_my2").glob("px_*.pkl")): px.update(pd.read_pickle(f))
    cols = {k: pd.DataFrame({t: d[k] for t, d in px.items()}) for k in ("Open", "High", "Low", "Close", "Volume")}
    for k in cols:
        if getattr(cols[k].index, "tz", None) is not None: cols[k].index = cols[k].index.tz_localize(None)
        cols[k] = cols[k].sort_index().astype(float)
        cols[k] = cols[k][(cols[k].index >= "2016-11-01") & (cols[k].index < "2026-10-28")]
    return cols

def build():
    P = panel(); O, H, L, C, V = (P[k] for k in ("Open", "High", "Low", "Close", "Volume"))
    dates = C.index
    val = (C * V).rolling(20).median().shift(1)
    liq = (C >= 0.20) & (val >= 500_000)
    s20, s50, s200 = (C.rolling(n).mean() for n in (20, 50, 200))
    up = (C > s200) & (s50 > s200)
    r1 = C.pct_change(1)
    v20 = V.rolling(20).mean().shift(1)
    d = C.diff()
    g2 = d.clip(lower=0).ewm(alpha=.5, adjust=False).mean(); l2 = (-d.clip(upper=0)).ewm(alpha=.5, adjust=False).mean()
    rsi2 = 100 - 100 / (1 + g2 / l2.replace(0, np.nan))
    nbar = C.notna().cumsum()
    hi252 = C.rolling(252, min_periods=60).max().shift(1)          # young listings: high since listing (>=60 bars)
    hi60 = C.rolling(60).max().shift(1); hi20 = C.rolling(20).max().shift(1)
    gap = O / C.shift(1) - 1
    # equal-weight liquid market index
    mret = r1.where(liq.shift(1)).clip(-0.5, 0.5).mean(1).fillna(0)
    midx = (1 + mret).cumprod()
    mkt_up = pd.DataFrame(np.repeat((midx > midx.rolling(200).mean()).values[:, None], C.shape[1], 1), index=dates, columns=C.columns)
    m5 = midx.pct_change(5)
    mdip = pd.DataFrame(np.repeat((m5 < -0.01).values[:, None], C.shape[1], 1), index=dates, columns=C.columns)
    rs60 = C.pct_change(60).sub(midx.pct_change(60), axis=0)
    rs126rk = C.pct_change(126).where(liq).rank(axis=1, pct=True)
    fw = {n: {"hold": n, "R": C.shift(-n) / O.shift(-1) - 1 - B.COST} for n in (5, 10, 20, 40, 60)}
    V_ = []
    h52 = (C >= hi252) & (nbar >= 60) & (V >= 1.5 * v20)
    for n in (20, 40, 60):
        V_.append((f"A 52w-high(or since listing) 1.5x vol, hold {n}", h52, n))
        V_.append((f"A2 52w-high 1.5x vol + market>200d, hold {n}", h52 & mkt_up, n))
        V_.append((f"B 52w-high + RS126 top 20%, hold {n}", h52 & (rs126rk >= 0.8), n))
    shock = (r1 >= 0.08) & (V >= 2 * v20)
    for n in (10, 20, 40):
        V_.append((f"C shock +8% 2x vol, hold {n}", shock, n))
        V_.append((f"C2 shock +8% 2x vol, closes top third of range, hold {n}", shock & ((C - L) / (H - L).replace(0, np.nan) >= 0.67), n))
        V_.append((f"D V-reversal (>=25% below 60d high, +8% 2x vol), hold {n}", shock & (C.shift(1) <= 0.75 * hi60), n))
    for n in (5, 10, 20):
        V_.append((f"E leader dip RSI2<10 up RS60>=+10% mkt5d<-1%, hold {n}", (rsi2 < 10) & up & (rs60 >= 0.10) & mdip, n))
        V_.append((f"F plain dip RSI2<10 uptrend, hold {n}", (rsi2 < 10) & up, n))
    z200 = (L <= s200 * 1.01) & (C >= s200 * 0.98) & (s50 > s200) & (C.shift(10) >= s200 * 1.08)
    for n in (10, 20, 40):
        V_.append((f"G 200-day zone touch in uptrend, hold {n}", z200, n))
    for n in (20, 40, 60):
        V_.append((f"H 60d breakout 3x vol price>=RM0.50, hold {n}", (C > hi60) & (V >= 3 * v20) & (C >= 0.5), n))
        V_.append((f"L turnaround: cross above 200d after >=120d below, 2x vol, hold {n}",
                   (C > s200) & (C.shift(1) <= s200.shift(1)) & ((C < s200).rolling(120).sum().shift(1) >= 110) & (V >= 2 * v20), n))
    for n in (10, 20):
        V_.append((f"K gap>=4% and hold (close>=open) 2x vol, hold {n}", (gap >= 0.04) & (C >= O) & (V >= 2 * v20), n))
        V_.append((f"M 20d breakout 2x vol uptrend + market>200d, hold {n}", (C > hi20) & (V >= 2 * v20) & up & mkt_up, n))
    return V_, fw, liq, dates

def main():
    V_, fw, liq, dates = build()
    res = []
    for name, sig, n in V_:
        r = B.evaluate(name, sig, fw[n], liq, dates)
        if not r: continue
        res.append(r); o, i = r["out"], r["in"]
        print(f"{'PASS' if r['PASS'] else '    '} {name:60} IS n={i.get('n',0):5} edge {i.get('edge',0):+.2f} | OOS n={o.get('n',0):5} "
              f"net {o.get('net',0):+.2f}% win {o.get('win',0):.0f}% edge {o.get('edge',0):+.2f} (±{o.get('band',0):.2f}) yrs+ {r['pos_years']:.0%}", flush=True)
    (ROOT / "research/bursa_search2_20261028_result.json").write_text(json.dumps(res, indent=1, default=str))
    print("PASSED:", [r["name"] for r in res if r["PASS"]])

if __name__ == "__main__":
    main()
