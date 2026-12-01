"""
strategy_hunt.py — keeps testing every technical entry family against every exit shape,
looking for setups with a HIGH win rate that still make money after costs (2026-09-30).

Honest rules (so a high number can't be luck or a trick):
  • 3 years of daily bars, ~140 liquid US stocks; next-open fills; stop wins if a bar touches both;
    0.10% cost per trade; today's stock list (survivorship bias — it flatters results a little).
  • Selection is WALK-FORWARD: a setup is chosen using only data BEFORE the period it is scored on.
    The headline number is that out-of-sample score, never the in-sample best.
  • A 'high win rate' trick (tiny target, wide stop) is only accepted if expectancy stays positive.
  • With hundreds of combinations tested some will look great by luck — in-sample lists are labelled
    as such and are NOT adopted.
Output: strategy_hunt.json (read by the Track Record page). Never changes live rules by itself.
"""
from __future__ import annotations

import itertools
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "strategy_hunt.json"
COST = 0.001
STOP_MULTS = [2.0, 3.5, 5.0]
TARGET_RS = [0.3, 0.5, 0.75, 1.0, 1.5, 2.5]
HOLDS = [5, 10, 20]
WIN_GOAL = 70.0


def _feats(df, spy):
    import numpy as np
    import pandas as pd
    c = df["Close"]
    f = pd.DataFrame(index=df.index)
    f["o"], f["h"], f["l"], f["c"] = df["Open"], df["High"], df["Low"], c
    f["s10"], f["s50"], f["s200"] = c.rolling(10).mean(), c.rolling(50).mean(), c.rolling(200).mean()

    def rsi(n):
        d = c.diff()
        g = d.clip(lower=0).rolling(n).mean()
        l_ = (-d.clip(upper=0)).rolling(n).mean()
        return 100 - 100 / (1 + g / l_.replace(0, np.nan))
    f["rsi"], f["rsi2"] = rsi(14), rsi(2)
    r = c.pct_change()
    f["vol"], f["ret1"] = r.rolling(14).std(), r
    m20, sd20 = c.rolling(20).mean(), c.rolling(20).std()
    f["bbl"] = m20 - 2 * sd20
    f["hh20"] = df["High"].rolling(20).max().shift(1)
    f["dn3"] = (r < 0) & (r.shift(1) < 0) & (r.shift(2) < 0)
    return f.dropna()


def _masks(f) -> dict:
    c, s10, s50, s200, rsi = f["c"], f["s10"], f["s50"], f["s200"], f["rsi"]
    up = c > s200
    return {
        "trend_follow": up & (c > s10) & (s10 > s50) & rsi.between(45, 70) & ~(f["ret1"] > 2.5 * f["vol"]),
        "rsi2_dip": up & (f["rsi2"] < 10),
        "rsi2_deep": up & (f["rsi2"] < 5),
        "bollinger_dip": up & (c < f["bbl"]),
        "pullback_to_50": up & (s10 > s50) & (c < s10) & (c > s50) & (rsi < 50),
        "breakout_20d": up & (c > f["hh20"]),
        "oversold_rsi14": up & (rsi < 30),
        "ma_cross_up": up & (s10 > s50) & (s10.shift(1) <= s50.shift(1)),
        "three_down_days": up & f["dn3"],
    }


def _simulate_all(F: dict, masks_by: dict, strat: str):
    """All (stop, target, hold) combos for one strategy, vectorised. Returns {combo: (dates, ret, r)}."""
    import numpy as np
    sig = []   # per stock arrays
    for t, f in F.items():
        m = masks_by[t][strat].values
        idx = np.where(m)[0]
        idx = idx[idx + 2 < len(f)]
        if len(idx):
            sig.append((t, f, idx))
    res = {}
    for sm, tr, H in itertools.product(STOP_MULTS, TARGET_RS, HOLDS):
        dates, rets, rs = [], [], []
        for t, f, idx in sig:
            o, h, l, c = f["o"].values, f["h"].values, f["l"].values, f["c"].values
            n = len(f)
            ii = idx[idx + 1 + H < n] if H else idx
            if not len(ii):
                continue
            fill = o[ii + 1]
            sp = np.clip(f["vol"].values[ii] * sm, 0.02, 0.10)
            pos = (ii + 1)[:, None] + np.arange(H)[None, :]
            Ls, Hs, Os = l[pos], h[pos], o[pos]
            S = (fill * (1 - sp))[:, None]
            T = (fill * (1 + sp * tr))[:, None]
            hs, ht = Ls <= S, Hs >= T
            fs = np.where(hs.any(1), hs.argmax(1), H + 1)
            ft = np.where(ht.any(1), ht.argmax(1), H + 1)
            stop_first = fs <= ft
            tgt_hit = (~stop_first) & (ft <= H - 1)
            stop_hit = stop_first & (fs <= H - 1)
            px = c[pos[:, -1]].copy()
            gp = np.take_along_axis(Os, np.minimum(fs, H - 1)[:, None], 1)[:, 0]
            px = np.where(stop_hit, np.minimum(S[:, 0], gp), px)
            px = np.where(tgt_hit, T[:, 0], px)
            ret = px / fill - 1 - COST
            dates.append(f.index.values[ii]); rets.append(ret); rs.append(ret / sp)
        if rets:
            res[(sm, tr, H)] = (np.concatenate(dates), np.concatenate(rets), np.concatenate(rs))
    return res


