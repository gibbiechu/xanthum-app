"""Can anything known BEFORE earnings predict the DIRECTION of the reaction day? (owner 2026-11-03: wants exact calls)
Reaction day R = same day if filed before 09:30 ET else next session. Move = Close[R]/Close[R-1]-1 (the gap+day).
Signals use only data up to the close before R. Reports to test: liquid stocks, 2016->. Hit = share of reports where the call
direction == actual direction; compared with the always-UP base rate. OOS = 2022->."""
import json, sys
import numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel

P = panel()
C, V = P["Close"], P["Volume"]
spy = C["SPY"]
ed = json.load(open(Path(__file__).resolve().parent.parent / "backtest_data_us" / "earn_dates.json"))
idx = C.index
liq = (C >= 5) & ((C * V).rolling(20).median() >= 20e6)
rows = []
for tk, L in ed.items():
    if tk not in C.columns:
        continue
    prev_moves = []
    for s in sorted(L):
        t = pd.Timestamp(s).tz_convert("America/New_York")
        d = t.normalize().tz_localize(None)
        if t.hour > 9 or (t.hour == 9 and t.minute >= 30):
            d = d + pd.Timedelta(days=1)
        pos = idx.searchsorted(d)
        if pos < 70 or pos >= len(idx) - 1:
            continue
        c = C[tk].values
        if not (np.isfinite(c[pos]) and np.isfinite(c[pos - 1]) and np.isfinite(c[pos - 61])):
            continue
        move = c[pos] / c[pos - 1] - 1
        r20 = c[pos - 1] / c[pos - 21] - 1
        r60 = c[pos - 1] / c[pos - 61] - 1
        rs60 = r60 - (spy.values[pos - 1] / spy.values[pos - 61] - 1)
        hist_up = np.mean([m > 0 for m in prev_moves]) if len(prev_moves) >= 6 else np.nan
        last_m = prev_moves[-1] if prev_moves else np.nan
        sma50 = np.nanmean(c[pos - 50:pos])
        rows.append(dict(tk=tk, date=idx[pos], move=move, r20=r20, rs60=rs60, hist_up=hist_up, last=last_m,
                         above50=c[pos - 1] > sma50, liq=bool(liq[tk].values[pos - 1])))
        prev_moves.append(move)
df = pd.DataFrame(rows)
df = df[df.liq & (df.date >= "2016-01-01")].copy()
df["up"] = df.move > 0
oos = df.date >= "2022-01-01"
print("reports", len(df), " always-UP hit all %.1f%%  OOS %.1f%%" % (df.up.mean() * 100, df[oos].up.mean() * 100))


def test(name, call_up, call_dn):
    for lab, sub in (("ALL", df), ("OOS", df[oos])):
        cu, cd = call_up.loc[sub.index], call_dn.loc[sub.index]
        n_u, n_d = int(cu.sum()), int(cd.sum())
        hu = sub[cu].up.mean() * 100 if n_u else np.nan
        hd = (~sub[cd].up).mean() * 100 if n_d else np.nan
        print(f"{name:36s} {lab}: UP calls n={n_u:6d} right {hu:5.1f}% | DOWN calls n={n_d:6d} right {hd:5.1f}%")


test("history lean (>=70% / <=30% up)", df.hist_up >= .7, df.hist_up <= .3)
test("run-up 20d (>+10% / <-10%)", df.r20 > .10, df.r20 < -.10)
test("fade run-up (>+10% => DOWN)", df.r20 < -.10, df.r20 > .10)
test("RS60 strong / weak (+-15%)", df.rs60 > .15, df.rs60 < -.15)
test("above/below 50d + RS", (df.above50) & (df.rs60 > 0), (~df.above50) & (df.rs60 < 0))
test("last reaction repeats (+-5%)", df["last"] > .05, df["last"] < -.05)
test("last reaction REVERSES", df["last"] < -.05, df["last"] > .05)
