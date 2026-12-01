"""Backtest of the Bursa Watch pre-earnings VOLUME strategy (2026-10-02).
Rules replayed (same as pre_earnings_watch.evaluate_buy volume trigger + levels):
  window   : from 60 days before the report to 4 days before (BUY_MIN_DAYS)
  trigger  : close-of-day today_vol >= 2x avg(prev 20d) AND green (close>open)   OR   avg(last5) >= 1.5x avg(prior 20d)
  entry    : NEXT trading day's OPEN (never the signal bar's close)
  stop     : max(20d low, 0.90*close), but never above 0.96*close      target: +10% of signal close
  exit     : stop / target (stop wins if both hit in one bar; gaps fill at the open) / close of report-3d
  costs    : 0.5% round trip (0.25% each side: brokerage+stamp+slippage) — 1.0% also reported
NOT backtestable: the financial-grade filter (no historical quarterly statements) and ownership. Volume only.
Report dates: set A = real dates from Yahoo (few stocks have them), set B = PROXY calendar (quarter-end + 60d,
the Bursa deadline) for the liquid universe — real reports land before that, so B is an approximation."""
from __future__ import annotations
import json, sys, time, math
from pathlib import Path
import numpy as np, pandas as pd

HERE = Path(__file__).parent
D = HERE / "backtest_data"; D.mkdir(exist_ok=True)
COST = float(sys.argv[1]) if len(sys.argv) > 1 else 0.005
MIN_TURNOVER = 50_000


def load_prices(budget_s: float = 150) -> dict:
    """Chunked + resumable: each chunk of 40 tickers is cached to backtest_data/px_<n>.pkl, so a call that is cut
    off keeps its progress. Returns whatever is cached once all chunks exist (or budget runs out -> partial)."""
    import yfinance as yf, bursa_universe as bu
    codes = [c + ".KL" for c in bu.universe()]
    t0 = time.time(); out = {}
    for n, i in enumerate(range(0, len(codes), 40)):
        f = D / f"px_{n}.pkl"
        if not f.exists():
            if time.time() - t0 > budget_s:
                print(f"budget used — chunk {n} of {math.ceil(len(codes)/40)} not fetched yet; re-run to continue"); continue
            chunk, got = codes[i:i + 40], {}
            try:
                df = yf.download(chunk, period="8y", interval="1d", auto_adjust=True, group_by="ticker", progress=False, threads=True)
                for tk in chunk:
                    try:
                        x = df[tk].dropna(subset=["Close"])
                        if len(x) > 300: got[tk] = x[["Open", "High", "Low", "Close", "Volume"]]
                    except Exception: pass
            except Exception as e:
                print("chunk fail", e); continue
            pd.to_pickle(got, f)
        out.update(pd.read_pickle(f))
    done = all((D / f"px_{n}.pkl").exists() for n in range(math.ceil(len(codes) / 40)))
    print(f"prices cached for {len(out)} tickers; complete={done}")
    if not done: sys.exit(0)
    return out


def signal(o, c, v, i):
    if i < 30: return False
    base = v[i-20:i].mean()
    if base <= 0: return False
    if v[i] >= 2 * base and c[i] > o[i]: return True
    prior = v[i-24:i-4].mean()
    return prior > 0 and v[i-4:i+1].mean() >= 1.5 * prior


def simulate(o, h, l, c, dates, i, exit_idx, cost):
    """signal at close of day i; enter open i+1; returns (ret, reason, hold_days, ok)."""
    j = i + 1
    if j > exit_idx: return None
    last = c[i]
    low20 = l[i-19:i+1].min()
    stop = max(low20, 0.90 * last)
    if stop > 0.96 * last: stop = 0.96 * last
    target = last * 1.10
    entry = o[j]
    if not (entry > 0): return None
    for k in range(j, exit_idx + 1):
        if o[k] <= stop:   return (o[k] / entry - 1 - cost, "stop", k - j)
        if o[k] >= target: return (o[k] / entry - 1 - cost, "target", k - j)
        hit_s, hit_t = l[k] <= stop, h[k] >= target
        if hit_s: return (stop / entry - 1 - cost, "stop", k - j)
        if hit_t: return (target / entry - 1 - cost, "target", k - j)
    return (c[exit_idx] / entry - 1 - cost, "time", exit_idx - j)


