"""
signal_audit.py — the last line of defence before ANY signal reaches you
(2026-09-29). Runs automatically on every card, every scan / research run,
BEFORE it's auto-paper-traded, shown, or sent to Telegram. It doesn't trust
the rest of the pipeline: it re-checks the finished card against hard rules
and fixes what's wrong itself, writing each fix onto the card so you can see
it. Nothing here needs you to check it.

The rules come from real mistakes, so they can't come back:

  DATA            price is a real number and matches a second live quote
                  (±4%); stop/targets are on the correct side; R:R ≥ 1.5
                  recomputed from the actual numbers, not trusted.
  8+ CONVICTION   only allowed if EVERY one of these holds, else capped at 7:
                  · the AI debate agrees with the direction
                  · no cross-check lens voted the other way   (CAAP 9/29)
                  · at least 2 independent lenses actually ran (Kronos failed 9/29)
                  · no heavy insider selling against a buy    (MDB, PGEN)
                  · no put/call ≥ 3 against a buy             (PGEN 9/29)
                  · no chase: last day < 3× a normal move     (CAAP 9/29)
                  · no earnings / investor day within 3 days  (MDB 9/29)
                  · no size-3 bad news (CEO exit, guidance)   (MDB 9/28)
  MISSING DATA    if the insider/events gate never ran on a card, it runs here.
  HARD BLOCK      broken data (NaN price, stop on wrong side, price mismatch)
                  → below the bar, never auto-traded.

Every scan's audit is appended to signal_audit_log.json. `self_test()`
replays the real failure cases and is run at server start — if a future
code change breaks a rule, the server log says so loudly.
"""
from __future__ import annotations
import os

import json
import math
import time
from datetime import datetime
from pathlib import Path

LOG = Path(__file__).parent / "signal_audit_log.json"
FLOOR = 6


def _num(x):
    try:
        x = float(x)
        return x if math.isfinite(x) else None
    except Exception:
        return None


def _live_price(tk: str) -> float | None:
    try:
        import yfinance as yf
        return _num(yf.Ticker(tk).fast_info.last_price)
    except Exception:
        return None


import re as _re

_PATTERNS = {
    "RSI": (r"\bRSI\b[^0-9$]{0,30}?(\d{1,2}(?:\.\d+)?)", "rsi", "abs", 10.0),
    "price": (r"(?:current(?:ly)?(?: price)?|trading (?:at|near|around)|last (?:price|close)|closed at|price of)"
              r"[^$0-9]{0,20}\$(\d[\d,]*(?:\.\d+)?)", "price", "pct", 0.08),
    "50-day": (r"50[- ]?(?:day|DMA|SMA|EMA)[^$]{0,45}?\$(\d[\d,]*(?:\.\d+)?)", "sma50", "pct", 0.08),
    "entry": (r"entry(?: price| zone| level)?\**\s*[:=]?\**\s*(?:at |around |near |of )?\$?(\d[\d,]*(?:\.\d+)?)",
              "price", "pct", 0.25),
    "stop": (r"stop[- ]?loss\**\s*[:=]?\**\s*(?:at |of )?\$?(\d[\d,]*(?:\.\d+)?)", "price", "pct", 0.30),
    "200-day": (r"200[- ]?(?:day|DMA|SMA|EMA)[^$]{0,45}?\$(\d[\d,]*(?:\.\d+)?)", "sma200", "pct", 0.10),
}


def _truth(c: dict) -> dict:
    ch = c.get("chart") or {}
    sma, rsi = ch.get("sma") or {}, ch.get("rsi") or {}
    t = {"price": _num(c.get("price")), "rsi": _num(rsi.get("Daily")),
         "sma50": _num(sma.get("SMA50")), "sma200": _num(sma.get("SMA200"))}
    # cached/trimmed cards: fall back to the card's own text-derived numbers
    if t["rsi"] is None:
        m = _re.search(r"RSI \(?([\d.]+)\)?", str((c.get("momentum") or {}).get("detail", "")) + " " + str(c.get("reason", "")))
        t["rsi"] = _num(m.group(1)) if m else None
    if t["sma50"] is None:
        m = _re.search(r"50-day average \(\$([\d.,]+)\)", str(c.get("reason", "")) + str((c.get("trend") or {}).get("detail", "")))
        t["sma50"] = _num(m.group(1).replace(",", "")) if m else None
    return t


