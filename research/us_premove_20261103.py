"""Pre-move footprint study 2026-11-03 (owner: "identify it BEFORE it flies").
Target: a JUMP = close >= +8% vs prior close on >=2x 20d volume, within the next 3 sessions (t+1..t+3), liquid stocks.
Features are all known at close of day t. Lift = hit rate with feature / base hit rate. OOS = 2022->."""
import sys
import numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel

P = panel()
C, H, L, V = P["Close"], P["High"], P["Low"], P["Volume"]
spy = C["SPY"]
dv = (C * V).rolling(20).median()
liquid = (C >= 5) & (dv >= 20e6)
ret = C.pct_change()
jump = (ret >= .08) & (V >= 2 * V.rolling(20).mean().shift(1))
fut = sum(jump.shift(-k).fillna(False).astype(int) for k in (1, 2, 3)) > 0
atr_s = (H - L).rolling(10).mean() / C
atr_l = (H - L).rolling(60).mean() / C
comp = atr_s / atr_l < 0.7
up = V.where(ret > 0, 0).rolling(10).sum()
dn = V.where(ret < 0, 0).rolling(10).sum()
accum = up / dn.replace(0, np.nan) >= 1.5
hi52 = C >= 0.95 * C.rolling(252).max()
rs = C.pct_change(60).sub(spy.pct_change(60), axis=0) >= 0.10
dry = V.rolling(5).mean() / V.rolling(60).mean() < 0.8
base_ok = liquid & ~jump
oos = np.asarray(C.index >= pd.Timestamp("2022-01-01"))


def rate(mask, name):
    m = (mask & base_ok).values
    f = fut.values
    res = {}
    for lab, sel in (("ALL", np.ones(len(C), bool)), ("OOS", oos)):
        mm = m[sel]
        ff = f[sel]
        n = int(mm.sum())
        hit = ff[mm].mean() if n else float("nan")
        res[lab] = (n, hit)
    print(f"{name:30s} n={res['ALL'][0]:>9,} hit {res['ALL'][1]*100:5.2f}%  | OOS n={res['OOS'][0]:>9,} hit {res['OOS'][1]*100:5.2f}%")
    return res


allm = pd.DataFrame(True, index=C.index, columns=C.columns)
b = rate(allm, "BASE (any liquid stock-day)")
for name, m in [("compression", comp), ("accumulation", accum), ("near 52w high", hi52),
                ("RS +10% vs SPY", rs), ("volume dry-up", dry),
                ("comp+accum", comp & accum), ("comp+accum+hi52", comp & accum & hi52),
                ("comp+hi52+rs", comp & hi52 & rs), ("accum+hi52+rs", accum & hi52 & rs),
                ("all 4", comp & accum & hi52 & rs)]:
    r = rate(m, name)
    print(f"{'':30s} lift ALL {r['ALL'][1]/b['ALL'][1]:.2f}x   OOS {r['OOS'][1]/b['OOS'][1]:.2f}x")
