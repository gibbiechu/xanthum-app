#!/usr/bin/env python3
"""
Synthesis — reconciles XANTHUM's independent read methods into ONE final
call, added 2026-09-16 per direct request ("the synthesis bot... into one
call when they conflict"). A signal card can carry up to three independent
directional opinions by the time it reaches the dashboard:

  1. chart_vote   — the rules-based chart read (run.py's build_signal_card,
                     SMA/RSI/level structure) -> card["signal"]
  2. debate_vote  — the 4-analyst AI bull/bear debate's rating -> card["ta"]
  3. gauge_vote   — the technicals gauge (2026-09-14, same trend/momentum
                     numbers as #1 but expressed as a scored dial) ->
                     card["technicals_gauge"]

merge_tradingagents()/merge_quant_with_debate() already reconcile #1 vs #2
(agree -> conviction boost, disagree -> conviction cap) — that logic is
UNCHANGED by this module. What was missing: a single plain-English verdict
that names exactly which sources agree and which don't, instead of the user
having to mentally cross-reference three separate panels themselves.

Deliberately pure arithmetic/rule-based, like conviction_calibration.py,
exit_review.py, and auto_tune.py — no extra LLM call, so this costs nothing
and is instant. It NEVER overrides card["signal"]/card["conviction"] (those
stay exactly what the existing pipeline already computed) — this is an
additional, clearly-labeled summary attached alongside them.
"""
from __future__ import annotations

# Same rating->direction mapping run.py's TA_RATING_DIRECTION uses, kept as
# a local copy to avoid importing run.py here (run.py imports a lot; this
# module should stay a leaf with no heavy dependencies).
_TA_DIRECTION = {
    "Buy": "BUY", "Overweight": "BUY",
    "Sell": "SELL", "Underweight": "SELL",
    # "Hold" is a real, distinct verdict (the source DID weigh in) — it must
    # never collapse to the same None used for "this source hasn't run yet",
    # or synthesize() can't tell "debate said Hold" apart from "no debate".
    # That collision was the cause of a 2026-09-18 bug: a card whose debate
    # concluded Hold still showed "SELL — thin evidence, debate not run yet"
    # because the Hold vote got silently dropped before the vote count.
    "Hold": "HOLD",
}

_GAUGE_DIRECTION = {
    "Strong buy": "BUY", "Buy": "BUY",
    "Strong sell": "SELL", "Sell": "SELL",
    # Same fix as _TA_DIRECTION above: "Neutral" is the gauge actually
    # reporting a read, not the gauge being absent.
    "Neutral": "HOLD",
}


def synthesize(card: dict) -> dict:
    """Returns {"call": "BUY"|"SELL"|"HOLD", "agreement": "unanimous"|
    "split"|"single_source"|"no_signal", "detail": str, "votes": {...}}.
    Called from server.py's card_payload() once a card has whatever subset
    of chart/debate/gauge data it currently has — works fine with only 1 or
    2 of the 3 sources present (e.g. no debate run yet)."""
    votes: dict[str, str | None] = {}

    signal = card.get("signal")
    votes["chart"] = "BUY" if signal == "LONG" else "SELL" if signal == "SHORT" else None

    ta = card.get("ta") or {}
    if ta and not ta.get("error"):
        votes["debate"] = _TA_DIRECTION.get(ta.get("rating"))
    else:
        votes["debate"] = None

    gauge = card.get("technicals_gauge") or {}
    votes["gauge"] = _GAUGE_DIRECTION.get(gauge.get("verdict"))

    present = {k: v for k, v in votes.items() if v is not None}
    if not present:
        return {"call": "HOLD", "agreement": "no_signal",
                "detail": "No directional read available from any source yet.", "votes": votes}

    directions = set(present.values())
    if len(directions) == 1:
        call = next(iter(directions))
        if len(present) == 1:
            src = next(iter(present))
            return {"call": call, "agreement": "single_source",
                     "detail": f"Only {src} has a read so far ({call}) — the other source(s) "
                               f"haven't weighed in (e.g. debate not run yet). Thin evidence, "
                               f"not a conflict.",
                     "votes": votes}
        names = ", ".join(present.keys())
        return {"call": call, "agreement": "unanimous",
                 "detail": f"{names} all agree: {call}.", "votes": votes}

    # Genuine disagreement — favor caution rather than picking a side.
    agree_str = "; ".join(f"{k}: {v}" for k, v in present.items())
    return {"call": "HOLD", "agreement": "split",
             "detail": f"Sources disagree — {agree_str}. Treat with real caution; "
                       f"this is exactly the kind of conflict conviction scoring already "
                       f"discounts, but here it is named explicitly instead of buried in a number.",
             "votes": votes}
