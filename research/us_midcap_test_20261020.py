"""2026-10-20 MISS STUDY follow-up (owner: "the daily miss report is crazy, we missed too much").
Finding: 58 of 74 audited movers (78%) were OUTSIDE us_edge's universe (the 1,000 largest US stocks) — the tested lanes never
looked at them. Before widening the live universe, test the SAME live rules on the next ~1,500 stocks (SEC size ranks
1000–2600, data backtest_data_us_mid/ via research/us_px_download_mid.py). Rules NOT changed, nothing tuned on this data.
Harness = us_strategy_search.evaluate (next-open fill, 0.2% cost, edge vs all liquid stock-days same month & hold,
month-clustered bands, PASS = IS 2016–21 edge > 0, OOS 2022→ edge − band > 0, OOS net > 0, ≥60% years, ≥200 OOS trades).
Survivor-biased like the large-cap test (today's list) — mid/small caps are hit harder by this."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import us_strategy_search as uss

uss.D = uss.ROOT / "backtest_data_us_mid"
P = uss.panel()
O, H, L, C, V = (P[k] for k in ("Open", "High", "Low", "Close", "Volume"))
dates = C.index
spy = C["SPY"]
st = [c for c in C.columns if c != "SPY"]
O, H, L, C, V = O[st], H[st], L[st], C[st], V[st]
dv = (C * V).rolling(20).median().shift(1)
liq = (C >= 5) & (dv >= 20e6)
v20 = V.rolling(20).mean().shift(1)
r1 = C.pct_change(fill_method=None)
s50, s200 = C.rolling(50).mean(), C.rolling(200).mean()


def bc(s):
    return pd.DataFrame(np.repeat(s.values[:, None], len(st), 1), index=dates, columns=st)


shock = (r1 >= 0.08) & (V >= 2 * v20)
chain = shock & (shock.shift(1).rolling(60).sum() >= 1)
recent = shock.shift(5).rolling(21).sum() >= 1
rng8 = C.rolling(8).max().shift(1) / C.rolling(8).min().shift(1) - 1
flag = recent & (rng8 <= 0.15) & (C > C.rolling(8).max().shift(1)) & (V >= 1.5 * v20)
up40 = C.shift(10) / C.shift(50) - 1
rng10 = C.rolling(10).max().shift(1) / C.rolling(10).min().shift(1) - 1
htf = (up40 >= 0.80) & (rng10 <= 0.20) & (C > C.rolling(10).max().shift(1))
power = chain | flag | htf
dd60 = (C / C.rolling(60).max() - 1).shift(1)
vrev = shock & (dd60 <= -0.25)
small = shock & (dv <= 60e6)
r126 = C / C.shift(126) - 1
rk = r126.where(liq).rank(axis=1, pct=True)
rsl = (rk >= 0.95) & (C >= C.rolling(252).max().shift(1)) & bc(spy > spy.rolling(50).mean())
d = C.diff()
g2 = d.clip(lower=0).ewm(alpha=0.5, adjust=False).mean(); l2 = (-d.clip(upper=0)).ewm(alpha=0.5, adjust=False).mean()
rsi2 = 100 - 100 / (1 + g2 / l2.replace(0, np.nan))
rs60 = C.pct_change(60, fill_method=None).sub(spy.pct_change(60), axis=0)
spy5 = spy / spy.shift(5) - 1
dip = (rsi2 < 10) & (C > s200) & (s50 > s200)
ldip = dip & (rs60 >= 0.10) & bc(spy5 < -0.01)
R = {n: C.shift(-n) / O.shift(-1) - 1 - uss.COST for n in (10, 20, 40, 60)}

TESTS = [("SHOCK (live lane), hold 20", shock, 20), ("POWER (live lane), hold 40", power, 40),
         ("V-REVERSAL (live lane), hold 60", vrev, 60), ("SMALL SHOCK (live lane), hold 60", small, 60),
         ("RS LEADER (live lane; top 5% within mid caps), hold 60", rsl, 60),
         ("LEADER DIP (live lane), hold 10", ldip, 10), ("plain DIP, hold 10", dip, 10),
         ("SHOCK, hold 60", shock, 60)]
res = []
print(f"mid-cap panel: {len(st)} stocks, {dates[0].date()} → {dates[-1].date()}")
for name, sig, n in TESTS:
    r = uss.evaluate(name, sig, R[n], n, liq, dates)
    if r:
        res.append(r)
        o, i = r["out"], r["in"]
        print(f"{'PASS' if r['PASS'] else 'fail'}  {name:55} OOS n={o.get('n')} net {o.get('net')}% win {o.get('win')}% "
              f"edge {o.get('edge')} (±{o.get('band')}) | IS edge {i.get('edge')} | yrs+ {r['pos_years']}")
(uss.ROOT / "research" / "us_midcap_test_20261020_result.json").write_text(json.dumps(res, indent=1, default=str))
