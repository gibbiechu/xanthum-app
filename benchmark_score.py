"""benchmark_score.py — "would I have been better off just buying the index?" (2026-10-15, owner widget).

For every paper trade (closed and open) of THIS terminal: what the trade made vs what the same money would have made in the
market index over the SAME dates (US = SPY, Malaysia = ^KLSE, Hong Kong = ^HSI). Totals + per lane. Pure arithmetic, no LLM.
Entry day = the trade's date converted to the exchange's local day; benchmark return uses index closes (entry-day close ->
exit-day close, or latest close for open trades) — daily-bar approximation, so intraday timing is not captured.
Alpha $ = trade P&L - (notional x index return over the same days). Partial exits use the recorded exit price as-is.
Read-only; never trades.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
BENCH = {"US": ("SPY", "S&P 500 (SPY)", "America/New_York"), "MY": ("^KLSE", "KLCI", "Asia/Kuala_Lumpur"),
         "HK": ("^HSI", "Hang Seng", "Asia/Hong_Kong")}
_cache: dict = {"t": 0.0, "d": None}


def _market() -> str:
    return (os.environ.get("XANTHUM_MARKET", "US") or "US").upper()


def _day(ts: str | None, tz: str):
    """'YYYY-MM-DD HH:MM' stored in Malaysia time -> exchange-local date."""
    if not ts:
        return None
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.strptime(ts[:16], "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("Asia/Kuala_Lumpur"))
        return dt.astimezone(ZoneInfo(tz)).date()
    except Exception:
        try:
            return datetime.strptime(ts[:10], "%Y-%m-%d").date()
        except Exception:
            return None


def _bars(sym: str):
    import yfinance as yf
    h = yf.download(sym, period="2y", interval="1d", auto_adjust=True, progress=False)
    c = h["Close"]
    c = c[sym] if hasattr(c, "columns") else c
    return c.dropna()


def _at(c, d):
    """index close on/just before date d"""
    import pandas as pd
    s = c[c.index <= pd.Timestamp(d)]
    return float(s.iloc[-1]) if len(s) else None


def compute(force: bool = False) -> dict:
    if not force and _cache["d"] and time.time() - _cache["t"] < 600:
        return _cache["d"]
    mk = _market()
    sym, label, tz = BENCH.get(mk, BENCH["US"])
    try:
        import paper_trades
        trades = paper_trades._load()
    except Exception as e:
        return {"error": f"paper trades unavailable: {e!r}"}
    try:
        px = json.loads((ROOT / "paper_price_cache.json").read_text())
    except Exception:
        px = {}
    try:
        c = _bars(sym)
    except Exception as e:
        return {"error": f"benchmark data unavailable: {e!r}"}
    last_close, last_day = float(c.iloc[-1]), c.index[-1].date()
    rows = []
    for t in trades:
        try:
            e_px = float(t.get("entry_price") or 0)
            qty = float(t.get("qty") or 0)
            if not e_px or not qty:
                continue
            closed = t.get("status") == "closed" and t.get("exit_price") is not None
            x_px = float(t["exit_price"]) if closed else float(px.get(t.get("ticker"), 0) or 0)
            if not x_px:
                continue
            d0 = _day(t.get("entry_date"), tz)
            d1 = _day(t.get("exit_date"), tz) if closed else last_day
            b0 = _at(c, d0) if d0 else None
            b1 = _at(c, d1) if d1 else None
            if not b0 or not b1:
                continue
            sgn = -1 if str(t.get("direction", "LONG")).upper() == "SHORT" else 1
            notional = e_px * qty
            pnl = sgn * (x_px - e_px) * qty
            bench_ret = b1 / b0 - 1
            bench_pnl = notional * bench_ret * sgn
            import paper_trades as pt
            rows.append({"ticker": t.get("ticker"), "cat": pt.category_of(t), "closed": closed, "notional": notional,
                         "pnl": pnl, "bench_pnl": bench_pnl, "ret": pnl / notional * 100, "bench_ret": bench_ret * 100 * sgn,
                         "days": (d1 - d0).days if d0 and d1 else 0})
        except Exception:
            continue

    def agg(rs):
        n = len(rs)
        if not n:
            return None
        pnl, b = sum(r["pnl"] for r in rs), sum(r["bench_pnl"] for r in rs)
        inv = sum(r["notional"] for r in rs)
        beat = sum(1 for r in rs if r["pnl"] > r["bench_pnl"])
        return {"n": n, "invested": round(inv), "pnl": round(pnl, 2), "bench_pnl": round(b, 2), "alpha": round(pnl - b, 2),
                "ret_pct": round(pnl / inv * 100, 2) if inv else 0, "bench_pct": round(b / inv * 100, 2) if inv else 0,
                "beat_pct": round(beat / n * 100), "avg_days": round(sum(r["days"] for r in rs) / n, 1)}

    cats: dict = {}
    for r in rows:
        cats.setdefault(r["cat"], []).append(r)
    try:
        import paper_trades as pt
        lab = pt.CATEGORY_LABEL
    except Exception:
        lab = {}
    out = {"market": mk, "benchmark": label, "symbol": sym, "as_of": str(last_day),
           "all": agg(rows), "closed": agg([r for r in rows if r["closed"]]), "open": agg([r for r in rows if not r["closed"]]),
           "lanes": sorted([{"cat": k, "label": lab.get(k, k), **agg(v)} for k, v in cats.items()], key=lambda x: x["alpha"]),
           "note": "Same money, same dates, in the index instead. Daily-bar approximation; open trades use the last cached price."}
    _cache.update(t=time.time(), d=out)
    return out


if __name__ == "__main__":
    r = compute(True)
    print(json.dumps({k: v for k, v in r.items() if k != "lanes"}, indent=1))
    for l in r.get("lanes", []):
        print(l)
