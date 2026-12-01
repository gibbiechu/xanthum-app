#!/usr/bin/env python3
"""
Exit Review — the self-improvement engine for stop/target/hold-duration,
added 2026-09-09 after being asked directly: "how to make a self improve
engine ... win rate and paper trade auto close, when to hold longer to earn
more or hold shorter bc wanna stop loss".

What this is NOT: an LLM feature, or an auto-tuner that silently rewrites
stop_pct/target_pct while you're not looking. Every other "learn from
outcomes" mechanism in this project (category_breakdown → the conviction
floor, the R:R gate, the sector cap) works the same way: pure arithmetic
over CLOSED trades, surfaced as a report with the exact evidence attached,
and a HUMAN decides whether to act on it. This module is that same pattern,
aimed specifically at exit timing instead of entry conviction — it doesn't
change any stop_pct/target_pct default itself.

The question it answers, per ticker/strategy/conviction-bucket, using real
price bars (yfinance via server.ohlcv_payload, zero LLM cost):

  - Trades that hit their TARGET: did price keep running further in the
    same direction in the days right after? If yes, consistently, that's
    real evidence the target is too tight for that bucket — you're leaving
    money on the table by taking profit early.
  - Trades that hit their STOP: did price reverse back in your favor
    shortly after the stop got hit? If yes, consistently, that's real
    evidence the stop is too tight for that bucket — you're getting shaken
    out right before the move you were right about.

Both directions are checked because "just widen everything" isn't an
improvement — a target that's too tight AND a stop that's too tight in the
same bucket is a real, fixable pattern; a target that's too tight but a
stop that's about right is a different, more surgical fix.

Aggregated by the same segmentation category_breakdown() already uses
(direction / origin / conviction bucket) plus strategy_id where a trade
came from the quant-validated tier, since strategy_rank.py's stop/target
defaults (3%/6%) are a single flat number today and are exactly the kind of
thing this should be able to say "too tight for THIS strategy" about.

Minimum sample size (MIN_TRADES_FOR_VERDICT) gates every verdict — a bucket
with 3 closed trades doesn't get a "the stop is too tight" claim, it gets
"not enough data yet." Overfitting a real-money-adjacent system to a
handful of trades would be worse than the problem this is meant to solve.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

import paper_trades as pt

FORWARD_WINDOW_DAYS = int(os.environ.get("EXIT_REVIEW_FORWARD_DAYS", "5"))
MIN_TRADES_FOR_VERDICT = int(os.environ.get("EXIT_REVIEW_MIN_TRADES", "8"))
# How far, in the SAME favorable direction, price has to move after a target
# exit (or reverse after a stop exit) before it counts as "missed" evidence,
# as a fraction of the original stop-to-target distance on that trade — so
# it's scaled to how volatile/tight that specific trade's levels were,
# not a flat dollar or percent bar that means something different on a
# $5 stock vs a $500 one.
SIGNIFICANCE_FRAC = float(os.environ.get("EXIT_REVIEW_SIGNIFICANCE_FRAC", "0.3"))


def _origin_of(source: str | None) -> str:
    s = (source or "").lower()
    if "quant-validated" in s or "quant validated" in s:
        return "Quant-validated (auto)"
    if "morning scan" in s:
        return "Morning Scan (auto)"
    if "signal, conviction" in s:
        return "Paper trade this (from a signal card)"
    for key, lab in (("catalyst play", "Catalyst play"), ("voice", "Notable Voices"), ("serenity", "Notable Voices"),
                     ("bursa watch", "Bursa Watch"), ("strategy search", "Strategy Search"), ("grok", "Grok analyst")):
        if key in s:
            return lab
    if s.strip() in ("manual", "manual entry"):
        return "Manual entry"
    return "Auto (other)"


def _conviction_bucket(source: str | None) -> str:
    import re
    m = re.search(r"conviction (\d+)", source or "")
    if not m:
        return "unknown"
    n = int(m.group(1))
    if n <= 5:
        return "1-5"
    if n <= 7:
        return "6-7"
    return "8-10"


def _bars_for(ticker: str, exit_date: str) -> list[dict] | None:
    from server import ohlcv_payload
    try:
        exit_dt = datetime.strptime(exit_date[:10], "%Y-%m-%d")
    except Exception:
        return None
    # Enough history to cover the exit date plus the forward-looking window,
    # with slack either side for weekends/holidays.
    days_since_exit = (datetime.now() - exit_dt).days
    period = "1y" if days_since_exit > 150 else "6mo" if days_since_exit > 45 else "3mo"
    data = ohlcv_payload(ticker, period=period)
    return data.get("bars") if not data.get("error") else None


def _forward_extreme(bars: list[dict], exit_date: str, long_dir: bool) -> float | None:
    """Best price reached in the FAVORABLE direction within
    FORWARD_WINDOW_DAYS trading days after exit_date. None if exit_date
    isn't found in the bars (delisted/renamed ticker, data gap, etc.)."""
    exit_d = exit_date[:10]
    idx = next((i for i, b in enumerate(bars) if b["t"] >= exit_d), None)
    if idx is None:
        return None
    window = bars[idx:idx + 1 + FORWARD_WINDOW_DAYS]
    if not window:
        return None
    return max(b["h"] for b in window) if long_dir else min(b["l"] for b in window)