def _score(dates, ret, r, a, b) -> dict:
    import numpy as np
    m = (dates >= a) & (dates < b)
    r_, ret_ = r[m], ret[m]
    n = int(m.sum())
    if n == 0:
        return {"n": 0}
    w, lo = r_[r_ > 0], r_[r_ <= 0]
    return {"n": n, "win": round(100 * len(w) / n, 1), "exp_r": round(float(r_.mean()), 3),
            "avg_ret_pct": round(100 * float(ret_.mean()), 2),
            "pf": round(float(w.sum() / abs(lo.sum())), 2) if len(lo) and lo.sum() else None,
            "avg_win_r": round(float(w.mean()), 2) if len(w) else 0, "avg_loss_r": round(float(lo.mean()), 2) if len(lo) else 0}


MEGA = ["NVDA","AAPL","MSFT","GOOGL","AMZN","META","TSLA","AVGO","NFLX","AMD","ORCL","JPM","V","MA","LLY","COST","WMT","UNH","XOM","CRM"]
SMALL = ["SOUN","RKLB","IONQ","RGTI","QUBT","JOBY","ACHR","LUNR","ASTS","HIMS","OPEN","UPST","AFRM","SOFI","HOOD","PLUG","FCEL","BE","NIO","LCID",
         "RIVN","CHPT","SNAP","PINS","ROKU","FUBO","DNA","CLOV","BBAI","SMR","OKLO","NNE","RXRX","TMDX","CELH","ELF","APP","DUOL","TTD","U",
         "PATH","AI","S","NET","CRWD","MARA","RIOT","CLSK","WULF","IREN","CIFR","HUT","BTBT","TLRY","CGC","SNDL","GME","AMC","BB","NOK",
         "SAVA","NVAX","OCGN","VKTX","CRSP","BEAM","NTLA","EDIT","FUV","KULR","PRCH","LAZR","EVGO","BLNK","STEM","RUN","ENVX","QS","MVIS","WKHS"]
MIN_N = {"all": 150}


def _segments(F: dict) -> dict:
    import numpy as np
    vols = {t: float(np.median(f["vol"].values)) for t, f in F.items()}
    seg = {"mega_cap": [t for t in F if t in MEGA],
           "small_micro_spec": [t for t in F if t in SMALL],
           "calm_stocks": [t for t in F if t not in MEGA and t not in SMALL and vols[t] < 0.018],
           "normal_stocks": [t for t in F if t not in MEGA and t not in SMALL and 0.018 <= vols[t] < 0.028],
           "wild_stocks": [t for t in F if t not in MEGA and t not in SMALL and vols[t] >= 0.028],
           "everything": list(F)}
    return {k: v for k, v in seg.items() if len(v) >= 8}


