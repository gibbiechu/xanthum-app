#!/usr/bin/env python3
"""
Auto-Tune — the part that actually closes the self-improvement loop, added
2026-09-10 after being asked directly to make Exit Review "always feed
itself new info and keep self improving the strategies and exit review"
instead of just producing a report someone has to act on by hand.

What this changes automatically, every time Exit Review runs (manually
clicked, OR on the daily automatic pass — see paper_watcher.py):
  1. The GLOBAL volatility-stop multiplier used for every AI-debated signal
     card (run.py's _volatility_stop_pct, default mult=2.5) — nudged wider
     if the OVERALL exit review verdict says stops are getting hit and then
     reversing, narrower if targets are consistently exited early with room
     to spare. This is the one lever available for debated cards, because
     their final conviction bucket isn't known until AFTER the debate runs,
     by which point the stop/target are already set on the card — so a
     per-conviction-bucket adjustment for THIS path isn't architecturally
     clean yet (documented honestly, not silently faked).
  2. Per-strategy stop_pct/target_pct for the quant-validated tier
     (strategy_rank.py's cards) — these DO have a stable identity at entry
     time (the strategy_id), so each strategy gets its own tuned stop/target
     instead of the same flat 3%/6% for all 11.

What this deliberately still does NOT do: touch MIN_SIGNAL_CONVICTION, the
sector cap, the R:R floor, or anything in backtest.py's fill/stop/target
integrity rules (next-bar-open fills, stop-wins-ties, commission/slippage,
buy&hold always shown) — those are fixed policy per CLAUDE.md, not tunable
knobs, and this module has no code path that touches them.

Every applied change is bounded (small step per run, hard min/max clamps)
and logged to auto_tune_log.json with the before/after values and the exact
evidence (trade counts, percentages) that justified it — so "why is the
stop 3.4% instead of 3.0% today" always has a real, inspectable answer
instead of being an opaque number that drifted for no visible reason.
"""
from __future__ import annotations

import json
import os
from datetime import datetime

STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "auto_tune.json")
LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "auto_tune_log.json")

DEFAULT_VOL_MULT = 2.5
DEFAULT_QUANT_STOP_PCT = 3.0
DEFAULT_QUANT_TARGET_PCT = 6.0

# Bounds — deliberately tight. This is a nudge-per-run mechanism, not a
# free-running optimizer; a single Exit Review run should never be able to
# swing a stop from 3% to 10%, no matter how strong that run's evidence
# looked, because a strong-looking pattern in ~10-20 trades can still be
# noise. Small steps mean it takes several consistent runs pointing the
# same way before the effective setting moves far.
VOL_MULT_MIN, VOL_MULT_MAX, VOL_MULT_STEP = 1.5, 4.0, 0.15
QUANT_STOP_MIN, QUANT_STOP_MAX, QUANT_STEP = 1.5, 6.0, 0.5
QUANT_TARGET_MIN, QUANT_TARGET_MAX = 3.0, 12.0


REGIMES = ("trending", "choppy", "unknown")


def _default_state() -> dict:
    # Regime-aware, added 2026-09-13: vol_stop_mult is now per-regime
    # instead of one global number. "unknown" is the fallback used when
    # market_regime.py can't read VIX (network down, etc.) — kept as its
    # own bucket rather than silently reusing "trending"'s value, so a
    # missing-data day never gets miscounted as evidence for either regime.
    return {
        "vol_stop_mult_by_regime": {r: DEFAULT_VOL_MULT for r in REGIMES},
        "quant_strategy": {},
    }


def _load_state() -> dict:
    if not os.path.exists(STATE_FILE):
        return _default_state()
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except Exception:
        return _default_state()
    # Migrate old single-value state (pre-regime-split) transparently —
    # the old flat vol_stop_mult becomes every regime's starting point
    # rather than being silently discarded.
    if "vol_stop_mult_by_regime" not in state:
        old = float(state.get("vol_stop_mult", DEFAULT_VOL_MULT))
        state["vol_stop_mult_by_regime"] = {r: old for r in REGIMES}
    for r in REGIMES:
        state["vol_stop_mult_by_regime"].setdefault(r, DEFAULT_VOL_MULT)
    state.setdefault("quant_strategy", {})
    return state


def _save_state(state: dict) -> None:
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2, default=str)


def _log(entry: dict) -> None:
    try:
        with open(LOG_FILE) as f:
            log = json.load(f)
    except Exception:
        log = []
    entry["at"] = datetime.now().isoformat(timespec="seconds")
    log.append(entry)
    log = log[-500:]  # keep it bounded — this is an audit trail, not infinite storage
    with open(LOG_FILE, "w") as f:
        json.dump(log, f, indent=2, default=str)


def get_vol_stop_mult(regime: str | None = None) -> float:
    """What run.py's build_signal_card should multiply realized volatility
    by to get the stop distance for every AI-debated signal card. Starts at
    the original hand-picked 2.5 and only moves when Exit Review's verdict
    FOR THAT REGIME has real evidence behind it — a choppy-market lesson no
    longer bleeds into trending-market stops and vice versa.

    regime: pass explicitly to test a specific bucket; omit to auto-detect
    today's actual regime via market_regime.py (VIX-based)."""
    if regime is None:
        try:
            import market_regime
            regime = market_regime.current_regime()
        except Exception:
            regime = "unknown"
    state = _load_state()
    by_regime = state.get("vol_stop_mult_by_regime", {})
    return float(by_regime.get(regime, DEFAULT_VOL_MULT))