def run_cycles(prices, cycles, cost, tag):
    trades, base = [], []
    for tk, rdates in cycles.items():
        df = prices.get(tk)
        if df is None: continue
        dates = df.index.tz_localize(None) if df.index.tz is not None else df.index
        o, h, l, c, v = (df[x].values.astype(float) for x in ["Open", "High", "Low", "Close", "Volume"])
        for R in rdates:
            R = pd.Timestamp(R)
            if R < dates[0] + pd.Timedelta(days=90) or R > dates[-1]: continue
            ws, we = R - pd.Timedelta(days=60), R - pd.Timedelta(days=4)
            ex_day = R - pd.Timedelta(days=3)
            exit_idx = int(np.searchsorted(dates, ex_day, side="right") - 1)
            idxs = [i for i in range(len(dates)) if ws <= dates[i] <= we and i >= 30 and i + 1 < len(dates)]
            if not idxs: continue
            fired = False
            for n, i in enumerate(idxs):
                turn = np.median(c[i-20:i] * v[i-20:i])
                sig = signal(o, c, v, i)
                if not fired and sig:
                    r = simulate(o, h, l, c, dates, i, exit_idx, cost)
                    if r:
                        trades.append({"tk": tk, "date": str(dates[i].date()), "year": dates[i].year, "ret": r[0], "why": r[1],
                                       "hold": r[2], "liquid": bool(turn >= MIN_TURNOVER)})
                        fired = True
                elif n % 5 == 0 and not sig:     # unconditional baseline: non-signal days, every 5th, same exit rules
                    r = simulate(o, h, l, c, dates, i, exit_idx, cost)
                    if r: base.append({"year": dates[i].year, "ret": r[0], "liquid": bool(turn >= MIN_TURNOVER)})
    return pd.DataFrame(trades), pd.DataFrame(base)


def summarize(t, b, label):
    def s(x):
        if len(x) == 0: return "n=0"
        r = x["ret"]; se = r.std() / math.sqrt(len(r)) if len(r) > 1 else float("nan")
        return (f"n={len(r)}  win={100*(r>0).mean():.1f}%  avg={100*r.mean():+.2f}%  median={100*r.median():+.2f}%  "
                f"(±{200*se:.2f}% 95%)  ")
    print(f"\n=== {label} (cost {COST*100:.1f}% round-trip) ===")
    for name, tt, bb in (("ALL", t, b), ("LIQUID only (>=RM50k/day)", t[t.liquid] if len(t) else t, b[b.liquid] if len(b) else b)):
        print(f"[{name}]\n  signal trades : {s(tt)}")
        if len(tt):
            vc = tt["why"].value_counts(normalize=True) * 100
            print(f"    exits: " + ", ".join(f"{k} {v:.0f}%" for k, v in vc.items()) + f" | avg hold {tt.hold.mean():.1f} trading days")
        print(f"  baseline days : {s(bb)}")
        if len(tt) and len(bb):
            print(f"  EDGE vs baseline: {100*(tt.ret.mean()-bb.ret.mean()):+.2f}% per trade")
    if len(t):
        print("  by year (all): " + " | ".join(f"{y}: n={len(g)} avg {100*g.ret.mean():+.1f}% win {100*(g.ret>0).mean():.0f}%" for y, g in t.groupby("year")))


if __name__ == "__main__":
    prices = load_prices()
    print("prices for", len(prices), "tickers")
    real = json.load(open(D / "earnings_dates.json"))
    cycA = {tk: [d for d in v if d < "2026-09-20"] for tk, v in real.items() if len([d for d in v if d < "2026-09-20"]) >= 4}
    ta, ba = run_cycles(prices, cycA, COST, "A")
    summarize(ta, ba, f"SET A — real report dates ({len(cycA)} stocks)")
    cycB = {}
    for tk in prices:
        cycB[tk] = [pd.Timestamp(f"{y}-{m:02d}-{d:02d}") + pd.Timedelta(days=60) for y in range(2019, 2027) for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))]
    tb, bb = run_cycles(prices, cycB, COST, "B")
    summarize(tb, bb, f"SET B — PROXY dates, quarter-end + 60d ({len(prices)} stocks)")
    ta.to_csv(D / "trades_A.csv", index=False); tb.to_csv(D / f"trades_B_{COST}.csv", index=False)
