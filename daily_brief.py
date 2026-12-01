"""
daily_brief.py — "Today's Buy List" (2026-09-28).

Merges Notable Voices with the Scenarios (prediction) engine into ONE short
answer: what to buy today, with the reasons beside each name. Runs only when
you click Scan on the Voices page — never in the background.

Pipeline for every event the voices feed surfaced:
  1. EVENT → IMPACT (LLM): "Jensen meets Samsung leaders" → who is directly
     and second-order affected (NVDA, MU, Samsung, SK Hynix…), which way, and
     whether it's a macro event the Scenarios engine has history for.
  2. SCENARIO HISTORY: if a macro event is live right now (Fed move, hot/cool
     CPI, VIX spike, oil spike), the real event study since 2000 is run on the
     candidates — "after this kind of event, this stock rose X% of the time
     over 20 days vs Y% normally".
  3. CHART GATE (real prices): trend (50/200-day), RSI, 5-day run-up. A
     bullish story on a broken chart or a stock that already ran is WATCH,
     not BUY — the same no-chase discipline as the rest of XANTHUM.
  4. VERDICT: BUY / WATCH / AVOID, a buy zone, a stop, and the reasons.

This is a filter over other people's opinions plus history — not a
guarantee, and it never places an order.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

CACHE = Path(__file__).parent / "daily_brief_cache.json"
TRACK = Path(__file__).parent / "daily_brief_track.json"


def _track_load() -> list[dict]:
    try:
        return json.loads(TRACK.read_text())
    except Exception:
        return []


def _track_resolve() -> tuple[list[dict], dict, dict]:
    """Grades every past BUY against the real price 5 and 20 trading days
    later. Returns (picks, overall stats, per-person weight). This is how the
    model gets more accurate over time: people whose calls actually worked
    after passing the model count for more; people whose didn't count less."""
    picks = _track_load()
    try:
        import yfinance as yf
        pending = [p for p in picks if p.get("r20") is None]
        syms = sorted({p["symbol"] for p in pending})
        if syms:
            data = yf.download(syms, period="6mo", progress=False, auto_adjust=True)["Close"]
            for p in pending:
                col = data[p["symbol"]] if hasattr(data, "columns") and p["symbol"] in data.columns else data
                col = col.dropna()
                after = col[col.index.strftime("%Y-%m-%d") > p["date"]]
                for h in (5, 20):
                    if p.get(f"r{h}") is None and len(after) >= h:
                        p[f"r{h}"] = round(float(after.iloc[h - 1] / p["price"] - 1) * 100, 2)
            TRACK.write_text(json.dumps(picks, indent=1))
    except Exception:
        pass
    stats = {}
    for h in (5, 20):
        done = [p[f"r{h}"] for p in picks if p.get(f"r{h}") is not None]
        if done:
            stats[f"d{h}"] = {"n": len(done), "win_pct": round(100 * sum(r > 0 for r in done) / len(done)),
                             "avg_pct": round(sum(done) / len(done), 2)}
    per = {}
    for p in picks:
        if p.get("r20") is None:
            continue
        for who in p.get("people", []):
            per.setdefault(who, []).append(p["r20"] > 0)
    weights = {who: round(0.5 + sum(v) / len(v), 2) for who, v in per.items() if len(v) >= 5}
    return picks, stats, weights


def _track_add(buys: list[dict]) -> None:
    picks = _track_load()
    today = datetime.now().strftime("%Y-%m-%d")
    have = {(p["date"], p["symbol"]) for p in picks}
    for b in buys:
        if (today, b["symbol"]) not in have:
            picks.append({"date": today, "symbol": b["symbol"], "price": b["price"],
                          "people": b.get("people", []), "score": b.get("score")})
    try:
        TRACK.write_text(json.dumps(picks[-2000:], indent=1))
    except Exception:
        pass

