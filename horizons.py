"""
horizons.py — LONG-TERM (3–6 month) ideas, kept completely separate from the
SHORT-TERM swing engine (3–20 days). 2026-10-01.

Different job, different rules:
  SHORT (swing)  : chart + debate + gates, stop 3.5× vol, T1 2.5R, scale-out + 2× trail.
  LONG  (trend)  : price > 200d, 50d > 200d and rising, price near the 50d (not extended),
                   daily RSI 40–72, no Sell from the debate, and ≥1 real CATALYST
                   (insider cluster / earnings drift / Voices buy / dated upcoming event /
                   recent bullish company event).
                   Stop = under the 50-day (≤15% away). T1 +2.5R, T2 +5R.
                   Exit = trailing stop at 0.97 × 50-day (refreshed daily, only ever rises),
                   or time stop after LONG_MAX_DAYS (150) calendar days.
Conviction is graded at ENTRY only (base 5, +1 per independent supporting lens, cap 8).
No guarantees; history only. Every long idea ends with the disclaimer in the UI/Telegram.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

LONG_MAX_DAYS = int(os.environ.get("LONG_MAX_DAYS", "150"))
LONG_MIN_CONVICTION = int(os.environ.get("LONG_MIN_CONVICTION", "6"))
TRAIL_FRAC = 0.97          # trail = 97% of the 50-day SMA
MAX_STOP_PCT = 0.15
DISCLAIMER = "⚠ Analysis only — not financial advice. Long-term holds can lose money."


def _sma(c: list[float], n: int, off: int = 0) -> float | None:
    end = len(c) - off
    if end < n:
        return None
    return sum(c[end - n:end]) / n


def _rsi(c: list[float], n: int = 14) -> float | None:
    if len(c) < n + 1:
        return None
    g = l = 0.0
    for i in range(len(c) - n, len(c)):
        d = c[i] - c[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def trend_read(ticker: str) -> dict | None:
    """Daily trend facts from real bars (None if not enough data)."""
    try:
        import openbb_bridge
        bars = openbb_bridge.get_price_history(ticker, "1d", 420)
    except Exception:
        return None
    closes = [b["close"] for b in bars if b.get("close")]
    if len(closes) < 215:
        return None
    price = closes[-1]
    s50, s200 = _sma(closes, 50), _sma(closes, 200)
    s50_prev = _sma(closes, 50, 20)
    return {"price": price, "sma50": s50, "sma200": s200, "sma50_prev": s50_prev,
            "rsi": _rsi(closes), "dist50": (price - s50) / s50}


def trend_ok(t: dict) -> tuple[bool, str]:
    if not t:
        return False, "not enough history"
    p, s50, s200 = t["price"], t["sma50"], t["sma200"]
    if p <= s200:
        return False, "below 200-day"
    if s50 <= s200:
        return False, "50-day under 200-day"
    if t["sma50_prev"] and s50 <= t["sma50_prev"]:
        return False, "50-day not rising"
    if not (-0.03 <= t["dist50"] <= 0.12):
        return False, f"{t['dist50']*100:+.0f}% from 50-day (extended or broken)"
    if t["rsi"] is not None and not (40 <= t["rsi"] <= 72):
        return False, f"RSI {t['rsi']:.0f} outside 40–72"
    return True, "trend intact"


def catalysts_for(ticker: str, extras: dict) -> list[str]:
    """Real, traceable catalyst reasons only."""
    out = []
    tk = ticker.upper()
    for s in extras.get("insider_clusters", []) or []:
        if s.get("ticker", "").upper() == tk:
            out.append("insider cluster buying: " + (s.get("why") or "")[:110])
    for s in extras.get("earnings_drift", []) or []:
        if s.get("ticker", "").upper() == tk:
            out.append("post-earnings drift: " + (s.get("why") or "")[:100])
    if tk in {x.upper() for x in extras.get("voices_buys", []) or []}:
        out.append("Notable Voices / Prediction buy list")
    try:
        import catalysts
        d = catalysts.get(tk)
        today = datetime.now().date()
        for u in d.get("upcoming", []) or []:
            try:
                dt = datetime.strptime(u.get("date") or "", "%Y-%m-%d").date()
            except Exception:
                continue
            if today <= dt <= today + timedelta(days=90):
                out.append(f"upcoming {u.get('type', 'event')}: {u.get('event')} ({dt})")
        for r in d.get("recent", []) or []:
            if r.get("impact") == "bullish" and (r.get("magnitude") or 0) >= 2:
                out.append(f"recent: {r.get('event')} (bullish, size {r.get('magnitude')}/3)")
    except Exception:
        pass
    return out


def build_card(ticker: str, t: dict, reasons: list[str], short_card: dict | None,
               equity: float | None = None, use_debate: bool = True) -> dict:
    price, s50 = t["price"], t["sma50"]
    stop = max(s50 * 0.97, price * (1 - MAX_STOP_PCT))
    if stop >= price:
        stop = price * (1 - MAX_STOP_PCT)
    r = price - stop
    t1, t2 = price + 2.5 * r, price + 5 * r
    conv = 5
    supp = []
    kinds = {x.split(":")[0].split(" ")[0] for x in reasons}
    if reasons:
        conv += 1
        supp.append("has a catalyst")
    if len(kinds) >= 2:
        conv += 1
        supp.append("2+ independent catalysts")
    if any(x.startswith("insider") for x in reasons):
        conv += 1
        supp.append("insiders buying")
    if use_debate and short_card and (short_card.get("synthesis") or {}).get("call") == "BUY":
        conv += 1
        supp.append("swing debate also BUY")
    if t["dist50"] <= 0.05:
        conv += 1
        supp.append("close to 50-day (low-risk entry)")
    conv = min(conv, 8)
    card = {
        "horizon": "LONG", "ticker": ticker, "name": (short_card or {}).get("name") or ticker,
        "signal": "LONG", "conviction": conv, "price": round(price, 4),
        "stop": round(stop, 4), "target_1": round(t1, 4), "target_2": round(t2, 4),
        "rr_t1": 2.5, "hold": f"3–6 months (time stop {LONG_MAX_DAYS}d)",
        "trail": f"exit if price closes under {TRAIL_FRAC:.0%} of the 50-day (now {s50*TRAIL_FRAC:.2f}); only ever moves up",
        "reason": (f"Long-term uptrend: ${price:.2f} above 200-day ${t['sma200']:.2f}, 50-day ${s50:.2f} rising, "
                   f"{t['dist50']*100:+.1f}% from the 50-day, RSI {t['rsi']:.0f}."),
        "catalysts": reasons[:4], "conviction_why": supp,
        "chart_ok": True,
    }
    try:
        import risk_engine
        eq = equity or risk_engine.equity()
        qty = min(eq * 0.01 / r, eq * 0.15 / price)   # 1% risk, 15%/name cap (long holds = smaller)
        card["sizing"] = {"qty": round(qty, 2), "notional": round(qty * price, 2)}
    except Exception:
        pass
    return card


def scan(candidates: list[str], extras: dict, short_cards: list[dict] | None = None, limit: int = 30,
         max_catalyst_lookups: int = 10, use_debate: bool = True) -> list[dict]:
    """Returns long-horizon cards for tickers that pass trend + catalyst rules."""
    by = {c["ticker"].upper(): c for c in (short_cards or [])}
    out, looked = [], 0
    for tk in list(dict.fromkeys(x.upper() for x in candidates))[:limit]:
        if tk.endswith(".KL") and os.environ.get("XANTHUM_MARKET", "").upper() != "MY":
            continue
        sc = by.get(tk)
        if use_debate and sc and (sc.get("synthesis") or {}).get("call") == "SELL":
            continue                      # 2026-10-13: long-term (Berkshire) mode ignores the bull/bear debate
        if sc and sc.get("signal") == "SHORT":
            continue
        t = trend_read(tk)
        ok, _ = trend_ok(t)
        if not ok:
            continue
        # cheap catalysts first (no LLM); only call the news-LLM for a few
        if looked >= max_catalyst_lookups:
            r = [x for x in catalysts_for_cheap(tk, extras)]
        else:
            r = catalysts_for(tk, extras)
            looked += 1
        if not r and os.environ.get("LONG_REQUIRE_CATALYST", "0") == "1":
            continue                      # owner 2026-10-02: a catalyst is a plus, not a requirement
        card = build_card(tk, t, r, sc, use_debate=use_debate)
        if card["conviction"] >= LONG_MIN_CONVICTION - 1:
            out.append(card)
    out.sort(key=lambda c: -c["conviction"])
    return out


def catalysts_for_cheap(ticker: str, extras: dict) -> list[str]:
    out = []
    tk = ticker.upper()
    for k, lbl in (("insider_clusters", "insider cluster buying"), ("earnings_drift", "post-earnings drift")):
        if any(s.get("ticker", "").upper() == tk for s in extras.get(k, []) or []):
            out.append(lbl)
    if tk in {x.upper() for x in extras.get("voices_buys", []) or []}:
        out.append("Notable Voices / Prediction buy list")
    return out


# ── exits for open LONG paper trades (called daily by paper_watcher) ──────
def refresh_trails(trades: list[dict]) -> bool:
    """Ratchet each open LONG trade's stop up to 0.97×50-day. Returns changed."""
    changed = False
    for t in trades:
        if t.get("status") != "open" or t.get("horizon") != "LONG":
            continue
        tr = trend_read(t["ticker"])
        if not tr:
            continue
        new = round(tr["sma50"] * TRAIL_FRAC, 4)
        if t.get("transition") and new >= float(tr.get("price") or tr.get("close") or 0):
            continue          # 2026-10-19 transition trade still under its 50-day: keep the wide stop, don't trail yet
        if t.get("stop") is None or new > t["stop"]:
            t["stop"] = new
            changed = True
    return changed


