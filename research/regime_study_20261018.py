"""Market-regime study 2026-10-18 (owner: "the whole market is down now — think like an economist and a pro trader").
Question: do XANTHUM's swing setups behave differently by market regime, and should the engine size / choose setups by regime?
Same harness as us_strategy_search.py: signal day-i close → enter day i+1 OPEN → exit day i+N CLOSE, 0.2% cost, one position per
stock, liquid = ≥$5 and ≥$20M/day. Edge = trade − all liquid stock-days same month & hold. Bands clustered by month.
Regime tags are read on the SIGNAL day close (no look-ahead):
  trend   BULL (SPY > 50d & > 200d) · PULLBACK (SPY < 50d, > 200d) · BEAR (SPY < 200d)
  vix     CALM < 16 · NORMAL 16–22 · FEAR 22–30 · PANIC ≥ 30
  rates   10y yield up ≥ 0.30 pt over 60 sessions (RATES UP) vs not
  oil     crude up ≥ 20% over 60 sessions (OIL SPIKE) vs not
  credit  HYG down ≥ 2% over 20 sessions (CREDIT STRESS) vs not
  breadth IWM 20d return ≥ 3 pts behind SPY (NARROW) vs not
Also: the plain market (all liquid stocks, same hold) per regime = is it worth being invested at all.
Survivor-biased universe (today's largest US stocks). Many cells are small — read the band, not the point estimate."""
import sys, json, math
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel, COST, ROOT
from bursa_strategy_search import dedupe

P = panel()
O, H, L, C, V = (P[k] for k in ("Open", "High", "Low", "Close", "Volume"))
dates = C.index; spy = C["SPY"]
st = [c for c in C.columns if c != "SPY"]; O, H, L, C, V = O[st], H[st], L[st], C[st], V[st]
M = pd.read_pickle(ROOT / "backtest_data_etf" / "macro.pkl")["Close"]
M.index = M.index.tz_localize(None) if getattr(M.index, "tz", None) is not None else M.index
M = M.reindex(dates).ffill()

dv = (C * V).rolling(20).median().shift(1); liq = (C >= 5) & (dv >= 20e6)
s50, s100, s200 = C.rolling(50).mean(), C.rolling(100).mean(), C.rolling(200).mean()
up = (C > s200) & (s50 > s200)
r1 = C.pct_change(1, fill_method=None); v20 = V.rolling(20).mean().shift(1)
d = C.diff(); g2 = d.clip(lower=0).ewm(alpha=.5, adjust=False).mean(); l2 = (-d.clip(upper=0)).ewm(alpha=.5, adjust=False).mean()
rsi2 = 100 - 100 / (1 + g2 / l2.replace(0, np.nan))
rs60 = C.pct_change(60, fill_method=None).sub(spy.pct_change(60), axis=0)
hi20 = C.rolling(20).max().shift(1)
spy_r5 = spy.pct_change(5)

# ---- regime tags per date
s50s, s200s = spy.rolling(50).mean(), spy.rolling(200).mean()
trend = pd.Series(np.where(spy < s200s, "BEAR", np.where(spy < s50s, "PULLBACK", "BULL")), index=dates)
vix = M["^VIX"]
vixb = pd.Series(np.select([vix < 16, vix < 22, vix < 30], ["CALM", "NORMAL", "FEAR"], "PANIC"), index=dates)
rates = pd.Series(np.where(M["^TNX"].diff(60) >= 0.30, "RATES UP", "rates flat/down"), index=dates)
oil = pd.Series(np.where(M["CL=F"].pct_change(60) >= 0.20, "OIL SPIKE", "oil normal"), index=dates)
credit = pd.Series(np.where(M["HYG"].pct_change(20) <= -0.02, "CREDIT STRESS", "credit ok"), index=dates)
breadth = pd.Series(np.where(M["IWM"].pct_change(20) - M["SPY"].pct_change(20) <= -0.03, "NARROW", "broad"), index=dates)
TAGS = {"trend": trend, "vix": vixb, "rates": rates, "oil": oil, "credit": credit, "breadth": breadth}

R = {n: C.shift(-n) / O.shift(-1) - 1 - COST for n in (10, 20)}


def baseline(n):
    r = R[n].where(liq); per = dates.to_period("M")
    return r.sum(1).groupby(per).sum() / r.notna().sum(1).groupby(per).sum()


