"""Build the BURSA demo paper book (2026-10-31, owner: "for bursa also").

Replay of XANTHUM's only tested Bursa lane — 52-WEEK HIGH ON VOLUME (bursa_52w.py rules; research/bursa_search2_20261028
PASS) — on REAL daily prices (backtest_data_my2/, 1,047 Bursa stocks) over the last ~6 months:
  signal : close >= highest close of the prior 252 sessions (listings with 60-252 sessions: high since listing)
           AND volume >= 1.5x prior 20-day average AND close >= RM0.20 AND median traded value >= RM500k/day
  rank   : 6-month return, best first; <= 5 new per day, <= 40 open, one position per stock
  entry  : next session OPEN, 0.25% cost each side, whole lots (100 shares), RM5,000 per trade
  exit   : -12% stop on the close, or time exit after 20 sessions
Survivor-biased (today's listed stocks) -> optimistic. Output: backfill_bursa_since_start.json (code folder).
"""
import glob
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RM, LOT, COST = 5_000, 100, 0.0025
SESSIONS, CAP_DAY, CAP_OPEN, HOLD, STOP = 0, 5, 20, 20, 0.12

px = {}
for f in sorted(glob.glob(str(ROOT / "backtest_data_my2" / "px_*.pkl"))):
    px.update(pd.read_pickle(f))
names = json.loads((ROOT / "backtest_data_my2" / "names.json").read_text())
O = pd.DataFrame({k: v["Open"] for k, v in px.items()}).sort_index()
C = pd.DataFrame({k: v["Close"] for k, v in px.items()}).reindex(O.index)
V = pd.DataFrame({k: v["Volume"] for k, v in px.items()}).reindex(O.index)
C = C.loc["2024-06-01":]; O = O.reindex(C.index); V = V.reindex(C.index)
dates = C.index
start = int(dates.searchsorted(pd.Timestamp('2026-07-27')))

val = (C * V).rolling(20).median().shift(1)
liq = (C >= 0.20) & (val >= 500_000)
n = C.notna().cumsum()
hi = C.rolling(252, min_periods=60).max().shift(1)
hi = hi.where(n > 252, C.cummax().shift(1).where(n >= 60))
vavg = V.rolling(20).mean().shift(1)
sig = (C >= hi) & (V >= 1.5 * vavg) & liq
r126 = C / C.shift(126) - 1

open_pos, trades = {}, []
for i in range(start, len(dates)):
    for tk in list(open_pos):
        p = open_pos[tk]
        c = C.iat[i, C.columns.get_loc(tk)]
        if not np.isfinite(c):
            continue
        reason = None
        if c <= p["stop"]:
            reason = "−12% stop"
        elif i - p["i0"] + 1 >= HOLD:
            reason = "time exit (20 sessions)"
        if reason:
            open_pos.pop(tk)["row"].update(status="closed", exit_price=round(float(c) * (1 - COST), 4),
                                           exit_date=f"{dates[i].date()} 17:00", close_reason=reason)
    if i + 1 >= len(dates):
        break
    day = dates[i]
    s = sig.loc[day]
    cand = [t for t in s[s.fillna(False)].index if t not in open_pos]
    cand.sort(key=lambda t: -(r126.at[day, t] if np.isfinite(r126.at[day, t]) else -9))
    k = 0
    for t in cand:
        if k >= CAP_DAY or len(open_pos) >= CAP_OPEN:
            break
        o = O.iat[i + 1, O.columns.get_loc(t)]
        if not (np.isfinite(o) and o > 0):
            continue
        entry = round(float(o) * (1 + COST), 4)
        lots = int(RM // (entry * LOT))
        if lots < 1:
            continue
        vx = float(V.at[day, t] / vavg.at[day, t])
        r6 = r126.at[day, t]
        row = {"id": f"demo_b52_{t}_{dates[i + 1].date()}", "ticker": t, "market": "MY",
               "name": names.get(t[:4], t).title(), "entry_price": entry, "entry_date": f"{dates[i + 1].date()} 09:00",
               "qty": lots * LOT, "notional": round(entry * lots * LOT, 2), "direction": "LONG", "status": "open",
               "exit_price": None, "exit_date": None, "stop": round(entry * (1 - STOP), 4),
               "target_1": None, "target_2": None, "strategy_id": "bursa52w", "horizon": "SHORT", "demo": True,
               "source": f"Bursa 52-week high (vol {vx:.1f}x" + (f", 6m {r6 * 100:+.0f}%)" if np.isfinite(r6) else ")"),
               "exit_rule": "time exit (20 sessions) · −12% stop"}
        trades.append(row)
        open_pos[t] = {"i0": i + 1, "stop": entry * (1 - STOP), "row": row}
        k += 1

closed = [t for t in trades if t["status"] == "closed"]
pnl = sum((t["exit_price"] - t["entry_price"]) * t["qty"] for t in closed)
wins = sum(1 for t in closed if t["exit_price"] > t["entry_price"])
r = [(t["exit_price"] / t["entry_price"] - 1) * 100 for t in closed]
(ROOT / "backfill_bursa_since_start.json").write_text(json.dumps(
    {"built": str(pd.Timestamp.now())[:16], "last_bar": str(dates[-1].date()), "per_trade_rm": RM,
     "window": f"{dates[start].date()} → {dates[-1].date()}", "trades": trades}, default=float))
print(f"{len(trades)} trades, {len(closed)} closed, win {wins}/{len(closed)}, realized RM{pnl:,.0f}, "
      f"avg {np.mean(r):+.2f}%/trade, median {np.median(r):+.2f}%, open {len(trades) - len(closed)}")
