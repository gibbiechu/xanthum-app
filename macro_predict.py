"""
macro_predict.py — automatic MARKET PREDICTION when the Fed / inflation / liquidity news hits (2026-10-05).

Owner: "the Fed injects more money — why no prediction, no outcome? What is the prediction page for?"
The Scenarios tab only answered when you clicked it. Now:
  1. news_desk hands every macro headline (Central bank / Macro data / Policy tags, or liquidity words) to on_headline()
  2. the headline is mapped to a data-backed event (scenario_engine.match_event: Fed hike/cut, hot/soft CPI, VIX spike,
     oil shock, Fed repo injection, Fed balance-sheet jump)
  3. for Fed-liquidity headlines the claim is CHECKED against the Fed's own data (FRED RPONTSYD overnight repo + WALCL
     balance sheet) — so a recycled "Fed injects $29B" post from last year is called out, not traded on
  4. scenario_engine.study(event) → what S&P, Nasdaq, small caps, KLCI, bonds, gold, Bitcoin did in the 20 sessions after
     every past instance vs a NORMAL 20 sessions → a 🔮 MARKET PREDICTION Telegram (news bot): UP / DOWN / NO EDGE per asset
  5. every prediction is logged (macro_predictions.json) and graded after 20 trading days (SPY etc.) — the record is
     shown in the next prediction.
Also every 6h it reads the FRED liquidity data itself, so a real injection is caught even if no headline is seen.
History, not a guarantee. MACRO_PREDICT=0 off.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
LOG = ROOT / "macro_predictions.json"
_lock = threading.Lock()
_started = False
KEY_ASSETS = [("SPY", "S&P 500"), ("QQQ", "Nasdaq"), ("IWM", "Small caps"), ("^KLSE", "Bursa KLCI"),
              ("TLT", "Long bonds"), ("GLD", "Gold"), ("BTC-USD", "Bitcoin")]
MACRO_EVENTS = ("fed_hike", "fed_cut", "cpi_high", "cpi_low", "fed_repo", "fed_balance_up", "vix_spike", "oil_spike")
STRICT = {
    "fed_repo": r"\b(fed|federal reserve|new york fed)\b.{0,60}\b(injects?|injected|injection|overnight repo|repo operations?|"
                r"standing repo|pumps?|pumped)\b|\b(overnight repo|repo operations?)\b.{0,40}\$?\d",
    "fed_balance_up": r"\b(fed|federal reserve)\b.{0,60}\bbalance sheet\b.{0,40}\b(expand\w*|grows?|grew|jumps?|surges?|swells?)\b"
                      r"|\b(restarts?|resumes?|launch\w*|announces?)\b.{0,30}\b(quantitative easing|qe|asset purchases)\b",
    "oil_spike": r"^(?!.*\b(tumbl\w*|falls?|fell|drops?|slides?|plunges?|sinks?|eases?|lower)\b).*\b(oil|crude|brent|wti)\b.{0,40}"
                 r"\b(soars?|surges?|spikes?|jumps?|rockets?|skyrockets?|rall\w+|shock)\b",
    "vix_spike": r"\b(vix|volatility index|fear gauge)\b.{0,40}\b(spikes?|surges?|jumps?|soars?|explodes?|hits? \d)\b"
                 r"|\b(stock|market|wall street)\w* (crash|plunge)\w*",
    "cpi_high": r"\b(cpi|inflation|consumer prices)\b.{0,50}\b(hotter|higher than expected|above (?:forecast|expectations)|"
                r"accelerat\w*|jumps?|surges?|beats?)\b",
    "cpi_low": r"\b(cpi|inflation|consumer prices)\b.{0,50}\b(cooler|softer|lower than expected|below (?:forecast|expectations)|"
               r"slows?|cool(?:s|ed|ing)?|eases?|decelerat\w*)\b",
}
LIQ_WORDS = re.compile(r"\b(inject\w*|liquidity|repo|balance sheet|quantitative easing|\bqe\b|money printer|print(?:ing)? money|"
                       r"stimulus|pump\w* (?:billion|\$))", re.I)


def _log() -> list[dict]:
    try:
        return json.loads(LOG.read_text())
    except Exception:
        return []


def _save(rows: list[dict]) -> None:
    LOG.write_text(json.dumps(rows[-300:], indent=1, default=str))


def verify_liquidity() -> dict:
    """What the Fed's own data says about injections in the last ~2 weeks."""
    import scenario_engine as se
    r = se._fred_series("RPONTSYD", "2003-01-01")[-10:]
    w = se._fred_series("WALCL", "2002-12-01")[-3:]
    big = max(r, key=lambda x: x[1]) if r else ["", 0]
    chg = (w[-1][1] - w[0][1]) / 1000 if len(w) > 1 else 0
    real = big[1] >= 10 or chg >= 50
    return {"real": real, "repo_max_b": round(big[1], 1), "repo_date": big[0], "bs_change_b": round(chg, 1),
            "bs_total_t": round(w[-1][1] / 1e6, 2) if w else None, "as_of": w[-1][0] if w else None}


