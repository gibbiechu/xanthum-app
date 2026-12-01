"""Swing → LONG-TERM TRANSITION (owner 2026-10-19: "when a swing trade drops a lot, like hitting the emergency stop, maybe
move it to long term if there's enough evidence — analyst rating etc. — and label why. No fixed rules, the market is crazy").

When a LONG paper trade is about to be closed by its STOP at a loss, XANTHUM first weighs the evidence instead of
selling automatically. If the evidence for "the business is fine, the price just got hit" clearly beats the evidence for
"something is breaking", the trade is kept and re-labelled 🔁 LONG-TERM TRANSITION (horizon LONG, wider stop, ~60-session
review window). Otherwise it is sold at the stop as before. Every decision — moved or not — is logged with its reasons and
graded later against "what selling at the stop would have given", so the idea proves itself or gets switched off.

Price evidence is TESTED (research/stop_transition_20261019.py, 976 largest US stocks, 2016→2026): after a tested swing
entry (shock / leader dip / power) fell −10%, holding 60 more sessions returned +12.2% on average (median +6.2%, 61% up)
vs a random stock +4.5% (OOS edge +7.65 ±4.23). Strongest when the whole market fell too (+14.9%, 67% up) and when the
stock was still above its 200-day while the market fell (+21.7% OOS, 69% up). BUT ~18% of these went on to lose another
15%+, and this is the case MOST flattered by survivor bias (the list is today's survivors — stocks that kept falling and
shrank out of it are missing). Treat the size of the edge as optimistic.
Analyst / story / trap / insider evidence is NOT back-testable (no history) — it is weighed by judgement and graded live.

TRANSITION=0 off · TRANSITION_MIN_SCORE (default 2.5) · TRANSITION_EXTRA_STOP (default 0.15 = new stop 15% under today's
price) · TRANSITION_DAYS (default 90 calendar ≈ 60 sessions) · TRANSITION_MAX_LOSS (default 0.30: a trade already down more
than this is not rescued)."""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

LOG = Path(__file__).resolve().parent / "transition_log.json"
_lock = threading.Lock()

BASE_RATE = ("tested 2016→2026: after a tested swing entry fell −10%, holding 60 more sessions made +12% on average "
             "(median +6%, 61% up) vs +4.5% for a random stock — but ~1 in 5 fell another 15%+, and survivor bias flatters this")