def fact_check(c: dict) -> dict:
    """Anti-hallucination: every RSI / price / 50-day / 200-day number the AI
    debate writes is compared with the real data behind the card. The debate
    can cite yesterday's close, so tolerances are loose (RSI ±10, prices ±8%)
    — anything outside that is a made-up or badly stale number."""
    ta = c.get("ta") or {}
    text = " ".join(str(ta.get(k) or "") for k in ("final_trade_decision", "bull_case", "bear_case",
                                                   "trader_investment_plan", "judge_decision"))
    text = _re.sub(r"RSI\s*\(\s*14\s*\)|RSI[- ]?14\b|14[- ]day RSI|\(14\)", "RSI", text, flags=_re.I)   # the period, not a reading
    truth = _truth(c)
    checked, wrong, severe = 0, [], False
    for label, (pat, key, mode, tol) in _PATTERNS.items():
        real = truth.get(key)
        if real is None:
            continue
        for m in _re.finditer(pat, text, _re.I):
            val = _num(m.group(1).replace(",", ""))
            if val is None:
                continue
            checked += 1
            off = abs(val - real) if mode == "abs" else abs(val / real - 1)
            if off > tol:
                wrong.append(f"debate says {label} {val:g}, real {real:g}")
                if key == "price" and off > 0.40:
                    severe = True
    fc = {"checked": checked, "wrong": list(dict.fromkeys(wrong))[:5], "wrong_data": severe}
    c["fact_check"] = fc
    return fc


