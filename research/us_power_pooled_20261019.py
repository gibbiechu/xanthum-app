"""Follow-up to us_power_setups_20261019.py: ONE pooled test of the story setups (B|E|F)."""

import sys, json, math
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel, COST, ROOT, SPLIT

P = panel()
O, H, L, C, V = (P[k] for k in ("Open", "High", "Low", "Close", "Volume"))
dates = C.index
st = [c for c in C.columns if c != "SPY"]
O, H, L, C, V = O[st], H[st], L[st], C[st], V[st]
dv = (C * V).rolling(20).median().shift(1)
liq = (C >= 5) & (dv >= 20e6)
v20 = V.rolling(20).mean().shift(1)
r1 = C.pct_change(fill_method=None)
tr = pd.concat([(H - L), (H - C.shift(1)).abs(), (L - C.shift(1)).abs()]).groupby(level=0).max()
atr = tr.rolling(20).mean()
pos = (C - L) / (H - L).replace(0, np.nan)
hi252 = C.rolling(252).max().shift(1)

shock = (r1 >= 0.08) & (V >= 2 * v20)
chain = shock & (shock.shift(1).rolling(60).sum() >= 1)
big = (r1 >= 0.12) & (V >= 4 * v20) & (pos >= 0.7)
s52 = shock & (C >= hi252)
recent = shock.shift(5).rolling(21).sum() >= 1                       # a shock 5..25 sessions ago
rng8 = C.rolling(8).max().shift(1) / C.rolling(8).min().shift(1) - 1
flag = recent & (rng8 <= 0.15) & (C > C.rolling(8).max().shift(1)) & (V >= 1.5 * v20)
up40 = C.shift(10) / C.shift(50) - 1
rng10 = C.rolling(10).max().shift(1) / C.rolling(10).min().shift(1) - 1
htf = (up40 >= 0.80) & (rng10 <= 0.20) & (C > C.rolling(10).max().shift(1))
gap = O / C.shift(1) - 1
gaph = (gap >= 0.06) & (O >= H.shift(1)) & (C >= O) & (V >= 3 * v20)
SETUPS_ALL = {"A SHOCK": shock, "B SHOCK CHAIN": chain, "C BIG SHOCK": big, "D SHOCK @ 52w HIGH": s52,
          "E POST-SHOCK FLAG": flag, "F HIGH TIGHT FLAG": htf, "G GAP & HOLD": gaph}
# pooled follow-up (declared after the first run): the three "story" setups together, one test
SETUPS = {"POWER = chain|flag|HTF": (chain | flag | htf)}

Ov, Cv, Av = O.values, C.values, atr.values
T = len(dates)


def exit_trade(i, k, rule):
    """entry at open of i+1; returns (ret, days) or None"""
    j = i + 1
    if j >= T or not np.isfinite(Ov[j, k]):
        return None
    e = Ov[j, k]
    if rule in ("F20", "F40"):
        n = 20 if rule == "F20" else 40
        x = i + n
        if x >= T or not np.isfinite(Cv[x, k]):
            return None
        return Cv[x, k] / e - 1 - COST, n
    a = Av[i, k]
    if not np.isfinite(a) or a <= 0:
        return None
    stop = e - 2.5 * a
    hi = e
    for d in range(j, min(j + 60, T)):
        c = Cv[d, k]
        if not np.isfinite(c):
            return None
        if c <= stop:
            return c / e - 1 - COST, d - j + 1
        hi = max(hi, c)
        stop = max(stop, hi - 3 * a)
    if j + 60 > T:
        return None
    d = j + 59
    return Cv[d, k] / e - 1 - COST, 60


rng = np.random.default_rng(7)
liqv = liq.values
cand = np.argwhere(liqv[:-61])
samp = cand[rng.choice(len(cand), size=min(40000, len(cand)), replace=False)]
BASE = {}
for rule in ("F20", "F40", "TRAIL"):
    rows = []
    for i, k in samp:
        r = exit_trade(i, k, rule)
        if r:
            rows.append((dates[i], r[0]))
    b = pd.DataFrame(rows, columns=["d", "r"])
    BASE[rule] = b.groupby(b.d.dt.to_period("M")).r.mean()
    print(f"baseline {rule}: random entry avg {100*b.r.mean():+.2f}% (n={len(b)})", flush=True)

res = []
for name, sig in SETUPS.items():
    sv = (sig & liq).fillna(False).values
    for rule in ("F20", "F40", "TRAIL"):
        rows = []
        for k in range(sv.shape[1]):
            nxt = -1
            for i in np.flatnonzero(sv[:, k]):
                if i <= nxt:
                    continue
                r = exit_trade(i, k, rule)
                if not r:
                    continue
                rows.append((dates[i], r[0], r[1]))
                nxt = i + r[1]
        t = pd.DataFrame(rows, columns=["d", "r", "days"])
        if t.empty:
            continue
        t["m"] = t.d.dt.to_period("M")
        t["edge"] = t.r - t.m.map(BASE[rule]).fillna(0)
        t["y"] = t.d.dt.year

        def blk(x):
            if not len(x):
                return {"n": 0}
            mon = x.groupby("m").edge.mean()
            se = mon.std(ddof=1) / math.sqrt(len(mon)) if len(mon) > 2 else float("nan")
            return {"n": int(len(x)), "net": round(100 * x.r.mean(), 2), "median": round(100 * x.r.median(), 2),
                    "win": round(100 * (x.r > 0).mean(), 1), "big20": round(100 * (x.r >= 0.20).mean(), 1),
                    "edge": round(100 * x.edge.mean(), 2), "band": round(196 * se, 2), "days": round(x.days.mean(), 1)}
        i_, o_ = blk(t[t.d < SPLIT]), blk(t[t.d >= SPLIT])
        yrs = {int(y): round(100 * g.edge.mean(), 2) for y, g in t.groupby("y")}
        py = sum(v > 0 for v in yrs.values()) / max(1, len(yrs))
        ok = bool(i_.get("n") and o_.get("n", 0) >= 100 and i_["edge"] > 0 and o_["net"] > 0
                  and o_["band"] == o_["band"] and o_["edge"] - o_["band"] > 0 and py >= 0.6)
        res.append({"setup": name, "exit": rule, "IS": i_, "OOS": o_, "years": yrs, "pos_years": round(py, 2), "PASS": ok})
        print(f"{'PASS' if ok else '    '} {name:20} {rule:5} IS n={i_.get('n',0):5} edge {i_.get('edge',0):+.2f} | OOS n={o_.get('n',0):5} "
              f"net {o_.get('net',0):+.2f}% med {o_.get('median',0):+.2f} win {o_.get('win',0):.0f}% ≥20% {o_.get('big20',0):.1f}% "
              f"edge {o_.get('edge',0):+.2f} (±{o_.get('band',0):.2f}) {o_.get('days',0)}d | yrs+ {py:.0%}", flush=True)
(ROOT / "research" / "us_power_pooled_20261019_result.json").write_text(json.dumps(res, indent=1, default=str))
print("PASSED:", [(r["setup"], r["exit"]) for r in res if r["PASS"]])
