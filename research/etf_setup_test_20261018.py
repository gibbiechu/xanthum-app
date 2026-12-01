"""ETF swing test 2026-10-18 (owner: "can include ETF too"). Rules fixed BEFORE running.
Universe: 77 liquid UNLEVERAGED US ETFs (research/etf_px_download.py: broad, sectors, industries/themes, countries, bonds,
commodities). Same harness as the stock tests: signal day-i close → enter day i+1 OPEN → exit day i+N CLOSE, 0.2% cost, one
position per ETF, liquid = ≥$20M/day. Edge = trade − all liquid ETF-days same month & hold; month-clustered 95% bands.
PASS: IS (2016–21) edge > 0, OOS (2022→) edge − band > 0, OOS net > 0, ≥60% of years positive, ≥100 OOS trades (fewer ETFs
than stocks → 100 not 200). 16 variants → ~1 can pass by luck. Also tests the rotation radar's own IN/OUT definitions."""
import sys, json, math
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bursa_strategy_search import dedupe

ROOT = Path(__file__).resolve().parent.parent
COST, SPLIT = 0.002, pd.Timestamp("2022-01-01")
px = pd.read_pickle(ROOT / "backtest_data_etf" / "etf_px.pkl")
F = {k: pd.DataFrame({t: d[k] for t, d in px.items()}).sort_index().astype(float) for k in ("Open", "High", "Low", "Close", "Volume")}
for k in F:
    if getattr(F[k].index, "tz", None) is not None:
        F[k].index = F[k].index.tz_localize(None)
O, H, L, C, V = (F[k] for k in ("Open", "High", "Low", "Close", "Volume"))
dates = C.index; spy = C["SPY"]
dv = (C * V).rolling(20).median().shift(1); liq = dv >= 20e6
s50, s100, s200 = C.rolling(50).mean(), C.rolling(100).mean(), C.rolling(200).mean()
up = (C > s200) & (s50 > s200)
r1 = C.pct_change(1, fill_method=None); sd20 = r1.rolling(20).std().shift(1); v20 = V.rolling(20).mean().shift(1)
d = C.diff(); g2 = d.clip(lower=0).ewm(alpha=.5, adjust=False).mean(); l2 = (-d.clip(upper=0)).ewm(alpha=.5, adjust=False).mean()
rsi2 = 100 - 100 / (1 + g2 / l2.replace(0, np.nan))
rs5 = C.pct_change(5, fill_method=None).sub(spy.pct_change(5), axis=0)
rs60 = C.pct_change(60, fill_method=None).sub(spy.pct_change(60), axis=0)
bc = lambda s: pd.DataFrame(np.repeat(s.values[:, None], C.shape[1], 1), index=dates, columns=C.columns)
spy_dip = bc(spy.pct_change(5) < -0.01); spy_flat = bc(spy.pct_change(5).abs() < 0.01)
hi20 = C.rolling(20).max().shift(1)
R = {n: C.shift(-n) / O.shift(-1) - 1 - COST for n in (5, 10, 20)}
me = pd.Series(dates, index=dates).groupby(dates.to_period("M")).transform("max").eq(pd.Series(dates, index=dates)).values
ME = bc(pd.Series(me, index=dates))
rk60 = C.pct_change(60, fill_method=None).where(liq).rank(axis=1, ascending=False)