_IMPACT_PROMPT = """You are an equity analyst. For each EVENT (a headline or post about what a
market-moving person said or did), decide which US- or major-exchange-listed stocks it
actually moves, including clear second-order effects (supplier / customer / competitor).
Example: "Jensen Huang meets Samsung leaders on HBM supply" → NVDA bullish (direct),
MU bearish-or-neutral (competitor for HBM), 005930.KS bullish (direct).
Only use real, currently listed tickers, written as Yahoo Finance symbols (005930.KS, BRK-B, 0700.HK). Skip pure opinion with no business content.
Also tag macro: one of fed_hike, fed_cut, cpi_high, cpi_low, vix_spike, oil_spike, or null.
Return ONLY a JSON array: [{"id": <id>, "impacts": [{"symbol": "NVDA", "direction":
"bullish|bearish", "order": "direct|second", "why": "<=18 words"}], "macro": null}]"""


def _parse(text: str) -> list[dict]:
    if not text:
        return []
    m = re.search(r"\[.*\]", text, re.S)
    try:
        return json.loads(m.group(0)) if m else []
    except Exception:
        return []


def _event_impacts(feed: list[dict]) -> dict:
    """id -> {impacts, macro}. One batched LLM call, chunked."""
    import concurrent.futures as cf
    import llm_util
    rows = [{"id": i, "person": it.get("person"), "event": it.get("title"),
             "quote": (it.get("quote") or "")[:280], "tagged": [t["symbol"] for t in it.get("tickers", [])]}
            for i, it in enumerate(feed)]
    chunks = [rows[i:i + 10] for i in range(0, len(rows), 10)]

    def run(ch):
        text, _ = llm_util.complete(_IMPACT_PROMPT, "Map every event.", json.dumps(ch),
                                    lang="en", max_tokens=1600, timeout=90, data_label="EVENTS")
        return _parse(text or "")
    out = {}
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        for res in pool.map(run, chunks):
            for r in res:
                if isinstance(r, dict) and "id" in r:
                    out[r["id"]] = r
    return out


def _chart(sym: str) -> dict | None:
    try:
        import yfinance as yf
        h = yf.Ticker(sym).history(period="1y")
        c = h["Close"].dropna()
        if len(c) < 60:
            return None
        price = float(c.iloc[-1])
        sma10 = float(c.tail(10).mean())
        sma50 = float(c.tail(50).mean())
        sma200 = float(c.tail(200).mean()) if len(c) >= 200 else None
        d = c.diff().dropna()
        up = d.clip(lower=0).tail(14).mean()
        dn = (-d.clip(upper=0)).tail(14).mean()
        rsi = 100 - 100 / (1 + (up / dn)) if dn else 100.0
        tr = (h["High"] - h["Low"]).tail(14).mean()
        return {"price": round(price, 2), "sma10": round(sma10, 2), "sma50": round(sma50, 2),
                "sma200": round(sma200, 2) if sma200 else None, "rsi": round(float(rsi), 1),
                "chg5": round((price / float(c.iloc[-6]) - 1) * 100, 1),
                "atr": round(float(tr), 2)}
    except Exception:
        return None


