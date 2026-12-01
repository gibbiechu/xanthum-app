"""Swing-engine refinement round 2026-10-18 (owner: "can we improve the swing trade engine more?").
Same harness as us_strategy_search.py (next-open fill, 0.2% cost, edge vs same-month liquid baseline, month-clustered bands).
Only refines the two setups that PASSED on 10-13 (SHOCK, DIP) + tests the Morning Scan's own filters as add-ons.
Adoption rule fixed before running: a refinement is adopted only if it raises the IN-SAMPLE (2016-21) edge vs its parent AND its
OOS (2022→) edge is not lower than the parent's. Survivor-biased universe (today's largest US stocks)."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel, evaluate, COST, ROOT

P = panel()
O, H, L, C, V = P["Open"], P["High"], P["Low"], P["Close"], P["Volume"]
dates = C.index; spy = C["SPY"]
st = [c for c in C.columns if c != "SPY"]
O, H, L, C, V = O[st], H[st], L[st], C[st], V[st]
dv = (C * V).rolling(20).median().shift(1)
liq = (C >= 5) & (dv >= 20e6)
s20, s50, s200 = C.rolling(20).mean(), C.rolling(50).mean(), C.rolling(200).mean()
up = (C > s200) & (s50 > s200)
r1, r5 = C.pct_change(1, fill_method=None), C.pct_change(5, fill_method=None)
r60 = C.pct_change(60, fill_method=None)
v20 = V.rolling(20).mean().shift(1)
d = C.diff()
g2 = d.clip(lower=0).ewm(alpha=1/2, adjust=False).mean(); l2 = (-d.clip(upper=0)).ewm(alpha=1/2, adjust=False).mean()
rsi2 = 100 - 100 / (1 + g2 / l2.replace(0, np.nan))
pos = (C - L) / (H - L).replace(0, np.nan)
gap = O / C.shift(1) - 1
bc = lambda s: pd.DataFrame(np.repeat(s.values[:, None], C.shape[1], 1), index=dates, columns=C.columns)
mkt_up = bc(spy > spy.rolling(200).mean())
spy_r5 = bc(spy.pct_change(5))
rs60 = r60.sub(spy.pct_change(60), axis=0)
R = {n: C.shift(-n) / O.shift(-1) - 1 - COST for n in (5, 10, 20)}
shock = (r1 >= 0.08) & (V >= 2 * v20)
dip = (rsi2 < 10) & up
V_ = [
 ("SHOCK parent, hold 20", shock, 20),
 ("SHOCK + closes top half of day", shock & (pos >= 0.5), 20),
 ("SHOCK + closes top 25%", shock & (pos >= 0.75), 20),
 ("SHOCK + above 200d", shock & (C > s200), 20),
 ("SHOCK + SPY>200d", shock & mkt_up, 20),
 ("SHOCK + gap-up open ≥4% (news gap)", shock & (gap >= 0.04), 20),
 ("SHOCK 8-20% only (not blow-off)", shock & (r1 < 0.20), 20),
 ("SHOCK + 3x volume", (r1 >= 0.08) & (V >= 3 * v20), 20),
 ("SHOCK + was below 50d before (fresh start)", shock & (C.shift(1) < s50.shift(1)), 20),
 ("SHOCK parent, hold 10", shock, 10),
 ("DIP parent, hold 10", dip, 10),
 ("DIP RSI2<5", (rsi2 < 5) & up, 10),
 ("DIP + SPY>200d", dip & mkt_up, 10),
 ("DIP + strong RS (top: 60d beats SPY by 10%)", dip & (rs60 >= 0.10), 10),
 ("DIP + not a crash (5d > -10%)", dip & (r5 > -0.10), 10),
 ("DIP + market also dipped (SPY 5d < -1%)", dip & (spy_r5 < -0.01), 10),
 ("DIP + close above 50d", dip & (C > s50), 10),
 ("DIP parent, hold 5", dip, 5),
]
out = []
for name, sig, n in V_:
    r = evaluate(name, sig, R[n], n, liq, dates)
    if not r: continue
    out.append(r); i, o = r["in"], r["out"]
    print(f"{name:48} h{n:<2} IS n={i.get('n',0):6} edge {i.get('edge',0):+.2f} | OOS n={o.get('n',0):6} net {o.get('net',0):+.2f}% "
          f"win {o.get('win',0):.0f}% edge {o.get('edge',0):+.2f} (±{o.get('band',0):.2f}) yrs+ {r['pos_years']:.0%}", flush=True)
(ROOT / "research" / "us_swing_refine_20261018_result.json").write_text(json.dumps(out, indent=1, default=str))