def _study(event: str) -> dict:
    """scenario_engine.study cached 12h per event."""
    p = ROOT / "scenario_cache" / f"macro_study_{event}.json"
    try:
        if p.exists() and time.time() - p.stat().st_mtime < 12 * 3600:
            return json.loads(p.read_text())
    except Exception:
        pass
    import scenario_engine as se
    r = se.study(event)
    try:
        p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps(r, default=str))
    except Exception:
        pass
    return r


def call_for(row: dict) -> tuple[str, str]:
    """UP / DOWN / NO EDGE from the 20-session event stats vs normal."""
    e, n = row["h"]["20"]["event"], row["h"]["20"]["normal"]
    if not e or not n or e["n"] < 6:
        return "NO EDGE", "too few past cases"
    diff_med = e["median"] - n["median"]
    diff_up = e["up_pct"] - n["up_pct"]
    txt = f"median {e['median'] * 100:+.1f}% (normal {n['median'] * 100:+.1f}%), up {e['up_pct'] * 100:.0f}% of {e['n']} times"
    if diff_med >= 0.01 and diff_up >= 0.05:
        return "UP", txt
    if diff_med <= -0.01 and diff_up <= -0.05:
        return ("DOWN", txt) if e["median"] < -0.005 else ("LAGS", txt)
    if e["median"] <= -0.01 and e["up_pct"] <= 0.45:
        return "DOWN", txt
    return "NO EDGE", txt


def predict(event: str, headline: str = "", source: str = "news", send: bool = True) -> dict | None:
    import scenario_engine as se
    with _lock:
        rows = _log()
        for r in rows:
            if r["event"] == event and not r.get("void") and datetime.now() - datetime.fromisoformat(r["at"]) < timedelta(days=3):
                return None                                     # one prediction per event type per 3 days
    check = None
    if event in ("fed_repo", "fed_balance_up"):
        try:
            check = verify_liquidity()
        except Exception:
            check = None
    st = _study(event)
    if st.get("error"):
        return None
    by = {r["ticker"]: r for r in st["rows"]}
    calls = []
    for tk, name in KEY_ASSETS:
        if tk in by:
            c, why = call_for(by[tk])
            calls.append({"ticker": tk, "name": name, "call": c, "why": why})
    spy0 = None
    try:
        import yfinance as yf
        spy0 = float(yf.Ticker("SPY").history(period="5d")["Close"].dropna().iloc[-1])
    except Exception:
        pass
    rec = {"event": event, "label": st["label"], "headline": headline[:200], "source": source,
           "at": datetime.now().isoformat(timespec="minutes"), "calls": calls, "spy_at": spy0,
           "verified": check, "n_past": st["n_instances"]}
    with _lock:
        rows = _log()
        # 2026-10-12: re-check here — two headlines on the same event in one poll both passed the first check
        # (the study takes seconds) and sent "Fed raises rates" twice in one second.
        if any(r["event"] == event and not r.get("void") and datetime.now() - datetime.fromisoformat(r["at"]) < timedelta(days=3) for r in rows):
            return None
        rows.append(rec)
        _save(rows)
    if send:
        _send(rec, st)
    return rec


def _send(rec: dict, st: dict) -> None:
    icon = {"UP": "🟢 UP", "DOWN": "🔴 DOWN", "LAGS": "🟠 lags normal", "NO EDGE": "⚪ no edge"}
    L = [f"🔮 MARKET PREDICTION — {st.get('emoji', '')} {rec['label']}"]
    if rec["headline"]:
        L.append(f"Trigger: {rec['headline']}")
    v = rec.get("verified")
    if v is not None:
        if v["real"]:
            L.append(f"✅ Confirmed by Fed data: repo up to ${v['repo_max_b']}B ({v['repo_date']}), balance sheet "
                     f"{v['bs_change_b']:+,.0f}B in 2 weeks → ${v['bs_total_t']}T.")
        else:
            L.append(f"⚠️ Fed data does NOT show a big injection yet: largest repo ${v['repo_max_b']}B ({v['repo_date']}), "
                     f"balance sheet {v['bs_change_b']:+,.0f}B in 2 weeks (${v['bs_total_t']}T, as of {v['as_of']}). "
                     "The headline may be old or recycled — prediction below is IF it happens.")
    L.append(f"What happened in the next ~1 month after all {rec['n_past']} past cases (since {st['first'][:4]}):")
    for c in rec["calls"]:
        L.append(f"{icon[c['call']]} {c['name']} — {c['why']}")
    ups = [c["name"] for c in rec["calls"] if c["call"] == "UP"]
    downs = [c["name"] for c in rec["calls"] if c["call"] in ("DOWN", "LAGS")]
    if ups or downs:
        L.append("Bottom line: " + (f"history favours {', '.join(ups)}" if ups else "")
                 + ("; " if ups and downs else "") + (f"weak for {', '.join(downs)}" if downs else "") + ".")
    else:
        L.append("Bottom line: in the past this event did NOT move markets reliably — no edge, don't trade the headline alone.")
    try:
        import macroradar
        b = macroradar.backdrop()
        if b:
            L.append(b)
    except Exception:
        pass
    tr = track_record()
    L.append(f"XANTHUM macro-call record: {tr['graded']} graded, S&P call right {tr['hit']}%." if tr["graded"]
             else "XANTHUM macro-call record: none graded yet (each call is graded after 20 trading days).")
    L.append("History, not a guarantee. Full table: Voices · Prediction · Scenarios tab. Not advice.")
    try:
        import telegram_bridge
        import macro_impact
        telegram_bridge.send("macro", macro_impact.enrich("\n".join(L)))
    except Exception as e:
        print(f"[macro_predict] telegram failed: {e!r}")


