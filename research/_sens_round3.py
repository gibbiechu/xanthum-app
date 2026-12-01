"""ROUND 3 setup search 2026-10-20 (owner: "build more setups, backtest, we need at least 8% return").
Rules fixed BEFORE running. Same harness as us_power_setups_20261019 (976 largest US stocks today = SURVIVOR-BIASED,
signal on day-i close, enter day i+1 OPEN, 0.2% cost, liquid ≥$5 & ≥$20M/day median, one position per stock).

Setups:
  H  BASE BREAKOUT     prior 60 closes within a 30% range; close > prior 60d high; volume ≥ 2×; close > 200d
  I  VCP               ATR10/ATR50 ≤ 0.6 yesterday (volatility dried up); close > prior 20d high; vol ≥ 1.5×; C > 50d > 200d
  J  RS TOP-5% HIGH    126d return in the top 5% of liquid stocks that day; close ≥ prior 252d high; SPY > 50d
  K  V-REVERSAL        yesterday ≥ 25% below its 60d high; today SHOCK (+8% on ≥ 2× vol)
  L  POST-GAP DRIFT    a gap ≥ 5% on ≥ 3× vol exactly 5 sessions ago; no close since below that gap day's open; close > gap-day close
  M  PHOENIX           fell ≥ 50% from its 252d high at some point in the last year; now close ≥ prior 126d high on ≥ 2× vol; > 200d
  N  SMALL SHOCK       SHOCK in the smaller liquid names ($20M–$60M median $/day)
  O  POWER + BULL      POWER (shock chain | post-shock flag | high tight flag, as live) and SPY > 200d
  P  POWER + RS        POWER and 126d return in the top 10%
Exits: F20 · F40 · F60 fixed sessions · TRAIL (2.5×ATR initial, 3×ATR under highest close, max 60).
Edge = trade − RANDOM liquid entries with the same exit in the same month. PASS (as before): IS 2016–21 edge > 0, OOS 2022→
edge − 95% band > 0, OOS net > 0, ≥ 60% of years positive, ≥ 100 OOS trades. "8% CLASS" = PASS and OOS average ≥ +8%/trade.
36 combos → expect 1–2 false passes by luck."""
import sys, json, math
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel, COST, ROOT, SPLIT

P = panel()
O, H, L, C, V = (P[k] for k in ("Open", "High", "Low", "Close", "Volume"))
dates = C.index
spy = C["SPY"]
st = [c for c in C.columns if c != "SPY"]
O, H, L, C, V = O[st], H[st], L[st], C[st], V[st]
dv = (C * V).rolling(20).median().shift(1)
liq = (C >= 5) & (dv >= 20e6)
v20 = V.rolling(20).mean().shift(1)
r1 = C.pct_change(fill_method=None)
tr = pd.concat([(H - L), (H - C.shift(1)).abs(), (L - C.shift(1)).abs()]).groupby(level=0).max()
atr = tr.rolling(20).mean()
sma50, sma200 = C.rolling(50).mean(), C.rolling(200).mean()
spy_ok200 = (spy > spy.rolling(200).mean())
spy_ok50 = (spy > spy.rolling(50).mean())
def bc(s):  # broadcast a Series over columns
    return pd.DataFrame(np.repeat(s.values[:, None], len(st), 1), index=dates, columns=st)

shock = (r1 >= 0.08) & (V >= 2 * v20)
# live POWER definitions (power_setup.py)
chain = shock & (shock.shift(1).rolling(60).sum() >= 1)
recent = shock.shift(5).rolling(21).sum() >= 1
rng8 = C.rolling(8).max().shift(1) / C.rolling(8).min().shift(1) - 1
flag = recent & (rng8 <= 0.15) & (C > C.rolling(8).max().shift(1)) & (V >= 1.5 * v20)
up40 = C.shift(10) / C.shift(50) - 1
rng10 = C.rolling(10).max().shift(1) / C.rolling(10).min().shift(1) - 1
htf = (up40 >= 0.80) & (rng10 <= 0.20) & (C > C.rolling(10).max().shift(1))
power = chain | flag | htf

r126 = C / C.shift(126) - 1
rk = r126.where(liq).rank(axis=1, pct=True)
hi60 = C.rolling(60).max().shift(1); lo60 = C.rolling(60).min().shift(1)
H_ = (hi60 / lo60 - 1 <= 0.30) & (C > hi60) & (V >= 2 * v20) & (C > sma200)
tr10 = tr.rolling(10).mean(); tr50 = tr.rolling(50).mean()
I_ = ((tr10 / tr50).shift(1) <= 0.6) & (C > C.rolling(20).max().shift(1)) & (V >= 1.5 * v20) & (C > sma50) & (sma50 > sma200)
J_ = (rk >= 0.95) & (C >= C.rolling(252).max().shift(1)) & bc(spy_ok50)
dd60 = (C / C.rolling(60).max() - 1).shift(1)
K_ = (dd60 <= -0.25) & shock
gap = O / C.shift(1) - 1
gapday = (gap >= 0.05) & (V >= 3 * v20)
gd5 = gapday.shift(5).fillna(False).astype(bool)
gopen5 = O.shift(5); gclose5 = C.shift(5)
minc4 = C.rolling(5).min()       # closes of the 5 sessions after the gap day (i-4..i)
L_ = gd5 & (minc4 >= gopen5) & (C > gclose5)
hi252 = C.rolling(252).max()
lo_after = C.rolling(252).min()
M_ = ((lo_after / hi252) <= 0.5).shift(1).fillna(False).astype(bool) & (C >= C.rolling(126).max().shift(1)) & (V >= 2 * v20) & (C > sma200)
N_ = shock & (dv <= 60e6)
O_ = power & bc(spy_ok200)
P_ = power & (rk >= 0.90)

