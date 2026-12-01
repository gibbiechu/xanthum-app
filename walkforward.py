"""
walkforward.py — does the Morning Scan's chart rule actually make money, and
which settings make it better? Tested honestly on 2 years of real prices
(2026-09-29).

WHAT IS TESTED — the rule layer that produces every scan candidate
(run.build_signal_card): LONG when price > 10-day > 50-day and daily RSI in
a band; SHORT the mirror image; stop = k × the stock's daily volatility;
target = R × the stop distance. (The AI debate can't be replayed on
history — it would cost thousands of LLM calls and could leak hindsight —
so this measures the base the debate is layered on.)

INTEGRITY RULES (same as the Strategy Lab, never relaxed):
  · signal on day t's close → fill at day t+1's OPEN (no lookahead)
  · if one bar touches both stop and target, the STOP wins
  · 0.10% cost per round trip (commission + slippage), always charged
  · max hold 20 trading days, one open trade per stock at a time
  · every result reported next to simply holding the S&P 500

WALK-FORWARD: the 2 years are cut into 4 half-year blocks. For each block,
the settings are chosen using ONLY the data before it, then scored on the
block they've never seen. The out-of-sample total is the honest number.

KNOWN LIMIT — survivorship: the stock list is today's liquid names, so
companies that collapsed or delisted in the last 2 years are missing. That
flatters every setting equally; it's why the comparison between settings
matters more than the absolute return.
"""
from __future__ import annotations

import itertools
import json
import math
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "walkforward_result.json"
TUNING = ROOT / "scan_tuning.json"
COST = 0.001
MAX_HOLD = 20

BASE_UNIVERSE = (
    "AAPL MSFT NVDA AMZN GOOGL META TSLA AVGO JPM V MA UNH XOM LLY JNJ PG HD COST MRK ABBV CVX PEP KO ADBE CRM "
    "NFLX AMD INTC QCOM TXN MU AMAT LRCX KLAC ORCL CSCO IBM NOW INTU PANW CRWD SNOW DDOG NET ZS PLTR SHOP UBER "
    "ABNB DASH COIN MSTR SQ PYPL SOFI HOOD RBLX U ROKU SNAP PINS DKNG CVNA AFRM UPST IONQ RGTI SMCI DELL HPE ANET "
    "MRVL ON NXPI ARM TSM ASML BA CAT DE GE HON LMT RTX UPS FDX GS MS BAC WFC C SCHW BLK AXP DIS CMCSA T VZ WMT TGT "
    "LOW NKE SBUX MCD CMG LULU F GM RIVN NIO LI PDD BABA JD BIDU SE MELI NU FSLR ENPH SEDG PLUG OXY SLB HAL DVN "
    "FCX NEM GOLD AA CLF X MRNA PFE BMY GILD REGN VRTX ISRG DXCM TMO DHR"
).split()

GRID = {
    "stop_mult": [1.5, 2.5, 3.5],      # stop = k × daily volatility (live today: 2.5)
    "target_r": [1.5, 2.5],            # T1 = R × stop distance      (live today: 1.5)
    "need_200": [0, 1],                # also require price above the 200-day
    "need_rs": [0, 1],                 # stock beat the S&P over the last 3 months
    "no_chase": [0, 1],                # skip if the signal day moved > 2.5× a normal day
    "shorts": [0, 1],                  # take SHORT setups too
}
LIVE = {"stop_mult": 2.5, "target_r": 1.5, "need_200": 0, "need_rs": 0, "no_chase": 0, "shorts": 1}


def _load(tickers: list[str]):
    import yfinance as yf
    data = yf.download(tickers + ["SPY"], period="3y", progress=False, auto_adjust=True, group_by="ticker",
                       threads=8)
    out = {}
    for t in tickers + ["SPY"]:
        try:
            df = data[t].dropna(subset=["Open", "High", "Low", "Close"])
            if len(df) > 300:
                df.index = df.index.tz_localize(None) if df.index.tz else df.index
                out[t] = df
        except Exception:
            pass
    return out