def on_headline(item: dict) -> dict | None:
    """Called by news_desk for each new macro headline."""
    if os.environ.get("MACRO_PREDICT", "1") == "0":
        return None
    t = item.get("title", "")
    tags = item.get("tags", [])
    if not (any(x in tags for x in ("Central bank", "Macro data", "Policy/trade", "Geopolitics/oil", "Market stress"))
            or LIQ_WORDS.search(t)):
        return None
    import scenario_engine as se
    ev = se.match_event(t)
    if ev not in MACRO_EVENTS and not any(re.search(rx, t, re.I) for rx in STRICT.values()):
        return None
    # don't fire on previews / odds talk ("odds of a hike fall", "ahead of the Fed") — only on the event itself
    if re.search(r"\b(odds|bets?|expect\w*|ahead of|could|may|might|will .* decide|preview|week ahead|minutes)\b", t, re.I) \
            and ev in ("fed_hike", "fed_cut", "cpi_high", "cpi_low"):
        return None
    # 2026-10-12: "What Is the Term Premium? Why Long-Term Bond Yields Can Rise Without a Fed Hike" and "Fed officials
    # want to hold off a rate hike" both fired "Fed raises rates". Explainers, questions and negations never fire,
    # and a Fed move needs an actual decision verb.
    if re.search(r"\?|\b(what is|why|how|explainer|without|hold off|holds?|pause[sd]?|fears?|wants?|should|would|"
                 r"debate|consider\w*|signal\w*|warns?|hints?|talk)\b", t, re.I):
        return None
    # 2026-10-12: scenario_engine.match_event is a loose substring scorer made for typed questions — "report" contains
    # "repo" (OpenAI revenue REPORT → "Fed injects cash"), "oil prices tumble" → "Oil shock". A headline now needs the
    # event's own phrase, with word boundaries.
    strict_hit = next((k for k, rx in STRICT.items() if re.search(rx, t, re.I)), None)
    if strict_hit:
        ev = strict_hit
    elif ev not in ("fed_hike", "fed_cut"):
        return None
    if ev in ("fed_hike", "fed_cut") and not re.search(
            r"\b(fed|fomc|federal reserve|powell)\b.{0,40}\b(raises?|raised|hikes?|hiked|lifts?|cuts?|lowers?|lowered|"
            r"slash\w*|trims?)\b.{0,30}\b(rates?|interest|by|\d)", t, re.I):
        return None
    return predict(ev, t, "news")


def grade() -> None:
    import yfinance as yf
    rows = _log()
    changed = False
    for r in rows:
        if r.get("graded") or not r.get("spy_at"):
            continue
        if (datetime.now() - datetime.fromisoformat(r["at"])).days < 29:
            continue
        try:
            h = yf.Ticker("SPY").history(start=r["at"][:10])["Close"]
            if len(h) < 21:
                continue
            ret = float(h.iloc[20] / r["spy_at"] - 1)
            spy_call = next((c["call"] for c in r["calls"] if c["ticker"] == "SPY"), "NO EDGE")
            r["spy_ret20"] = round(ret * 100, 2)
            r["graded"] = True
            r["spy_right"] = None if spy_call in ("NO EDGE", "LAGS") else ((ret > 0) == (spy_call == "UP"))
            changed = True
        except Exception:
            continue
    if changed:
        _save(rows)


def track_record() -> dict:
    g = [r for r in _log() if r.get("graded") and r.get("spy_right") is not None and not r.get("void")]
    return {"graded": len(g), "hit": round(100 * sum(r["spy_right"] for r in g) / len(g)) if g else None}


def check_data() -> None:
    """Catch a real Fed injection from the data itself, headline or not."""
    import scenario_engine as se
    for ev, fn in (("fed_repo", se._repo_events), ("fed_balance_up", se._balance_events)):
        try:
            last = fn()[-1]
            if (date.today() - datetime.strptime(last["date"], "%Y-%m-%d").date()).days <= 7:
                predict(ev, f"Fed data: {last['detail']} on {last['date']}", "fred")
        except Exception as e:
            print(f"[macro_predict] data check {ev}: {e!r}")


def _loop():
    time.sleep(180)
    while True:
        try:
            check_data()
            grade()
        except Exception as e:
            print(f"[macro_predict] loop: {e!r}")
        time.sleep(6 * 3600)


def start() -> None:
    global _started
    if _started or os.environ.get("MACRO_PREDICT", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="macro-predict").start()
    print("[macro_predict] started — Fed/CPI/liquidity headlines → automatic market prediction")
