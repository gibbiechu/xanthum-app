"""Stop → long-term transition study 2026-10-19 (owner: "when a swing trade drops a lot, maybe move it to long term
if there's enough evidence — no fixed rules"). Question: once a tested swing entry (SHOCK, LEADER DIP, POWER) has fallen
to a −10% stop, is HOLDING it another 60 sessions better than selling, and does any price-based evidence tell the two
apart? Same harness (976 largest US stocks, next-open entry, 0.2% cost). Event = first close ≤ entry × 0.90 within 20
sessions. 'Hold' = sell at that day + 60 sessions close. Edge = hold return − average liquid stock over the same 60
sessions (same month) = what holding the loser earns vs putting the cash in a random stock. Analyst ratings can't be
back-tested (no history) → only price evidence here; analysts are graded live."""
import sys, json, math
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel, ROOT, SPLIT

P = panel()
O, C, V = P["Open"], P["Close"], P["Volume"]
dates = C.index; spy = C["SPY"]
st = [c for c in C.columns if c != "SPY"]; O, C, V = O[st], C[st], V[st]
dv = (C * V).rolling(20).median().shift(1); liq = (C >= 5) & (dv >= 20e6)
s50, s200 = C.rolling(50).mean(), C.rolling(200).mean()
r1 = C.pct_change(fill_method=None); v20 = V.rolling(20).mean().shift(1)
d = C.diff(); g2 = d.clip(lower=0).ewm(alpha=.5, adjust=False).mean(); l2 = (-d.clip(upper=0)).ewm(alpha=.5, adjust=False).mean()
rsi2 = 100 - 100 / (1 + g2 / l2.replace(0, np.nan))
rs60 = C.pct_change(60, fill_method=None).sub(spy.pct_change(60), axis=0)
bc = lambda s: pd.DataFrame(np.repeat(s.values[:, None], C.shape[1], 1), index=dates, columns=C.columns)
shock = (r1 >= 0.08) & (V >= 2 * v20)
ldip = (rsi2 < 10) & (C > s200) & (s50 > s200) & (rs60 >= 0.10) & bc(spy.pct_change(5) < -0.01)
sys.path.insert(0, str(ROOT)); import power_setup
power = power_setup.flags(C, V) != ""
H = 60
R60 = C.shift(-H) / C - 1 - 0.001
base = R60.where(liq); per = dates.to_period("M")
bm = base.sum(1).groupby(per).sum() / base.notna().sum(1).groupby(per).sum()
Cv, Ov = C.values, O.values; T = len(dates)
s200v, s50v = s200.values, s50.values; spyv = spy.values
rows = []
for name, sig in (("shock", shock), ("leader_dip", ldip), ("power", power)):
    sv = (sig & liq).fillna(False).values
    for k in range(sv.shape[1]):
        nxt = -1
        for i in np.flatnonzero(sv[:, k]):
            if i <= nxt or i + 1 + 20 + H >= T:
                continue
            e = Ov[i + 1, k]
            if not np.isfinite(e) or e <= 0:
                continue
            hit = None
            for dd in range(i + 1, i + 21):
                if Cv[dd, k] <= e * 0.90:
                    hit = dd; break
            nxt = i + 20
            if hit is None:
                continue
            x = hit + H
            if not np.isfinite(Cv[x, k]):
                continue
            rows.append({"setup": name, "d": dates[hit], "loss": Cv[hit, k] / e - 1,
                         "hold": Cv[x, k] / Cv[hit, k] - 1 - 0.001,
                         "above200": bool(Cv[hit, k] > s200v[hit, k]), "trend": bool(s50v[hit, k] > s200v[hit, k]),
                         "mkt_down": bool(spyv[hit] / spyv[i + 1] - 1 <= -0.04),
                         "fast": (hit - i) <= 3})
t = pd.DataFrame(rows); t["m"] = t.d.dt.to_period("M"); t["edge"] = t.hold - t.m.map(bm)


def blk(x):
    if len(x) < 20:
        return {"n": int(len(x))}
    mon = x.groupby("m").edge.mean(); se = mon.std(ddof=1) / math.sqrt(len(mon))
    return {"n": int(len(x)), "hold60": round(100 * x.hold.mean(), 2), "median": round(100 * x.hold.median(), 2),
            "win": round(100 * (x.hold > 0).mean(), 1), "deep(<-15%)": round(100 * (x.hold <= -0.15).mean(), 1),
            "edge": round(100 * x.edge.mean(), 2), "band": round(196 * se, 2)}


out = {}
for lab, g in [("ALL", t)] + [(f"setup={s}", g) for s, g in t.groupby("setup")] + \
        [(f"above200={v}", g) for v, g in t.groupby("above200")] + [(f"trend={v}", g) for v, g in t.groupby("trend")] + \
        [(f"market_fell_too={v}", g) for v, g in t.groupby("mkt_down")] + [(f"fast_drop={v}", g) for v, g in t.groupby("fast")] + \
        [("above200 & market_fell_too", t[t.above200 & t.mkt_down]), ("below200 & stock-only drop", t[~t.above200 & ~t.mkt_down])]:
    for half, h in (("IS", g[g.d < SPLIT]), ("OOS", g[g.d >= SPLIT])):
        out[f"{lab} {half}"] = blk(h)
        print(f"{lab:32} {half:3}", out[f"{lab} {half}"], flush=True)
(ROOT / "research" / "stop_transition_20261019_result.json").write_text(json.dumps(out, indent=1))
