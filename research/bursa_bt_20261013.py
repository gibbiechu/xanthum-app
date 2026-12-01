"""Bursa backtest 2026-10-13 (owner: "does the pre-earnings method work? can we swing trade Bursa too?").

Data: backtest_data/px_*.pkl (Yahoo daily OHLCV, ~8y, ~690 Bursa stocks, cached 2026-10-02) + earnings_dates.json.
Rules everywhere: signal at day-i close, entry next OPEN, stop wins if a bar hits stop and target, gaps fill at the open,
0.5% round-trip cost. Survivor-biased (today's listed stocks only) → results are optimistic.

PART A — pre-earnings volume rule (pre_earnings_watch.evaluate_buy trigger) in the 60→4 days window before a report.
  V1 raw rule (as 2026-10-02)      V2 + today's paper filters (price ≥ RM0.20, median value ≥ RM150k/day, stop ≥ 4 ticks)
  V3 = V2 but no stop/target, just hold to report-3d        V4 = V2 with the stop checked on the CLOSE (how the live model grades)
  Baseline = every 5th non-signal day in the same windows, same filters, same exits → "edge" = signal − baseline.
PART B — Bursa swing: 20-day breakout on volume in an uptrend (close > prior 20-day high, vol ≥ 1.5×/2× 20d avg,
  close > 200d, 50d > 200d), price ≥ RM0.20 and median value ≥ RM500k/day; stop 3×ATR14 (max −12%), target 2.5R / 1R / 0.5R,
  20-day time stop; one position per stock at a time. Baseline = random uptrend days with the same exits.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "backtest_data"
COST = 0.005


def tick(p):
    return 0.005 if p < 1 else 0.01 if p < 10 else 0.02 if p < 100 else 0.10


def load():
    px = {}
    for f in sorted(D.glob("px_*.pkl")):
        px.update(pd.read_pickle(f))
    out = {}
    for tk, df in px.items():
        df = df.dropna(subset=["Close"])
        idx = df.index.tz_localize(None) if df.index.tz is not None else df.index
        out[tk] = (idx, *(df[c].values.astype(float) for c in ("Open", "High", "Low", "Close", "Volume")))
    return out


def vol_signal(o, c, v, i):
    base = v[i - 20:i].mean()
    if base <= 0:
        return False
    if v[i] >= 2 * base and c[i] > o[i]:
        return True
    prior = v[i - 24:i - 4].mean()
    return prior > 0 and v[i - 4:i + 1].mean() >= 1.5 * prior


def sim(o, h, l, c, i, exit_idx, stop, target, close_stop=False):
    j = i + 1
    if j > exit_idx or not (o[j] > 0):
        return None
    e = o[j]
    for k in range(j, exit_idx + 1):
        if stop is not None and o[k] <= stop:
            return o[k] / e - 1 - COST, "stop", k - j
        if target is not None and o[k] >= target:
            return o[k] / e - 1 - COST, "target", k - j
        if stop is not None:
            if close_stop and c[k] <= stop:
                return c[k] / e - 1 - COST, "stop", k - j
            if not close_stop and l[k] <= stop:
                return stop / e - 1 - COST, "stop", k - j
        if target is not None and h[k] >= target:
            return target / e - 1 - COST, "target", k - j
    return c[exit_idx] / e - 1 - COST, "time", exit_idx - j


def stats(r):
    r = np.asarray(r)
    if len(r) == 0:
        return {"n": 0}
    se = r.std() / math.sqrt(len(r)) if len(r) > 1 else float("nan")
    return {"n": len(r), "win": round(100 * (r > 0).mean(), 1), "avg": round(100 * r.mean(), 2),
            "med": round(100 * np.median(r), 2), "band": round(196 * se, 2)}


def fmt(s):
    return "n=0" if not s["n"] else f"n={s['n']:5d} win {s['win']:5.1f}% avg {s['avg']:+.2f}% (±{s['band']:.2f}) med {s['med']:+.2f}%"


# ------------------------------------------------------------------ PART A
def part_a(P, cycles, label):
    res = {k: {"sig": [], "base": [], "years": {}} for k in ("V1", "V2", "V3", "V4")}
    for tk, rdates in cycles.items():
        if tk not in P:
            continue
        dates, o, h, l, c, v = P[tk]
        for R in rdates:
            R = pd.Timestamp(R)
            if R < dates[0] + pd.Timedelta(days=120) or R > dates[-1]:
                continue
            ws, we = R - pd.Timedelta(days=60), R - pd.Timedelta(days=4)
            exit_idx = int(np.searchsorted(dates, R - pd.Timedelta(days=3), side="right") - 1)
            a, b = int(np.searchsorted(dates, ws)), int(np.searchsorted(dates, we, side='right'))
            idxs = [i for i in range(max(a, 30), min(b, len(dates) - 1))]
            fired = {k: False for k in res}
            for n, i in enumerate(idxs):
                last = c[i]
                stop = min(max(l[i - 19:i + 1].min(), 0.90 * last), 0.96 * last)
                tgt = last * 1.10
                value = np.median(c[i - 20:i] * v[i - 20:i])
                filt = last >= 0.20 and value >= 150_000 and (last - stop) / tick(last) >= 4
                sig = vol_signal(o, c, v, i)
                for k in res:
                    if k != "V1" and not filt:
                        continue
                    kw = dict(stop=None, target=None) if k == "V3" else dict(stop=stop, target=tgt, close_stop=(k == "V4"))
                    if sig and not fired[k]:
                        r = sim(o, h, l, c, i, exit_idx, **kw)
                        if r:
                            res[k]["sig"].append(r[0])
                            res[k]["years"].setdefault(dates[i].year, []).append(r[0])
                            fired[k] = True
                    elif not sig and n % 5 == 0:
                        r = sim(o, h, l, c, i, exit_idx, **kw)
                        if r:
                            res[k]["base"].append(r[0])
    print(f"\n=== PART A — pre-earnings volume rule — {label} ===")
    names = {"V1": "raw rule", "V2": "+ paper filters", "V3": "filters, no stop/target", "V4": "filters, stop on close"}
    out = {}
    for k, d in res.items():
        s, b = stats(d["sig"]), stats(d["base"])
        edge = round(s["avg"] - b["avg"], 2) if s["n"] and b["n"] else None
        out[k] = {"signal": s, "baseline": b, "edge": edge,
                  "years": {y: stats(x)["avg"] for y, x in sorted(d["years"].items())}}
        print(f"{k} {names[k]:26} signal {fmt(s)}\n   {'':26} base   {fmt(b)}   EDGE {edge:+.2f}%" if edge is not None else f"{k} {fmt(s)}")
        print(f"   {'':26} by year: " + " | ".join(f"{y} {a:+.1f}%" for y, a in out[k]["years"].items()))
    return out


# ------------------------------------------------------------------ PART B
def part_b(P):
    variants = [("1.5x vol, 2.5R", 1.5, 2.5), ("2x vol, 2.5R", 2.0, 2.5), ("2x vol, 1R", 2.0, 1.0), ("2x vol, 0.5R", 2.0, 0.5)]
    out = {}
    print("\n=== PART B — Bursa swing: 20-day breakout on volume, uptrend, liquid (≥RM500k/day) ===")
    for name, vx, rmult in variants:
        sig, base, yrs, half = [], [], {}, {"2019-2022": [], "2023-2026": []}
        for tk, (dates, o, h, l, c, v) in P.items():
            if len(c) < 260:
                s200 = None
                continue
            s200 = pd.Series(c).rolling(200).mean().values
            s50 = pd.Series(c).rolling(50).mean().values
            tr = np.maximum(h[1:] - l[1:], np.maximum(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))
            atr = np.concatenate([[np.nan], pd.Series(tr).rolling(14).mean().values])
            busy_until = -1
            for i in range(210, len(c) - 2):
                last = c[i]
                if not (last >= 0.20 and s200[i] == s200[i] and last > s200[i] and s50[i] > s200[i]):
                    continue
                value = np.median(c[i - 20:i] * v[i - 20:i])
                if value < 500_000:
                    continue
                stop = max(last - 3 * atr[i], last * 0.88)
                if (last - stop) / tick(last) < 4:
                    continue
                tgt = last + rmult * (last - stop)
                exit_idx = min(i + 21, len(c) - 1)
                is_sig = last > c[i - 20:i].max() and v[i] >= vx * v[i - 20:i].mean() and i > busy_until
                if is_sig:
                    r = sim(o, h, l, c, i, exit_idx, stop, tgt)
                    if r:
                        sig.append(r[0])
                        yrs.setdefault(dates[i].year, []).append(r[0])
                        half["2019-2022" if dates[i].year <= 2022 else "2023-2026"].append(r[0])
                        busy_until = i + 1 + r[2]
                elif i % 7 == 0:
                    r = sim(o, h, l, c, i, exit_idx, stop, tgt)
                    if r:
                        base.append(r[0])
        s, b = stats(sig), stats(base)
        edge = round(s["avg"] - b["avg"], 2) if s["n"] and b["n"] else None
        out[name] = {"signal": s, "baseline": b, "edge": edge, "years": {y: stats(x)["avg"] for y, x in sorted(yrs.items())},
                     "halves": {k: stats(x) for k, x in half.items()}}
        print(f"{name:16} signal {fmt(s)}\n{'':16} base   {fmt(b)}   EDGE {edge:+.2f}%")
        print(f"{'':16} by year: " + " | ".join(f"{y} {a:+.1f}%" for y, a in out[name]["years"].items()))
        print(f"{'':16} halves: " + " | ".join(f"{k} {fmt(x)}" for k, x in out[name]["halves"].items()))
    return out


if __name__ == "__main__":
    P = load()
    print("stocks with prices:", len(P))
    real = json.load(open(D / "earnings_dates.json"))
    cycA = {tk: [d for d in v if d < "2026-09-20"] for tk, v in real.items() if len([d for d in v if d < "2026-09-20"]) >= 4}
    cycB = {tk: [pd.Timestamp(f"{y}-{m:02d}-{d:02d}") + pd.Timedelta(days=60) for y in range(2019, 2027)
                 for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))] for tk in P}
    A1 = part_a(P, cycA, f"SET A real report dates ({len(cycA)} stocks)")
    A2 = part_a(P, cycB, f"SET B proxy dates quarter-end+60d ({len(P)} stocks)")
    B = part_b(P)
    (ROOT / "research" / "bursa_bt_20261013_result.json").write_text(json.dumps({"A_real": A1, "A_proxy": A2, "B_swing": B}, indent=1, default=str))