BM = {n: baseline(n) for n in R}
MKT = {n: (R[n].where(liq).sum(1) / R[n].where(liq).notna().sum(1)) for n in R}   # plain market per signal date


def trades(sig, n):
    s = dedupe((sig & liq).fillna(False).values, n)
    rv = R[n].values; ok = s & np.isfinite(rv); ii, jj = np.nonzero(ok)
    t = pd.DataFrame({"d": dates[ii], "r": rv[ii, jj]})
    t["m"] = t.d.dt.to_period("M"); t["edge"] = t.r - t.m.map(BM[n])
    for k, s_ in TAGS.items():
        t[k] = s_.reindex(t.d).values
    return t


def blk(x):
    if len(x) < 15:
        return {"n": int(len(x))}
    mon = x.groupby("m").edge.mean(); se = mon.std(ddof=1) / math.sqrt(len(mon)) if len(mon) > 2 else float("nan")
    return {"n": int(len(x)), "net": round(100 * x.r.mean(), 2), "win": round(100 * (x.r > 0).mean(), 1),
            "edge": round(100 * x.edge.mean(), 2), "band": round(196 * se, 2) if se == se else None, "months": int(len(mon))}


SETUPS = [
    ("SHOCK (+8% on 2x vol), hold 20", (r1 >= 0.08) & (V >= 2 * v20), 20),
    ("LEADER DIP (RSI2<10, uptrend, RS60≥+10%, SPY 5d<-1%), hold 10",
     (rsi2 < 10) & up & (rs60 >= 0.10) & pd.DataFrame(np.repeat((spy_r5 < -0.01).values[:, None], C.shape[1], 1), index=dates, columns=C.columns), 10),
    ("PLAIN DIP (RSI2<10, uptrend), hold 10", (rsi2 < 10) & up, 10),
    ("BREAKOUT (20d high, 1.5x vol, uptrend), hold 20", (C > hi20) & (V >= 1.5 * v20) & up, 20),
    ("ZONE TOUCH 200d (low ≤ 200d, was ≥3% above 5d ago, uptrend), hold 20",
     (L <= s200) & (C.shift(5) >= s200.shift(5) * 1.03) & (s50 > s200), 20),
    ("ZONE TOUCH 100d (low ≤ 100d, was ≥3% above 5d ago, uptrend), hold 20",
     (L <= s100) & (C.shift(5) >= s100.shift(5) * 1.03) & up.shift(5, fill_value=False), 20),
]

out = {"market": {}, "setups": {}, "now": {}}
for n in (10, 20):
    mk = pd.DataFrame({"d": dates, "r": MKT[n].values}).dropna()
    mk["m"] = mk.d.dt.to_period("M"); mk["edge"] = 0.0
    for k, s_ in TAGS.items():
        mk[k] = s_.reindex(mk.d).values
    out["market"][f"hold{n}"] = {k: {v: {"days": int(len(g)), "avg": round(100 * g.r.mean(), 2), "up%": round(100 * (g.r > 0).mean(), 1)}
                                     for v, g in mk.groupby(k)} for k in TAGS}
print("PLAIN MARKET (avg liquid stock, next-open → +N close) by regime")
for n in (10, 20):
    for k, vv in out["market"][f"hold{n}"].items():
        print(f"  h{n} {k:8}", " | ".join(f"{v}: {x['avg']:+.2f}% ({x['up%']:.0f}% up, {x['days']}d)" for v, x in vv.items()))

for name, sig, n in SETUPS:
    t = trades(sig, n)
    res = {"all": blk(t)}
    for k in TAGS:
        res[k] = {v: blk(g) for v, g in t.groupby(k)}
    out["setups"][name] = res
    a = res["all"]
    print(f"\n{name}\n  ALL n={a['n']} net {a['net']:+.2f}% win {a['win']:.0f}% edge {a['edge']:+.2f} (±{a['band']})")
    for k in TAGS:
        print(f"  {k:8}", " | ".join(f"{v}: n={x['n']}" + (f" net {x['net']:+.2f} edge {x['edge']:+.2f}±{x['band']}" if 'edge' in x else "")
                                     for v, x in res[k].items()))
out["now"] = {k: s_.iloc[-1] for k, s_ in TAGS.items()}
out["now"]["date"] = str(dates[-1].date())
print("\nNOW:", out["now"])
(ROOT / "research" / "regime_study_20261018_result.json").write_text(json.dumps(out, indent=1, default=str))
