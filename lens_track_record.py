"""
lens_track_record.py — per-lens hit-rate tracking for confluence.py.

Added 2026-09-18 per direct request ("is kronos really accurate" / "yea
[build it]"). Before this, confluence.py's four lenses (TradingAgents,
Kronos, the 11 backtested strategies, Smart Money Concepts) each cast a
directional vote on every scanned ticker, but nothing ever checked those
votes against what actually happened afterward — there was no real number
for "how often is Kronos right," only the fact that it's a legitimate,
real, vendored model. Legitimate and accurate are different questions;
this file answers the second one with real data instead of trust.

Deliberately mirrors track_record.py's shape (JSON-backed, fails soft,
resolve-on-a-sweep) but is independent of it — that file reads
TradingAgents' own internal decision log; this one tracks ALL FOUR
confluence lenses individually, including Kronos and the two lenses
(strategies, SMC) that have no self-tracking of their own at all.

How it works:
  1. log_votes() — called once per scanned ticker, right after
     confluence.check() runs in server.py's job_scan(). Records every
     lens's vote (LONG/SHORT), the ticker, the price AT scan time, and a
     resolve-after date (today + HOLD_DAYS trading-ish days). A lens with
     no opinion that scan (vote is None) is skipped — same "don't penalize
     missing data" rule confluence.py itself already follows.
  2. resolve_all_pending() — swept opportunistically (piggybacked on the
     morning scan, same pattern as track_record.resolve_all_pending()).
     For every entry whose resolve-after date has passed, fetches the
     ticker's current price and checks whether it actually moved the
     direction the lens called. Writes the realized return and a
     correct/incorrect verdict — never re-checked again after that.
  3. summary() — aggregates win rate per lens, for a dashboard table or
     just an honest answer to "is Kronos really accurate."

HOLD_DAYS defaults to 7 calendar days — deliberately short and fixed
rather than tied to any one lens's own suggested horizon, so all four
lenses are graded on the same yardstick and are directly comparable to
each other. A lens that's only right on a 3-month view will look worse
here than it "really" is — that tradeoff is intentional: this tool is
built to answer "should I weight this lens's vote today," which is a
short-horizon question by nature.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

STORE_PATH = Path(__file__).parent / "lens_track_record.json"
HOLD_DAYS = int(__import__("os").environ.get("LENS_TRACK_HOLD_DAYS", "7"))
LENS_NAMES = ("trading_agents", "strategies", "smc")   # kronos removed 2026-10-05


def _load() -> list[dict]:
    try:
        return json.loads(STORE_PATH.read_text())
    except Exception:
        return []


def _save(entries: list[dict]) -> None:
    try:
        STORE_PATH.write_text(json.dumps(entries, indent=2))
    except Exception as e:
        print(f"[lens_track_record] could not persist (non-fatal): {e}")


def log_votes(ticker: str, price: float | None, confluence_result: dict, on_date: str | None = None) -> None:
    """Records one pending entry per lens that had an opinion this scan.
    Fails soft — a logging bug here should never break the scan it's
    piggybacking on."""
    if not price or not isinstance(price, (int, float)):
        return  # no real entry price to measure return from later — skip
    try:
        entries = _load()
        today = on_date or datetime.now().date().isoformat()
        resolve_after = (datetime.now() + timedelta(days=HOLD_DAYS)).date().isoformat()
        lenses = (confluence_result or {}).get("lenses") or {}
        for lens_name in LENS_NAMES:
            lens = lenses.get(lens_name) or {}
            vote = lens.get("vote")
            if vote not in ("LONG", "SHORT"):
                continue  # no opinion this scan — not tracked, not penalized
            entries.append({
                "ticker": ticker, "lens": lens_name, "vote": vote,
                "price_at_scan": price, "date": today, "resolve_after": resolve_after,
                "pending": True, "resolved_price": None, "return_pct": None, "correct": None,
            })
        _save(entries)
    except Exception as e:
        print(f"[lens_track_record] log_votes failed (non-fatal): {e}")


def resolve_all_pending() -> dict:
    """Sweep every pending entry whose resolve-after date has passed and
    check the lens's vote against what the price actually did. Fails soft
    per-ticker — one bad price fetch never blocks the rest of the sweep."""
    entries = _load()
    pending = [e for e in entries if e.get("pending")]
    if not pending:
        return {"resolved": 0, "still_pending": 0}

    today = datetime.now().date().isoformat()
    due_tickers = sorted({e["ticker"] for e in pending if e.get("resolve_after", "9999-99-99") <= today})
    if not due_tickers:
        return {"resolved": 0, "still_pending": len(pending)}

    prices: dict[str, float] = {}
    try:
        import yfinance as yf
        for tk in due_tickers:
            try:
                hist = yf.Ticker(tk).history(period="5d", interval="1d")
                c = hist["Close"].dropna() if hist is not None and not hist.empty else None
                if c is not None and len(c) and float(c.iloc[-1]) > 0:
                    prices[tk] = float(c.iloc[-1])   # 2026-10-10: a trailing NaN bar resolved votes as NaN = "wrong"
            except Exception:
                continue
    except Exception as e:
        return {"resolved": 0, "still_pending": len(pending), "note": f"yfinance unavailable: {e}"}

    resolved_count = 0
    for e in entries:
        if not e.get("pending"):
            continue
        if e.get("resolve_after", "9999-99-99") > today:
            continue
        px_now = prices.get(e["ticker"])
        if px_now is None:
            continue  # couldn't fetch this round — try again next sweep
        px_then = e.get("price_at_scan")
        if not px_then:
            continue
        ret = (px_now - px_then) / px_then
        correct = (ret > 0) if e["vote"] == "LONG" else (ret < 0)
        e["resolved_price"] = round(px_now, 4)
        e["return_pct"] = round(ret, 4)
        e["correct"] = bool(correct)
        e["pending"] = False
        resolved_count += 1

    _save(entries)
    still_pending = sum(1 for e in entries if e.get("pending"))
    return {"resolved": resolved_count, "still_pending": still_pending}


def summary() -> dict:
    """Per-lens win rate + sample size, plus overall. Always returns a
    dict, never raises — an empty/missing store just means empty rows,
    which is an honest "not enough data yet," not an error."""
    entries = _load()
    resolved = [e for e in entries if e.get("pending") is False]
    pending_count = sum(1 for e in entries if e.get("pending"))

    rows = []
    for lens_name in LENS_NAMES:
        lens_entries = [e for e in resolved if e.get("lens") == lens_name]
        n = len(lens_entries)
        if n == 0:
            rows.append({"lens": lens_name, "n": 0, "win_rate": None, "avg_return": None})
            continue
        wins = sum(1 for e in lens_entries if e.get("correct"))
        avg_ret = sum((e.get("return_pct") or 0) for e in lens_entries) / n
        rows.append({
            "lens": lens_name, "n": n,
            "win_rate": round(wins / n, 3),
            "avg_return": round(avg_ret, 4),
        })

    return {
        "rows": rows,
        "total_resolved": len(resolved),
        "total_pending": pending_count,
        "hold_days": HOLD_DAYS,
        "note": (None if resolved else
                 f"No lens calls have reached their {HOLD_DAYS}-day resolve window yet — "
                 f"check back after XANTHUM has been scanning for a bit."),
    }


if __name__ == "__main__":
    print(json.dumps(summary(), indent=2))
