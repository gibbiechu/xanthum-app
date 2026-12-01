"""Q2 replay with report dates INFERRED from real Yahoo price/volume (Yahoo has no real Bursa report dates for
these stocks): the report reaction = the day with the biggest volume spike (vs its 20d avg) between quarter-end+20d
and quarter-end+62d; report assumed the day BEFORE that spike (results usually come out after the close)."""
import json, glob, math
import numpy as np, pandas as pd
D = "backtest_data/"; COST = 0.005
track = json.load(open("markets/my/pre_earnings_track_record.json"))
buys = sorted({t["ticker"] for t in track if t.get("kind") == "fundamental_buy" and t.get("pending")})
prices = {}
for f in glob.glob(D + "px_*.pkl"): prices.update(pd.read_pickle(f))
fund = {k: v["data"] for k, v in json.load(open("markets/my/bursa_fundamentals_cache.json")).items()}

def infer(df, qend):
    idx = df.index.tz_localize(None) if df.index.tz is not None else df.index
    v = df["Volume"].values.astype(float)
    a, b = qend + pd.Timedelta(days=20), qend + pd.Timedelta(days=62)
    best, bd = 0, None
    for i in range(25, len(idx)):
        if a <= idx[i] <= b:
            base = v[i-20:i].mean()
            if base > 0 and v[i] / base > best: best, bd = v[i] / base, idx[i]
    return (bd - pd.Timedelta(days=1), best) if bd is not None and best >= 2.5 else (None, best)

def trade(df, R):
    idx = df.index.tz_localize(None) if df.index.tz is not None else df.index
    s, e = R - pd.Timedelta(days=30), R - pd.Timedelta(days=3)
    i = int(np.searchsorted(idx, s, side="left")); j = int(np.searchsorted(idx, e, side="right") - 1)
    if i >= len(idx) or j <= i or idx[i] > s + pd.Timedelta(days=7): return None
    entry, ex = float(df["Open"].values[i]), float(df["Close"].values[j])
    return dict(buy=str(idx[i].date()), sell=str(idx[j].date()), entry=entry, exit=ex, ret=ex / entry - 1 - COST)

def st(a):
    r = np.array(a); return f"n={len(r)} win={100*(r>0).mean():.0f}% avg={100*r.mean():+.2f}% median={100*np.median(r):+.2f}% (95% ±{196*r.std()/math.sqrt(max(len(r),1)):.1f}%)"

rows, none = [], 0
for tk in buys:
    df = prices.get(tk)
    if df is None: continue
    for y in range(2024, 2027):
        for qm, qd in ((3, 31), (6, 30), (9, 30), (12, 31)):
            qend = pd.Timestamp(f"{y}-{qm:02d}-{qd}")
            if qend + pd.Timedelta(days=62) > pd.Timestamp("2026-09-25"): continue
            R, spike = infer(df, qend)
            if R is None:
                if (y, qm) == (2026, 6): none += 1
                continue
            t = trade(df, R)
            if t: rows.append(dict(tk=tk, q=f"{y}-Q{qm//3}", report=str(R.date()), spike=spike, **t))
r = pd.DataFrame(rows)
q2 = r[r.q == "2026-Q2"].sort_values("ret", ascending=False)
print(f"Q2 2026: report date found for {len(q2)}/{len(buys)} stocks ({none} had no clear volume spike -> excluded)")
for _, x in q2.iterrows():
    f = fund.get(x.tk) or {}
    print(f"{x.tk:8s} report~{x.report} (vol spike {x.spike:.1f}x)  buy {x.buy} @{x.entry:.3f} -> sell {x.sell} @{x.exit:.3f}  {100*x.ret:+6.1f}% | {f.get('grade','?'):6s} {'; '.join((f.get('points') or [])[:2])[:90]}")
print("\nQ2 2026 summary:", st(q2.ret) if len(q2) else "n/a")
print("by financial grade (Q2 2026): " + " | ".join(f"{g}: {st(sub.ret)}" for g, sub in q2.assign(g=q2.tk.map(lambda t: (fund.get(t) or {}).get('grade', '?'))).groupby('g')))
print("all quarters 2024-26 (inferred dates):", st(r.ret))
print("by quarter: " + " | ".join(f"{q}: {100*g.ret.mean():+.1f}% n={len(g)}" for q, g in r.groupby("q")))
# whole-market control with the same inference rule
ctrl = []
for tk, df in prices.items():
    R, sp = infer(df, pd.Timestamp("2026-06-30"))
    if R is not None:
        t = trade(df, R)
        if t: ctrl.append(t["ret"])
print("whole Bursa, same rule, Q2 2026:", st(ctrl))