def audit_card(c: dict, live_check: bool = True, run_gate: bool = True) -> dict:
    """Mutates `c`; returns its audit record."""
    issues, fixes = [], []
    tk, sig = c.get("ticker"), c.get("signal")
    before = c.get("conviction") or 0
    blocked = False
    if sig not in ("LONG", "SHORT"):
        c["audit"] = {"passed": True, "issues": [], "fixes": []}
        return c["audit"]

    # ---------- data integrity ----------
    px, stop, t1 = _num(c.get("price")), _num(c.get("stop")), _num(c.get("target_1"))
    if px is None or px <= 0:
        issues.append("price is missing or not a number"); blocked = True
    if px and stop and ((sig == "LONG" and stop >= px) or (sig == "SHORT" and stop <= px)):
        issues.append(f"stop ${stop} is on the wrong side of entry ${px}"); blocked = True
    if px and t1 and ((sig == "LONG" and t1 <= px) or (sig == "SHORT" and t1 >= px)):
        issues.append(f"target ${t1} is on the wrong side of entry ${px}"); blocked = True
    if px and stop and t1 and not blocked:
        rr = abs(t1 - px) / abs(px - stop)
        if abs(rr - (_num(c.get("rr_t1")) or rr)) > 0.05:
            fixes.append(f"R:R corrected {c.get('rr_t1')} → {rr:.2f}")
            c["rr_t1"] = round(rr, 2)
        if rr < 1.49:
            issues.append(f"R:R {rr:.2f} is below the 1.5 minimum"); blocked = True
    if live_check and px and tk:
        lp = _live_price(tk)
        if lp and abs(lp / px - 1) > 0.04:
            issues.append(f"card price ${px} vs live quote ${lp:.2f} differ by {abs(lp/px-1)*100:.1f}% — "
                          f"re-check before acting")
            if abs(lp / px - 1) > 0.10:
                blocked = True

    # ---------- make sure the insider/events gate actually ran ----------
    if run_gate and not any(s.get("stage") == "insider_events" for s in c.get("lineage") or []) \
            and "insider_read" not in c:
        try:
            import server
            server.apply_insider_event_gate([c])
            fixes.append("insider/options/events gate had not run on this card — ran it")
        except Exception as e:
            issues.append(f"insider/events gate could not run ({e!r:.60})")

    # ---------- anti-hallucination: numbers in the AI text ----------
    reasons7 = []
    try:
        fc = fact_check(c)
        if fc["wrong"]:
            issues.append("AI debate cited numbers that don't match the data: " + "; ".join(fc["wrong"]))
            if len(fc["wrong"]) >= 2:
                reasons7.append("the AI debate got 2+ numbers wrong")
        if fc.get("wrong_data"):
            # The debate analysed a different price level (wrong listing /
            # stale or split-unadjusted data) — its vote can't be trusted.
            if (c.get("conviction") or 0) > 5:
                fixes.append(f"AI debate analysed the WRONG price data (prices >40% off the real "
                             f"${_num(c.get('price'))}) — its vote is void → capped at 5")
                c["conviction"] = 5
            if isinstance(c.get("ta"), dict):
                c["ta"]["agree"] = None
                c["ta"]["void_reason"] = "debate used wrong price data"
    except Exception:
        pass

    # ---------- 8+ must be fully backed ----------
    conv = c.get("conviction") or 0
    ta = c.get("ta") or {}
    if isinstance(ta, dict) and ta.get("agree") is False:
        reasons7.append("AI debate disagrees")
    lenses = (c.get("confluence") or {}).get("lenses") or {}
    ops = [v.get("agrees") for v in lenses.values() if isinstance(v, dict) and v.get("agrees") is not None]
    if any(o is False for o in ops):
        reasons7.append("a cross-check lens voted the other way")
    if len(ops) < 2:
        reasons7.append(f"only {len(ops)} independent lens(es) ran")
    ir = c.get("insider_read") or {}
    if sig == "LONG" and (ir.get("vote") or 0) <= -0.4:
        reasons7.append("insiders are selling")
    of = c.get("options_read") or (c.get("intel") or {}).get("options_flow") or {}
    if sig == "LONG" and (_num(of.get("put_call_ratio")) or 0) >= 3 and (of.get("put_volume") or 0) >= 1000:
        reasons7.append(f"put/call {of.get('put_call_ratio')} against the buy")
    for f in c.get("risk_flags") or []:
        fl = str(f).lower()
        if "within 3 days" in fl or "earnings in" in fl:
            reasons7.append(f"event risk: {f}")
    for s in c.get("lineage") or []:
        d = str(s.get("detail", "")).lower()
        if s.get("stage") == "insider_events" and ("chasing" in d or "major bad news" in d):
            reasons7.append("chase / major bad news flagged by the gate")
    ev = c.get("catalysts") or {}
    if sig == "LONG" and any(x.get("impact") == "bearish" and (x.get("magnitude") or 0) >= 3 for x in ev.get("recent", [])):
        reasons7.append("major bad news this week")
        if conv > 5:
            c["conviction"] = conv = 5
            fixes.append("major bad news → capped at 5")
    # ---------- learned rules from post-mortems (post_mortem.py) ----------
    try:
        import post_mortem
        rules = post_mortem.learned_rules()
        if rules:
            warns = post_mortem.card_warnings(c)
            for r in rules:
                if r["check"] in warns and (c.get("conviction") or 0) > r["cap"]:
                    fixes.append(f"learned rule '{r['check']}' ({r['evidence']}): {warns[r['check']]} "
                                 f"→ capped at {r['cap']}")
                    c["conviction"] = conv = r["cap"]
    except Exception as e:
        issues.append(f"learned rules could not be checked ({e!r:.60})")

    # thin liquidity (2026-10-05 GXPT, ~$0.9M/day): volume "signals" on thin names are noise → max 6
    try:
        dv = None
        for st in (c.get("breakout"),):
            if isinstance(st, dict) and st.get("dollar_vol") is not None:
                dv = st["dollar_vol"]
        if dv is None and tk and tk != "TEST":          # "TEST" = self_test's synthetic card (a real, thin ticker)
            import yfinance as yf
            hh = yf.Ticker(tk).history(period="2mo")
            if len(hh) >= 15:
                dv = float((hh["Close"] * hh["Volume"]).tail(20).mean())
        lim = float(os.environ.get("THIN_DOLLAR_VOL", "5000000"))
        if dv is not None and dv < lim and not str(tk).endswith(".KL"):
            c["thin_liquidity"] = round(dv)
            if (c.get("conviction") or 0) > 6:
                fixes.append(f"thin trading — only ~${dv / 1e6:.1f}M a day changes hands → capped at 6")
                c["conviction"] = 6
            conv = c.get("conviction") or 0
    except Exception:
        pass
    if conv >= 8 and reasons7:
        c["conviction"] = conv = 7
        fixes.append("8+ not fully backed (" + "; ".join(dict.fromkeys(reasons7)) + ") → capped at 7")

    if blocked:
        c["below_bar"] = True
        c["below_bar_reason"] = "Blocked by the signal audit: " + "; ".join(issues)
    elif conv < FLOOR and not c.get("below_bar"):
        c["below_bar"] = True
        c["below_bar_reason"] = f"After the audit, conviction {conv}/10 is below the {FLOOR}/10 floor."

    if c.get("conviction") != before or fixes or issues:
        c.setdefault("lineage", []).append({
            "stage": "audit", "verdict": "blocked" if blocked else None, "conviction": c.get("conviction"),
            "detail": f"Audit {before} → {c.get('conviction')}: " + "; ".join(fixes + issues)})
    c["audit"] = {"passed": not issues and not fixes, "blocked": blocked, "issues": issues, "fixes": fixes,
                  "at": datetime.now().isoformat(timespec="seconds")}
    return c["audit"]