def _features(df, spy):
    import numpy as np
    import pandas as pd
    c = df["Close"]
    f = pd.DataFrame(index=df.index)
    f["o"], f["h"], f["l"], f["c"] = df["Open"], df["High"], df["Low"], c
    f["s10"], f["s50"], f["s200"] = c.rolling(10).mean(), c.rolling(50).mean(), c.rolling(200).mean()
    d = c.diff()
    g = d.clip(lower=0).rolling(14).mean()
    l_ = (-d.clip(upper=0)).rolling(14).mean()
    f["rsi"] = 100 - 100 / (1 + g / l_.replace(0, np.nan))
    r = c.pct_change()
    f["vol"] = r.rolling(14).std()
    f["ret1"] = r
    sp = spy["Close"].reindex(df.index).ffill()
    f["rs63"] = c.pct_change(63) - sp.pct_change(63)
    return f.dropna()


def _simulate(f, p: dict, start, end) -> list[dict]:
    """Trades whose SIGNAL day is in [start, end)."""
    trades = []
    idx = f.index
    o, h, l, c = f["o"].values, f["h"].values, f["l"].values, f["c"].values
    s10, s50, s200, rsi = f["s10"].values, f["s50"].values, f["s200"].values, f["rsi"].values
    vol, ret1, rs = f["vol"].values, f["ret1"].values, f["rs63"].values
    i, n = 0, len(f)
    while i < n - 1:
        if not (start <= idx[i] < end):
            i += 1
            continue
        side = 0
        if c[i] > s10[i] > s50[i] and 45 <= rsi[i] <= 70:
            side = 1
        elif p["shorts"] and c[i] < s10[i] < s50[i] and 30 <= rsi[i] <= 55:
            side = -1
        if side == 0:
            i += 1
            continue
        if p["need_200"] and (side * (c[i] - s200[i]) <= 0):
            i += 1
            continue
        if p["need_rs"] and side * rs[i] <= 0:
            i += 1
            continue
        if p["no_chase"] and side * ret1[i] > 2.5 * vol[i]:
            i += 1
            continue
        stop_pct = max(0.02, min(0.08, vol[i] * p["stop_mult"]))
        fill = o[i + 1]
        stop = fill * (1 - side * stop_pct)
        tgt = fill * (1 + side * stop_pct * p["target_r"])
        exit_px, j = None, i + 1
        for j in range(i + 1, min(n, i + 1 + MAX_HOLD)):
            hit_stop = l[j] <= stop if side == 1 else h[j] >= stop
            hit_tgt = h[j] >= tgt if side == 1 else l[j] <= tgt
            if hit_stop:
                exit_px = min(stop, o[j]) if side == 1 else max(stop, o[j])   # gaps fill at the open
                break
            if hit_tgt:
                exit_px = tgt
                break
        if exit_px is None:
            exit_px = c[j]
        ret = side * (exit_px / fill - 1) - COST
        trades.append({"date": idx[i].strftime("%Y-%m-%d"), "side": side, "ret": ret,
                       "r": ret / stop_pct, "days": j - i})
        i = j + 1                                  # one trade per stock at a time
    return trades


def _score(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0, "exp_r": None}
    rs = [t["r"] for t in trades]
    rets = [t["ret"] for t in trades]
    w = [x for x in rs if x > 0]
    lo = [x for x in rs if x <= 0]
    return {"n": len(rs), "win": round(100 * len(w) / len(rs), 1), "exp_r": round(sum(rs) / len(rs), 3),
            "avg_ret_pct": round(100 * sum(rets) / len(rets), 2),
            "pf": round(sum(w) / abs(sum(lo)), 2) if lo and sum(lo) else None,
            "total_r": round(sum(rs), 1)}


