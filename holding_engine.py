"""
holding_engine.py — the adaptive HOLD / ADD / TRIM / SELL engine for stocks
you already own (2026-09-28).

Replaces "one fixed rule decides" with an evidence stack. Every lens looks at
a different kind of real data and votes between -1 (sell) and +1 (hold/add):

  trend      price vs 20/50/200-day averages
  momentum   RSI + 20-day return
  vol_trail  distance below the peak, measured in the stock's OWN volatility (ATR)
  insider    real Form 4 sales/buys in the last 90 days ($ value, who) + Finnhub MSPR
  options    put/call ratio and unusual put vs call activity
  news       latest headline tone
  voices     what the people on your Voices list said about it (last scan)
  analysts   Wall Street price-target upside
  debate     today's AI bull/bear debate, if one was already run (free reuse)

The lenses are combined with LEARNED weights. Every review is logged, and
10 trading days later each lens is graded on whether its vote matched what
the price actually did. Lenses that keep being right get more weight; lenses
that keep being wrong get less. So the engine adapts to the market it's in
instead of freezing one rule. Earnings within 7 days is a risk flag shown
separately (it widens the outcome, it doesn't pick a direction).

All inputs are free (yfinance / Finnhub / cached files) — no LLM cost.
Read-only: it never places an order.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
LOG = ROOT / "holding_engine_log.json"
GRADE_DAYS = 10
MIN_SAMPLES = 8
LENSES = ("trend", "momentum", "vol_trail", "insider", "options", "news", "voices", "analysts", "debate",
          "catalyst", "overreaction")


def _clip(x: float) -> float:
    return max(-1.0, min(1.0, x))


# ---------------------------------------------------------------- lenses ---

_HIST_CACHE: dict = {}


def _cached_history(tk: str, period: str, ttl: float):
    """Yahoo history with a short in-memory cache. 2026-10-30: the holdings review re-downloaded the same
    1y/5y bars ~24× per holding per 10 min (≈150 Yahoo calls/min with the radars) → 401 'Invalid Crumb' storms."""
    import time as _t
    import yfinance as yf
    k = (tk, period)
    hit = _HIST_CACHE.get(k)
    if hit and _t.time() - hit[0] < ttl:
        return hit[1]
    h = yf.Ticker(tk).history(period=period)
    if h is not None and len(h):
        _HIST_CACHE[k] = (_t.time(), h)
        return h
    if hit:                       # Yahoo failed/empty → serve the last good bars rather than nothing
        return hit[1]
    return h


def _price_lenses(tk: str, entry: float | None) -> tuple[dict, dict]:
    h = _cached_history(tk, "1y", 600)
    c, hi, lo = h["Close"].dropna(), h["High"], h["Low"]
    price = float(c.iloc[-1])
    s20, s50 = float(c.tail(20).mean()), float(c.tail(50).mean())
    s200 = float(c.tail(200).mean()) if len(c) >= 200 else None
    prev = c.shift()
    tr = (hi - lo).combine((hi - prev).abs(), max).combine((lo - prev).abs(), max)
    atr = float(tr.tail(14).mean())
    d = c.diff().dropna()
    up, dn = d.clip(lower=0).tail(14).mean(), (-d.clip(upper=0)).tail(14).mean()
    rsi = float(100 - 100 / (1 + up / dn)) if dn else 100.0
    r20 = float(price / c.iloc[-21] - 1) * 100 if len(c) > 21 else 0.0
    out, facts = {}, {"price": round(price, 2), "sma20": round(s20, 2), "sma50": round(s50, 2),
                      "sma200": round(s200, 2) if s200 else None, "atr": round(atr, 2), "rsi": round(rsi, 1)}

    v = (0.4 if price > s20 else -0.4) + (0.35 if price > s50 else -0.35) + \
        ((0.25 if price > s200 else -0.25) if s200 else 0)
    out["trend"] = (_clip(v), f"{'above' if price > s20 else 'below'} 20-day, "
                               f"{'above' if price > s50 else 'below'} 50-day (${s50:.2f})"
                               + (f", {'above' if price > s200 else 'below'} 200-day" if s200 else ""))

    m = (r20 / 15) - (0.5 if rsi >= 78 else 0) + (0.3 if 45 <= rsi <= 68 else 0) - (0.3 if rsi < 35 else 0)
    out["momentum"] = (_clip(m), f"RSI {rsi:.0f}, 20-day {r20:+.1f}%")

    # peak since entry (or 3 months if unknown)
    look = hi.tail(63)
    if entry:
        idx = [i for i, x in enumerate(c.tail(63)) if abs(x / entry - 1) < 0.03]
        if idx:
            look = hi.tail(63).iloc[idx[-1]:]
    peak = float(max(look.max(), price))
    drop_atr = (peak - price) / atr if atr else 0
    out["vol_trail"] = (_clip(1 - drop_atr / 2.5),
                        f"{drop_atr:.1f}× its normal daily move below the recent high ${peak:.2f}"
                        + (" — bigger than a normal pullback" if drop_atr > 3 else " — normal pullback range"))
    facts.update({"peak": round(peak, 2), "trail": round(peak - 3 * atr, 2)})
    return out, facts


def overreaction_study(tk: str) -> dict | None:
    """If today's move is a big one (>= 2.5x ATR), what did THIS stock do in
    the 10 days after its past big one-day moves in the same direction
    (last 5 years)? Real history, not a guess."""
    try:
        h = _cached_history(tk, "5y", 6 * 3600)
        c, hi, lo = h["Close"], h["High"], h["Low"]
        prev = c.shift()
        tr = (hi - lo).combine((hi - prev).abs(), max).combine((lo - prev).abs(), max)
        atr = tr.rolling(14).mean().shift()
        mv = (c - prev) / atr
        today = float(mv.iloc[-1])
        if abs(today) < 2.5:
            return {"today_atr": round(today, 1), "big": False}
        same = mv[:-11][(mv[:-11] * (1 if today > 0 else -1)) >= 2.5]
        fw = []
        for d in same.index:
            i = c.index.get_loc(d)
            if i + 10 < len(c):
                fw.append(float(c.iloc[i + 10] / c.iloc[i] - 1) * 100)
        if not fw:
            return {"today_atr": round(today, 1), "big": True, "n": 0}
        return {"today_atr": round(today, 1), "big": True, "n": len(fw),
                "up_pct": round(100 * sum(x > 0 for x in fw) / len(fw)),
                "avg10": round(sum(fw) / len(fw), 1), "median10": round(sorted(fw)[len(fw) // 2], 1)}
    except Exception:
        return None


def insider_detail(tk: str, days: int = 90) -> dict | None:
    """Open-market insider sales/purchases over the last `days`. SEC EDGAR
    Form 4 first (official, with planned-10b5-1 flags — sec_insider.py);
    Yahoo only as a fallback. Grants/exercises/gifts ignored."""
    try:
        import sec_insider
        s = sec_insider.summary(tk, days)
        if s is not None and "." not in tk:
            return s
    except Exception:
        pass
    try:
        import yfinance as yf
        df = yf.Ticker(tk).insider_transactions
        if df is None or df.empty:
            return None
        cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        sells, buys = [], []
        for _, r in df.iterrows():
            dt = str(r.get("Start Date"))[:10]
            if dt < cut:
                continue
            txt = str(r.get("Text") or "").lower()
            row = {"date": dt, "who": str(r.get("Insider") or "").title(), "role": str(r.get("Position") or ""),
                   "shares": int(r.get("Shares") or 0), "value": float(r.get("Value") or 0), "text": r.get("Text")}
            if txt.startswith("sale"):
                sells.append(row)
            elif txt.startswith("purchase") or "buy" in txt:
                buys.append(row)
        return {"sells": sells, "buys": buys,
                "sell_value": sum(x["value"] for x in sells), "buy_value": sum(x["value"] for x in buys),
                "sellers": sorted({x["who"] for x in sells}), "buyers": sorted({x["who"] for x in buys})}
    except Exception:
        return None


def _insider_lens(tk: str) -> tuple[float, str] | None:
    d = insider_detail(tk)
    mspr = None
    try:
        import finnhub_bridge
        ins = finnhub_bridge.insider_sentiment(tk, months=3)
        mspr = ins.get("latest_mspr") if ins else None
    except Exception:
        pass
    if not d and mspr is None:
        return None
    v, bits = 0.0, []
    if d:
        net = d["buy_value"] - d["sell_value"]
        # open-market buys are rare and meaningful; routine sales less so, so
        # sales need size or a cluster of sellers to count strongly
        # Sized against the company: $960M of NVDA is routine for a $5T
        # company; $7M of a $30B company is not. Selling 0.1% of market cap
        # in 90 days counts fully; open-market BUYS are rarer and count more.
        try:
            import yfinance as yf
            mcap = float(yf.Ticker(tk).fast_info.market_cap or 0)
        except Exception:
            mcap = 0
        mcap = mcap or 2e10
        # 2026-10-10 backtest (SEC Form 4 bulk data 2021–2026, 891 US stocks, 49,874 stock-months, 60-day
        # return vs the SAME stock's own average): pre-planned 10b5-1 sales = no effect (+0.18%, 19% of them
        # still rose ≥20% in 60d) → count 0. Unplanned selling >$10M = only −1.3% ±0.9 over 60 days and
        # 15% still flew (same as no-trade months) → small weight, can no longer veto on its own.
        planned = d.get("planned_sell_value") or 0
        eff_sell = d["sell_value"] - planned
        sell_frac, buy_frac = eff_sell / mcap, d["buy_value"] / mcap
        v += min(1.0, buy_frac / 0.0002) * 0.8
        v -= min(1.0, sell_frac / 0.001) * 0.3 + (0.1 if len(d["sellers"]) >= 3 else 0)
        d["sell_pct_mcap"] = round(sell_frac * 100, 3)
        if d["sells"] or d["buys"]:
            bits.append(f"90d: {len(d['sells'])} sales ${d['sell_value']/1e6:.1f}M by {len(d['sellers'])} insider(s), "
                        f"{len(d['buys'])} buys ${d['buy_value']/1e6:.1f}M (sold = {d['sell_pct_mcap']}% of the company"
                        + (f"; ${planned/1e6:.1f}M of it pre-planned 10b5-1" if planned else "") + ")"
                        + (" [SEC]" if d.get("source") else ""))
    if mspr is not None:
        v += max(0.0, _clip(mspr / 100)) * 0.15   # MSPR is sale-dominated; only net BUYING counts
        bits.append(f"Finnhub MSPR {mspr}")
    return _clip(v), "; ".join(bits) or "no recent insider trades"


def _options_lens(tk: str):
    try:
        import openbb_bridge
        o = openbb_bridge.options_flow_summary(tk)
    except Exception:
        o = None
    if not o or o.get("put_call_ratio") is None:
        return None
    pcr = o["put_call_ratio"]
    un = o.get("unusual_activity") or []
    uc = sum(1 for u in un if u["side"] == "CALL")
    up = sum(1 for u in un if u["side"] == "PUT")
    v = _clip((0.9 - pcr) * 1.2 + 0.2 * (uc - up))
    return v, f"put/call {pcr}" + (f", unusual: {uc} call / {up} put strikes" if un else "")


def _news_lens(tk: str):
    try:
        import intel
        heads = intel.yahoo_news_headlines(tk, limit=6)
        titles = [h.get("title", "") if isinstance(h, dict) else str(h) for h in heads]
        if not titles:
            return None
        s = intel._sentiment_from_titles(titles)
        v = {"bullish": 0.6, "bearish": -0.6}.get(s, 0.0)
        return v, f"{s} headlines — “{titles[0][:70]}”"
    except Exception:
        return None


def _voices_lens(tk: str):
    try:
        import voices_agent
        c = json.loads(voices_agent.CACHE_FILE.read_text())["result"]
        for r in c.get("top_tickers") or []:
            if r["symbol"] == tk:
                v = _clip((r.get("bullish", 0) - r.get("bearish", 0)) / 3)
                return v, f"{r['mentions']} mention(s) by {', '.join(r.get('people', [])[:3])}"
    except Exception:
        pass
    return None


def _analyst_lens(tk: str):
    """2026-10-13: Moomoo broker consensus first (analyst_view), Yahoo as fallback."""
    try:
        import analyst_view
        d = analyst_view.rating(tk)
        if d and d.get("target_avg"):
            px = d.get("price")
            if not px:
                try:
                    from atlas_bridge import get_stock_data
                    px = get_stock_data(tk).get("price")
                except Exception:
                    px = None
            if px:
                up = (d["target_avg"] / px - 1) * 100
                return _clip(up / 30), (f"{d.get('rating') or 'consensus'}: mean target ${d['target_avg']:.2f} "
                                        f"({up:+.0f}%), {d.get('n') or '?'} analysts ({d['source']})")
    except Exception:
        pass
    return None


def _debate_lens(tk: str):
    try:
        import debate_cache
        ta = debate_cache.get(tk, datetime.now().strftime("%Y-%m-%d"))
        r = (ta or {}).get("rating") or ""
        if r:
            v = {"BUY": 0.8, "OVERWEIGHT": 0.5, "HOLD": 0.0, "UNDERWEIGHT": -0.5, "SELL": -0.8}.get(r.upper(), 0)
            return v, f"today's AI debate: {r}"
    except Exception:
        pass
    return None


# ------------------------------------------------------- learned weights ---

def _log_load() -> list[dict]:
    try:
        return json.loads(LOG.read_text())
    except Exception:
        return []


def learned_weights() -> dict:
    """Grades logged votes older than GRADE_DAYS against real price and
    returns {lens: weight}. weight = 0.4 + 1.2 × hit_rate once a lens has
    MIN_SAMPLES graded votes (so 50% right → 1.0, 80% → 1.36, 30% → 0.76);
    1.0 before that."""
    rows = _log_load()
    changed = False
    try:
        import yfinance as yf
        todo = [r for r in rows if r.get("ret") is None and
                r["date"] <= (datetime.now() - timedelta(days=GRADE_DAYS * 1.45)).strftime("%Y-%m-%d")]
        for r in todo[:40]:
            c = yf.Ticker(r["ticker"]).history(start=r["date"])["Close"].dropna()
            if len(c) > GRADE_DAYS:
                r["ret"] = round(float(c.iloc[GRADE_DAYS] / c.iloc[0] - 1) * 100, 2)
                changed = True
    except Exception:
        pass
    if changed:
        LOG.write_text(json.dumps(rows[-5000:]))
    hits: dict[str, list[bool]] = {}
    for r in rows:
        if r.get("ret") is None or abs(r["ret"]) < 1.0:  # tiny moves don't grade anyone
            continue
        for lens, v in (r.get("votes") or {}).items():
            if abs(v) >= 0.15:
                hits.setdefault(lens, []).append((v > 0) == (r["ret"] > 0))
    return {l: (round(0.4 + 1.2 * sum(h) / len(h), 2) if len(h) >= MIN_SAMPLES else 1.0)
            for l, h in ((l, hits.get(l, [])) for l in LENSES)} | {
            "_samples": {l: len(hits.get(l, [])) for l in LENSES}}


import threading as _thr
_QUIET = _thr.local()   # 2026-10-30: demo-portfolio reviews must never enter the real lens/verdict records


def _log(tk: str, price: float, votes: dict) -> None:
    if getattr(_QUIET, "on", False):
        return
    rows = _log_load()
    today = datetime.now().strftime("%Y-%m-%d")
    rows = [r for r in rows if not (r["ticker"] == tk and r["date"] == today)]
    rows.append({"ticker": tk, "date": today, "price": price, "votes": votes})
    try:
        LOG.write_text(json.dumps(rows[-5000:]))
    except Exception:
        pass


# ---------------------------------------------------------------- review ---

def market_stress() -> str:
    """'' if the market is fine, else a short reason. Reads the Market Brain cache (no network) + live futures when present."""
    import json as _j
    from pathlib import Path as _P
    f = _P(__file__).parent / "market_brain.json"
    try:
        b = _j.loads(f.read_text())
    except Exception:
        return ""
    t = b.get("tags") or {}
    S = (b.get("series") or {}) if isinstance(b.get("series"), dict) else {}
    why = []
    if t.get("vix") in ("FEAR", "PANIC"):
        why.append(f"VIX {t['vix']}")
    if t.get("trend") in ("PULLBACK", "BEAR"):
        why.append(f"S&P {t['trend'].lower()}")
    spy5 = (S.get("SPY") or {}).get("5d")
    if spy5 is not None and spy5 <= -3:
        why.append(f"S&P {spy5:+.1f}% this week")
    # futures green today = the bounce is starting; still market-wide, so keep the hold
    return ", ".join(why) if len(why) >= 1 and (t.get("vix") in ("FEAR", "PANIC") or (spy5 is not None and spy5 <= -3)
                                                 or t.get("trend") == "BEAR") else ""


def review(ticker: str, entry: float | None = None, pnl_pct: float | None = None,
           weights: dict | None = None) -> dict:
    tk = ticker.upper()
    lenses: dict[str, tuple[float, str]] = {}
    facts = {}
    try:
        pl, facts = _price_lenses(tk, entry)
        lenses.update(pl)
    except Exception as e:
        return {"ticker": tk, "error": f"price data failed: {e!r}"}
    for name, fn in (("insider", _insider_lens), ("options", _options_lens), ("news", _news_lens),
                     ("voices", _voices_lens), ("analysts", _analyst_lens), ("debate", _debate_lens)):
        try:
            r = fn(tk)
            if r:
                lenses[name] = r
        except Exception:
            pass
    cat = None
    try:
        import catalysts
        cat = catalysts.get(tk)
        cl = catalysts.lens(cat)
        if cl:
            lenses["catalyst"] = cl
    except Exception:
        pass
    ovr = overreaction_study(tk)
    if ovr and ovr.get("big") and ovr.get("n", 0) >= 4:
        # history of THIS stock after moves this big: bounce tendency votes up
        v = _clip((ovr["up_pct"] - 50) / 30)
        lenses["overreaction"] = (v, f"today {ovr['today_atr']:+.1f}× ATR; after {ovr['n']} past moves this big it was "
                                     f"up {ovr['up_pct']}% of the time 10 days later (avg {ovr['avg10']:+.1f}%)")
    w = weights or learned_weights()
    # 2026-10-15: analysts are almost always +1 (lagging, bullish bias) — NBIS/CRDO/IONQ kept HOLD/ADD down 20-30% because of it.
    # While the chart is broken the analyst vote is shown but not counted.
    _tv, _mv = lenses.get("trend", (0, ""))[0], lenses.get("momentum", (0, ""))[0]
    _broken = (_tv <= -0.5 and _mv <= 0.25) or (facts.get("price") and facts.get("sma50") and facts["price"] < facts["sma50"] and _mv <= -0.5)
    _skip = {"analysts"} if (_broken and os.environ.get("ANALYST_IGNORE_WHEN_BROKEN", "1") == "1") else set()
    num = sum(w.get(k, 1.0) * v for k, (v, _) in lenses.items() if k not in _skip)
    den = sum(w.get(k, 1.0) for k in lenses if k not in _skip) or 1
    score = num / den
    agree_down = sum(1 for v, _ in lenses.values() if v <= -0.3)
    if score <= -0.35 or (score <= -0.2 and agree_down >= 4):
        verdict = "SELL"
    elif score <= -0.12:
        verdict = "TRIM"
    elif score >= 0.35:
        verdict = "ADD" if (pnl_pct is None or pnl_pct < 25) and facts.get("rsi", 50) < 70 else "HOLD"
    else:
        verdict = "HOLD"
    trend_broken = bool(facts.get("price") and facts.get("sma50") and facts["price"] < facts["sma50"]
                        and facts.get("rsi", 50) < 38 and _mv <= -0.5 and _tv <= -0.5)
    if trend_broken and verdict in ("HOLD", "ADD") and os.environ.get("TREND_BREAK_TRIM", "1") == "1":
        verdict = "TRIM"      # alert-level floor: below the 50-day, RSI<38, momentum and trend both negative
    risk = []
    try:
        import intel
        ef = intel.earnings_flag(tk)
        if ef:
            risk.append(f"⚠ {ef} — a gap either way is possible; consider sizing down before it.")
    except Exception:
        pass
    # Event pending: don't let a sell verdict fire blind into a scheduled
    # catalyst (investor day / earnings) 0-3 days away — decide after it,
    # with this stock's own history of reactions and a hard line.
    pending = [u for u in (cat or {}).get("upcoming", [])
               if u.get("imminent") or (u.get("days_away") is not None and 0 <= u["days_away"] <= 3)]
    event_note = None
    if pending:
        ev = pending[0]
        eh = (cat or {}).get("earnings_history")
        hist = (f" Past earnings next-day moves: avg ±{eh['avg_abs']}%, up {eh['up_pct']}% of the time "
                f"(worst {eh['worst']}%, best +{eh['best']}%)." if eh and ev.get("type") == "earnings" else "")
        event_note = (f"📅 {ev['event']} {'tomorrow' if ev.get('days_away') == 1 else 'in ' + str(ev.get('days_away')) + ' days' if ev.get('days_away') is not None else 'imminent'}"
                      f".{hist}")
        risk.insert(0, event_note)
        if verdict in ("SELL", "TRIM"):
            verdict = "HOLD — EVENT PENDING"
    # 2026-10-21 BIG-PICTURE OVERRIDE (owner: market-wide sell-off, engine said SELL at the low, market rebounded next day).
    # A SELL/TRIM that comes only from price/momentum while the WHOLE market is stressed is a market problem, not a stock
    # problem -> don't sell the panic. Stock-specific bad news (news/catalyst/insider/debate lens <= -0.5) still sells.
    raw_verdict, mkt_note = verdict, None
    if verdict in ("SELL", "TRIM") and os.environ.get("MARKET_WIDE_HOLD", "1") == "1":
        try:
            mk = market_stress()
            specific = [k for k in ("news", "catalyst", "insider", "debate") if k in lenses and lenses[k][0] <= -0.5]
            if mk and not specific and not event_note:
                verdict = "HOLD — MARKET-WIDE DROP"
                mkt_note = (f"🌍 {raw_verdict} on the chart alone; whole market is stressed ({mk}); no stock-specific bad news.")
                risk.insert(0, mkt_note)
        except Exception:
            pass
    ranked = sorted(lenses.items(), key=lambda kv: -abs(kv[1][0] * w.get(kv[0], 1.0)))
    _log(tk, facts.get("price"), {k: round(v, 2) for k, (v, _) in lenses.items()})
    try:
        _vlog(tk, facts.get("price"), verdict, raw_verdict, round(score, 2), mkt_note is not None)
    except Exception:
        pass
    return {"ticker": tk, "verdict": verdict, "score": round(score, 2), "confidence": round(abs(score), 2),
            "lenses": {k: {"vote": round(v, 2), "why": why, "weight": w.get(k, 1.0)} for k, (v, why) in ranked},
            "top_for": [f"{k}: {why}" for k, (v, why) in ranked if v > 0.2][:3],
            "top_against": [f"{k}: {why}" for k, (v, why) in ranked if v < -0.2][:3],
            "raw_verdict": raw_verdict, "market_note": mkt_note,
            "risk": risk, "trend_broken": trend_broken, "catalysts": cat, "overreaction": ovr, "event_pending": bool(pending), **facts}


# ------------------------------------------------ verdict track record ---
# 2026-10-21: every verdict is logged and graded 5/10 sessions later vs SPY, so we can see how often SELL/TRIM were right
# (and whether the market-wide HOLD override saved or cost money). Separate file from the lens-vote log above.
VLOG = Path(__file__).parent / "holding_verdict_log.json"


def _vlog(tk: str, price, verdict: str, raw: str, score: float, overridden: bool) -> None:
    if not price or getattr(_QUIET, "on", False):
        return
    try:
        rows = json.loads(VLOG.read_text())
    except Exception:
        rows = []
    today = datetime.now().strftime("%Y-%m-%d")
    rows = [r for r in rows if not (r["ticker"] == tk and r["date"] == today)]
    rows.append({"ticker": tk, "date": today, "price": price, "verdict": verdict, "raw": raw, "score": score,
                 "override": overridden})
    VLOG.write_text(json.dumps(rows[-4000:]))


def verdict_record(grade: bool = True) -> dict:
    """Grades logged verdicts at 5 and 10 sessions vs SPY and summarises per verdict. 'right' for SELL/TRIM = stock
    underperformed SPY after the call; for HOLD/ADD = it did not underperform. Overridden = raw SELL/TRIM turned into HOLD."""
    try:
        rows = json.loads(VLOG.read_text())
    except Exception:
        return {"n": 0}
    if grade:
        try:
            import yfinance as yf
            spy = yf.Ticker("SPY").history(period="1y")["Close"].dropna()
            spy.index = spy.index.tz_localize(None).normalize()
            for r in rows:
                if r.get("r5") is not None and r.get("r10") is not None:
                    continue
                c = yf.Ticker(r["ticker"]).history(start=r["date"])["Close"].dropna()
                if len(c) < 6:
                    continue
                c.index = c.index.tz_localize(None).normalize()
                base_s = spy.reindex(c.index, method="ffill")
                for n, key in ((5, "r5"), (10, "r10")):
                    if len(c) > n and r.get(key) is None:
                        r[key] = round((float(c.iloc[n] / c.iloc[0]) - float(base_s.iloc[n] / base_s.iloc[0])) * 100, 2)
            VLOG.write_text(json.dumps(rows))
        except Exception:
            pass
    out: dict = {"n": len(rows), "by_verdict": {}}
    for r in rows:
        k = ("OVERRIDDEN (raw " + r["raw"] + " → HOLD)") if r.get("override") else r["verdict"].split(" —")[0]
        for key in ("r5", "r10"):
            if r.get(key) is not None:
                out["by_verdict"].setdefault(k, {}).setdefault(key, []).append(r[key])
    for k, d in out["by_verdict"].items():
        for key in list(d):
            v = d[key]
            sell = k.startswith(("SELL", "TRIM"))
            right = sum(1 for x in v if (x < 0 if sell else x >= 0))
            d[key] = {"n": len(v), "avg_vs_spy": round(sum(v) / len(v), 2), "right_pct": round(100 * right / len(v))}
    return out


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["record"]:
        print(json.dumps(verdict_record(), indent=1))
        raise SystemExit
    for t in (sys.argv[1:] or ["MDB"]):
        r = review(t)
        print(json.dumps({k: r[k] for k in ("ticker", "verdict", "score", "top_for", "top_against", "risk")},
                         indent=1))
        for k, v in r["lenses"].items():
            print(f"   {k:10s} {v['vote']:+.2f} ×{v['weight']}  {v['why']}")


# ------------------------------------------------------ position plan ---

def position_plan(ticker: str, qty: float, cost: float, eng: dict | None = None) -> dict:
    """For a stock you already hold: SELL OFF / TRIM / HOLD / DCA, with the
    exact share counts and what your average cost becomes. Built on the
    adaptive engine's verdict, never a single fixed rule. Maths only — you
    place any order yourself in MooMoo."""
    eng = eng or review(ticker, entry=cost, pnl_pct=None)
    if eng.get("error"):
        return {"error": eng["error"]}
    px, s20, s50, s200 = eng["price"], eng["sma20"], eng["sma50"], eng.get("sma200")
    atr = eng.get("atr") or px * 0.02
    qty, cost = float(qty), float(cost)
    pnl_pct = (px / cost - 1) * 100
    value = qty * px
    v = eng["verdict"]
    plan = {"ticker": ticker, "verdict": v, "score": eng["score"], "price": px, "qty": qty, "avg_cost": round(cost, 2),
            "pnl_pct": round(pnl_pct, 1), "pnl_dollar": round(qty * (px - cost), 2),
            "for": eng.get("top_for", []), "against": eng.get("top_against", []), "risk": eng.get("risk", [])}
    broken = s200 is not None and px < s200
    peak = eng.get("peak") or px
    off_high = (px / peak - 1) * 100 if peak else 0
    downtrend = (px < s50 and off_high <= -8) or eng.get("trend_broken")
    plan["downtrend"] = bool(downtrend)
    if v.startswith("HOLD — EVENT"):
        low = round(px - atr, 2)
        ovr = eng.get("overreaction") or {}
        steps = [f"Decide after the event.",
                 f"Sell if it closes below ${low:.2f} after the event.",
                 f"Hold if it closes back above the 20-day ${s20:.2f}."]
        if ovr.get("n"):
            steps.append(f"History of THIS stock after a move this big: up {ovr['up_pct']}% of the time 10 days "
                         f"later (avg {ovr['avg10']:+.1f}%, {ovr['n']} cases).")
        plan.update(action="HOLD — DECIDE AFTER THE EVENT", steps=steps,
                    why="Checks lean negative; a scheduled event is next.")
    elif v == "SELL":
        plan.update(action="SELL OFF",
                    steps=[f"Sell all {qty:g} shares ≈ ${value:,.0f} → {'lock in' if pnl_pct >= 0 else 'realise'} "
                           f"${qty*(px-cost):+,.0f} ({pnl_pct:+.1f}%)."],
                    why="Most checks are negative.")
    elif v == "TRIM":
        n = max(1, round(qty / 2)) if qty >= 2 else qty
        plan.update(action="TRIM",
                    steps=[f"Sell {n:g} of {qty:g} shares ≈ ${n*px:,.0f} ({'locks' if pnl_pct >= 0 else 'cuts'} "
                           f"${n*(px-cost):+,.0f}).",
                           f"Keep {qty-n:g}; sell the rest if it closes below the 50-day ${s50:.2f}."],
                    why="Evidence is leaning negative, but not all of it.")
    elif downtrend and v in ("ADD", "HOLD") and eng["score"] >= 0.15:
        plan.update(action="HOLD — DON'T ADD (DOWNTREND)",
                    steps=[f"Below the 50-day ${s50:.2f} and {off_high:.0f}% off its high ${peak:.2f} — adding now is averaging down.",
                           f"Add only after it reclaims the 50-day. Cut or trim if it makes a new low."],
                    why="Downtrend: below the 50-day.")
    elif pnl_pct >= float(os.environ.get("TAKE_PROFIT_PCT", "10")) and v in ("ADD", "HOLD") and not downtrend:
        n = max(1, round(qty / 3)) if qty >= 3 else 0
        plan.update(action="TAKE SOME PROFIT",
                    steps=[(f"Sell {n:g} of {qty:g} shares ≈ ${n*px:,.0f} (locks ${n*(px-cost):+,.0f})." if n else
                            f"Position is small ({qty:g} sh) — consider selling half to lock gains."),
                           f"Trail the rest under the 20-day ${s20:.2f}; sell it if it closes below."],
                    why=f"Up {pnl_pct:.0f}% on cost.")
    elif (v == "ADD" or (v == "HOLD" and eng["score"] >= 0.15 and not broken)) and \
            any(l in (eng.get("lenses") or {}) and eng["lenses"][l]["vote"] <= -0.6 for l in ("insider", "catalyst", "vol_trail")):
        bad = [f"{l}: {eng['lenses'][l]['why']}" for l in ("insider", "catalyst", "vol_trail")
               if l in (eng.get("lenses") or {}) and eng["lenses"][l]["vote"] <= -0.6]
        plan.update(action="HOLD — DON'T ADD YET",
                    steps=[f"Overall evidence is positive, but a strong warning is active: {bad[0][:160]}.",
                           f"Add only after it holds the 50-day ${s50:.2f} with that warning gone; "
                           f"trim if it closes below the 50-day."],
                    why="Positive overall, but not clean enough to put more money in.")
    elif v == "ADD" or (v == "HOLD" and eng["score"] >= 0.15 and not broken):
        if broken:
            plan.update(action="HOLD — DON'T AVERAGE DOWN",
                        steps=[f"Below the 200-day (${s200:.2f}); adding here is averaging into a broken trend."],
                        why="Wait for it to reclaim the 200-day before adding.")
        else:
            # 3 tranches at real support levels, each = 1/3 of current size
            levels = sorted({round(min(px, s20), 2), round(s50, 2),
                             round(max(s200 or 0, px - 3 * atr), 2)}, reverse=True)
            levels = [l for l in levels if l <= px * 1.001][:3] or [round(px, 2)]
            add_each = max(1, round(qty / 3)) if qty >= 3 else 1
            tq, tc, steps = qty, qty * cost, []
            for i, lv in enumerate(levels, 1):
                tq += add_each
                tc += add_each * lv
                steps.append(f"Buy {add_each:g} sh at ≈ ${lv:.2f} (${add_each*lv:,.0f}) → avg cost ${tc/tq:.2f}, "
                             f"{tq:g} shares")
            stop = round(min(levels[-1] - atr, s50 * 0.97), 2)
            plan.update(action="DCA", steps=steps, stop=stop,
                        new_avg_cost=round(tc / tq, 2), total_add=round(tc - qty * cost, 0),
                        max_loss=round(tq * (tc / tq - stop), 0),
                        why="Checks positive, trend intact.")
            plan["steps"].append(f"Stop: close below ${stop:.2f} (max loss ≈ −${plan['max_loss']:,.0f}).")
    else:
        plan.update(action="HOLD",
                    steps=[f"No action. Add if it pulls back to the 50-day ${s50:.2f} and holds; "
                           f"trim if it closes below it."],
                    why="Mixed checks.")
    return plan


def held_position(ticker: str) -> dict | None:
    """Your real MooMoo position in `ticker`, or None (read-only)."""
    try:
        import moomoo_bridge
        for p in moomoo_bridge.get_positions() or []:
            if (p.get("ticker") or "").upper() == ticker.upper():
                return p
    except Exception:
        pass
    return None