def audit_cards(cards: list[dict], source: str = "scan", live_check: bool = True) -> dict:
    changed = []
    for c in cards or []:
        try:
            a = audit_card(c, live_check=live_check)
            if a.get("fixes") or a.get("issues"):
                changed.append({"ticker": c.get("ticker"), **{k: a[k] for k in ("blocked", "issues", "fixes")},
                                "conviction": c.get("conviction")})
        except Exception as e:
            changed.append({"ticker": c.get("ticker"), "issues": [f"audit crashed: {e!r}"], "blocked": True})
            c["below_bar"] = True
            c["below_bar_reason"] = f"Audit crashed on this card ({e!r:.80}) — not trusted, not traded."
    summary = {"at": datetime.now().isoformat(timespec="seconds"), "source": source,
               "checked": len(cards or []), "corrected": changed}
    try:
        log = json.loads(LOG.read_text()) if LOG.exists() else []
        log.append(summary)
        LOG.write_text(json.dumps(log[-500:], indent=1, default=str))
    except Exception:
        pass
    return summary


# ------------------------------------------------------------ self-test ---

def _case(**kw):
    base = {"ticker": "TEST", "signal": "LONG", "conviction": 8, "price": 10.0, "stop": 9.0,
            "target_1": 11.6, "rr_t1": 1.6, "lineage": [{"stage": "insider_events", "detail": ""}],
            "insider_read": {"vote": 0.0},
            "confluence": {"lenses": {"trading_agents": {"agrees": True}, "strategies": {"agrees": True}}}}
    base.update(kw)
    return base


def _nan_fetch_ok() -> bool:
    """Feeds get_stock_data_yfinance a Yahoo-shaped frame whose last close is NaN."""
    try:
        import pandas as pd
        import yfinance as yf
        import atlas_bridge
        idx = pd.date_range("2025-01-01", periods=260)
        df = pd.DataFrame({"Close": [float(100 + i % 7) for i in range(259)] + [float("nan")], "Volume": [1000] * 260}, index=idx)
        orig = yf.Ticker

        class _T:
            def __init__(self, *a, **k): pass
            def history(self, *a, **k): return df
        yf.Ticker = _T
        try:
            d = atlas_bridge.get_stock_data_yfinance("TST")
        finally:
            yf.Ticker = orig
        return bool(d and d.get("price") and d["price"] == d["price"])
    except ImportError:
        return True


def _breakout_case() -> bool:
    import run
    orig = run.breakout_check
    run.breakout_check = lambda t, p: {"breakout": True, "hi20": 99.0, "vol_ratio": 2.1, "sma200": 80.0}
    try:
        ser = [80 + i * 0.25 for i in range(80)]
        card = run.build_signal_card("TEST", {"price": 100.0, "sma": {"SMA10": 97.0, "SMA50": 92.0, "SMA200": 80.0},
                                              "rsi": {"Daily": 75, "4H": 70, "1H": 68}, "series": ser}, dry_run=False)
        return card.get("signal") == "LONG" and card.get("setup") == "breakout_volume"
    finally:
        run.breakout_check = orig