def run(tickers: list[str] | None = None, progress=None) -> dict:
    import pandas as pd
    tickers = list(dict.fromkeys((tickers or []) + BASE_UNIVERSE))[:220]
    if progress:
        progress(f"Downloading 3 years of prices for {len(tickers)} stocks…", 10)
    data = _load(tickers)
    spy = data.pop("SPY")
    feats = {t: _features(df, spy) for t, df in data.items()}
    feats = {t: f for t, f in feats.items() if len(f) > 300}
    end_all = max(f.index[-1] for f in feats.values()) - pd.Timedelta(days=30)   # leave room for exits
    start_all = end_all - pd.Timedelta(days=730)
    folds = [start_all + pd.Timedelta(days=int(182.5 * k)) for k in range(5)]
    combos = [dict(zip(GRID, v)) for v in itertools.product(*GRID.values())]
    key = lambda p: json.dumps(p, sort_keys=True)
    if progress:
        progress(f"Simulating {len(combos)} settings × {len(feats)} stocks × 2 years…", 30)
    # trades per combo per fold (signal-date based), plus a pre-period for the first training window
    pre_start = start_all - pd.Timedelta(days=365)
    by_combo = {}
    for ci, p in enumerate(combos):
        tr = []
        for f in feats.values():
            tr += _simulate(f, p, pre_start, folds[-1])
        by_combo[key(p)] = tr
        if progress and ci % 12 == 0:
            progress(f"Simulating settings {ci + 1}/{len(combos)}…", 30 + int(55 * ci / len(combos)))

    def window(trs, a, b):
        a, b = a.strftime("%Y-%m-%d"), b.strftime("%Y-%m-%d")
        return [t for t in trs if a <= t["date"] < b]

    # walk-forward: choose on everything BEFORE the fold, test on the fold
    oos_wf, oos_live, picks = [], [], []
    for k in range(4):
        train_a, train_b, test_a, test_b = pre_start, folds[k], folds[k], folds[k + 1]
        best, best_s = None, -9
        for p in combos:
            s = _score(window(by_combo[key(p)], train_a, train_b))
            if s["n"] >= 60 and s["exp_r"] is not None and s["exp_r"] > best_s:
                best, best_s = p, s["exp_r"]
        test_tr = window(by_combo[key(best)], test_a, test_b) if best else []
        oos_wf += test_tr
        oos_live += window(by_combo[key(LIVE)], test_a, test_b)
        picks.append({"chosen": best,
                      "train_exp_r": best_s, "test": _score(test_tr) | {"period": f"{test_a:%Y-%m-%d} → {test_b:%Y-%m-%d}"}})
    # final recommendation = best on ALL of the last 2 years (for going forward)
    full = []
    for p in combos:
        s = _score(window(by_combo[key(p)], start_all, folds[-1]))
        if s["n"] >= 100:
            full.append((s["exp_r"], p, s))
    full.sort(key=lambda x: -x[0])
    spy_c = spy["Close"]
    spy_ret = float(spy_c[spy_c.index >= start_all].iloc[0])
    spy_ret = (float(spy_c[spy_c.index < folds[-1]].iloc[-1]) / spy_ret - 1) * 100
    res = {"generated": datetime.now().isoformat(timespec="minutes"), "stocks": len(feats),
           "period": f"{start_all:%Y-%m-%d} → {folds[-1]:%Y-%m-%d}", "settings_tested": len(combos),
           "live_rules_oos": _score(oos_live), "walkforward_oos": _score(oos_wf), "folds": picks,
           "best_full_period": [{"params": p, **s} for _, p, s in full[:5]],
           "worst_full_period": [{"params": p, **s} for _, p, s in full[-3:]],
           "live_full_period": _score(window(by_combo[key(LIVE)], start_all, folds[-1])),
           "spy_buy_hold_pct": round(spy_ret, 1), "live_params": LIVE,
           "method": ("next-open fills · stop wins ties · 0.10% cost per trade · 20-day max hold · "
                      "4 half-year walk-forward folds · survivorship bias: today's stock list")}
    OUT.write_text(json.dumps(res, indent=1, default=str))
    return res