def _hunt(F, masks_by, fold_d, pre, min_n=150) -> dict:
    import numpy as np
    strategies = list(next(iter(masks_by.values())).keys())
    book = {}
    for st in strategies:
        for combo, v in _simulate_all(F, masks_by, st).items():
            book[(st, *combo)] = v
    keys = list(book)
    cache = {}

    def sc(k, a, b):
        key = (k, str(a), str(b))
        if key not in cache:
            cache[key] = _score(*book[k], a, b)
        return cache[key]

    def pick(kt, objective):
        best, bs = None, None
        for k in keys:
            s = sc(k, pre, fold_d[kt])
            if s["n"] < min_n or s["exp_r"] <= 0:
                continue
            if objective == "win70" and s["win"] < WIN_GOAL:
                continue
            if bs is None or s["exp_r"] > bs:
                best, bs = k, s["exp_r"]
        return best
    out = {}
    for objective in ("win70", "exp"):
        picks, ad, ar, aret = [], [], [], []
        for k in range(4):
            best = pick(k, objective)
            a, b = fold_d[k], fold_d[k + 1]
            row = {"fold": f"{str(a)[:10]} → {str(b)[:10]}", "chosen": None}
            if best:
                d, ret, r = book[best]
                m = (d >= a) & (d < b)
                ad.append(d[m]); aret.append(ret[m]); ar.append(r[m])
                row.update(chosen={"strategy": best[0], "stop_mult": best[1], "target_r": best[2], "hold": best[3]},
                           train=sc(best, pre, a), test=sc(best, a, b))
            picks.append(row)
        if ad:
            d, ret, r = np.concatenate(ad), np.concatenate(aret), np.concatenate(ar)
            out[objective] = {"oos": _score(d, ret, r, d.min(), d.max() + np.timedelta64(1, "D")), "folds": picks}
        else:
            out[objective] = {"oos": {"n": 0}, "folds": picks}
    full = []
    for k in keys:
        s = sc(k, fold_d[0], fold_d[-1])
        if s["n"] >= 100 and s["exp_r"] > 0:
            full.append(({"strategy": k[0], "stop_mult": k[1], "target_r": k[2], "hold": k[3]}, s))
    fam = {}
    for p, s in full:
        if p["strategy"] not in fam or s["exp_r"] > fam[p["strategy"]][1]["exp_r"]:
            fam[p["strategy"]] = (p, s)
    hi = sorted([x for x in full if x[1]["win"] >= WIN_GOAL], key=lambda x: -x[1]["exp_r"])[:8]
    return {"combos": len(keys), "walkforward_win70": out["win70"], "walkforward_best_expectancy": out["exp"],
            "in_sample_reaching_goal": [{"params": p, **s} for p, s in hi],
            "in_sample_highest_win": [{"params": p, **s} for p, s in sorted(full, key=lambda x: -x[1]["win"])[:4]],
            "best_per_strategy_in_sample": [{"params": p, **s} for p, s in sorted(fam.values(), key=lambda x: -x[1]["exp_r"])[:6]]}


def run(progress=None) -> dict:
    import numpy as np
    import pandas as pd
    import walkforward as wf
    tickers = list(dict.fromkeys(list(wf.BASE_UNIVERSE)[:150] + MEGA + SMALL))
    if progress:
        progress(f"Downloading 3 years of prices for {len(tickers)} stocks…", 10)
    data = wf._load(tickers + ["SPY"])
    spy = data.pop("SPY", None)
    F = {}
    for t, df in data.items():
        try:
            f = _feats(df, spy)
            if len(f) > 300 and float((f["c"] * 1).iloc[-60:].mean()) >= 1.0:
                F[t] = f
        except Exception:
            pass
    end_all = max(f.index[-1] for f in F.values()) - pd.Timedelta(days=30)
    start_all = end_all - pd.Timedelta(days=730)
    fold_d = [np.datetime64((start_all + pd.Timedelta(days=int(182.5 * k))).to_datetime64()) for k in range(5)]
    pre = np.datetime64((start_all - pd.Timedelta(days=365)).to_datetime64())
    segs = _segments(F)
    res = {"generated": datetime.now().isoformat(timespec="minutes"), "stocks": len(F), "win_goal": WIN_GOAL,
           "period": f"{str(fold_d[0])[:10]} → {str(fold_d[-1])[:10]}", "segments": {}, "combos_tested": 0,
           "method": ("next-open fills · stop wins ties · 0.10% cost · 3y data, last 2y scored · walk-forward selection on prior data only · "
                      "survivorship bias: today's stock list · in-sample lists are NOT adopted")}
    for i, (name, tk) in enumerate(segs.items()):
        if progress:
            progress(f"Hunting in {name} ({len(tk)} stocks)…", 20 + int(70 * i / len(segs)))
        Fs = {t: F[t] for t in tk}
        r = _hunt(Fs, {t: _masks(f) for t, f in Fs.items()}, fold_d, pre, min_n=80 if len(tk) < 40 else 150)
        r["stocks"] = len(tk)
        r["tickers"] = tk[:60]
        res["segments"][name] = r
        res["combos_tested"] += r["combos"]
    ev = res["segments"].get("everything", {})
    for k in ("walkforward_win70", "walkforward_best_expectancy", "in_sample_reaching_goal", "in_sample_highest_win", "best_per_strategy_in_sample"):
        res[k] = ev.get(k)
    OUT.write_text(json.dumps(res, indent=1, default=str))
    return res


if __name__ == "__main__":
    r = run(progress=lambda m, p: print(p, m, flush=True))
    for n, sg in r["segments"].items():
        print("==", n, sg["stocks"], "stocks")
        print("  win70 OOS:", sg["walkforward_win70"]["oos"])
        print("  best-exp OOS:", sg["walkforward_best_expectancy"]["oos"])
        print("  in-sample >=70:", len(sg["in_sample_reaching_goal"]), [ (x["params"]["strategy"],x["win"],x["exp_r"],x["n"]) for x in sg["in_sample_reaching_goal"][:3]])
