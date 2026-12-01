"""2026-10-24 miss study follow-up: the 52-week-high lane bought NOTHING all of October because the regime filter was OFF
and new listings (<252 bars) can never make a '52-week high'. Variants (rules fixed before running):
  A  current live lane: regime filter, −12% stop
  B  regime OFF → still buy, but half size (slot = NAV/20 instead of NAV/10)
  C  young listings: if 60–251 bars, 'high since listing' counts as the 52w high
  D  B + C
ADOPT a variant only if CAGR ≥ A's AND maxDD not worse than −35% AND ≥ 6 of 8 years positive."""
from __future__ import annotations
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bursa_strategy_search import panel  # noqa
from bursa_52w_portfolio import stats, COST  # noqa

def run(P, min_val=500_000, hold=20, stop=0.12, slots=10, start="2019-01-01", off_mode="skip", young=False):
    O, L, C, V = P["Open"], P["Low"], P["Close"], P["Volume"]
    val = (C * V).rolling(20).median().shift(1)
    liq = (C >= 0.20) & (val >= min_val)
    hi = C.rolling(252).max().shift(1)
    if young:
        n = C.notna().cumsum()
        hi_since = C.cummax().shift(1)
        hi = hi.where(n > 252, hi_since.where(n >= 60))
    sig = (C >= hi) & (V >= 1.5 * V.rolling(20).mean().shift(1)) & liq
    ewr = C.pct_change().where(liq.shift(1)).mean(axis=1).fillna(0)
    idx = (1 + ewr).cumprod(); ok = (idx > idx.rolling(200).mean()).values
    rank = (C / C.shift(126) - 1).values
    dates = C.index; o, l, c, s = O.values, L.values, C.values, sig.fillna(False).values
    maxpos = slots * 2 if off_mode == "half" else slots
    cash, pos, eq, trades = 100_000.0, [], [], []
    for i in range(int(np.searchsorted(dates, pd.Timestamp(start))), len(dates) - 1):
        keep = []
        for p in pos:
            j = p["j"]; px = c[i, j]
            if not np.isfinite(px): keep.append(p); continue
            hit = np.isfinite(l[i, j]) and l[i, j] <= p["stop"]
            if hit or i - p["i"] >= hold:
                ex = (min(o[i, j], p["stop"]) if o[i, j] <= p["stop"] else p["stop"]) if hit else px
                cash += p["sh"] * ex * (1 - COST / 2); trades.append(ex / p["e"] - 1 - COST)
            else: keep.append(p)
        pos = keep
        if not ok[i] and off_mode == "skip": cand = []
        else:
            held = {p["j"] for p in pos}
            cand = [j for j in np.flatnonzero(s[i]) if j not in held and np.isfinite(o[i + 1, j]) and o[i + 1, j] > 0]
            cand.sort(key=lambda j: -(rank[i, j] if np.isfinite(rank[i, j]) else -9))
        nav = cash + sum(p["sh"] * (c[i, p["j"]] if np.isfinite(c[i, p["j"]]) else p["e"]) for p in pos)
        div = slots if ok[i] else slots * 2
        for j in cand[:max(0, maxpos - len(pos))]:
            size = min(nav / div, cash)
            if size < 1000: break
            e = o[i + 1, j]; cash -= size
            pos.append({"j": j, "i": i + 1, "e": e, "sh": size * (1 - COST / 2) / e, "stop": e * (1 - stop)})
        nav = cash + sum(p["sh"] * (c[i, p["j"]] if np.isfinite(c[i, p["j"]]) else p["e"]) for p in pos)
        eq.append((dates[i], nav))
    return pd.Series(dict(eq)), np.array(trades)

if __name__ == "__main__":
    P = panel()
    rf = Path(__file__).resolve().parent / "bursa_52w_v2_20261024_result.json"
    out = json.loads(rf.read_text()) if rf.exists() else {}
    want = sys.argv[1] if len(sys.argv) > 1 else ""
    for lab, kw in (("A live: regime skip, stop -12%", {}), ("B regime OFF = half size", {"off_mode": "half"}),
                    ("C young listings", {"young": True}), ("D half size + young", {"off_mode": "half", "young": True})):
        if want and not lab.startswith(want):
            continue
        e, t = run(P, **kw); out[lab] = stats(e, lab, t)
        rf.write_text(json.dumps(out, indent=1, default=str))
