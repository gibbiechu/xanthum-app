"""berkshire_lane.py — "AI Berkshire" value-investing checklist lane, graded like every other lane.  2026-10-13

Owner: "install the ai-berkshire GitHub framework in XANTHUM and see how the record goes."
Source framework: github.com/xbtlin/ai-berkshire (MIT, vendored in vendor/ai-berkshire/ with its LICENSE) — the
Buffett six-gate checklist (circle of competence · good business · moat · management · margin of safety · discipline),
an information-richness grade (A/B/C), hard vetoes, and a forced verdict PASS / GREY / FAIL with a buy zone.

What XANTHUM adds (the part the original lacks): every verdict is LOGGED with the price at the call and GRADED at 20 / 60
/ 120 trading days against the market (SPY for US, ^KLSE for Bursa). record() = PASS vs FAIL excess return, so after
~30 graded PASS calls we know whether the checklist picks better stocks than its own rejects.
Facts come from data feeds (Yahoo fundamentals + analyst_view), are pinned into the prompt, and the LLM is told to use
ONLY them — no invented numbers (then fact_guard checks its prices/targets).

Runs: weekly (Sunday 20:00, BERKSHIRE_TIME) on this terminal's holdings + open paper-trade tickers, cap BERKSHIRE_MAX=15
calls/week; on demand: analyze("NVDA"). One LLM call per stock. BERKSHIRE=0 turns it off. Analysis only, never trades.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
LOG = ROOT / "berkshire_log.json"
STATE = ROOT / "berkshire_state.json"
SKILL = Path(__file__).resolve().parent / "vendor" / "ai-berkshire" / "codex-skills" / "investment-checklist" / "SKILL.md"
_lock = threading.Lock()
_started = False

SYSTEM = """You are the "AI Berkshire" checklist analyst (framework by xbtlin/ai-berkshire, MIT). Apply Buffett's six gates
to ONE company using ONLY the numbers in the DATA BUNDLE — never invent figures; if a number is missing say "no data".
Gates (score each 1-5): 1 circle of competence, 2 good business (ROE, gross margin, FCF, capex, debt), 3 moat, 4 management,
5 margin of safety (price vs reasonable value), 6 decision discipline (would you hold it 5 years if the market closed?).
Also: information grade A/B/C; hard vetoes (integrity problems, persistent negative FCF with heavy debt, unknowable business,
extreme overvaluation) → FAIL regardless of other scores. GREY when data is too thin or gates conflict.
Reply ONLY with JSON:
{"verdict":"PASS|GREY|FAIL","info_grade":"A|B|C","scores":{"competence":n,"business":n,"moat":n,"management":n,"safety":n,"discipline":n},
 "buy_zone":"price range or null","mirror_test":"5 short clauses: business, moat, management, discount, downside",
 "vetoes":["..."],"one_line":"plain-English summary"}"""


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _bench(tk: str) -> str:
    return "^KLSE" if tk.upper().endswith(".KL") else ("^HSI" if tk.upper().endswith(".HK") else "SPY")


def facts(tk: str) -> dict:
    import yfinance as yf
    t = yf.Ticker(tk)
    info = t.info or {}
    keep = ("longName", "sector", "industry", "currency", "currentPrice", "marketCap", "trailingPE", "forwardPE",
            "priceToBook", "dividendYield", "returnOnEquity", "grossMargins", "operatingMargins", "profitMargins",
            "freeCashflow", "operatingCashflow", "totalDebt", "totalCash", "debtToEquity", "revenueGrowth",
            "earningsGrowth", "trailingEps", "forwardEps", "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "heldPercentInsiders",
            "heldPercentInstitutions", "beta", "fullTimeEmployees")
    f = {k: info.get(k) for k in keep if info.get(k) is not None}
    f["business_summary"] = (info.get("longBusinessSummary") or "")[:900]
    try:
        h = t.history(period="5y")["Close"].dropna()
        if len(h) > 260:
            f["return_1y_pct"] = round((h.iloc[-1] / h.iloc[-252] - 1) * 100, 1)
            f["return_5y_pct"] = round((h.iloc[-1] / h.iloc[0] - 1) * 100, 1)
        if not f.get("currentPrice") and len(h):
            f["currentPrice"] = round(float(h.iloc[-1]), 4)
    except Exception:
        pass
    try:
        import analyst_view
        a = analyst_view.rating(tk)
        if a:
            f["street"] = {k: a.get(k) for k in ("rating", "n", "target_avg", "target_low", "target_high")}
    except Exception:
        pass
    return f


def analyze(tk: str, log: bool = True) -> dict:
    tk = tk.upper().strip()
    f = facts(tk)
    if not f.get("currentPrice"):
        return {"ticker": tk, "error": "no price data"}
    import llm_util
    guide = ""
    try:
        guide = SKILL.read_text()[:5000]          # the original checklist text (Chinese) as reference
    except Exception:
        pass
    text, provider = llm_util.complete(SYSTEM + ("\n\nReference checklist (original):\n" + guide if guide else ""),
                                       f"Run the six-gate checklist on {tk}.", json.dumps(f, default=str),
                                       lang="en", max_tokens=900, timeout=90)
    if not text:
        return {"ticker": tk, "error": "LLM unavailable"}
    m = re.search(r"\{.*\}", text, re.S)
    try:
        out = json.loads(m.group(0)) if m else {}
    except Exception:
        out = {}
    v = str(out.get("verdict") or "").upper()
    if v not in ("PASS", "GREY", "FAIL"):
        return {"ticker": tk, "error": "unparseable verdict", "raw": text[:400]}
    rec = {"ticker": tk, "at": datetime.now().isoformat(timespec="minutes"), "price": f["currentPrice"],
           "bench": _bench(tk), "verdict": v, "info_grade": out.get("info_grade"), "scores": out.get("scores"),
           "buy_zone": out.get("buy_zone"), "one_line": out.get("one_line"), "mirror_test": out.get("mirror_test"),
           "vetoes": out.get("vetoes"), "provider": provider}
    try:
        import fact_guard
        rec["one_line"], bad = fact_guard.annotate(str(rec["one_line"] or ""), {tk: {"price": float(f["currentPrice"])}})
        rec["fact_issues"] = bad or None
    except Exception:
        pass
    if log:
        with _lock:
            rows = _j(LOG, [])
            rows.append(rec)
            LOG.write_text(json.dumps(rows[-3000:], indent=1, default=str))
    return rec


def grade() -> int:
    """Excess return vs the benchmark at 20 / 60 / 120 trading days after the call (next-session close basis)."""
    import yfinance as yf
    rows = _j(LOG, [])
    n = 0
    for r in rows:
        if all(r.get(f"x{h}") is not None for h in (20, 60, 120)):
            continue
        if (datetime.now() - datetime.fromisoformat(r["at"])).days < 25:
            continue
        try:
            start = (datetime.fromisoformat(r["at"]) + timedelta(days=1)).strftime("%Y-%m-%d")
            d = yf.download([r["ticker"], r["bench"]], start=start, progress=False, auto_adjust=True, threads=2)["Close"].dropna()
            for h in (20, 60, 120):
                if r.get(f"x{h}") is None and len(d) > h:
                    a, b = d[r["ticker"]], d[r["bench"]]
                    r[f"x{h}"] = round(float((a.iloc[h] / a.iloc[0] - 1) - (b.iloc[h] / b.iloc[0] - 1)) * 100, 2)
                    n += 1
        except Exception:
            continue
    with _lock:
        LOG.write_text(json.dumps(rows, indent=1, default=str))
    return n


def record() -> dict:
    rows = _j(LOG, [])
    out = {"calls": len(rows), "by_verdict": {}}
    for v in ("PASS", "GREY", "FAIL"):
        g = [r for r in rows if r.get("verdict") == v]
        b = {"calls": len(g)}
        for h in (20, 60, 120):
            xs = [r[f"x{h}"] for r in g if r.get(f"x{h}") is not None]
            b[f"n{h}"] = len(xs)
            b[f"avg{h}"] = round(sum(xs) / len(xs), 2) if xs else None
        out["by_verdict"][v] = b
    p, f = out["by_verdict"]["PASS"], out["by_verdict"]["FAIL"]
    out["edge60"] = round(p["avg60"] - f["avg60"], 2) if p["avg60"] is not None and f["avg60"] is not None else None
    out["verdict"] = ("too few graded (need ~30 PASS at 60 days)" if (p["n60"] or 0) < 30
                      else ("PASS beats FAIL" if (out["edge60"] or 0) > 0 else "no edge"))
    return out


def apply_to_long(cards: list[dict], progress=None) -> list[dict]:
    """Long-term Morning Scan (owner 2026-10-13): AI Berkshire REPLACES the bull/bear debate for long-term cards.
    Everything else on the card (trend rules, insider buying, catalysts, Voices, sizing) stays. Conviction:
    PASS +1 · GREY 0 · FAIL −2 (and sorted last), still capped at 8. Same-day results are reused (no second LLM call)."""
    cap = int(os.environ.get("BERKSHIRE_LONG_MAX", "10"))
    today = datetime.now().strftime("%Y-%m-%d")
    done = {r["ticker"]: r for r in _j(LOG, []) if str(r.get("at", "")).startswith(today)}
    for i, c in enumerate(cards):
        tk = c["ticker"].upper()
        r = done.get(tk)
        if r is None and i < cap:
            if progress:
                progress(f"AI Berkshire checklist: {tk} ({i + 1}/{min(cap, len(cards))})", 10 + int(80 * i / max(1, min(cap, len(cards)))))
            r = analyze(tk)
            if not r.get("error"):
                done[tk] = r
        if not r or r.get("error"):
            c["berkshire"] = {"verdict": None, "note": (r or {}).get("error") or f"not run (only the top {cap} are checked)"}
            continue
        c["berkshire"] = {k: r.get(k) for k in ("verdict", "info_grade", "scores", "buy_zone", "mirror_test", "vetoes", "one_line")}
        conv = int(c.get("conviction") or 5)
        why = c.setdefault("conviction_why", [])
        if r["verdict"] == "PASS":
            conv += 1
            why.append("AI Berkshire PASS")
        elif r["verdict"] == "FAIL":
            conv -= 2
            why.append("AI Berkshire FAIL")
            c["berkshire_fail"] = True
        c["conviction"] = max(1, min(conv, 8))
    cards.sort(key=lambda c: (bool(c.get("berkshire_fail")), -(c.get("conviction") or 0)))
    return cards


def _targets() -> list[str]:
    tks: list[str] = []
    try:
        import moomoo_bridge
        tks += [str(p.get("ticker")).upper() for p in (moomoo_bridge.get_positions() or []) if p.get("ticker")]
    except Exception:
        pass
    try:
        import paper_trades
        tks += [t["ticker"].upper() for t in paper_trades._load() if t.get("status") == "open"]
    except Exception:
        pass
    return list(dict.fromkeys(tks))


def run_batch(send: bool = True) -> dict:
    cap = int(os.environ.get("BERKSHIRE_MAX", "15"))
    done, res = 0, []
    recent = {r["ticker"] for r in _j(LOG, []) if (datetime.now() - datetime.fromisoformat(r["at"])).days < 6}
    for tk in _targets():
        if done >= cap:
            break
        if tk in recent:
            continue
        r = analyze(tk)
        done += 1
        if not r.get("error"):
            res.append(r)
        time.sleep(2)
    if send and res:
        try:
            import telegram_bridge
            mark = {"PASS": "✅", "GREY": "⚪", "FAIL": "❌"}
            L = ["🏛 AI BERKSHIRE CHECKLIST — weekly read of what you hold / paper-hold (value lens, graded vs market)"]
            for r in res:
                L.append(f"{mark[r['verdict']]} {r['ticker']} {r['verdict']} (info {r.get('info_grade')}) — {str(r.get('one_line') or '')[:160]}")
            rec = record()
            L.append(f"Record: {rec['verdict']}. Framework: github.com/xbtlin/ai-berkshire (MIT). Not advice.")
            telegram_bridge.send("research", "\n".join(L))
        except Exception as e:
            print(f"[berkshire] telegram: {e!r}")
    return {"analyzed": len(res)}


def _loop():
    at = os.environ.get("BERKSHIRE_TIME", "20:00")
    last_grade = 0.0
    while True:
        try:
            now = datetime.now()
            st = _j(STATE, {})
            # 2026-10-13 owner: NO weekly batch — Berkshire runs only when a long-term Morning Scan is asked for
            # (apply_to_long). Set BERKSHIRE_WEEKLY=1 to bring the Sunday batch back.
            if os.environ.get("BERKSHIRE_WEEKLY", "0") == "1" and now.weekday() == 6 and now.strftime("%H:%M") >= at \
                    and st.get("last") != str(now.date()):
                r = run_batch()
                STATE.write_text(json.dumps({"last": str(now.date()), "result": r}))
                print(f"[berkshire] weekly batch: {r}")
            if time.time() - last_grade > 12 * 3600:
                grade()
                last_grade = time.time()
        except Exception as e:
            print(f"[berkshire] loop: {e!r}")
        time.sleep(300)


def start() -> None:
    global _started
    if _started or os.environ.get("BERKSHIRE", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") == "HK":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="berkshire").start()
    print("[berkshire] started — AI Berkshire checklist, weekly on holdings + open paper trades, graded vs market")


if __name__ == "__main__":
    import sys
    for t in sys.argv[1:] or ["NVDA"]:
        print(json.dumps(analyze(t, log=False), indent=1, default=str))
