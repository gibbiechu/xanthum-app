"""
post_mortem.py — why every closed trade won or lost, which check was right,
which was wrong, and what the engine learns from it (2026-09-29).

For each closed paper trade:

 1. EVIDENCE AT ENTRY — every check re-computed from data that existed on the
    entry date only (no hindsight), plus the full card snapshot when one was
    saved at entry (signal_snapshots.json):
      trend · momentum · chase · insider · earnings · market · debate ·
      stop_room · options · events · fact_check
    Each check is SUPPORT (+), WARN (−) or neutral.

 2. WHAT HAPPENED — return, R-multiple, days held, best/worst point during the
    trade (MFE/MAE), the S&P 500 over the same window, gaps, earnings inside
    the trade, and where price went in the 10 days AFTER the exit.

 3. VERDICT — the main cause:
      missed_warning   a check warned and the trade was taken anyway
      stop_too_tight   stopped out, then price reached the target within 10d
      market_drop      the whole market fell with it
      event_gap        an earnings/news gap blew through the stop
      no_warning       nothing warned — the setup simply failed
      (wins)  clean_win / lucky_win (won despite a warning)

 4. LEARNING — per-check scorecard across all trades (how often a WARN was
    followed by a loss, how often SUPPORT by a win). When a check's warnings
    prove reliable (≥ 5 cases, ≥ 65% losses), a LEARNED RULE is created
    (learned_rules.json) and signal_audit enforces it on every new card; a
    regression case built from the real losing trade is added to
    audit_cases.json, so signal_audit.self_test() fails loudly at start-up if
    that rule ever stops being enforced.

 5. TELEGRAM — a short post-mortem the moment a trade closes.

No LLM anywhere in this file: every number comes from real prices and filings.
Read-only; never trades.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
PM_FILE = ROOT / "post_mortems.json"
SNAP_FILE = ROOT / "signal_snapshots.json"
RULES_FILE = ROOT / "learned_rules.json"
CASES_FILE = ROOT / "audit_cases.json"
CHECKS = ("trend", "momentum", "chase", "insider", "earnings", "market", "debate", "stop_room",
          "options", "events", "fact_check")
RULE_MIN_CASES, RULE_MIN_LOSS_RATE = 5, 0.65


def _load(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def _save(p: Path, data) -> None:
    try:
        p.write_text(json.dumps(data, indent=1, default=str))
    except Exception as e:
        print(f"[post_mortem] could not save {p.name}: {e!r}")


# ------------------------------------------------------------ snapshots ---

def snapshot(trade_id: str, card: dict) -> None:
    """Called when a trade is opened from a card: freezes the evidence the
    engine had at that moment, so the post-mortem judges it fairly."""
    keep = ("ticker", "signal", "conviction", "price", "stop", "target_1", "rr_t1", "confluence", "insider_read",
            "options_read", "catalysts", "risk_flags", "fact_check", "audit", "lineage", "risk_plan", "voices_read",
            "insider_cluster")
    snaps = _load(SNAP_FILE, {})
    snaps[trade_id] = {k: card.get(k) for k in keep}
    snaps[trade_id]["debate_rating"] = (card.get("ta") or {}).get("rating") if isinstance(card.get("ta"), dict) else None
    snaps[trade_id]["debate_agree"] = (card.get("ta") or {}).get("agree") if isinstance(card.get("ta"), dict) else None
    snaps[trade_id]["debate_dissent"] = (card.get("ta") or {}).get("dissent") if isinstance(card.get("ta"), dict) else None
    snaps[trade_id]["confirmed"] = (card.get("confirm") or {}).get("confirmed")
    _save(SNAP_FILE, snaps)


# ------------------------------------------------------ evidence at entry ---

def _hist(tk: str, start: str, end: str):
    import yfinance as yf
    h = yf.Ticker(tk).history(start=start, end=end, auto_adjust=False)
    if h is None or h.empty:
        return None
    h.index = h.index.tz_localize(None)
    return h.dropna(subset=["Close"])


def _entry_checks(t: dict, snap: dict | None) -> tuple[dict, dict]:
    """Returns ({check: (vote, why)}, facts). vote: +1 support, −1 warn, 0 neutral."""
    tk, d0 = t["ticker"], t["entry_date"][:10]
    long_ = (t.get("direction") or "LONG") == "LONG"
    s = 1 if long_ else -1
    out, facts = {}, {}
    start = (datetime.strptime(d0, "%Y-%m-%d") - timedelta(days=420)).strftime("%Y-%m-%d")
    h = _hist(tk, start, d0)                      # strictly BEFORE the entry day
    if h is not None and len(h) >= 60:
        c = h["Close"]
        px = float(t["entry_price"])
        s20, s50 = float(c.tail(20).mean()), float(c.tail(50).mean())
        s200 = float(c.tail(200).mean()) if len(c) >= 200 else None
        up = px > s50 and (s200 is None or px > s200)
        dn = px < s50 and (s200 is None or px < s200)
        out["trend"] = ((1 if up else -1 if dn else 0) * s,
                        f"{'above' if px > s50 else 'below'} 50-day ${s50:.2f}"
                        + (f", {'above' if px > s200 else 'below'} 200-day ${s200:.2f}" if s200 else ""))
        d = c.diff().dropna()
        g, l = d.clip(lower=0).tail(14).mean(), (-d.clip(upper=0)).tail(14).mean()
        rsi = float(100 - 100 / (1 + g / l)) if l else 100.0
        if long_:
            v = -1 if rsi >= 72 else (1 if 45 <= rsi <= 68 else 0)
        else:
            v = -1 if rsi <= 28 else (1 if 32 <= rsi <= 55 else 0)
        out["momentum"] = (v, f"RSI {rsi:.0f}")
        prev = c.shift()
        tr = (h["High"] - h["Low"]).combine((h["High"] - prev).abs(), max).combine((h["Low"] - prev).abs(), max)
        atr = float(tr.tail(14).mean())
        last_move = (px - float(c.iloc[-1])) / atr if atr else 0
        run5 = (px / float(c.iloc[-6]) - 1) * 100 if len(c) > 6 else 0
        chase = (s * last_move) >= 2.5 or (s * run5) >= 12
        out["chase"] = (-1 if chase else 0, f"entry {last_move:+.1f}× ATR vs prior close, 5-day {run5:+.1f}%")
        stop = t.get("stop")
        if stop and atr:
            room = abs(px - float(stop)) / atr
            out["stop_room"] = (-1 if room < 1.0 else 1 if room >= 1.5 else 0,
                                f"stop {room:.1f}× ATR away (${abs(px - float(stop)):.2f})")
        facts.update(atr=atr, px=px, s50=s50)
    # insider sales/buys in the 90 days BEFORE entry, sized vs market cap
    try:
        import yfinance as yf
        df = yf.Ticker(tk).insider_transactions
        mcap = float(yf.Ticker(tk).fast_info.market_cap or 0) or 2e10
        if df is not None and not df.empty:
            lo = (datetime.strptime(d0, "%Y-%m-%d") - timedelta(days=90)).strftime("%Y-%m-%d")
            sold = bought = 0.0
            sellers = set()
            for _, r in df.iterrows():
                dt = str(r.get("Start Date"))[:10]
                if not (lo <= dt < d0):
                    continue
                txt = str(r.get("Text") or "").lower()
                if txt.startswith("sale"):
                    sold += float(r.get("Value") or 0)
                    sellers.add(r.get("Insider"))
                elif txt.startswith("purchase"):
                    bought += float(r.get("Value") or 0)
            heavy = sold / mcap >= 0.0008 or len(sellers) >= 3
            v = (1 if bought >= 100_000 else -1 if heavy else 0) * (1 if long_ else -1)
            out["insider"] = (v, f"90d before entry: sold ${sold/1e6:.1f}M ({len(sellers)} sellers), bought ${bought/1e6:.2f}M")
    except Exception:
        pass
    # earnings scheduled within 10 days after entry (known at entry)
    try:
        import yfinance as yf
        ed = yf.Ticker(tk).get_earnings_dates(limit=12)
        if ed is not None and not ed.empty:
            e0 = datetime.strptime(d0, "%Y-%m-%d")
            soon = [x.tz_localize(None) if x.tzinfo else x for x in ed.index]
            soon = [x for x in soon if e0 <= x <= e0 + timedelta(days=10)]
            out["earnings"] = (-1 if soon else 0, f"earnings {soon[0]:%b %d} inside the window" if soon else "no earnings in 10d")
    except Exception:
        pass
    # market regime at entry
    try:
        spx = _hist("^GSPC", start, d0)
        vix = _hist("^VIX", (datetime.strptime(d0, "%Y-%m-%d") - timedelta(days=10)).strftime("%Y-%m-%d"), d0)
        if spx is not None and len(spx) >= 200:
            above = float(spx["Close"].iloc[-1]) > float(spx["Close"].tail(200).mean())
            vx = float(vix["Close"].iloc[-1]) if vix is not None and len(vix) else None
            v = (1 if above and (vx or 0) < 22 else -1 if (not above) or (vx or 0) >= 28 else 0) * (1 if long_ else -1)
            out["market"] = (v, f"S&P {'above' if above else 'below'} 200-day" + (f", VIX {vx:.0f}" if vx else ""))
    except Exception:
        pass
    # debate + snapshot-only checks
    try:
        import debate_cache
        ta = debate_cache.get(tk, d0) or {}
    except Exception:
        ta = {}
    rating = (snap or {}).get("debate_rating") or ta.get("rating")
    if rating:
        r = str(rating).upper()
        v = 1 if r in ("BUY", "OVERWEIGHT") else -1 if r in ("SELL", "UNDERWEIGHT") else 0
        out["debate"] = (v * (1 if long_ else -1), f"debate rated {rating}")
    if snap:
        of = snap.get("options_read") or {}
        if of.get("put_call_ratio") is not None:
            pcr = float(of["put_call_ratio"])
            v = (-1 if pcr >= 3 else 1 if pcr <= 0.7 else 0) * (1 if long_ else -1)
            out["options"] = (v, f"put/call {pcr}")
        ev = snap.get("catalysts") or {}
        bad = [x for x in ev.get("recent", []) if x.get("impact") == ("bearish" if long_ else "bullish")
               and (x.get("magnitude") or 0) >= 2]
        good = [x for x in ev.get("recent", []) if x.get("impact") == ("bullish" if long_ else "bearish")
                and (x.get("magnitude") or 0) >= 2]
        if bad or good:
            out["events"] = (-1 if bad else 1, (bad or good)[0].get("event", ""))
        # 2026-10-03 (MSTR/NEO/CAAP): two checks that were invisible to the post-mortem
        if snap.get("debate_dissent"):
            out["debate_dissent"] = (-1, "split debate: " + "; ".join(snap["debate_dissent"]))
        if snap.get("confirmed") is not None:
            out["first_sighting"] = (0 if snap["confirmed"] else -1,
                                     "confirmed on a repeat scan" if snap["confirmed"] else "traded on its FIRST sighting (confirm gate bypassed)")
        fc = snap.get("fact_check") or {}
        if fc.get("checked"):
            out["fact_check"] = (-1 if fc.get("wrong") else 1, f"{len(fc.get('wrong') or [])} wrong numbers in the debate")
    return out, facts


# ---------------------------------------------------------- what happened ---

def _outcome(t: dict, facts: dict) -> dict:
    tk = t["ticker"]
    d0, d1 = t["entry_date"][:10], (t.get("exit_date") or t["entry_date"])[:10]
    long_ = (t.get("direction") or "LONG") == "LONG"
    s = 1 if long_ else -1
    px, ex = float(t["entry_price"]), float(t["exit_price"])
    ret = s * (ex / px - 1) * 100
    risk = abs(px - float(t["stop"])) if t.get("stop") else None
    o = {"return_pct": round(ret, 2), "r_multiple": round(s * (ex - px) / risk, 2) if risk else None,
         "win": ret > 0, "close_reason": t.get("close_reason") or "manual/other"}
    try:
        end = (datetime.strptime(d1, "%Y-%m-%d") + timedelta(days=16)).strftime("%Y-%m-%d")
        h = _hist(tk, d0, end)
        spx = _hist("^GSPC", (datetime.strptime(d0, "%Y-%m-%d") - timedelta(days=5)).strftime("%Y-%m-%d"),
                    (datetime.strptime(d1, "%Y-%m-%d") + timedelta(days=2)).strftime("%Y-%m-%d"))
        if h is not None and len(h):
            during = h[(h.index >= d0) & (h.index <= d1 + " 23:59")]
            after = h[h.index > d1 + " 23:59"].head(10)
            o["days_held"] = max(0, len(during) - 1)
            if len(during):
                o["best_pct"] = round(s * ((during["High"].max() if long_ else during["Low"].min()) / px - 1) * 100, 2)
                o["worst_pct"] = round(s * ((during["Low"].min() if long_ else during["High"].max()) / px - 1) * 100, 2)
                prevc = during["Close"].shift()
                gaps = ((during["Open"] - prevc).abs() / (facts.get("atr") or 1)).dropna()
                o["max_gap_atr"] = round(float(gaps.max()), 1) if len(gaps) else 0.0
            if len(after) and t.get("target_1"):
                tgt = float(t["target_1"])
                reached = (after["High"] >= tgt).any() if long_ else (after["Low"] <= tgt).any()
                o["target_hit_after_exit"] = bool(reached)
                o["after_exit_pct"] = round(s * (float(after["Close"].iloc[-1]) / ex - 1) * 100, 2)
        if spx is not None and len(spx) >= 2:
            a = spx[spx.index < d0]
            b = spx[spx.index <= d1 + " 23:59"]
            if len(a) and len(b):
                o["spx_pct"] = round((float(b["Close"].iloc[-1]) / float(a["Close"].iloc[-1]) - 1) * 100, 2)
    except Exception as e:
        o["data_note"] = f"price history incomplete ({e!r:.60})"
    return o


def _verdict(checks: dict, o: dict) -> tuple[str, str]:
    warned = [k for k, (v, _) in checks.items() if v < 0]
    if o["win"]:
        return ("lucky_win", f"won even though {', '.join(warned)} warned") if warned else \
               ("clean_win", "the checks that supported it were right")
    if warned:
        return "missed_warning", f"{', '.join(warned)} warned and the trade was taken anyway"
    if o.get("close_reason") == "stop" and o.get("target_hit_after_exit"):
        return "stop_too_tight", "stopped out, then price reached the target within 10 days — right idea, stop too close"
    if (o.get("max_gap_atr") or 0) >= 2.0:
        return "event_gap", f"a {o['max_gap_atr']}× ATR gap during the trade blew through the plan"
    if (o.get("spx_pct") or 0) <= -2.0:
        return "market_drop", f"the whole market fell {o['spx_pct']}% over the trade"
    return "no_warning", "no check warned — the setup simply failed; nothing in the data flagged it"


# -------------------------------------------------------------- learning ---

def scorecard(pms: list[dict]) -> dict:
    sc = {k: {"warned": 0, "warned_lost": 0, "supported": 0, "supported_won": 0} for k in CHECKS}
    for p in pms:
        for k, (v, _) in (p.get("checks") or {}).items():
            if k not in sc:
                continue
            if v < 0:
                sc[k]["warned"] += 1
                sc[k]["warned_lost"] += 0 if p["outcome"]["win"] else 1
            elif v > 0:
                sc[k]["supported"] += 1
                sc[k]["supported_won"] += 1 if p["outcome"]["win"] else 0
    for k, s in sc.items():
        s["warn_accuracy"] = round(s["warned_lost"] / s["warned"] * 100) if s["warned"] else None
        s["support_accuracy"] = round(s["supported_won"] / s["supported"] * 100) if s["supported"] else None
    return sc


def _learn(pms: list[dict], sc: dict) -> list[dict]:
    """Promote checks whose warnings have proven reliable into enforced rules,
    each backed by a regression case built from a real losing trade."""
    rules = _load(RULES_FILE, [])
    have = {r["check"] for r in rules}
    cases = _load(CASES_FILE, [])
    new = []
    for k, s in sc.items():
        if k in have or s["warned"] < RULE_MIN_CASES:
            continue
        rate = s["warned_lost"] / s["warned"]
        if rate >= RULE_MIN_LOSS_RATE:
            cap = 5 if (rate >= 0.8 and s["warned"] >= 8) else 7
            rule = {"check": k, "cap": cap, "evidence": f"{s['warned_lost']}/{s['warned']} trades lost when {k} warned",
                    "created": datetime.now().isoformat(timespec="minutes")}
            rules.append(rule)
            new.append(rule)
            ex = next((p for p in pms if not p["outcome"]["win"] and (p["checks"].get(k) or [0])[0] < 0), None)
            if ex:
                cases.append({"name": f"learned: {k} warning ({ex['ticker']} {ex['entry_date'][:10]} lost "
                                      f"{ex['outcome']['return_pct']}%)",
                              "check": k, "cap": cap, "evidence": ex["checks"][k][1]})
    if new:
        _save(RULES_FILE, rules)
        _save(CASES_FILE, cases)
    return new


def card_warnings(c: dict) -> dict:
    """The same checks, read from a NEW card — used by signal_audit to
    enforce learned rules. Returns {check: why} for every check that warns."""
    w = {}
    sig = c.get("signal")
    t, m = (c.get("trend") or {}), (c.get("momentum") or {})
    if sig == "LONG" and str(t.get("label", "")).lower().startswith("down"):
        w["trend"] = t.get("detail", "downtrend")
    import re
    mm = re.search(r"RSI[^0-9]{0,20}([\d.]+)", str(m.get("detail", "")) + " " + str(c.get("reason", "")))
    if mm and sig == "LONG" and float(mm.group(1)) >= 72:
        w["momentum"] = f"RSI {mm.group(1)}"
    for s in c.get("lineage") or []:
        if s.get("stage") == "insider_events" and "chasing" in str(s.get("detail", "")).lower():
            w["chase"] = "chasing a big move"
    if sig == "LONG" and ((c.get("insider_read") or {}).get("vote") or 0) <= -0.4:
        w["insider"] = (c.get("insider_read") or {}).get("why", "insider selling")
    for f in c.get("risk_flags") or []:
        if "earning" in str(f).lower():
            w["earnings"] = f
    rp = c.get("risk_plan") or {}
    if rp.get("regime") == "risk_off" and sig == "LONG":
        w["market"] = "market risk-off"
    ta = c.get("ta") or {}
    if isinstance(ta, dict) and ta.get("agree") is False:
        w["debate"] = f"debate rated {ta.get('rating')}"
    of = c.get("options_read") or (c.get("intel") or {}).get("options_flow") or {}
    try:
        if sig == "LONG" and float(of.get("put_call_ratio") or 0) >= 3:
            w["options"] = f"put/call {of.get('put_call_ratio')}"
    except Exception:
        pass
    ev = c.get("catalysts") or {}
    if sig == "LONG" and any(x.get("impact") == "bearish" and (x.get("magnitude") or 0) >= 2 for x in ev.get("recent", [])):
        w["events"] = "bearish company news"
    if (c.get("fact_check") or {}).get("wrong"):
        w["fact_check"] = "debate cited wrong numbers"
    if isinstance(ta, dict) and ta.get("dissent"):
        w["debate_dissent"] = "split debate: " + "; ".join(ta["dissent"])
    if (c.get("confirm") or {}).get("confirmed") is False:
        w["first_sighting"] = "first sighting, not yet confirmed"
    try:
        px, stop = float(c.get("price")), float(c.get("stop"))
        ser = [x for x in (c.get("series") or []) if isinstance(x, (int, float))]
        if len(ser) >= 16:
            mv = sorted(abs(ser[i] / ser[i - 1] - 1) for i in range(len(ser) - 14, len(ser)))
            atr = px * mv[len(mv) // 2] * 1.4          # ≈ ATR from typical daily move
            if atr and abs(px - stop) / atr < 1.0:
                w["stop_room"] = f"stop {abs(px - stop) / atr:.1f}× ATR away"
    except Exception:
        pass
    return w


def synthetic_card(check: str) -> dict:
    """Card fields that make `check` warn — used by the start-up self-test to
    prove each learned rule is actually enforced."""
    return {
        "trend": {"trend": {"label": "Downtrend", "detail": "below 50-day"}},
        "momentum": {"momentum": {"label": "Overbought", "detail": "RSI 78"}},
        "chase": {"lineage": [{"stage": "insider_events", "detail": "chasing — last day +9%"}]},
        "insider": {"insider_read": {"vote": -0.8, "why": "heavy selling"}},
        "earnings": {"risk_flags": ["Earnings in 3 days"]},
        "market": {"risk_plan": {"regime": "risk_off"}},
        "debate": {"ta": {"agree": False, "rating": "Sell"}},
        "options": {"options_read": {"put_call_ratio": 5, "put_volume": 2000}},
        "events": {"catalysts": {"recent": [{"impact": "bearish", "magnitude": 2}]}},
        "fact_check": {"ta": {"final_trade_decision": "RSI 90"}, "chart": {"rsi": {"Daily": 50}}},
        "debate_dissent": {"ta": {"agree": True, "rating": "Overweight", "dissent": ["a sub-agent's final proposal was HOLD"]}},
        "first_sighting": {"confirm": {"confirmed": False}},
        "stop_room": {"series": [10 * (1 + 0.03 * ((-1) ** i)) for i in range(30)], "stop": 9.9},
    }.get(check, {})


def learned_rules() -> list[dict]:
    return _load(RULES_FILE, [])


# ------------------------------------------------------------------ run ---

def analyze(t: dict) -> dict:
    snap = _load(SNAP_FILE, {}).get(t["id"])
    checks, facts = _entry_checks(t, snap)
    o = _outcome(t, facts)
    kind, why = _verdict(checks, o)
    right = [k for k, (v, _) in checks.items() if (v < 0 and not o["win"]) or (v > 0 and o["win"])]
    wrong = [k for k, (v, _) in checks.items() if (v < 0 and o["win"]) or (v > 0 and not o["win"])]
    return {"id": t["id"], "ticker": t["ticker"], "direction": t.get("direction") or "LONG",
            "entry_date": t["entry_date"], "exit_date": t.get("exit_date"), "entry": t["entry_price"],
            "exit": t["exit_price"], "stop": t.get("stop"), "target_1": t.get("target_1"),
            "conviction": _conv(t), "had_snapshot": bool(snap),
            "checks": {k: [v, w] for k, (v, w) in checks.items()}, "outcome": o,
            "verdict": kind, "why": why, "checks_right": right, "checks_wrong": wrong,
            "at": datetime.now().isoformat(timespec="minutes")}


def _conv(t: dict):
    import re
    m = re.search(r"conviction (\d+)/10", t.get("source") or "")
    return int(m.group(1)) if m else None


def run(new_only: bool = True, notify: bool = True) -> dict:
    import paper_trades as pt
    pms = _load(PM_FILE, [])
    done = {p["id"] for p in pms}
    trades = [t for t in pt.list_trades() if t.get("status") == "closed" and t.get("exit_price")
              and t.get("entry_price") and (not new_only or t["id"] not in done)]
    fresh = []
    for t in trades:
        try:
            p = analyze(t)
        except Exception as e:
            print(f"[post_mortem] {t.get('ticker')} failed: {e!r}")
            continue
        pms = [x for x in pms if x["id"] != p["id"]] + [p]
        fresh.append(p)
    _save(PM_FILE, pms)
    sc = scorecard(pms)
    new_rules = _learn(pms, sc)
    if notify and fresh:
        _notify(fresh, new_rules)
    return {"analyzed": len(fresh), "total": len(pms), "scorecard": sc, "new_rules": new_rules,
            "rules": learned_rules()}


def _fmt(p: dict) -> str:
    o = p["outcome"]
    head = (f"{'✅' if o['win'] else '❌'} POST-MORTEM {p['ticker']} {p['direction']} "
            f"{o['return_pct']:+.1f}%" + (f" ({o['r_multiple']:+.2f}R)" if o.get("r_multiple") is not None else "")
            + f" · {o.get('days_held', '?')}d · closed: {o['close_reason']}")
    lines = [head, f"Why: {p['why']}"]
    if o.get("best_pct") is not None:
        lines.append(f"During the trade: best {o['best_pct']:+.1f}%, worst {o['worst_pct']:+.1f}%"
                     + (f" · S&P {o['spx_pct']:+.1f}%" if o.get("spx_pct") is not None else ""))
    if o.get("after_exit_pct") is not None:
        lines.append(f"10 days after exit: {o['after_exit_pct']:+.1f}%"
                     + (" — hit the target after we got out" if o.get("target_hit_after_exit") else ""))
    for k, (v, w) in p["checks"].items():
        mark = "✅" if k in p["checks_right"] else "❌" if k in p["checks_wrong"] else "•"
        lines.append(f"{mark} {k} {'+' if v > 0 else '−' if v < 0 else '0'} — {w}")
    return "\n".join(lines)


def _notify(fresh: list[dict], new_rules: list[dict]) -> None:
    try:
        import telegram_bridge
        for p in fresh[-5:]:
            telegram_bridge.send("paper", _fmt(p))
        for r in new_rules:
            telegram_bridge.send("paper", f"🧠 XANTHUM learned a rule: when '{r['check']}' warns, cap conviction at "
                                           f"{r['cap']}/10 ({r['evidence']}). Now enforced on every new signal and "
                                           f"checked by the start-up safety test.")
    except Exception:
        pass


if __name__ == "__main__":
    import sys
    r = run(new_only="--all" not in sys.argv, notify="--quiet" not in sys.argv)
    print(json.dumps({k: r[k] for k in ("analyzed", "total", "new_rules", "rules")}, indent=1, default=str))
    for k, s in r["scorecard"].items():
        print(f"  {k:11s} warned {s['warned']:3d} (→ lost {s['warn_accuracy']}%) · supported {s['supported']:3d} "
              f"(→ won {s['support_accuracy']}%)")