def apply_if_better(res: dict) -> dict:
    """Adopt the walk-forward pick for live scans ONLY if it beat the live
    rules out-of-sample AND made money out-of-sample. Otherwise keep live."""
    wf, live = res["walkforward_oos"], res["live_rules_oos"]
    best = (res.get("best_full_period") or [{}])[0].get("params")
    ok = (best and wf.get("exp_r") is not None and live.get("exp_r") is not None
          and wf["exp_r"] > live["exp_r"] and wf["exp_r"] > 0)
    decision = {"adopted": bool(ok), "params": best if ok else LIVE,
                "reason": (f"walk-forward out-of-sample {wf.get('exp_r')}R/trade beat live {live.get('exp_r')}R "
                           f"and was positive" if ok else
                           f"not adopted: walk-forward {wf.get('exp_r')}R vs live {live.get('exp_r')}R "
                           f"(must beat live AND be > 0)"),
                "at": datetime.now().isoformat(timespec="minutes")}
    TUNING.write_text(json.dumps(decision, indent=1))
    return decision


def tuning() -> dict:
    try:
        d = json.loads(TUNING.read_text())
        return d.get("params") or LIVE
    except Exception:
        return LIVE


if __name__ == "__main__":
    r = run(progress=lambda m, p: print(f"[{p}%] {m}", flush=True))
    print(json.dumps({k: r[k] for k in ("period", "stocks", "live_rules_oos", "walkforward_oos",
                                        "live_full_period", "spy_buy_hold_pct")}, indent=1))
    for f in r["folds"]:
        print(" fold", f["test"]["period"], f["chosen"], f["test"])
    print("TOP:")
    for b in r["best_full_period"]:
        print("  ", b)
    print("WORST:")
    for b in r["worst_full_period"]:
        print("  ", b)
    print(apply_if_better(r))


# ======================================================================
# Stage 2 (2026-09-29): on top of the adopted base rule, test the next
# engine ideas with the SAME integrity rules, and simulate the scan the way
# it really works — at most 5 new trades per day, one per stock.
#   market   skip new buys when the S&P 500 is below its 200-day
#   rs       only stocks in the top X% of the whole list by 3-month strength
#   volume   signal day's volume above its 20-day average
#   exit     fixed target · trail (stop follows the high) · scale (half at
#            1.5R, rest trails)
#   hold     20 or 40 trading days
#   rank     which 5 to take each day: strongest relative strength first,
#            or no ranking (alphabetical ≈ random)
# ======================================================================
STAGE2 = ROOT / "walkforward_stage2.json"
GRID2 = {"market": [0, 1], "rs_top": [0, 50, 30], "volume": [0, 1], "exit": ["fixed", "trail", "scale"],
         "hold": [20, 40], "rank": ["rs", "none"]}
BASE2 = {"market": 0, "rs_top": 0, "volume": 0, "exit": "fixed", "hold": 20, "rank": "none"}


def _panel(data: dict):
    import numpy as np
    import pandas as pd
    spy = data["SPY"]
    tks = [t for t in data if t != "SPY"]
    F = {}
    for t in tks:
        df = data[t]
        f = _features(df, spy)
        f["vr"] = (df["Volume"] / df["Volume"].rolling(20).mean()).reindex(f.index)
        F[t] = f
    rs = pd.DataFrame({t: f["rs63"] for t, f in F.items()})
    rs_pct = rs.rank(axis=1, pct=True) * 100
    spy_up = (spy["Close"] > spy["Close"].rolling(200).mean())
    return F, rs_pct, spy_up


