#!/usr/bin/env python3
"""
Second Risk Review — an independent extra check for the HIGHEST-stakes
auto-trades, added 2026-09-13 as part of the same "make the engine more
powerful" batch as sentiment velocity / conviction calibration / regime-aware
auto-tuning.

What this is NOT: a replacement for, or a relaxation of, any existing gate.
Per CLAUDE.md and every other self-improvement module built this session,
this is ADDITIVE — it runs strictly AFTER AUTO_TRADE_MIN_CONVICTION, the
confirm-across-scans gate, and sizing have all already passed, and it can
only ever make the bar for auto-adding a trade to the paper ledger HARDER to
clear, never easier. It never touches AUTO_TRADE_MIN_CONVICTION, the R:R
floor used elsewhere, the sector cap logic, or backtest.py's fill integrity
rules.

Why it exists: the FIRST risk-manager pass already happened inside the
TradingAgents debate itself (run.py's merge_tradingagents() → the Risk
Manager agent's verdict is baked into the card's conviction score before
this module ever sees it). That pass is a single LLM call reasoning over
the debate transcript. This second pass is deliberately NOT another LLM
call re-arguing the same transcript (that would just be asking the same
mind the same question twice) — it's a small set of independent, mechanical,
zero-LLM-cost sanity checks over things the debate has no visibility into:
what's ALREADY in the paper ledger right now, and the exact sizing math that
was computed after the debate finished. Only the highest-stakes trades pay
this extra check (conviction 9-10, or a position sized unusually large),
exactly the tier where a mechanical mistake would do the most damage.

Every review is logged (flagged or not) to second_risk_review_log.json —
same audit-trail pattern as auto_tune_log.json — so "why didn't conviction-9
XYZ get auto-added today" always has a real, inspectable answer.
"""
from __future__ import annotations

import json
import os
from datetime import datetime

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "second_risk_review_log.json")

# Only the highest-stakes trades pay this extra toll — everything below
# both thresholds skips this module entirely and behaves exactly as before.
HIGH_STAKES_CONVICTION = int(os.environ.get("SECOND_RISK_CONVICTION_FLOOR", "9"))
HIGH_STAKES_PCT_OF_POWER = float(os.environ.get("SECOND_RISK_PCT_OF_POWER_FLOOR", "15.0"))

# Extra bar for THIS tier only — stricter than the base 1.5 R:R floor used
# everywhere else in the project. A conviction-9/10, oversized trade getting
# waved through on a merely-acceptable 1.5 R:R is exactly the kind of "looked
# fine, wasn't examined twice" mistake this module exists to catch.
HIGH_STAKES_MIN_RR = float(os.environ.get("SECOND_RISK_MIN_RR", "2.0"))

# A single position eating more than this share of buying power is flagged
# regardless of how it got there (squared-conviction sizing making an
# unusually large position for a 9-10 is the intended behavior from the
# position-sizing change earlier this session; this is a hard backstop on
# top of that, not a contradiction of it).
HARD_MAX_PCT_OF_POWER = float(os.environ.get("SECOND_RISK_HARD_MAX_PCT_OF_POWER", "30.0"))

# Same "you're putting a lot of eggs in one basket" sector-concentration read
# used by portfolio_allocation_payload() in server.py, applied here at the
# point of adding a NEW trade rather than after the fact.
SECTOR_CONCENTRATION_FLAG_PCT = float(os.environ.get("SECOND_RISK_SECTOR_FLAG_PCT", "40.0"))


def _log(entry: dict) -> None:
    try:
        with open(LOG_FILE) as f:
            log = json.load(f)
    except Exception:
        log = []
    entry["at"] = datetime.now().isoformat(timespec="seconds")
    log.append(entry)
    log = log[-500:]  # audit trail, not infinite storage — same bound as auto_tune_log.json
    with open(LOG_FILE, "w") as f:
        json.dump(log, f, indent=2, default=str)


def is_high_stakes(card: dict, sizing_info: dict | None) -> bool:
    """Whether this card's auto-trade is high-stakes enough to pay the
    extra review at all. Everything else is unaffected by this module."""
    conviction = card.get("conviction") or 0
    pct_of_power = (sizing_info or {}).get("pct_of_power")
    if conviction >= HIGH_STAKES_CONVICTION:
        return True
    if pct_of_power is not None and pct_of_power >= HIGH_STAKES_PCT_OF_POWER:
        return True
    return False