def _review_one(t: dict) -> dict | None:
    """Returns {kind:'target_early'|'stop_early'|'clean', missed_frac, ...}
    for one closed, level-based trade, or None if it can't be evaluated
    (manual close, no levels, no price data for the forward window)."""
    if t.get("close_reason") not in ("target", "stop"):
        return None
    stop, target = t.get("stop"), t.get("target_1")
    if stop is None or target is None or not t.get("exit_date"):
        return None
    long_dir = t.get("direction", "LONG") == "LONG"
    level_distance = abs(target - stop)
    if level_distance <= 0:
        return None

    bars = _bars_for(t["ticker"], t["exit_date"])
    if not bars:
        return None
    extreme = _forward_extreme(bars, t["exit_date"], long_dir)
    if extreme is None:
        return None

    exit_price = t["exit_price"]
    if t["close_reason"] == "target":
        # How much further, past the target, did price run in our favor?
        moved_further = (extreme - exit_price) if long_dir else (exit_price - extreme)
        missed_frac = moved_further / level_distance
        if missed_frac >= SIGNIFICANCE_FRAC:
            return {"kind": "target_early", "missed_frac": round(missed_frac, 2)}
        return {"kind": "clean", "missed_frac": round(max(missed_frac, 0), 2)}
    else:  # stop
        # How much did price recover, in our original direction, after
        # stopping us out?
        recovered = (extreme - exit_price) if long_dir else (exit_price - extreme)
        missed_frac = recovered / level_distance
        if missed_frac >= SIGNIFICANCE_FRAC:
            return {"kind": "stop_early", "missed_frac": round(missed_frac, 2)}
        return {"kind": "clean", "missed_frac": round(max(missed_frac, 0), 2)}


def review(trades: list[dict] | None = None, horizon: str = "SHORT") -> dict:
    """Runs the full exit review over every closed, level-based paper trade.
    Real network calls (one per unique ticker/exit_date), so this is a
    manual-trigger job in server.py, not something that runs on every page
    load — same 'costs something real, so you click it' rule as Quant Rank
    and Morning Scan."""
    trades = pt.by_horizon(trades if trades is not None else pt.list_trades(), horizon)
    closed = [t for t in trades if t["status"] == "closed" and t.get("close_reason") in ("target", "stop")]

    per_trade = []
    for t in closed:
        verdict = _review_one(t)
        if verdict is None:
            continue
        per_trade.append({
            "ticker": t["ticker"], "exit_date": t["exit_date"],
            "close_reason": t["close_reason"], "origin": _origin_of(t.get("source")),
            "conviction_bucket": _conviction_bucket(t.get("source")),
            "strategy_id": t.get("strategy_id"),  # present on quant-tier trades if source records it
            # Market regime at the time this trade OPENED (see
            # paper_trades.py / market_regime.py). "unknown" for trades
            # opened before this field existed, or when VIX couldn't be
            # read at open time — never guessed.
            "regime": t.get("regime") or "unknown",
            **verdict,
        })

    def _bucket_verdict(items: list[dict]) -> dict:
        n = len(items)
        target_early = [i for i in items if i["kind"] == "target_early"]
        stop_early = [i for i in items if i["kind"] == "stop_early"]
        out = {
            "trades_evaluated": n,
            "target_hits": sum(1 for i in items if i["close_reason"] == "target"),
            "stop_hits": sum(1 for i in items if i["close_reason"] == "stop"),
            "target_exited_early_pct": round(100 * len(target_early) / n, 1) if n else None,
            "stop_exited_early_pct": round(100 * len(stop_early) / n, 1) if n else None,
            "avg_missed_frac_on_targets": round(sum(i["missed_frac"] for i in target_early) / len(target_early), 2) if target_early else None,
            "avg_missed_frac_on_stops": round(sum(i["missed_frac"] for i in stop_early) / len(stop_early), 2) if stop_early else None,
        }
        if n < MIN_TRADES_FOR_VERDICT:
            out["verdict"] = f"Not enough data yet ({n}/{MIN_TRADES_FOR_VERDICT} minimum) — no recommendation."
        elif out["target_exited_early_pct"] and out["target_exited_early_pct"] >= 50:
            out["verdict"] = (f"{out['target_exited_early_pct']}% of target-hit exits kept running further "
                              f"afterward (avg {out['avg_missed_frac_on_targets']}x the stop-to-target distance "
                              f"missed) — evidence the target is too tight here. Consider widening target_1 or "
                              f"adding a trailing stop for this bucket.")
        elif out["stop_exited_early_pct"] and out["stop_exited_early_pct"] >= 50:
            out["verdict"] = (f"{out['stop_exited_early_pct']}% of stop-hit exits recovered afterward "
                              f"(avg {out['avg_missed_frac_on_stops']}x the stop-to-target distance recovered) — "
                              f"evidence the stop is too tight here. Consider widening the stop or adding a "
                              f"volatility buffer for this bucket.")
        else:
            out["verdict"] = "Exits look reasonably well-timed — no strong evidence either way."
        return out

    def _group_by(key_fn) -> list[dict]:
        groups: dict[str, list[dict]] = {}
        for i in per_trade:
            groups.setdefault(key_fn(i), []).append(i)
        return sorted(
            [{"key": k, **_bucket_verdict(v)} for k, v in groups.items()],
            key=lambda r: r["trades_evaluated"], reverse=True,
        )

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "closed_evaluable_trades": len(per_trade),
        "closed_total": len(closed),
        "skipped_no_price_data": len(closed) - len(per_trade),
        "overall": _bucket_verdict(per_trade),
        "by_origin": _group_by(lambda i: i["origin"]),
        "by_conviction": _group_by(lambda i: i["conviction_bucket"]),
        "by_strategy": _group_by(lambda i: i["strategy_id"] or "n/a (not quant-tier)"),
        # Regime-aware auto-tuning, added 2026-09-13 — lets auto_tune.py
        # learn "stops are too tight in choppy markets" separately from
        # "stops are too tight in trending markets" instead of blending
        # both into one global adjustment that fights itself.
        "by_regime": _group_by(lambda i: i["regime"]),
    }
