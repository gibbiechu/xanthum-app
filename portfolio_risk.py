"""
portfolio_risk.py — how much risk is in your REAL MooMoo portfolio as a
whole, not stock by stock (2026-09-29). Read-only; free data.

  concentration   weight per stock and per sector; flags >20% in one name,
                  >35% in one sector
  correlation     how much your holdings move together (1 year of daily
                  returns); flags pairs above 0.75 — "5 stocks" that are
                  really one bet
  volatility      the portfolio's own annualised volatility and a 1-day 95%
                  Value-at-Risk (the loss you'd expect to exceed ~1 day in 20),
                  from real historical returns of today's weights
  $ at risk       what you lose if every holding falls to its current exit
                  line (the holding engine's volatility trail / 50-day)
  stress tests    S&P −10%, Nasdaq −15% (beta-scaled), your biggest sector
                  −20%, and a replay of the worst 5-day stretch of the last
                  year with today's weights
"""
from __future__ import annotations

import math
from datetime import datetime


def _positions() -> list[dict]:
    import moomoo_bridge                     # real holdings (Moomoo + manual)
    return [p for p in (moomoo_bridge.get_positions() or []) if p.get("ticker") and p.get("qty")]


def analyze(positions: list[dict] | None = None) -> dict:
    import numpy as np
    import yfinance as yf
    pos = positions if positions is not None else _positions()
    if not pos:
        return {"error": "No positions found — is MooMoo/OpenD connected?"}
    rows = []
    for p in pos:
        tk = p["ticker"].upper()
        px = p.get("current_price") or p.get("price")
        try:
            info = yf.Ticker(tk).info
        except Exception:
            info = {}
        px = px or info.get("currentPrice") or info.get("regularMarketPrice")
        val = float(p["qty"]) * float(px or 0)
        rows.append({"ticker": tk, "qty": float(p["qty"]), "price": px, "value": round(val, 2),
                     "sector": info.get("sector") or "Unknown", "beta": info.get("beta"),
                     "cost": p.get("cost_price"), "pnl_pct": p.get("pnl_pct")})
    total = sum(r["value"] for r in rows) or 1
    for r in rows:
        r["weight"] = round(r["value"] / total * 100, 1)
    sectors = {}
    for r in rows:
        sectors[r["sector"]] = sectors.get(r["sector"], 0) + r["weight"]
    flags = []
    for r in rows:
        if r["weight"] > 20:
            flags.append(f"{r['ticker']} is {r['weight']}% of the portfolio (over 20% in one name)")
    for s, w in sectors.items():
        if w > 35:
            flags.append(f"{s} is {w:.0f}% of the portfolio (over 35% in one sector)")

    # returns, correlation, vol, VaR
    tks = [r["ticker"] for r in rows]
    out = {"generated": datetime.now().isoformat(timespec="minutes"), "total_value": round(total, 2),
           "positions": rows, "sectors": {k: round(v, 1) for k, v in sorted(sectors.items(), key=lambda x: -x[1])}}
    try:
        data = yf.download(tks + ["SPY", "QQQ"], period="1y", progress=False, auto_adjust=True)["Close"]
        rets = data.pct_change().dropna(how="all")
        w = np.array([r["weight"] / 100 for r in rows])
        R = rets[tks].fillna(0)
        port = (R.values * w).sum(axis=1)
        vol = float(np.std(port) * math.sqrt(252) * 100)
        var95 = float(-np.percentile(port, 5) * total)
        corr = R.corr().round(2)
        pairs = []
        for i, a in enumerate(tks):
            for b in tks[i + 1:]:
                c = corr.loc[a, b]
                if c == c and c >= 0.75:
                    pairs.append({"a": a, "b": b, "corr": float(c)})
        if pairs:
            flags.append(f"{len(pairs)} pair(s) move almost together (corr ≥ 0.75) — less diversified than it looks")
        avg_corr = float(np.nanmean([corr.loc[a, b] for i, a in enumerate(tks) for b in tks[i + 1:]])) if len(tks) > 1 else None
        # betas from data if Yahoo's are missing
        spy, qqq = rets["SPY"].fillna(0).values, rets["QQQ"].fillna(0).values
        for r in rows:
            x = R[r["ticker"]].values
            r["beta_spy"] = round(float(np.cov(x, spy)[0, 1] / np.var(spy)), 2) if np.var(spy) else None
            r["beta_qqq"] = round(float(np.cov(x, qqq)[0, 1] / np.var(qqq)), 2) if np.var(qqq) else None
        # worst 5-day stretch replay
        roll = np.array([port[i:i + 5].sum() for i in range(max(0, len(port) - 4))])
        worst5 = float(roll.min()) if len(roll) else None
        worst5_end = rets.index[int(roll.argmin()) + 4].strftime("%Y-%m-%d") if len(roll) else None
        out.update(volatility_pct=round(vol, 1), var95_1d=round(var95, 2), avg_correlation=round(avg_corr, 2) if avg_corr is not None else None,
                   correlated_pairs=sorted(pairs, key=lambda p: -p["corr"])[:10],
                   correlation={a: {b: (float(corr.loc[a, b]) if corr.loc[a, b] == corr.loc[a, b] else None) for b in tks} for a in tks})
    except Exception as e:
        out["corr_error"] = repr(e)[:120]
        worst5 = worst5_end = None

    # stress tests
    stress = []
    spx_loss = sum(r["value"] * (r.get("beta_spy") or r.get("beta") or 1) * 0.10 for r in rows)
    stress.append({"name": "S&P 500 falls 10%", "loss": round(-spx_loss, 2), "pct": round(-spx_loss / total * 100, 1)})
    ndx_loss = sum(r["value"] * (r.get("beta_qqq") or 1) * 0.15 for r in rows)
    stress.append({"name": "Nasdaq falls 15%", "loss": round(-ndx_loss, 2), "pct": round(-ndx_loss / total * 100, 1)})
    if sectors:
        top_sec = max(sectors, key=sectors.get)
        sl = sum(r["value"] * 0.20 for r in rows if r["sector"] == top_sec)
        stress.append({"name": f"{top_sec} (your biggest sector) falls 20%", "loss": round(-sl, 2),
                       "pct": round(-sl / total * 100, 1)})
    if worst5 is not None:
        stress.append({"name": f"Replay of the worst 5 days in the last year (to {worst5_end})",
                       "loss": round(worst5 * total, 2), "pct": round(worst5 * 100, 1)})
    out["stress"] = stress

    # $ at risk to each holding's exit line
    try:
        import holdings_review
        hr = holdings_review.get()
    except Exception:
        hr = {}
    at_risk = 0.0
    for r in rows:
        h = hr.get(r["ticker"]) or {}
        line = h.get("trail") or h.get("sma50")
        if line and r["price"] and line < r["price"]:
            r["exit_line"] = round(line, 2)
            r["loss_to_exit"] = round((line - r["price"]) * r["qty"], 2)
            at_risk += r["loss_to_exit"]
    out["dollars_at_risk_to_exit_lines"] = round(at_risk, 2)
    out["flags"] = flags
    out["note"] = "History-based estimates, not predictions. Exit lines come from the holding engine (Hold or sell?)."
    return out


if __name__ == "__main__":
    import json
    demo = [{"ticker": "NVDA", "qty": 10, "cost_price": 200}, {"ticker": "NBIS", "qty": 5, "cost_price": 240},
            {"ticker": "IONQ", "qty": 20, "cost_price": 40}, {"ticker": "MDB", "qty": 3, "cost_price": 372}]
    r = analyze(demo)
    print(json.dumps({k: v for k, v in r.items() if k not in ("correlation",)}, indent=1, default=str)[:3000])