def _j(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return d


def _index_for(tk: str) -> str:
    tk = tk.upper()
    return "^KLSE" if tk.endswith(".KL") else "^HSI" if tk.endswith(".HK") else "SPY"


def _price_evidence(tk: str, entry_date: str) -> tuple[list, list, float, dict]:
    """Trend + market-wide-drop evidence from daily bars (the tested part)."""
    import yfinance as yf
    fo, ag, sc, facts = [], [], 0.0, {}
    try:
        h = yf.Ticker(tk).history(period="1y", auto_adjust=True)["Close"].dropna()
        ix = yf.Ticker(_index_for(tk)).history(period="3mo", auto_adjust=True)["Close"].dropna()
    except Exception:
        return fo, ag, sc, facts
    if len(h) >= 200:
        px, s50, s200 = float(h.iloc[-1]), float(h.tail(50).mean()), float(h.tail(200).mean())
        facts.update(above200=px > s200, trend=s50 > s200)
        if px > s200:
            fo.append(f"still above its 200-day average ({px:.2f} vs {s200:.2f}) — the long trend isn't broken"); sc += 0.5
        else:
            ag.append(f"below its 200-day average ({px:.2f} vs {s200:.2f})"); sc -= 0.5
        if s50 > s200:
            fo.append("50-day average still above the 200-day (uptrend structure intact)"); sc += 0.5
    try:
        d0 = str(entry_date)[:10]
        ixs = ix[ix.index.strftime("%Y-%m-%d") >= d0]
        if len(ixs) >= 1:
            mk = float(ix.iloc[-1] / ixs.iloc[0] - 1)
            facts["market_since_entry"] = round(mk * 100, 1)
            name = {"SPY": "the S&P 500", "^KLSE": "the KLCI", "^HSI": "the Hang Seng"}[_index_for(tk)]
            if mk <= -0.04:
                fo.append(f"the whole market fell too ({name} {mk*100:+.1f}% since entry) — tested: these recovered best "
                          f"(+15% avg over 60 sessions, 67% up)"); sc += 1.5
            elif mk >= 0:
                ag.append(f"{name} is {mk*100:+.1f}% since entry — this drop is the stock's own problem"); sc -= 0.5
    except Exception:
        pass
    return fo, ag, sc, facts


def _analyst_evidence(tk: str, price: float) -> tuple[list, list, float, dict]:
    fo, ag, sc, facts = [], [], 0.0, {}
    try:
        import analyst_view
        r = analyst_view.rating(tk) or {}
    except Exception:
        r = {}
    if not r:
        return fo, ag, sc, facts
    rt = str(r.get("rating") or "").lower()
    pb, n = r.get("buy_pct"), r.get("n")
    avg, hi = r.get("target_avg") or r.get("avg_target"), r.get("target_high") or r.get("high_target")
    facts.update(rating=r.get("rating"), pct_buy=pb, n=n, target_avg=avg)
    if ("buy" in rt or (pb is not None and pb >= 60)) and (n or 0) >= 5:
        fo.append(f"analysts still rate it {r.get('rating') or 'BUY'}"
                  + (f" ({pb:.0f}% buy of {n})" if pb is not None and n else "")); sc += 1.0
    elif "sell" in rt or "under" in rt:
        ag.append(f"analysts rate it {r.get('rating')}"); sc -= 1.0
    try:
        if avg and price:
            up = float(avg) / price - 1
            facts["target_upside"] = round(up * 100, 1)
            if up >= 0.20:
                fo.append(f"average Street target {float(avg):.2f} is {up*100:.0f}% above today's price"); sc += 1.0
            elif up < 0:
                ag.append(f"price is already above the average Street target {float(avg):.2f}"); sc -= 0.5
        if hi and price and price > float(hi):
            ag.append(f"price is above even the highest Street target {float(hi):.2f}"); sc -= 0.5
    except Exception:
        pass
    for ch in (r.get("changes") or [])[:5]:
        txt = json.dumps(ch).lower()
        if "downgrade" in txt or "下调" in txt:
            ag.append(f"recent analyst downgrade ({ch.get('institution') or ch.get('firm') or 'broker'})"); sc -= 1.0
            break
    return fo, ag, sc, facts


def _story_evidence(tk: str) -> tuple[list, list, float, dict]:
    fo, ag, sc, facts = [], [], 0.0, {}
    try:
        import catalyst_chain
        c = catalyst_chain.analyze(tk) or {}
        cc = c.get("conclusion") or {}
        v, dr = cc.get("verdict"), cc.get("direction")
        facts["story"] = f"{v} {dr}" if v else None
        if v == "STORY UNFOLDING" and dr == "UP":
            fo.append(f"catalyst chain: STORY UNFOLDING ▲ — {str(cc.get('why') or '')[:140]}"); sc += 1.0
        elif v == "FADING" or dr == "DOWN":
            ag.append(f"catalyst chain: {v} {dr or ''} — {str(cc.get('why') or '')[:140]}"); sc -= 1.5
    except Exception:
        pass
    return fo, ag, sc, facts


def _trap_evidence(tk: str) -> tuple[list, list, float, dict]:
    fo, ag, sc, facts = [], [], 0.0, {}
    try:
        import peer_bear
        f = peer_bear.fundamentals(tk)
        why = peer_bear.trap_check(f)
        facts["trap"] = why
        if why:
            ag.append("business is weakening: " + "; ".join(why)); sc -= 2.0
        elif f.get("rev_yoy") is not None and f["rev_yoy"] > 10:
            fo.append(f"revenue still growing {f['rev_yoy']:+.1f}% YoY — the business isn't the problem"); sc += 0.5
    except Exception:
        pass
    return fo, ag, sc, facts


def _insider_evidence(tk: str) -> tuple[list, list, float, dict]:
    fo, ag, sc, facts = [], [], 0.0, {}
    if tk.upper().endswith((".KL", ".HK")):
        return fo, ag, sc, facts
    try:
        import sec_insider
        s = sec_insider.summary(tk, 60) or {}
        unplanned = float(s.get("sell_value") or 0) - float(s.get("planned_sell_value") or 0)
        if s.get("buy_value", 0) >= 100_000:
            fo.append(f"insiders BOUGHT ${s['buy_value']/1e6:.2f}M on the open market in 60 days"); sc += 1.0
        if unplanned >= 5_000_000:
            ag.append(f"insiders sold ${unplanned/1e6:.1f}M outside 10b5-1 plans in 60 days"); sc -= 1.0
        facts["insider_unplanned_sell"] = round(unplanned)
    except Exception:
        pass
    return fo, ag, sc, facts


def evaluate(t: dict, price: float, timeout: float = 25.0) -> dict:
    tk = t["ticker"].upper()
    entry = float(t["entry_price"])
    loss = price / entry - 1
    out = {"ticker": tk, "price": round(float(price), 4), "loss_pct": round(loss * 100, 1), "for": [], "against": [],
           "score": 0.0, "facts": {}, "move": False}
    parts = [lambda: _price_evidence(tk, t.get("entry_date", "")), lambda: _analyst_evidence(tk, price),
             lambda: _story_evidence(tk), lambda: _trap_evidence(tk), lambda: _insider_evidence(tk)]
    ex = ThreadPoolExecutor(max_workers=5)
    futs = [ex.submit(p) for p in parts]
    end = time.time() + timeout
    for f in futs:
        try:
            fo, ag, sc, facts = f.result(timeout=max(0.5, end - time.time()))
            out["for"] += fo; out["against"] += ag; out["score"] += sc; out["facts"].update(facts)
        except Exception:
            pass
    ex.shutdown(wait=False)
    if any(k in (t.get("setup") or t.get("strategy_id") or "") for k in ("shock", "dip", "power", "zone", "breakout", "edge")):
        out["for"].append("it came from a tested swing setup (the kind the base rate below measures)"); out["score"] += 0.5
    out["score"] = round(out["score"], 2)
    need = float(os.environ.get("TRANSITION_MIN_SCORE", "2.5"))
    hard_trap = bool(out["facts"].get("trap"))
    out["move"] = out["score"] >= need and len(out["for"]) >= 3 and not hard_trap
    out["need"] = need
    out["why"] = (("MOVED TO LONG-TERM — " if out["move"] else "SOLD AT STOP — ")
                  + f"evidence score {out['score']:+.1f} (needs {need:+.1f}"
                  + (", and a weakening business always means sell" if hard_trap else "") + ")")
    out["base_rate"] = BASE_RATE
    return out


def _log(rec: dict) -> None:
    with _lock:
        log = _j(LOG, [])
        log.append(rec)
        LOG.write_text(json.dumps(log[-2000:], indent=1, default=str))


def maybe_transition(t: dict, price: float) -> bool:
    """Called by paper_trades.check_auto_close right before a LONG stop-loss close. Mutates t and returns True when the
    trade is kept as a long-term transition; False → close at the stop as usual."""
    if os.environ.get("TRANSITION", "1") == "0":
        return False
    try:
        if t.get("transition") or t.get("direction", "LONG") != "LONG" or t.get("horizon") == "LONG":
            return False
        if str(t.get("strategy_id") or "").startswith(("grok:",)):
            return False
        entry = float(t["entry_price"])
        loss = price / entry - 1
        if loss >= -0.03 or loss <= -float(os.environ.get("TRANSITION_MAX_LOSS", "0.30")):
            return False                      # not a real loss (breakeven/trail stop) or already a disaster
        if t.get("transition_checked") == datetime.now().strftime("%Y-%m-%d"):
            return False                      # already weighed today and sold → caller closes
        ev = evaluate(t, price)
    except Exception as e:
        print(f"[transition] {t.get('ticker')}: {e!r}")
        return False
    now = datetime.now()
    rec = {"id": t.get("id"), "ticker": t["ticker"], "at": now.isoformat(timespec="minutes"),
           "entry": t.get("entry_price"), "stop_price": ev["price"], "loss_pct": ev["loss_pct"], "score": ev["score"],
           "moved": ev["move"], "for": ev["for"], "against": ev["against"], "facts": ev["facts"],
           "setup": t.get("setup") or t.get("strategy_id") or t.get("source", "")[:60]}
    _log(rec)
    t["transition_checked"] = now.strftime("%Y-%m-%d")
    if not ev["move"]:
        t["transition_declined"] = {"at": rec["at"], "score": ev["score"], "against": ev["against"][:4], "for": ev["for"][:4]}
        return False
    new_stop = round(price * (1 - float(os.environ.get("TRANSITION_EXTRA_STOP", "0.15"))), 4)
    days = int(os.environ.get("TRANSITION_DAYS", "90"))
    t["transition"] = {"at": rec["at"], "from_horizon": t.get("horizon") or "SHORT", "old_stop": t.get("stop"),
                       "price_at_switch": ev["price"], "loss_at_switch": ev["loss_pct"], "score": ev["score"],
                       "for": ev["for"], "against": ev["against"], "base_rate": BASE_RATE,
                       "review_by": (now + timedelta(days=days)).strftime("%Y-%m-%d"),
                       "label": "🔁 LONG-TERM TRANSITION"}
    t["horizon"] = "LONG"
    t["stop"] = new_stop
    t.pop("sell_by", None)
    t["target_2"] = t.get("target_2") or t.get("target_1")
    t["exit_rule"] = f"long-term transition · stop {new_stop} (15% under the switch price) · review by {t['transition']['review_by']}"
    print(f"[transition] {t['ticker']} moved to long-term at {ev['price']} (score {ev['score']})")
    return True


def review_due(t: dict) -> bool:
    tr = t.get("transition") or {}
    return bool(tr.get("review_by")) and tr["review_by"] <= datetime.now().strftime("%Y-%m-%d")


def record() -> dict:
    """How transitions did vs simply selling at the stop (paper book of this terminal)."""
    import paper_trades
    rows = [t for t in paper_trades._load() if t.get("transition")]
    closed = [t for t in rows if t.get("status") == "closed" and t.get("exit_price")]
    helped = [float(t["exit_price"]) / float(t["transition"]["price_at_switch"]) - 1 for t in closed]
    log = _j(LOG, [])
    return {"moved_total": len(rows), "open": len(rows) - len(closed), "closed": len(closed),
            "avg_vs_selling_at_stop_pct": round(100 * sum(helped) / len(helped), 2) if helped else None,
            "helped": sum(h > 0 for h in helped), "hurt": sum(h <= 0 for h in helped),
            "weighed": len(log), "declined": sum(not r.get("moved") for r in log),
            "note": "needs ~20 closed transitions before judging; " + BASE_RATE}


if __name__ == "__main__":
    import sys
    tk = (sys.argv[1] if len(sys.argv) > 1 else "MDB").upper()
    import yfinance as yf
    px = float(yf.Ticker(tk).history(period="5d")["Close"].dropna().iloc[-1])
    fake = {"ticker": tk, "entry_price": px / 0.88, "entry_date": (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d"),
            "setup": "shock"}
    print(json.dumps(evaluate(fake, px), indent=1, default=str))
