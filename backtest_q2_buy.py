"""For every stock currently flagged BUY (markets/my/pre_earnings_track_record.json), replay its PREVIOUS report cycles:
buy at the open ~30 days before the report, sell at the close 3 days before the report. Report date is a PROXY
(quarter-end + 60d, or +45d as a sensitivity) because free sources have no historical Bursa report dates."""
import json, glob, sys, math
import numpy as np, pandas as pd
D = "backtest_data/"
track = json.load(open("markets/my/pre_earnings_track_record.json"))
buys = sorted({t["ticker"] for t in track if t.get("kind") == "fundamental_buy" and t.get("pending")})
prices = {}
for f in glob.glob(D + "px_*.pkl"):
    prices.update(pd.read_pickle(f))
try:
    fund = {k: v["data"] for k, v in json.load(open("markets/my/bursa_fundamentals_cache.json")).items()}
except Exception:
    fund = {}
COST = 0.005

def trade(df, R, lead=30, exit_lead=3):
    idx = df.index.tz_localize(None) if df.index.tz is not None else df.index
    s, e = R - pd.Timedelta(days=lead), R - pd.Timedelta(days=exit_lead)
    i = int(np.searchsorted(idx, s, side="left")); j = int(np.searchsorted(idx, e, side="right") - 1)
    if i >= len(idx) or j <= i or idx[i] > s + pd.Timedelta(days=7) or idx[-1] < e: return None
    o, c, l = df["Open"].values, df["Close"].values, df["Low"].values
    entry, exit_ = float(o[i]), float(c[j])
    if not entry > 0: return None
    return dict(buy=str(idx[i].date()), sell=str(idx[j].date()), entry=entry, exit=exit_,
                ret=exit_ / entry - 1 - COST, mdd=float(l[i:j+1].min() / entry - 1))

def run(offset):
    rows = []
    for tk in buys:
        df = prices.get(tk)
        if df is None: continue
        for y in range(2024, 2027):
            for qm, qd in ((3, 31), (6, 30), (9, 30), (12, 31)):
                R = pd.Timestamp(f"{y}-{qm:02d}-{qd}") + pd.Timedelta(days=offset)
                if R > pd.Timestamp("2026-09-25"): continue
                t = trade(df, R)
                if t: rows.append(dict(tk=tk, q=f"{y}-Q{qm//3}", **t))
    return pd.DataFrame(rows)

for off in (60, 45):
    r = run(off)
    print(f"\n######## report assumed at quarter-end + {off}d | buy 30d before, sell 3d before | {len(buys)} BUY stocks")
    q2 = r[r.q == "2026-Q2"]
    print(f"\n--- Q2 2026 (quarter ending 30 Jun; report ~{'29 Aug' if off==60 else '14 Aug'}) : n={len(q2)} ---")
    for _, x in q2.sort_values("ret", ascending=False).iterrows():
        f = fund.get(x.tk) or {}
        pts = "; ".join((f.get("points") or [])[:2])
        print(f"{x.tk:8s} buy {x.buy} @{x.entry:.3f} -> sell {x.sell} @{x.exit:.3f}  {100*x.ret:+6.1f}%  worst dip {100*x.mdd:5.1f}%  | {f.get('grade','?'):7s} {pts}")
    def st(a): return f"n={len(a)} win={100*(a.ret>0).mean():.0f}% avg={100*a.ret.mean():+.2f}% median={100*a.ret.median():+.2f}% (95% ±{196*a.ret.std()/math.sqrt(max(len(a),1)):.1f}%)"
    print("\nQ2 2026 summary :", st(q2) if len(q2) else "n/a")
    print("all quarters 2024-26 for these stocks:", st(r))
    allm = []
    for tk, df in prices.items():
        for qm, qd in ((6, 30),):
            R = pd.Timestamp(f"2026-{qm:02d}-{qd}") + pd.Timedelta(days=off)
            t = trade(df, R)
            if t: allm.append(t["ret"])
    a = np.array(allm)
    print(f"whole-Bursa average for same Q2 window (every stock, no signal): n={len(a)} avg={100*a.mean():+.2f}% median={100*np.median(a):+.2f}% win={100*(a>0).mean():.0f}%")
    print("by quarter:", " | ".join(f"{q}: {100*g.ret.mean():+.1f}% (n={len(g)})" for q, g in r.groupby("q")))
