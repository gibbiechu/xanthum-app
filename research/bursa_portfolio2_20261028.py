"""Portfolio test of the Bursa 52-week-high family on the 1,047-stock panel (2026-10-28). RM100k, next-open fills,
0.5% round trip, ranked by 6-month return, young listings use the high since listing (>=60 bars).
Pick rule (fixed before running): highest CAGR 2018-> with maxDD >= -30% and >= 7 of 9 calendar years positive;
then the 2023-> part must also beat the equal-weight market."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bursa_search2_20261028 import panel
from bursa_52w_portfolio import stats
COST = 0.005

def run(P, hold=20, stop=0.12, slots=10, regime="skip", min_val=500_000, vol=1.5, start="2018-01-01", rs=0.0):
    O, L, C, V = P["Open"], P["Low"], P["Close"], P["Volume"]
    val = (C * V).rolling(20).median().shift(1)
    liq = (C >= 0.20) & (val >= min_val)
    hi = C.rolling(252, min_periods=60).max().shift(1)
    sig = (C >= hi) & (C.notna().cumsum() >= 60) & (V >= vol * V.rolling(20).mean().shift(1)) & liq
    rank = (C / C.shift(126) - 1)
    if rs: sig &= rank.where(liq).rank(axis=1, pct=True) >= rs
    ewr = C.pct_change().where(liq.shift(1)).clip(-.5, .5).mean(axis=1).fillna(0)
    idx = (1 + ewr).cumprod(); ok = (idx > idx.rolling(200).mean()).values
    dates = C.index; o, l, c, s, rk = O.values, L.values, C.values, sig.fillna(False).values, rank.values
    cash, pos, eq, trades = 100_000.0, [], [], []
    for i in range(int(np.searchsorted(dates, pd.Timestamp(start))), len(dates) - 1):
        keep = []
        for p in pos:
            j = p["j"]; px = c[i, j]
            if not np.isfinite(px): keep.append(p); continue
            hit = stop and np.isfinite(l[i, j]) and l[i, j] <= p["stop"]
            if hit or i - p["i"] >= hold:
                ex = (min(o[i, j], p["stop"]) if hit and o[i, j] <= p["stop"] else p["stop"]) if hit else px
                cash += p["sh"] * ex * (1 - COST / 2); trades.append((dates[i], ex / p["e"] - 1 - COST))
            else: keep.append(p)
        pos = keep
        buy = ok[i] or regime == "always"
        div = slots if ok[i] or regime == "always" else slots * 2
        cand = []
        if buy or regime == "half":
            held = {p["j"] for p in pos}
            cand = [j for j in np.flatnonzero(s[i]) if j not in held and np.isfinite(o[i + 1, j]) and o[i + 1, j] > 0]
            cand.sort(key=lambda j: -(rk[i, j] if np.isfinite(rk[i, j]) else -9))
        nav = cash + sum(p["sh"] * (c[i, p["j"]] if np.isfinite(c[i, p["j"]]) else p["e"]) for p in pos)
        cap = slots * (2 if regime == "half" else 1)
        for j in cand[:max(0, cap - len(pos))]:
            size = min(nav / div, cash)
            if size < 1000: break
            e = o[i + 1, j]; cash -= size
            pos.append({"j": j, "i": i + 1, "e": e, "sh": size * (1 - COST / 2) / e, "stop": e * (1 - (stop or 0.99))})
        nav = cash + sum(p["sh"] * (c[i, p["j"]] if np.isfinite(c[i, p["j"]]) else p["e"]) for p in pos)
        eq.append((dates[i], nav))
    return pd.Series(dict(eq)), trades

if __name__ == "__main__":
    P = panel()
    rf = Path(__file__).resolve().parent / "bursa_portfolio2_20261028_result.json"
    out = json.loads(rf.read_text()) if rf.exists() else {}
    V = [("L0 live: hold20 stop12 slots10 regime skip", {}),
         ("L1 hold40 stop12", {"hold": 40}),
         ("L2 hold40 stop20", {"hold": 40, "stop": 0.20}),
         ("L3 hold40 no stop", {"hold": 40, "stop": 0}),
         ("L4 hold20 stop12 regime always", {"regime": "always"}),
         ("L5 hold20 stop12 regime half", {"regime": "half"}),
         ("L6 hold20 stop8", {"stop": 0.08}),
         ("L7 hold20 stop12 slots15", {"slots": 15}),
         ("L8 hold20 stop12 RS top30%", {"rs": 0.7}),
         ("L9 hold10 stop12", {"hold": 10}),
         ("L10 hold20 stop12 min RM2M", {"min_val": 2_000_000}),
         ("L11 hold20 stop8 slots15", {"stop": 0.08, "slots": 15}),
         ("L12 hold20 stop8 slots15 RS top30%", {"stop": 0.08, "slots": 15, "rs": 0.7}),
         ("L13 hold20 stop6 slots15", {"stop": 0.06, "slots": 15}),
         ("L14 hold20 stop12 slots15 regime half", {"slots": 15, "regime": "half"}),
         ("L15 hold20 stop12 slots20 regime half", {"slots": 20, "regime": "half"})]
    want = sys.argv[1:] or [v[0].split()[0] for v in V]
    for lab, kw in V:
        if lab.split()[0] not in want or lab in out: continue
        e, t = run(P, **kw); tr = np.array([r for _, r in t])
        st = stats(e, lab, tr)
        e23 = e[e.index >= "2023-01-01"]; st["since2023"] = round(100 * (e23.iloc[-1] / e23.iloc[0] - 1), 1)
        st["dd2023"] = round(100 * (e23 / e23.cummax() - 1).min(), 1)
        st["trades"] = len(tr); st["win"] = round(100 * (tr > 0).mean(), 1); st["avg"] = round(100 * tr.mean(), 2)
        st["last_year"] = round(100 * (e.iloc[-1] / e[e.index >= e.index[-1] - pd.Timedelta(days=365)].iloc[0] - 1), 1)
        print("   since 2023:", st["since2023"], "% dd", st["dd2023"], "| last 12m:", st["last_year"], "%", flush=True)
        out[lab] = st; rf.write_text(json.dumps(out, indent=1, default=str))
    if "bench" not in out:
        C, Vv = P["Close"], P["Volume"]
        liq = (C >= 0.20) & ((C * Vv).rolling(20).median().shift(1) >= 500_000)
        ew = (1 + C.pct_change().where(liq.shift(1)).clip(-.5, .5).mean(axis=1).fillna(0)[C.index >= "2018-01-01"]).cumprod() * 1e5
        b = stats(ew, "equal-weight liquid Bursa"); e23 = ew[ew.index >= "2023-01-01"]; b["since2023"] = round(100 * (e23.iloc[-1] / e23.iloc[0] - 1), 1)
        b["last_year"] = round(100 * (ew.iloc[-1] / ew[ew.index >= ew.index[-1] - pd.Timedelta(days=365)].iloc[0] - 1), 1)
        print("   since 2023", b["since2023"], "last 12m", b["last_year"]); out["bench"] = b; rf.write_text(json.dumps(out, indent=1, default=str))
