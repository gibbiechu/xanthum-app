"""Does a PRE-EARNINGS strategy work in the US? (owner 2026-10-21). Same harness/rules as us_strategy_search.
Earnings dates = SEC 8-K item 2.02 acceptance time (ET). Reaction session R = same day if accepted before 09:30 ET, else next session.
We must be OUT before R's open: last held close = close of session R-1 (if after-close release on day D, R-1 = D).
Variants (all: signal at close of day s, enter next OPEN, exit close of R-1; stock-days with >=1 session between):
  A  buy k sessions before the report (k=10,5,3), no filter
  B  volume trigger (Bursa rule): within 20 sessions before R, day volume >=2x its 20d avg AND green -> enter next open, exit R-1 close
  C  run-up quality: price >200d & 50d>200d, buy k=5 before
  D  A with stop -8% (close-based)
Edge = trade return minus avg return of ALL liquid stock-days with same hold length, same month. Month-clustered 95% band.
Costs 0.2%. Survivor-biased (today's large caps)."""
import json, math, sys, pathlib
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from us_strategy_search import panel, COST, SPLIT
ROOT = pathlib.Path(__file__).resolve().parent.parent
ED = json.loads((ROOT / "backtest_data_us" / "earn_dates.json").read_text())
P = panel(); O, H, L, C, V = P["Open"], P["High"], P["Low"], P["Close"], P["Volume"]
dates = C.index; di = {d: i for i, d in enumerate(dates)}
liq = (C >= 5) & ((C * V).rolling(20).median() >= 20e6)
vavg = V.rolling(20).mean().shift(1); sma200 = C.rolling(200).mean(); sma50 = C.rolling(50).mean()
# reaction index per (ticker, event)
ev = []   # (ticker, R index)
for tk, lst in ED.items():
    if tk not in C.columns: continue
    for a in lst:
        t = pd.Timestamp(a[:19]); 
        # accept time in ET already? EDGAR acceptanceDateTime is UTC ('Z') -> convert
        t = pd.Timestamp(a).tz_convert("America/New_York") if pd.Timestamp(a).tzinfo else t.tz_localize("UTC").tz_convert("America/New_York")
        day = pd.Timestamp(t.date()); 
        pos = dates.searchsorted(day)
        if pos >= len(dates): continue
        if dates[pos] != day: R = pos          # weekend/holiday release -> next session
        else: R = pos if (t.hour, t.minute) < (9, 30) else pos + 1
        if R < len(dates): ev.append((tk, R))
ev = sorted(set(ev), key=lambda x: (x[1], x[0]))
print("events", len(ev))
def trade(tk, s, R, stop=None):
    """signal at close s, enter open s+1, exit close R-1"""
    e, x = s + 1, R - 1
    if x < e: return None
    en = O[tk].iat[e]; 
    if not np.isfinite(en) or en <= 0: return None
    if stop:
        seg = C[tk].iloc[e:x + 1].values
        hit = np.nonzero(seg <= en * (1 - stop))[0]
        if len(hit): return seg[hit[0]] / en - 1 - COST, hit[0] + 1
    ex = C[tk].iat[x]
    return (ex / en - 1 - COST, x - e + 1) if np.isfinite(ex) else None
# baseline: avg liquid stock-day return for each hold length h and month
def base_ret(h):
    r = (C.shift(-h) / O.shift(-1) - 1 - COST).where(liq)
    s = r.sum(1); n = r.notna().sum(1); per = dates.to_period("M")
    return s.groupby(per).sum() / n.groupby(per).sum()
BR = {}
rows = {k: [] for k in ["A10", "A5", "A3", "B", "C5", "D5"]}
for tk, R in ev:
    if not liq[tk].iat[R - 1]: continue
    for name, k in (("A10", 10), ("A5", 5), ("A3", 3)):
        s = R - 1 - k
        if s > 210 and s + 1 < R - 1:
            t = trade(tk, s, R)
            if t: rows[name].append((dates[s], t[0], t[1]))
    s = R - 6
    if s > 210:
        t = trade(tk, s, R)
        if t and C[tk].iat[s] > sma200[tk].iat[s] and sma50[tk].iat[s] > sma200[tk].iat[s]: rows["C5"].append((dates[s], t[0], t[1]))
        t = trade(tk, s, R, stop=0.08)
        if t: rows["D5"].append((dates[s], t[0], t[1]))
    # B: first volume-trigger day in the 20 sessions before R-3
    v = V[tk].iloc[R - 22:R - 3].values; c = C[tk].iloc[R - 22:R - 3].values; o = O[tk].iloc[R - 22:R - 3].values; va = vavg[tk].iloc[R - 22:R - 3].values
    hit = np.nonzero((v >= 2 * va) & (c > o))[0]
    if len(hit) and R - 22 > 210:
        s = R - 22 + hit[0]; t = trade(tk, s, R)
        if t: rows["B"].append((dates[s], t[0], t[1]))
out = {}
for name, lst in rows.items():
    if not lst: continue
    t = pd.DataFrame(lst, columns=["d", "r", "h"])
    # baseline with the median hold length of this variant
    h = int(t.h.median()); BR.setdefault(h, base_ret(h))
    t["m"] = t.d.dt.to_period("M"); t["edge"] = t.r - t.m.map(BR[h]); t["y"] = t.d.dt.year
    def blk(x):
        if len(x) < 30: return {"n": len(x)}
        mon = x.groupby("m")["edge"].mean(); se = mon.std(ddof=1) / math.sqrt(len(mon))
        return {"n": len(x), "net": round(100 * x.r.mean(), 2), "win": round(100 * (x.r > 0).mean(), 1), "edge": round(100 * x.edge.mean(), 2), "band": round(196 * se, 2)}
    out[name] = {"hold_med": h, "all": blk(t), "IS": blk(t[t.d < SPLIT]), "OOS": blk(t[t.d >= SPLIT]),
                 "years": {int(y): round(100 * g.edge.mean(), 2) for y, g in t.groupby("y") if len(g) >= 30}}
    print(name, json.dumps(out[name]))
(pathlib.Path(__file__).with_name("us_preearn_test_20261021_result.json")).write_text(json.dumps(out, indent=1))