def time_stop_due(t: dict) -> bool:
    try:
        d = datetime.strptime(t["entry_date"][:10], "%Y-%m-%d")
    except Exception:
        return False
    return (datetime.now() - d).days >= LONG_MAX_DAYS


# ── long-term exit review (pure arithmetic on closed LONG paper trades) ───
def long_review(trades: list[dict] | None = None) -> dict:
    """How the 3-6 month trades actually ended. Separate from the swing Exit Review."""
    import paper_trades as pt
    ts = pt.by_horizon(trades if trades is not None else pt.list_trades(), "LONG")
    closed = [t for t in ts if t.get("status") == "closed" and t.get("exit_price")]
    open_ = [t for t in ts if t.get("status") == "open"]
    by: dict = {}
    for t in closed:
        pnl = (t["exit_price"] - t["entry_price"]) * t["qty"]
        pct = (t["exit_price"] / t["entry_price"] - 1) * 100
        try:
            days = (datetime.strptime(t["exit_date"][:10], "%Y-%m-%d") - datetime.strptime(t["entry_date"][:10], "%Y-%m-%d")).days
        except Exception:
            days = None
        g = by.setdefault(t.get("close_reason") or "manual", {"n": 0, "wins": 0, "pnl": 0.0, "pct": 0.0, "days": []})
        g["n"] += 1; g["wins"] += pnl > 0; g["pnl"] += pnl; g["pct"] += pct
        if days is not None:
            g["days"].append(days)
    rows = [{"reason": k, "trades": g["n"], "win_rate": round(g["wins"] / g["n"] * 100, 1),
             "total_pnl": round(g["pnl"], 2), "avg_return_pct": round(g["pct"] / g["n"], 1),
             "avg_days_held": round(sum(g["days"]) / len(g["days"])) if g["days"] else None}
            for k, g in by.items()]
    wins = sum(1 for t in closed if t["exit_price"] > t["entry_price"])
    return {"closed": len(closed), "open": len(open_),
            "win_rate": round(wins / len(closed) * 100, 1) if closed else None,
            "total_pnl": round(sum((t["exit_price"] - t["entry_price"]) * t["qty"] for t in closed), 2),
            "by_exit": rows,
            "note": ("Long-term trades take 3–6 months to resolve, so this needs time to mean anything. "
                     "Below ~20 closed trades it is anecdote, not a track record." if len(closed) < 20 else "")}