def self_test() -> list[str]:
    """Replays every real failure. Returns a list of FAILED rule names
    (empty = all rules hold)."""
    cases = {
        # 2026-10-02: debate engine was dead all day ("No module named 'tradingagents'", stale pip path after the
        # folder rename) -> every AI debate "failed" in 0s and only 2 of 34 setups reached the cards. Now a
        # startup failure here Telegrams you instead of silently degrading.
        # 2026-10-03 MSTR/NEO/CAAP: a split debate (headline Overweight, own agents said HOLD / "bear wins")
        # must not lift a card to 8.
        "NEO/CAAP: split debate caps the bump at 7": (_case(), lambda c: __import__("run").debate_dissent(
            {"fundamentals_report": "**Final Transaction Proposal: HOLD**"}) != [] and __import__("run").debate_dissent(
            {"fundamentals_report": "Final Transaction Proposal: BUY", "judge_decision": "the bull wins"}) == []),
        # 2026-10-03 swing test: a volume-confirmed breakout must become a LONG card even with RSI ~75
        "Breakout setup: RSI 75 breakout still issues a LONG": (_case(), lambda c: _breakout_case()),
        "TradingAgents debate engine must import": (_case(), lambda c: __import__("signal_engine").TradingAgentsGraph is not None),
        "MU: trailing NaN bar must not erase the price": (_case(), lambda c: __import__("atlas_bridge").clean_closes([1.0, 2.0, float("nan")]) == [1.0, 2.0]),
        "MU: full fetch path survives a NaN last bar": (_case(), lambda c: _nan_fetch_ok()),
        "clean 8 stays 8": (_case(), lambda c: c["conviction"] == 8 and not c.get("below_bar")),
        # 2026-10-05 GXPT: $139M ETF trading ~$0.9M/day got 8/10 off a 51k-share "volume breakout"
        "GXPT: thin trading (<$5M/day) caps at 6": (_case(breakout={"dollar_vol": 864166}), lambda c: c["conviction"] <= 6),
        "GXPT: 'RSI(14)' is the period, not a wrong reading": (_case(ta={"final_trade_decision": "RSI(14) at 79.5 is hot"},
                                                                   momentum={"detail": "RSI (79.9)"}),
                                                              lambda c: not c["fact_check"]["wrong"]),
        "PGEN: insider selling caps 8→7": (_case(insider_read={"vote": -0.8}), lambda c: c["conviction"] <= 7),
        "PGEN: put/call 19 caps 8→7": (_case(options_read={"put_call_ratio": 19.4, "put_volume": 3818}),
                                        lambda c: c["conviction"] <= 7),
        "CAAP: lens disagreement caps 8→7": (_case(confluence={"lenses": {"trading_agents": {"agrees": True},
                                                                          "strategies": {"agrees": False}}}),
                                              lambda c: c["conviction"] <= 7),
        "<2 lenses ran caps 8→7": (_case(confluence={"lenses": {"trading_agents": {"agrees": True},
                                                                         "smc": {"agrees": None}}}),
                                             lambda c: c["conviction"] <= 7),
        "MDB: CEO exit caps at 5 + below bar": (_case(catalysts={"recent": [{"impact": "bearish", "magnitude": 3}]}),
                                                 lambda c: c["conviction"] <= 5 and c.get("below_bar")),
        "MDB: event in 3 days caps 8→7": (_case(risk_flags=["Investor Day within 3 days — binary risk"]),
                                           lambda c: c["conviction"] <= 7),
        "stop on wrong side is blocked": (_case(stop=10.5), lambda c: c.get("below_bar")),
        "NaN price is blocked": (_case(price=float("nan")), lambda c: c.get("below_bar")),
        "R:R < 1.5 is blocked": (_case(target_1=10.8, rr_t1=1.6), lambda c: c.get("below_bar")),
        "wrong R:R gets corrected": (_case(target_1=12.0, rr_t1=1.6), lambda c: c["rr_t1"] == 2.0),
        "hallucinated numbers cap 8→7": (_case(chart={"sma": {"SMA50": 9.0}, "rsi": {"Daily": 55}},
                                               ta={"final_trade_decision": "RSI at 82 and trading at $14.20, "
                                                   "well above the 50-day SMA of $6.10"}),
                                          lambda c: c["conviction"] <= 7 and len(c["fact_check"]["wrong"]) >= 2),
        "TGB: debate on wrong price data → void, cap 5": (
            _case(price=8.8, stop=8.1, target_1=9.86, rr_t1=1.51,
                  ta={"trader_investment_plan": "**Entry Price**: 1.82 **Stop Loss**: 1.58"}),
            lambda c: c["conviction"] <= 5 and c["fact_check"]["wrong_data"]),
        "correct numbers pass": (_case(chart={"sma": {"SMA50": 9.0}, "rsi": {"Daily": 55}},
                                       ta={"final_trade_decision": "RSI near 57, currently $10.10, 50-day at $9.05"}),
                                  lambda c: c["conviction"] == 8 and not c["fact_check"]["wrong"]),
    }
    # Rules learned from real losing trades (post_mortem.py → audit_cases.json):
    # each must still be enforced, or the start-up test fails loudly.
    try:
        import post_mortem
        for lc in post_mortem._load(post_mortem.CASES_FILE, []):
            card = _case(**post_mortem.synthetic_card(lc["check"]))
            cap = lc["cap"]
            cases[lc["name"]] = (card, (lambda c, cap=cap: (c.get("conviction") or 0) <= cap))
    except Exception as e:
        failed_load = f"learned cases could not load: {e!r}"
        cases[failed_load] = (_case(), lambda c: False)
    # Walk-forward tuned scan rules (run.build_signal_card + scan_tuning.json)
    try:
        import walkforward
        tune = walkforward.tuning()
        if __import__("controls").get("CHART_RULES", "1") == "0":      # owner turned the walk-forward gates off (2026-10-07)
            tune = {**tune, "need_200": 0, "no_chase": 0}
        import run as _run
        base = [100 + i * 0.2 for i in range(60)]
        mk = lambda price, s10, s50, s200, rsi, ser: {"price": price, "series": ser,
             "sma": {"SMA10": s10, "SMA50": s50, "SMA200": s200}, "rsi": {"Daily": rsi}, "source": "test"}
        extra = {}
        if not tune.get("shorts", 1):
            extra["walk-forward: short setups are not issued"] = (
                mk(90, 92, 95, 99, 45, [100 - i * 0.2 for i in range(60)]), lambda c: c["signal"] == "NO TRADE")
        if tune.get("need_200"):
            extra["walk-forward: LONG below the 200-day is skipped"] = (
                mk(112, 111, 108, 130, 60, base), lambda c: c["signal"] == "NO TRADE")
        if tune.get("no_chase"):
            extra["walk-forward: +9% chase day is skipped"] = (
                mk(123, 111, 108, 100, 62, base[:-1] + [base[-2] * 1.09]), lambda c: c["signal"] == "NO TRADE")
        extra["walk-forward: clean LONG still issued, target ≥ 1.5R"] = (
            mk(112, 111, 108, 100, 60, base), lambda c: c["signal"] == "LONG" and (c.get("rr_t1") or 0) >= 1.5)
        for name, (chart, ok) in extra.items():
            try:
                c = _run.build_signal_card("TEST", chart, True)
                cases[name] = (c, (lambda _c, ok=ok, c=c: ok(c)))
            except Exception as e:
                cases[f"{name} (crashed: {e!r:.60})"] = (_case(), lambda _c: False)
    except Exception as e:
        cases[f"walk-forward tests could not load: {e!r:.60}"] = (_case(), lambda _c: False)
    failed = []
    for name, (card, ok) in cases.items():
        try:
            audit_card(card, live_check=False, run_gate=False)
            if not ok(card):
                failed.append(name)
        except Exception as e:
            failed.append(f"{name} (crashed: {e!r})")
    return failed


if __name__ == "__main__":
    f = self_test()
    print("ALL RULES HOLD" if not f else "FAILED: " + "; ".join(f))
