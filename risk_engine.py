"""
risk_engine.py — how much to actually put on each trade (2026-09-28).

Position size is the single biggest driver of real dollars, so every signal
card now carries a concrete plan instead of leaving it to feel:

  risk $   = account equity × RISK_PCT (1%)
             × regime multiplier   (risk-on 1.0 · caution 0.6 · risk-off 0.3)
             × conviction multiplier (8+: 1.25 · 6-7: 1.0 · ≤5: 0.5)
             × earnings multiplier (0.5 if earnings ≤ 7 days away)
  shares   = risk $ ÷ (entry − stop)     ← wider stop ⇒ fewer shares
  capped at MAX_POSITION_PCT of equity per name.

So if the stop is hit you lose ~1% of the account, not "whatever it was".

Regime (market-wide, cached 30 min): S&P 500 vs its 200-day, VIX level, and
Nasdaq vs its 50-day. Read-only — equity comes from MooMoo if connected,
else ACCOUNT_EQUITY in .env (default $10,000). Never places an order.
"""
from __future__ import annotations

import os
import time

RISK_PCT = float(os.environ.get("RISK_PER_TRADE_PCT", "1.0")) / 100
MAX_POSITION_PCT = float(os.environ.get("MAX_POSITION_PCT", "10")) / 100   # 2026-11-30 research digest: max 10% in one stock (was 20)
_regime_cache: tuple[float, dict] | None = None


def regime() -> dict:
    global _regime_cache
    if _regime_cache and time.time() - _regime_cache[0] < 1800:
        return _regime_cache[1]
    out = {"state": "unknown", "mult": 0.8, "notes": []}
    try:
        import yfinance as yf
        spx = yf.Ticker("^GSPC").history(period="1y")["Close"].dropna()
        ndx = yf.Ticker("^IXIC").history(period="6mo")["Close"].dropna()
        vix = float(yf.Ticker("^VIX").history(period="5d")["Close"].dropna().iloc[-1])
        spx_up = float(spx.iloc[-1]) > float(spx.tail(200).mean())
        ndx_up = float(ndx.iloc[-1]) > float(ndx.tail(50).mean())
        score = (1 if spx_up else -1) + (1 if ndx_up else 0) + (1 if vix < 20 else -1 if vix >= 28 else 0)
        state = "risk_on" if score >= 2 else "risk_off" if score <= -1 else "caution"
        out = {"state": state, "mult": {"risk_on": 1.0, "caution": 0.6, "risk_off": 0.3}[state],
               "vix": round(vix, 1), "spx_above_200d": spx_up, "nasdaq_above_50d": ndx_up,
               "notes": [f"S&P 500 {'above' if spx_up else 'BELOW'} 200-day",
                         f"Nasdaq {'above' if ndx_up else 'below'} 50-day", f"VIX {vix:.1f}"]}
    except Exception as e:
        out["notes"].append(f"regime data unavailable ({e!r:.60})")
    _regime_cache = (time.time(), out)
    return out


_EQ_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "account_equity_last.json")
_eq_cache: tuple[float, float, str] | None = None


def equity() -> tuple[float, str]:
    """Your real MooMoo account size (total assets, read-only). Cached 5 min;
    the last good MooMoo reading is saved to disk so a momentary OpenD
    hiccup reuses YOUR number instead of silently dropping to a default.
    ACCOUNT_EQUITY in .env is only used if MooMoo has never been reached."""
    global _eq_cache
    import json
    try:
        _pc = float(os.environ.get("PAPER_CAPITAL", "0") or 0)
        if _pc > 0:
            return _pc, f"Paper account ({os.environ.get('XANTHUM_MARKET', '')} {_pc:,.0f})"
    except Exception:
        pass
    if _eq_cache and time.time() - _eq_cache[0] < 300:
        return _eq_cache[1], _eq_cache[2]
    try:
        import moomoo_bridge
        s = moomoo_bridge.get_account_summary() or {}
        val = s.get("total_assets") or s.get("power")
        if val:
            label = f"MooMoo total assets ({s.get('currency', 'USD')}{', stale' if s.get('stale') else ''})"
            _eq_cache = (time.time(), float(val), label)
            try:
                with open(_EQ_FILE, "w") as f:
                    json.dump({"equity": float(val), "currency": s.get("currency", "USD"), "ts": time.time()}, f)
            except Exception:
                pass
            return float(val), label
    except Exception:
        pass
    try:
        with open(_EQ_FILE) as f:
            last = json.load(f)
        age_h = (time.time() - last["ts"]) / 3600
        return float(last["equity"]), f"MooMoo, last reading {age_h:.0f}h ago (OpenD offline now)"
    except Exception:
        pass
    return float(os.environ.get("ACCOUNT_EQUITY", "10000")), "ACCOUNT_EQUITY default — MooMoo never reached"


def plan(card: dict, eq: float | None = None, reg: dict | None = None) -> dict | None:
    sig, px, stop = card.get("signal"), card.get("price"), card.get("stop")
    if sig not in ("LONG", "SHORT") or not px or not stop or px == stop:
        return None
    if eq is None:
        eq, src = equity()
    else:
        src = "given"
    reg = reg or regime()
    conv = card.get("conviction") or 5
    cm = 1.25 if conv >= 8 else 1.0 if conv >= 6 else 0.5
    flags = " ".join(card.get("risk_flags") or []).lower()
    em = 0.5 if "earning" in flags else 1.0
    risk_dollars = eq * RISK_PCT * reg["mult"] * cm * em
    per_share = abs(px - stop)
    shares = int(risk_dollars / per_share)
    cap = int(eq * MAX_POSITION_PCT / px)
    capped = shares > cap
    shares = max(0, min(shares, cap))
    if shares == 0 and per_share <= risk_dollars * 1.5 and px <= eq * MAX_POSITION_PCT * 1.5:
        shares = 1  # smallest real position; slightly over budget, shown below
        capped = False
    if shares == 0:
        why_zero = (f"1 share would risk ${per_share:,.0f} vs a ${risk_dollars:,.0f} budget — "
                    f"too big for this account at this stop; skip or use a smaller-priced name")
    why = [f"{RISK_PCT*100:g}% of ${eq:,.0f} ({src})",
           f"market {reg['state'].replace('_', '-')} ×{reg['mult']}",
           f"conviction {conv}/10 ×{cm}"]
    if em < 1:
        why.append("earnings within 7 days ×0.5")
    if capped:
        why.append(f"capped at {MAX_POSITION_PCT*100:g}% of the account")
    if shares == 0:
        why.append(why_zero)
    return {"shares": shares, "notional": round(shares * px, 2), "risk_dollars": round(shares * per_share, 2),
            "risk_pct": round(shares * per_share / eq * 100, 2), "pct_of_account": round(shares * px / eq * 100, 1),
            "regime": reg["state"], "regime_notes": reg.get("notes", []), "why": why}