def _candidates(F, rs_pct, spy_up, base: dict, p: dict, start, end) -> list[tuple]:
    out = []
    for t, f in F.items():
        s = f[(f.index >= start) & (f.index < end)]
        if s.empty:
            continue
        c, s10, s50, s200, rsi = s["c"], s["s10"], s["s50"], s["s200"], s["rsi"]
        m = (c > s10) & (s10 > s50) & (rsi >= 45) & (rsi <= 70)
        if base.get("need_200"):
            m &= c > s200
        if base.get("no_chase"):
            m &= ~(s["ret1"] > 2.5 * s["vol"])
        if p["volume"]:
            m &= s["vr"] > 1.0
        if p["market"]:
            m &= spy_up.reindex(s.index).fillna(False)
        rp = rs_pct[t].reindex(s.index)
        if p["rs_top"]:
            m &= rp >= (100 - p["rs_top"])
        for d in s.index[m.fillna(False).values]:
            out.append((d, t, float(rp.get(d, 50) if rp.get(d, 50) == rp.get(d, 50) else 50)))
    return out


def _trade(f, d, base: dict, p: dict) -> dict | None:
    i = f.index.get_loc(d)
    n = len(f)
    if i + 1 >= n:
        return None
    o, h, l, c = f["o"].values, f["h"].values, f["l"].values, f["c"].values
    vol = f["vol"].values[i]
    sp = max(0.02, min(0.08, vol * base["stop_mult"]))
    fill = o[i + 1]
    stop, tgt = fill * (1 - sp), fill * (1 + sp * base["target_r"])
    half_tgt = fill * (1 + sp * 1.5)
    trail_d = fill * sp
    hi, half_done, parts, j = fill, False, [], i + 1
    last = min(n, i + 1 + p["hold"])
    for j in range(i + 1, last):
        if l[j] <= stop:
            px = min(stop, o[j])
            parts.append(((0.5 if half_done else 1.0), px))
            break
        if p["exit"] == "fixed" and h[j] >= tgt:
            parts.append((1.0, tgt))
            break
        if p["exit"] == "scale" and not half_done and h[j] >= half_tgt:
            parts.append((0.5, half_tgt))
            half_done = True
            stop = max(stop, fill)                  # rest at breakeven or better
        hi = max(hi, h[j])
        if p["exit"] in ("trail", "scale"):
            stop = max(stop, hi - trail_d)
    else:
        parts.append(((0.5 if half_done else 1.0), c[last - 1]))
    if not parts or abs(sum(w for w, _ in parts) - 1.0) > 1e-6:
        if half_done and len(parts) == 1:
            parts.append((0.5, c[j]))
    ret = sum(w * (px / fill - 1) for w, px in parts) - COST
    return {"date": d.strftime("%Y-%m-%d"), "ret": ret, "r": ret / sp, "days": j - i, "exit_idx": j}


def _run_combo(F, rs_pct, spy_up, base, p, start, end) -> list[dict]:
    cands = _candidates(F, rs_pct, spy_up, base, p, start, end)
    by_day = {}
    for d, t, r in cands:
        by_day.setdefault(d, []).append((t, r))
    busy_until = {}
    trades = []
    for d in sorted(by_day):
        day = by_day[d]
        day.sort(key=(lambda x: -x[1]) if p["rank"] == "rs" else (lambda x: x[0]))
        taken = 0
        for t, _ in day:
            if taken >= 5:
                break
            if busy_until.get(t) is not None and d <= busy_until[t]:
                continue
            tr = _trade(F[t], d, base, p)
            if tr:
                trades.append(tr)
                busy_until[t] = F[t].index[min(tr["exit_idx"], len(F[t]) - 1)]
                taken += 1
    return trades


