"""Buy-zone (limit-order pullback) test 2026-10-18 (owner showed @berttrading: 'marked AAPL on Sunday, only bought once it came down
to my price' — zone at the 100/200-day average). Rules fixed before running:
  Every Friday close, for liquid uptrend stocks (close > 200d, 50d > 200d), set a BUY LIMIT at a moving average (the 'zone') that
  is BELOW the price. The order lives for the next 5 sessions (one week). Fill on the first day Low <= limit at min(Open, limit).
  Exit = close N sessions after the fill (no stop/target), 0.2% cost. Edge = trade return − average 'buy that day's open, hold N'
  return of all liquid stocks in the same month. IS 2016–21 / OOS 2022→, month-clustered 95% bands. Survivor-biased universe.
Also reports how often the order fills and what the stocks you DIDN'T get did (missed rallies)."""
import sys, json, math
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel, COST, ROOT, SPLIT

P = panel(); O, H, L, C, V = (P[k] for k in ("Open", "High", "Low", "Close", "Volume"))
dates = C.index; spy = C["SPY"]
st = [c for c in C.columns if c != "SPY"]; O, H, L, C, V = O[st], H[st], L[st], C[st], V[st]
dv = (C * V).rolling(20).median().shift(1); liq = (C >= 5) & (dv >= 20e6)
s20, s50, s100, s200 = (C.rolling(n).mean() for n in (20, 50, 100, 200))
up = (C > s200) & (s50 > s200)
rs60 = C.pct_change(60, fill_method=None).sub(spy.pct_change(60), axis=0)
fri = pd.Series(dates.dayofweek == 4, index=dates)
Ov, Lv, Cv = O.values, L.values, C.values
liqv = liq.values
# baseline: buy open of day j, hold n → close j+n-1 … use same convention as fills: entry day j, exit close j+n
def base_table(n):
    r = (C.shift(-n) / O - 1 - COST).where(liq)
    per = dates.to_period("M")
    return (r.sum(1).groupby(per).sum() / r.notna().sum(1).groupby(per).sum())

def run(name, cond, zone, n, window=5):
    cond = (cond & liq & up).values & fri.values[:, None]
    zv = zone.values
    bm = base_table(n)
    rows, missed = [], []
    T = len(dates)
    for k in range(cond.shape[1]):
        last_exit = -1
        for i in np.nonzero(cond[:, k])[0]:
            if i <= last_exit or not np.isfinite(zv[i, k]) or zv[i, k] >= Cv[i, k]:
                continue
            lim = zv[i, k]; filled = None
            for j in range(i + 1, min(i + 1 + window, T)):
                if np.isfinite(Lv[j, k]) and Lv[j, k] <= lim:
                    filled = j; break
            if filled is None:
                if i + 20 < T and np.isfinite(Cv[i + 20, k]):
                    missed.append(Cv[i + 20, k] / Cv[i, k] - 1)
                continue
            j = filled; ex = j + n
            if ex >= T or not np.isfinite(Cv[ex, k]):
                continue
            entry = min(Ov[j, k], lim) if np.isfinite(Ov[j, k]) else lim
            r = Cv[ex, k] / entry - 1 - COST
            rows.append((dates[j], r)); last_exit = ex
    t = pd.DataFrame(rows, columns=["d", "r"])
    if t.empty: return None
    t["m"] = t.d.dt.to_period("M"); t["edge"] = t.r - t.m.map(bm); t["y"] = t.d.dt.year
    def blk(x):
        mon = x.groupby("m").edge.mean(); se = mon.std(ddof=1) / math.sqrt(len(mon)) if len(mon) > 2 else float("nan")
        return dict(n=len(x), net=round(100 * x.r.mean(), 2), win=round(100 * (x.r > 0).mean(), 1), edge=round(100 * x.edge.mean(), 2), band=round(196 * se, 2))
    i_, o_ = blk(t[t.d < SPLIT]), blk(t[t.d >= SPLIT])
    yrs = {int(y): round(100 * g.edge.mean(), 2) for y, g in t.groupby("y")}
    fill_rate = len(t) / max(1, len(t) + len(missed))
    out = dict(name=name, hold=n, IS=i_, OOS=o_, yrs_pos=round(sum(v > 0 for v in yrs.values()) / len(yrs), 2), years=yrs,
               fill_rate=round(fill_rate, 2), missed_20d_avg=round(100 * float(np.mean(missed)), 2) if missed else None)
    print(f"{name:52} h{n:<2} fill {fill_rate:.0%} | IS n={i_['n']:5} edge {i_['edge']:+.2f} | OOS n={o_['n']:5} net {o_['net']:+.2f}% "
          f"win {o_['win']:.0f}% edge {o_['edge']:+.2f} (±{o_['band']:.2f}) yrs+ {out['yrs_pos']:.0%} | missed-20d {out['missed_20d_avg']}%", flush=True)
    return out

strong = rs60 >= 0.10
res = []
for n in (10, 20):
    res.append(run("ZONE 20-day avg (uptrend)", C > s20 * 1.02, s20, n))
    res.append(run("ZONE 50-day avg (uptrend)", C > s50 * 1.03, s50, n))
    res.append(run("ZONE 100-day avg (uptrend)", C > s100 * 1.03, s100, n))
    res.append(run("ZONE 200-day avg (uptrend) — bert style", C > s200 * 1.03, s200, n))
    res.append(run("ZONE 50-day avg + strong RS leader", (C > s50 * 1.03) & strong, s50, n))
    res.append(run("ZONE 100-day avg + strong RS leader", (C > s100 * 1.03) & strong, s100, n))
(ROOT / "research" / "us_buyzone_bt_20261018_result.json").write_text(json.dumps([r for r in res if r], indent=1, default=str))