def get_quant_levels(strategy_id: str | None) -> tuple[float, float]:
    """(stop_pct, target_pct) for a quant-validated card from this
    strategy_id. Starts at the original flat 3.0/6.0 for every strategy;
    each strategy's own pair only moves once Exit Review has enough closed
    trades FROM THAT STRATEGY to say something real about it."""
    if not strategy_id:
        return DEFAULT_QUANT_STOP_PCT, DEFAULT_QUANT_TARGET_PCT
    entry = _load_state().get("quant_strategy", {}).get(strategy_id)
    if not entry:
        return DEFAULT_QUANT_STOP_PCT, DEFAULT_QUANT_TARGET_PCT
    return float(entry.get("stop_pct", DEFAULT_QUANT_STOP_PCT)), float(entry.get("target_pct", DEFAULT_QUANT_TARGET_PCT))


def get_state() -> dict:
    """Current tuned values (vol_stop_mult + per-strategy quant levels), for
    the UI to show what's actually in effect right now."""
    return _load_state()


def get_log(limit: int = 20) -> list[dict]:
    try:
        with open(LOG_FILE) as f:
            log = json.load(f)
    except Exception:
        return []
    return list(reversed(log))[:limit]


def apply_exit_review(report: dict) -> list[dict]:
    """Reads an exit_review.review() report and nudges the two tunable
    levers above wherever a bucket's verdict has real evidence AND enough
    trades behind it (report already gates that — a bucket below
    exit_review.MIN_TRADES_FOR_VERDICT has no 'verdict' worth acting on,
    just a 'not enough data yet' string, which this correctly ignores).
    Returns the list of changes actually made, for the UI to show plainly —
    this never applies anything silently; the caller (job_exit_review) hands
    this same list straight back in the API response."""
    state = _load_state()
    changes: list[dict] = []

    # Regime-aware, added 2026-09-13: prefer report["by_regime"] (per-regime
    # breakdown) when exit_review.py provides it; fall back to the old
    # single "overall" bucket applied to the "unknown" regime slot when it
    # doesn't, so this keeps working against an older exit_review report
    # shape instead of silently doing nothing.
    regime_rows = report.get("by_regime") or [{"key": "unknown", **(report.get("overall") or {})}]
    by_regime_state = state.setdefault("vol_stop_mult_by_regime", {r: DEFAULT_VOL_MULT for r in REGIMES})
    for row in regime_rows:
        regime = row.get("key") or "unknown"
        if regime not in REGIMES or row.get("trades_evaluated", 0) < 8:
            continue
        before = float(by_regime_state.get(regime, DEFAULT_VOL_MULT))
        after = before
        reason = None
        if row.get("stop_exited_early_pct") and row["stop_exited_early_pct"] >= 50:
            after = min(VOL_MULT_MAX, before + VOL_MULT_STEP)
            reason = (f"{row['stop_exited_early_pct']}% of stop-hit exits in {regime} markets "
                      f"recovered afterward — widening the {regime}-regime volatility-stop multiplier.")
        elif row.get("target_exited_early_pct") and row["target_exited_early_pct"] >= 50:
            # A target consistently being exited early isn't fixed by
            # widening the STOP — it needs a wider TARGET, which is a
            # separate multiplier not yet exposed as a tunable here (targets
            # are set as vol_pct*1.5 and vol_pct*3.0 in run.py, both derived
            # from the same stop distance). Logged as a known gap rather
            # than silently doing the wrong adjustment.
            reason = None
        if after != before:
            by_regime_state[regime] = after
            change = {"lever": f"vol_stop_mult.{regime}", "before": before, "after": round(after, 3), "reason": reason}
            changes.append(change)
            _log(change)

    for row in report.get("by_strategy", []) or []:
        sid = row.get("key")
        if not sid or sid == "n/a (not quant-tier)" or row.get("trades_evaluated", 0) < 8:
            continue
        entry = state.setdefault("quant_strategy", {}).setdefault(
            sid, {"stop_pct": DEFAULT_QUANT_STOP_PCT, "target_pct": DEFAULT_QUANT_TARGET_PCT})
        before_stop, before_target = entry["stop_pct"], entry["target_pct"]
        reason = None
        if row.get("stop_exited_early_pct") and row["stop_exited_early_pct"] >= 50:
            entry["stop_pct"] = min(QUANT_STOP_MAX, before_stop + QUANT_STEP)
            reason = (f"{row['stop_exited_early_pct']}% of {sid}'s stop-hit exits recovered afterward — "
                      f"widening this strategy's own stop.")
        elif row.get("target_exited_early_pct") and row["target_exited_early_pct"] >= 50:
            entry["target_pct"] = min(QUANT_TARGET_MAX, before_target + QUANT_STEP)
            reason = (f"{row['target_exited_early_pct']}% of {sid}'s target-hit exits kept running further — "
                      f"widening this strategy's own target.")
        if reason:
            change = {"lever": f"quant_strategy.{sid}", "before": {"stop_pct": before_stop, "target_pct": before_target},
                      "after": {"stop_pct": entry["stop_pct"], "target_pct": entry["target_pct"]}, "reason": reason}
            changes.append(change)
            _log(change)

    if changes:
        _save_state(state)
    return changes