def shk(p,vx): return (r1>=p)&(V>=vx*v20)
SETUPS={
 "K dd20 shock8":(dd60<=-0.20)&shk(.08,2),"K dd30 shock8":(dd60<=-0.30)&shk(.08,2),"K dd25 shock6":(dd60<=-0.25)&shk(.06,2),
 "K dd25 shock10":(dd60<=-0.25)&shk(.10,2),"K dd25 vol3":(dd60<=-0.25)&shk(.08,3),"K dd25 +SPY>200":K_&bc(spy_ok200),
 "K dd25 >200d":K_&(C>sma200),"K dd25 <200d":K_&(C<=sma200),
 "J top3%":(rk>=0.97)&(C>=C.rolling(252).max().shift(1))&bc(spy_ok50),"J top10%":(rk>=0.90)&(C>=C.rolling(252).max().shift(1))&bc(spy_ok50),
 "J noSPY":(rk>=0.95)&(C>=C.rolling(252).max().shift(1)),
 "N <=40M":shock&(dv<=40e6),"N <=100M":shock&(dv<=100e6),"N >100M (big)":shock&(dv>100e6),
}
RULES=("F40","F60")
Ov, Cv, Av = O.values, C.values, atr.values
T = len(dates)



def exit_trade(i, k, rule):
    j = i + 1
    if j >= T or not np.isfinite(Ov[j, k]):
        return None
    e = Ov[j, k]
    if rule[0] == "F":
        n = int(rule[1:]); x = i + n
        if x >= T or not np.isfinite(Cv[x, k]):
            return None
        return Cv[x, k] / e - 1 - COST, n
    a = Av[i, k]
    if not np.isfinite(a) or a <= 0:
        return None
    stop = e - 2.5 * a; hi = e
    for d in range(j, min(j + 60, T)):
        c = Cv[d, k]
        if not np.isfinite(c):
            return None
        if c <= stop:
            return c / e - 1 - COST, d - j + 1
        hi = max(hi, c); stop = max(stop, hi - 3 * a)
    if j + 60 > T:
        return None
    return Cv[j + 59, k] / e - 1 - COST, 60


rng = np.random.default_rng(7)
cand = np.argwhere(liq.values[:-61])
samp = cand[rng.choice(len(cand), size=min(40000, len(cand)), replace=False)]
BASE = {}
for rule in RULES:
    rows = [(dates[i], r[0]) for i, k in samp if (r := exit_trade(i, k, rule))]
    b = pd.DataFrame(rows, columns=["d", "r"])
    BASE[rule] = b.groupby(b.d.dt.to_period("M")).r.mean()
    print(f"baseline {rule}: random entry avg {100*b.r.mean():+.2f}%", flush=True)

res = []
for name, sig in SETUPS.items():
    sv = (sig & liq).fillna(False).values.astype(bool)
    for rule in RULES:
        rows = []
        for k in range(sv.shape[1]):
            nxt = -1
            for i in np.flatnonzero(sv[:, k]):
                if i <= nxt:
                    continue
                r = exit_trade(i, k, rule)
                if not r:
                    continue
                rows.append((dates[i], r[0], r[1])); nxt = i + r[1]
        t = pd.DataFrame(rows, columns=["d", "r", "days"])
        if t.empty:
            continue
        t["m"] = t.d.dt.to_period("M"); t["edge"] = t.r - t.m.map(BASE[rule]).fillna(0); t["y"] = t.d.dt.year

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
        big = ok and o_["net"] >= 8
        res.append({"setup": name, "exit": rule, "IS": i_, "OOS": o_, "years": yrs, "pos_years": round(py, 2), "PASS": ok, "CLASS8": big})
        print(f"{'8%!!' if big else 'PASS' if ok else '    '} {name:18} {rule:5} IS n={i_.get('n',0):5} edge {i_.get('edge',0):+.2f} | "
              f"OOS n={o_.get('n',0):5} net {o_.get('net',0):+.2f}% med {o_.get('median',0):+.2f} win {o_.get('win',0):.0f}% "
              f"≥20% {o_.get('big20',0):.1f}% edge {o_.get('edge',0):+.2f} (±{o_.get('band',0):.2f}) | yrs+ {py:.0%}", flush=True)
(ROOT / "research" / "us_setups_round3_sens_20261020_result.json").write_text(json.dumps(res, indent=1, default=str))
print("PASSED:", [(r["setup"], r["exit"]) for r in res if r["PASS"]])
print("8% CLASS:", [(r["setup"], r["exit"]) for r in res if r["CLASS8"]])