# ── catalyst requirement for SHORT (swing) cards too ──────────────────────
def short_catalysts(card: dict) -> list[str]:
    """Real catalysts for a 3-20 day swing card. No catalyst → the card is capped
    at conviction 5 (below the auto-trade floor) by server._apply_catalyst_gate."""
    out = []
    short = card.get("signal") == "SHORT"
    if card.get("insider_cluster") and not short:
        out.append("insider cluster buying")
    ir = card.get("insider_read") or {}
    if (ir.get("vote") or 0) >= 0.4 and not short:
        out.append("insiders buying: " + str(ir.get("why", ""))[:80])
    if (ir.get("vote") or 0) <= -0.4 and short:
        out.append("insider selling: " + str(ir.get("why", ""))[:80])
    if card.get("voices_read"):
        out.append("Notable Voices call")
    try:
        import json as _j, os as _o
        ss = (_j.load(open(_o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "special_setups_cache.json"))).get("result") or {})
        tk = card["ticker"].upper()
        if not short:
            if any(x.get("ticker", "").upper() == tk for x in ss.get("insider_clusters", []) or []) and "insider cluster buying" not in out:
                out.append("insider cluster buying (SEC Form 4)")
            if any(x.get("ticker", "").upper() == tk for x in ss.get("earnings_drift", []) or []):
                out.append("post-earnings drift")
    except Exception:
        pass
    # 2026-10-18 owner: insider / catalyst alerts are no longer paper-traded — they influence the Morning Scan instead.
    # Any insider Form 4 buy, 13D activist stake, early footprint or catalyst-news alert on this ticker in the last
    # CATALYST_SCAN_DAYS (10) counts as a catalyst for a LONG card (→ +1 conviction via server._apply_catalyst_gate).
    if not short:
        try:
            import json as _j2, os as _o2
            _pf = _o2.path.join(_o2.path.dirname(_o2.path.abspath(__file__)), "catalyst_plays.json")
            _cut = (datetime.now() - timedelta(days=int(_o2.environ.get("CATALYST_SCAN_DAYS", "10")))).isoformat()
            _lbl = {"insider": "insider buying (SEC Form 4)", "activist": "activist stake (SEC 13D)",
                    "footprint": "insider footprint (calls + volume, no news)", "contract": "big contract",
                    "gov": "government deal", "fda": "FDA approval", "news": "catalyst news", "takeover": "takeover news", "voice": "Notable Voice buy"}
            seen_k = set()
            for r in reversed(_j2.load(open(_pf))):
                if r.get("ticker", "").upper() != card["ticker"].upper() or r.get("at", "") < _cut or r.get("void"):
                    continue
                h = str(r.get("headline", ""))
                if h.startswith(("8-K", "Policy radar", "Missed mover")):
                    continue                       # pointers, not catalysts
                k = r.get("kind")
                if k in seen_k:
                    continue
                seen_k.add(k)
                out.append(f"{_lbl.get(k, k)} alert {r.get('at', '')[:10]}: {h[:70]}")
        except Exception:
            pass
    try:
        import catalysts
        d = catalysts.get(card["ticker"])
        today = datetime.now().date()
        for u in d.get("upcoming", []) or []:
            try:
                dt = datetime.strptime(u.get("date") or "", "%Y-%m-%d").date()
            except Exception:
                continue
            if today <= dt <= today + timedelta(days=20):
                out.append(f"upcoming {u.get('type', 'event')}: {u.get('event')} ({dt})")
        want = "bearish" if short else "bullish"
        for r in d.get("recent", []) or []:
            if r.get("impact") == want and (r.get("magnitude") or 0) >= 2:
                out.append(f"recent: {r.get('event')} ({want}, size {r.get('magnitude')}/3)")
    except Exception:
        pass
    return out
