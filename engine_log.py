"""
engine_log.py — every single thing that passes through the engine lands in History + the dashboard (2026-10-06).

Owner: "I want to see all this in the Morning Scan dashboard, and make sure it's in History too — every single thing
that passes through the engine." Before, only Morning Scan cards were written to signals_log.md (= History). Research
picks (Serenity / Voices+Prediction daily intel), catalyst plays, Voice buys, insider buys, footprint alerts only went to
Telegram. Now each one calls log():
  • appends a History entry to signals_log.md (STATUS line = which lane + the final verdict) → History tab shows it
  • locks LONG/SHORT cards into the tamper-proof signal_ledger (source = lane)
  • appends to engine_events.json → /api/engine-events → "Everything the engine flagged today" panel on Morning Scan
Never raises.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
EVENTS = ROOT / "engine_events.json"


def log(ticker: str, lane: str, verdict: str, detail: str = "", card: dict | None = None, levels: dict | None = None) -> None:
    tk = (ticker or "?").upper()
    try:
        import run
        status = f"STATUS: {lane} · {verdict}"
        if card and card.get("signal"):
            try:
                body = run.print_signal_card(card, card.get("intel"))
            except Exception:
                body = f"SIGNAL: {card.get('signal')}\nSymbol: {tk}\nConviction: {card.get('conviction', 0)}"
        else:
            body = f"SIGNAL: {verdict}\nSymbol: {tk}\nConviction: 0"
        run.log_signal(status + "\n" + (detail + "\n" if detail else "") + body, tk)
    except Exception as e:
        print(f"[engine_log] history write failed: {e!r}")
    if card and card.get("signal") in ("LONG", "SHORT"):
        try:
            import signal_ledger
            signal_ledger.record(card, source=lane.split(" ")[0].lower())
        except Exception:
            pass
    try:
        ev = json.loads(EVENTS.read_text()) if EVENTS.exists() else []
    except Exception:
        ev = []
    lv = dict(levels) if levels else None
    if (not lv and card and card.get("price") and card.get("stop")):
        lv = {"entry": card.get("price"), "stop": card.get("stop"), "t1": card.get("target_1"), "t2": card.get("target_2")}
    elif not lv and str(verdict).upper().startswith(("BUY", "LONG")):       # lanes without a card: standard levels (stop max(-10%, 2.5xATR), T1 2R, T2 4R)
        try:
            import voices_watch
            x = voices_watch._levels(tk)
            if x and x.get("price"):
                lv = {"entry": x["price"], "stop": x["stop"], "t1": x["t1"], "t2": x["t2"]}
        except Exception:
            pass
    ev.append({"at": datetime.now().isoformat(timespec="minutes"), "ticker": tk, "lane": lane, "verdict": verdict,
               "detail": detail[:300], "conviction": (card or {}).get("conviction"), "signal": (card or {}).get("signal"),
               "levels": lv})
    try:
        EVENTS.write_text(json.dumps(ev[-1000:], indent=1, default=str))
    except Exception:
        pass


def recent(days: int = 1) -> list[dict]:
    try:
        ev = json.loads(EVENTS.read_text())
    except Exception:
        return []
    cut = datetime.now().strftime("%Y-%m-%d") if days <= 1 else None
    if cut:
        return [e for e in ev if e["at"][:10] == cut][::-1]
    from datetime import timedelta
    c = (datetime.now() - timedelta(days=days)).isoformat()
    return [e for e in ev if e["at"] >= c][::-1]
