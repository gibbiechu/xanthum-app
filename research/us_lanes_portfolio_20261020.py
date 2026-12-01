"""All US tested lanes run together as ONE paper book, exactly like us_edge live (2026-10-20, owner: "with all new setups
and old ones, how much can we earn — backtest").
Rules = live rules: $1,000 per trade, ≤5 new per lane per day, ≤20 open per lane, one open position per ticker across lanes,
lane priority power → vrev → small → rsl → shock → dip, signal on day-i close → buy day i+1 OPEN, 0.2% round-trip cost,
time exit at the CLOSE after N sessions, disaster stop checked on closes (−25% old lanes, −35% new 60-session lanes).
Hold: power 40, vrev/small/rsl 60, shock 20, leader dip 10 sessions. Ranking within a lane as live.
Not included: ETF dip + buy zones (separate data / limit fills), Morning Scan cards, insider lanes.
Same 976-stock survivor-biased list → numbers are OPTIMISTIC. Reported: per year P&L $, trades, win %, peak $ deployed,
return on peak capital, and SPY bought with the same average capital. Variants: OLD lanes only vs OLD + NEW."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from us_strategy_search import panel, ROOT

P = panel()
O, H, L, C, V = (P[k] for k in ("Open", "High", "Low", "Close", "Volume"))
dates = C.index
spy = C["SPY"]
st = [c for c in C.columns if c != "SPY"]
O, C, V = O[st], C[st], V[st]
dv = (C * V).rolling(20).median().shift(1)
liq = (C >= 5) & (dv >= 20e6)
v20 = V.rolling(20).mean().shift(1)
r1 = C.pct_change(fill_method=None)
vx = V / v20
shock = (r1 >= 0.08) & (V >= 2 * v20)
chain = shock & (shock.shift(1).rolling(60).sum() >= 1)
recent = shock.shift(5).rolling(21).sum() >= 1
rng8 = C.rolling(8).max().shift(1) / C.rolling(8).min().shift(1) - 1
flag = recent & (rng8 <= 0.15) & (C > C.rolling(8).max().shift(1)) & (V >= 1.5 * v20)
up40 = C.shift(10) / C.shift(50) - 1
rng10 = C.rolling(10).max().shift(1) / C.rolling(10).min().shift(1) - 1
htf = (up40 >= 0.80) & (rng10 <= 0.20) & (C > C.rolling(10).max().shift(1))
power = chain | flag | htf
dd60 = (C / C.rolling(60).max() - 1).shift(1)
vrev = shock & (dd60 <= -0.25)
small = shock & (dv <= 60e6)
r126 = C / C.shift(126) - 1
rk = r126.where(liq).rank(axis=1, pct=True)
spy50 = spy > spy.rolling(50).mean()
rsl = (rk >= 0.95) & (C >= C.rolling(252).max().shift(1))
rsl = rsl & pd.DataFrame(np.repeat(spy50.values[:, None], len(st), 1), index=dates, columns=st)
d = C.diff()
g2 = d.clip(lower=0).ewm(alpha=0.5, adjust=False).mean(); l2 = (-d.clip(upper=0)).ewm(alpha=0.5, adjust=False).mean()
rsi2 = 100 - 100 / (1 + g2 / l2.replace(0, np.nan))
s50, s200 = C.rolling(50).mean(), C.rolling(200).mean()
spy5 = spy / spy.shift(5) - 1
rs60 = C.pct_change(60, fill_method=None).sub(spy.pct_change(60), axis=0)
dip = (rsi2 < 10) & (C > s200) & (s50 > s200) & (rs60 >= 0.10)
dip = dip & pd.DataFrame(np.repeat((spy5 < -0.01).values[:, None], len(st), 1), index=dates, columns=st)

LANES = {  # name: (signal, rank key (higher first), hold sessions, stop fraction)
    "power": (power & liq, vx, 40, 0.75),
    "vrev": (vrev & liq, -dd60, 60, 0.65),
    "small": (small & liq, vx, 60, 0.65),
    "rsl": (rsl & liq, r126, 60, 0.65),
    "shock": (shock & liq, vx, 20, 0.75),
    "dip": (dip & liq, rs60, 10, 0.75),
}
NEW = {"vrev", "small", "rsl"}
Ov, Cv = O.values, C.values
T, K = Cv.shape


def run(lanes):
    sig = {n: LANES[n][0].fillna(False).values.astype(bool) for n in lanes}
    key = {n: LANES[n][1].values for n in lanes}
    open_pos = []          # dicts
    held = set()
    closed = []
    deployed = np.zeros(T)
    for i in range(260, T - 1):
        # exits on day i close
        keep = []
        for p in open_pos:
            c = Cv[i, p["k"]]
            if i >= p["j"] and np.isfinite(c) and (c <= p["stop"] or i - p["j"] + 1 >= p["hold"]):
                closed.append({**p, "exit_i": i, "ret": c / p["e"] - 1 - 0.002})
                held.discard(p["k"])
            else:
                keep.append(p)
        open_pos = keep
        # new entries from day-i signals, filled day i+1 open
        for n in lanes:
            mine = sum(1 for p in open_pos if p["lane"] == n)
            room = min(5, 20 - mine)
            if room <= 0:
                continue
            ks = np.flatnonzero(sig[n][i])
            if not len(ks):
                continue
            ks = ks[np.argsort(-np.nan_to_num(key[n][i, ks], nan=-9e9))]
            for k in ks:
                if room <= 0:
                    break
                if k in held:
                    continue
                e = Ov[i + 1, k]
                if not np.isfinite(e) or e <= 0:
                    continue
                open_pos.append({"lane": n, "k": k, "j": i + 1, "e": e, "stop": e * LANES[n][3], "hold": LANES[n][2], "d": dates[i + 1]})
                held.add(k)
                room -= 1
        deployed[i] = 1000 * len(open_pos)
    t = pd.DataFrame(closed)
    t["pnl"] = 1000 * t.ret
    t["y"] = pd.to_datetime(t.d).dt.year
    out = {"years": {}, "lanes": {}}
    for y, g in t.groupby("y"):
        idx = (dates.year == y)
        peak = float(deployed[idx].max()); avg = float(deployed[idx].mean())
        sp = spy[idx]
        spy_ret = float(sp.iloc[-1] / sp.iloc[0] - 1) if len(sp) > 1 else 0
        out["years"][int(y)] = {"trades": int(len(g)), "win": round(100 * (g.ret > 0).mean(), 1), "pnl": round(g.pnl.sum()),
                                "peak_cap": round(peak), "avg_cap": round(avg), "ret_on_peak": round(100 * g.pnl.sum() / max(peak, 1), 1),
                                "spy_same_avg_cap": round(avg * spy_ret)}
    for n, g in t.groupby("lane"):
        out["lanes"][n] = {"trades": int(len(g)), "win": round(100 * (g.ret > 0).mean(), 1), "avg": round(100 * g.ret.mean(), 2),
                           "pnl": round(g.pnl.sum())}
    oos = t[pd.to_datetime(t.d) >= "2022-01-01"]
    out["oos_2022_on"] = {"trades": int(len(oos)), "pnl": round(oos.pnl.sum()), "win": round(100 * (oos.ret > 0).mean(), 1),
                          "avg": round(100 * oos.ret.mean(), 2), "per_year": round(oos.pnl.sum() / (len(set(oos.y)) - 0.2), 0)}
    return out


res = {}
for name, lanes in (("OLD lanes (power, shock, leader dip)", ["power", "shock", "dip"]),
                    ("OLD + NEW (power, V-reversal, small shock, RS leader, shock, leader dip)", ["power", "vrev", "small", "rsl", "shock", "dip"])):
    r = run(lanes)
    res[name] = r
    print("\n==", name)
    for y, v in r["years"].items():
        print(f"  {y}: {v['trades']:4} trades  win {v['win']:5}%  P&L ${v['pnl']:>8,}  peak ${v['peak_cap']:>7,}  avg ${v['avg_cap']:>7,}"
              f"  = {v['ret_on_peak']:+.1f}% on peak  | SPY same avg cap ${v['spy_same_avg_cap']:>7,}")
    for n, v in r["lanes"].items():
        print(f"  lane {n:6} {v['trades']:5} trades win {v['win']}% avg {v['avg']:+.2f}% P&L ${v['pnl']:,}")
    print("  2022→ :", r["oos_2022_on"])
(ROOT / "research" / "us_lanes_portfolio_20261020_result.json").write_text(json.dumps(res, indent=1, default=str))
