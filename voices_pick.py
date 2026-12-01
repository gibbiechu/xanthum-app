"""
voices_pick.py — the morning "Voices + Prediction" pick, researched (2026-09-30).

After the Morning Scan:
  • scan has NO tradeable card  → research the top 3 of the Voices + Prediction buy list
  • scan HAS tradeable cards    → research just the single best buy-list name
Each pick goes through the full research engine (debate + deep dive + audit),
is sent to Telegram as messages AND a PDF with the whole debate, and is saved in
voices_picks.json so the Morning Scan PDF can include it. Once per day.
Read-only: never places an order.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

FILE = Path(__file__).parent / "voices_picks.json"
_LOCK = threading.Lock()


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def today() -> dict:
    try:
        d = json.loads(FILE.read_text())
        return d if d.get("date") == _today() else {}
    except Exception:
        return {}


def _tradeable(c: dict) -> bool:
    return (c.get("signal") in ("LONG", "SHORT") and not c.get("below_bar")
            and not (c.get("audit") or {}).get("blocked"))


def research_pdf(ticker: str, res: dict, caption: str = "") -> bool:
    """Send the full-detail PDF for one finished research result."""
    import exports
    import pdf_report
    card = dict(res.get("card") or {})
    if not card:
        return False
    card["_deep_report"] = res.get("report")
    card["_deep_header"] = res.get("header") or {}
    try:
        import engine_log
        fv = card.get("final_verdict") or {}
        lane = ("Serenity pick" if card.get("serenity") else "Voices+Prediction pick" if card.get("origin") == "NV+PM" else "Research")
        engine_log.log(ticker, lane, fv.get("label") or card.get("nvpm_verdict") or card.get("signal") or "?",
                       fv.get("text", ""), {k: v for k, v in card.items() if k != "_deep_report"})
    except Exception:
        pass
    html = exports.full_report_html([card], f"{ticker} — XANTHUM research")
    return pdf_report.send_html_as_pdf(html, f"{ticker}_research_{_today()}",
                                       caption or f"📄 {ticker} — full research PDF.")


def _pick_names(result: dict, n: int) -> list[str]:
    bl = (result.get("voices") or {}).get("buy_list") or []
    held = set()
    try:
        import moomoo_bridge
        held = {(p.get("ticker") or "").upper() for p in (moomoo_bridge.get_positions() or [])}
    except Exception:
        pass
    names = [b["symbol"] for b in bl if b.get("symbol") and b["symbol"].upper() not in held] or [b["symbol"] for b in bl if b.get("symbol")]
    return names[:n]


def run(result: dict, force: bool = False) -> dict:
    """Blocking — call from a background thread."""
    import server
    import telegram_bridge
    import telegram_listener
    with _LOCK:
        if today().get("done") and not force:
            return today()
        cards = result.get("cards") or []
        any_trade = any(_tradeable(c) for c in cards)
        names = _pick_names(result, 1 if any_trade else 3)
        if not names:
            telegram_bridge.send("intel", "🧭 Voices + Prediction: no name passed news + history + chart together today — nothing to research.")
            FILE.write_text(json.dumps({"date": _today(), "done": True, "picks": []}))
            return today()
        telegram_bridge.send("intel", ("🧭 Morning Scan has a tradeable setup, so I'm researching the single best Voices + Prediction pick: "
                                      if any_trade else
                                      "🧭 Morning Scan has NO tradeable setup today — researching the top 3 Voices + Prediction picks instead: ")
                             + ", ".join(names) + " (debate + deep dive, a few minutes each)…")
        picks = []
        for tk in names:
            try:
                jid = str(uuid.uuid4())
                with server.JOBS_LOCK:
                    server.JOBS[jid] = {"state": "running", "status": "starting…", "pct": 5, "stage": None,
                                        "result": None, "error": None, "cancel": False}
                res = server.job_deep_dive(jid, tk)
                if res.get("error") and not res.get("report"):
                    telegram_bridge.send("intel", f"⚠️ {tk}: {res['error']}")
                    continue
                card = dict(res.get("card") or {})
                card["origin"] = "NV+PM"
                card["origin_label"] = "From Notable Voices + Prediction Model"
                card["score"] = card.get("score") or 0
                hd = res.get("header") or {}
                _fv = final_verdict(card, hd)
                card["nvpm_verdict"] = _fv["label"]
                card["final_verdict"] = _fv
                picks.append({"symbol": tk, "card": card, "report": res.get("report"), "header": hd})
            except Exception as e:
                telegram_bridge.send("intel", f"⚠️ Research on {tk} failed: {e}")
        FILE.write_text(json.dumps({"date": _today(), "done": True, "picks": picks}, default=str))
        _join_scan(result, picks)
        return today()


def _join_scan(result: dict, picks: list[dict]) -> None:
    """Add the researched picks to the Morning Scan (flagged NV+PM) and tell Telegram."""
    import scan_dedup
    import scan_telegram
    import telegram_bridge
    have = {(c.get("ticker") or "").upper() for c in result.get("cards") or []}
    lines = ["🧭 ADDED TO TODAY'S SCAN — from Notable Voices + Prediction Model (researched through the full engine):"]
    for p in picks:
        c = p["card"]
        if not c.get("ticker"):
            continue
        if c["ticker"].upper() not in have:
            result.setdefault("cards", []).append(c)
        lines.append(scan_telegram._line(c) + f"\n   🏷 NV+PM · verdict {c.get('nvpm_verdict') or '—'}")
    try:
        scan_dedup.save("both", "US", {k: v for k, v in result.items() if k != "from_cache"}, source="nvpm")
    except Exception as e:
        print(f"[voices_pick] could not save merged scan: {e!r}")
    lines.append("Reply 'details TICKER' for the full debate, or 'export pdf' for the PDF.")
    lines.append("⚠ Analysis only — not financial advice.")
    try:
        import server
        server.paper_backfill_today()
    except Exception as e:
        print(f"[voices_pick] paper backfill failed: {e!r}")
    telegram_bridge.send("intel", "\n".join(lines))


def run_async(result: dict) -> None:
    threading.Thread(target=lambda: run(result), daemon=True, name="voices-pick").start()


def final_verdict(card: dict, header: dict | None) -> dict:
    """ONE verdict for a researched pick (2026-10-06 LITE: the chart rules said NO TRADE 3/10 — RSI 81.6, 24% above the
    50-day — while the AI deep dive said BUY 7/10, and Telegram reported only the AI's "BUY"). Rule: a BUY needs the
    chart rules AND the AI to agree. If they split, the final call is WAIT, and the message says exactly who said what."""
    hd = header or {}
    ai = str(hd.get("verdict_norm") or hd.get("verdict") or "").upper()
    ai_buy = ai.startswith("BUY") and "NO" not in ai
    ai_conf = hd.get("confidence") or hd.get("conviction")
    sig = str(card.get("signal") or "NO TRADE").upper()
    conv = card.get("conviction")
    chart_buy = sig in ("LONG", "BUY CALLS")
    why = str(card.get("reason") or "")[:140]
    if ai_buy and chart_buy:
        lab, txt = "BUY", f"BUY {conv}/10 — chart rules and AI agree"
    elif not ai_buy and not chart_buy:
        lab, txt = "NO BUY", f"NO BUY — chart rules ({sig} {conv}/10) and AI ({ai or '—'}) agree"
    else:
        lab = "WAIT"
        txt = (f"WAIT (split) — AI says {ai or '—'}{f' {ai_conf}/10' if ai_conf else ''}, chart rules say {sig} {conv}/10"
               + (f": {why}" if why and not chart_buy else ""))
    return {"label": lab, "text": txt, "ai": ai, "ai_conf": ai_conf, "chart": sig, "chart_conv": conv}