def review(card: dict, sizing_info: dict, open_trades: list[dict], sector_for=None) -> dict:
    """Runs the independent checks and returns
    {"flagged": bool, "reasons": [...], "checks": {...}}. Always logs.
    `sector_for` is an injected `ticker -> sector|None` lookup (server.py's
    `_sector_for`) so this module doesn't need its own cache or a direct
    import of server.py (avoids a circular import: server.py imports this
    module)."""
    ticker = card.get("ticker")
    reasons: list[str] = []
    checks: dict = {}

    # 1. R:R floor, stricter for this tier only.
    price, stop, target_1 = card.get("price"), card.get("stop"), card.get("target_1")
    rr = None
    if price is not None and stop is not None and target_1 is not None and abs(price - stop) > 0:
        rr = round(abs(target_1 - price) / abs(price - stop), 2)
    checks["rr"] = rr
    if rr is None:
        reasons.append("Could not compute R:R from this card's price/stop/target — treated as a failure, not a pass.")
    elif rr < HIGH_STAKES_MIN_RR:
        reasons.append(f"R:R is {rr}, below the {HIGH_STAKES_MIN_RR} bar required for conviction "
                        f"{card.get('conviction')}/10 or oversized auto-trades.")

    # 2. Zero/degenerate stop distance — a mispriced or stale card.
    if price is not None and stop is not None and abs(price - stop) <= 0:
        reasons.append("Stop is identical to price — zero risk distance, almost certainly stale/bad data.")
        checks["zero_stop_distance"] = True

    # 3. Hard position-size backstop, independent of how sizing got there.
    pct_of_power = (sizing_info or {}).get("pct_of_power")
    checks["pct_of_power"] = pct_of_power
    if pct_of_power is not None and pct_of_power > HARD_MAX_PCT_OF_POWER:
        reasons.append(f"Position would use {pct_of_power}% of buying power — over the {HARD_MAX_PCT_OF_POWER}% hard cap.")

    # 4. Already have an open paper position on this exact ticker — flag
    # doubling down rather than silently stacking a second entry.
    already_open = [t for t in (open_trades or [])
                     if t.get("ticker") == ticker and t.get("status") == "open"]
    checks["already_open_positions"] = len(already_open)
    if already_open:
        reasons.append(f"Already {len(already_open)} open paper position(s) on {ticker} — this would add to an existing bet, not diversify.")

    # 5. Sector concentration this new trade would push into.
    if sector_for is not None:
        sector = None
        try:
            sector = sector_for(ticker)
        except Exception:
            sector = None
        checks["sector"] = sector
        if sector:
            same_sector_notional = 0.0
            total_notional = 0.0
            for t in (open_trades or []):
                if t.get("status") != "open":
                    continue
                try:
                    notional = abs(float(t.get("entry_price", 0)) * float(t.get("shares", 0)))
                except Exception:
                    continue
                total_notional += notional
                try:
                    if sector_for(t.get("ticker")) == sector:
                        same_sector_notional += notional
                except Exception:
                    pass
            new_notional = (sizing_info or {}).get("notional") or 0
            total_after = total_notional + new_notional
            sector_after = same_sector_notional + new_notional
            # Only meaningful once there's an existing book to concentrate
            # within — otherwise a lone first trade of the day is trivially
            # "100% of the book," which isn't real concentration risk, just
            # an empty ledger. Same spirit as CALIBRATION_MIN_TRADES /
            # MIN_TRADES_FOR_VERDICT elsewhere: don't call it a pattern from
            # a sample of one.
            if total_notional > 0 and total_after > 0:
                sector_pct_after = round(100 * sector_after / total_after, 1)
                checks["sector_pct_after_this_trade"] = sector_pct_after
                if sector_pct_after >= SECTOR_CONCENTRATION_FLAG_PCT:
                    reasons.append(f"Adding this trade would put {sector_pct_after}% of the open paper book in "
                                   f"{sector} — at/above the {SECTOR_CONCENTRATION_FLAG_PCT}% concentration flag.")

    result = {
        "ticker": ticker,
        "conviction": card.get("conviction"),
        "flagged": bool(reasons),
        "reasons": reasons,
        "checks": checks,
    }
    _log(result)
    return result