def build(voices_result: dict, lang: str = "en", progress=None) -> dict:
    feed = voices_result.get("feed") or []
    if progress:
        progress("Running each event through the prediction model…", 88)
    impacts = _event_impacts(feed) if feed else {}
    _picks, track_stats, person_w = _track_resolve()
    pw = lambda who: person_w.get(who, 1.0)

    # --- aggregate evidence per ticker ---
    cand: dict[str, dict] = {}

    def slot(sym):
        return cand.setdefault(sym, {"symbol": sym, "bull": 0.0, "bear": 0.0, "people": set(),
                                     "reasons": [], "buy_calls": 0})
    macros = set()
    for i, it in enumerate(feed):
        person = it.get("person") or "?"
        for t in it.get("tickers", []):
            s = slot(t["symbol"])
            s["people"].add(person)
            w = (2.0 if it.get("call") == "buy" else 1.0) * pw(person)
            if t.get("stance") == "bullish":
                s["bull"] += w
            elif t.get("stance") == "bearish":
                s["bear"] += w
            if it.get("call") == "buy":
                s["buy_calls"] += 1
                s["reasons"].append(f"🗣 {person}: {it.get('why') or it.get('title')}")
        imp = impacts.get(i) or {}
        if imp.get("macro"):
            macros.add(imp["macro"])
        for m in imp.get("impacts") or []:
            sym = str(m.get("symbol") or "").upper().strip()
            if not re.fullmatch(r"[A-Z0-9.\-]{1,12}", sym):
                continue
            s = slot(sym)
            w = (1.0 if m.get("order") == "direct" else 0.6) * pw(person)
            if m.get("direction") == "bullish":
                s["bull"] += w
            elif m.get("direction") == "bearish":
                s["bear"] += w
            s["people"].add(person)
            tag = "→" if m.get("order") == "direct" else "↪ 2nd-order"
            s["reasons"].append(f"🔮 {tag}: “{(it.get('title') or '')[:80]}” — {m.get('why', '')}")

    # keep the strongest ~15 by net bullish evidence
    ranked = sorted(cand.values(), key=lambda s: (s["bull"] - s["bear"], s["bull"]), reverse=True)[:15]

    # --- scenario history: live macro events right now ---
    scen_notes, scen_rows = [], {}
    try:
        import scenario_engine as se
        ctx = se.current_context()
        live = {r["event"] for r in ctx.get("recent", [])} | macros
        v = (ctx.get("readings") or {}).get("vix")
        if v and v >= 25:
            live.add("vix_spike")
        for ev in list(live)[:2]:
            if ev not in se.EVENTS:
                continue
            if progress:
                progress(f"Checking history: {se.EVENTS[ev]['label']}…", 92)
            st = se.study(ev, [s["symbol"] for s in ranked])
            if st.get("error"):
                continue
            scen_notes.append(f"{st['emoji']} {st['label']} is live (latest {st['latest']['date']}, "
                              f"{st['n_instances']} past cases since {st['first'][:4]})")
            for r in st.get("rows", []):
                e = (r["h"].get("20") or {}).get("event")
                if e and r["ticker"] in {s["symbol"] for s in ranked}:
                    scen_rows.setdefault(r["ticker"], []).append(
                        (st["label"], round(e["up_pct"] * 100), e.get("vs_normal_up_pp"), e["median"]))
        readings = ctx.get("readings") or {}
    except Exception as e:
        readings = {"error": str(e)}

    # --- chart gate + verdict ---
    if progress:
        progress("Checking every chart…", 95)
    rows = []
    for s in ranked:
        ch = _chart(s["symbol"])
        if not ch:
            continue
        net = s["bull"] - s["bear"]
        reasons = list(dict.fromkeys(s["reasons"]))[:4]
        trend_up = ch["price"] > ch["sma50"] and (ch["sma200"] is None or ch["price"] > ch["sma200"])
        above200 = ch["sma200"] is None or ch["price"] > ch["sma200"]
        overbought = ch["rsi"] >= 70 or ch["chg5"] >= 10
        for (lab, up, vs, med) in scen_rows.get(s["symbol"], []):
            reasons.append(f"📜 After “{lab}”: up {up}% of the time over 20 days "
                           f"({'+' if (vs or 0) >= 0 else ''}{vs}pp vs normal), median {med*100:+.1f}%")
            net += 0.5 if (vs or 0) > 5 else -0.5 if (vs or 0) < -5 else 0
        chart_line = (f"📈 ${ch['price']} · {'above' if ch['price'] > ch['sma50'] else 'below'} 50-day "
                      f"(${ch['sma50']}) · {'above' if above200 else 'below'} 200-day · RSI {ch['rsi']} · "
                      f"5-day {ch['chg5']:+.1f}%")
        if net <= 0:
            verdict, why = "AVOID", "the news flow is net negative"
        elif not above200:
            verdict, why = "AVOID", "bullish talk, but the stock is below its 200-day — long-term trend is down"
        elif not trend_up:
            verdict, why = "WATCH", "story is bullish but price is under the 50-day — wait for it to reclaim"
        elif overbought:
            verdict, why = "WATCH", "already ran — wait for a pullback toward the 10-day, don't chase"
        elif net >= 1.5 or s["buy_calls"] >= 1:
            verdict, why = "BUY", "bullish news + healthy uptrend + not overextended"
        else:
            verdict, why = "WATCH", "evidence is thin — only one weak mention"
        stop = round(max(ch["sma50"] * 0.98, ch["price"] - 2 * ch["atr"]), 2)
        rows.append({"symbol": s["symbol"], "verdict": verdict, "verdict_why": why,
                     "score": round(net, 2), "people": sorted(s["people"]),
                     "buy_zone": f"${min(ch['sma10'], ch['price'])}–${ch['price']}",
                     "stop": stop, "chart": chart_line, "reasons": reasons, **ch})
    # Company-event check on every BUY (catalysts.py, cached 6h): a fresh
    # size-3 bearish event (CEO exit, guidance cut) or a binary event in the
    # next 3 days downgrades BUY → WATCH with the reason shown.
    try:
        import catalysts
        for r in rows:
            if r["verdict"] != "BUY":
                continue
            d = catalysts.get(r["symbol"])
            bad = [x for x in d.get("recent", []) if x.get("impact") == "bearish" and (x.get("magnitude") or 0) >= 3]
            soon = [u for u in d.get("upcoming", []) if u.get("imminent") or
                    (u.get("days_away") is not None and 0 <= u["days_away"] <= 3)]
            if bad:
                r["verdict"], r["verdict_why"] = "WATCH", f"major negative news: {bad[0].get('event')}"
            elif soon:
                r["verdict"], r["verdict_why"] = "WATCH", f"{soon[0].get('event')} is imminent — buy after it, not before"
            for x in d.get("recent", [])[:1]:
                r["reasons"].append(f"📰 {x.get('event')} ({x.get('impact')})")
    except Exception:
        pass
    try:
        import risk_engine
        eq, _src = risk_engine.equity()
        reg = risk_engine.regime()
        for r in rows:
            if r["verdict"] == "BUY":
                rp = risk_engine.plan({"signal": "LONG", "price": r["price"], "stop": r["stop"],
                                       "conviction": 7 if r["score"] >= 2 else 6}, eq=eq, reg=reg)
                if rp:
                    r["size"] = (f"{rp['shares']} sh ≈ ${rp['notional']:,.0f} · risk ≈ ${rp['risk_dollars']:,.0f} "
                                 f"({rp['risk_pct']}%) · market {rp['regime'].replace('_', '-')}")
    except Exception:
        pass
    order = {"BUY": 0, "WATCH": 1, "AVOID": 2}
    rows.sort(key=lambda r: (order[r["verdict"]], -r["score"]))

    result = {"generated": datetime.now().isoformat(timespec="seconds"),
              "buys": [r for r in rows if r["verdict"] == "BUY"][:5],
              "watch": [r for r in rows if r["verdict"] == "WATCH"][:6],
              "avoid": [r for r in rows if r["verdict"] == "AVOID"][:6],
              "scenario_live": scen_notes, "readings": readings,
              "track_record": track_stats,
              "person_weights": dict(sorted(person_w.items(), key=lambda x: -x[1])),
              "note": ("Voices (what they said) → prediction model (who it really moves + what history "
                       "says) → chart gate (trend, RSI, no chasing). Other people's opinions plus history — "
                       "not a guarantee. Run Research on a name before buying.")}
    _track_add(result["buys"])
    try:
        CACHE.write_text(json.dumps(result, default=str))
    except Exception:
        pass
    return result