def run_stage2(progress=None) -> dict:
    import pandas as pd
    base = tuning()
    tickers = list(dict.fromkeys(BASE_UNIVERSE))
    if progress:
        progress("Downloading 3 years of prices…", 5)
    data = _load(tickers)
    F, rs_pct, spy_up = _panel(data)
    end_all = max(f.index[-1] for f in F.values()) - pd.Timedelta(days=60)
    start_all = end_all - pd.Timedelta(days=730)
    folds = [start_all + pd.Timedelta(days=int(182.5 * k)) for k in range(5)]
    pre = start_all - pd.Timedelta(days=365)
    combos = [dict(zip(GRID2, v)) for v in itertools.product(*GRID2.values())]
    key = lambda p: json.dumps(p, sort_keys=True)
    allt = {}
    for ci, p in enumerate(combos):
        allt[key(p)] = _run_combo(F, rs_pct, spy_up, base, p, pre, folds[-1])
        if progress and ci % 8 == 0:
            progress(f"Settings {ci + 1}/{len(combos)}…", 10 + int(80 * ci / len(combos)))

    def win(trs, a, b):
        a, b = a.strftime("%Y-%m-%d"), b.strftime("%Y-%m-%d")
        return [t for t in trs if a <= t["date"] < b]

    oos_wf, oos_base, folds_out = [], [], []
    for k in range(4):
        best, bs = None, -9
        for p in combos:
            s = _score(win(allt[key(p)], pre, folds[k]))
            if s["n"] >= 60 and s["exp_r"] > bs:
                best, bs = p, s["exp_r"]
        t_wf = win(allt[key(best)], folds[k], folds[k + 1]) if best else []
        oos_wf += t_wf
        if best:   # compare on the SAME folds only — a fold with no training data proves nothing
            oos_base += win(allt[key(BASE2)], folds[k], folds[k + 1])
        folds_out.append({"period": f"{folds[k]:%Y-%m-%d} → {folds[k+1]:%Y-%m-%d}", "chosen": best,
                          "test": _score(t_wf), "base": _score(win(allt[key(BASE2)], folds[k], folds[k + 1]))})
    full = sorted(((_score(win(allt[key(p)], start_all, folds[-1])), p) for p in combos),
                  key=lambda x: -(x[0]["exp_r"] or -9))
    spy_c = data["SPY"]["Close"]
    spy_ret = (float(spy_c[spy_c.index < folds[-1]].iloc[-1]) / float(spy_c[spy_c.index >= start_all].iloc[0]) - 1) * 100
    res = {"generated": datetime.now().isoformat(timespec="minutes"), "base_rule": base, "stocks": len(F),
           "period": f"{start_all:%Y-%m-%d} → {folds[-1]:%Y-%m-%d}", "settings_tested": len(combos),
           "base_oos": _score(oos_base), "walkforward_oos": _score(oos_wf), "folds": folds_out,
           "top": [{"params": p, **s} for s, p in full[:6]], "base_full": _score(win(allt[key(BASE2)], start_all, folds[-1])),
           "spy_buy_hold_pct": round(spy_ret, 1),
           "method": "max 5 new trades/day, one per stock · next-open fill · stop wins ties · 0.10% cost · "
                     "4 half-year walk-forward folds · today's stock list (survivorship bias)"}
    STAGE2.write_text(json.dumps(res, indent=1, default=str))
    return res


def apply_stage2(res: dict) -> dict:
    wf, base = res["walkforward_oos"], res["base_oos"]
    best = res["top"][0]["params"]
    ok = wf.get("exp_r") is not None and base.get("exp_r") is not None and wf["exp_r"] > base["exp_r"] and wf["exp_r"] > 0
    d = json.loads(TUNING.read_text()) if TUNING.exists() else {"params": LIVE}
    d["stage2"] = {"adopted": bool(ok), "params": best if ok else BASE2,
                   "reason": (f"stage-2 walk-forward {wf.get('exp_r')}R/trade beat the base rule's {base.get('exp_r')}R "
                              f"out-of-sample" if ok else f"not adopted: {wf.get('exp_r')}R vs base {base.get('exp_r')}R"),
                   "at": datetime.now().isoformat(timespec="minutes")}
    TUNING.write_text(json.dumps(d, indent=1))
    return d["stage2"]


def stage2() -> dict:
    try:
        return (json.loads(TUNING.read_text()).get("stage2") or {}).get("params") or BASE2
    except Exception:
        return BASE2