def ev(name, sig, n):
    s = dedupe((sig & liq).fillna(False).values, n); rv = R[n].values; ok = s & np.isfinite(rv); ii, jj = np.nonzero(ok)
    if not len(ii):
        return None
    t = pd.DataFrame({"d": dates[ii], "r": rv[ii, jj], "tk": C.columns[jj]})
    b = R[n].where(liq); per = dates.to_period("M")
    bm = b.sum(1).groupby(per).sum() / b.notna().sum(1).groupby(per).sum()
    t["m"] = t.d.dt.to_period("M"); t["edge"] = t.r - t.m.map(bm); t["y"] = t.d.dt.year

    def blk(x):
        if not len(x):
            return {"n": 0}
        mon = x.groupby("m").edge.mean(); se = mon.std(ddof=1) / math.sqrt(len(mon)) if len(mon) > 2 else float("nan")
        return {"n": int(len(x)), "net": round(100 * x.r.mean(), 2), "win": round(100 * (x.r > 0).mean(), 1),
                "edge": round(100 * x.edge.mean(), 2), "band": round(196 * se, 2)}
    i_, o_ = blk(t[t.d < SPLIT]), blk(t[t.d >= SPLIT])
    yrs = {int(y): round(100 * g.edge.mean(), 2) for y, g in t.groupby("y")}
    py = sum(v > 0 for v in yrs.values()) / max(1, len(yrs))
    ok_ = bool(i_.get("n") and o_.get("n", 0) >= 100 and i_["edge"] > 0 and o_["net"] > 0 and o_["band"] == o_["band"]
               and o_["edge"] - o_["band"] > 0 and py >= 0.6)
    print(f"{'PASS' if ok_ else '    '} {name:62} IS n={i_.get('n',0):5} edge {i_.get('edge',0):+.2f} | OOS n={o_.get('n',0):5} "
          f"net {o_.get('net',0):+.2f}% win {o_.get('win',0):.0f}% edge {o_.get('edge',0):+.2f} (±{o_.get('band',0):.2f}) | yrs+ {py:.0%}", flush=True)
    return {"name": name, "hold": n, "IS": i_, "OOS": o_, "years": yrs, "pos_years": round(py, 2), "PASS": ok_}


V_ = [
    ("DIP (RSI2<10, uptrend), hold 5", (rsi2 < 10) & up, 5),
    ("DIP (RSI2<10, uptrend), hold 10", (rsi2 < 10) & up, 10),
    ("DIP + market also dipped (SPY 5d<-1%), hold 10", (rsi2 < 10) & up & spy_dip, 10),
    ("LEADER DIP (dip + RS60≥+5% vs SPY + SPY 5d<-1%), hold 10", (rsi2 < 10) & up & (rs60 >= 0.05) & spy_dip, 10),
    ("SHOCK (+4% on 2x vol), hold 20", (r1 >= 0.04) & (V >= 2 * v20), 20),
    ("SHOCK (≥3 sd up day on 2x vol), hold 20", (r1 >= 3 * sd20) & (V >= 2 * v20), 20),
    ("BREAKOUT (20d high, 1.5x vol, uptrend), hold 20", (C > hi20) & (V >= 1.5 * v20) & up, 20),
    ("ZONE TOUCH 200d (low ≤ 200d, ≥3% above 5d ago), hold 20", (L <= s200) & (C.shift(5) >= s200.shift(5) * 1.03) & (s50 > s200), 20),
    ("ZONE TOUCH 100d (low ≤ 100d, ≥3% above 5d ago, uptrend), hold 20",
     (L <= s100) & (C.shift(5) >= s100.shift(5) * 1.03) & up.shift(5, fill_value=False), 20),
    ("ROTATION IN (5d ≥1.5 pts ahead of SPY, SPY flat), hold 10", (rs5 >= 0.015) & spy_flat, 10),
    ("ROTATION IN (5d ≥1.5 pts ahead of SPY, SPY flat), hold 20", (rs5 >= 0.015) & spy_flat, 20),
    ("ROTATION OUT (5d ≥3 pts behind SPY, SPY flat) — bounce?, hold 10", (rs5 <= -0.03) & spy_flat, 10),
    ("ROTATION OUT (5d ≥3 pts behind SPY, SPY flat), hold 20", (rs5 <= -0.03) & spy_flat, 20),
    ("MOMENTUM top 5 by 60d return, monthly, hold 20", (rk60 <= 5) & ME, 20),
    ("MOMENTUM top 5 by 60d, uptrend only, monthly, hold 20", (rk60 <= 5) & ME & up, 20),
    ("REVERSAL bottom 5 by 60d return, monthly, hold 20", (C.pct_change(60, fill_method=None).where(liq).rank(axis=1) <= 5) & ME, 20),
]
res = [r for r in (ev(*v) for v in V_) if r]
(ROOT / "research" / "etf_setup_test_20261018_result.json").write_text(json.dumps(res, indent=1, default=str))
print("PASSED:", [r["name"] for r in res if r["PASS"]])
