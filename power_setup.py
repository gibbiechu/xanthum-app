"""POWER setups — the "story" stocks (owner 2026-10-19: "our setups are too thin, I want Moderna power").
Tested in research/us_power_pooled_20261019.py (976 largest US stocks, 2016→2026, next-open fill, 0.2% cost, edge vs
random liquid entries with the same 40-session hold, month-clustered bands):
  SHOCK CHAIN      a +8%-on-2x-volume day today AND another one in the prior 60 sessions   (MRNA Aug 19 → Sep 21)
  POST-SHOCK FLAG  a shock 5–25 sessions ago, then 8 quiet sessions (range ≤ 15%), today closes above that range on ≥1.5x vol
  HIGH TIGHT FLAG  up ≥ 80% over 40 sessions, then 10 tight sessions (range ≤ 20%), today closes above them
Pooled, hold 40 sessions: OOS 2022→ 1,283 trades, +5.30% per trade, median +2.40%, 56% win, 19% of trades ≥ +20%,
edge +2.25% (±2.08) vs random entries held as long, in-sample edge +1.44%, 67% of years positive. Narrow pass; the pool
was defined after seeing the parts (selection bias) and the list is survivor-biased → judge on the live paper record.
Trailing-stop exits raised the average less and dropped the win rate to ~41% — not used."""
import numpy as np
import pandas as pd

HOLD_SESSIONS = 40
HOLD_DAYS = 56          # calendar days ≈ 40 sessions (sell_by)
BASE_RATE = ("tested 2022→: POWER setups made +5.3% per trade over 40 sessions, 56% win, 1 in 5 trades ≥ +20%, "
             "+2.25% better than a random stock held as long (narrow pass, unproven live)")


def flags(C: pd.DataFrame, V: pd.DataFrame) -> pd.DataFrame:
    """Return a DataFrame of '' / 'chain' / 'flag' / 'htf' for every date × ticker (C, V = closes, volumes)."""
    v20 = V.rolling(20).mean().shift(1)
    r1 = C.pct_change(fill_method=None)
    shock = (r1 >= 0.08) & (V >= 2 * v20)
    chain = shock & (shock.shift(1).rolling(60).sum() >= 1)
    recent = shock.shift(5).rolling(21).sum() >= 1
    hi8 = C.rolling(8).max().shift(1)
    rng8 = hi8 / C.rolling(8).min().shift(1) - 1
    flag = recent & (rng8 <= 0.15) & (C > hi8) & (V >= 1.5 * v20)
    up40 = C.shift(10) / C.shift(50) - 1
    hi10 = C.rolling(10).max().shift(1)
    rng10 = hi10 / C.rolling(10).min().shift(1) - 1
    htf = (up40 >= 0.80) & (rng10 <= 0.20) & (C > hi10)
    out = pd.DataFrame("", index=C.index, columns=C.columns)
    out = out.mask(htf.fillna(False), "htf").mask(flag.fillna(False), "flag").mask(chain.fillna(False), "chain")
    return out


def check(C: pd.Series, V: pd.Series) -> dict | None:
    """Single ticker, last bar. Returns {'kind','why'} or None."""
    f = flags(C.to_frame("x"), V.to_frame("x"))["x"]
    k = f.iloc[-1]
    if not k:
        return None
    r1 = float(C.iloc[-1] / C.iloc[-2] - 1) * 100
    vx = float(V.iloc[-1] / V.iloc[-21:-1].mean())
    if k == "chain":
        why = f"second big up-day in 60 sessions (+{r1:.1f}% on {vx:.1f}x volume) — a story unfolding, not a one-off"
    elif k == "flag":
        why = f"rested 8 sessions after a recent shock, now breaking out of that range on {vx:.1f}x volume"
    else:
        up = float(C.iloc[-11] / C.iloc[-51] - 1) * 100
        why = f"high tight flag: up {up:.0f}% in 40 sessions, held a tight range for 10, now breaking out"
    return {"kind": k, "why": why, "chg": round(r1, 1), "vol_x": round(vx, 1)}


LABEL = {"chain": "SHOCK CHAIN", "flag": "POST-SHOCK FLAG", "htf": "HIGH TIGHT FLAG"}
